"""Blender operators for OpenStudio workflows."""

import os
import tempfile

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from bpy_extras.io_utils import ExportHelper, ImportHelper

from .core import geometry as geom
from .core import inspect, materials, operations, osm_io, sdk, surface_filter
from .core import space_mesh as sm
from .properties import SUB_SURFACE_TYPE_ITEMS


class OS_OT_ImportOSM(bpy.types.Operator, ImportHelper):
    """Import an OpenStudio Model (.osm) file"""

    bl_idname = "openstudio.import_osm"
    bl_label = "Import OpenStudio (.osm)"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ".osm"
    filter_glob: StringProperty(default="*.osm", options={"HIDDEN"})
    replace_existing: BoolProperty(
        name="Replace Existing Model",
        description="Delete the OpenStudio objects already in the scene before importing",
        default=True,
    )

    def execute(self, context):
        if not sdk.is_available():
            self.report({"ERROR"}, "The OpenStudio SDK could not be loaded. See Extension Preferences.")
            return {"CANCELLED"}
        try:
            counts = osm_io.import_osm(context, self.filepath, replace_existing=self.replace_existing)
            self.report(
                {"INFO"},
                f"Imported {counts['spaces']} spaces, {counts['surfaces']} surfaces, "
                f"{counts['sub_surfaces']} sub-surfaces.",
            )
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, f"Import failed: {exc}")
            return {"CANCELLED"}


class OS_OT_ExportOSM(bpy.types.Operator, ExportHelper):
    """Export the active OpenStudio hierarchy to an .osm file"""

    bl_idname = "openstudio.export_osm"
    bl_label = "Export OpenStudio (.osm)"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ".osm"
    filter_glob: StringProperty(default="*.osm", options={"HIDDEN"})
    keep_model_data: BoolProperty(
        name="Keep Model Data",
        description=(
            "Update the linked .osm in place so constructions, loads, schedules and HVAC "
            "are preserved. Turn off to write geometry into a brand-new model"
        ),
        default=True,
    )

    def invoke(self, context, event):
        linked = context.scene.openstudio.osm_filepath
        if linked and not self.filepath:
            self.filepath = bpy.path.abspath(linked)
        return super().invoke(context, event)

    def execute(self, context):
        if not sdk.is_available():
            self.report({"ERROR"}, "The OpenStudio SDK could not be loaded. See Extension Preferences.")
            return {"CANCELLED"}
        try:
            base = None if self.keep_model_data else ""
            counts = osm_io.export_osm(context, self.filepath, base_path=base)
            for msg in counts["warnings"]:
                print(f"[OpenStudio export] {msg}")
            for msg in counts["warnings"][:5]:
                self.report({"WARNING"}, msg)
            self.report(
                {"INFO"},
                f"Exported {counts['spaces']} spaces, {counts['surfaces']} surfaces, "
                f"{counts['sub_surfaces']} sub-surfaces"
                + (f", removed {counts['removed']} deleted object(s)" if counts["removed"] else "")
                + (f"; {len(counts['warnings'])} warning(s), see System Console" if counts["warnings"] else "."),
            )
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, f"Export failed: {exc}")
            return {"CANCELLED"}


class OS_OT_OpenInOpenStudio(bpy.types.Operator, ExportHelper):
    """Save the model to its linked .osm (asking for a file the first time) and open it in the OpenStudio Application"""

    bl_idname = "openstudio.open_in_openstudio"
    bl_label = "Open in OpenStudio"
    bl_options = {"REGISTER"}

    filename_ext = ".osm"
    filter_glob: StringProperty(default="*.osm", options={"HIDDEN"})

    def invoke(self, context, event):
        linked = context.scene.openstudio.osm_filepath
        if linked:
            self.filepath = bpy.path.abspath(linked)
            return self.execute(context)
        return super().invoke(context, event)

    def execute(self, context):
        from .core import osapp

        if not sdk.is_available():
            self.report({"ERROR"}, "The OpenStudio SDK could not be loaded. See Extension Preferences.")
            return {"CANCELLED"}
        prefs = sdk._get_addon_prefs()
        app = osapp.find_app(prefs.openstudio_app_path if prefs else "")
        if not app:
            self.report(
                {"ERROR"},
                "OpenStudio Application not found. Install it from openstudiocoalition.org, "
                "or set its path in Extension Preferences.",
            )
            return {"CANCELLED"}
        path = bpy.path.abspath(self.filepath)
        try:
            counts = osm_io.export_osm(context, path)
        except Exception as exc:
            self.report({"ERROR"}, f"Export failed: {exc}")
            return {"CANCELLED"}
        for msg in counts["warnings"]:
            print(f"[OpenStudio export] {msg}")
        try:
            osapp.launch(app, path)
        except OSError as exc:
            self.report({"ERROR"}, f"Could not start {app}: {exc}")
            return {"CANCELLED"}
        msg = f"Saved {os.path.basename(path)} and opened it in the OpenStudio Application."
        context.scene.openstudio.last_status = msg
        self.report({"INFO"}, msg + " Save there before exporting from Blender again.")
        return {"FINISHED"}


def _active_mesh(context) -> bool:
    obj = context.active_object
    return obj is not None and obj.type == "MESH"


class OS_OT_RecheckSDK(bpy.types.Operator):
    """Try to import the OpenStudio SDK again (after installing it or changing paths)"""

    bl_idname = "openstudio.recheck_sdk"
    bl_label = "Re-check OpenStudio SDK"

    def execute(self, context):
        if sdk.is_available(recheck=True):
            self.report({"INFO"}, f"OpenStudio SDK v{sdk.get_version()} found.")
        else:
            self.report({"WARNING"}, f"OpenStudio SDK not found: {sdk.get_last_error()}")
        return {"FINISHED"}


class OS_OT_CreateSpaceFromMesh(bpy.types.Operator):
    """Convert the active mesh object into an OpenStudio Space and Surfaces"""

    bl_idname = "openstudio.create_space_from_mesh"
    bl_label = "New Space from Mesh"
    bl_options = {"REGISTER", "UNDO"}

    space_name: StringProperty(name="Space Name", default="")
    merge_coplanar: BoolProperty(
        name="Merge Coplanar Faces",
        description="Merge triangulated or split coplanar faces into single surfaces",
        default=True,
    )

    @classmethod
    def poll(cls, context):
        ok = bool(_active_mesh(context) and context.active_object.openstudio.role == "NONE")
        if not ok:
            cls.poll_message_set("Select a closed mesh that is not part of the model yet")
        return ok

    def execute(self, context):
        obj = context.active_object
        if obj is None or obj.type != "MESH":
            self.report({"ERROR"}, "Select a mesh object first.")
            return {"CANCELLED"}
        try:
            res = operations.create_space_from_mesh(context, obj, self.space_name, self.merge_coplanar)
            for msg in res["warnings"][:5]:
                self.report({"WARNING"}, msg)
            self.report({"INFO"}, f"Created OpenStudio Space with {res['surfaces']} surfaces.")
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


def _tag_targets(context):
    """Selected meshes to tag, plus the active one.

    Other selected spaces are skipped so a space selected by accident is not turned into
    a window. The active object is always used: it may be a face just split off a space
    (Edit Mode > P), which still looks like a space until it is tagged.
    """
    active = context.active_object
    objs = [
        o for o in context.selected_objects
        if o.type == "MESH" and (o is active or not sm.is_space_mesh(o))
    ]
    if not objs and _active_mesh(context):
        objs = [context.active_object]
    return objs


class OS_OT_TagSubSurface(bpy.types.Operator):
    """Tag the selected flat meshes as OpenStudio Sub-Surfaces (window/door/skylight)"""

    bl_idname = "openstudio.tag_subsurface"
    bl_label = "Tag as Sub-Surface"
    bl_options = {"REGISTER", "UNDO"}

    sub_surface_type: EnumProperty(name="Type", items=SUB_SURFACE_TYPE_ITEMS, default="FixedWindow")

    @classmethod
    def poll(cls, context):
        ok = bool(_active_mesh(context) and context.mode == "OBJECT")
        if not ok:
            cls.poll_message_set("In Object Mode, select a flat mesh lying on a wall or roof")
        return ok

    def execute(self, context):
        objs = _tag_targets(context)
        for obj in objs:
            operations.convert_selected_to_subsurface(context, self.sub_surface_type, obj=obj, repaint=False)
        materials.apply_render_mode(context, context.scene.openstudio.render_mode)
        loose = [o.name for o in objs if o.parent is None or not sm.is_space_mesh(o.parent)]
        if len(objs) == 1:
            obj = objs[0]
            where = f" on space '{obj.openstudio.space_name}'" if not loose else " (no space face found under it yet)"
            self.report({"INFO"}, f"Tagged '{obj.name}' as {self.sub_surface_type}{where}.")
        else:
            msg = f"Tagged {len(objs)} objects as {self.sub_surface_type}."
            if loose:
                msg += f" Not on any space face yet: {', '.join(loose[:5])}."
            self.report({"WARNING"} if loose else {"INFO"}, msg)
        return {"FINISHED"}


def _view3d_window(context, event):
    """The 3D viewport region under the mouse (in the operator's area) and its region data."""
    area = context.area
    if area is None or area.type != "VIEW_3D":
        return None, None
    for region in area.regions:
        if region.type == "WINDOW" and (
            region.x <= event.mouse_x < region.x + region.width
            and region.y <= event.mouse_y < region.y + region.height
        ):
            return region, area.spaces.active.region_3d
    return None, None


def _mouse_ray(region, rv3d, event):
    from bpy_extras import view3d_utils

    co = (event.mouse_x - region.x, event.mouse_y - region.y)
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, co)
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, co)
    return origin, direction


