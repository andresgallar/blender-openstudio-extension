"""Lazy loader and compatibility wrapper for the OpenStudio Python SDK."""

import os
import shutil
import sys
from typing import Optional

_LAST_ERROR: str = ""
_DLL_HANDLES = []
_AVAILABLE: Optional[bool] = None
_VERSION: str = ""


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


def is_available(recheck: bool = False) -> bool:
    """Whether the SDK can be imported. Cached: UI panels call this on every redraw."""
    global _AVAILABLE
    if _AVAILABLE is None or recheck:
        try:
            get_openstudio()
            _AVAILABLE = True
        except Exception:
            _AVAILABLE = False
    return _AVAILABLE


def get_last_error() -> str:
    return _LAST_ERROR


def get_version() -> str:
    global _VERSION
    if not is_available():
        return "not installed"
    if not _VERSION:
        _VERSION = str(get_openstudio().openStudioVersion())
    return _VERSION


def find_cli() -> Optional[str]:
    """Locate the `openstudio` CLI binary."""
    prefs = _get_addon_prefs()
    if prefs and prefs.openstudio_cli_path:
        candidate = os.path.abspath(os.path.expanduser(prefs.openstudio_cli_path))
        if os.path.isfile(candidate):
            return candidate
    return shutil.which("openstudio")
