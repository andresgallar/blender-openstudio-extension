"""Viewport material coloring for OpenStudio render modes."""

import hashlib
from typing import Tuple

import bpy

SURFACE_TYPE_COLORS = {
    "Wall": (0.88, 0.80, 0.42, 1.0),
    "Floor": (0.50, 0.50, 0.52, 1.0),
    "RoofCeiling": (0.68, 0.25, 0.22, 1.0),
    "FixedWindow": (0.35, 0.72, 0.92, 0.55),
    "OperableWindow": (0.28, 0.65, 0.95, 0.55),
    "Skylight": (0.55, 0.85, 0.95, 0.55),
    "Door": (0.55, 0.32, 0.16, 1.0),
    "GlassDoor": (0.40, 0.75, 0.85, 0.65),
    "OverheadDoor": (0.45, 0.35, 0.28, 1.0),
    "Shading": (0.56, 0.38, 0.68, 0.85),
    "InteriorPartition": (0.72, 0.62, 0.52, 1.0),
}

BOUNDARY_COLORS = {
    "Outdoors": (0.22, 0.62, 0.88, 1.0),
    "Ground": (0.48, 0.32, 0.18, 1.0),
    "Surface": (0.36, 0.76, 0.38, 1.0),
    "Adiabatic": (0.90, 0.52, 0.72, 1.0),
    "Foundation": (0.38, 0.38, 0.42, 1.0),
    "OtherSideCoefficients": (0.90, 0.68, 0.20, 1.0),
    "OtherSideConditionsModel": (0.85, 0.42, 0.22, 1.0),
}


def _color_from_key(key: str) -> Tuple[float, float, float, float]:
    """Generate a deterministic, readable RGBA color from any identifier string."""
    if not key:
        return (0.65, 0.65, 0.65, 1.0)
    digest = hashlib.md5(key.encode("utf-8")).digest()
    r = 0.25 + (digest[0] / 255.0) * 0.65
    g = 0.25 + (digest[1] / 255.0) * 0.65
    b = 0.25 + (digest[2] / 255.0) * 0.65
    return (r, g, b, 1.0)


def get_or_create_material(name: str, rgba: Tuple[float, float, float, float]) -> bpy.types.Material:
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name=name)
    mat.diffuse_color = rgba
    if mat.use_nodes and mat.node_tree:
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf:
            bsdf.inputs["Base Color"].default_value = rgba
            if rgba[3] < 0.99:
                bsdf.inputs["Alpha"].default_value = rgba[3]
    if rgba[3] < 0.99:
        mat.blend_method = "BLEND" if hasattr(mat, "blend_method") else "HASHED"
    return mat


def apply_render_mode(context, mode: str) -> int:
    """Apply OpenStudio color-coding materials to all OpenStudio mesh objects."""
    updated = 0
    for obj in context.scene.objects:
        if obj.type != "MESH":
            continue
        props = obj.openstudio
        if props.role == "NONE":
            continue

        if mode == "SURFACE_TYPE":
            if props.role == "SUB_SURFACE":
                key = props.sub_surface_type
                rgba = SURFACE_TYPE_COLORS.get(key, (0.35, 0.72, 0.92, 0.55))
                mat_name = f"OS_Sub_{key}"
            elif props.role == "SHADING_SURFACE":
                rgba = SURFACE_TYPE_COLORS["Shading"]
                mat_name = "OS_Shading"
            elif props.role == "INTERIOR_PARTITION":
                rgba = SURFACE_TYPE_COLORS["InteriorPartition"]
                mat_name = "OS_InteriorPartition"
            else:
                key = props.surface_type
                rgba = SURFACE_TYPE_COLORS.get(key, (0.8, 0.8, 0.8, 1.0))
                mat_name = f"OS_Surf_{key}"

        elif mode == "BOUNDARY_CONDITION":
            if props.role == "SHADING_SURFACE":
                rgba = SURFACE_TYPE_COLORS["Shading"]
                mat_name = "OS_Shading"
            else:
                key = props.boundary_condition
                rgba = BOUNDARY_COLORS.get(key, (0.7, 0.7, 0.7, 1.0))
                mat_name = f"OS_BC_{key}"

        elif mode == "THERMAL_ZONE":
            key = props.thermal_zone or "Unassigned"
            rgba = _color_from_key(key) if props.thermal_zone else (0.55, 0.55, 0.55, 1.0)
            mat_name = f"OS_Zone_{key}"

        elif mode == "SPACE_TYPE":
            key = props.space_type or "Unassigned"
            rgba = _color_from_key(key) if props.space_type else (0.55, 0.55, 0.55, 1.0)
            mat_name = f"OS_SpaceType_{key}"

        elif mode == "NORMAL_ORIENTATION":
            rgba = (0.25, 0.65, 0.95, 1.0)
            mat_name = "OS_Normal_Check"
        else:
            continue

        mat = get_or_create_material(mat_name, rgba)
        obj.data.materials.clear()
        obj.data.materials.append(mat)
        updated += 1

    # Enable Blender's built-in face orientation overlay when inspecting normals
    for area in context.screen.areas if context.screen else ():
        if area.type == "VIEW_3D":
            for space in area.spaces:
                if space.type == "VIEW_3D":
                    space.overlay.show_face_orientation = (mode == "NORMAL_ORIENTATION")
                    if mode != "NORMAL_ORIENTATION":
                        space.shading.color_type = "MATERIAL"
    return updated
