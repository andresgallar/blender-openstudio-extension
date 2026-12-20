"""Turn the lines of a 2D floor plan (e.g. an imported DXF) into one face per room.

Pure Python (no bpy), so it can be unit-tested outside Blender.

The lines of a real plan rarely form closed loops per room: walls are drawn as
separate lines that meet in T-junctions, overlap where two rooms share a wall, or
cross each other. This module:

1. merges line ends that lie within ``tol`` of each other,
2. splits every line where another line crosses it or ends on it (T-junctions,
   overlapping shared walls),
3. drops dangling lines (door leaves, wall stubs) that cannot bound an area,
4. walks the resulting planar graph and returns each enclosed region as a
   counter-clockwise polygon,
5. drops regions that are too small or too thin to be rooms (wall cavities
   between double lines, door swings, hatching).
"""

import math
from collections import defaultdict
from typing import Dict, List, Sequence, Tuple

Point = Tuple[float, float]
Segment = Tuple[Point, Point]


class _Verts:
    """Vertex pool that merges points closer than ``tol``."""

    def __init__(self, tol: float):
        self.tol = tol
        self.cell = max(tol, 1e-9)
        self.pts: List[Point] = []
        self.grid: Dict[Tuple[int, int], List[int]] = defaultdict(list)

    def add(self, p: Point) -> int:
        cx, cy = int(math.floor(p[0] / self.cell)), int(math.floor(p[1] / self.cell))
        t2 = self.tol * self.tol
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for i in self.grid.get((cx + dx, cy + dy), ()):
                    q = self.pts[i]
                    if (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2 <= t2:
                        return i
        self.pts.append((float(p[0]), float(p[1])))
        self.grid[(cx, cy)].append(len(self.pts) - 1)
        return len(self.pts) - 1


def _split_params(a: Point, b: Point, c: Point, d: Point, tol: float):
    """Parameters along AB (and CD) where segment CD touches segment AB.

    Returns a list of (t_on_ab, u_on_cd) pairs, both in [0, 1].
    """
    rx, ry = b[0] - a[0], b[1] - a[1]
    sx, sy = d[0] - c[0], d[1] - c[1]
    lr = math.hypot(rx, ry)
    ls = math.hypot(sx, sy)
    if lr < tol or ls < tol:
        return []
    out = []
    den = rx * sy - ry * sx
    if abs(den) > 1e-12 * lr * ls:
        qx, qy = c[0] - a[0], c[1] - a[1]
        t = (qx * sy - qy * sx) / den
        u = (qx * ry - qy * rx) / den
        et, eu = tol / lr, tol / ls
        if -et <= t <= 1 + et and -eu <= u <= 1 + eu:
            out.append((min(max(t, 0.0), 1.0), min(max(u, 0.0), 1.0)))
        return out
    # Parallel: only collinear overlaps matter; project each end onto the other segment.
    dist = abs((c[0] - a[0]) * ry - (c[1] - a[1]) * rx) / lr
    if dist > tol:
        return out
    for p, u in ((c, 0.0), (d, 1.0)):
        t = ((p[0] - a[0]) * rx + (p[1] - a[1]) * ry) / (lr * lr)
        if 0.0 <= t <= 1.0:
            out.append((t, u))
    for p, t in ((a, 0.0), (b, 1.0)):
        u = ((p[0] - c[0]) * sx + (p[1] - c[1]) * sy) / (ls * ls)
        if 0.0 <= u <= 1.0:
            out.append((t, u))
    return out


def planar_edges(segments: Sequence[Segment], tol: float = 0.01):
    """Merge, split and de-duplicate segments into a planar graph.

    Returns (points, edges) with edges as sorted (i, j) vertex index pairs.
    """
    segs = [((float(a[0]), float(a[1])), (float(b[0]), float(b[1]))) for a, b in segments]
    segs = [s for s in segs if math.hypot(s[1][0] - s[0][0], s[1][1] - s[0][1]) > tol]
    if not segs:
        return [], []

    # Spatial hash of segment bounding boxes to find candidate pairs.
    xs = [p[0] for s in segs for p in s]
    ys = [p[1] for s in segs for p in s]
    span = max(max(xs) - min(xs), max(ys) - min(ys), tol)
    cell = max(span / max(1.0, math.sqrt(len(segs))), tol * 4)
    grid: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    for k, (a, b) in enumerate(segs):
        x0, x1 = sorted((a[0], b[0]))
        y0, y1 = sorted((a[1], b[1]))
        for cx in range(int(math.floor((x0 - tol) / cell)), int(math.floor((x1 + tol) / cell)) + 1):
            for cy in range(int(math.floor((y0 - tol) / cell)), int(math.floor((y1 + tol) / cell)) + 1):
                grid[(cx, cy)].append(k)

    cuts: List[List[float]] = [[0.0, 1.0] for _ in segs]
    seen = set()
    for members in grid.values():
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                p, q = members[i], members[j]
                key = (p, q) if p < q else (q, p)
                if key in seen:
                    continue
                seen.add(key)
                for t, u in _split_params(segs[p][0], segs[p][1], segs[q][0], segs[q][1], tol):
                    cuts[p].append(t)
                    cuts[q].append(u)

    verts = _Verts(tol)
    edges = set()
    for (a, b), ts in zip(segs, cuts):
        ids = []
        for t in sorted(set(ts)):
            i = verts.add((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            if not ids or ids[-1] != i:
                ids.append(i)
        for i, j in zip(ids, ids[1:]):
            if i != j:
                edges.add((i, j) if i < j else (j, i))
    return verts.pts, sorted(edges)


def _prune_dangling(edges):
    adj = defaultdict(set)
    for i, j in edges:
        adj[i].add(j)
        adj[j].add(i)
    stack = [v for v, n in adj.items() if len(n) < 2]
    while stack:
        v = stack.pop()
        for w in list(adj.get(v, ())):
            adj[w].discard(v)
            if len(adj[w]) < 2:
                stack.append(w)
        adj.pop(v, None)
    return adj


def signed_area(poly: Sequence[Point]) -> float:
    a = 0.0
    for (x0, y0), (x1, y1) in zip(poly, list(poly[1:]) + [poly[0]]):
        a += x0 * y1 - x1 * y0
    return a / 2.0


def perimeter(poly: Sequence[Point]) -> float:
    return sum(math.hypot(x1 - x0, y1 - y0) for (x0, y0), (x1, y1) in zip(poly, list(poly[1:]) + [poly[0]]))


def _drop_collinear(ids, pts, adj, tol):
    """Remove vertices that are mere breaks in a straight line (degree 2, collinear)."""
    out = list(ids)
    changed = True
    while changed and len(out) > 3:
        changed = False
        for k in range(len(out)):
            v = out[k]
            if len(adj[v]) != 2:
                continue
            a, b, c = pts[out[k - 1]], pts[v], pts[out[(k + 1) % len(out)]]
            lac = math.hypot(c[0] - a[0], c[1] - a[1])
            if lac < 1e-12:
                continue
            dist = abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) / lac
            if dist <= tol * 0.5:
                del out[k]
                changed = True
                break
    return out


def _trace_faces(pts, adj):
    """Bounded faces of the planar graph as vertex cycles, plus directed edge -> face index."""
    order = {}
    for v, nbrs in adj.items():
        px, py = pts[v]
        order[v] = sorted(nbrs, key=lambda w: math.atan2(pts[w][1] - py, pts[w][0] - px))
    used = set()
    faces = []
    outers = []
    owner = {}
    for v0, nbrs in order.items():
        for w0 in nbrs:
            if (v0, w0) in used:
                continue
            cycle, darts = [], []
            u, v = v0, w0
            ok = True
            while (u, v) not in used:
                used.add((u, v))
                cycle.append(u)
                darts.append((u, v))
                ring = order[v]
                k = ring.index(u)
                u, v = v, ring[k - 1]  # next edge clockwise from the one we came in on
                if len(cycle) > len(pts) + 1:
                    ok = False
                    break
            if not ok or len(cycle) < 3:
                continue
            if signed_area([pts[i] for i in cycle]) <= 0:
                outers.append(cycle)  # outer boundary of a connected group of lines
                continue
            for d in darts:
                owner[d] = len(faces)
            faces.append(cycle)
    return faces, owner, outers


def _holes(pts, faces, outers):
    """For each face, (area, perimeter) of the line groups lying directly inside it."""
    out = [[] for _ in faces]
    if not outers or len(outers) < 2:
        return out
    polys = [[pts[i] for i in c] for c in faces]
    boxes = [(min(p[0] for p in q), min(p[1] for p in q), max(p[0] for p in q), max(p[1] for p in q)) for q in polys]
    groups = []
    for c in outers:
        poly = [pts[i] for i in c]
        groups.append((set(c), poly[0], -signed_area(poly), perimeter(poly)))
    for fi, cycle in enumerate(faces):
        own = set(cycle)
        bx0, by0, bx1, by1 = boxes[fi]
        inside = []
        for gi, (verts, rep, area, per) in enumerate(groups):
            if verts & own or not (bx0 <= rep[0] <= bx1 and by0 <= rep[1] <= by1):
                continue
            if _point_in_poly(rep, polys[fi]):
                inside.append(gi)
        # keep only groups not nested inside a face of another group in this face
        direct = []
        for gi in inside:
            rep = groups[gi][1]
            nested = False
            for gj in inside:
                if gj == gi:
                    continue
                for fj, cyc in enumerate(faces):
                    if set(cyc) <= groups[gj][0] and _point_in_poly(rep, polys[fj]):
                        nested = True
                        break
                if nested:
                    break
            if not nested:
                direct.append((groups[gi][2], groups[gi][3]))
        out[fi] = direct
    return out


def room_polygons(
    segments: Sequence[Segment],
    tol: float = 0.01,
    min_area: float = 1.0,
    min_width: float = 0.5,
    double_walls: bool = False,
    max_wall: float = 0.5,
    exterior: str = "CENTRE",
):
    """Return (rooms, stats): CCW room polygons found in ``segments``.

    Areas smaller than ``min_area`` (door swings, hatching) are merged into the
    largest room they touch. Areas narrower than ``min_width`` (the strip between
    the two lines of a thick wall) are left out. ``min_width`` is compared with
    4 * area / perimeter, which equals the side of a square and about twice the
    thickness of a long thin strip.
    """
    pts, edges = planar_edges(segments, tol)
    adj = _prune_dangling(edges)

    def kind(cycle):
        poly = [pts[i] for i in cycle]
        area = signed_area(poly)
        if area < min_area:
            return "small"
        if 2.0 * area / perimeter(poly) < min_width:
            return "thin"
        return "room"

    merged = 0
    for _ in range(50):
        faces, owner, outers = _trace_faces(pts, adj)
        kinds = [kind(c) for c in faces]
        cut = set()
        for fi, cycle in enumerate(faces):
            if kinds[fi] != "small":
                continue
            # neighbouring rooms across each edge of this small area
            shared = defaultdict(list)
            for u, v in zip(cycle, cycle[1:] + cycle[:1]):
                fj = owner.get((v, u))
                if fj is not None and kinds[fj] == "room":
                    shared[fj].append((u, v))
            if shared:
                best = max(shared, key=lambda fj: signed_area([pts[i] for i in faces[fj]]))
                cut.update(shared[best])
                merged += 1
        if not cut:
            break
        for u, v in cut:
            adj[u].discard(v)
            adj[v].discard(u)
        adj = _prune_dangling([(u, v) for u in adj for v in adj[u] if u < v])

    # Groups of lines drawn inside a face without touching it (rooms inside an outer
    # wall line, a column in a room) are holes in that face.
    holes = _holes(pts, faces, outers)
    rooms: List[List[Point]] = []
    small = thin = surround = 0
    for fi, (cycle, k) in enumerate(zip(faces, kinds)):
        if holes[fi] and k == "room":
            poly = [pts[i] for i in cycle]
            area = signed_area(poly) - sum(a for a, _p in holes[fi])
            per = perimeter(poly) + sum(p for _a, p in holes[fi])
            if area < min_area:
                k = "small"
            elif 2.0 * area / per < min_width:
                k = "thin"
            elif sum(a for a, _p in holes[fi]) <= max(2.0 * min_area, 0.05 * signed_area(poly)):
                pass  # e.g. a column inside a room: keep the room, ignore the column
            else:
                k = "surround"
        if k == "small":
            small += 1
        elif k == "thin":
            thin += 1
        elif k == "surround":
            surround += 1
        else:
            rooms.append([pts[i] for i in _drop_collinear(cycle, pts, adj, tol)])
    stats = {"lines": len(segments), "edges": len(edges), "small": small, "thin": thin, "merged": merged, "surround": surround}
    if double_walls and rooms:
        rooms, stats["walls"] = to_centre_lines(rooms, [(pts[i], pts[j]) for i, j in edges], tol, max_wall, exterior)
    rooms.sort(key=lambda p: (-round(max(q[1] for q in p), 3), round(min(q[0] for q in p), 3)))
    return rooms, stats


# ---------------------------------------------------------------------------
# Double wall lines -> centre lines
# ---------------------------------------------------------------------------


def _point_in_poly(p: Point, poly: Sequence[Point]) -> bool:
    x, y = p
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _wall_offsets(room, lines, grid, cell, rooms, boxes, tol, max_wall, exterior):
    """Outward offset of each edge of ``room`` and the wall thickness found behind it."""
    out = []
    n = len(room)
    for k in range(n):
        a, b = room[k], room[(k + 1) % n]
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        if L < 1e-9:
            out.append((0.0, None))
            continue
        ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
        nx, ny = uy, -ux  # outward for a counter-clockwise room
        cands = set()
        x0, x1 = min(a[0], b[0]) - max_wall, max(a[0], b[0]) + max_wall
        y0, y1 = min(a[1], b[1]) - max_wall, max(a[1], b[1]) + max_wall
        for cx in range(int(math.floor(x0 / cell)), int(math.floor(x1 / cell)) + 1):
            for cy in range(int(math.floor(y0 / cell)), int(math.floor(y1 / cell)) + 1):
                cands.update(grid.get((cx, cy), ()))
        best = None
        for li in cands:
            c, d = lines[li]
            ll = math.hypot(d[0] - c[0], d[1] - c[1])
            if ll < 1e-9 or abs(ux * (d[1] - c[1]) / ll - uy * (d[0] - c[0]) / ll) > 0.02:
                continue
            sc = (c[0] - a[0]) * nx + (c[1] - a[1]) * ny
            sd = (d[0] - a[0]) * nx + (d[1] - a[1]) * ny
            dist = (sc + sd) / 2
            if not (2 * tol < dist <= max_wall + tol) or abs(sc - sd) > tol:
                continue
            tc = (c[0] - a[0]) * ux + (c[1] - a[1]) * uy
            td = (d[0] - a[0]) * ux + (d[1] - a[1]) * uy
            lo, hi = max(0.0, min(tc, td)), min(L, max(tc, td))
            if hi - lo < min(0.25 * L, 1.0):
                continue
            if best is None or dist < best[0] - tol:
                best = (dist, (lo + hi) / 2)
        if best is None:
            out.append((0.0, None))  # single line, or nothing behind this edge
            continue
        dist, t = best
        probe = (a[0] + ux * t + nx * (dist + 3 * tol), a[1] + uy * t + ny * (dist + 3 * tol))
        neighbour = any(
            r is not room and bx0 <= probe[0] <= bx1 and by0 <= probe[1] <= by1 and _point_in_poly(probe, r)
            for r, (bx0, by0, bx1, by1) in zip(rooms, boxes)
        )
        if neighbour:
            off = dist / 2
        else:
            off = {"INSIDE": 0.0, "CENTRE": dist / 2, "OUTSIDE": dist}.get(exterior, dist / 2)
        out.append((off, dist))
    return out


def _offset_polygon(room, offsets, tol):
    n = len(room)
    pts = []
    for k in range(n):
        p = room[k]
        a0, b0 = room[k - 1], p
        a1, b1 = p, room[(k + 1) % n]
        o0, o1 = offsets[k - 1], offsets[k]
        u0 = (b0[0] - a0[0], b0[1] - a0[1])
        u1 = (b1[0] - a1[0], b1[1] - a1[1])
        l0, l1 = math.hypot(*u0) or 1.0, math.hypot(*u1) or 1.0
        u0, u1 = (u0[0] / l0, u0[1] / l0), (u1[0] / l1, u1[1] / l1)
        n0, n1 = (u0[1], -u0[0]), (u1[1], -u1[0])
        q0 = (p[0] + n0[0] * o0, p[1] + n0[1] * o0)
        q1 = (p[0] + n1[0] * o1, p[1] + n1[1] * o1)
        cross = u0[0] * u1[1] - u0[1] * u1[0]
        if abs(cross) < 1e-6:
            pts.append(q0)
            if math.hypot(q1[0] - q0[0], q1[1] - q0[1]) > tol:
                pts.append(q1)  # a step where the wall thickness changes
            continue
        # intersect q0 + s*u0 with q1 + t*u1
        s = ((q1[0] - q0[0]) * u1[1] - (q1[1] - q0[1]) * u1[0]) / cross
        x = (q0[0] + s * u0[0], q0[1] + s * u0[1])
        if math.hypot(x[0] - p[0], x[1] - p[1]) > 4 * max(o0, o1, tol):
            pts.extend([q0, q1])  # very sharp corner: bevel instead of a long spike
        else:
            pts.append(x)
    return pts


def to_centre_lines(rooms, lines, tol=0.01, max_wall=0.5, exterior="CENTRE"):
    """Move each room out to the centre line of the double wall lines around it.

    Returns (rooms, wall thicknesses found).
    """
    cell = max(max_wall * 2, tol * 10)
    grid: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    for li, (c, d) in enumerate(lines):
        for cx in range(int(math.floor(min(c[0], d[0]) / cell)), int(math.floor(max(c[0], d[0]) / cell)) + 1):
            for cy in range(int(math.floor(min(c[1], d[1]) / cell)), int(math.floor(max(c[1], d[1]) / cell)) + 1):
                grid[(cx, cy)].append(li)
    boxes = [(min(p[0] for p in r), min(p[1] for p in r), max(p[0] for p in r), max(p[1] for p in r)) for r in rooms]
    walls = []
    moved = []
    for room in rooms:
        offs = _wall_offsets(room, lines, grid, cell, rooms, boxes, tol, max_wall, exterior)
        walls += [d for _o, d in offs if d is not None]
        moved.append(_offset_polygon(room, [o for o, _d in offs], tol))

    # Snap corners that now meet, and add a vertex wherever another room's corner
    # lies on an edge, so shared walls match face to face.
    pool = _Verts(tol * 2)
    ids = [[pool.add(p) for p in r] for r in moved]
    vpts = pool.pts
    vgrid: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    for vi, p in enumerate(vpts):
        vgrid[(int(math.floor(p[0] / cell)), int(math.floor(p[1] / cell)))].append(vi)
    out = []
    for r in ids:
        ring = [v for k, v in enumerate(r) if v != r[k - 1]]
        poly = []
        for k in range(len(ring)):
            i, j = ring[k], ring[(k + 1) % len(ring)]
            a, b = vpts[i], vpts[j]
            poly.append(i)
            L = math.hypot(b[0] - a[0], b[1] - a[1])
            if L < 1e-9:
                continue
            ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
            extra = []
            for cx in range(int(math.floor(min(a[0], b[0]) / cell)) - 1, int(math.floor(max(a[0], b[0]) / cell)) + 2):
                for cy in range(int(math.floor(min(a[1], b[1]) / cell)) - 1, int(math.floor(max(a[1], b[1]) / cell)) + 2):
                    for vi in vgrid.get((cx, cy), ()):
                        if vi in (i, j):
                            continue
                        q = vpts[vi]
                        t = (q[0] - a[0]) * ux + (q[1] - a[1]) * uy
                        if tol < t < L - tol and abs((q[0] - a[0]) * uy - (q[1] - a[1]) * ux) <= tol:
                            extra.append((t, vi))
            poly += [vi for _t, vi in sorted(set(extra))]
        out.append([vpts[v] for v in poly])
    return out, walls
