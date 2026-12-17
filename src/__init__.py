"""OpenStudio for Blender — Extension entry point."""

from . import properties
from . import operators
from . import ui
from .core import materials, overlay


def register():
    for module in (properties, operators, ui):
        module.register()
    materials.register()


def unregister():
    overlay.unregister()
    materials.unregister()
    for module in reversed((properties, operators, ui)):
        module.unregister()


if __name__ == "__main__":
    register()
