"""Draw Window: place a rectangular sub-surface on one face of a space.

Positions on a face use a 2D frame seen from outside the space: ``x`` runs to the right
along the face and ``y`` runs up it, both measured from the bottom-left corner of the
face's bounding box. A window is then just ``offset`` (x of its left edge), ``sill``
(y of its bottom edge), ``width`` and ``height``.
"""

from typing import List, Optional, Sequence, Tuple

import bpy
from mathutils import Matrix, Vector

from . import geometry as geom
from . import materials, operations
from . import space_mesh as sm

MIN_SIZE = 0.05  # m: smaller drags count as a click
DEFAULT_SIZE = {
    "wall": (1.2, 1.5, 0.9),  # width, height, sill
    "door": (0.9, 2.1, 0.0),
    "roof": (1.0, 1.0, None),  # skylight: centred on the click
}
DOOR_TYPES = {"Door", "GlassDoor", "OverheadDoor"}


class FaceFrame:
    """Right/up axes of a face as seen from outside, and its extent in that frame."""

    def __init__(self, pts: Sequence[geom.Vec3]):
        self.pts = [Vector(p) for p in pts]
        self.normal = Vector(geom.polygon_normal_newell(pts)).normalized()
        n = self.normal
        right = Vector((0.0, 0.0, 1.0)).cross(n)
        if right.length < 1e-6:  # flat roof or floor: x along world X
            right = Vector((1.0, 0.0, 0.0)) if n.z > 0 else Vector((-1.0, 0.0, 0.0))
        self.right = right.normalized()
        self.up = n.cross(self.right).normalized()
        xs = [p.dot(self.right) for p in self.pts]
        ys = [p.dot(self.up) for p in self.pts]
        self.x0, self.y0 = min(xs), min(ys)
        self.width, self.height = max(xs) - self.x0, max(ys) - self.y0
        self.plane_d = self.pts[0].dot(n)
        self.poly2d = [self.to_2d(p) for p in self.pts]

    @property
    def kind(self) -> str:
        if self.normal.z < -0.5:
            return "floor"
        if self.normal.z > 0.5:
            return "roof"
        return "wall"

    def to_2d(self, p) -> Tuple[float, float]:
        p = Vector(p)
        return p.dot(self.right) - self.x0, p.dot(self.up) - self.y0

    def to_3d(self, x: float, y: float) -> Vector:
        return (
            self.right * (x + self.x0)
            + self.up * (y + self.y0)
            + self.normal * self.plane_d
        )

    def contains(self, x: float, y: float) -> bool:
        return geom.is_point_inside_polygon_2d((x, y), self.poly2d)


def rect_corners(frame: FaceFrame, offset: float, sill: float, width: float, height: float) -> List[Vector]:
    """World corners, counter-clockwise seen from outside (normal = face normal)."""
    return [
        frame.to_3d(offset, sill),
        frame.to_3d(offset + width, sill),
        frame.to_3d(offset + width, sill + height),
        frame.to_3d(offset, sill + height),
    ]


def rect_from_drag(a: Tuple[float, float], b: Tuple[float, float]) -> Tuple[float, float, float, float]:
    """(offset, sill, width, height) of the rectangle with corners a and b."""
    return min(a[0], b[0]), min(a[1], b[1]), abs(a[0] - b[0]), abs(a[1] - b[1])


def rect_from_click(frame: FaceFrame, at: Tuple[float, float], sub_type: str) -> Tuple[float, float, float, float]:
    """Default-sized window for a click: centred on it horizontally, standard sill height."""
    key = "door" if sub_type in DOOR_TYPES else ("roof" if frame.kind == "roof" else "wall")
    w, h, sill = DEFAULT_SIZE[key]
    w, h = min(w, frame.width * 0.8), min(h, frame.height * 0.8)
    if sill is None:
        sill = at[1] - h / 2
    return at[0] - w / 2, sill, w, h


def fit_inside(frame: FaceFrame, offset, sill, width, height, margin: float = 0.02):
    """Shrink and move a rectangle so it stays ``margin`` inside the face's bounding box."""
    width = max(MIN_SIZE, min(width, frame.width - 2 * margin))
    height = max(MIN_SIZE, min(height, frame.height - 2 * margin))
    offset = min(max(offset, margin), frame.width - margin - width)
    sill = min(max(sill, margin), frame.height - margin - height)
    return offset, sill, width, height


def outside_corners(frame: FaceFrame, offset, sill, width, height) -> int:
    """How many of the rectangle's corners fall outside the face (for non-rectangular walls)."""
    pts = [(offset, sill), (offset + width, sill), (offset + width, sill + height), (offset, sill + height)]
    return sum(not frame.contains(x, y) for x, y in pts)


def space_face_frame(space: bpy.types.Object, face_index: int) -> Optional[FaceFrame]:
    faces = sm.world_faces(space)
    if not 0 <= face_index < len(faces) or len(faces[face_index]) < 3:
        return None
    return FaceFrame(faces[face_index])


def add_window(
    context,
    space: bpy.types.Object,
    face_index: int,
    offset: float,
    sill: float,
    width: float,
    height: float,
    sub_type: str = "FixedWindow",
    name: str = "",
) -> bpy.types.Object:
    """Create a rectangular sub-surface on a space face and tag it.

    The rectangle is kept inside the face's bounding box. Raises ValueError for floors and
    for windows that would not lie inside the face.
    """
    frame = space_face_frame(space, face_index)
    if frame is None:
        raise ValueError("That face no longer exists. Draw the window again.")
    if frame.kind == "floor":
        raise ValueError("Windows can't go on floors. Draw on a wall or a roof.")
    offset, sill, width, height = fit_inside(frame, offset, sill, width, height)
    if outside_corners(frame, offset, sill, width, height):
        raise ValueError("The window must fit inside the wall. Make it smaller or move it.")

    corners = rect_corners(frame, offset, sill, width, height)
    centre = sum(corners, Vector()) / 4
    base = name or ("Skylight" if sub_type == "Skylight" else "Door" if sub_type in DOOR_TYPES else "Window")
    base = f"{space.openstudio.os_name or space.name} {base}"
    if base in bpy.data.objects:
        i = 2
        while f"{base} {i}" in bpy.data.objects:
            i += 1
        base = f"{base} {i}"
    mesh = bpy.data.meshes.new(base)
    mesh.from_pydata([tuple(c - centre) for c in corners], [], [[0, 1, 2, 3]])
    mesh.update()
    obj = bpy.data.objects.new(base, mesh)
    cols = space.users_collection or (context.scene.collection,)
    cols[0].objects.link(obj)
    obj.matrix_world = Matrix.Translation(centre)
    context.view_layer.update()

    operations.convert_selected_to_subsurface(context, sub_type, obj=obj, repaint=False)
    if obj.parent is not space:  # e.g. the face lies on another space's matched face first
        mw = obj.matrix_world.copy()
        obj.parent = space
        obj.matrix_parent_inverse = space.matrix_world.inverted()
        obj.matrix_world = mw
        obj.openstudio.space_name = space.openstudio.os_name
    materials.apply_render_mode(context, context.scene.openstudio.render_mode)
    return obj


def default_type_for(frame: FaceFrame, sub_type: str) -> str:
    """Windows on roofs become skylights."""
    if frame.kind == "roof" and sub_type in {"FixedWindow", "OperableWindow"}:
        return "Skylight"
    return sub_type

