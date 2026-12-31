"""xukmi's KKShadersPlus in the scenario's "original" mode: xukmi/MainItemPlus, xukmi/MainItemAlphaPlus and
xukmi/SkinPlus* computed as their source does (github.com/xukmi/KKShadersPlus, Shaders/Item and Shaders/Skin),
in Blender's linear space like CharaStudio's linear renderer.

Besides the material they read Studio's shading settings, saved with each scene and exported as escena.json
"sombreado" (Studio Motion 1.6.1+):
- _ambientshadowG: ambient shadow colour, alpha = 1 - its depth. It decides how dark the shadow tint of each
  colour is, and it is the least light an item takes;
- _LineColorG and _linewidthG: the drawn lines of the detail and line masks;
- _RampG: the ramp texture, which turns N.L into the mix between the colour and its shadow tint.
and the main directional light (_LightColor0, _WorldSpaceLightPos0): the brightest directional light whose
culling mask takes the object's layer. With it off both are 0: N.L is 0 everywhere and only
max(_CustomAmbient, ambient shadow colour) lights the item. MainItemPlus also uses up to four vertex
lights. Dedicated toon receivers sample the visible fraction of the selected directional light.

Checked in CharaStudio (2026-12-05) with a sphere and xukmi/MainItemAlphaPlus, light off and on, against
these formulas: mean error 0.001-0.002 of the linear colour once _ambientshadowG is known.
"""
import math

import bpy

from .studio_scenery import UV_SETS, Nodes, arrange, linear_color, tagged

ITEM = ('xukmi/MainItemPlus', 'xukmi/MainItemAlphaPlus')
SKIN = ('xukmi/SkinPlus',)
# the game's own skin shader (game_shaders)
VANILLA_SKIN = ('Shader Forge/main_skin',)
# Koikatsu's own item shaders, which xukmi's MainItemPlus extends (game_shaders). Their
# _add and _alpha variants keep the simpler drawing of escenario.MaterialBuilder.toon.
KOIKATSU_ITEM = ('Shader Forge/main_item',)
# Studio's transparency slider swaps main_item_studio for this one (abdata/studio/mat/00.unity3d)
STUDIO_ALPHA = 'Shader Forge/main_item_studio_alpha'
# xukmi's ports of Koikatsu's clothing shaders (main_alpha, main_opaque), on KKPItemFrag.cginc: grass, leaves
CLOTHES = ('xukmi/MainAlphaPlus', 'xukmi/MainOpaquePlus')
# Koikatsu's skin shaders: xukmi's SkinPlus* and the game's own, which share GetDiffuse (skin_diffuse)
SKIN_SHADERS = SKIN + ('Shader Forge/main_skin', 'Koikano/main_skin')
# the kinds whose ForwardBase has VERTEXLIGHT_ON: Unity's point lights reach them as vertex lights
# (no xukmi or Koikatsu character shader has a ForwardAdd pass; the game's own ones ignore point lights)
VERTEX_LIT = ('xukmi_item', 'xukmi_skin')
SHADE_GROUP = 'KK · xukmi sombra'
RAMP_GROUP = 'KK · xukmi rampa'
LIGHT_GROUP = 'KK · xukmi luz'
POINT_GROUP = 'KK · xukmi punto #%d'   # one per Unity point/spot light, with the light's export index
SETTINGS_GROUP = 'KK · xukmi sombreado'
FALLBACK_RAMP = 'KK · plain ramp'
# Exports before Studio Motion 1.6.1 carry no "sombreado": the values the user's Studio had on 2026-12-05
# (gray ambient shadow of depth 0.26).
FALLBACK_SETTINGS = {'_ambientshadowG': [0.502, 0.502, 0.502, 0.74], '_LineColorG': [0.5, 0.5, 0.5, 0.0],
                     '_linewidthG': 0.307, '_RampG': -1}


def kind(shader):
    if shader.startswith(ITEM):
        return 'xukmi_item'
    if shader.startswith(SKIN):
        return 'xukmi_skin'
    if shader in VANILLA_SKIN:
        return 'koikatsu_skin'
    if shader.startswith(CLOTHES):
        return 'xukmi_clothes'
    if shader.startswith(KOIKATSU_ITEM) and (not shader.endswith(('_add', '_alpha')) or shader == STUDIO_ALPHA):
        return 'koikatsu_item'
    from . import scenery_koikatsu   # the game's clothing, hair, glasses, eye white, StandardMDK, colour
    return scenery_koikatsu.kind(shader)


def is_skin(shader):
    return shader.startswith(SKIN_SHADERS)


# ---------------------------------------------------------------- the shaders' own colour maths

def unity_hue(rgb):
    """The fully saturated colour of rgb's hue, with the branches of the shaders' RGB to HSV (a grey gives
    hue 0: red)."""
    r, g, b = rgb
    p = (g, b, 0.0, -1 / 3) if g >= b else (b, g, -1.0, 2 / 3)
    q = (r, p[1], p[2], p[0]) if r >= p[0] else (p[0], p[1], p[3], r)
    d = q[0] - min(q[3], q[1])
    h = abs(q[2] + (q[3] - q[1]) / (6 * d + 1e-10))
    out = []
    for offset in (0.0, -1 / 3, 1 / 3):
        x = (h + offset) % 1.0
        out.append(min(max(abs(1 - 2 * x) * 3 - 1, 0.0), 1.0))
    return out


def settings(data):
    """Studio's shading globals as the shaders see them (the exporter reads them with GetGlobalVector)."""
    out = dict(FALLBACK_SETTINGS)
    out.update({k: v for k, v in (data.get('sombreado') or {}).items() if not isinstance(v, dict)})
    amb = out['_ambientshadowG']
    w = amb[3]
    if w > 0:   # ambientShadowAdjust > 0.5
        depth = [1 - (1 - w) * (1 - c) for c in amb[:3]]
    else:
        depth = [(w + 1) * c for c in amb[:3]]
    out['profundidad'] = [min(max(c, 0.0), 1.0) for c in depth]
    out['rim'] = [c * 0.4 + 0.3 for c in unity_hue(amb[:3])]   # AmbientShadowAdjust()
    return out


# ---------------------------------------------------------------- node helpers

class Graph(Nodes):
    """Nodes plus vector maths (3 components); values or sockets everywhere."""

    def _set(self, socket, value):
        if hasattr(value, 'is_output'):
            self.l.new(value, socket)
        elif socket.type == 'VECTOR':
            socket.default_value = (value,) * 3 if isinstance(value, (int, float)) else tuple(value)[:3]
        elif socket.type == 'RGBA':
            value = (value,) * 3 if isinstance(value, (int, float)) else tuple(value)[:3]
            socket.default_value = value + (1.0,)
        else:
            socket.default_value = value

    def v(self, op, a, b=None, c=None, scale=None):
        node = self.n.new('ShaderNodeVectorMath')
        node.operation = op
        for socket, value in zip(node.inputs, (a, b, c)):
            if value is not None:
                self._set(socket, value)
        if scale is not None:
            self._set(node.inputs['Scale'], scale)
        return node.outputs['Value'] if op in ('DOT_PRODUCT', 'LENGTH', 'DISTANCE') else node.outputs['Vector']

    def add(self, a, b):
        return self.v('ADD', a, b)

    def sub(self, a, b):
        return self.v('SUBTRACT', a, b)

    def mul(self, a, b):
        return self.v('MULTIPLY', a, b)

    def mad(self, a, b, c):
        return self.v('MULTIPLY_ADD', a, b, c)

    def lerp(self, a, b, t):
        """a + (b - a) * t, t a number, a float socket or a vector."""
        return self.mad(self.sub(b, a), t, a)

    def clamp(self, a, lo=0.0, hi=1.0):
        return self.v('MINIMUM', self.v('MAXIMUM', a, lo), hi)

    def f(self, op, a, b=0.0, c=None, clamp=False):
        return self.math(op, a, b, c, clamp)

    def flerp(self, a, b, t):
        return self.f('MULTIPLY_ADD', self.f('SUBTRACT', b, a), t, a)

    def sep(self, vector):
        node = self.n.new('ShaderNodeSeparateXYZ')
        self._set(node.inputs[0], vector)
        return node.outputs[0], node.outputs[1], node.outputs[2]

    def rgb(self, value, name=None):
        node = self.n.new('ShaderNodeRGB')
        node.outputs[0].default_value = tuple(value[:3]) + (1.0,)
        if name:
            node.name = node.label = name
        return node.outputs[0]


def shade_group(tinted=False, factor=1.8):
    """ShadeAdjust(Item) + the overlay with the ambient shadow: S, the colour's shadow tint.
    shade = lerp(1, hue of Color, K * saturation) = 1 - K (max - c) / max;  S = overlay(shade, depth) with the
    shaders' 0.9/1.8 factors. K is 0.5 for items (Color = diffuse * _ShadowColor), 0.66 for skin.
    tinted: Koikatsu's main_item_studio, which takes the hue of the diffuse alone and multiplies the shade by
    its input Tinte (_ShadowColor) before the overlay. factor: 1.6 in Koikatsu's main_opaque_low (its overlay
    0.8/1.6, over 0.625)."""
    name = SHADE_GROUP + (' (tinte)' if tinted else '') + ('' if factor == 1.8 else ' (%g)' % factor)
    group = bpy.data.node_groups.get(name)
    if group is not None:
        return group
    group = bpy.data.node_groups.new(name, 'ShaderNodeTree')
    sockets = [('Color', 'NodeSocketVector', None), ('K', 'NodeSocketFloat', 0.5), ('Profundidad', 'NodeSocketVector', None)]
    if tinted:
        sockets.append(('Tinte', 'NodeSocketVector', (1.0, 1.0, 1.0)))
    for name, kind_, default in sockets:
        socket = group.interface.new_socket(name, in_out='INPUT', socket_type=kind_)
        if default is not None:
            socket.default_value = default
    group.interface.new_socket('S', in_out='OUTPUT', socket_type='NodeSocketVector')
    g = Graph(group)
    gin, gout = g.n.new('NodeGroupInput'), g.n.new('NodeGroupOutput')
    color, k, depth = gin.outputs['Color'], gin.outputs['K'], gin.outputs['Profundidad']
    x, y, z = g.sep(color)
    top = g.f('MAXIMUM', g.f('MAXIMUM', x, y), z)
    ratio = g.v('DIVIDE', g.sub(top, color), g.f('ADD', top, 1e-10))
    shade = g.sub(1.0, g.v('SCALE', ratio, scale=k))
    if tinted:
        shade = g.mul(shade, gin.outputs['Tinte'])
    high = g.sub(1.0, g.mul(g.mad(shade, -factor, 2.0), g.sub(1.0, depth)))
    low = g.mul(g.v('SCALE', shade, scale=factor), depth)
    # 1 where shade > 1 / factor (0.5556; shade is in [0, 1])
    above = g.v('CEIL', g.sub(shade, 0.555555582 if factor == 1.8 else 1.0 / factor))
    g.l.new(g.clamp(g.mad(above, g.sub(high, low), low)), gout.inputs['S'])
    arrange(group)
    return group