def _hit_space_face(context, origin, direction):
    """(space, face index) nearest along the ray, ignoring windows and shading."""
    best = (None, -1, float("inf"))
    for obj in context.visible_objects:
        if not sm.is_space_mesh(obj) or obj.mode == "EDIT":
            continue
        inv = obj.matrix_world.inverted()
        o_local = inv @ origin
        d_local = (inv.to_3x3() @ direction).normalized()
        ok, loc, _n, idx = obj.ray_cast(o_local, d_local)
        if ok:
            idx = surface_filter.original_face_index(obj, idx)
            dist = (obj.matrix_world @ loc - origin).length
            if dist < best[2]:
                best = (obj, idx, dist)
    return best[0], best[1]


def _plane_point(origin, direction, frame):
    from mathutils.geometry import intersect_line_plane

    p = intersect_line_plane(origin, origin + direction, frame.to_3d(0.0, 0.0), frame.normal)
    return None if p is None else frame.to_2d(p)


class OS_OT_DrawWindow(bpy.types.Operator):
    """Draw a window, door or skylight on a wall or roof: drag a rectangle, or click for a standard size"""

    bl_idname = "openstudio.draw_window"
    bl_label = "Draw Window"
    bl_options = {"REGISTER", "UNDO"}

    space: StringProperty(name="Space", options={"HIDDEN", "SKIP_SAVE"})
    face_index: IntProperty(name="Face", default=-1, options={"HIDDEN", "SKIP_SAVE"})
    sub_surface_type: EnumProperty(name="Type", items=SUB_SURFACE_TYPE_ITEMS, default="FixedWindow")
    width: FloatProperty(name="Width", default=1.2, min=0.05, unit="LENGTH", subtype="DISTANCE")
    height: FloatProperty(name="Height", default=1.5, min=0.05, unit="LENGTH", subtype="DISTANCE")
    sill: FloatProperty(name="Sill Height", default=0.9, min=0.0, unit="LENGTH", subtype="DISTANCE",
                        description="From the bottom of the wall to the bottom of the window")
    offset: FloatProperty(name="From Left Edge", default=0.0, min=0.0, unit="LENGTH", subtype="DISTANCE",
                          description="From the left edge of the wall (seen from outside) to the window")

    @classmethod
    def poll(cls, context):
        ok = bool(any(sm.is_space_mesh(o) for o in context.scene.objects))
        if not ok:
            cls.poll_message_set("Create a space first (step 2)")
        return ok

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        for name in ("sub_surface_type", "width", "height", "sill", "offset"):
            layout.prop(self, name)

    # -- placing -----------------------------------------------------------------------

    def execute(self, context):
        from .core import window_tool as wt

        space = context.scene.objects.get(self.space)
        if space is None or not sm.is_space_mesh(space):
            self.report({"ERROR"}, "Draw Window: click on a wall of a space in the viewport.")
            return {"CANCELLED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        try:
            obj = wt.add_window(
                context, space, self.face_index, self.offset, self.sill, self.width, self.height,
                self.sub_surface_type,
            )
        except ValueError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        self.report({"INFO"}, f"Added {self.sub_surface_type} '{obj.name}' on space '{space.openstudio.os_name}'. "
                              "Adjust its size in the Draw Window panel (bottom left).")
        return {"FINISHED"}

    # -- interactive -------------------------------------------------------------------

    def invoke(self, context, event):
        if context.area is None or context.area.type != "VIEW_3D":
            self.report({"ERROR"}, "Draw Window runs from the 3D Viewport.")
            return {"CANCELLED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        self._hover = None  # (space, face index, frame)
        self._start = None  # 2D drag start on the face
        self._now = None
        self._handle = bpy.types.SpaceView3D.draw_handler_add(self._draw_preview, (), "WINDOW", "POST_VIEW")
        context.window.cursor_modal_set("CROSSHAIR")
        self._status(context)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _status(self, context):
        if self._start is None:
            text = "Draw Window: drag on a wall to draw a window · click for a standard size · Esc to cancel"
        else:
            text = "Draw Window: release to place the window · Esc to cancel"
        context.area.header_text_set(text)

    def _finish(self, context):
        if getattr(self, "_handle", None) is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self._handle, "WINDOW")
            self._handle = None
        context.window.cursor_modal_restore()
        if context.area:
            context.area.header_text_set(None)
            context.area.tag_redraw()

    def _update_hover(self, context, event):
        from .core import window_tool as wt

        region, rv3d = _view3d_window(context, event)
        if region is None:
            return False
        origin, direction = _mouse_ray(region, rv3d, event)
        if self._start is None:
            space, idx = _hit_space_face(context, origin, direction)
            frame = wt.space_face_frame(space, idx) if space is not None else None
            self._hover = (space, idx, frame) if frame is not None else None
        if self._hover is not None:
            self._now = _plane_point(origin, direction, self._hover[2])
        return True

    def modal(self, context, event):
        from .core import window_tool as wt

        context.area.tag_redraw()
        if event.type in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS":
            self._finish(context)
            return {"CANCELLED"}
        if event.type in {"MIDDLEMOUSE", "WHEELUPMOUSE", "WHEELDOWNMOUSE", "TRACKPADPAN", "TRACKPADZOOM"} or (
            event.type.startswith("NDOF")
        ):
            return {"PASS_THROUGH"}
        if event.type == "MOUSEMOVE":
            self._update_hover(context, event)
            return {"RUNNING_MODAL"}
        if event.type != "LEFTMOUSE":
            return {"RUNNING_MODAL"}

        if event.value == "PRESS":
            if not self._update_hover(context, event):
                return {"RUNNING_MODAL"}
            if self._hover is None or self._now is None:
                self.report({"WARNING"}, "Click on a wall or roof of a space.")
                return {"RUNNING_MODAL"}
            if self._hover[2].kind == "floor":
                self.report({"WARNING"}, "Windows can't go on floors. Click on a wall or roof.")
                return {"RUNNING_MODAL"}
            self._start = self._now
            self._status(context)
            return {"RUNNING_MODAL"}

        if event.value == "RELEASE" and self._start is not None:
            self._update_hover(context, event)
            space, idx, frame = self._hover
            end = self._now or self._start
            stype = wt.default_type_for(frame, self.sub_surface_type)
            rect = wt.rect_from_drag(self._start, end)
            if rect[2] < wt.MIN_SIZE or rect[3] < wt.MIN_SIZE:
                rect = wt.rect_from_click(frame, self._start, stype)
            rect = wt.fit_inside(frame, *rect)
            self._finish(context)
            self.space, self.face_index, self.sub_surface_type = space.name, idx, stype
            self.offset, self.sill, self.width, self.height = rect
            return self.execute(context)
        return {"RUNNING_MODAL"}

    def _draw_preview(self):
        import gpu
        from gpu_extras.batch import batch_for_shader

        from .core import window_tool as wt

        if self._hover is None:
            return
        _space, _idx, frame = self._hover
        lift = frame.normal * 0.002
        shader = gpu.shader.from_builtin("UNIFORM_COLOR")
        gpu.state.blend_set("ALPHA")
        gpu.state.depth_test_set("NONE")
        gpu.state.line_width_set(2.0)
        outline = [tuple(p + lift) for p in frame.pts]
        edges = [(outline[i], outline[(i + 1) % len(outline)]) for i in range(len(outline))]
        ok = frame.kind != "floor"
        batch = batch_for_shader(shader, "LINES", {"pos": [p for e in edges for p in e]})
        shader.uniform_float("color", (1.0, 0.8, 0.1, 0.9) if ok else (0.9, 0.2, 0.2, 0.9))
        batch.draw(shader)
        if self._start is not None and self._now is not None:
            rect = wt.fit_inside(frame, *wt.rect_from_drag(self._start, self._now))
            c = [tuple(p + lift * 2) for p in wt.rect_corners(frame, *rect)]
            fill = batch_for_shader(shader, "TRIS", {"pos": [c[0], c[1], c[2], c[0], c[2], c[3]]})
            shader.uniform_float("color", (0.35, 0.7, 1.0, 0.45))
            fill.draw(shader)
            line = batch_for_shader(shader, "LINES", {"pos": [c[0], c[1], c[1], c[2], c[2], c[3], c[3], c[0]]})
            shader.uniform_float("color", (0.2, 0.55, 1.0, 1.0))
            line.draw(shader)
        gpu.state.line_width_set(1.0)
        gpu.state.depth_test_set("NONE")
        gpu.state.blend_set("NONE")


class OS_OT_TagShading(bpy.types.Operator):
    """Tag the active mesh as an OpenStudio Shading Surface"""

    bl_idname = "openstudio.tag_shading"
    bl_label = "Tag as Shading Surface"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        ok = bool(_active_mesh(context))
        if not ok:
            cls.poll_message_set("Select a flat mesh")
        return ok

    def execute(self, context):
        objs = _tag_targets(context)
        if not objs:
            self.report({"ERROR"}, "Select a mesh object first.")
            return {"CANCELLED"}
        for obj in objs:
            operations.convert_selected_to_shading(context, obj.openstudio.shading_type, obj=obj, repaint=False)
        materials.apply_render_mode(context, context.scene.openstudio.render_mode)
        names = objs[0].name if len(objs) == 1 else f"{len(objs)} objects"
        self.report({"INFO"}, f"Tagged {names} as shading. Change Shading Type in the Inspector if needed.")
        return {"FINISHED"}


class OS_OT_ApplyRenderMode(bpy.types.Operator):
    """Apply viewport color-coding for the selected OpenStudio render mode"""

    bl_idname = "openstudio.apply_render_mode"
    bl_label = "Apply Render Mode"
    bl_options = {"REGISTER", "UNDO"}

    mode: StringProperty(name="Mode", description="Switch Render By to this mode first", options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, context):
        if self.mode:
            context.scene.openstudio.render_mode = self.mode
        mode = context.scene.openstudio.render_mode
        updated = materials.apply_render_mode(context, mode)
        self.report({"INFO"}, f"Updated materials on {updated} OpenStudio objects ({mode}).")
        return {"FINISHED"}


class OS_OT_ValidateGeometry(bpy.types.Operator):
    """Check all OpenStudio surfaces for planarity, duplicates, and degenerate faces"""

    bl_idname = "openstudio.validate_geometry"
    bl_label = "Validate Geometry"
    bl_options = {"REGISTER"}

    def execute(self, context):
        issues = operations.validate_scene_geometry(context)
        inspect.record_issues(context.scene, issues)
        if not issues:
            context.scene.openstudio.last_status = "Validation passed (0 issues)"
            self.report({"INFO"}, "All OpenStudio surfaces passed validation.")
        else:
            context.scene.openstudio.last_status = f"Validation found {len(issues)} issue(s)"
            for obj_name, msg, _face in issues:
                print(f"[OpenStudio validation] {obj_name}: {msg}")
            self.report(
                {"WARNING"},
                f"{len(issues)} issue(s) found. Click one in the Validation list to select it.",
            )
        return {"FINISHED"}


class OS_OT_MatchSurfaces(bpy.types.Operator):
    """Pair walls, floors and ceilings that two spaces share and that are exactly the same size and shape. Fast, changes no geometry. Run it after copying floors or moving spaces"""

    bl_idname = "openstudio.match_surfaces"
    bl_label = "Match Surfaces"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        res = operations.match_surfaces_in_scene(context)
        msg = f"Matched {res['matched_pairs']} interior surface pair(s)"
        if res.get("dropped"):
            msg += f"; {res['dropped']} face(s) that no longer lined up are now unmatched"
        from .core import matching

        twins = matching.same_place_spaces(context.scene)
        partial = matching.partial_overlaps(context.scene)
        level = {"INFO"}
        if twins:
            msg += f". {len(twins)} space(s) sit exactly on another one: delete the extra copies"
            level = {"WARNING"}
        if partial:
            msg += (f". {partial} face pair(s) only partly overlap (e.g. one big ceiling under two rooms): "
                    "run Intersect & Match (SDK) to split them")
            level = {"WARNING"}
        elif not twins:
            msg += ". No partial overlaps: Intersect & Match is not needed"
        context.scene.openstudio.last_status = msg
        self.report(level, msg + ".")
        return {"FINISHED"}


class OS_OT_IntersectAndMatchSDK(bpy.types.Operator):
    """Split faces that only partly overlap (a long corridor wall beside two rooms, one ceiling under two rooms) so that each piece has a partner, then match them, with the OpenStudio SDK. Slower, and it adds faces; Match Surfaces tells you when it is needed"""

    bl_idname = "openstudio.intersect_match_sdk"
    bl_label = "Intersect & Match (SDK)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        if not sdk.is_available():
            self.report({"ERROR"}, "The OpenStudio SDK could not be loaded. See Extension Preferences.")
            return {"CANCELLED"}
        try:
            with tempfile.TemporaryDirectory(prefix="os_blender_") as tmp:
                tmp_osm = os.path.join(tmp, "work.osm")
                counts = operations.intersect_and_match_via_sdk(context, tmp_osm)
            self.report({"INFO"}, f"Intersected & matched ({counts['surfaces']} surfaces).")
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, f"SDK intersect/match failed: {exc}")
            return {"CANCELLED"}


