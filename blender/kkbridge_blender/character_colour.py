"""Colours and cutouts of KKBP materials, checked against Studio's own textures.

KKBP bakes each material's colour in the game. The bake depends on the lights of the scene it was exported
from: it can come darkened, with a black band over the eyes, or with its transparency lost (opaque lashes).
Studio's dump holds the source: _MainTex * _Color under the scene's colour table (Amplify Color: a LUT, or
two of them mixed) is what a good bake contains (mean difference 0.03-0.07 over ten scenes, against 0.2-1.0
for a bad one). A bad bake is replaced by that, material by material; good ones are left alone. The table
belongs to the scene: one of them is black and white on purpose. Without a scenario it is the day's.
"""
import hashlib
import importlib
import json
import re
from pathlib import Path

import bpy
import numpy as np

LUT_GROUP = 'KK · Tabla de color'
LUT_FILE = 'Lut_TimeDay.png'
BASE = 'KK color base'            # reroute with the colour a restyled material should start from
REPAIRED = 'kk_color_reparado'    # on a material: why its bake was replaced
GRID = 128                        # samples per side to compare two textures
WRONG = .2                        # a sample this far from the source is wrong
LIMIT = .12                       # and a texture with more of them than this is a bad bake
FADED = .8                        # good bakes keep 84-100% of the source's contrast; one lost a tartan at 71%
TINTED = ('toon_eyew', 'toon_nose', 'main_item')   # shaders that multiply _MainTex by _Color


