"""High-level modeling, validation, and surface matching operations."""

import math
from typing import Dict, List, Tuple

import bmesh
import bpy
from mathutils import Matrix

from . import geometry as geom
from . import materials
from . import osm_io
from . import sdk
from . import space_mesh as sm


def _prepare_space_bmesh(src_obj: bpy.types.Object, merge_coplanar: bool, tolerance: float):
    """World-space bmesh of ``src_obj`` with welded vertices and outward normals.

    Returns (bm, warnings). The caller frees ``bm``.
    """
    warnings: List[str] = []
    bm = bmesh.new()
    bm.from_mesh(src_obj.data)
    bm.transform(src_obj.matrix_world)

    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=min(tolerance, 1e-3))
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")
    if merge_coplanar:
        # Merge triangulated / split coplanar faces back into single surfaces and
        # drop redundant collinear vertices.
        bmesh.ops.dissolve_limit(
            bm, angle_limit=math.radians(0.5), verts=list(bm.verts), edges=list(bm.edges)
        )

    open_edges = sum(1 for e in bm.edges if not e.is_manifold)
    if open_edges:
        warnings.append(
            f"Mesh is not closed ({open_edges} open or non-manifold edge(s)); "
            "surface orientation may be wrong."
        )

    # Consistent outward normals per connected shell (correct for concave shapes,
    # unlike a centroid test).
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    faces = [[tuple(v.co) for v in f.verts] for f in bm.faces]
    if geom.signed_volume(faces) < 0.0:
        bmesh.ops.reverse_faces(bm, faces=list(bm.faces))

    bm.faces.index_update()
    for f in bm.faces:
        pts = [tuple(v.co) for v in f.verts]
        if not geom.is_planar(pts, tolerance):
            warnings.append(f"Face {f.index} is not planar within {tolerance} m.")
    return bm, warnings


def _spaces_collection(scene) -> bpy.types.Collection:
    root_col = osm_io.ensure_root_collection(scene)
    return osm_io._get_or_create_collection("OS_Spaces", root_col)


def _unique_space_name(scene, base: str) -> str:
    taken = {o.openstudio.os_name for o in scene.objects if o.openstudio.role == "SPACE"}
    if base not in taken:
        return base
    i = 2
    while f"{base} {i}" in taken:
        i += 1
    return f"{base} {i}"


def space_from_world_faces(context, name: str, faces_world, origin=None) -> bpy.types.Object:
    """Create a Space mesh from outward-wound world-space polygons.

    The space origin defaults to the lowest point under the footprint centroid.
    Surface type and boundary condition stay on Auto, so they follow edits.
    """
    scene = context.scene
    pts = [p for f in faces_world for p in f]
    if origin is None:
        c = geom.polygon_centroid(pts)
        origin = (c[0], c[1], min(p[2] for p in pts))
    world = Matrix.Translation(origin)
    faces_local = [[(p[0] - origin[0], p[1] - origin[1], p[2] - origin[2]) for p in f] for f in faces_world]
    obj, _kept = sm.build_space_object(name, faces_local, _spaces_collection(scene), world)
    return obj


def create_space_from_mesh(
    context,
    src_obj: bpy.types.Object,
    space_name: str = "",
    merge_coplanar: bool = True,
) -> Dict[str, object]:
    """Convert a closed mesh object into an OpenStudio Space mesh.

    Returns {"surfaces": n, "warnings": [...], "object": space_obj}.
    """
    if src_obj.type != "MESH":
        raise ValueError("Selected object must be a mesh.")
    scene = context.scene
    s_props = scene.openstudio
    name = _unique_space_name(scene, space_name.strip() or src_obj.name)

    bm, warnings = _prepare_space_bmesh(src_obj, merge_coplanar, s_props.tolerance)
    try:
        face_pts = [[tuple(v.co) for v in f.verts] for f in bm.faces]
    finally:
        bm.free()
    if not face_pts:
        raise ValueError("Mesh has no faces.")

    obj = space_from_world_faces(context, name, face_pts, origin=tuple(src_obj.matrix_world.to_translation()))
    src_obj.hide_set(True)
    context.view_layer.update()
    materials.apply_render_mode(context, s_props.render_mode)
    return {"surfaces": len(obj.data.polygons), "warnings": warnings, "object": obj}


