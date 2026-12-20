"""Standalone unit tests for OpenStudio for Blender pure-Python geometry helpers.

Run directly without Blender:
    python3 -m unittest tests/test_geometry_standalone.py
"""

import os
import sys
import unittest

# Add extension root so `core.geometry` can be imported directly
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core import geometry as geom  # noqa: E402
from core import plan_faces  # noqa: E402


class TestGeometryHelpers(unittest.TestCase):
    def test_floor_normal_and_type(self):
        # Clockwise from above -> normal points down (0, 0, -1)
        floor = [(0, 0, 0), (0, 4, 0), (5, 4, 0), (5, 0, 0)]
        n = geom.polygon_normal_newell(floor)
        self.assertAlmostEqual(n[2], -1.0, places=6)
        self.assertEqual(geom.infer_surface_type(n), "Floor")
        self.assertAlmostEqual(geom.polygon_area(floor), 20.0, places=6)

    def test_roof_normal_and_type(self):
        # Counter-clockwise from above -> normal points up (0, 0, +1)
        roof = [(0, 0, 3), (5, 0, 3), (5, 4, 3), (0, 4, 3)]
        n = geom.polygon_normal_newell(roof)
        self.assertAlmostEqual(n[2], 1.0, places=6)
        self.assertEqual(geom.infer_surface_type(n), "RoofCeiling")

    def test_wall_normal_and_type(self):
        wall = [(0, 0, 0), (5, 0, 0), (5, 0, 3), (0, 0, 3)]
        n = geom.polygon_normal_newell(wall)
        self.assertAlmostEqual(n[1], -1.0, places=6)
        self.assertEqual(geom.infer_surface_type(n), "Wall")

    def test_planarity_validation(self):
        planar = [(0, 0, 0), (5, 0, 0), (5, 0, 3), (0, 0, 3)]
        self.assertTrue(geom.is_planar(planar))
        self.assertEqual(geom.validate_surface_vertices(planar), [])

        warped = [(0, 0, 0), (5, 0, 0), (5, 0.25, 3), (0, 0, 3)]
        self.assertFalse(geom.is_planar(warped, tolerance=0.01))
        issues = geom.validate_surface_vertices(warped, tolerance=0.01)
        self.assertTrue(any("Non-planar" in msg for msg in issues))

    def test_outward_winding_correction(self):
        space_center = (2.5, 2.0, 1.5)
        # Deliberately inverted south wall (normal points +Y, inward)
        south_wall_inward = [(0, 0, 0), (0, 0, 3), (5, 0, 3), (5, 0, 0)]
        fixed = geom.ensure_outward_winding_for_space(south_wall_inward, space_center)
        n = geom.polygon_normal_newell(fixed)
        self.assertAlmostEqual(n[1], -1.0, places=6)

    def test_duplicate_vertex_detection(self):
        dup = [(0, 0, 0), (0, 0, 0), (5, 0, 0), (5, 0, 3)]
        issues = geom.validate_surface_vertices(dup)
        self.assertTrue(any("Duplicate" in msg for msg in issues))

    def test_signed_volume_sign(self):
        # Unit cube with outward normals
        cube = [
            [(0, 0, 0), (0, 1, 0), (1, 1, 0), (1, 0, 0)],  # floor, -Z
            [(0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)],  # roof, +Z
            [(0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)],  # -Y
            [(1, 0, 0), (1, 1, 0), (1, 1, 1), (1, 0, 1)],  # +X
            [(1, 1, 0), (0, 1, 0), (0, 1, 1), (1, 1, 1)],  # +Y
            [(0, 1, 0), (0, 0, 0), (0, 0, 1), (0, 1, 1)],  # -X
        ]
        self.assertAlmostEqual(geom.signed_volume(cube), 1.0, places=6)
        inward = [list(reversed(f)) for f in cube]
        self.assertAlmostEqual(geom.signed_volume(inward), -1.0, places=6)

    def test_default_boundary_condition(self):
        floor0 = [(0, 0, 0), (0, 4, 0), (5, 4, 0), (5, 0, 0)]
        floor3 = [(x, y, 3.0) for x, y, _ in floor0]
        self.assertEqual(geom.default_boundary_condition("Floor", floor0), "Ground")
        self.assertEqual(geom.default_boundary_condition("Floor", floor3), "Outdoors")
        self.assertEqual(geom.default_boundary_condition("Floor", floor3, ground_level=3.0), "Ground")
        basement_wall = [(0, 0, -3), (5, 0, -3), (5, 0, 0), (0, 0, 0)]
        self.assertEqual(geom.default_boundary_condition("Wall", basement_wall), "Ground")
        wall = [(0, 0, 0), (5, 0, 0), (5, 0, 3), (0, 0, 3)]
        self.assertEqual(geom.default_boundary_condition("Wall", wall), "Outdoors")
        self.assertEqual(geom.default_boundary_condition("RoofCeiling", floor0), "Outdoors")

    def test_extrude_footprint_outward(self):
        for foot in ([(0, 0), (4, 0), (4, 3), (0, 3)], [(0, 0), (0, 3), (4, 3), (4, 0)]):
            faces = geom.extrude_footprint(foot, 1.0, 2.5)
            self.assertEqual(len(faces), 6)
            self.assertAlmostEqual(geom.signed_volume(faces), 30.0, places=6)
            self.assertEqual(geom.infer_surface_type(geom.polygon_normal_newell(faces[0])), "Floor")
            self.assertEqual(geom.infer_surface_type(geom.polygon_normal_newell(faces[1])), "RoofCeiling")

    def test_find_parent_face(self):
        faces = geom.extrude_footprint([(0, 0), (4, 0), (4, 3), (0, 3)], 0.0, 3.0)
        south = [f for f in faces if abs(geom.polygon_normal_newell(f)[1] + 1) < 1e-6][0]
        win = [(1, 0, 1), (2, 0, 1), (2, 0, 2), (1, 0, 2)]  # outward (-Y) winding
        idx, rev = geom.find_parent_face(win, faces)
        self.assertIs(faces[idx], south)
        self.assertFalse(rev)
        idx, rev = geom.find_parent_face(list(reversed(win)), faces)
        self.assertIs(faces[idx], south)
        self.assertTrue(rev)
        self.assertEqual(geom.find_parent_face([(1, 0.5, 1), (2, 0.5, 1), (2, 0.5, 2)], faces)[0], -1)
        self.assertEqual(geom.find_parent_face([(9, 0, 1), (10, 0, 1), (10, 0, 2)], faces)[0], -1)

    def test_orientation_of(self):
        self.assertEqual(geom.orientation_of((0, 1, 0)), "North")
        self.assertEqual(geom.orientation_of((1, 0, 0)), "East")
        self.assertEqual(geom.orientation_of((0, -1, 0)), "South")
        self.assertEqual(geom.orientation_of((-1, 0, 0)), "West")
        # building rotated 90° clockwise: its +Y faces east
        self.assertEqual(geom.orientation_of((0, 1, 0), 90.0), "East")
        self.assertEqual(geom.orientation_of((0, -1, 0), 90.0), "West")
        self.assertAlmostEqual(geom.true_azimuth((1, 1, 0)), 45.0)

    def test_parse_epw_location(self):
        line = "LOCATION,Denver Intl Ap,CO,USA,TMY3,725650,39.83,-104.65,-7.0,1650.0\n"
        loc = geom.parse_epw_location(line)
        self.assertEqual(loc["city"], "Denver Intl Ap")
        self.assertAlmostEqual(loc["latitude"], 39.83)
        self.assertAlmostEqual(loc["longitude"], -104.65)
        self.assertAlmostEqual(loc["time_zone"], -7.0)
        self.assertAlmostEqual(loc["elevation"], 1650.0)
        with self.assertRaises(ValueError):
            geom.parse_epw_location("DESIGN CONDITIONS,1")

    def test_point_in_polygon_2d(self):
        square = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        self.assertTrue(geom.is_point_inside_polygon_2d((5.0, 5.0), square))
        self.assertFalse(geom.is_point_inside_polygon_2d((12.0, 5.0), square))


