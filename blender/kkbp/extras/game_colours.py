"""The colour filter of the game's camera, for the exports that come without it.

The game passes everything it draws through a colour table (Amplify Color, Lut_TimeDay.png). KKBP's exporter bakes the
light and dark textures with that camera, so they already have the filter. Our Studio Export turns the camera's effects
off since 0.1.9, to keep the scene out of the textures, and the filter went with them: characters came out washed out,
a purple of 48 % saturation at 19 %. The textures that bad_bakes makes again lack it too.

Here the filter goes on the images themselves, so every style, KKBridge and the bakes see the same colours and playback
costs nothing. The files of the export are not touched: they are what "go back" reads.
"""

import re
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import bpy
import numpy as np

from . import bad_bakes
from .outfit_skin import rig_meshes

MARK = "kkbp_game_colours"
ONLY_CLOTHES = "kkbp_only_clothes"  # on the scene: this import is an outfit for the library, and nobody will see its face
NODES = ("_light.png", "_dark.png", "_light_no_eyeshadow.png", "_dark_no_eyeshadow.png")
TABLE = Path(__file__).with_name("Lut_TimeDay.png")
REPORT = "STUDIO_EXPORT.txt"
FIRST = (0, 1, 9)                   # first Studio Export that bakes without the camera's effects
WITH_FILTER = "colour filter: yes"  # what a later one would write if its textures had it
THREADS = 4
STEP = 200                          # one pixel of each so many is enough for the colour in the viewport
samples = {}                        # the textures of the last import: {name: those pixels, before the filter}


def images_of(rig):
    """The light and dark textures of the character, once each. Asking an image for its size or its kind would load it,
    and a character can have 4 GB of them: here nothing is loaded."""
    found = {}
    for obj in rig_meshes(rig):
        for slot in obj.material_slots:
            tree = slot.material.node_tree if slot.material else None
            for name in NODES if tree else ():
                node = tree.nodes.get(name)
                image = node.image if node is not None and node.type == "TEX_IMAGE" else None
                if image is not None and image.source == "FILE" and not image.name.startswith("Template"):
                    found[image.name] = image
    return list(found.values())


def installed(rig):
    return any(image.get(MARK) for image in images_of(rig))


def right(rig):
    """True when the character shows the game's colours: put on here, or in its export already. For the panel."""
    images = images_of(rig)
    return any(image.get(MARK) for image in images) or bool(images) and not any(
        image.get(bad_bakes.MARK) for image in images) and not lacks_filter(images[0])


@lru_cache(maxsize=256)
def baked_without(folder):
    """What the report of the export says, once per folder: None without a report there."""
    report = Path(folder) / REPORT
    if not report.is_file():
        return None
    text = report.read_text(encoding="utf-8", errors="replace")
    version = re.search(r"Studio Export (\d+)\.(\d+)\.(\d+)", text)
    return bool(version) and tuple(map(int, version.groups())) >= FIRST and WITH_FILTER not in text.lower()


def lacks_filter(image):
    """True when this texture was baked without the filter."""
    if image.get(bad_bakes.MARK):
        return True
    path = Path(bpy.path.abspath(image.filepath))
    for folder in list(path.parents)[:4]:
        answer = baked_without(str(folder))
        if answer is not None:
            return answer
    return False


@lru_cache(maxsize=1)
def table():
    """The filter for each of the 16.7 million colours of 8 bits: row red * 65536 + green * 256 + blue."""
    image = bpy.data.images.load(str(TABLE), check_existing=False)
    try:
        strip = bad_bakes._pixels(image)[..., :3]
    finally:
        bpy.data.images.remove(image)
    size = strip.shape[0]                       # 32 squares of 32 x 32: red across, green up, one square per blue
    place = np.arange(256) / 255 * (size - 1)
    low = np.minimum(place.astype(int), size - 2)
    share = np.zeros((256, size), np.float32)
    share[np.arange(256), low], share[np.arange(256), low + 1] = 1 - (place - low), place - low
    colours = np.einsum("gG,bB,rR,GBRc->rgbc", share, share, share, strip.reshape(size, size, size, 3), optimize=True)
    return colours.reshape(-1, 3).astype(np.float32)


