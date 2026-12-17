"""Blender PropertyGroups and scene/object properties for OpenStudio models."""

import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatProperty,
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
    openstudio_cli_path: StringProperty(
        name="OpenStudio CLI Path",
        description=(
            "Optional path to the `openstudio` CLI executable for running "
            "EnergyPlus simulations directly from Blender"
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

    def draw(self, context):
        layout = self.layout
        layout.label(text="OpenStudio SDK & CLI Configuration", icon="PREFERENCES")
        layout.prop(self, "extra_site_packages")
        layout.prop(self, "openstudio_cli_path")
        layout.prop(self, "default_tolerance")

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


def _render_mode_update(self, context):
    from .core import materials

    materials.apply_render_mode(context, self.render_mode)


class OS_NameItem(bpy.types.PropertyGroup):
    """One entry of a model registry list (zones, stories, space types, ...)."""

    name: StringProperty(name="Name", default="")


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
    thermal_zones: CollectionProperty(type=OS_NameItem)
    building_stories: CollectionProperty(type=OS_NameItem)
    space_types: CollectionProperty(type=OS_NameItem)
    construction_sets: CollectionProperty(type=OS_NameItem)
    constructions: CollectionProperty(type=OS_NameItem)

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
    north_axis: FloatProperty(
        name="North Axis (°)",
        description="Clockwise rotation of the building north axis from +Y",
        default=0.0,
        min=-360.0,
        max=360.0,
    )
    site_name: StringProperty(
        name="Site Name",
        default="Site 1",
    )
    epw_filepath: StringProperty(
        name="Weather File (.epw)",
        description="Optional EnergyPlus Weather (.epw) file for simulation",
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
    export_before_run: BoolProperty(
        name="Export Before Run",
        description="Save the scene to the linked .osm before starting the simulation",
        default=True,
    )
    last_osw_path: StringProperty(
        name="Last Workflow",
        description="Workflow (.osw) of the last simulation run",
        subtype="FILE_PATH",
        default="",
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
    )
    building_story: StringProperty(
        name="Building Story",
        default="",
    )
    space_type: StringProperty(
        name="Space Type",
        default="",
    )
    construction_name: StringProperty(
        name="Construction",
        default="",
    )
    construction_set: StringProperty(
        name="Default Construction Set",
        default="",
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


_CLASSES = (
    OS_NameItem,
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


def unregister():
    if hasattr(bpy.types.Object, "openstudio"):
        del bpy.types.Object.openstudio
    if hasattr(bpy.types.Scene, "openstudio"):
        del bpy.types.Scene.openstudio
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
