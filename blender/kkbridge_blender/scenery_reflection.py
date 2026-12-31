"""Unity's default reflection: unity_SpecCube0 of every renderer outside reflection probes, the map's
baked ReflectionProbe-0 (or its skybox). It is the ambient specular of the Standard family:
Unity_GlossyEnvironment (UnityImageBasedLighting.cginc) reads it along R = reflect(-V, N) at

    mip = r (1.7 - 0.7 r) * UNITY_SPECCUBE_LOD_STEPS (6),   r = 1 - smoothness,

trilinear between the two levels around it, decoded with unity_SpecCube0_HDR (x a^y rgb; in a linear
project x = GammaToLinear(reflection intensity), measured).

The cubemap is not readable, so the exporter has Unity's Hidden/CubeCopy draw each level (_Level), face by
face, down each axis with LookRotation(axis, up), up +Y (-Z for +Y, +Z for -Y): cubo['archivos'][m] holds the
six faces +X -X +Y -Y +Z -Z side by side, raw texels (cubo['crudo']) decoded here with cubo['hdr'] (x a'^y rgb,
a' = w (a - 1) + 1; HDR BC6H cubes have w = 0). The first exports (cubo without 'crudo') drew it as a skybox,
already decoded with the texture's own values (cubo['hdr_textura']).

Here each level becomes an equirectangular image in Blender's world axes, with one wrapped column on
each side so the seam behind needs no REPEAT, and the group "KK · Reflejo Unity" reads the levels
around the mip and blends them.
"""
import json
import math
from pathlib import Path

import bpy
import numpy as np

from .studio_scenery import C3, Nodes, tagged

GROUP = 'KK · Reflejo Unity'
LOD_STEPS = 6
# camera forward and up of each face, as the exporter renders them (Unity axes)
FACES = (((1, 0, 0), (0, 1, 0)), ((-1, 0, 0), (0, 1, 0)), ((0, 1, 0), (0, 0, -1)),
         ((0, -1, 0), (0, 0, 1)), ((0, 0, 1), (0, 1, 0)), ((0, 0, -1), (0, 1, 0)))


def cube_info(data):
    return ((data.get('ambiente') or {}).get('reflejos') or {}).get('cubo')


def factor(cube):
    """The scale of unity_SpecCube0_HDR left for the node group (raw texels: x; the alpha part is applied to the
    images). Skybox-drawn faces were already decoded with the texture's own values: the ratio of the two."""
    probe, own = cube.get('hdr') or (1, 1, 0, 0), cube.get('hdr_textura') or (1, 1, 0, 0)
    if cube.get('crudo') or abs(own[0]) < 1e-8:
        return probe[0]
    return probe[0] / own[0]


def read_strip(path, cube):
    """One exported level as floats (rows bottom first, as Blender keeps them), with DecodeHDR's alpha part."""
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        width, height = image.size
        pixels = np.empty(width * height * image.channels, np.float32)
        image.pixels.foreach_get(pixels)
        pixels = pixels.reshape(height, width, image.channels).astype(np.float64)
    finally:
        bpy.data.images.remove(image)
    rgb = pixels[..., :3]
    _, exponent, _, weight = cube.get('hdr') or (1, 1, 0, 0)
    if cube.get('crudo') and weight and pixels.shape[2] > 3:
        rgb = rgb * np.power(np.maximum(weight * (pixels[..., 3:4] - 1) + 1, 0), exponent)
    return rgb


def sample(strip, directions):
    """Bilinear reads of one level along Unity directions (N, 3), each face clamped at its edges."""
    n = strip.shape[0]
    forward = np.array([f for f, _ in FACES], np.float64)
    up = np.array([u for _, u in FACES], np.float64)
    right = np.cross(up, forward)
    dots = directions @ forward.T
    face = dots.argmax(1)
    depth = dots[np.arange(len(face)), face]
    x = np.einsum('ij,ij->i', directions, right[face]) / depth
    y = np.einsum('ij,ij->i', directions, up[face]) / depth
    col = np.clip((x + 1) / 2 * n - 0.5, 0, n - 1)
    row = np.clip((y + 1) / 2 * n - 0.5, 0, n - 1)
    c0, r0 = np.floor(col).astype(int), np.floor(row).astype(int)
    c1, r1 = np.minimum(c0 + 1, n - 1), np.minimum(r0 + 1, n - 1)
    fc, fr = (col - c0)[:, None], (row - r0)[:, None]
    base = face * n
    top = strip[r1, base + c0] * (1 - fc) + strip[r1, base + c1] * fc
    bottom = strip[r0, base + c0] * (1 - fc) + strip[r0, base + c1] * fc
    return bottom * (1 - fr) + top * fr


