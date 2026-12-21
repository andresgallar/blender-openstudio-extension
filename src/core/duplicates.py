"""Make copies from Blender's own Duplicate (Shift+D) independent OpenStudio objects.

A copy keeps every property of its original: model handles, surface matches, thermal
zone, story. Exported as is, it would fight its original for the same model objects
and pair its faces with the original's partners. So copies are found (each OpenStudio
object carries its own name in a custom property, which Duplicate copies along) and
fixed up:

* handles are cleared, so they export as new objects;
* matches between copied faces are kept, matches to faces outside the copy dropped;
* windows, doors, shading and partitions of a copied space are copied too when only
  the space was selected;
* copied spaces get new thermal zones;
* while a copied space is still selected, its story follows its height: moved up a
  floor it joins the story at that height, or a new story ("Story 2" after "Story 1").
"""

import re
from typing import Dict, List, Optional

import bpy
from bpy.app.handlers import persistent
from mathutils import Vector

from . import space_mesh as sm

KEY = "os_key"  # the object's own name; differs from it on a copy
SOURCE_Z = "os_copy_z"  # on a copied space whose story still follows its height
SOURCE_STORY = "os_copy_story"
STORY_TOL = 0.25  # m: spaces whose floors are this close are on the same story

_busy = {"on": False}


def _is_os(obj) -> bool:
    return obj.openstudio.role != "NONE"


def floor_z(obj) -> float:
    return min((obj.matrix_world @ Vector(c)).z for c in obj.bound_box)


def _next_name(name: str, taken) -> str:
    """'Story 1' -> 'Story 2' (first unused); 'Lobby' -> 'Lobby 2'."""
    m = re.match(r"^(.*?)(\d+)$", name)
    base, n = (m.group(1), int(m.group(2))) if m else (name + " ", 1)
    while True:
        n += 1
        cand = f"{base}{n}"
        if cand not in taken:
            return cand


# ---------------------------------------------------------------------------
# Finding copies
# ---------------------------------------------------------------------------


def find_copies(scene) -> Dict[str, str]:
    """{copy name: original name}; also stamps objects that have no key yet."""
    objs = [o for o in scene.objects if _is_os(o)]
    copies: Dict[str, str] = {}
    for o in objs:
        key = o.get(KEY)
        if key is None or key == o.name:
            continue
        orig = scene.objects.get(key)
        if orig is not None and orig is not o and orig.get(KEY) == key:
            copies[o.name] = key
        else:
            o[KEY] = o.name  # renamed, not copied
    keyless = [o for o in objs if o.get(KEY) is None]
    if keyless:
        # Files from before v0.6.1: copies share their original's model handle
        groups: Dict[str, List] = {}
        for o in objs:
            if o.openstudio.os_handle:
                groups.setdefault(o.openstudio.os_handle, []).append(o)
        for group in groups.values():
            if len(group) < 2:
                continue
            group.sort(key=lambda o: (o.get(KEY) is None, len(o.name), o.name))
            for o in group[1:]:
                if o.get(KEY) is None:
                    copies[o.name] = group[0].name
        for o in keyless:
            if o.name not in copies:
                o[KEY] = o.name
    return copies


# ---------------------------------------------------------------------------
# Fixing copies
# ---------------------------------------------------------------------------


def _copy_children(scene, orig, copy, copies: Dict[str, str]) -> int:
    """Copy the OpenStudio children of ``orig`` that were not copied with ``copy``."""
    have = {copies.get(c.name) for c in copy.children}
    n = 0
    for child in orig.children:
        if not _is_os(child) or child.name in have:
            continue
        new = child.copy()
        if child.data is not None:
            new.data = child.data.copy()
        for coll in child.users_collection:
            coll.objects.link(new)
        new.parent = copy
        new.matrix_parent_inverse = child.matrix_parent_inverse.copy()
        copies[new.name] = child.name
        n += 1 + _copy_children(scene, child, new, copies)
    return n


