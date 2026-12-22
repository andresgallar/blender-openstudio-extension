"""Blender PropertyGroups and scene/object properties for OpenStudio models."""

import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)

SURFACE_TYPE_ITEMS = [
    ("Wall", "Wall", "Vertical building envelope or interior wall"),
    ("Floor", "Floor", "Horizontal floor surface"),
    ("RoofCeiling", "Roof / Ceiling", "Roof or ceiling surface"),
]

BOUNDARY_CONDITION_ITEMS = [
    ("Outdoors", "Outdoors", "Exposed to exterior environment"),
    ("Ground", "Ground", "In contact with ground"),
    ("Surface", "Surface", "Adjacent to another interior surface"),
    ("Adiabatic", "Adiabatic", "Zero heat transfer boundary"),
    ("Foundation", "Foundation", "Connected to foundation"),
    ("OtherSideCoefficients", "Other Side Coefficients", "Custom boundary coefficients"),
    ("OtherSideConditionsModel", "Other Side Conditions Model", "Linked conditions model"),
]

SUB_SURFACE_TYPE_ITEMS = [
    ("FixedWindow", "Fixed Window", "Fixed window glazing"),
    ("OperableWindow", "Operable Window", "Operable window glazing"),
    ("Door", "Door", "Opaque exterior or interior door"),
    ("GlassDoor", "Glass Door", "Glazed door"),
    ("OverheadDoor", "Overhead Door", "Garage or overhead door"),
    ("Skylight", "Skylight", "Horizontal or sloped skylight"),
    ("TubularDaylightDome", "Tubular Daylight Dome", "TDD dome"),
    ("TubularDaylightDiffuser", "Tubular Daylight Diffuser", "TDD diffuser"),
]

RENDER_MODE_ITEMS = [
    ("SURFACE_TYPE", "Surface Type", "Color surfaces by Wall, Floor, Roof/Ceiling, Sub-Surface, Shading"),
    ("BOUNDARY_CONDITION", "Boundary Condition", "Color surfaces by Outdoors, Ground, Surface, Adiabatic"),
    ("THERMAL_ZONE", "Thermal Zone", "Color spaces by assigned Thermal Zone"),
    ("SPACE_TYPE", "Space Type", "Color spaces by assigned Space Type"),
    ("BUILDING_STORY", "Building Story", "Color spaces by assigned Building Story"),
    ("CONSTRUCTION", "Construction", "Color surfaces by explicitly assigned Construction"),
    ("NORMAL_ORIENTATION", "Face Orientation", "Highlight inward vs. outward facing surface normals"),
]

OBJECT_ROLE_ITEMS = [
    ("NONE", "None", "Not linked to an OpenStudio object"),
    ("SPACE", "Space", "OpenStudio Space: one mesh, each face is a Surface"),
    ("SURFACE", "Surface (legacy)", "Single-face Surface object from v0.2; convert with New Space from Mesh"),
    ("SUB_SURFACE", "Sub-Surface", "OpenStudio Window / Door / Skylight"),
    ("SHADING_GROUP", "Shading Group", "OpenStudio ShadingSurfaceGroup"),
    ("SHADING_SURFACE", "Shading Surface", "OpenStudio ShadingSurface"),
    ("INTERIOR_PARTITION", "Interior Partition", "OpenStudio InteriorPartitionSurface"),
    ("INTERIOR_PARTITION_GROUP", "Interior Partition Group", "OpenStudio InteriorPartitionSurfaceGroup"),
]