class OS_OT_FlipNormals(bpy.types.Operator):
    """Flip face normals / vertex winding on selected meshes"""

    bl_idname = "openstudio.flip_normals"
    bl_label = "Flip Normals"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        flipped = operations.flip_selected_normals(context)
        what = "face(s)" if context.mode == "EDIT_MESH" else "object(s)"
        if context.scene.openstudio.render_mode == "NORMAL_ORIENTATION":
            objs = list(context.objects_in_mode or []) if context.mode == "EDIT_MESH" else list(context.selected_objects)
            materials.recolor(context, objs)
        self.report({"INFO"}, f"Flipped normals on {flipped} {what}.")
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# v0.3 modeling tools
# ---------------------------------------------------------------------------


def _selected_faces(context):
    """{space object name: [face indices]} selected in Edit Mode (empty if not in Edit Mode)."""
    if context.mode != "EDIT_MESH":
        return {}
    import bmesh

    out = {}
    for obj in context.objects_in_mode:
        if sm.is_space_mesh(obj):
            bm = bmesh.from_edit_mesh(obj.data)
            idx = [f.index for f in bm.faces if f.select]
            if idx:
                out[obj.name] = idx
    return out


def _face_refs(context, selected) -> set:
    """Turn {object: [face indices]} into "<object>#<sid>" refs (call in Object Mode)."""
    refs = set()
    for name, indices in selected.items():
        obj = context.scene.objects.get(name)
        if obj is None:
            continue
        sm.ensure_face_records(obj)  # faces made in Edit Mode get their ids here
        with sm.FaceData(obj) as fd:
            sids = fd.values[sm.ATTR_SID]
        refs.update(f"{name}#{sids[i]}" for i in indices if i < len(sids))
    return refs


class OS_OT_ApplyStandardThermostats(bpy.types.Operator):
    """Give each thermal zone the heating and cooling setpoint schedules its standard space type prescribes (NECB 2020 or ASHRAE 90.1-2019). Run it when the zones and space types are final. Works on the zones of the selected spaces, or on all zones if none is selected"""

    bl_idname = "openstudio.apply_standard_thermostats"
    bl_label = "Apply Standard Thermostats"
    bl_options = {"REGISTER", "UNDO"}

    replace: BoolProperty(
        name="Replace Existing Thermostats",
        description="Also set zones that already have a thermostat (for example from an imported model)",
        default=True,
    )

    @classmethod
    def poll(cls, context):
        if not any(sm.is_space_mesh(o) and o.openstudio.thermal_zone for o in context.scene.objects):
            cls.poll_message_set("No space has a thermal zone yet (step 3)")
            return False
        return True

    def execute(self, context):
        from .core import thermostats

        scene = context.scene
        selected = _selected_spaces(context)
        zones = sorted({o.openstudio.thermal_zone for o in selected if o.openstudio.thermal_zone}) if selected else None
        res = thermostats.apply_standard(scene, zones, replace=self.replace)
        parts = [f"Set the standard thermostat on {res['set']} zone(s)"]
        if res["used"]:
            parts.append(", ".join(f"{n} × {name.split(' - ', 1)[-1]}" for name, n in sorted(res["used"].items())))
        if res["kept"]:
            parts.append(f"{res['kept']} zone(s) kept their thermostat")
        level = {"INFO"}
        if res["missing"]:
            level = {"WARNING"}
            parts.append(
                f"{len(res['missing'])} zone(s) have no standard space type (step 3), e.g. {res['missing'][0]}"
            )
        msg = "; ".join(parts) + "."
        if not res["set"] and not res["kept"] and res["missing"]:
            msg = (f"No thermostat set: the {len(res['missing'])} zone(s) have no NECB or ASHRAE space type. "
                   f"Assign one in step 3 first (e.g. {res['missing'][0]}).")
        scene.openstudio.last_status = msg
        self.report(level, msg)
        return {"FINISHED"} if res["set"] or res["kept"] else {"CANCELLED"}


class OS_OT_ClearBuildingDefault(bpy.types.Operator):
    """Remove this building default (spaces without their own then have none)"""

    bl_idname = "openstudio.clear_building_default"
    bl_label = "Clear Building Default"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    prop: StringProperty(options={"HIDDEN"})

    def execute(self, context):
        if self.prop not in {"building_space_type", "building_construction_set"}:
            return {"CANCELLED"}
        setattr(context.scene.openstudio, self.prop, "")
        materials.apply_render_mode(context, context.scene.openstudio.render_mode)
        return {"FINISHED"}


def _selected_spaces(context):
    return [o for o in context.selected_objects if sm.is_space_mesh(o)]


def _sdk_check(op) -> bool:
    if not sdk.is_available():
        op.report({"ERROR"}, "The OpenStudio SDK could not be loaded. See Extension Preferences.")
        return False
    return True


_PLAN_UNITS = [
    ("1", "As Drawn", "Use the drawing's coordinates as they are"),
    ("0.001", "Millimetres", "The drawing was made in millimetres: scale by 0.001"),
    ("0.01", "Centimetres", "The drawing was made in centimetres: scale by 0.01"),
    ("0.3048", "Feet", "The drawing was made in feet: scale by 0.3048"),
    ("0.0254", "Inches", "The drawing was made in inches: scale by 0.0254"),
]


def _plan_segments(context, objects):
    """World-space 2D segments of the edges of the given mesh/curve objects, and their lowest Z."""
    dg = context.evaluated_depsgraph_get()
    segs, zs = [], []
    for obj in objects:
        ev = obj.evaluated_get(dg)
        try:
            me = ev.to_mesh()
        except RuntimeError:
            continue
        if me is None:
            continue
        mw = obj.matrix_world
        co = [mw @ v.co for v in me.vertices]
        for e in me.edges:
            a, b = co[e.vertices[0]], co[e.vertices[1]]
            segs.append(((a.x, a.y), (b.x, b.y)))
            zs.extend((a.z, b.z))
        ev.to_mesh_clear()
    return segs, (min(zs) if zs else 0.0)


