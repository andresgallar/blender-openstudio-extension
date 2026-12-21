"""Inspection tools: visibility filters, validation issue list, Surface Search, model summary."""

import json
import re
from typing import Dict, List, Optional, Tuple

import bmesh
import bpy
from mathutils import Vector

from . import geometry as geom
from . import materials
from . import space_mesh as sm

WINDOW_TYPES = {"FixedWindow", "OperableWindow", "GlassDoor"}
SKYLIGHT_TYPES = {"Skylight", "TubularDaylightDome"}


# ---------------------------------------------------------------------------
# Show / hide filters
# ---------------------------------------------------------------------------

_CATEGORY = {
    "SPACE": "show_spaces",
    "SUB_SURFACE": "show_sub_surfaces",
    "SHADING_SURFACE": "show_shading",
    "SHADING_GROUP": "show_shading",
    "INTERIOR_PARTITION": "show_partitions",
    "INTERIOR_PARTITION_GROUP": "show_partitions",
}


def is_visible_by_filters(obj, scene) -> bool:
    sp = scene.openstudio
    flag = _CATEGORY.get(obj.openstudio.role)
    if flag is None:
        return True
    if not getattr(sp, flag):
        return False
    if obj.openstudio.role == "SUB_SURFACE":
        on_roof = obj.openstudio.sub_surface_type in SKYLIGHT_TYPES
        if not (sp.show_roofs if on_roof else sp.show_ext_walls):
            return False
    if sp.isolated_spaces:
        space = materials.space_of(obj, scene)
        if space is None or space.name not in sp.isolated_spaces.split("\n"):
            return False
    if sp.story_filter:
        p = obj.openstudio
        if p.role in ("SHADING_SURFACE", "SHADING_GROUP") and p.shading_type != "Space":
            return True  # site / building shading belongs to no story
        space = materials.space_of(obj, scene)
        return space is not None and space.openstudio.building_story == sp.story_filter
    return True


def apply_filters(context) -> Tuple[int, int]:
    """Hide/show OpenStudio objects per the scene filters. Returns (shown, hidden)."""
    scene = context.scene
    shown = hidden = 0
    layer = context.view_layer
    for obj in scene.objects:
        if obj.openstudio.role in ("NONE", "SURFACE"):
            continue
        if layer.objects.get(obj.name) is None:
            continue
        visible = is_visible_by_filters(obj, scene)
        if obj.hide_get() == visible:
            obj.hide_set(not visible)
        if visible:
            shown += 1
        else:
            hidden += 1
    return shown, hidden


# ---------------------------------------------------------------------------
# Validation issue list
# ---------------------------------------------------------------------------


def record_issues(scene, issues: List[Tuple[str, str, int]]) -> None:
    sp = scene.openstudio
    sp.issues.clear()
    for name, msg, face in issues:
        item = sp.issues.add()
        item.object_name = name
        item.name = msg
        item.face = face
        lower = msg.lower()
        item.severity = "WARNING" if ("Non-planar" in msg or "match" in lower or "thermal zone" in lower) else "ERROR"


def select_issue(context, index: int) -> bool:
    """Select (and make active) the object of issue ``index``; select its face if any."""
    sp = context.scene.openstudio
    if not (0 <= index < len(sp.issues)):
        return False
    issue = sp.issues[index]
    obj = context.scene.objects.get(issue.object_name)
    if obj is None:
        return False
    if obj.hide_get():
        obj.hide_set(False)
    if obj.mode == "EDIT":
        bm = bmesh.from_edit_mesh(obj.data)
        bm.faces.ensure_lookup_table()
        for f in bm.faces:
            f.select_set(False)
        if 0 <= issue.face < len(bm.faces):
            bm.faces[issue.face].select_set(True)
            bm.faces.active = bm.faces[issue.face]
        bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
        return True
    for o in context.view_layer.objects:
        if o.select_get():
            o.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj
    if obj.type == "MESH" and issue.face >= 0:
        for poly in obj.data.polygons:
            poly.select = poly.index == issue.face
    return True


# ---------------------------------------------------------------------------
# Surface Search
# ---------------------------------------------------------------------------


