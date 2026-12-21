# Modeling a building for OpenStudio in Blender

A practical guide to drawing energy-model geometry with the OpenStudio for Blender
extension. It assumes you have never modeled in Blender before. Every recipe below was
checked by exporting the result to an `.osm` with extension v0.4.

All the extension's tools are in the 3D viewport sidebar: press `N`, then open the
**OpenStudio** tab.

---

## 1. Learn the Blender basics first (about 2–3 hours)

| What | Where |
| --- | --- |
| Interface, navigation, selecting, moving | Blender Studio, *Blender Inside Out*, free *Getting Started* lessons: <https://studio.blender.org/training/blender-inside-out/chapter/560414b8044a2a00c4a6dad9> |
| Same, as one free course | CG Cookie, *Blender Basics* (made for 4.5 LTS; the basics still apply): <https://cgcookie.com/courses/blender-basics-an-introduction-to-blender-3d-4-5-lts> |
| The Edit Mode tools used here | Blender manual, toolbar: <https://docs.blender.org/manual/en/latest/modeling/meshes/tools/toolbar.html> and Knife: <https://docs.blender.org/manual/en/latest/modeling/meshes/editing/mesh/knife_topology_tool.html> |
| Building-style practice | Box modeling buildings: <https://www.blender3darchitect.com/modeling-for-architecture/basic-tutorial-on-how-to-model-buildings-with-box-modeling> and a small dimensioned house: <https://www.instructables.com/Basic-Open-Plan-Tiny-Home> |

Most architecture tutorials are made for rendering. **Skip anything about wall thickness,
Solidify, Bevel or Boolean-cut openings**: an energy model needs none of them.

## 2. Rules for energy-model geometry

1. **One closed box per space, with no wall thickness.** Each face of the box is one
   OpenStudio surface: floor, walls, roof or ceiling.
2. **Neighbouring spaces touch.** A shared wall or floor is two faces in exactly the same
   place, one in each space. *Match Surfaces* turns those pairs into interior surfaces.
3. **Every face must be flat.** *Validation* flags faces that aren't.
4. **Never cut holes for windows.** A window is a separate flat object lying on a wall
   face, inside its edges.
5. **Floors at Z = 0 touch the ground.** Floors at the scene's *Ground Level* get the
   *Ground* boundary automatically. A default Blender cube is centred on the origin, so
   lift it with `G Z 1 Enter` first.
6. **Normals point outward.** Use *Render By ▸ Face Orientation* to check: blue faces
   point outward, red ones inward (the legend counts them). Fix red ones with
   **Flip Normals**.

## 3. Controls you will use constantly

| Keys | Does |
| --- | --- |
| `Tab` | Switch between Object Mode and Edit Mode |
| `1` `2` `3` (Edit Mode) | Select vertices / edges / faces |
| `G` `R` `S` then `X` `Y` or `Z`, a number, `Enter` | Move / rotate / scale exactly, e.g. `G X 5 Enter` moves 5 m along X |
| `E` then a number | Extrude, e.g. `E Z 3 Enter` |
| `I` | Inset a face (makes a smaller face inside it plus a ring of faces) |
| `Ctrl+R` | Loop cut (splits a ring of faces all the way round) |
| `K` | Knife: draw new edges across faces. `Enter` to finish |
| `M` | Merge vertices (*At Center*, *By Distance*, ...) |
| `Shift+D` | Duplicate (right-click cancels the move, leaving the copy in place) |
| `P` (Edit Mode) | Separate the selection into its own object |
| `N` | Sidebar: exact coordinates and dimensions; the **OpenStudio** tab |
| `Shift+Tab` | Snapping on/off. Pick *Vertex* to snap corners together |
| `Alt+Z` | X-ray: see and select through faces |
| `/` | Isolate the selected object; press again to come back |
| `H` / `Alt+H` | Hide / unhide |
| Numpad `7` `1` `3` | Top / front / right view |
| `F3` | Search any command by name |

Set your units in *Properties ▸ Scene ▸ Units* (Metric or Imperial). The extension's
summary uses the same system.

## The OpenStudio sidebar

Press `N` in the 3D viewport and click the **OpenStudio** tab. The panels follow the order
you build a model in:

