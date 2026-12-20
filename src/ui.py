"""N-panel UI and File Import/Export menu entries for OpenStudio for Blender."""

import bpy
from mathutils import Vector

from .core import inspect, sdk
from .core import space_mesh as sm


def _length(context, value: float) -> str:
    system = context.scene.unit_settings.system
    if system in ("NONE", "METRIC"):
        return f"{value:.2f} m"
    try:
        return bpy.utils.units.to_string(system, "LENGTH", value, precision=2)
    except Exception:
        return f"{value:.2f} m"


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
        col.operator("openstudio.open_in_openstudio", icon="WINDOW")

        box = layout.box()
        box.prop(s_props, "building_name")
        box.prop_search(s_props, "building_space_type", s_props, "space_types", text="Space Type")
        box.prop_search(s_props, "building_construction_set", s_props, "construction_sets", text="Construction Set")
        box.prop(s_props, "site_name")
        box.prop(s_props, "tolerance")
        box.prop(s_props, "ground_level")

        if s_props.osm_filepath:
            box = layout.box()
            box.label(text="Linked model (export updates it in place):", icon="LINKED")
            box.label(text=bpy.path.basename(s_props.osm_filepath))
        else:
            layout.label(text="No linked .osm: export creates a new model", icon="FILE_NEW")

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
        box.label(text="Create Spaces", icon="MESH_CUBE")
        col = box.column(align=True)
        col.operator("openstudio.faces_from_plan", icon="MOD_TRIANGULATE")
        col.operator("openstudio.spaces_from_diagram", icon="MOD_SOLIDIFY")
        col.operator("openstudio.create_space_from_mesh", icon="ADD")

        box = layout.box()
        box.label(text="Windows, Doors & Shading", icon="MOD_BOOLEAN")
        col = box.column(align=True)
        col.operator("openstudio.add_windows_wwr", icon="MESH_GRID")
        col.operator("openstudio.draw_window", icon="GREASEPENCIL")
        col.operator("openstudio.tag_subsurface", icon="MESH_PLANE")
        col.operator("openstudio.tag_shading", icon="LIGHT_SUN")

        box = layout.box()
        box.label(text="Space Attributes", icon="PROPERTIES")
        col = box.column(align=True)
        col.operator("openstudio.set_space_attributes", icon="PRESET")
        row = col.row(align=True)
        row.operator("openstudio.assign_standard_space_type", icon="ASSET_MANAGER")
        row.operator("openstudio.assign_standard_construction_set", icon="MOD_BUILD")
        col.operator("openstudio.zone_per_space", icon="OUTLINER_COLLECTION")
        row = col.row(align=True)
        for kind, label in (("thermal_zones", "Zone"), ("building_stories", "Story"), ("space_types", "Space Type")):
            op = row.operator("openstudio.new_registry_item", text=f"New {label}")
            op.kind = kind

        box = layout.box()
        box.label(text="Geometry QA", icon="CHECKBOX_HLT")
        col = box.column(align=True)
        col.operator("openstudio.surface_search", icon="VIEWZOOM")
        col.operator("openstudio.match_surfaces", icon="SNAP_ON")
        col.operator("openstudio.select_matched", icon="LINKED")
        col.operator("openstudio.intersect_match_sdk", icon="MOD_REMESH")
        col.operator("openstudio.flip_normals", icon="NORMALS_FACE")


def _draw_space_attributes(layout, p, sp):
    layout.prop_search(p, "thermal_zone", sp, "thermal_zones")
    layout.prop_search(p, "building_story", sp, "building_stories")
    layout.prop_search(p, "space_type", sp, "space_types")
    layout.prop_search(p, "construction_set", sp, "construction_sets")
    layout.prop(p, "floor_multiplier")
    layout.prop(p, "part_of_total_floor_area")


def _draw_active_face(layout, context, obj):
    import bmesh

    from .core import geometry as geom

    bm = bmesh.from_edit_mesh(obj.data)
    face = bm.faces.active
    selected = sum(1 for f in bm.faces if f.select)
    box = layout.box()
    box.label(text=f"Faces: {selected} selected", icon="FACESEL")
    if face is not None:
        sid_l = bm.faces.layers.int.get(sm.ATTR_SID)
        type_l = bm.faces.layers.int.get(sm.ATTR_TYPE)
        bc_l = bm.faces.layers.int.get(sm.ATTR_BC)
        sid = face[sid_l] if sid_l else 0
        rec = sm.records_by_sid(obj).get(sid)
        pts = [tuple(obj.matrix_world @ v.co) for v in face.verts]
        t_val = face[type_l] if type_l else 0
        st = sm.effective_type(t_val, pts)
        sp = context.scene.openstudio
        bc = sm.effective_bc(face[bc_l] if bc_l else 0, st, pts, sp.ground_level, sp.tolerance)
        col = box.column(align=True)
        col.label(text=f"Active: {rec.name if rec and rec.name else '(new surface)'}")
        col.label(text=f"Type: {st}" + (" (auto)" if t_val == 0 else ""))
        col.label(text=f"Boundary: {bc}" + (" (auto)" if not (bc_l and face[bc_l]) else ""))
        if bc == "Surface":
            from .core import matching

            try:
                partner = matching.describe(context.scene, obj, face.index)
            except Exception:
                partner = ""
            col.label(text=f"Matched to: {partner}" if partner else "Not matched to any surface", icon="LINKED" if partner else "ERROR")
        if rec and rec.construction:
            col.label(text=f"Construction: {rec.construction}")
            col.label(text="Set on this surface", icon="BLANK1")
        else:
            from .core import constructions

            first, second = constructions.describe(context.scene, obj, constructions.key_for_surface(st, bc))
            col.label(text=first)
            col.label(text=second, icon="BLANK1")
        col.label(text=f"Area: {geom.polygon_area(pts):.2f} m²")
    col = box.column(align=True)
    col.operator_menu_enum("openstudio.set_face_type", "surface_type", text="Set Surface Type")
    col.operator_menu_enum("openstudio.set_face_boundary", "boundary", text="Set Boundary Condition")
    col.operator("openstudio.set_face_construction")
    col.operator("openstudio.select_matched", icon="LINKED")
    col.operator("openstudio.flip_normals", text="Flip Selected Faces")