class OS_OT_FacesFromPlan(bpy.types.Operator):
    """Make one flat face per room from the lines of the selected floor plan (e.g. an imported DXF), ready for Create Spaces from Diagram"""

    bl_idname = "openstudio.faces_from_plan"
    bl_label = "Room Faces from Plan"
    bl_options = {"REGISTER", "UNDO"}

    units: EnumProperty(name="Drawing Units", items=_PLAN_UNITS, default="1")
    tolerance: FloatProperty(
        name="Gap Tolerance",
        description="Line ends closer than this are joined",
        default=0.02, min=0.0001, max=1.0, unit="LENGTH", precision=3,
    )
    min_area: FloatProperty(
        name="Minimum Room Area",
        description="Smaller enclosed areas (door swings, wall cavities, hatching) are skipped",
        default=1.0, min=0.0, max=1000.0, unit="AREA",
    )
    min_width: FloatProperty(
        name="Minimum Room Width",
        description=(
            "Narrower enclosed areas (the strip between the two lines of a wall) are skipped. "
            "Measured as 2 x area / perimeter: the width of a long strip, half the side of a square"
        ),
        default=0.5, min=0.0, max=100.0, unit="LENGTH",
    )
    double_walls: BoolProperty(
        name="Walls Drawn as Two Lines",
        description=(
            "The plan shows wall thickness (two lines per wall). Rooms are moved out to the "
            "centre line of their walls so neighbouring rooms touch and their walls match"
        ),
        default=False,
    )
    max_wall: FloatProperty(
        name="Thickest Wall",
        description="Parallel lines up to this far apart are taken as the two faces of one wall",
        default=0.5, min=0.01, max=3.0, unit="LENGTH",
    )
    exterior: EnumProperty(
        name="Exterior Walls At",
        items=[
            ("CENTRE", "Centre Line", "Exterior walls on their centre line, like the interior walls"),
            ("OUTSIDE", "Outside Face", "Exterior walls on their outside face (gross floor area)"),
            ("INSIDE", "Inside Face", "Exterior walls on their inside face (net floor area)"),
        ],
        default="CENTRE",
    )
    hide_source: BoolProperty(name="Hide the Drawing", description="Hide the selected plan objects afterwards", default=True)

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        for prop in ("units", "tolerance", "min_area", "min_width", "double_walls"):
            layout.prop(self, prop)
        col = layout.column()
        col.enabled = self.double_walls
        col.prop(self, "max_wall")
        col.prop(self, "exterior")
        layout.prop(self, "hide_source")

    @classmethod
    def poll(cls, context):
        ok = bool(context.mode == "OBJECT" and any(
            o.type in {"MESH", "CURVE"} and o.openstudio.role == "NONE" for o in context.selected_objects
        ))
        if not ok:
            cls.poll_message_set("In Object Mode, select the plan's lines or curves (e.g. an imported DXF)")
        return ok

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=360)

    def execute(self, context):
        from .core import plan_faces

        sources = [o for o in context.selected_objects if o.type in {"MESH", "CURVE"} and o.openstudio.role == "NONE"]
        segs, z = _plan_segments(context, sources)
        if not segs:
            self.report({"ERROR"}, "The selected objects have no lines.")
            return {"CANCELLED"}
        k = float(self.units)
        segs = [((a[0] * k, a[1] * k), (b[0] * k, b[1] * k)) for a, b in segs]
        rooms, stats = plan_faces.room_polygons(
            segs, self.tolerance, self.min_area, self.min_width,
            double_walls=self.double_walls, max_wall=self.max_wall, exterior=self.exterior,
        )
        xs = [p[0] for s in segs for p in s]
        ys = [p[1] for s in segs for p in s]
        size = max(max(xs) - min(xs), max(ys) - min(ys))
        if not rooms:
            hint = ""
            if size > 1000:
                hint = f" The drawing is {size:,.0f} m across: set Drawing Units (millimetres?)."
            self.report({"ERROR"}, "No enclosed rooms found." + hint)
            return {"CANCELLED"}

        verts, faces = [], []
        for poly in rooms:
            faces.append(list(range(len(verts), len(verts) + len(poly))))
            verts.extend((x, y, z * k) for x, y in poly)
        name = (sources[0].name.split("_curve")[0] or "Plan") + " Rooms"
        me = bpy.data.meshes.new(name)
        me.from_pydata(verts, [], faces)
        me.validate()
        me.update()
        obj = bpy.data.objects.new(name, me)
        context.collection.objects.link(obj)
        for o in context.selected_objects:
            o.select_set(False)
        if self.hide_source:
            for o in sources:
                o.hide_set(True)
        obj.select_set(True)
        context.view_layer.objects.active = obj

        msg = f"Found {len(rooms)} room(s) in '{obj.name}'. Check them, then click Create Spaces from Diagram."
        skipped = stats["small"] + stats["thin"]
        if skipped:
            msg += f" Skipped {skipped} small or thin area(s)."
        if stats.get("walls"):
            ws = sorted(stats["walls"])
            msg += f" Found walls {ws[0]:.2f}-{ws[-1]:.2f} m thick."
        if stats.get("surround"):
            self.report(
                {"WARNING"},
                f"{stats['surround']} area(s) surround other rooms without touching them (e.g. a corridor "
                "around a core) and were skipped: draw a line connecting them to the outer walls.",
            )
        if size > 1000:
            self.report({"WARNING"}, f"The plan is {size:,.0f} m across: was it drawn in millimetres? Undo and set Drawing Units.")
        context.scene.openstudio.last_status = msg
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class OS_OT_SpacesFromDiagram(bpy.types.Operator):
    """Extrude the flat faces of the selected meshes into spaces, one per face per floor"""

    bl_idname = "openstudio.spaces_from_diagram"
    bl_label = "Create Spaces from Diagram"
    bl_options = {"REGISTER", "UNDO"}

    floor_height: FloatProperty(name="Floor-to-Floor Height", default=3.0, min=0.5, max=50.0, unit="LENGTH")
    num_floors: IntProperty(name="Number of Floors", default=1, min=1, max=200)
    story_prefix: StringProperty(name="Story Name Prefix", default="Story")
    zone_per_space: BoolProperty(name="One Thermal Zone per Space", default=True)
    match: BoolProperty(name="Match Surfaces", description="Match shared walls/floors between the new spaces", default=True)

    @classmethod
    def poll(cls, context):
        ok = bool(context.mode == "OBJECT" and any(
            o.type == "MESH" and o.openstudio.role == "NONE" for o in context.selected_objects
        ))
        if not ok:
            cls.poll_message_set("In Object Mode, select flat faces (e.g. made by Room Faces from Plan)")
        return ok

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        res = operations.create_spaces_from_diagram(
            context,
            list(context.selected_objects),
            self.floor_height,
            self.num_floors,
            self.story_prefix,
            self.zone_per_space,
            self.match,
        )
        for msg in res["warnings"][:5]:
            self.report({"WARNING"}, msg)
        if not res["spaces"]:
            self.report({"ERROR"}, "No spaces created: select meshes with horizontal faces.")
            return {"CANCELLED"}
        msg = f"Created {len(res['spaces'])} space(s), matched {res['matched_pairs']} surface pair(s)."
        context.scene.openstudio.last_status = msg
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class OS_OT_AddWindowsWWR(bpy.types.Operator):
    """Add a window to every exterior wall at a window-to-wall ratio (OpenStudio SDK)"""

    bl_idname = "openstudio.add_windows_wwr"
    bl_label = "Add Windows by WWR"
    bl_options = {"REGISTER", "UNDO"}

    wwr: FloatProperty(name="Window-to-Wall Ratio", default=0.4, min=0.0, max=0.95, subtype="FACTOR")
    sill_height: FloatProperty(name="Sill Height", default=0.9, min=0.0, max=10.0, unit="LENGTH")
    set_height: BoolProperty(
        name="Set Window Height",
        description=(
            "Give every window this height; its width then follows from the ratio, centred on "
            "the wall. Off: OpenStudio makes a band across the wall"
        ),
        default=False,
    )
    window_height: FloatProperty(name="Window Height", default=1.5, min=0.1, max=20.0, unit="LENGTH",
                                 update=lambda self, _ctx: setattr(self, "set_height", True))
    replace_existing: BoolProperty(
        name="Replace Existing Windows",
        description="Remove existing windows and glass doors first (walls with opaque doors are skipped)",
        default=True,
    )
    scope: EnumProperty(
        name="Apply To",
        items=[
            ("BUILDING", "Whole Building", "Every exterior wall of the model"),
            ("STORY", "One Story", "Every exterior wall of the spaces on one building story"),
            ("SPACES", "Selected Spaces", "Every exterior wall of the spaces selected in Object Mode"),
            ("WALLS", "Selected Walls", "Only the wall faces selected in Edit Mode (Tab, 3, click)"),
        ],
        default="BUILDING",
    )
    story: StringProperty(name="Story")

    def invoke(self, context, event):
        if _selected_faces(context):
            self.scope = "WALLS"
        elif _selected_spaces(context):
            self.scope = "SPACES"
        elif self.scope in {"WALLS", "SPACES"}:
            self.scope = "BUILDING"
        obj = context.active_object
        if not self.story and obj is not None and obj.openstudio.building_story:
            self.story = obj.openstudio.building_story
        return context.window_manager.invoke_props_dialog(self, width=340)

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "wwr")
        layout.prop(self, "sill_height")
        row = layout.row()
        row.prop(self, "set_height", text="")
        sub = row.row()
        sub.active = self.set_height
        sub.prop(self, "window_height")
        layout.prop(self, "replace_existing")
        layout.prop(self, "scope")
        if self.scope == "STORY":
            layout.prop_search(self, "story", context.scene.openstudio, "building_stories")
        elif self.scope == "SPACES":
            layout.label(text=f"{len(_selected_spaces(context))} space(s) selected", icon="INFO")
        elif self.scope == "WALLS":
            n = sum(len(v) for v in _selected_faces(context).values())
            layout.label(text=f"{n} face(s) selected (non-walls are ignored)", icon="INFO")

    def execute(self, context):
        if not _sdk_check(self):
            return {"CANCELLED"}
        selected = _selected_faces(context) if self.scope == "WALLS" else {}
        if self.scope == "WALLS" and not selected:
            self.report({"WARNING"}, "No walls selected: Tab into a space, press 3 and click walls.")
            return {"CANCELLED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        faces = None
        spaces = None
        if self.scope == "WALLS":
            faces = _face_refs(context, selected)
        elif self.scope == "SPACES":
            spaces = _selected_spaces(context)
            if not spaces:
                self.report({"WARNING"}, "No spaces selected.")
                return {"CANCELLED"}
        elif self.scope == "STORY":
            spaces = [
                o for o in context.scene.objects
                if sm.is_space_mesh(o) and o.openstudio.building_story == self.story
            ]
            if not spaces:
                self.report({"WARNING"}, f"No spaces on story '{self.story}'.")
                return {"CANCELLED"}
        try:
            with tempfile.TemporaryDirectory(prefix="os_blender_") as tmp:
                res = operations.add_windows_by_wwr(
                    context, os.path.join(tmp, "work.osm"), spaces, self.wwr, self.sill_height,
                    self.replace_existing, faces=faces,
                    window_height=self.window_height if self.set_height else 0.0,
                )
        except Exception as exc:
            self.report({"ERROR"}, f"Add windows failed: {exc}")
            return {"CANCELLED"}
        msg = f"Added {res['windows']} window(s)"
        if res["skipped"]:
            msg += f"; {res['skipped']} wall(s) skipped (existing doors or too small)"
        if res.get("capped"):
            msg += f"; {res['capped']} wall(s) too small for the ratio at that height (window made as large as fits)"
        if res.get("not_walls"):
            msg += f"; {res['not_walls']} selected face(s) ignored (not exterior walls)"
        context.scene.openstudio.last_status = msg
        self.report({"INFO"}, msg + ".")
        return {"FINISHED"}


_ATTR_TOGGLES = (
    ("thermal_zone", "thermal_zones"),
    ("building_story", "building_stories"),
    ("space_type", "space_types"),
    ("construction_set", "construction_sets"),
)


def _attr_search(registry: str, library_kind: str = ""):
    """Search callback: names in the model first, then standards library items."""

    def search(self, context, edit_text):
        from .core import library

        text = edit_text.lower().strip()
        names = [i.name for i in getattr(context.scene.openstudio, registry)]
        out = [(n, "In the model") for n in names if text in n.lower()]
        if library_kind:
            seen = set(names)
            for idx in library.indexes().values():
                for item in idx[library_kind]:
                    n = item["name"]
                    if n not in seen and text in n.lower():
                        out.append((n, idx["title"]))
                        seen.add(n)
        return out[:300]

    return search


def _tick(key: str):
    def update(self, context):
        setattr(self, f"set_{key}", True)

    return update


# Pick a standard space type or construction set by group in Set Attributes, instead
# of scrolling one long list: standard, then building type (or climate zone), then item.
_PICK_KEEP = {}
_CHOOSE = ("NONE", "Choose...", "")


def _pk(key, items):
    _PICK_KEEP[key] = items
    return items


def _pick_libs(self, context):
    from .core import library

    return _pk("libs", [(k, t, "") for k, t in library.library_items()] or [("NONE", "(none)", "")])


def _st_groups(self, context):
    from .core import library

    return _pk(("stg", self.st_library), [(str(i), b, "") for i, b in enumerate(library.building_types(self.st_library))]
               or [("NONE", "(none)", "")])


def _st_items(op):
    from .core import library

    groups = library.building_types(op.st_library)
    try:
        return library.space_types(op.st_library, groups[int(op.st_group)])
    except (ValueError, IndexError):
        return []


def _st_picks(self, context):
    return _pk(("stp", self.st_library, self.st_group),
               [_CHOOSE] + [(str(i), it["space_type"], it["name"]) for i, it in enumerate(_st_items(self))])


def _cs_zones(self, context):
    from .core import library

    return _pk(("csz", self.cs_library), [(z, z, "") for z in library.climate_zones(self.cs_library)]
               or [("NONE", "(none)", "")])


def _cs_items(op):
    from .core import library

    return library.construction_sets(op.cs_library, op.cs_zone)


def _cs_picks(self, context):
    return _pk(("csp", self.cs_library, self.cs_zone),
               [_CHOOSE] + [(str(i), it["category"], it["name"]) for i, it in enumerate(_cs_items(self))])


def _safe_set(op, prop, value):
    try:
        setattr(op, prop, value)
    except TypeError:
        pass


def _st_lib_changed(self, context):
    _safe_set(self, "st_group", "0")
    _safe_set(self, "st_pick", "NONE")


def _st_group_changed(self, context):
    _safe_set(self, "st_pick", "NONE")


def _cs_lib_changed(self, context):
    from .core import library

    zones = library.climate_zones(self.cs_library)
    if zones:
        _safe_set(self, "cs_zone", zones[0])
    _safe_set(self, "cs_pick", "NONE")


def _cs_zone_changed(self, context):
    _safe_set(self, "cs_pick", "NONE")


def _st_picked(self, context):
    if self.st_pick != "NONE":
        self.space_type = _st_items(self)[int(self.st_pick)]["name"]  # ticks Space Type


def _cs_picked(self, context):
    if self.cs_pick != "NONE":
        self.construction_set = _cs_items(self)[int(self.cs_pick)]["name"]


class OS_OT_SetSpaceAttributes(bpy.types.Operator):
    """Assign zone, story, space type, construction set or multiplier to the selected spaces"""

    bl_idname = "openstudio.set_space_attributes"
    bl_label = "Set Attributes for Selected Spaces"
    bl_options = {"REGISTER", "UNDO"}

    set_thermal_zone: BoolProperty(name="Thermal Zone", default=False)
    thermal_zone: StringProperty(name="Thermal Zone", default="", search=_attr_search("thermal_zones"), update=_tick("thermal_zone"),
                                 search_options={"SORT", "SUGGESTION"})
    set_building_story: BoolProperty(name="Building Story", default=False)
    building_story: StringProperty(name="Building Story", default="", search=_attr_search("building_stories"), update=_tick("building_story"),
                                   search_options={"SORT", "SUGGESTION"})
    set_space_type: BoolProperty(name="Space Type", default=False)
    space_type: StringProperty(name="Space Type", default="", search=_attr_search("space_types", "space_types"), update=_tick("space_type"),
                               search_options={"SUGGESTION"})
    set_construction_set: BoolProperty(name="Construction Set", default=False)
    construction_set: StringProperty(
        name="Construction Set", default="", search=_attr_search("construction_sets", "construction_sets"),
        update=_tick("construction_set"), search_options={"SUGGESTION"},
    )
    st_library: EnumProperty(name="Standard", items=_pick_libs, update=_st_lib_changed)
    st_group: EnumProperty(name="Building Type", items=_st_groups, update=_st_group_changed)
    st_pick: EnumProperty(name="Space Type", items=_st_picks, update=_st_picked)
    cs_library: EnumProperty(name="Standard", items=_pick_libs, update=_cs_lib_changed)
    cs_zone: EnumProperty(name="Climate Zone", items=_cs_zones, update=_cs_zone_changed)
    cs_pick: EnumProperty(name="Construction", items=_cs_picks, update=_cs_picked)
    set_floor_multiplier: BoolProperty(name="Zone Multiplier", default=False)
    floor_multiplier: IntProperty(name="Zone Multiplier", default=1, min=1, update=_tick("floor_multiplier"))
    set_part_of_total_floor_area: BoolProperty(name="Part of Total Floor Area", default=False)
    part_of_total_floor_area: BoolProperty(name="Part of Total Floor Area", default=True,
                                           update=_tick("part_of_total_floor_area"))

    @classmethod
    def poll(cls, context):
        ok = bool(context.mode == "OBJECT" and bool(_selected_spaces(context)))
        if not ok:
            cls.poll_message_set("In Object Mode, select one or more spaces first")
        return ok

    def invoke(self, context, event):
        # Start from the active space's values, so the dialog shows what is set now
        spaces = _selected_spaces(context)
        src = context.active_object if context.active_object in spaces else spaces[0]
        keys = [k for k, _c in _ATTR_TOGGLES] + ["floor_multiplier", "part_of_total_floor_area"]
        for key in keys:
            setattr(self, key, getattr(src.openstudio, key))
        _safe_set(self, "st_pick", "NONE")
        _safe_set(self, "cs_pick", "NONE")
        for key in keys:  # after the values: changing a value ticks its box
            setattr(self, f"set_{key}", False)
        return context.window_manager.invoke_props_dialog(self, width=620)

    def draw(self, context):
        layout = self.layout
        spaces = _selected_spaces(context)
        col = layout.column(align=True)
        col.label(text=f"{len(spaces)} space(s) selected. Tick what to change.")
        col.label(text="Click a field to pick or type a name; or pick it from a standard below it.", icon="INFO")
        for key, _coll in _ATTR_TOGGLES:
            row = layout.row()
            row.prop(self, f"set_{key}", text="")
            sub = row.row()
            sub.active = getattr(self, f"set_{key}")
            sub.prop(self, key)
            picker = {"space_type": ("st_library", "st_group", "st_pick"),
                      "construction_set": ("cs_library", "cs_zone", "cs_pick")}.get(key)
            if picker:
                row = layout.row(align=True)
                row.label(text="", icon="BLANK1")
                row.label(text="From standard:")
                for prop in picker:
                    row.prop(self, prop, text="")
        for key in ("floor_multiplier", "part_of_total_floor_area"):
            row = layout.row()
            row.prop(self, f"set_{key}", text="")
            sub = row.row()
            sub.active = getattr(self, f"set_{key}")
            sub.prop(self, key)
        mixed = [lbl for key, lbl in (("thermal_zone", "zones"), ("building_story", "stories"),
                                       ("space_type", "space types"), ("construction_set", "construction sets"))
                 if len({getattr(o.openstudio, key) for o in spaces}) > 1]
        if mixed:
            layout.label(text="Fields show the active space; the selection has different " + ", ".join(mixed) + ".")

    def execute(self, context):
        values = {}
        for key in ("thermal_zone", "building_story", "space_type", "construction_set",
                    "floor_multiplier", "part_of_total_floor_area"):
            if getattr(self, f"set_{key}"):
                values[key] = getattr(self, key)
        if not values:
            self.report({"WARNING"}, "Tick at least one attribute to set.")
            return {"CANCELLED"}
        n = operations.set_space_attributes(context, _selected_spaces(context), values)
        self.report({"INFO"}, f"Updated {n} space(s).")
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# Standards libraries (NECB, ASHRAE 90.1)
# ---------------------------------------------------------------------------

_ENUM_KEEP = {}  # Blender needs dynamic enum items kept alive by Python


def _keep(key, items):
    _ENUM_KEEP[key] = items or [("NONE", "(none)", "")]
    return _ENUM_KEEP[key]


def _lib_enum(self, context):
    from .core import library

    return _keep("lib", [(k, t, "") for k, t in library.library_items()])


def _bt_enum(self, context):
    from .core import library

    return _keep(("bt", self.library), [(str(i), b, "") for i, b in enumerate(library.building_types(self.library))])


def _st_list(op):
    from .core import library

    names = library.building_types(op.library)
    try:
        bt = names[int(op.building_type)]
    except (ValueError, IndexError):
        return []
    return library.space_types(op.library, bt)


def _st_enum(self, context):
    items = [(str(i), it["space_type"], it["name"]) for i, it in enumerate(_st_list(self))]
    return _keep(("st", self.library, self.building_type), items)


def _cz_enum(self, context):
    from .core import library

    return _keep(("cz", self.library), [(c, c, "") for c in library.climate_zones(self.library)])


def _cs_list(op):
    from .core import library

    return library.construction_sets(op.library, op.climate_zone)


def _cs_enum(self, context):
    items = [(str(i), it["category"], it["name"]) for i, it in enumerate(_cs_list(self))]
    return _keep(("cs", self.library, self.climate_zone), items)


def _reset_enum(op, prop, value="0"):
    try:
        setattr(op, prop, value)
    except TypeError:  # the list is empty
        pass


def _lib_changed(self, context):
    from .core import library

    if "building_type" in self.bl_rna.properties:
        _reset_enum(self, "building_type")
        _reset_enum(self, "space_type")
    if "climate_zone" in self.bl_rna.properties:
        zones = library.climate_zones(self.library)
        if zones:
            _reset_enum(self, "climate_zone", zones[0])
        _reset_enum(self, "construction_set")


def _bt_changed(self, context):
    _reset_enum(self, "space_type")


def _cz_changed(self, context):
    _reset_enum(self, "construction_set")


_APPLY_TO = [
    ("SELECTED", "Selected Spaces", "Assign to the spaces selected in Object Mode"),
    ("BUILDING", "Building Default", "Building default: used by every space that has none"),
]


def _has_libraries(context) -> bool:
    from .core import library

    return context.mode == "OBJECT" and bool(library.indexes())


class _StandardsOp:
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        ok = bool(_has_libraries(context))
        if not ok:
            cls.poll_message_set("Works in Object Mode (Tab out of Edit Mode)")
        return ok

    def invoke(self, context, event):
        if self.for_building:
            self.apply_to = "BUILDING"
        else:
            self.apply_to = "SELECTED" if _selected_spaces(context) else "BUILDING"
        return context.window_manager.invoke_props_dialog(self, width=460)

    def _apply(self, context, kind, attr, building_attr, name):
        osm_io.registry_add(context.scene, kind, name)
        if self.apply_to == "BUILDING":
            setattr(context.scene.openstudio, building_attr, name)
            materials.apply_render_mode(context, context.scene.openstudio.render_mode)
            return "the building default"
        spaces = _selected_spaces(context)
        if not spaces:
            return None
        n = operations.set_space_attributes(context, spaces, {attr: name})
        return f"{n} space(s)"


class OS_OT_AssignStandardSpaceType(_StandardsOp, bpy.types.Operator):
    """Assign a standard space type (NECB, ASHRAE 90.1) with its loads and schedules"""

    bl_idname = "openstudio.assign_standard_space_type"
    bl_label = "Standard Space Type"

    library: EnumProperty(name="Standard", items=_lib_enum, update=_lib_changed)
    building_type: EnumProperty(name="Building Type", items=_bt_enum, update=_bt_changed)
    space_type: EnumProperty(name="Space Type", items=_st_enum)
    apply_to: EnumProperty(name="Apply To", items=_APPLY_TO)
    for_building: BoolProperty(default=False, options={"HIDDEN", "SKIP_SAVE"})

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.prop(self, "library")
        layout.prop(self, "building_type")
        layout.prop(self, "space_type")
        layout.prop(self, "apply_to", expand=True)
        if self.apply_to == "SELECTED":
            layout.label(text=f"{len(_selected_spaces(context))} space(s) selected.")
        layout.label(text="Loads, schedules and outdoor air are added on export.", icon="INFO")

    def execute(self, context):
        items = _st_list(self)
        try:
            item = items[int(self.space_type)]
        except (ValueError, IndexError):
            self.report({"ERROR"}, "Choose a space type.")
            return {"CANCELLED"}
        where = self._apply(context, "space_types", "space_type", "building_space_type", item["name"])
        if where is None:
            self.report({"ERROR"}, "Select spaces first, or apply to the building default.")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Space type '{item['name']}' assigned to {where}.")
        return {"FINISHED"}


class OS_OT_AssignStandardConstructionSet(_StandardsOp, bpy.types.Operator):
    """Assign a standard construction set (NECB, ASHRAE 90.1) for a climate zone"""

    bl_idname = "openstudio.assign_standard_construction_set"
    bl_label = "Standard Construction Set"

    library: EnumProperty(name="Standard", items=_lib_enum, update=_lib_changed)
    climate_zone: EnumProperty(name="Climate Zone", items=_cz_enum, update=_cz_changed)
    construction_set: EnumProperty(name="Construction", items=_cs_enum)
    apply_to: EnumProperty(name="Apply To", items=_APPLY_TO)

    def invoke(self, context, event):
        self.apply_to = "BUILDING"
        return context.window_manager.invoke_props_dialog(self, width=520)

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.prop(self, "library")
        layout.prop(self, "climate_zone")
        layout.prop(self, "construction_set")
        layout.prop(self, "apply_to", expand=True)
        if self.apply_to == "SELECTED":
            layout.label(text=f"{len(_selected_spaces(context))} space(s) selected.")
        layout.label(text="Constructions and materials are added on export.", icon="INFO")

    def execute(self, context):
        items = _cs_list(self)
        try:
            item = items[int(self.construction_set)]
        except (ValueError, IndexError):
            self.report({"ERROR"}, "Choose a construction set.")
            return {"CANCELLED"}
        where = self._apply(context, "construction_sets", "construction_set", "building_construction_set", item["name"])
        if where is None:
            self.report({"ERROR"}, "Select spaces first, or apply to the building default.")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Construction set '{item['name']}' assigned to {where}.")
        return {"FINISHED"}


class OS_OT_ZonePerSpace(bpy.types.Operator):
    """Create one thermal zone for each selected space (all spaces if none selected) that has none. Spaces from Create Spaces from Diagram already have one. Untick 'Only Spaces Without a Zone' in the Adjust Last Operation panel to replace existing zones"""

    bl_idname = "openstudio.zone_per_space"
    bl_label = "New Thermal Zone per Space"
    bl_options = {"REGISTER", "UNDO"}

    only_unassigned: BoolProperty(name="Only Spaces Without a Zone", default=True)

    def execute(self, context):
        selected = _selected_spaces(context)
        spaces = selected or [o for o in context.scene.objects if sm.is_space_mesh(o)]
        had = sum(1 for o in spaces if o.openstudio.thermal_zone)
        n = operations.zone_per_space(context, spaces, self.only_unassigned)
        which = "selected space(s)" if selected else "space(s)"
        if n == 0 and had:
            msg = f"All {len(spaces)} {which} already have a thermal zone: nothing to do."
        elif had and self.only_unassigned:
            msg = f"Created {n} thermal zone(s) for the {which} without one; {had} already had one."
        else:
            msg = f"Created {n} thermal zone(s), one per {which[:-3]}."
        zones = len({o.openstudio.thermal_zone for o in context.scene.objects
                     if sm.is_space_mesh(o) and o.openstudio.thermal_zone})
        context.scene.openstudio.last_status = msg
        self.report({"INFO"}, msg + f" The model has {zones} zone(s).")
        return {"FINISHED"}


class OS_OT_StoriesByHeight(bpy.types.Operator):
    """Put the selected spaces (all spaces if none selected) on building stories by the height of their floors: the lowest floor is Story 1, the next Story 2, and so on. Spaces whose floors are within 25 cm share a story. To move a single space to another story, use Story in the Inspector or Set Space Attributes"""

    bl_idname = "openstudio.stories_by_height"
    bl_label = "Stories by Floor Height"
    bl_options = {"REGISTER", "UNDO"}

    prefix: StringProperty(name="Story Name Prefix", default="Story")

    def execute(self, context):
        from .core import duplicates

        scene = context.scene
        selected = _selected_spaces(context)
        spaces = selected or [o for o in scene.objects if sm.is_space_mesh(o)]
        if not spaces:
            self.report({"WARNING"}, "No spaces in the scene.")
            return {"CANCELLED"}
        out = duplicates.stories_by_height(scene, spaces, self.prefix.strip() or "Story")
        if scene.openstudio.render_mode == "BUILDING_STORY":
            materials.apply_render_mode(context, "BUILDING_STORY")
        if scene.openstudio.summary_json:
            inspect.refresh_summary(scene)
        which = "selected space(s)" if selected else "space(s)"
        msg = (f"Put {len(spaces)} {which} on {out['stories']} story(ies) by floor height; "
               f"{out['changed']} changed story.")
        scene.openstudio.last_status = msg
        self.report({"INFO"}, msg)
        return {"FINISHED"}


_REGISTRY_ITEMS = [
    ("thermal_zones", "Thermal Zone", ""),
    ("building_stories", "Building Story", ""),
    ("space_types", "Space Type", ""),
]


class OS_OT_NewRegistryItem(bpy.types.Operator):
    """Add a new thermal zone, building story or space type to the model"""

    bl_idname = "openstudio.new_registry_item"
    bl_label = "New Model Object"
    bl_options = {"REGISTER", "UNDO"}

    kind: EnumProperty(name="Kind", items=_REGISTRY_ITEMS)
    name: StringProperty(name="Name", default="")
    assign_selected: BoolProperty(name="Assign to Selected Spaces", default=True)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        if not self.name.strip():
            self.report({"ERROR"}, "Enter a name.")
            return {"CANCELLED"}
        name = self.name.strip()
        osm_io.registry_add(context.scene, self.kind, name)
        if self.assign_selected:
            key = {"thermal_zones": "thermal_zone", "building_stories": "building_story", "space_types": "space_type"}[self.kind]
            operations.set_space_attributes(context, _selected_spaces(context), {key: name})
        self.report({"INFO"}, f"Added '{name}'.")
        return {"FINISHED"}


def _space_edit_poll(context) -> bool:
    obj = context.active_object
    return sm.is_space_mesh(obj) and obj.mode == "EDIT"


class OS_OT_SetFaceType(bpy.types.Operator):
    """Set the surface type of the selected faces (Auto follows the face normal)"""

    bl_idname = "openstudio.set_face_type"
    bl_label = "Set Surface Type"
    bl_options = {"REGISTER", "UNDO"}

    surface_type: EnumProperty(name="Surface Type", items=sm.SURFACE_TYPE_ENUM)

    @classmethod
    def poll(cls, context):
        ok = bool(_space_edit_poll(context))
        if not ok:
            cls.poll_message_set("Tab into a space and select faces")
        return ok

    def execute(self, context):
        n = operations.set_face_values(context, context.active_object, surface_type=self.surface_type)
        self.report({"INFO"}, f"Set {n} face(s) to {self.surface_type}.")
        return {"FINISHED"}


class OS_OT_SetFaceBoundary(bpy.types.Operator):
    """Set the outside boundary condition of the selected faces"""

    bl_idname = "openstudio.set_face_boundary"
    bl_label = "Set Boundary Condition"
    bl_options = {"REGISTER", "UNDO"}

    boundary: EnumProperty(name="Boundary Condition", items=sm.BOUNDARY_ENUM)

    @classmethod
    def poll(cls, context):
        ok = bool(_space_edit_poll(context))
        if not ok:
            cls.poll_message_set("Tab into a space and select faces")
        return ok

    def execute(self, context):
        n = operations.set_face_values(context, context.active_object, boundary=self.boundary)
        self.report({"INFO"}, f"Set {n} face(s) to {self.boundary}.")
        return {"FINISHED"}


class OS_OT_SetFaceConstruction(bpy.types.Operator):
    """Assign a construction to the selected faces (empty = inherit from construction sets)"""

    bl_idname = "openstudio.set_face_construction"
    bl_label = "Set Construction"
    bl_options = {"REGISTER", "UNDO"}

    construction: StringProperty(name="Construction", default="")

    @classmethod
    def poll(cls, context):
        ok = bool(_space_edit_poll(context))
        if not ok:
            cls.poll_message_set("Tab into a space and select faces")
        return ok

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=360)

    def draw(self, context):
        self.layout.prop_search(self, "construction", context.scene.openstudio, "constructions")

    def execute(self, context):
        n = operations.set_face_values(context, context.active_object, construction=self.construction.strip())
        self.report({"INFO"}, f"Set construction on {n} face(s).")
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# v0.4 inspection tools
# ---------------------------------------------------------------------------

