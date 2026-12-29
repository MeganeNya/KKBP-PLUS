"""Koikatsu's own Shader Forge shaders: which ones there are, and the pieces that xukmi's versions of them and the other
modes share. "Original" mode draws each one with the program of the user's own game (game_shaders.py).

Without the game, or for a shader that it does not have, the material gets the general look of an item."""

from . import escenario_xukmi as xk

SHADERS = {
    'Shader Forge/main_opaque': 'koikatsu_clothes',
    'Shader Forge/main_opaque2': 'koikatsu_clothes',
    'Shader Forge/main_alpha': 'koikatsu_clothes',
    'Shader Forge/main_opaque_low': 'koikatsu_clothes',
    'Shader Forge/main_emblem': 'koikatsu_emblem',
    'Shader Forge/main_hair': 'koikatsu_hair',
    'Shader Forge/main_hair_front': 'koikatsu_hair',
    'Shader Forge/toon_glasses_lod0': 'koikatsu_glasses',
    'Shader Forge/toon_eyew_lod0': 'koikatsu_eyew',
    'Shader Forge/toon_eye_lod0': 'koikatsu_eye',
    'Shader Forge/toon_nose_lod0': 'koikatsu_nose',
    'Shader Forge/main_StandardMDK_studio': 'koikatsu_standard',
    'Shader Forge/main_color': 'koikatsu_color',
}
# These variants share the Unity colour layers, UV sets and lighting inputs.
# Reflect hair can reuse the matcap pass. Tessellation and extra emission are not reproduced.
REFLECT_HAIR = {
    'xukmi/' + source + suffix: target
    for source, target in (('HairPlus', 'Shader Forge/main_hair'),
                           ('HairFrontPlus', 'Shader Forge/main_hair_front'))
    for suffix in ('Reflect', 'TessReflect')
}
COMPATIBLE = {
    **REFLECT_HAIR,
    'Shader Forge/main_hair_low': 'Shader Forge/main_hair',
    **{'xukmi/' + source + suffix: target
       for source, target in (('HairPlus', 'Shader Forge/main_hair'),
                              ('HairFrontPlus', 'Shader Forge/main_hair_front'),
                              ('EyeWPlus', 'Shader Forge/toon_eyew_lod0'),
                              ('EyePlus', 'Shader Forge/toon_eye_lod0'))
       for suffix in ('', 'Tess')},
}
# what a material without the texture samples in Unity (the shader's default texture)
DEFAULT_TEXTURES = {'white': (1.0, 1.0, 1.0, 1.0), 'black': (0.0, 0.0, 0.0, 0.0), 'gray': (0.5, 0.5, 0.5, 0.5)}


def kind(shader):
    return SHADERS.get(COMPATIBLE.get(shader, shader))


def build(builder, material, info):
    """info's shader as the user's game draws it."""
    from . import game_shaders
    shader = info['shader']
    name = COMPATIBLE.get(shader, shader)
    if name != shader:
        material['kk_shader_compatible'] = name
    try:
        game_shaders.draw(builder, material, info, name, then=xk.reflect_pass if shader in REFLECT_HAIR else None)
    except game_shaders.Unsupported as reason:
        what = kind(shader)
        if what == 'koikatsu_color':
            builder.unlit(material, info, generic=True)
            return
        if what == 'koikatsu_standard':
            builder.standard(material, info, generic=True)
        else:
            builder.toon(material, info)
        material['kk_aviso_shader'] = f'General look: {reason}'


# ---------------------------------------------------------------- shared pieces

class Tex:
    """A material texture's colour and channels, or the constant values of the shader's default texture
    when the material has none."""

    def __init__(self, x, prop, default, uv='UVMap', vector=None):
        self.node = x.builder.texture(x.tree, x.info, prop, uv=uv, vector=vector)
        if self.node is None:
            value = DEFAULT_TEXTURES[default]
            self.rgb = value[:3]
            self.r, self.g, self.b, self.a = value
        else:
            self.rgb = self.node.outputs['Color']
            self.r, self.g, self.b, self.a = x.channels(self.node)


def start(builder, material, info, vface=False):
    """A cleared tree, its Graph and Inputs; x.backfacing is 1 on back faces. vface: the shader turns a back
    face's normal towards the camera (VFACE) before the normal map bends it, the tangent and bitangent
    left as they are: normalize(x T + y B + z faceSign N)."""
    tree = material.node_tree
    tree.nodes.clear()
    g = xk.Graph(tree)
    x = xk.Inputs(builder, material, info, g)
    geo = g.n.new('ShaderNodeNewGeometry')
    x.backfacing = geo.outputs['Backfacing']
    if vface:
        # Inputs gives n = normalize(x T + y B + z N) of the unturned frame: on back faces mirror it in the
        # tangent plane, n - 2 (n.N) N
        smooth = g.v('SCALE', geo.outputs['Normal'], scale=g.f('MULTIPLY_ADD', x.backfacing, -2.0, 1.0))
        along = g.f('MULTIPLY', g.v('DOT_PRODUCT', x.normal, smooth), g.f('MULTIPLY', x.backfacing, -2.0))
        x.normal = g.mad(smooth, along, x.normal)
    return g, x


