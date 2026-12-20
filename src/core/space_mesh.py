"""One mesh per OpenStudio Space: each face is a Surface.

Per-face data lives in three integer face attributes (they follow faces through
Edit Mode operations such as extrude, knife and split):

* ``os_sid``  - key into ``obj.openstudio.surfaces`` (records holding handle, name,
  construction, adjacency, exposure). 0 = not yet assigned.
* ``os_type`` - 0 = Auto (from the face normal), else index into SURFACE_TYPES.
* ``os_bc``   - 0 = Auto (Ground at/below ground level, else Outdoors), else index
  into BOUNDARY_CONDITIONS.

Faces created in Edit Mode copy the attributes of the face they came from; a copied
``os_sid`` is detected as a duplicate and given a fresh record, so the new face becomes
a new Surface on export instead of fighting over the original's handle.
"""

from typing import Dict, List, Optional, Sequence, Tuple

import re

import bmesh
import bpy
from mathutils import Matrix

from . import geometry as geom

ATTR_SID = "os_sid"
ATTR_TYPE = "os_type"
ATTR_BC = "os_bc"
FACE_ATTRS = (ATTR_SID, ATTR_TYPE, ATTR_BC)

SURFACE_TYPES = ("Auto", "Wall", "Floor", "RoofCeiling")
BOUNDARY_CONDITIONS = (
    "Auto",
    "Outdoors",
    "Ground",
    "Surface",
    "Adiabatic",
    "Foundation",
    "OtherSideCoefficients",
    "OtherSideConditionsModel",
)

SURFACE_TYPE_ENUM = [
    ("Auto", "Auto", "Infer from the face normal (Wall, Floor or Roof/Ceiling)"),
    ("Wall", "Wall", ""),
    ("Floor", "Floor", ""),
    ("RoofCeiling", "Roof / Ceiling", ""),
]
BOUNDARY_ENUM = [("Auto", "Auto", "Ground if at or below Ground Level, else Outdoors")] + [
    (b, b, "") for b in BOUNDARY_CONDITIONS[1:]
]


def is_space_mesh(obj: Optional[bpy.types.Object]) -> bool:
    return obj is not None and obj.type == "MESH" and obj.openstudio.role == "SPACE"


# ---------------------------------------------------------------------------
# Raw attribute access (object mode or edit mode)
# ---------------------------------------------------------------------------


class FaceData:
    """Read/write the integer face attributes of a mesh in either object or edit mode.

    Use as a context manager; changes are written back on exit.
    """

    def __init__(self, obj: bpy.types.Object):
        self.obj = obj
        self.mesh = obj.data
        self.edit = obj.mode == "EDIT"
        self.bm = None

    def __enter__(self):
        if self.edit:
            self.bm = bmesh.from_edit_mesh(self.mesh)
            self.bm.faces.ensure_lookup_table()
            self.layers = {}
            for name in FACE_ATTRS:
                layer = self.bm.faces.layers.int.get(name)
                if layer is None:
                    layer = self.bm.faces.layers.int.new(name)
                self.layers[name] = layer
            self.values = {n: [f[self.layers[n]] for f in self.bm.faces] for n in FACE_ATTRS}
            self.selected = [f.select for f in self.bm.faces]
        else:
            ensure_attributes(self.mesh)
            n = len(self.mesh.polygons)
            self.values = {}
            for name in FACE_ATTRS:
                buf = [0] * n
                self.mesh.attributes[name].data.foreach_get("value", buf)
                self.values[name] = buf
            self.selected = [p.select for p in self.mesh.polygons]
        self._orig = {n: list(v) for n, v in self.values.items()}
        return self

    def __exit__(self, *exc):
        if any(self.values[n] != self._orig[n] for n in FACE_ATTRS):
            if self.edit:
                for n in FACE_ATTRS:
                    layer = self.layers[n]
                    for f, v in zip(self.bm.faces, self.values[n]):
                        f[layer] = v
                bmesh.update_edit_mesh(self.mesh, loop_triangles=False, destructive=False)
            else:
                for n in FACE_ATTRS:
                    self.mesh.attributes[n].data.foreach_set("value", self.values[n])
                self.mesh.update()
        return False

    def __len__(self):
        return len(self.values[ATTR_SID])


