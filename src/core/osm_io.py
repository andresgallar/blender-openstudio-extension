"""Import and export OpenStudio (.osm) models into Blender collections and meshes.

Coordinate conventions
----------------------
Blender world space == OpenStudio *building* coordinates.

* A planar surface group (Space, ShadingSurfaceGroup, InteriorPartitionSurfaceGroup)
  has a relative transform ``Translation(origin) @ RotZ(-directionofRelativeNorth)``.
* Space-level shading / interior partition groups are relative to their Space.
* Site shading groups are relative to the Site; building -> site is
  ``RotZ(-northAxis)``.

Export is a *round trip*: when the scene is linked to an existing .osm
(``scene.openstudio.osm_filepath``) that model is loaded and only its geometry is
updated in place (matched by handle). Constructions, loads, schedules, HVAC and
everything else in the model is preserved.
"""

import json
import math
import os
from typing import Dict, List, Optional, Tuple

import bpy
from mathutils import Matrix, Vector

from . import geometry as geom
from . import library, materials
from . import sdk
from . import space_mesh as sm

ROOT_COLLECTION = "OpenStudio_Model"

GEOMETRY_ROLES = {
    "SPACE",
    "SURFACE",
    "SUB_SURFACE",
    "SHADING_GROUP",
    "SHADING_SURFACE",
    "INTERIOR_PARTITION_GROUP",
    "INTERIOR_PARTITION",
}


# ---------------------------------------------------------------------------
# Transform helpers
# ---------------------------------------------------------------------------


def rel_matrix(x: float, y: float, z: float, rel_north_deg: float) -> Matrix:
    """Matrix of an OpenStudio PlanarSurfaceGroup relative transform."""
    return Matrix.Translation((x, y, z)) @ Matrix.Rotation(math.radians(-rel_north_deg), 4, "Z")


def building_to_site(north_axis_deg: float) -> Matrix:
    return Matrix.Rotation(math.radians(-north_axis_deg), 4, "Z")


def group_rel_matrix(group) -> Matrix:
    return rel_matrix(
        float(group.xOrigin()),
        float(group.yOrigin()),
        float(group.zOrigin()),
        float(group.directionofRelativeNorth()),
    )


def clean_matrix(m: Matrix) -> Matrix:
    """Reduce an arbitrary Blender matrix to translation + rotation about Z.

    OpenStudio groups only support an origin and a Z rotation, so tilt and scale on
    a Blender empty are baked into the vertices instead.
    """
    loc = m.to_translation()
    x_axis = m.to_3x3() @ Vector((1.0, 0.0, 0.0))
    yaw = math.atan2(x_axis.y, x_axis.x) if (abs(x_axis.x) + abs(x_axis.y)) > 1e-9 else 0.0
    return Matrix.Translation(loc) @ Matrix.Rotation(yaw, 4, "Z")


def set_group_rel(group, rel: Matrix) -> None:
    """Write a translation + Z-rotation matrix into a PlanarSurfaceGroup's fields."""
    loc = rel.to_translation()
    x_axis = rel.to_3x3() @ Vector((1.0, 0.0, 0.0))
    yaw_deg = math.degrees(math.atan2(x_axis.y, x_axis.x))
    north = (-yaw_deg) % 360.0
    if abs(north - 360.0) < 1e-9:
        north = 0.0
    group.setXOrigin(float(loc.x))
    group.setYOrigin(float(loc.y))
    group.setZOrigin(float(loc.z))
    group.setDirectionofRelativeNorth(float(north))


def object_world_points(obj: bpy.types.Object) -> List[Vector]:
    """World-space vertices of an object's first polygon (empty list if none)."""
    mesh = obj.data
    if not mesh.polygons:
        return []
    poly = mesh.polygons[0]
    mw = obj.matrix_world
    return [mw @ mesh.vertices[vi].co for vi in poly.vertices]


def to_local_tuples(points: List[Vector], frame: Matrix) -> List[geom.Vec3]:
    inv = frame.inverted()
    out = []
    for p in points:
        v = inv @ p
        out.append((float(v.x), float(v.y), float(v.z)))
    return out


def find_ancestor(obj: bpy.types.Object, role: str) -> Optional[bpy.types.Object]:
    cur = obj.parent
    while cur is not None:
        if cur.openstudio.role == role:
            return cur
        cur = cur.parent
    return None


def _opt_name(opt) -> str:
    return opt.get().nameString() if opt.is_initialized() else ""


# ---------------------------------------------------------------------------
# Scene helpers
# ---------------------------------------------------------------------------


def _get_or_create_collection(name: str, parent: bpy.types.Collection) -> bpy.types.Collection:
    for child in parent.children:
        if child.name == name:
            return child
    col = bpy.data.collections.new(name)
    parent.children.link(col)
    return col


def _iter_collections(col: bpy.types.Collection):
    yield col
    for child in col.children:
        yield from _iter_collections(child)


