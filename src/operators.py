"""Blender operators for OpenStudio workflows."""

import os
import tempfile

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from bpy_extras.io_utils import ExportHelper, ImportHelper

from .core import geometry as geom
from .core import inspect, materials, operations, osm_io, sdk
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
            self.report({"ERROR"}, "OpenStudio SDK not installed. See Extension Preferences.")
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
            self.report({"ERROR"}, "OpenStudio SDK not installed. See Extension Preferences.")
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
        return _active_mesh(context) and context.active_object.openstudio.role == "NONE"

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
        return _active_mesh(context) and context.mode == "OBJECT"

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


class OS_OT_TagShading(bpy.types.Operator):
    """Tag the active mesh as an OpenStudio Shading Surface"""

    bl_idname = "openstudio.tag_shading"
    bl_label = "Tag as Shading Surface"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _active_mesh(context)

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
        what = "face(s)" if context.mode == "EDIT_MESH" else "object(s)"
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


def _selected_spaces(context):
    return [o for o in context.selected_objects if sm.is_space_mesh(o)]


def _sdk_check(op) -> bool:
    if not sdk.is_available():
        op.report({"ERROR"}, "OpenStudio SDK not installed. See Extension Preferences.")
        return False
    return True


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
        return context.mode == "OBJECT" and any(
            o.type == "MESH" and o.openstudio.role == "NONE" for o in context.selected_objects
        )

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
                )
        except Exception as exc:
            self.report({"ERROR"}, f"Add windows failed: {exc}")
            return {"CANCELLED"}
        msg = f"Added {res['windows']} window(s)"
        if res["skipped"]:
            msg += f"; {res['skipped']} wall(s) skipped (existing doors or too small)"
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


class OS_OT_SetSpaceAttributes(bpy.types.Operator):
    """Assign zone, story, space type, construction set or multiplier to the selected spaces"""

    bl_idname = "openstudio.set_space_attributes"
    bl_label = "Set Attributes for Selected Spaces"
    bl_options = {"REGISTER", "UNDO"}

    set_thermal_zone: BoolProperty(name="Thermal Zone", default=False)
    thermal_zone: StringProperty(name="Thermal Zone", default="")
    set_building_story: BoolProperty(name="Building Story", default=False)
    building_story: StringProperty(name="Building Story", default="")
    set_space_type: BoolProperty(name="Space Type", default=False)
    space_type: StringProperty(name="Space Type", default="")
    set_construction_set: BoolProperty(name="Construction Set", default=False)
    construction_set: StringProperty(name="Construction Set", default="")
    set_floor_multiplier: BoolProperty(name="Zone Multiplier", default=False)
    floor_multiplier: IntProperty(name="Zone Multiplier", default=1, min=1)
    set_part_of_total_floor_area: BoolProperty(name="Part of Total Floor Area", default=False)
    part_of_total_floor_area: BoolProperty(name="Part of Total Floor Area", default=True)

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and bool(_selected_spaces(context))

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=420)

    def draw(self, context):
        layout = self.layout
        sp = context.scene.openstudio
        layout.label(text=f"{len(_selected_spaces(context))} space(s) selected. New names are created.")
        for key, coll in _ATTR_TOGGLES:
            row = layout.row()
            row.prop(self, f"set_{key}", text="")
            sub = row.row()
            sub.enabled = getattr(self, f"set_{key}")
            sub.prop_search(self, key, sp, coll)
        for key in ("floor_multiplier", "part_of_total_floor_area"):
            row = layout.row()
            row.prop(self, f"set_{key}", text="")
            sub = row.row()
            sub.enabled = getattr(self, f"set_{key}")
            sub.prop(self, key)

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


class OS_OT_ZonePerSpace(bpy.types.Operator):
    """Create one thermal zone for each selected space (all spaces if none selected) that has none"""

    bl_idname = "openstudio.zone_per_space"
    bl_label = "New Thermal Zone per Space"
    bl_options = {"REGISTER", "UNDO"}

    only_unassigned: BoolProperty(name="Only Spaces Without a Zone", default=True)

    def execute(self, context):
        spaces = _selected_spaces(context) or [o for o in context.scene.objects if sm.is_space_mesh(o)]
        n = operations.zone_per_space(context, spaces, self.only_unassigned)
        self.report({"INFO"}, f"Assigned {n} new thermal zone(s).")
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
        return _space_edit_poll(context)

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
        return _space_edit_poll(context)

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
        return _space_edit_poll(context)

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
        return bool(context.scene.openstudio.epw_filepath)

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
            sp.story_filter = ""
        inspect.apply_filters(context)
        return {"FINISHED"}


