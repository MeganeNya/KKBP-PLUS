"""Turns the maps that CharaStudio exported for the KKBP Plus launcher into an asset library, without a window.

blender -b --python-exit-code 7 -P map_library.py -- settings.json

settings.json: source (UserData/KKBP_Plus/maps: a folder per map, as EXPORT SCENE makes them, with preview.png), maps
({id: name}), library (where to put them), state (the file where the progress goes).
Each map is <library>/Maps/<name>.blend: one collection marked as an asset, with its textures inside, its own lights and
the materials of the game, for Eevee. The camera, its effects, the lights that are off and Studio's light for the characters
stay out: those are for whole scenes (Import scenery).
"""
import importlib
import json
import os
from pathlib import Path
import re
import sys
import time
import traceback
import uuid

import bpy

CATALOG = "Maps"
CATALOGS = "blender_assets.cats.txt"


def file_name(name):
    """A name that also works as a file on Windows."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "Map"


def catalog(library):
    """The id of the catalog «Maps» of the library. It is added if it is not there."""
    file = library / CATALOGS
    text = file.read_text(encoding="utf-8") if file.exists() else "VERSION 1\n"
    for line in text.splitlines():
        parts = line.split(":")
        if len(parts) >= 3 and parts[1] == CATALOG and not line.startswith("#"):
            return parts[0]
    new = str(uuid.uuid5(uuid.NAMESPACE_URL, "kkbp-studio-poses/" + CATALOG))
    file.write_text(text.rstrip("\n") + f"\n{new}:{CATALOG}:{CATALOG}\n", encoding="utf-8")
    return new


def picture(collection, file):
    if not file.is_file():
        return
    image = bpy.data.images.load(str(file), check_existing=False)
    try:
        preview = collection.preview_ensure()
        preview.image_size = image.size
        preview.image_pixels_float = image.pixels[:]
    finally:
        bpy.data.images.remove(image)


def make(studio_scenery, luz, folder, name, target, catalog_id):
    """One map, in a file of its own. Returns how many of its objects came out."""
    bpy.ops.wm.read_homefile(use_empty=True, use_factory_startup=True)
    root, data, camera = studio_scenery.import_scenario(bpy.context, folder, "original", animation=False)
    if root.get("kk_mapa_ausente") or not root.get("kk_objetos_importados"):
        raise ValueError("it came out empty. Look at it in CharaStudio: if it is empty there too, the mod is the problem")
    off = [c for c in root.children if c.name.startswith("Lights off")]
    studio = {i for i, light in enumerate(data["luces"]) if light["ruta"].startswith("StudioScene/")}      # the light of the characters
    for obj in {o for c in off for o in c.all_objects} | {o for o in root.all_objects
                                                          if o.type == "CAMERA" or o.type == "LIGHT" and o.get(luz.INDEX) in studio}:
        bpy.data.objects.remove(obj)
    for collection in [c for c in root.children_recursive if not c.all_objects]:
        bpy.data.collections.remove(collection)
    count = root["kk_objetos_importados"]
    for key in list(root.keys()):           # it is no longer a scene of CharaStudio: KKBridge must leave its lights alone
        del root[key]
    for image in bpy.data.images:
        if image.source == "FILE" and not image.packed_file:
            image.pack()
            image.filepath_raw = "//" + Path(image.filepath_raw.replace("\\", "/")).name     # the folder of the export goes away
    root.name = name
    root.asset_mark()
    root.asset_data.catalog_id = catalog_id
    root["kkbridge_map"] = True             # export_cards.py puts it in its place, wherever it is dropped
    root.asset_data.description = "Map of CharaStudio. Double click: it comes to its place in the game"
    root.asset_data.tags.new("Koikatsu")
    picture(root, folder / "preview.png")
    target.parent.mkdir(parents=True, exist_ok=True)
    unfinished = target.with_suffix(".tmp")
    bpy.data.libraries.write(str(unfinished), {root}, path_remap="ABSOLUTE", fake_user=True, compress=True)
    os.replace(unfinished, target)
    return count


def main():
    settings = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8"))
    state = Path(settings["state"])

    def progress(done, total, text, phase="library"):
        temp = state.with_suffix(".tmp")
        temp.write_text(json.dumps({"phase": phase, "done": done, "total": total, "text": text}), encoding="utf-8")
        for _ in range(5):
            try:
                return os.replace(temp, state)
            except OSError:         # the launcher was reading it
                time.sleep(0.05)

    try:
        package = next(name for name in bpy.context.preferences.addons.keys() if name.split(".")[-1] == "kkbridge_blender")
        studio_scenery, luz = (importlib.import_module(f"{package}.{name}") for name in ("studio_scenery", "scenery_light"))
        library, source = Path(settings["library"]), Path(settings["source"])
        library.mkdir(parents=True, exist_ok=True)
        for other in bpy.context.preferences.filepaths.asset_libraries:     # its catalogs would be mixed with the ones of that library
            if Path(bpy.path.abspath(other.path)).resolve() in library.resolve().parents:
                raise RuntimeError(f"Choose a folder outside your other asset library ({other.path})")
        catalog_id, made, failed = catalog(library), 0, []
        for number, (key, name) in enumerate(settings["maps"].items()):
            progress(number, len(settings["maps"]), name)
            target, again = library / CATALOG / f"{file_name(name)}.blend", 2
            while target.exists():          # another map with that name: neither is lost
                target, again = library / CATALOG / f"{file_name(name)} {again}.blend", again + 1
            try:
                make(studio_scenery, luz, source / key, name, target, catalog_id)
                made += 1
            except Exception as error:      # one that fails must not stop the others
                traceback.print_exc()
                failed.append(f"{name}: {error}")
        progress(1, 1, json.dumps({"made": made, "failed": failed}), "library done")
    except Exception as error:
        traceback.print_exc()
        progress(0, 0, str(error), "error")
        sys.exit(1)


if __name__ == "__main__":
    main()
