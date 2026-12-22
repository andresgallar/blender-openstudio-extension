"""Lazy loader and compatibility wrapper for the OpenStudio Python SDK."""

from typing import Optional

_LAST_ERROR: str = ""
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


def get_openstudio():
    """Import and return the `openstudio` module, raising ImportError if missing."""
    global _LAST_ERROR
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
