"""Characters and outfits for the KKBP Plus launcher: they go to the asset library, without a window.

blender -b --python-exit-code 7 -P launcher_library.py -- settings.json

settings.json: library (folder), state (the file where the progress goes), stop (a file: when it appears, the work ends),
and what to make, one of the four:
    cards ([character cards]) and outfits ([slots], or null for the one that each card wears): the same as the panel
        "Export several cards" (export_cards.py). CharaStudio can still be opening: it waits for it.
    clothes (folder UserData/coordinate): each clothes file is <library>/Outfits/<name>.blend.
        only: the ones that were chosen, as they are inside that folder. Without it, all.
        hair: MATCH or OWN. The clothes are made in 3D on an average body, with CharaStudio, and a character wears them in
            seconds (ready_clothes.py): its hair in the colours of the character, or in the ones of the outfit.
        Without hair, a collection that only has the picture of the file and where it is. Dropped on a character, CharaStudio
        puts it on (dress.py).
    chara (folder UserData/chara) and only ([character cards]): the same with the cards, in <library>/Chara cards. Dropped on
        a scene, it is the same as dropping the card (drop.py).
    scenes ([scene files, as they are inside root]), root (folder UserData/Studio/scene), parts (some of PARTS) and before (what the
        path of a file has in front for the game: "Z:" with Wine): CharaStudio opens each scene, exports what was chosen of it
        and leaves it in the folder of KKBridge. The library has its picture, with what there is in it; dropped in a file, it
        asks what to bring (drop.py). With the part "clothes", the ones of its characters go to Outfits.
"""
import json
import os
from pathlib import Path
import re
import sys
import time
import traceback
import uuid

import bpy

sys.path.append(str(Path(__file__).resolve().parent.parent))
from kkbridge_blender import character_library as store, dress, drop, export_cards, gallery, ready_clothes  # noqa: E402

OPENING = 1200.0                    # seconds that CharaStudio has to open and answer
CATALOG, INDEX = dress.SHELF, dress.SHELF_INDEX
CHARAS, CHARAS_INDEX = "Chara cards", "cards.json"
SCENES, SCENES_INDEX = "Scenes", "scenes.json"
PARTS = ("scenery", "characters", "motion", "physics", "camera", "clothes")      # of a scene
SILENCE, CLOTHES_OF_SCENES = 900.0, "KKBP Plus/Scenes"       # seconds that CharaStudio can be still while it exports one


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


def new_batch(kind, settings, count):
    options = bpy.context.scene.kkbp
    adder = export_cards.open_scene.add_character_module()
    batch = kind(count, Path(settings["library"]), {key: getattr(options, key) for key in adder.SETTINGS if hasattr(options, key)},
                 keep=settings.get("keep", False))
    batch.library.mkdir(parents=True, exist_ok=True)
    return batch


def characters(settings, progress):
    batch = new_batch(export_cards.Batch, settings, len(settings["cards"]))
    export_cards.queue(bpy.context, batch, settings["cards"], settings["outfits"], [])
    return work(settings, progress, batch)


class Clothes(export_cards.Batch):
    """Clothes files on the average body: each one is an outfit of the library."""
    listed = False

    def __init__(self, count, library, settings, keep=True):
        super().__init__(count, library, {**settings, "kkbp_only_clothes": True}, keep)      # KKBP leaves out what only a face needs

    def asset(self, item, result):
        file = Path(item["outfits"][0][1])
        inside = file.relative_to(self.root)
        return ready_clothes.__file__, {
            "collection": result["collection"], "name": item["name"], "folder": str(item["folder"]), "library": str(self.library),
            "file": str(file), "inside": inside.as_posix(), "catalog": "/".join((CATALOG, *inside.parts[:-1])), "mode": self.hair}


def ready_outfits(settings, progress, root, files):
    index = store.read_index(Path(settings["library"]) / CATALOG / INDEX)
    have = {(entry["file"], entry["size"]) for name, entry in index.items() if entry.get("ready") and (Path(settings["library"]) / CATALOG / name).is_file()}
    files = [file for file in files if (file.relative_to(root).as_posix(), file.stat().st_size) not in have]
    batch = new_batch(Clothes, settings, len(files))
    batch.root, batch.hair = root, settings["hair"]
    for file in files:
        item = {"name": file.stem, "batch": batch}
        try:
            item["name"] = export_cards.coordinate_name(file)
            game = drop.game_of(file, bpy.context)
            if game is None:
                raise ValueError("the folder of the game was not found")
            drop.Work.add(card=dress.MANNEQUIN, root=game, several=True, outfits=[(0, str(file), item["name"])], **item)
        except (ValueError, OSError) as error:
            batch.end(item, error)
    return work(settings, progress, batch)


def work(settings, progress, batch):
    drop.ANSWER = OPENING
    stop, stopped, total, shelved, since = Path(settings["stop"]), False, 2 * batch.total, None, 0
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
            if shelf is not shelved:
                shelved, since = shelf, time.monotonic()
            making = shelf and f'{shelf["name"]}: CharaStudio has finished. Now Blender puts it together, 1 or 2 minutes… {int(time.monotonic() - since)} s'
            text = ". ".join(part for part in (drop.Work.message if item else "", making) if part)
        progress.say("library", batch.exported + len(batch.lines), total, text)
        time.sleep(0.5)
    return {"made": [line for good, line in batch.lines if good], "failed": [line for good, line in batch.lines if not good]}


