"""Inspect surface matching: find a face's matched partner, and faces that should be matched."""

from collections import defaultdict
from typing import List, Optional, Tuple

from . import geometry as geom
from . import space_mesh as sm


def face_sids(obj) -> List[int]:
    with sm.FaceData(obj) as fd:
        return list(fd.values[sm.ATTR_SID])


class Lookup:
    """Finds matched partners quickly for many faces in one pass.

    Builds the handle index and per-space face ids once. Use a new one after the
    scene's spaces or matches change.
    """

    def __init__(self, scene):
        self.scene = scene
        self._handles = None
        self._sids = {}
        self._recs = {}

    def _space_sids(self, obj):
        got = self._sids.get(obj.name)
        if got is None:
            sids = face_sids(obj)
            got = self._sids[obj.name] = (sids, {sid: i for i, sid in enumerate(sids)})
        return got

    def resolve(self, adjacent: str):
        """(space object, face id) that an ``adjacent`` reference points to, or None."""
        if not adjacent:
            return None
        if "#" in adjacent:
            name, _, sid = adjacent.rpartition("#")
            obj = self.scene.objects.get(name)
            if obj is not None and sm.is_space_mesh(obj) and sid.isdigit():
                return obj, int(sid)
        if self._handles is None:
            self._handles = {}
            for obj in self.scene.objects:
                if sm.is_space_mesh(obj):
                    for rec in obj.openstudio.surfaces:
                        if rec.handle:
                            self._handles.setdefault(rec.handle, (obj, rec.sid))
        return self._handles.get(adjacent)

    def partner(self, obj, face_index: int) -> Optional[Tuple[object, int]]:
        """(space object, face index) matched with ``face_index`` of ``obj``, or None."""
        sids, _ = self._space_sids(obj)
        if not (0 <= face_index < len(sids)):
            return None
        recs = self._recs.get(obj.name)
        if recs is None:
            recs = self._recs[obj.name] = sm.records_by_sid(obj)
        rec = recs.get(sids[face_index])
        hit = self.resolve(rec.adjacent if rec else "")
        if hit is None:
            return None
        other, sid = hit
        _, where = self._space_sids(other)
        return (other, where[sid]) if sid in where else None


def resolve(scene, adjacent: str):
    """(space object, face id) that an ``adjacent`` reference points to, or None."""
    return Lookup(scene).resolve(adjacent)


def partner(scene, obj, face_index: int, lookup: Optional[Lookup] = None) -> Optional[Tuple[object, int]]:
    """(space object, face index) matched with ``face_index`` of ``obj``, or None.

    Pass a ``lookup`` when calling this for many faces.
    """
    return (lookup or Lookup(scene)).partner(obj, face_index)


def partner_labels(scene, obj, face_index: int):
    """(surface name, space name) of the matched partner, or None.

    A surface gets its OpenStudio name on its first export; until then it is "face N".
    """
    hit = partner(scene, obj, face_index)
    if hit is None:
        return None
    other, fi = hit
    rec = sm.records_by_sid(other).get(face_sids(other)[fi])
    label = rec.name if rec and rec.name else f"face {fi}"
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


EDGE_MARGIN = 0.01  # m: a point this close to an outline counts as on it, not inside


def _seg_dist(p, a, b) -> float:
    ax, ay = b[0] - a[0], b[1] - a[1]
    L = ax * ax + ay * ay
    t = 0.0 if L <= 0 else max(0.0, min(1.0, ((p[0] - a[0]) * ax + (p[1] - a[1]) * ay) / L))
    dx, dy = a[0] + t * ax - p[0], a[1] + t * ay - p[1]
    return (dx * dx + dy * dy) ** 0.5


def _edge_dist(p, poly) -> float:
    return min(_seg_dist(p, poly[i], poly[(i + 1) % len(poly)]) for i in range(len(poly)))


