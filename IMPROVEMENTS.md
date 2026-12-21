# OpenStudio for Blender — Review of v0.1.1 and Improvement Plan

Review date: 2026-12-16. Source reviewed: `openstudio_blender-0.1.1.zip` (extracted to `src/`).
Baseline: the 7 standalone geometry tests pass. The OpenStudio SDK is not installed in the system Python, so SDK paths were reviewed by reading the code, not by running them.

---

## v1.0.0 release check (2026-12-20)

- **Package:** the manifest passes `blender --command extension validate`. The zip
  installs, and enabling and disabling it three times leaves no handlers, properties
  or panels behind. The code parses as Python 3.11 (Blender 4.2), but it was only run
  on Blender 5.3.1.
- **Without the OpenStudio SDK:** geometry, matching, validation and the summary work.
  Import and export say "OpenStudio SDK not installed. See Extension Preferences."
- **End to end:** a new 3-storey model (rooms and a corridor, NECB space types and
  construction set, 40 % WWR, thermostats, weather file) exports, re-imports and
  re-exports with the same counts and 0 validation issues. It translates to EnergyPlus
  with no errors or warnings, and **EnergyPlus 25.2 runs it to completion with 0 severe
  errors**. All 41 warnings are routine ones from the libraries and default outputs.
- **Fixed in this check:** the weather file chosen in step 1 was not attached to the
  exported model; the repository and zip had no GPL licence text.
- **Tests:** 63 headless Blender tests and the standalone geometry tests pass.

## v0.2.0 status (2026-12-16)

**Fixed:** B1–B9, B12 (Blender 5.x render API only; materials are still replaced), B13, B14, B15 (poll methods; tag-type redo option still open).
**Also found and fixed during v0.2:**
- `intersectSurfaces` raised a TypeError in SDK 3.11, so Intersect & Match never worked. It now uses an explicit `SpaceVector`.
- World matrices were stale right after import or *New Space from Mesh*, so *Match Surfaces* compared local coordinates.
- `blender_manifest.toml` failed Blender's validator (tagline and permission text over 64 characters).
- Duplicating an object with Shift+D copied its handle. The copy now becomes a new object on export.

**Tests:** `tests/test_roundtrip_blender.py` has 8 headless tests, all passing on Blender 5.3.1 with OpenStudio 3.11.0.
**Not verified:** a real simulation run. The OSW is generated and tested, but the OpenStudio CLI wasn't run.
**v0.2.1:** B10 and B11 are fixed. *New Space from Mesh* now welds vertices, merges coplanar or triangulated faces (optional), and computes outward normals over the whole closed mesh, checked by signed volume, so concave L/U shapes work. It warns about open meshes and non-planar faces. A new scene setting, **Ground Level**, decides the boundary: floors and walls entirely at or below it get Ground, everything else starts as Outdoors. The tests are now 12 headless + 9 standalone, all passing.

## v0.4.0 status (2026-12-16)

**Done:**
- Live Render By, with a legend of keys, face counts and editable colours (saved per mode).
- Show/hide filters by category and by story.
- Validation results in a clickable list that selects the object and face.
- Surface Search.
- Model Summary (floor area with multipliers, volume, WWR per facade, skylight ratio, area per story, in Metric or Imperial).
- Site latitude, longitude, time zone and elevation round-trip, plus *Set Site from Weather File*.
- North arrow overlay.

**Tests:** 30 headless Blender + 13 standalone, all passing.
**Not verified:** the north arrow drawing and panel layout in an interactive Blender session. Both were exercised headless only, where nothing is drawn.
**Next (v0.5, simulation):** a real CLI run, measures in the OSW, a results viewer, and opening the model in the OpenStudio Application.

## v0.3.0 status (2026-12-16)

**Done:**
- §2.2 decided and built: **one mesh per Space, one face per Surface**. Per-face integer attributes hold type, boundary and record id, and object records hold handle, name, construction and adjacency. Faces split or extruded in Edit Mode become new surfaces. Windows find their parent face geometrically on export.
- §2.3 model registry with dropdowns. §2.4 render modes now use a colour attribute, so user materials are untouched (this also closes the rest of B12). There are new modes for Building Story and Construction.
- New tools:
  - Create Spaces from Diagram
  - Add Windows by WWR
  - Set Attributes for Selected Spaces
  - New Thermal Zone per Space
  - New Zone/Story/Space Type
  - Edit Mode face inspector with Set Surface Type / Boundary / Construction
  - Validation of space enclosure, inward faces, and windows not on any face
- Export skips degenerate faces (for example from a zero-length extrude) with a warning instead of crashing.
- The *Tag as Sub-Surface* type is chosen in the operator itself (rest of B15).

