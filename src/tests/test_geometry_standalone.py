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

    def test_point_in_polygon_2d(self):
        square = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        self.assertTrue(geom.is_point_inside_polygon_2d((5.0, 5.0), square))
        self.assertFalse(geom.is_point_inside_polygon_2d((12.0, 5.0), square))


if __name__ == "__main__":
    unittest.main()
