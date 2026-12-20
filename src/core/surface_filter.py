"""Hide surfaces by kind (roofs, ceilings, floors, exterior / interior walls) in the viewport.

A space is one mesh, so its faces cannot be hidden with object visibility. Each
face gets a boolean attribute, and a Geometry Nodes modifier (viewport only, off
in Edit Mode) deletes the flagged faces from the displayed mesh. The mesh data
itself, and so the export, is untouched.

In Edit Mode the faces are hidden the Blender way instead (as with H), and marked so
that only the faces hidden here are shown again; faces you hid yourself stay hidden.

The same attribute removes the flicker of matched surfaces: two neighbouring spaces
each have a face in the same place, and the viewport cannot decide which to draw on
top. Only one of each matched pair is drawn (the one of the space whose name sorts
first), as long as the other is actually on screen. Geometry and export are untouched.
"""

from typing import Iterable, List, Optional

import bmesh
import bpy
from bpy.app.handlers import persistent

from . import space_mesh as sm

ATTR = "os_hidden"
EDIT_MARK = "os_filter_hidden"  # int face layer: 1 = hidden by the filter in Edit Mode
MODIFIER = "OS Hide Surfaces"
NODE_GROUP = "OS Hide Surfaces"
NODE_VERSION = 2  # 1: hiding only (v0.6-1.0); 2: also window openings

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
    """Viewport display of a space: hidden faces removed, walls with window openings.

    Inputs: Space (this space's number in the openings helper mesh) and Colour (the
    space has Render By colours to copy onto the openings).
    """
    from . import wall_openings as wo

    ng = bpy.data.node_groups.get(NODE_GROUP)
    if ng is not None and ng.bl_idname == "GeometryNodeTree" and ng.get("os_version") == NODE_VERSION:
        helper = wo.helper_object(create=False)
        info = ng.nodes.get("Openings")
        if info is not None and helper is not None and info.inputs["Object"].default_value is not helper:
            info.inputs["Object"].default_value = helper
        return ng
    if ng is None:
        ng = bpy.data.node_groups.new(NODE_GROUP, "GeometryNodeTree")
    ng.nodes.clear()
    ng.interface.clear()
    ng["os_version"] = NODE_VERSION
    ng.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    ng.interface.new_socket("Space", in_out="INPUT", socket_type="NodeSocketInt")
    ng.interface.new_socket("Colour", in_out="INPUT", socket_type="NodeSocketBool")
    ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    N, L = ng.nodes.new, ng.links.new

    def attr(name, kind, x, y):
        n = N("GeometryNodeInputNamedAttribute")
        n.data_type = kind
        n.inputs["Name"].default_value = name
        n.location = (x, y)
        return n

    def sample(kind, geo, value, index, x, y):
        n = N("GeometryNodeSampleIndex")
        n.data_type = kind
        n.domain = "FACE"
        n.location = (x, y)
        L(geo, n.inputs["Geometry"])
        L(value, n.inputs["Value"])
        L(index, n.inputs["Index"])
        return n.outputs["Value"]

    def delete(geo, sel, x, y):
        n = N("GeometryNodeDeleteGeometry")
        n.domain = "FACE"
        n.location = (x, y)
        L(geo, n.inputs["Geometry"])
        L(sel, n.inputs["Selection"])
        return n.outputs["Geometry"]

    def store(geo, kind, domain, name, value, x, y):
        n = N("GeometryNodeStoreNamedAttribute")
        n.data_type = kind
        n.domain = domain
        n.inputs["Name"].default_value = name
        n.location = (x, y)
        L(geo, n.inputs["Geometry"])
        L(value, n.inputs["Value"])
        return n.outputs["Geometry"]

    gin = N("NodeGroupInput")
    gin.location = (-900, 0)
    gout = N("NodeGroupOutput")
    gout.location = (900, 0)
    own = gin.outputs["Geometry"]

    # the space's own faces, without the hidden ones and the walls drawn with openings
    hidden = attr(ATTR, "BOOLEAN", -900, -200).outputs["Attribute"]
    cut = attr(wo.ATTR_CUT, "BOOLEAN", -900, -320).outputs["Attribute"]
    either = N("FunctionNodeBooleanMath")
    either.operation = "OR"
    either.location = (-650, -200)
    L(hidden, either.inputs[0])
    L(cut, either.inputs[1])
    kept = delete(own, either.outputs[0], -400, 0)

    # its walls with openings, from the helper mesh
    info = N("GeometryNodeObjectInfo")
    info.name = "Openings"
    info.transform_space = "RELATIVE"
    info.location = (-900, -500)
    helper = wo.helper_object(create=False)
    if helper is not None:
        info.inputs["Object"].default_value = helper
    other = N("FunctionNodeCompare")
    other.data_type = "INT"
    other.operation = "NOT_EQUAL"
    other.location = (-650, -650)
    L(attr(wo.ATTR_SPACE, "INT", -900, -700).outputs["Attribute"], other.inputs["A"] if "A" in other.inputs else other.inputs[2])
    L(gin.outputs["Space"], other.inputs["B"] if "B" in other.inputs else other.inputs[3])
    mine = delete(info.outputs["Geometry"], other.outputs["Result"], -400, -500)
    host = attr(wo.ATTR_HOST, "INT", -650, -850).outputs["Attribute"]
    mine = delete(mine, sample("BOOLEAN", own, hidden, host, -400, -800), -150, -500)
    sid = attr(sm.ATTR_SID, "INT", -650, -1000).outputs["Attribute"]
    mine = store(mine, "INT", "FACE", sm.ATTR_SID, sample("INT", own, sid, host, -150, -900), 100, -500)
    color = attr("os_color", "FLOAT_COLOR", -650, -1150).outputs["Attribute"]
    painted = store(mine, "FLOAT_COLOR", "CORNER", "os_color", sample("FLOAT_COLOR", own, color, host, 100, -1000), 350, -650)
    switch = N("GeometryNodeSwitch")
    switch.input_type = "GEOMETRY"
    switch.location = (550, -500)
    L(gin.outputs["Colour"], switch.inputs["Switch"])
    L(mine, switch.inputs["False"])
    L(painted, switch.inputs["True"])

    join = N("GeometryNodeJoinGeometry")
    join.location = (700, 0)
    L(kept, join.inputs[0])
    L(switch.outputs[0], join.inputs[0])
    L(join.outputs[0], gout.inputs["Geometry"])
    return ng