**Tests:** 21 headless Blender + 11 standalone, all passing.
**Not changed:** shading surfaces and interior partitions stay as single-face objects under group empties. A v0.2 `.blend` with single-face Surface objects shows them as "legacy"; rejoin and use *New Space from Mesh*.
**Not verified:** UI panels in an interactive Blender session (draw code was exercised headless with a stand-in layout), and a real simulation run.

---

## 1. Bugs to fix first

| # | Where | Problem | Effect |
|---|-------|---------|--------|
| B1 | `core/osm_io.py` `export_osm` | Export builds a **brand-new `Model()`** every time. | Everything that isn't geometry in an imported OSM (constructions, materials, schedules, loads, space-type definitions, HVAC, measures, site location, design days) is **deleted** on save. The SketchUp plug-in edits the existing model in place and never does this. |
| B2 | `export_osm` pass 2 | `boundary_condition == "Surface"` is skipped and `setAdjacentSurface()` is never called. | All matching done by *Match Surfaces* is lost: interior walls are exported as `Outdoors`. |
| B3 | `export_osm` | Interior partitions are imported but **never exported**. | Interior partitions disappear when the model is saved. |
| B4 | `export_osm` | `construction_name`, `construction_set`, `floor_multiplier`, and sub-surface constructions are stored on objects but never written. Zone multiplier lives on `ThermalZone.setMultiplier`, not on Space. | These edits are silently dropped. |
| B5 | `operations.intersect_and_match_via_sdk` | Re-imports into the same scene without removing the existing objects. | Every object is **duplicated**, and B1 also discards non-geometry data. |
| B6 | `operations.run_openstudio_cli` | Runs `openstudio run -m model.osm -w weather.epw`. In the CLI, `-m` means `--measures_only` and `-w` means `--workflow` (an `.osw` file). | Simulation never runs correctly. It needs a generated `.osw` (`seed_file`, `weather_file`) and `openstudio run -w file.osw`. |
| B7 | `run_openstudio_cli` | Uses a blocking `subprocess.run`. | Blender freezes for the whole simulation. |
| B8 | `osm_io.import_osm` | Origin and rotation of `ShadingSurfaceGroup` and `InteriorPartitionSurfaceGroup` (`xOrigin`, `directionofRelativeNorth`, …) are ignored. Building-level shading is also not rotated by the building transform. | Shading and partitions appear in the wrong place when their group has a non-zero origin (common in models from other tools). |
| B9 | `osm_io._get_or_create_collection` | Collections are looked up by global name (`OS_Space_<name>`). | Importing twice, or importing into a file that already has a model, merges objects into old collections and creates duplicates. Import should clear or replace the old model, or ask first. |
| B10 | `operations.create_space_from_mesh` | Outward winding is decided by comparing the face to the **vertex centroid**. | Wrong for concave spaces (L, U, or courtyard shapes): some walls end up facing inward. Use `bmesh.ops.recalc_face_normals` on a closed manifold instead, and reject or warn on non-manifold meshes. |
| B11 | `create_space_from_mesh` | Ground detection uses `abs(z) < 0.05` in world coordinates. Triangulated or split coplanar faces are not merged. | Upper-floor slabs at z≈0 become Ground. Imported meshes from other tools produce many tiny triangle surfaces. |
| B12 | `core/materials.py` | Uses `mat.blend_method` (deprecated since Blender 4.2) and `mat.use_nodes` (deprecated in 5.0). The `hasattr` fallback is inverted. `obj.data.materials.clear()` wipes the user's own materials. | Transparency may not work on Blender 5.x, and user materials are destroyed when switching render mode. |
| B13 | `ui.py` | `sdk.is_available()` tries an import on **every panel redraw**. | When the SDK is missing, the UI lags because the import is retried constantly. Cache the result and add a "Re-check" button. |
| B14 | `blender_manifest.toml` / `README.md` | Both say version `0.1.0`, but the zip is `0.1.1`. | Confusing upgrades in Blender's extension manager. |
| B15 | `operators.py` | No `poll()` methods. Tag operators read the enum from the object instead of an operator property. | Buttons stay active in invalid contexts. Tagging a window can't choose its type in the redo panel. |

---

## 2. Architecture changes (they make the rest easier)

1. **Round-trip by handle (fixes B1–B4).**
   Keep the source `.osm` path. On export, load that model, update objects whose `os_handle` still exists, create new ones, and remove objects whose handle disappeared from the scene. A *New Model* starts from an empty or template model. This is how the SketchUp plug-in keeps HVAC and loads intact.

