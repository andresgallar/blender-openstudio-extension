"""Viewport material coloring for OpenStudio render modes."""

import hashlib
from typing import Tuple

import bpy

SURFACE_TYPE_COLORS = {
    "Wall": (0.88, 0.80, 0.42, 1.0),
    "Floor": (0.50, 0.50, 0.52, 1.0),
    "RoofCeiling": (0.68, 0.25, 0.22, 1.0),
    "FixedWindow": (0.35, 0.72, 0.92, 0.55),
    "OperableWindow": (0.28, 0.65, 0.95, 0.55),
    "Skylight": (0.55, 0.85, 0.95, 0.55),
    "Door": (0.55, 0.32, 0.16, 1.0),
    "GlassDoor": (0.40, 0.75, 0.85, 0.65),
    "OverheadDoor": (0.45, 0.35, 0.28, 1.0),
    "Shading": (0.56, 0.38, 0.68, 0.85),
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


def _color_from_key(key: str) -> Tuple[float, float, float, float]:
    """Generate a deterministic, readable RGBA color from any identifier string."""
    if not key:
        return (0.65, 0.65, 0.65, 1.0)
    digest = hashlib.md5(key.encode("utf-8")).digest()
    r = 0.25 + (digest[0] / 255.0) * 0.65
    g = 0.25 + (digest[1] / 255.0) * 0.65
    b = 0.25 + (digest[2] / 255.0) * 0.65
    return (r, g, b, 1.0)


COLOR_ATTR = "os_color"
UNASSIGNED = (0.55, 0.55, 0.55, 1.0)


def _set_face_colors(mesh: bpy.types.Mesh, face_colors) -> None:
    """Write one RGBA per face into a corner-domain color attribute and make it active."""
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


def _space_of(obj, scene):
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


def _key_color(key: str):
    return _color_from_key(key) if key else UNASSIGNED


def _object_color(obj, scene, mode: str):
    """Single color for non-space objects (sub-surfaces, shading, partitions)."""
    p = obj.openstudio
    if mode == "SURFACE_TYPE":
        if p.role == "SUB_SURFACE":
            return SURFACE_TYPE_COLORS.get(p.sub_surface_type, SURFACE_TYPE_COLORS["FixedWindow"])
        if p.role == "SHADING_SURFACE":
            return SURFACE_TYPE_COLORS["Shading"]
        return SURFACE_TYPE_COLORS["InteriorPartition"]
    if mode == "BOUNDARY_CONDITION":
        if p.role == "SHADING_SURFACE":
            return SURFACE_TYPE_COLORS["Shading"]
        if p.role == "SUB_SURFACE":
            return SURFACE_TYPE_COLORS.get(p.sub_surface_type, SURFACE_TYPE_COLORS["FixedWindow"])
        return SURFACE_TYPE_COLORS["InteriorPartition"]
    if mode == "CONSTRUCTION":
        return _key_color(p.construction_name)
    space = _space_of(obj, scene)
    if space is None:
        return UNASSIGNED
    sp = space.openstudio
    key = {"THERMAL_ZONE": sp.thermal_zone, "SPACE_TYPE": sp.space_type, "BUILDING_STORY": sp.building_story}.get(mode, "")
    return _key_color(key)


def _space_face_colors(obj, scene, mode: str):
    from . import space_mesh as sm

    n = len(obj.data.polygons)
    p = obj.openstudio
    if mode in ("THERMAL_ZONE", "SPACE_TYPE", "BUILDING_STORY"):
        key = {"THERMAL_ZONE": p.thermal_zone, "SPACE_TYPE": p.space_type, "BUILDING_STORY": p.building_story}[mode]
        return [_key_color(key)] * n
    if mode == "CONSTRUCTION":
        recs = sm.ensure_face_records(obj)
        return [_key_color(r.construction) for r in recs]
    infos = sm.face_infos(obj, scene)
    if mode == "SURFACE_TYPE":
        return [SURFACE_TYPE_COLORS.get(t, (0.8, 0.8, 0.8, 1.0)) for t, _bc in infos]
    return [BOUNDARY_COLORS.get(bc, (0.7, 0.7, 0.7, 1.0)) for _t, bc in infos]


def apply_render_mode(context, mode: str) -> int:
    """Color OpenStudio objects by ``mode`` using a per-face color attribute.

    User materials are left untouched; the viewport shows the attribute in Solid mode.
    Objects in Edit Mode are skipped (they are recolored on the next call).
    """
    scene = context.scene
    updated = 0
    if mode != "NORMAL_ORIENTATION":
        for obj in scene.objects:
            if obj.type != "MESH" or obj.openstudio.role in ("NONE", "SURFACE") or obj.mode == "EDIT":
                continue
            if obj.openstudio.role == "SPACE":
                colors = _space_face_colors(obj, scene, mode)
            else:
                colors = [_object_color(obj, scene, mode)] * len(obj.data.polygons)
            _set_face_colors(obj.data, colors)
            updated += 1

    screen = getattr(context, "screen", None)
    for area in screen.areas if screen else ():
        if area.type != "VIEW_3D":
            continue
        for space in area.spaces:
            if space.type != "VIEW_3D":
                continue
            space.overlay.show_face_orientation = mode == "NORMAL_ORIENTATION"
            if mode != "NORMAL_ORIENTATION":
                if space.shading.type not in ("SOLID",):
                    space.shading.type = "SOLID"
                space.shading.color_type = "VERTEX"
        area.tag_redraw()
    return updated