_SIM = {"proc": None, "osw": "", "log": ""}


class OS_OT_RunCLI(bpy.types.Operator):
    """Export the model and run it with the OpenStudio CLI in the background"""

    bl_idname = "openstudio.run_cli"
    bl_label = "Run OpenStudio Simulation"
    bl_options = {"REGISTER"}

    _timer = None

    @classmethod
    def poll(cls, context):
        return _SIM["proc"] is None

    def execute(self, context):
        s_props = context.scene.openstudio
        if not s_props.osm_filepath:
            self.report({"ERROR"}, "Export the model to an .osm file first.")
            return {"CANCELLED"}
        osm_path = bpy.path.abspath(s_props.osm_filepath)
        epw_path = bpy.path.abspath(s_props.epw_filepath) if s_props.epw_filepath else ""
        try:
            if s_props.export_before_run:
                if not sdk.is_available():
                    self.report({"ERROR"}, "OpenStudio SDK not installed.")
                    return {"CANCELLED"}
                osm_io.export_osm(context, osm_path)
            proc, osw, log = operations.start_simulation(osm_path, epw_path)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}

        _SIM.update(proc=proc, osw=osw, log=log)
        s_props.last_osw_path = osw
        s_props.last_status = "Simulation running..."
        wm = context.window_manager
        self._timer = wm.event_timer_add(1.0, window=context.window)
        wm.modal_handler_add(self)
        self.report({"INFO"}, f"Simulation started. Log: {log}")
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type != "TIMER":
            return {"PASS_THROUGH"}
        proc = _SIM["proc"]
        if proc is None or proc.poll() is None:
            return {"PASS_THROUGH"}

        context.window_manager.event_timer_remove(self._timer)
        handle = getattr(proc, "_os_log_handle", None)
        if handle:
            handle.close()
        code = proc.returncode
        _SIM["proc"] = None
        s_props = context.scene.openstudio
        if code == 0:
            s_props.last_status = "Simulation completed successfully"
            self.report({"INFO"}, "OpenStudio simulation completed.")
        else:
            s_props.last_status = f"Simulation failed (exit {code}); see cli.log"
            self.report({"ERROR"}, f"OpenStudio CLI failed (exit {code}). Log: {_SIM['log']}")
        for area in context.screen.areas if context.screen else ():
            area.tag_redraw()
        return {"FINISHED"}


class OS_OT_StopSimulation(bpy.types.Operator):
    """Stop the running OpenStudio simulation"""

    bl_idname = "openstudio.stop_simulation"
    bl_label = "Stop Simulation"

    @classmethod
    def poll(cls, context):
        return _SIM["proc"] is not None

    def execute(self, context):
        proc = _SIM["proc"]
        if proc is not None and proc.poll() is None:
            proc.terminate()
        return {"FINISHED"}


class OS_OT_OpenResults(bpy.types.Operator):
    """Open the HTML results report of the last simulation"""

    bl_idname = "openstudio.open_results"
    bl_label = "Open Results"

    @classmethod
    def poll(cls, context):
        return bool(context.scene.openstudio.last_osw_path)

    def execute(self, context):
        osw = bpy.path.abspath(context.scene.openstudio.last_osw_path)
        report = operations.find_results_report(osw)
        target = report or os.path.dirname(osw)
        if not os.path.exists(target):
            self.report({"ERROR"}, "No results found. Run a simulation first.")
            return {"CANCELLED"}
        bpy.ops.wm.url_open(url="file:///" + target.replace("\\", "/"))
        return {"FINISHED"}


_CLASSES = (
    OS_OT_RecheckSDK,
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
    OS_OT_SpacesFromDiagram,
    OS_OT_AddWindowsWWR,
    OS_OT_SetSpaceAttributes,
    OS_OT_ZonePerSpace,
    OS_OT_NewRegistryItem,
    OS_OT_SetFaceType,
    OS_OT_SetFaceBoundary,
    OS_OT_SetFaceConstruction,
    OS_OT_SurfaceSearch,
    OS_OT_RefreshSummary,
    OS_OT_SiteFromEPW,
    OS_OT_ResetColors,
    OS_OT_ShowAll,
    OS_OT_RunCLI,
    OS_OT_StopSimulation,
    OS_OT_OpenResults,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