| Panel | What it is for |
| --- | --- |
| **OpenStudio Model** | Import, Export, Open in OpenStudio |
| **1 Building & Site** | Name, north, location and weather file, default space type and construction set, ground level |
| **2 Create Spaces** | Room Faces from Plan, Create Spaces from Diagram, New Space from Mesh |
| **3 Space Types & Zones** | Standard space types and construction sets, zones, stories, multipliers |
| **4 Windows & Shading** | Add Windows by WWR, Draw Window, tag windows and shading |
| **5 Match & Check** | Match Surfaces, Intersect & Match, Validate Geometry, find surfaces |
| **6 Thermostats** | Standard heating and cooling setpoint schedules for every thermal zone |
| **Inspector** | The selected space, window or face: names, type, boundary, construction |
| **Render By & Show** | Colours, legend, hiding surfaces, X-Ray |
| **Model Summary** | Areas, volume, window-to-wall ratios |

Steps 1 to 6 start closed. Click a step to open it; the step that was open closes, so
the sidebar only shows what you are working on. To keep several steps open at once, turn
on *Keep Several Workflow Steps Open* in *Edit ▸ Preferences ▸ Add-ons ▸ OpenStudio*.
In **Render By & Show**, *Show / Hide* and *View Options* are closed too. When something
is hidden, the closed *Show / Hide* header says what (for example "hidden: roofs"). A
long legend scrolls.

Results of the tools ("Created 36 spaces…") appear for a few seconds in Blender's
status bar at the bottom of the window; the **Info** editor (any area's *Editor Type ▸
Info*) keeps them all. `Ctrl`+click a panel header to open it and close all the others. A greyed-out button
tells you why in its tooltip (hover over it), e.g. *Select spaces in Object Mode first*.

## 4. Fastest route: floor plan → building

1. `Shift+A ▸ Mesh ▸ Plane`, then `Tab` into Edit Mode.
2. Shape the footprint. Move corners with `G`, and add wings by selecting an edge and
   extruding it with `E`. Keep the plane at Z = 0.
3. **Divide it into zones.** Every face of the plane becomes its own space:
   - **Core and perimeter:** select the whole face and `I` (Inset). Type the perimeter
     depth, e.g. `I 4.5 Enter`. You get a core face and four perimeter faces.
   - **Any other split:** `K` (Knife) or `Ctrl+R` (Loop Cut).
4. `Tab` back to Object Mode. With the plane selected, click
   **2 Create Spaces ▸ Create Spaces from Diagram**. Set the floor-to-floor height and
   the number of floors.

You get one space per face per floor, with stories, a thermal zone per space, and all
shared walls and floors matched. The plane is hidden, not deleted.

*Checked: a 30 × 20 m plane inset by 4 m, two floors → 10 spaces, 21 matched pairs, no
validation issues.*

## 5. One box per space

1. `Shift+A ▸ Mesh ▸ Cube`. Size it in the `N` panel (*Dimensions*) and place it with
   its floor at the right height.
2. **New Space from Mesh** turns it into a space.
3. Put the next box against it so the touching faces coincide (snap with `Shift+Tab` set
   to *Vertex*), then **Match Surfaces**.
4. If two walls only partly overlap, for example a small room against a long wall, run
   **Intersect & Match (SDK)**. It splits the faces so the overlapping parts match.

Any closed mesh works, not just boxes: an L-shaped room or a sloped-roof attic is fine as
long as it is closed and every face is flat.

## 6. Sloped roofs

Edit the top-floor space (`Tab`). The extension re-reads face types when you leave Edit
Mode: any face tilted less than 60° from horizontal becomes a roof.

**Shed (mono-pitch).** Edge mode (`2`). Select the top edge along the high side, then
`G Z 1.5 Enter`. The roof tilts and the two side walls become trapezoids.

**Gable.**
1. Edge mode. Select the **two short top edges** (the future gable ends).
2. Right-click ▸ **Subdivide**. This adds the ridge edge across the top face.
3. Select only the new ridge edge and `G Z 2 Enter`.

The result has two roof faces and two five-sided gable walls.