def ramp_group(builder, info):
    """Studio's ramp of this scenario: Rampa = tex2D(_RampG, (u, u)), u clamped as the texture's Clamp wrap."""
    name = tagged(RAMP_GROUP, builder.tag)
    group = bpy.data.node_groups.get(name)
    if group is not None:
        return group
    group = bpy.data.node_groups.new(name, 'ShaderNodeTree')
    group.interface.new_socket('U', in_out='INPUT', socket_type='NodeSocketFloat')
    group.interface.new_socket('Rampa', in_out='OUTPUT', socket_type='NodeSocketFloat')
    g = Graph(group)
    gin, gout = g.n.new('NodeGroupInput'), g.n.new('NodeGroupOutput')
    image = g.n.new('ShaderNodeTexImage')
    index = info.get('_RampG', -1)
    if isinstance(index, int) and index >= 0:
        image.image = builder.image(index)
    else:
        ramp = bpy.data.images.get(FALLBACK_RAMP)
        if ramp is None:        # light and shadow, bright to dark, with a soft step between them
            ramp = bpy.data.images.new(FALLBACK_RAMP, 64, 1, float_buffer=True, is_data=True)
            ramp.pixels[:] = [v for i in range(64) for v in (*[min(max((60.5 - i) / 5, 0.0), 1.0)] * 3, 1.0)]
            ramp.pack()
        image.image = ramp
    image.extension = 'EXTEND'
    image.interpolation = 'Linear'
    image.label = '_RampG'
    # rampUV = u * _RampG_ST.xy + _RampG_ST.zw (Studio leaves it at (1, 1, 0, 0))
    st = info.get('_RampG_ST') or [1.0, 1.0, 0.0, 0.0]
    # The bundled legacy fallback is stored bright-to-dark. Studio's own
    # exported textures and their tiling must always be sampled unmodified.
    if not isinstance(index, int) or index < 0:
        st = [-st[0], st[1], 1.0 - st[2], st[3]]
    uv = g.n.new('ShaderNodeCombineXYZ')
    g._set(uv.inputs[0], g.f('MULTIPLY_ADD', gin.outputs['U'], st[0], st[2]))
    g._set(uv.inputs[1], g.f('MULTIPLY_ADD', gin.outputs['U'], st[1], st[3]))
    g.l.new(uv.outputs[0], image.inputs[0])
    rgb = g.n.new('ShaderNodeSeparateColor'); g.l.new(image.outputs['Color'], rgb.inputs[0])
    g.l.new(rgb.outputs[0], gout.inputs['Rampa'])
    arrange(group)
    return group


def settings_group(builder, info):
    """The scenario's Studio shading settings as one group, to change them in one place."""
    name = tagged(SETTINGS_GROUP, builder.tag)
    group = bpy.data.node_groups.get(name)
    if group is not None:
        return group
    group = bpy.data.node_groups.new(name, 'ShaderNodeTree')
    amb = info['_ambientshadowG']
    line = info['_LineColorG']
    outputs = (('Ambiente', 'NodeSocketVector', amb[:3]),
               ('Profundidad', 'NodeSocketVector', info['profundidad']),
               ('Rim', 'NodeSocketVector', info['rim']),
               ('Línea', 'NodeSocketVector', line[:3]),
               ('Línea alfa', 'NodeSocketFloat', line[3]),
               ('Grosor de línea', 'NodeSocketFloat', info['_linewidthG']))
    for label, kind_, _ in outputs:
        group.interface.new_socket(label, in_out='OUTPUT', socket_type=kind_)
    g = Graph(group)
    gout = g.n.new('NodeGroupOutput')
    for label, kind_, value in outputs:
        if kind_ == 'NodeSocketVector':
            node = g.n.new('ShaderNodeCombineXYZ')
            for i in range(3):
                node.inputs[i].default_value = value[i]
        else:
            node = g.n.new('ShaderNodeValue')
            node.outputs[0].default_value = value
        node.label = label
        g.l.new(node.outputs[0], gout.inputs[label])
    group['kk_sombreado'] = repr({k: v for k, v in info.items()})
    arrange(group)
    return group


def _light_group_name(tag, index):
    label = LIGHT_GROUP if index is None else f'{LIGHT_GROUP} #{index}'
    return tagged(label, tag)


def light_group(tag, index=None):
    """_WorldSpaceLightPos0 (direction towards the main light, Blender world) and _LightColor0 (linear),
    both 0 while the light is off. bind_light() drives them from the Blender sun."""
    name = _light_group_name(tag, index)
    group = bpy.data.node_groups.get(name)
    if group is not None:
        return group
    group = bpy.data.node_groups.new(name, 'ShaderNodeTree')
    group.interface.new_socket('L', in_out='OUTPUT', socket_type='NodeSocketVector')
    group.interface.new_socket('Color', in_out='OUTPUT', socket_type='NodeSocketVector')
    group.interface.new_socket('Activa', in_out='OUTPUT', socket_type='NodeSocketFloat')
    g = Graph(group)
    gout = g.n.new('NodeGroupOutput')
    direction = g.n.new('ShaderNodeCombineXYZ'); direction.name = direction.label = 'L'
    color = g.n.new('ShaderNodeCombineXYZ'); color.name = color.label = 'Color'
    on = g.n.new('ShaderNodeValue'); on.name = on.label = 'Activa'
    on.outputs[0].default_value = 0.0
    g.l.new(direction.outputs[0], gout.inputs['L'])
    g.l.new(color.outputs[0], gout.inputs['Color'])
    g.l.new(on.outputs[0], gout.inputs['Activa'])
    arrange(group)
    return group


def _driver(socket, expression, variables):
    fcurve = socket.driver_add('default_value')
    driver = fcurve.driver
    driver.type = 'SCRIPTED'
    for name, setup in variables:
        var = driver.variables.new()
        var.name = name
        setup(var)
    driver.expression = expression
    return fcurve


def bind_light(tag, obj, index=None):
    """Drives the light group from the selected sun: its +Z axis (towards the light), colour * energy / pi
    (= Unity's _LightColor0, see studio_scenery.light_values) and whether it renders."""
    group = bpy.data.node_groups.get(_light_group_name(tag, index))
    if group is None or obj is None:
        return
    nodes = group.nodes

    def rotation(component):
        def setup(var):
            var.type = 'TRANSFORMS'
            target = var.targets[0]
            target.id = obj
            target.transform_type = 'ROT_' + component
            target.rotation_mode = 'QUATERNION'
            target.transform_space = 'WORLD_SPACE'
        return setup

    def prop(id_type, idblock, path):
        def setup(var):
            var.type = 'SINGLE_PROP'
            target = var.targets[0]
            target.id_type = id_type
            target.id = idblock
            target.data_path = path
        return setup

    hidden = ('h', prop('OBJECT', obj, 'hide_render'))
    quat = [('w', rotation('W')), ('x', rotation('X')), ('y', rotation('Y')), ('z', rotation('Z'))]
    axis = nodes['L'].inputs
    _driver(axis[0], '2*(x*z+w*y)*(1-h)', quat + [hidden])
    _driver(axis[1], '2*(y*z-w*x)*(1-h)', quat + [hidden])
    _driver(axis[2], '(1-2*(x*x+y*y))*(1-h)', quat + [hidden])
    color = nodes['Color'].inputs
    for i in range(3):
        _driver(color[i], 'c*e*0.318309886*(1-h)',
                [('c', prop('LIGHT', obj.data, f'color[{i}]')), ('e', prop('LIGHT', obj.data, 'energy')), hidden])
    _driver(nodes['Activa'].outputs[0], '1-h', [hidden])


def point_group(builder, index):
    """One Unity point or spot light as xukmi's vertex lights see it: P its position (Blender world), C
    unity_LightColor (colour * intensity, as _LightColor0), A unity_4LightAtten0 = 25 / range^2, E 1 while it
    renders. Starts at the exported values; bind_points() drives it from the Blender light."""
    name = tagged(POINT_GROUP % index, builder.tag)
    group = bpy.data.node_groups.get(name)
    if group is not None:
        return group
    from .studio_scenery import unity_light_color, unity_world
    info = builder.data['luces'][index]
    group = bpy.data.node_groups.new(name, 'ShaderNodeTree')
    for label, kind_ in (('P', 'NodeSocketVector'), ('C', 'NodeSocketVector'), ('A', 'NodeSocketFloat'),
                         ('E', 'NodeSocketFloat')):
        group.interface.new_socket(label, in_out='OUTPUT', socket_type=kind_)
    g = Graph(group)
    gout = g.n.new('NodeGroupOutput')
    position = list(unity_world(info['mundo']).to_translation())
    color = unity_light_color(info, builder.data.get('luces_intensidad_lineal', False))
    for label, value in (('P', position), ('C', color)):
        node = g.n.new('ShaderNodeCombineXYZ'); node.name = node.label = label
        for i in range(3):
            node.inputs[i].default_value = value[i]
        g.l.new(node.outputs[0], gout.inputs[label])
    for label, value in (('A', 25.0 / max(info.get('alcance', 10.0), 1e-3) ** 2), ('E', 1.0 if info.get('activa', True) else 0.0)):
        node = g.n.new('ShaderNodeValue'); node.name = node.label = label
        node.outputs[0].default_value = value
        g.l.new(node.outputs[0], gout.inputs[label])
    arrange(group)
    return group


def bind_points(tag, lights_by_index):
    """Drives each point group from its Blender light: world location, colour * energy brought back to
    Unity's (studio_scenery.light_values: energy = 4 pi^2 d0^2 peak / (1 + 25 d0^2 / range^2)), 25 / range^2 and
    whether it renders."""
    for index, obj in lights_by_index.items():
        group = bpy.data.node_groups.get(tagged(POINT_GROUP % index, tag))
        if group is None or obj is None or obj.type != 'LIGHT':
            continue
        nodes = group.nodes

        def location(axis):
            def setup(var):
                var.type = 'TRANSFORMS'
                target = var.targets[0]
                target.id = obj
                target.transform_type = 'LOC_' + axis
                target.transform_space = 'WORLD_SPACE'
            return setup

        def prop(id_type, idblock, path):
            def setup(var):
                var.type = 'SINGLE_PROP'
                target = var.targets[0]
                target.id_type = id_type
                target.id = idblock
                target.data_path = path
            return setup

        hidden = ('h', prop('OBJECT', obj, 'hide_render'))
        for i, axis in enumerate('XYZ'):
            _driver(nodes['P'].inputs[i], 'p', [('p', location(axis))])
        common = [('e', prop('LIGHT', obj.data, 'energy')), ('d', prop('LIGHT', obj.data, '["kk_d0"]')),
                  ('r', prop('LIGHT', obj.data, 'cutoff_distance')), hidden]
        for i in range(3):
            _driver(nodes['C'].inputs[i], 'c*e*(1+25*d*d/max(1e-6,r*r))/(39.4784176*d*d)*(1-h)',
                    [('c', prop('LIGHT', obj.data, f'color[{i}]'))] + common)
        _driver(nodes['A'].outputs[0], '25/max(1e-6,r*r)', [('r', prop('LIGHT', obj.data, 'cutoff_distance'))])
        _driver(nodes['E'].outputs[0], '1-h', [hidden])