def refresh_node_group() -> None:
    """Make the display node group read the current openings helper object."""
    if bpy.data.node_groups.get(NODE_GROUP) is not None:
        _node_group()


def _socket_id(ng, name: str):
    for item in ng.interface.items_tree:
        if getattr(item, "in_out", None) == "INPUT" and item.name == name:
            return item.identifier
    return None


def _any_true(mesh, name: str) -> bool:
    attr = mesh.attributes.get(name)
    if attr is None or attr.domain != "FACE" or attr.data_type != "BOOLEAN" or not len(attr.data):
        return False
    vals = [False] * len(attr.data)
    attr.data.foreach_get("value", vals)
    return any(vals)


def sync_modifier(obj, space_id: Optional[int] = None, colored: Optional[bool] = None) -> None:
    """Add the display modifier when the space has hidden faces or openings; else remove it."""
    from . import wall_openings as wo

    on = _any_true(obj.data, ATTR) or _any_true(obj.data, wo.ATTR_CUT)
    mod = obj.modifiers.get(MODIFIER)
    if not on:
        if mod is not None:
            obj.modifiers.remove(mod)
        return
    ng = _node_group()
    if mod is None:
        mod = obj.modifiers.new(MODIFIER, "NODES")
        mod.show_in_editmode = False
        mod.show_render = False
    if mod.node_group is not ng:
        mod.node_group = ng
    for name, value in (("Space", space_id), ("Colour", colored)):
        key = _socket_id(ng, name)
        if key is not None and value is not None and _get_input(mod, key) != value:
            _set_input(mod, key, value)
            obj.update_tag()


def _get_input(mod, key):
    props = getattr(mod, "properties", None)
    if props is not None and hasattr(props, "inputs"):  # Blender 5
        sock = getattr(props.inputs, key, None)
        return None if sock is None else sock.value
    return mod.get(key)  # Blender 4: ID properties of the modifier


def _set_input(mod, key, value) -> None:
    props = getattr(mod, "properties", None)
    if props is not None and hasattr(props, "inputs"):
        sock = getattr(props.inputs, key, None)
        if sock is not None:
            sock.value = value
        return
    mod[key] = value