**Hip.**
1. Face mode (`3`). Select the top face and inset it, e.g. `I 3 Enter`, using half the
   building width.
2. `S Y 0 Enter` collapses the middle face into a line. Use `S X 0` if the building is
   long in Y.
3. `M ▸ By Distance` merges the doubled points.
4. `G Z 2 Enter` raises the ridge.

The result has two trapezoid roof faces and two triangular hip faces; the walls are
unchanged.

**Avoid raising a single corner:** a four-sided face with one corner moved is no longer
flat. If you need it, split that face in two with `K` (or `Ctrl+T` to triangulate) and
run *Validate Geometry* again.

## 7. Windows, doors and skylights

A window is its **own object** lying on a wall, not part of the space's mesh. You shape
it in Edit Mode, but you tag it in **Object Mode**.

**By window-to-wall ratio.** Click **Add Windows by WWR**, set the ratio and sill
height, and choose what it applies to. By default OpenStudio makes each window a band
across the wall, as tall as the ratio needs. Tick **Window Height** to fix the height
instead: each window is then that tall, as wide as the ratio needs, and centred on the
wall. If a wall is too narrow for the ratio at that height, its window is made as wide
as the wall allows, and the message says how many walls that happened to.

| Apply To | How to select first |
| --- | --- |
| *Whole Building* | Nothing |
| *One Story* | Nothing; pick the story in the dialog |
| *Selected Spaces* | Click spaces in Object Mode |
| *Selected Walls* | `Tab` into a space, press `3`, and click walls (`Shift`-click for more) |

The dialog preselects the option that matches your selection. It adds one centred
window per exterior wall. Floors, roofs and interior walls are ignored. With *Replace
Existing Windows* on, a wall's old windows are removed first. Walls that have a door
are skipped.

**Draw Window.** Click **Draw Window**, then in the viewport:

- **Drag** a rectangle on a wall. The wall under the mouse is outlined in yellow and the
  window is previewed in blue. Release to place it.
- Or **click** once for a standard window: 1.2 × 1.5 m with a 0.9 m sill, centred on the
  click.
- `Esc` or right-click cancels. You can still orbit, pan and zoom while drawing.

The window is created, tagged and attached to the wall. To set exact sizes, open the
**Draw Window** panel at the bottom left of the viewport (it appears after drawing):
*Type* (window, door, skylight...), *Width*, *Height*, *Sill Height* (from the bottom of
the wall) and *From Left Edge* (seen from outside). Choose *Door* there and set the sill to
0 for a door. A window on a roof becomes a skylight. Windows are kept inside the wall,
and floors are refused. Click **Draw Window** again for the next one.

**By hand.** Any flat face works, for example one copied from the wall:
1. Edit the space (`Tab`), face mode (`3`), and click the wall.
2. `Shift+D`, then right-click to drop the copy in place.
3. `P ▸ Selection`: the copy becomes its own object. `Tab` out.
4. Select the new object, `Tab` in, select all (`A`), then shrink it on the wall with
   `S 0.6 Enter`. Move it with `G Z` (sill height) or `G X` / `G Y` (along the wall).
   Keep it inside the wall's edges.
5. `Tab` out, then **Tag as Sub-Surface**. Choose *FixedWindow*, *OperableWindow*,
   *Door*, *GlassDoor* or *Skylight*.

The window is parented to its space, and its wall is found again on every export, so you
can move it later. A window must be **one flat face** (any number of corners), for
example a plane snapped onto the wall. Select several windows to tag them all at once.

Doors and skylights work the same way: start from a wall face for a door, from a roof
face for a skylight.

## 8. Shading surfaces

Overhangs, fins and neighbouring buildings. Each shading surface is **one flat face per
object**.

- **Overhang or fin:** `Shift+A ▸ Mesh ▸ Plane`, size and place it (e.g. above a window),
  then **Tag as Shading Surface**.
- **Neighbouring building:** model it as a box, then split it into single faces: `Tab`,
  select all (`A`), *Edge ▸ Edge Split*, then `P ▸ By Loose Parts`. `Tab` out and, with
  all the pieces still selected, click **Tag as Shading Surface** once.

New shading is *Building* shading, which moves with the building. For a neighbour,
change *Shading Type* to *Site* in the **Inspector**.

