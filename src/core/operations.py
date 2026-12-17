"""High-level modeling, validation, surface matching, and CLI simulation operations."""

import os
import subprocess
from typing import Dict, List, Tuple

import bmesh
import bpy

from . import geometry as geom
from . import materials
from . import osm_io
from . import sdk


def create_space_from_mesh(context, src_obj: bpy.types.Object, space_name: str = "") -> Dict[str, int]:
    """Convert a closed mesh object into an OpenStudio Space with individual Surface objects."""
    if src_obj.type != "MESH":
        raise ValueError("Selected object must be a mesh.")

    name = space_name.strip() or src_obj.name
    scene = context.scene

    # Ensure root hierarchy
    root_col = bpy.data.collections.get("OpenStudio_Model")
    if root_col is None:
        root_col = bpy.data.collections.new("OpenStudio_Model")
        scene.collection.children.link(root_col)
    spaces_col = bpy.data.collections.get("OS_Spaces")
    if spaces_col is None:
        spaces_col = bpy.data.collections.new("OS_Spaces")
        root_col.children.link(spaces_col)
    space_col = bpy.data.collections.new(f"OS_Space_{name}")
    spaces_col.children.link(space_col)

    space_empty = bpy.data.objects.new(f"Space_{name}", None)
    space_empty.empty_display_type = "PLAIN_AXES"
    space_empty.empty_display_size = 0.5
    space_empty.location = src_obj.matrix_world.to_translation()
    spaces_col.objects.link(space_empty)
    space_empty.openstudio.role = "SPACE"
    space_empty.openstudio.os_name = name
    space_empty.openstudio.space_name = name

    # Compute centroid in world space for outward winding checks
    world_verts = [src_obj.matrix_world @ v.co for v in src_obj.data.vertices]
    centroid = geom.polygon_centroid([(v.x, v.y, v.z) for v in world_verts])
    origin = space_empty.location

    created = 0
    for idx, poly in enumerate(src_obj.data.polygons):
        pts_world = [src_obj.matrix_world @ src_obj.data.vertices[vi].co for vi in poly.vertices]
        pts_tuples = [(float(v.x), float(v.y), float(v.z)) for v in pts_world]
        pts_tuples = geom.ensure_outward_winding_for_space(pts_tuples, centroid)
        normal = geom.polygon_normal_newell(pts_tuples)
        surf_type = geom.infer_surface_type(normal)

        # Convert to space-local coordinates
        pts_local = [(p[0] - origin.x, p[1] - origin.y, p[2] - origin.z) for p in pts_tuples]
        surf_name = f"{name}_{surf_type}_{idx + 1}"

        mesh = bpy.data.meshes.new(surf_name)
        mesh.from_pydata(pts_local, [], [list(range(len(pts_local)))])
        mesh.update()

        surf_obj = bpy.data.objects.new(surf_name, mesh)
        surf_obj.parent = space_empty
        space_col.objects.link(surf_obj)

        p = surf_obj.openstudio
        p.role = "SURFACE"
        p.os_name = surf_name
        p.space_name = name
        p.surface_type = surf_type
        if surf_type == "Floor" and abs(pts_tuples[0][2]) < 0.05:
            p.boundary_condition = "Ground"
            p.sun_exposure = False
            p.wind_exposure = False
        else:
            p.boundary_condition = "Outdoors"
            p.sun_exposure = True
            p.wind_exposure = True
        created += 1

    # Hide original massing object
    src_obj.hide_set(True)
    materials.apply_render_mode(context, scene.openstudio.render_mode)
    return {"surfaces": created}


def convert_selected_to_subsurface(
    context,
    sub_surface_type: str = "FixedWindow",
) -> bpy.types.Object:
    """Tag the active mesh object as an OpenStudio SubSurface (window/door/skylight)."""
    obj = context.active_object
    if obj is None or obj.type != "MESH":
        raise ValueError("Select a planar mesh object to convert to a sub-surface.")
    p = obj.openstudio
    p.role = "SUB_SURFACE"
    p.os_name = p.os_name or obj.name
    p.sub_surface_type = sub_surface_type
    if obj.parent and obj.parent.openstudio.role == "SURFACE":
        p.space_name = obj.parent.openstudio.space_name
        p.parent_surface_handle = obj.parent.openstudio.os_handle
    materials.apply_render_mode(context, context.scene.openstudio.render_mode)
    return obj


def convert_selected_to_shading(
    context,
    shading_type: str = "Building",
) -> bpy.types.Object:
    """Tag the active mesh object as an OpenStudio ShadingSurface."""
    obj = context.active_object
    if obj is None or obj.type != "MESH":
        raise ValueError("Select a mesh object to convert to a shading surface.")
    p = obj.openstudio
    p.role = "SHADING_SURFACE"
    p.os_name = p.os_name or obj.name
    p.shading_type = shading_type
    materials.apply_render_mode(context, context.scene.openstudio.render_mode)
    return obj


