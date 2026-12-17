"""Import and export OpenStudio (.osm) models into Blender collections and meshes."""

import math
from typing import Dict, List, Optional, Tuple

import bpy
from mathutils import Euler, Matrix, Vector

from . import geometry as geom
from . import materials
from . import sdk


def _get_or_create_collection(name: str, parent: bpy.types.Collection) -> bpy.types.Collection:
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
        parent.children.link(col)
    elif col.name not in parent.children:
        parent.children.link(col)
    return col


def _create_face_object(
    name: str,
    vertices: List[geom.Vec3],
    collection: bpy.types.Collection,
    parent: Optional[bpy.types.Object] = None,
) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name)
    face_indices = [list(range(len(vertices)))] if len(vertices) >= 3 else []
    mesh.from_pydata(vertices, [], face_indices)
    mesh.update()

    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    if parent is not None:
        obj.parent = parent
    return obj


def _space_transform_matrix(space) -> Matrix:
    """Build a Blender 4x4 world matrix matching OpenStudio Space origin & rotation."""
    dx = float(space.xOrigin())
    dy = float(space.yOrigin())
    dz = float(space.zOrigin())
    # OpenStudio directionOfRelativeNorth is clockwise rotation around +Z (degrees)
    rot_deg = float(space.directionofRelativeNorth())
    rot = Euler((0.0, 0.0, math.radians(-rot_deg)), "XYZ").to_matrix().to_4x4()
    trans = Matrix.Translation((dx, dy, dz))
    return trans @ rot


