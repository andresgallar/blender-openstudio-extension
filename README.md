# OpenStudio for Blender

A Blender 4.2+ extension for creating and editing OpenStudio (`.osm`) building energy models in Blender, in the spirit of the OpenStudio SketchUp Plug-in.

- **Extension source:** [`src/`](src/). Installation, usage and test instructions are in [`src/README.md`](src/README.md).
- **New to Blender?** [`docs/MODELING_GUIDE.md`](docs/MODELING_GUIDE.md): learning resources, then step-by-step recipes for footprints, zoning, sloped roofs, windows, shading and checking the model.
- **What's new:** [`CHANGELOG.md`](CHANGELOG.md).
- **Review history and roadmap:** [`IMPROVEMENTS.md`](IMPROVEMENTS.md).

## Build the installable zip

```bash
blender --command extension build --source-dir src --output-dir .
```

Then in Blender: **Edit → Preferences → Get Extensions → ⌄ → Install from Disk…** and pick `openstudio_blender-<version>.zip`.
