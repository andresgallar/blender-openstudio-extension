"""Viewport overlay: a true-north arrow rotated by the building North Axis."""

import math

import bpy

_handle = None


def north_vector(north_axis_deg: float):
    """True north in building (Blender) coordinates.

    The building's +Y points ``north_axis_deg`` clockwise from true north, so true
    north is +Y rotated counter-clockwise by that angle.
    """
    a = math.radians(north_axis_deg)
    return (-math.sin(a), math.cos(a))


def arrow_segments(north_axis_deg: float, size: float):
    """Line segments (pairs of 3D points) of an arrow with an 'N' glyph at its tip."""
    nx, ny = north_vector(north_axis_deg)
    ex, ey = ny, -nx  # east, perpendicular to north

    def p(f_north, f_east, z=0.02):
        return (nx * f_north * size + ex * f_east * size, ny * f_north * size + ey * f_east * size, z)

    segs = [
        (p(0.0, 0.0), p(1.0, 0.0)),  # shaft
        (p(1.0, 0.0), p(0.85, 0.07)),  # head
        (p(1.0, 0.0), p(0.85, -0.07)),
        # "N", standing on the tip: two verticals and a diagonal
        (p(1.08, -0.06), p(1.28, -0.06)),
        (p(1.28, -0.06), p(1.08, 0.06)),
        (p(1.08, 0.06), p(1.28, 0.06)),
    ]
    return segs


def _draw():
    scene = bpy.context.scene
    if scene is None or not scene.openstudio.show_north_arrow:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader

    sp = scene.openstudio
    coords = [pt for seg in arrow_segments(sp.north_axis, sp.north_arrow_size) for pt in seg]
    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    batch = batch_for_shader(shader, "LINES", {"pos": coords})
    gpu.state.line_width_set(3.0)
    gpu.state.depth_test_set("NONE")
    shader.bind()
    shader.uniform_float("color", (0.95, 0.25, 0.2, 1.0))
    batch.draw(shader)
    gpu.state.line_width_set(1.0)


def sync(scene=None) -> None:
    """Install the draw handler (it checks the per-scene toggle) and redraw viewports."""
    global _handle
    if _handle is None:
        _handle = bpy.types.SpaceView3D.draw_handler_add(_draw, (), "WINDOW", "POST_VIEW")
    wm = bpy.context.window_manager
    for window in wm.windows if wm else ():
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def unregister():
    global _handle
    if _handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_handle, "WINDOW")
        _handle = None