def import_osm(context, filepath: str) -> Dict[str, int]:
    """Import an OpenStudio (.osm) file into the current Blender scene."""
    os_mod = sdk.get_openstudio()
    os_path = os_mod.path(filepath)
    translator = os_mod.osversion.VersionTranslator()
    loaded = translator.loadModel(os_path)
    if not loaded.is_initialized():
        raise RuntimeError(f"Failed to load OpenStudio model: {filepath}")

    model = loaded.get()
    scene = context.scene
    scene.openstudio.osm_filepath = filepath

    # Ensure metric scene units with scale 1.0 matching OpenStudio meters
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0

    building = model.getBuilding()
    scene.openstudio.building_name = building.nameString()
    scene.openstudio.north_axis = float(building.northAxis())

    site = model.getSite()
    scene.openstudio.site_name = site.nameString()

    root_col = _get_or_create_collection("OpenStudio_Model", scene.collection)
    spaces_col = _get_or_create_collection("OS_Spaces", root_col)
    site_shading_col = _get_or_create_collection("OS_Site_Shading", root_col)
    bldg_shading_col = _get_or_create_collection("OS_Building_Shading", root_col)

    counts = {
        "spaces": 0,
        "surfaces": 0,
        "sub_surfaces": 0,
        "shading_surfaces": 0,
        "interior_partitions": 0,
    }

    for space in model.getSpaces():
        space_name = space.nameString()
        space_empty = bpy.data.objects.new(f"Space_{space_name}", None)
        space_empty.empty_display_type = "PLAIN_AXES"
        space_empty.empty_display_size = 0.5
        space_empty.matrix_world = _space_transform_matrix(space)
        spaces_col.objects.link(space_empty)

        s_props = space_empty.openstudio
        s_props.role = "SPACE"
        s_props.os_handle = str(space.handle())
        s_props.os_name = space_name
        s_props.space_name = space_name
        s_props.part_of_total_floor_area = bool(space.partofTotalFloorArea())

        tz_name = space.thermalZone().get().nameString() if space.thermalZone().is_initialized() else ""
        story_name = space.buildingStory().get().nameString() if space.buildingStory().is_initialized() else ""
        st_name = space.spaceType().get().nameString() if space.spaceType().is_initialized() else ""
        cs_name = (
            space.defaultConstructionSet().get().nameString()
            if space.defaultConstructionSet().is_initialized()
            else ""
        )
        multiplier = space.multiplier() if hasattr(space, "multiplier") else 1

        s_props.thermal_zone = tz_name
        s_props.building_story = story_name
        s_props.space_type = st_name
        s_props.construction_set = cs_name
        s_props.floor_multiplier = int(multiplier)

        space_col = _get_or_create_collection(f"OS_Space_{space_name}", spaces_col)
        counts["spaces"] += 1

        for surface in space.surfaces():
            verts = geom.openstudio_pts_to_tuples(surface.vertices())
            surf_name = surface.nameString()
            surf_obj = _create_face_object(surf_name, verts, space_col, parent=space_empty)

            p = surf_obj.openstudio
            p.role = "SURFACE"
            p.os_handle = str(surface.handle())
            p.os_name = surf_name
            p.space_name = space_name
            p.thermal_zone = tz_name
            p.building_story = story_name
            p.space_type = st_name
            p.surface_type = surface.surfaceType()
            p.boundary_condition = surface.outsideBoundaryCondition()
            p.sun_exposure = surface.sunExposure() == "SunExposed"
            p.wind_exposure = surface.windExposure() == "WindExposed"
            if surface.construction().is_initialized():
                p.construction_name = surface.construction().get().nameString()
            if surface.adjacentSurface().is_initialized():
                p.adjacent_surface_handle = str(surface.adjacentSurface().get().handle())
            counts["surfaces"] += 1

            for sub in surface.subSurfaces():
                sub_verts = geom.openstudio_pts_to_tuples(sub.vertices())
                sub_name = sub.nameString()
                sub_obj = _create_face_object(sub_name, sub_verts, space_col, parent=surf_obj)

                sp = sub_obj.openstudio
                sp.role = "SUB_SURFACE"
                sp.os_handle = str(sub.handle())
                sp.os_name = sub_name
                sp.space_name = space_name
                sp.thermal_zone = tz_name
                sp.building_story = story_name
                sp.space_type = st_name
                sp.sub_surface_type = sub.subSurfaceType()
                sp.parent_surface_handle = str(surface.handle())
                if sub.construction().is_initialized():
                    sp.construction_name = sub.construction().get().nameString()
                counts["sub_surfaces"] += 1

        for sg in space.shadingSurfaceGroups():
            for sh in sg.shadingSurfaces():
                sh_verts = geom.openstudio_pts_to_tuples(sh.vertices())
                sh_obj = _create_face_object(sh.nameString(), sh_verts, space_col, parent=space_empty)
                shp = sh_obj.openstudio
                shp.role = "SHADING_SURFACE"
                shp.os_handle = str(sh.handle())
                shp.os_name = sh.nameString()
                shp.space_name = space_name
                shp.shading_type = "Space"
                counts["shading_surfaces"] += 1

        for ipg in space.interiorPartitionSurfaceGroups():
            for ip in ipg.interiorPartitionSurfaces():
                ip_verts = geom.openstudio_pts_to_tuples(ip.vertices())
                ip_obj = _create_face_object(ip.nameString(), ip_verts, space_col, parent=space_empty)
                ipp = ip_obj.openstudio
                ipp.role = "INTERIOR_PARTITION"
                ipp.os_handle = str(ip.handle())
                ipp.os_name = ip.nameString()
                ipp.space_name = space_name
                counts["interior_partitions"] += 1

    # Building- & Site-level shading surface groups
    for sg in model.getShadingSurfaceGroups():
        st = sg.shadingSurfaceType()
        if st == "Space":
            continue
        target_col = site_shading_col if st == "Site" else bldg_shading_col
        for sh in sg.shadingSurfaces():
            sh_verts = geom.openstudio_pts_to_tuples(sh.vertices())
            sh_obj = _create_face_object(sh.nameString(), sh_verts, target_col)
            shp = sh_obj.openstudio
            shp.role = "SHADING_SURFACE"
            shp.os_handle = str(sh.handle())
            shp.os_name = sh.nameString()
            shp.shading_type = st
            counts["shading_surfaces"] += 1

    materials.apply_render_mode(context, scene.openstudio.render_mode)
    scene.openstudio.last_status = (
        f"Imported {counts['spaces']} spaces, {counts['surfaces']} surfaces, "
        f"{counts['sub_surfaces']} sub-surfaces"
    )
    return counts