def clear_openstudio_model(scene: bpy.types.Scene) -> int:
    """Delete the OpenStudio_Model collection tree (objects, meshes, collections)."""
    root = None
    for child in scene.collection.children:
        if child.name == ROOT_COLLECTION or child.name.startswith(ROOT_COLLECTION + "."):
            root = child
            break
    if root is None:
        return 0
    cols = list(_iter_collections(root))
    objs = {o for c in cols for o in c.objects}
    meshes = {o.data for o in objs if o.type == "MESH"}
    for o in objs:
        bpy.data.objects.remove(o, do_unlink=True)
    for m in meshes:
        if m.users == 0:
            bpy.data.meshes.remove(m)
    for c in reversed(cols):
        bpy.data.collections.remove(c)
    return len(objs)


def find_root_collection(scene: bpy.types.Scene) -> Optional[bpy.types.Collection]:
    for child in scene.collection.children:
        if child.name == ROOT_COLLECTION:
            return child
    return None


def ensure_root_collection(scene: bpy.types.Scene) -> bpy.types.Collection:
    root = find_root_collection(scene)
    if root is None:
        root = bpy.data.collections.new(ROOT_COLLECTION)
        scene.collection.children.link(root)
    return root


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


def _create_empty(name: str, collection: bpy.types.Collection, world: Matrix, size: float = 0.5):
    empty = bpy.data.objects.new(name, None)
    empty.empty_display_type = "PLAIN_AXES"
    empty.empty_display_size = size
    empty.matrix_world = world
    collection.objects.link(empty)
    return empty


REGISTRY_KINDS = {
    "thermal_zones": "getThermalZones",
    "building_stories": "getBuildingStorys",
    "space_types": "getSpaceTypes",
    "construction_sets": "getDefaultConstructionSets",
    "constructions": "getConstructionBases",
}


def registry_add(scene: bpy.types.Scene, kind: str, name: str) -> None:
    """Add ``name`` to a scene registry list (thermal_zones, building_stories, ...)."""
    if not name:
        return
    coll = getattr(scene.openstudio, kind)
    if name not in coll:
        coll.add().name = name


def fill_registry(scene: bpy.types.Scene, model, replace: bool = True) -> None:
    """Populate the scene's name lists from a model, for dropdowns in the UI."""
    for kind, getter in REGISTRY_KINDS.items():
        coll = getattr(scene.openstudio, kind)
        if replace:
            coll.clear()
        for name in sorted(o.nameString() for o in getattr(model, getter)()):
            registry_add(scene, kind, name)


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------


def load_model(filepath: str):
    """Load (and version-translate) an .osm file, raising RuntimeError on failure."""
    os_mod = sdk.get_openstudio()
    translator = os_mod.osversion.VersionTranslator()
    loaded = translator.loadModel(os_mod.path(filepath))
    if not loaded.is_initialized():
        raise RuntimeError(f"Failed to load OpenStudio model: {filepath}")
    return loaded.get()


def _weather_path(model, osm_path: str) -> str:
    """The model's weather file, if it exists on this computer (absolute, or next to the .osm)."""
    wf = model.weatherFile()
    if not wf.is_initialized() or not wf.get().path().is_initialized():
        return ""
    raw = str(wf.get().path().get())
    base = os.path.dirname(os.path.abspath(osm_path))
    for cand in (raw, os.path.join(base, raw), os.path.join(base, os.path.splitext(os.path.basename(osm_path))[0], "files", os.path.basename(raw))):
        if os.path.isfile(cand):
            return os.path.abspath(cand)
    return ""


def import_osm(context, filepath: str, replace_existing: bool = True, link_file: bool = True) -> Dict[str, int]:
    """Import an OpenStudio (.osm) file into the current Blender scene.

    replace_existing: delete any previously imported OpenStudio_Model collection first.
    link_file: remember ``filepath`` as the scene's model file for round-trip export.
    """
    with materials.suspended():
        counts = _import_osm(context, filepath, replace_existing, link_file)
    sp = context.scene.openstudio
    materials.apply_render_mode(context, sp.render_mode)
    return counts