def equirect(strip, width):
    """The level as a width x width/2 equirectangular image in Blender's axes (rows bottom first):
    u = atan2(y, x) / 2pi + 1/2, v = asin(z) / pi + 1/2, plus the wrapped columns."""
    height = width // 2
    lon = ((np.arange(width) + 0.5) / width - 0.5) * 2 * math.pi
    lat = ((np.arange(height) + 0.5) / height - 0.5) * math.pi
    lon, lat = np.meshgrid(lon, lat)
    blender = np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)], -1)
    unity = blender.reshape(-1, 3) @ C3.astype(np.float64)      # C3 takes Unity to Blender: its transpose back
    rgb = sample(strip, unity).reshape(height, width, 3)
    return np.concatenate([rgb[:, -1:], rgb, rgb[:, :1]], 1)


def level_images(cube, folder, tag):
    levels = []
    for level, name in enumerate(cube['archivos'][:LOD_STEPS + 1]):
        strip = read_strip(Path(folder) / name, cube)
        width = max(64, 4 * strip.shape[0])
        rgb = equirect(strip, width)
        height, padded = rgb.shape[:2]
        title = tagged(f'{GROUP} {level}', tag)
        image = bpy.data.images.get(title)
        if image is not None and tuple(image.size) != (padded, height):
            bpy.data.images.remove(image)
            image = None
        if image is None:
            image = bpy.data.images.new(title, padded, height, alpha=True, float_buffer=True)
        image.colorspace_settings.name = 'Non-Color'
        rgba = np.concatenate([rgb, np.ones((height, padded, 1))], -1).astype(np.float32)
        image.pixels.foreach_set(rgba.ravel())
        image.update()
        image.pack()
        levels.append((image, width))
    return levels


def group(data, folder, tag=''):
    """Node group Normal, Smoothness -> the decoded probe colour, or None without a baked cubemap."""
    cube = cube_info(data)
    if not cube or folder is None:
        return None
    name = tagged(GROUP, tag)
    key = json.dumps(cube, sort_keys=True)
    tree = bpy.data.node_groups.get(name)
    if tree is not None and tree.get('kk_cubo') == key:
        return tree
    if tree is not None:
        tree.name = name[:50] + ' (previous)'
    levels = level_images(cube, folder, tag)
    tree = bpy.data.node_groups.new(name, 'ShaderNodeTree')
    tree['kk_cubo'] = key
    iface = tree.interface
    iface.new_socket('Normal', in_out='INPUT', socket_type='NodeSocketVector')
    socket = iface.new_socket('Smoothness', in_out='INPUT', socket_type='NodeSocketFloat')
    socket.default_value = 0.5
    iface.new_socket('Color', in_out='OUTPUT', socket_type='NodeSocketColor')
    g, n = Nodes(tree), tree.nodes
    gin, gout = n.new('NodeGroupInput'), n.new('NodeGroupOutput')
    geometry = n.new('ShaderNodeNewGeometry')
    view = g.vec('SCALE', geometry.outputs['Incoming'], scale=-1.0)
    reflected = g.vec('NORMALIZE', g.vec('REFLECT', view, gin.outputs['Normal']))
    axes = n.new('ShaderNodeSeparateXYZ')
    g.l.new(reflected, axes.inputs[0])
    u = g.math('MULTIPLY_ADD', g.math('ARCTAN2', axes.outputs['Y'], axes.outputs['X']), 0.5 / math.pi, 0.5)
    v = g.math('MULTIPLY_ADD', g.math('ARCSINE', g.math('MINIMUM', g.math('MAXIMUM', axes.outputs['Z'], -1.0), 1.0)),
               1 / math.pi, 0.5)
    rough = g.math('SUBTRACT', 1.0, gin.outputs['Smoothness'], clamp=True)
    mip = g.math('MULTIPLY', g.math('MULTIPLY', rough, g.math('MULTIPLY_ADD', rough, -0.7, 1.7)), float(LOD_STEPS))
    total = None
    for level, (image, width) in enumerate(levels):
        weight = g.math('SUBTRACT', 1.0, g.math('ABSOLUTE', g.math('SUBTRACT', mip, float(level))), clamp=True)
        coords = n.new('ShaderNodeCombineXYZ')
        g.l.new(g.math('MULTIPLY_ADD', u, width / (width + 2), 1 / (width + 2)), coords.inputs[0])
        g.l.new(v, coords.inputs[1])
        texture = n.new('ShaderNodeTexImage')
        texture.image, texture.extension, texture.interpolation = image, 'EXTEND', 'Linear'
        texture.label = f'mip {level}'
        g.l.new(coords.outputs[0], texture.inputs[0])
        term = g.mul(texture.outputs['Color'], weight)
        total = term if total is None else g.mix('ADD', 1.0, total, term)
    g.l.new(total, gout.inputs[0])
    return tree