def outfits(settings, progress):
    root, only = Path(settings["clothes"]), settings.get("only")
    files = [file for file in sorted(root.rglob("*.png")) if only is None or file.relative_to(root).as_posix() in only]
    if settings.get("hair"):
        return ready_outfits(settings, progress, root, files)
    return shelve(settings, progress, root, files, CATALOG, INDEX,
                  lambda file, inside: {"name": export_cards.coordinate_name(file), "tag": "Outfit", "key": dress.CLOTHES, "inside_key": dress.INSIDE,
                                        "about": "Drop it on a character, with CharaStudio open", "entry": {"file": inside.as_posix()}, "group": inside.parts[:-1]})


def charas(settings, progress):
    root = Path(settings["chara"])

    def card(file, inside):
        with open(file, "rb") as source:
            name = drop.character_name(source.read()) or file.stem
        folder = ("Male", *inside.parts[1:-1]) if inside.parts[0] == "male" else inside.parts[1:-1]
        return {"name": name, "tag": "Character", "key": drop.CHARA, "inside_key": drop.CHARA_INSIDE, "group": folder,
                "about": "Drop it on the scene, with CharaStudio open, and the character comes", "entry": {"card": str(file), "file": inside.as_posix()}}
    return shelve(settings, progress, root, [Path(file) for file in settings["only"]], CHARAS, CHARAS_INDEX, card)


def scenes(settings, progress):
    root, library, parts = Path(settings["root"]), Path(settings["library"]), [part for part in PARTS if part in settings["parts"]]
    game = root.parents[2]
    talk, out, shelf, stop = game / "BepInEx/plugins/KKBridge/blender", game / drop.OUT, library / SCENES, Path(settings["stop"])
    for folder in (talk, shelf):
        folder.mkdir(parents=True, exist_ok=True)
    result, clothes = {"made": [], "failed": [], "notes": [], "outfits": 0}, []
    for number, inside in enumerate(settings["scenes"]):
        if stop.exists():
            break
        file = root / inside

        def say(text):
            """CharaStudio says «EXPORT ALL 2/3 · animation, frame 90 of 425»."""
            text = re.sub(r"(:| in) [A-Z]:[\\/].*", "", text)            # where it saved the files: too long to read while it works
            step, frame = re.match(r"EXPORT ALL (\d+)/(\d+) · ", text), re.search(r"frame (\d+) of (\d+)", text)
            share = (int(step[1]) - 1 + (int(frame[1]) / int(frame[2]) if frame else 0)) / int(step[2]) if step else 0
            progress.say("library", number * 100 + min(99, int(100 * share)), 100 * len(settings["scenes"]),
                         f"{file.stem}: {text[step.end():] if step else text}" if text else "")
        try:
            index = store.read_index(shelf / SCENES_INDEX)
            name, again = file.stem, 2              # two scenes with the same name in different folders are not the same
            while any(entry["name"] == name and entry["file"] != inside for entry in index.values()):
                name, again = f"{file.stem} {again}", again + 1
            request = {"scene": settings["before"] + str(file), "name": name, "parts": parts, "clothes": CLOTHES_OF_SCENES}
            answer = ask_studio(talk, request, say, stop)
            clothes += gallery.read_json(talk / "clothes.json") or []
            (talk / "clothes.json").unlink(missing_ok=True)
            if answer.get("folder"):
                made = scene_asset(file, inside, out / answer["folder"], library, index)
                index[made] = {"file": inside, "size": file.stat().st_size, "name": name, "parts": parts, "folder": answer["folder"]}
                store.write_index(shelf / SCENES_INDEX, index)
                result["made"].append(made)
                result["notes"] += [f"{name}: {line}" for line in gallery.read_json(out / answer["folder"] / "todo.json").get("avisos", [])]
        except Exception as error:                      # one that fails does not stop the next ones
            traceback.print_exc()
            result["failed"].append(f"{file.stem}: {error}")
        finally:
            drop.Turn.leave(talk)
    if clothes and not stop.exists():
        root = game / "UserData" / "coordinate"
        ready = ready_outfits({**settings, "hair": "MATCH"}, progress, root, [root / name for name in clothes])
        result["outfits"], result["failed"] = len(ready["made"]), result["failed"] + ready["failed"]
    return result


