"""Puts a copy's bundled packages on the search path, the way an installed Python would.

The packaged runtime reads only its ._pth file: it ignores PYTHONPATH and never
processes .pth files. So packages that rely on a .pth file, such as pywin32 (which
the official MCP client needs on Windows), are found only if their folders are
added by hand and pywin32's bootstrap is run. Every test that needs them calls
prepare() itself, rather than counting on an earlier test having imported the window.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def search_paths(root) -> list[str]:
    """The folders to add, in order, that exist under root/.vendor."""
    vendor = Path(root) / ".vendor"
    # What pywin32.pth would add, after the vendor folder itself.
    folders = [vendor, vendor / "win32", vendor / "win32" / "lib", vendor / "pythonwin"]
    return [str(folder) for folder in folders if folder.is_dir()]


def prepare(root) -> list[str]:
    """Adds the folders to sys.path and, on Windows, registers pywin32's DLL folder. Returns the folders."""
    paths = search_paths(root)
    for path in reversed(paths):
        if path not in sys.path:
            sys.path.insert(0, path)
    if os.name == "nt":
        try:
            import pywin32_bootstrap  # noqa: F401  Adds pywin32_system32 to the DLL search, as the .pth file would.
        except ImportError:
            pass  # No pywin32 in this copy: nothing needs its DLLs.
    return paths