def through(colours, data):
    """Passes the pixels (n, 4) through the table, in place."""
    def part(rows):
        k = (rows[:, :3] * 255 + .5).astype(np.uint32)
        rows[:, :3] = colours.take((k[:, 0] << 16) | (k[:, 1] << 8) | k[:, 2], axis=0, mode="clip")
    with ThreadPoolExecutor(THREADS) as pool:
        list(pool.map(part, np.array_split(data, max(1, len(data) >> 19))))


def _swap(old, new, data):
    """Puts the pixels in `new` and `new` in the place of `old`. A new image, so that undo brings the old one back."""
    new.pixels.foreach_set(data.ravel())
    new.update()
    new.pack()
    new.buffers_free()          # one at a time in memory
    name = old.name
    old.name = name[:50] + " before"
    new.name = name
    old.user_remap(new)
    bpy.data.images.remove(old)


def at_import(folder, files):
    """The textures of the clothes, as soon as they are loaded: hair made solid, the colour for the viewport and the filter,
    opening and saving each one once. That is most of the time of an import. Returns the names it made solid."""
    samples.clear()
    hair, solid = bad_bakes.hair_names(folder), []
    for file in files:
        if file.parent.name not in ("pre_light", "pre_dark") or not file.parent.parent.name.startswith("Outfit "):
            continue                            # the face waits for its eyeshadow
        image = bpy.data.images.get(file.name)
        if image is None or image.get(MARK) or Path(bpy.path.abspath(image.filepath)) != file or not image.size[0] or image.is_float:
            continue
        data = bad_bakes._pixels(image)
        changed = re.sub(r"_(light|dark)\.png$", "", file.name) in hair and bad_bakes.make_solid(data)
        if changed:
            solid.append(image.name)
        if data.shape[-1] == 4:
            samples[image.name] = data[::STEP, ::STEP].copy()
        if lacks_filter(image):
            through(table(), data.reshape(-1, data.shape[-1]))
            image[MARK] = changed = True
        if changed:
            image.pixels.foreach_set(data.ravel())
            image.update()
            image.pack()
        image.buffers_free()
    return solid


def install(rig):
    """Returns how many textures got the filter; 0 when the export already has it."""
    images = [i for i in images_of(rig) if not i.get(MARK) and lacks_filter(i)]
    if not images:
        table.cache_clear()
        return 0
    colours, count = table(), 0
    for old in images:
        if old.is_dirty:
            old.pack()
        new = old.copy()
        if not new.size[0] or new.is_float:     # lost, or not one of the game's
            bpy.data.images.remove(new)
            continue
        data = bad_bakes._pixels(new)
        through(colours, data.reshape(-1, data.shape[-1]))
        new[MARK] = True
        _swap(old, new, data)
        count += 1
    table.cache_clear()                         # 200 MB that only an import uses twice
    return count


def remove(rig):
    """Back to the textures of the export."""
    images = [i for i in images_of(rig) if i.get(MARK)]
    gone = [i.name for i in images if not Path(bpy.path.abspath(i.filepath)).is_file()]
    if gone:
        raise RuntimeError(f"{len(gone)} textures of its export are not there any more, the first {gone[0]}")
    for old in images:
        new = bpy.data.images.load(str(Path(bpy.path.abspath(old.filepath))), check_existing=False)
        new.colorspace_settings.name = old.colorspace_settings.name
        data = bad_bakes._pixels(new)
        if old.get(bad_bakes.MARK):
            data[..., :3] *= np.asarray(old.get(bad_bakes.TINT, (1, 1, 1)), np.float32)
            new[bad_bakes.MARK], new[bad_bakes.TINT] = True, list(old.get(bad_bakes.TINT, (1, 1, 1)))
        _swap(old, new, data)
    return len(images)