def _set_modifier(obj, on: bool) -> None:
    sync_modifier(obj)


def _drawn(obj) -> bool:
    """Is the space on screen with filled faces (not hidden, not wireframe, not editing)?"""
    try:
        visible = obj.visible_get()
    except RuntimeError:  # not in the view layer
        return False
    return visible and obj.display_type in {"SOLID", "TEXTURED"} and obj.mode != "EDIT"


class _Kinds:
    """Surface kind of every face, per space, computed once per refresh."""

    def __init__(self, scene):
        self.scene = scene
        self.cache = {}
        self.handles = None

    def of(self, obj):
        if obj.name not in self.cache:
            sids = [r.sid for r in sm.ensure_face_records(obj)]
            kinds = [kind(st, bc) for st, bc in sm.face_infos(obj, self.scene)]
            self.cache[obj.name] = dict(zip(sids, kinds)), kinds
        return self.cache[obj.name]

    def partner(self, adjacent: str):
        if "#" in adjacent:
            name, _, sid = adjacent.rpartition("#")
            obj = self.scene.objects.get(name)
            return (obj, int(sid)) if obj is not None and sid.isdigit() else None
        if self.handles is None:
            self.handles = {}
            for o in self.scene.objects:
                if sm.is_space_mesh(o):
                    for r in o.openstudio.surfaces:
                        if r.handle:
                            self.handles[r.handle] = (o, r.sid)
        return self.handles.get(adjacent)


def _shared_hidden(obj, recs, kinds, hide: set, cache: _Kinds) -> List[bool]:
    """Faces not drawn because their matched partner is drawn in the same place."""
    out = [False] * len(recs)
    for i, (rec, k) in enumerate(zip(recs, kinds)):
        if not rec.adjacent or k in ("EXT_WALL", "ROOF"):
            continue
        hit = cache.partner(rec.adjacent)
        if hit is None or hit[0] is obj or not sm.is_space_mesh(hit[0]):
            continue
        other, sid = hit
        if other.name > obj.name or not _drawn(other):
            continue  # this face is the one drawn
        other_kind = cache.of(other)[0].get(sid)
        if other_kind is None or other_kind in hide:
            continue
        out[i] = True
    return out


def refresh(scene, objs: Optional[Iterable] = None) -> int:
    """Flag the hidden faces of the given spaces (default: all). Returns faces hidden."""
    hide = hidden_kinds(scene)
    once = scene.openstudio.draw_shared_once
    targets: List = [o for o in (objs if objs is not None else scene.objects) if o is not None and sm.is_space_mesh(o)]
    total = 0
    cache = _Kinds(scene)
    for obj in targets:
        if obj.mode == "EDIT":
            total += _refresh_edit(obj, scene, hide)
            continue
        mesh = obj.data
        flags = [False] * len(mesh.polygons)
        if hide or once:
            kinds = cache.of(obj)[1]
            flags = [k in hide for k in kinds]
            if once:
                recs = sm.ensure_face_records(obj)
                shared = _shared_hidden(obj, recs, kinds, hide, cache)
                flags = [a or b for a, b in zip(flags, shared)]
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


# ---------------------------------------------------------------------------
# Keep "drawn once" right when spaces are hidden, shown or turned to wireframe
# ---------------------------------------------------------------------------

_STATE = {"key": None, "busy": False}


def _display_key(scene):
    return tuple(
        (o.name, _drawn(o)) for o in scene.objects if sm.is_space_mesh(o)
    )


@persistent
def _on_depsgraph_update(scene, depsgraph):
    if _STATE["busy"] or not scene.openstudio.draw_shared_once:
        return
    try:
        key = _display_key(scene)
    except Exception:
        return
    if key == _STATE["key"]:
        return
    first = _STATE["key"] is None
    _STATE["key"] = key
    if first:
        return
    _STATE["busy"] = True
    try:
        refresh(scene)
    except Exception as exc:  # never break Blender's update loop
        print(f"[OpenStudio] surface filter: {exc}")
    finally:
        _STATE["busy"] = False


def register():
    if _on_depsgraph_update not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph_update)


def unregister():
    if _on_depsgraph_update in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph_update)
