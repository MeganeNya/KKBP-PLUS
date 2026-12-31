"""Recover Text Plugin labels in saved Studio scenes omitted by the mesh export.

Only accept a local folder transform when the scene and exported item agree.
Never load or execute plug-in data from the PNG.
"""
import math
from pathlib import Path
import re
import struct

import bpy
from mathutils import Matrix, Euler

from .studio_scenery import UNITY_TO_BLENDER, linear_color

HEADER = struct.Struct('<ii9fi?')
LABEL = b'-Text Plugin:'
ITEM = re.compile(rb'(?=\x01\0\0\0.{40}\x01\0\0\0\x01.{12}\0\0\x80\x3f.\{"r":)', re.S)
OPTIONS = re.compile(rb'-Text (FontSize|Color|Anchor|FontStyle|Align):([#\w.]+)')


def saved_scene(folder):
    name = folder.parent.name + '.png'
    local = folder.parent / name
    if local.is_file():
        return local
    for parent in folder.parents:
        if parent.name == 'BepInEx':
            scenes = parent.parent / 'UserData' / 'Studio' / 'scene'
            return next((p for p in scenes.rglob('*.png') if p.name == name), None)
    return None


def transform(blob, offset, kind):
    if offset < 0 or offset + HEADER.size > len(blob):
        return None
    tag, key, *values, flags, visible = HEADER.unpack_from(blob, offset)
    if (tag != kind or key < 0 or not visible or flags != 1
            or not all(math.isfinite(x) and abs(x) < 1e5 for x in values)):
        return None
    rotation = Euler(tuple(map(math.radians, values[3:6])), 'ZXY')
    return Matrix.LocRotScale(values[:3], rotation, values[6:])


def matching_parents(blob, pos, objects):
    """Map saved item offsets to mesh indices for direct children of Studio folders."""
    parents = {}
    for i, obj in enumerate(objects):
        path = obj.get('ruta', '').split('/')
        if len(path) != 3 or path[0] != 'CommonSpace' or obj.get('origen') != 'item':
            continue
        parents.setdefault(path[1], []).append((i, Matrix([obj['mundo'][n:n+4] for n in range(0, 16, 4)])))
    found = {}
    for name, targets in parents.items():
        key = name.encode()
        if not 0 < len(key) < 128:
            continue
        start = blob.rfind(bytes([len(key)]) + key, max(0, pos-262144), pos)
        if start < HEADER.size:
            continue
        base = transform(blob, start - HEADER.size, 3)
        if base is None:
            continue
        for match in ITEM.finditer(blob, start, pos):
            offset = match.start()
            item = transform(blob, offset, 1)
            if item is None:
                continue
            world = base @ item
            ids = [i for i, target in targets if all((a-b).length < .0005 for a, b in zip(world, target))]
            if len(ids) == 1:
                found[offset] = ids[0]
    return found


def read_labels(blob, objects):
    for match in re.finditer(LABEL, blob):
        pos = match.start()
        if pos < HEADER.size + 1:
            continue
        length = blob[pos-1]
        local = transform(blob, pos-1-HEADER.size, 3)
        if local is None or not len(LABEL) < length < 128:
            continue
        end = pos + length
        if blob[end:end+8] != struct.pack('<ii', 1, 3) or not blob.startswith(b'-Text Config', end+4+HEADER.size+1):
            continue
        try:
            body = blob[pos+len(LABEL):end].decode()
            options = dict(OPTIONS.findall(blob[end:end+540].split(LABEL)[0]))
            size = float(options.get(b'FontSize', b'0'))
            color = bytes.fromhex(options[b'Color'].decode().lstrip('#'))
        except (ValueError, KeyError):
            continue
        if not 0 < size <= 50 or len(color) != 4 or not color[3]:
            continue
        parents = matching_parents(blob, pos, objects)
        if parents and pos - max(parents) < 65536:
            yield parents[max(parents)], local, body, size, color, options


def add_labels(folder, data, by_index, collection, builder):
    from .studio_scenery import Nodes, arrange
    if not any(o.get('ruta', '').count('/') == 2 for o in data['objetos']):
        return 0
    try:
        path = saved_scene(folder)
        if not path or path.stat().st_size > 128 * 1024**2:
            return 0
        blob = path.read_bytes()
    except OSError:
        return 0
    count = 0
    for index, local, body, size, color, opts in read_labels(blob, data['objetos']):
        parent = by_index.get(index)
        if not parent:
            continue
        curve = bpy.data.curves.new('Studio text', 'FONT')
        curve.body = body
        curve.size = size * .105
        anchor = opts.get(b'Anchor', b'MiddleCenter')
        curve.align_x = 'LEFT' if anchor.endswith(b'Left') else 'RIGHT' if anchor.endswith(b'Right') else 'CENTER'
        curve.align_y = 'TOP' if anchor.startswith(b'Upper') else 'BOTTOM' if anchor.startswith(b'Lower') else 'CENTER'
        font = Path('/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf')
        if font.is_file():
            curve.font = bpy.data.fonts.load(str(font), check_existing=True)
        obj = bpy.data.objects.new('Text · ' + body, curve)
        collection.objects.link(obj)
        obj.parent = parent
        # The Unity text plane faces +Z. Offset slightly to clear the curved surface.
        offset = Matrix.Translation((0., 0., min(.0018, size * .01)))
        obj.matrix_basis = UNITY_TO_BLENDER @ local @ offset @ Matrix.Diagonal((-1., 1., -1., 1.))
        obj.visible_shadow = False
        mat = bpy.data.materials.new('Tinta · ' + body)
        mat.use_nodes = True
        tree = mat.node_tree
        tree.nodes.clear()
        rgb = linear_color([v/255 for v in color])
        ink = tree.nodes.new('ShaderNodeRGB').outputs[0]
        ink.default_value = rgb
        surface = builder.unity_finish(tree, Nodes(tree), (0.,0.,0.,1.), ink)
        if color[3] == 255:
            tree.links.new(surface, tree.nodes.new('ShaderNodeOutputMaterial').inputs[0])
            arrange(tree)
        else:
            factor = tree.nodes.new('ShaderNodeValue').outputs[0]
            factor.default_value = rgb[3]
            builder.blended(mat, tree, Nodes(tree), {}, surface, factor, 'blend')
        curve.materials.append(mat)
        count += 1
    return count
