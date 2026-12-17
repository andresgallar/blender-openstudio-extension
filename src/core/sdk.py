"""Lazy loader and compatibility wrapper for the OpenStudio Python SDK."""

import os
import shutil
import sys
from typing import Optional

_LAST_ERROR: str = ""
_DLL_HANDLES = []


def _extension_id() -> str:
    """Return the root Blender add-on/extension package name (e.g. bl_ext.user_default.openstudio_blender)."""
    if __package__ and "." in __package__:
        return __package__.rsplit(".", 1)[0]
    return __package__ or "openstudio_blender"


def _get_addon_prefs():
    try:
        import bpy

        addon = bpy.context.preferences.addons.get(_extension_id())
        return addon.preferences if addon else None
    except Exception:
        return None


def _ensure_extra_path():
    prefs = _get_addon_prefs()
    if not (prefs and prefs.extra_site_packages):
        return
    raw = os.path.expanduser(prefs.extra_site_packages.strip())
    path = os.path.abspath(raw)
    if not os.path.isdir(path):
        return
    if path not in sys.path:
        sys.path.insert(0, path)

    # On Windows Python 3.8+, native extension modules may require explicit DLL search dirs
    if hasattr(os, "add_dll_directory"):
        for candidate in (
            path,
            os.path.join(path, "openstudio"),
            os.path.join(path, "openstudio.libs"),
        ):
            if os.path.isdir(candidate):
                try:
                    _DLL_HANDLES.append(os.add_dll_directory(candidate))
                except Exception:
                    pass


def get_openstudio():
    """Import and return the `openstudio` module, raising ImportError if missing."""
    global _LAST_ERROR
    _ensure_extra_path()
    try:
        import openstudio  # type: ignore

        _LAST_ERROR = ""
        return openstudio
    except Exception as exc:
        _LAST_ERROR = f"{type(exc).__name__}: {exc}"
        raise


def is_available() -> bool:
    try:
        get_openstudio()
        return True
    except Exception:
        return False


def get_last_error() -> str:
    return _LAST_ERROR


def get_version() -> str:
    try:
        os_mod = get_openstudio()
        return str(os_mod.openStudioVersion())
    except Exception:
        return "not installed"


def find_cli() -> Optional[str]:
    """Locate the `openstudio` CLI binary."""
    prefs = _get_addon_prefs()
    if prefs and prefs.openstudio_cli_path:
        candidate = os.path.abspath(os.path.expanduser(prefs.openstudio_cli_path))
        if os.path.isfile(candidate):
            return candidate
    return shutil.which("openstudio")