class OS_Preferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    extra_site_packages: StringProperty(
        name="Extra Python Site-Packages",
        description=(
            "Optional path to a virtualenv/site-packages folder containing "
            "the `openstudio` package (e.g. from OpenStudio 3.11.0)"
        ),
        subtype="DIR_PATH",
        default="",
    )
    openstudio_app_path: StringProperty(
        name="OpenStudio Application",
        description=(
            "Path to OpenStudioApp.exe (OpenStudio.app on macOS), used by Open in OpenStudio. "
            "Leave empty to find the newest installed version automatically"
        ),
        subtype="FILE_PATH",
        default="",
    )
    default_tolerance: FloatProperty(
        name="Geometry Tolerance (m)",
        description="Distance tolerance for planarity checks and surface matching",
        default=0.01,
        min=1e-6,
        max=0.5,
        precision=4,
    )
    keep_steps_open: BoolProperty(
        name="Keep Several Workflow Steps Open",
        description=(
            "In the OpenStudio sidebar, let several of the steps 1-6 stay open at once. "
            "Off: opening one step closes the others, so the sidebar stays short"
        ),
        default=False,
    )

    def draw(self, context):
        layout = self.layout
        layout.label(text="OpenStudio SDK & Application", icon="PREFERENCES")
        layout.prop(self, "extra_site_packages")
        layout.prop(self, "openstudio_app_path")
        layout.prop(self, "default_tolerance")
        layout.label(text="Sidebar", icon="MENU_PANEL")
        layout.prop(self, "keep_steps_open")

        from .core import sdk
        status_box = layout.box()
        status_box.operator("openstudio.recheck_sdk", icon="FILE_REFRESH")
        if sdk.is_available():
            status_box.label(
                text=f"OpenStudio SDK detected: v{sdk.get_version()}",
                icon="CHECKMARK",
            )
        else:
            status_box.label(
                text="OpenStudio SDK not found in Python path",
                icon="ERROR",
            )
            err = sdk.get_last_error()
            if err:
                status_box.label(text=f"Detail: {err}")
            status_box.label(
                text="Install `openstudio==3.11.0` in Blender's Python or set Extra Site-Packages above."
            )

        box = layout.box()
        box.label(text="OpenStudio for Blender is free and open source.", icon="FUND")
        box.label(text="Donations help keep it up to date with new Blender and OpenStudio versions.")
        op = box.operator("wm.url_open", text="Support Development (GitHub Sponsors)", icon="URL")
        op.url = SPONSOR_URL


SPONSOR_URL = "https://github.com/sponsors/andresgallar"


def _render_mode_update(self, context):
    from .core import materials

    materials.apply_render_mode(context, self.render_mode)


def _repaint_update(self, context):
    from .core import materials

    materials.apply_render_mode(context, self.render_mode)


def _live_color(self, context):
    from .core import materials

    materials.on_property_change(self, context)


def _legend_color(self, context):
    from .core import materials

    materials.on_legend_color_change(self, context)


def _filters_update(self, context):
    from .core import inspect

    inspect.apply_filters(context)


def _surface_filter_update(self, context):
    from .core import inspect, surface_filter

    surface_filter.refresh(context.scene)
    inspect.apply_filters(context)


def _edit_context_update(self, context):
    from .core import edit_context

    edit_context.sync(context)


def _issue_index_update(self, context):
    from .core import inspect

    inspect.select_issue(context, self.active_issue)


def _window_overlay_update(self, context):
    from .core import overlay, wall_openings, window_overlay

    wall_openings.rebuild(context.scene)
    window_overlay.mark_dirty()
    overlay.sync(context.scene)  # redraws the viewports


def _north_arrow_update(self, context):
    from .core import overlay

    overlay.sync(context.scene)


class OS_LegendItem(bpy.types.PropertyGroup):
    name: StringProperty(name="Key", default="")
    count: IntProperty(name="Faces", default=0)
    color: FloatVectorProperty(
        name="Colour", subtype="COLOR", size=4, min=0.0, max=1.0, default=(0.5, 0.5, 0.5, 1.0),
        update=_legend_color,
    )


class OS_ColorOverride(bpy.types.PropertyGroup):
    """User colour for one key of one render mode; name is 'MODE|key'."""

    name: StringProperty(name="Key", default="")
    color: FloatVectorProperty(name="Colour", subtype="COLOR", size=4, min=0.0, max=1.0)


class OS_Issue(bpy.types.PropertyGroup):
    """One validation finding; selecting it in the list selects the object/face."""

    name: StringProperty(name="Message", default="")
    object_name: StringProperty(name="Object", default="")
    face: IntProperty(name="Face", default=-1)
    severity: EnumProperty(
        name="Severity",
        items=[("ERROR", "Error", ""), ("WARNING", "Warning", "")],
        default="WARNING",
    )


class OS_NameItem(bpy.types.PropertyGroup):
    """One entry of a model registry list (zones, stories, space types, ...)."""

    name: StringProperty(name="Name", default="")


