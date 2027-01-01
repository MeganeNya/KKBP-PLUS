"""Puts in dist/ what the launcher installs: one zip for each part, and catalog.json with their versions and SHA-256.

python3 tools/make_release.py GAME_FOLDER [--version 1.0.0]
The CharaStudio plugins are compiled against that game. Upload everything in dist/ to a GitHub release: the launchers that
people already have offer the update the next time they open. CHANGELOG.md has to say what is new in that version, and
VERSION in launcher/launcher.py has to go up when the launcher itself changes.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
# id, name, what it is, and the boxes of the launcher that need it. The first box is its own: ticking that one installs
# it again even if it is there; the others only bring it when it is missing or old.
BLENDER = [("kkbp", "KKBP Plus", "kkbp", ["kkbp", "poses", "animations", "kkbridge", "characters", "outfits", "scenes"]),
           ("player", "Click to Play", "charastudio_click_play.py", ["kkbp"]),
           ("bridge", "KKBridge", "kkbridge_blender", ["kkbridge", "maps", "characters", "outfits", "scenes"]),
           ("sliders", "KK Sliders", "kk_sliders", ["sliders", "outfits"]),
           ("print", "KK Print", "kk_print", ["print"])]
STUDIO = [("export", "Studio Export", "KKBP.StudioExport", "export", ["kkbp", "poses", "animations", "kkbridge", "characters", "outfits", "scenes"]),
          ("motion", "Studio Motion", "KKBP.StudioMotion", "motion", ["kkbp", "kkbridge", "maps", "characters", "outfits", "scenes"]),
          ("library", "Studio Poses", "KKBP.StudioPoses", "poses", ["kkbp", "poses", "animations", "sliders", "maps", "characters", "outfits", "scenes"]),
          ("bridge_studio", "KKBridge for CharaStudio", "KKBridge/KKBridge", "bridge", ["kkbridge", "scenes"]),
          ("replace", "Partial Replace", "KKBP.PartialReplace", "partial-replace", ["studio"])]

# Mono's libraries for Japanese text, which the game does not bring and KKBridge needs. They come from KKBridge's repository.
JAPANESE = "https://raw.githubusercontent.com/rintrint/KKBridge/v0.0.6/src/DLLs/"
LIBRARIES = {"I18N.dll": "f9e3272e93111966189b2458dfb792bbdc94452242a3c0696d67a017626cf32b",
             "I18N.CJK.dll": "85166d0ae3a1fe600f4c3b2bc81465d448f4d9a7626a5a5c86c93f8f77594b04",
             "I18N.MidEast.dll": "7dde4fc96d138baa06eb4ba22f60209199f1e74397968db1332eef17b4d817cc",
             "I18N.Other.dll": "5e9320f03b598e8ce18425d6d5f0f7444b3aa79457d00c53fed73b2e93620f41",
             "I18N.Rare.dll": "0f56ae5b9c03167524b33a520e66520c1a9f8935b037f2e89254a1ec716eccd6",
             "I18N.West.dll": "121a0e6aee9a6302d6fe03ba44a2f938b49e2559640c9075ca85853c560ff385"}


def libraries(game, folder):
    """{name: file} of those libraries: the ones of the game's KKBridge, or else downloaded."""
    files = {}
    for name, digest in LIBRARIES.items():
        file = Path(game) / "BepInEx" / "plugins" / "KKBridge" / "DLLs" / name
        if not file.is_file():
            file = Path(folder) / name
            file.write_bytes(urllib.request.urlopen(JAPANESE + name, timeout=60).read())
        if hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            raise SystemExit(f"{file} is not the one expected")
        files[f"KKBridge/{name}"] = file
    return files


def file_name(where, name):
    """The name of a zip says where it goes. It has no version, so that the download buttons of the pages always bring the newest one."""
    return f"{where}-{name.removesuffix(' for CharaStudio').replace(' ', '-')}.zip"


def check_buttons(files):
    """The pages only have buttons for files of the release."""
    for page in ROOT.rglob("*.md"):
        for name in re.findall(r"releases/latest/download/([^)\"\s]+)", page.read_text(encoding="utf-8")):
            if name not in files:
                raise SystemExit(f"{page.relative_to(ROOT)} has a button for {name}, which is not in the release")


