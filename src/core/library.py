"""Standard space types and construction sets shipped with the extension.

Each library is a pair of files in ``libraries/``: an ``.osm`` generated from
openstudio-standards (see ``tools/build_standards_library.rb``) and a ``.json`` index of
it. Blender lists and assigns items from the index alone; the ``.osm`` is opened only on
export, when the items a model uses are cloned into it with their loads, schedules,
constructions and materials.
"""

import json
import os
from typing import Dict, List, Optional, Tuple

from . import sdk

LIB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "libraries")

_indexes: Optional[Dict[str, dict]] = None
_by_name: Dict[str, Tuple[str, str]] = {}  # item name -> (library id, kind)
_models: Dict[str, object] = {}  # library id -> loaded OpenStudio model (kept alive)


def indexes() -> Dict[str, dict]:
    """{library id: index} for every library found, read once."""
    global _indexes
    if _indexes is None:
        _indexes = {}
        if os.path.isdir(LIB_DIR):
            for fn in sorted(os.listdir(LIB_DIR)):
                if not fn.endswith(".json"):
                    continue
                path = os.path.join(LIB_DIR, fn)
                if not os.path.isfile(path[:-5] + ".osm"):
                    continue
                with open(path, encoding="utf-8") as fh:
                    idx = json.load(fh)
                _indexes[idx["id"]] = idx
                for item in idx["space_types"]:
                    _by_name[item["name"]] = (idx["id"], "space_types")
                for item in idx["construction_sets"]:
                    _by_name[item["name"]] = (idx["id"], "construction_sets")
                for item in idx.get("thermostats", []):
                    _by_name[item["name"]] = (idx["id"], "thermostats")
    return _indexes


def library_items() -> List[Tuple[str, str]]:
    """[(id, title)], newest standard first."""
    return sorted(((k, v["title"]) for k, v in indexes().items()), key=lambda kv: kv[1], reverse=True)


def find(name: str) -> Optional[Tuple[str, str]]:
    """(library id, kind) of a library item name, or None."""
    indexes()
    return _by_name.get(name)


def building_types(lib_id: str) -> List[str]:
    idx = indexes().get(lib_id)
    if idx is None:
        return []
    seen = []
    for item in idx["space_types"]:
        if item["building_type"] not in seen:
            seen.append(item["building_type"])
    return seen


def space_types(lib_id: str, building_type: str) -> List[dict]:
    idx = indexes().get(lib_id)
    return [i for i in idx["space_types"] if i["building_type"] == building_type] if idx else []


def climate_zones(lib_id: str) -> List[str]:
    idx = indexes().get(lib_id)
    seen = []
    for item in (idx or {}).get("construction_sets", []):
        if item["climate_zone"] not in seen:
            seen.append(item["climate_zone"])
    return seen


def construction_sets(lib_id: str, climate_zone: str) -> List[dict]:
    idx = indexes().get(lib_id)
    return [i for i in idx["construction_sets"] if i["climate_zone"] == climate_zone] if idx else []


def construction_set_contents(name: str) -> Optional[Dict[str, str]]:
    """{key: construction} of a library construction set (see core/constructions.py)."""
    hit = find(name)
    if hit is None or hit[1] != "construction_sets":
        return None
    for item in indexes()[hit[0]]["construction_sets"]:
        if item["name"] == name:
            return item.get("constructions")
    return None


def rgb(name: str) -> Optional[Tuple[float, float, float]]:
    """Rendering colour (0-1) of a library space type.

    None when it has none or plain white (NECB 2020 gives every space type white), so the
    viewport falls back to its own distinct colours.
    """
    hit = find(name)
    if hit is None or hit[1] != "space_types":
        return None
    for item in indexes()[hit[0]]["space_types"]:
        if item["name"] == name and item.get("rgb") and tuple(item["rgb"]) != (255, 255, 255):
            return tuple(c / 255.0 for c in item["rgb"])
    return None


def _model(lib_id: str):
    if lib_id not in _models:
        os_mod = sdk.get_openstudio()
        path = os.path.join(LIB_DIR, f"{lib_id}.osm")
        loaded = os_mod.model.Model.load(os_mod.path(path))
        if not loaded.is_initialized():
            raise RuntimeError(f"Could not open the standards library {path}.")
        _models[lib_id] = loaded.get()
    return _models[lib_id]


_GETTERS = {
    "space_types": "getSpaceTypeByName",
    "construction_sets": "getDefaultConstructionSetByName",
    "thermostats": "getThermostatSetpointDualSetpointByName",
}


def thermostat_for_space_type(name: str) -> str:
    """The standard thermostat of a library space type, or ""."""
    hit = find(name) if name else None
    if hit is None or hit[1] != "space_types":
        return ""
    for item in indexes()[hit[0]]["space_types"]:
        if item["name"] == name:
            return item.get("thermostat", "")
    return ""


def thermostat_info(name: str) -> Optional[dict]:
    """A library thermostat's index entry (schedules, occupied setpoints), or None."""
    hit = find(name)
    if hit is None or hit[1] != "thermostats":
        return None
    return next((t for t in indexes()[hit[0]]["thermostats"] if t["name"] == name), None)


def copy_into(model, kind: str, name: str):
    """The model's object called ``name``, cloned from a library first if it is missing.

    Returns None when neither the model nor a library has it. Cloning reuses schedules,
    constructions and materials already in the model, so several items share them.
    """
    getter = _GETTERS[kind]
    found = getattr(model, getter)(name)
    if found.is_initialized():
        return found.get()
    hit = find(name)
    if hit is None or hit[1] != kind:
        return None
    src = getattr(_model(hit[0]), getter)(name)
    if not src.is_initialized():
        return None
    src.get().clone(model)
    found = getattr(model, getter)(name)
    return found.get() if found.is_initialized() else None