_ANY = [("ANY", "Any", "")]


def _named_items(scene):
    """[(name, description, object, face sid or None)] of named surfaces, windows, ..."""
    out = []
    for obj in scene.objects:
        p = obj.openstudio
        if sm.is_space_mesh(obj):
            label = p.os_name or obj.name
            for r in p.surfaces:
                if r.name:
                    out.append((r.name, f"Surface of {label}", obj, r.sid))
        elif p.role in {"SUB_SURFACE", "SHADING_SURFACE", "INTERIOR_PARTITION"} and obj.type == "MESH":
            out.append((p.os_name or obj.name, p.role.replace("_", " ").title(), obj, None))
    return out


def _surface_name_search(self, context, edit_text):
    text = edit_text.lower().strip()
    items = [(n, d) for n, d, _o, _s in _named_items(context.scene) if text in n.lower()]
    items.sort(key=lambda it: (len(it[0]), it[0]))  # "Surface 2" before "Surface 21"
    return items[:500]


def _view_selected(context):
    area = next((a for a in context.screen.areas if a.type == "VIEW_3D"), None) if context.screen else None
    if area is None:
        return
    region = next(r for r in area.regions if r.type == "WINDOW")
    with context.temp_override(area=area, region=region):
        bpy.ops.view3d.view_selected()


