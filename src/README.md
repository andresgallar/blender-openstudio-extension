# OpenStudio for Blender (v1.0.0)

A Blender Extension that couples Blender 3D geometry authoring with the OpenStudio 3.11.0 SDK, modeled after the OpenStudio SketchUp Plug-in. Tested on Blender 5.3.1; it declares Blender 4.2 as its minimum.

## The sidebar (v1.0)

`N` in the 3D viewport, **OpenStudio** tab. Panels follow the modelling order:
**OpenStudio Model** (import, export, Open in OpenStudio), **1 Building &
Site**, **2 Create Spaces**, **3 Space Types & Zones**, **4 Windows & Shading**, **5 Match &
Check** (matching, validation, Find Surface by Name, Surface Search), **6 Thermostats**, then the
**Inspector**, **Render By & Show** and **Model Summary**. Steps 1-6 start closed, and
opening one closes the others, so only the step you work on is expanded (Preferences:
*Keep Several Workflow Steps Open* to change this). The *Show / Hide* and *View Options*
parts of Render By & Show are closed too; a closed Show / Hide says what is hidden.
Disabled buttons say why in their tooltip. Long messages wrap to the sidebar width.

## Support the project

The extension is free and open source. To help maintain it, you can
[sponsor its development on GitHub](https://github.com/sponsors/andresgallar). There is
also a link in **Edit → Preferences → Add-ons → OpenStudio for Blender**.

## Requirements

- **Blender**: 5.3.1 (or 5.2 LTS / 4.2+; Python 3.13 on Blender 5.1+)
- **OpenStudio Python SDK**: `openstudio==3.11.0`
- **Optional**: the [OpenStudio Application](https://openstudiocoalition.org/) (1.11 for OpenStudio 3.11), for **Open in OpenStudio**

## Installation

1. **Install the Extension ZIP in Blender**
   - Open Blender → **Edit → Preferences → Get Extensions**
   - Click the dropdown arrow (top-right) → **Install from Disk...**
   - Select `openstudio_blender-1.0.0.zip` and enable **OpenStudio for Blender**.

2. **Install the OpenStudio Python SDK**

   The package must match Blender's Python (3.13 for Blender 5.1+). The `Python` folder
   that comes with the OpenStudio Application installer does **not** work: it is built
   for Python 3.12.

   - **Windows (recommended):** install with Blender's own Python into a folder in your
     user profile. This needs no administrator rights and survives Blender updates.
     In PowerShell:
     ```powershell
     & "C:\Program Files\Blender Foundation\Blender 5.3\5.3\python\bin\python.exe" -m pip install --target "$env:USERPROFILE\openstudio-sdk" openstudio==3.11.0
     ```
     The extension finds this folder by itself (v0.4.6+), also after you remove and
     reinstall it. Only if you installed somewhere else: **Edit → Preferences → Add-ons →
     OpenStudio for Blender → Extra Python Site-Packages**, enter that folder, and click
     **Re-check OpenStudio SDK**.

     In PowerShell, a quoted program path needs `&` in front of it. On Windows,
     Blender's Python is `python.exe` (there is no `python3.13`).
   - **Linux / macOS, into Blender's bundled Python:**
     ```bash
     "<blender-dir>/5.3/python/bin/python3.13" -m pip install openstudio==3.11.0
     ```
   - **Linux / macOS, external virtualenv:**
     ```bash
     python3.13 -m venv ~/openstudio-venv
     ~/openstudio-venv/bin/pip install openstudio==3.11.0
     ```
     Then in Blender: **Edit → Preferences → Get Extensions → OpenStudio for Blender → Extra Python Site-Packages**, point it to `~/openstudio-venv/lib/python3.13/site-packages` (or `Lib\site-packages` on Windows).

3. **Optional: OpenStudio Application**
   - **Open in OpenStudio** finds the newest installed OpenStudio Application by itself
     (e.g. `C:\openstudioapplication-1.11.1\bin\OpenStudioApp.exe`). If yours is somewhere
     else, set **OpenStudio Application** in Extension Preferences.

## Running Tests

Run the standalone geometry unit tests with any Python 3 environment:

```bash
python3 -m unittest tests/test_geometry_standalone.py
```

Run the headless Blender round-trip tests (needs the OpenStudio SDK importable by Blender;
`--python-use-system-env` makes Blender honour `PYTHONPATH`):

```bash
PYTHONPATH=<folder containing openstudio> blender --background --factory-startup --python-use-system-env --python tests/test_roundtrip_blender.py
```

Build the installable zip:

```bash
blender --command extension build --source-dir . --output-dir ..
```

Smoke-test extension registration inside headless Blender:

```bash
blender --background --python-expr "import bpy; bpy.ops.preferences.addon_enable(module='bl_ext.user_default.openstudio_blender'); print('Loaded OK')"
```

## Modeling guide

New to Blender? [`docs/MODELING_GUIDE.md`](../docs/MODELING_GUIDE.md) in the repository has
learning resources and tested recipes: footprint to building, core and perimeter zones,
gable, hip and shed roofs, windows, shading and checking the model.

## How spaces work (v0.3)

Each OpenStudio **Space is one Blender mesh; every face is a Surface**. Model in Edit Mode
as usual (extrude, knife, loop cut, inset): new faces become new surfaces on export.

- **Surface type** and **boundary condition** default to *Auto*: the type follows the face
  normal, and the boundary is Ground at or below the scene **Ground Level**, else Outdoors.
  *Match Surfaces* sets shared faces to Surface. Override them per face in Edit Mode from
  the Inspector (Set Surface Type / Set Boundary Condition / Set Construction).
- **Windows, doors and skylights** are separate single-face objects. They only need to lie
  on a space face; the parent surface is found on export, and the winding is corrected.
- **Shading surfaces and interior partitions** are single-face objects under group empties.
- **Render By** colours faces with a colour attribute (Solid view, *Attribute* colour);
  your own materials are not touched.

Modeling tools: **Room Faces from Plan** (one flat face per enclosed room from the lines
of a floor plan, e.g. an imported DXF; with *Walls Drawn as Two Lines*, rooms are moved
to the wall centre lines so neighbours touch; see the modeling guide, section 11), **Create Spaces from Diagram** (extrude flat faces by floor height and
number of floors, with stories, optional zone per space and matching), **Add Windows by
WWR** (OpenStudio `setWindowToWallRatio`, with sill height; or with a fixed window
height, the width following from the ratio, centred on the wall), **Draw Window** (drag a
rectangle on a wall or roof, or click for a standard size; then set width, height, sill
and position in the *Draw Window* panel at the bottom left of the viewport), **Set Attributes for Selected
Spaces** (opens with the active space's values; Space Type and Construction Set also search
the standards libraries, or pick from them by building type or climate zone), **New Thermal Zone per Space**, and **New Zone / Story / Space Type**. Zones,
stories, space types, construction sets and constructions are picked from dropdowns that
are filled from the imported model.

**Copying spaces** with Blender's own `Shift+D` (v0.6.1): copies become new OpenStudio
objects. Model handles are cleared, matches between copied faces are re-pointed to each
other (others dropped), copied spaces get new thermal zones and bring their windows,
shading and partitions along, and while a copied space stays selected its story follows
its height (an existing story at that height, or the next "Story N"). Faces separated
with `P` keep their identity and matches.

## Standard space types and construction sets (v0.4.4)

*3 Space Types & Zones ▸ Standard Space Type* and *Standard Construction Set* assign items from
two bundled libraries, generated from [openstudio-standards](https://github.com/NatLabRockies/openstudio-standards):

| Library | Space types | Construction sets |
| --- | --- | --- |
| **NECB 2020** | 307: 34 whole-building types and 273 space functions | 6, one per NECB climate zone (4, 5, 6, 7A, 7B, 8), U-values from NECB 2020 Table 3.2.2.x by HDD |
| **ASHRAE 90.1-2019** | 263, by prototype building type | 133: 19 climate zones (0A-8) × 7 wall/roof/category combinations |

Pick the standard, then a building type and space type (or a climate zone and
construction), and apply it to the **selected spaces** or as the **building default**
(used by every space that has none). The building defaults are also in
*1 Building & Site*. Space types carry people, lighting, equipment, outdoor air, schedules
and the standard's rendering colour (90.1; NECB has none). Nothing is copied into the
model until export: then only the items used are cloned in, with their schedules,
constructions and materials, shared rather than duplicated. NECB 2020 space types also
carry infiltration; ASHRAE 90.1-2019 ones don't (openstudio-standards sets it per space).

**6 Thermostats** (v1.0): *Apply Standard Thermostats* gives each thermal zone the heating
and cooling setpoint schedules of its standard space type: 11 NECB 2020 thermostats and 43
ASHRAE 90.1-2019 ones, added to the libraries by `tools/add_thermostats_to_library.rb`.

Sources: 90.1-2019 from the `develop` branch (openstudio-standards 0.8.7, commit 2094994);
NECB 2020 from openstudio-standards 0.8.5 bundled with OpenStudio 3.11.0, whose NECB 2020
data is identical to the `nrcan_nrc` branch (commit 327689b). 90.1-2019 is the newest 90.1
in openstudio-standards. NECB construction names carry a U-value label one decimal off
(e.g. `U=0.190` for 1.90 W/m²K); the values themselves are correct. Regenerate with
`tools/build_standards_library.rb` (see its header).

## Inspecting the model (v0.4 to v0.6.1)

- **Hide surfaces by kind** (Render By & Show ▸ *Surfaces*): Roofs, Ceilings, Floors,
  Exterior Walls and Interior Walls toggles. Hiding roofs and ceilings lets you look into
  the spaces from above. Display only (a viewport-only Geometry Nodes modifier, *OS Hide
  Surfaces*): the mesh and the export are unchanged. In Edit Mode the space being edited
  hides those faces as `H` does (only the faces hidden by the toggles are shown again).
  Hiding exterior walls also hides windows and doors; hiding roofs hides skylights.
  Render By colours the space being edited too.
- **Inherited construction**: for a face (Edit Mode) or window without a construction of
  its own, the Inspector shows the construction it inherits and the construction set it
  comes from (space, space type, story, building). Contents of library sets are in the
  library index (`tools/index_construction_sets.py`); those of an imported model's sets
  are read on import.
- **Surface names**: in Edit Mode the Inspector shows the clicked face's OpenStudio name
  (editable; every surface is named "Surface N" as soon as it exists, unique across the
  model, and export keeps the name), and for a matched face the partner's name and space on
  their own lines. **Find Surface by Name** (5 Match & Check) lists every surface,
  window, door, shading and partition name and selects the one you pick.
- **Draw Shared Surfaces Once** (*View* box, on by default): of each matched pair (two
  faces in the same place), only the face of the space whose name sorts first is drawn,
  as long as that space is shown with filled faces; this removes the flicker of interior
  walls and floors. Display only, through the same viewport-only modifier as hiding.
- **Matched surfaces**: in Edit Mode the Inspector shows what a Surface-boundary face is
  matched to. **Select Matched Surface** (Inspector or 5 Match & Check) opens the matched
  space too and selects the partner faces. **Validate Geometry** now also lists faces
  whose Surface boundary has no partner, faces that touch another space but are not
  matched (run *Match Surfaces*), and faces that only partly touch (run *Intersect &
  Match (SDK)*).

- **Isolate Selected Spaces** (Render By & Show): shows only the selected spaces, with
  their windows and shading; select a window to isolate its space. **Show All** brings
  everything back.
- **While Editing** (*View* box): while a space is in Edit Mode (`Tab`), the rest of the
  model is shown as **Wireframe** (default; you can still snap to it), **Hidden**, or as
  usual (**Show**). It comes back when you leave Edit Mode, also after saving in Edit Mode.
- **X-Ray** (*View* box, or `Alt+Z`): see through walls, and select faces behind them in
  Edit Mode. *Alpha* sets how see-through.

- **Render By ▸ Construction** colours every face by the construction it gets, inherited
  ones included; *(no construction)* when no construction set covers it. **Face
  Orientation** paints faces that point outward blue and inward red (a ray test against
  the space's own faces; windows are compared with their wall), with counts in the
  legend. Blender's own Face Orientation overlay is not used: since Blender 4.2 it draws
  outward faces transparent.
- **Inspector ▸ Height**: a space's height and floor level, in Object Mode.
- **Render By & Show**: the legend lists every colour key with its face count. Click a
  swatch to change a colour (saved per mode; *Reset Colours* undoes it). Colours update
  live when you change a zone, story, space type, construction or sub-surface type, and
  when you leave Edit Mode. *Show* toggles spaces, windows & doors, shading and interior
  partitions, or shows **only one story**.
- **Windows** don't flicker: in the viewport each wall is drawn with an opening where its
  sub-surfaces are (a hidden helper mesh in *OpenStudio Display (automatic)*, joined in by
  the spaces' display modifier), and Blender draws the windows in them with the wall's
  lighting. A space in Edit Mode, or a wall whose openings overlap, falls back to an
  overlay that draws the windows over the wall (*Windows Without Flicker* under Render By
  & Show; display only, the geometry and export are unchanged). *Add Windows by
  WWR* applies to the whole building, one story, the selected spaces, or the walls
  selected in Edit Mode.
- **Validation**: results appear in a list; click one to select its object and face.
- **Surface Search**: select surfaces, windows, shading or partitions by type, boundary,
  facing (N/E/S/W, using the North Axis), construction, space, story or zone. Surfaces
  open in Edit Mode with the matching faces selected.
- **Model Summary**: floor area (with zone multipliers), volume, exterior wall, window and
  roof areas, window-to-wall ratio per facade, skylight ratio and floor area per story,
  in the scene's unit system (Metric or Imperial).
- **1 Building & Site**: latitude, longitude, time zone and elevation round-trip with the
  `.osm`; *Set Site from Weather File* reads them from the `.epw`, and export attaches
  the weather file to the model. *Show North Arrow* draws true north in the viewport.

## Round-trip editing (v0.2)

Importing an `.osm` links the scene to that file. **Export updates the linked model in place**
(objects are matched by OpenStudio handle), so constructions, loads, schedules, space-type
definitions and HVAC are preserved; deleted Blender objects are removed from the model.
Untick **Keep Model Data** in the export dialog to write geometry into a brand-new model.

## Included Capabilities

- **Import / Export `.osm`** (`File → Import/Export → OpenStudio Model (.osm)` and N-panel)
  - Buildings, Sites, Spaces (with origin & north axis), Building Stories, Thermal Zones, Space Types
  - Surfaces (`Wall`, `Floor`, `RoofCeiling`), Sub-Surfaces (Windows, Doors, Skylights), Shading Surfaces, Interior Partitions
- **Viewport Render By** modes: Surface Type, Boundary Condition, Thermal Zone, Space Type, Building Story, Construction, Face Orientation
- **Authoring Tools**: New Space from Mesh (welds vertices, merges coplanar/triangulated faces, outward normals for concave shapes, Ground/Outdoors from the scene **Ground Level**), Tag as Sub-Surface, Tag as Shading Surface, Flip Normals
- **Geometry QA**: Planarity, duplicate vertex, and degenerate face validation; interior surface matching; SDK-backed `intersectSurfaces` + `matchSurfaces`
- **Open in OpenStudio**: saves the model to its linked `.osm` (asking for a file the
  first time) and opens it in the OpenStudio Application, for loads, HVAC and simulation