def _contains(value: str, needle: str) -> bool:
    return not needle or needle.lower() in (value or "").lower()


def search(
    context,
    kind: str = "SURFACE",
    surface_type: str = "ANY",
    boundary: str = "ANY",
    sub_surface_type: str = "ANY",
    construction: str = "",
    space: str = "",
    story: str = "",
    zone: str = "",
    orientation: str = "ANY",
) -> Dict[str, object]:
    """Select every OpenStudio surface (or sub-surface / shading / partition) matching all
    the given criteria. Text criteria match by case-insensitive substring; for
    construction, "(inherited)" matches faces without an explicit construction.

    Faces of Space meshes are selected per polygon (object mode); the caller may enter
    Edit Mode to show them. Returns {"objects": [...], "faces": n, "area": m2}.
    """
    scene = context.scene
    sp = scene.openstudio
    matched_objs: List[bpy.types.Object] = []
    n_faces = 0
    area = 0.0

    def space_ok(space_obj) -> bool:
        if space_obj is None:
            return not (space or story or zone)
        p = space_obj.openstudio
        return (
            _contains(p.os_name or space_obj.name, space)
            and (not story or p.building_story == story)
            and (not zone or p.thermal_zone == zone)
        )

    def cons_ok(name: str) -> bool:
        if construction == materials.INHERITED_KEY:
            return not name
        return _contains(name, construction)

    def orient_ok(pts) -> bool:
        if orientation == "ANY":
            return True
        n = geom.polygon_normal_newell(pts)
        return abs(n[2]) < 0.5 and geom.orientation_of(n, sp.north_axis) == orientation

    if kind == "SURFACE":
        for obj in scene.objects:
            if not sm.is_space_mesh(obj) or obj.mode == "EDIT":
                continue
            hit = False
            if space_ok(obj):
                recs = sm.ensure_face_records(obj)
                infos = sm.face_infos(obj, scene)
                faces = sm.world_faces(obj)
                for poly, rec, (st, bc), pts in zip(obj.data.polygons, recs, infos, faces):
                    ok = (
                        (surface_type == "ANY" or st == surface_type)
                        and (boundary == "ANY" or bc == boundary)
                        and cons_ok(rec.construction)
                        and orient_ok(pts)
                    )
                    poly.select = ok
                    if ok:
                        hit = True
                        n_faces += 1
                        area += geom.polygon_area(pts)
            else:
                for poly in obj.data.polygons:
                    poly.select = False
            if hit:
                matched_objs.append(obj)
    else:
        role = {"SUB_SURFACE": "SUB_SURFACE", "SHADING": "SHADING_SURFACE", "PARTITION": "INTERIOR_PARTITION"}[kind]
        for obj in scene.objects:
            p = obj.openstudio
            if obj.type != "MESH" or p.role != role:
                continue
            if kind == "SUB_SURFACE" and sub_surface_type != "ANY" and p.sub_surface_type != sub_surface_type:
                continue
            if not cons_ok(p.construction_name):
                continue
            if not space_ok(materials.space_of(obj, scene)):
                continue
            pts = [tuple(obj.matrix_world @ obj.data.vertices[i].co) for i in obj.data.polygons[0].vertices] if obj.data.polygons else []
            if len(pts) < 3 or not orient_ok(pts):
                continue
            matched_objs.append(obj)
            n_faces += 1
            area += geom.polygon_area(pts)

    for o in context.view_layer.objects:
        if o.select_get():
            o.select_set(False)
    for o in matched_objs:
        if o.hide_get():
            o.hide_set(False)
        o.select_set(True)
    if matched_objs:
        context.view_layer.objects.active = matched_objs[0]
    return {"objects": matched_objs, "faces": n_faces, "area": area}


# ---------------------------------------------------------------------------
# Model summary
# ---------------------------------------------------------------------------


