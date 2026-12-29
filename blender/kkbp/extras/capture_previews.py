"""Choose a CharaStudio capture (.kkmotion) by its picture, as the characters and the Timelines.

The captures of EXPORT ALL show the picture of their scene. The ones of EXPORT PHYSICS show the picture that Studio Motion
leaves beside them since 1.14.0; the older ones, three poses drawn from the capture itself. The pictures are in
UserData/Studio/KKBP_Physics/Previews, and the file browser opens there.
"""

import json
import mmap
import os
import re
import struct
import zlib
from pathlib import Path

import bpy
import numpy as np

FOLDER, INDEX = "Previews", "captures.json"
OUT = Path("BepInEx") / "plugins" / "KKBridge" / "out"
STAMP = re.compile(r"(\d{4})(\d\d)(\d\d)_(\d\d)(\d\d)\d\d_\d+_?(.*)")
STUDIO_DATE = re.compile(r"(\d{4})_(\d\d)(\d\d)_(\d\d)(\d\d)_\d\d_\d+")
WIDE, HIGH = 480, 270
# The first captures only have the bones that move the skin.
SKIN = {"cf_j_hips": "cf_s_waist01", "cf_j_spine02": "cf_s_spine02", "cf_j_spine03": "cf_s_spine03", "cf_j_neck": "cf_s_neck",
        "cf_j_head": "cf_s_head"}
for _side in "LR":
    SKIN.update({f"cf_j_{a}_{_side}": f"cf_s_{b}_{_side}" for a, b in
                 (("arm00", "arm01"), ("forearm01", "forearm01"), ("hand", "hand"), ("thigh00", "thigh01"), ("leg01", "leg01"), ("leg03", "leg03"))})
LIMBS = [("cf_j_hips", "cf_j_spine02", .085), ("cf_j_spine02", "cf_j_spine03", .08), ("cf_j_spine03", "cf_j_neck", .06),
         ("cf_j_neck", "cf_j_head", .035)]
for _side in "LR":
    LIMBS += [(f"cf_j_{a}_{_side}", f"cf_j_{b}_{_side}", width) for a, b, width in
              (("arm00", "forearm01", .032), ("forearm01", "hand", .026), ("hand", "middle02", .026),
               ("thigh00", "leg01", .062), ("leg01", "leg03", .042), ("leg03", "toes", .032))]


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------- what there is

def captures(folder):
    """(file, words, picture that it already has or None) of every capture of this game."""
    found = []
    for path in folder.glob("*.kkmotion"):
        stamp = STAMP.fullmatch(path.stem)
        words = path.stem
        if stamp:
            year, month, day, hour, minute, name = stamp.groups()
            words = " - ".join(part for part in (name, f"{year}-{month}-{day} {hour}.{minute}") if part)
        picture = path.with_suffix(".png")
        found.append((path, words, picture if picture.is_file() else None))
    out = folder.parents[2] / OUT
    if out.is_dir():
        # KKBridge's gallery has the picture of each scene, also of the ones exported without it.
        known = {entry.get("folder"): out / FOLDER / kind / name for kind in ("Timeline", "Open all")
                 for name, entry in read_json(out / FOLDER / kind / "index.json").items()}
        for path in out.glob("*/fisicas/*.kkmotion"):
            scene = path.parent.parent
            date = STUDIO_DATE.fullmatch(scene.name)
            name = "{}-{}-{} {}.{}".format(*date.groups()) if date else scene.name
            picture = next((p for p in (scene / "preview.png", known.get(scene.name)) if p is not None and p.is_file()), None)
            found.append((path, f"{re.sub(r'^[0-9]+_', '', path.stem)} - {name}", picture))
    return found


def file_name(words, used):
    words = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", words).strip(" .") or "No name"
    while len(words.encode()) > 180:
        words = words[:-1]
    name, number = words + ".png", 2
    while name.casefold() in used:
        name, number = f"{words} ({number}).png", number + 1
    used.add(name.casefold())
    return name