def camera_grade(root):
    """(folder, Amplify Color settings) of an imported scenario's camera."""
    from .studio_scenery import PROP
    folder = Path(bpy.path.abspath(str(root.get(PROP, ''))))
    try:
        data = json.loads((folder / 'escena.json').read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return folder, None
    return folder, ((data.get('camara') or {}).get('efectos') or {}).get('color')


def blended_table(folder, grade):
    """The table Studio's camera looks colours up in: lerp(LutTexture, LutBlendTexture, BlendAmount)."""
    tables = []
    for key in ('lut', 'lut_mezcla'):
        path = Path(folder) / grade[key] if grade and grade.get(key) else None
        image = bpy.data.images.load(str(path), check_existing=True) if path and path.is_file() else None
        data = pixels(image)[:, :, :3] if image is not None and image.size[0] else None
        tables.append(data if data is not None and data.shape[1] == data.shape[0] ** 2 else None)
        if image is not None and not image.users:
            bpy.data.images.remove(image)
    first, second = tables
    amount = min(1., max(0., grade.get('mezcla') or 0.)) if grade else 0.
    if first is None or second is None or first.shape != second.shape:
        return second if first is None and amount == 1. else first
    return first * (1. - amount) + second * amount


def scene_table(rig):
    """The colour table of the scenario a character belongs to, as a packed image; the day's without one."""
    from . import studio_scenery, character_shaders as ps
    roots = {root: Path(bpy.path.abspath(str(root.get(studio_scenery.PROP, '')))).parent
             for scene in rig.users_scene for root in studio_scenery.scenario_tree(scene)[0]}
    home = Path(bpy.path.abspath(str(rig.get(ps.FOLDER, ''))))
    root = next((r for r, folder in roots.items() if folder in home.parents), None)
    if root is None and len(roots) == 1:
        root = next(iter(roots))
    data = blended_table(*camera_grade(root)) if root is not None else None
    if data is None:
        return lut_image()
    name = 'KK Tabla ' + hashlib.sha1(np.round(data * 255).astype(np.uint8).tobytes()).hexdigest()[:10]
    image = bpy.data.images.get(name)
    if image is None:
        image = bpy.data.images.new(name, data.shape[1], data.shape[0])
        image.pixels.foreach_set(np.dstack((data, np.ones(data.shape[:2], np.float32))).astype(np.float32).ravel())
        image.pack()
    return image


def lut_image():
    image = bpy.data.images.get(LUT_FILE)
    if image is not None and image.size[0]:
        return image
    try:
        package = Path(importlib.import_module('bl_ext.user_default.kkbp').__file__).parent
    except (ImportError, TypeError):
        package = Path(bpy.utils.user_resource('EXTENSIONS')) / 'user_default' / 'kkbp'
    path = package / 'extras' / LUT_FILE
    if not path.is_file():
        return None
    image = bpy.data.images.load(str(path), check_existing=True)
    return image if image.size[0] else None


def pixels(image):
    data = np.empty(len(image.pixels), np.float32)
    image.pixels.foreach_get(data)
    return data.reshape(image.size[1], image.size[0], -1)


def samples(image):
    """GRID x GRID texels, as RGBA rows."""
    data = pixels(image)
    index = np.arange(GRID) + .5
    data = data[(index * data.shape[0] / GRID).astype(int)][:, (index * data.shape[1] / GRID).astype(int)]
    data = data.reshape(GRID * GRID, -1)
    return data if data.shape[1] == 4 else np.hstack((data[:, :3], np.ones((len(data), 1), np.float32)))


def day_colour(color, table):
    """The LUT strip (32 slices of 32x32 side by side: red across, green up, blue by slice) in Python."""
    size = table.shape[0]
    color = np.clip(color, 0, 1) * (size - 1)
    low = np.floor(color[:, 2]).astype(int)
    mix = (color[:, 2] - low)[:, None]
    red, green = np.rint(color[:, 0]).astype(int), np.rint(color[:, 1]).astype(int)
    at = lambda z: table[green, np.minimum(z, size - 1) * size + red, :3]
    return at(low) * (1 - mix) + at(low + 1) * mix


def lut_group(image):
    """The same table as a node group: linear colour in, linear colour out."""
    name = f'{LUT_GROUP} · {image.name if image else "aproximada"}'
    group = bpy.data.node_groups.get(name)
    if group is not None:
        return group
    group = bpy.data.node_groups.new(name, 'ShaderNodeTree')
    group.interface.new_socket('Color', in_out='INPUT', socket_type='NodeSocketColor')
    group.interface.new_socket('Color', in_out='OUTPUT', socket_type='NodeSocketColor')
    n, l = group.nodes, group.links
    source, out = n.new('NodeGroupInput'), n.new('NodeGroupOutput')
    if image is None:    # KKBP is not installed: close to it
        soft = n.new('ShaderNodeHueSaturation')
        soft.inputs['Saturation'].default_value = 1.45
        l.new(source.outputs[0], soft.inputs['Color'])
        l.new(soft.outputs[0], out.inputs[0])
        return group
    if not image.packed_file:
        image.pack()
    size = image.size[1]

    def math(op, a, b=0., c=None, clamp=False):
        node = n.new('ShaderNodeMath')
        node.operation, node.use_clamp = op, clamp
        for socket, value in zip(node.inputs, (a, b, c)):
            if hasattr(value, 'is_output'):
                l.new(value, socket)
            elif value is not None:
                socket.default_value = value
        return node.outputs[0]
    split = n.new('ShaderNodeSeparateColor')
    l.new(source.outputs[0], split.inputs[0])
    # sRGB encoding of each channel, in table steps
    red, green, blue = (math('MULTIPLY', math('MULTIPLY_ADD', math('POWER', math('MAXIMUM', c, 0.), 1 / 2.4),
                                              1.055, -.055, clamp=True), size - 1.) for c in split.outputs[:3])
    # Eight unfiltered reads, interpolated here: Eevee picks an averaged mip level when neighbouring pixels
    # land far apart in the strip, and dark eyelashes came out bright yellow.
    def steps(value):
        low = math('FLOOR', value)
        return low, math('MINIMUM', math('ADD', low, 1.), size - 1.), math('SUBTRACT', value, low)

    def blend(factor, a, b):
        node = n.new('ShaderNodeMixRGB')
        for socket, value in zip(node.inputs, (factor, a, b)):
            l.new(value, socket)
        return node.outputs[0]

    def read(r, g, b):
        place = n.new('ShaderNodeCombineXYZ')
        across = math('ADD', math('MULTIPLY', b, float(size)), math('ADD', r, .5))
        l.new(math('DIVIDE', across, float(size * size)), place.inputs[0])
        l.new(math('DIVIDE', math('ADD', g, .5), float(size)), place.inputs[1])
        node = n.new('ShaderNodeTexImage')
        node.image, node.extension, node.interpolation = image, 'EXTEND', 'Closest'
        l.new(place.outputs[0], node.inputs[0])
        return node.outputs['Color']
    reds, greens, blues = steps(red), steps(green), steps(blue)
    slices = [blend(greens[2], *(blend(reds[2], read(reds[0], g, b), read(reds[1], g, b)) for g in greens[:2]))
              for b in blues[:2]]
    l.new(blend(blues[2], *slices), out.inputs[0])
    return group


def through_lut(tree, color, table):
    node = tree.nodes.new('ShaderNodeGroup')
    node.node_tree = lut_group(table)
    node.label = 'Scene colour in Studio'
    tree.links.new(color, node.inputs[0])
    return node.outputs[0]


def dump_entry(material, sources):
    """(Studio material, its renderer) a KKBP material came from, as they are in the dump; or (None, None)."""
    from . import character_shaders as ps
    if not sources or material is None:
        return None, None
    builder, paths = sources
    name = ps.kkbp_name(material)
    if not name:
        return None, None
    key = name if name in paths else re.sub(r' \d{2}$', '', name)
    if key not in paths:
        return None, None
    path, slot = paths[key]
    index, renderer = ps.dump_index(builder.data, path, slot, key)
    return (None, None) if index is None else (builder.data['materiales'][index], renderer)


def dumped(material, sources):
    """The Studio material a KKBP material came from, or None."""
    from .studio_scenery import colour_vectors
    info = dump_entry(material, sources)[0]
    return None if info is None else colour_vectors(info)


def plain(info):
    """Is the whole colour _MainTex (times _Color)? A colour mask or a tiling cannot be compared."""
    entry = info['texturas'].get('_MainTex')
    return bool(entry) and '_ColorMask' not in info['texturas'] and list(entry['escala']) == [1, 1] \
        and list(entry['desplazamiento']) == [0, 0]


def tint(info):
    """The colour the shader multiplies _MainTex by, as stored and linear."""
    from .studio_scenery import linear_color
    if any(name in info['shader'] for name in TINTED):
        color = info['colores'].get('_Color', [1, 1, 1, 1])
        return tuple(color[:3]), tuple(linear_color(color)[:3])
    return (1., 1., 1.), (1., 1., 1.)


def check(builder, info, bake, kind):
    """(share of wrong colours or None, is the transparency lost?, is the source opaque?) of a KKBP bake."""
    entry = info['texturas'].get('_MainTex')
    if not entry or not bake.size[0]:
        return None, False, False
    source = builder.image(entry['textura'])
    if not source.size[0]:
        return None, False, False
    main, baked = samples(source), samples(bake)
    solid = main[:, 3] > .5
    clear = main[:, 3] < .05
    lost = bool(clear.mean() > .02 and baked[clear, 3].mean() > .3)
    opaque = bool(main[:, 3].min() > .99)
    # the iris carries highlights _MainTex lacks: judge it only by its transparency
    if kind == 'iris' or not plain(info) or not solid.any():
        return None, lost, opaque
    table = builder.colour_table
    if table is None:
        return None, lost, opaque
    want = day_colour(main[solid, :3] * np.array(tint(info)[0], np.float32), pixels(table))
    baked = baked[solid, :3]
    detail = float(want.mean(1).std())
    if detail > .05 and baked.mean(1).std() < FADED * detail:
        return 1., lost, opaque
    return float((np.abs(want - baked).max(1) > WRONG).mean()), lost, opaque


def verdicts(materials, sources):
    """{material: (repair colour, repair transparency, source is opaque)} for a character's KKBP materials."""
    from .character_pbr import image_node
    if not sources:
        return {}
    found, hair, wrong = {}, [], []
    for material, kind in materials.items():
        info = dumped(material, sources)
        light = image_node(material.node_tree, '_light') if info else None
        if light is None:
            continue
        try:
            share, lost, opaque = check(sources[0], info, light.image, kind)
        except (OSError, RuntimeError, KeyError, ValueError, IndexError):
            continue
        if kind == 'hair':
            hair.append(material)
        if share is not None and kind in ('cloth', 'skin', 'mouth'):
            wrong.append(share > LIMIT)
        found[material] = (lost or share is not None and share > LIMIT, lost, opaque)
    # hair mixes its colours with a mask and has nothing to compare: it follows the rest of the character
    if wrong and sum(wrong) * 2 > len(wrong):
        for material in hair:
            found[material] = (True, *found[material][1:])
    return found


def source_colour(builder, tree, info, kind):
    """(colour, alpha) sockets of Studio's textures under the day LUT; None where the dump cannot tell."""
    from . import studio_scenery, scenery_xukmi as xk
    g = xk.Graph(tree)
    if kind == 'hair':
        if studio_scenery.shader_kind(info['shader']) != 'koikatsu_hair' or '_ColorMask' not in info['texturas']:
            return None
        color, alpha = builder.koikatsu_color(tree, g, info, color_alpha=False)
        return through_lut(tree, color, builder.colour_table), alpha
    main = builder.texture(tree, info, '_MainTex')
    if main is None:
        return None
    color = main.outputs['Color']
    if kind == 'skin' and xk.is_skin(info['shader']):
        color = xk.skin_diffuse(builder, tree, info, color)
    elif '_ColorMask' in info['texturas']:
        color, _ = builder.koikatsu_color(tree, g, info, color_alpha=False)
    elif tint(info)[1] != (1., 1., 1.):
        color = g.mul(color, tuple(tint(info)[1]))
    color = through_lut(tree, color, builder.colour_table)
    if kind == 'iris':      # its highlights are textures of their own, over the coloured iris
        for number, uv in ((1, 'UV2'), (2, 'UV3')):
            shine = builder.texture(tree, info, f'_overtex{number}', uv=uv)
            if shine is not None:
                over = info['colores'].get(f'_overcolor{number}', [1, 1, 1, 1])
                color = g.lerp(color, studio_scenery.linear_color(over)[:3], g.f('MULTIPLY', shine.outputs['Alpha'], over[3]))
    return color, main.outputs['Alpha']


def kept(builder, tree, info):
    """The part of clothes and skin that Studio draws: min(max(1 - _alpha_a, _AlphaMask.r),
    max(1 - _alpha_b, _AlphaMask.g)) >= 0.5. KKBP's mask as a grey level let the shirt show through the
    jacket. None: nothing is masked."""
    from . import scenery_xukmi as xk
    if '_AlphaMask' not in info['texturas'] or '_alpha_a' not in info['valores']:
        return None
    g = xk.Graph(tree)
    mask = builder.texture(tree, info, '_AlphaMask')
    split = tree.nodes.new('ShaderNodeSeparateColor')
    tree.links.new(mask.outputs['Color'], split.inputs[0])
    part = g.f('MINIMUM', g.f('MAXIMUM', 1. - info['valores']['_alpha_a'], split.outputs[0]),
               g.f('MAXIMUM', 1. - info['valores'].get('_alpha_b', 1.), split.outputs[1]))
    return g.f('GREATER_THAN', part, .5)


def dressed(tree, mask):
    """kept() for a character without Studio's dump: every garment on. The mask has one channel per state of the
    clothes (red: the top, green: the bra); a point is drawn only if both leave it. Used as a grey level, it
    left the body half visible where it pokes through a blouse."""
    from . import scenery_xukmi as xk
    g = xk.Graph(tree)
    split = tree.nodes.new('ShaderNodeSeparateColor')
    tree.links.new(mask.outputs['Color'], split.inputs[0])
    return g.f('GREATER_THAN', g.f('MINIMUM', split.outputs[0], split.outputs[1]), .5)