class OS_OT_FindSurface(bpy.types.Operator):
    """Find a surface, window, door, shading surface or partition by its OpenStudio name"""

    bl_idname = "openstudio.find_surface"
    bl_label = "Find Surface by Name"
    bl_options = {"REGISTER", "UNDO"}

    name: StringProperty(name="Name", description="Click to list every name, or type part of one",
                         search=_surface_name_search, search_options={"SUGGESTION"})

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=360)

    def draw(self, context):
        self.layout.prop(self, "name")
        self.layout.label(text="Surfaces get their names on export.", icon="INFO")

    def execute(self, context):
        import bmesh

        want = self.name.strip().lower()
        hit = next((it for it in _named_items(context.scene) if it[0].lower() == want), None)
        if hit is None:
            self.report({"WARNING"}, f"No surface called '{self.name}'.")
            return {"CANCELLED"}
        _name, _desc, obj, sid = hit
        if context.mode != "OBJECT" and context.active_object is not None:
            bpy.ops.object.mode_set(mode="OBJECT")
        if obj.hide_get():
            obj.hide_set(False)
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        if sid is not None:
            context.tool_settings.mesh_select_mode = (False, False, True)
            bpy.ops.object.mode_set(mode="EDIT")
            bm = bmesh.from_edit_mesh(obj.data)
            layer = bm.faces.layers.int.get(sm.ATTR_SID)
            for f in bm.faces:
                f.select_set(False)
            for f in bm.faces:
                if layer is not None and f[layer] == sid:
                    f.hide_set(False)
                    f.select_set(True)
                    bm.faces.active = f
            bm.select_flush_mode()
            bmesh.update_edit_mesh(obj.data)
        _view_selected(context)
        self.report({"INFO"}, f"Selected {self.name}.")
        return {"FINISHED"}