class OS_PT_InspectorPanel(bpy.types.Panel):
    bl_label = "Inspector"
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
        sp = context.scene.openstudio
        layout.prop(p, "role")
        if p.role == "NONE":
            return
        layout.prop(p, "os_name")
        if p.os_handle:
            layout.label(text=f"Handle: {p.os_handle[:14]}...", icon="LINKED")

        if p.role == "SPACE":
            if obj.type == "MESH" and obj.mode == "EDIT":
                _draw_active_face(layout, context, obj)
            else:
                if obj.type == "MESH":
                    layout.label(text=f"{len(obj.data.polygons)} surfaces (Tab to edit faces)", icon="MESH_DATA")
                    zs = [(obj.matrix_world @ Vector(c)).z for c in obj.bound_box]
                    layout.label(text=f"Height: {_length(context, max(zs) - min(zs))}, floor at {_length(context, min(zs))}",
                                 icon="EMPTY_SINGLE_ARROW")
                _draw_space_attributes(layout, p, sp)
        elif p.role == "SURFACE":
            layout.label(text="Legacy v0.2 surface object.", icon="ERROR")
            layout.label(text="Join a space's surfaces and use New Space from Mesh.")
        elif p.role == "SUB_SURFACE":
            layout.prop(p, "sub_surface_type")
            layout.prop_search(p, "construction_name", sp, "constructions")
            if not p.construction_name:
                from .core import constructions, materials

                first, second = constructions.describe(
                    context.scene, materials.space_of(obj, context.scene),
                    constructions.key_for_sub_surface(p.sub_surface_type, "Outdoors"),
                )
                box = layout.box().column(align=True)
                box.label(text=first.replace("Construction: ", "Inherits: "))
                box.label(text=second)
            layout.label(text=f"Space: {p.space_name or '(found on export)'}")
        elif p.role in {"SHADING_SURFACE", "SHADING_GROUP"}:
            layout.prop(p, "shading_type")
            if p.shading_type == "Space":
                layout.prop(p, "space_name")
            if p.role == "SHADING_SURFACE":
                layout.prop_search(p, "construction_name", sp, "constructions")
        elif p.role in {"INTERIOR_PARTITION", "INTERIOR_PARTITION_GROUP"}:
            layout.prop(p, "space_name")
            if p.role == "INTERIOR_PARTITION":
                layout.prop_search(p, "construction_name", sp, "constructions")


class OS_PT_RenderPanel(bpy.types.Panel):
    bl_label = "Render By & Show"
    bl_idname = "OS_PT_render_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "OpenStudio"
    bl_parent_id = "OS_PT_main_panel"

    def draw(self, context):
        layout = self.layout
        sp = context.scene.openstudio
        row = layout.row(align=True)
        row.prop(sp, "render_mode", text="")
        row.operator("openstudio.apply_render_mode", icon="FILE_REFRESH", text="")

        if len(sp.legend):
            col = layout.column(align=True)
            for item in sp.legend:
                r = col.row(align=True)
                sw = r.row()
                sw.ui_units_x = 1.5
                sw.prop(item, "color", text="")
                r.label(text=item.name)
                r.label(text=str(item.count))
            layout.operator("openstudio.reset_colors", icon="LOOP_BACK")

        box = layout.box()
        box.label(text="Show", icon="HIDE_OFF")
        grid = box.grid_flow(columns=2, align=True)
        grid.prop(sp, "show_spaces")
        grid.prop(sp, "show_sub_surfaces")
        grid.prop(sp, "show_shading")
        grid.prop(sp, "show_partitions")
        box.label(text="Surfaces:")
        grid = box.grid_flow(columns=3, align=True)
        for prop in ("show_roofs", "show_ceilings", "show_floors", "show_ext_walls", "show_int_walls"):
            grid.prop(sp, prop, toggle=True)
        box.prop_search(sp, "story_filter", sp, "building_stories", text="Only Story")
        row = box.row(align=True)
        row.operator("openstudio.isolate_spaces", icon="SELECT_SET")
        row.operator("openstudio.show_all", icon="HIDE_OFF")
        if sp.isolated_spaces:
            n = len(sp.isolated_spaces.split("\n"))
            box.label(text=f"Isolated: {n} space(s)", icon="FILTER")

        box = layout.box()
        box.label(text="View", icon="VIEW3D")
        shading = getattr(context.space_data, "shading", None)
        if shading is not None:
            row = box.row(align=True)
            if shading.type == "WIREFRAME":
                row.prop(shading, "show_xray_wireframe", text="X-Ray (Alt+Z)", toggle=True)
                row.prop(shading, "xray_alpha_wireframe", text="Alpha")
            else:
                row.prop(shading, "show_xray", text="X-Ray (Alt+Z)", toggle=True)
                row.prop(shading, "xray_alpha", text="Alpha")
        box.prop(sp, "edit_context", text="Editing a Space")
        box.prop(sp, "draw_windows_on_top")