def _new_zone(zone: str, orig, copy, taken: set, zone_map: Dict[str, str]) -> str:
    if zone in zone_map:
        return zone_map[zone]
    orig_label = orig.openstudio.os_name or orig.name
    if zone == f"Thermal Zone: {orig_label}":  # one zone per space: follow the space name
        new = f"Thermal Zone: {copy.openstudio.os_name or copy.name}"
        if new in taken:
            new = _next_name(new, taken)
    else:
        new = _next_name(zone, taken)
        zone_map[zone] = new
    taken.add(new)
    return new


def _sids(obj) -> set:
    with sm.FaceData(obj) as fd:
        return set(fd.values[sm.ATTR_SID])


def _split_pieces(scene, copies: Dict[str, str]) -> set:
    """Copies that are really faces separated from a space (Edit Mode > P).

    Duplicate keeps every face ID; Separate leaves each piece with only some.
    """
    out = set()
    for copy_name, orig_name in copies.items():
        copy, orig = scene.objects.get(copy_name), scene.objects.get(orig_name)
        if copy is None or orig is None or not sm.is_space_mesh(copy) or not sm.is_space_mesh(orig):
            continue
        if _sids(copy) != _sids(orig):
            out.add(copy_name)
    return out


def fix_copies(scene, copies: Dict[str, str]) -> Dict[str, int]:
    from . import osm_io

    out = {"spaces": 0, "objects": 0, "matches_dropped": 0}
    # A separated piece keeps its faces' identity and matches: it only needs its own
    # space handle and name
    for name in _split_pieces(scene, copies):
        obj = scene.objects[name]
        obj.openstudio.os_handle = ""
        if obj.openstudio.os_name:
            obj.openstudio.os_name = obj.name
        obj[KEY] = obj.name
        del copies[name]
    if not copies:
        return out

    # Children first: a space copied without its windows gets them now
    for copy_name, orig_name in list(copies.items()):
        orig, copy = scene.objects.get(orig_name), scene.objects.get(copy_name)
        if orig is not None and copy is not None and orig.openstudio.role in {"SPACE", "SHADING_GROUP", "INTERIOR_PARTITION_GROUP"}:
            _copy_children(scene, orig, copy, copies)
    orig_to_copy = {o: c for c, o in copies.items()}

    # Surface handles of the originals, to re-point matches between copied faces
    handle_owner: Dict[str, tuple] = {}
    for obj in scene.objects:
        if sm.is_space_mesh(obj) and obj.name not in copies:
            for r in obj.openstudio.surfaces:
                if r.handle:
                    handle_owner[r.handle] = (obj.name, r.sid)

    sp = scene.openstudio
    taken_zones = {i.name for i in sp.thermal_zones} | {
        o.openstudio.thermal_zone for o in scene.objects if o.openstudio.thermal_zone
    }
    zone_map: Dict[str, str] = {}
    surface_bc = sm.bc_index("Surface")
    # Spaces first: their new names are used by the windows and shading copied with them
    def spaces_first(item):
        obj = scene.objects.get(item[0])
        return obj is None or obj.openstudio.role != "SPACE"

    order = sorted(copies.items(), key=spaces_first)
    for copy_name, orig_name in order:
        copy, orig = scene.objects.get(copy_name), scene.objects.get(orig_name)
        if copy is None:
            continue
        p = copy.openstudio
        p.os_handle = ""
        p.parent_surface_handle = ""
        p.adjacent_surface_handle = ""
        if p.os_name and orig is not None and p.os_name == orig.openstudio.os_name:
            p.os_name = copy.name  # a name typed on the copy is kept
        if p.role != "SPACE" and p.space_name:
            src = scene.objects.get(orig_to_copy.get(_space_obj_name(scene, p.space_name, copies) or "", ""))
            if src is not None:
                p.space_name = src.openstudio.os_name or src.name
        copy[KEY] = copy.name
        out["objects"] += 1
        if p.role != "SPACE":
            continue
        out["spaces"] += 1
        p.space_name = ""
        dropped = set()
        for r in p.surfaces:
            r.handle = ""
            r.name = ""
            target = None
            if "#" in r.adjacent:
                name, _, sid = r.adjacent.rpartition("#")
                if name in orig_to_copy and sid.isdigit():
                    target = (orig_to_copy[name], int(sid))
            elif r.adjacent in handle_owner:
                name, sid = handle_owner[r.adjacent]
                if name in orig_to_copy:
                    target = (orig_to_copy[name], sid)
            if r.adjacent and target is None:
                dropped.add(r.sid)
            r.adjacent = f"{target[0]}#{target[1]}" if target else ""
        if dropped:
            out["matches_dropped"] += len(dropped)
            with sm.FaceData(copy) as fd:
                for i, sid in enumerate(fd.values[sm.ATTR_SID]):
                    if sid in dropped and fd.values[sm.ATTR_BC][i] == surface_bc:
                        fd.values[sm.ATTR_BC][i] = 0  # Auto: it touches nothing now
        if p.thermal_zone and orig is not None:
            p.thermal_zone = _new_zone(p.thermal_zone, orig, copy, taken_zones, zone_map)
            osm_io.registry_add(scene, "thermal_zones", p.thermal_zone)
        if p.building_story and orig is not None:
            copy[SOURCE_Z] = floor_z(orig)
            copy[SOURCE_STORY] = p.building_story
        sm.name_new_surfaces([copy])  # new, unique surface names right away
    return out