class OS_OT_SurfaceSearch(bpy.types.Operator):
    """Select surfaces, windows, shading or partitions matching all given criteria"""

    bl_idname = "openstudio.surface_search"
    bl_label = "Surface Search"
    bl_options = {"REGISTER", "UNDO"}

    kind: EnumProperty(
        name="Find",
        items=[
            ("SURFACE", "Surfaces", "Faces of space meshes"),
            ("SUB_SURFACE", "Windows & Doors", ""),
            ("SHADING", "Shading Surfaces", ""),
            ("PARTITION", "Interior Partitions", ""),
        ],
    )
    surface_type: EnumProperty(name="Surface Type", items=_ANY + [i for i in sm.SURFACE_TYPE_ENUM if i[0] != "Auto"])
    boundary: EnumProperty(name="Boundary", items=_ANY + [i for i in sm.BOUNDARY_ENUM if i[0] != "Auto"])
    sub_surface_type: EnumProperty(name="Sub-Surface Type", items=_ANY + SUB_SURFACE_TYPE_ITEMS)
    orientation: EnumProperty(
        name="Facing", items=_ANY + [(o, o, "") for o in geom.ORIENTATIONS],
        description="Compass direction of vertical surfaces (uses the building North Axis)",
    )
    construction: StringProperty(name="Construction", description="Text to match, or (inherited)", default="")
    space: StringProperty(name="Space Name Contains", default="")
    story: StringProperty(name="Story", default="")
    zone: StringProperty(name="Thermal Zone", default="")
    edit_mode: BoolProperty(name="Show Faces in Edit Mode", default=True)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=380)

    def draw(self, context):
        layout = self.layout
        sp = context.scene.openstudio
        layout.prop(self, "kind")
        if self.kind == "SURFACE":
            layout.prop(self, "surface_type")
            layout.prop(self, "boundary")
        elif self.kind == "SUB_SURFACE":
            layout.prop(self, "sub_surface_type")
        layout.prop(self, "orientation")
        layout.prop_search(self, "construction", sp, "constructions")
        layout.prop(self, "space")
        layout.prop_search(self, "story", sp, "building_stories")
        layout.prop_search(self, "zone", sp, "thermal_zones")
        if self.kind == "SURFACE":
            layout.prop(self, "edit_mode")

    def execute(self, context):
        if context.mode != "OBJECT" and context.active_object is not None:
            bpy.ops.object.mode_set(mode="OBJECT")
        res = inspect.search(
            context, self.kind, self.surface_type, self.boundary, self.sub_surface_type,
            self.construction.strip(), self.space.strip(), self.story, self.zone, self.orientation,
        )
        if not res["objects"]:
            self.report({"WARNING"}, "Nothing matches.")
            return {"FINISHED"}
        if self.kind == "SURFACE" and self.edit_mode:
            context.tool_settings.mesh_select_mode = (False, False, True)
            bpy.ops.object.mode_set(mode="EDIT")
        msg = f"Found {res['faces']} item(s) in {len(res['objects'])} object(s), {inspect.fmt(context.scene, 'AREA', res['area'])}."
        context.scene.openstudio.last_status = msg
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class OS_OT_RefreshSummary(bpy.types.Operator):
    """Recompute floor areas, volumes and window-to-wall ratios"""

    bl_idname = "openstudio.refresh_summary"
    bl_label = "Refresh Summary"

    def execute(self, context):
        if context.mode != "OBJECT" and context.active_object is not None:
            bpy.ops.object.mode_set(mode="OBJECT")
        data = inspect.refresh_summary(context.scene)
        self.report({"INFO"}, f"{data['spaces']} spaces, {inspect.fmt(context.scene, 'AREA', data['floor_area'])} floor area.")
        return {"FINISHED"}


