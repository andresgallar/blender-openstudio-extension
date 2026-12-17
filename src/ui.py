"""N-panel UI and File Import/Export menu entries for OpenStudio for Blender."""

import bpy

from .core import sdk


class OS_PT_MainPanel(bpy.types.Panel):
    bl_label = "OpenStudio Model"
    bl_idname = "OS_PT_main_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "OpenStudio"

    def draw(self, context):
        layout = self.layout
        s_props = context.scene.openstudio

        # SDK status badge
        row = layout.row()
        if sdk.is_available():
            row.label(text=f"SDK v{sdk.get_version()}", icon="CHECKMARK")
        else:
            row.label(text="SDK Not Installed", icon="ERROR")

        col = layout.column(align=True)
        col.operator("openstudio.import_osm", icon="IMPORT")
        col.operator("openstudio.export_osm", icon="EXPORT")

        box = layout.box()
        box.prop(s_props, "building_name")
        box.prop(s_props, "site_name")
        box.prop(s_props, "north_axis")
        box.prop(s_props, "tolerance")

        if s_props.last_status:
            layout.label(text=s_props.last_status, icon="INFO")


class OS_PT_RenderAndToolsPanel(bpy.types.Panel):
    bl_label = "Tools & Render By"
    bl_idname = "OS_PT_render_tools_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "OpenStudio"
    bl_parent_id = "OS_PT_main_panel"

    def draw(self, context):
        layout = self.layout
        s_props = context.scene.openstudio

        box = layout.box()
        box.label(text="Viewport Coloring", icon="MATERIAL")
        box.prop(s_props, "render_mode", text="")
        box.operator("openstudio.apply_render_mode", icon="SHADING_SOLID")

        box = layout.box()
        box.label(text="Authoring", icon="MESH_CUBE")
        col = box.column(align=True)
        col.operator("openstudio.create_space_from_mesh", icon="ADD")
        col.operator("openstudio.tag_subsurface", icon="MOD_BOOLEAN")
        col.operator("openstudio.tag_shading", icon="LIGHT_SUN")
        col.operator("openstudio.flip_normals", icon="NORMALS_FACE")

        box = layout.box()
        box.label(text="Geometry QA", icon="CHECKBOX_HLT")
        col = box.column(align=True)
        col.operator("openstudio.validate_geometry", icon="VIEWZOOM")
        col.operator("openstudio.match_surfaces", icon="SNAP_ON")
        col.operator("openstudio.intersect_match_sdk", icon="MOD_REMESH")


class OS_PT_InspectorPanel(bpy.types.Panel):
    bl_label = "Active Object Inspector"
    bl_idname = "OS_PT_inspector_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "OpenStudio"
    bl_parent_id = "OS_PT_main_panel"

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        if obj is None:
            layout.label(text="No active object selected.")
            return

        p = obj.openstudio
        layout.prop(p, "role")
        if p.role == "NONE":
            return

        layout.prop(p, "os_name")
        if p.os_handle:
            layout.label(text=f"Handle: {p.os_handle[:14]}...", icon="LINKED")

        if p.role == "SPACE":
            layout.prop(p, "thermal_zone")
            layout.prop(p, "building_story")
            layout.prop(p, "space_type")
            layout.prop(p, "construction_set")
            layout.prop(p, "floor_multiplier")
            layout.prop(p, "part_of_total_floor_area")
        elif p.role == "SURFACE":
            layout.prop(p, "space_name")
            layout.prop(p, "surface_type")
            layout.prop(p, "boundary_condition")
            layout.prop(p, "construction_name")
            row = layout.row(align=True)
            row.prop(p, "sun_exposure")
            row.prop(p, "wind_exposure")
            layout.prop(p, "thermal_zone")
            layout.prop(p, "building_story")
            layout.prop(p, "space_type")
        elif p.role == "SUB_SURFACE":
            layout.prop(p, "sub_surface_type")
            layout.prop(p, "construction_name")
            layout.prop(p, "space_name")
        elif p.role == "SHADING_SURFACE":
            layout.prop(p, "shading_type")
            if p.shading_type == "Space":
                layout.prop(p, "space_name")


class OS_PT_SimulationPanel(bpy.types.Panel):
    bl_label = "Simulation (CLI)"
    bl_idname = "OS_PT_simulation_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "OpenStudio"
    bl_parent_id = "OS_PT_main_panel"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        s_props = context.scene.openstudio
        layout.prop(s_props, "osm_filepath")
        layout.prop(s_props, "epw_filepath")
        layout.operator("openstudio.run_cli", icon="PLAY")


def menu_func_import(self, context):
    self.layout.operator("openstudio.import_osm", text="OpenStudio Model (.osm)")


def menu_func_export(self, context):
    self.layout.operator("openstudio.export_osm", text="OpenStudio Model (.osm)")


_CLASSES = (
    OS_PT_MainPanel,
    OS_PT_RenderAndToolsPanel,
    OS_PT_InspectorPanel,
    OS_PT_SimulationPanel,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.TOPBAR_MT_file_import.append(menu_func_import)
    bpy.types.TOPBAR_MT_file_export.append(menu_func_export)


def unregister():
    bpy.types.TOPBAR_MT_file_export.remove(menu_func_export)
    bpy.types.TOPBAR_MT_file_import.remove(menu_func_import)
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