## 9. Floors, stories, zones and other attributes

- **More floors from one floor:** in Object Mode, select the spaces of the floor (box
  select with `B`, or click them with `Shift`), press `Shift+D`, then `Z 3.5 Enter` (your
  floor-to-floor height). Their windows, doors and space shading come along even if
  you didn't select them. The copies are new spaces:
  - each gets a new name and a new thermal zone;
  - surfaces matched between two copied spaces stay matched to each other;
  - while the copies are still selected, their story follows their height: moved up a
    floor they join the story already there, or a new one (*Story 2* after *Story 1*).
    All the copies at one height share one story. Once you click elsewhere, the story
    stays put.

  To change the story of one space, select it and pick **Story** in the Inspector (or
  use *Set Space Attributes* in step 3 for several). If the stories got mixed up, step 3
  ▸ **Stories by Floor Height** puts every space (or the selected ones) on *Story 1*,
  *Story 2*… from the lowest floor up. *Model Summary* lists the stories lowest first.

  Then click **Match Surfaces** to match the new floor to the one below. `Ctrl+Z` undoes
  the whole copy. Copying a single window along a wall (`Shift+D`, then `X 2 Enter`)
  makes a new window in the same way.
- **Floor height:** select a space in Object Mode and read **Height** in the
  Inspector (or *Dimensions ▸ Z* in the **Item** tab of the `N` sidebar). Use that height
  when copying a floor up. If the copies ended up too high or too low, select them all
  and move them by the difference: for a 3.2 m floor copied up 3.5 m, `G Z -0.3 Enter`.
  To measure any distance, use the **Measure** tool (ruler icon in the toolbar): drag
  between two points, holding `Ctrl` to snap to corners.
- **Checking thermal zones:** *Create Spaces from Diagram* already gives every space its
  own zone (*Thermal Zone: <space>*), so *New Thermal Zone per Space* is only needed for
  spaces made another way; it says so when there is nothing to do. **3 Space Types &
  Zones** shows *Thermal zones: N for M spaces*, or how many spaces have none (those are
  not simulated). **Show Zones in Colour** (or *Render By ▸ Thermal Zone*) gives each
  zone a colour, and the legend lists every zone with its number of spaces. Click a
  space: the Inspector shows its *Zone*. **Validate Geometry** lists spaces without a
  zone. To put several spaces in one zone, select them, **Set Attributes**, and type or
  pick the same zone.
- **Zones, stories, space types, construction sets, multipliers:** select spaces, then
  **Set Attributes for Selected Spaces**. The dialog opens with the active space's
  values. Change a field and its box ticks itself; only ticked fields are applied to
  every selected space. Click a field to pick a name already in the model, or type a
  new one. Space Type and Construction Set also list the NECB 2020 and ASHRAE 90.1-2019
  items: type a few letters (`office open`) to search them.
  Under Space Type and Construction Set, **From standard** narrows the choice in three
  steps: the standard, the building type (or climate zone), then the item.
- **One surface's type, boundary or construction:** `Tab` into the space, select faces,
  and use the **Inspector** panel.

**Standard space types and constructions.** *3 Space Types & Zones ▸ Standard Space Type*:
choose *NECB 2020* or *ASHRAE 90.1-2019*, a building type and a space type, then *Selected
Spaces* (click them in Object Mode first) or *Building Default*. *Standard Construction
Set* works the same way with a climate zone; set it once as the building default
(or in *1 Building & Site ▸ Choose Standard Space Type… / Construction Set…*). Loads,
schedules and constructions are written into the `.osm` on export. A standard space type
includes people, lighting, equipment, ventilation (outdoor air) and their schedules. NECB 2020
space types also include infiltration. ASHRAE 90.1-2019 ones do not: openstudio-standards sets
ASHRAE infiltration per space, so add it in OpenStudio if you need it.