def vertex_light_indices(data, obj_info, limit=4, active=None):
    """Unity's vertex lights for an object: the point and spot lights whose culling mask has its layer, at most
    4, the brightest at its position first (Timeline may switch off ones on later, so they count after the on
    ones). Spot lights are vertex lights without their cone."""
    from .studio_scenery import unity_world
    layer = int(obj_info.get('capa', 0))
    where = unity_world(obj_info['mundo']).to_translation()
    found = []
    for index, info in enumerate(data.get('luces', [])):
        if active is not None and index not in active:
            continue
        if info.get('tipo') not in ('Point', 'Spot'):
            continue
        if not ((info.get('mascara', -1) & 0xFFFFFFFF) >> layer) & 1:
            continue
        reach = max(info.get('alcance', 10.0), 1e-3)
        dist2 = (unity_world(info['mundo']).to_translation() - where).length_squared
        power = info.get('intensidad', 1.0) * max(info.get('color', [1, 1, 1])[:3]) / (1 + 25 * dist2 / reach ** 2)
        found.append((not info.get('activa', True), -power, index))
    return tuple(sorted(index for _, _, index in sorted(found)[:limit]))


def main_light(data, indices=None):
    """Index of the directional light the xukmi shaders take as _LightColor0 (the brightest; Timeline may
    switch it on later, so off ones count too), or None."""
    best, power = None, None
    for index, info in enumerate(data.get('luces', [])):
        if indices is not None and index not in indices:
            continue
        if info.get('tipo') != 'Directional' or info.get('modo') == 'ForceVertex':
            continue
        p = (bool(info.get('activa', True)), info.get('intensidad', 1.0) * max(info.get('color', [1, 1, 1])[:3]))
        if power is None or p > power:
            best, power = index, p
    return best


# ---------------------------------------------------------------- materials

class MaterialInputs:
    """Texture and colour inputs shared by the Studio and physical shaders."""

    def __init__(self, builder, tree, info, g):
        self.builder, self.tree, self.info, self.g = builder, tree, info, g
        self.colors, self.values = info['colores'], info['valores']

    def value(self, name, default):
        return self.values.get(name, default)

    def color(self, name, default, always=False):
        """Linear colour as a socket (an "kk:<name>" RGB node when Timeline animates it) or a tuple."""
        rgba = self.colors.get(name, default)
        value = linear_color(rgba)[:3] + [1.0]
        node = self.builder.color_node(self.tree, self.info, name, value, always=always)
        return node if hasattr(node, 'is_output') else tuple(value[:3])

    def alpha_of(self, name, default):
        return self.colors.get(name, default)[3]

    def texture(self, prop):
        return self.builder.texture(self.tree, self.info, prop)

    def channels(self, node, alpha=True):
        """r, g, b (and a) of a texture node."""
        sep = self.g.n.new('ShaderNodeSeparateColor')
        self.g.l.new(node.outputs['Color'], sep.inputs[0])
        out = [sep.outputs[0], sep.outputs[1], sep.outputs[2]]
        return out + [node.outputs['Alpha']] if alpha else out


