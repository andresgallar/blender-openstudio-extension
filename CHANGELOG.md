# Changelog

## 1.0.0 (2026-12-20): first release

- **Sidebar in modelling order:** OpenStudio Model, then 1 Building & Site, 2 Create
  Spaces, 3 Space Types & Zones, 4 Windows & Shading and 5 Match & Check, then the
  Inspector, Render By & Show and Model Summary. Building settings and the site are in one
  panel. Matching, validation and finding surfaces are together.
- **Clearer interface:**
  - Disabled buttons say why in their tooltip.
  - Long messages wrap to the sidebar width.
  - Labels are short enough not to be cut off.
  - A new model shows where to start.
  - With several spaces selected, the Inspector offers Set Attributes for all of them.
- **Surface names:** the Inspector shows and edits the clicked face's OpenStudio name,
  and shows the matched partner's name and space on their own lines. **Find Surface by
  Name** lists every name and selects the one you pick.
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