def ask_studio(talk, request, say, stop):
    """Asks CharaStudio for a scene, when it is not making something for another Blender, and waits. Its last answer."""
    while not drop.Turn.take(talk) or not drop.Turn.free(talk):
        say("waiting, CharaStudio is making something for another Blender")
        if stop.exists():
            raise RuntimeError("stopped")
        time.sleep(0.5)
    for name in ("status.json", "clothes.json", "cancel"):
        (talk / name).unlink(missing_ok=True)
    file, began, lost = talk / "request.json", time.monotonic(), None
    request = {"id": uuid.uuid4().hex, **request}
    gallery.write_json(talk / "request.new", request)
    os.replace(talk / "request.new", file)
    while True:
        drop.Turn.take(talk)                            # it is still ours
        answer, waiting = gallery.read_json(talk / "status.json"), file.is_file()
        if answer.get("id") == request["id"]:
            if answer["state"] == "done":
                return answer
            if answer["state"] == "error":
                raise RuntimeError(answer["message"])
            if (drop.Turn.age(talk / "status.json") or 0) > SILENCE:
                raise RuntimeError("CharaStudio did not finish. Look at its window")
            say(answer["message"])
        elif waiting:
            say("")                                     # CharaStudio is still opening
            if time.monotonic() - began > OPENING:
                file.unlink(missing_ok=True)
                raise RuntimeError("CharaStudio did not answer")
        else:
            lost = lost or time.monotonic()
            if time.monotonic() - lost > drop.LOST:
                raise RuntimeError("the Studio Motion of this CharaStudio is older and cannot do it. Update it, and open CharaStudio again")
        if stop.exists():
            file.unlink(missing_ok=True)
            (talk / "cancel").touch()                   # if it waits for the user to close their scene
            raise RuntimeError("stopped")
        time.sleep(0.5)


def scene_asset(file, inside, export, library, index):
    """The scene in the library: its picture, and what there is in it. One that was there with the same parts is replaced."""
    plan, place = gallery.read_json(export / "todo.json"), "/".join((SCENES, *Path(inside).parts[:-1]))
    data, names = plan.get("datos", {}), [str(item.get("nombre", "")).strip() for item in plan.get("personajes", [])]
    names = [name for name in dict.fromkeys(names) if name]
    counts = [f"{data[key]} {one if data[key] == 1 else many}" for key, one, many in (("objetos", "object", "objects"), ("luces", "light", "lights")) if data.get(key)]
    about = [", ".join(names), data.get("mapa") or "", ", ".join(counts), f"{data['segundos']:.0f} seconds of animation" if data.get("segundos") else "Without animation",
             "It has " + ", ".join(data["partes"]) if data.get("partes") else ""]
    for old in [old for old, entry in index.items() if entry["folder"] == export.name]:
        (library / SCENES / old).unlink(missing_ok=True)
        del index[old]
    return asset(file, inside, library / SCENES, store.catalog(library, place), {
        "name": export.name, "tags": ("Scene", *names, *([data["mapa"]] if data.get("mapa") else [])), "key": drop.SCENE, "inside_key": drop.SCENE_INSIDE,
        "value": str(export / "todo.json"), "inside": f"{export.name}/todo.json", "about": ". ".join(part for part in about if part) + ". Drag it to the 3D view"})


def shelve(settings, progress, root, files, place, index_name, read):
    """One asset for each file, with its picture. What is already there, with the same size, is not made again."""
    library = Path(settings["library"])
    folder = library / place
    folder.mkdir(parents=True, exist_ok=True)
    index, made, failed, ids = store.read_index(folder / index_name), [], [], {}
    have = {(entry["file"], entry["size"]) for name, entry in index.items() if (folder / name).is_file()}
    files = [file for file in files if (file.relative_to(root).as_posix(), file.stat().st_size) not in have]
    for number, file in enumerate(files):
        if Path(settings["stop"]).exists():
            break
        inside = file.relative_to(root)
        progress.say("library", number, len(files), file.stem)
        try:
            thing = read(file, inside)
            group = "/".join((place, *thing["group"]))
            ids[group] = ids.get(group) or store.catalog(library, group)
            made.append(asset(file, inside.as_posix(), folder, ids[group], thing))
            index[made[-1]] = {**thing["entry"], "size": file.stat().st_size}
        except Exception as error:                      # one that is damaged does not stop the others
            failed.append(f"{file.name}: {error}")
    store.write_index(folder / index_name, index)
    return {"made": made, "failed": failed}


def asset(file, inside, folder, catalog, thing):
    """An asset with the picture of a file of the game. Returns its name in the library."""
    collection = bpy.data.collections.new(thing["name"])
    try:
        collection[thing["key"]], collection[thing["inside_key"]] = thing.get("value", str(file)), thing.get("inside", inside)
        collection.asset_mark()
        collection.asset_data.catalog_id = catalog
        collection.asset_data.description = thing["about"]
        for tag in ("Koikatsu", *(thing.get("tags") or [thing["tag"]])):
            collection.asset_data.tags.new(tag)
        store.card_picture(collection, file)
        target = store.free_name(folder, thing["name"])
        collection.name = target.stem
        store.save(collection, target)
        return target.name
    finally:
        bpy.data.collections.remove(collection)


def main():
    settings = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8"))
    progress = Progress(settings)
    try:
        result = (scenes if "scenes" in settings else characters if "cards" in settings else charas if "chara" in settings else outfits)(settings, progress)
        progress.say("library done", 1, 1, json.dumps(result, ensure_ascii=False))
    except Exception as error:
        traceback.print_exc()
        progress.say("error", 0, 0, str(error))
        sys.exit(1)


if __name__ == "__main__":
    main()