def prepare(folder):
    """Folder with the pictures, up to date. None if there is nothing to show."""
    rows = captures(folder)
    if not rows:
        return None
    gallery = folder / FOLDER
    gallery.mkdir(exist_ok=True)
    before, index, used, drawn = read_json(gallery / INDEX), {}, set(), set(os.listdir(gallery))
    old = {entry["capture"]: (name, entry) for name, entry in before.items()}
    dated = sorted(((path.stat().st_mtime, path, words, picture) for path, words, picture in rows), key=lambda row: (row[0], row[2]))
    for date, path, words, picture in dated:
        entry = {"capture": path.relative_to(folder.parents[2]).as_posix(), "date": date,
                 "picture": f"{picture}|{picture.stat().st_mtime_ns}" if picture else ""}
        name, saved = old.get(entry["capture"], (None, None))
        if saved is not None and name in drawn and name.casefold() not in used and all(saved.get(k) == v for k, v in entry.items()):
            index[name] = saved
            used.add(name.casefold())
            continue
        try:
            data, seconds = only_picture(picture) if picture else None, length(path)
        except (OSError, ValueError, struct.error) as error:    # not a capture, or a cut one
            print(f"KKBP captures: {path.name}: {error}")
            continue
        if data is None:
            try:
                data = draw(path)
            except (OSError, ValueError, KeyError) as error:
                print(f"KKBP captures: {path.name}: {error}")
                data = png(np.full((HIGH, WIDE, 3), 74, np.uint8))      # its name is under it
        name = file_name(f"{words} - {seconds:.0f} s", used)
        (gallery / name).write_bytes(data)
        os.utime(gallery / name, (date, date))          # the browser puts the newest captures first
        index[name] = entry
    for name in set(before) - set(index):               # that capture was deleted, or its picture has another name
        (gallery / name).unlink(missing_ok=True)
    if index != before:
        (gallery / INDEX).write_text(json.dumps(index, ensure_ascii=False, indent=0), encoding="utf-8")
    return gallery if index else None


def capture_of(path):
    """The .kkmotion of a picture of the gallery; None for any other file."""
    path = Path(bpy.path.abspath(str(path)))
    if path.suffix.lower() != ".png" or path.parent.name != FOLDER:
        return None
    entry = read_json(path.parent / INDEX).get(path.name)
    return path.parent.parent.parents[2] / entry["capture"] if entry else None


# ---------------------------------------------------------------- the pictures

def only_picture(path):
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"{path.name} is not a PNG")
    return data


def length(path):
    with open(path, "rb") as file:
        _magic, fps, _bones, frames = struct.unpack("<8sIII", file.read(20))
    return frames / max(fps, 1)


def png(pixels):
    high, wide = pixels.shape[:2]
    lines = np.concatenate([np.zeros((high, 1), np.uint8), pixels.reshape(high, -1)], axis=1).tobytes()
    chunks = ((b"IHDR", struct.pack(">IIBBBBB", wide, high, 8, 2, 0, 0, 0)), (b"IDAT", zlib.compress(lines, 6)), (b"IEND", b""))
    return b"\x89PNG\r\n\x1a\n" + b"".join(struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
                                           for name, data in chunks)


