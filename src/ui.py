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


def _chars_per_line(indent: int = 6) -> int:
    """Characters that fit across the sidebar, at the current width and UI scale."""
    region = getattr(bpy.context, "region", None)
    scale = bpy.context.preferences.system.ui_scale or 1.0
    width = region.width if region is not None and region.width > 1 else 300
    return max(16, int(width / (7.5 * scale)) - indent)


def _wrap(layout, text: str, icon: str = "NONE", width: int = 0) -> None:
    """Label that wraps instead of being cut off in a narrow sidebar."""
    import textwrap

    lines = textwrap.wrap(text, width or _chars_per_line()) or [""]
    col = layout.column(align=True)
    for i, line in enumerate(lines):
        col.label(text=line, icon=icon if i == 0 else ("BLANK1" if icon != "NONE" else "NONE"))


def _prop(layout, data, prop, **kw):
    """layout.prop, without ``placeholder`` on Blender versions that lack it."""
    try:
        layout.prop(data, prop, **kw)
    except TypeError:
        kw.pop("placeholder", None)
        layout.prop(data, prop, **kw)


class _Sub:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "OpenStudio"
    bl_parent_id = "OS_PT_main_panel"


class OS_PT_MainPanel(bpy.types.Panel):
    bl_label = "OpenStudio Model"
    bl_idname = "OS_PT_main_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "OpenStudio"

    def draw(self, context):
        layout = self.layout
        s_props = context.scene.openstudio

        if sdk.is_available():
            layout.label(text=f"OpenStudio SDK {sdk.get_version()}", icon="CHECKMARK")
        else:
            box = layout.box()
            box.label(text="OpenStudio SDK could not be loaded", icon="ERROR")
            _wrap(box, "Modelling works without it; import, export, Intersect & Match and WWR need it. "
                       "Details in Edit > Preferences > Add-ons > OpenStudio for Blender.")
            box.operator("openstudio.recheck_sdk", icon="FILE_REFRESH")

        row = layout.row(align=True)
        row.operator("openstudio.import_osm", text="Import", icon="IMPORT")
        row.operator("openstudio.export_osm", text="Export", icon="EXPORT")
        layout.operator("openstudio.open_in_openstudio", icon="WINDOW")
        if s_props.osm_filepath:
            layout.label(text=bpy.path.basename(s_props.osm_filepath), icon="LINKED")
        if not any(o.openstudio.role == "SPACE" for o in context.scene.objects):
            _wrap(layout, "New model: set the building up in step 1, then create spaces in step 2. "
                          "Or import an existing .osm.", icon="INFO")
        _draw_steps(layout, context)


_STEPS = (
    ("step_building", "_draw_step_building", "HOME"),
    ("step_create", "_draw_step_create", "MESH_CUBE"),
    ("step_attributes", "_draw_step_attributes", "PRESET"),
    ("step_windows", "_draw_step_windows", "MESH_GRID"),
    ("step_check", "_draw_step_check", "CHECKMARK"),
    ("step_thermostats", "_draw_step_thermostats", "TEMP"),
)


def _draw_steps(layout, context) -> None:
    """The workflow steps, as sections of which only one is open at a time."""
    ui = getattr(context.window_manager, "openstudio_ui", None)
    for prop, fn, icon in _STEPS:
        draw = globals()[fn]
        if ui is None or not hasattr(layout, "panel_prop"):  # Blender before 4.1: all open
            box = layout.box()
            box.label(text=ui.bl_rna.properties[prop].name if ui is not None else prop, icon=icon)
            draw(box, context)
            continue
        header, body = layout.panel_prop(ui, prop)
        header.label(text=ui.bl_rna.properties[prop].name, icon=icon)
        if body is not None:
            draw(body, context)


def _draw_step_building(layout, context):
    sp = context.scene.openstudio
    layout.use_property_split = True
    layout.use_property_decorate = False
    col = layout.column(align=True)
    col.prop(sp, "building_name", text="Building")
    col.prop(sp, "site_name", text="Site")
    col = layout.column(align=True)
    col.prop(sp, "north_axis", text="North Axis")
    col.prop(sp, "show_north_arrow", text="Show North Arrow")
    if sp.show_north_arrow:
        col.prop(sp, "north_arrow_size", text="Arrow Length")

    layout.label(text="Location", icon="WORLD")
    layout.prop(sp, "epw_filepath", text="Weather File")
    layout.operator("openstudio.site_from_epw", icon="WORLD")
    col = layout.column(align=True)
    col.prop(sp, "latitude")
    col.prop(sp, "longitude")
    col.prop(sp, "time_zone")
    col.prop(sp, "elevation")

    layout.label(text="Defaults for every space", icon="HOME")
    _draw_building_default(layout, sp, "building_space_type", "Space Type",
                           "openstudio.assign_standard_space_type", "ASSET_MANAGER")
    _draw_building_default(layout, sp, "building_construction_set", "Construction Set",
                           "openstudio.assign_standard_construction_set", "MOD_BUILD")

    layout.label(text="Geometry", icon="MESH_GRID")
    layout.prop(sp, "ground_level")
    layout.prop(sp, "tolerance")


