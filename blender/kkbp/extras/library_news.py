"""The asset library that the KKBP Plus launcher makes, added to the Blender that is open.

An open Blender keeps its preferences in memory, so the launcher cannot add the library from outside. It leaves a file
beside the preferences, and this looks for it every second: when it is there, the library is added, saved in the preferences
and shown in the Asset Browsers that are open. The file is deleted at the end: that is how the launcher knows that it worked.
KKBP and KKBridge have the same file, because either of them can be installed alone: the first one that looks does it.
"""
import json
from pathlib import Path

import bpy

FILE, NAME, EVERY = "kkbp-plus-library.json", "KKBP Plus", 1.0
failures = 0


def same(a, b):
    return bpy.path.abspath(str(a)).rstrip("/\\") == bpy.path.abspath(str(b)).rstrip("/\\")


def catalog_id(folder, name):
    """The id of a catalog of that library, by its name."""
    try:
        lines = (Path(folder) / "blender_assets.cats.txt").read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    return next((line.split(":")[0] for line in lines if line.count(":") >= 2 and line.split(":")[1] == name), "")


def show(library, catalog):
    """Reads the library again in the Asset Browsers, and opens it in the ones that are looking at another."""
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.ui_type != "ASSETS":
                continue
            params = area.spaces.active.params
            if params is None:
                continue
            if params.asset_library_reference not in {"ALL", library.name}:
                params.asset_library_reference = library.name
                if catalog:
                    params.catalog_id = catalog
            region = next(r for r in area.regions if r.type == "WINDOW")
            with bpy.context.temp_override(window=window, screen=window.screen, area=area, region=region):
                bpy.ops.asset.library_refresh()


def take(news):
    import addon_utils
    preferences, folder = bpy.context.preferences, news["library"]
    for module in news.get("addons", ()):           # turned on by the launcher, and this Blender would save them as off
        if module not in preferences.addons:
            addon_utils.enable(module, default_set=True)
    libraries = preferences.filepaths.asset_libraries
    library = next((l for l in libraries if same(l.path, folder)), None)
    if library is None:
        library = libraries.new(name=NAME, directory=folder)
    bpy.ops.wm.save_userpref()
    show(library, catalog_id(folder, news.get("catalog", "")))


def look():
    global failures
    file = Path(bpy.utils.user_resource("CONFIG")) / FILE
    try:
        if file.is_file():
            take(json.loads(file.read_text(encoding="utf-8")))
            file.unlink()
            failures = 0
    except Exception as error:
        failures += 1
        print("KKBP Plus: the library of the launcher could not be added:", error)
        if failures == 3:
            return None
    return EVERY


def register():
    if not bpy.app.background and not bpy.app.timers.is_registered(look):
        bpy.app.timers.register(look, first_interval=EVERY, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(look):
        bpy.app.timers.unregister(look)