def _space_obj_name(scene, space_name: str, copies: Dict[str, str]) -> Optional[str]:
    """Name of the original space object called ``space_name`` in OpenStudio."""
    for o in scene.objects:
        if o.name in copies:
            continue
        if o.openstudio.role == "SPACE" and (o.openstudio.os_name == space_name or o.name == space_name):
            return o.name
    return None


# ---------------------------------------------------------------------------
# Stories of copied spaces follow their height while they are selected
# ---------------------------------------------------------------------------


def update_stories(scene) -> int:
    pending = [o for o in scene.objects if SOURCE_Z in o and sm.is_space_mesh(o)]
    if not pending:
        return 0
    before = {o.openstudio.building_story for o in pending}
    levels: Dict[str, List[float]] = {}
    for o in scene.objects:
        if sm.is_space_mesh(o) and SOURCE_Z not in o and o.openstudio.building_story:
            levels.setdefault(o.openstudio.building_story, []).append(floor_z(o))
    used = set(levels)
    taken = used | {i.name for i in scene.openstudio.building_stories}
    changed = 0
    loose = []  # copies at a height where no settled space has a story yet
    for o in pending:
        z = floor_z(o)
        target = next((story for story, zs in levels.items() if abs(min(zs) - z) < STORY_TOL), None)
        if target is None:
            loose.append((z, o))
            continue
        changed += _set_story(scene, o, target)
    # copies at about the same height share one story, also while being dragged
    loose.sort(key=lambda t: t[0])
    groups: List[List] = []
    for z, o in loose:
        if groups and z - groups[-1][-1][0] < STORY_TOL:
            groups[-1].append((z, o))
        else:
            groups.append([(z, o)])
    claimed = set()
    for group in groups:
        own = [o.openstudio.building_story for _z, o in group
               if o.openstudio.building_story and o.openstudio.building_story not in used
               and o.openstudio.building_story not in claimed]
        if own:
            target = max(set(own), key=lambda n: (own.count(n), n))
        else:
            target = _next_name(group[0][1][SOURCE_STORY], taken | claimed)
            taken.add(target)
        claimed.add(target)
        for _z, o in group:
            changed += _set_story(scene, o, target)
    if changed:
        _drop_unused_stories(scene, before - used)  # names only these copies had
    return changed


