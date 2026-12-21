"""Headless Blender round-trip tests for OpenStudio for Blender.

Requires the OpenStudio Python SDK importable by Blender's Python (installed into
Blender, or on PYTHONPATH). Run:

    blender --background --factory-startup --python tests/test_roundtrip_blender.py

Exit code is non-zero on failure.
"""

import os
import shutil
import sys
import tempfile
import traceback
import unittest

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.dirname(HERE)
PKG = "openstudio_blender"

_TMP = tempfile.mkdtemp(prefix="os_blender_test_")
shutil.copytree(SRC, os.path.join(_TMP, PKG), ignore=shutil.ignore_patterns("tests", "__pycache__"))
sys.path.insert(0, _TMP)

import importlib  # noqa: E402

addon = importlib.import_module(PKG)
addon.register()
osm_io = importlib.import_module(PKG + ".core.osm_io")
operations = importlib.import_module(PKG + ".core.operations")
sm = importlib.import_module(PKG + ".core.space_mesh")
materials_mod = importlib.import_module(PKG + ".core.materials")
inspect_mod = importlib.import_module(PKG + ".core.inspect")
overlay_mod = importlib.import_module(PKG + ".core.overlay")
window_overlay_mod = importlib.import_module(PKG + ".core.window_overlay")
geomod = importlib.import_module(PKG + ".core.geometry")
wt = importlib.import_module(PKG + ".core.window_tool")
library = importlib.import_module(PKG + ".core.library")
edit_ctx = importlib.import_module(PKG + ".core.edit_context")
osapp = importlib.import_module(PKG + ".core.osapp")
surface_filter = importlib.import_module(PKG + ".core.surface_filter")
matching = importlib.import_module(PKG + ".core.matching")
constructions = importlib.import_module(PKG + ".core.constructions")
duplicates = importlib.import_module(PKG + ".core.duplicates")
import openstudio as osm  # noqa: E402


def _abs_points(planar, transform):
    return [transform * p for p in planar.vertices()]


def _pt_list(points):
    return [(p.x(), p.y(), p.z()) for p in points]


TOL = 1e-4  # Blender stores mesh vertices as float32
# a sample weather file from the OpenStudio Application, if installed
EPW = os.environ.get("OS_TEST_EPW", "C:/openstudioapplication-1.11.1/Resources/ShoeboxModel/ShoeboxExample/files/USA_CO_Golden-NREL.724666_TMY3.epw")


