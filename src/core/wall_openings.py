"""Window openings in the walls, in the viewport only.

A window, door or skylight lies exactly on its wall (export needs that), so the viewport
cannot tell which of the two is in front and both flicker. Here the wall is drawn with
an opening where each sub-surface is, and Blender draws the sub-surface itself in that
opening: the same lighting as the wall, no bias, nothing showing through other faces.

How: the walls that carry sub-surfaces are triangulated with their openings as holes,
into one hidden helper mesh. The display modifier of each space (see surface_filter)
deletes those walls and joins its own part of the helper mesh, coloured and numbered
like the wall it replaces. The mesh data, export, matching and Edit Mode are untouched.

Sub-surfaces whose wall cannot be cut (wall in Edit Mode, overlapping windows, ...) are
drawn over their wall by window_overlay instead.
"""

from typing import Dict, List, Set, Tuple

import bpy
from bpy.app.handlers import persistent
from mathutils import Vector
from mathutils import geometry as mgeom

from . import geometry as geom
from . import space_mesh as sm

ATTR_CUT = "os_cut"      # face bool on a space: drawn by the helper instead (with openings)
ATTR_SPACE = "os_space"  # face int on the helper: which space (modifier input "Space")
ATTR_HOST = "os_host"    # face int on the helper: index of the wall face it replaces
HELPER = "OS Wall Openings"
COLLECTION = "OpenStudio Display (automatic)"

# Names of the sub-surfaces drawn in an opening (the overlay skips them).
CUT: Set[str] = set()

_STATE = {"sig": None, "busy": False}


# ---------------------------------------------------------------------------
# Helper object
# ---------------------------------------------------------------------------


def helper_object(create: bool = True):
    obj = bpy.data.objects.get(HELPER)
    if obj is not None and obj.type == "MESH":
        return obj
    if not create:
        return None
    mesh = bpy.data.meshes.new(HELPER)
    obj = bpy.data.objects.new(HELPER, mesh)
    obj.hide_select = True
    obj.hide_render = True
    coll = bpy.data.collections.get(COLLECTION)
    if coll is None:
        coll = bpy.data.collections.new(COLLECTION)
        coll.hide_viewport = True  # never drawn itself: the spaces' modifiers use it
        coll.hide_render = True
        coll.hide_select = True
    coll.objects.link(obj)
    return obj


def _link_collection(scene) -> None:
    coll = bpy.data.collections.get(COLLECTION)
    if coll is not None and coll.name not in scene.collection.children:
        scene.collection.children.link(coll)


# ---------------------------------------------------------------------------
# Openings
# ---------------------------------------------------------------------------


def _visible(obj) -> bool:
    try:
        return obj.visible_get() and obj.display_type in {"SOLID", "TEXTURED"}
    except RuntimeError:
        return False


def _newell_area(poly: List[Vector]) -> float:
    nx = ny = nz = 0.0
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        nx += (a.y - b.y) * (a.z + b.z)
        ny += (a.z - b.z) * (a.x + b.x)
        nz += (a.x - b.x) * (a.y + b.y)
    return 0.5 * (nx * nx + ny * ny + nz * nz) ** 0.5


def cut_face(outer: List[Vector], holes: List[List[Vector]]):
    """Triangles of ``outer`` with ``holes`` left open, wound like ``outer``.

    Returns (points, triangles), or None when the openings overlap or leave the face.
    """
    pts = list(outer) + [p for h in holes for p in h]
    try:
        tris = mgeom.tessellate_polygon([outer] + holes)
    except Exception:
        return None
    if not tris:
        return None
    normal = mgeom.normal(outer) if len(outer) >= 3 else Vector((0, 0, 1))
    want = _newell_area(outer) - sum(_newell_area(h) for h in holes)
    got = 0.0
    out = []
    for a, b, c in tris:
        pa, pb, pc = pts[a], pts[b], pts[c]
        got += mgeom.area_tri(pa, pb, pc)
        if (pb - pa).cross(pc - pa).dot(normal) < 0:
            b, c = c, b
        out.append((a, b, c))
    if want <= 1e-6 or abs(got - want) > 0.01 * want + 1e-4:
        return None
    return pts, out


def _sub_surfaces(scene):
    for obj in scene.objects:
        if obj.type == "MESH" and obj.openstudio.role == "SUB_SURFACE" and obj.mode != "EDIT" and _visible(obj):
            yield obj


def _space_drawn(obj) -> bool:
    return obj.mode != "EDIT" and _visible(obj)


def compute(scene):
    """Where the openings go.

    Returns ({space name: {wall face index: [opening polygons]}}, {space name: world
    faces}, {(space name, wall face index): [sub-surface names]}).
    """
    from . import materials
    from . import osm_io

    spaces = [o for o in scene.objects if sm.is_space_mesh(o) and _space_drawn(o)]
    faces = {o.name: sm.world_faces(o) for o in spaces}
    tol = max(scene.openstudio.tolerance, 1e-3)
    out: Dict[str, Dict[int, List[List[Vector]]]] = {}
    owner: Dict[Tuple[str, int], List[str]] = {}
    for sub in _sub_surfaces(scene):
        pts = [tuple(v) for v in osm_io.object_world_points(sub)]
        if len(pts) < 3:
            continue
        own = materials.space_of(sub, scene)
        order = ([own.name] if own is not None and own.name in faces else []) + [n for n in faces if own is None or n != own.name]
        for name in order:
            idx, _rev = geom.find_parent_face(pts, faces[name], tol)
            if idx >= 0:
                out.setdefault(name, {}).setdefault(idx, []).append([Vector(p) for p in pts])
                owner.setdefault((name, idx), []).append(sub.name)
                break
    return out, faces, owner


