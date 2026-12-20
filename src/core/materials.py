"""Viewport colouring ("Render By") for OpenStudio objects.

Every face gets a *key* for the active mode (a surface type, a boundary condition, a
zone name, ...). Keys map to colours (built-in tables, user overrides edited in the
legend, or a stable hash), which are written to a corner colour attribute shown in
Solid view. User materials are never touched.

Colours are refreshed live: when an attribute that drives the active mode changes
(property update callbacks) and when a Space mesh leaves Edit Mode (depsgraph handler).
"""

import contextlib
import hashlib
from typing import Dict, List, Tuple

import bpy
from bpy.app.handlers import persistent

SURFACE_TYPE_COLORS = {
    "Wall": (0.88, 0.80, 0.42, 1.0),
    "Floor": (0.50, 0.50, 0.52, 1.0),
    "RoofCeiling": (0.68, 0.25, 0.22, 1.0),
    "FixedWindow": (0.35, 0.72, 0.92, 1.0),
    "OperableWindow": (0.28, 0.65, 0.95, 1.0),
    "Skylight": (0.55, 0.85, 0.95, 1.0),
    "Door": (0.55, 0.32, 0.16, 1.0),
    "GlassDoor": (0.40, 0.75, 0.85, 1.0),
    "OverheadDoor": (0.45, 0.35, 0.28, 1.0),
    "TubularDaylightDome": (0.70, 0.90, 0.95, 1.0),
    "TubularDaylightDiffuser": (0.75, 0.85, 0.90, 1.0),
    "Shading": (0.56, 0.38, 0.68, 1.0),
    "InteriorPartition": (0.72, 0.62, 0.52, 1.0),
}

BOUNDARY_COLORS = {
    "Outdoors": (0.22, 0.62, 0.88, 1.0),
    "Ground": (0.48, 0.32, 0.18, 1.0),
    "Surface": (0.36, 0.76, 0.38, 1.0),
    "Adiabatic": (0.90, 0.52, 0.72, 1.0),
    "Foundation": (0.38, 0.38, 0.42, 1.0),
    "OtherSideCoefficients": (0.90, 0.68, 0.20, 1.0),
    "OtherSideConditionsModel": (0.85, 0.42, 0.22, 1.0),
}

COLOR_ATTR = "os_color"
UNASSIGNED_KEY = "(unassigned)"
INHERITED_KEY = "(inherited)"
OUTWARD_KEY = "Facing outward"
INWARD_KEY = "Facing inward (flip it)"
NOT_CHECKED_KEY = "(not checked)"
ORIENTATION_COLORS = {OUTWARD_KEY: (0.20, 0.42, 0.85, 1.0), INWARD_KEY: (0.88, 0.16, 0.14, 1.0)}
UNASSIGNED = (0.55, 0.55, 0.55, 1.0)
NAME_MODES = ("THERMAL_ZONE", "SPACE_TYPE", "BUILDING_STORY")
_SPACE_ATTR = {"THERMAL_ZONE": "thermal_zone", "SPACE_TYPE": "space_type", "BUILDING_STORY": "building_story"}

_suspend = 0


@contextlib.contextmanager
def suspended():
    """Disable live recolouring while bulk-editing properties (import, tools)."""
    global _suspend
    _suspend += 1
    try:
        yield
    finally:
        _suspend -= 1


def is_suspended() -> bool:
    return _suspend > 0


def _color_from_key(key: str) -> Tuple[float, float, float, float]:
    """Deterministic, readable RGBA colour for any identifier string."""
    if not key:
        return (0.65, 0.65, 0.65, 1.0)
    digest = hashlib.md5(key.encode("utf-8")).digest()
    r = 0.25 + (digest[0] / 255.0) * 0.65
    g = 0.25 + (digest[1] / 255.0) * 0.65
    b = 0.25 + (digest[2] / 255.0) * 0.65
    return (r, g, b, 1.0)


def default_color(mode: str, key: str):
    if key in (UNASSIGNED_KEY, INHERITED_KEY, NOT_CHECKED_KEY, "(no construction)"):
        return UNASSIGNED
    if mode == "NORMAL_ORIENTATION":
        return ORIENTATION_COLORS.get(key, UNASSIGNED)
    if mode == "SURFACE_TYPE":
        return SURFACE_TYPE_COLORS.get(key, _color_from_key(key))
    if mode == "BOUNDARY_CONDITION":
        return BOUNDARY_COLORS.get(key) or SURFACE_TYPE_COLORS.get(key) or _color_from_key(key)
    if mode == "SPACE_TYPE":
        from . import library  # standard space types keep their openstudio-standards colour

        rgb = library.rgb(key)
        if rgb is not None:
            return (*_srgb_to_linear(rgb), 1.0)
    return _color_from_key(key)


