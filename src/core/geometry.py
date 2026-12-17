"""Pure-Python + optional bmesh geometry utilities for OpenStudio surfaces.

The pure-Python helpers run with zero dependency on `bpy` or `openstudio`,
allowing standalone unit testing.
"""

import math
from typing import List, Sequence, Tuple

Vec3 = Tuple[float, float, float]


def vec_sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def vec_add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def vec_dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def vec_cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def vec_length(a: Vec3) -> float:
    return math.sqrt(vec_dot(a, a))


def vec_normalize(a: Vec3) -> Vec3:
    length = vec_length(a)
    if length < 1e-12:
        return (0.0, 0.0, 0.0)
    return (a[0] / length, a[1] / length, a[2] / length)


def polygon_normal_newell(points: Sequence[Vec3]) -> Vec3:
    """Compute unit outward normal via Newell's method (robust for arbitrary polygons)."""
    nx = ny = nz = 0.0
    n = len(points)
    if n < 3:
        return (0.0, 0.0, 0.0)
    for i in range(n):
        c = points[i]
        nxt = points[(i + 1) % n]
        nx += (c[1] - nxt[1]) * (c[2] + nxt[2])
        ny += (c[2] - nxt[2]) * (c[0] + nxt[0])
        nz += (c[0] - nxt[0]) * (c[1] + nxt[1])
    return vec_normalize((nx, ny, nz))


def polygon_area(points: Sequence[Vec3]) -> float:
    """Compute polygon area in square meters via Newell's vector magnitude."""
    nx = ny = nz = 0.0
    n = len(points)
    if n < 3:
        return 0.0
    for i in range(n):
        c = points[i]
        nxt = points[(i + 1) % n]
        nx += (c[1] - nxt[1]) * (c[2] + nxt[2])
        ny += (c[2] - nxt[2]) * (c[0] + nxt[0])
        nz += (c[0] - nxt[0]) * (c[1] + nxt[1])
    return 0.5 * math.sqrt(nx * nx + ny * ny + nz * nz)


def polygon_centroid(points: Sequence[Vec3]) -> Vec3:
    if not points:
        return (0.0, 0.0, 0.0)
    n = float(len(points))
    return (
        sum(p[0] for p in points) / n,
        sum(p[1] for p in points) / n,
        sum(p[2] for p in points) / n,
    )


def max_planarity_error(points: Sequence[Vec3]) -> float:
    """Maximum perpendicular distance from any vertex to the best-fit plane."""
    if len(points) <= 3:
        return 0.0
    normal = polygon_normal_newell(points)
    if vec_length(normal) < 1e-12:
        return 0.0
    origin = polygon_centroid(points)
    return max(abs(vec_dot(vec_sub(p, origin), normal)) for p in points)


def is_planar(points: Sequence[Vec3], tolerance: float = 0.01) -> bool:
    return max_planarity_error(points) <= tolerance


def infer_surface_type(normal: Vec3) -> str:
    """Infer OpenStudio SurfaceType from an outward unit normal vector.

    Matches EnergyPlus/OpenStudio tilt conventions:
      - nz >  cos(60°) (~0.5): RoofCeiling
      - nz < -cos(60°) (~-0.5): Floor
      - otherwise: Wall
    """
    nz = normal[2]
    if nz > 0.5:
        return "RoofCeiling"
    if nz < -0.5:
        return "Floor"
    return "Wall"


def is_point_inside_polygon_2d(pt: Tuple[float, float], poly: Sequence[Tuple[float, float]]) -> bool:
    """Ray-casting point-in-polygon test in 2D."""
    x, y = pt
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if ((y1 > y) != (y2 > y)) and (x < (x2 - x1) * (y - y1) / (y2 - y1 + 1e-15) + x1):
            inside = not inside
    return inside


def project_to_plane_2d(points: Sequence[Vec3], origin: Vec3, normal: Vec3) -> List[Tuple[float, float]]:
    """Project 3D points onto a local 2D orthonormal basis of the plane."""
    ref = (0.0, 0.0, 1.0) if abs(normal[2]) < 0.9 else (1.0, 0.0, 0.0)
    u = vec_normalize(vec_cross(ref, normal))
    v = vec_normalize(vec_cross(normal, u))
    return [(vec_dot(vec_sub(p, origin), u), vec_dot(vec_sub(p, origin), v)) for p in points]


def validate_surface_vertices(
    points: Sequence[Vec3],
    tolerance: float = 0.01,
    min_area: float = 1e-4,
) -> List[str]:
    """Return a list of validation issue strings for a candidate OpenStudio polygon."""
    issues: List[str] = []
    if len(points) < 3:
        issues.append(f"Polygon has fewer than 3 vertices ({len(points)}).")
        return issues
    area = polygon_area(points)
    if area < min_area:
        issues.append(f"Degenerate surface area ({area:.6f} m² < {min_area} m²).")
    err = max_planarity_error(points)
    if err > tolerance:
        issues.append(f"Non-planar face (max deviation {err:.4f} m > {tolerance:.4f} m).")
    # Check for consecutive duplicate vertices
    for i in range(len(points)):
        nxt = points[(i + 1) % len(points)]
        if vec_length(vec_sub(points[i], nxt)) < 1e-6:
            issues.append(f"Duplicate consecutive vertex at index {i}.")
            break
    return issues


def openstudio_pts_to_tuples(os_points) -> List[Vec3]:
    """Convert an OpenStudio Point3dVector into a list of (x, y, z) tuples."""
    return [(float(p.x()), float(p.y()), float(p.z())) for p in os_points]


def tuples_to_openstudio_pts(points: Sequence[Vec3], os_mod):
    """Convert a list of (x, y, z) tuples into an OpenStudio Point3dVector."""
    pts = os_mod.Point3dVector()
    for x, y, z in points:
        pts.append(os_mod.Point3d(float(x), float(y), float(z)))
    return pts