def compute_summary(scene) -> Dict[str, object]:
    """Areas and ratios of the Blender model (no SDK needed).

    Floor area counts floors of spaces that are part of the total floor area, times
    the zone multiplier. Window-to-wall ratios use exterior (Outdoors) walls.
    """
    sp = scene.openstudio
    north = sp.north_axis
    out = {
        "spaces": 0,
        "zones": set(),
        "stories": {},
        "story_z": {},
        "floor_area": 0.0,
        "volume": 0.0,
        "roof_area": 0.0,
        "skylight_area": 0.0,
        "ext_wall": {o: 0.0 for o in geom.ORIENTATIONS},
        "window": {o: 0.0 for o in geom.ORIENTATIONS},
        "door_area": 0.0,
        "open_spaces": 0,
    }
    for obj in scene.objects:
        if not sm.is_space_mesh(obj) or obj.mode == "EDIT":
            continue
        p = obj.openstudio
        mult = max(1, p.floor_multiplier)
        out["spaces"] += 1
        if p.thermal_zone:
            out["zones"].add(p.thermal_zone)
        faces = sm.world_faces(obj)
        infos = sm.face_infos(obj, scene)
        vol = geom.signed_volume(faces)
        if vol > 0:
            out["volume"] += vol * mult
        else:
            out["open_spaces"] += 1
        floor = 0.0
        for pts, (st, bc) in zip(faces, infos):
            a = geom.polygon_area(pts)
            if st == "Floor":
                floor += a
            elif st == "RoofCeiling" and bc == "Outdoors":
                out["roof_area"] += a * mult
            elif st == "Wall" and bc == "Outdoors":
                o = geom.orientation_of(geom.polygon_normal_newell(pts), north)
                out["ext_wall"][o] += a * mult
        if p.part_of_total_floor_area:
            out["floor_area"] += floor * mult
        story = p.building_story or materials.UNASSIGNED_KEY
        out["stories"][story] = out["stories"].get(story, 0.0) + floor * mult
        z = min((obj.matrix_world @ Vector(c)).z for c in obj.bound_box)
        out["story_z"][story] = min(out["story_z"].get(story, z), z)

    for obj in scene.objects:
        p = obj.openstudio
        if obj.type != "MESH" or p.role != "SUB_SURFACE" or not obj.data.polygons:
            continue
        space = materials.space_of(obj, scene)
        mult = max(1, space.openstudio.floor_multiplier) if space else 1
        pts = [tuple(obj.matrix_world @ obj.data.vertices[i].co) for i in obj.data.polygons[0].vertices]
        a = geom.polygon_area(pts) * mult
        n = geom.polygon_normal_newell(pts)
        if p.sub_surface_type in SKYLIGHT_TYPES or n[2] > 0.5:
            out["skylight_area"] += a
        elif p.sub_surface_type in WINDOW_TYPES:
            out["window"][geom.orientation_of(n, north)] += a
        else:
            out["door_area"] += a

    wall_total = sum(out["ext_wall"].values())
    win_total = sum(out["window"].values())
    out["wwr"] = {o: (out["window"][o] / out["ext_wall"][o] if out["ext_wall"][o] > 0 else 0.0) for o in geom.ORIENTATIONS}
    out["wwr_total"] = win_total / wall_total if wall_total > 0 else 0.0
    out["ext_wall_area"] = wall_total
    out["window_area"] = win_total
    out["skylight_ratio"] = out["skylight_area"] / out["roof_area"] if out["roof_area"] > 0 else 0.0
    out["zones"] = len(out["zones"])
    return out


def _natural(name: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def story_order(data) -> List[str]:
    """Story names of a summary from the lowest floor up ("Story 2" before "Story 10")."""
    z = data.get("story_z", {})
    return sorted(data["stories"], key=lambda n: (round(z.get(n, 0.0), 1), _natural(n)))


def refresh_summary(scene) -> Dict[str, object]:
    data = compute_summary(scene)
    scene.openstudio.summary_json = json.dumps(data)
    return data


def cached_summary(scene) -> Optional[Dict[str, object]]:
    raw = scene.openstudio.summary_json
    return json.loads(raw) if raw else None


def fmt(scene, category: str, value: float) -> str:
    """Format a value in the scene's unit system (Metric or Imperial)."""
    system = scene.unit_settings.system
    if system == "NONE":
        system = "METRIC"
    try:
        return bpy.utils.units.to_string(system, category, value, precision=1)
    except Exception:
        return f"{value:.1f}"