def create_spaces_from_diagram(
    context,
    objects,
    floor_height: float = 3.0,
    num_floors: int = 1,
    story_prefix: str = "Story",
    zone_per_space: bool = True,
    match: bool = True,
) -> Dict[str, object]:
    """Extrude flat (horizontal) faces into one Space per face per floor.

    Each floor gets a Building Story named ``"<story_prefix> <n>"``; floor n starts
    at the diagram face's height + (n-1) * floor_height.
    """
    with materials.suspended():
        return _create_spaces_from_diagram(context, objects, floor_height, num_floors, story_prefix, zone_per_space, match)


def _create_spaces_from_diagram(context, objects, floor_height, num_floors, story_prefix, zone_per_space, match):
    scene = context.scene
    warnings: List[str] = []
    created: List[bpy.types.Object] = []
    for src in objects:
        if src.type != "MESH" or src.openstudio.role != "NONE":
            continue
        mw = src.matrix_world
        co = [mw @ v.co for v in src.data.vertices]
        flat = 0
        for fi, poly in enumerate(src.data.polygons):
            pts = [tuple(co[i]) for i in poly.vertices]
            n = geom.polygon_normal_newell(pts)
            if abs(n[2]) < 0.99:
                continue
            if not geom.is_planar(pts, scene.openstudio.tolerance):
                warnings.append(f"{src.name} face {fi}: not flat, skipped.")
                continue
            flat += 1
            z0 = sum(p[2] for p in pts) / len(pts)
            foot = [(p[0], p[1]) for p in pts]
            for k in range(num_floors):
                faces = geom.extrude_footprint(foot, z0 + k * floor_height, floor_height)
                base = f"{src.name} {k + 1}" if len(src.data.polygons) == 1 else f"{src.name} {k + 1}-{flat}"
                obj = space_from_world_faces(context, _unique_space_name(scene, base), faces)
                story = f"{story_prefix} {k + 1}"
                obj.openstudio.building_story = story
                osm_io.registry_add(scene, "building_stories", story)
                if zone_per_space:
                    zone = f"Thermal Zone: {obj.openstudio.os_name}"
                    obj.openstudio.thermal_zone = zone
                    osm_io.registry_add(scene, "thermal_zones", zone)
                created.append(obj)
        if flat == 0:
            warnings.append(f"{src.name}: no horizontal faces found.")
        else:
            src.hide_set(True)

    context.view_layer.update()
    matched = match_surfaces_in_scene(context)["matched_pairs"] if (match and created) else 0
    materials.apply_render_mode(context, scene.openstudio.render_mode)
    return {"spaces": created, "matched_pairs": matched, "warnings": warnings}


def set_space_attributes(context, spaces, values: Dict[str, object]) -> int:
    """Assign attributes (keys: thermal_zone, building_story, space_type,
    construction_set, floor_multiplier, part_of_total_floor_area) to Space objects."""
    registry = {
        "thermal_zone": "thermal_zones",
        "building_story": "building_stories",
        "space_type": "space_types",
        "construction_set": "construction_sets",
    }
    n = 0
    with materials.suspended():
        n = _set_space_attributes(context, spaces, values, registry)
    materials.apply_render_mode(context, context.scene.openstudio.render_mode)
    return n


def _set_space_attributes(context, spaces, values, registry) -> int:
    n = 0
    for obj in spaces:
        if obj.openstudio.role != "SPACE":
            continue
        for key, value in values.items():
            setattr(obj.openstudio, key, value)
            if key in registry and value:
                osm_io.registry_add(context.scene, registry[key], value)
        n += 1
    return n


def zone_per_space(context, spaces, only_unassigned: bool = True) -> int:
    n = 0
    for obj in spaces:
        if obj.openstudio.role != "SPACE":
            continue
        if only_unassigned and obj.openstudio.thermal_zone:
            continue
        zone = f"Thermal Zone: {obj.openstudio.os_name or obj.name}"
        obj.openstudio.thermal_zone = zone
        osm_io.registry_add(context.scene, "thermal_zones", zone)
        n += 1
    materials.apply_render_mode(context, context.scene.openstudio.render_mode)
    return n