class Inputs(MaterialInputs):
    """What every xukmi graph starts from: geometry, the light, Studio's settings and the material's
    values (linear colours; [Gamma] properties are converted by Unity's linear renderer)."""

    def __init__(self, builder, material, info, g):
        super().__init__(builder, material.node_tree, info, g)
        self.material = material
        tree = self.tree
        self.settings = settings(builder.data)
        geo = g.n.new('ShaderNodeNewGeometry')
        normal = geo.outputs['Normal']
        bump = builder.texture(tree, info, '_NormalMap')
        if bump:
            node = g.n.new('ShaderNodeNormalMap'); node.uv_map = 'UVMap'
            node.inputs['Strength'].default_value = self.value('_NormalMapScale', 1.0)
            g.l.new(bump.outputs['Color'], node.inputs['Color'])
            normal = node.outputs[0]
        # Unity does not turn the normal of a back face towards the camera (VFACE is unused)
        flip = g.f('MULTIPLY_ADD', geo.outputs['Backfacing'], -2.0, 1.0)
        self.normal = g.v('SCALE', normal, scale=flip)
        self.view = geo.outputs['Incoming']
        self.face_view = g.v('SCALE', self.view, scale=flip)   # faceDir == 1 ? viewDir : -viewDir
        group = g.n.new('ShaderNodeGroup')
        group.node_tree = settings_group(builder, self.settings)
        group.label = 'Sombreado de Studio'
        self.amb, self.depth, self.rim_tint = group.outputs['Ambiente'], group.outputs['Profundidad'], group.outputs['Rim']
        self.line, self.line_alpha = group.outputs['Línea'], group.outputs['Línea alfa']
        self.line_width = group.outputs['Grosor de línea']
        lit = builder.xukmi_light   # does the main light reach this object's layer?
        if lit:
            light = g.n.new('ShaderNodeGroup'); light.node_tree = light_group(builder.tag, builder.sun_index); light.label = 'Main light'
            self.L, self.light_color, self.light_on = light.outputs['L'], light.outputs['Color'], light.outputs['Activa']
        else:
            self.L, self.light_color, self.light_on = (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), 0.0
        self.ramp_tree = ramp_group(builder, self.settings)
        # Unity's 4 "vertex lights" (VERTEXLIGHT_ON) that reach this object, which xukmi lights per pixel
        self.points = []
        for index in getattr(builder, 'xukmi_points', None) or []:
            node = g.n.new('ShaderNodeGroup')
            node.node_tree = point_group(builder, index)
            node.label = 'Point light %d' % index
            self.points.append({k: node.outputs[k] for k in ('P', 'C', 'A', 'E')})

    def shadow_factor(self, plus=False, lamp=None, towards=None, on=None, channel=0):
        """The light's *projected* shadow as a factor (None without a shadow): Unity's attenuation, 1 - strength
        in full shadow. The sampler is linked only to objects lit by their own shader graphs. xukmi's Plus
        shaders (MainItemPlus, SkinPlus) take saturate(2 atten - 1): twice the contrast, black
        in full shadow from a strength of 0.5 on.
        An object with more than one sun with shadows (builder.shadow_channels) has a sampler for each, red,
        green and blue: channel says whose shadow this is. lamp, towards, on: a light that is not the main one."""
        if lamp is None:
            lamp, towards, on = self.builder.shadow_source, self.L, self.light_on
        if lamp is None:
            return None
        g = self.g
        lambert = g.n.new('ShaderNodeBsdfDiffuse')
        lambert.inputs['Color'].default_value = (1, 1, 1, 1)
        g._set(lambert.inputs['Normal'], towards)
        measure = g.n.new('ShaderNodeShaderToRGB')
        measure.label = 'Sombra proyectada'
        g._set(measure.inputs[0], lambert.outputs[0])
        seen = measure.outputs[0]
        if self.builder.shadow_channels:
            split = g.n.new('ShaderNodeSeparateColor')
            g._set(split.inputs[0], seen)
            seen = split.outputs[channel]
        amount = g.f('MULTIPLY', on, lamp.data['kk_fuerza_sombra'] * (2.0 if plus else 1.0))
        dark = g.f('MULTIPLY', amount, g.f('SUBTRACT', 1.0, seen, clamp=True), clamp=True)
        return g.f('SUBTRACT', 1.0, dark)

    def shadow(self, ramp, plus=False):
        """Apply the light's projected shadow (shadow_factor) to the ramp, before tint and emission."""
        factor = self.shadow_factor(plus)
        return ramp if factor is None else self.g.f('MULTIPLY', ramp, factor)

    def ramp(self, u):
        """A new lookup of Studio's ramp at u."""
        node = self.g.n.new('ShaderNodeGroup')
        node.node_tree = self.ramp_tree
        node.label = 'Rampa de Studio'
        self.g._set(node.inputs['U'], u)
        return node.outputs['Rampa']

    def max_channel(self, vector):
        r, gg, b = self.g.sep(vector)
        return self.g.f('MAXIMUM', self.g.f('MAXIMUM', r, gg), b)

    def vertex_lights(self):
        """KKPVertexLights of Vanilla Plus 1.7.2 (VERTEXLIGHT_ON), per light i at P_i:
        dir = normalize(P - pos), atten = (1 - _DisablePointLights) / (1 + A |P - pos|^2) (A = 25 / range^2),
        lighting = (N.dir) atten. rgb = saturate(sum lighting C), a = sum saturate(max channel of lighting C),
        ramp = _RampG(a); with _UseRampForLights the rgb is max(0, sum saturate(_RampG(saturate(N.dir)) *
        smoothstep(0.04, 0.041, atten)) C) instead. None without point lights."""
        if not self.points:
            return None
        g = self.g
        geo = g.n.new('ShaderNodeNewGeometry')
        position = geo.outputs['Position']
        keep = 1.0 - self.value('_DisablePointLights', 0.0)
        use_ramp = self.value('_UseRampForLights', 1.0) != 0
        lights, total, weight, ramped = [], None, None, None
        for light in self.points:
            offset = g.sub(light['P'], position)
            dist2 = g.f('MAXIMUM', g.v('DOT_PRODUCT', offset, offset), 1e-4)
            direction = g.v('NORMALIZE', offset)
            atten = g.f('DIVIDE', keep, g.f('MULTIPLY_ADD', light['A'], dist2, 1.0))
            facing = g.v('DOT_PRODUCT', self.normal, direction)
            lighting = g.f('MULTIPLY', facing, atten)
            colored = g.v('SCALE', light['C'], scale=lighting)
            total = colored if total is None else g.add(total, colored)
            part = g.f('MAXIMUM', self.max_channel(colored), 0.0, clamp=True)
            weight = part if weight is None else g.f('ADD', weight, part)
            if use_ramp:
                t = g.f('MULTIPLY', g.f('SUBTRACT', atten, 0.04), 999.998, clamp=True)
                smooth = g.f('MULTIPLY', g.f('MULTIPLY', t, t), g.f('MULTIPLY_ADD', t, -2.0, 3.0))
                lit = g.f('MULTIPLY', smooth, self.ramp(g.f('MAXIMUM', facing, 0.0, clamp=True)), clamp=True)
                part_rgb = g.v('SCALE', light['C'], scale=lit)
                ramped = part_rgb if ramped is None else g.add(ramped, part_rgb)
            lights.append({'dir': direction, 'val': g.f('MAXIMUM', lighting, 0.0, clamp=True), 'C': light['C'],
                           'E': light['E']})
        rgb = g.v('MAXIMUM', ramped, 0.0) if use_ramp else g.clamp(total)
        return {'rgb': rgb, 'a': weight, 'ramp': self.ramp(weight), 'lights': lights}

    def vertex_another_ramp(self, vl, nh):
        """The _AnotherRamp coordinate with point lights: max(N.H, max_i N.(normalize(V + dir_i) *
        saturate(max channel of C_i)), 0)."""
        g = self.g
        best = nh
        for light in vl['lights']:
            h = g.v('NORMALIZE', g.add(self.view, light['dir']))
            strength = g.f('MAXIMUM', self.max_channel(light['C']), 0.0, clamp=True)
            best = g.f('MAXIMUM', best, g.f('MULTIPLY', g.v('DOT_PRODUCT', h, self.normal), strength))
        return g.f('MAXIMUM', best, 0.0)

    def vertex_specular(self, vl, power, capped=True):
        """GetVertexSpecularDiffuse: sum_i colour_i * saturate(pow(N.H_i, 256 p) p a) * val_i * E_i
        times min(sum_i pow(N.H_i, 256) val_i E_i, 1); colour_i = a C_i with _UseLightColorSpecular, else
        val_i * _SpecularColor.rgb * a (a = _SpecularColor.a; _UseRampForSpecular looks the power up in _RampG).
        SkinPlus adds the sum alone (capped False: no min(..., 1) factor)."""
        g = self.g
        spec_a = self.alpha_of('_SpecularColor', [1, 1, 1, 1])
        light_color = self.value('_UseLightColorSpecular', 1.0) != 0
        use_ramp = self.value('_UseRampForSpecular', 0.0) != 0
        colors, mesh = None, None
        for light in vl['lights']:
            h = g.v('NORMALIZE', g.add(self.view, light['dir']))
            nh = g.f('MAXIMUM', g.v('DOT_PRODUCT', h, self.normal), 0.0)
            strength = g.f('MULTIPLY', g.f('MULTIPLY', g.f('POWER', nh, g.f('MULTIPLY', power, 256.0)), power),
                           spec_a, clamp=True)
            if use_ramp:
                strength = self.ramp(strength)
            if light_color:
                color = g.v('SCALE', light['C'], scale=spec_a)
            else:
                color = g.v('SCALE', self.color('_SpecularColor', [1, 1, 1, 1]), scale=g.f('MULTIPLY', light['val'], spec_a))
            weight = g.f('MULTIPLY', light['val'], light['E'])
            part = g.v('SCALE', color, scale=g.f('MULTIPLY', strength, weight))
            colors = part if colors is None else g.add(colors, part)
            m = g.f('MULTIPLY', g.f('POWER', nh, 256.0), weight)
            mesh = m if mesh is None else g.f('ADD', mesh, m)
        return g.v('SCALE', colors, scale=g.f('MINIMUM', mesh, 1.0)) if capped else colors

    def half_vector_nh(self):
        """max(N.H, 0), H = normalize(V + L); 0 with the light off (Unity: normalize(0) is NaN there and
        max(NaN, 0) is 0)."""
        g = self.g
        h = g.v('NORMALIZE', g.add(self.view, self.L))
        nh = g.f('MAXIMUM', g.v('DOT_PRODUCT', self.normal, h), 0.0)
        return g.f('MULTIPLY', nh, self.light_on)

    def emission(self, final):
        """GetEmission (Vanilla Plus 1.7.2): glow = _EmissionColor * _EmissionIntensity *
        mask.rgb, w = mask.a * _EmissionColor.a. _EmissionMaskMode 0: final * (1 - w (1 - _EmissionKeepCol))
        + glow w (a lerp by default, added when KeepCol is 1); mode 1: final * (1 + glow w). Nothing without an
        _EmissionMask (its default is black with alpha 0)."""
        mask = self.texture('_EmissionMask')
        if not mask:
            return final
        g = self.g
        r, gg, b, a = self.channels(mask)
        glow = g.mul(g.v('SCALE', self.color('_EmissionColor', [1, 1, 1, 1]), scale=self.value('_EmissionIntensity', 1.0)),
                     mask.outputs['Color'])
        weight = g.f('MULTIPLY', a, self.alpha_of('_EmissionColor', [1, 1, 1, 1]))
        mode = min(max(self.value('_EmissionMaskMode', 0.0), 0.0), 1.0)
        keep = self.value('_EmissionKeepCol', 0.0)
        glow_w = g.v('SCALE', glow, scale=weight)
        mixed = g.lerp(final, glow, weight) if keep == 0 else \
            g.add(g.v('SCALE', final, scale=g.f('MULTIPLY_ADD', weight, keep - 1.0, 1.0)), glow_w)
        if mode == 0:
            return mixed
        multiplied = g.mad(final, glow_w, final)
        return multiplied if mode == 1 else g.lerp(mixed, multiplied, mode)

    def saturation(self, color):
        amount = self.value('_Saturation', 1.)
        if amount == 1.:
            return color
        grey = self.g.v('DOT_PRODUCT', color, (.2126, .7152, .0722))
        return self.g.lerp(grey, color, amount)

    def rim_mask(self, weight, attenuation):
        mode = self.value('_rimReflectMode', 0.)
        if not mode or attenuation is None:
            return weight
        g = self.g
        mask = attenuation if mode > 0 else g.f('SUBTRACT', 1., attenuation)
        return g.f('MULTIPLY', weight, g.f('MULTIPLY_ADD', mask, abs(mode), 1.-abs(mode)))

    def kkp_rim(self, diffuse_or_final, as_diffuse, attenuation=None, base=None):
        """Vanilla Plus' rim mixes the tint into the original diffuse before
        blending that colour with the shaded surface. The latter mix carries
        the Fresnel alpha too. Dropping the diffuse term darkens white cloth."""
        use = self.value('_UseKKPRim', 0.0)
        rim_alpha = self.alpha_of('_KKPRimColor', [1, 1, 1, 1]) if use else 0.
        if as_diffuse:
            self.rim_base = diffuse_or_final if base is None else base
        else:
            diffuse_or_final = self.saturation(diffuse_or_final)
        part = self.value('_KKPRimAsDiffuse', 0.0) if as_diffuse else 1.0 - self.value('_KKPRimAsDiffuse', 0.0)
        if rim_alpha * part <= 0:
            return diffuse_or_final
        g = self.g
        view = self.face_view
        rx, ry = self.value('_KKPRimRotateX', 0.), self.value('_KKPRimRotateY', 0.)
        if rx or ry:
            # The shader's world-axis rotation, in Blender's (-X, -Z, Y) basis.
            sx, cx, sy, cy = math.sin(rx), math.cos(rx), math.sin(ry), math.cos(ry)
            rotated = g.n.new('ShaderNodeCombineXYZ')
            for i, row in enumerate(((cx, -sx, 0.), (sx*cy, cx*cy, sy), (-sx*sy, -cx*sy, cy))):
                g.l.new(g.v('DOT_PRODUCT', view, row), rotated.inputs[i])
            view = rotated.outputs[0]
        facing = g.v('DOT_PRODUCT', self.normal, view)
        fres = g.f('MULTIPLY', g.f('POWER', g.f('MAXIMUM', g.f('SUBTRACT', 1.0, facing), 0.0),
                                   self.value('_KKPRimSoft', 1.5)), self.value('_KKPRimIntensity', 0.75), clamp=True)
        color = self.saturation(g.lerp(self.rim_base, self.color('_KKPRimColor', [1, 1, 1, 1]), fres))
        weight = g.f('MULTIPLY', fres, rim_alpha * part)
        if as_diffuse and self.info['shader'].startswith(CLOTHES):
            # MainOpaquePlus and MainAlphaPlus blend into the diffuse
            # twice, first unmasked and then with the light-dependent mask.
            diffuse_or_final = g.lerp(diffuse_or_final, color, weight)
        return g.lerp(diffuse_or_final, color, self.rim_mask(weight, attenuation))


def shifted_detail_r(x, plain):
    """MainItemPlus's drawn highlight reads _DetailMask.r again at uv0 + (_SpeclarHeight - 1) * 0.8 * (T.V, B'.V),
    T Unity's vertex tangent and B' = normalize(cross(T, N)) (the vertex program's, without the tangent sign);
    neither turned on back faces. Unity's axes are left-handed and Blender's right-handed, so in Blender B' is
    cross(N, T). plain, the unshifted read, when _SpeclarHeight is 1."""
    amount = (x.value('_SpeclarHeight', 0.98) - 1.0) * 0.8
    if not amount:
        return plain
    g = x.g
    geo = g.n.new('ShaderNodeNewGeometry')
    flip = g.f('MULTIPLY_ADD', geo.outputs['Backfacing'], -2.0, 1.0)
    smooth = g.v('SCALE', geo.outputs['Normal'], scale=flip)
    node = g.n.new('ShaderNodeNormalMap')   # a pure X tangent-space direction: EEVEE's MikkTSpace tangent
    node.uv_map = 'UVMap'
    node.inputs['Color'].default_value = (1.0, 0.5, 0.5, 1.0)
    tangent = g.v('SCALE', node.outputs['Normal'], scale=flip)
    bitangent = g.v('NORMALIZE', g.v('CROSS_PRODUCT', smooth, tangent))
    shift = g.n.new('ShaderNodeCombineXYZ')
    g._set(shift.inputs[0], g.v('DOT_PRODUCT', tangent, x.view))
    g._set(shift.inputs[1], g.v('DOT_PRODUCT', bitangent, x.view))
    uv = g.n.new('ShaderNodeUVMap'); uv.uv_map = 'UVMap'
    shifted = x.builder.texture(x.tree, x.info, '_DetailMask', vector=g.mad(shift.outputs[0], amount, uv.outputs[0]))
    return x.channels(shifted, alpha=False)[0]


