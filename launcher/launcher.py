"""KKBP Plus launcher: installs the parts the user ticks and makes the asset library of their own CharaStudio.

It is a small web server that only this computer can reach, and page.html is its window. The window is a program of its
own with pywebview (WebView2 on Windows, Qt on Linux); without it, a browser shows the same page.

    python launcher.py [--source FOLDER_OR_URL] [--no-window]

What can be installed is listed in catalog.json, at the source: a folder, or the address of a GitHub release
(https://github.com/OWNER/REPO/releases/latest/download). Every file is checked against the SHA-256 of the catalog.
When there is a newer release, the first screen offers to update what is installed, and this launcher too: its new version
is kept with its settings, and the program that was downloaded the first time opens that one.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import shutil
import sqlite3
import struct
import subprocess
import sys
import threading
import time
import platform
import traceback
import urllib.parse
import urllib.request
import webbrowser
import zipfile
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "1.6.0"                       # of the launcher, not of what it installs
HERE = Path(__file__).resolve().parent
WINDOWS = os.name == "nt"
DATA = (Path(os.environ.get("APPDATA", Path.home())) / "KKBP Plus" if WINDOWS
        else Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "kkbp-plus")
KEY = secrets.token_urlsafe(24)         # only the page opened by this launcher knows it
OLDEST_BLENDER = (5, 2)
NEWS = "kkbp-plus-library.json"         # what the add-ons of an open Blender look for (library_news.py)
INSIDE = "KKBPPLUS_LAUNCHER"             # set while an updated launcher runs: the program that opened it
FIRST = json.loads(os.environ.get(INSIDE) or "null") or (
    [os.environ.get("APPIMAGE") or sys.executable] if getattr(sys, "frozen", False) else [sys.executable, str(HERE / "launcher.py")])
NO_WINDOW = {"creationflags": 0x08000000} if WINDOWS else {}


class Log:
    """What happened in this session, in a file that the user can send with a problem: DATA/logs, the last ten. Without the
    name of the user: their folder is written as ~."""
    lock, file, last = threading.Lock(), None, ""

    @classmethod
    def start(cls):
        folder = DATA / "logs"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            for old in sorted(folder.glob("kkbp-plus-*.txt"))[:-9]:
                old.unlink(missing_ok=True)
            cls.file = folder / f"kkbp-plus-{time.strftime('%Y%m%d-%H%M%S')}.txt"
            cls.write(f"KKBP Plus launcher {VERSION} on {platform.platform()}, Python {platform.python_version()}")
        except OSError:
            cls.file = None             # without a log the launcher works the same

    @classmethod
    def write(cls, text):
        text = str(text).rstrip()
        home = str(Path.home())
        for name in {home, home.replace("\\", "/"), home.replace("\\", "\\\\")} if len(home) > 3 else ():
            text = text.replace(name, "~")
        text = re.sub(rf"(?<=[/\\]){re.escape(Path.home().name)}(?=[/\\])", "user", text) if Path.home().name else text     # of the disks of Linux too
        with cls.lock:
            if cls.file is None or not text or text == cls.last:
                return
            cls.last = text
            try:
                with open(cls.file, "a", encoding="utf-8") as out:
                    out.write(time.strftime("%H:%M:%S  ") + text.replace("\n", "\n          ") + "\n")
            except OSError:
                pass

    @classmethod
    def error(cls, error):
        """Any error that is not for the user, with where it happened."""
        traceback.print_exc()
        cls.write("".join(traceback.format_exception(error)))

    @classmethod
    def tail(cls, title, file, lines=60):
        try:
            text = Path(file).read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]
        except OSError:
            return
        cls.write(f"--- the end of {title}\n" + "\n".join(text))


class Stop(Exception):
    """A problem to show to the user as it is, without a traceback."""


def numbers(version):
    """1.10.0 is newer than 1.9.0."""
    return tuple(int(n) for n in re.findall(r"\d+", version))


def count(number, thing):
    return f"{number} {thing}" + ("" if number == 1 else "s")


# ---------------------------------------------------------------- settings

def load_settings():
    try:
        return json.loads((DATA / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(**changes):
    settings = {**load_settings(), **changes}
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "settings.json").write_text(json.dumps(settings, indent=1, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------- Koikatsu and Blender

def lutris_games():
    """{folder of the game: command that opens CharaStudio} of what Lutris has installed."""
    found = {}
    for data in (Path.home() / ".local/share/lutris", Path.home() / ".var/app/net.lutris.Lutris/data/lutris"):
        if not (data / "pga.db").is_file():
            continue
        try:
            base = sqlite3.connect((data / "pga.db").as_uri() + "?mode=ro", uri=True)
            rows = base.execute("SELECT id, configpath FROM games WHERE installed = 1 AND runner = 'wine'").fetchall()
            base.close()
        except sqlite3.Error:
            continue
        program = "flatpak run net.lutris.Lutris" if ".var" in data.parts else "lutris"
        for number, config in rows:
            for folder in (data / "games", Path.home() / ".config/lutris/games"):
                try:
                    text = (folder / f"{config}.yml").read_text(encoding="utf-8")
                except OSError:
                    continue
                exe = re.search(r"^  exe:[ ]*(.+(?:\n {3,}.+)*)", text, re.M)     # a long path goes on in the next line
                exe = Path(re.sub(r"\n +", " ", exe[1]).strip("'\"")) if exe else Path()
                if exe.name.lower() == "charastudio.exe":
                    found[str(exe.parent)] = f"{program} lutris:rungameid/{number}"
                elif (exe.parent / "CharaStudio.exe").is_file():
                    found.setdefault(str(exe.parent), "")
                break
    return found


def find_games():
    found = [load_settings().get("game", "")]
    if not WINDOWS:
        found += lutris_games()
    if WINDOWS:
        import winreg
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for key in (r"Software\Illusion\Koikatu\Koikatu", r"Software\illusion\Koikatu\koikatu"):
                try:
                    with winreg.OpenKey(root, key) as handle:
                        found.append(winreg.QueryValueEx(handle, "INSTALLDIR")[0])
                except OSError:
                    pass
    return list(dict.fromkeys(str(Path(g)) for g in found if g and Path(g).is_dir()))


def check_game(folder):
    """{ok, text, missing}: whether this is a Koikatsu with everything the plugins need."""
    path = Path(folder)
    if not folder or not path.is_dir():
        return {"ok": False, "text": "This folder does not exist"}
    if (path / "KoikatsuSunshine.exe").is_file():
        return {"ok": False, "text": "This is Koikatsu Sunshine. Only the first Koikatsu works for now"}
    if not (path / "CharaStudio.exe").is_file():
        return {"ok": False, "text": "CharaStudio.exe is not here. Choose the folder that has it"}
    plugins = path / "BepInEx" / "plugins"
    if not plugins.is_dir():
        return {"ok": False, "text": "This Koikatsu has no BepInEx, and the plugins need it"}
    missing = [name for name, file in (("KKAPI", "KKAPI.dll"), ("KKBP Exporter", "KKBP_Exporter.dll"))
               if not any(plugins.rglob(file))]
    return {"ok": True, "text": "Koikatsu found", "missing": missing, "poses": pose_folders(path),
            "studio_command": "" if WINDOWS else lutris_games().get(str(path), "")}


def plugin_places(game, parts):
    """{name in the catalog: where that plugin is, or where it goes}: some people keep them in folders of their own."""
    plugins = Path(game) / "BepInEx" / "plugins"
    there = {file.name.lower(): file for file in plugins.rglob("*.dll")}
    return {name: plugins / name if (plugins / name).is_file() else there.get(Path(name).name.lower(), plugins / name)
            for part in parts for name in part.get("files", ())}


def pose_folders(game):
    root = game / "UserData" / "Studio" / "pose"
    count = {}
    for file in root.rglob("*.dat") if root.is_dir() else ():
        name = file.parent.relative_to(root).as_posix()
        count["" if name == "." else name] = count.get("" if name == "." else name, 0) + 1
    return [{"key": k, "name": k.replace("~", "").strip() or "Without a folder", "count": n} for k, n in sorted(count.items())]


def listed(root, others=()):
    """The pictures of a folder of the game, the newest first: [(file, the folder it is in)]. others: {name: another one}"""
    found = []
    for name, place in [("", root), *others]:
        for file in place.rglob("*.png") if place.is_dir() else ():
            inside = file.parent.relative_to(place).as_posix()
            try:
                when = file.stat().st_mtime
            except OSError:                 # Windows allows names that are too long for Linux
                continue
            found.append((when, file, "/".join(part for part in (name, "" if inside == "." else inside) if part)))
    return [(file, folder) for _when, file, folder in sorted(found, key=lambda item: item[0], reverse=True)]


def cards(game):
    chara = Path(game) / "UserData" / "chara"
    return listed(chara / "female", [("Male", chara / "male")])


def scene_folder(game):
    """UserData/Studio/scene, as it is written in this game: CharaStudio does not mind the capitals, but Linux does."""
    folder = Path(game) / "UserData"
    for name in ("Studio", "scene"):
        folder = next((f for f in folder.iterdir() if f.name.lower() == name.lower()), folder / name) if folder.is_dir() else folder / name
    return folder


def read_index(file):
    """{file of the library: where it is from} of the characters or the outfits, without the ones that were deleted."""
    try:
        return {name: entry for name, entry in json.loads(file.read_text(encoding="utf-8")).items() if (file.parent / name).is_file()}
    except (OSError, ValueError):
        return {}


def outfit_files(game):
    """{(clothes file of the game, its size)}, as the library writes them."""
    root = Path(game) / "UserData" / "coordinate"
    return {(f.relative_to(root).as_posix(), f.stat().st_size) for f, _folder in listed(root)}


def card_picture(file):
    """Only the picture: the character goes behind it in the same file, and it can be a hundred times bigger."""
    with open(file, "rb") as f:
        data = f.read(8)
        while len(head := f.read(8)) == 8:
            data += head + f.read(int.from_bytes(head[:4], "big") + 4)
            if head[4:] == b"IEND":
                break
    return data


def card_name(file):
    name = re.sub(r"^Koikatu_[FM]_\d+_?", "", file.stem)
    return re.sub(r"_?\d{14,}$", "", name).replace("_", " ").strip() or file.stem


def coordinate_name(file):
    """As card_name, for the clothes. The ones that were saved without a name have the date: KKCoordeF_20261028152531697."""
    if when := re.fullmatch(r"KKCoorde[FM]?_(\d{4})(\d\d)(\d\d)(\d\d)(\d\d)\d*", file.stem):
        return "{}-{}-{} {}:{}".format(*when.groups())
    return re.sub(r"^KKCoorde[FM]?_|[_ ]?\d{14,}$", "", file.stem).replace("_", " ").strip() or file.stem


# ---------------------------------------------------------------- what is dropped on the window

KEPT = "KKBP Plus"                  # the folder of the game where the dropped cards go, inside the one of their kind


def card_kind(mark):
    """What a PNG is, by what comes after its picture: character, outfit, scene, sunshine, other (another game) or picture."""
    if re.match(rb"[\x05-\x0c]\d+\.\d+\.\d+", mark):
        return "scene"
    name = re.match(rb".{0,8}?\xe3\x80\x90(\w+)\xe3\x80\x91", mark, re.S)
    if not name:
        return "picture"
    return {b"KoiKatuChara": "character", b"KoiKatuCharaS": "character", b"KoiKatuCharaSP": "character", b"KoiKatuClothes": "outfit",
            b"KoiKatuCharaSun": "sunshine"}.get(name[1], "other")


def picture_end(data):
    """Where the picture of a PNG ends."""
    at = 8
    while data[:8] == b"\x89PNG\r\n\x1a\n" and at + 8 <= len(data):
        size, name = int.from_bytes(data[at:at + 4], "big"), data[at + 4:at + 8]
        at += size + 12
        if name == b"IEND":
            return at
    return len(data)


PLACES = {"character": "chara", "outfit": "coordinate", "scene": "Studio/scene"}


def place_of(game, kind):
    return scene_folder(game) if kind == "scene" else Path(game) / "UserData" / PLACES[kind]


def by_size(game):
    """{(kind, size): [cards of the game]}: to know whether a dropped one is there already."""
    found = {}
    for kind in PLACES:
        for file in place_of(game, kind).rglob("*.png"):
            try:
                found.setdefault((kind, file.stat().st_size), []).append(file)
            except OSError:                 # a name that is too long for Linux
                pass
    return found


def keep_card(game, name, data, have):
    """Puts a dropped card in the game, and says where: (kind, file). One that the game has already stays where it is, and one
    of Koikatsu Sunshine is converted."""
    end = picture_end(data)
    if card_kind(data[end:end + 96]) == "sunshine":
        try:
            data = runpy.run_path(str(HERE / "sunshine.py"))["to_koikatsu"](data, end)
        except (ValueError, KeyError, IndexError, struct.error) as error:
            raise Stop(f"{name} is of Koikatsu Sunshine and could not be converted ({error})")
    mark = data[end:]
    kind = card_kind(mark[:96])
    if kind not in PLACES:
        raise Stop(f"{name} is not a chara card, an outfit nor a scene of Koikatsu")
    for file in have.get((kind, len(data)), ()):
        if file.is_file() and file.read_bytes() == data:
            return kind, file
    root = place_of(game, kind)
    folder = root / ("male" if re.search(rb"\xa3sex\x00", mark) else "female") / KEPT if kind == "character" else root / KEPT
    folder.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", Path(name).stem).strip(" .")[:120] or "Card"
    file, number = folder / f"{stem}.png", 2
    while file.exists():
        file, number = folder / f"{stem} {number}.png", number + 1
    fresh = file.with_suffix(".new")
    fresh.write_bytes(data)
    fresh.replace(file)
    have.setdefault((kind, len(data)), []).append(file)
    return kind, file


def find_blenders():
    names = [load_settings().get("blender", "")]
    if WINDOWS:
        for base in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")):
            if base:
                names += Path(base, "Blender Foundation").glob("Blender */blender.exe")
                names.append(Path(base, "Steam", "steamapps", "common", "Blender", "blender.exe"))
    else:
        names.append(shutil.which("blender") or "")
        for folder in (Path("/opt"), Path.home() / "Applications", Path.home()):
            names += [*folder.glob("blender*/blender"), *folder.glob("blender*/blender*/blender")]
        names.append(Path.home() / ".local/share/Steam/steamapps/common/Blender/blender")
        names += [p / "exports/bin/org.blender.Blender" for p in (Path("/var/lib/flatpak"), Path.home() / ".local/share/flatpak")]
    files = list(dict.fromkeys(str(n) for n in names if str(n) and Path(n).is_file()))
    return [b for b in map(check_blender, files) if b["ok"]]


_versions = {}


def check_blender(file):
    path = Path(file)
    if path.is_dir():
        path = path / ("blender.exe" if WINDOWS else "blender")
    if not file or not path.is_file():
        return {"ok": False, "path": str(file), "text": "Blender is not here"}
    if str(path) not in _versions:
        try:
            out = subprocess.run([str(path), "--version"], capture_output=True, text=True, timeout=30, **NO_WINDOW).stdout
        except (OSError, subprocess.TimeoutExpired):
            out = ""
        _versions[str(path)] = re.search(r"Blender (\d+)\.(\d+)\.?(\d*)", out)
    version = _versions[str(path)]
    if not version:
        return {"ok": False, "path": str(path), "text": "This file is not Blender"}
    ok = (int(version[1]), int(version[2])) >= OLDEST_BLENDER
    return {"ok": ok, "path": str(path), "version": version[0], "text": version[0] if ok else
            f"{version[0]} is too old: {OLDEST_BLENDER[0]}.{OLDEST_BLENDER[1]} or newer is needed"}


def studio_is_old(game, parts):
    """If the open CharaStudio started before its plugins were written: it still has the old ones. Windows does not let
    anybody write them while it is open."""
    if WINDOWS:
        return False
    try:
        boot = int(re.search(r"^btime (\d+)", Path("/proc/stat").read_text(), re.M)[1])
        opened = [boot + int(stat.read_text().rpartition(")")[2].split()[19]) / os.sysconf("SC_CLK_TCK") for stat in Path("/proc").glob("[0-9]*/stat")
                  if stat.with_name("comm").read_text().strip() == "CharaStudio.exe"]
    except (OSError, ValueError, TypeError, IndexError):
        return False
    written = [place.stat().st_mtime for place in plugin_places(game, [part for part in parts if part["where"] == "studio" and {"kkbp", "kkbridge"} & set(part["for"])]).values()
               if place.is_file()]
    return bool(opened and written) and max(written) > max(opened)


def running(name):
    """Whether a program is open. On Linux the games run with Wine and keep their .exe name."""
    if WINDOWS:
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {name}.exe", "/NH"], capture_output=True, text=True, **NO_WINDOW).stdout
        return f"{name}.exe".lower() in out.lower()
    for comm in Path("/proc").glob("[0-9]*/comm"):
        try:
            if comm.read_text().strip() not in (name, name + ".exe"):
                continue
            arguments = (comm.parent / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if not {b"-b", b"--background", b"--command"} & set(arguments):
            return True
    return False


# ---------------------------------------------------------------- what is already there

def plain(text):
    """A name to compare: CharaStudio's «Female: Cut-In» is the folder «Female_ Cut-In» in a library."""
    return " ".join(re.sub(r'[<>:"|?*_\x00-\x1f\\]', " ", text).strip(" .~").casefold().split())


