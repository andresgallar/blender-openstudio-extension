"""OpenStudio for Blender — Extension entry point."""

from . import properties
from . import operators
from . import ui


def register():
    for module in (properties, operators, ui):
        module.register()


def unregister():
    for module in reversed((properties, operators, ui)):
        module.unregister()


if __name__ == "__main__":
    register()