def item(builder, material, info):
    """xukmi/MainItem(Alpha)Plus, main pass (KKPItemFrag-like code in the .shader), without the liquid,
    the _Clock rotation of the line mask and the cube-map reflections of _UseKKMetal < 1."""
    tree = material.node_tree
    tree.nodes.clear()
    g = Graph(tree)
    x = Inputs(builder, material, info, g)
    alpha_shader = info['shader'].startswith('xukmi/MainItemAlphaPlus')

    main = x.texture('_MainTex')
    mask = x.texture('_ColorMask')
    # colour mask: red, green and blue pick _Color, _Color2, _Color3 over white (no mask: white)
    if mask:
        r, gg, b = x.channels(mask, alpha=False)
        tint = g.mad(r, g.sub(x.color('_Color', [1, 0, 0, 1], always=True), 1.0), 1.0)
        tint = g.lerp(tint, x.color('_Color2', [0.117, 0, 1, 1]), gg)
        tint = g.lerp(tint, x.color('_Color3', [0.5, 0.5, 0.5, 1]), b)
        diffuse = g.mul(main.outputs['Color'], tint) if main else tint
    else:
        diffuse = main.outputs['Color'] if main else (1.0, 1.0, 1.0)
    rim_base = diffuse   # the rim samples colour before the blue channel of the line mask
    line = x.texture('_LineMask')
    line_rgb = x.channels(line, alpha=False) if line else (0.0, 0.0, 0.0)
    if line:
        diffuse = g.v('SCALE', diffuse, scale=g.f('SUBTRACT', 1.0, line_rgb[2]))
    shadow_color = x.color('_ShadowColor', [0.628, 0.628, 0.628, 1])
    shade = g.n.new('ShaderNodeGroup'); shade.node_tree = shade_group()
    g._set(shade.inputs['Color'], g.mul(diffuse, shadow_color))
    shade.inputs['K'].default_value = 0.5
    g._set(shade.inputs['Profundidad'], x.depth)
    S = shade.outputs['S']
    if not alpha_shader:   # MainItemPlus also tints by _ShadowColor where its alpha is below 1
        S = g.mul(S, g.lerp(1.0, shadow_color, 1.0 - min(max(x.alpha_of('_ShadowColor', [0, 0, 0, 1]), 0.0), 1.0)))

    detail = x.texture('_DetailMask')
    d = x.channels(detail) if detail else (0.0, 0.0, 0.0, 0.0)
    line_r = g.f('MULTIPLY_ADD', g.f('SUBTRACT', d[0], line_rgb[0]), x.value('_DetailRLineR', 0.0), line_rgb[0])
    full = x.value('_AnotherRampFull', 0.0)
    metal = g.f('MULTIPLY', g.f('MULTIPLY_ADD', g.f('SUBTRACT', 1.0, line_r), full, line_r), x.value('_UseKKMetal', 1.0))
    extend_another = g.f('MULTIPLY_ADD', g.f('SUBTRACT', 2.0 - x.value('_ShadowExtendAnother', 1.0), metal, clamp=True),
                         0.67, 0.33)
    Se = g.v('SCALE', S, scale=extend_another)

    vl = x.vertex_lights()                            # Unity's point lights (VERTEXLIGHT_ON), or None
    nl = g.v('DOT_PRODUCT', x.normal, x.L)            # not clamped: the ramp's Clamp wrap does it
    if vl:
        nl = g.f('MAXIMUM', nl, vl['a'])
    ramp = x.ramp(nl)
    nh = x.half_vector_nh()
    another = x.texture('_AnotherRamp')
    if another:
        u = x.vertex_another_ramp(vl, nh) if vl else nh
        uv = g.n.new('ShaderNodeCombineXYZ'); g.l.new(u, uv.inputs[0]); g.l.new(u, uv.inputs[1])
        g.l.new(uv.outputs[0], another.inputs[0])
        another_value = x.channels(another, alpha=False)[0]
    else:
        another_value = 1.0
    final_ramp = g.f('MULTIPLY_ADD', g.f('SUBTRACT', another_value, ramp), metal, ramp)
    final_ramp = x.shadow(final_ramp, plus=True)
    lit = g.mul(diffuse, g.mad(g.sub(1.0, Se), final_ramp, Se))       # diffuse * lerp(Se, 1, ramp)
    # The item shader computes its lighting first. Only the drawn line
    # colour below reads the diffuse modified by _KKPRimAsDiffuse.
    diffuse = x.kkp_rim(diffuse, as_diffuse=True, attenuation=final_ramp, base=rim_base)

    # specular: the drawn one of the detail mask's red channel and the mesh one of the main light
    power = x.value('_SpecularPower', 0.0)
    if x.value('_UseDetailRAsSpecularMap', 0.0) >= 0.5:
        power = g.f('MULTIPLY', power, d[0])
    drawn_r = shifted_detail_r(x, d[0]) if detail else d[0]
    drawn_sq = g.f('MINIMUM', g.f('MULTIPLY', drawn_r, drawn_r), 1.0)
    s1 = g.f('MULTIPLY_ADD', g.f('POWER', nh, g.f('MULTIPLY', power, 256.0)), 5.0, -4.0)
    drawn = g.f('MULTIPLY_ADD', s1, power, drawn_sq, clamp=True)
    # Unity's pow is exp2(log2(N.H) * power * 256): with power 0 and N.H 0 that is NaN, and the saturate makes
    # the drawn highlight 0 there (Blender's 0^0 is 1). The mesh one is multiplied by power, so 0 anyway.
    power_zero = g.f('LESS_THAN', power, 1e-30) if hasattr(power, 'is_output') else float(power <= 0)
    if power_zero:
        drawn = g.f('MULTIPLY', drawn, g.f('SUBTRACT', 1.0, g.f('MULTIPLY', g.f('LESS_THAN', nh, 1e-30), power_zero)))
    mesh = x.ramp(s1) if x.value('_UseRampForSpecular', 0.0) >= 0.5 else s1
    mesh = g.f('MULTIPLY', mesh, power, clamp=True)
    spec = g.f('MULTIPLY_ADD', g.f('SUBTRACT', mesh, drawn), x.value('_notusetexspecular', 0.0), drawn, clamp=True)
    spec_color = g.v('SCALE', x.color('_SpecularColor', [1, 1, 1, 1]), scale=x.alpha_of('_SpecularColor', [1, 1, 1, 1]))
    specular = g.v('SCALE', spec_color, scale=spec)
    if vl:   # the point lights' own highlights, on with _notusetexspecular
        notuse = x.value('_notusetexspecular', 0.0)
        if notuse:
            extra = x.vertex_specular(vl, power)
            specular = g.add(specular, g.v('SCALE', extra, scale=notuse * x.alpha_of('_SpecularColor', [1, 1, 1, 1])))

    # rim, tinted by the ambient shadow's hue (detail mask: blue cuts it, green too)
    dx = g.f('SUBTRACT', 1.0, d[2])
    dy = g.f('SUBTRACT', 1.0, d[1])
    facing = g.f('MAXIMUM', g.v('DOT_PRODUCT', x.normal, x.view), 0.0)
    rim = g.f('MULTIPLY_ADD', g.f('POWER', g.f('MAXIMUM', g.f('SUBTRACT', 1.0, facing), 1e-6),
                                  x.value('_rimpower', 0.5) * 9 + 1), 2.5, -0.5, clamp=True)
    rim = x.rim_mask(g.f('MULTIPLY', rim, x.value('_rimV', 0.5)), final_ramp)
    rim = g.f('MULTIPLY', rim, g.f('MULTIPLY_ADD', dx, 9.99999809, -8.99999809))
    rim_add = g.clamp(g.v('SCALE', x.rim_tint, scale=g.f('MULTIPLY', rim, dy)), 0.0, 0.5)
    lit = g.add(lit, rim_add)

    light_color = g.add(x.light_color, g.v('SCALE', vl['rgb'], scale=vl['ramp'])) if vl else x.light_color
    ambient = g.v('MAXIMUM', g.mad(light_color, 0.6, x.color('_CustomAmbient', [0.667, 0.667, 0.667, 1])), x.amb)
    # A full metallic ramp without a reflection texture is a flat base.
    # Bound its gain before bloom when local lights overlap the custom fill.
    if builder.illustration and vl and full >= .999 and not another and not detail:
        fill = x.colors.get('_CustomAmbient', [0.667] * 3)
        if max(fill[:3]) == 0:
            ambient = x.amb
        else:
            ambient = g.clamp(ambient, hi=.98)
    lit = g.mul(lit, ambient)
    extend = 1.0 - 1.2 * x.value('_ShadowExtend', 1.0)
    drawn_shadow = g.f('MULTIPLY_ADD', dy, 1.0 - extend, extend)
    shaded = g.mul(g.mad(g.sub(1.0, Se), drawn_shadow, Se), lit)

    final = shaded
    if detail or line:
        # drawn lines (detail blue, line mask green) in _LineColorG
        lined = g.mul(g.mul(diffuse, x.line), Se)
        la = x.settings['_LineColorG'][3]
        if la > 0.5:
            lined = g.sub(1.0, g.v('SCALE', g.sub(1.0, lined), scale=2.0 - 2.0 * la))
        else:
            lined = g.v('SCALE', lined, scale=2.0 * la)
        lined = g.clamp(lined)
        lines = g.f('MULTIPLY_ADD', g.f('SUBTRACT', d[2], line_rgb[1]), x.value('_DetailBLineG', 0.0), line_rgb[1])
        final = g.lerp(shaded, lined, lines)
    final = g.add(final, specular)
    final = x.kkp_rim(final, as_diffuse=False, attenuation=final_ramp)
    final = x.emission(final)

    material['kk_xukmi'] = 'item'
    alpha_value = x.value('_Alpha', 1.0)
    cutoff = x.value('_Cutoff', 0.5) if x.value('_AlphaOptionCutoff', 1.0) >= 0.5 else None
    tex_alpha = main.outputs['Alpha'] if main else 1.0
    if alpha_shader:
        alpha = g.f('MULTIPLY', tex_alpha, alpha_value)
        if cutoff is not None and main:
            alpha = g.f('MULTIPLY', alpha, g.at_least(tex_alpha, cutoff))
        blend = 'blend'
    else:
        alpha = tex_alpha
        blend = 'cut' if main and cutoff is not None else 'opaque'
        if blend == 'cut':
            info = dict(info, valores=dict(info['valores'], _Cutoff=cutoff))
    material.use_backface_culling = int(x.value('_CullOption', 2 if alpha_shader else 0)) == 2
    return finish(builder, material, info, g, final, alpha, blend)


def pattern_color(x, index):
    """Colour i of a Studio item with a pattern, for the modes with Blender's own light: its pattern mask, moved, turned
    and scaled as the item says, picks between the colour and that of the pattern."""
    g = x.g
    names = {1: ('_Color', '_Color1_2'), 2: ('_Color2', '_Color2_2'), 3: ('_Color3', '_Color3_2')}[index]
    color = x.color(names[0], [0.960784, 0.960784, 0.960784, 1], always=True)
    if '_PatternMask%d' % index not in x.info['texturas']:
        return color
    second = x.color(names[1], [0.392157, 0.392157, 0.392157, 1])
    st = (x.info.get('vectores') or {}).get('_Patternuv%d' % index, [0.0, 0.0, 1.0, 1.0])
    angle = x.value('_patternrotator%d' % index, 0.0) * math.pi
    c, s = math.cos(angle), math.sin(angle)
    uv = g.n.new('ShaderNodeUVMap'); uv.uv_map = 'UVMap'
    a, b, _ = g.sep(g.sub(uv.outputs[0], (0.5 - st[0], 0.5 - st[1], 0.0)))
    turned = g.n.new('ShaderNodeCombineXYZ')
    g._set(turned.inputs[0], g.f('MULTIPLY_ADD', a, c, g.f('MULTIPLY', b, s)))
    g._set(turned.inputs[1], g.f('MULTIPLY_ADD', b, c, g.f('MULTIPLY', a, -s)))
    # Unity: (turned + 0.5) * scale + 0.5 - 0.5 * scale, the turned point (about the centre) scaled about it
    coords = g.mad(turned.outputs[0], (st[2], st[3], 1.0), (0.5, 0.5, 0.0))
    if x.value('_patternclamp%d' % index, 0.0) >= 0.5:
        coords = g.clamp(coords)
    mask = x.builder.texture(x.tree, x.info, '_PatternMask%d' % index, vector=coords)
    r, _, _, alpha = x.channels(mask)
    return g.lerp(color, second, g.f('MULTIPLY', alpha, g.f('SUBTRACT', 1.0, r)))