def _draw_building_default(layout, sp, prop: str, label: str, op_id: str, icon: str) -> None:
    """A building default: its value, and a button to pick it from NECB / ASHRAE."""
    value = getattr(sp, prop)
    registry = "space_types" if prop == "building_space_type" else "construction_sets"
    col = layout.column(align=True)
    if len(getattr(sp, registry)):  # the model's own items (imported or assigned before)
        col.prop_search(sp, prop, sp, registry, text=label)
    elif value:
        _wrap(col, f"{label}: {value}")
    else:
        col.label(text=f"{label}: none")
    row = col.row(align=True)
    op = row.operator(op_id, text=f"Choose Standard {label}…" if not value else "Change…", icon=icon)
    if op_id.endswith("space_type"):
        op.for_building = True
    if value:
        row.operator("openstudio.clear_building_default", text="", icon="X").prop = prop


def _draw_step_create(layout, context):
    col = layout.column(align=True)
    col.operator("openstudio.faces_from_plan", icon="MOD_TRIANGULATE")
    col.operator("openstudio.spaces_from_diagram", icon="MOD_SOLIDIFY")
    col.operator("openstudio.create_space_from_mesh", icon="ADD")
    _wrap(layout, "Copy a floor: select its spaces, Shift+D, Z, type the floor height, Enter. "
                  "Then Match Surfaces (step 5).", icon="DUPLICATE")


def _draw_step_thermostats(layout, context):
    from .core import thermostats

    scene = context.scene
    have, zones = thermostats.status(scene)
    if zones:
        box = layout.box().column(align=True)
        if have == zones:
            box.label(text=f"Thermostats: all {zones} zones", icon="CHECKMARK")
        else:
            box.label(text=f"{zones - have} of {zones} zones have no thermostat", icon="INFO")
        used = {}
        for zone in thermostats.zone_spaces(scene):
            name = thermostats.get(scene, zone)
            if name:
                used[name] = used.get(name, 0) + 1
        for name, n in sorted(used.items())[:6]:
            box.label(text=f"{n} × {name.split(' - ', 1)[-1]}", icon="BLANK1")
            detail = thermostats.describe(name)
            if detail:
                box.label(text=detail, icon="BLANK1")
        if len(used) > 6:
            box.label(text=f"… and {len(used) - 6} more", icon="BLANK1")
    layout.operator("openstudio.apply_standard_thermostats", icon="TEMP")
    _wrap(layout, "Each zone gets the heating and cooling setpoint schedules of its spaces' "
                  "standard space type. Do this last, when zones and space types are final.")


def _draw_zone_status(layout, context) -> None:
    """How many spaces have a thermal zone, and a way to see them."""
    spaces = [o for o in context.scene.objects if sm.is_space_mesh(o)]
    if not spaces:
        return
    zoned = [o for o in spaces if o.openstudio.thermal_zone]
    zones = len({o.openstudio.thermal_zone for o in zoned})
    box = layout.box().column(align=True)
    if len(zoned) == len(spaces):
        box.label(text=f"Thermal zones: {zones} for {len(spaces)} spaces", icon="CHECKMARK")
    else:
        box.label(text=f"{len(spaces) - len(zoned)} of {len(spaces)} spaces have no zone", icon="ERROR")
        _wrap(box, "They are not simulated. Use New Thermal Zone per Space.")
    if context.scene.openstudio.render_mode != "THERMAL_ZONE":
        op = box.operator("openstudio.apply_render_mode", text="Show Zones in Colour", icon="COLOR")
        op.mode = "THERMAL_ZONE"