def set_face_values(context, obj, surface_type: str = None, boundary: str = None, construction: str = None) -> int:
    """Set type / boundary / construction on the selected faces of a Space mesh
    (all faces when none is selected). Returns the number of faces changed."""
    recs = sm.ensure_face_records(obj)
    with sm.FaceData(obj) as fd:
        idx = [i for i, sel in enumerate(fd.selected) if sel] or list(range(len(fd)))
        for i in idx:
            if surface_type is not None:
                fd.values[sm.ATTR_TYPE][i] = sm.type_index(surface_type)
            if boundary is not None:
                fd.values[sm.ATTR_BC][i] = sm.bc_index(boundary)
                if boundary != "Surface":
                    recs[i].adjacent = ""
            if construction is not None:
                recs[i].construction = construction
    if construction:
        osm_io.registry_add(context.scene, "constructions", construction)
    if obj.mode != "EDIT":
        materials.apply_render_mode(context, context.scene.openstudio.render_mode)
    return len(idx)


_SPACE_ATTRS = ("os_sid", "os_type", "os_bc")


def _forget_space_data(obj) -> None:
    """Drop what an object inherited from a space it was split or duplicated from.

    A face separated from a space mesh (Edit Mode > P) keeps the space's role, name,
    handle, surface records and face attributes; tagging it as a window or shading
    surface must not leave it pointing at the space's model objects.
    """
    p = obj.openstudio
    if p.role != "SPACE" and not len(p.surfaces):
        return
    with materials.suspended():  # no repaint of a half-cleared space
        p.surfaces.clear()
        p.os_handle = ""
        p.os_name = ""
        p.thermal_zone = p.building_story = p.space_type = ""
    for name in _SPACE_ATTRS:
        attr = obj.data.attributes.get(name)
        if attr is not None:
            obj.data.attributes.remove(attr)


def convert_selected_to_subsurface(
    context,
    sub_surface_type: str = "FixedWindow",
    obj=None,
    repaint: bool = True,
) -> bpy.types.Object:
    """Tag a mesh object (default: the active one) as an OpenStudio SubSurface.

    The parent surface is found on export: the space face the window lies on.
    """
    obj = obj if obj is not None else context.active_object
    if obj is None or obj.type != "MESH":
        raise ValueError("Select a planar mesh object to convert to a sub-surface.")
    _forget_space_data(obj)
    p = obj.openstudio
    p.role = "SUB_SURFACE"
    p.os_name = p.os_name or obj.name
    p.sub_surface_type = sub_surface_type
    pts = [tuple(v) for v in osm_io.object_world_points(obj)]
    for space in [o for o in context.scene.objects if sm.is_space_mesh(o)]:
        idx, _rev = geom.find_parent_face(pts, sm.world_faces(space), max(context.scene.openstudio.tolerance, 1e-3))
        if idx >= 0:
            mw = obj.matrix_world.copy()
            obj.parent = space
            obj.matrix_parent_inverse = space.matrix_world.inverted()
            obj.matrix_world = mw
            p.space_name = space.openstudio.os_name
            break
    if repaint:
        materials.apply_render_mode(context, context.scene.openstudio.render_mode)
    return obj


def convert_selected_to_shading(
    context,
    shading_type: str = "Building",
    obj=None,
    repaint: bool = True,
) -> bpy.types.Object:
    """Tag a mesh object (default: the active one) as an OpenStudio ShadingSurface."""
    obj = obj if obj is not None else context.active_object
    if obj is None or obj.type != "MESH":
        raise ValueError("Select a mesh object to convert to a shading surface.")
    _forget_space_data(obj)
    p = obj.openstudio
    p.role = "SHADING_SURFACE"
    p.os_name = p.os_name or obj.name
    p.shading_type = shading_type
    if repaint:
        materials.apply_render_mode(context, context.scene.openstudio.render_mode)
    return obj