def clothes_item(builder, material, info):
    """xukmi/MainAlphaPlus and MainOpaquePlus: the texture times the four-colour _ColMask tint,
    lit through the ramp at saturate(N.L) and _LightColor0 * 0.6 + _CustomAmbient,
    drawn lines thinned by _linewidthG. Left out: the liquid, the vertex (point) lights and
    the cube-map reflections of _UseKKMetal < 1."""
    tree = material.node_tree
    tree.nodes.clear()
    g = Graph(tree)
    x = Inputs(builder, material, info, g)
    alpha_shader = info['shader'].startswith('xukmi/MainAlphaPlus')

    main = x.texture('_MainTex')
    diffuse = main.outputs['Color'] if main else (1.0, 1.0, 1.0)
    mask = x.texture('_ColMask')
    tint = x.color('_Col0', [1., 1., 1., 1.])
    if mask or hasattr(tint, 'is_output') or tint != (1., 1., 1.):
        tint = g.v('MAXIMUM', tint, 1e-6)
        if mask:
            for i, channel in enumerate(x.channels(mask, alpha=False), 1):
                other = x.color(f'_Col{i}', [1., 1., 1., 1.])
                tint = g.lerp(tint, g.v('MAXIMUM', other, 1e-6), channel)
        diffuse = g.mul(diffuse, tint)
    shadow_color = x.color('_ShadowColor', [0.628, 0.628, 0.628, 1])
    shade = g.n.new('ShaderNodeGroup'); shade.node_tree = shade_group()
    g._set(shade.inputs['Color'], g.mul(diffuse, shadow_color))
    shade.inputs['K'].default_value = 0.5
    g._set(shade.inputs['Profundidad'], x.depth)
    S = g.clamp(g.mul(shade.outputs['S'], g.lerp(1.0, shadow_color,
                                                 1.0 - min(max(x.alpha_of('_ShadowColor', [0, 0, 0, 1]), 0.0), 1.0))))

    detail = x.texture('_DetailMask')
    d = x.channels(detail) if detail else (0.0, 0.0, 0.0, 0.0)
    line = x.texture('_LineMask')
    line_rgb = x.channels(line, alpha=False) if line else (0.0, 0.0, 0.0)
    lr = g.f('MULTIPLY_ADD', g.f('SUBTRACT', d[0], line_rgb[0]), x.value('_DetailRLineR', 0.0), line_rgb[0])
    lr = g.f('MULTIPLY_ADD', g.f('SUBTRACT', 1.0, lr), x.value('_AnotherRampFull', 0.0), lr)
    lr = g.f('MULTIPLY', lr, x.value('_UseKKMetal', 1.0))

    nl = g.f('MAXIMUM', g.v('DOT_PRODUCT', x.normal, x.L), 0.0)
    ramp = x.ramp(g.f('MINIMUM', nl, 1.0))
    nh = g.f('MULTIPLY', g.v('DOT_PRODUCT', x.normal, g.v('NORMALIZE', g.add(x.view, x.L))), x.light_on)
    another = x.texture('_AnotherRamp')
    if another:
        u = g.f('MAXIMUM', nh, 0.)
        uv = g.n.new('ShaderNodeCombineXYZ'); g.l.new(u, uv.inputs[0]); g.l.new(u, uv.inputs[1])
        g.l.new(uv.outputs[0], another.inputs[0])
        another_value = x.channels(another, alpha=False)[0]
    else:
        another_value = 1.0
    final_ramp = g.f('MULTIPLY_ADD', lr, g.f('SUBTRACT', another_value, ramp), ramp)
    se = 1.0 - 1.2 * x.value('_ShadowExtend', 1.0)
    dy = g.f('SUBTRACT', 1.0, d[1])
    drawn_shadow = g.f('MULTIPLY_ADD', g.f('MINIMUM', g.f('SUBTRACT', 1.0, line_rgb[2]), dy), 1.0 - se, se)
    final_ramp = g.f('MULTIPLY', x.shadow(final_ramp), drawn_shadow)
    diffuse = x.kkp_rim(diffuse, as_diffuse=True, attenuation=final_ramp)

    power = x.value('_SpecularPower', 0.0)
    if x.value('_UseDetailRAsSpecularMap', 0.0) >= 0.5:
        power = g.f('MULTIPLY', power, d[0])
    spec_rgb = x.color('_SpecularColor', [1, 1, 1, 1])
    spec_value = x.colors.get('_SpecularColor', [1, 1, 1, 1])
    spec_lum = sum(c * w for c, w in zip(linear_color(spec_value)[:3], (0.3, 0.59, 0.11)))
    # The second lookup follows the view in tangent space. Power still
    # uses the unshifted channel above, as in the clothes pass.
    drawn_r = shifted_detail_r(x, d[0]) if detail else d[0]
    ds_sq = g.f('MINIMUM', g.f('MULTIPLY', drawn_r, drawn_r), 1.0)
    drawn_spec = g.f('SUBTRACT', drawn_r, ds_sq, clamp=True)
    drawn_spec = g.f('MINIMUM', g.f('MINIMUM', g.f('MINIMUM', drawn_spec, power), final_ramp), spec_lum)

    metal_floor = g.f('MAXIMUM', g.f('SUBTRACT', 1.0, lr), 1.0 - x.value('_ShadowExtendAnother', 0.0))
    shaded = g.clamp(g.v('SCALE', S, scale=metal_floor))
    remapped = g.mad(g.v('SCALE', g.sub(shaded, 1.0), scale=2.0), drawn_spec, 1.0)

    mesh_spec = g.f('POWER', g.f('MAXIMUM', nh, 0.0), g.f('MULTIPLY', power, 256.0))
    if x.value('_UseRampForSpecular', 0.0) >= 0.5:
        mesh_spec = x.ramp(mesh_spec)
    mesh_spec = g.f('MULTIPLY', mesh_spec, g.f('MULTIPLY', power, x.alpha_of('_SpecularColor', [1, 1, 1, 1])), clamp=True)
    notuse = x.value('_notusetexspecular', 0.0)
    nail = g.f('MINIMUM', g.f('MAXIMUM', d[3], x.value('_SpecularPowerNail', 0.0)),
               g.f('MINIMUM', ds_sq, g.f('MAXIMUM', g.f('SUBTRACT', 1.0, d[3]), power)))
    drawn_total = g.f('MULTIPLY_ADD', g.f('MULTIPLY', mesh_spec, g.f('SUBTRACT', 1.0, d[0])), notuse, nail)
    spec_diffuse = g.mad(spec_rgb, g.f('MULTIPLY', mesh_spec, notuse), diffuse)
    spec_color = g.mad(diffuse, remapped, g.v('SCALE', spec_rgb, scale=drawn_total))
    merged = g.clamp(g.mad(g.sub(spec_diffuse, spec_color), notuse, spec_color))
    merged = g.mul(merged, g.mad(g.sub(1.0, shaded), final_ramp, shaded))     # lerp(shaded, 1, ramp)

    facing = g.f('MAXIMUM', g.v('DOT_PRODUCT', x.view, x.normal), 0.0)
    fres = g.f('MAXIMUM', g.f('SUBTRACT', 1.0, facing), 1e-6)
    rim = g.f('POWER', fres, x.value('_rimpower', 0.5) * 9 + 1)
    rim = g.f('MULTIPLY', rim, g.f('MULTIPLY_ADD', g.f('SUBTRACT', 1.0, d[2]), 2.77777791, -1.77777803))
    rim = g.f('MINIMUM', g.f('MAXIMUM', rim, 0.0), 0.60000024)
    # The clothes pass disables its secondary rim when the KKP rim is on.
    strength = 0.0 if x.value('_UseKKPRim', 0.) else x.value('_rimV', 0.5)
    rim = x.rim_mask(g.f('MULTIPLY', rim, strength), final_ramp)
    with_rim = g.clamp(g.mad(g.v('SCALE', spec_rgb, scale=rim), dy, merged))

    light = g.mad(x.light_color, 0.6, x.color('_CustomAmbient', [0.666666666, 0.666666666, 0.666666666, 1]))
    with_rim = g.mul(with_rim, g.v('MAXIMUM', light, x.amb))
    # drawn lines: diffuse * shaded through _LineColorG's alpha (its colour is not used), in the light
    dim = g.mul(diffuse, shaded)
    la = x.settings['_LineColorG'][3]
    if la > 0.5:
        lined = g.sub(1.0, g.v('SCALE', g.sub(1.0, g.v('SCALE', dim, scale=0.5)), scale=2.0 - 2.0 * la))
    else:
        lined = g.v('SCALE', dim, scale=0.5 * 2.0 * la)
    lined = g.mul(g.clamp(lined), light)
    final = g.sub(g.mul(with_rim, g.mad(g.sub(1.0, shaded), drawn_shadow, shaded)), lined)
    lines = g.f('MULTIPLY_ADD', g.f('SUBTRACT', d[2], line_rgb[1]), x.value('_DetailBLineG', 0.0), line_rgb[1])
    width = g.f('POWER', (1 - x.settings['_linewidthG']) * 0.889999986 + 0.00999999978, lines)
    final = g.mad(final, width, lined)
    final = x.kkp_rim(final, as_diffuse=False, attenuation=final_ramp)
    final = x.emission(final)

    # On outlined translucent meshes the rear shell occludes the background.
    # Approximate its dark interior and keep the original alpha on the front.
    shell = (alpha_shader and x.value('_AlphaOptionZWrite', 0) and x.value('_OutlineOn', 0)
             and x.value('_Cutoff', .5) == 0 and another and '_NormalMap' in info['texturas']
             and x.value('_ReflectiveBlend', 0) > .9)
    material['kk_xukmi'] = 'clothes'
    tex_alpha = main.outputs['Alpha'] if main else 1.0
    mask = x.texture('_AlphaMask')
    keep = tex_alpha
    if mask:
        mr, mg, _ = x.channels(mask, alpha=False)
        keep = g.f('MINIMUM', g.f('MINIMUM', g.f('MAXIMUM', 1.0 - x.value('_alpha_a', 1.0), mr),
                                  g.f('MAXIMUM', 1.0 - x.value('_alpha_b', 1.0), mg)), tex_alpha)
    cut = None
    option = int(x.value('_AlphaOptionCutoff', 1.0))
    threshold = x.value('_Cutoff', 0.5)
    if option:
        cut = g.f('SUBTRACT', 1., g.f('LESS_THAN', keep, threshold))
    if alpha_shader:
        alpha = g.f('MULTIPLY', tex_alpha, x.value('_Alpha', 1.0))
        if option == 2 and mask:
            # Only this variant also fades across the red mask channel.
            weight = g.f('DIVIDE', g.f('SUBTRACT', mr, threshold - 1e-4), 1.0001 - threshold)
            alpha = g.f('MULTIPLY', alpha, weight, clamp=True)
        if cut is not None:
            alpha = g.f('MULTIPLY', alpha, cut)
        blend = 'blend'
        if shell:
            tint = x.color('_CustomAmbient', [1, 1, 1, 1])
            diffuse_light = g.flerp(.53, 1.18, final_ramp)
            final = g.mul(g.mul(tint, diffuse), g.f('MULTIPLY', alpha, diffuse_light))
            alpha = g.f('GREATER_THAN', alpha, .0001)
            blend = 'cut'
            info = dict(info, valores=dict(info['valores'], _Cutoff=.5))
    else:
        alpha = cut if cut is not None else 1.0
        blend = 'cut' if cut is not None else 'opaque'
        if blend == 'cut':
            info = dict(info, valores=dict(info['valores'], _Cutoff=0.5))
    material.use_backface_culling = int(x.value('_CullOption', 2 if alpha_shader else 0)) == 2
    finish(builder, material, info, g, final, alpha, blend)
    # Low-opacity graphic overlays need smooth blending in EEVEE. Keep
    # depth-writing cutouts on vegetation and ordinary 3D scenes.
    card = builder.illustration and not shell and x.value('_Cutoff', .5) <= .1
    if alpha_shader and x.value('_AlphaOptionZWrite', 1.0) >= .5 and not card:
        material.surface_render_method = 'DITHERED'
    return material


