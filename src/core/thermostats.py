"""Standard thermostats (heating and cooling setpoint schedules) for thermal zones.

A thermostat belongs to a thermal zone in OpenStudio. The standard one for a zone comes
from the standard space type of its spaces (NECB 2020 or ASHRAE 90.1-2019, as
openstudio-standards prescribes): when a zone's spaces have different space types, the
one covering the most floor area wins. The scene keeps {zone: thermostat name}; export
clones the thermostat and its schedules from the library and sets it on the zone.
"""

from collections import defaultdict
from typing import Dict, List, Optional, Tuple

from . import geometry as geom
from . import library
from . import space_mesh as sm


def zone_spaces(scene) -> Dict[str, list]:
    """{thermal zone name: [space objects]} of the spaces that have a zone."""
    out = defaultdict(list)
    for obj in scene.objects:
        if sm.is_space_mesh(obj) and obj.openstudio.thermal_zone:
            out[obj.openstudio.thermal_zone].append(obj)
    return dict(out)


def floor_area(obj, scene) -> float:
    total = 0.0
    for pts, (st, _bc) in zip(sm.world_faces(obj), sm.face_infos(obj, scene)):
        if st == "Floor" and len(pts) >= 3:
            total += geom.polygon_area(pts)
    return total


def space_type_of(obj, scene) -> str:
    return obj.openstudio.space_type or scene.openstudio.building_space_type


def standard_for(scene, spaces) -> str:
    """The standard thermostat for a zone with these spaces, or "" if none applies."""
    area = defaultdict(float)
    for obj in spaces:
        name = library.thermostat_for_space_type(space_type_of(obj, scene))
        if name:
            area[name] += max(floor_area(obj, scene), 1e-6)
    return max(area, key=area.get) if area else ""


def get(scene, zone: str) -> str:
    item = scene.openstudio.zone_thermostats.get(zone)
    return item.thermostat if item else ""


def set_for(scene, zone: str, thermostat: str) -> None:
    coll = scene.openstudio.zone_thermostats
    item = coll.get(zone)
    if item is None:
        item = coll.add()
        item.name = zone
    item.thermostat = thermostat


def apply_standard(scene, zones: Optional[List[str]] = None, replace: bool = True) -> Dict[str, object]:
    """Give each zone the standard thermostat of its space types.

    Returns {"set": n, "kept": zones that already had one (replace False),
    "missing": [zones without a standard space type], "used": {thermostat: zones}}.
    """
    by_zone = zone_spaces(scene)
    names = zones if zones is not None else sorted(by_zone)
    res = {"set": 0, "kept": 0, "missing": [], "used": defaultdict(int)}
    for zone in names:
        if not replace and get(scene, zone):
            res["kept"] += 1
            continue
        found = standard_for(scene, by_zone.get(zone, []))
        if not found:
            res["missing"].append(zone)
            continue
        set_for(scene, zone, found)
        res["set"] += 1
        res["used"][found] += 1
    res["used"] = dict(res["used"])
    return res


def describe(name: str) -> str:
    """ "heat 22.0 °C, cool 24.0 °C" (occupied setpoints) of a library thermostat."""
    info = library.thermostat_info(name)
    if not info or info.get("heating_c") is None or info.get("cooling_c") is None:
        return ""
    return f"heat {info['heating_c']:.1f} °C, cool {info['cooling_c']:.1f} °C"


def status(scene) -> Tuple[int, int]:
    """(zones with a thermostat, zones)."""
    zones = zone_spaces(scene)
    return sum(1 for z in zones if get(scene, z)), len(zones)


# ---------------------------------------------------------------------------
# .osm
# ---------------------------------------------------------------------------


def read(scene, model) -> None:
    """Fill the scene's {zone: thermostat} from an imported model."""
    coll = scene.openstudio.zone_thermostats
    coll.clear()
    for tz in model.getThermalZones():
        ts = tz.thermostatSetpointDualSetpoint()
        if ts.is_initialized():
            set_for(scene, tz.nameString(), _library_name(ts.get()) or ts.get().nameString())


def _sched_name(opt) -> str:
    return opt.get().nameString() if opt.is_initialized() else ""


def _library_name(ts) -> str:
    """The library thermostat with the same schedules as ``ts`` (OpenStudio renames a
    thermostat it copies onto a second zone, "X 1"), or ""."""
    pair = (_sched_name(ts.heatingSetpointTemperatureSchedule()), _sched_name(ts.coolingSetpointTemperatureSchedule()))
    for idx in library.indexes().values():
        for t in idx.get("thermostats", []):
            if (t["heating_schedule"], t["cooling_schedule"]) == pair:
                return t["name"]
    return ""


def write(model, scene, warn) -> int:
    """Set the scene's thermostats on the model's zones. Returns zones changed."""
    n = 0
    for item in scene.openstudio.zone_thermostats:
        if not item.thermostat:
            continue
        found = model.getThermalZoneByName(item.name)
        if not found.is_initialized():
            continue
        zone = found.get()
        current = zone.thermostatSetpointDualSetpoint()
        if current.is_initialized() and (
            current.get().nameString() == item.thermostat or _library_name(current.get()) == item.thermostat
        ):
            continue  # already this one: keep it (and any edits made in OpenStudio)
        ts = library.copy_into(model, "thermostats", item.thermostat)
        if ts is None:
            warn(f"Thermostat '{item.thermostat}' of zone '{item.name}' not found; zone left unchanged.")
            continue
        zone.setThermostatSetpointDualSetpoint(ts)  # OpenStudio copies it if another zone has it
        n += 1
    return n