def _import_osm(context, filepath: str, replace_existing: bool, link_file: bool) -> Dict[str, int]:
    model = load_model(filepath)
    scene = context.scene
    sp = scene.openstudio

    if replace_existing:
        clear_openstudio_model(scene)
    if link_file:
        sp.osm_filepath = filepath

    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0

    building = model.getBuilding()
    sp.building_name = building.nameString()
    sp.building_space_type = _opt_name(building.spaceType())
    sp.building_construction_set = _opt_name(building.defaultConstructionSet())
    north_axis = float(building.northAxis())
    sp.north_axis = north_axis
    site = model.getSite()
    sp.site_name = site.nameString()
    sp.latitude = float(site.latitude())
    sp.longitude = float(site.longitude())
    sp.time_zone = float(site.timeZone())
    sp.elevation = float(site.elevation())
    epw = _weather_path(model, filepath)
    if epw:
        sp.epw_filepath = epw
    site_to_building = building_to_site(north_axis).inverted()

    root_col = ensure_root_collection(scene)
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

    space_empties: Dict[str, Tuple[bpy.types.Object, Matrix, bpy.types.Collection]] = {}

    ground_level = sp.ground_level
    tol = sp.tolerance
    for space in model.getSpaces():
        space_name = space.nameString()
        space_world = group_rel_matrix(space)
        space_col = _get_or_create_collection(f"OS_Space_{space_name}", spaces_col)

        surfaces = list(space.surfaces())
        faces_local = [geom.openstudio_pts_to_tuples(s.vertices()) for s in surfaces]
        types, bcs = [], []
        for surface, pts in zip(surfaces, faces_local):
            pts_world = [tuple(space_world @ Vector(p)) for p in pts]
            st = surface.surfaceType()
            types.append(0 if geom.infer_surface_type(geom.polygon_normal_newell(pts_world)) == st else sm.type_index(st))
            bc = surface.outsideBoundaryCondition()
            auto_bc = geom.default_boundary_condition(st, pts_world, ground_level, tol)
            bcs.append(0 if bc == auto_bc else sm.bc_index(bc))

        space_obj, kept = sm.build_space_object(space_name, faces_local, space_col, space_world, types, bcs)
        if len(kept) != len(surfaces):
            print(f"[OpenStudio import] {space_name}: {len(surfaces) - len(kept)} degenerate surface(s) skipped")

        s_props = space_obj.openstudio
        s_props.os_handle = str(space.handle())
        s_props.part_of_total_floor_area = bool(space.partofTotalFloorArea())
        tz_name = _opt_name(space.thermalZone())
        story_name = _opt_name(space.buildingStory())
        # Only record explicit assignments; inherited building defaults stay inherited.
        st_name = "" if space.isSpaceTypeDefaulted() else _opt_name(space.spaceType())
        s_props.thermal_zone = tz_name
        s_props.building_story = story_name
        s_props.space_type = st_name
        s_props.construction_set = _opt_name(space.defaultConstructionSet())
        s_props.floor_multiplier = (
            max(1, int(space.thermalZone().get().multiplier())) if space.thermalZone().is_initialized() else 1
        )

        for rec, k in zip(s_props.surfaces, kept):
            surface = surfaces[k]
            rec.handle = str(surface.handle())
            rec.name = surface.nameString()
            if surface.construction().is_initialized() and not surface.isConstructionDefaulted():
                rec.construction = surface.construction().get().nameString()
            if surface.adjacentSurface().is_initialized():
                rec.adjacent = str(surface.adjacentSurface().get().handle())
            rec.sun_exposure = surface.sunExposure() == "SunExposed"
            rec.wind_exposure = surface.windExposure() == "WindExposed"
            counts["surfaces"] += 1

            for sub in surface.subSurfaces():
                sub_verts = geom.openstudio_pts_to_tuples(sub.vertices())
                sub_obj = _create_face_object(sub.nameString(), sub_verts, space_col, parent=space_obj)
                spp = sub_obj.openstudio
                spp.role = "SUB_SURFACE"
                spp.os_handle = str(sub.handle())
                spp.os_name = sub.nameString()
                spp.space_name = space_name
                spp.sub_surface_type = sub.subSurfaceType()
                spp.parent_surface_handle = str(surface.handle())
                if sub.construction().is_initialized() and not sub.isConstructionDefaulted():
                    spp.construction_name = sub.construction().get().nameString()
                counts["sub_surfaces"] += 1

        space_empties[str(space.handle())] = (space_obj, space_world, space_col)
        counts["spaces"] += 1

        for ipg in space.interiorPartitionSurfaceGroups():
            g_world = space_world @ group_rel_matrix(ipg)
            g_empty = _create_empty(f"IPGroup_{ipg.nameString()}", space_col, g_world, size=0.25)
            gp = g_empty.openstudio
            gp.role = "INTERIOR_PARTITION_GROUP"
            gp.os_handle = str(ipg.handle())
            gp.os_name = ipg.nameString()
            gp.space_name = space_name
            for ip in ipg.interiorPartitionSurfaces():
                ip_verts = geom.openstudio_pts_to_tuples(ip.vertices())
                ip_obj = _create_face_object(ip.nameString(), ip_verts, space_col, parent=g_empty)
                ipp = ip_obj.openstudio
                ipp.role = "INTERIOR_PARTITION"
                ipp.os_handle = str(ip.handle())
                ipp.os_name = ip.nameString()
                ipp.space_name = space_name
                if ip.construction().is_initialized() and not ip.isConstructionDefaulted():
                    ipp.construction_name = ip.construction().get().nameString()
                counts["interior_partitions"] += 1

    # Shading surface groups (Site, Building, Space)
    for sg in model.getShadingSurfaceGroups():
        st = sg.shadingSurfaceType()
        rel = group_rel_matrix(sg)
        space_name = ""
        if st == "Space":
            if not sg.space().is_initialized():
                continue
            s_handle = str(sg.space().get().handle())
            if s_handle not in space_empties:
                continue
            _, s_world, target_col = space_empties[s_handle]
            space_name = sg.space().get().nameString()
            g_world = s_world @ rel
        elif st == "Site":
            target_col = site_shading_col
            g_world = site_to_building @ rel
        else:
            target_col = bldg_shading_col
            g_world = rel

        g_empty = _create_empty(f"ShadingGroup_{sg.nameString()}", target_col, g_world, size=0.25)
        gp = g_empty.openstudio
        gp.role = "SHADING_GROUP"
        gp.os_handle = str(sg.handle())
        gp.os_name = sg.nameString()
        gp.shading_type = st
        gp.space_name = space_name

        for sh in sg.shadingSurfaces():
            sh_verts = geom.openstudio_pts_to_tuples(sh.vertices())
            sh_obj = _create_face_object(sh.nameString(), sh_verts, target_col, parent=g_empty)
            shp = sh_obj.openstudio
            shp.role = "SHADING_SURFACE"
            shp.os_handle = str(sh.handle())
            shp.os_name = sh.nameString()
            shp.shading_type = st
            shp.space_name = space_name
            if sh.construction().is_initialized() and not sh.isConstructionDefaulted():
                shp.construction_name = sh.construction().get().nameString()
            counts["shading_surfaces"] += 1

    fill_registry(scene, model)
    from . import constructions, thermostats

    thermostats.read(scene, model)

    sp.construction_data = json.dumps(constructions.model_data(model))

    # Parent/child world matrices are only valid after a depsgraph update.
    context.view_layer.update()
    sp.last_status = (
        f"Imported {counts['spaces']} spaces, {counts['surfaces']} surfaces, "
        f"{counts['sub_surfaces']} sub-surfaces"
    )
    return counts