def skin_layers(info):
    """The colour layers (1-3) a skin material lays over _MainTex: those with a texture. An unset _overtexN
    is Unity's "black", alpha 0, and adds nothing; so does a colour of alpha 0 that Timeline leaves alone."""
    animated = info.get('kk_animado', ())
    return [k for k in (1, 2, 3) if f'_overtex{k}' in info['texturas']
            and (info['colores'].get(f'_overcolor{k}', [1, 1, 1, 1])[3] > 0 or f'_overcolor{k}.a' in animated)]


def skin_diffuse(builder, tree, info, main):
    """GetDiffuse of Koikatsu's skin shaders (KKPDiffuse.cginc in xukmi's source, the game's own maths):
    _MainTex under three colour layers, each its texture times _overcolorN, laid over by its alpha times the
    colour's alpha:
    1. on TEXCOORD1 times vertex red (the body's nipples, shifted by _nip; the face's lipstick);
    2. on TEXCOORD2 times vertex blue (pubic hair; blush);
    3. on TEXCOORD3 (a second nipple layer; eyeshadow).
    A Studio prop given a skin shader in Material Editor takes its skin tone from them: "Magic Johnson" is
    white, with two layers in the skin colours of its character. main: the _MainTex colour (socket or tuple)."""
    layers = skin_layers(info)
    if not layers:
        return main
    g = Graph(tree)
    values = info['valores']
    vertex = g.n.new('ShaderNodeVertexColor')
    vertex.layer_name = 'Color'   # studio_scenery.build_mesh: white where the mesh has none, as Unity reads it
    red, _, blue = g.sep(vertex.outputs['Color'])

    def coords(k):   # studio_scenery.fill_uv_sets gives a mesh without this set a copy of the one below
        node = g.n.new('ShaderNodeUVMap')
        node.uv_map = UV_SETS[k]
        return node.outputs['UV']

    diffuse = main
    for k in layers:
        if k == 1:
            uv1 = coords(1)
            uv = g.v('SCALE', uv1, scale=red)
            nip = values.get('_nip', 0.0)
            if nip:   # the nipple drawn larger or smaller (_nipsize) inside a ring around the UV centre
                size = values.get('_nipsize', 0.5)
                ring = g.f('MULTIPLY_ADD', g.v('LENGTH', g.sub(uv1, (0.5, 0.5, 0.0))), 16.6666698, -1.0, clamp=True)
                shift = size * 0.699999988 - 0.5
                moved = g.add(g.v('SCALE', uv1, scale=size * -1.39999998 + 1.0), (shift, shift, 0.0))
                moved = g.sub(g.v('SCALE', g.mad(moved, ring, uv1), scale=red), uv)
                uv = g.mad(moved, nip, uv)
        elif k == 2:
            uv = g.v('SCALE', coords(2), scale=blue)
        else:
            uv = coords(3)
        tex = builder.texture(tree, info, f'_overtex{k}', vector=uv)
        rgba = info['colores'].get(f'_overcolor{k}', [1, 1, 1, 1])   # [Gamma]: Unity makes it linear
        tint = builder.color_node(tree, info, f'_overcolor{k}', linear_color(rgba)[:3] + [1.0])
        tint = tint if hasattr(tint, 'is_output') else tuple(tint[:3])
        layer = g.mul(tex.outputs['Color'], tint)
        mask = min(max(values.get('_tex1mask', 0.0), 0.0), 1.0) if k == 1 else 0.0
        if mask > 0:   # the nipple's own shine: tex.r * (tex.g * _nip_specular * 0.33 + colour)
            r, gg, _ = g.sep(tex.outputs['Color'])
            shine = g.v('SCALE', g.add(g.f('MULTIPLY', gg, values.get('_nip_specular', 0.5) * 0.330000013), tint),
                        scale=r)
            layer = g.lerp(layer, shine, mask)
        alpha = builder.value_node(tree, info, f'_overcolor{k}.a', rgba[3])
        diffuse = g.lerp(diffuse, layer, g.f('MULTIPLY', tex.outputs['Alpha'], alpha))
    return diffuse


def skin(builder, material, info):
    """xukmi/SkinPlus* (KKPSkinFrag): main pass, plus the Reflect pass of the *Reflect variants. It cuts
    where _AlphaMask takes the body away under clothes (_alpha_a, _alpha_b). Without the liquid and the detail
    normal map."""
    tree = material.node_tree
    tree.nodes.clear()
    g = Graph(tree)
    x = Inputs(builder, material, info, g)

    main = x.texture('_MainTex')
    base = skin_diffuse(builder, tree, info, main.outputs['Color'] if main else (1.0, 1.0, 1.0))   # GetDiffuse
    diffuse = x.kkp_rim(base, as_diffuse=True)

    shade = g.n.new('ShaderNodeGroup'); shade.node_tree = shade_group()
    g._set(shade.inputs['Color'], base)
    shade.inputs['K'].default_value = 0.66
    g._set(shade.inputs['Profundidad'], x.depth)
    shadow_color = x.color('_ShadowColor', [0.628, 0.628, 0.628, 1])
    S = g.mul(shade.outputs['S'], g.lerp(1.0, shadow_color,
                                         1.0 - min(max(x.alpha_of('_ShadowColor', [0, 0, 0, 1]), 0.0), 1.0)))

    detail = x.texture('_DetailMask')
    d = x.channels(detail) if detail else (0.0, 0.0, 0.0, 0.0)
    dx = g.f('SUBTRACT', 1.0, d[1])
    dy = g.f('SUBTRACT', 1.0, d[3])
    dw = d[3]
    line = x.texture('_LineMask')
    lm = x.channels(line, alpha=False) if line else (0.0, 0.0, 0.0)
    scale = x.value('_DetailNormalMapScale', 1.0)
    lmx = g.f('MULTIPLY_ADD', lm[2], -scale, 1.0)
    lmz = g.f('MULTIPLY_ADD', lm[0], -scale, 1.0)

    extend = 1.0 - 1.2 * x.value('_ShadowExtend', 1.0)
    drawn_shadows = g.f('MINIMUM', dx, lmx)
    extend2 = g.f('MULTIPLY_ADD', drawn_shadows, 1.0 - extend, extend)
    # SkinPlus: u = max(N.L (times the shadow with
    # _UseRampForShadows), the point lights' weight); ramp(u), times the shadow without _UseRampForShadows
    vl = x.vertex_lights()       # Unity's point lights (VERTEXLIGHT_ON), or None
    # the face mask: _NormalMask.b * _FaceShadowG lifts the cast shadow
    face_shadow = float(x.settings.get('_FaceShadowG', 0.0) or 0.0)
    face_mask = x.texture('_NormalMask') if face_shadow else None
    face = x.channels(face_mask, alpha=False) if face_mask else None
    nl = g.f('MAXIMUM', g.v('DOT_PRODUCT', x.normal, x.L), 0.0)
    shadow = x.shadow_factor(plus=True)
    if shadow is not None and face and face_shadow:
        shadow = g.f('MAXIMUM', shadow, g.f('MULTIPLY', face[2], face_shadow))
    in_ramp = shadow is not None and x.value('_UseRampForShadows', 0.0) != 0
    if in_ramp:
        nl = g.f('MULTIPLY', nl, shadow)
    if vl:
        nl = g.f('MAXIMUM', nl, vl['a'])
    ramp = x.ramp(nl)
    if shadow is not None and not in_ramp:
        ramp = g.f('MULTIPLY', ramp, shadow)
    atten = g.f('MULTIPLY', ramp, extend2)

    # specular drawn in the detail mask (red: where, alpha: body or nail strength)
    power = x.value('_SpecularPower', 0.0)
    if x.value('_UseDetailRAsSpecularMap', 0.0) >= 0.5:
        power = g.f('MULTIPLY', power, d[0])
    spec_color = x.color('_SpecularColor', [1, 1, 1, 0])
    spec_alpha = x.alpha_of('_SpecularColor', [1, 1, 1, 0])
    if detail:
        # the drawn highlight reads _DetailMask.r again, shifted by _SpeclarHeight along the view
        ds = g.f('MULTIPLY', shifted_detail_r(x, d[0]), 1.66666698, clamp=True)
        ds3 = g.f('POWER', ds, 3.0)
        under = g.f('SUBTRACT', ds, ds3)
        strength = g.f('MAXIMUM', g.f('MULTIPLY', dw, power), g.f('MULTIPLY', dy, x.value('_SpecularPowerNail', 0.0)))
        drawn_color = g.v('SCALE', spec_color, scale=g.f('MULTIPLY', ds3, strength))
        lum = (0.300000012, 0.589999974, 0.109999999)
        cap = g.v('DOT_PRODUCT', drawn_color, lum)
        drawn = g.f('MINIMUM', cap, g.f('MULTIPLY', strength, under))
        drawn = g.f('MINIMUM', g.f('MINIMUM', drawn, atten), dw)
        # MapValuesMain's first output: the colour's hue turned by -0.08, 0.388 * hue - 0.418
        hsv = g.n.new('ShaderNodeSeparateColor'); hsv.mode = 'HSV'; g._set(hsv.inputs[0], base)
        turned = g.v('FRACTION', g.add(hsv.outputs[0], (-0.0799999982, -0.413333356, 0.25333333)))
        hue = g.clamp(g.mad(g.v('ABSOLUTE', g.mad(turned, -2.0, 1.0)), 3.0, -1.0))
        adjust = g.mad(hue, 0.388000011, -0.418000012)
        from_detail = g.add(g.mul(diffuse, g.mad(adjust, drawn, 1.0)), drawn_color)
    else:
        from_detail = diffuse
    nuts = x.value('_notusetexspecular', 0.0)
    if nuts > 0:
        nh = x.half_vector_nh()
        mesh = g.f('MULTIPLY', g.f('POWER', nh, g.f('MULTIPLY', power, 256.0)), g.f('MULTIPLY', power, spec_alpha), clamp=True)
        if x.value('_UseRampForSpecular', 0.0) >= 0.5:
            mesh = x.ramp(mesh)
        own = (g.v('SCALE', x.light_color, scale=spec_alpha) if x.value('_UseLightColorSpecular', 1.0) >= 0.5
               else g.v('SCALE', spec_color, scale=spec_alpha))
        highlight = g.v('SCALE', own, scale=mesh)
        if vl:   # the point lights' own highlights
            highlight = g.add(highlight, x.vertex_specular(vl, power, capped=False))
        spec_diffuse = g.add(g.clamp(g.v('SCALE', from_detail, scale=1.0 - nuts)),
                             g.v('SCALE', g.add(highlight, diffuse), scale=nuts))
    else:
        spec_diffuse = g.clamp(from_detail)
    spec_diffuse = g.mul(spec_diffuse, g.mad(g.sub(1.0, S), atten, S))   # lerp(S, 1, atten)

    light = x.light_color
    if vl:   # (_LightColor0 + the point lights' colour times the ramp of their weight) * 0.6 + _CustomAmbient
        light = g.add(light, g.v('SCALE', vl['rgb'], scale=vl['ramp']))
    body = g.mad(light, 0.6, x.color('_CustomAmbient', [0.667, 0.667, 0.667, 1]))
    spec_diffuse = g.mul(spec_diffuse, g.v('MAXIMUM', body, x.amb))
    dmax = g.f('MULTIPLY_ADD', dx, 0.5, 0.5)
    shaded = g.mul(diffuse, S)
    adjusted = g.v('SCALE', shaded, scale=dmax)
    la = x.settings['_LineColorG'][3]
    if la > 0.5:
        adjusted = g.sub(1.0, g.v('SCALE', g.sub(1.0, adjusted), scale=2.0 - 2.0 * la))
    else:
        adjusted = g.v('SCALE', adjusted, scale=2.0 * la)
    adjusted = g.mul(g.clamp(adjusted), body)
    spec_diffuse = g.sub(g.mul(spec_diffuse, g.mad(g.sub(1.0, S), extend2, S)), adjusted)
    # drawn lines of the line mask (green), _linewidthG thick
    width = (1.0 - x.settings['_linewidthG']) * 0.8 + 0.2
    lines = g.f('POWER', width, lm[1])
    lines = g.f('SUBTRACT', g.f('MINIMUM', lines, g.f('MULTIPLY_ADD', lmz, 0.5, 0.5)), 1.0)
    lines = g.f('MULTIPLY_ADD', lines, x.value('_linetexon', 1.0), 1.0)
    final = g.mad(spec_diffuse, lines, adjusted)
    final = x.kkp_rim(final, as_diffuse=False, attenuation=atten)
    final = x.emission(final)
    if info['shader'].endswith('Reflect'):
        final = reflect_pass(x, final)

    material['kk_xukmi'] = 'skin'
    material.use_backface_culling = False   # the Forward pass is Cull Off
    # discard where min(max(1 - _alpha_a, mask.r), max(1 - _alpha_b, mask.g)) < 0.5: the body under clothes
    mask = x.texture('_AlphaMask')
    if mask:
        mr, mg, _ = x.channels(mask, alpha=False)
        keep = g.f('MINIMUM', g.f('MAXIMUM', 1.0 - x.value('_alpha_a', 1.0), mr),
                   g.f('MAXIMUM', 1.0 - x.value('_alpha_b', 1.0), mg))
        info = dict(info, valores=dict(info['valores'], _Cutoff=0.5))
        return finish(builder, material, info, g, final, keep, 'cut')
    return finish(builder, material, info, g, final, 1.0, 'opaque')