def signed_volume(faces: Sequence[Sequence[Vec3]]) -> float:
    """Signed volume enclosed by polygons (divergence theorem).

    Positive when the polygons' normals point outward, negative when inward.
    Only meaningful for a closed surface.
    """
    total = 0.0
    for pts in faces:
        if len(pts) < 3:
            continue
        n = polygon_normal_newell(pts)
        total += polygon_area(pts) * vec_dot(polygon_centroid(pts), n)
    return total / 3.0


def default_boundary_condition(
    surface_type: str,
    points: Sequence[Vec3],
    ground_level: float = 0.0,
    tolerance: float = 0.01,
) -> str:
    """Initial OpenStudio boundary condition for a new surface (world coordinates).

    Floors and walls lying entirely at or below ``ground_level`` touch the ground;
    everything else starts as Outdoors (Match Surfaces later turns shared ones into
    Surface). This mirrors OpenStudio's own default rule, but with an explicit grade
    height instead of assuming z = 0.
    """
    if not points:
        return "Outdoors"
    top = max(p[2] for p in points)
    if surface_type in ("Floor", "Wall") and top <= ground_level + tolerance:
        return "Ground"
    return "Outdoors"


def ensure_outward_winding_for_space(
    face_points: Sequence[Vec3], space_centroid: Vec3
) -> List[Vec3]:
    """Reverse vertex winding if the face normal points inward toward the space centroid."""
    pts = list(face_points)
    if len(pts) < 3:
        return pts
    normal = polygon_normal_newell(pts)
    center = polygon_centroid(pts)
    outward_dir = vec_sub(center, space_centroid)
    if vec_dot(normal, outward_dir) < 0.0:
        pts.reverse()
    return pts


def signed_area_2d(poly: Sequence[Tuple[float, float]]) -> float:
    """Shoelace area: positive for counter-clockwise polygons."""
    total = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        total += x1 * y2 - x2 * y1
    return 0.5 * total


def extrude_footprint(footprint: Sequence[Tuple[float, float]], z0: float, height: float) -> List[List[Vec3]]:
    """Closed prism (floor, roof, walls) over a 2D footprint, all normals outward.

    Faces are in OpenStudio winding (counter-clockwise seen from outside).
    """
    pts = list(footprint)
    if signed_area_2d(pts) < 0.0:
        pts.reverse()
    z1 = z0 + height
    floor = [(x, y, z0) for x, y in reversed(pts)]
    roof = [(x, y, z1) for x, y in pts]
    faces: List[List[Vec3]] = [floor, roof]
    n = len(pts)
    for i in range(n):
        ax, ay = pts[i]
        bx, by = pts[(i + 1) % n]
        faces.append([(ax, ay, z1), (ax, ay, z0), (bx, by, z0), (bx, by, z1)])
    return faces


def find_parent_face(
    child: Sequence[Vec3],
    faces: Sequence[Sequence[Vec3]],
    tolerance: float = 0.01,
) -> Tuple[int, bool]:
    """Index of the face that a sub-surface lies on, and whether its winding is reversed.

    A face qualifies when the child's vertices are all within ``tolerance`` of its plane,
    the normals are parallel, and the child's centroid falls inside the face polygon.
    Returns (-1, False) when no face qualifies.
    """
    if len(child) < 3:
        return -1, False
    cn = polygon_normal_newell(child)
    cc = polygon_centroid(child)
    best, best_dist, best_rev = -1, float("inf"), False
    for idx, face in enumerate(faces):
        if len(face) < 3:
            continue
        fn = polygon_normal_newell(face)
        d = vec_dot(cn, fn)
        if abs(d) < 0.99:
            continue
        origin = face[0]
        dist = max(abs(vec_dot(vec_sub(p, origin), fn)) for p in child)
        if dist > tolerance:
            continue
        poly2d = project_to_plane_2d(face, origin, fn)
        c2d = project_to_plane_2d([cc], origin, fn)[0]
        if not is_point_inside_polygon_2d(c2d, poly2d):
            continue
        if dist < best_dist:
            best, best_dist, best_rev = idx, dist, d < 0.0
    return best, best_rev


ORIENTATIONS = ("North", "East", "South", "West")


def true_azimuth(normal: Vec3, north_axis_deg: float = 0.0) -> float:
    """Compass azimuth (degrees clockwise from true north) of a horizontal direction.

    ``normal`` is in building coordinates; the building's +Y axis points
    ``north_axis_deg`` degrees clockwise from true north (OpenStudio Building North Axis).
    """
    az = math.degrees(math.atan2(normal[0], normal[1]))
    return (az + north_axis_deg) % 360.0


def orientation_of(normal: Vec3, north_axis_deg: float = 0.0) -> str:
    """North / East / South / West quadrant of a wall's outward normal."""
    az = true_azimuth(normal, north_axis_deg)
    return ORIENTATIONS[int(((az + 45.0) % 360.0) // 90.0)]


def parse_epw_location(first_line: str) -> dict:
    """Parse the LOCATION header line of an EnergyPlus weather (.epw) file.

    ``LOCATION,City,State,Country,Source,WMO,Latitude,Longitude,TimeZone,Elevation``
    """
    parts = [p.strip() for p in first_line.strip().split(",")]
    if len(parts) < 10 or parts[0].upper() != "LOCATION":
        raise ValueError("Not an EPW LOCATION line.")
    return {
        "city": parts[1],
        "state": parts[2],
        "country": parts[3],
        "latitude": float(parts[6]),
        "longitude": float(parts[7]),
        "time_zone": float(parts[8]),
        "elevation": float(parts[9]),
    }