def validate_scene_geometry(context) -> List[Tuple[str, str, int]]:
    """Check spaces (enclosure, planarity, degenerate faces) and sub-surfaces (parent face).

    Returns (object name, message, face index or -1) tuples.
    """
    sp = context.scene.openstudio
    tol = sp.tolerance
    if context.mode != "OBJECT" and context.active_object is not None:
        bpy.ops.object.mode_set(mode="OBJECT")
    context.view_layer.update()
    issues: List[Tuple[str, str]] = []
    all_faces = []
    for obj in context.scene.objects:
        role = obj.openstudio.role
        if obj.type != "MESH":
            continue
        if role == "SPACE":
            faces = sm.world_faces(obj)
            all_faces.extend(faces)
            if not faces:
                issues.append((obj.name, "Space has no faces.", -1))
                continue
            open_edges = _open_edge_count(obj)
            if open_edges:
                issues.append((obj.name, f"Space is not enclosed ({open_edges} open edge(s)).", -1))
            if geom.signed_volume(faces) < 0:
                issues.append((obj.name, "Faces point inward (negative volume); use Flip Normals.", -1))
            if not obj.openstudio.thermal_zone:
                issues.append((obj.name, "No thermal zone: not simulated. Use New Thermal Zone per Space.", -1))
            for fi, pts in enumerate(faces):
                for msg in geom.validate_surface_vertices(pts, tolerance=tol):
                    issues.append((obj.name, f"face {fi}: {msg}", fi))
        elif role == "SURFACE":
            issues.append((obj.name, "Legacy single-face surface (v0.2); convert with New Space from Mesh.", -1))
        elif role in {"SUB_SURFACE", "SHADING_SURFACE", "INTERIOR_PARTITION"}:
            if not obj.data.polygons:
                issues.append((obj.name, "Mesh has no faces.", -1))
                continue
            if len(obj.data.polygons) > 1:
                issues.append((obj.name, f"Expected 1 polygon, found {len(obj.data.polygons)}.", -1))
            pts = [tuple(v) for v in osm_io.object_world_points(obj)]
            for msg in geom.validate_surface_vertices(pts, tolerance=tol):
                issues.append((obj.name, msg, -1))
    for obj in context.scene.objects:
        if obj.type == "MESH" and obj.openstudio.role == "SUB_SURFACE":
            pts = [tuple(v) for v in osm_io.object_world_points(obj)]
            if len(pts) >= 3 and geom.find_parent_face(pts, all_faces, max(tol, 1e-3))[0] < 0:
                issues.append((obj.name, "Sub-surface is not on any space face.", -1))
    from . import matching

    issues.extend(matching.check(context.scene))
    sp.last_validation_issues = len(issues)
    return issues


def _open_edge_count(obj) -> int:
    """Edges of the space's shell that don't have exactly one other face on the other side.

    An edge that runs past a corner of the neighbouring faces (a T-junction: e.g. a
    floor edge along two wall pieces) is split at those corners first, so a closed
    room whose walls were split by its neighbours counts as closed.
    """
    me = obj.data
    counts: Dict[Tuple[int, int], int] = {}
    for poly in me.polygons:
        for a, b in poly.edge_keys:
            counts[(a, b)] = counts.get((a, b), 0) + 1
    if all(c == 2 for c in counts.values()):
        return 0
    verts = [v.co for v in me.vertices]
    open_ids = {i for k, c in counts.items() if c != 2 for i in k}
    split: Dict[Tuple[int, int], int] = {}
    for (a, b), n in counts.items():
        pa, pb = verts[a], verts[b]
        d = pb - pa
        length2 = d.length_squared
        stops = [(0.0, a), (1.0, b)]
        if n != 2 and length2 > 0.0:
            for i in open_ids:
                if i == a or i == b:
                    continue
                t = (verts[i] - pa).dot(d) / length2
                if 1e-6 < t < 1.0 - 1e-6 and ((pa + d * t) - verts[i]).length < T_JUNCTION_TOL:
                    stops.append((t, i))
        stops.sort()
        for (_t1, i), (_t2, j) in zip(stops, stops[1:]):
            key = (i, j) if i < j else (j, i)
            split[key] = split.get(key, 0) + n  # each piece is shared by the edge's faces
    return sum(1 for c in split.values() if c != 2)


T_JUNCTION_TOL = 1e-3  # m: a corner this close to an edge splits it