def plain_group(path):
    """The first folder and the rest: «Male: Polearm / Spear» is one name for CharaStudio."""
    first, _, rest = path.partition("/")
    return plain(first) + "/" + plain(rest.replace("/", " "))


def pose_name(file):
    """The name a pose has inside CharaStudio, which is the one of its asset."""
    data = file.read_bytes()[:600]
    at = data.find("【pose】".encode())
    try:
        at += len("【pose】".encode()) + 8       # its version and the sex of the character
        size = shift = 0
        while True:
            byte = data[at]
            at, size, shift = at + 1, size | (byte & 127) << shift, shift + 7
            if byte < 128:
                return data[at:at + size].decode("utf-8")
    except (IndexError, UnicodeDecodeError):
        return file.stem


class Had:
    """The assets of a kind that Blender already has, by group."""

    def __init__(self, groups):
        self.total = sum(map(len, groups.values()))
        self.names = {}
        for group, names in groups.items():
            self.names.setdefault(plain_group(group), Counter()).update(
                plain(re.sub(r"^\[(Loop|Animation|Animación|Pose)\] ", "", name)) for name in names)

    def missing(self, group, items):
        """The items [(id, name, other names)] of a group that are not in Blender. The other name of an animation is the
        Japanese one: it is the one it has if the translator did not know it yet."""
        left = Counter(self.names.get(plain_group(group), ()))

        def take(name):
            left[name] -= 1
            return left[name] >= 0
        out = [(key, [plain(name) for name in names]) for key, *names in items]
        out = [(key, names) for key, names in out if not any(map(take, names))]
        if len(items) > 1 and len(items) == sum(self.names.get(plain_group(group), Counter()).values()):
            return []       # as many as in the game: the mod, or the translation, gave some of them another name
        # Two with the same name are «Jump» and «Jump.001» in Blender, and «Look 10.08» and «Look 10.001».
        left = Counter(name[:-4] for name in (+left).elements() if re.search(r"\.\d{3}$", name))
        return [key for key, names in out if not any(take(name) or take(re.sub(r"\.\d+$", "", name)) for name in names)]