def _mesh_primary_face_vertices(obj: bpy.types.Object, space_obj: Optional[bpy.types.Object] = None) -> List[geom.Vec3]:
    """Extract ordered 3D vertices of an object's primary polygon in space-local coords."""
    mesh = obj.data
    if not mesh.polygons:
        return []
    poly = mesh.polygons[0]
    world_mat = obj.matrix_world
    if space_obj is not None:
        local_mat = space_obj.matrix_world.inverted() @ world_mat
    else:
        local_mat = world_mat
    pts = []
    for vi in poly.vertices:
        v = local_mat @ mesh.vertices[vi].co
        pts.append((float(v.x), float(v.y), float(v.z)))
    return pts


def export_osm(context, filepath: str) -> Dict[str, int]:
    """Export OpenStudio-tagged Blender objects to a new OpenStudio (.osm) file."""
    os_mod = sdk.get_openstudio()
    scene = context.scene
    model = os_mod.model.Model()

    building = model.getBuilding()
    building.setName(scene.openstudio.building_name or "Building 1")
    building.setNorthAxis(float(scene.openstudio.north_axis))

    site = model.getSite()
    site.setName(scene.openstudio.site_name or "Site 1")

    spaces_by_name: Dict[str, object] = {}
    space_objs_by_name: Dict[str, bpy.types.Object] = {}
    zones_by_name: Dict[str, object] = {}
    stories_by_name: Dict[str, object] = {}
    space_types_by_name: Dict[str, object] = {}
    surfaces_by_handle: Dict[str, object] = {}
    surface_by_obj_name: Dict[str, object] = {}

    def get_or_create_space(name: str, obj: Optional[bpy.types.Object] = None):
        if name in spaces_by_name:
            return spaces_by_name[name]
        space = os_mod.model.Space(model)
        space.setName(name)
        if obj is not None:
            space_objs_by_name[name] = obj
            loc = obj.matrix_world.to_translation()
            space.setXOrigin(float(loc.x))
            space.setYOrigin(float(loc.y))
            space.setZOrigin(float(loc.z))
            rot_z_deg = -math.degrees(obj.matrix_world.to_euler().z)
            space.setDirectionofRelativeNorth(float(rot_z_deg))
            space.setPartofTotalFloorArea(bool(obj.openstudio.part_of_total_floor_area))
            if obj.openstudio.thermal_zone:
                tz = zones_by_name.get(obj.openstudio.thermal_zone)
                if tz is None:
                    tz = os_mod.model.ThermalZone(model)
                    tz.setName(obj.openstudio.thermal_zone)
                    zones_by_name[obj.openstudio.thermal_zone] = tz
                space.setThermalZone(tz)
            if obj.openstudio.building_story:
                st = stories_by_name.get(obj.openstudio.building_story)
                if st is None:
                    st = os_mod.model.BuildingStory(model)
                    st.setName(obj.openstudio.building_story)
                    stories_by_name[obj.openstudio.building_story] = st
                space.setBuildingStory(st)
            if obj.openstudio.space_type:
                spt = space_types_by_name.get(obj.openstudio.space_type)
                if spt is None:
                    spt = os_mod.model.SpaceType(model)
                    spt.setName(obj.openstudio.space_type)
                    space_types_by_name[obj.openstudio.space_type] = spt
                space.setSpaceType(spt)
        spaces_by_name[name] = space
        return space

    counts = {
        "spaces": 0,
        "surfaces": 0,
        "sub_surfaces": 0,
        "shading_surfaces": 0,
    }

    # Pass 1: Space empties
    for obj in scene.objects:
        if obj.openstudio.role == "SPACE":
            name = obj.openstudio.os_name or obj.openstudio.space_name or obj.name
            get_or_create_space(name, obj)
            counts["spaces"] += 1

    # Pass 2: Base Surfaces
    for obj in scene.objects:
        if obj.type != "MESH" or obj.openstudio.role != "SURFACE":
            continue
        space_name = obj.openstudio.space_name or "Space 1"
        space = get_or_create_space(space_name)
        space_obj = space_objs_by_name.get(space_name)
        pts = _mesh_primary_face_vertices(obj, space_obj)
        if len(pts) < 3:
            continue

        os_pts = geom.tuples_to_openstudio_pts(pts, os_mod)
        surf = os_mod.model.Surface(os_pts, model)
        surf.setName(obj.openstudio.os_name or obj.name)
        surf.setSpace(space)
        surf.setSurfaceType(obj.openstudio.surface_type)
        bc = obj.openstudio.boundary_condition
        if bc != "Surface":
            surf.setOutsideBoundaryCondition(bc)
        surf.setSunExposure("SunExposed" if obj.openstudio.sun_exposure else "NoSun")
        surf.setWindExposure("WindExposed" if obj.openstudio.wind_exposure else "NoWind")

        if obj.openstudio.os_handle:
            surfaces_by_handle[obj.openstudio.os_handle] = surf
        surface_by_obj_name[obj.name] = surf
        counts["surfaces"] += 1

    # Pass 3: Sub-Surfaces (Windows / Doors / Skylights)
    for obj in scene.objects:
        if obj.type != "MESH" or obj.openstudio.role != "SUB_SURFACE":
            continue
        parent_surf = None
        if obj.openstudio.parent_surface_handle in surfaces_by_handle:
            parent_surf = surfaces_by_handle[obj.openstudio.parent_surface_handle]
        elif obj.parent and obj.parent.name in surface_by_obj_name:
            parent_surf = surface_by_obj_name[obj.parent.name]
        if parent_surf is None:
            continue

        space_name = obj.openstudio.space_name or ""
        space_obj = space_objs_by_name.get(space_name)
        pts = _mesh_primary_face_vertices(obj, space_obj)
        if len(pts) < 3:
            continue
        os_pts = geom.tuples_to_openstudio_pts(pts, os_mod)
        sub = os_mod.model.SubSurface(os_pts, model)
        sub.setName(obj.openstudio.os_name or obj.name)
        sub.setSurface(parent_surf)
        sub.setSubSurfaceType(obj.openstudio.sub_surface_type)
        counts["sub_surfaces"] += 1

    # Pass 4: Shading surfaces
    shading_groups: Dict[str, object] = {}
    for obj in scene.objects:
        if obj.type != "MESH" or obj.openstudio.role != "SHADING_SURFACE":
            continue
        st = obj.openstudio.shading_type or "Building"
        key = f"{st}:{obj.openstudio.space_name}" if st == "Space" else st
        sg = shading_groups.get(key)
        if sg is None:
            sg = os_mod.model.ShadingSurfaceGroup(model)
            sg.setShadingSurfaceType(st)
            if st == "Space" and obj.openstudio.space_name in spaces_by_name:
                sg.setSpace(spaces_by_name[obj.openstudio.space_name])
            shading_groups[key] = sg
        space_obj = space_objs_by_name.get(obj.openstudio.space_name) if st == "Space" else None
        pts = _mesh_primary_face_vertices(obj, space_obj)
        if len(pts) < 3:
            continue
        sh = os_mod.model.ShadingSurface(geom.tuples_to_openstudio_pts(pts, os_mod), model)
        sh.setName(obj.openstudio.os_name or obj.name)
        sh.setShadingSurfaceGroup(sg)
        counts["shading_surfaces"] += 1

    # Save .osm file
    out_path = os_mod.path(filepath)
    if not model.save(out_path, True):
        raise RuntimeError(f"OpenStudio failed to save model to: {filepath}")

    scene.openstudio.osm_filepath = filepath
    scene.openstudio.last_status = (
        f"Exported {counts['spaces']} spaces, {counts['surfaces']} surfaces, "
        f"{counts['sub_surfaces']} sub-surfaces"
    )
    return counts