def face_count(obj: bpy.types.Object) -> int:
    """Number of faces, current in Edit Mode too (mesh data lags behind there)."""
    if obj.mode == "EDIT":
        return len(bmesh.from_edit_mesh(obj.data).faces)
    return len(obj.data.polygons)


def ensure_attributes(mesh: bpy.types.Mesh) -> None:
    for name in FACE_ATTRS:
        attr = mesh.attributes.get(name)
        if attr is None:
            mesh.attributes.new(name, "INT", "FACE")


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------


def records_by_sid(obj: bpy.types.Object) -> Dict[int, object]:
    return {r.sid: r for r in obj.openstudio.surfaces}


def ensure_face_records(obj: bpy.types.Object) -> List[object]:
    """Give every face a unique ``os_sid`` with a record; prune orphaned records.

    Returns the record of each face, in face order.
    """
    props = obj.openstudio
    with FaceData(obj) as fd:
        sids = fd.values[ATTR_SID]
        recs = records_by_sid(obj)
        next_sid = max([0] + list(recs) + sids) + 1
        seen = set()
        for i, sid in enumerate(sids):
            if sid > 0 and sid not in seen and sid in recs:
                seen.add(sid)
                continue
            new = props.surfaces.add()
            new.sid = next_sid
            src = recs.get(sid) if sid > 0 else None
            if src is not None:
                # A face split or extruded from an existing one keeps its construction
                new.construction = src.construction
                new.sun_exposure = src.sun_exposure
                new.wind_exposure = src.wind_exposure
            recs[next_sid] = new
            sids[i] = next_sid
            seen.add(next_sid)
            next_sid += 1
        # prune
        for idx in reversed(range(len(props.surfaces))):
            if props.surfaces[idx].sid not in seen:
                props.surfaces.remove(idx)
        final = list(sids)
    if any(not r.name for r in props.surfaces):
        name_new_surfaces([obj])
    recs = records_by_sid(obj)
    return [recs[s] for s in final]


_SURFACE_NAME = re.compile(r"^Surface (\d+)$")


def name_new_surfaces(objs) -> int:
    """Give every unnamed surface record a unique OpenStudio-style name ("Surface 12").

    Names are unique across all spaces of all scenes, and numbered after the highest
    "Surface N" in use, the way OpenStudio numbers new surfaces. Returns names given.
    """
    unnamed = [r for o in objs for r in o.openstudio.surfaces if not r.name]
    if not unnamed:
        return 0
    used = set()
    top = 0
    for o in bpy.data.objects:
        if o.type != "MESH" or o.openstudio.role != "SPACE":
            continue
        for r in o.openstudio.surfaces:
            if r.name:
                used.add(r.name)
                m = _SURFACE_NAME.match(r.name)
                if m:
                    top = max(top, int(m.group(1)))
    for r in unnamed:
        top += 1
        while f"Surface {top}" in used:
            top += 1
        r.name = f"Surface {top}"
        used.add(r.name)
    return len(unnamed)


# ---------------------------------------------------------------------------
# Effective values
# ---------------------------------------------------------------------------


def effective_type(type_val: int, pts_world: Sequence[geom.Vec3]) -> str:
    if 0 < type_val < len(SURFACE_TYPES):
        return SURFACE_TYPES[type_val]
    return geom.infer_surface_type(geom.polygon_normal_newell(pts_world))


def effective_bc(bc_val: int, surface_type: str, pts_world, ground_level: float, tol: float) -> str:
    if 0 < bc_val < len(BOUNDARY_CONDITIONS):
        return BOUNDARY_CONDITIONS[bc_val]
    return geom.default_boundary_condition(surface_type, pts_world, ground_level, tol)


