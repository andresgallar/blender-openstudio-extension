"""Draw windows, doors and skylights over their walls without z-fighting.

Since v1.0 most sub-surfaces are drawn by Blender in an opening of their wall (see
wall_openings). This overlay only draws the others: those on a space being edited, or on
a wall that could not be cut.

A sub-surface lies exactly on its wall (export needs that), so the viewport cannot tell
which of the two is in front and both flicker. Blender has no per-object draw order or
depth bias, so this module redraws every visible sub-surface after the scene, with a
shader that pulls its depth slightly toward the viewer (like glPolygonOffset). The bias
is a constant in normalized device coordinates: a fixed number of depth-buffer steps.
That is the right scale at every distance, unlike a fixed offset in metres, because
depth precision falls with the square of the distance.

Geometry is untouched: export, validation and selection use the real objects.
"""

from typing import List, Tuple

import bpy
from bpy.app.handlers import persistent

from . import materials
from . import wall_openings

# NDC depth bias: about 16 steps of a 24-bit depth buffer.
DEPTH_BIAS = 2e-6
DEFAULT_COLOR = (0.35, 0.6, 0.85, 1.0)

_draw_handle = None
_shader = None
_cache = {"dirty": True, "space": None, "batch": None}


# Fixed light for the simple shading that tells facades apart (like the walls).
_LIGHT = (0.35, -0.6, 0.72)


def shade(color, normal) -> tuple:
    """Darken a colour by how much its face turns away from a fixed light."""
    lx, ly, lz = _LIGHT
    ln = (lx * lx + ly * ly + lz * lz) ** 0.5
    nl = abs(normal[0] * lx + normal[1] * ly + normal[2] * lz) / ln
    f = 0.35 + 0.65 * nl
    return (color[0] * f, color[1] * f, color[2] * f, color[3])


def window_triangles(scene, view3d=None) -> Tuple[List[tuple], List[tuple]]:
    """World-space triangles and per-corner (shaded) colours of the visible sub-surfaces.

    Objects in Edit Mode are skipped: Blender draws their edit cage itself.
    """
    pos: List[tuple] = []
    col: List[tuple] = []
    view_layer = bpy.context.view_layer
    for obj in scene.objects:
        if obj.type != "MESH" or obj.openstudio.role != "SUB_SURFACE" or obj.mode == "EDIT":
            continue
        if obj.name in wall_openings.CUT:  # drawn by Blender in an opening of its wall
            continue
        if obj.display_type in {"WIRE", "BOUNDS"}:  # ghosted while another space is edited
            continue
        try:
            visible = obj.visible_get(view_layer=view_layer, viewport=view3d) if view3d else obj.visible_get()
        except (RuntimeError, TypeError):
            visible = obj.visible_get()
        if not visible:
            continue
        mesh = obj.data
        if not mesh.polygons:
            continue
        mesh.calc_loop_triangles()
        mw = obj.matrix_world
        rot = mw.to_3x3()
        attr = mesh.color_attributes.get(materials.COLOR_ATTR)
        use_attr = attr is not None and attr.domain == "CORNER" and len(attr.data) == len(mesh.loops)
        for tri in mesh.loop_triangles:
            n = (rot @ tri.normal).normalized()
            for vi, li in zip(tri.vertices, tri.loops):
                pos.append(tuple(mw @ mesh.vertices[vi].co))
                col.append(shade(tuple(attr.data[li].color) if use_attr else DEFAULT_COLOR, n))
    return pos, col


def _get_shader():
    global _shader
    if _shader is None:
        import gpu

        iface = gpu.types.GPUStageInterfaceInfo("os_window_iface")
        iface.smooth("VEC4", "fcolor")
        info = gpu.types.GPUShaderCreateInfo()
        info.push_constant("MAT4", "viewProjection")
        info.push_constant("FLOAT", "depthBias")
        info.vertex_in(0, "VEC3", "pos")
        info.vertex_in(1, "VEC4", "color")
        info.vertex_out(iface)
        info.fragment_out(0, "VEC4", "fragColor")
        info.vertex_source(
            "void main() {"
            "  fcolor = color;"
            "  gl_Position = viewProjection * vec4(pos, 1.0);"
            "  gl_Position.z -= depthBias * gl_Position.w;"
            "}"
        )
        info.fragment_source("void main() { fragColor = fcolor; }")
        _shader = gpu.shader.create_from_info(info)
    return _shader


def _draw():
    context = bpy.context
    scene = context.scene
    space = context.space_data
    if scene is None or space is None or not scene.openstudio.draw_windows_on_top:
        return
    if space.shading.type in {"WIREFRAME", "RENDERED"}:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader

    shader = _get_shader()
    key = space.as_pointer()
    if _cache["dirty"] or _cache["space"] != key or _cache["batch"] is None:
        pos, col = window_triangles(scene, space)
        _cache["batch"] = batch_for_shader(shader, "TRIS", {"pos": pos, "color": col}) if pos else False
        _cache["space"] = key
        _cache["dirty"] = False
    batch = _cache["batch"]
    if not batch:
        return
    gpu.state.depth_test_set("LESS_EQUAL")
    gpu.state.depth_mask_set(False)
    gpu.state.face_culling_set("NONE")
    shader.bind()
    shader.uniform_float("viewProjection", context.region_data.perspective_matrix)
    shader.uniform_float("depthBias", DEPTH_BIAS)
    batch.draw(shader)
    gpu.state.depth_test_set("NONE")


def mark_dirty() -> None:
    _cache["dirty"] = True


@persistent
def _on_depsgraph_update(scene, depsgraph=None):
    mark_dirty()


@persistent
def _on_load(*_args):
    mark_dirty()


def register():
    global _draw_handle
    if _draw_handle is None:
        _draw_handle = bpy.types.SpaceView3D.draw_handler_add(_draw, (), "WINDOW", "POST_VIEW")
    for handlers, fn in (
        (bpy.app.handlers.depsgraph_update_post, _on_depsgraph_update),
        (bpy.app.handlers.load_post, _on_load),
    ):
        if fn not in handlers:
            handlers.append(fn)


def unregister():
    global _draw_handle, _shader
    if _draw_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw_handle, "WINDOW")
        _draw_handle = None
    for handlers, fn in (
        (bpy.app.handlers.depsgraph_update_post, _on_depsgraph_update),
        (bpy.app.handlers.load_post, _on_load),
    ):
        if fn in handlers:
            handlers.remove(fn)
    _shader = None
    _cache.update(dirty=True, space=None, batch=None)