class OS_OT_SiteFromEPW(bpy.types.Operator):
    """Set latitude, longitude, time zone and elevation from the weather file's header"""

    bl_idname = "openstudio.site_from_epw"
    bl_label = "Set Site from Weather File"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        ok = bool(bool(context.scene.openstudio.epw_filepath))
        if not ok:
            cls.poll_message_set("Choose a weather file (.epw) first")
        return ok

    def execute(self, context):
        sp = context.scene.openstudio
        path = bpy.path.abspath(sp.epw_filepath)
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                loc = geom.parse_epw_location(fh.readline())
        except Exception as exc:
            self.report({"ERROR"}, f"Could not read weather file: {exc}")
            return {"CANCELLED"}
        sp.latitude, sp.longitude = loc["latitude"], loc["longitude"]
        sp.time_zone, sp.elevation = loc["time_zone"], loc["elevation"]
        if sp.site_name in ("", "Site 1") and loc["city"]:
            sp.site_name = loc["city"]
        self.report({"INFO"}, f"Site set to {loc['city']} ({loc['latitude']:.2f}, {loc['longitude']:.2f}).")
        return {"FINISHED"}


class OS_OT_ResetColors(bpy.types.Operator):
    """Forget legend colours you edited for the current Render By mode"""

    bl_idname = "openstudio.reset_colors"
    bl_label = "Reset Colours"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        n = materials.reset_overrides(context)
        self.report({"INFO"}, f"Reset {n} colour(s).")
        return {"FINISHED"}


class OS_OT_ShowAll(bpy.types.Operator):
    """Clear all show/hide filters"""

    bl_idname = "openstudio.show_all"
    bl_label = "Show All"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        sp = context.scene.openstudio
        with materials.suspended():
            sp.show_spaces = sp.show_sub_surfaces = sp.show_shading = sp.show_partitions = True
            for prop in surface_filter.FLAGS:
                if not getattr(sp, prop):
                    setattr(sp, prop, True)
            sp.story_filter = ""
            sp.isolated_spaces = ""
        surface_filter.refresh(context.scene)
        inspect.apply_filters(context)
        return {"FINISHED"}


class OS_OT_SelectObject(bpy.types.Operator):
    """Leave Edit Mode and select this object (e.g. a window on the face you clicked)"""

    bl_idname = "openstudio.select_object"
    bl_label = "Select Object"
    bl_options = {"REGISTER", "UNDO"}

    name: StringProperty(name="Object", options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, context):
        obj = context.scene.objects.get(self.name)
        if obj is None:
            self.report({"WARNING"}, f"'{self.name}' is not in this scene.")
            return {"CANCELLED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        if not obj.visible_get():
            obj.hide_set(False)
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        self.report({"INFO"}, f"Selected '{obj.openstudio.os_name or obj.name}'.")
        return {"FINISHED"}


class OS_OT_SelectMatched(bpy.types.Operator):
    """Also select the surfaces matched to the selected faces, opening their spaces in Edit Mode"""

    bl_idname = "openstudio.select_matched"
    bl_label = "Select Matched Surface"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        ok = bool(context.mode == "EDIT_MESH" and any(sm.is_space_mesh(o) for o in context.objects_in_mode))
        if not ok:
            cls.poll_message_set("Tab into a space and click a face first")
        return ok

    def execute(self, context):
        import bmesh

        from .core import matching

        scene = context.scene
        picked = {}
        for obj in context.objects_in_mode:
            if sm.is_space_mesh(obj):
                bm = bmesh.from_edit_mesh(obj.data)
                picked[obj.name] = [f.index for f in bm.faces if f.select]
        active = context.view_layer.objects.active
        bpy.ops.object.mode_set(mode="OBJECT")
        targets = {}
        missing = 0
        lookup = matching.Lookup(scene)
        for name, idxs in picked.items():
            obj = scene.objects[name]
            for fi in idxs:
                hit = lookup.partner(obj, fi)
                if hit is None:
                    missing += 1
                else:
                    targets.setdefault(hit[0].name, set()).add(hit[1])
        for name in targets:
            o = scene.objects[name]
            o.hide_set(False)
            o.select_set(True)
        for name in picked:
            scene.objects[name].select_set(True)
        context.view_layer.objects.active = active
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_mode(type="FACE")
        for name, idxs in list(picked.items()) + [(n, sorted(v)) for n, v in targets.items()]:
            obj = scene.objects[name]
            bm = bmesh.from_edit_mesh(obj.data)
            bm.faces.ensure_lookup_table()
            if name not in picked:  # a space just opened: start from an empty selection
                for elem in (*bm.verts, *bm.edges, *bm.faces):
                    elem.select = False
            for fi in idxs:
                if fi < len(bm.faces):
                    bm.faces[fi].select_set(True)
            bmesh.update_edit_mesh(obj.data)
        found = sum(len(v) for v in targets.values())
        if not found:
            self.report({"WARNING"}, "The selected faces are not matched to any surface.")
            return {"FINISHED"}
        msg = f"Selected {found} matched surface(s) in {', '.join(sorted(targets))}."
        if missing:
            msg += f" {missing} selected face(s) are not matched."
        scene.openstudio.last_status = msg
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class OS_OT_IsolateSpaces(bpy.types.Operator):
    """Show only the selected spaces, with their windows and shading; Show All brings the rest back"""

    bl_idname = "openstudio.isolate_spaces"
    bl_label = "Isolate Selected Spaces"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        ok = bool(any(materials.space_of(o, context.scene) for o in context.selected_objects))
        if not ok:
            cls.poll_message_set("Select spaces, or a window, first")
        return ok

    def execute(self, context):
        scene = context.scene
        names = sorted({s.name for s in (materials.space_of(o, scene) for o in context.selected_objects) if s})
        scene.openstudio.isolated_spaces = "\n".join(names)
        shown, hidden = inspect.apply_filters(context)
        msg = f"Isolated {len(names)} space(s); {hidden} object(s) hidden. Show All brings them back."
        scene.openstudio.last_status = msg
        self.report({"INFO"}, msg)
        return {"FINISHED"}


_CLASSES = (
    OS_OT_RecheckSDK,
    OS_OT_ImportOSM,
    OS_OT_ExportOSM,
    OS_OT_OpenInOpenStudio,
    OS_OT_CreateSpaceFromMesh,
    OS_OT_FacesFromPlan,
    OS_OT_TagSubSurface,
    OS_OT_TagShading,
    OS_OT_ApplyRenderMode,
    OS_OT_ValidateGeometry,
    OS_OT_MatchSurfaces,
    OS_OT_IntersectAndMatchSDK,
    OS_OT_FlipNormals,
    OS_OT_SpacesFromDiagram,
    OS_OT_AddWindowsWWR,
    OS_OT_DrawWindow,
    OS_OT_SetSpaceAttributes,
    OS_OT_ZonePerSpace,
    OS_OT_StoriesByHeight,
    OS_OT_ApplyStandardThermostats,
    OS_OT_ClearBuildingDefault,
    OS_OT_AssignStandardSpaceType,
    OS_OT_AssignStandardConstructionSet,
    OS_OT_NewRegistryItem,
    OS_OT_SetFaceType,
    OS_OT_SetFaceBoundary,
    OS_OT_SetFaceConstruction,
    OS_OT_SurfaceSearch,
    OS_OT_FindSurface,
    OS_OT_RefreshSummary,
    OS_OT_SiteFromEPW,
    OS_OT_ResetColors,
    OS_OT_ShowAll,
    OS_OT_IsolateSpaces,
    OS_OT_SelectObject,
    OS_OT_SelectMatched,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
