"""Inspect surface matching: find a face's matched partner, and faces that should be matched."""

from collections import defaultdict
from typing import List, Optional, Tuple

from . import geometry as geom
from . import space_mesh as sm


def face_sids(obj) -> List[int]:
    with sm.FaceData(obj) as fd:
        return list(fd.values[sm.ATTR_SID])


def resolve(scene, adjacent: str):
    """(space object, face id) that an ``adjacent`` reference points to, or None."""
    if not adjacent:
        return None
    if "#" in adjacent:
        name, _, sid = adjacent.rpartition("#")
        obj = scene.objects.get(name)
        if obj is not None and sm.is_space_mesh(obj) and sid.isdigit():
            return obj, int(sid)
    for obj in scene.objects:
        if not sm.is_space_mesh(obj):
            continue
        for rec in obj.openstudio.surfaces:
            if rec.handle and rec.handle == adjacent:
                return obj, rec.sid
    return None


def partner(scene, obj, face_index: int) -> Optional[Tuple[object, int]]:
    """(space object, face index) matched with ``face_index`` of ``obj``, or None."""
    sids = face_sids(obj)
    if not (0 <= face_index < len(sids)):
        return None
    rec = sm.records_by_sid(obj).get(sids[face_index])
    hit = resolve(scene, rec.adjacent if rec else "")
    if hit is None:
        return None
    other, sid = hit
    other_sids = face_sids(other)
    return (other, other_sids.index(sid)) if sid in other_sids else None


def partner_labels(scene, obj, face_index: int):
    """(surface name, space name) of the matched partner, or None.

    A surface gets its OpenStudio name on its first export; until then it is "face N".
    """
    hit = partner(scene, obj, face_index)
    if hit is None:
        return None
    other, fi = hit
    rec = sm.records_by_sid(other).get(face_sids(other)[fi])
    label = rec.name if rec and rec.name else f"face {fi} (named on export)"
    return label, other.openstudio.os_name or other.name


def describe(scene, obj, face_index: int) -> str:
    labels = partner_labels(scene, obj, face_index)
    return f"{labels[1]}: {labels[0]}" if labels else ""


def _plane_key(n, c, tol):
    # canonical direction so opposite faces share a key
    for comp in n:
        if abs(comp) > 1e-6:
            if comp < 0:
                n = (-n[0], -n[1], -n[2])
            break
    d = geom.vec_dot(n, c)
    step = max(tol * 5, 0.05)
    return (round(n[0], 2), round(n[1], 2), round(n[2], 2)), int(round(d / step))


def _overlaps(pa, pb, normal) -> bool:
    origin = pa[0]
    a2 = geom.project_to_plane_2d(pa, origin, normal)
    b2 = geom.project_to_plane_2d(pb, origin, normal)

    def inside_points(poly):
        cx = sum(p[0] for p in poly) / len(poly)
        cy = sum(p[1] for p in poly) / len(poly)
        # vertices pulled 2 % towards the centre: touching edges do not count
        return [(cx, cy)] + [(p[0] * 0.98 + cx * 0.02, p[1] * 0.98 + cy * 0.02) for p in poly]

    return any(geom.is_point_inside_polygon_2d(p, b2) for p in inside_points(a2)) or any(
        geom.is_point_inside_polygon_2d(p, a2) for p in inside_points(b2)
    )


def check(scene) -> List[Tuple[str, str, int]]:
    """Matching problems as (object name, message, face index) issues."""
    sp = scene.openstudio
    tol = sp.tolerance
    issues = []
    faces = []  # (obj, fi, pts, normal, centroid, area, bc)
    for obj in scene.objects:
        if not sm.is_space_mesh(obj):
            continue
        infos = sm.face_infos(obj, scene)
        for fi, (pts, (_st, bc)) in enumerate(zip(sm.world_faces(obj), infos)):
            if len(pts) < 3:
                continue
            n = geom.polygon_normal_newell(pts)
            faces.append((obj, fi, pts, n, geom.polygon_centroid(pts), geom.polygon_area(pts), bc))
            if bc == "Surface":
                hit = partner(scene, obj, fi)
                if hit is None:
                    issues.append((obj.name, f"face {fi}: boundary is Surface but it is not matched to any surface.", fi))
                else:
                    other, ofi = hit
                    opts = sm.world_faces(other)[ofi]
                    dist = geom.vec_length(geom.vec_sub(geom.polygon_centroid(opts), geom.polygon_centroid(pts)))
                    if dist > max(tol * 2.0, 0.05):
                        issues.append(
                            (obj.name, f"face {fi}: matched to {other.name} face {ofi}, which no longer lines up; run Match Surfaces.", fi)
                        )

    buckets = defaultdict(list)
    for k, f in enumerate(faces):
        key, d = _plane_key(f[3], f[4], tol)
        buckets[(key, d)].append(k)
    reported = set()
    for (key, d), members in buckets.items():
        near = set(members)
        for dd in (d - 1, d + 1):
            near.update(buckets.get((key, dd), ()))
        for i in members:
            obj_a, fa, pa, na, ca, area_a, bc_a = faces[i]
            for j in near:
                if j <= i:
                    continue
                obj_b, fb, pb, nb, cb, area_b, bc_b = faces[j]
                if obj_b is obj_a or geom.vec_dot(na, nb) > -0.95:
                    continue
                if abs(geom.vec_dot(na, geom.vec_sub(cb, ca))) > max(tol, 1e-3):
                    continue  # parallel planes, not touching
                if bc_a == "Surface" and bc_b == "Surface":
                    hit = partner(scene, obj_a, fa)
                    if hit is not None and hit[0] is obj_b and hit[1] == fb:
                        continue
                if (i, j) in reported or not _overlaps(pa, pb, na):
                    continue
                reported.add((i, j))
                same = (
                    geom.vec_length(geom.vec_sub(ca, cb)) <= max(tol * 2.0, 0.05)
                    and abs(area_a - area_b) / max(area_a, area_b, 1e-6) <= 0.05
                )
                if same:
                    msg = f"face {fa}: touches {obj_b.name} face {fb} but they are not matched; run Match Surfaces."
                else:
                    msg = f"face {fa}: partly touches {obj_b.name} face {fb}; run Intersect & Match (SDK) to split and match them."
                issues.append((obj_a.name, msg, fa))
    return issues