def _draw_step_attributes(layout, context):
    n = len([o for o in context.selected_objects if o.openstudio.role == "SPACE"])
    layout.label(text=f"{n} space(s) selected" if n else "Select spaces in Object Mode first",
                 icon="RESTRICT_SELECT_OFF" if n else "INFO")
    _draw_zone_status(layout, context)
    col = layout.column(align=True)
    col.operator("openstudio.assign_standard_space_type", icon="ASSET_MANAGER")
    col.operator("openstudio.assign_standard_construction_set", icon="MOD_BUILD")
    col.operator("openstudio.set_space_attributes", icon="PRESET")
    col.operator("openstudio.zone_per_space", icon="OUTLINER_COLLECTION")
    col.operator("openstudio.stories_by_height", icon="SORTSIZE")
    row = col.row(align=True)
    for kind, label in (("thermal_zones", "Zone"), ("building_stories", "Story"), ("space_types", "Space Type")):
        op = row.operator("openstudio.new_registry_item", text=f"New {label}")
        op.kind = kind


def _draw_step_windows(layout, context):
    col = layout.column(align=True)
    col.operator("openstudio.add_windows_wwr", icon="MESH_GRID")
    col.operator("openstudio.draw_window", icon="GREASEPENCIL")
    col.operator("openstudio.tag_subsurface", icon="MESH_PLANE")
    col.operator("openstudio.tag_shading", icon="LIGHT_SUN")


