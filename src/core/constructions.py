"""Which construction a surface gets when it has none of its own.

OpenStudio looks for a default construction set on the space, then the space's space
type, then the building story, then the building, then the building's space type, and
takes from the first set that has a construction for the surface. Blender only knows
set *names*, so what a set contains comes from the standards library index
(``constructions`` of each item) or, for an imported model, from what was read on
import (``scene.openstudio.construction_data``, JSON).
"""

import json
from typing import Dict, Optional, Tuple

from . import library

_SURFACE_TYPES = ("Wall", "Floor", "RoofCeiling")
_SUB_TYPES = (
    "FixedWindow", "OperableWindow", "Door", "GlassDoor", "OverheadDoor", "Skylight",
    "TubularDaylightDome", "TubularDaylightDiffuser",
)
_GROUND = {"Ground", "Foundation", "GroundFCfactorMethod", "GroundSlabPreprocessorAverage",
           "GroundSlabPreprocessorCore", "GroundSlabPreprocessorPerimeter",
           "GroundBasementPreprocessorAverageWall", "GroundBasementPreprocessorAverageFloor",
           "GroundBasementPreprocessorUpperWall", "GroundBasementPreprocessorLowerWall"}

LEVEL_LABELS = {
    "space": "the space",
    "space_type": "its space type",
    "story": "its story",
    "building": "the building",
    "building_space_type": "the building space type",
}


# ---------------------------------------------------------------------------
# Reading sets with the SDK (import, and tools/ for the library index)
# ---------------------------------------------------------------------------


def _name(opt) -> str:
    return opt.get().nameString() if opt.is_initialized() else ""


def set_contents(cs) -> Dict[str, str]:
    """{key: construction name} of an OpenStudio DefaultConstructionSet."""
    out: Dict[str, str] = {}
    for prefix, getter in (("ext", "defaultExteriorSurfaceConstructions"),
                           ("int", "defaultInteriorSurfaceConstructions"),
                           ("gnd", "defaultGroundContactSurfaceConstructions")):
        group = getattr(cs, getter)()
        if not group.is_initialized():
            continue
        g = group.get()
        for st, fn in (("Wall", "wallConstruction"), ("Floor", "floorConstruction"),
                       ("RoofCeiling", "roofCeilingConstruction")):
            name = _name(getattr(g, fn)())
            if name:
                out[f"{prefix}.{st}"] = name
    for prefix, getter in (("extsub", "defaultExteriorSubSurfaceConstructions"),
                           ("intsub", "defaultInteriorSubSurfaceConstructions")):
        group = getattr(cs, getter)()
        if not group.is_initialized():
            continue
        g = group.get()
        for st in _SUB_TYPES:
            name = _name(getattr(g, st[0].lower() + st[1:] + "Construction")())
            if name:
                out[f"{prefix}.{st}"] = name
    for key, fn in (("adiabatic", "adiabaticSurfaceConstruction"),
                    ("partition", "interiorPartitionConstruction"),
                    ("shading.Space", "spaceShadingConstruction"),
                    ("shading.Building", "buildingShadingConstruction"),
                    ("shading.Site", "siteShadingConstruction")):
        name = _name(getattr(cs, fn)())
        if name:
            out[key] = name
    return out


def model_data(model) -> dict:
    """What an imported model says about its construction sets, for the Inspector."""
    data = {"sets": {}, "space_types": {}, "stories": {}, "building_space_type": ""}
    for cs in model.getDefaultConstructionSets():
        data["sets"][cs.nameString()] = set_contents(cs)
    for spt in model.getSpaceTypes():
        name = _name(spt.defaultConstructionSet())
        if name:
            data["space_types"][spt.nameString()] = name
    for st in model.getBuildingStorys():
        name = _name(st.defaultConstructionSet())
        if name:
            data["stories"][st.nameString()] = name
    return data


# ---------------------------------------------------------------------------
# Lookup in Blender
# ---------------------------------------------------------------------------


_PARSED: Dict[str, dict] = {}


def scene_data(scene) -> dict:
    raw = scene.openstudio.construction_data or "{}"
    if raw not in _PARSED:
        try:
            data = json.loads(raw)
        except ValueError:
            data = {}
        for key in ("sets", "space_types", "stories"):
            data.setdefault(key, {})
        _PARSED.clear()  # keep one model's data
        _PARSED[raw] = data
    return _PARSED[raw]


def contents(scene, set_name: str, data: Optional[dict] = None) -> Optional[Dict[str, str]]:
    """What a set contains, or None when it is unknown (not imported, not in a library)."""
    if not set_name:
        return None
    data = data if data is not None else scene_data(scene)
    if set_name in data["sets"]:
        return data["sets"][set_name]
    return library.construction_set_contents(set_name)


def key_for_surface(surface_type: str, bc: str) -> Tuple[str, ...]:
    """Keys to try, in order, for a surface of a type and boundary condition."""
    if bc == "Adiabatic":
        return ("adiabatic", f"int.{surface_type}")
    if bc == "Surface":
        return (f"int.{surface_type}",)
    if bc in _GROUND:
        return (f"gnd.{surface_type}",)
    return (f"ext.{surface_type}",)


def key_for_sub_surface(sub_type: str, parent_bc: str) -> Tuple[str, ...]:
    return (f"intsub.{sub_type}",) if parent_bc == "Surface" else (f"extsub.{sub_type}",)


def _chain(scene, space, data):
    """(level, set name) to look in, in OpenStudio's order."""
    sp = scene.openstudio
    out = []
    if space is not None:
        p = space.openstudio
        out.append(("space", p.construction_set))
        space_type = p.space_type or sp.building_space_type
        out.append(("space_type", data["space_types"].get(space_type, "")))
        out.append(("story", data["stories"].get(p.building_story, "")))
    out.append(("building", sp.building_construction_set))
    out.append(("building_space_type", data["space_types"].get(sp.building_space_type, "")))
    return [(lvl, name) for lvl, name in out if name]


def inherited(scene, space, keys) -> Tuple[str, str, str]:
    """(construction, set name, level) a surface inherits.

    construction is "" when no set in the chain has one; it is "?" when a set in the
    chain is not known to Blender (its contents are only read on import).
    """
    data = scene_data(scene)
    for level, set_name in _chain(scene, space, data):
        found = contents(scene, set_name, data)
        if found is None:
            return "?", set_name, level
        for key in keys:
            if found.get(key):
                return found[key], set_name, level
    return "", "", ""


def describe(scene, space, keys) -> Tuple[str, str]:
    """Two Inspector lines: the construction, and where it comes from."""
    name, set_name, level = inherited(scene, space, keys)
    if name == "?":
        return "Construction: from set (contents unknown)", f"Set '{set_name}' of {LEVEL_LABELS[level]}"
    if not name:
        return "Construction: none", "No construction set covers it: assign one"
    return f"Construction: {name}", f"Inherited from '{set_name}' ({LEVEL_LABELS[level]})"


NO_CONSTRUCTION = "(no construction)"


def inherited_key(scene, space, keys) -> str:
    """Legend key of an inherited construction (Render By Construction)."""
    name, set_name, _level = inherited(scene, space, keys)
    if name == "?":
        return f"(from set {set_name})"
    return name or NO_CONSTRUCTION
