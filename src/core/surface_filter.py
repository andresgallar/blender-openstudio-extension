"""Hide surfaces by kind (roofs, ceilings, floors, exterior / interior walls) in the viewport.

A space is one mesh, so its faces cannot be hidden with object visibility. Each
face gets a boolean attribute, and a Geometry Nodes modifier (viewport only, off
in Edit Mode) deletes the flagged faces from the displayed mesh. The mesh data
itself, and so the export, is untouched.

In Edit Mode the faces are hidden the Blender way instead (as with H), and marked so
that only the faces hidden here are shown again; faces you hid yourself stay hidden.
"""

from typing import Iterable, List, Optional

import bmesh
import bpy

from . import space_mesh as sm

ATTR = "os_hidden"
EDIT_MARK = "os_filter_hidden"  # int face layer: 1 = hidden by the filter in Edit Mode
MODIFIER = "OS Hide Surfaces"
NODE_GROUP = "OS Hide Surfaces"

# scene property -> surface kind
FLAGS = {
    "show_roofs": "ROOF",
    "show_ceilings": "CEILING",
    "show_floors": "FLOOR",
    "show_ext_walls": "EXT_WALL",
    "show_int_walls": "INT_WALL",
}
_INTERIOR_BC = {"Surface", "Adiabatic"}


def kind(surface_type: str, bc: str) -> str:
    inside = bc in _INTERIOR_BC
    if surface_type == "Wall":
        return "INT_WALL" if inside else "EXT_WALL"
    if surface_type == "Floor":
        return "FLOOR"
    return "CEILING" if inside else "ROOF"


def hidden_kinds(scene) -> set:
    sp = scene.openstudio
    return {k for prop, k in FLAGS.items() if not getattr(sp, prop)}


def _node_group() -> bpy.types.NodeTree:
    ng = bpy.data.node_groups.get(NODE_GROUP)
    if ng is not None and ng.bl_idname == "GeometryNodeTree":
        return ng
    ng = bpy.data.node_groups.new(NODE_GROUP, "GeometryNodeTree")
    ng.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    gin = ng.nodes.new("NodeGroupInput")
    gout = ng.nodes.new("NodeGroupOutput")
    attr = ng.nodes.new("GeometryNodeInputNamedAttribute")
    attr.data_type = "BOOLEAN"
    attr.inputs["Name"].default_value = ATTR
    delete = ng.nodes.new("GeometryNodeDeleteGeometry")
    delete.domain = "FACE"
    gin.location, attr.location, delete.location, gout.location = (-400, 0), (-400, -150), (-150, 0), (100, 0)
    ng.links.new(gin.outputs[0], delete.inputs["Geometry"])
    ng.links.new(attr.outputs["Attribute"], delete.inputs["Selection"])
    ng.links.new(delete.outputs["Geometry"], gout.inputs[0])
    return ng


def _set_modifier(obj, on: bool) -> None:
    mod = obj.modifiers.get(MODIFIER)
    if not on:
        if mod is not None:
            obj.modifiers.remove(mod)
        return
    if mod is None:
        mod = obj.modifiers.new(MODIFIER, "NODES")
        mod.node_group = _node_group()
        mod.show_in_editmode = False
        mod.show_render = False


def refresh(scene, objs: Optional[Iterable] = None) -> int:
    """Flag the hidden faces of the given spaces (default: all). Returns faces hidden."""
    hide = hidden_kinds(scene)
    targets: List = [o for o in (objs if objs is not None else scene.objects) if o is not None and sm.is_space_mesh(o)]
    total = 0
    for obj in targets:
        if obj.mode == "EDIT":
            total += _refresh_edit(obj, scene, hide)
            continue
        mesh = obj.data
        flags = [False] * len(mesh.polygons)
        if hide:
            for i, (st, bc) in enumerate(sm.face_infos(obj, scene)):
                flags[i] = kind(st, bc) in hide
        n = sum(flags)
        total += n
        attr = mesh.attributes.get(ATTR)
        if n:
            if attr is None or attr.domain != "FACE" or attr.data_type != "BOOLEAN":
                if attr is not None:
                    mesh.attributes.remove(attr)
                attr = mesh.attributes.new(ATTR, "BOOLEAN", "FACE")
            attr.data.foreach_set("value", flags)
            mesh.update()
        elif attr is not None:
            mesh.attributes.remove(attr)
        _set_modifier(obj, n > 0)
    return total


def _refresh_edit(obj, scene, hide: set) -> int:
    mesh = obj.data
    bm = bmesh.from_edit_mesh(mesh)
    mark = bm.faces.layers.int.get(EDIT_MARK)
    if mark is None:
        if not hide:
            return 0
        mark = bm.faces.layers.int.new(EDIT_MARK)
    infos = sm.face_infos(obj, scene) if hide else [None] * len(bm.faces)
    n = 0
    changed = False
    for face, info in zip(bm.faces, infos):
        want = info is not None and kind(*info) in hide
        if want:
            n += 1
            if not face.hide:
                face.select_set(False)
                face.hide_set(True)
                face[mark] = 1
                changed = True
        elif face[mark]:
            face[mark] = 0
            if face.hide:
                face.hide_set(False)
                changed = True
    if changed:
        bm.select_flush_mode()
        bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
    return n


def original_face_index(obj, evaluated_index: int, depsgraph=None) -> int:
    """Map a face index of the displayed (evaluated) mesh back to the mesh data.

    Needed for ray casts while faces are hidden: the modifier renumbers faces.
    """
    if obj.modifiers.get(MODIFIER) is None or evaluated_index < 0:
        return evaluated_index
    depsgraph = depsgraph or bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(depsgraph).data
    a = ev.attributes.get(sm.ATTR_SID)
    b = obj.data.attributes.get(sm.ATTR_SID)
    if a is None or b is None or evaluated_index >= len(a.data):
        return evaluated_index
    sid = a.data[evaluated_index].value
    for i, d in enumerate(b.data):
        if d.value == sid:
            return i
    return evaluated_index