class OS_ZoneThermostat(bpy.types.PropertyGroup):
    """The thermostat of one thermal zone (name = zone name)."""

    name: StringProperty(name="Thermal Zone", default="")
    thermostat: StringProperty(name="Thermostat", default="")


class OS_SurfaceRecord(bpy.types.PropertyGroup):
    """Per-face OpenStudio data of a Space mesh, keyed by the face attribute ``os_sid``."""

    sid: IntProperty(name="Face ID", default=0)
    handle: StringProperty(name="Handle", default="")
    name: StringProperty(name="Surface Name", default="")
    construction: StringProperty(name="Construction", default="")
    adjacent: StringProperty(
        name="Adjacent Surface",
        description="Handle of the adjacent surface, or 'object#faceid' before the first export",
        default="",
    )
    sun_exposure: BoolProperty(name="Sun Exposed", default=True)
    wind_exposure: BoolProperty(name="Wind Exposed", default=True)


class OS_SceneProperties(bpy.types.PropertyGroup):
    # Render By legend
    legend: CollectionProperty(type=OS_LegendItem)
    # {thermal zone: thermostat}, step 6
    zone_thermostats: CollectionProperty(type=OS_ZoneThermostat)
    color_overrides: CollectionProperty(type=OS_ColorOverride)

    # Show / hide filters
    show_spaces: BoolProperty(name="Spaces", default=True, update=_filters_update)
    show_sub_surfaces: BoolProperty(name="Windows & Doors", default=True, update=_filters_update)
    show_shading: BoolProperty(name="Shading", default=True, update=_filters_update)
    show_partitions: BoolProperty(name="Interior Partitions", default=True, update=_filters_update)
    draw_shared_once: BoolProperty(
        name="Draw Shared Surfaces Once",
        description=(
            "Draw only one of each pair of matched surfaces (a wall between two spaces is two "
            "surfaces in the same place), so they don't flicker. Display only"
        ),
        default=True,
        update=_surface_filter_update,
    )
    show_roofs: BoolProperty(name="Roofs", description="Show exterior roofs", default=True, update=_surface_filter_update)
    show_ceilings: BoolProperty(
        name="Ceilings", description="Show interior ceilings (Roof/Ceiling with a Surface or Adiabatic boundary)",
        default=True, update=_surface_filter_update,
    )
    show_floors: BoolProperty(name="Floors", description="Show floors", default=True, update=_surface_filter_update)
    show_ext_walls: BoolProperty(
        name="Exterior Walls", description="Show exterior walls, and the windows and doors (not skylights)",
        default=True, update=_surface_filter_update,
    )
    show_int_walls: BoolProperty(
        name="Interior Walls", description="Show interior walls (Surface or Adiabatic boundary)",
        default=True, update=_surface_filter_update,
    )
    story_filter: StringProperty(
        name="Story",
        description="Show only spaces on this building story (empty = all stories)",
        default="",
        update=_filters_update,
    )
    isolated_spaces: StringProperty(
        name="Isolated Spaces",
        description="Names of the spaces shown by Isolate Selected Spaces, one per line (empty = all)",
        default="",
        options={"HIDDEN"},
        update=_filters_update,
    )
    edit_context: EnumProperty(
        name="Rest of Model in Edit Mode",
        description="How the other spaces are shown while you edit a space (Tab)",
        items=[
            ("SHOW", "Show", "Show the rest of the model as usual"),
            ("WIRE", "Wireframe", "Show the rest of the model as wireframe; you can still snap to it"),
            ("HIDE", "Hide", "Hide the rest of the model"),
        ],
        default="WIRE",
        update=_edit_context_update,
    )

    # Validation results
    issues: CollectionProperty(type=OS_Issue)
    active_issue: IntProperty(name="Issue", default=0, update=_issue_index_update)

    # Model summary (JSON computed by Refresh Summary)
    summary_json: StringProperty(name="Summary", default="")

    # Site
    latitude: FloatProperty(name="Latitude (°)", default=0.0, min=-90.0, max=90.0, precision=4)
    longitude: FloatProperty(name="Longitude (°)", default=0.0, min=-180.0, max=180.0, precision=4)
    time_zone: FloatProperty(name="Time Zone (h)", default=0.0, min=-12.0, max=14.0, precision=1)
    elevation: FloatProperty(name="Elevation", default=0.0, unit="LENGTH")
    show_north_arrow: BoolProperty(
        name="Show North Arrow",
        description="Draw true north in the viewport (rotated by the building North Axis)",
        default=False,
        update=_north_arrow_update,
    )
    north_arrow_size: FloatProperty(name="Arrow Length", default=5.0, min=0.1, unit="LENGTH", update=_north_arrow_update)
    draw_windows_on_top: BoolProperty(
        name="Windows Without Flicker",
        description=(
            "Draw each wall with an opening where its windows, doors and skylights are, "
            "so they don't flicker. Display only: geometry and export are unchanged"
        ),
        default=True,
        update=_window_overlay_update,
    )

    thermal_zones: CollectionProperty(type=OS_NameItem)
    building_stories: CollectionProperty(type=OS_NameItem)
    space_types: CollectionProperty(type=OS_NameItem)
    construction_sets: CollectionProperty(type=OS_NameItem)
    constructions: CollectionProperty(type=OS_NameItem)
    construction_data: StringProperty(
        name="Construction Set Contents",
        description="What the imported model's construction sets contain (JSON), for the Inspector",
        default="",
        options={"HIDDEN"},
    )

    osm_filepath: StringProperty(
        name="Linked OSM",
        description=(
            "OpenStudio model this scene is linked to. Export updates it in place so "
            "non-geometry data (constructions, loads, HVAC) is preserved"
        ),
        subtype="FILE_PATH",
        default="",
    )
    building_name: StringProperty(
        name="Building Name",
        default="Building 1",
    )
    building_space_type: StringProperty(
        name="Building Space Type",
        description="Default space type of the building: used by spaces that have none",
        default="",
        update=_repaint_update,
    )
    building_construction_set: StringProperty(
        name="Building Construction Set",
        description="Default construction set of the building: used by spaces and surfaces that have none",
        default="",
        update=_repaint_update,
    )
    north_axis: FloatProperty(
        name="North Axis (°)",
        description="Clockwise rotation of the building north axis from +Y",
        default=0.0,
        min=-360.0,
        max=360.0,
        update=_north_arrow_update,
    )
    site_name: StringProperty(
        name="Site Name",
        default="Site 1",
    )
    epw_filepath: StringProperty(
        name="Weather File (.epw)",
        description="EnergyPlus Weather (.epw) file: sets the location with Set Site from Weather File, and is attached to the model on export",
        subtype="FILE_PATH",
        default="",
    )
    render_mode: EnumProperty(
        name="Render By",
        items=RENDER_MODE_ITEMS,
        default="SURFACE_TYPE",
        update=_render_mode_update,
    )
    tolerance: FloatProperty(
        name="Tolerance (m)",
        description="Planarity and vertex snapping tolerance in meters",
        default=0.01,
        min=1e-6,
        max=0.5,
        precision=4,
    )
    ground_level: FloatProperty(
        name="Ground Level (m)",
        description=(
            "Height of grade. New floors and walls entirely at or below it get a Ground "
            "boundary condition; everything else starts as Outdoors"
        ),
        default=0.0,
        unit="LENGTH",
    )
    last_status: StringProperty(
        name="Last Status",
        default="Ready",
    )
    last_validation_issues: IntProperty(
        name="Validation Issues",
        default=0,
    )


