"""Blender operators for OpenStudio workflows."""

import os
import tempfile

import bpy
from bpy.props import StringProperty
from bpy_extras.io_utils import ExportHelper, ImportHelper

from .core import materials, operations, osm_io, sdk


class OS_OT_ImportOSM(bpy.types.Operator, ImportHelper):
    """Import an OpenStudio Model (.osm) file"""

    bl_idname = "openstudio.import_osm"
    bl_label = "Import OpenStudio (.osm)"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ".osm"
    filter_glob: StringProperty(default="*.osm", options={"HIDDEN"})

    def execute(self, context):
        if not sdk.is_available():
            self.report({"ERROR"}, "OpenStudio SDK not installed. See Extension Preferences.")
            return {"CANCELLED"}
        try:
            counts = osm_io.import_osm(context, self.filepath)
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
    bl_options = {"REGISTER"}

    filename_ext = ".osm"
    filter_glob: StringProperty(default="*.osm", options={"HIDDEN"})

    def execute(self, context):
        if not sdk.is_available():
            self.report({"ERROR"}, "OpenStudio SDK not installed. See Extension Preferences.")
            return {"CANCELLED"}
        try:
            counts = osm_io.export_osm(context, self.filepath)
            self.report(
                {"INFO"},
                f"Exported {counts['spaces']} spaces, {counts['surfaces']} surfaces.",
            )
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, f"Export failed: {exc}")
            return {"CANCELLED"}


class OS_OT_CreateSpaceFromMesh(bpy.types.Operator):
    """Convert the active mesh object into an OpenStudio Space and Surfaces"""

    bl_idname = "openstudio.create_space_from_mesh"
    bl_label = "New Space from Mesh"
    bl_options = {"REGISTER", "UNDO"}

    space_name: StringProperty(name="Space Name", default="")

    def execute(self, context):
        obj = context.active_object
        if obj is None or obj.type != "MESH":
            self.report({"ERROR"}, "Select a mesh object first.")
            return {"CANCELLED"}
        try:
            res = operations.create_space_from_mesh(context, obj, self.space_name)
            self.report({"INFO"}, f"Created OpenStudio Space with {res['surfaces']} surfaces.")
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class OS_OT_TagSubSurface(bpy.types.Operator):
    """Tag the active mesh as an OpenStudio Sub-Surface (window/door/skylight)"""

    bl_idname = "openstudio.tag_subsurface"
    bl_label = "Tag as Sub-Surface"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        obj = context.active_object
        if obj is None or obj.type != "MESH":
            self.report({"ERROR"}, "Select a planar mesh object first.")
            return {"CANCELLED"}
        operations.convert_selected_to_subsurface(context, obj.openstudio.sub_surface_type)
        self.report({"INFO"}, f"Tagged '{obj.name}' as {obj.openstudio.sub_surface_type}.")
        return {"FINISHED"}


class OS_OT_TagShading(bpy.types.Operator):
    """Tag the active mesh as an OpenStudio Shading Surface"""

    bl_idname = "openstudio.tag_shading"
    bl_label = "Tag as Shading Surface"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        obj = context.active_object
        if obj is None or obj.type != "MESH":
            self.report({"ERROR"}, "Select a mesh object first.")
            return {"CANCELLED"}
        operations.convert_selected_to_shading(context, obj.openstudio.shading_type)
        self.report({"INFO"}, f"Tagged '{obj.name}' as {obj.openstudio.shading_type} shading.")
        return {"FINISHED"}


class OS_OT_ApplyRenderMode(bpy.types.Operator):
    """Apply viewport color-coding for the selected OpenStudio render mode"""

    bl_idname = "openstudio.apply_render_mode"
    bl_label = "Apply Render Mode"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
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
        if not issues:
            context.scene.openstudio.last_status = "Validation passed (0 issues)"
            self.report({"INFO"}, "All OpenStudio surfaces passed validation.")
        else:
            context.scene.openstudio.last_status = f"Validation found {len(issues)} issue(s)"
            for obj_name, msg in issues[:10]:
                self.report({"WARNING"}, f"[{obj_name}] {msg}")
            if len(issues) > 10:
                self.report({"WARNING"}, f"...and {len(issues) - 10} more issues (see System Console).")
        return {"FINISHED"}


class OS_OT_MatchSurfaces(bpy.types.Operator):
    """Match interior adjacent surfaces between OpenStudio Spaces"""

    bl_idname = "openstudio.match_surfaces"
    bl_label = "Match Surfaces"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        res = operations.match_surfaces_in_scene(context)
        context.scene.openstudio.last_status = f"Matched {res['matched_pairs']} interior surface pair(s)"
        self.report({"INFO"}, f"Matched {res['matched_pairs']} interior surface pair(s).")
        return {"FINISHED"}


class OS_OT_IntersectAndMatchSDK(bpy.types.Operator):
    """Use OpenStudio SDK intersectSurfaces + matchSurfaces via a temporary OSM"""

    bl_idname = "openstudio.intersect_match_sdk"
    bl_label = "Intersect & Match (SDK)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        if not sdk.is_available():
            self.report({"ERROR"}, "OpenStudio SDK not installed.")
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
        self.report({"INFO"}, f"Flipped normals on {flipped} object(s).")
        return {"FINISHED"}


class OS_OT_RunCLI(bpy.types.Operator):
    """Run OpenStudio CLI simulation on the active .osm file"""

    bl_idname = "openstudio.run_cli"
    bl_label = "Run OpenStudio Simulation"
    bl_options = {"REGISTER"}

    def execute(self, context):
        s_props = context.scene.openstudio
        osm_path = bpy.path.abspath(s_props.osm_filepath)
        epw_path = bpy.path.abspath(s_props.epw_filepath) if s_props.epw_filepath else ""
        try:
            code, output = operations.run_openstudio_cli(context, osm_path, epw_path)
            if code == 0:
                s_props.last_status = "Simulation completed successfully"
                self.report({"INFO"}, "OpenStudio simulation completed.")
            else:
                s_props.last_status = f"Simulation exited with code {code}"
                self.report({"ERROR"}, f"OpenStudio CLI failed (exit {code}). Check System Console.")
                print(output)
            return {"FINISHED"} if code == 0 else {"CANCELLED"}
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


_CLASSES = (
    OS_OT_ImportOSM,
    OS_OT_ExportOSM,
    OS_OT_CreateSpaceFromMesh,
    OS_OT_TagSubSurface,
    OS_OT_TagShading,
    OS_OT_ApplyRenderMode,
    OS_OT_ValidateGeometry,
    OS_OT_MatchSurfaces,
    OS_OT_IntersectAndMatchSDK,
    OS_OT_FlipNormals,
    OS_OT_RunCLI,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
