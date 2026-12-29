"""Checks that the launcher updates itself from a made-up newer release, that a broken update does no harm, and that
without internet it uses the parts that came with it.

python3 tests/test_launcher.py     (a few seconds)
Make dist/ first, with tools/make_release.py.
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
import urllib.request
import zipfile

base = Path(tempfile.mkdtemp(prefix="kkbp-plus-test-"))
os.environ.update(XDG_CONFIG_HOME=str(base / "config"), APPDATA=str(base / "config"))
sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "launcher"))
import launcher

newer = base / "newer"
shutil.copytree(ROOT / "dist", newer)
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


def offered(command):
    """Opens a launcher as its user would, and says which new launcher it offers."""
    process = subprocess.Popen([*command, "--no-window", "--source", str(newer)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        address, key = process.stdout.readline().strip().split("?k=")
        return json.load(urllib.request.urlopen(urllib.request.Request(address + "start", b"{}", {"X-Key": key})))["launcher"]
    finally:
        process.terminate()
        process.wait()


nowhere = "https://127.0.0.1:9"            # nothing answers there
spare = launcher.Source(nowhere, ROOT / "dist")
assert spare.catalog()["launcher"]["version"] == launcher.VERSION and not spare.web, "without internet, the parts that came with it"
spare = launcher.Source(str(newer), ROOT / "dist")
assert spare.catalog()["launcher"]["version"] == "99.0.0" and spare.address == str(newer), "with an answer, the release"
try:
    launcher.Source(nowhere).catalog()
    raise SystemExit("an address that does not answer has to say so")
except launcher.Stop:
    pass

command, opened = [sys.executable, str(ROOT / "launcher" / "launcher.py")], []
try:
    assert offered(command) == "99.0.0", "the new launcher is offered"
    launcher.Page.source, page = launcher.Source(str(newer)), object.__new__(launcher.Page)
    page.on_quit, popen, subprocess.Popen = lambda _: None, subprocess.Popen, lambda command, **_: opened.append(command)
    page.on_renew({})
    subprocess.Popen = popen
    assert opened[0][:2] == command, "the program that was there is opened again"
    assert offered(command) == "", "and it opens the new launcher"
    (launcher.DATA / "launcher" / "launcher.py").write_text('VERSION = "99.0.0"\nbroken(\n', encoding="utf-8")
    assert offered(command) == "99.0.0", "a broken update leaves the launcher that was there"
finally:
    shutil.rmtree(base)
print("OK")
