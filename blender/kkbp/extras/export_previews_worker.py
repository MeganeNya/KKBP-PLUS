"""Draws one picture per KKBP export, in a Blender of its own: export_previews.py starts it.

The whole outfit is shown only when it really covers the character, which is measured on the picture itself: what the
export says is worn may be hidden. In any other case the picture is the face.

BLENDER_USER_RESOURCES=/tmp/empty blender -b --factory-startup -P export_previews_worker.py -- JOBS.json
JOBS: [[export folder, picture], ...]
"""
import json
import os
import re
import shutil
import struct
import sys
import tempfile
import time
from pathlib import Path

import bpy
import numpy as np

SIZE = 384
BARE = 0.12         # share of skin on the chest or the hips from which only the face is shown
VERBOSE = "--verbose" in sys.argv
LINES = ("noseline", "eyeline", "mayuge", "hitomi")
HIDDEN = ("bonelyfans", "namida", "gageye", "m_mask", "shadowcast")


class Reader:
    def __init__(self, path):
        self.data, self.at = Path(path).read_bytes(), 0

    def take(self, code):
        values = struct.unpack_from("<" + code, self.data, self.at)
        self.at += struct.calcsize("<" + code)
        return values if len(values) > 1 else values[0]

    def text(self):
        size = self.take("i")
        self.at += size
        return self.data[self.at - size:self.at].decode("utf-8" if self.utf8 else "utf-16-le", "replace")


def read_pmx(path):
    """Points, UVs and triangles of a PMX, and the name, colour and triangles of its materials."""
    file = Reader(path)
    if file.take("4s") != b"PMX ":
        raise ValueError("not a PMX")
    file.take("f")
    settings = file.take(f"{file.take('B')}B")
    file.utf8, extra, vertex, texture, _material, bone = settings[:6]
    for _ in range(4):
        file.text()
    count = file.take("i")
    points, normals, uvs = np.empty((count, 3)), np.empty((count, 3)), np.empty((count, 2))
    head, data, at = struct.Struct("<8f"), file.data, file.at
    skins = {0: bone, 1: 2 * bone + 4, 2: 4 * bone + 16, 3: 2 * bone + 40, 4: 4 * bone + 16}
    for index in range(count):
        row = head.unpack_from(data, at)
        points[index], normals[index], uvs[index] = row[:3], row[3:6], row[6:]
        at += 32 + 16 * extra
        at += 1 + skins[data[at]] + 4
    file.at = at
    count = file.take("i")
    triangles = np.frombuffer(data, {1: "u1", 2: "<u2", 4: "<i4"}[vertex], count, file.at).astype(np.int32).reshape(-1, 3)
    file.at += count * vertex
    for _ in range(file.take("i")):
        file.text()
    materials, first = [], 0
    for _ in range(file.take("i")):
        name = file.text()
        file.text()
        colour = file.take("4f")
        file.at += 65 - 16 + 2 * texture + 1
        shared = file.take("B")
        file.at += 1 if shared else texture
        file.text()
        size = file.take("i") // 3
        materials.append((name, colour, triangles[first:first + size]))
        first += size
    # Unity's axes to Blender's
    return points[:, (0, 2, 1)], normals[:, (0, 2, 1)], uvs, materials


def is_body(name):
    return re.match(r"c[fm]_m_body", name) is not None


def is_opaque(path):
    """Some exports lost the transparency of the lines of the face, that would be a black stain."""
    image = bpy.data.images.load(str(path))
    pixels = np.empty(image.size[0] * image.size[1] * 4, np.float32)
    image.pixels.foreach_get(pixels)
    return pixels[3::4].min() > 0.2


def picture_of(folder, name):
    paths = [folder / "pre_light" / f"{name}_light.png", folder / f"{name}_MT_CT.png", folder / f"{name}_MT.png"]
    if is_body(name) or name == "cf_m_face_00":            # the lights of the scene leave stains on the skin
        paths = paths[1::-1]
    line = any(word in name.lower() for word in LINES)
    for path in paths:
        if path.is_file() and not (line and is_opaque(path)):
            return path
    return None


def material_of(folder, name, colour):
    material = bpy.data.materials.new(name)
    material.diffuse_color = colour
    path = picture_of(folder, name)
    if path:
        material.use_nodes = True
        node = material.node_tree.nodes.new("ShaderNodeTexImage")
        node.image = bpy.data.images.load(str(path))
        material.node_tree.nodes.active = node
    return material