def pack(target, files):
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for name, path in files.items():
            z.write(path, name)
    return target


def addon(module):
    """(version, {name inside the zip: file}) of an add-on. An extension (with a manifest) has its files at the root."""
    source = ROOT / "blender" / module
    if source.is_file():
        files, text = {source.name: source}, source.read_text(encoding="utf-8")
    else:
        manifest = source / "blender_manifest.toml"
        root = "" if manifest.is_file() else module + "/"
        files = {root + p.relative_to(source).as_posix(): p for p in sorted(source.rglob("*")) if p.is_file() and "__pycache__" not in p.parts}
        if not root:
            return re.search(r'^version = "([\d.]+)"', manifest.read_text(encoding="utf-8"), re.M)[1], files
        text = (source / "__init__.py").read_text(encoding="utf-8")
    return ".".join(re.findall(r"\d+", re.search(r"""["']version["']:\s*\(([\d, ]+)\)""", text)[1])), files


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("game")
    parser.add_argument("--version", default="1.0.0")
    options = parser.parse_args()
    changes = re.search(rf"^## {re.escape(options.version)}\b.*?\n(.*?)(?=^## |\Z)", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.M | re.S)
    if not changes:
        raise SystemExit(f"CHANGELOG.md does not say what is new in {options.version}")
    shutil.rmtree(DIST, ignore_errors=True)
    DIST.mkdir(exist_ok=True)         # on some disks it stays while a launcher of it is open
    parts = []
    for key, name, module, boxes in BLENDER:
        version, files = addon(module)
        parts.append((key, name, pack(DIST / file_name("Blender", name), files), "blender", boxes, {"module": Path(module).stem, "version": version}))
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run([ROOT / "studio" / "build.sh", options.game, folder], check=True)
        for key, name, dll, source, boxes in STUDIO:
            code = "\n".join(p.read_text(encoding="utf-8-sig") for p in (ROOT / "studio" / source).rglob("*.cs"))
            version = re.search(r'\[BepInPlugin\([^)]*"(\d+\.\d+\.\d+)"\)\]', code)[1]
            built = Path(folder) / f"{Path(dll).name}.dll"
            digest = hashlib.sha256(built.read_bytes()).hexdigest()
            more = {**libraries(options.game, folder), "KKBridge/LICENSES.txt": ROOT / "studio" / "bridge" / "LICENSES.txt"} if key == "bridge_studio" else {}
            files = {f"BepInEx/plugins/{n}": file for n, file in {f"{dll}.dll": built, **more}.items()}
            parts.append((key, name, pack(DIST / file_name("CharaStudio", name), files), "studio", boxes,
                          {"version": version, "files": {f"{dll}.dll": digest, **dict.fromkeys(more, "")}}))      # "": any version will do
    own = re.search(r'^VERSION = "([\d.]+)"', (ROOT / "launcher" / "launcher.py").read_text(encoding="utf-8"), re.M)[1]
    file = pack(DIST / f"launcher-{own}.zip", {p.name: p for p in sorted((ROOT / "launcher").iterdir()) if p.is_file()})
    catalog = {"version": options.version, "news": re.findall(r"^- (.+)$", changes[1], re.M), "launcher": {
        "version": own, "file": file.name, "size": file.stat().st_size, "sha256": hashlib.sha256(file.read_bytes()).hexdigest()}, "parts": []}
    for key, name, file, where, boxes, more in parts:
        data = file.read_bytes()
        catalog["parts"].append({"id": key, "name": name, "file": file.name, "where": where, "for": boxes, "size": len(data),
                                 "sha256": hashlib.sha256(data).hexdigest(), **more})
        print(f"{len(data) / 1e6:6.2f} MB  {file.name}  {more['version']}")
    check_buttons({part["file"] for part in catalog["parts"]} | {"KKBP-Plus-x86_64.AppImage"})
    (DIST / "catalog.json").write_text(json.dumps(catalog, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