# ---------------------------------------------------------------------------
# Export (round trip)
# ---------------------------------------------------------------------------


class _Exporter:
    def __init__(self, os_mod, model, scene):
        self.os = os_mod
        self.model = model
        self.scene = scene
        self.warnings: List[str] = []
        self.counts = {
            "spaces": 0,
            "surfaces": 0,
            "sub_surfaces": 0,
            "shading_surfaces": 0,
            "interior_partitions": 0,
            "removed": 0,
        }
        # Blender object name -> model object, for writing handles back
        self.written: Dict[str, object] = {}
        self.claimed_handles = set()

        self.space_by_obj: Dict[str, Tuple[object, Matrix]] = {}
        self.space_by_name: Dict[str, Tuple[object, Matrix]] = {}
        self.surface_by_ref: Dict[str, Tuple[object, Matrix]] = {}
        self.surface_by_handle: Dict[str, Tuple[object, Matrix]] = {}
        self.face_entries: List[tuple] = []
        self.parent_candidates: Dict[str, list] = {}
        self.space_objs: List[bpy.types.Object] = []
        self.space_records: Dict[str, list] = {}
        self.group_by_obj: Dict[str, Tuple[object, Matrix]] = {}
        self.default_groups: Dict[str, Tuple[object, Matrix]] = {}

    # -- utilities ---------------------------------------------------------

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    def objs(self, role: str) -> List[bpy.types.Object]:
        out = []
        for obj in self.scene.objects:
            if obj.openstudio.role != role:
                continue
            if role not in {"SHADING_GROUP", "INTERIOR_PARTITION_GROUP"} and obj.type != "MESH":
                continue
            out.append(obj)
        return out

    def lookup(self, getter: str, obj: bpy.types.Object):
        """Return the existing model object for obj's handle, claiming it (duplicates get none)."""
        return self.lookup_handle(getter, obj.openstudio.os_handle)

    def lookup_handle(self, getter: str, handle: str):
        if not handle or handle in self.claimed_handles:
            return None
        found = getattr(self.model, getter)(self.os.toUUID(handle))
        if not found.is_initialized():
            return None
        self.claimed_handles.add(handle)
        return found.get()

    def pts(self, points: List[geom.Vec3]):
        return geom.tuples_to_openstudio_pts(points, self.os)

    def new_planar(self, cls, points: List[geom.Vec3], label: str):
        """Construct a planar model object, or warn and return None if the SDK refuses."""
        problems = geom.validate_surface_vertices(points, tolerance=max(self.scene.openstudio.tolerance, 1e-3), min_area=1e-6)
        bad = [m for m in problems if not m.startswith("Non-planar")]
        if bad:
            self.warn(f"{label}: skipped ({bad[0]})")
            return None
        try:
            return cls(self.pts(points), self.model)
        except Exception as exc:  # SWIG raises on vertices OpenStudio rejects
            self.warn(f"{label}: OpenStudio rejected the geometry ({exc}); skipped.")
            return None

    def usable(self, points: List[geom.Vec3], label: str) -> bool:
        problems = geom.validate_surface_vertices(points, tolerance=1.0, min_area=1e-6)
        if problems:
            self.warn(f"{label}: skipped ({problems[0]})")
            return False
        return True

    def set_construction(self, planar, name: str, label: str) -> None:
        if name:
            c = self.model.getConstructionBaseByName(name)
            if not c.is_initialized():
                self.warn(f"{label}: construction '{name}' not found in model; left unchanged.")
                return
            cur = planar.construction()
            if planar.isConstructionDefaulted() or not cur.is_initialized() or cur.get().nameString() != name:
                planar.setConstruction(c.get())
        elif not planar.isConstructionDefaulted():
            planar.resetConstruction()

    # -- passes ------------------------------------------------------------

    def remove_deleted(self) -> None:
        keep = {o.openstudio.os_handle for o in self.scene.objects if o.openstudio.os_handle}
        for obj in self.space_objs:
            keep.update(r.handle for r in self.space_records[obj.name] if r.handle)
        for getter in (
            "getSubSurfaces",
            "getSurfaces",
            "getShadingSurfaces",
            "getInteriorPartitionSurfaces",
            "getShadingSurfaceGroups",
            "getInteriorPartitionSurfaceGroups",
            "getSpaces",
        ):
            for mo in getattr(self.model, getter)():
                if str(mo.handle()) not in keep:
                    mo.remove()
                    self.counts["removed"] += 1

    def export_spaces(self) -> None:
        for obj in self.space_objs:
            p = obj.openstudio
            space = self.lookup("getSpace", obj) or self.os.model.Space(self.model)
            space.setName(p.os_name or p.space_name or obj.name)
            world = clean_matrix(obj.matrix_world)
            set_group_rel(space, world)
            space.setPartofTotalFloorArea(bool(p.part_of_total_floor_area))
            self.apply_space_attributes(space, p)
            entry = (space, world)
            self.space_by_obj[obj.name] = entry
            self.space_by_name[space.nameString()] = entry
            if p.space_name:
                self.space_by_name.setdefault(p.space_name, entry)
            self.written[obj.name] = space
            self.counts["spaces"] += 1

    def apply_space_attributes(self, space, p) -> None:
        m = self.model
        if p.thermal_zone:
            tz = m.getThermalZoneByName(p.thermal_zone)
            tz = tz.get() if tz.is_initialized() else self.os.model.ThermalZone(m)
            if tz.nameString() != p.thermal_zone:
                tz.setName(p.thermal_zone)
            space.setThermalZone(tz)
            if tz.multiplier() != p.floor_multiplier:
                tz.setMultiplier(int(p.floor_multiplier))
        elif space.thermalZone().is_initialized():
            space.resetThermalZone()

        if p.building_story:
            st = m.getBuildingStoryByName(p.building_story)
            st = st.get() if st.is_initialized() else self.os.model.BuildingStory(m)
            if st.nameString() != p.building_story:
                st.setName(p.building_story)
            space.setBuildingStory(st)
        elif space.buildingStory().is_initialized():
            space.resetBuildingStory()

        if p.space_type:
            space.setSpaceType(self.space_type(p.space_type))
        elif not space.isSpaceTypeDefaulted():
            space.resetSpaceType()

        if p.construction_set:
            cs = self.construction_set(p.construction_set, f"Space '{space.nameString()}'")
            if cs is not None:
                space.setDefaultConstructionSet(cs)
        elif space.defaultConstructionSet().is_initialized():
            space.resetDefaultConstructionSet()

    def space_type(self, name: str):
        """The model's space type ``name``: from the model, a standards library, or new."""
        spt = library.copy_into(self.model, "space_types", name)
        if spt is None:
            spt = self.os.model.SpaceType(self.model)
            spt.setName(name)
        return spt

    def construction_set(self, name: str, owner: str):
        cs = library.copy_into(self.model, "construction_sets", name)
        if cs is None:
            self.warn(f"{owner}: construction set '{name}' not found.")
        return cs

    def export_building_defaults(self) -> None:
        sp = self.scene.openstudio
        building = self.model.getBuilding()
        if sp.building_space_type:
            building.setSpaceType(self.space_type(sp.building_space_type))
        elif building.spaceType().is_initialized():
            building.resetSpaceType()
        if sp.building_construction_set:
            cs = self.construction_set(sp.building_construction_set, "Building")
            if cs is not None:
                building.setDefaultConstructionSet(cs)
        elif building.defaultConstructionSet().is_initialized():
            building.resetDefaultConstructionSet()

    def space_for(self, obj: bpy.types.Object) -> Tuple[object, Matrix]:
        anc = find_ancestor(obj, "SPACE")
        if anc is not None and anc.name in self.space_by_obj:
            return self.space_by_obj[anc.name]
        name = obj.openstudio.space_name or "Space 1"
        if name not in self.space_by_name:
            space = self.os.model.Space(self.model)
            space.setName(name)
            self.space_by_name[name] = (space, Matrix.Identity(4))
            self.counts["spaces"] += 1
        return self.space_by_name[name]

    def export_surfaces(self) -> None:
        sp = self.scene.openstudio
        for obj in self.space_objs:
            space, frame = self.space_by_obj[obj.name]
            to_local = frame.inverted() @ obj.matrix_world
            faces_local = sm.world_faces(obj, to_local)
            recs = self.space_records[obj.name]
            with sm.FaceData(obj) as fd:
                types = list(fd.values[sm.ATTR_TYPE])
                bcs = list(fd.values[sm.ATTR_BC])
            for fi, (pts_local, rec) in enumerate(zip(faces_local, recs)):
                label = f"{obj.name} face {fi}"
                surf = self.lookup_handle("getSurface", rec.handle)
                if not self.usable(pts_local, label):
                    if surf is not None:
                        surf.remove()  # the face degenerated: drop its old surface too
                        self.counts["removed"] += 1
                    continue
                pts_world = [tuple(frame @ Vector(p)) for p in pts_local]
                st = sm.effective_type(types[fi], pts_world)
                bc = sm.effective_bc(bcs[fi], st, pts_world, sp.ground_level, sp.tolerance)
                if surf is None:
                    surf = self.new_planar(self.os.model.Surface, pts_local, label)
                    if surf is None:
                        continue
                elif not surf.setVertices(self.pts(pts_local)):
                    self.warn(f"{label}: OpenStudio rejected the vertices (non-planar?).")
                if rec.name:
                    surf.setName(rec.name)
                surf.setSpace(space)
                surf.setSurfaceType(st)
                self.set_construction(surf, rec.construction, label)

                entry = (surf, frame)
                if rec.handle:
                    self.surface_by_handle.setdefault(rec.handle, entry)
                self.surface_by_ref[f"{obj.name}#{rec.sid}"] = entry
                self.face_entries.append((obj, rec, surf, bc, label))
                self.parent_candidates.setdefault(obj.name, []).append((pts_world, surf, frame))
                self.counts["surfaces"] += 1

    def resolve_surface(self, ref: str):
        if not ref:
            return None
        if ref in self.surface_by_handle:
            return self.surface_by_handle[ref][0]
        if ref in self.surface_by_ref:
            return self.surface_by_ref[ref][0]
        return None

    def export_boundaries(self) -> None:
        for obj, rec, surf, bc, label in self.face_entries:
            if bc == "Surface":
                adj = self.resolve_surface(rec.adjacent)
                if adj is not None and adj.handle() != surf.handle():
                    if not surf.setAdjacentSurface(adj):
                        self.warn(f"{label}: could not set adjacent surface '{adj.nameString()}'.")
                elif not surf.adjacentSurface().is_initialized():
                    self.warn(
                        f"{label}: boundary is 'Surface' but it has no matched partner "
                        "(was it split or moved?); exported with the default boundary. "
                        "Run Intersect & Match to re-pair it."
                    )
                    surf.assignDefaultBoundaryCondition()
            else:
                if surf.adjacentSurface().is_initialized():
                    surf.resetAdjacentSurface()
                if surf.outsideBoundaryCondition() != bc:
                    surf.setOutsideBoundaryCondition(bc)
            exposed = bc == "Outdoors"
            surf.setSunExposure("SunExposed" if exposed and rec.sun_exposure else "NoSun")
            surf.setWindExposure("WindExposed" if exposed and rec.wind_exposure else "NoWind")

    def find_parent(self, obj: bpy.types.Object, world_pts: List[geom.Vec3]):
        """(surface, frame, reversed) of the space face a sub-surface lies on."""
        space_obj = find_ancestor(obj, "SPACE")
        pools = []
        if space_obj is not None and space_obj.name in self.parent_candidates:
            pools.append(self.parent_candidates[space_obj.name])
        pools.append([c for lst in self.parent_candidates.values() for c in lst])
        tol = max(self.scene.openstudio.tolerance, 1e-3)
        for pool in pools:
            idx, rev = geom.find_parent_face(world_pts, [c[0] for c in pool], tol)
            if idx >= 0:
                return pool[idx][1], pool[idx][2], rev
        entry = self.surface_by_handle.get(obj.openstudio.parent_surface_handle)
        if entry is not None:
            return entry[0], entry[1], False
        return None

    def export_sub_surfaces(self) -> None:
        for obj in self.objs("SUB_SURFACE"):
            p = obj.openstudio
            world_pts = [tuple(v) for v in object_world_points(obj)]
            if len(world_pts) < 3:
                self.warn(f"{obj.name}: no polygon, skipped.")
                continue
            found = self.find_parent(obj, world_pts)
            if found is None:
                self.warn(f"{obj.name}: not on any space face (must be coplanar and inside a surface); skipped.")
                continue
            parent_surf, frame, reverse = found
            if reverse:
                world_pts = list(reversed(world_pts))
            local_t = to_local_tuples([Vector(v) for v in world_pts], frame)
            local = self.pts(local_t)
            sub = self.lookup("getSubSurface", obj)
            if sub is None:
                sub = self.new_planar(self.os.model.SubSurface, local_t, obj.name)
                if sub is None:
                    continue
            elif not sub.setVertices(local):
                self.warn(f"{obj.name}: OpenStudio rejected the vertices.")
            sub.setName(p.os_name or obj.name)
            if not sub.setSurface(parent_surf):
                self.warn(f"{obj.name}: could not attach to '{parent_surf.nameString()}'.")
            sub.setSubSurfaceType(p.sub_surface_type)
            self.set_construction(sub, p.construction_name, obj.name)
            self.written[obj.name] = sub
            self.counts["sub_surfaces"] += 1

    def _group_rel_for(self, kind: str, world: Matrix, space_entry) -> Matrix:
        if kind == "Site":
            return building_to_site(self.scene.openstudio.north_axis) @ world
        if space_entry is not None:
            return space_entry[1].inverted() @ world
        return world

    def export_groups(self) -> None:
        for obj in self.objs("SHADING_GROUP"):
            p = obj.openstudio
            group = self.lookup("getShadingSurfaceGroup", obj)
            if group is None:
                group = self.os.model.ShadingSurfaceGroup(self.model)
            kind = p.shading_type
            space_entry = self.space_for(obj) if kind == "Space" else None
            if kind == "Space":
                group.setSpace(space_entry[0])
            elif group.shadingSurfaceType() != kind:
                group.setShadingSurfaceType(kind)
            world = clean_matrix(obj.matrix_world)
            set_group_rel(group, self._group_rel_for(kind, world, space_entry))
            group.setName(p.os_name or obj.name)
            self.group_by_obj[obj.name] = (group, world)
            self.written[obj.name] = group

        for obj in self.objs("INTERIOR_PARTITION_GROUP"):
            p = obj.openstudio
            group = self.lookup("getInteriorPartitionSurfaceGroup", obj)
            if group is None:
                group = self.os.model.InteriorPartitionSurfaceGroup(self.model)
            space_entry = self.space_for(obj)
            group.setSpace(space_entry[0])
            world = clean_matrix(obj.matrix_world)
            set_group_rel(group, self._group_rel_for("Space", world, space_entry))
            group.setName(p.os_name or obj.name)
            self.group_by_obj[obj.name] = (group, world)
            self.written[obj.name] = group

    def default_group(self, obj: bpy.types.Object, partition: bool) -> Tuple[object, Matrix]:
        """A group for a tagged face that has no group empty above it."""
        p = obj.openstudio
        if partition:
            space_entry = self.space_for(obj)
            key = f"IP:{space_entry[0].nameString()}"
            if key not in self.default_groups:
                g = self.os.model.InteriorPartitionSurfaceGroup(self.model)
                g.setSpace(space_entry[0])
                self.default_groups[key] = (g, space_entry[1])
            return self.default_groups[key]

        kind = p.shading_type or "Building"
        space_entry = self.space_for(obj) if kind == "Space" else None
        key = f"SH:{kind}:{space_entry[0].nameString() if space_entry else ''}"
        if key not in self.default_groups:
            g = self.os.model.ShadingSurfaceGroup(self.model)
            if space_entry is not None:
                g.setSpace(space_entry[0])
                world = space_entry[1]
            else:
                g.setShadingSurfaceType(kind)
                world = Matrix.Identity(4)
            set_group_rel(g, self._group_rel_for(kind, world, space_entry))
            self.default_groups[key] = (g, world)
        return self.default_groups[key]

    def export_shading_and_partitions(self) -> None:
        for role, group_role, getter, partition in (
            ("SHADING_SURFACE", "SHADING_GROUP", "getShadingSurface", False),
            ("INTERIOR_PARTITION", "INTERIOR_PARTITION_GROUP", "getInteriorPartitionSurface", True),
        ):
            for obj in self.objs(role):
                p = obj.openstudio
                world_pts = object_world_points(obj)
                if len(world_pts) < 3:
                    self.warn(f"{obj.name}: no polygon, skipped.")
                    continue
                g_obj = find_ancestor(obj, group_role)
                entry = self.group_by_obj.get(g_obj.name) if g_obj is not None else None
                if entry is None:
                    entry = self.default_group(obj, partition)
                group, frame = entry
                local_t = to_local_tuples(world_pts, frame)
                local = self.pts(local_t)
                mo = self.lookup(getter, obj)
                if mo is None:
                    cls = self.os.model.InteriorPartitionSurface if partition else self.os.model.ShadingSurface
                    mo = self.new_planar(cls, local_t, obj.name)
                    if mo is None:
                        continue
                elif not mo.setVertices(local):
                    self.warn(f"{obj.name}: OpenStudio rejected the vertices.")
                mo.setName(p.os_name or obj.name)
                if partition:
                    mo.setInteriorPartitionSurfaceGroup(group)
                    self.counts["interior_partitions"] += 1
                else:
                    mo.setShadingSurfaceGroup(group)
                    self.counts["shading_surfaces"] += 1
                self.set_construction(mo, p.construction_name, obj.name)
                self.written[obj.name] = mo

    def export_weather_file(self):
        """Attach the weather file chosen in step 1, as the OpenStudio Application does."""
        raw = self.scene.openstudio.epw_filepath
        if not raw:
            return
        path = os.path.abspath(bpy.path.abspath(raw))
        if not os.path.isfile(path):
            self.warn(f"Weather file not found, not attached: {path}")
            return
        wf = self.model.weatherFile()
        if wf.is_initialized() and wf.get().path().is_initialized() and os.path.normcase(
                os.path.abspath(str(wf.get().path().get()))) == os.path.normcase(path):
            return
        try:
            epw = self.os.EpwFile(self.os.toPath(path))
            self.os.model.WeatherFile.setWeatherFile(self.model, epw)
        except Exception as exc:  # unreadable file: export the rest
            self.warn(f"Could not attach weather file {os.path.basename(path)}: {exc}")

    def run(self) -> Dict[str, int]:
        sp = self.scene.openstudio
        building = self.model.getBuilding()
        building.setName(sp.building_name or "Building 1")
        building.setNorthAxis(float(sp.north_axis))
        self.export_weather_file()
        site = self.model.getSite()
        site.setName(sp.site_name or "Site 1")
        site.setLatitude(float(sp.latitude))
        site.setLongitude(float(sp.longitude))
        site.setTimeZone(float(sp.time_zone))
        site.setElevation(float(sp.elevation))

        self.space_objs = self.objs("SPACE")
        for obj in self.space_objs:
            self.space_records[obj.name] = sm.ensure_face_records(obj)
        legacy = self.objs("SURFACE")
        if legacy:
            self.warn(f"{len(legacy)} legacy single-face Surface object(s) ignored; convert them with New Space from Mesh.")

        self.remove_deleted()
        self.export_building_defaults()
        self.export_spaces()
        from . import thermostats

        self.counts["thermostats"] = thermostats.write(self.model, self.scene, self.warn)
        self.export_surfaces()
        self.export_boundaries()
        self.export_sub_surfaces()
        self.export_groups()
        self.export_shading_and_partitions()
        return self.counts


