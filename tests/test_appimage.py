"""Uses dist/KKBP-Plus-x86_64.AppImage as its user would: installs every part in a made-up game and an empty Blender
profile, installs them again, and updates itself from a made-up newer release.

python3 tests/test_appimage.py [BLENDER]     (about half a minute; MMD Tools comes from Blender's own site)
Make it first, with app/make_appimage.sh.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "dist" / "KKBP-Plus-x86_64.AppImage"
blender = sys.argv[1] if len(sys.argv) > 1 else shutil.which("blender")
base = Path(tempfile.mkdtemp(prefix="kkbp-plus-test-"))
environment = dict(os.environ, XDG_CONFIG_HOME=str(base / "config"), BLENDER_USER_RESOURCES=str(base / "blender"), ALSOFT_DRIVERS="null")
game = base / "Koikatsu"
(base / "blender").mkdir()
(game / "BepInEx" / "plugins").mkdir(parents=True)
(game / "CharaStudio.exe").touch()


class App:
    def __init__(self, *arguments):
        self.process = subprocess.Popen([APP, "--no-window", *arguments], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=environment)
        self.address, self.key = self.process.stdout.readline().strip().split("?k=")

    def ask(self, name, **what):
        try:
            return json.load(urllib.request.urlopen(urllib.request.Request(self.address + name, json.dumps(what).encode(), {"X-Key": self.key})))
        except urllib.error.HTTPError as error:
            raise SystemExit(f"{name}: {error.read().decode()}")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.process.terminate()
        self.process.wait()


def install(app):
    start = time.time()
    boxes = sorted({p["for"][0] for p in app.ask("start")["downloads"]})
    app.ask("install", game=str(game), blender=blender, parts=boxes, update=False, poses=[], library=str(base / "library"))
    while not (state := app.ask("state"))["finished"] and not state["error"]:
        time.sleep(0.2)
    assert not state["error"], state["error"]
    print(f"{', '.join(boxes)}: {time.time() - start:.0f} s")


try:
    with App() as app:
        parts = app.ask("start")["downloads"]
        install(app)
        install(app)
    addons = {p.parent.name for p in (base / "blender").rglob("__init__.py")} | {p.name for p in (base / "blender").rglob("*.py")}
    plugins = {p.name for p in (game / "BepInEx" / "plugins").rglob("*.dll")}
    assert {"kkbp", "kkbridge_blender", "kk_sliders", "kk_print", "charastudio_click_play.py"} <= addons, addons
    assert {"KKBridge.dll", "KKBP.StudioExport.dll", "KKBP.StudioMotion.dll", "KKBP.StudioPoses.dll"} <= plugins, plugins

    newer = base / "newer"
    shutil.copytree(ROOT / "dist", newer, ignore=shutil.ignore_patterns("*.AppImage"))
    catalog = json.loads((newer / "catalog.json").read_text(encoding="utf-8"))
    mine = catalog["launcher"]
    with zipfile.ZipFile(newer / mine["file"]) as z:
        inside = {name: z.read(name) for name in z.namelist()}
    inside["launcher.py"] = re.sub(rb'(?m)^VERSION = "[^"]*"', b'VERSION = "99.0.0"', inside["launcher.py"])
    with zipfile.ZipFile(newer / mine["file"], "w") as z:
        for name, data in inside.items():
            z.writestr(name, data)
    mine.update(version="99.0.0", sha256=hashlib.sha256((newer / mine["file"]).read_bytes()).hexdigest())
    (newer / "catalog.json").write_text(json.dumps(catalog), encoding="utf-8")
    with App("--source", str(newer)) as app:
        assert app.ask("start")["launcher"] == "99.0.0", "the new launcher is offered"
        app.ask("renew")
        app.process.wait(10)
    time.sleep(3)
    again = subprocess.run(["pgrep", "-f", str(newer)], capture_output=True, text=True).stdout.split()
    assert again, "it opens again by itself"
    subprocess.run(["kill", *again])
    with App("--source", str(newer)) as app:
        assert app.ask("start")["launcher"] == "", "and it is the new one"
finally:
    shutil.rmtree(base)
print("OK", len(parts), "parts")