class TestPlanFaces(unittest.TestCase):
    def test_loose_lines_become_rooms(self):
        # outline + interior walls that end on other walls (T-junctions), a wall drawn in
        # two pieces, a door leaf and a door-swing arc
        import math
        segs = [((0, 0), (6, 0)), ((6, 0), (10, 0)), ((10, 0), (10, 8)), ((10, 8), (0, 8)), ((0, 8), (0, 0)),
                ((5, 0), (5, 8)), ((0, 4), (5, 4)), ((5, 6), (10, 6)), ((2, 4), (2, 4.9))]
        arc = [(2 + 0.9 * math.cos(a / 8 * math.pi / 2), 4 + 0.9 * math.sin(a / 8 * math.pi / 2)) for a in range(9)]
        segs += list(zip(arc, arc[1:]))
        rooms, stats = plan_faces.room_polygons(segs, tol=0.01)
        areas = sorted(round(plan_faces.signed_area(r), 3) for r in rooms)
        self.assertEqual(len(rooms), 4)
        self.assertAlmostEqual(sum(areas), 80.0, places=3)
        self.assertEqual(stats["merged"], 1)  # the door swing joins its room
        self.assertEqual(stats["small"], 0)
        self.assertTrue(all(plan_faces.signed_area(r) > 0 for r in rooms))

    def test_overlapping_room_rectangles_and_thick_walls(self):
        rects = [(0, 0, 5, 4), (5, 0, 10, 6), (0, 4, 5, 8), (5, 6, 10, 8)]
        segs = []
        for x0, y0, x1, y1 in rects:
            p = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            segs += [(p[i], p[(i + 1) % 4]) for i in range(4)]
        rooms, _ = plan_faces.room_polygons(segs)
        self.assertEqual(sorted(round(plan_faces.signed_area(r), 3) for r in rooms), [10.0, 20.0, 20.0, 30.0])
        # the 5,0-5,6 wall keeps the vertex where the 0,4-5,4 wall meets it, so walls can match
        big = next(r for r in rooms if round(plan_faces.signed_area(r)) == 30)
        self.assertIn((5.0, 4.0), [(round(x, 6), round(y, 6)) for x, y in big])
        # a 0.3 m wall drawn as two long lines is skipped as too thin
        segs = [((0, 0), (20, 0)), ((20, 0), (20, 4)), ((20, 4), (0, 4)), ((0, 4), (0, 0)),
                ((9.85, 0), (9.85, 4)), ((10.15, 0), (10.15, 4))]
        rooms, stats = plan_faces.room_polygons(segs, min_area=1.0, min_width=0.6)
        self.assertEqual(len(rooms), 2)
        self.assertEqual(stats["thin"], 1)

    def test_double_wall_lines_to_centre_lines(self):
        def rect(x0, y0, x1, y1):
            p = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            return [(p[i], p[(i + 1) % 4]) for i in range(4)]

        # 0.3 m exterior walls, 0.2 m interior walls; interior lines run into the exterior ones
        segs = rect(0, 0, 12.3, 8.3) + rect(0.3, 0.3, 12, 8) + [
            ((6.05, 0.3), (6.05, 8)), ((6.25, 0.3), (6.25, 8)),
            ((6.25, 4.05), (12, 4.05)), ((6.25, 4.25), (12, 4.25)),
        ]
        rooms, _ = plan_faces.room_polygons(segs)
        self.assertEqual(sorted(round(plan_faces.signed_area(r), 1) for r in rooms), [21.6, 21.6, 44.3])
        area = lambda rs: sorted(round(plan_faces.signed_area(r), 2) for r in rs)  # noqa: E731
        rooms, stats = plan_faces.room_polygons(segs, double_walls=True, exterior="OUTSIDE")
        self.assertEqual(area(rooms), [25.52, 25.52, 51.05])  # 12.3 x 8.3 split on centre lines
        self.assertAlmostEqual(sum(plan_faces.signed_area(r) for r in rooms), 12.3 * 8.3, places=6)
        self.assertEqual(sorted({round(w, 2) for w in stats["walls"]}), [0.2, 0.3])
        rooms, _ = plan_faces.room_polygons(segs, double_walls=True, exterior="CENTRE")
        self.assertEqual(area(rooms), [24.0, 24.0, 48.0])
        # the big room gets a vertex where the two others meet, so the walls match face to face
        big = max(rooms, key=plan_faces.signed_area)
        self.assertIn((6.15, 4.15), [(round(x, 6), round(y, 6)) for x, y in big])
        # same when the rooms are drawn as loops that do not touch the outer wall line
        segs = rect(0, 0, 12.3, 8.3) + rect(0.3, 0.3, 6.05, 8.0) + rect(6.25, 0.3, 12.0, 4.05) + rect(6.25, 4.25, 12.0, 8.0)
        self.assertEqual(area(plan_faces.room_polygons(segs, double_walls=True)[0]), [24.0, 24.0, 48.0])
        # a single-line plan is unchanged by the option
        single = [((0, 0), (10, 0)), ((10, 0), (10, 8)), ((10, 8), (0, 8)), ((0, 8), (0, 0)), ((5, 0), (5, 8))]
        self.assertEqual(plan_faces.room_polygons(single, double_walls=True)[0], plan_faces.room_polygons(single)[0])

    def test_enclosed_line_groups(self):
        def rect(x0, y0, x1, y1):
            p = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            return [(p[i], p[(i + 1) % 4]) for i in range(4)]

        # a column inside a room is ignored; a corridor around a core is reported, not kept
        rooms, _ = plan_faces.room_polygons(rect(0, 0, 10, 10) + rect(4, 4, 4.4, 4.4))
        self.assertEqual([round(plan_faces.signed_area(r), 1) for r in rooms], [100.0])
        rooms, stats = plan_faces.room_polygons(rect(0, 0, 20, 20) + rect(5, 5, 15, 15))
        self.assertEqual([round(plan_faces.signed_area(r), 1) for r in rooms], [100.0])
        self.assertEqual(stats["surround"], 1)


if __name__ == "__main__":
    unittest.main()