def export_osm(
    context,
    filepath: str,
    base_path: Optional[str] = None,
    update_scene: bool = True,
) -> Dict[str, int]:
    """Export OpenStudio-tagged Blender objects to an .osm file.

    base_path: the model to update in place. Defaults to the scene's linked .osm;
        an empty string forces a brand-new model.
    update_scene: write new handles back to Blender objects and link the scene to
        ``filepath`` so the next export round-trips against it.
    """
    os_mod = sdk.get_openstudio()
    scene = context.scene
    sp = scene.openstudio
    if context.mode != "OBJECT" and context.active_object is not None:
        bpy.ops.object.mode_set(mode="OBJECT")
    context.view_layer.update()

    if base_path is None:
        base_path = bpy.path.abspath(sp.osm_filepath) if sp.osm_filepath else ""

    warnings: List[str] = []
    if base_path and os.path.isfile(base_path):
        model = load_model(base_path)
    else:
        if base_path:
            warnings.append(f"Linked model '{base_path}' not found; exporting geometry into a new model.")
        model = os_mod.model.Model()

    exporter = _Exporter(os_mod, model, scene)
    counts = exporter.run()
    warnings.extend(exporter.warnings)

    if not model.save(os_mod.path(filepath), True):
        raise RuntimeError(f"OpenStudio failed to save model to: {filepath}")

    if update_scene:
        for obj_name, mo in exporter.written.items():
            obj = scene.objects.get(obj_name)
            if obj is not None:
                obj.openstudio.os_handle = str(mo.handle())
                if obj.openstudio.role == "SUB_SURFACE":
                    parent = mo.surface()
                    if parent.is_initialized():
                        obj.openstudio.parent_surface_handle = str(parent.get().handle())
        for obj, rec, surf, _bc, _label in exporter.face_entries:
            rec.handle = str(surf.handle())
            rec.name = surf.nameString()
            adj = surf.adjacentSurface()
            rec.adjacent = str(adj.get().handle()) if adj.is_initialized() else ""
        sp.osm_filepath = filepath

    sp.last_status = (
        f"Exported {counts['spaces']} spaces, {counts['surfaces']} surfaces, "
        f"{counts['sub_surfaces']} sub-surfaces"
        + (f" ({len(warnings)} warning(s))" if warnings else "")
    )
    counts["warnings"] = warnings
    counts["space_handles"] = {
        name: str(space.handle()) for name, (space, _frame) in exporter.space_by_obj.items()
    }
    # "<object name>#<face sid>" -> surface handle in the written file
    counts["surface_handles"] = {
        f"{obj.name}#{rec.sid}": str(surf.handle()) for obj, rec, surf, _bc, _label in exporter.face_entries
    }
    return counts
