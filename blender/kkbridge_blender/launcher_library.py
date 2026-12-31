"""Characters and outfits for the KKBP Plus launcher: they go to the asset library, without a window.

blender -b --python-exit-code 7 -P launcher_library.py -- settings.json

settings.json: library (folder), state (the file where the progress goes), stop (a file: when it appears, the work ends),
and what to make, one of the two:
    cards ([character cards]) and outfits ([slots], or null for the one that each card wears): the same as the panel
        "Export several cards" (export_cards.py). CharaStudio can still be opening: it waits for it.
    clothes (folder UserData/coordinate): each clothes file is <library>/Outfits/<name>.blend, a collection that only has the
        picture of the file and where it is. Dropped on a character, CharaStudio puts it on (dress.py).
"""
import json
import os
from pathlib import Path
import sys
import time
import traceback

import bpy

sys.path.append(str(Path(__file__).resolve().parent.parent))
from kkbridge_blender import character_library as store, dress, drop, export_cards  # noqa: E402

OPENING = 1200.0                    # seconds that CharaStudio has to open and answer
CATALOG, INDEX = "Outfits", "outfits.json"


class Progress:
    def __init__(self, settings):
        self.file, self.last = Path(settings["state"]), None

    def say(self, phase, done, total, text):
        now = {"phase": phase, "done": done, "total": total, "text": text}
        if now != self.last:
            self.last, unfinished = now, self.file.with_suffix(".tmp")
            unfinished.write_text(json.dumps(now, ensure_ascii=False), encoding="utf-8")
            try:
                os.replace(unfinished, self.file)
            except OSError:                             # Windows: the launcher was reading it
                self.last = None


def characters(settings, progress):
    drop.ANSWER = OPENING
    options = bpy.context.scene.kkbp
    adder = export_cards.open_scene.add_character_module()
    batch = export_cards.Batch(len(settings["cards"]), Path(settings["library"]),
                               {key: getattr(options, key) for key in adder.SETTINGS if hasattr(options, key)}, keep=settings.get("keep", False))
    batch.library.mkdir(parents=True, exist_ok=True)
    export_cards.queue(bpy.context, batch, settings["cards"], settings["outfits"], [])
    stop, stopped, total = Path(settings["stop"]), False, 2 * batch.total
    while not batch.finished:
        if stop.exists() and not stopped:
            stopped = True
            export_cards.stop()
        if drop.Work.now or drop.Work.waiting:
            drop.step()
        export_cards.shelf_step()
        item, shelf = drop.Work.now, export_cards.Shelf.now
        if item and item.get("stage") == "studio" and not (item["talk"] / "status.json").is_file() and not batch.exported:
            text = ""                                   # CharaStudio is still opening
        else:
            text = ". ".join(part for part in (drop.Work.message if item else "", f'Library: {shelf["name"]}' if shelf else "") if part)
        progress.say("library", batch.exported + len(batch.lines), total, text)
        time.sleep(0.5)
    return {"made": [line for good, line in batch.lines if good], "failed": [line for good, line in batch.lines if not good]}


def outfits(settings, progress):
    root, library = Path(settings["clothes"]), Path(settings["library"])
    folder = library / CATALOG
    folder.mkdir(parents=True, exist_ok=True)
    index, made, failed = store.read_index(folder / INDEX), [], []
    have = {(entry["file"], entry["size"]) for name, entry in index.items() if (folder / name).is_file()}
    files = [file for file in sorted(root.rglob("*.png")) if (file.relative_to(root).as_posix(), file.stat().st_size) not in have]
    ids = {}
    for number, file in enumerate(files):
        if Path(settings["stop"]).exists():
            break
        inside = file.relative_to(root)
        group = "/".join((CATALOG, *inside.parts[:-1]))
        progress.say("library", number, len(files), file.stem)
        try:
            name = export_cards.coordinate_name(file)
            ids[group] = ids.get(group) or store.catalog(library, group)
            made.append(outfit(file, name, inside.as_posix(), folder, ids[group]))
            index[made[-1]] = {"file": inside.as_posix(), "size": file.stat().st_size}
        except Exception as error:                      # one that is damaged does not stop the others
            failed.append(f"{file.name}: {error}")
    store.write_index(folder / INDEX, index)
    return {"made": made, "failed": failed}


def outfit(file, name, inside, folder, catalog):
    """An asset with the picture of a clothes file. Returns its name in the library."""
    collection = bpy.data.collections.new(name)
    try:
        collection[dress.CLOTHES], collection[dress.INSIDE] = str(file), inside
        collection.asset_mark()
        collection.asset_data.catalog_id = catalog
        collection.asset_data.description = "Drop it on a character, with CharaStudio open"
        for tag in ("Koikatsu", "Outfit"):
            collection.asset_data.tags.new(tag)
        store.card_picture(collection, file)
        target = store.free_name(folder, name)
        collection.name = target.stem
        store.save(collection, target)
        return target.name
    finally:
        bpy.data.collections.remove(collection)


def main():
    settings = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8"))
    progress = Progress(settings)
    try:
        result = characters(settings, progress) if "cards" in settings else outfits(settings, progress)
        progress.say("library done", 1, 1, json.dumps(result, ensure_ascii=False))
    except Exception as error:
        traceback.print_exc()
        progress.say("error", 0, 0, str(error))
        sys.exit(1)


if __name__ == "__main__":
    main()
