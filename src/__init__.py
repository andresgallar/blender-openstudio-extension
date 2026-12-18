"""OpenStudio for Blender — Extension entry point."""

from . import properties
from . import operators
from . import ui
from .core import materials, overlay, window_overlay


def register():
    for module in (properties, operators, ui):
        module.register()
    materials.register()
    window_overlay.register()


def unregister():
    window_overlay.unregister()
    overlay.unregister()
    materials.unregister()
    for module in reversed((properties, operators, ui)):
        module.unregister()


if __name__ == "__main__":
    register()