def _srgb_to_linear(rgb):
    return tuple(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb)


def override_key(mode: str, key: str) -> str:
    return f"{mode}|{key}"


def color_for(scene, mode: str, key: str):
    ov = scene.openstudio.color_overrides.get(override_key(mode, key))
    return tuple(ov.color) if ov is not None else default_color(mode, key)


# ---------------------------------------------------------------------------
# Keys
# ---------------------------------------------------------------------------


def space_of(obj, scene):
    """The Space object an OpenStudio object belongs to (itself, an ancestor, or by name)."""
    cur = obj
    while cur is not None:
        if cur.openstudio.role == "SPACE":
            return cur
        cur = cur.parent
    name = obj.openstudio.space_name
    if name:
        for o in scene.objects:
            if o.openstudio.role == "SPACE" and (o.openstudio.os_name == name or o.name == name):
                return o
    return None


def _name_key(value: str) -> str:
    return value or UNASSIGNED_KEY


def object_key(obj, scene, mode: str) -> str:
    """Key of a single-face object (sub-surface, shading surface, interior partition)."""
    p = obj.openstudio
    if mode in ("SURFACE_TYPE", "BOUNDARY_CONDITION"):
        if p.role == "SUB_SURFACE":
            return p.sub_surface_type
        if p.role == "SHADING_SURFACE":
            return "Shading"
        return "InteriorPartition"
    if mode == "NORMAL_ORIENTATION":
        if p.role == "SUB_SURFACE":
            return sub_surface_orientation(obj, scene)
        return NOT_CHECKED_KEY
    if mode == "CONSTRUCTION":
        if p.construction_name:
            return p.construction_name
        from . import constructions

        if p.role == "SUB_SURFACE":
            keys = constructions.key_for_sub_surface(p.sub_surface_type, "Outdoors")
        elif p.role == "SHADING_SURFACE":
            keys = (f"shading.{p.shading_type}",)
        else:
            keys = ("partition",)
        space = space_of(obj, scene) if p.role != "SHADING_SURFACE" or p.shading_type == "Space" else None
        return constructions.inherited_key(scene, space, keys)
    if p.role == "SHADING_SURFACE" and p.shading_type != "Space":
        return f"({p.shading_type} shading)"
    space = space_of(obj, scene)
    return _space_key(space, scene, mode) if space else UNASSIGNED_KEY


def _space_key(space, scene, mode: str) -> str:
    value = getattr(space.openstudio, _SPACE_ATTR[mode])
    if not value and mode == "SPACE_TYPE":  # spaces without one use the building's
        value = scene.openstudio.building_space_type
    return _name_key(value)


def space_face_keys(obj, scene, mode: str) -> List[str]:
    from . import space_mesh as sm

    n = sm.face_count(obj)
    if mode in NAME_MODES:
        return [_space_key(obj, scene, mode)] * n
    if mode == "NORMAL_ORIENTATION":
        return [INWARD_KEY if inward else OUTWARD_KEY for inward in inward_faces(obj)]
    infos = sm.face_infos(obj, scene)
    if mode == "CONSTRUCTION":
        from . import constructions

        recs = sm.ensure_face_records(obj)
        return [
            r.construction or constructions.inherited_key(scene, obj, constructions.key_for_surface(t, bc))
            for r, (t, bc) in zip(recs, infos)
        ]
    if mode == "SURFACE_TYPE":
        return [t for t, _bc in infos]
    return [bc for _t, bc in infos]


# ---------------------------------------------------------------------------
# Face orientation
# ---------------------------------------------------------------------------