def type_index(name: str) -> int:
    return SURFACE_TYPES.index(name) if name in SURFACE_TYPES else 0


def bc_index(name: str) -> int:
    return BOUNDARY_CONDITIONS.index(name) if name in BOUNDARY_CONDITIONS else 0


def world_faces(obj: bpy.types.Object, matrix: Optional[Matrix] = None) -> List[List[geom.Vec3]]:
    """Vertices of every face, transformed by ``matrix`` (default: world matrix)."""
    m = obj.matrix_world if matrix is None else matrix
    mesh = obj.data
    if obj.mode == "EDIT":
        bm = bmesh.from_edit_mesh(mesh)
        return [[tuple(m @ v.co) for v in f.verts] for f in bm.faces]
    co = [m @ v.co for v in mesh.vertices]
    return [[tuple(co[i]) for i in p.vertices] for p in mesh.polygons]


def face_infos(obj: bpy.types.Object, scene: bpy.types.Scene) -> List[Tuple[str, str]]:
    """(surface type, boundary condition) of every face, with Auto resolved."""
    sp = scene.openstudio
    faces = world_faces(obj)
    with FaceData(obj) as fd:
        types = list(fd.values[ATTR_TYPE])
        bcs = list(fd.values[ATTR_BC])
    out = []
    for pts, t, b in zip(faces, types, bcs):
        st = effective_type(t, pts)
        out.append((st, effective_bc(b, st, pts, sp.ground_level, sp.tolerance)))
    return out


# ---------------------------------------------------------------------------
# Building space objects
# ---------------------------------------------------------------------------


def weld_faces(faces: Sequence[Sequence[geom.Vec3]], digits: int = 5):
    """Shared-vertex mesh data from independent polygons.

    Returns (verts, face_indices, kept) where kept[i] is the index of the input face
    each output face came from (degenerate faces are dropped).
    """
    verts: List[geom.Vec3] = []
    index: Dict[Tuple[float, float, float], int] = {}
    out_faces: List[List[int]] = []
    kept: List[int] = []
    for fi, face in enumerate(faces):
        ids: List[int] = []
        for p in face:
            key = (round(p[0], digits), round(p[1], digits), round(p[2], digits))
            vid = index.get(key)
            if vid is None:
                vid = len(verts)
                index[key] = vid
                verts.append((float(p[0]), float(p[1]), float(p[2])))
            if not ids or ids[-1] != vid:
                ids.append(vid)
        if len(ids) > 1 and ids[0] == ids[-1]:
            ids.pop()
        if len(set(ids)) >= 3 and len(set(ids)) == len(ids):
            out_faces.append(ids)
            kept.append(fi)
    return verts, out_faces, kept


def build_space_object(
    name: str,
    faces_local: Sequence[Sequence[geom.Vec3]],
    collection: bpy.types.Collection,
    world: Matrix,
    face_types: Optional[Sequence[int]] = None,
    face_bcs: Optional[Sequence[int]] = None,
) -> Tuple[bpy.types.Object, List[int]]:
    """Create a Space mesh object. Returns (object, kept) - see ``weld_faces``."""
    verts, idx_faces, kept = weld_faces(faces_local)
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], idx_faces)
    mesh.update()
    ensure_attributes(mesh)
    n = len(idx_faces)
    mesh.attributes[ATTR_SID].data.foreach_set("value", list(range(1, n + 1)))
    if face_types is not None:
        mesh.attributes[ATTR_TYPE].data.foreach_set("value", [int(face_types[k]) for k in kept])
    if face_bcs is not None:
        mesh.attributes[ATTR_BC].data.foreach_set("value", [int(face_bcs[k]) for k in kept])

    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    obj.matrix_world = world
    p = obj.openstudio
    p.role = "SPACE"
    p.os_name = name
    p.space_name = name
    for i in range(n):
        rec = p.surfaces.add()
        rec.sid = i + 1
    name_new_surfaces([obj])
    return obj, kept