def sky_strip(g, path):
    """Skybox/Cubemap on a mesh. The six faces are rendered by Unity with the actual material.
    Sample by local vertex direction, just like its vertex shader. A strip lookup avoids resampling
    the cube to a panorama and keeps the texture editable. See FACES above for axis conventions."""
    image = bpy.data.images.load(str(path), check_existing=True)
    image.colorspace_settings.name = 'Non-Color'
    image.alpha_mode = 'CHANNEL_PACKED'
    if not image.size[1] and not image.packed_file:
        image.reload()
    if image.size[0] != 6 * image.size[1] or image.size[1] == 0:
        return None
    f = g.math

    def select(test, yes, no):
        return f('MULTIPLY_ADD', test, f('SUBTRACT', yes, no), no)

    # Object coordinates are already converted by build_mesh. Undo C3.
    xyz = g.n.new('ShaderNodeSeparateXYZ')
    g.l.new(g.n.new('ShaderNodeTexCoord').outputs['Object'], xyz.inputs[0])
    bx, by, bz = xyz.outputs
    x, y, z = f('MULTIPLY', bx, -1.0), bz, f('MULTIPLY', by, -1.0)
    ax, ay, az = (f('ABSOLUTE', t) for t in (x, y, z))
    xz = f('MAXIMUM', ax, az)
    major_y = f('GREATER_THAN', ay, xz)
    major_x = f('GREATER_THAN', ax, az)
    axis = select(major_y, y, select(major_x, x, z))
    face = f('ADD', select(major_y, 2.0, select(major_x, 0.0, 4.0)), f('LESS_THAN', axis, 0.0))
    # +X/-X look along -Z/+Z horizontally, +Y/-Y along +X, and +Z/-Z along +X/-X.
    # Front and back have +Y up. The poles have -Z and +Z up respectively.
    sign = f('SIGN', axis)
    right = select(major_y, x, f('MULTIPLY', select(major_x, by, x), sign))
    up = select(major_y, f('MULTIPLY', by, sign), y)
    half_pixel = 0.5 / image.size[1]
    scale = f('DIVIDE', 0.5, f('MAXIMUM', xz, ay))

    def uv(value):
        at = f('MULTIPLY_ADD', value, scale, 0.5)
        return f('MINIMUM', f('MAXIMUM', at, half_pixel), 1.0 - half_pixel)

    coords = g.n.new('ShaderNodeCombineXYZ')
    g.l.new(f('DIVIDE', f('ADD', face, uv(right)), 6.0), coords.inputs[0])
    g.l.new(uv(up), coords.inputs[1])
    texture = g.n.new('ShaderNodeTexImage')
    texture.image, texture.extension, texture.interpolation = image, 'EXTEND', 'Linear'
    texture.label = 'Studio sky'
    g.l.new(coords.outputs[0], texture.inputs[0])
    return texture.outputs['Color']
