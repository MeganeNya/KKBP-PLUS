"""What Blender already has: the add-ons, and the poses, animations and maps of its asset libraries.

blender -b --python scan.py -- RESULT.json CACHE.json ADD-ON,ADD-ON... [LIBRARY...]     (LIBRARY: folders Blender may not know yet)
The .blend files are only read. The ones that did not change since the last time are taken from the cache.
"""
import json
import os
from pathlib import Path
import sys

import addon_utils
import bpy

KINDS = ("Animations", "Poses", "Maps")


def files():
    """(kind, group, path) of the .blend files inside a folder called Animations, Poses or Maps of a library."""
    preferences = bpy.context.preferences.filepaths.asset_libraries
    seen = set()
    for root in [bpy.path.abspath(library.path) for library in preferences] + sys.argv[sys.argv.index("--") + 4:]:
        for folder, _, names in os.walk(root):
            parts = Path(folder).relative_to(root).parts
            kind = next((p for p in parts if p in KINDS), None)
            for name in names if kind else ():
                path = os.path.realpath(os.path.join(folder, name))
                if name.endswith(".blend") and path not in seen:
                    seen.add(path)
                    yield kind.lower(), "/".join(parts[parts.index(kind) + 1:]), path


def addon(name):
    """{path, version, linked} of an installed add-on. Linked: its files come from somewhere else, as when it is being developed."""
    module = next((m for m in addon_utils.modules() if m.__name__.split(".")[-1] == name), None)
    if not module:
        return None
    path = Path(module.__file__)
    linked = path.is_symlink()
    if path.name == "__init__.py":
        path = path.parent
        linked = path.is_symlink() or any(f.is_symlink() for f in path.rglob("*.py"))
    return {"path": str(path), "version": ".".join(map(str, module.bl_info.get("version", ()))), "linked": linked}


def main():
    result, cache = map(Path, sys.argv[sys.argv.index("--") + 1:][:2])
    try:
        known = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        known = {}
    now, found = {}, {"animations": {}, "poses": {}, "maps": {}}
    everything = list(files())
    for number, (kind, group, path) in enumerate(everything, 1):
        state = os.stat(path)
        entry = known.get(path)
        if not entry or entry[:2] != [state.st_mtime, state.st_size]:
            try:
                with bpy.data.libraries.load(path, assets_only=True) as (source, _):
                    entry = [state.st_mtime, state.st_size, list(source.collections if kind == "maps" else source.actions)]
            except OSError:
                continue
            print(f"KKBPPLUS {number} {len(everything)}", flush=True)
        now[path] = entry
        found[kind].setdefault(group, []).extend(entry[2])
    cache.write_text(json.dumps(now, ensure_ascii=False), encoding="utf-8")
    addons = {name: addon(name) for name in sys.argv[sys.argv.index("--") + 3].split(",")}
    result.write_text(json.dumps({**found, "addons": addons}, ensure_ascii=False), encoding="utf-8")


main()