class OS_ObjectProperties(bpy.types.PropertyGroup):
    surfaces: CollectionProperty(type=OS_SurfaceRecord)
    role: EnumProperty(
        name="OpenStudio Role",
        items=OBJECT_ROLE_ITEMS,
        default="NONE",
    )
    os_handle: StringProperty(
        name="OpenStudio Handle",
        description="UUID handle from the OpenStudio model",
        default="",
    )
    os_name: StringProperty(
        name="OpenStudio Name",
        description="Object name in OpenStudio",
        default="",
    )
    space_name: StringProperty(
        name="Space",
        default="",
    )
    thermal_zone: StringProperty(
        name="Thermal Zone",
        default="",
        update=_live_color,
    )
    building_story: StringProperty(
        name="Building Story",
        default="",
        update=_live_color,
    )
    space_type: StringProperty(
        name="Space Type",
        default="",
        update=_live_color,
    )
    construction_name: StringProperty(
        name="Construction",
        default="",
        update=_live_color,
    )
    construction_set: StringProperty(
        name="Default Construction Set",
        default="",
        update=_live_color,
    )
    surface_type: EnumProperty(
        name="Surface Type",
        items=SURFACE_TYPE_ITEMS,
        default="Wall",
    )
    boundary_condition: EnumProperty(
        name="Boundary Condition",
        items=BOUNDARY_CONDITION_ITEMS,
        default="Outdoors",
    )
    adjacent_surface_handle: StringProperty(
        name="Adjacent Surface Handle",
        default="",
    )
    sun_exposure: BoolProperty(
        name="Sun Exposed",
        default=True,
    )
    wind_exposure: BoolProperty(
        name="Wind Exposed",
        default=True,
    )
    sub_surface_type: EnumProperty(
        name="Sub-Surface Type",
        items=SUB_SURFACE_TYPE_ITEMS,
        default="FixedWindow",
        update=_live_color,
    )
    parent_surface_handle: StringProperty(
        name="Parent Surface Handle",
        default="",
    )
    shading_type: EnumProperty(
        name="Shading Type",
        items=[
            ("Site", "Site", "Site-level shading"),
            ("Building", "Building", "Building-level shading"),
            ("Space", "Space", "Space-level shading"),
        ],
        default="Building",
        update=_live_color,
    )
    floor_multiplier: IntProperty(
        name="Multiplier",
        default=1,
        min=1,
    )
    part_of_total_floor_area: BoolProperty(
        name="Part of Total Floor Area",
        default=True,
    )


