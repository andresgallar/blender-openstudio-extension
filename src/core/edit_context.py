"""Show the rest of the model as wireframe, or hide it, while a space is in Edit Mode.

Like the SketchUp "hide/fade rest of model" option when editing a group. Changed
objects are tagged with a custom property, so they are restored even after the
file was saved and reopened in Edit Mode.
"""

import bpy
from bpy.app.handlers import persistent

from . import materials

TAG = "os_edit_context"  # "HIDE", or the display type to restore
_ROLES = {"SPACE", "SUB_SURFACE", "SHADING_SURFACE", "SHADING_GROUP", "INTERIOR_PARTITION", "INTERIOR_PARTITION_GROUP"}
_STATE = {"key": None}


def restore(scene) -> int:
    n = 0
    for obj in scene.objects:
        val = obj.get(TAG)
        if val is None:
            continue
        del obj[TAG]
        if val == "HIDE":
            try:
                obj.hide_set(False)
            except RuntimeError:
                pass
        else:
            obj.display_type = val
        n += 1
    return n


def apply(context) -> int:
    """Ghost/hide every OpenStudio object not belonging to a space in Edit Mode."""
    scene = context.scene
    choice = scene.openstudio.edit_context
    editing = [o for o in (context.objects_in_mode or ()) if o.openstudio.role == "SPACE"]
    if choice == "SHOW" or not editing:
        return 0
    keep = {o.name for o in editing}
    n = 0
    for obj in scene.objects:
        if obj.openstudio.role not in _ROLES or obj.mode == "EDIT" or TAG in obj:
            continue
        space = materials.space_of(obj, scene)
        if space is not None and space.name in keep:
            continue
        if not obj.visible_get():
            continue
        if choice == "HIDE":
            obj[TAG] = "HIDE"
            obj.hide_set(True)
        else:
            obj[TAG] = obj.display_type
            obj.display_type = "WIRE"
        n += 1
    return n


def sync(context=None) -> None:
    """Apply or restore when the mode, the edited objects or the option changed."""
    context = context or bpy.context
    scene = getattr(context, "scene", None)
    if scene is None:
        return
    mode = context.mode
    editing = ()
    if mode == "EDIT_MESH":
        editing = tuple(sorted(o.name for o in (context.objects_in_mode or ())))
    key = (scene.name, mode, editing, scene.openstudio.edit_context)
    if key == _STATE["key"]:
        return
    _STATE["key"] = key
    with materials.suspended():
        restore(scene)
        if mode == "EDIT_MESH":
            apply(context)
    if mode == "EDIT_MESH":
        from . import surface_filter

        surface_filter.refresh(scene, [scene.objects.get(n) for n in editing])


@persistent
def _on_depsgraph_update(scene, depsgraph):
    try:
        sync()
    except Exception as exc:  # never break Blender's update loop
        print(f"[OpenStudio] edit context: {exc}")


@persistent
def _on_load(_dummy):
    _STATE["key"] = None
    for scene in bpy.data.scenes:
        restore(scene)


def register():
    for handlers, fn in (
        (bpy.app.handlers.depsgraph_update_post, _on_depsgraph_update),
        (bpy.app.handlers.load_post, _on_load),
    ):
        if fn not in handlers:
            handlers.append(fn)


def unregister():
    for handlers, fn in (
        (bpy.app.handlers.depsgraph_update_post, _on_depsgraph_update),
        (bpy.app.handlers.load_post, _on_load),
    ):
        if fn in handlers:
            handlers.remove(fn)
    try:
        for scene in bpy.data.scenes:
            restore(scene)
    except (AttributeError, RuntimeError):
        pass