def poses(path, moments=(.1, .5, .9)):
    """[{bone: place in Blender's axes}] at three moments, and the strands of hair and skirt, reading only those frames."""
    from . import studio_motion
    from .motion_adapt import TO_BLENDER

    with open(path, "rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
        _data, names, offset, _fps, frames = studio_motion.parse_capture(data)
        size, result = len(names) * 64, []
        for moment in moments:
            start = offset + int(moment * (frames - 1)) * size
            matrices = np.frombuffer(data[start:start + size], "<f4").reshape(-1, 4, 4)
            result.append(matrices[:, :3, 3].astype(float) @ TO_BLENDER.T)
    body, strands, above = {}, [], {}
    for index, item in enumerate(names):
        if any(p == "vmdAnimation" or p.startswith("ca_slot") for p in item[5]):
            continue
        above.setdefault(item[0], index)
        if item[0].startswith("cf_J_hair") and item[1] in above and item[1].startswith("cf_J_hair"):
            strands.append((above[item[1]], index))
    for name in {name for limb in LIMBS for name in limb[:2]}:
        index = above.get(name, above.get(SKIN.get(name)))
        if index is not None:
            body[name] = index
    return [({name: places[index] for name, index in body.items()}, [(places[a], places[b]) for a, b in strands]) for places in result]


def draw(path):
    """Three poses of the capture, seen from the front."""
    figures = poses(path)
    if any("cf_j_hips" not in body or "cf_j_head" not in body for body, _strands in figures):
        raise ValueError("it has no body to draw")
    image = np.empty((HIGH, WIDE, 3))
    image[:] = (np.array((58, 62, 74)) + np.linspace(0, 1, HIGH)[:, None] * 40)[:, None]
    extents = []
    for body, _strands in figures:
        points = np.array([body[n] for limb in LIMBS for n in limb[:2] if n in body] + [body["cf_j_head"] + (0, 0, .22)])[:, (0, 2)]
        extents.append((points.min(axis=0), points.max(axis=0)))
    column = WIDE / len(figures)
    scale = min(min((column - 12) / max(high[0] - low[0] + .12, .5), (HIGH - 24) / max(high[1] - low[1] + .12, .9)) for low, high in extents)
    rows, columns = np.mgrid[0:HIGH, 0:WIDE].astype(float)

    def stroke(a, b, width, colour):
        a, b = np.array(a, float), np.array(b, float)
        low, high = np.minimum(a, b) - width - 2, np.maximum(a, b) + width + 2
        x0, y0 = np.clip(low, 0, (WIDE, HIGH)).astype(int)
        x1, y1 = np.clip(high, 0, (WIDE, HIGH)).astype(int)
        if x1 <= x0 or y1 <= y0:
            return
        x, y, along = columns[y0:y1, x0:x1] - a[0], rows[y0:y1, x0:x1] - a[1], b - a
        t = np.clip((x * along[0] + y * along[1]) / max(along @ along, 1e-9), 0, 1)
        far = np.hypot(x - t * along[0], y - t * along[1])
        cover = np.clip(width - far + .5, 0, 1)[..., None]
        edge = np.clip(width - far - .8, 0, 1)[..., None] * .35 + .65       # a darker rim tells crossed limbs apart
        image[y0:y1, x0:x1] = image[y0:y1, x0:x1] * (1 - cover) + np.array(colour) * edge * cover

    for number, ((body, strands), (low, high)) in enumerate(zip(figures, extents)):
        centre = np.array(((number + .5) * column, HIGH / 2))
        middle = (low + high) / 2

        def place(point):
            return centre + ((point[0] - middle[0]) * scale, (middle[1] - point[2]) * scale)

        head = body["cf_j_head"]
        neck = head - body.get("cf_j_neck", head - (0, 0, .1))
        crown = head + neck / max(np.linalg.norm(neck), 1e-6) * .1
        parts = [(max(a[1], b[1]), place(a), place(b), 1.3, (120, 84, 72)) for a, b in strands]
        parts += [((body[a][1] + body[b][1]) / 2, place(body[a]), place(body[b]), width * scale,
                   (150, 176, 226) if a.endswith("_R") else (236, 178, 158) if a.endswith("_L") else (214, 214, 224))
                  for a, b, width in LIMBS if a in body and b in body]
        parts.append((crown[1], place(crown), place(crown), .105 * scale, (240, 214, 200)))
        for _depth, a, b, width, colour in sorted(parts, key=lambda part: -part[0]):    # the farthest first
            stroke(a, b, width, colour)
    return png(np.clip(image, 0, 255).astype(np.uint8))