def xy(g, u, v=None):
    """(u, v, 0); v defaults to u: a ramp texture looked up at one value."""
    node = g.n.new('ShaderNodeCombineXYZ')
    g._set(node.inputs[0], u)
    g._set(node.inputs[1], u if v is None else v)
    return node.outputs[0]


def overlay(g, blend, base):
    """Shader Forge's overlay of blend over base, per channel and saturated:
    blend > 0.5 ? 1 - (2 - 2 blend)(1 - base) : 2 blend base. blend: a constant colour or a socket."""
    if not hasattr(blend, 'is_output'):
        scale = tuple(2.0 - 2.0 * c if c > 0.5 else 2.0 * c for c in blend[:3])
        offset = tuple(2.0 * c - 1.0 if c > 0.5 else 0.0 for c in blend[:3])
        return g.clamp(g.mad(base, scale, offset))
    twice = g.v('SCALE', blend, scale=2.0)
    high = g.sub(1.0, g.mul(g.sub(2.0, twice), g.sub(1.0, base)))
    low = g.mul(twice, base)
    above = g.v('CEIL', g.clamp(g.sub(blend, 0.5)))     # 1 where blend > 0.5
    return g.clamp(g.lerp(low, high, above))


def shade_of(x, color, factor=1.8):
    """S, the clothes' shadow tint: the hue of color through the shade group (K 0.5) over Studio's
    ambient shadow depth."""
    shade = x.g.n.new('ShaderNodeGroup')
    shade.node_tree = xk.shade_group(factor=factor)
    x.g._set(shade.inputs['Color'], color)
    shade.inputs['K'].default_value = 0.5
    x.g._set(shade.inputs['Profundidad'], x.depth)
    return shade.outputs['S']


def color_mask(x, defaults):
    """_ColorMask's red, green and blue pick _Color, _Color2 and _Color3 over white; no mask (its default
    is black): white."""
    g = x.g
    mask = x.texture('_ColorMask')
    if not mask:
        return (1.0, 1.0, 1.0)
    r, gg, b = x.channels(mask, alpha=False)
    colors = [x.color(name, default, always=True) for name, default in zip(('_Color', '_Color2', '_Color3'), defaults)]
    tint = g.mad(r, g.sub(colors[0], 1.0), 1.0)
    tint = g.lerp(tint, colors[1], gg)
    return g.lerp(tint, colors[2], b)


def tangent_frame(x):
    """Unity's vertex tangent and bitangent (cross(N, T) * w) of the UVMap set, not turned on back faces.
    A Normal Map node fed a pure X or Y tangent-space direction gives EEVEE's own MikkTSpace frame, its
    handedness included; EEVEE turns both on back faces."""
    return uv_axes(x.g, x.backfacing)


def uv_axes(g, backfacing):
    flip = g.f('MULTIPLY_ADD', backfacing, -2.0, 1.0)
    out = []
    for color in ((1.0, 0.5, 0.5, 1.0), (0.5, 1.0, 0.5, 1.0)):
        node = g.n.new('ShaderNodeNormalMap')
        node.uv_map = 'UVMap'
        node.inputs['Color'].default_value = color
        out.append(g.v('SCALE', node.outputs['Normal'], scale=flip))
    return out


def finish(builder, material, info, g, final, alpha, blend, cutoff=None, zwrite=False):
    """xk.finish with the cut-off the shader hard-codes (cutoff) and, for blended shaders that write
    depth, Blender's dithered mode so that what Unity draws later stays behind them."""
    if cutoff is not None:
        info = dict(info, valores=dict(info['valores'], _Cutoff=cutoff))
    return xk.finish(builder, material, info, g, final, alpha, blend, dithered=zwrite)


# ---------------------------------------------------------------- the clothes


# ---------------------------------------------------------------- hair, glasses, eye whites


def eye_highlights(x, color, alpha):
    """Combine the two iris highlights on their own UVs before lighting."""
    g = x.g
    lights = []
    for prop, name, uv in (('_overtex1', '_overcolor1', 'UV2'), ('_overtex2', '_overcolor2', 'UV3')):
        tex = Tex(x, prop, 'black', uv=uv)
        if tex.node is None:       # black: (0, 0, 0, 0), which the larger of the two never picks
            continue
        lights.append((g.v('SCALE', x.color(name, [1, 1, 1, 1], always=True), scale=tex.a),
                       g.f('MULTIPLY', tex.a, x.alpha_of(name, [1, 1, 1, 1]))))
    shine = x.value('_isHighLight', 0.0)
    if lights and shine:
        rgb, a = lights[0]
        for other_rgb, other_a in lights[1:]:
            rgb, a = g.v('MAXIMUM', rgb, other_rgb), g.f('MAXIMUM', a, other_a)
        shine = g.f('MULTIPLY', a, shine)
        color = g.lerp(color, rgb, shine)
        alpha = g.f('MAXIMUM', alpha, shine)
    else:
        shine = 0.0
    return color, alpha, shine


# ---------------------------------------------------------------- maps and plain colours