STEPS = ("step_building", "step_create", "step_attributes", "step_windows", "step_check", "step_thermostats")
_ACCORDION = {"busy": False}


def _keep_steps_open(context) -> bool:
    addon = context.preferences.addons.get(__package__) if context else None
    return bool(addon and getattr(addon.preferences, "keep_steps_open", False))


def _accordion(name):
    """Opening one workflow step closes the others, so the sidebar stays short."""

    def update(self, context):
        if _ACCORDION["busy"] or _keep_steps_open(context) or not getattr(self, name):
            return
        _ACCORDION["busy"] = True
        try:
            for other in STEPS:
                if other != name and getattr(self, other):
                    setattr(self, other, False)
        finally:
            _ACCORDION["busy"] = False

    return update


class OS_UIState(bpy.types.PropertyGroup):
    """Which sidebar sections are open (per session, not saved in the file)."""

    step_building: BoolProperty(name="1  Building & Site", default=False, update=_accordion("step_building"))
    step_create: BoolProperty(name="2  Create Spaces", default=False, update=_accordion("step_create"))
    step_attributes: BoolProperty(name="3  Space Types & Zones", default=False, update=_accordion("step_attributes"))
    step_windows: BoolProperty(name="4  Windows & Shading", default=False, update=_accordion("step_windows"))
    step_check: BoolProperty(name="5  Match & Check", default=False, update=_accordion("step_check"))
    step_thermostats: BoolProperty(name="6  Thermostats", default=False, update=_accordion("step_thermostats"))
    show_visibility: BoolProperty(name="Show / Hide", default=False)
    show_view: BoolProperty(name="View Options", default=False)
    legend_index: IntProperty(name="Legend Row", default=-1)


_CLASSES = (
    OS_UIState,
    OS_LegendItem,
    OS_ColorOverride,
    OS_Issue,
    OS_NameItem,
    OS_ZoneThermostat,
    OS_SurfaceRecord,
    OS_Preferences,
    OS_SceneProperties,
    OS_ObjectProperties,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.openstudio = PointerProperty(type=OS_SceneProperties)
    bpy.types.Object.openstudio = PointerProperty(type=OS_ObjectProperties)
    bpy.types.WindowManager.openstudio_ui = PointerProperty(type=OS_UIState)


def unregister():
    if hasattr(bpy.types.WindowManager, "openstudio_ui"):
        del bpy.types.WindowManager.openstudio_ui
    if hasattr(bpy.types.Object, "openstudio"):
        del bpy.types.Object.openstudio
    if hasattr(bpy.types.Scene, "openstudio"):
        del bpy.types.Scene.openstudio
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
