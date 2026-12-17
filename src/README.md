# OpenStudio for Blender (v0.1.0)

A Blender 4.2–5.3 Extension that couples Blender 3D geometry authoring with the OpenStudio 3.11.0 SDK, modeled after the OpenStudio SketchUp Plug-in.

## Requirements

- **Blender**: 5.3.1 (or 5.2 LTS / 4.2+; Python 3.13 on Blender 5.1+)
- **OpenStudio Python SDK**: `openstudio==3.11.0`
- **Optional**: OpenStudio Application / CLI (`openstudio` executable) for running EnergyPlus simulations from the **Simulation (CLI)** panel

## Installation

1. **Install the Extension ZIP in Blender**
   - Open Blender → **Edit → Preferences → Get Extensions**
   - Click the dropdown arrow (top-right) → **Install from Disk...**
   - Select `openstudio_blender-0.1.0.zip` and enable **OpenStudio for Blender**.

2. **Install the OpenStudio Python SDK (choose one option)**
   - **Option A — Install into Blender's bundled Python** (e.g. Blender 5.3):
     ```bash
     "<blender-dir>/5.3/python/bin/python3.13" -m pip install openstudio==3.11.0
     ```
   - **Option B — External virtualenv / site-packages**:
     ```bash
     python3.13 -m venv ~/openstudio-venv
     ~/openstudio-venv/bin/pip install openstudio==3.11.0
     ```
     Then in Blender: **Edit → Preferences → Get Extensions → OpenStudio for Blender → Extra Python Site-Packages**, point it to `~/openstudio-venv/lib/python3.13/site-packages` (or `Lib\site-packages` on Windows).

3. **Optional: Configure OpenStudio CLI**
   - Set **OpenStudio CLI Path** in Extension Preferences if `openstudio` is not already on your system `PATH`.

## Running Tests

Run the standalone geometry unit tests with any Python 3 environment:

```bash
python3 -m unittest tests/test_geometry_standalone.py
```

Smoke-test extension registration inside headless Blender:

```bash
blender --background --python-expr "import bpy; bpy.ops.preferences.addon_enable(module='bl_ext.user_default.openstudio_blender'); print('Loaded OK')"
```

## Included Capabilities

- **Import / Export `.osm`** (`File → Import/Export → OpenStudio Model (.osm)` and N-panel)
  - Buildings, Sites, Spaces (with origin & north axis), Building Stories, Thermal Zones, Space Types
  - Surfaces (`Wall`, `Floor`, `RoofCeiling`), Sub-Surfaces (Windows, Doors, Skylights), Shading Surfaces, Interior Partitions
- **Viewport Render By** modes: Surface Type, Boundary Condition, Thermal Zone, Space Type, Face Orientation
- **Authoring Tools**: New Space from Mesh (auto outward winding + surface type inference), Tag as Sub-Surface, Tag as Shading Surface, Flip Normals
- **Geometry QA**: Planarity, duplicate vertex, and degenerate face validation; interior surface matching; SDK-backed `intersectSurfaces` + `matchSurfaces`
- **Simulation (CLI)**: Run OpenStudio/EnergyPlus simulations directly with optional `.epw` weather file