def _set_story(scene, o, target: str) -> int:
    from . import osm_io

    if o.openstudio.building_story == target:
        return 0
    o.openstudio.building_story = target
    osm_io.registry_add(scene, "building_stories", target)
    return 1


def _drop_unused_stories(scene, names) -> None:
    """Remove the story names among ``names`` that no space uses any more."""
    used = {o.openstudio.building_story for o in scene.objects if sm.is_space_mesh(o)}
    coll = scene.openstudio.building_stories
    for i in reversed(range(len(coll))):
        if coll[i].name in names and coll[i].name not in used:
            coll.remove(i)


def stories_by_height(scene, spaces, prefix: str = "Story") -> Dict[str, int]:
    """Put ``spaces`` on stories by floor height: "<prefix> 1" for the lowest, and so on.

    Spaces whose floors are within STORY_TOL share a story. Story names that no space
    uses afterwards are removed from the model's list.
    """
    from . import osm_io

    spaces = sorted(spaces, key=floor_z)
    old = {o.openstudio.building_story for o in spaces if o.openstudio.building_story}
    groups: List[List] = []
    for o in spaces:
        z = floor_z(o)
        if groups and z - floor_z(groups[-1][0]) < STORY_TOL:
            groups[-1].append(o)
        else:
            groups.append([o])
    changed = 0
    for n, group in enumerate(groups, 1):
        name = f"{prefix} {n}"
        osm_io.registry_add(scene, "building_stories", name)
        for o in group:
            if o.openstudio.building_story != name:
                o.openstudio.building_story = name
                changed += 1
            if SOURCE_Z in o:  # settled now
                del o[SOURCE_Z]
                del o[SOURCE_STORY]
    _drop_unused_stories(scene, old)
    return {"stories": len(groups), "changed": changed}


# ---------------------------------------------------------------------------
# Handler
# ---------------------------------------------------------------------------


NOTICE_SECONDS = 8.0


def notify(message: str) -> None:
    """Show a message in Blender's status bar for a few seconds, then clear it.

    For handlers, which cannot report like an operator does.
    """
    if bpy.app.background:
        return
    shown = []

    def show():
        try:
            for win in bpy.context.window_manager.windows:
                win.workspace.status_text_set(message)
                shown.append(win.workspace)
        except Exception:
            pass
        return None

    def clear():
        for ws in shown:
            try:
                ws.status_text_set(None)
            except Exception:
                pass
        return None

    bpy.app.timers.register(show, first_interval=0.05)
    bpy.app.timers.register(clear, first_interval=NOTICE_SECONDS)


def scan(scene, context=None) -> Dict[str, int]:
    context = context or bpy.context
    out = {"spaces": 0, "objects": 0, "matches_dropped": 0}
    copies = find_copies(scene)
    if copies:
        out = fix_copies(scene, copies)
        if out["spaces"]:
            msg = (
                f"Copied {out['spaces']} space(s) as new spaces with new thermal zones. "
                "Run Match Surfaces to connect them to the spaces they touch."
            )
            scene.openstudio.last_status = msg
            notify(msg)
    selected = {o.name for o in getattr(context, "selected_objects", None) or ()}
    mode = getattr(context, "mode", "OBJECT")
    settled = [o for o in scene.objects if SOURCE_Z in o and (o.name not in selected or mode != "OBJECT")]
    for o in settled:
        del o[SOURCE_Z]
        del o[SOURCE_STORY]
    update_stories(scene)
    return out


@persistent
def _on_depsgraph_update(scene, depsgraph):
    if _busy["on"]:
        return
    if depsgraph is not None and not depsgraph.id_type_updated("OBJECT"):
        return
    _busy["on"] = True
    try:
        scan(scene)
    except Exception as exc:  # never break Blender's update loop
        print(f"[OpenStudio] copies: {exc}")
    finally:
        _busy["on"] = False


def register():
    if _on_depsgraph_update not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph_update)


def unregister():
    if _on_depsgraph_update in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph_update)