class Inventory:
    """Looks at the user's Blender and Koikatsu, in the background, while they choose."""

    def __init__(self, source, game, blender, library):
        self.asked = (game, blender, library)
        self.source, self.game, self.blender, self.library = source, Path(game), blender, library
        self.progress, self.error, self.data = "", "", None
        self.over = threading.Event()
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        try:
            DATA.mkdir(parents=True, exist_ok=True)
            result = DATA / f"found-{secrets.token_hex(4)}.json"
            modules = ",".join(part["module"] for part in self.source.catalog()["parts"] if "module" in part)
            process = subprocess.Popen([self.blender, "-b", "--python-exit-code", "7", "--python", str(HERE / "scan.py"), "--", str(result),
                                        str(DATA / "scanned.json"), modules, str(Path(self.library).expanduser())], stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", **NO_WINDOW)
            for line in process.stdout:
                if step := re.match(r"KKBPPLUS (\d+) (\d+)", line):
                    self.progress = f"{int(step[1]) * 100 // int(step[2])}%"
            process.wait()
            found = json.loads(result.read_text(encoding="utf-8"))
            result.unlink()
            self.animations, self.poses_had, self.maps_had = Had(found["animations"]), Had(found["poses"]), Had(found["maps"])
            self.states = self.look_at_parts(found["addons"])
            self.poses = self.look_at_poses()
            self.data = True
        except Exception as error:
            Log.error(error)
            self.error = str(error) or type(error).__name__
        self.over.set()

    def look_at_parts(self, addons):
        """{id of the part: "" (not there), "old", "same" or "linked"}"""
        states, parts = {}, self.source.catalog()["parts"]
        places = plugin_places(self.game, parts)
        for part in parts:
            if part["where"] == "studio":
                # without a digest it is a library, which other plugins can share: any version will do
                there = [places[name].is_file() and digest in ("", hashlib.sha256(places[name].read_bytes()).hexdigest()) for name, digest in part["files"].items()]
                states[part["id"]] = "same" if all(there) else "old" if any(places[name].is_file() for name, digest in part["files"].items() if digest) else ""
            else:
                addon = addons[part["module"]]
                states[part["id"]] = "" if not addon else "linked" if addon["linked"] else "same" if numbers(addon["version"]) >= numbers(part["version"]) else "old"
        return states

    def look_at_poses(self):
        """{folder: (files, the ones Blender does not have)}"""
        root, folders = self.game / "UserData" / "Studio" / "pose", {}
        for file in sorted(root.rglob("*.dat")) if root.is_dir() else ():
            name = file.parent.relative_to(root).as_posix()
            folders.setdefault("" if name == "." else name, []).append((file.relative_to(root).as_posix(), pose_name(file)))
        return {folder: ([f for f, _ in items], self.poses_had.missing(folder, items)) for folder, items in folders.items()}

    def kept(self, kind, listed):
        """The lists of animations and maps are only known with CharaStudio open: the one of the last time is kept."""
        file = DATA / f"{kind}-{hashlib.sha256(str(self.game).encode()).hexdigest()[:12]}.json"
        if listed is not None:
            file.write_text(json.dumps(listed, ensure_ascii=False), encoding="utf-8")
            return listed
        try:
            return json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def maps(self, listed=None):
        """[{key, name, count, missing: ids}] of the maps of the game, one by one."""
        listed = self.kept("maps", listed)
        if listed is None:
            return None
        missing = set(self.maps_had.missing("", listed))
        return [{"key": str(number), "name": name, "count": 1, "missing": [number] if number in missing else []} for number, name, *_ in listed]

    def groups(self, listed=None):
        """[{key, name, count, missing: ids}] of the animations of the game."""
        listed = self.kept("animations", listed)
        if listed is None:
            return None
        return [{"key": g["key"], "name": g["name"], "count": len(g["items"]), "missing": self.animations.missing(g["name"], g["items"])} for g in listed]

    def view(self):
        if not self.over.is_set():
            return {"ready": False, "progress": self.progress}
        if self.error:
            return {"ready": True, "error": self.error}
        def total(groups):
            return groups and {"count": sum(g["count"] for g in groups), "missing": sum(len(g["missing"]) for g in groups)}
        library = Path(self.library).expanduser()
        clothes, kept = outfit_files(self.game), {(entry["file"], entry["size"]) for entry in read_index(library / "Outfits" / "outfits.json").values() if entry.get("ready")}
        return {"ready": True, "parts": self.states, "outfits": {"count": len(clothes), "missing": len(clothes - kept)}, "poses": {k: len(missing) for k, (_, missing) in self.poses.items()},
                "in_blender": {"poses": self.poses_had.total, "animations": self.animations.total, "maps": self.maps_had.total,
                               "characters": len(read_index(library / "Characters" / "characters.json")),
                               "scenes": len(read_index(library / "Scenes" / "scenes.json"))},
                "animations": total(self.groups()), "maps": total(self.maps())}


# ---------------------------------------------------------------- the source of the downloads

class Source:
    """Where the parts come from. `spare` is the folder used instead when the address does not answer the first time."""

    def __init__(self, address, spare=None):
        self.address, self.spare = address.rstrip("/"), spare
        self.web = self.address.startswith("https://")

    def open(self, name):
        if not re.fullmatch(r"[\w .()+-]+", name):
            raise Stop(f"Strange file name in the catalog: {name}")
        if self.web:
            return urllib.request.urlopen(f"{self.address}/{urllib.parse.quote(name)}", timeout=30)
        return open(Path(self.address) / name, "rb")

    reading = threading.RLock()     # the window can ask twice at once, and the spare is changed only once

    def catalog(self):
        with self.reading:
            return self.read_catalog()

    def read_catalog(self):
        try:
            with self.open("catalog.json") as f:
                found = json.loads(f.read().decode("utf-8"))
        except (OSError, ValueError) as error:
            if self.spare and (self.spare / "catalog.json").is_file():
                self.__init__(str(self.spare))
                return self.read_catalog()
            raise Stop(f"The list of downloads could not be read ({error})")
        self.spare = None           # from here on everything comes from the same place
        return found

    def fetch(self, part, folder, progress):
        target = Path(folder) / part["file"]
        digest, done = hashlib.sha256(), 0
        with self.open(part["file"]) as source, open(target, "wb") as out:
            while block := source.read(1 << 18):
                out.write(block)
                digest.update(block)
                done += len(block)
                progress(done, part["size"])
        if digest.hexdigest() != part["sha256"]:
            target.unlink()
            raise Stop(f"{part['name']} did not arrive complete. Try again")
        return target


# ---------------------------------------------------------------- the work

class Work:
    """One installation. The page asks for `view()` twice a second."""

    def __init__(self, source, choice, inventory):
        self.source, self.choice, self.inventory = source, choice, inventory
        self.game, self.blender = Path(choice["game"]), check_blender(choice["blender"])["path"]
        self.ticked = set(choice["parts"])
        self.update = choice.get("update", False)       # only what is there and old, whatever the boxes say
        self.steps, self.groups, self.choosing, self.picked = [], None, "", threading.Event()
        self.error, self.finished, self.cancelled, self.notes = "", False, False, []
        self.used_studio = self.recording = False
        self.added = []                                 # add-ons that were turned on
        self.backup = DATA / "backups" / time.strftime("%Y%m%d-%H%M%S")
        self.temp = DATA / "work" / str(os.getpid())       # its own: with two launchers open, one wrote over the progress of the other
        self.plan = [("download", "Download", self.download), ("blender", "Install in Blender", self.install_blender),
                     ("studio", "Install in Koikatsu", self.install_studio)]
        if self.ticked & {"poses", "animations", "maps"}:
            what = [word for word in ("poses", "animations", "maps") if word in self.ticked]
            what = ", ".join(what[:-1]) + " and " + what[-1] if len(what) > 1 else what[0]
            self.plan += [("record", f"{what.capitalize()} from CharaStudio", self.record), ("assets", "Create the assets in Blender", self.assets)]
        if "outfits" in self.ticked:
            self.plan.append(("outfits", "Outfits" if choice.get("clothes_shelf") == "cards" else "Outfits from CharaStudio", self.outfits))
        if "scenes" in self.ticked:
            self.plan.append(("scenes", "Scenes from CharaStudio", self.scenes))
        if "characters" in self.ticked:
            self.plan.append(("characters", "Chara cards", self.chara_cards) if choice.get("shelf") == "cards" else ("characters", "Characters from CharaStudio", self.characters))
        Log.write(f"Install {', '.join(sorted(self.ticked)) or 'updates'}. Blender: {self.blender}. Game: {self.game}. CharaStudio open: {running('CharaStudio')}. Blender open: {running('blender')}")
        self.steps = [{"id": i, "name": n, "state": "waiting", "text": "", "done": 0, "total": 0} for i, n, _ in self.plan]
        self.now = self.steps[0]
        threading.Thread(target=self.run, daemon=True).start()

    def view(self):
        return {"steps": self.steps, "error": self.error, "finished": self.finished, "notes": self.notes, "pictures": self.map_pictures(),
                "groups": self.groups if self.now["state"] == "choose" else None, "choosing": self.choosing}

    def map_pictures(self):
        """The maps that have their picture already: CharaStudio writes them while the user looks at the list."""
        if self.now["state"] != "choose" or self.choosing != "maps":
            return []
        return [file.stem for file in (self.job / "map-pictures").glob("*.jpg")]

    def say(self, text="", done=0, total=0):
        self.now.update(text=text, done=done, total=total)
        if self.recording:
            self.sign()
        if not total or done >= total:
            Log.write(text)
        if self.cancelled:
            raise Stop("Cancelled")

    def run(self):
        try:
            shutil.rmtree(self.temp, ignore_errors=True)
            for old in self.temp.parent.glob("*"):          # of a launcher that was closed by force
                if time.time() - old.stat().st_mtime > 86400:
                    shutil.rmtree(old, ignore_errors=True) if old.is_dir() else old.unlink(missing_ok=True)
            self.temp.mkdir(parents=True)
            for step, (_id, _name, function) in zip(self.steps, self.plan):
                self.now = step
                step["state"] = "working"
                Log.write(f"== {_name}")
                function()
                step.update(state="done", done=0, total=0)
            if self.used_studio and running("CharaStudio"):
                self.notes.append("CharaStudio is still open. Make more with it, or close it")
            self.finished = True
            Log.write("Finished. " + " | ".join(self.notes))
            shutil.rmtree(self.temp, ignore_errors=True)
        except Exception as error:
            if not isinstance(error, Stop):
                Log.error(error)
            Log.write(f"Stopped in «{self.now['name']}»: {error}")
            if not self.cancelled:
                Log.tail("what Blender said", self.temp / "library.txt")
                if self.now["id"] in ("record", "characters", "outfits", "scenes"):
                    Log.tail("CharaStudio's own log", self.game / "BepInEx" / "LogOutput.log")
            self.clean()
            self.now["state"] = "failed"
            self.error = str(error) or type(error).__name__

    def clean(self):
        """Takes away what was left in the game: the recording and the character exported only for it."""
        self.unsign()
        if not hasattr(self, "job"):
            return
        for _ in range(60):         # CharaStudio has to see that it was cancelled before the folder goes
            try:
                state = json.loads((self.job / "state.json").read_text(encoding="utf-8"))["phase"]
            except (OSError, ValueError):
                state = ""
            if not self.cancelled or state in ("cancelled", "done", "error") or not running("CharaStudio"):
                break
            time.sleep(0.5)
        new = [f for f in (self.game / "Export_PMX").glob("*_Studio_*") if f not in self.before]
        for folder in [self.job, *(new if len(new) == 1 else ())]:
            shutil.rmtree(folder, ignore_errors=True)

    # -- parts

    def wait_closed(self, why):
        """An open CharaStudio has to start again: the user is told, and the rest goes on by itself."""
        while running("CharaStudio"):
            self.say(why + " Close it, and this goes on by itself")
            time.sleep(0.5)

    def download(self):
        self.files = {}
        while not self.inventory.over.wait(0.3):
            self.say("Looking at what you already have", 0, 0)
        if self.inventory.error:
            raise Stop("Your Blender could not be read: " + self.inventory.error)
        # What is already there comes down again only when its own box is ticked: that repairs it.
        parts = self.source.catalog()["parts"]
        wanted = [p for p in parts if self.inventory.states[p["id"]] == "old"] if self.update else \
            [p for p in parts if self.ticked & set(p["for"]) and (p["for"][0] in self.ticked or self.inventory.states[p["id"]] not in ("same", "linked"))]
        Log.write("Parts: " + ", ".join(f"{p['id']} {p['version']} ({self.inventory.states[p['id']] or 'not there'})" for p in parts))
        self.uses_kkbp = any(p["id"] == "kkbp" and (p in wanted or self.ticked & set(p["for"])) for p in parts)
        for part in wanted:
            self.files[part["id"]] = (part, self.source.fetch(part, self.temp, lambda d, t, n=part["name"]: self.say(n, d, t)))
        self.say(count(len(wanted), "file") if wanted else "Nothing to download")

    def run_blender(self, *arguments, timeout=900):
        """Runs Blender without a window and returns what it printed."""
        result = subprocess.run([self.blender, *map(str, arguments)], capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=timeout, **NO_WINDOW)
        if result.returncode:
            Log.write(f"Blender ended with {result.returncode}: {' '.join(map(str, arguments))[:200]}\n" + "\n".join((result.stdout + result.stderr).splitlines()[-40:]))
        return result.stdout + result.stderr

    def ask_blender(self, code):
        out = self.run_blender("-b", "--python-exit-code", "7", "--python-expr", "import bpy, json, sys\n" + code)
        answer = re.search(r"^KKBPPLUS (.*)$", out, re.M)
        if not answer:
            raise Stop("Blender did not answer: " + (out.strip().splitlines() or ["no output"])[-1][:200])
        return json.loads(answer[1])

    def look(self):
        """{name of the add-on: its folder or file} of what this Blender has."""
        return self.ask_blender("""
import addon_utils, os
print('KKBPPLUS ' + json.dumps({m.__name__.split('.')[-1]: os.path.dirname(m.__file__) if m.__file__.endswith('__init__.py') else m.__file__
                                for m in addon_utils.modules()}))""")

    def install_blender(self):
        mine = [(part, file) for part, file in self.files.values() if part["where"] == "blender"]
        if not mine and not self.uses_kkbp:
            return self.say("Nothing to install here")
        self.say("Looking at your Blender")
        found, addons = self.look(), []
        if self.uses_kkbp and "mmd_tools" not in found:
            self.say("MMD Tools, from Blender's own site")
            self.run_blender("--online-mode", "--command", "extension", "install", "-s", "-e", "mmd_tools")
            if "mmd_tools" not in self.look():
                raise Stop("MMD Tools could not be installed. Install it in Blender: Preferences, Get Extensions")
        for part, file in mine:
            old = Path(found[part["module"]]) if part["module"] in found else None
            if old and (old.is_symlink() or old.is_dir() and any(f.is_symlink() for f in old.rglob("*.py"))):
                self.notes.append(f"{part['name']}: yours is linked to its source code, so it was left as it is")
                continue
            self.say(part["name"])
            if old and old.exists():
                self.backup.mkdir(parents=True, exist_ok=True)
                (shutil.copytree if old.is_dir() else shutil.copy2)(old, self.backup / old.name)
            if part["id"] != "kkbp":        # KKBP is an extension; the others are add-ons and go in together
                addons.append((part["module"], str(file)))
                continue
            out = self.run_blender("--command", "extension", "install-file", "-r", "user_default", "-e", file)
            if "Installed" not in out and "Reinstalled" not in out:
                raise Stop("Blender did not install it: " + (out.strip().splitlines() or [""])[-1][:200])
        if addons:
            self.say("Add-ons")
            off = self.ask_blender(f"""
addons = {addons!r}
for module, file in addons:
    bpy.ops.preferences.addon_install(overwrite=True, filepath=file)
    for name in [n for n in sys.modules if n == module or n.startswith(module + ".")]:
        del sys.modules[name]           # or parts of the old version would be used with the new one
    bpy.ops.preferences.addon_enable(module=module)
bpy.ops.wm.save_userpref()
print('KKBPPLUS ' + json.dumps([module for module, _ in addons if module not in bpy.context.preferences.addons]))""")
            if off:
                raise Stop("Blender could not turn on " + ", ".join(off))
            self.added = [module for module, _file in addons]
        if self.uses_kkbp:
            self.kkbp = self.look().get("kkbp")
            if not self.kkbp:
                raise Stop("KKBP is not in this Blender. Tick KKBP Plus")
        if mine and running("blender"):
            self.notes.append("Blender is open: close it and open it again to see what is new")
        self.say("Ready")

    def install_studio(self):
        mine, new = [(part, file) for part, file in self.files.values() if part["where"] == "studio"], 0
        places = plugin_places(self.game, [part for part, _ in mine])
        for part, file in mine:
            with zipfile.ZipFile(file) as z:
                for inside in z.namelist():
                    name = inside.removeprefix("BepInEx/plugins/")
                    if name not in places or not re.fullmatch(r"(?:\w+/)?\w[\w.-]*\.(?:dll|txt)", name):
                        raise Stop(f"Unexpected file in {part['name']}: {inside}")
                    data, target = z.read(inside), places[name]
                    if target.is_file() and (target.read_bytes() == data or not part["files"][name]):
                        continue
                    self.wait_closed("CharaStudio is open, and it only reads its plugins when it starts.")
                    if target.is_file():
                        self.backup.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(target, self.backup / target.name)
                    target.parent.mkdir(exist_ok=True)
                    target.write_bytes(data)
                    new += 1
                    self.say(target.name)
        self.say(count(new, "plugin") + " installed" if new else "Your plugins were already up to date" if mine else "Nothing to install here")

    # -- the user's own poses, animations and maps

    def in_game(self, path):
        """The path as the game sees it: Wine has the disk of Linux in Z:."""
        return str(path) if WINDOWS else "Z:" + str(path)

    def open_studio(self):
        """Opens CharaStudio, or leaves it to the user. The one that is open already is used. Returns what to tell them meanwhile."""
        if studio_is_old(self.game, self.source.catalog()["parts"]):
            self.wait_closed("CharaStudio was opened before its plugins were updated.")
        self.used_studio = True
        if running("CharaStudio"):
            return "With the CharaStudio that you have open"
        command = self.choice.get("studio_command", "").strip()
        if WINDOWS:
            subprocess.Popen([str(self.game / "CharaStudio.exe")], cwd=self.game)
        elif command:
            subprocess.Popen(command, shell=True, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "CharaStudio is opening. It takes a few minutes" if WINDOWS or command else "Open CharaStudio now: it will do the rest"

    def record(self):
        poses = [file for folder in self.choice["poses"] for file in self.inventory.poses.get(folder, ((), ()))[1]] if "poses" in self.ticked else []
        if not poses and "poses" in self.ticked:
            self.notes.append("All those poses were already in Blender")
        self.recorded, self.maps = len(poses), {}
        if not poses and not self.ticked & {"animations", "maps"}:
            return self.say("Nothing new")
        character = bool(poses) or "animations" in self.ticked
        self.job = self.game / "UserData" / "KKBP_Plus"
        shutil.rmtree(self.job, ignore_errors=True)
        self.job.mkdir(parents=True)
        self.before = set((self.game / "Export_PMX").glob("*"))
        job = {
            "card": self.in_game(self.choice["card"]) if character else "", "poses": bool(poses), "animations": "animations" in self.ticked, "maps": "maps" in self.ticked,
            "translate": True, "poseFiles": "|".join(poses), "fps": 30, "maxSeconds": 60}
        already, opening = running("CharaStudio"), self.open_studio()
        already = already and running("CharaStudio")
        self.recording = True
        self.answer("job.json", job)
        names = {"starting": opening, "scene": "Your CharaStudio has a scene open. Save it and start an empty one, and this goes on by itself",
                 "character": "Adding the character", "model": "Exporting the character for Blender",
                 "poses": "Poses", "animations": "Animations", "maps": "Maps"}
        asked = {"choose": self.ask_animations, "choose maps": self.ask_maps}
        started = seen = time.monotonic()
        state = {"phase": "starting", "done": 0, "total": 0, "text": ""}
        while True:
            if self.cancelled:
                (self.job / "cancel").touch()
            try:
                state = json.loads((self.job / "state.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass        # it is being written
            phase = state["phase"]
            if phase == "error":
                raise Stop("CharaStudio: " + state["text"])
            if phase == "cancelled":
                raise Stop("Cancelled")
            if phase == "done":
                break
            if phase in asked:
                asked.pop(phase)()
                seen = time.monotonic()
                continue
            if state.get("done"):
                self.say(f"{names.get(phase, phase)} · {state['text']}", state["done"], state["total"])
            else:
                self.say(names.get(phase, "Starting"))
            if already and time.monotonic() - started > 300 and (self.job / "job.json").exists():
                raise Stop("Your CharaStudio did not answer. Close it and try again")
            if running("CharaStudio"):
                seen = time.monotonic()
            elif time.monotonic() - seen > (600 if phase == "starting" else 20) and time.monotonic() - started > 60:
                raise Stop("CharaStudio was closed before it finished")
            time.sleep(0.5)
        if character:
            new = [f for f in (self.game / "Export_PMX").glob("*_Studio_*") if f not in self.before]
            if not new:
                raise Stop("The character was not exported")
            self.export = max(new, key=lambda f: f.stat().st_mtime)
        self.unsign()
        self.say("Ready")

    def sign(self):
        """While CharaStudio records, the Blenders that want a character from it wait for their turn (Turn, in KKBridge's drop.py).
        False if one of them has it."""
        file = self.game / "BepInEx" / "plugins" / "KKBridge" / "blender" / "owner.json"
        try:
            if not file.is_file() or time.time() - file.stat().st_mtime > 30:
                file.write_text(json.dumps({"id": KEY[:16]}), encoding="utf-8")
            elif json.loads(file.read_text(encoding="utf-8")).get("id") == KEY[:16]:
                os.utime(file)
            else:
                return False
        except (OSError, ValueError):
            pass                # without KKBridge there is nobody to wait
        return True

    def unsign(self):
        self.recording = False
        file = self.game / "BepInEx" / "plugins" / "KKBridge" / "blender" / "owner.json"
        try:
            if json.loads(file.read_text(encoding="utf-8")).get("id") == KEY[:16]:
                file.unlink()
        except (OSError, ValueError):
            pass

    def ask(self, kind, groups):
        """Shows the page a list of the game and waits: {key: missing ids} of what the user ticks."""
        lacks = {g["key"]: g["missing"] for g in groups if g["missing"]}
        if not lacks:
            self.notes.append(f"All the {kind} of your game were already in Blender")
            return {}
        self.picked.clear()
        self.groups, self.choosing = [{**g, "missing": len(g["missing"])} for g in groups], kind
        self.now["state"] = "choose"
        self.unsign()                   # CharaStudio does nothing until it is ticked, and that can take an hour
        while not self.picked.wait(0.5):
            if self.cancelled:
                (self.job / "cancel").touch()
            self.say(f"Tick the {kind} you want")
        self.now["state"], self.groups = "working", None
        while not self.sign():
            self.say("CharaStudio is making something for Blender. This goes on when it finishes")
            time.sleep(0.5)
        self.recording = True
        return {key: lacks[key] for key in self.choice["groups"] if key in lacks}

    def answer(self, name, data):
        (self.job / "go.tmp").write_text(json.dumps(data), encoding="utf-8")
        os.replace(self.job / "go.tmp", self.job / name)        # CharaStudio never sees it half written

    def ask_animations(self):
        wanted = self.ask("animations", self.inventory.groups(json.loads((self.job / "groups.json").read_text(encoding="utf-8"))))
        only = [f"{key}/{number}" for key, numbers in wanted.items() for number in numbers]
        self.recorded += len(only)
        self.answer("go.json", {"groups": "|".join(wanted), "only": "|".join(only)})

    def ask_maps(self):
        listed = json.loads((self.job / "maps.json").read_text(encoding="utf-8"))
        wanted = self.ask("maps", self.inventory.maps(listed))
        self.maps = {str(number): name for number, name, *_ in listed if str(number) in wanted}
        self.answer("go-maps.json", {"maps": "|".join(self.maps)})

    def assets(self):
        if not self.recorded and not self.maps:
            if hasattr(self, "before"):
                self.clean()
            return self.say("Nothing new")
        library = Path(self.choice["library"]).expanduser()
        if self.recorded:
            self.character_assets(library)
        if self.maps:
            self.map_assets(library)
        self.add_library(library)
        self.clean()
        self.say("Ready")

    def add_library(self, library, catalog=""):
        """An open Blender has its own preferences in memory, and would save them over ours. So KKBP adds the library there
        itself (library_news.py), from a file left beside the preferences: now, or the next time that Blender opens."""
        self.say("Adding the library to Blender")
        if running("blender"):
            news = Path(self.ask_blender("print('KKBPPLUS ' + json.dumps(bpy.utils.user_resource('CONFIG', create=True)))")) / NEWS
            fresh = news.with_suffix(".new")
            fresh.write_text(json.dumps({"library": str(library), "catalog": catalog, "addons": self.added}), encoding="utf-8")
            os.replace(fresh, news)
            for _ in range(20):
                if not news.exists():
                    break
                self.say("Adding the library to the Blender that you have open")
                time.sleep(0.5)
            late = "Your open Blender has not added the library KKBP Plus yet: it will when it is free, or when you open it again"
            note = late if news.exists() else "The library KKBP Plus is in the Blender that you have open"
            self.notes = [n for n in self.notes if n not in (late, note)] + [note]
        else:
            self.ask_blender(f"""
libraries, folder = bpy.context.preferences.filepaths.asset_libraries, {str(library)!r}
if not any(bpy.path.abspath(l.path).rstrip('/\\\\') == folder.rstrip('/\\\\') for l in libraries):
    bpy.ops.preferences.asset_library_add(directory=folder)
    libraries[-1].name = 'KKBP Plus'
    bpy.ops.wm.save_userpref()
print('KKBPPLUS 1')""")

    # -- outfits and characters, made by KKBridge (launcher_library.py)

    def bridge_worker(self):
        folder = self.look().get("kkbridge_blender")
        worker = Path(folder or "") / "launcher_library.py"
        if not folder or not worker.is_file():
            raise Stop("The KKBridge of this Blender is older and cannot do it. Update it")
        return worker

    def outfits(self):
        """The clothes files that were chosen. CharaStudio makes them in 3D now; or only their cards are kept, and it makes one
        when it is dropped on a character."""
        library, worker = Path(self.choice["library"]).expanduser(), self.bridge_worker()
        settings = {"library": str(library), "stop": str(self.temp / "stop"), "clothes": str(self.game / "UserData" / "coordinate"),
                    "only": self.choice.get("clothes")}
        if self.choice.get("clothes_shelf") == "cards":
            result = self.make_library(worker, settings)
        else:
            result = self.with_studio(worker, {**settings, "hair": "OWN" if self.choice.get("hair") == "OWN" else "MATCH"})
        self.notes += [f"{count(len(result['made']), 'outfit')} added to the library"] * bool(result["made"])
        self.notes += [f"Not added, {line}" for line in result["failed"]]
        if result["made"]:
            self.add_library(library, "Outfits")
        self.say("Ready" if result["made"] else "Nothing new")

    def chara_cards(self):
        """Only the pictures of the cards that were chosen: CharaStudio makes a character when its card is dropped in a scene."""
        library = Path(self.choice["library"]).expanduser()
        result = self.make_library(self.bridge_worker(), {
            "library": str(library), "stop": str(self.temp / "stop"), "chara": str(self.game / "UserData" / "chara"), "only": self.choice["characters"]})
        self.notes += [f"{count(len(result['made']), 'chara card')} added to the library"] * bool(result["made"])
        self.notes += [f"Not added, {line}" for line in result["failed"]]
        if result["made"]:
            self.add_library(library, "Chara cards")
        self.say("Ready" if result["made"] else "Nothing new")

    def characters(self):
        """The cards that were chosen: CharaStudio exports them one by one, and KKBP imports them for the library."""
        library = Path(self.choice["library"]).expanduser()
        result = self.with_studio(self.bridge_worker(), {
            "library": str(library), "stop": str(self.temp / "stop"), "cards": self.choice["characters"], "outfits": self.choice.get("outfits")})
        if not result["made"]:
            raise Stop(". ".join(result["failed"]) or "No character was made")
        self.notes += result["made"] + [f"Not made: {line}" for line in result["failed"]]
        self.add_library(library, "Characters")
        self.say("Ready")

    def scenes(self):
        """The scenes that were chosen: CharaStudio opens them one by one and exports the parts that were ticked."""
        library, parts = Path(self.choice["library"]).expanduser(), self.choice["scene_parts"]
        result = self.with_studio(self.bridge_worker(), {
            "library": str(library), "stop": str(self.temp / "stop"), "root": str(scene_folder(self.game)), "scenes": self.choice["scenes"], "parts": parts,
            "before": self.in_game("")})
        if not result["made"] and not result["outfits"]:
            raise Stop(". ".join(result["failed"]) or "No scene was made")
        self.notes += [f"{count(len(result['made']), 'scene')} in the library"] * bool(result["made"])
        self.notes += [f"{count(result['outfits'], 'outfit')} of their characters in the library"] * bool(result["outfits"])
        self.notes += [f"Not made: {line}" for line in result["failed"]] + result["notes"][:8]
        self.add_library(library, "Scenes" if result["made"] else "Outfits")
        self.say("Ready")

    def with_studio(self, worker, settings):
        """make_library for what CharaStudio exports. It ends if CharaStudio is closed."""
        opening = self.open_studio()
        began, seen, was_open = time.monotonic(), time.monotonic(), False

        def watch():
            nonlocal seen, was_open
            if running("CharaStudio"):
                seen, was_open = time.monotonic(), True
            elif time.monotonic() - seen > (20 if was_open else 600) and time.monotonic() - began > 60:
                raise Stop("CharaStudio was closed before it finished" if was_open else "CharaStudio did not open")
        return self.make_library(worker, settings, quiet=opening, watch=watch)

    def make_library(self, worker, settings, *before, quiet="", watch=lambda: None):
        """Runs one of the add-ons' library workers and returns what it says at the end. quiet: what to tell while it says
        nothing; watch: called all the time. With a "stop" file in the settings, it is asked to end before it is closed."""
        state, log = self.temp / "library-state.json", self.temp / "library.txt"
        state.unlink(missing_ok=True)
        (self.temp / "library.json").write_text(json.dumps({**settings, "state": str(state)}), encoding="utf-8")
        with open(log, "w") as out:
            process = subprocess.Popen([self.blender, "-b", *map(str, before), "-P", str(worker), "--", str(self.temp / "library.json")],
                                       stdout=out, stderr=out, **NO_WINDOW)
            try:
                while process.poll() is None:
                    self.follow(state, quiet)
                    watch()
                    time.sleep(0.5)
            finally:
                if process.poll() is None and "stop" in settings:
                    Path(settings["stop"]).touch()
                    try:
                        process.wait(90)        # CharaStudio finishes the character that it has
                    except subprocess.TimeoutExpired:
                        pass
                if process.poll() is None:      # cancelled
                    process.terminate()
                    process.wait()
        last = self.follow(state)
        if process.returncode or last.get("phase") != "library done":
            errors = [line for line in log.read_text(encoding="utf-8", errors="replace").splitlines() if "Error" in line]
            raise Stop("The assets could not be created: " + (last.get("text") or (errors or ["Blender closed"])[-1][:300]))
        return json.loads(last["text"])

    def map_assets(self, library):
        done = json.loads((self.job / "maps" / "done.json").read_text(encoding="utf-8"))
        failed = [f"{self.maps[str(number)]}: {why}" for number, why in done["bad"]]
        good = {str(number): self.maps[str(number)] for number in done["good"]}
        made = 0
        if good:
            tools = self.look().get("kkbridge_blender")
            if not tools:
                raise Stop("KKBridge is not in this Blender. Tick KKBridge")
            self.say("Maps")
            result = self.make_library(Path(tools) / "map_library.py", {"source": str(self.job / "maps"), "maps": good, "library": str(library)})
            made, failed = result["made"], failed + result["failed"]
        if made:
            self.notes.append(f"{count(made, 'new map')} in {library}")
        if failed:
            self.notes.append(f"{count(len(failed), 'map')} could not be made: " + "; ".join(failed)[:400])

    def character_assets(self, library):
        tools = Path(self.kkbp) / "extras"
        self.say("Importing the character, about a minute")
        (self.temp / "import.json").write_text("{}")
        self.run_blender("-b", "-P", tools / "add_character_worker.py", "--", "import", self.export, self.temp / "import.json",
                         self.temp / "rig.blend", self.temp / "rig.json")
        try:
            result = json.loads((self.temp / "rig.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            result = {"error": "Blender closed"}
        if not result.get("ok"):
            raise Stop("The character could not be imported: " + str(result.get("error", ""))[:300])
        poses = self.job / "poses" / "poses.kkposes.json"
        made = self.make_library(tools / "studio_library_worker.py", {
            "source": str(self.job), "poses": str(poses) if poses.is_file() else "", "export": str(self.export), "library": str(library),
            "loops": "loops" in self.ticked}, self.temp / "rig.blend")
        self.notes.append(" and ".join(f"{v['assets']} new {k}" + (f" ({v['loops']} loops)" if v.get("loops") else "")
                                       for k, v in made.items() if v["assets"]) + f" in {library}")

    def follow(self, state, quiet=""):
        try:
            now = json.loads(state.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if now["phase"] == "library":
            self.say(now["text"] or quiet, now["done"], now["total"] if now["text"] else 0)
        elif quiet and not now:
            self.say(quiet)
        return now


# ---------------------------------------------------------------- the window

FILES = {"/Nunito.ttf": "font/ttf", "/cover.webp": "image/webp"}


class Page(BaseHTTPRequestHandler):
    source = None
    work = None
    inventory = None
    pictures = {"/card": [], "/outfit": []}
    have = ("", {})             # a game and its cards, when something is dropped
    over = threading.Event()
    close = over.set

    def log_message(self, *_):
        pass

    def allowed(self):
        """Other pages of the browser cannot use the launcher: they do not know the key, nor can they pretend to be it."""
        host = self.headers.get("Host", "")
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        key = self.headers.get("X-Key") or query.get("k", [""])[0]
        return host == f"127.0.0.1:{self.server.server_port}" and secrets.compare_digest(key.encode(), KEY.encode())

    def send(self, data, kind="application/json", code=200):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self.allowed():
            return self.send({"error": "not allowed"}, code=403)
        url = urllib.parse.urlparse(self.path)
        if url.path == "/":
            return self.send((HERE / "page.html").read_bytes().replace(b"__KEY__", KEY.encode()), "text/html; charset=utf-8")
        if url.path in FILES and (HERE / url.path[1:]).is_file():
            return self.send((HERE / url.path[1:]).read_bytes(), FILES[url.path])
        if url.path == "/map" and hasattr(Page.work, "job"):
            file = Page.work.job / "map-pictures" / f"{int(urllib.parse.parse_qs(url.query)['i'][0])}.jpg"
            if file.is_file():
                return self.send(file.read_bytes(), "image/jpeg")
        if url.path in Page.pictures:
            files, i = Page.pictures[url.path], int(urllib.parse.parse_qs(url.query)["i"][0])
            return self.send(card_picture(files[i]) if 0 <= i < len(files) else b"", "image/png")
        self.send({"error": "not found"}, code=404)

    def do_POST(self):
        if not self.allowed():
            return self.send({"error": "not allowed"}, code=403)
        try:
            url, data = urllib.parse.urlparse(self.path), self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if url.path == "/keep":
                return self.send(self.keep({k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}, data))
            self.send(getattr(self, "on_" + url.path.strip("/"))(json.loads(data or b"{}")))
        except Stop as error:
            Log.write(f"{self.path.partition('?')[0]}: {error}")
            self.send({"error": str(error)})
        except Exception as error:
            Log.error(error)
            self.send({"error": f"{type(error).__name__}: {error}"})

    def on_start(self, _):
        settings = load_settings()
        catalog = Page.source.catalog()
        mine = catalog.get("launcher")
        return {"windows": WINDOWS, "version": catalog["version"], "news": catalog.get("news", []),
                "launcher": mine["version"] if mine and numbers(mine["version"]) > numbers(VERSION) else "", "cover": (HERE / "cover.webp").is_file(),
                "downloads": [{"id": p["id"], "for": p["for"], "size": p["size"], "where": p["where"], "name": p["name"], "version": p["version"]} for p in catalog["parts"]], "games": find_games(), "blenders": find_blenders(),
                "library": settings.get("library", str(Path.home() / "Documents" / "Blender" / "KKBP Plus")),
                "studio_command": settings.get("studio_command", ""), "parts": settings.get("parts")}

    def on_renew(self, _):
        """Changes this launcher for the new one and opens it."""
        part = {"name": "The launcher", **Page.source.catalog()["launcher"]}
        fresh, home = DATA / "launcher.new", DATA / "launcher"
        shutil.rmtree(fresh, ignore_errors=True)
        fresh.mkdir(parents=True)
        file = Page.source.fetch(part, fresh, lambda *_: None)
        with zipfile.ZipFile(file) as z:
            if not {"launcher.py", "page.html"} <= set(z.namelist()) or not all(re.fullmatch(r"\w[\w.-]*", name) for name in z.namelist()):
                raise Stop("The new launcher has unexpected files")
            z.extractall(fresh)
        file.unlink()
        if (HERE / "source.txt").is_file() and not (fresh / "source.txt").exists():
            shutil.copy2(HERE / "source.txt", fresh)
        shutil.rmtree(home, ignore_errors=True)
        fresh.rename(home)
        environment = {k: v for k, v in os.environ.items() if k != INSIDE}
        subprocess.Popen([*FIRST, *sys.argv[1:]], env=environment, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **NO_WINDOW)
        return self.on_quit(_)

    def on_game(self, asked):
        return check_game(asked["path"])

    def on_blender(self, asked):
        return check_blender(asked["path"])

    def on_found(self, asked):
        """What is already there. The first time it is asked, or with other folders, it starts to look."""
        wanted = (asked["game"], asked["blender"], asked["library"])
        if Page.inventory is None or Page.inventory.asked != wanted or asked.get("again"):
            Page.inventory = Inventory(Page.source, *wanted)
        return Page.inventory.view()

    def on_cards(self, asked):
        found = cards(asked["path"])
        Page.pictures["/card"] = [file for file, _folder in found]
        library = Path(asked["library"]).expanduser() if asked.get("library") else None
        kept = {entry["card"] for index in ("Characters/characters.json", "Chara cards/cards.json") for entry in read_index(library / index).values()} if library else ()
        return [{"i": i, "path": str(f), "name": card_name(f), "folder": folder, "there": str(f) in kept} for i, (f, folder) in enumerate(found)]

    def on_outfits(self, asked):
        root = Path(asked["path"]) / "UserData" / "coordinate"
        found = listed(root)
        Page.pictures["/outfit"] = [file for file, _folder in found]
        kept = {(entry["file"], entry["size"]): entry for entry in read_index(Path(asked["library"]).expanduser() / "Outfits" / "outfits.json").values()} if asked.get("library") else {}
        names = [f.relative_to(root).as_posix() for f in Page.pictures["/outfit"]]
        return [{"i": i, "path": name, "name": coordinate_name(f), "folder": folder,
                 "there": (size := (name, f.stat().st_size)) in kept, "ready": bool(kept.get(size, {}).get("ready"))}
                for i, ((f, folder), name) in enumerate(zip(found, names))]

    def on_scenes(self, asked):
        root = scene_folder(asked["path"])
        found = listed(root)
        Page.pictures["/scene"] = [file for file, _folder in found]
        kept = {(entry["file"], entry["size"]) for entry in read_index(Path(asked["library"]).expanduser() / "Scenes" / "scenes.json").values()} if asked.get("library") else set()
        names = [f.relative_to(root).as_posix() for f in Page.pictures["/scene"]]
        return [{"i": i, "path": name, "name": card_name(f), "folder": folder, "there": (name, f.stat().st_size) in kept}
                for i, ((f, folder), name) in enumerate(zip(found, names))]

    def on_dropped(self, asked):
        """What each dropped file is. marks: what comes after the picture of each one, in latin-1"""
        Page.have = asked["game"], by_size(asked["game"])
        return [card_kind(mark.encode("latin-1")) for mark in asked["marks"]]

    def keep(self, asked, data):
        """One dropped card, whole. Returns its path as on_cards, on_outfits and on_scenes give it."""
        if not check_game(asked["game"])["ok"]:
            raise Stop("Choose the folder of your Koikatsu")
        if Page.have[0] != asked["game"]:
            Page.have = asked["game"], by_size(asked["game"])
        kind, file = keep_card(asked["game"], asked["name"], data, Page.have[1])
        return {"kind": kind, "path": str(file) if kind == "character" else file.relative_to(place_of(asked["game"], kind)).as_posix()}

    def on_folder(self, asked):
        """The folders inside one, to choose it in the page."""
        path = Path(asked.get("path") or Path.home())
        while not path.is_dir() and path != path.parent:
            path = path.parent
        try:
            inside = sorted((p.name for p in path.iterdir() if p.is_dir() and not p.name.startswith((".", "$"))), key=str.lower)
        except OSError:
            inside = []
        roots = [f"{d}:\\" for d in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if Path(f"{d}:\\").exists()] if WINDOWS else ["/", str(Path.home())]
        return {"path": str(path), "parent": str(path.parent), "folders": inside, "roots": roots}

    def on_install(self, asked):
        if Page.work and not (Page.work.finished or Page.work.error):
            raise Stop("It is already working")
        game, blender = check_game(asked["game"]), check_blender(asked["blender"])
        for answer in (game, blender):
            if not answer["ok"]:
                raise Stop(answer["text"])
        if ({"poses", "animations", "maps", "characters", "scenes"} & set(asked["parts"]) or "outfits" in asked["parts"] and asked.get("clothes_shelf") != "cards") and game["missing"]:
            raise Stop("Your Koikatsu needs " + " and ".join(game["missing"]))
        if {"poses", "animations"} & set(asked["parts"]):
            if not Path(asked.get("card") or "").is_file():
                raise Stop("Choose the character for the pictures")
        if "characters" in asked["parts"] and not all(Path(card).is_file() for card in asked.get("characters") or [""]):
            raise Stop("Choose the characters")
        if "scenes" in asked["parts"] and not (asked.get("scenes") and asked.get("scene_parts")):
            raise Stop("Choose the scenes, and what to bring of them")
        save_settings(**{k: asked[k] for k in ("game", "blender", "library", "studio_command", "parts") if k in asked and not (k == "parts" and asked.get("update"))})
        wanted = (asked["game"], asked["blender"], asked["library"])
        if Page.inventory is None or Page.inventory.asked != wanted or Page.inventory.error or Page.work:
            Page.inventory = Inventory(Page.source, *wanted)        # after another installation it is different
        Page.work = Work(Page.source, asked, Page.inventory)
        return {}

    def on_open(self, _):
        """Which programs are open now."""
        return {"studio": running("CharaStudio"), "blender": running("blender")}

    def on_log(self, _):
        """Opens the folder of the logs, with the one of today inside."""
        if Log.file is None or not Log.file.is_file():
            raise Stop("There is no log: the folder of the launcher cannot be written")
        folder = Log.file.parent
        environment = {k: v for k, v in os.environ.items() if k not in ("LD_LIBRARY_PATH", "QT_PLUGIN_PATH")}
        if WINDOWS:
            subprocess.Popen(["explorer", "/select,", str(Log.file)])
        else:
            subprocess.Popen(["xdg-open", str(folder)], env=environment, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"file": str(Log.file)}

    def on_state(self, _):
        return Page.work.view() if Page.work else {}

    def on_groups(self, asked):
        Page.work.choice["groups"] = asked["groups"]
        Page.work.picked.set()
        return {}

    def on_cancel(self, _):
        if Page.work:
            Page.work.cancelled = True
        return {}

    def on_quit(self, _):
        threading.Timer(0.3, Page.close).start()
        return {}


def own_window(address):
    """The page in a window of its own. False if this computer has nothing to make it with."""
    os.environ.setdefault("QT_API", "pyside6")
    try:
        import webview
    except ImportError:
        return False
    window = webview.create_window("KKBP Plus", address, width=1180, height=800, min_size=(940, 660), background_color="#071633")

    def closing():
        if Page.work and not (Page.work.finished or Page.work.error):
            threading.Thread(target=window.evaluate_js, args=("askToClose()",), daemon=True).start()
            return False

    window.events.closing += closing
    Page.close = window.destroy
    try:
        webview.start(gui="edgechromium" if WINDOWS else "qt")
    except webview.errors.WebViewException:
        return False
    return True


def browser_window(address):
    names = ("msedge", "chrome", "brave", "chromium") if WINDOWS else ("chromium", "google-chrome", "brave-browser", "microsoft-edge")
    for name in names:
        file = shutil.which(name)
        if WINDOWS and not file:
            for base in ("ProgramFiles", "ProgramFiles(x86)"):
                for inside in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
                    candidate = Path(os.environ.get(base, ""), inside)
                    if name in candidate.name and candidate.is_file():
                        file = str(candidate)
        if file:
            subprocess.Popen([file, "--app=" + address, "--window-size=1180,800"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
    webbrowser.open(address)


def renewed():
    """Opens the newer launcher that an update left with the settings, if there is one. False if this is the newest."""
    file = DATA / "launcher" / "launcher.py"
    if os.environ.get(INSIDE):
        return False
    try:
        found = re.search(r'^VERSION = "([\d.]+)"', file.read_text(encoding="utf-8"), re.M)
    except OSError:
        return False
    if not found or numbers(found[1]) <= numbers(VERSION):
        return False
    os.environ[INSIDE] = json.dumps(FIRST)
    try:
        runpy.run_path(str(file), run_name="__main__")
        return True
    except Exception as error:  # a broken update never leaves the user without a launcher
        Log.start()
        Log.error(error)
        del os.environ[INSIDE]
        return False


def main():
    parser = argparse.ArgumentParser(description="KKBP Plus launcher")
    parser.add_argument("--source")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--no-window", action="store_true")
    options = parser.parse_args()
    if Log.file is None:
        Log.start()
    inside = Path(getattr(sys, "_MEIPASS", HERE.parent)) / "dist"       # the parts that came with the launcher
    if options.source or not (HERE / "source.txt").is_file():
        Page.source = Source(options.source or str(inside))
    else:
        Page.source = Source((HERE / "source.txt").read_text(encoding="utf-8").strip(), inside)
    server = ThreadingHTTPServer(("127.0.0.1", options.port), Page)
    address = f"http://127.0.0.1:{server.server_port}/?k={KEY}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    if options.no_window:
        print(address, flush=True)
    elif own_window(address):
        return
    else:
        print("KKBP Plus is open in your browser. Close this window to quit.\n" + address, flush=True)
        browser_window(address)
    try:
        Page.over.wait()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    renewed() or main()