def _close(a, b):
    """Deep compare with float tolerance."""
    if isinstance(a, float) or isinstance(b, float):
        return abs(a - b) <= TOL
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(_close(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_close(a[k], b[k]) for k in a)
    return a == b


def _snapshot(path):
    """Geometry + key non-geometry facts of a model, keyed by object name, in building coords."""
    model = osm_io.load_model(path)
    snap = {"surfaces": {}, "sub_surfaces": {}, "shading": {}, "partitions": {}}
    for s in model.getSurfaces():
        sp = s.space().get()
        snap["surfaces"][s.nameString()] = {
            "pts": _pt_list(_abs_points(s, sp.transformation())),
            "space": sp.nameString(),
            "type": s.surfaceType(),
            "bc": s.outsideBoundaryCondition(),
            "adj": s.adjacentSurface().get().nameString() if s.adjacentSurface().is_initialized() else "",
            "cons": s.construction().get().nameString() if s.construction().is_initialized() else "",
        }
    for s in model.getSubSurfaces():
        sp = s.space().get()
        snap["sub_surfaces"][s.nameString()] = {
            "pts": _pt_list(_abs_points(s, sp.transformation())),
            "type": s.subSurfaceType(),
            "parent": s.surface().get().nameString(),
        }
    for s in model.getShadingSurfaces():
        g = s.shadingSurfaceGroup().get()
        snap["shading"][s.nameString()] = {
            "pts": _pt_list(_abs_points(s, g.buildingTransformation())),
            "kind": g.shadingSurfaceType(),
        }
    for s in model.getInteriorPartitionSurfaces():
        g = s.interiorPartitionSurfaceGroup().get()
        snap["partitions"][s.nameString()] = _pt_list(_abs_points(s, g.buildingTransformation()))
    snap["zones"] = sorted((z.nameString(), z.multiplier()) for z in model.getThermalZones())
    snap["air_loops"] = len(model.getAirLoopHVACs())
    snap["constructions"] = len(model.getConstructionBases())
    snap["schedules"] = len(model.getSchedules())
    snap["space_types"] = sorted(s.nameString() for s in model.getSpaceTypes())
    snap["north"] = round(model.getBuilding().northAxis(), 6)
    return snap


def _make_source(path):
    """exampleModel + non-trivial transforms on spaces, shading and partition groups."""
    m = osm.model.exampleModel()
    m.getBuilding().setNorthAxis(20.0)
    sp = sorted(m.getSpaces(), key=lambda s: s.nameString())[0]
    sp.setXOrigin(1.5)
    sp.setYOrigin(-2.0)
    sp.setDirectionofRelativeNorth(15.0)
    sp.thermalZone().get().setMultiplier(3)

    site = osm.model.ShadingSurfaceGroup(m)
    site.setShadingSurfaceType("Site")
    site.setXOrigin(30.0)
    site.setDirectionofRelativeNorth(10.0)
    pts = osm.Point3dVector()
    for p in [(0, 0, 5), (0, 4, 5), (4, 4, 5), (4, 0, 5)]:
        pts.append(osm.Point3d(*p))
    sh = osm.model.ShadingSurface(pts, m)
    sh.setName("Site Canopy")
    sh.setShadingSurfaceGroup(site)

    spg = osm.model.ShadingSurfaceGroup(m)
    spg.setSpace(sp)
    spg.setXOrigin(2.0)
    spg.setZOrigin(1.0)
    pts = osm.Point3dVector()
    for p in [(0, 0, 2), (0, 1, 2), (1, 1, 2), (1, 0, 2)]:
        pts.append(osm.Point3d(*p))
    sh2 = osm.model.ShadingSurface(pts, m)
    sh2.setName("Space Overhang")
    sh2.setShadingSurfaceGroup(spg)

    ipg = osm.model.InteriorPartitionSurfaceGroup(m)
    ipg.setSpace(sp)
    ipg.setYOrigin(3.0)
    pts = osm.Point3dVector()
    for p in [(1, 1, 0), (1, 1, 2), (3, 1, 2), (3, 1, 0)]:
        pts.append(osm.Point3d(*p))
    ip = osm.model.InteriorPartitionSurface(pts, m)
    ip.setName("Partition A")
    ip.setInteriorPartitionSurfaceGroup(ipg)

    # Explicit (non-default) construction on one surface
    surf = sorted(sp.surfaces(), key=lambda s: s.nameString())[0]
    cons = m.getConstructions()[0]
    surf.setConstruction(cons)
    assert m.save(osm.path(path), True)
    return surf.nameString(), cons.nameString()


def _reset_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _os_objects(role):
    return [o for o in bpy.context.scene.objects if o.openstudio.role == role]


def _space(name):
    return next(o for o in _os_objects("SPACE") if o.openstudio.os_name == name)


def _surface_count():
    return sum(len(o.data.polygons) for o in _os_objects("SPACE"))


def _plane(name, corners):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(corners, [], [list(range(len(corners)))])
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.update()
    return obj


class RoundTripTests(unittest.TestCase):
    def setUp(self):
        _reset_scene()
        self.tmp = tempfile.mkdtemp(prefix="os_rt_")
        self.src = os.path.join(self.tmp, "source.osm")
        self.cons_surface, self.cons_name = _make_source(self.src)

    def assertSnapshotsEqual(self, a, b):
        for key in ("surfaces", "sub_surfaces", "shading", "partitions"):
            self.assertEqual(sorted(a[key]), sorted(b[key]), f"{key}: names differ")
            for name in a[key]:
                self.assertTrue(_close(a[key][name], b[key][name]), f"{key}/{name}: {a[key][name]} != {b[key][name]}")
        for key in ("zones", "air_loops", "constructions", "schedules", "space_types", "north"):
            self.assertEqual(a[key], b[key], f"{key} differs")

    def test_import_export_is_lossless(self):
        osm_io.import_osm(bpy.context, self.src)
        out = os.path.join(self.tmp, "out.osm")
        counts = osm_io.export_osm(bpy.context, out)
        self.assertEqual(counts["warnings"], [])
        before, after = _snapshot(self.src), _snapshot(out)
        self.assertSnapshotsEqual(before, after)
        self.assertGreater(after["air_loops"], 0, "HVAC must survive export")
        self.assertEqual(after["surfaces"][self.cons_surface]["cons"], self.cons_name)
        self.assertTrue(any(s["bc"] == "Surface" and s["adj"] for s in after["surfaces"].values()))

    def test_import_twice_replaces(self):
        osm_io.import_osm(bpy.context, self.src)
        n = len(bpy.context.scene.objects)
        osm_io.import_osm(bpy.context, self.src)
        self.assertEqual(len(bpy.context.scene.objects), n)

    def test_import_places_groups_in_building_coords(self):
        osm_io.import_osm(bpy.context, self.src)
        snap = _snapshot(self.src)
        self.assertEqual(len(_os_objects("SHADING_SURFACE")), len(snap["shading"]))
        self.assertEqual(len(_os_objects("INTERIOR_PARTITION")), len(snap["partitions"]))
        for role, key in (("SHADING_SURFACE", "shading"), ("INTERIOR_PARTITION", "partitions")):
            for obj in _os_objects(role):
                pts = [obj.matrix_world @ obj.data.vertices[i].co for i in obj.data.polygons[0].vertices]
                got = [(p.x, p.y, p.z) for p in pts]
                expected = snap[key][obj.openstudio.os_name]
                expected = expected["pts"] if isinstance(expected, dict) else expected
                self.assertTrue(_close(got, expected), f"{obj.name}: {got} != {expected}")

    def test_edits_delete_move_add_and_match(self):
        osm_io.import_osm(bpy.context, self.src)
        # delete a window
        win = _os_objects("SUB_SURFACE")[0]
        win_name = win.openstudio.os_name
        bpy.data.objects.remove(win, do_unlink=True)
        # move a shading empty
        g = next(o for o in _os_objects("SHADING_SURFACE") if o.openstudio.os_name == "Site Canopy").parent
        g.location.x += 5.0
        # add a new space from a cube sitting on top of nothing
        bpy.ops.mesh.primitive_cube_add(size=2.0, location=(100.0, 0.0, 1.0))
        cube = bpy.context.active_object
        res = operations.create_space_from_mesh(bpy.context, cube, "New Box")
        self.assertEqual(res["surfaces"], 6)
        # add a second box sharing a wall and match them
        bpy.ops.mesh.primitive_cube_add(size=2.0, location=(102.0, 0.0, 1.0))
        operations.create_space_from_mesh(bpy.context, bpy.context.active_object, "New Box 2")
        matched = operations.match_surfaces_in_scene(bpy.context)
        self.assertGreaterEqual(matched["matched_pairs"], 1)

        out = os.path.join(self.tmp, "edited.osm")
        osm_io.export_osm(bpy.context, out)
        snap = _snapshot(out)
        self.assertNotIn(win_name, snap["sub_surfaces"])
        new_surfs = [s for s in snap["surfaces"].values() if s["space"] in ("New Box", "New Box 2")]
        self.assertEqual(len(new_surfs), 12)
        self.assertEqual(sum(1 for s in new_surfs if s["bc"] == "Surface" and s["adj"]), 2)
        self.assertGreater(snap["air_loops"], 0)
        canopy = snap["shading"]["Site Canopy"]["pts"]
        before = _snapshot(self.src)["shading"]["Site Canopy"]["pts"]
        self.assertAlmostEqual(canopy[0][0] - before[0][0], 5.0, places=3)
        # handles were written back: a second export changes nothing
        out2 = os.path.join(self.tmp, "edited2.osm")
        osm_io.export_osm(bpy.context, out2)
        self.assertSnapshotsEqual(snap, _snapshot(out2))

    def test_duplicated_object_becomes_new_surface(self):
        osm_io.import_osm(bpy.context, self.src)
        shade = next(o for o in _os_objects("SHADING_SURFACE") if o.openstudio.os_name == "Site Canopy")
        dup = shade.copy()
        dup.data = shade.data.copy()
        dup.openstudio.os_name = "Site Canopy Copy"
        shade.users_collection[0].objects.link(dup)
        out = os.path.join(self.tmp, "dup.osm")
        osm_io.export_osm(bpy.context, out)
        snap = _snapshot(out)
        self.assertIn("Site Canopy", snap["shading"])
        self.assertIn("Site Canopy Copy", snap["shading"])

    def test_intersect_and_match_does_not_duplicate(self):
        osm_io.import_osm(bpy.context, self.src)
        n_spaces = len(_os_objects("SPACE"))
        n_surfaces = _surface_count()
        operations.intersect_and_match_via_sdk(bpy.context, os.path.join(self.tmp, "work.osm"))
        self.assertEqual(len(_os_objects("SPACE")), n_spaces)
        self.assertGreaterEqual(_surface_count(), n_surfaces)
        self.assertLess(_surface_count(), 2 * n_surfaces)
        self.assertEqual(bpy.context.scene.openstudio.osm_filepath, self.src)
        out = os.path.join(self.tmp, "after_intersect.osm")
        osm_io.export_osm(bpy.context, out)
        self.assertGreater(_snapshot(out)["air_loops"], 0)

    def test_new_model_export(self):
        osm_io.import_osm(bpy.context, self.src)
        out = os.path.join(self.tmp, "fresh.osm")
        osm_io.export_osm(bpy.context, out, base_path="")
        before, after = _snapshot(self.src), _snapshot(out)
        for key in ("surfaces", "sub_surfaces", "shading", "partitions"):
            self.assertEqual(sorted(before[key]), sorted(after[key]))
            for name in before[key]:
                b, a = before[key][name], after[key][name]
                self.assertTrue(_close(b["pts"] if isinstance(b, dict) else b, a["pts"] if isinstance(a, dict) else a), name)
        self.assertEqual(after["air_loops"], 0)

    # -- New Space from Mesh ------------------------------------------------

    def _faces(self, name):
        """[(world points, type, bc)] of a space's faces."""
        obj = _space(name)
        return [(pts, t, b) for pts, (t, b) in zip(sm.world_faces(obj), sm.face_infos(obj, bpy.context.scene))]

    def test_space_from_concave_mesh_faces_outward(self):
        """L-shaped prism with every face wound inward: the old centroid test got this wrong."""
        _reset_scene()
        foot = [(0, 0), (10, 0), (10, 2), (2, 2), (2, 10), (0, 10)]
        h = 3.0
        verts = [(x, y, 0.0) for x, y in foot] + [(x, y, h) for x, y in foot]
        n = len(foot)
        faces = [list(range(n)), list(range(2 * n - 1, n - 1, -1))]  # floor up, roof down (inward)
        for i in range(n):
            j = (i + 1) % n
            faces.append([i, n + i, n + j, j])  # inward walls
        mesh = bpy.data.meshes.new("L")
        mesh.from_pydata(verts, [], faces)
        obj = bpy.data.objects.new("L", mesh)
        bpy.context.scene.collection.objects.link(obj)
        res = operations.create_space_from_mesh(bpy.context, obj, "L Space")
        self.assertEqual(res["surfaces"], 8)
        self.assertEqual(res["warnings"], [])

        for pts, st, bc in self._faces("L Space"):
            nrm = geomod.polygon_normal_newell(pts)
            c = geomod.polygon_centroid(pts)
            probe = (c[0] + 0.1 * nrm[0], c[1] + 0.1 * nrm[1], c[2] + 0.1 * nrm[2])
            if st == "Wall":
                self.assertFalse(geomod.is_point_inside_polygon_2d(probe[:2], foot), f"wall {c} faces inward")
            elif st == "Floor":
                self.assertLess(nrm[2], -0.99)
                self.assertEqual(bc, "Ground")
            else:
                self.assertGreater(nrm[2], 0.99)
                self.assertEqual(bc, "Outdoors")

        out = os.path.join(self.tmp, "l.osm")
        osm_io.export_osm(bpy.context, out, base_path="")
        model = osm_io.load_model(out)  # keep the model alive while using its objects
        sp = model.getSpaceByName("L Space").get()
        self.assertAlmostEqual(sp.floorArea(), 36.0, places=3)
        self.assertAlmostEqual(sp.volume(), 108.0, places=2)

    def test_space_from_triangulated_mesh_merges_faces(self):
        _reset_scene()
        bpy.ops.mesh.primitive_cube_add(size=2.0, location=(0.0, 0.0, 1.0))
        cube = bpy.context.active_object
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.quads_convert_to_tris()
        bpy.ops.object.mode_set(mode="OBJECT")
        self.assertEqual(len(cube.data.polygons), 12)
        res = operations.create_space_from_mesh(bpy.context, cube, "Tri")
        self.assertEqual(res["surfaces"], 6)
        bpy.ops.mesh.primitive_cube_add(size=2.0, location=(10.0, 0.0, 1.0))
        tri2 = bpy.context.active_object
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.quads_convert_to_tris()
        bpy.ops.object.mode_set(mode="OBJECT")
        res = operations.create_space_from_mesh(bpy.context, tri2, "Tri Keep", merge_coplanar=False)
        self.assertEqual(res["surfaces"], 12)

    def test_space_ground_detection_uses_ground_level(self):
        _reset_scene()
        bpy.ops.mesh.primitive_cube_add(size=2.0, location=(0.0, 0.0, 1.0))
        operations.create_space_from_mesh(bpy.context, bpy.context.active_object, "Ground Floor")
        bpy.ops.mesh.primitive_cube_add(size=2.0, location=(0.0, 0.0, 3.0))
        operations.create_space_from_mesh(bpy.context, bpy.context.active_object, "Upper")
        bpy.ops.mesh.primitive_cube_add(size=2.0, location=(0.0, 0.0, -1.0))
        operations.create_space_from_mesh(bpy.context, bpy.context.active_object, "Basement")

        def bcs(name, kind):
            return {bc for _pts, st, bc in self._faces(name) if st == kind}

        self.assertEqual(bcs("Ground Floor", "Floor"), {"Ground"})
        self.assertEqual(bcs("Upper", "Floor"), {"Outdoors"})
        self.assertEqual(bcs("Basement", "Floor"), {"Ground"})
        self.assertEqual(bcs("Basement", "Wall"), {"Ground"})
        self.assertEqual(bcs("Ground Floor", "Wall"), {"Outdoors"})

        bpy.context.scene.openstudio.ground_level = 2.0
        bpy.ops.mesh.primitive_cube_add(size=2.0, location=(5.0, 0.0, 3.0))
        operations.create_space_from_mesh(bpy.context, bpy.context.active_object, "On Podium")
        self.assertEqual(bcs("On Podium", "Floor"), {"Ground"})

    def test_space_from_open_mesh_warns(self):
        _reset_scene()
        bpy.ops.mesh.primitive_cube_add(size=2.0, location=(0.0, 0.0, 1.0))
        cube = bpy.context.active_object
        import bmesh

        bm = bmesh.new()
        bm.from_mesh(cube.data)
        bm.faces.ensure_lookup_table()
        bmesh.ops.delete(bm, geom=[bm.faces[0]], context="FACES_ONLY")
        bm.to_mesh(cube.data)
        bm.free()
        res = operations.create_space_from_mesh(bpy.context, cube, "Open")
        self.assertEqual(res["surfaces"], 5)
        self.assertTrue(any("not closed" in w for w in res["warnings"]))

    # -- v0.3: space meshes and modeling tools --------------------------------

    def test_import_builds_one_mesh_per_space_and_registry(self):
        osm_io.import_osm(bpy.context, self.src)
        snap = _snapshot(self.src)
        self.assertEqual(_os_objects("SURFACE"), [])
        self.assertEqual(_surface_count(), len(snap["surfaces"]))
        sp = bpy.context.scene.openstudio
        self.assertEqual(len(sp.thermal_zones), len(snap["zones"]))
        self.assertEqual(sorted(i.name for i in sp.space_types), snap["space_types"])
        self.assertGreater(len(sp.constructions), 0)
        for obj in _os_objects("SPACE"):
            recs = sm.ensure_face_records(obj)
            self.assertTrue(all(r.handle for r in recs))

    def test_split_face_becomes_new_surface(self):
        """Faces cut in Edit Mode copy os_sid; the copy must become a new Surface."""
        import bmesh

        osm_io.import_osm(bpy.context, self.src)
        obj = _os_objects("SPACE")[0]
        name = obj.openstudio.os_name
        before = len(obj.data.polygons)
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        xs = [v.co.x for v in bm.verts]
        mid = (min(xs) + max(xs)) / 2.0 + 0.123
        bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], plane_co=(mid, 0, 0), plane_no=(1, 0, 0))
        bm.to_mesh(obj.data)
        bm.free()
        added = len(obj.data.polygons) - before
        self.assertGreater(added, 0)
        out = os.path.join(self.tmp, "split.osm")
        res = osm_io.export_osm(bpy.context, out)
        # Halves of a cut interior wall lose their partner; that must be reported.
        self.assertTrue(all("Intersect & Match" in w for w in res["warnings"]), res["warnings"])
        model = osm_io.load_model(out)
        space = model.getSpaceByName(name).get()
        self.assertEqual(len(space.surfaces()), before + added)
        src_model = osm_io.load_model(self.src)
        self.assertAlmostEqual(space.volume(), src_model.getSpaceByName(name).get().volume(), places=2)
        self.assertGreater(len(model.getAirLoopHVACs()), 0)

    def test_face_overrides_export(self):
        _plane("Footprint", [(0, 0, 0), (10, 0, 0), (10, 6, 0), (0, 6, 0)])
        res = operations.create_spaces_from_diagram(bpy.context, [bpy.data.objects["Footprint"]], 3.0, 1)
        obj = res["spaces"][0]
        # select only the roof
        for poly in obj.data.polygons:
            poly.select = poly.normal.z > 0.9
        operations.set_face_values(bpy.context, obj, boundary="Adiabatic", surface_type="RoofCeiling")
        out = os.path.join(self.tmp, "ovr.osm")
        osm_io.export_osm(bpy.context, out)
        snap = _snapshot(out)
        roofs = [s for s in snap["surfaces"].values() if s["type"] == "RoofCeiling"]
        self.assertEqual([r["bc"] for r in roofs], ["Adiabatic"])
        self.assertEqual(sorted(s["bc"] for s in snap["surfaces"].values()).count("Outdoors"), 4)

    def test_spaces_from_diagram_two_floors(self):
        _plane("West", [(0, 0, 0), (10, 0, 0), (10, 6, 0), (0, 6, 0)])
        _plane("East", [(10, 0, 0), (20, 0, 0), (20, 6, 0), (10, 6, 0)])
        objs = [bpy.data.objects["West"], bpy.data.objects["East"]]
        res = operations.create_spaces_from_diagram(bpy.context, objs, 3.5, 2, "Level")
        self.assertEqual(len(res["spaces"]), 4)
        self.assertEqual(res["warnings"], [])
        self.assertEqual(res["matched_pairs"], 4)  # 2 shared walls + 2 floor/ceiling pairs
        sp = bpy.context.scene.openstudio
        self.assertEqual(sorted(i.name for i in sp.building_stories), ["Level 1", "Level 2"])
        out = os.path.join(self.tmp, "diagram.osm")
        osm_io.export_osm(bpy.context, out)
        model = osm_io.load_model(out)
        spaces = list(model.getSpaces())
        self.assertEqual(len(spaces), 4)
        for s in spaces:
            self.assertAlmostEqual(s.floorArea(), 60.0, places=3)
            self.assertAlmostEqual(s.volume(), 210.0, places=2)
            self.assertTrue(s.thermalZone().is_initialized())
        bcs = sorted(s.outsideBoundaryCondition() for s in model.getSurfaces())
        self.assertEqual(bcs.count("Surface"), 8)
        self.assertEqual(bcs.count("Ground"), 2)
        self.assertEqual(sum(1 for s in model.getSurfaces() if s.surfaceType() == "RoofCeiling" and s.outsideBoundaryCondition() == "Outdoors"), 2)
        stories = sorted((st.nameString(), len(st.spaces())) for st in model.getBuildingStorys())
        self.assertEqual(stories, [("Level 1", 2), ("Level 2", 2)])

    def test_add_windows_by_wwr(self):
        _plane("Box", [(0, 0, 0), (10, 0, 0), (10, 6, 0), (0, 6, 0)])
        operations.create_spaces_from_diagram(bpy.context, [bpy.data.objects["Box"]], 3.0, 1)
        work = os.path.join(self.tmp, "wwr_work.osm")
        res = operations.add_windows_by_wwr(bpy.context, work, None, 0.3, 0.8)
        self.assertEqual(res["windows"], 4)
        self.assertEqual(len(_os_objects("SUB_SURFACE")), 4)
        res = operations.add_windows_by_wwr(bpy.context, work, None, 0.3, 0.8, replace_existing=True)
        self.assertEqual(res["windows"], 4)
        self.assertEqual(len(_os_objects("SUB_SURFACE")), 4)
        out = os.path.join(self.tmp, "wwr.osm")
        osm_io.export_osm(bpy.context, out)
        model = osm_io.load_model(out)
        walls = [s for s in model.getSurfaces() if s.surfaceType() == "Wall"]
        self.assertEqual(len(walls), 4)
        for w in walls:
            self.assertAlmostEqual(w.windowToWallRatio(), 0.3, places=3)
            self.assertAlmostEqual(min(p.z() for p in w.subSurfaces()[0].vertices()), 0.8, places=3)

    def test_manual_window_finds_parent_face(self):
        _plane("Box", [(0, 0, 0), (10, 0, 0), (10, 6, 0), (0, 6, 0)])
        operations.create_spaces_from_diagram(bpy.context, [bpy.data.objects["Box"]], 3.0, 1)
        # south wall is y = 0; draw one window with the wrong (inward) winding
        win = _plane("Win", [(2, 0, 1), (2, 0, 2), (4, 0, 2), (4, 0, 1)])
        bpy.context.view_layer.objects.active = win
        operations.convert_selected_to_subsurface(bpy.context, "OperableWindow")
        self.assertIsNotNone(win.parent)
        stray = _plane("Stray", [(2, 3, 1), (2, 3, 2), (4, 3, 2), (4, 3, 1)])
        stray.openstudio.role = "SUB_SURFACE"
        out = os.path.join(self.tmp, "win.osm")
        res = osm_io.export_osm(bpy.context, out)
        self.assertTrue(any("Stray" in w for w in res["warnings"]))
        model = osm_io.load_model(out)
        subs = list(model.getSubSurfaces())
        self.assertEqual(len(subs), 1)
        sub = subs[0]
        self.assertEqual(sub.subSurfaceType(), "OperableWindow")
        parent = sub.surface().get()
        self.assertEqual(parent.surfaceType(), "Wall")
        self.assertGreater(sub.outwardNormal().dot(parent.outwardNormal()), 0.99)
        issues = operations.validate_scene_geometry(bpy.context)
        self.assertTrue(any(name == "Stray" for name, _msg, _face in issues))

    def test_set_space_attributes_and_zone_per_space(self):
        _plane("Box", [(0, 0, 0), (10, 0, 0), (10, 6, 0), (0, 6, 0)])
        res = operations.create_spaces_from_diagram(bpy.context, [bpy.data.objects["Box"]], 3.0, 3, zone_per_space=False)
        spaces = res["spaces"]
        operations.set_space_attributes(bpy.context, spaces[:2], {"thermal_zone": "Core", "space_type": "Office", "floor_multiplier": 2})
        self.assertEqual(operations.zone_per_space(bpy.context, spaces), 1)
        out = os.path.join(self.tmp, "attrs.osm")
        osm_io.export_osm(bpy.context, out)
        model = osm_io.load_model(out)
        zones = sorted((z.nameString(), len(z.spaces()), z.multiplier()) for z in model.getThermalZones())
        self.assertEqual(zones[0], ("Core", 2, 2))
        self.assertEqual(len(zones), 2)
        self.assertEqual(sum(1 for s in model.getSpaces() if s.spaceType().is_initialized() and s.spaceType().get().nameString() == "Office"), 2)

    def test_render_modes_use_color_attribute(self):
        osm_io.import_osm(bpy.context, self.src)
        mats_before = len(bpy.data.materials)
        for mode in ("SURFACE_TYPE", "BOUNDARY_CONDITION", "THERMAL_ZONE", "SPACE_TYPE", "BUILDING_STORY", "CONSTRUCTION"):
            n = materials_mod.apply_render_mode(bpy.context, mode)
            self.assertGreater(n, 0, mode)
        self.assertEqual(len(bpy.data.materials), mats_before)
        obj = _os_objects("SPACE")[0]
        self.assertIsNotNone(obj.data.color_attributes.get("os_color"))

    def test_zero_length_extrude_does_not_break_export(self):
        _plane("Box", [(0, 0, 0), (10, 0, 0), (10, 6, 0), (0, 6, 0)])
        obj = operations.create_spaces_from_diagram(bpy.context, [bpy.data.objects["Box"]], 3.0, 1)["spaces"][0]
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="DESELECT")
        bpy.ops.object.mode_set(mode="OBJECT")
        obj.data.polygons[2].select = True
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.extrude_region_move(TRANSFORM_OT_translate={"value": (0, 0, 0)})
        res = osm_io.export_osm(bpy.context, os.path.join(self.tmp, "zero.osm"))
        self.assertEqual(res["surfaces"], 6)
        self.assertTrue(any("skipped" in w for w in res["warnings"]))

    # -- v0.4: inspection ---------------------------------------------------

    def _face_color(self, obj, face_index):
        attr = obj.data.color_attributes["os_color"]
        li = obj.data.polygons[face_index].loop_indices[0]
        return tuple(round(c, 4) for c in attr.data[li].color)

    def _box(self, name="Box", x0=0.0, floors=1):
        _plane(name, [(x0, 0, 0), (x0 + 10, 0, 0), (x0 + 10, 6, 0), (x0, 6, 0)])
        return operations.create_spaces_from_diagram(bpy.context, [bpy.data.objects[name]], 3.0, floors)["spaces"]

    def test_legend_counts_and_color_override(self):
        osm_io.import_osm(bpy.context, self.src)
        sp = bpy.context.scene.openstudio
        sp.render_mode = "SURFACE_TYPE"
        legend = {i.name: i.count for i in sp.legend}
        self.assertEqual(legend["Wall"] + legend["Floor"] + legend["RoofCeiling"], _surface_count())
        obj = _os_objects("SPACE")[0]
        wall = next(i for i, (t, _b) in enumerate(sm.face_infos(obj, bpy.context.scene)) if t == "Wall")
        sp.legend["Wall"].color = (1.0, 0.0, 1.0, 1.0)  # user edits the swatch
        self.assertEqual(self._face_color(obj, wall), (1.0, 0.0, 1.0, 1.0))
        materials_mod.apply_render_mode(bpy.context, "SURFACE_TYPE")
        self.assertEqual(self._face_color(obj, wall), (1.0, 0.0, 1.0, 1.0), "override must persist")
        materials_mod.reset_overrides(bpy.context)
        self.assertNotEqual(self._face_color(obj, wall), (1.0, 0.0, 1.0, 1.0))

    def test_live_recolor_on_attribute_change(self):
        spaces = self._box(floors=2)
        sp = bpy.context.scene.openstudio
        sp.render_mode = "THERMAL_ZONE"
        a, b = spaces
        before = self._face_color(a, 0)
        a.openstudio.thermal_zone = b.openstudio.thermal_zone
        self.assertEqual(self._face_color(a, 0), self._face_color(b, 0))
        self.assertNotEqual(self._face_color(a, 0), before)
        a.openstudio.thermal_zone = "Brand New Zone"
        self.assertIn("Brand New Zone", sp.legend)

    def test_recolor_when_leaving_edit_mode(self):
        obj = self._box()[0]
        bpy.context.scene.openstudio.render_mode = "SURFACE_TYPE"
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="DESELECT")
        import bmesh

        bm = bmesh.from_edit_mesh(obj.data)
        bm.faces.ensure_lookup_table()
        top = max(bm.faces, key=lambda f: f.calc_center_median().z)
        top.select = True
        bmesh.update_edit_mesh(obj.data)
        bpy.ops.mesh.extrude_region_move(TRANSFORM_OT_translate={"value": (0, 0, 2.0)})
        materials_mod.on_depsgraph_update(bpy.context.scene)  # handler sees Edit Mode
        bpy.ops.object.mode_set(mode="OBJECT")
        materials_mod.on_depsgraph_update(bpy.context.scene)  # handler sees it leave
        self.assertEqual(len(obj.data.polygons), 10)
        wall_color = materials_mod.color_for(bpy.context.scene, "SURFACE_TYPE", "Wall")
        infos = sm.face_infos(obj, bpy.context.scene)
        for i, (t, _b) in enumerate(infos):
            if t == "Wall":
                self.assertEqual(self._face_color(obj, i), tuple(round(c, 4) for c in wall_color))

    def test_filters_hide_by_category_and_story(self):
        osm_io.import_osm(bpy.context, self.src)
        sp = bpy.context.scene.openstudio
        sp.show_shading = False
        self.assertTrue(all(o.hide_get() for o in _os_objects("SHADING_SURFACE")))
        self.assertFalse(any(o.hide_get() for o in _os_objects("SPACE")))
        bpy.ops.openstudio.show_all()
        self.assertFalse(any(o.hide_get() for o in _os_objects("SHADING_SURFACE")))
        _reset_scene()
        self._box(floors=3)
        sp = bpy.context.scene.openstudio
        sp.story_filter = "Story 2"
        visible = [o.openstudio.building_story for o in _os_objects("SPACE") if not o.hide_get()]
        self.assertEqual(visible, ["Story 2"])

    def test_validation_list_selects_face(self):
        obj = self._box()[0]
        obj.data.vertices[0].co.z += 0.3  # warp a corner: two faces become non-planar
        obj.data.update()
        bpy.ops.openstudio.validate_geometry()
        sp = bpy.context.scene.openstudio
        self.assertGreater(len(sp.issues), 0)
        idx = next(i for i, it in enumerate(sp.issues) if it.face >= 0)
        sp.active_issue = idx  # clicking the list item
        self.assertIs(bpy.context.view_layer.objects.active, obj)
        selected = [p.index for p in obj.data.polygons if p.select]
        self.assertEqual(selected, [sp.issues[idx].face])

    def test_surface_search(self):
        osm_io.import_osm(bpy.context, self.src)
        snap = _snapshot(self.src)
        res = inspect_mod.search(bpy.context, "SURFACE", surface_type="Wall", boundary="Surface")
        expected = sum(1 for s in snap["surfaces"].values() if s["type"] == "Wall" and s["bc"] == "Surface")
        self.assertEqual(res["faces"], expected)
        self.assertGreater(expected, 0)
        sel = sum(sum(1 for p in o.data.polygons if p.select) for o in _os_objects("SPACE"))
        self.assertEqual(sel, expected)
        res = inspect_mod.search(bpy.context, "SURFACE", construction=self.cons_name)
        self.assertEqual(res["faces"], 1)
        res = inspect_mod.search(bpy.context, "SUB_SURFACE", sub_surface_type="Door")
        self.assertEqual(res["faces"], sum(1 for s in snap["sub_surfaces"].values() if s["type"] == "Door"))
        self.assertTrue(all(o.select_get() for o in res["objects"]))

    def test_summary_areas_and_wwr_by_orientation(self):
        self._box(floors=2)
        operations.add_windows_by_wwr(bpy.context, os.path.join(self.tmp, "w.osm"), None, 0.3, 0.9)
        sp = bpy.context.scene.openstudio
        data = inspect_mod.compute_summary(bpy.context.scene)
        self.assertEqual(data["spaces"], 2)
        self.assertAlmostEqual(data["floor_area"], 120.0, places=3)
        self.assertAlmostEqual(data["volume"], 360.0, places=2)
        self.assertAlmostEqual(data["ext_wall"]["South"], 60.0, places=3)  # 10 m x 3 m x 2 floors
        self.assertAlmostEqual(data["ext_wall"]["East"], 36.0, places=3)
        for o in ("North", "East", "South", "West"):
            self.assertAlmostEqual(data["wwr"][o], 0.3, places=3)
        self.assertAlmostEqual(data["roof_area"], 60.0, places=3)
        self.assertEqual(data["stories"], {"Story 1": 60.0, "Story 2": 60.0})
        # Rotating the building 90° clockwise turns the long south facade to the west
        sp.north_axis = 90.0
        data = inspect_mod.compute_summary(bpy.context.scene)
        self.assertAlmostEqual(data["ext_wall"]["West"], 60.0, places=3)
        # multipliers count
        for o in _os_objects("SPACE"):
            o.openstudio.floor_multiplier = 3
        self.assertAlmostEqual(inspect_mod.compute_summary(bpy.context.scene)["floor_area"], 360.0, places=3)
        inspect_mod.refresh_summary(bpy.context.scene)
        self.assertIsNotNone(inspect_mod.cached_summary(bpy.context.scene))

    def test_site_round_trip_and_epw(self):
        epw = os.path.join(self.tmp, "x.epw")
        with open(epw, "w", encoding="utf-8") as fh:
            fh.write("LOCATION,Boulder,CO,USA,TMY3,724699,40.02,-105.25,-7.0,1634.0\nDESIGN CONDITIONS,0\n")
        sp = bpy.context.scene.openstudio
        sp.epw_filepath = epw
        self.assertEqual(bpy.ops.openstudio.site_from_epw(), {"FINISHED"})
        self.assertAlmostEqual(sp.latitude, 40.02, places=4)
        self._box()
        out = os.path.join(self.tmp, "site.osm")
        osm_io.export_osm(bpy.context, out)
        model = osm_io.load_model(out)
        site = model.getSite()
        self.assertAlmostEqual(site.latitude(), 40.02, places=4)
        self.assertAlmostEqual(site.longitude(), -105.25, places=4)
        self.assertAlmostEqual(site.timeZone(), -7.0, places=4)
        self.assertAlmostEqual(site.elevation(), 1634.0, places=2)
        self.assertEqual(site.nameString(), "Boulder")
        _reset_scene()
        osm_io.import_osm(bpy.context, out)
        self.assertAlmostEqual(bpy.context.scene.openstudio.longitude, -105.25, places=4)

    def test_north_arrow(self):
        nx, ny = overlay_mod.north_vector(0.0)
        self.assertAlmostEqual(nx, 0.0)
        self.assertAlmostEqual(ny, 1.0)
        nx, ny = overlay_mod.north_vector(90.0)  # building +Y points east -> true north is -X
        self.assertAlmostEqual(nx, -1.0)
        self.assertAlmostEqual(ny, 0.0, places=6)
        self.assertEqual(len(overlay_mod.arrow_segments(30.0, 5.0)), 6)
        sp = bpy.context.scene.openstudio
        sp.show_north_arrow = True
        sp.north_axis = 45.0
        sp.show_north_arrow = False

    def test_window_split_off_a_space_face(self):
        """Guide recipe: duplicate a wall face, separate it (P), shrink it, tag it."""
        import bmesh

        obj = self._box()[0]
        osm_io.export_osm(bpy.context, os.path.join(self.tmp, "pre.osm"))  # space has handles now
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.mode_set(mode="EDIT")
        bm = bmesh.from_edit_mesh(obj.data)
        bpy.ops.mesh.select_all(action="DESELECT")
        min(bm.faces, key=lambda f: f.normal.y).select = True  # south wall
        bmesh.update_edit_mesh(obj.data)
        bpy.ops.mesh.duplicate()
        bpy.ops.mesh.separate(type="SELECTED")
        bpy.ops.object.mode_set(mode="OBJECT")
        win = next(o for o in bpy.context.selected_objects if o is not obj)
        for o in bpy.context.selected_objects:
            o.select_set(o is win)
        bpy.context.view_layer.objects.active = win
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.transform.resize(value=(0.6, 0.6, 0.6))
        bpy.ops.object.mode_set(mode="OBJECT")
        self.assertEqual(bpy.ops.openstudio.tag_subsurface(sub_surface_type="FixedWindow"), {"FINISHED"})
        p = win.openstudio
        self.assertEqual((p.role, p.os_handle, len(p.surfaces)), ("SUB_SURFACE", "", 0))
        self.assertNotEqual(p.os_name, obj.openstudio.os_name)
        self.assertNotIn("os_sid", win.data.attributes)
        out = os.path.join(self.tmp, "win.osm")
        osm_io.export_osm(bpy.context, out)
        model = osm_io.load_model(out)
        self.assertEqual(len(model.getSpaces()), 1)
        self.assertEqual(len(model.getSurfaces()), 6)
        subs = model.getSubSurfaces()
        self.assertEqual(len(subs), 1)
        self.assertAlmostEqual(subs[0].grossArea(), 30.0 * 0.36, places=3)
        self.assertLess(subs[0].surface().get().outwardNormal().y(), -0.99)

    def test_tag_many_shading_faces_at_once(self):
        """Guide recipe: a neighbour box split into single faces, all tagged in one click."""
        space = self._box()[0]
        bpy.ops.mesh.primitive_cube_add(size=4, location=(30, 0, 2))
        nb = bpy.context.active_object
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.edge_split(type="EDGE")
        bpy.ops.mesh.separate(type="LOOSE")
        bpy.ops.object.mode_set(mode="OBJECT")
        parts = [o for o in bpy.context.selected_objects if o.type == "MESH"]
        self.assertEqual(len(parts), 6)
        space.select_set(True)  # a space selected by accident must not be tagged
        bpy.context.view_layer.objects.active = nb
        self.assertEqual(bpy.ops.openstudio.tag_shading(), {"FINISHED"})
        self.assertTrue(all(o.openstudio.role == "SHADING_SURFACE" for o in parts))
        self.assertEqual(space.openstudio.role, "SPACE")
        out = os.path.join(self.tmp, "shade.osm")
        osm_io.export_osm(bpy.context, out)
        model = osm_io.load_model(out)
        self.assertEqual(len(model.getShadingSurfaces()), 6)
        self.assertEqual(len(model.getSpaces()), 1)

    def test_windows_drawn_in_wall_openings(self):
        wo = importlib.import_module(PKG + ".core.wall_openings")
        self._box()
        bpy.ops.openstudio.add_windows_wwr("EXEC_DEFAULT", wwr=0.4)
        space = _os_objects("SPACE")[0]
        wins = _os_objects("SUB_SURFACE")
        self.assertEqual(len(wins), 4)
        scene = bpy.context.scene
        self.assertEqual(wo.rebuild(scene), 4)
        self.assertEqual(sorted(wo.CUT), sorted(w.name for w in wins))
        # Blender draws them: the overlay has nothing left to draw
        self.assertEqual(window_overlay_mod.window_triangles(scene)[0], [])
        # the displayed walls have openings exactly the size of the windows
        dg = bpy.context.evaluated_depsgraph_get()
        shown = sum(p.area for p in space.evaluated_get(dg).data.polygons)
        full = sum(p.area for p in space.data.polygons)
        glass = sum(sum(p.area for p in w.data.polygons) * w.matrix_world.to_scale()[0] ** 2 for w in wins)
        self.assertAlmostEqual(shown, full - glass, places=2)
        self.assertEqual(len(space.data.polygons), 6)  # the mesh itself is untouched
        # coloured like the wall they replace
        ev = space.evaluated_get(dg).data
        wall_color = materials_mod.color_for(scene, "SURFACE_TYPE", "Wall")
        colors = {tuple(round(c, 3) for c in d.color) for d in ev.color_attributes["os_color"].data}
        self.assertIn(tuple(round(c, 3) for c in wall_color), colors)
        # a hidden window leaves no hole
        wins[0].hide_set(True)
        self.assertEqual(wo.rebuild(scene), 3)
        wins[0].hide_set(False)
        # editing the space: its windows go back to the overlay, drawn over the wall
        bpy.context.view_layer.objects.active = space
        bpy.ops.object.mode_set(mode="EDIT")
        self.assertEqual(wo.rebuild(scene), 0)
        pos, col = window_overlay_mod.window_triangles(scene)
        self.assertEqual(len(pos), 4 * 2 * 3)
        for x, y, _z in pos:
            self.assertLess(min(abs(x), abs(x - 10), abs(y), abs(y - 6)), 1e-5)
        bpy.ops.object.mode_set(mode="OBJECT")
        self.assertEqual(wo.rebuild(scene), 4)
        # switched off: no openings at all
        scene.openstudio.draw_windows_on_top = False
        self.assertEqual(len(wo.CUT), 0)
        self.assertNotIn(wo.ATTR_CUT, space.data.attributes)
        scene.openstudio.draw_windows_on_top = True
        self.assertEqual(len(wo.CUT), 4)
        # v0.4.1 scenes: the old Displace offset is removed on the next repaint
        wins[1].modifiers.new(materials_mod.OFFSET_MODIFIER, "DISPLACE")
        materials_mod.apply_render_mode(bpy.context, scene.openstudio.render_mode)
        self.assertNotIn(materials_mod.OFFSET_MODIFIER, wins[1].modifiers)
        # export is unchanged
        out = os.path.join(self.tmp, "open.osm")
        osm_io.export_osm(bpy.context, out)
        model = osm_io.load_model(out)
        self.assertEqual((len(model.getSurfaces()), len(model.getSubSurfaces())), (6, 4))

    def test_inspector_lists_and_selects_windows_on_a_face(self):
        ui_mod = importlib.import_module(PKG + ".ui")
        self._box()
        bpy.ops.openstudio.add_windows_wwr("EXEC_DEFAULT", wwr=0.4)
        space = _os_objects("SPACE")[0]
        scene = bpy.context.scene
        faces = sm.world_faces(space)
        found = [ui_mod._sub_surfaces_on(scene, space, f) for f in faces]
        self.assertEqual(sorted(len(f) for f in found), [0, 0, 1, 1, 1, 1])  # one per wall
        win = next(f for f in found if f)[0]
        self._select_only(space)
        bpy.context.view_layer.objects.active = space
        bpy.ops.object.mode_set(mode="EDIT")
        self.assertEqual(bpy.ops.openstudio.select_object("EXEC_DEFAULT", name=win.name), {"FINISHED"})
        self.assertEqual(space.mode, "OBJECT")
        self.assertEqual(bpy.context.active_object, win)
        self.assertEqual(list(bpy.context.selected_objects), [win])

    def test_thermal_zones_are_clear(self):
        spaces = self._box(floors=2)
        scene = bpy.context.scene
        zones = [o.openstudio.thermal_zone for o in spaces]
        self.assertTrue(all(zones))  # Create Spaces from Diagram makes one per space
        self.assertEqual(len(set(zones)), 2)
        self.assertEqual(bpy.ops.openstudio.zone_per_space(), {"FINISHED"})
        self.assertIn("already have a thermal zone", scene.openstudio.last_status)
        self.assertEqual([o.openstudio.thermal_zone for o in spaces], zones)
        # a space without a zone is reported by Validate Geometry
        spaces[0].openstudio.thermal_zone = ""
        bpy.ops.openstudio.validate_geometry()
        zone_issues = [i for i in scene.openstudio.issues if "thermal zone" in i.name]
        self.assertEqual([(i.object_name, i.severity) for i in zone_issues], [(spaces[0].name, "WARNING")])
        self._select_only(*spaces)
        bpy.ops.openstudio.zone_per_space()
        self.assertIn("Created 1 thermal zone(s)", scene.openstudio.last_status)
        self.assertTrue(spaces[0].openstudio.thermal_zone)
        # Render By Thermal Zone from the panel button
        bpy.ops.openstudio.apply_render_mode(mode="THERMAL_ZONE")
        self.assertEqual(scene.openstudio.render_mode, "THERMAL_ZONE")
        self.assertEqual(len(scene.openstudio.legend), 2)

    def test_first_wwr_shows_openings_at_once(self):
        """One OK in Add Windows by WWR is enough: walls are drawn with their openings."""
        wo = importlib.import_module(PKG + ".core.wall_openings")
        sf = importlib.import_module(PKG + ".core.surface_filter")
        for o in [o for o in bpy.data.objects if o.name == wo.HELPER]:
            bpy.data.objects.remove(o)  # a model that never had openings
        ng = bpy.data.node_groups.get(sf.NODE_GROUP)
        if ng is not None:
            bpy.data.node_groups.remove(ng)
        wo._STATE["sig"] = None
        self._box(floors=2)
        self._select_only(*_os_objects("SPACE"))
        bpy.context.view_layer.objects.active = _os_objects("SPACE")[0]
        bpy.ops.openstudio.add_windows_wwr("EXEC_DEFAULT", wwr=0.4)
        bpy.context.view_layer.update()  # what the viewport does next; no second click
        dg = bpy.context.evaluated_depsgraph_get()
        self.assertTrue(wo.CUT)
        for space in _os_objects("SPACE"):
            walls = sum(p.area for p in space.data.polygons if abs(p.normal.z) < 0.5)
            glass = sum(sum(p.area for p in w.data.polygons) * w.matrix_world.to_scale()[0] ** 2
                        for w in _os_objects("SUB_SURFACE") if materials_mod.space_of(w, bpy.context.scene) is space)
            shown = sum(p.area for p in space.evaluated_get(dg).data.polygons if abs(p.normal.z) < 0.5)
            self.assertAlmostEqual(shown, walls - glass, places=2, msg=space.name)

    def test_l_shaped_rooms_do_not_partly_touch(self):
        """An L-shaped room beside another, two floors: no false "partly touches"."""
        _plane("L", [(0, 0, 0), (10, 0, 0), (10, 1, 0), (1, 1, 0), (1, 10, 0), (0, 10, 0)])
        _plane("Sq", [(1, 1, 0), (10, 1, 0), (10, 10, 0), (1, 10, 0)])
        for name in ("L", "Sq"):
            operations.create_spaces_from_diagram(bpy.context, [bpy.data.objects[name]], 3.0, 2)
        bpy.ops.openstudio.match_surfaces()
        issues = matching.check(bpy.context.scene)
        self.assertEqual([m for _o, m, _f in issues if "touch" in m], [])
        # moved after matching: flagged, and Match Surfaces clears the stale matches
        top = max((o for o in _os_objects("SPACE") if o.name.startswith("Sq")), key=lambda o: o.matrix_world.translation.z)
        top.location.x += 2.0
        bpy.context.view_layer.update()
        self.assertTrue([m for _o, m, _f in matching.check(bpy.context.scene) if "no longer lines up" in m])
        bpy.ops.openstudio.match_surfaces()
        self.assertEqual([m for _o, m, _f in matching.check(bpy.context.scene) if "no longer lines up" in m], [])
        top.location.x -= 2.0
        bpy.context.view_layer.update()
        bpy.ops.openstudio.match_surfaces()
        self.assertEqual([m for _o, m, _f in matching.check(bpy.context.scene) if "touch" in m or "lines up" in m], [])
        # a real partial overlap is still found: a room above, shifted sideways
        _plane("Up", [(3, 1, 3), (12, 1, 3), (12, 10, 3), (3, 10, 3)])
        operations.create_spaces_from_diagram(bpy.context, [bpy.data.objects["Up"]], 3.0, 1, match=False)
        msgs = [m for _o, m, _f in matching.check(bpy.context.scene) if "partly touches" in m]
        self.assertTrue(msgs)

    def test_corridor_with_points_in_line_does_not_partly_touch(self):
        """A corridor outline with many points along one side (as from a DXF plan)."""
        side = [(4, y, 0) for y in (0, 1, 2, 3, 4, 5, 6, 7, 8)]
        _plane("Corr", [(3, 0, 0)] + side + [(3, 8, 0)])
        _plane("Off2", [(4, 3, 0), (6, 3, 0), (6, 4, 0), (4, 4, 0)])
        for name in ("Corr", "Off2"):
            operations.create_spaces_from_diagram(bpy.context, [bpy.data.objects[name]], 3.0, 2)
        bpy.ops.openstudio.match_surfaces()
        self.assertEqual([m for _o, m, _f in matching.check(bpy.context.scene) if "touch" in m], [])

    def test_space_left_in_place_is_reported_once(self):
        _plane("R", [(0, 0, 0), (6, 0, 0), (6, 8, 0), (0, 8, 0)])
        _plane("S", [(6, 0, 0), (10, 0, 0), (10, 8, 0), (6, 8, 0)])
        for name in ("R", "S"):
            operations.create_spaces_from_diagram(bpy.context, [bpy.data.objects[name]], 3.0, 1)
        space = _os_objects("SPACE")[0]
        bpy.ops.object.select_all(action="DESELECT")
        space.select_set(True)
        bpy.context.view_layer.objects.active = space
        bpy.ops.object.duplicate()  # a Shift+D cancelled: the copy stays in place
        duplicates.scan(bpy.context.scene)
        bpy.ops.openstudio.match_surfaces()
        self.assertIn("delete the extra copies", bpy.context.scene.openstudio.last_status)
        msgs = [m for _o, m, _f in matching.check(bpy.context.scene)]
        self.assertEqual(sum("same place" in m for m in msgs), 1, msgs)
        self.assertFalse([m for m in msgs if "run Match Surfaces" in m], msgs)

    def test_match_surfaces_says_when_intersect_is_needed(self):
        _plane("Big", [(0, 0, 0), (10, 0, 0), (10, 6, 0), (0, 6, 0)])
        operations.create_spaces_from_diagram(bpy.context, [bpy.data.objects["Big"]], 3.0, 1)
        bpy.ops.openstudio.match_surfaces()
        self.assertIn("not needed", bpy.context.scene.openstudio.last_status)
        _plane("A", [(0, 0, 3), (5, 0, 3), (5, 6, 3), (0, 6, 3)])
        operations.create_spaces_from_diagram(bpy.context, [bpy.data.objects["A"]], 3.0, 1)
        bpy.ops.openstudio.match_surfaces()
        self.assertIn("Intersect & Match", bpy.context.scene.openstudio.last_status)

    def test_standard_thermostats_per_zone(self):
        """Each zone gets its space type's thermostat; the larger space type wins in a shared zone."""
        thermostats = importlib.import_module(PKG + ".core.thermostats")
        court, garage = "NECB 2020 - Courthouse (whole building)", "NECB 2020 - Automotive facility (whole building)"
        _plane("A", [(0, 0, 0), (10, 0, 0), (10, 8, 0), (0, 8, 0)])
        _plane("B", [(10, 0, 0), (13, 0, 0), (13, 8, 0), (10, 8, 0)])
        _plane("C", [(13, 0, 0), (20, 0, 0), (20, 8, 0), (13, 8, 0)])
        for name in ("A", "B", "C"):
            operations.create_spaces_from_diagram(bpy.context, [bpy.data.objects[name]], 3.0, 1)
        a, b, c = (next(o for o in _os_objects("SPACE") if o.name.startswith(n)) for n in "ABC")
        a.openstudio.space_type, b.openstudio.space_type, c.openstudio.space_type = court, garage, garage
        b.openstudio.thermal_zone = a.openstudio.thermal_zone  # zone 1: 80 m² courthouse + 24 m² garage
        bpy.ops.object.select_all(action="DESELECT")
        self.assertEqual(bpy.ops.openstudio.apply_standard_thermostats(), {"FINISHED"})
        scene = bpy.context.scene
        self.assertEqual(thermostats.get(scene, a.openstudio.thermal_zone), "NECB 2020 - Thermostat NECB-A")
        self.assertEqual(thermostats.get(scene, c.openstudio.thermal_zone), "NECB 2020 - Thermostat NECB-E")
        self.assertIn("2 zone(s)", scene.openstudio.last_status)

        out = os.path.join(self.tmp, "tstat.osm")
        osm_io.export_osm(bpy.context, out, base_path="")
        model = osm_io.load_model(out)
        heat = {}
        for tz in model.getThermalZones():
            ts = tz.thermostatSetpointDualSetpoint()
            self.assertTrue(ts.is_initialized(), tz.nameString())
            heat[tz.nameString()] = ts.get().heatingSetpointTemperatureSchedule().get().nameString()
        self.assertEqual(heat[a.openstudio.thermal_zone], "NECB-A-Thermostat Setpoint-Heating")
        self.assertEqual(heat[c.openstudio.thermal_zone], "NECB-E-Thermostat Setpoint-Heating")

        # re-import keeps them; exporting again adds no copies
        osm_io.import_osm(bpy.context, out)
        self.assertEqual(thermostats.status(bpy.context.scene), (2, 2))
        osm_io.export_osm(bpy.context, out)
        self.assertEqual(len(osm_io.load_model(out).getThermostatSetpointDualSetpoints()), 2)

    def test_wwr_on_selected_walls_only(self):
        import bmesh

        obj = self._box()[0]
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_mode(type="FACE")
        bm = bmesh.from_edit_mesh(obj.data)
        bpy.ops.mesh.select_all(action="DESELECT")
        bm.faces.ensure_lookup_table()
        min(bm.faces, key=lambda f: f.normal.y).select = True  # south wall
        max(bm.faces, key=lambda f: f.normal.z).select = True  # roof: ignored
        bmesh.update_edit_mesh(obj.data)
        self.assertEqual(
            bpy.ops.openstudio.add_windows_wwr("EXEC_DEFAULT", wwr=0.4, scope="WALLS"), {"FINISHED"}
        )
        self.assertEqual(bpy.context.mode, "OBJECT")
        self.assertIn("1 selected face(s) ignored", bpy.context.scene.openstudio.last_status)
        out = os.path.join(self.tmp, "one.osm")
        osm_io.export_osm(bpy.context, out)
        model = osm_io.load_model(out)  # keep alive: SWIG objects die with their model
        subs = model.getSubSurfaces()
        self.assertEqual(len(subs), 1)
        wall = subs[0].surface().get()
        self.assertLess(wall.outwardNormal().y(), -0.99)
        self.assertAlmostEqual(subs[0].grossArea() / wall.grossArea(), 0.4, places=3)

    def test_wwr_by_story_and_by_space(self):
        self._box(floors=3)
        self.assertEqual(
            bpy.ops.openstudio.add_windows_wwr("EXEC_DEFAULT", wwr=0.3, scope="STORY", story="Story 2"), {"FINISHED"}
        )
        wins = _os_objects("SUB_SURFACE")
        self.assertEqual(len(wins), 4)
        self.assertEqual({w.parent.openstudio.building_story for w in wins}, {"Story 2"})
        # Selected Spaces adds to another floor; Story 2 keeps its windows
        top = next(o for o in _os_objects("SPACE") if o.openstudio.building_story == "Story 3")
        for o in bpy.context.selected_objects:
            o.select_set(False)
        top.select_set(True)
        bpy.context.view_layer.objects.active = top
        bpy.ops.openstudio.add_windows_wwr("EXEC_DEFAULT", wwr=0.3, scope="SPACES")
        stories = sorted(w.parent.openstudio.building_story for w in _os_objects("SUB_SURFACE"))
        self.assertEqual(stories, ["Story 2"] * 4 + ["Story 3"] * 4)
        self.assertEqual(
            bpy.ops.openstudio.add_windows_wwr("EXEC_DEFAULT", wwr=0.3, scope="STORY", story="Nope"), {"CANCELLED"}
        )

    def _pick(self, values, wanted):
        return str(values.index(wanted))

    def test_standard_space_types_and_construction_sets(self):
        idx = library.indexes()
        self.assertEqual(set(idx), {"necb2020", "ashrae_90_1_2019"})
        self.assertEqual(len(idx["necb2020"]["space_types"]), 307)
        self.assertEqual(len(idx["ashrae_90_1_2019"]["construction_sets"]), 7 * 19)
        a, b = self._box(floors=2)
        sp = bpy.context.scene.openstudio

        def select(obj):
            for o in bpy.context.selected_objects:
                o.select_set(False)
            obj.select_set(True)
            bpy.context.view_layer.objects.active = obj

        bts = library.building_types("necb2020")
        bt = self._pick(bts, "Space function")
        names = [i["space_type"] for i in library.space_types("necb2020", "Space function")]
        select(a)
        ok = bpy.ops.openstudio.assign_standard_space_type(
            "EXEC_DEFAULT", library="necb2020", building_type=bt,
            space_type=self._pick(names, "Office open plan"), apply_to="SELECTED",
        )
        self.assertEqual(ok, {"FINISHED"})
        self.assertEqual(a.openstudio.space_type, "NECB 2020 - Office open plan")
        self.assertIn("NECB 2020 - Office open plan", sp.space_types)
        # building default: a 90.1 space type, inherited by space b
        bts = library.building_types("ashrae_90_1_2019")
        office = [i["space_type"] for i in library.space_types("ashrae_90_1_2019", "Office")]
        bpy.ops.openstudio.assign_standard_space_type(
            "EXEC_DEFAULT", library="ashrae_90_1_2019", building_type=self._pick(bts, "Office"),
            space_type=self._pick(office, "WholeBuilding - Md Office"), apply_to="BUILDING",
        )
        self.assertEqual(sp.building_space_type, "90.1-2019 - Office - WholeBuilding - Md Office")
        cats = [i["category"] for i in library.construction_sets("necb2020", "6")]
        bpy.ops.openstudio.assign_standard_construction_set(
            "EXEC_DEFAULT", library="necb2020", climate_zone="6", construction_set="0", apply_to="BUILDING",
        )
        self.assertEqual(sp.building_construction_set, "NECB 2020 - Climate Zone 6 (HDD 4000-4999)")
        self.assertEqual(len(cats), 1)
        select(b)
        bpy.ops.openstudio.assign_standard_construction_set(
            "EXEC_DEFAULT", library="ashrae_90_1_2019", climate_zone="4A", construction_set="1", apply_to="SELECTED",
        )
        self.assertEqual(b.openstudio.construction_set,
                         "90.1-2019 - CZ 4A - Nonresidential - Steel-framed walls, insulated roof deck")
        # Render By Space Type: the standard's colour, and b shows the building's
        sp.render_mode = "SPACE_TYPE"
        self.assertEqual(materials_mod.space_face_keys(b, bpy.context.scene, "SPACE_TYPE")[0], sp.building_space_type)
        self.assertIsNone(library.rgb("NECB 2020 - Office open plan"), "NECB's all-white colour is skipped")
        md = "90.1-2019 - Office - WholeBuilding - Md Office"
        rgb = library.rgb(md)
        self.assertIsNotNone(rgb)
        lin = materials_mod.default_color("SPACE_TYPE", md)
        self.assertAlmostEqual(lin[0], materials_mod._srgb_to_linear(rgb)[0], places=6)

        out = os.path.join(self.tmp, "standards.osm")
        for _ in range(2):  # the second export updates the first in place: nothing duplicated
            osm_io.export_osm(bpy.context, out)
        model = osm_io.load_model(out)  # keep alive: SWIG objects die with their model
        self.assertEqual(sorted(s.nameString() for s in model.getSpaceTypes()),
                         ["90.1-2019 - Office - WholeBuilding - Md Office", "NECB 2020 - Office open plan"])
        st = model.getSpaceTypeByName("NECB 2020 - Office open plan").get()
        self.assertAlmostEqual(st.lightingPowerPerFloorArea().get(), 6.6, places=1)
        self.assertTrue(st.designSpecificationOutdoorAir().is_initialized())
        self.assertEqual(len(st.people()), 1)
        bldg = model.getBuilding()
        self.assertEqual(bldg.spaceType().get().nameString(), sp.building_space_type)
        self.assertEqual(bldg.defaultConstructionSet().get().nameString(), sp.building_construction_set)
        spaces = {s.nameString(): s for s in model.getSpaces()}
        sa, sb = spaces[a.openstudio.os_name], spaces[b.openstudio.os_name]
        self.assertEqual(sa.spaceType().get().nameString(), "NECB 2020 - Office open plan")
        self.assertTrue(sb.isSpaceTypeDefaulted())
        self.assertEqual(sb.spaceType().get().nameString(), sp.building_space_type)
        self.assertEqual(sb.defaultConstructionSet().get().nameString(), b.openstudio.construction_set)
        names = [s.nameString() for s in model.getScheduleRulesets()]
        self.assertEqual(len(names), len(set(names)))
        self.assertFalse([n for n in names if n.endswith(" 1")], "schedules copied twice")
        # walls get their construction from the sets: NECB zone 6 wall U = 0.240 W/m2-K
        wall = next(s for s in sa.surfaces() if s.surfaceType() == "Wall" and s.outsideBoundaryCondition() == "Outdoors")
        self.assertEqual(wall.construction().get().nameString(), "BTAP-Ext-Wall-Mass:U-0.24")

    def test_faces_from_plan(self):
        # an outline with loose interior lines in millimetres, as a DXF import gives them
        lines = [((0, 0), (10, 0)), ((10, 0), (10, 8)), ((10, 8), (0, 8)), ((0, 8), (0, 0)),
                 ((5, 0), (5, 8)), ((0, 4), (5, 4))]
        verts, edges = [], []
        for a, b in lines:
            edges.append((len(verts), len(verts) + 1))
            verts += [(a[0] * 1000, a[1] * 1000, 0), (b[0] * 1000, b[1] * 1000, 0)]
        me = bpy.data.meshes.new("PLAN")
        me.from_pydata(verts, edges, [])
        src = bpy.data.objects.new("PLAN_curve_", me)
        bpy.context.collection.objects.link(src)
        for o in bpy.context.selected_objects:
            o.select_set(False)
        src.select_set(True)
        bpy.context.view_layer.objects.active = src
        self.assertEqual(bpy.ops.openstudio.faces_from_plan(units="0.001"), {"FINISHED"})
        rooms = bpy.context.view_layer.objects.active
        self.assertEqual(rooms.name, "PLAN Rooms")
        self.assertEqual(sorted(round(p.area, 3) for p in rooms.data.polygons), [20.0, 20.0, 40.0])
        self.assertTrue(all(p.normal.z > 0.99 for p in rooms.data.polygons))
        self.assertTrue(src.hide_get())
        self.assertEqual(bpy.ops.openstudio.spaces_from_diagram(floor_height=3.0, num_floors=1), {"FINISHED"})
        self.assertIn("Created 3 space(s)", bpy.context.scene.openstudio.last_status)

    def test_isolate_and_edit_context(self):
        a = self._box("A")[0]
        b = self._box("B", x0=20)[0]
        south = self._face(b, lambda n: -n.y)
        bpy.ops.openstudio.draw_window("EXEC_DEFAULT", space=b.name, face_index=south, offset=2.0, sill=0.9, width=3.0, height=1.5)
        win = bpy.context.active_object
        sp = bpy.context.scene.openstudio
        # Isolate: selecting the window isolates its space
        for o in bpy.context.selected_objects:
            o.select_set(False)
        win.select_set(True)
        self.assertEqual(bpy.ops.openstudio.isolate_spaces(), {"FINISHED"})
        self.assertEqual(sp.isolated_spaces, b.name)
        self.assertTrue(a.hide_get())
        self.assertFalse(b.hide_get() or win.hide_get())
        bpy.ops.openstudio.show_all()
        self.assertFalse(a.hide_get())
        self.assertEqual(sp.isolated_spaces, "")
        # Edit Mode on A: B and its window become wireframe, and come back afterwards
        for o in bpy.context.selected_objects:
            o.select_set(False)
        a.select_set(True)
        bpy.context.view_layer.objects.active = a
        sp.edit_context = "WIRE"
        bpy.ops.object.mode_set(mode="EDIT")
        edit_ctx.sync(bpy.context)
        self.assertEqual((a.display_type, b.display_type, win.display_type), ("TEXTURED", "WIRE", "WIRE"))
        tris, _ = window_overlay_mod.window_triangles(bpy.context.scene)
        self.assertEqual(tris, [], "ghosted windows are not drawn on top")
        sp.edit_context = "HIDE"  # switching the option while editing
        self.assertEqual(b.display_type, "TEXTURED")
        self.assertTrue(b.hide_get() and win.hide_get())
        bpy.ops.object.mode_set(mode="OBJECT")
        edit_ctx.sync(bpy.context)
        self.assertFalse(b.hide_get() or win.hide_get())
        self.assertNotIn(edit_ctx.TAG, b)

    def test_open_in_openstudio(self):
        self._box("A")
        calls = []
        old = osapp.find_app, osapp.launch
        osapp.find_app = lambda configured="": "C:/fake/OpenStudioApp.exe"
        osapp.launch = lambda app, path: calls.append((app, path))
        try:
            path = os.path.join(self.tmp, "app.osm")
            self.assertEqual(bpy.ops.openstudio.open_in_openstudio("EXEC_DEFAULT", filepath=path), {"FINISHED"})
            self.assertTrue(os.path.isfile(path))
            self.assertEqual(calls, [("C:/fake/OpenStudioApp.exe", path)])
            self.assertEqual(bpy.path.abspath(bpy.context.scene.openstudio.osm_filepath), path)
            osapp.find_app = lambda configured="": None
            with self.assertRaisesRegex(RuntimeError, "not found"):
                bpy.ops.openstudio.open_in_openstudio("EXEC_DEFAULT", filepath=path)
        finally:
            osapp.find_app, osapp.launch = old
        self.assertEqual(osapp.launch_command("C:/x/OpenStudioApp.exe", "C:/m.osm"), ["C:/x/OpenStudioApp.exe", "C:/m.osm"])

    def _shown_faces(self, obj):
        dg = bpy.context.evaluated_depsgraph_get()
        return len(obj.evaluated_get(dg).data.polygons)

    def test_hide_surfaces_by_kind(self):
        low, top = sorted(self._box(floors=2), key=lambda o: o.matrix_world.translation.z)
        sp = bpy.context.scene.openstudio
        sp.draw_shared_once = False  # tested on its own below
        self.assertEqual((self._shown_faces(low), self._shown_faces(top)), (6, 6))
        sp.show_roofs = False
        self.assertEqual((self._shown_faces(low), self._shown_faces(top)), (6, 5))
        self.assertIsNone(low.modifiers.get(surface_filter.MODIFIER))
        sp.show_ceilings = False
        self.assertEqual((self._shown_faces(low), self._shown_faces(top)), (5, 5))
        sp.show_ext_walls = False
        self.assertEqual((self._shown_faces(low), self._shown_faces(top)), (1, 1))  # only the floors
        # the mesh data and the export are untouched
        self.assertEqual(len(top.data.polygons), 6)
        # ray casts hit the displayed mesh: map its face indices back
        dg = bpy.context.evaluated_depsgraph_get()
        ev = top.evaluated_get(dg).data
        ev_sid = ev.attributes[sm.ATTR_SID].data[0].value
        orig = surface_filter.original_face_index(top, 0)
        self.assertEqual(top.data.attributes[sm.ATTR_SID].data[orig].value, ev_sid)
        out = os.path.join(self.tmp, "hidden.osm")
        osm_io.export_osm(bpy.context, out)
        model = osm.model.Model.load(out).get()
        self.assertEqual(len(model.getSurfaces()), 12)
        bpy.ops.openstudio.show_all()
        self.assertEqual((self._shown_faces(low), self._shown_faces(top)), (6, 6))
        self.assertIsNone(top.modifiers.get(surface_filter.MODIFIER))
        self.assertIsNone(top.data.attributes.get(surface_filter.ATTR))

    def test_matched_partner_and_matching_check(self):
        low, top = sorted(self._box(floors=2), key=lambda o: o.matrix_world.translation.z)
        scene = bpy.context.scene
        ceiling = max(range(6), key=lambda i: sm.world_faces(low)[i][0][2] + sum(p[2] for p in sm.world_faces(low)[i]))
        floor = min(range(6), key=lambda i: sum(p[2] for p in sm.world_faces(top)[i]))
        self.assertEqual(matching.partner(scene, low, ceiling), (top, floor))
        self.assertEqual(matching.partner(scene, top, floor), (low, ceiling))
        self.assertTrue(matching.describe(scene, low, ceiling))
        self.assertEqual(matching.check(scene), [])
        # Select Matched Surface: from the ceiling, the floor above gets selected too
        for o in bpy.context.selected_objects:
            o.select_set(False)
        low.select_set(True)
        bpy.context.view_layer.objects.active = low
        bpy.ops.object.mode_set(mode="EDIT")
        import bmesh

        bm = bmesh.from_edit_mesh(low.data)
        bm.faces.ensure_lookup_table()
        for f in bm.faces:
            f.select_set(f.index == ceiling)
        bmesh.update_edit_mesh(low.data)
        self.assertEqual(bpy.ops.openstudio.select_matched(), {"FINISHED"})
        self.assertEqual(top.mode, "EDIT")
        sel = [f.index for f in bmesh.from_edit_mesh(top.data).faces if f.select]
        self.assertEqual(sel, [floor])
        bpy.ops.object.mode_set(mode="OBJECT")
        # a neighbour that touches the east wall exactly, and one that touches only part of it
        _plane("Next", [(10, 0, 0), (20, 0, 0), (20, 6, 0), (10, 6, 0)])
        operations.create_spaces_from_diagram(bpy.context, [bpy.data.objects["Next"]], 3.0, 1, match=False)
        _plane("Part", [(-4, 0, 0), (0, 0, 0), (0, 3, 0), (-4, 3, 0)])
        operations.create_spaces_from_diagram(bpy.context, [bpy.data.objects["Part"]], 3.0, 1, match=False)
        msgs = [m for _o, m, _f in matching.check(scene)]
        self.assertEqual(sum("are not matched; run Match Surfaces" in m for m in msgs), 1, msgs)
        self.assertEqual(sum("partly touches" in m for m in msgs), 1, msgs)
        # a Surface boundary that lost its partner
        sids = matching.face_sids(top)
        sm.records_by_sid(top)[sids[floor]].adjacent = ""
        msgs = [m for _o, m, _f in matching.check(scene)]
        self.assertTrue(any("not matched to any surface" in m for m in msgs), msgs)
        issues = operations.validate_scene_geometry(bpy.context)
        self.assertTrue(any("partly touches" in m for _o, m, _f in issues))

    def test_faces_from_plan_double_walls(self):
        lines = [((0, 0), (12.3, 0)), ((12.3, 0), (12.3, 8.3)), ((12.3, 8.3), (0, 8.3)), ((0, 8.3), (0, 0)),
                 ((0.3, 0.3), (12, 0.3)), ((12, 0.3), (12, 8)), ((12, 8), (0.3, 8)), ((0.3, 8), (0.3, 0.3)),
                 ((6.05, 0.3), (6.05, 8)), ((6.25, 0.3), (6.25, 8))]
        verts, edges = [], []
        for a, b in lines:
            edges.append((len(verts), len(verts) + 1))
            verts += [(a[0], a[1], 0), (b[0], b[1], 0)]
        me = bpy.data.meshes.new("WALLS")
        me.from_pydata(verts, edges, [])
        src = bpy.data.objects.new("WALLS_curve_", me)
        bpy.context.collection.objects.link(src)
        for o in bpy.context.selected_objects:
            o.select_set(False)
        src.select_set(True)
        bpy.context.view_layer.objects.active = src
        self.assertEqual(bpy.ops.openstudio.faces_from_plan(double_walls=True, exterior="OUTSIDE"), {"FINISHED"})
        rooms = bpy.context.view_layer.objects.active
        self.assertEqual(sorted(round(p.area, 3) for p in rooms.data.polygons), [51.045, 51.045])
        bpy.ops.openstudio.spaces_from_diagram(floor_height=3.0, num_floors=1)
        self.assertIn("matched 1 surface pair", bpy.context.scene.openstudio.last_status)

    def _face(self, space, pick):
        faces = sm.world_faces(space)
        return max(range(len(faces)), key=lambda i: pick(wt.FaceFrame(faces[i]).normal))

    def test_draw_window_on_wall_and_roof(self):
        space = self._box()[0]
        south = self._face(space, lambda n: -n.y)
        frame = wt.space_face_frame(space, south)
        self.assertEqual(frame.kind, "wall")
        self.assertAlmostEqual(frame.width, 10.0, places=4)
        self.assertAlmostEqual(frame.height, 3.0, places=4)
        self.assertAlmostEqual(frame.right.x, 1.0, places=6)  # seen from the south: x runs east
        x, y = frame.to_2d(frame.to_3d(2.5, 1.0))
        self.assertAlmostEqual(x, 2.5, places=5)
        self.assertAlmostEqual(y, 1.0, places=5)
        self.assertEqual(wt.rect_from_drag((4, 2), (1, 0.5)), (1, 0.5, 3, 1.5))
        # click: standard 1.2 x 1.5 window centred on the click, 0.9 m sill
        self.assertEqual(wt.rect_from_click(frame, (5.0, 1.0), "FixedWindow"), (4.4, 0.9, 1.2, 1.5))

        ok = bpy.ops.openstudio.draw_window(
            "EXEC_DEFAULT", space=space.name, face_index=south, offset=2.0, sill=0.9, width=3.0, height=1.5
        )
        self.assertEqual(ok, {"FINISHED"})
        win = bpy.context.active_object
        self.assertEqual(win.openstudio.role, "SUB_SURFACE")
        self.assertIs(win.parent, space)
        # too big and outside the wall: clamped inside it
        bpy.ops.openstudio.draw_window(
            "EXEC_DEFAULT", space=space.name, face_index=south, offset=8.0, sill=2.0, width=4.0, height=5.0
        )
        roof = self._face(space, lambda n: n.z)
        bpy.ops.openstudio.draw_window(
            "EXEC_DEFAULT", space=space.name, face_index=roof, offset=4.0, sill=2.0, width=1.0, height=1.0,
            sub_surface_type="Skylight",
        )
        floor = self._face(space, lambda n: -n.z)
        with self.assertRaisesRegex(RuntimeError, "floors"):  # bpy.ops raises on an ERROR report
            bpy.ops.openstudio.draw_window("EXEC_DEFAULT", space=space.name, face_index=floor)

        out = os.path.join(self.tmp, "drawn.osm")
        osm_io.export_osm(bpy.context, out)
        model = osm_io.load_model(out)  # keep alive: SWIG objects die with their model
        subs = sorted(model.getSubSurfaces(), key=lambda s: s.grossArea())
        self.assertEqual([s.subSurfaceType() for s in subs], ["Skylight", "FixedWindow", "FixedWindow"])
        self.assertAlmostEqual(subs[1].grossArea(), 4.5, places=3)
        self.assertAlmostEqual(subs[2].grossArea(), 4.0 * (3.0 - 0.04), places=3)
        for s in subs[1:]:
            self.assertLess(s.surface().get().outwardNormal().y(), -0.99)
            self.assertGreater(s.outwardNormal().dot(s.surface().get().outwardNormal()), 0.99)
        self.assertGreater(subs[0].surface().get().outwardNormal().z(), 0.99)
        xs = sorted(p[0] for p in _pt_list(_abs_points(subs[1], subs[1].space().get().transformation())))
        self.assertAlmostEqual(xs[0], 2.0, places=3)
        self.assertAlmostEqual(xs[-1], 5.0, places=3)

    # -- v0.6.1 ----------------------------------------------------------------

    def _select_only(self, *objs):
        for o in bpy.context.selected_objects:
            o.select_set(False)
        for o in objs:
            o.select_set(True)
        bpy.context.view_layer.objects.active = objs[0]

    def test_hide_and_paint_in_edit_mode(self):
        import bmesh

        low, top = sorted(self._box(floors=2), key=lambda o: o.matrix_world.translation.z)
        sp = bpy.context.scene.openstudio
        sp.show_roofs = False
        self._select_only(top)
        bpy.ops.object.mode_set(mode="EDIT")
        edit_ctx.sync(bpy.context)  # the depsgraph handler does this in the UI
        bm = bmesh.from_edit_mesh(top.data)
        self.assertEqual(sum(f.hide for f in bm.faces), 1)
        roof = next(f for f in bm.faces if f.hide)
        self.assertGreater(roof.normal.z, 0.9)
        # a face hidden by hand (H) stays hidden when the filter changes
        wall = next(f for f in bm.faces if abs(f.normal.z) < 0.1)
        wall.hide_set(True)
        bmesh.update_edit_mesh(top.data)
        sp.show_roofs = True
        bm = bmesh.from_edit_mesh(top.data)
        self.assertEqual([f.index for f in bm.faces if f.hide], [wall.index])
        sp.show_floors = False
        bm = bmesh.from_edit_mesh(top.data)
        self.assertEqual(sum(f.hide for f in bm.faces), 2)
        # Render By repaints the space being edited
        sp.render_mode = "BOUNDARY_CONDITION"
        bm = bmesh.from_edit_mesh(top.data)
        layer = bm.loops.layers.float_color.get(materials_mod.COLOR_ATTR)
        floor = min(bm.faces, key=lambda f: f.normal.z)
        got = tuple(round(c, 4) for c in floor.loops[0][layer])
        want = tuple(round(c, 4) for c in materials_mod.color_for(bpy.context.scene, "BOUNDARY_CONDITION", "Surface"))
        self.assertEqual(got, want)
        bpy.ops.object.mode_set(mode="OBJECT")
        sp.show_floors = True

    def test_inherited_construction(self):
        space = self._box()[0]
        scene = bpy.context.scene
        sp = scene.openstudio
        roof = constructions.key_for_surface("RoofCeiling", "Outdoors")
        self.assertEqual(constructions.inherited(scene, space, roof), ("", "", ""))
        cs = library.construction_sets("ashrae_90_1_2019", "5A")[0]
        sp.building_construction_set = cs["name"]
        name, set_name, level = constructions.inherited(scene, space, roof)
        self.assertEqual((name, set_name, level), (cs["constructions"]["ext.RoofCeiling"], cs["name"], "building"))
        self.assertTrue(constructions.describe(scene, space, roof)[0].startswith("Construction: Typical"))
        # the space's own set wins; interior and ground faces use their groups
        necb = library.construction_sets("necb2020", library.climate_zones("necb2020")[0])[0]
        space.openstudio.construction_set = necb["name"]
        self.assertEqual(constructions.inherited(scene, space, roof)[2], "space")
        self.assertEqual(constructions.inherited(scene, space, constructions.key_for_surface("Floor", "Ground"))[0],
                         necb["constructions"]["gnd.Floor"])
        self.assertEqual(constructions.inherited(scene, space, constructions.key_for_sub_surface("FixedWindow", "Outdoors"))[0],
                         necb["constructions"]["extsub.FixedWindow"])
        # a set Blender knows nothing about
        space.openstudio.construction_set = "My Set"
        self.assertEqual(constructions.inherited(scene, space, roof), ("?", "My Set", "space"))
        # an imported model's sets are read on import, and its constructions match the SDK's
        _reset_scene()
        model = osm.model.Model()
        cs_obj = osm.model.DefaultConstructionSet(model)
        cs_obj.setName("Imported Set")
        group = osm.model.DefaultSurfaceConstructions(model)
        mat = osm.model.StandardOpaqueMaterial(model)
        roof_c = osm.model.Construction(model)
        roof_c.setName("My Roof")
        roof_c.setLayers([mat])
        group.setRoofCeilingConstruction(roof_c)
        cs_obj.setDefaultExteriorSurfaceConstructions(group)
        model.getBuilding().setDefaultConstructionSet(cs_obj)
        path = os.path.join(self.tmp, "sets.osm")
        model.save(osm.path(path), True)
        osm_io.import_osm(bpy.context, path)
        self.assertEqual(constructions.inherited(bpy.context.scene, None, roof), ("My Roof", "Imported Set", "building"))

    def test_set_attributes_search_and_prefill(self):
        a, b = self._box(floors=2)
        a.openstudio.space_type = "Office"
        osm_io.registry_add(bpy.context.scene, "space_types", "Office")
        fn = importlib.import_module(PKG + ".operators")._attr_search("space_types", "space_types")
        names = [h[0] for h in fn(None, bpy.context, "office open")]
        self.assertIn("NECB 2020 - Office open plan", names)
        self.assertEqual(fn(None, bpy.context, "")[0], ("Office", "In the model"))
        # the dialog opens with the active space's values, nothing ticked
        self._select_only(a, b)
        bpy.ops.openstudio.set_space_attributes("EXEC_DEFAULT", set_space_type=True, space_type="NECB 2020 - Office open plan")
        self.assertEqual((a.openstudio.space_type, b.openstudio.space_type), ("NECB 2020 - Office open plan",) * 2)

    def test_copy_floor_with_duplicate(self):
        scene = bpy.context.scene
        low, top = sorted(self._box(floors=2), key=lambda o: o.matrix_world.translation.z)
        south = self._face(low, lambda n: -n.y)
        bpy.ops.openstudio.draw_window("EXEC_DEFAULT", space=low.name, face_index=south, offset=2.0, sill=0.9,
                                       width=3.0, height=1.5)
        osm_io.export_osm(bpy.context, os.path.join(self.tmp, "pre.osm"))  # handles everywhere
        self.assertTrue(low.openstudio.os_handle)
        duplicates.scan(scene)  # the depsgraph handler does this in the UI
        stories = (low.openstudio.building_story, top.openstudio.building_story)
        zones = (low.openstudio.thermal_zone, top.openstudio.thermal_zone)

        # Shift+D on the two spaces only (not their window), then up two floors
        self._select_only(low, top)
        bpy.ops.object.duplicate()
        c_low, c_top = sorted(bpy.context.selected_objects, key=lambda o: o.matrix_world.translation.z)
        duplicates.scan(scene)
        for o in (c_low, c_top):
            o.location.z += 6.0
        bpy.context.view_layer.update()
        duplicates.scan(scene)
        for c, o in ((c_low, low), (c_top, top)):
            self.assertEqual(c.openstudio.os_handle, "")
            self.assertNotEqual(c.openstudio.os_name, o.openstudio.os_name)
            self.assertTrue(all(not r.handle for r in c.openstudio.surfaces))
            self.assertNotIn(c.openstudio.thermal_zone, zones)
            self.assertNotIn(c.openstudio.building_story, stories)
        self.assertNotEqual(c_low.openstudio.building_story, c_top.openstudio.building_story)
        # the window came along, parented to the copy
        wins = [o for o in c_low.children if o.openstudio.role == "SUB_SURFACE"]
        self.assertEqual(len(wins), 1)
        self.assertAlmostEqual(wins[0].matrix_world.translation.z - next(
            o for o in low.children if o.openstudio.role == "SUB_SURFACE").matrix_world.translation.z, 6.0, places=4)
        # the copies are matched to each other, the originals still to each other
        ceiling = max(range(6), key=lambda i: sum(p[2] for p in sm.world_faces(c_low)[i]))
        self.assertEqual(matching.partner(scene, c_low, ceiling)[0], c_top)
        self.assertEqual(matching.partner(scene, low, ceiling)[0], top)
        # only the new contact (original roof / copied floor) is reported, to be matched
        issues = matching.check(scene)
        self.assertTrue(issues)
        self.assertTrue(all("Match Surfaces" in i[1] and i[0] in (top.name, c_low.name) for i in issues), issues)
        # deselecting settles the stories; moving afterwards no longer changes them
        self._select_only(low)
        duplicates.scan(scene)
        story = c_low.openstudio.building_story
        c_low.location.z += 1.0
        bpy.context.view_layer.update()
        duplicates.scan(scene)
        self.assertEqual(c_low.openstudio.building_story, story)
        c_low.location.z -= 1.0
        bpy.context.view_layer.update()

        out = os.path.join(self.tmp, "copied.osm")
        osm_io.export_osm(bpy.context, out)
        model = osm_io.load_model(out)
        self.assertEqual(len(model.getSpaces()), 4)
        self.assertEqual(len(model.getSubSurfaces()), 2)
        self.assertEqual(len(model.getThermalZones()), 4)
        self.assertEqual(len(model.getBuildingStorys()), 4)
        matched = [s for s in model.getSurfaces() if s.adjacentSurface().is_initialized()]
        self.assertEqual(len(matched), 4)  # two floor/ceiling pairs
        # Shift+D in place (no move) keeps the story
        self._select_only(low)
        bpy.ops.object.duplicate()
        c = bpy.context.active_object
        duplicates.scan(scene)
        self.assertEqual(c.openstudio.building_story, low.openstudio.building_story)


    def test_dragged_floor_copy_stays_one_story(self):
        """A copied floor dragged up stays on one new story, even if its spaces' floors differ a little."""
        scene = bpy.context.scene
        room = self._box("Room")[0]
        _plane("Corr", [(10, 0, 0.04), (14, 0, 0.04), (14, 6, 0.04), (10, 6, 0.04)])
        corr = operations.create_spaces_from_diagram(bpy.context, [bpy.data.objects["Corr"]], 3.0, 1)["spaces"][0]
        corr.openstudio.building_story = room.openstudio.building_story
        duplicates.scan(scene)
        self._select_only(room, corr)
        bpy.ops.object.duplicate()
        copies = list(bpy.context.selected_objects)
        duplicates.scan(scene)
        for _ in range(330):  # a mouse drag: the handler runs at every small step
            for o in copies:
                o.location.z += 0.01
            bpy.context.view_layer.update()
            duplicates.scan(scene)
        names = {o.openstudio.building_story for o in copies}
        self.assertEqual(len(names), 1, names)
        self.assertNotEqual(names.pop(), room.openstudio.building_story)
        self._select_only(room)
        duplicates.scan(scene)
        used = {o.openstudio.building_story for o in scene.objects if sm.is_space_mesh(o)}
        self.assertEqual(set(i.name for i in scene.openstudio.building_stories), used)

    @unittest.skipUnless(os.path.isfile(EPW), "no sample weather file")
    def test_weather_file_is_attached_on_export(self):
        self._box()
        sp = bpy.context.scene.openstudio
        sp.epw_filepath = EPW
        self.assertEqual(bpy.ops.openstudio.site_from_epw(), {"FINISHED"})
        out = os.path.join(self.tmp, "weather.osm")
        osm_io.export_osm(bpy.context, out, base_path="")
        model = osm_io.load_model(out)
        self.assertTrue(model.weatherFile().is_initialized())
        self.assertEqual(os.path.basename(str(model.weatherFile().get().path().get())), os.path.basename(EPW))
        self.assertAlmostEqual(model.getSite().latitude(), sp.latitude, places=2)
        _reset_scene()
        osm_io.import_osm(bpy.context, out)
        self.assertEqual(os.path.normcase(bpy.context.scene.openstudio.epw_filepath), os.path.normcase(os.path.abspath(EPW)))
        osm_io.export_osm(bpy.context, out)  # again: one weather file, no error
        self.assertEqual(len(osm_io.load_model(out).getObjectsByType(osm.IddObjectType("OS:WeatherFile"))), 1)

    def test_wall_split_by_neighbours_is_still_enclosed(self):
        """A wall split in two (T-junctions on the floor and roof edges) is closed; a missing face is not."""
        import bmesh

        space = self._box()[0]
        bm = bmesh.new()
        bm.from_mesh(space.data)
        south = min(bm.faces, key=lambda f: f.normal.y)
        corners = sorted(south.verts, key=lambda v: (v.co.z, v.co.x))
        (b0, b1), (t0, t1) = corners[:2], corners[2:]
        mb = bm.verts.new((b0.co + b1.co) / 2)
        mt = bm.verts.new((t0.co + t1.co) / 2)
        bm.faces.remove(south)
        bm.faces.new((b0, mb, mt, t0))
        bm.faces.new((mb, b1, t1, mt))
        bm.to_mesh(space.data)
        bm.free()
        self.assertEqual(operations._open_edge_count(space), 0)
        issues = operations.validate_scene_geometry(bpy.context)
        self.assertFalse([i for i in issues if "not enclosed" in i[1]], issues)
        bm = bmesh.new()
        bm.from_mesh(space.data)
        bm.faces.ensure_lookup_table()
        bm.faces.remove(bm.faces[0])
        bm.to_mesh(space.data)
        bm.free()
        self.assertGreater(operations._open_edge_count(space), 0)

    def test_stories_by_height(self):
        scene = bpy.context.scene
        spaces = self._box("A", floors=3) + self._box("B", x0=10, floors=3)
        for i, o in enumerate(spaces):
            o.openstudio.building_story = f"Story {7 + i}"  # muddled
            osm_io.registry_add(scene, "building_stories", o.openstudio.building_story)
        self._select_only(*spaces)
        bpy.ops.openstudio.stories_by_height()
        by_z = sorted(spaces, key=lambda o: (round(duplicates.floor_z(o), 2), o.name))
        self.assertEqual([o.openstudio.building_story for o in by_z],
                         ["Story 1", "Story 1", "Story 2", "Story 2", "Story 3", "Story 3"])
        self.assertEqual(sorted(i.name for i in scene.openstudio.building_stories), ["Story 1", "Story 2", "Story 3"])
        data = inspect_mod.compute_summary(scene)
        self.assertEqual(inspect_mod.story_order(data), ["Story 1", "Story 2", "Story 3"])

    # -- v0.6.2 ----------------------------------------------------------------

    def test_render_by_construction_shows_inherited(self):
        space = self._box()[0]
        sp = bpy.context.scene.openstudio
        cs = library.construction_sets("ashrae_90_1_2019", "5A")[0]
        sp.render_mode = "CONSTRUCTION"
        self.assertEqual({i.name: i.count for i in sp.legend}, {"(no construction)": 6})
        sp.building_construction_set = cs["name"]  # repaints
        legend = {i.name: i.count for i in sp.legend}
        c = cs["constructions"]
        self.assertEqual(legend, {c["ext.Wall"]: 4, c["ext.RoofCeiling"]: 1, c["gnd.Floor"]: 1})
        recs = sm.ensure_face_records(space)
        recs[0].construction = "Mine"
        materials_mod.apply_render_mode(bpy.context, "CONSTRUCTION")
        self.assertIn("Mine", [i.name for i in sp.legend])

    def test_render_by_face_orientation(self):
        import bmesh

        space = self._box()[0]
        south = self._face(space, lambda n: -n.y)
        bpy.ops.openstudio.draw_window("EXEC_DEFAULT", space=space.name, face_index=south, offset=2.0, sill=0.9,
                                       width=3.0, height=1.5)
        sp = bpy.context.scene.openstudio
        sp.render_mode = "NORMAL_ORIENTATION"
        self.assertEqual({i.name: i.count for i in sp.legend}, {materials_mod.OUTWARD_KEY: 7})
        bm = bmesh.new()
        bm.from_mesh(space.data)
        bm.faces.ensure_lookup_table()
        bmesh.ops.reverse_faces(bm, faces=[bm.faces[0]])
        bm.to_mesh(space.data)
        bm.free()
        materials_mod.apply_render_mode(bpy.context, "NORMAL_ORIENTATION")
        legend = {i.name: i.count for i in sp.legend}
        self.assertEqual(legend.get(materials_mod.INWARD_KEY), 1)
        self.assertEqual(materials_mod.inward_faces(space), [True] + [False] * 5)
        self.assertEqual(self._face_color(space, 0), materials_mod.ORIENTATION_COLORS[materials_mod.INWARD_KEY])
        for area in bpy.context.screen.areas if bpy.context.screen else ():
            for s3 in area.spaces:
                if s3.type == "VIEW_3D":
                    self.assertFalse(s3.overlay.show_face_orientation)

    def test_wwr_with_window_height(self):
        self._box()  # 10 x 6 x 3 m
        bpy.ops.openstudio.add_windows_wwr("EXEC_DEFAULT", wwr=0.3, sill_height=0.9, set_height=True,
                                           window_height=1.2, scope="BUILDING")
        out = os.path.join(self.tmp, "wwr_h.osm")
        osm_io.export_osm(bpy.context, out)
        model = osm_io.load_model(out)
        subs = model.getSubSurfaces()
        self.assertEqual(len(subs), 4)
        for sub in subs:
            wall = sub.surface().get()
            zs = [p.z() for p in sub.vertices()]
            self.assertAlmostEqual(max(zs) - min(zs), 1.2, places=4)
            self.assertAlmostEqual(min(zs), 0.9, places=4)
            self.assertAlmostEqual(sub.grossArea() / wall.grossArea(), 0.3, places=4)
            self.assertGreater(sub.outwardNormal().dot(wall.outwardNormal()), 0.99)
        # too high a ratio for that height: as wide as the wall allows
        rect, capped = operations.fixed_height_rect([(0, 0), (6, 0), (6, 3), (0, 3)], 0.9, 0.9, 1.2)
        self.assertTrue(capped)
        self.assertAlmostEqual(rect[2] - rect[0], 6 - 2 * operations.WINDOW_MARGIN)
        # under a gable slope it does not fit
        self.assertEqual(operations.fixed_height_rect([(0, 0), (6, 0), (3, 1.5)], 0.2, 0.9, 1.2), (None, False))

    def test_set_attributes_standard_pickers(self):
        from types import SimpleNamespace

        ops_mod = importlib.import_module(PKG + ".operators")
        groups = library.building_types("necb2020")
        op = SimpleNamespace(st_library="necb2020", st_group=str(groups.index("Space function")), st_pick="NONE",
                             space_type="", cs_library="ashrae_90_1_2019", cs_zone="5A", cs_pick="NONE",
                             construction_set="")
        items = ops_mod._st_picks(op, bpy.context)
        self.assertEqual(items[0][0], "NONE")
        idx = next(i for i, it in enumerate(ops_mod._st_items(op)) if it["space_type"] == "Office open plan")
        op.st_pick = str(idx)
        ops_mod._st_picked(op, bpy.context)
        self.assertEqual(op.space_type, "NECB 2020 - Office open plan")
        self.assertEqual(len(ops_mod._cs_picks(op, bpy.context)), 1 + 7)
        op.cs_pick = "0"
        ops_mod._cs_picked(op, bpy.context)
        self.assertTrue(op.construction_set.startswith("90.1-2019 - CZ 5A"))


    # -- v1.0.0 ----------------------------------------------------------------

    def test_shared_surfaces_drawn_once(self):
        low, top = sorted(self._box(floors=2), key=lambda o: o.matrix_world.translation.z)
        sp = bpy.context.scene.openstudio
        self.assertTrue(sp.draw_shared_once)
        surface_filter.refresh(bpy.context.scene)
        # "Box 1" sorts first: its ceiling is drawn, the floor of "Box 2" above it is not
        self.assertEqual((self._shown_faces(low), self._shown_faces(top)), (6, 5))
        self.assertEqual(len(top.data.polygons), 6)
        # the drawn one hidden (ceilings off, or its space hidden): the other is drawn
        sp.show_ceilings = False
        self.assertEqual((self._shown_faces(low), self._shown_faces(top)), (5, 6))
        sp.show_ceilings = True
        low.hide_set(True)
        surface_filter.refresh(bpy.context.scene)
        self.assertEqual(self._shown_faces(top), 6)
        low.hide_set(False)
        low.display_type = "WIRE"
        surface_filter.refresh(bpy.context.scene)
        self.assertEqual(self._shown_faces(top), 6)
        low.display_type = "SOLID"
        sp.draw_shared_once = False
        self.assertEqual((self._shown_faces(low), self._shown_faces(top)), (6, 6))
        # export is unchanged
        out = os.path.join(self.tmp, "once.osm")
        sp.draw_shared_once = True
        osm_io.export_osm(bpy.context, out)
        model = osm_io.load_model(out)
        self.assertEqual(len(model.getSurfaces()), 12)

    def test_surface_names_in_inspector_and_find(self):
        low, top = sorted(self._box(floors=2), key=lambda o: o.matrix_world.translation.z)
        scene = bpy.context.scene
        ceiling = max(range(6), key=lambda i: sum(p[2] for p in sm.world_faces(low)[i]))
        # every surface has its name from the start, unique across the model
        names_now = [r.name for o in (low, top) for r in o.openstudio.surfaces]
        self.assertTrue(all(n.startswith("Surface ") for n in names_now))
        self.assertEqual(len(set(names_now)), 12)
        name, space = matching.partner_labels(scene, low, ceiling)
        self.assertIn(name, names_now)
        # export keeps them
        osm_io.export_osm(bpy.context, os.path.join(self.tmp, "named.osm"))
        self.assertEqual([r.name for o in (low, top) for r in o.openstudio.surfaces], names_now)
        self.assertEqual(matching.partner_labels(scene, low, ceiling)[0], name)
        self.assertEqual(space, top.openstudio.os_name or top.name)
        ops_mod = importlib.import_module(PKG + ".operators")
        names = [n for n, _d in ops_mod._surface_name_search(None, bpy.context, "")]
        self.assertIn(name, names)
        self.assertEqual(len(names), 12)
        self.assertEqual(bpy.ops.openstudio.find_surface("EXEC_DEFAULT", name=name), {"FINISHED"})
        self.assertEqual(bpy.context.active_object, top)
        self.assertEqual(top.mode, "EDIT")
        import bmesh

        bm = bmesh.from_edit_mesh(top.data)
        sel = [f for f in bm.faces if f.select]
        self.assertEqual(len(sel), 1)
        self.assertLess(sel[0].normal.z, -0.9)  # the floor of the space above
        bpy.ops.object.mode_set(mode="OBJECT")
        self.assertEqual(bpy.ops.openstudio.find_surface("EXEC_DEFAULT", name="No Such Surface"), {"CANCELLED"})
        # a copy (Shift+D) gets new names of its own straight away
        self._select_only(top)
        bpy.ops.object.duplicate()
        copy = bpy.context.active_object
        importlib.import_module(PKG + ".core.duplicates").scan(bpy.context.scene)
        copy_names = [r.name for r in copy.openstudio.surfaces]
        self.assertEqual(len(copy_names), 6)
        self.assertTrue(all(copy_names))
        all_names = [r.name for o in _os_objects("SPACE") for r in o.openstudio.surfaces]
        self.assertEqual(len(all_names), len(set(all_names)))



if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(RoundTripTests)
    try:
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        ok = result.wasSuccessful()
    except Exception:
        traceback.print_exc()
        ok = False
    sys.exit(0 if ok else 1)