class OS_UL_Issues(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        icon = "ERROR" if item.severity == "ERROR" else "INFO"
        row = layout.row(align=True)
        row.label(text=item.object_name, icon=icon)
        row.label(text=item.name)


class OS_PT_ValidationPanel(bpy.types.Panel):
    bl_label = "Validation"
    bl_idname = "OS_PT_validation_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "OpenStudio"
    bl_parent_id = "OS_PT_main_panel"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        sp = context.scene.openstudio
        layout.operator("openstudio.validate_geometry", icon="CHECKMARK")
        if len(sp.issues):
            layout.template_list("OS_UL_Issues", "", sp, "issues", sp, "active_issue", rows=4)
            layout.label(text="Click an issue to select its object / face.", icon="RESTRICT_SELECT_OFF")
        elif sp.last_status.startswith("Validation passed"):
            layout.label(text="No issues.", icon="CHECKMARK")


class OS_PT_SummaryPanel(bpy.types.Panel):
    bl_label = "Model Summary"
    bl_idname = "OS_PT_summary_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "OpenStudio"
    bl_parent_id = "OS_PT_main_panel"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        layout.operator("openstudio.refresh_summary", icon="FILE_REFRESH")
        data = inspect.cached_summary(scene)
        if not data:
            return

        def area(v):
            return inspect.fmt(scene, "AREA", v)

        col = layout.column(align=True)
        col.label(text=f"Spaces: {data['spaces']}   Zones: {data['zones']}")
        col.label(text=f"Floor area: {area(data['floor_area'])}")
        col.label(text=f"Volume: {inspect.fmt(scene, 'VOLUME', data['volume'])}")
        if data["open_spaces"]:
            col.label(text=f"{data['open_spaces']} space(s) not closed (volume skipped)", icon="ERROR")
        col.label(text=f"Exterior walls: {area(data['ext_wall_area'])}")
        col.label(text=f"Windows: {area(data['window_area'])}   WWR {data['wwr_total'] * 100:.1f}%")
        col.label(text=f"Roof: {area(data['roof_area'])}   Skylights {data['skylight_ratio'] * 100:.1f}%")

        box = layout.box()
        box.label(text="Window-to-wall ratio by facade")
        grid = box.grid_flow(columns=3, align=True)
        for o in ("North", "East", "South", "West"):
            grid.label(text=o)
            grid.label(text=area(data["ext_wall"][o]))
            grid.label(text=f"{data['wwr'][o] * 100:.1f}%")

        if data["stories"]:
            box = layout.box()
            box.label(text="Floor area by story")
            for name, a in sorted(data["stories"].items()):
                row = box.row()
                row.label(text=name)
                row.label(text=area(a))


class OS_PT_SitePanel(bpy.types.Panel):
    bl_label = "Site & North"
    bl_idname = "OS_PT_site_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "OpenStudio"
    bl_parent_id = "OS_PT_main_panel"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        sp = context.scene.openstudio
        col = layout.column(align=True)
        col.prop(sp, "latitude")
        col.prop(sp, "longitude")
        col.prop(sp, "time_zone")
        col.prop(sp, "elevation")
        layout.prop(sp, "epw_filepath")
        layout.operator("openstudio.site_from_epw", icon="WORLD")
        layout.prop(sp, "north_axis")
        row = layout.row(align=True)
        row.prop(sp, "show_north_arrow")
        sub = row.row()
        sub.enabled = sp.show_north_arrow
        sub.prop(sp, "north_arrow_size", text="")


def menu_func_import(self, context):
    self.layout.operator("openstudio.import_osm", text="OpenStudio Model (.osm)")


def menu_func_export(self, context):
    self.layout.operator("openstudio.export_osm", text="OpenStudio Model (.osm)")


_CLASSES = (
    OS_PT_MainPanel,
    OS_PT_RenderAndToolsPanel,
    OS_PT_InspectorPanel,
    OS_PT_RenderPanel,
    OS_UL_Issues,
    OS_PT_ValidationPanel,
    OS_PT_SummaryPanel,
    OS_PT_SitePanel,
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