def add(folder, points, normals, uvs, materials, centre=None, radius=0.0):
    """Put a model in the scene; with a centre, only what is around it."""
    shown = {}
    inside = np.ones(len(points), bool) if centre is None else np.linalg.norm(points - centre, axis=1) < radius
    for name, colour, triangles in materials:
        if centre is not None and is_body(name):
            triangles = triangles[(np.linalg.norm(points - centre, axis=1) < 0.4 * radius)[triangles].all(1)]
        else:
            triangles = triangles[inside[triangles].all(1)]
        if any(word in name.lower() for word in LINES) and picture_of(folder, name) is None:
            continue
        if len(triangles) and not any(word in name.lower() for word in HIDDEN):
            shown.setdefault(name, (colour, []))[1].append(triangles)
    for name, (colour, triangles) in shown.items():
        triangles = np.concatenate(triangles)
        used, faces = np.unique(triangles, return_inverse=True)
        place = points[used]
        if is_body(name):                                # so that the skin does not show through the clothes
            place = place - 0.002 * normals[used]
        elif "hitomi" in name:                           # some heads have the iris on the white of the eye itself
            place = place - (0, 0.001, 0)
        mesh = bpy.data.meshes.new(name)
        mesh.vertices.add(len(used))
        mesh.vertices.foreach_set("co", place.ravel())
        mesh.loops.add(faces.size)
        mesh.loops.foreach_set("vertex_index", faces.ravel())
        mesh.polygons.add(len(triangles))
        mesh.polygons.foreach_set("loop_start", np.arange(0, faces.size, 3))
        mesh.uv_layers.new().data.foreach_set("uv", np.column_stack((uvs[:, 0], 1 - uvs[:, 1]))[triangles.ravel()].ravel())
        mesh.update()
        mesh.materials.append(material_of(folder, name, colour))
        bpy.context.scene.collection.objects.link(bpy.data.objects.new(name, mesh))


def dressed(folder, outfit):
    """Whether the outfit has a top and a bottom: it decides how much of the character is in the picture."""
    try:
        rows = json.loads((folder / "KK_ClothesData.json").read_text(encoding="utf-8-sig"))
        number = int(outfit.name.split()[-1])
    except (OSError, ValueError, IndexError):
        return False, False
    worn = [any(value for key, value in row.items() if key not in ("CoordinateType", "VariableName"))
            for row in rows if row.get("CoordinateType") == number] + [False] * 12
    return worn[0] or any(worn[9:12]), worn[1]


def skin_colours(folder, points, uvs, materials):
    """Colours of the skin on the trunk, from the texture of the body."""
    found = [(name, triangles) for name, _colour, triangles in materials if is_body(name)]
    path = picture_of(folder, found[0][0]) if found else None
    if path is None:
        return None
    triangles = [triangles for _name, triangles in found]
    used = np.unique(np.concatenate(triangles))
    used = used[np.abs(points[used, 0]) < 0.12]
    image = bpy.data.images.load(str(path))
    width, height = image.size
    pixels = np.empty(width * height * 4, np.float32)
    image.pixels.foreach_get(pixels)
    pixels = pixels.reshape(height, width, 4)
    column = np.clip((uvs[used, 0] % 1 * width).astype(int), 0, width - 1)
    row = np.clip(((1 - uvs[used, 1]) % 1 * height).astype(int), 0, height - 1)
    colours = pixels[row, column, :3]
    return np.percentile(colours, (10, 30, 50, 70, 90), axis=0)


def covered(path, colours, high, low, parts):
    """Whether hardly any skin shows in these parts (height from, to, half width) of the picture."""
    if colours is None:
        return False
    image = bpy.data.images.load(str(path), check_existing=False)
    pixels = np.empty(SIZE * SIZE * 4, np.float32)
    image.pixels.foreach_get(pixels)
    pixels = pixels.reshape(SIZE, SIZE, 4)[:, :, :3]
    bpy.data.images.remove(image)
    side = (high - low) * 1.06
    floor = (high + low) / 2 - side / 2
    shares = []
    for bottom, top, half in parts:
        rows = np.clip(((np.array((bottom, top)) - floor) / side * SIZE).astype(int), 0, SIZE)
        columns = np.clip((SIZE / 2 + np.array((-half, half)) / side * SIZE).astype(int), 0, SIZE)
        block = pixels[rows[0]:rows[1], columns[0]:columns[1]].reshape(-1, 1, 3)
        if not len(block):
            return False
        # Alike in tone and not much darker or lighter: the skin has shadows and blush.
        light, base = block.mean(2, keepdims=True), colours[None].mean(2, keepdims=True)
        tone = np.abs(block - light - (colours[None] - base)).max(2)
        alike = ((tone < 0.07) & (np.abs(light - base)[..., 0] < 0.16)).any(1)
        shares.append(float(alike.mean()))
    if VERBOSE:
        print("KKBP previews: skin", [round(share, 3) for share in shares], file=sys.stderr, flush=True)
    return max(shares) <= BARE


