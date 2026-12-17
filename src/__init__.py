"""OpenStudio for Blender — Extension entry point."""

import importlib

from . import core
from . import properties
from . import operators
from . import ui

_MODULES = (core, properties, operators, ui)


def register():
    for module in (properties, operators, ui):
        module.register()


def unregister():
    for module in reversed((properties, operators, ui)):
        module.unregister()


if __name__ == "__main__":
    register()