def match_surfaces_in_scene(context, spaces=None) -> Dict[str, int]:
    """Pair coincident, opposite faces of different Space meshes and set them to Surface.

    Only identical faces match; use Intersect & Match (SDK) to split partially
    overlapping faces first.
    """
    scene = context.scene
    tol = scene.openstudio.tolerance
    if context.mode != "OBJECT" and context.active_object is not None:
        bpy.ops.object.mode_set(mode="OBJECT")
    context.view_layer.update()
    objs = [o for o in (spaces or scene.objects) if sm.is_space_mesh(o)]
    dropped = _drop_stale_matches(scene, objs, tol)
    candidates = []
    recs_by_obj = {}
    for obj in objs:
        recs = sm.ensure_face_records(obj)
        recs_by_obj[obj.name] = recs
        for fi, pts in enumerate(sm.world_faces(obj)):
            if len(pts) < 3:
                continue
            candidates.append(
                (obj, fi, geom.polygon_centroid(pts), geom.polygon_normal_newell(pts), geom.polygon_area(pts))
            )

    pairs = []
    used = set()
    for i in range(len(candidates)):
        obj_a, fa, c_a, n_a, area_a = candidates[i]
        if (obj_a.name, fa) in used:
            continue
        for j in range(i + 1, len(candidates)):
            obj_b, fb, c_b, n_b, area_b = candidates[j]
            if obj_b is obj_a or (obj_b.name, fb) in used:
                continue
            if geom.vec_dot(n_a, n_b) > -0.95:
                continue
            if geom.vec_length(geom.vec_sub(c_a, c_b)) > max(tol * 2.0, 0.05):
                continue
            if abs(area_a - area_b) / max(area_a, area_b, 1e-6) > 0.05:
                continue
            used.add((obj_a.name, fa))
            used.add((obj_b.name, fb))
            pairs.append(((obj_a, fa), (obj_b, fb)))
            break

    updates: Dict[str, List[int]] = {}
    for (obj_a, fa), (obj_b, fb) in pairs:
        ra, rb = recs_by_obj[obj_a.name][fa], recs_by_obj[obj_b.name][fb]
        ra.adjacent = rb.handle or f"{obj_b.name}#{rb.sid}"
        rb.adjacent = ra.handle or f"{obj_a.name}#{ra.sid}"
        updates.setdefault(obj_a.name, []).append(fa)
        updates.setdefault(obj_b.name, []).append(fb)
    surface_bc = sm.bc_index("Surface")
    for obj in objs:
        if obj.name in updates:
            with sm.FaceData(obj) as fd:
                for fi in updates[obj.name]:
                    fd.values[sm.ATTR_BC][fi] = surface_bc

    materials.apply_render_mode(context, scene.openstudio.render_mode)
    rematched = {(o.name, fi) for o, fi in (x for pair in pairs for x in pair)}
    return {"matched_pairs": len(pairs), "dropped": len(dropped - rematched)}


def _drop_stale_matches(scene, objs, tol: float) -> int:
    """Unmatch faces whose matched surface no longer lies on them (a space was moved).

    Both faces go back to an automatic boundary; the pairing that follows matches them
    again if they still coincide with something. Returns the {(space name, face)} unmatched.
    """
    from . import matching

    surface_bc = sm.bc_index("Surface")
    stale = {}
    lookup = matching.Lookup(scene)
    for obj in objs:
        faces = sm.world_faces(obj)
        for fi, rec in enumerate(sm.ensure_face_records(obj)):
            if not rec.adjacent:
                continue
            hit = lookup.partner(obj, fi)
            ok = False
            if hit is not None:
                other, ofi = hit
                opts = sm.world_faces(other)[ofi]
                pts = faces[fi]
                ok = (
                    len(opts) >= 3 and len(pts) >= 3
                    and geom.vec_length(geom.vec_sub(geom.polygon_centroid(opts), geom.polygon_centroid(pts)))
                    <= max(tol * 2.0, 0.05)
                )
            if not ok:
                stale.setdefault(obj.name, set()).add(fi)
                if hit is not None:
                    stale.setdefault(hit[0].name, set()).add(hit[1])
    out = set()
    for name, idxs in stale.items():
        obj = scene.objects.get(name)
        if obj is None:
            continue
        recs = sm.ensure_face_records(obj)
        with sm.FaceData(obj) as fd:
            for fi in idxs:
                if fi < len(recs):
                    recs[fi].adjacent = ""
                    if fd.values[sm.ATTR_BC][fi] == surface_bc:
                        fd.values[sm.ATTR_BC][fi] = 0  # Auto
                    out.add((name, fi))
    return out


