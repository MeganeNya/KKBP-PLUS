"""Installs every part of dist/ in a made-up game and an empty Blender profile, checks that they are found again, and then
updates one of them to a made-up newer release.

python3 tests/test_install.py [BLENDER]     (about half a minute; MMD Tools comes from Blender's own site)
Make dist/ first, with tools/make_release.py.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time
import zipfile

base = Path(tempfile.mkdtemp(prefix="kkbp-plus-test-"))
os.environ.update(XDG_CONFIG_HOME=str(base / "config"), BLENDER_USER_RESOURCES=str(base / "blender"), ALSOFT_DRIVERS="null")
(base / "blender").mkdir()
sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "launcher"))
import launcher

launcher.running = lambda name: False       # nothing of the user is touched, so what they have open does not matter
blender = sys.argv[1] if len(sys.argv) > 1 else shutil.which("blender")
game, source = base / "Koikatsu", launcher.Source(str(ROOT / "dist"))
plugins = game / "BepInEx" / "plugins"
plugins.mkdir(parents=True)
(game / "CharaStudio.exe").touch()
parts = {p["id"]: p for p in source.catalog()["parts"]}
boxes = sorted({p["for"][0] for p in parts.values()})
for box in ("characters", "outfits"):        # ticked alone in an empty Blender, they bring what makes them
    brings = {i for i, p in parts.items() if box in p["for"]}
    assert {"kkbp", "bridge", "export", "motion", "library"} <= brings, (box, brings)


def newer(folder):
    """A copy of dist/ where KK Sliders has another version, with something new inside."""
    shutil.copytree(ROOT / "dist", folder)
    catalog = json.loads((folder / "catalog.json").read_text(encoding="utf-8"))
    changes = {"kk_sliders/__init__.py": lambda t: re.sub(r'"version": \([^)]*\)', '"version": (99, 0, 0)', t).replace("\ndef register():", "\nfixes.ONLY_IN_THE_NEW_ONE\n\n\ndef register():"),
               "kk_sliders/fixes.py": lambda t: t + "\nONLY_IN_THE_NEW_ONE = True\n"}
    part = next(p for p in catalog["parts"] if p["id"] == "sliders")
    file = folder / part["file"]
    with zipfile.ZipFile(file) as z:
        inside = {name: z.read(name) for name in z.namelist()}
    with zipfile.ZipFile(file, "w") as z:
        for name, data in inside.items():
            z.writestr(name, changes[name](data.decode()) if name in changes else data)
    part.update(version="99.0.0", size=file.stat().st_size, sha256=hashlib.sha256(file.read_bytes()).hexdigest())
    (folder / "catalog.json").write_text(json.dumps(catalog), encoding="utf-8")
    return launcher.Source(str(folder))


def look():
    inventory = launcher.Inventory(source, str(game), blender, str(base / "library"))
    inventory.over.wait()
    assert not inventory.error, inventory.error
    return inventory


def install(*ticked, update=False):
    start, inventory = time.time(), look()
    work = launcher.Work(source, {"game": str(game), "blender": blender, "parts": ticked, "update": update, "poses": [], "library": str(base / "library")}, inventory)
    while not (work.finished or work.error):
        time.sleep(0.1)
    assert not work.error, work.error
    print(f"{', '.join(ticked) or 'update'}: {sorted(work.files)} in {time.time() - start:.0f} s", work.notes)
    return work


try:
    assert set(look().states.values()) == {""}, "an empty Blender and game have nothing"
    install(*boxes)
    states = look().states
    assert set(states.values()) == {"same"} and set(states) == set(parts), states
    for part in parts.values():
        for name, digest in part.get("files", {}).items():
            assert digest in ("", hashlib.sha256((plugins / name).read_bytes()).hexdigest()), name
    old = next(plugins / name for part in parts.values() for name in part.get("files", {}))
    old.write_bytes(b"old")
    assert list(look().states.values()).count("old") == 1, "a changed plugin is an old one"
    work = install(*boxes)
    assert set(look().states.values()) == {"same"} and (work.backup / old.name).read_bytes() == b"old", "the old one is kept"
    source = newer(base / "newer")
    assert [k for k, v in look().states.items() if v == "old"] == ["sliders"], "only what changed is offered"
    assert list(install(update=True).files) == ["sliders"] and set(look().states.values()) == {"same"}, "it is updated and still turned on"
    source = launcher.Source(str(ROOT / "dist"))
    assert look().states["sliders"] == "same", "an older release never replaces a newer add-on"
finally:
    shutil.rmtree(base)
print("OK", len(parts), "parts:", ", ".join(boxes))