class OS_UL_Issues(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        icon = "ERROR" if item.severity == "ERROR" else "INFO"
        row = layout.row(align=True)
        row.label(text=item.object_name, icon=icon)
        row.label(text=item.name)


def _draw_step_check(layout, context):
    sp = context.scene.openstudio
    col = layout.column(align=True)
    col.operator("openstudio.match_surfaces", icon="SNAP_ON")
    col.operator("openstudio.intersect_match_sdk", icon="MOD_REMESH")
    col.operator("openstudio.validate_geometry", icon="CHECKMARK")
    _wrap(layout, "Match Surfaces pairs identical shared faces. Intersect & Match also "
                  "splits faces that only partly overlap; Match Surfaces says when you need it.",
          icon="QUESTION")
    if len(sp.issues):
        layout.template_list("OS_UL_Issues", "", sp, "issues", sp, "active_issue", rows=4)
        if 0 <= sp.active_issue < len(sp.issues):
            item = sp.issues[sp.active_issue]
            _wrap(layout.box(), f"{item.object_name}: {item.name}")
        layout.label(text="Click an issue to select its face.", icon="RESTRICT_SELECT_OFF")
    elif sp.last_status.startswith("Validation passed") or sp.last_status.startswith("All OpenStudio surfaces passed"):
        layout.label(text="No issues at the last check.", icon="CHECKMARK")
    layout.label(text="Find", icon="VIEWZOOM")
    col = layout.column(align=True)
    col.operator("openstudio.find_surface", icon="SORTALPHA")
    col.operator("openstudio.surface_search", icon="VIEWZOOM")
    col.operator("openstudio.select_matched", icon="LINKED")
    col.operator("openstudio.flip_normals", icon="NORMALS_FACE")


def _draw_space_attributes(layout, p, sp):
    col = layout.column(align=True)
    col.use_property_split = True
    col.use_property_decorate = False
    col.prop_search(p, "thermal_zone", sp, "thermal_zones", text="Zone")
    col.prop_search(p, "building_story", sp, "building_stories", text="Story")
    col.prop_search(p, "space_type", sp, "space_types", text="Space Type")
    col.prop_search(p, "construction_set", sp, "construction_sets", text="Constr. Set")
    col.prop(p, "floor_multiplier", text="Multiplier")
    col.prop(p, "part_of_total_floor_area", text="In Floor Area")
    item = sp.zone_thermostats.get(p.thermal_zone) if p.thermal_zone else None
    if item and item.thermostat:
        from .core import thermostats

        _wrap(layout, f"Zone thermostat: {item.thermostat.split(' - ', 1)[-1]}", icon="TEMP")
        detail = thermostats.describe(item.thermostat)
        if detail:
            layout.label(text=detail, icon="BLANK1")


def _sub_surfaces_on(scene, space, face_pts):
    """Windows, doors and skylights lying on a face of ``space`` (world points)."""
    from .core import geometry as geom
    from .core import materials, osm_io

    tol = max(scene.openstudio.tolerance, 1e-3)
    out = []
    for o in scene.objects:
        if o.type != "MESH" or o.openstudio.role != "SUB_SURFACE":
            continue
        if materials.space_of(o, scene) is not space:
            continue
        pts = [tuple(v) for v in osm_io.object_world_points(o)]
        if len(pts) >= 3 and geom.find_parent_face(pts, [face_pts], tol)[0] == 0:
            out.append(o)
    return sorted(out, key=lambda o: o.openstudio.os_name or o.name)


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
        if rec is not None:
            box.prop(rec, "name", text="Name")
        else:
            box.label(text="New face: run Validate or export to name it", icon="INFO")
        col = box.column(align=True)
        col.label(text=f"Type: {st}" + (" (auto)" if t_val == 0 else ""))
        col.label(text=f"Boundary: {bc}" + (" (auto)" if not (bc_l and face[bc_l]) else ""))
        if bc == "Surface":
            from .core import matching

            try:
                labels = matching.partner_labels(context.scene, obj, face.index)
            except Exception:
                labels = None
            if labels:
                col.label(text="Matched to:", icon="LINKED")
                col.label(text=labels[0], icon="BLANK1")
                col.label(text=f"in {labels[1]}", icon="BLANK1")
            else:
                col.label(text="Not matched to any surface", icon="ERROR")
        if rec and rec.construction:
            _wrap(col, f"Construction: {rec.construction}")
        else:
            from .core import constructions

            first, second = constructions.describe(context.scene, obj, constructions.key_for_surface(st, bc))
            _wrap(col, first)
            if first == "Construction: none":
                _wrap(col, second, icon="ERROR")
        col.label(text=f"Area: {geom.polygon_area(pts):.2f} m²")
        subs = _sub_surfaces_on(context.scene, obj, pts)
        if subs:
            sub_col = box.column(align=True)
            sub_col.label(text=f"On this surface ({len(subs)}):")
            for sub in subs[:8]:
                row = sub_col.row(align=True)
                op = row.operator("openstudio.select_object", text=sub.openstudio.os_name or sub.name,
                                  icon="RESTRICT_SELECT_OFF")
                op.name = sub.name
            if len(subs) > 8:
                sub_col.label(text=f"... and {len(subs) - 8} more")
    col = box.column(align=True)
    col.operator_menu_enum("openstudio.set_face_type", "surface_type", text="Set Surface Type")
    col.operator_menu_enum("openstudio.set_face_boundary", "boundary", text="Set Boundary Condition")
    col.operator("openstudio.set_face_construction")
    col.operator("openstudio.select_matched", icon="LINKED")
    col.operator("openstudio.flip_normals", text="Flip Selected Faces")


class OS_PT_InspectorPanel(_Sub, bpy.types.Panel):
    bl_label = "Inspector"
    bl_idname = "OS_PT_inspector_panel"

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        if obj is None:
            layout.label(text="No active object selected.")
            return

        p = obj.openstudio
        sp = context.scene.openstudio
        if p.role == "NONE":
            layout.label(text=f"{obj.name}: not part of the model", icon="INFO")
            _wrap(layout, "Use step 2 to turn it into a space, or step 4 to tag it as a window or shading.")
            layout.prop(p, "role", text="Type")
            return
        row = layout.row(align=True)
        row.prop(p, "role", text="")
        _prop(row, p, "os_name", text="", placeholder=obj.name)
        n_spaces = sum(1 for o in context.selected_objects if o.openstudio.role == "SPACE")
        if n_spaces > 1 and obj.mode != "EDIT":
            layout.label(text=f"{n_spaces} spaces selected; shown: {p.os_name or obj.name}", icon="INFO")
            layout.operator("openstudio.set_space_attributes", text="Set Attributes for All", icon="PRESET")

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
            if p.construction_name:
                first = f"Construction: {p.construction_name}"
            else:
                from .core import constructions, materials

                first, second = constructions.describe(
                    context.scene, materials.space_of(obj, context.scene),
                    constructions.key_for_sub_surface(p.sub_surface_type, "Outdoors"),
                )
            _wrap(layout, first)
            if first == "Construction: none":
                _wrap(layout, second, icon="ERROR")
            layout.prop_search(p, "construction_name", sp, "constructions", text="Change")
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


LEGEND_ROWS = 8


def _legend_row(row, item) -> None:
    sw = row.row()
    sw.ui_units_x = 1.5
    sw.prop(item, "color", text="")
    row.label(text=item.name)
    row.label(text=str(item.count))


class OS_UL_Legend(bpy.types.UIList):
    """Scrollable legend for Render By modes with many items."""

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        _legend_row(layout.row(align=True), item)


class OS_PT_RenderPanel(_Sub, bpy.types.Panel):
    bl_label = "Render By & Show"
    bl_idname = "OS_PT_render_panel"

    def draw(self, context):
        layout = self.layout
        sp = context.scene.openstudio
        row = layout.row(align=True)
        row.prop(sp, "render_mode", text="")
        row.operator("openstudio.apply_render_mode", icon="FILE_REFRESH", text="")

        ui = getattr(context.window_manager, "openstudio_ui", None)
        if len(sp.legend) > LEGEND_ROWS and ui is not None:
            # a long legend (one row per zone, space type...) scrolls instead of filling the sidebar
            layout.template_list("OS_UL_Legend", "", sp, "legend", ui, "legend_index", rows=LEGEND_ROWS)
        elif len(sp.legend):
            col = layout.column(align=True)
            for item in sp.legend:
                _legend_row(col.row(align=True), item)
        if len(sp.legend):
            layout.operator("openstudio.reset_colors", icon="LOOP_BACK")

        box = _section(layout, ui, "show_visibility", "Show / Hide", "HIDE_OFF", _visibility_summary(sp))
        if box is not None:
            _draw_visibility(box, sp)
        box = _section(layout, ui, "show_view", "View Options", "VIEW3D", "")
        if box is not None:
            _draw_view_options(box, context, sp)


def _visibility_summary(sp) -> str:
    """What is hidden right now, for the closed Show / Hide header."""
    off = [label for prop, label in (("show_roofs", "roofs"), ("show_ceilings", "ceilings"), ("show_floors", "floors"),
                                     ("show_ext_walls", "ext. walls"), ("show_int_walls", "int. walls"),
                                     ("show_spaces", "spaces"), ("show_sub_surfaces", "windows"),
                                     ("show_shading", "shading"), ("show_partitions", "partitions"))
           if not getattr(sp, prop)]
    parts = []
    if off:
        parts.append("hidden: " + ", ".join(off))
    if sp.story_filter:
        parts.append(f"only {sp.story_filter}")
    if sp.isolated_spaces:
        parts.append("isolated")
    return "; ".join(parts)


def _section(layout, ui, prop: str, title: str, icon: str, note: str):
    """A collapsible section (closed by default). Returns its body, or None when closed."""
    if ui is None or not hasattr(layout, "panel_prop"):
        box = layout.box()
        box.label(text=title, icon=icon)
        return box
    header, body = layout.panel_prop(ui, prop)
    row = header.row()
    row.label(text=title, icon=icon)
    if note and body is None:
        sub = row.row()
        sub.alert = True
        sub.label(text=note)
    return body


def _draw_visibility(box, sp) -> None:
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


def _draw_view_options(box, context, sp) -> None:
    shading = getattr(context.space_data, "shading", None)
    if shading is not None:
        row = box.row(align=True)
        if shading.type == "WIREFRAME":
            row.prop(shading, "show_xray_wireframe", text="X-Ray (Alt+Z)", toggle=True)
            row.prop(shading, "xray_alpha_wireframe", text="Alpha")
        else:
            row.prop(shading, "show_xray", text="X-Ray (Alt+Z)", toggle=True)
            row.prop(shading, "xray_alpha", text="Alpha")
    row = box.row()
    row.label(text="While Editing")
    row.prop(sp, "edit_context", text="")
    box.prop(sp, "draw_shared_once")
    box.prop(sp, "draw_windows_on_top")


class OS_PT_SummaryPanel(_Sub, bpy.types.Panel):
    bl_label = "Model Summary"
    bl_idname = "OS_PT_summary_panel"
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
        for o in ("North", "East", "South", "West"):
            row = box.row()
            row.label(text=o)
            row.label(text=area(data["ext_wall"][o]))
            row.label(text=f"{data['wwr'][o] * 100:.1f}%")

        if data["stories"]:
            box = layout.box()
            box.label(text="Floor area by story (lowest first)")
            for name in inspect.story_order(data):
                row = box.row()
                row.label(text=name)
                row.label(text=area(data["stories"][name]))
            box.operator("openstudio.stories_by_height", icon="SORTSIZE")


def menu_func_import(self, context):
    self.layout.operator("openstudio.import_osm", text="OpenStudio Model (.osm)")


def menu_func_export(self, context):
    self.layout.operator("openstudio.export_osm", text="OpenStudio Model (.osm)")


_CLASSES = (
    OS_PT_MainPanel,
    OS_UL_Issues,
    OS_UL_Legend,
    OS_PT_InspectorPanel,
    OS_PT_RenderPanel,
    OS_PT_SummaryPanel,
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