def inward_faces(obj) -> List[bool]:
    """For each face of a space: does its normal point into the space?

    A ray from the face along its normal crosses the space's own faces an odd number
    of times when it starts out going inside. (Blender's own Face Orientation overlay
    shows outward faces transparent since 4.2, so a correct model looked unchanged.)
    """
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree

    from . import geometry as geom
    from . import space_mesh as sm

    faces = sm.world_faces(obj)
    verts, polys = [], []
    for pts in faces:
        polys.append(list(range(len(verts), len(verts) + len(pts))))
        verts.extend(pts)
    if not polys:
        return []
    tree = BVHTree.FromPolygons(verts, polys, epsilon=0.0)
    skew = Vector((1.3e-3, 2.9e-3, 1.7e-3))  # off axis, so rays don't run along edges
    out = []
    for pts in faces:
        n = Vector(geom.polygon_normal_newell(pts))
        if n.length < 0.5:
            out.append(False)
            continue
        d = (n + skew).normalized()
        c = sum((Vector(p) for p in pts), Vector()) / len(pts)
        origin, hits = c + d * 1e-4, 0
        for _ in range(64):
            loc, _nrm, _idx, _dist = tree.ray_cast(origin, d)
            if loc is None:
                break
            hits += 1
            origin = loc + d * 1e-4
        out.append(hits % 2 == 1)
    return out


def sub_surface_orientation(obj, scene) -> str:
    """Key of a window or door: does it face the same way as the wall it is on?"""
    from . import geometry as geom
    from . import osm_io
    from . import space_mesh as sm

    pts = [tuple(v) for v in osm_io.object_world_points(obj)]
    if len(pts) < 3:
        return NOT_CHECKED_KEY
    space = space_of(obj, scene)
    pools = [space] if space is not None else []
    pools += [o for o in scene.objects if sm.is_space_mesh(o) and o is not space]
    tol = max(scene.openstudio.tolerance, 1e-3)
    for sp_obj in pools:
        idx, rev = geom.find_parent_face(pts, sm.world_faces(sp_obj), tol)
        if idx >= 0:
            return INWARD_KEY if rev else OUTWARD_KEY
    return NOT_CHECKED_KEY


# ---------------------------------------------------------------------------
# Painting
# ---------------------------------------------------------------------------


def _set_face_colors(mesh: bpy.types.Mesh, face_colors) -> None:
    """Write one RGBA per face into a corner-domain colour attribute and make it active."""
    attr = mesh.color_attributes.get(COLOR_ATTR)
    if attr is None:
        attr = mesh.color_attributes.new(COLOR_ATTR, "FLOAT_COLOR", "CORNER")
    flat = [0.0] * (len(mesh.loops) * 4)
    for poly, rgba in zip(mesh.polygons, face_colors):
        for li in poly.loop_indices:
            flat[li * 4: li * 4 + 4] = rgba
    attr.data.foreach_set("color", flat)
    mesh.color_attributes.active_color = attr
    mesh.update()


def _set_face_colors_edit(obj, face_colors) -> None:
    """Same as _set_face_colors for a mesh in Edit Mode (through bmesh)."""
    import bmesh

    mesh = obj.data
    bm = bmesh.from_edit_mesh(mesh)
    layer = bm.loops.layers.float_color.get(COLOR_ATTR)
    if layer is None:
        layer = bm.loops.layers.float_color.new(COLOR_ATTR)
    for face, rgba in zip(bm.faces, face_colors):
        for loop in face.loops:
            loop[layer] = rgba
    bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
    attr = mesh.color_attributes.get(COLOR_ATTR)
    if attr is not None:
        mesh.color_attributes.active_color = attr


def _colorable(obj) -> bool:
    if obj.type != "MESH" or obj.openstudio.role in ("NONE", "SURFACE"):
        return False
    # In Edit Mode only spaces are painted (through bmesh); others are single faces
    return obj.mode != "EDIT" or obj.openstudio.role == "SPACE"


def paint_object(obj, scene, mode: str, counts: Dict[str, int] = None) -> None:
    if obj.openstudio.role == "SPACE":
        keys = space_face_keys(obj, scene, mode)
    else:
        keys = [object_key(obj, scene, mode)] * len(obj.data.polygons)
    edit = obj.mode == "EDIT"
    cache: Dict[str, tuple] = {}
    colors = []
    for k in keys:
        if k not in cache:
            cache[k] = color_for(scene, mode, k)
        colors.append(cache[k])
        if counts is not None:
            counts[k] = counts.get(k, 0) + 1
    if edit:
        _set_face_colors_edit(obj, colors)
    else:
        _set_face_colors(obj.data, colors)


def _set_viewport(context, mode: str) -> None:
    screen = getattr(context, "screen", None)
    for area in screen.areas if screen else ():
        if area.type != "VIEW_3D":
            continue
        for space in area.spaces:
            if space.type != "VIEW_3D":
                continue
            space.overlay.show_face_orientation = False  # painted instead (see inward_faces)
            if space.shading.type != "SOLID":
                space.shading.type = "SOLID"
            space.shading.color_type = "VERTEX"
        area.tag_redraw()