def _sdk_round_trip(context, temp_osm_path: str, edit) -> Tuple[Dict[str, int], object]:
    """Export to a temp .osm, call ``edit(model, export_counts)``, re-import in place.

    The scene stays linked to its original .osm, so the next export still preserves
    constructions, loads and HVAC from that file. Returns (import counts, edit result).
    """
    sp = context.scene.openstudio
    linked = sp.osm_filepath
    exported = osm_io.export_osm(context, temp_osm_path, update_scene=False)
    os_mod = sdk.get_openstudio()
    model = osm_io.load_model(temp_osm_path)
    result = edit(model, exported)
    if not model.save(os_mod.path(temp_osm_path), True):
        raise RuntimeError("Failed to save the temporary model.")
    counts = osm_io.import_osm(context, temp_osm_path, replace_existing=True, link_file=False)
    sp.osm_filepath = linked
    return counts, result


def intersect_and_match_via_sdk(context, temp_osm_path: str) -> Dict[str, int]:
    """Run OpenStudio's intersectSurfaces + matchSurfaces on the scene geometry."""
    os_mod = sdk.get_openstudio()

    def edit(model, _exported):
        # The SWIG bindings need an explicit SpaceVector (a Python list raises TypeError).
        spaces = os_mod.model.SpaceVector(list(model.getSpaces()))
        os_mod.model.intersectSurfaces(spaces)
        os_mod.model.matchSurfaces(spaces)

    counts, _ = _sdk_round_trip(context, temp_osm_path, edit)
    return counts


def add_windows_by_wwr(
    context,
    temp_osm_path: str,
    spaces=None,
    wwr: float = 0.4,
    sill_height: float = 0.9,
    replace_existing: bool = True,
    faces=None,
    window_height: float = 0.0,
) -> Dict[str, int]:
    """Add one window per exterior wall at the given window-to-wall ratio (OpenStudio's
    ``Surface.setWindowToWallRatio``). Walls with doors are skipped by the SDK.

    window_height: when > 0, windows have this height and the width that gives the
        ratio, centred on the wall (see ``_fixed_height_window``); 0 lets OpenStudio
        choose (a band across the wall).

    spaces: Space objects to process (default: all).
    faces: optional set of "<space object name>#<face sid>" refs; only those walls get
        windows (other faces in the set, e.g. floors, are ignored).
    """
    os_mod = sdk.get_openstudio()
    names = {o.name for o in spaces} if spaces else None
    if faces is not None:
        names = (names or set()) | {ref.split("#", 1)[0] for ref in faces}

    def edit(model, exported):
        stats = {"windows": 0, "skipped": 0, "not_walls": 0, "capped": 0}
        wanted = None
        if faces is not None:
            wanted = {exported["surface_handles"][r] for r in faces if r in exported["surface_handles"]}
        handles = [h for n, h in exported["space_handles"].items() if names is None or n in names]
        for h in handles:
            space = model.getSpace(os_mod.toUUID(h))
            if not space.is_initialized():
                continue
            for surf in space.get().surfaces():
                if wanted is not None and str(surf.handle()) not in wanted:
                    continue
                if surf.surfaceType() != "Wall" or surf.outsideBoundaryCondition() != "Outdoors":
                    if wanted is not None:
                        stats["not_walls"] += 1
                    continue
                if replace_existing:
                    for sub in surf.subSurfaces():
                        if sub.subSurfaceType() in ("FixedWindow", "OperableWindow", "GlassDoor"):
                            sub.remove()
                if wwr <= 0.0:
                    continue
                if window_height > 0.0:
                    if len(surf.subSurfaces()):  # doors, or windows kept: as OpenStudio does
                        stats["skipped"] += 1
                        continue
                    result = _fixed_height_window(os_mod, model, surf, wwr, sill_height, window_height)
                    if result == "skipped":
                        stats["skipped"] += 1
                    else:
                        stats["windows"] += 1
                        stats["capped"] += result == "capped"
                elif surf.setWindowToWallRatio(wwr, sill_height, True).is_initialized():
                    stats["windows"] += 1
                else:
                    stats["skipped"] += 1
        return stats

    counts, stats = _sdk_round_trip(context, temp_osm_path, edit)
    counts.update(stats)
    return counts


