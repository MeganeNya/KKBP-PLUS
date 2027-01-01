"""Keeps a character that KKBP just imported as an asset, without a window. Used by export_cards.py; launcher_library.py
uses its functions.

blender -b character.blend -P character_library.py -- asset.json

asset.json: collection (of the character), name, folder (its export), library (folder), outfits ({slot: name}), card (its
file), result (file for the answer). The character goes to <library>/Characters/<name>.blend: one collection marked as an
asset, with everything inside. If that name is there from another export, it is not replaced. Characters/characters.json says
which card each one is from, for the launcher.

With "file" instead of "folder", it is a character of an open Blender, with the clothes that were put on it (dress.py): file
(.blend with that collection), clothes (file of the outfit that it wears, or empty).
"""
import base64
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import traceback
import uuid
import zlib

import bpy

CATALOG, CATALOGS, INDEX = "Characters", "blender_assets.cats.txt", "characters.json"
ASSET, KEPT, CARD = "kkbridge_asset", "kkbridge_kept", "kkbridge_card"


def file_name(name):
    """A name that also works as a file on Windows."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "Character"


def free_name(folder, name):
    """The .blend for it: another one with that name is never lost."""
    name, again = file_name(name), 2
    target = folder / f"{name}.blend"
    while target.exists():
        target, again = folder / f"{name} {again}.blend", again + 1
    return target


def save(collection, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    unfinished = target.with_suffix(".tmp")
    bpy.data.libraries.write(str(unfinished), {collection}, path_remap="ABSOLUTE", fake_user=True, compress=True)
    os.replace(unfinished, target)


def read_index(file):
    try:
        return json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_index(file, index):
    unfinished = file.with_suffix(".tmp")
    unfinished.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(unfinished, file)


def catalog(library, path=CATALOG):
    """The id of a catalog of the library. It is added if it is not there."""
    file = library / CATALOGS
    text = file.read_text(encoding="utf-8") if file.exists() else "VERSION 1\n"
    for line in text.splitlines():
        parts = line.split(":")
        if len(parts) >= 3 and parts[1] == path and not line.startswith("#"):
            return parts[0]
    new = str(uuid.uuid5(uuid.NAMESPACE_URL, "kkbp-studio-poses/" + path))
    file.write_text(text.rstrip("\n") + f"\n{new}:{path}:{path.replace("/", "-")}\n", encoding="utf-8")
    return new


def card_picture(collection, card):
    """The picture of a card, without the character that goes behind it in the file."""
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "picture.png"
        with open(card, "rb") as source:
            data = [source.read(8)]
            while len(head := source.read(8)) == 8:
                data += (head, source.read(int.from_bytes(head[:4], "big") + 4))
                if head[4:] == b"IEND":
                    break
        file.write_bytes(b"".join(data))
        picture(collection, file)


def both_pictures(collection, card, clothes):
    """The character, and next to it the outfit that it wears now."""
    import numpy as np
    halves = []
    for file in (card, clothes):
        card_picture(collection, file)
        width, height = collection.preview.image_size
        halves.append(np.array(collection.preview.image_pixels_float, dtype=np.float32).reshape(height, width, 4))
    height = min(half.shape[0] for half in halves)
    whole = np.concatenate([half[np.arange(height) * half.shape[0] // height] for half in halves], axis=1)
    step = max(1.0, max(whole.shape[:2]) / 256)
    whole = whole[(np.arange(int(whole.shape[0] / step)) * step).astype(int)][:, (np.arange(int(whole.shape[1] / step)) * step).astype(int)]
    collection.preview.image_size = (whole.shape[1], whole.shape[0])
    collection.preview.image_pixels_float = whole.ravel()


def picture(collection, file):
    image = bpy.data.images.load(str(file), check_existing=False)
    try:
        image.scale(*(max(1, side * 256 // max(image.size)) for side in image.size))
        preview = collection.preview_ensure()
        preview.image_size = image.size
        preview.image_pixels_float = image.pixels[:]
    finally:
        bpy.data.images.remove(image)


def keep_data(rig, folder):
    """The data of its export travels inside, as with a dropped card (drop.keep_data): it works if the export is deleted."""
    files = {path.relative_to(folder).as_posix(): path.read_text(encoding="utf-8-sig") for path in folder.rglob("*.json")}
    packed = base64.b85encode(zlib.compress(json.dumps(files, ensure_ascii=False).encode(), 9)).decode()
    text = bpy.data.texts.new(f"KKBridge data of {rig.name}")
    text.from_string("\n".join([folder.name] + [packed[at:at + 4000] for at in range(0, len(packed), 4000)]))
    rig[KEPT] = text


def dressed(settings):
    """Keep a character as it is in an open Blender. Returns its file."""
    library = Path(settings["library"])
    with bpy.data.libraries.load(settings["file"], link=False) as (_source, into):
        into.collections = [settings["collection"]]
    top = into.collections[0]
    for image in bpy.data.images:
        if image.source == "FILE" and not image.packed_file and image.users and image.has_data:
            image.pack()
    rig = next(obj for obj in top.all_objects if obj.name == settings["rig"])
    if not isinstance(rig.get(KEPT), bpy.types.Text):
        keep_data(rig, Path(settings["export"]))
    for mark in settings["marks"]:              # they say where it is in the file that it comes from
        if mark in rig:
            del rig[mark]
    rig.location = (0, 0, 0)
    top[ASSET] = top.get(ASSET) or settings["export"]
    top.asset_mark()
    data = top.asset_data
    data.catalog_id, data.description = catalog(library), "Outfits: " + ", ".join(settings["outfits"])
    for tag in ("Koikatsu", "Character"):
        data.tags.new(tag, skip_if_exists=True)
    card, clothes = (Path(settings[key]) if settings.get(key) else None for key in ("card", "clothes"))
    if card and card.is_file():
        both_pictures(top, card, clothes) if clothes and clothes.is_file() else card_picture(top, card)
    target = free_name(library / CATALOG, settings["name"])
    top.name = target.stem
    save(top, target)
    return target


def main():
    settings = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8"))
    answer = {"ok": False}
    try:
        if settings.get("file"):
            answer.update(ok=True, file=str(dressed(settings)))
            return
        folder, library = Path(settings["folder"]), Path(settings["library"])
        top = bpy.data.collections[settings["collection"]]
        library.mkdir(parents=True, exist_ok=True)
        for image in bpy.data.images:
            if image.source == "FILE" and not image.packed_file and image.users and image.has_data:
                image.pack()
        rig = next((obj for obj in top.all_objects if obj.type == "ARMATURE" and obj.get("rig")), None) \
            or next(obj for obj in top.all_objects if obj.type == "ARMATURE" and not obj.name.startswith("Metarig"))
        keep_data(rig, folder)
        rig[CARD] = settings["card"]
        top[ASSET] = str(folder)
        top.asset_mark()
        top.asset_data.catalog_id = catalog(library)
        top.asset_data.description = "Outfits: " + ", ".join(settings["outfits"].values())
        for tag in ("Koikatsu", "Character"):
            top.asset_data.tags.new(tag)
        card_picture(top, settings["card"])
        target = free_name(library / CATALOG, settings["name"])
        top.name = target.stem
        save(top, target)
        index = target.with_name(INDEX)
        write_index(index, {**read_index(index), target.name: {
            "card": settings["card"], "size": Path(settings["card"]).stat().st_size, "outfits": [int(slot) for slot in settings["outfits"]]}})
        answer.update(ok=True, file=str(target))
    except Exception as error:
        traceback.print_exc()
        answer["error"] = str(error)
    finally:
        Path(settings["result"]).write_text(json.dumps(answer), encoding="utf-8")


if __name__ == "__main__":
    main()