2. **Decide how a Space is represented in Blender.**
   Today each surface is its own Blender object with one polygon (works like SketchUp groups, but thousands of objects get slow, and drawing in edit mode doesn't create surfaces).
   Recommended: **one mesh per Space, one face per Surface**, with per-face attributes (`os_surface_type`, `os_boundary`, `os_handle`, `os_construction`). Windows and doors stay as separate child objects, or are stored as faces flagged as sub-surfaces. Benefits: you draw in Edit Mode like in SketchUp, Blender's own normals/merge/dissolve tools work, and it's faster. Changing this is a big job, so it's best done early.

3. **Model-level data registry.**
   Thermal zones, stories, space types, and construction sets are currently free-text strings on each object, so a typo silently creates a new zone. Store them as `CollectionProperty` lists on the scene (filled on import or from a template) and use dropdowns / `prop_search` in the inspector.

4. **Live render mode.**
   Use viewport `color_type = 'OBJECT'` or attribute colors driven by an `update=` callback, instead of swapping materials. Switching modes becomes instant and user materials are kept.

---

## 3. SketchUp plug-in features that are missing

Grouped by priority for a "build an .osm in Blender" workflow.

### High — core modeling
- **New OpenStudio Model / from template.** Start an empty model or load the OpenStudio standards templates (DOE reference space types, constructions, schedules).
- **Create Spaces from Diagram.** Select flat floor-plan faces, give floor-to-floor height and number of floors, and get one space and story per footprint per floor. This is the most-used SketchUp tool.
- **Add windows by Window-to-Wall Ratio** (with sill height and offset), using the SDK's `Surface.setWindowToWallRatio`.
- **Project / snap loose faces onto surfaces as sub-surfaces.** Auto-find the coplanar parent, check the window is inside the parent, and fix winding to match.
- **Intersect & Match inside Blender**, plus Match / Unmatch **selected** surfaces, with handles kept stable (fixes B5).
- **Set Attributes for Selected Spaces.** Bulk-assign zone, story, space type, construction set, and multiplier.
- **New Thermal Zone / Building Story / Space Type**, including "one zone per space".

### Medium — inspection and QA
- More render modes: **Construction**, **Building Story**, **Interior partitions**, **Data value** (results). Add a color legend.
- **Show/hide filters** (shading, sub-surfaces, interior partitions, per story). Clipping by story is very useful in Blender.
- **Surface Search** (filter by type, boundary, construction, and select the matches).
- Validation that **selects or marks the offending objects** and lists them in a UI list. Add checks for: sub-surface coplanar with and inside its parent, enclosed or convex spaces, unmatched interior surfaces, duplicate names.
- **Model summary:** floor area per story, conditioned area, WWR per orientation, surface counts.
- **Building north arrow** gizmo and site location (lat/long, time zone, elevation).
- **IP / SI units** toggle for inputs.

### Medium — simulation
- Correct CLI workflow through a generated `.osw` (fixes B6), run in the background with a progress/log panel (fixes B7), and a button to open `eplustbl.htm` / `reports/` when it finishes.
- Pick measures from a folder and add them to the `.osw`.
- **Launch OpenStudio Application** on the current `.osm` to edit HVAC and loads.

### Lower
- Daylighting controls, illuminance maps, glare sensors, luminaires as placeable objects.
- Import **gbXML** and **IDF** geometry, and export gbXML (the SDK has translators for both).
- Merge geometry into an existing model without touching HVAC (falls out of the round-trip work in §2.1).
- Results visualization: color surfaces by values from `eplusout.sql`.

---

## 4. Packaging and developer experience
- Add an **"Install OpenStudio SDK" button** in preferences that runs `pip install openstudio==3.11.0 --target <extension user dir>` with Blender's Python. Or ship per-platform wheels through the manifest `wheels = [...]` (`blender --command extension build --split-platforms`).
- Single source of truth for the version (manifest), shown in the panel.
- Tests:
  - a headless Blender **round-trip test**: import a sample OSM → export → compare surface count, area, adjacency, and constructions;
  - tests for concave-space winding and window-in-parent checks.
- Put the project under **git** (the folder is not a repo yet) and add a `build.ps1` that zips the extension.

---

## 5. Suggested order of work

1. **v0.2 — data safety:** B1–B6, B9, B14 + round-trip export + round-trip test.
2. **v0.3 — modeling parity:** space representation decision (§2.2), model registry and dropdowns, Create Spaces from Diagram, WWR windows, bulk attributes.
3. **v0.4 — QA & visualization:** live render modes + legend + filters, selectable validation results, model summary.
4. **v0.5 — simulation:** OSW runner in the background, measures, results viewer, launch OpenStudio Application.