def _inside_points(poly2d):
    """Points well inside a 2D polygon, also an L-, U- or corridor-shaped one.

    The centroids of the polygon's triangles: unlike the polygon's own centroid they lie
    inside a concave room. Flat triangles (from points in a straight line) put their
    centroid on the outline, so points near the outline are left out.
    """
    from mathutils import Vector
    from mathutils.geometry import tessellate_polygon

    pts = [Vector((p[0], p[1], 0.0)) for p in poly2d]
    try:
        tris = tessellate_polygon([pts])
    except Exception:
        tris = []
    out = []
    for i, j, k in tris:
        c = (pts[i] + pts[j] + pts[k]) / 3.0
        q = (c.x, c.y)
        if _edge_dist(q, poly2d) > EDGE_MARGIN:
            out.append(q)
    return out


def _inside(p, poly) -> bool:
    return geom.is_point_inside_polygon_2d(p, poly) and _edge_dist(p, poly) > EDGE_MARGIN


def _overlaps(pa, pb, normal) -> bool:
    """Do two coplanar faces overlap over an area (not just along an edge)?"""
    origin = pa[0]
    a2 = geom.project_to_plane_2d(pa, origin, normal)
    b2 = geom.project_to_plane_2d(pb, origin, normal)
    return any(_inside(p, b2) for p in _inside_points(a2)) or any(_inside(p, a2) for p in _inside_points(b2))


def same_place_spaces(scene) -> dict:
    """{space: the earlier space it coincides with}: spaces with the same vertices."""
    seen = {}
    out = {}
    for obj in sorted((o for o in scene.objects if sm.is_space_mesh(o)), key=lambda o: o.name):
        mw = obj.matrix_world
        key = tuple(sorted(tuple(round(c, 2) for c in (mw @ v.co)) for v in obj.data.vertices))
        if not key:
            continue
        if key in seen:
            out[obj] = seen[key]
        else:
            seen[key] = obj
    return out


def partial_overlaps(scene) -> int:
    """How many face pairs only partly touch (they need Intersect & Match)."""
    return sum("partly touches" in m for _o, m, _f in check(scene))


def check(scene) -> List[Tuple[str, str, int]]:
    """Matching problems as (object name, message, face index) issues."""
    sp = scene.openstudio
    tol = sp.tolerance
    issues = []
    lookup = Lookup(scene)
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
                hit = lookup.partner(obj, fi)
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

    twins = same_place_spaces(scene)
    for obj, first in twins.items():
        issues.append(
            (obj.name, f"is in the same place as {first.name} (a copy that was not moved?). Delete one of them.", 0)
        )
    twin_pairs = {frozenset((a.name, b.name)) for a, b in twins.items()}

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
                if frozenset((obj_a.name, obj_b.name)) in twin_pairs:
                    continue  # reported once, as spaces in the same place
                if abs(geom.vec_dot(na, geom.vec_sub(cb, ca))) > max(tol, 1e-3):
                    continue  # parallel planes, not touching
                if bc_a == "Surface" and bc_b == "Surface":
                    hit = lookup.partner(obj_a, fa)
                    if hit is not None and hit[0] is obj_b and hit[1] == fb:
                        continue
                if (i, j) in reported or not _overlaps(pa, pb, na):
                    continue
                reported.add((i, j))
                same = (
                    geom.vec_length(geom.vec_sub(ca, cb)) <= max(tol * 2.0, 0.05)
                    and abs(area_a - area_b) / max(area_a, area_b, 1e-6) <= 0.05
                )
                if same and (bc_a == "Surface" or bc_b == "Surface"):
                    taken = obj_a if bc_a == "Surface" else obj_b
                    msg = (f"face {fa}: lies on {obj_b.name} face {fb}, but {taken.name}'s face is already "
                           "matched to another surface. Look for overlapping spaces.")
                elif same:
                    msg = f"face {fa}: touches {obj_b.name} face {fb} but they are not matched; run Match Surfaces."
                else:
                    msg = f"face {fa}: partly touches {obj_b.name} face {fb}; run Intersect & Match (SDK) to split and match them."
                issues.append((obj_a.name, msg, fa))
    return issues