**Thermostats (do this last).** When the zones and space types are final, open
*6 Thermostats* and click **Apply Standard Thermostats**. Each zone gets the heating and
cooling setpoint schedules of its spaces' standard space type (NECB 2020: schedules
A to K; ASHRAE 90.1-2019: one per prototype building). If a zone's spaces have different
space types, the one with the most floor area decides. With spaces selected, only their
zones change. Step 6 lists the thermostats in use with their occupied setpoints, and the
Inspector shows a space's zone thermostat. Zones whose space type is not a standard one
are skipped. They are written to the `.osm` on export; thermostats in an imported model
are kept unless you apply the standard ones over them.

## 10. Checking the model

**Match Surfaces or Intersect & Match?**

| | Match Surfaces | Intersect & Match (SDK) |
| --- | --- | --- |
| Pairs | Faces that are exactly the same size and shape | Also faces that only partly overlap |
| Example | Floors copied with Shift+D; rooms from one plan | One big ceiling under two rooms; a long corridor wall beside several rooms |
| Geometry | Unchanged | Splits faces so each piece has a partner |
| Speed | Instant | A few seconds (it uses the OpenStudio SDK) |

Run **Match Surfaces** first. Its message says whether anything still only partly
overlaps; only then run **Intersect & Match**. Then **Validate Geometry**. If it says a
space *is in the same place as* another, a copy was left where the original is (for
example a `Shift+D` cancelled with right-click): delete one of them.

- **Render By & Show:** colour by surface type, boundary, zone, story and more. The
  legend counts faces, and you can change any colour. *Show* hides categories or shows
  one story only (open *Show / Hide*).
- **Look inside:** **X-Ray** (`Alt+Z`, or *View Options*) makes walls see-through. Select
  one or more spaces (or a window) and click **Isolate Selected Spaces** to see only
  those; **Show All** brings the rest back. `H` hides the selected objects and `Alt+H`
  shows them again; `Alt+B` and drag a box clips the view to that box (`Alt+B` again
  to undo), handy for looking into one floor.
- **Hide roofs, ceilings, floors or walls:** *Render By & Show ▸ Show / Hide ▸ Surfaces*. Turn off
  Roofs and Ceilings to look into every floor from above. Display only: export is
  unchanged. It works in Edit Mode too: the hidden faces of the space you are editing
  are hidden the way `H` hides them, so you can't select them by accident. `Alt+H`
  shows them; faces you hid yourself with `H` stay hidden when you change the toggles.
  **Render By** colours the space you are editing too. With *While Editing* set to
  Wireframe the other spaces have no colours; set it to *Show* to keep them.
- **Which construction a surface gets:** `Tab` into a space and click a face. If the
  surface has no construction of its own, the Inspector shows the one it inherits and
  from where, e.g. *Inherited from 'NECB 2020 - Climate Zone 6' (the building)*.
  OpenStudio looks at the space's construction set first, then its space type's, its
  story's, and last the building's. A window shows the same when you click it in Object
  Mode.
- **Matched surfaces:** `Tab` into a space and click a wall, floor or ceiling. The
  Inspector shows its **Name** (you can rename it there), and under *Matched to:* the name
  of the surface on the other side and its space, or *Not matched*. Every surface has
  its OpenStudio name (*Surface 217*) from the moment it exists, also on a Shift+D copy,
  and export keeps it. **5 Match & Check ▸ Find Surface by Name**
  lists every name: pick one and it is selected and framed in the view.
- **Selecting a window:** windows, doors and skylights are separate objects, so while
  you are in Edit Mode on a space, clicks only reach that space's faces. Click the wall
  instead: the Inspector lists the windows on it under *On this surface*; click one to
  leave Edit Mode with that window selected. Or `Tab` to Object Mode and click the
  window.
- **Shared walls don't flicker:** a wall between two matched spaces is two surfaces in
  the same place. Only one of them is drawn (*Render By & Show ▸ View Options ▸ Draw Shared
  Surfaces Once*); the geometry and the export are unchanged. Surfaces that overlap but
  are *not* matched still flicker, a sign that they need *Match Surfaces*.
- **Windows don't flicker either:** each wall is drawn with an opening where its windows,
  doors and skylights are, and Blender draws them in it, lit like the wall
  (*Render By & Show ▸ View Options ▸ Windows Without Flicker*). Display only. While you edit a
  space, its windows are drawn over the wall instead. The openings come from a hidden
  helper object in the collection *OpenStudio Display (automatic)*: leave it alone, it
  is rebuilt by itself and never exported.
  **Select Matched Surface** selects that partner as well. **Validate Geometry** lists
  interior surfaces that are not matched, and says whether *Match Surfaces* or
  *Intersect & Match (SDK)* fixes them.