def _update_legend(scene, mode: str, counts: Dict[str, int]) -> None:
    sp = scene.openstudio
    with suspended():
        sp.legend.clear()
        for key in sorted(counts, key=lambda k: (k.startswith("("), k.lower())):
            item = sp.legend.add()
            item.name = key
            item.count = counts[key]
            item.color = color_for(scene, mode, key)


def apply_render_mode(context, mode: str) -> int:
    """Colour all OpenStudio objects by ``mode`` and rebuild the legend.

    Spaces in Edit Mode are painted too (and again when they leave Edit Mode).
    Returns the number of objects painted.
    """
    scene = context.scene
    updated = 0
    counts: Dict[str, int] = {}
    for obj in scene.objects:
        if not _colorable(obj):
            continue
        paint_object(obj, scene, mode, counts)
        updated += 1
    _update_legend(scene, mode, counts)
    _set_viewport(context, mode)
    update_window_offsets(scene)
    from . import surface_filter

    surface_filter.refresh(scene)
    return updated


# ---------------------------------------------------------------------------
# Leftover window offsets (v0.4.1)
# ---------------------------------------------------------------------------

OFFSET_MODIFIER = "OS Display Offset"


def update_window_offsets(scene) -> None:
    """Remove the v0.4.1 Displace offset from windows.

    Windows are now drawn over their walls by ``window_overlay`` instead.
    """
    for obj in scene.objects:
        if obj.type == "MESH" and obj.openstudio.role == "SUB_SURFACE":
            mod = obj.modifiers.get(OFFSET_MODIFIER)
            if mod is not None:
                obj.modifiers.remove(mod)



def recolor(context, objs) -> None:
    """Live refresh of some objects (and their children) in the active mode.

    Cheap compared with ``apply_render_mode``; the legend is rebuilt from scratch only
    when a key that is not in it yet appears.
    """
    if is_suspended():
        return
    scene = context.scene
    from . import surface_filter

    surface_filter.refresh(scene, objs)
    mode = scene.openstudio.render_mode
    todo, seen = list(objs), set()
    counts: Dict[str, int] = {}
    while todo:
        obj = todo.pop()
        if obj is None or obj.name in seen:
            continue
        seen.add(obj.name)
        todo.extend(obj.children)
        if _colorable(obj):
            paint_object(obj, scene, mode, counts)
    if any(k not in scene.openstudio.legend for k in counts):
        apply_render_mode(context, mode)


def on_property_change(self, context):
    """Update callback for object properties that drive a render mode."""
    if is_suspended() or context is None:
        return
    obj = self.id_data
    if isinstance(obj, bpy.types.Object):
        recolor(context, [obj])


def on_legend_color_change(self, context):
    """The user edited a legend swatch: store it as an override and repaint."""
    if is_suspended() or context is None:
        return
    scene = context.scene
    sp = scene.openstudio
    okey = override_key(sp.render_mode, self.name)
    ov = sp.color_overrides.get(okey)
    if ov is None:
        ov = sp.color_overrides.add()
        ov.name = okey
    ov.color = self.color
    with suspended():
        for obj in scene.objects:
            if _colorable(obj):
                paint_object(obj, scene, sp.render_mode)


def reset_overrides(context) -> int:
    sp = context.scene.openstudio
    prefix = f"{sp.render_mode}|"
    removed = 0
    for i in reversed(range(len(sp.color_overrides))):
        if sp.color_overrides[i].name.startswith(prefix):
            sp.color_overrides.remove(i)
            removed += 1
    apply_render_mode(context, sp.render_mode)
    return removed


# ---------------------------------------------------------------------------
# Edit Mode exit handler
# ---------------------------------------------------------------------------

_editing: set = set()


@persistent
def on_depsgraph_update(scene, depsgraph=None):
    """Recolour Space meshes when they leave Edit Mode (new faces need colours)."""
    global _editing
    if is_suspended():
        return
    ctx = bpy.context
    try:
        now = {o.name for o in getattr(ctx, "objects_in_mode", []) or [] if o.openstudio.role == "SPACE"}
    except Exception:
        return
    left = _editing - now
    _editing = now
    if left:
        objs = [scene.objects.get(n) for n in left]
        recolor(ctx, [o for o in objs if o is not None])


def register():
    if on_depsgraph_update not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(on_depsgraph_update)


def unregister():
    if on_depsgraph_update in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(on_depsgraph_update)