WINDOW_MARGIN = 0.025  # m kept between a window and the edges of its wall


def fixed_height_rect(wall_2d, wwr: float, sill: float, height: float):
    """Window rectangle (x0, z0, x1, z1) on a wall given in 2D (x along the wall, z up).

    The window has ``height`` (less if the wall is too low), starts ``sill`` above the
    bottom of the wall, and is as wide as the ratio needs, centred; capped at the wall
    width. Returns (rect, capped) or (None, False) when no window fits.
    """
    xs = [p[0] for p in wall_2d]
    zs = [p[1] for p in wall_2d]
    x_lo, x_hi, z_lo, z_hi = min(xs), max(xs), min(zs), max(zs)
    area = abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(wall_2d, wall_2d[1:] + wall_2d[:1]))) / 2.0
    z0 = z_lo + sill
    z1 = min(z0 + height, z_hi - WINDOW_MARGIN)
    if z1 - z0 < 0.1 or area <= 0.0:
        return None, False
    width = wwr * area / (z1 - z0)
    room = (x_hi - x_lo) - 2 * WINDOW_MARGIN
    capped = width > room or z1 < z0 + height - 1e-9
    width = min(width, room)
    if width < 0.1:
        return None, False
    mid = (x_lo + x_hi) / 2.0
    rect = (mid - width / 2.0, z0, mid + width / 2.0, z1)
    corners = [(rect[0], rect[1]), (rect[2], rect[1]), (rect[2], rect[3]), (rect[0], rect[3])]
    if not all(_inside_2d(c, wall_2d) for c in corners):  # e.g. under the slope of a gable
        return None, False
    return rect, capped


def _inside_2d(pt, poly) -> bool:
    x, y = pt
    inside = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def _fixed_height_window(os_mod, model, surf, wwr: float, sill: float, height: float) -> str:
    """Add one window of a given height to a vertical wall: "ok", "capped" or "skipped"."""
    n = surf.outwardNormal()
    nx, ny = n.x(), n.y()
    h = (nx * nx + ny * ny) ** 0.5
    if h < 0.99:  # not vertical
        return "skipped"
    right = (-ny / h, nx / h)  # up x normal: to the right, seen from outside
    pts = [(p.x(), p.y(), p.z()) for p in surf.vertices()]
    wall_2d = [(p[0] * right[0] + p[1] * right[1], p[2]) for p in pts]
    rect, capped = fixed_height_rect(wall_2d, wwr, sill, height)
    if rect is None:
        return "skipped"
    # A point of the wall plane, to put the window on it
    d = pts[0][0] * nx / h + pts[0][1] * ny / h

    def at(x, z):
        return os_mod.Point3d(x * right[0] + d * nx / h, x * right[1] + d * ny / h, z)

    x0, z0, x1, z1 = rect
    verts = [at(x0, z1), at(x0, z0), at(x1, z0), at(x1, z1)]  # OpenStudio order: upper left first
    win = os_mod.model.SubSurface(verts, model)
    if win.outwardNormal().dot(n) < 0:
        win.setVertices(list(reversed(verts)))
    if not win.setSurface(surf):
        win.remove()
        return "skipped"
    win.setSubSurfaceType("FixedWindow")
    return "capped" if capped else "ok"


def flip_selected_normals(context) -> int:
    """Reverse winding of selected faces (Edit Mode) or whole selected objects."""
    obj = context.active_object
    if obj is not None and obj.mode == "EDIT" and obj.type == "MESH":
        bm = bmesh.from_edit_mesh(obj.data)
        faces = [f for f in bm.faces if f.select]
        bmesh.ops.reverse_faces(bm, faces=faces)
        bmesh.update_edit_mesh(obj.data)
        return len(faces)
    flipped = 0
    for obj in context.selected_objects:
        if obj.type != "MESH":
            continue
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        bmesh.ops.reverse_faces(bm, faces=bm.faces)
        bm.to_mesh(obj.data)
        bm.free()
        obj.data.update()
        flipped += 1
    return flipped