def validate_scene_geometry(context) -> List[Tuple[str, str]]:
    """Validate all OpenStudio mesh surfaces for planarity, vertex count, and area."""
    tol = context.scene.openstudio.tolerance
    issues: List[Tuple[str, str]] = []
    for obj in context.scene.objects:
        if obj.type != "MESH" or obj.openstudio.role not in {"SURFACE", "SUB_SURFACE", "SHADING_SURFACE"}:
            continue
        if not obj.data.polygons:
            issues.append((obj.name, "Mesh has no faces."))
            continue
        if len(obj.data.polygons) > 1:
            issues.append(
                (obj.name, f"Expected 1 polygon per OpenStudio surface, found {len(obj.data.polygons)}.")
            )
        poly = obj.data.polygons[0]
        pts = [obj.matrix_world @ obj.data.vertices[vi].co for vi in poly.vertices]
        pts_tuples = [(float(v.x), float(v.y), float(v.z)) for v in pts]
        for msg in geom.validate_surface_vertices(pts_tuples, tolerance=tol):
            issues.append((obj.name, msg))
    context.scene.openstudio.last_validation_issues = len(issues)
    return issues


def match_surfaces_in_scene(context) -> Dict[str, int]:
    """Match interior adjacent surfaces using opposite-normal + centroid proximity."""
    tol = context.scene.openstudio.tolerance
    candidates = []
    for obj in context.scene.objects:
        if obj.type != "MESH" or obj.openstudio.role != "SURFACE":
            continue
        if not obj.data.polygons:
            continue
        poly = obj.data.polygons[0]
        pts = [obj.matrix_world @ obj.data.vertices[vi].co for vi in poly.vertices]
        pts_t = [(float(v.x), float(v.y), float(v.z)) for v in pts]
        candidates.append((obj, geom.polygon_centroid(pts_t), geom.polygon_normal_newell(pts_t), geom.polygon_area(pts_t)))

    matched = 0
    used = set()
    for i in range(len(candidates)):
        obj_a, c_a, n_a, area_a = candidates[i]
        if obj_a.name in used:
            continue
        for j in range(i + 1, len(candidates)):
            obj_b, c_b, n_b, area_b = candidates[j]
            if obj_b.name in used:
                continue
            if obj_a.openstudio.space_name == obj_b.openstudio.space_name:
                continue
            dist = geom.vec_length(geom.vec_sub(c_a, c_b))
            dot = geom.vec_dot(n_a, n_b)
            area_diff = abs(area_a - area_b) / max(area_a, area_b, 1e-6)
            if dist <= max(tol * 2.0, 0.05) and dot < -0.95 and area_diff < 0.05:
                obj_a.openstudio.boundary_condition = "Surface"
                obj_b.openstudio.boundary_condition = "Surface"
                obj_a.openstudio.sun_exposure = False
                obj_a.openstudio.wind_exposure = False
                obj_b.openstudio.sun_exposure = False
                obj_b.openstudio.wind_exposure = False
                obj_a.openstudio.adjacent_surface_handle = obj_b.openstudio.os_handle or obj_b.name
                obj_b.openstudio.adjacent_surface_handle = obj_a.openstudio.os_handle or obj_a.name
                used.add(obj_a.name)
                used.add(obj_b.name)
                matched += 1
                break

    materials.apply_render_mode(context, context.scene.openstudio.render_mode)
    return {"matched_pairs": matched}


def intersect_and_match_via_sdk(context, temp_osm_path: str) -> Dict[str, int]:
    """Export to temp OSM, run OpenStudio's native intersectSurfaces & matchSurfaces, and re-import."""
    os_mod = sdk.get_openstudio()
    osm_io.export_osm(context, temp_osm_path)
    translator = os_mod.osversion.VersionTranslator()
    model = translator.loadModel(os_mod.path(temp_osm_path)).get()
    spaces = model.getSpaces()
    os_mod.model.intersectSurfaces(spaces)
    os_mod.model.matchSurfaces(spaces)
    model.save(os_mod.path(temp_osm_path), True)
    return osm_io.import_osm(context, temp_osm_path)


def flip_selected_normals(context) -> int:
    """Flip vertex winding on selected OpenStudio surface meshes."""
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


def run_openstudio_cli(context, osm_path: str, epw_path: str = "", out_dir: str = "") -> Tuple[int, str]:
    """Run an OpenStudio CLI workflow / EnergyPlus simulation in a subprocess."""
    cli = sdk.find_cli()
    if not cli:
        raise FileNotFoundError(
            "OpenStudio CLI executable not found. Configure it in Extension Preferences."
        )
    if not os.path.isfile(osm_path):
        raise FileNotFoundError(f"OSM file does not exist: {osm_path}")

    cmd = [cli, "run", "-m", osm_path]
    if epw_path and os.path.isfile(epw_path):
        cmd.extend(["-w", epw_path])
    cwd = out_dir if out_dir and os.path.isdir(out_dir) else os.path.dirname(osm_path) or "."
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    output = (result.stdout or "") + "\n" + (result.stderr or "")
    return result.returncode, output.strip()