def reflect_pass(x, final):
    """The Reflect pass of SkinPlusReflect / SkinPlusTessReflect, blended over the main pass with
    [_ReflBlendSrc] [_ReflBlendDst] (default DstColor Zero: a multiply). The reflection probe of a Studio map
    is black (see studio_scenery.ambient_group), so the environment term is the matcap alone."""
    g = x.g
    src, dst = math.floor(x.value('_ReflBlendSrc', 2.0)), math.floor(x.value('_ReflBlendDst', 0.0))
    strength = x.value('_ReflectionVal', 1.0)
    use_matcap = x.value('_UseMatCapReflection', 1.0)
    if (src, dst) == (1, 1) or (dst == 10 and src in (1, 5)):
        mul_or_add = 0.0
    elif (src, dst) == (2, 0):
        mul_or_add = 1.0
    else:
        mul_or_add = x.value('_ReflBlendVal', 1.0)
    reflect_map = x.texture('_ReflectMap')
    amount = x.channels(reflect_map, alpha=False)[0] if reflect_map else 1.0
    matcap = x.texture('_ReflectionMapCap')
    if matcap:
        view_normal = g.n.new('ShaderNodeVectorTransform')
        view_normal.vector_type = 'NORMAL'; view_normal.convert_from = 'WORLD'; view_normal.convert_to = 'CAMERA'
        g.l.new(x.normal, view_normal.inputs[0])
        g.l.new(g.mad(view_normal.outputs[0], (0.5, 0.5, 0.0), (0.5, 0.5, 0.0)), matcap.inputs[0])
        gamma = g.n.new('ShaderNodeGamma'); gamma.inputs['Gamma'].default_value = 0.454545
        g.l.new(matcap.outputs['Color'], gamma.inputs['Color'])
        env = g.v('SCALE', gamma.outputs[0], scale=use_matcap)
    else:   # Unity's default white texture
        env = (use_matcap,) * 3
    env = g.v('SCALE', env, scale=strength)
    weight = g.f('SUBTRACT', 1.0, g.f('MULTIPLY', amount, strength))
    reflection = g.lerp(env, (mul_or_add,) * 3, weight)
    alpha = g.f('MULTIPLY', amount, strength)
    # Unity's BlendMode factors (destination alpha taken as 1)
    one_minus = lambda v: g.sub(1.0, v)
    factors = {0: 0.0, 1: 1.0, 2: final, 3: reflection, 4: one_minus(final), 5: alpha, 6: one_minus(reflection),
               7: 1.0, 8: 0.0, 9: 0.0, 10: g.f('SUBTRACT', 1.0, alpha)}
    def term(color, mode):
        f = factors.get(int(mode), 0.0)
        if isinstance(f, float):
            return None if f == 0.0 else (color if f == 1.0 else g.v('SCALE', color, scale=f))
        if f.type == 'VALUE':
            return g.v('SCALE', color, scale=f)
        return g.mul(color, f)
    parts = [t for t in (term(reflection, src), term(final, dst)) if t is not None]
    if not parts:
        return (0.0, 0.0, 0.0)
    return parts[0] if len(parts) == 1 else g.add(parts[0], parts[1])


# face attribute (character_shaders.stack_layers): coincident copies of a blended face Unity draws over it, -1 on
# the copies themselves
LAYERS = 'kk_capas_extra'


def stacked(g, alpha):
    """A dithered blend's alpha with the coincident copies of its face (LAYERS): 1 - (1 - a)^(1 + copies), as Unity
    blends each copy over the last (ZTest LEqual passes on equal depth); Blender's dithering gives coincident
    faces the same threshold, so a copy would add nothing. No attribute: the alpha itself."""
    copies = g.n.new('ShaderNodeAttribute'); copies.attribute_type = 'GEOMETRY'; copies.attribute_name = LAYERS
    return g.f('SUBTRACT', 1.0, g.f('POWER', g.f('SUBTRACT', 1.0, alpha, clamp=True),
                                    g.f('ADD', copies.outputs['Fac'], 1.0)), clamp=True)


def finish(builder, material, info, g, final, alpha, blend, dithered=False, through=None):
    """Everything is the material's own light in the main view layer (the per-light layers of point lights
    add nothing: Unity gives them to these shaders as vertex lights), under the veils and projectors.
    dithered: a blend that writes depth, drawn with Blender's dithering so that what Unity draws later stays
    behind it (coincident copies stacked)."""
    material['kk_modo'] = builder.mode
    if dithered and blend == 'blend':
        alpha = stacked(g, alpha)
    surface = builder.unity_finish(material.node_tree, g, (0.0, 0.0, 0.0, 1.0), final)
    if through is not None:
        transparent = g.n.new('ShaderNodeBsdfTransparent')
        g.l.new(through, transparent.inputs['Color'])
        add = g.n.new('ShaderNodeAddShader')
        g.l.new(transparent.outputs[0], add.inputs[0])
        g.l.new(surface, add.inputs[1])
        surface = add.outputs[0]
    builder.blended(material, material.node_tree, g, info, surface, alpha, blend)
    if dithered and blend == 'blend':
        material.surface_render_method = 'DITHERED'
    return material


def add_ink(obj, width):
    """Inverted hull for opaque two-sided items with a Studio outline."""
    # A second, expanded shadow caster produces self-shadow speckles
    # on flat illustrations. These props still receive external shadows.
    obj.visible_shadow = False
    if obj.data.users > 1:
        obj.data = obj.data.copy()
    mat = bpy.data.materials.new("Contorno · " + obj.name)
    mat.use_nodes = True
    mat.use_backface_culling = True
    nodes = mat.node_tree.nodes
    nodes.clear()
    emission = nodes.new("ShaderNodeEmission")
    emission.inputs['Color'].default_value = (.025, .013, .007, 1.)
    mat.node_tree.links.new(emission.outputs[0], nodes.new('ShaderNodeOutputMaterial').inputs[0])
    obj.data.materials.append(mat)
    mod = obj.modifiers.new("Contorno de Studio", 'SOLIDIFY')
    mod.use_flip_normals = True
    mod.use_rim = False
    mod.material_offset = len(obj.data.materials)-1
    mod.offset = 1
    mod.thickness = .00062 * width