def _hidden_flags(obj) -> List[bool]:
    from . import surface_filter

    attr = obj.data.attributes.get(surface_filter.ATTR)
    if attr is None or attr.domain != "FACE" or len(attr.data) != len(obj.data.polygons):
        return [False] * len(obj.data.polygons)
    vals = [False] * len(attr.data)
    attr.data.foreach_get("value", vals)
    return vals


def _write_cut(obj, flags: List[bool]) -> None:
    mesh = obj.data
    attr = mesh.attributes.get(ATTR_CUT)
    if not any(flags):
        if attr is not None:
            mesh.attributes.remove(attr)
        return
    if attr is None or attr.domain != "FACE" or attr.data_type != "BOOLEAN":
        if attr is not None:
            mesh.attributes.remove(attr)
        attr = mesh.attributes.new(ATTR_CUT, "BOOLEAN", "FACE")
    old = [False] * len(attr.data)
    attr.data.foreach_get("value", old)
    if old != flags:
        attr.data.foreach_set("value", flags)
        mesh.update()


def rebuild(scene) -> int:
    """Recompute every opening. Returns the number of sub-surfaces drawn in an opening."""
    from . import surface_filter
    from . import window_overlay

    CUT.clear()
    on = scene.openstudio.draw_windows_on_top
    plan, faces, owner = compute(scene) if on else ({}, {}, {})
    if plan:
        # the helper must exist before the spaces' display modifiers refer to it, or the
        # walls lose their openings' fill until the next rebuild
        helper_object(create=True)
        _link_collection(scene)
    verts: List[Tuple[float, float, float]] = []
    tris: List[Tuple[int, int, int]] = []
    tri_space: List[int] = []
    tri_host: List[int] = []
    spaces = sorted((o for o in scene.objects if sm.is_space_mesh(o)), key=lambda o: o.name)
    for sid, obj in enumerate(spaces, start=1):
        if obj.mode == "EDIT":
            continue  # its mesh is being edited: leave it alone, the overlay draws its windows
        flags = [False] * len(obj.data.polygons)
        walls = plan.get(obj.name, {})
        colored = obj.data.color_attributes.get("os_color") is not None
        hidden = _hidden_flags(obj) if walls else []
        for idx, holes in walls.items():
            if idx >= len(flags) or not colored or hidden[idx]:
                continue
            res = cut_face([Vector(p) for p in faces[obj.name][idx]], holes)
            if res is None:
                continue
            pts, ftris = res
            base = len(verts)
            verts.extend(tuple(p) for p in pts)
            tris.extend((base + a, base + b, base + c) for a, b, c in ftris)
            tri_space.extend([sid] * len(ftris))
            tri_host.extend([idx] * len(ftris))
            flags[idx] = True
            CUT.update(owner.get((obj.name, idx), []))
        _write_cut(obj, flags)
        surface_filter.sync_modifier(obj, space_id=sid, colored=colored)

    helper = helper_object(create=bool(tris))
    if helper is not None:
        _link_collection(scene)
        mesh = helper.data
        mesh.clear_geometry()
        if tris:
            mesh.from_pydata(verts, [], tris)
            for name, values in ((ATTR_SPACE, tri_space), (ATTR_HOST, tri_host)):
                a = mesh.attributes.get(name) or mesh.attributes.new(name, "INT", "FACE")
                a.data.foreach_set("value", values)
        mesh.update()
    if helper is not None:
        surface_filter.refresh_node_group()  # point it at the helper, if it was just made
    window_overlay.mark_dirty()
    return len(CUT)


# ---------------------------------------------------------------------------
# Keep the openings up to date
# ---------------------------------------------------------------------------


def _signature(scene):
    if not scene.openstudio.draw_windows_on_top:
        return ("off",)
    sig = []
    for obj in scene.objects:
        if obj.type != "MESH":
            continue
        role = obj.openstudio.role
        if role not in {"SPACE", "SUB_SURFACE"}:
            continue
        drawn = obj.mode != "EDIT" and _visible(obj)
        if not drawn:
            sig.append((obj.name, False))
            continue
        mesh = obj.data
        co = [0.0] * (len(mesh.vertices) * 3)
        mesh.vertices.foreach_get("co", co)
        # face order matters too: the openings refer to wall faces by index, and tools
        # that rebuild a space (Add Windows by WWR) keep its corners but renumber its faces
        loops = [0] * len(mesh.loops)
        mesh.loops.foreach_get("vertex_index", loops)
        starts = [0] * len(mesh.polygons)
        mesh.polygons.foreach_get("loop_start", starts)
        sig.append((obj.name, mesh.as_pointer(), len(mesh.polygons), hash(tuple(co)), hash(tuple(loops)),
                    hash(tuple(starts)), tuple(map(tuple, obj.matrix_world)),
                    mesh.color_attributes.get("os_color") is not None))
    return tuple(sig)


@persistent
def _on_depsgraph_update(scene, depsgraph):
    if _STATE["busy"]:
        return
    try:
        sig = _signature(scene)
    except Exception:
        return
    if sig == _STATE["sig"]:
        return
    _STATE["sig"] = sig
    _STATE["busy"] = True
    try:
        rebuild(scene)
    except Exception as exc:  # never break Blender's update loop
        print(f"[OpenStudio] wall openings: {exc}")
    finally:
        _STATE["busy"] = False


@persistent
def _on_load(*_args):
    _STATE["sig"] = None


def register():
    if _on_depsgraph_update not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph_update)
    if _on_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load)


def unregister():
    if _on_depsgraph_update in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph_update)
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
