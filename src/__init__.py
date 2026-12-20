"""OpenStudio for Blender — Extension entry point."""

from . import properties
from . import operators
from . import ui
from .core import duplicates, edit_context, materials, overlay, surface_filter, wall_openings, window_overlay


def register():
    for module in (properties, operators, ui):
        module.register()
    materials.register()
    window_overlay.register()
    edit_context.register()
    duplicates.register()
    surface_filter.register()
    wall_openings.register()


def unregister():
    wall_openings.unregister()
    surface_filter.unregister()
    duplicates.unregister()
    edit_context.unregister()
    window_overlay.unregister()
    overlay.unregister()
    materials.unregister()
    for module in reversed((properties, operators, ui)):
        module.unregister()


if __name__ == "__main__":
    register()
