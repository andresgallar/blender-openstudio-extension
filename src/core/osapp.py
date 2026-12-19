"""Find and launch the OpenStudio Application (the desktop app, not the CLI)."""

import glob
import os
import re
import shutil
import subprocess
import sys
from typing import List, Optional


def _version_key(path: str):
    nums = re.findall(r"(\d+)\.(\d+)\.(\d+)", path)
    return tuple(int(n) for n in nums[-1]) if nums else (0, 0, 0)


def candidates() -> List[str]:
    """Installed OpenStudio Application executables, newest first."""
    found = []
    if sys.platform == "win32":
        roots = {os.environ.get(k) for k in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)")}
        roots.add(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs"))
        roots.add("C:\\")
        for root in filter(None, roots):
            for pattern in ("OpenStudioApplication*\\bin\\OpenStudioApp.exe", "OpenStudioApplication*\\OpenStudioApp.exe"):
                found += glob.glob(os.path.join(root, pattern))
    elif sys.platform == "darwin":
        for pattern in ("/Applications/OpenStudioApplication*/OpenStudioApp.app", "/Applications/OpenStudio*.app"):
            found += glob.glob(pattern)
    else:
        for pattern in ("/usr/local/openstudioapplication*/bin/OpenStudioApp", "/opt/openstudioapplication*/bin/OpenStudioApp"):
            found += glob.glob(pattern)
        which = shutil.which("OpenStudioApp")
        if which:
            found.append(which)
    seen, out = set(), []
    for p in sorted(found, key=_version_key, reverse=True):
        key = os.path.normcase(os.path.abspath(p))
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def find_app(configured: str = "") -> Optional[str]:
    """The configured path if it exists, else the newest installed application."""
    if configured:
        path = os.path.abspath(os.path.expanduser(configured))
        if os.path.exists(path):
            return path
    found = candidates()
    return found[0] if found else None


def launch_command(app: str, osm_path: str) -> List[str]:
    if sys.platform == "darwin" and app.endswith(".app"):
        return ["open", "-a", app, osm_path]
    return [app, osm_path]


def launch(app: str, osm_path: str) -> subprocess.Popen:
    """Start the application on ``osm_path`` without tying it to Blender."""
    flags = 0
    if sys.platform == "win32":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    return subprocess.Popen(
        launch_command(app, os.path.abspath(osm_path)),
        cwd=os.path.dirname(os.path.abspath(app)) or None,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=flags,
    )