- **Editing a space:** when you `Tab` into a space, the rest of the model turns to
  wireframe so it doesn't get in the way, but you can still snap to it. Change this
  under *Render By & Show ▸ View Options ▸ While Editing* (Wireframe, Hide or Show).
- **5 Match & Check ▸ Validate Geometry:** lists non-flat faces, open meshes, tiny faces and
  windows not on a wall. Click an issue to select it.
- **Surface Search:** e.g. all south-facing exterior walls, or every surface using one
  construction.
- **Model Summary:** floor area, volume, and window-to-wall ratio per facade. Use it to
  check the model against your drawings.
- **Fixing normals:** `Tab`, select all, `Shift+N` (recalculate outside), or
  **Flip Normals**.
- **Duplicate points from snapping:** `Tab`, select all, `M ▸ By Distance`.

## 11. Tracing a drawing

**From a DXF floor plan (v0.4.5).** No tracing needed:

1. Import the plan with the *Import AutoCAD DXF* extension (`File ▸ Import ▸ AutoCAD DXF`).
   Each DXF layer becomes an object named `<layer>_curve_`.
2. Hide the layers that are not walls (text, dimensions, furniture, hatching): click their
   eye icons in the Outliner. Door swings and door leaves can stay.
3. In the Outliner, click the wall layer(s) so only they are selected.
4. Click **2 Create Spaces ▸ Room Faces from Plan**. Pick the **Drawing Units** (most
   architectural DXFs are in millimetres) and click OK.
5. You get a new object `<layer> Rooms` with one flat face per enclosed room; the drawing is
   hidden. Check the faces, then click **Create Spaces from Diagram** (section 4).

The tool joins line ends that almost touch (*Gap Tolerance*), splits lines where walls
meet or cross, ignores open lines, merges areas smaller than *Minimum Room Area* (door
swings) into their room and skips strips narrower than *Minimum Room Width* (the gap
between the two lines of a thick wall). A room whose walls do not close, for example at a
door opening drawn without a line across it, joins the room next to it: draw a line
across the opening, or split the face afterwards with `K`.

**Walls drawn as two lines** (the plan shows wall thickness): tick *Walls Drawn as Two
Lines*. Each room is moved out to the centre line of its walls, so neighbouring rooms
touch and their walls are matched. Parallel lines up to *Thickest Wall* apart count as
one wall. *Exterior Walls At* puts the outside walls on their centre line, outside face
(gross area) or inside face (net area). Without the option, rooms stop at the wall faces
and the walls between them stay unmatched.

A large area that surrounds other rooms without touching them, such as a corridor drawn
around a core, is skipped with a warning (a floor can't have a hole in it): draw a line
from the core to the outer wall to split the corridor. A small closed shape inside a
room, such as a column, is ignored.

**From an image.** Drag a floor-plan image (PNG/JPG) into the viewport in top view
(numpad `7`): it becomes a reference image. Scale it so a known dimension matches (`S`,
with the `N` panel open), then trace the footprint plane over it (section 4).

## 12. Site and export

- **1 Building & Site:** set *North Axis* (the angle of the building's +Y from true north,
  clockwise), or *Set Site from Weather File* to fill latitude, longitude, time zone and
  elevation from an `.epw`. The weather file is also attached to the exported model.
  *Show North Arrow* draws true north.
- **Export:** *File ▸ Export ▸ OpenStudio Model (.osm)*, or *Export* in the
  **OpenStudio Model** panel. If the scene came from an imported `.osm`, export updates
  that model in place and keeps everything that isn't geometry: schedules, loads, HVAC.
- **Open in OpenStudio:** under *Export*. It saves the model (asking for a file the first
  time) and opens it in the OpenStudio Application, where you add loads, HVAC and run the
  simulation. Save in the Application before you export from Blender again: Blender
  writes geometry into the same file, keeping what you added there, so re-import it
  (*Import*) if you changed geometry in the Application.
