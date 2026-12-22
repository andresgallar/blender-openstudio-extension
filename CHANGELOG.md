# Changelog

## 1.0.1 (2026-12-21): OpenStudio SDK bundled

- **Nothing else to install:** the OpenStudio SDK 3.11.0 now comes inside the extension
  (its official wheel from PyPI), so the PowerShell `pip install` step is gone. This is
  also what extensions.blender.org requires.
- **Windows, Blender 5.1 or newer.** The package is Windows 64-bit only for now, because
  the macOS and Linux SDK packages haven't been tested; Blender 5.1+ because the bundled
  SDK is built for its Python 3.13.
- The *Extra Python Site-Packages* preference is gone; the extension no longer changes
  Python's import path.
- **Fix:** Validate Geometry no longer says "Space is not enclosed" for a closed room
  whose walls were split where its neighbours meet, and Validate and Match Surfaces are
  about 5 times faster on large imported models.

## 1.0.0 (2026-12-20): first release

- **Sidebar in modelling order:** OpenStudio Model, then 1 Building & Site, 2 Create
  Spaces, 3 Space Types & Zones, 4 Windows & Shading and 5 Match & Check, then the
  Inspector, Render By & Show and Model Summary. Building settings and the site are in one
  panel. Matching, validation and finding surfaces are together.
- **Standard thermostats (step 6):** *Apply Standard Thermostats* gives each thermal zone
  the NECB 2020 or ASHRAE 90.1-2019 heating and cooling setpoint schedules of its space
  type (the type with the most floor area in a shared zone). Step 6 and the Inspector
  show the thermostat and its setpoints; export writes them to the zones, and import
  reads them back.
- **Building defaults in step 1:** *Choose Standard Space Type…* and *Choose Standard
  Construction Set…* open the NECB / ASHRAE pickers directly, instead of an empty list
  in a new model. The list of the model's own items still shows once it has any.
- **A shorter sidebar:** steps 1-6 start closed and only one is open at a time (a
  preference keeps several open). *Show / Hide* and *View Options* in Render By & Show
  are closed by default, and a closed Show / Hide says what is hidden. A long legend
  scrolls instead of filling the sidebar.
- **Fix:** the weather file chosen in step 1 is now attached to the exported model, so
  it runs in the OpenStudio Application without picking it again. Importing a model
  fills in its weather file when the file is on this computer.
- Clearer messages: *Apply Standard Thermostats* says to assign NECB or ASHRAE space
  types first when no zone has one, and step 5 says "No issues at the last check".
- A *Support Development* link (GitHub Sponsors) in the extension's Preferences and
  the READMEs.
- The GPL-3.0 licence text is included in the repository and in the zip.
- **Fix:** a floor copied with `Shift+D` and dragged up could end up on two stories
  (rooms on one, the corridor on the next), so Model Summary showed twice as many
  stories. Copies at one height now always share a story, and leftover story names are
  removed. New *Stories by Floor Height* (step 3 and Model Summary) renumbers the
  stories of an existing model from the lowest floor up.
- Model Summary lists stories from the lowest floor up (*Story 2* before *Story 10*),
  and the window-to-wall table shows one facade per row.
- **Fix:** Validate Geometry no longer reports "partly touches" for an L- or U-shaped
  room next to another room, or on the floor above. Faces that really overlap in part
  are still reported.
- **Fix:** Validate Geometry no longer reports "partly touches" between a corridor (an
  outline with many points in a line, as drawn from a DXF plan) and the room beside it
  on the floor above or below.
- **Match Surfaces or Intersect & Match:** both buttons say in their tooltip when to use
  them, and step 5 has a short note. Match Surfaces now ends with "No partial overlaps:
  Intersect & Match is not needed", or says how many faces need it.
- **Spaces in the same place:** a copy left where the original is (a cancelled Shift+D)
  is reported once by Validate Geometry and Match Surfaces, instead of as faces that
  "touch but are not matched".
- **Fix:** Match Surfaces now unmatches faces that no longer line up after a space was
  moved, then matches them again where they fit.
- **Clearer interface:**
  - Disabled buttons say why in their tooltip.
  - Tool results show in Blender's status bar and fade, instead of staying at the top of
    the sidebar. Notes and hints wrap to the sidebar width.
  - Labels are short enough not to be cut off.
  - A new model shows where to start.
  - With several spaces selected, the Inspector offers Set Attributes for all of them.
- **Surface names:** every surface is named ("Surface 218") as soon as it exists, also
  on Shift+D copies, instead of on export. The Inspector shows and edits the clicked
  face's name, and shows the matched partner's name and space on their own lines.
  **Find Surface by Name** lists every name and selects the one you pick.
- **Thermal zones made visible:**
  - Step 3 shows how many zones the model has, and warns about spaces without one.
  - *Show Zones in Colour* switches Render By to Thermal Zone.
  - New Thermal Zone per Space explains when every space already has a zone.
  - Validate Geometry lists spaces without a zone, because those are not simulated.
- **Fix:** after the first Add Windows by WWR, walls were drawn with gaps and grey strips
  until a second run.
- **Inspector:**
  - It shows just the construction a surface or window uses, without where it is
    inherited from. A window's *Change* picker sets a construction of its own.
  - Clicking a wall in Edit Mode lists its windows and doors. Click one to select it.
- **Windows drawn in wall openings:** the viewport draws each wall with an opening where
  its windows are, and Blender draws the windows in them, lit like the wall. This
  replaces the v0.4 overlay, which looked flat and let far windows show through roof
  edges. Display only (*Windows Without Flicker*).
- **No more flicker on shared walls:** only one of each matched pair of surfaces is
  drawn. This is display only and on by default (*Draw Shared Surfaces Once*).

## 0.6.x

- **0.6.2:**
  - Set Attributes picks standard space types and construction sets by standard,
    building type or climate zone.
  - Render By Construction shows inherited constructions.
  - Face Orientation paints outward faces blue and inward faces red.
  - Add Windows by WWR has an optional window height.
  - The Inspector shows a space's height.
- **0.6.1:**
  - Hiding surfaces and Render By work in Edit Mode.
  - The Inspector shows the inherited construction and where it comes from.
  - Set Attributes opens with the active space's values and searches the standards.
  - Shift+D copies become new spaces, with new zones, their windows and stories that
    follow their height.
- **0.6.0:**
  - Hide roofs, ceilings, floors or walls.
  - Matched-surface inspection and checks.
  - Room Faces from Plan for walls drawn as two lines.

## 0.5.0 and earlier

- **0.5:** X-Ray, Isolate Selected Spaces, the rest of the model shown as wireframe while
  editing, Open in OpenStudio.
- **0.4:**
  - Render By legend and colours.
  - Validation list.
  - Surface Search.
  - Model Summary.
  - Draw Window, and windows drawn on top.
  - NECB 2020 and ASHRAE 90.1-2019 libraries.
  - Room Faces from Plan.
  - The SDK found in `~/openstudio-sdk`.
- **0.3:**
  - One mesh per space.
  - Create Spaces from Diagram.
  - Add Windows by WWR.
  - Zones, stories and space types.
- **0.2:** round-trip editing of a linked `.osm`, and fixes from the review of 0.1.1.