def clean(kinds=("objects", "meshes", "materials", "images", "cameras", "worlds", "lights")):
    # Not read_factory_settings: it deletes the Python libraries of the user's extensions (MMD Tools stops working).
    for kind in kinds:
        bpy.data.batch_remove(list(getattr(bpy.data, kind)))


def draw(folder, target):
    scene = bpy.context.scene
    clean()
    body = read_pmx(folder / "model.pmx")
    add(folder, *body)
    face = [body[0][np.unique(triangles)] for name, _colour, triangles in body[3] if "face" in name.lower()]
    if face:
        face = np.concatenate(face)
    else:                                                # without a face in the model, the top of what there is
        top_ = body[0][:, 2].max()
        face = body[0][body[0][:, 2] > top_ - 0.13 * (top_ - body[0][:, 2].min())]
    outfit = next((path for path in sorted(folder.glob("Outfit*")) if (path / "model.pmx").is_file()), None)
    top = bottom = False
    high = face[:, 2].max() + 0.05
    if outfit:
        clothes = read_pmx(outfit / "model.pmx")
        add(outfit, *clothes)
        top, bottom = dressed(folder, outfit)
        above = clothes[0][np.abs(clothes[0][:, 0]) < 0.3][:, 2]
        if len(above):
            high = min(max(high, above.max()), high + 0.25)
    chin, floor = face[:, 2].min(), body[0][:, 2].min()
    tall = chin - floor
    colours = skin_colours(folder, body[0], body[2], body[3])
    camera = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    scene.collection.objects.link(camera)
    scene.camera = camera
    camera.data.type = "ORTHO"
    camera.rotation_euler = (np.pi / 2, 0, 0)
    render, shading = scene.render, scene.display.shading
    render.engine = "BLENDER_WORKBENCH"
    shading.light, shading.color_type = "FLAT", "TEXTURE"
    shading.show_object_outline, shading.object_outline_color = True, (0.12, 0.08, 0.08)
    shading.show_backface_culling = False
    scene.display.render_aa = "8"
    scene.view_settings.view_transform = "Standard"
    scene.world = bpy.data.worlds.new("world")
    shading.background_type = "WORLD"
    scene.world.color = (0.62, 0.66, 0.72)
    render.resolution_x = render.resolution_y = SIZE
    render.image_settings.file_format = "PNG"
    render.image_settings.color_mode = "RGB"
    part = Path(tempfile.gettempdir()) / f"kkbp_preview_{os.getpid()}.png"      # until it is decided what it shows
    render.filepath = str(part)

    def take(low):
        camera.data.ortho_scale = (high - low) * 1.06
        camera.location = (0, -5, (high + low) / 2)
        bpy.ops.render.render(write_still=True)

    chest = (chin - 0.27 * tall, chin - 0.12 * tall, 0.10)
    hips = (chin - 0.43 * tall, chin - 0.27 * tall, 0.10)
    whole, half = chin - 0.72 * tall, chin - 0.27 * tall
    try:
        shown = False
        if top and bottom:
            take(whole)
            shown = covered(part, colours, high, whole, (chest, hips))
        if top and not shown:
            take(half)
            shown = covered(part, colours, high, half, (chest,))
        if not shown:                                    # only the head, however the character is posed
            clean(("meshes", "materials", "images"))
            centre = np.array((face[:, 0].mean(), face[:, 1].mean(), chin + 0.02))
            add(folder, *body, centre, 0.45)
            if outfit:
                add(outfit, *clothes, centre, 0.45)
            take(chin - 0.02 * max(tall, 0.5))
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    ready = target.with_name("." + target.name)           # nobody sees it half written
    shutil.copyfile(part, ready)
    part.unlink()
    # The date of the export, to sort by it. The seconds change each time: Blender keeps its own thumbnail of a file
    # until its date is another.
    os.utime(ready, (time.time(), (folder / "model.pmx").stat().st_mtime + time.time() % 50))
    ready.replace(target)


for folder, target in json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8")):
    try:
        draw(Path(folder), Path(target))
    except Exception as error:
        print(f"KKBP previews: {folder}: {type(error).__name__}: {error}", file=sys.stderr, flush=True)
