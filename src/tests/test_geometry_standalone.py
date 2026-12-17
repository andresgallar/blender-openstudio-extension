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


if __name__ == "__main__":
    unittest.main()
