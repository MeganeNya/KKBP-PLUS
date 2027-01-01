"""Cycles mode: the characters as a 3D anime illustration.

Each part of the character has its own shader: skin with a soft red terminator and blush, matte hair broken
into strands, cloth with tinted shadows, bright eyes. Their drawn part is emission shaded from two directions
taken from the camera; the rest is a Principled that takes the scene's real lights and bounces. Studio's ink
(character_outline) goes over them, the same black lines as in Original mode.

What Cycles needs that EEVEE did not:
- KKBP joins the painted lashes, brows and nose line to the skin, face on face. Cycles skips one of two
  coincident faces, so a modifier separates the layers after the armature.
- the outline hull coincides with the mesh where its width is 0: those faces are dropped.
- Cycles ignores back face culling: the hull is transparent from behind.
- occlusion and shadow rays hit those painted layers: the face uses none, and own hits do not count.
- the face's normals follow every expression crease. Studio's toon ramp hides that, a soft ramp does not:
  the face is shaded with blurred normals.

apply() starts from the PBR copies (character_pbr) and makes its own; restore() takes everything back.
"""
import bpy
import numpy as np
from mathutils import Vector, kdtree

from . import character_colour as color
from .character_pbr import ANIME, FILL, ORIGINAL, SOURCE as PBR_SOURCE

SUFFIX = ' · Anime'
PBR = 'kk_pbr_origen'                # on an anime material: its PBR copy
AIM = 'KK · Luz anime'               # node group with the directions every shader reads
LAYERS = 'KK capas faciales'         # modifiers
SMOOTH = 'KK normales de cara'
INK = 'KK · Contorno para Cycles'
INK_GROUP = 'kk_contorno_original'   # on an outline modifier's object: the group it had
INK_FLAGS = 'kk_contorno_visible'
CULL = 'Cycles: caras traseras'      # label of the nodes added to an outline material
BLUSH, FACE, SOFT = 'kk_rubor', 'kk_cara', 'kk_normal_suave'
TONE = 'Color de luz'                # its output with the hue of Studio's lights
TONE_KEY = 'kk_color_luz_studio'     # on the scene: that hue, at full strength
CHARACTER_LAYER = 10                 # Studio's Chara layer
LAMP = 'kk_luz_anime'                # on the night lamps: their rig
ROLE, POWER = 'kk_light_role', 'kk_light_power'   # on our lamps: key, fill or rim, and their designed energy
SIDE = 'kk_light_side'               # on the scene: -1 when the key light comes from the right of the shot
DIMMED = 'kk_luz_previa'             # on a scene light: energy and colour before it was dimmed
WORLD, WORLD_BEFORE = 'kk_mundo_anime', 'kk_mundo_previo'
SAMPLES = 'kk_muestras_previas'
STYLE = 'kk_estilo_anime'            # on the rig: light (or finished look) and hair shine, and ARTIST in that mode
ARTIST = 'ARTIST'
LIFT = .0004                         # metres between painted layers
TONE_AMOUNT = .7
SKIN_INK = 1.25                      # Cycles draws the thin finger lines finer than EEVEE
ORDER = ('noseline', 'kage', 'eyeline_down', 'eyeline_00_up', 'mayuge')
HEADS = ('DEF-Head', 'cf_j_head', 'Head', 'head')

LIGHTS = (('ESCENA', 'Scene light', 'Respects Studio\'s lights'),
          ('NOCHE', 'Night', 'Lowers the lights of the scene and adds a warm key light, a red rim light and a cold fill light'))


class G:
    """Short node maths: numbers, tuples or sockets everywhere."""

    def __init__(self, tree):
        self.t, self.n, self.l = tree, tree.nodes, tree.links
        self._aim = None

    def node(self, kind, **values):
        node = self.n.new('ShaderNode' + kind)
        for name, value in values.items():
            setattr(node, name, value)
        return node

    def put(self, socket, value):
        if hasattr(value, 'is_output'):
            self.l.new(value, socket)
        elif isinstance(value, (int, float)):
            socket.default_value = value if socket.type == 'VALUE' else (value,) * len(socket.default_value)
        else:
            value = tuple(value)
            socket.default_value = value + (1.,) if socket.type == 'RGBA' and len(value) == 3 else value

    def f(self, op, a, b=0., c=None):
        node = self.node('Math', operation=op)
        for socket, value in zip(node.inputs, (a, b, c)):
            if value is not None:
                self.put(socket, value)
        return node.outputs[0]

    def v(self, op, a, b=(0, 0, 0)):
        node = self.node('VectorMath', operation=op)
        self.put(node.inputs[0], a)
        if op == 'SCALE':
            self.put(node.inputs[3], b)
        elif op != 'NORMALIZE':
            self.put(node.inputs[1], b)
        return node.outputs[1 if op == 'DOT_PRODUCT' else 0]

    def dot(self, a, b):
        return self.v('DOT_PRODUCT', a, b)

    def step(self, x, a, b, lo=0., hi=1.):
        node = self.node('MapRange', interpolation_type='SMOOTHSTEP')
        for socket, value in zip(node.inputs, (x, a, b, lo, hi)):
            self.put(socket, value)
        return node.outputs[0]

    def mix(self, mode, fac, a, b):
        node = self.node('MixRGB', blend_type=mode)
        for socket, value in zip(node.inputs, (fac, a, b)):
            self.put(socket, value)
        return node.outputs[0]

    def hsv(self, x, saturation=1., value=1.):
        node = self.node('HueSaturation')
        self.put(node.inputs['Color'], x)
        node.inputs['Saturation'].default_value = saturation
        node.inputs['Value'].default_value = value
        return node.outputs[0]

    def ramp(self, x, stops, interpolation):
        node = self.node('ValToRGB')
        self.put(node.inputs[0], x)
        ramp = node.color_ramp
        ramp.interpolation = interpolation
        ends = ramp.elements
        ends[0].position, ends[0].color = stops[0][0], (*stops[0][1], 1)
        ends[1].position, ends[1].color = stops[-1][0], (*stops[-1][1], 1)
        for place, value in stops[1:-1]:
            ends.new(place).color = (*value, 1)
        return node.outputs[0]

    def aim(self, name):
        if self._aim is None:
            self._aim = self.node('Group')
            self._aim.node_tree = aim_group()
        return self._aim.outputs[name]

    def facing(self):
        return self.node('LayerWeight').outputs['Facing']


# ---------------------------------------------------------------- directions

def aim_group():
    group = bpy.data.node_groups.get(AIM)
    if group is None:
        group = bpy.data.node_groups.new(AIM, 'ShaderNodeTree')
        out = group.nodes.new('NodeGroupOutput')
        for index, name in enumerate(('Principal', 'Contraluz', 'Arriba', 'Cámara', 'Brillo', 'Derecha')):
            group.interface.new_socket(name, in_out='OUTPUT', socket_type='NodeSocketVector')
            node = group.nodes.new('ShaderNodeCombineXYZ')
            node.name = node.label = name
            node.location = (-200, -150 * index)
            group.links.new(node.outputs[0], out.inputs[index])
    if TONE not in group.nodes:   # also in groups saved before 0.17.3
        out = next(n for n in group.nodes if n.type == 'GROUP_OUTPUT')
        group.interface.new_socket(TONE, in_out='OUTPUT', socket_type='NodeSocketVector')
        node = group.nodes.new('ShaderNodeCombineXYZ')
        node.name = node.label = TONE
        node.location = (-200, -900)
        for socket in node.inputs:
            socket.default_value = 1.
        group.links.new(node.outputs[0], out.inputs[TONE])
    return group


def studio_tone(root, place):
    """Hue of the Studio lights that reach the characters at `place`, with luminance 1: white stays white."""
    import json
    from pathlib import Path
    from . import studio_scenery, scenery_light as luz
    if root is None:
        return 1., 1., 1.
    try:
        lights = json.loads((Path(bpy.path.abspath(root[studio_scenery.PROP])) / 'escena.json')
                            .read_text(encoding='utf-8-sig')).get('luces') or []
    except (OSError, ValueError):
        return 1., 1., 1.
    total = Vector((0, 0, 0))
    for info in lights:
        if not info.get('activa', True) or not luz.illuminates(info, CHARACTER_LAYER):
            continue
        power = info['intensidad']
        if info['tipo'] != 'Directional':
            power *= luz.falloff((studio_scenery.unity_world(info['mundo']).translation - place).length, info['alcance'])
        total += Vector(studio_scenery.linear_color(info['color'])[:3]) * max(power, 0.)
    luminance = total.dot(Vector((.2126, .7152, .0722)))
    return tuple(total / luminance) if luminance > 1e-4 else (1., 1., 1.)


def set_tone(scene, amount):
    """How much of the Studio lights' hue the lit side of the characters takes. Live."""
    group = bpy.data.node_groups.get(AIM)
    if group is None or TONE not in group.nodes:
        return
    for socket, value in zip(group.nodes[TONE].inputs, scene.get(TONE_KEY, (1., 1., 1.))):
        socket.default_value = 1. + (value - 1.) * amount


def camera_axes(scene):
    """right, up and back of the camera (of a front view without one). With the light mirrored (SIDE), right is left:
    lamps and drawn shading change sides together."""
    side = scene.get(SIDE, 1.)
    if scene.camera is None:
        return Vector((side, 0, 0)), Vector((0, 0, 1)), Vector((0, -1, 0))
    turn = scene.camera.matrix_world.to_3x3()
    right, up, back = (turn.col[i].normalized() for i in range(3))
    return right * side, up, back


def aim(scene, night, side=1.):
    """Key light up and to the left of the shot, rim from behind on the right (side -1: the other way round).
    Fixed for the whole shot: a camera move does not drag the shading along."""
    if side < 0:
        scene[SIDE] = side
    elif SIDE in scene:
        del scene[SIDE]
    right, up, back = camera_axes(scene)
    if night:
        key, rim = back * .50 - right * .62 + up * .52, right * .80 - back * .50 + up * .30
    else:
        key, rim = back * .62 - right * .52 + up * .60, right * .75 - back * .55 + up * .45
    key, rim = key.normalized(), rim.normalized()
    group = aim_group()
    for name, value in (('Principal', key), ('Contraluz', rim), ('Arriba', up), ('Cámara', back),
                        ('Brillo', (key + back).normalized()), ('Derecha', right)):
        for socket, number in zip(group.nodes[name].inputs, value):
            socket.default_value = number


# ---------------------------------------------------------------- shaders

def cast(g, normal, length, offset, own, soft, clear=0.):
    """Shadow of the key light: one ray, softened by turning it at random.
    clear: hits on other objects closer than this do not count. Clothes need it: the ray also finds the body that
    their mask hides, where it pokes through the cloth."""
    place = g.node('NewGeometry')
    start = g.v('ADD', place.outputs['Position'], g.v('SCALE', normal, offset))
    noise = g.node('TexWhiteNoise')
    g.put(noise.inputs['Vector'], g.v('SCALE', place.outputs['Position'], 9e4))
    turn = g.v('SCALE', g.v('SUBTRACT', noise.outputs['Color'], (.5, .5, .5)), soft)
    ray = g.node('Raycast')
    g.put(ray.inputs['Position'], start)
    g.put(ray.inputs['Direction'], g.v('NORMALIZE', g.v('ADD', g.aim('Principal'), turn)))
    g.put(ray.inputs['Length'], length)
    hit = ray.outputs['Is Hit']
    if not own:
        hit = g.f('MULTIPLY', hit, g.f('SUBTRACT', 1., ray.outputs['Self Hit']))
    if clear:
        body = g.f('MULTIPLY', g.f('LESS_THAN', ray.outputs['Hit Distance'], clear), g.f('SUBTRACT', 1., ray.outputs['Self Hit']))
        hit = g.f('MULTIPLY', hit, g.f('SUBTRACT', 1., body))
    return g.f('SUBTRACT', 1., hit)


def finish(g, bsdf, colour, drawn, rough, specular, subsurface=0., emission=None, normal=None):
    """drawn: the share of the colour that is painted (emission); the rest answers to the real lights."""
    sockets = bsdf.inputs
    for name in ('Base Color', 'Emission Color', 'Normal', 'Tangent'):
        for link in list(sockets[name].links):
            g.l.remove(link)
    g.put(sockets['Base Color'], g.mix('MULTIPLY', 1., colour, (max(1. - drawn, 0.),) * 3))
    g.put(sockets['Emission Color'], colour if emission is None else emission)
    for name, value in (('Emission Strength', drawn), ('Roughness', rough), ('Specular IOR Level', specular),
                        ('Coat Weight', 0.), ('Sheen Weight', 0.), ('Subsurface Weight', subsurface),
                        ('Anisotropic', 0.), ('Anisotropic IOR Level', 0.)):
        if name in sockets:
            sockets[name].default_value = value
    if normal is not None:
        g.put(sockets['Normal'], normal)


def skin(g, bsdf, base, night, face):
    normal = g.node('NewGeometry').outputs['Normal']
    if face:
        soft = g.node('Attribute', attribute_name=SOFT).outputs['Vector']
        world = g.node('VectorTransform', vector_type='NORMAL', convert_from='OBJECT', convert_to='WORLD')
        g.put(world.inputs[0], soft)
        inside = g.node('Attribute', attribute_name=FACE).outputs['Fac']
        weight = g.f('MULTIPLY', inside, .95)
        normal = g.v('NORMALIZE', g.v('ADD', g.v('SCALE', normal, g.f('SUBTRACT', 1., weight)),
                                      g.v('SCALE', world.outputs[0], weight)))
    toward = g.dot(normal, g.aim('Principal'))
    # the fringe falls short and soft on the face: long shadows cut it into hard patches. Towards the neck it
    # becomes the body's shadow, or the edge of the jaw shows as a bright band when the head turns
    length = g.f('MULTIPLY_ADD', inside, -.11, .16) if face else .16
    shadow = cast(g, g.node('NewGeometry').outputs['Normal'], length, .004, False, .10)
    lit = g.f('MULTIPLY', g.f('ADD', g.f('MULTIPLY', g.step(toward, -.55, .95), .62),
                              g.f('MULTIPLY', g.step(toward, -.05, .30), .38)),
              g.f('MULTIPLY_ADD', shadow, g.f('MULTIPLY_ADD', inside, -.27, .72), g.f('MULTIPLY_ADD', inside, .27, .28))
              if face else g.f('MULTIPLY_ADD', shadow, .72, .28))
    base = g.mix('MULTIPLY', 1., g.hsv(base, 1.12, .98), (1., .90, .875))
    if face:
        blush = g.node('Attribute', attribute_name=BLUSH).outputs['Fac']
        base = g.mix('MULTIPLY', g.f('MULTIPLY', blush, .74), base, (1.05, .40, .36))
    tones = g.ramp(lit, ((0, (.34, .135, .125)), (.30, (.68, .33, .31)), (.55, (.97, .72, .66)),
                         (1, (1.24, 1.13, 1.08))), 'B_SPLINE')
    colour = g.mix('MULTIPLY', 1., g.mix('MULTIPLY', 1., base, tones), tint(night))
    colour = g.mix('MULTIPLY', g.f('MULTIPLY_ADD', lit, .75, .25), colour, g.aim(TONE))
    rim = g.f('MULTIPLY', g.step(g.facing(), .50, .92), g.step(g.dot(normal, g.aim('Contraluz')), .10, .65))
    colour = g.mix('ADD', g.f('MULTIPLY', rim, .55), colour, (1., .42, .30))
    shine = g.f('POWER', g.f('MAXIMUM', g.dot(normal, g.aim('Brillo')), 0.), 46.)
    drawn = g.mix('ADD', g.f('MULTIPLY', g.f('MULTIPLY', shine, shadow), .20), colour, (1., .86, .78))
    if face:     # more of it drawn: lamps cut by the hair stain it too
        finish(g, bsdf, colour, .78, .42, .24, .14, drawn, normal)
    else:
        finish(g, bsdf, colour, .62, .36, .42, .18, drawn)


def hair(g, bsdf, base, night, shine):
    """Matte: volume by strands and occlusion, a faint highlight of the hair's own colour, almost no lamps."""
    normal = g.node('NewGeometry').outputs['Normal']
    uv = g.node('UVMap', uv_map='uv_main').outputs[0]

    def strands(across, along, seed):
        place = g.node('Mapping')
        g.put(place.inputs[0], uv)
        place.inputs['Scale'].default_value = (across, along, 1)
        place.inputs['Location'].default_value = (seed, seed, 0)
        noise = g.node('TexNoise')
        noise.inputs['Scale'].default_value = 1
        noise.inputs['Detail'].default_value = 2
        g.put(noise.inputs['Vector'], place.outputs[0])
        return noise.outputs[0]
    fine, lock, wide = strands(620, 1.4, 3.), strands(210, 1.1, 14.), strands(60, .8, 9.)
    jitter = g.f('SUBTRACT', g.f('ADD', g.f('ADD', g.f('MULTIPLY', fine, .25), g.f('MULTIPLY', lock, .40)),
                                 g.f('MULTIPLY', wide, .35)), .5)
    toward = g.f('ADD', g.dot(normal, g.aim('Principal')), g.f('MULTIPLY', jitter, .95))
    lit = g.f('MULTIPLY', g.step(toward, -.25, 1.02),
              g.f('MULTIPLY_ADD', cast(g, normal, .10, .006, True, .12), .62, .38))
    occlusion = g.node('AmbientOcclusion', samples=8, only_local=True)
    occlusion.inputs['Distance'].default_value = .014
    lit = g.f('MULTIPLY', lit, g.step(occlusion.outputs['AO'], .10, .90, .45, 1.))
    base = g.hsv(base, .97, .80)
    base = g.mix('MULTIPLY', g.step(fine, .40, .64, .30, 0.), base, (.52, .42, .46))
    base = g.mix('MULTIPLY', g.step(lock, .36, .58, .34, 0.), base, (.60, .48, .52))
    tones = g.ramp(lit, ((0, (.17, .10, .15)), (.30, (.42, .29, .34)), (.58, (.80, .69, .69)),
                         (1, (1.30, 1.20, 1.14))), 'EASE')
    colour = g.mix('MULTIPLY', 1., g.mix('MULTIPLY', 1., base, tones), tint(night))
    colour = g.mix('MULTIPLY', g.f('MULTIPLY', lit, .30), colour, g.aim(TONE))   # Studio's table keeps hair...
    ring = g.f('ABSOLUTE', g.f('SUBTRACT', g.f('ADD', g.dot(normal, g.aim('Arriba')), g.f('MULTIPLY', jitter, .55)), .54))
    ring = g.f('MULTIPLY', g.f('SUBTRACT', 1., g.step(ring, .0, .15)), g.step(lock, .44, .60))
    ring = g.f('MULTIPLY', ring, g.f('MULTIPLY', g.step(lit, .40, .80),
                                     g.step(g.dot(normal, g.aim('Cámara')), .20, .65)))
    amount = g.f('MULTIPLY', ring, shine)
    amount.node.label = 'Hair shine'
    glow = g.mix('ADD', 1., g.mix('MULTIPLY', 1., base, (1.35, 1.15, 1.05)), (.075, .048, .040))
    colour = g.mix('ADD', amount, colour, glow)
    rim = g.f('MULTIPLY', g.f('MULTIPLY', g.step(g.facing(), .60, .92),
                              g.step(g.dot(normal, g.aim('Contraluz')), .25, .65)), g.step(lock, .36, .56, .35, 1.))
    colour = g.mix('ADD', g.f('MULTIPLY', rim, .55 if night else .28), colour, (1., .30, .40) if night else (1., .50, .30))
    finish(g, bsdf, colour, .74, .85, .02)


def artist_hair(g, bsdf, base, night, shine):
    """The look of the 3D anime artists: smooth locks, a thin highlight drawn in zigzag and strong rims.
    Shine .6 is the drawing as designed; it also sets how much the lamps reflect, so 0 leaves it matte."""
    normal, uv = g.node('NewGeometry').outputs['Normal'], g.node('UVMap', uv_map='uv_main').outputs[0]
    strength = shine / .6

    def strands(across, along, seed, detail=2):
        place = g.node('Mapping')
        g.put(place.inputs[0], uv)
        place.inputs['Scale'].default_value = (across, along, 1)
        place.inputs['Location'].default_value = (seed, seed, 0)
        noise = g.node('TexNoise')
        noise.inputs['Scale'].default_value, noise.inputs['Detail'].default_value = 1, detail
        g.put(noise.inputs['Vector'], place.outputs[0])
        return noise.outputs[0]
    fine, wide, zigzag = strands(520, 1.6, 3.), strands(70, .9, 9.), strands(170, .4, 21., 0)
    loose = g.f('SUBTRACT', wide, .5)
    toward = g.f('ADD', g.dot(normal, g.aim('Principal')), g.f('MULTIPLY', loose, .22))
    lit = g.f('MULTIPLY', g.step(toward, -.45, .85), g.f('MULTIPLY_ADD', cast(g, normal, .10, .006, True, .12), .60, .40))
    base = g.hsv(base, 1.10, .74)
    base = g.mix('MULTIPLY', g.step(fine, .42, .66, .22, 0.), base, (.55, .45, .48))
    tones = g.ramp(lit, ((0, (.16, .09, .15)), (.32, (.40, .27, .33)), (.60, (.82, .70, .70)),
                         (1, (1.22, 1.10, 1.02))), 'EASE')
    colour = g.mix('MULTIPLY', 1., g.mix('MULTIPLY', 1., base, tones), tint(night))
    colour = g.mix('MULTIPLY', g.f('MULTIPLY', lit, .30), colour, g.aim(TONE))
    # a wide, faint sheen under the drawn line
    half = g.v('NORMALIZE', g.v('ADD', g.node('NewGeometry').outputs['Incoming'], g.v('SCALE', g.aim('Arriba'), .72)))
    sheen = g.f('MULTIPLY', g.step(g.dot(normal, half), .72, 1.), g.f('MULTIPLY', lit, .09 * strength))
    colour = g.mix('ADD', sheen, colour, (1., .72, .62))
    # the line: its thickness jumps lock by lock, which makes the peaks
    peak = g.f('POWER', g.f('ABSOLUTE', g.f('MULTIPLY', g.f('SUBTRACT', zigzag, .5), 3.2)), 1.6)
    away = g.f('ABSOLUTE', g.f('SUBTRACT', g.f('ADD', g.dot(normal, g.aim('Arriba')), g.f('MULTIPLY', loose, .16)), .56))
    line = g.f('SUBTRACT', 1., g.step(away, g.f('MULTIPLY_ADD', peak, .085, .004), g.f('MULTIPLY_ADD', peak, .10, .014)))
    line = g.f('MULTIPLY', line, g.f('MULTIPLY', g.step(wide, .36, .46), g.f(
        'MULTIPLY', g.step(lit, .35, .7), g.step(g.dot(normal, g.aim('Cámara')), .25, .6))))
    line = g.f('MULTIPLY', line, .80 * strength)
    line.node.label = 'Drawn highlight'
    colour = g.mix('ADD', line, colour, (1., .80, .72))
    rim = g.f('MULTIPLY', g.step(g.facing(), .52, .86), g.step(g.dot(normal, g.aim('Contraluz')), .20, .60))
    colour = g.mix('ADD', g.f('MULTIPLY', rim, .95 if night else .45), colour, (1., .34, .42) if night else (1., .50, .30))
    finish(g, bsdf, colour, .66, .38, min(.30 * strength, .5))


def cloth(g, bsdf, base, night):
    normal = g.node('NewGeometry').outputs['Normal']
    lit = g.step(g.dot(normal, g.aim('Principal')), -.40, .85)
    tones = g.ramp(lit, ((0, (.20, .13, .19)), (.45, (.58, .44, .48)), (1, (1.06, 1., .95))), 'EASE')
    colour = g.mix('MULTIPLY', 1., g.mix('MULTIPLY', 1., g.hsv(base, 1.10, .90), tones), tint(night))
    colour = g.mix('MULTIPLY', g.f('MULTIPLY', lit, .15), colour, g.aim(TONE))   # ...and dark cloth cold
    rim = g.f('MULTIPLY', g.step(g.facing(), .55, .95), g.step(g.dot(normal, g.aim('Contraluz')), .15, .6))
    colour = g.mix('ADD', g.f('MULTIPLY', rim, .35 if night else .12), colour, (1., .36, .42))
    finish(g, bsdf, colour, .45, .82, .12)


def eye(g, bsdf, base, night, kind):
    if kind == 'iris':
        finish(g, bsdf, g.mix('SCREEN', .18, g.hsv(base, 1.04, 1.32), base), 1.25, .5, 0.)
    elif kind == 'sclera':
        finish(g, bsdf, g.mix('MULTIPLY', 1., base, (.86, .80, .84) if night else (.98, .94, .96)), .95, .5, 0.)
    else:
        finish(g, bsdf, g.mix('MULTIPLY', 1., base, (.42, .20, .22)), .9, .5, 0.)


def tint(night):
    return (1., .90, .84) if night else (1., .97, .94)


def restyle(source, night, shine, artist=False):
    """The anime copy of a PBR material, or None when it has no texture to start from (tongue, plain items)."""
    kind = source.get('kk_tipo_pbr')
    if kind not in ('skin', 'hair', 'cloth', 'iris', 'sclera', 'decal'):
        return None
    bsdf = next((n for n in source.node_tree.nodes if n.type == 'BSDF_PRINCIPLED' and n.outputs[0].is_linked), None)
    if bsdf is None or not bsdf.inputs['Base Color'].is_linked:
        return None
    new = source.copy()
    new.name = str(source[ORIGINAL]) + SUFFIX
    new[ANIME], new[PBR] = True, source
    g = G(new.node_tree)
    bsdf = g.n[bsdf.name]
    start = g.n.get(color.BASE) or g.n.get('_light.png')   # PBR copies made before 0.17 lack the reroute
    base = start.outputs[0] if start else bsdf.inputs['Base Color'].links[0].from_socket
    for node in g.n:
        if node.type == 'TEX_IMAGE' and node.image is None:
            node.mute = True
    if kind == 'skin':
        skin(g, bsdf, base, night, 'face' in new.name.lower())
    elif kind == 'hair':
        # KKBP takes accessories worn in the hair for hair: no drawn line on those
        drawn = artist and '_hair_' in new.name.lower().replace('acs_m_hair_', '')
        (artist_hair if drawn else hair)(g, bsdf, base, night, shine)
    elif kind == 'cloth':
        cloth(g, bsdf, base, night)
    else:
        eye(g, bsdf, base, night, kind)
    return new


# ---------------------------------------------------------------- the face

def slots_named(obj, *keys):
    found = {}
    for index, slot in enumerate(obj.material_slots):
        name = slot.material.name.lower() if slot.material else ''
        for key in keys:
            if key in name and 'outline' not in name:
                found.setdefault(key, index)
    return found


def face_attributes(obj):
    """Blush over cheeks and nose, and how much of the blurred normals each vertex takes. Measured on the
    rest mesh, so both follow the animation."""
    left, right, nose, face = 'hitomi_00_cf_ohitomi_l', 'hitomi_00_cf_ohitomi_r', 'noseline', 'cf_m_face_'   # mods name theirs cf_m_face_imas_001...
    slots = slots_named(obj, left, right, nose, face, 'cf_m_body')
    if any(key not in slots for key in (left, right, nose, face)):
        return False
    mesh = obj.data
    points = np.empty(len(mesh.vertices) * 3, np.float32)
    mesh.vertices.foreach_get('co', points)
    points = points.reshape(-1, 3)
    owner = np.empty(len(mesh.polygons), np.int32)
    mesh.polygons.foreach_get('material_index', owner)
    totals, corners = np.empty(len(owner), np.int32), np.empty(len(mesh.loops), np.int32)
    mesh.polygons.foreach_get('loop_total', totals)
    mesh.loops.foreach_get('vertex_index', corners)
    corner_owner = np.repeat(owner, totals)
    part = {key: np.unique(corners[corner_owner == index]) for key, index in slots.items()}
    if any(not len(part[key]) for key in (left, right, nose, face)):
        return False
    eyes = [points[part[key]] for key in (left, right)]
    width = float(np.linalg.norm(eyes[0].mean(0) - eyes[1].mean(0)))
    if width < 1e-4:
        return False

    def spot(centre, across, high, strength):
        away = ((points[:, 0] - centre[0]) / across) ** 2 + ((points[:, 2] - centre[2]) / high) ** 2
        away += (np.maximum(points[:, 1] - centre[1] - .6 * width, 0) / (.2 * width)) ** 2
        return strength * np.exp(-away)
    blush = np.zeros(len(points), np.float32)
    for eyeball in eyes:
        centre = eyeball.mean(0).copy()
        centre[0], centre[2] = centre[0] * 1.06, eyeball[:, 2].min() - .10 * width
        blush = np.maximum(blush, spot(centre, .36 * width, .20 * width, 1.))
    centre = points[part[nose]].mean(0).copy()
    centre[2] = sum(eyeball[:, 2].min() for eyeball in eyes) / 2 - .10 * width
    blush = np.maximum(blush, spot(centre, .55 * width, .13 * width, .62))
    # the blurred normals fade out before the neck, where the body's own begin
    weight = np.zeros(len(points), np.float32)
    weight[part[face]] = 1.
    if 'cf_m_body' in part and len(part['cf_m_body']):
        body = part['cf_m_body']
        tree = kdtree.KDTree(len(body))
        for index in body:
            tree.insert(points[index], int(index))
        tree.balance()
        for index in part[face]:
            weight[index] = min(tree.find(points[index])[2] / (.6 * width), 1.)
    for name, values in ((BLUSH, blush), (FACE, weight)):
        attribute = mesh.attributes.get(name) or mesh.attributes.new(name, 'FLOAT', 'POINT')
        attribute.data.foreach_set('value', values.astype(np.float32))
    return True


def geometry_group(name):
    group = bpy.data.node_groups.new(name, 'GeometryNodeTree')
    for side in ('INPUT', 'OUTPUT'):
        group.interface.new_socket('Geometry', in_out=side, socket_type='NodeSocketGeometry')
    return group, group.nodes.new('NodeGroupInput'), group.nodes.new('NodeGroupOutput')


def add_modifier(obj, name, group):
    modifier = obj.modifiers.new(name, 'NODES')
    modifier.node_group = group


def smooth_normals(obj):
    """Stores the mesh's normals, blurred over its surface, once expression and pose are applied."""
    group = bpy.data.node_groups.get(SMOOTH)
    if group is None:
        group, source, out = geometry_group(SMOOTH)
        n, l = group.nodes, group.links
        blur = n.new('GeometryNodeBlurAttribute')
        blur.data_type = 'FLOAT_VECTOR'
        blur.inputs['Iterations'].default_value = 60
        value = next(s for s in blur.inputs if s.enabled and s.type == 'VECTOR')
        l.new(n.new('GeometryNodeInputNormal').outputs[0], value)
        store = n.new('GeometryNodeStoreNamedAttribute')
        store.data_type, store.domain = 'FLOAT_VECTOR', 'POINT'
        store.inputs['Name'].default_value = SOFT
        l.new(next(s for s in blur.outputs if s.enabled), next(s for s in store.inputs if s.enabled and s.type == 'VECTOR'))
        l.new(source.outputs[0], store.inputs[0])
        l.new(store.outputs[0], out.inputs[0])
    add_modifier(obj, SMOOTH, group)


def separate_layers(obj):
    """Lifts each painted layer of the face a little more than the one under it."""
    level = {}
    for index, slot in enumerate(obj.material_slots):
        if slot.material and slot.material.get('kk_tipo_pbr') == 'decal':
            name = slot.material.name.lower()
            height = next((i + 1 for i, key in enumerate(ORDER) if key in name), 0)
            if height:
                level[index] = height
    if not level:
        return
    group, source, out = geometry_group(f'{LAYERS} · {obj.name}')
    n, l = group.nodes, group.links
    join, rest = n.new('GeometryNodeJoinGeometry'), source.outputs[0]
    index, normal = n.new('GeometryNodeInputMaterialIndex'), n.new('GeometryNodeInputNormal')
    for slot, height in level.items():
        same = n.new('FunctionNodeCompare')
        same.data_type, same.operation = 'INT', 'EQUAL'
        l.new(index.outputs[0], next(s for s in same.inputs if s.enabled and s.name == 'A'))
        next(s for s in same.inputs if s.enabled and s.name == 'B').default_value = slot
        cut = n.new('GeometryNodeSeparateGeometry')
        cut.domain = 'FACE'
        l.new(rest, cut.inputs[0])
        l.new(same.outputs[0], cut.inputs[1])
        push = n.new('ShaderNodeVectorMath')
        push.operation = 'SCALE'
        l.new(normal.outputs[0], push.inputs[0])
        push.inputs['Scale'].default_value = LIFT * height
        move = n.new('GeometryNodeSetPosition')
        l.new(cut.outputs[0], move.inputs[0])
        l.new(push.outputs[0], move.inputs['Offset'])
        l.new(move.outputs[0], join.inputs[0])
        rest = cut.outputs[1]
    l.new(rest, join.inputs[0])
    l.new(join.outputs[0], out.inputs[0])
    add_modifier(obj, LAYERS, group)


# ---------------------------------------------------------------- Studio's ink

def ink_group():
    """character_outline's node group without the faces of no width."""
    from . import character_outline as contorno
    group = bpy.data.node_groups.get(INK)
    if group is not None:
        return group
    group = contorno.node_group().copy()
    group.name = INK
    n, l = group.nodes, group.links
    cut = next(x for x in n if x.bl_idname == 'GeometryNodeSeparateGeometry')
    width = n.new('GeometryNodeInputNamedAttribute')
    width.data_type = 'FLOAT'
    width.inputs['Name'].default_value = contorno.WIDTH
    wide = n.new('FunctionNodeCompare')
    wide.data_type, wide.operation = 'FLOAT', 'GREATER_THAN'
    l.new(next(s for s in width.outputs if s.enabled), next(s for s in wide.inputs if s.enabled and s.name == 'A'))
    next(s for s in wide.inputs if s.enabled and s.name == 'B').default_value = .06
    both = n.new('FunctionNodeBooleanMath')
    both.operation = 'AND'
    if cut.inputs['Selection'].is_linked:
        l.new(cut.inputs['Selection'].links[0].from_socket, both.inputs[0])
    else:
        both.inputs[0].default_value = True
    l.new(wide.outputs[0], both.inputs[1])
    l.new(both.outputs[0], cut.inputs['Selection'])
    return group


def outlines(meshes):
    from . import character_outline as contorno
    return [(mesh, child) for mesh in meshes for child in mesh.children if child.get(contorno.SOURCE) == mesh.name]


def build_outlines(rig, meshes, root):
    """Studio's outline objects from the dump, as Original mode makes them. Returns a note when it cannot."""
    import json
    from pathlib import Path
    from . import studio_scenery, scenery_xukmi, character_outline as contorno, character_pbr, character_shaders as ps
    sources = character_pbr.studio_sources(rig)
    if sources is None:
        return 'no ink outline: Studio\'s material dump is missing (EXPORT ALL)'
    if root is None:
        return 'no ink outline: Studio\'s scenery is missing'
    folder = Path(bpy.path.abspath(root[studio_scenery.PROP]))
    if not (folder / 'escena.json').is_file():
        return f'no ink outline: missing {folder / "escena.json"}'
    data = json.loads((folder / 'escena.json').read_text(encoding='utf-8-sig'))
    dump_folder = Path(bpy.path.abspath(rig[ps.FOLDER]))
    dump = sources[0].data
    # Studio's light ramp is one of the scenario's textures: its group must exist before the character's builder
    scenery_xukmi.ramp_group(studio_scenery.MaterialBuilder(folder, data, 'original', root.name),
                               scenery_xukmi.settings(data))
    merged = dict(data, materiales=dump['materiales'], texturas=dump['texturas'])
    builder = studio_scenery.MaterialBuilder(dump_folder, merged, 'original', root.name)
    builder.sources = ps.scenario_lights(root, data)
    builder.sun_index, builder.xukmi_light, builder.xukmi_points = None, False, []
    builder.light_indices, builder.shadow_source = (), None
    assigned, shown = {}, {}
    for obj in meshes:
        for slot in obj.material_slots:
            material = character_pbr.original_material(slot.material) if slot.material else None
            info, renderer = color.dump_entry(material, sources)
            if info is None:
                continue
            assigned.setdefault(obj, {})[slot.slot_index] = info
            shown[obj] = shown.get(obj, False) or renderer.get('visible', True)
    ps.show_alternates(bpy.context.scene, {obj: seen for obj, seen in shown.items() if obj.get('alt')})
    had = {obj for obj in assigned if contorno.PREVIOUS in obj}
    contorno.apply(assigned, builder, dump_folder, ps.UV_NAMES['UVMap'], ps.retarget_uv)
    for obj in assigned:     # character_pbr already keeps KKBP's own outline flags
        if obj not in had and contorno.PREVIOUS in obj:
            del obj[contorno.PREVIOUS]
    return None


def ink(rig, meshes, root):
    from . import character_outline as contorno
    try:
        note = build_outlines(rig, meshes, root)
    except (OSError, RuntimeError, KeyError, IndexError, TypeError, ValueError) as error:
        note = f'incomplete ink outline: {error}'   # the rest of the style does not depend on it
    if note and not outlines(meshes):
        # without Studio's data (a character of KKBP alone) the lines come from its own materials
        from . import character_kkbp
        try:
            if character_kkbp.ink(rig, meshes):
                note = None if root is None else note.replace('no ink outline', 'simplified ink outline')
        except (RuntimeError, KeyError, IndexError, TypeError, ValueError) as error:
            note = f'incomplete ink outline: {error}'
    for mesh, line in outlines(meshes):
        modifier = line.modifiers.get(contorno.MODIFIER)
        if modifier is None:
            continue
        inputs = {item.name: item.identifier for item in modifier.node_group.interface.items_tree
                  if getattr(item, 'in_out', '') == 'INPUT'}
        width = contorno_input(modifier, inputs['Grosor'])
        modifier.node_group = ink_group()
        contorno.set_input(modifier, inputs['Fuente'], mesh)
        contorno.set_input(modifier, inputs['Grosor'], width * (SKIN_INK if 'body' in mesh.name.lower() else 1.))
        modifier.show_render = modifier.show_viewport = True
        if INK_FLAGS not in line:
            line[INK_FLAGS] = [width, int(line.visible_diffuse), int(line.visible_glossy)]
        line.hide_render = line.hide_viewport = False
        line.visible_shadow = line.visible_diffuse = line.visible_glossy = False
        for slot in line.material_slots:
            if slot.material:
                cull(slot.material)
    return note


def ink_width(meshes, amount):
    """The ink times amount; 0 takes it off. Live."""
    from . import character_outline as contorno
    for mesh, line in outlines(meshes):
        modifier = line.modifiers.get(contorno.MODIFIER)
        if modifier is None or INK_FLAGS not in line:
            continue
        modifier.show_render = modifier.show_viewport = amount > 0
        width = line[INK_FLAGS][0] * (SKIN_INK if 'body' in mesh.name.lower() else 1.) * amount
        for item in modifier.node_group.interface.items_tree:
            if getattr(item, 'in_out', '') == 'INPUT' and item.name == 'Grosor':
                contorno.set_input(modifier, item.identifier, width)
        line.update_tag()


def contorno_input(modifier, identifier):
    holder = getattr(getattr(modifier, 'properties', None), 'inputs', None)
    if holder is not None and hasattr(holder, identifier):
        return getattr(holder, identifier).value
    return modifier[identifier]


def cull(material):
    """Cycles has no back face culling: the hull is transparent from behind."""
    g = G(material.node_tree)
    if any(node.label == CULL for node in g.n):
        return
    out = next((n for n in g.n if n.type == 'OUTPUT_MATERIAL' and n.is_active_output), None)
    if out is None or not out.inputs[0].is_linked:
        return
    mix = g.node('MixShader', label=CULL)
    g.put(mix.inputs[0], g.node('NewGeometry', label=CULL).outputs['Backfacing'])
    g.l.new(out.inputs[0].links[0].from_socket, mix.inputs[1])
    g.l.new(g.node('BsdfTransparent', label=CULL).outputs[0], mix.inputs[2])
    g.l.new(mix.outputs[0], out.inputs[0])


def uncull(material):
    tree = material.node_tree
    mix = next((n for n in tree.nodes if n.label == CULL and n.type == 'MIX_SHADER'), None)
    if mix is None:
        return
    source = mix.inputs[1].links[0].from_socket if mix.inputs[1].is_linked else None
    for link in list(mix.outputs[0].links):
        if source is not None:
            tree.links.new(source, link.to_socket)
    for node in [n for n in tree.nodes if n.label == CULL]:
        tree.nodes.remove(node)


def restore_ink(meshes):
    from . import character_outline as contorno
    for mesh, line in outlines(meshes):
        if INK_FLAGS not in line:
            continue
        width, diffuse, glossy = line[INK_FLAGS]
        modifier = line.modifiers.get(contorno.MODIFIER)
        if modifier is not None:
            modifier.show_render = modifier.show_viewport = True
            modifier.node_group = contorno.node_group()
            for item in modifier.node_group.interface.items_tree:
                if getattr(item, 'in_out', '') == 'INPUT' and item.name in ('Fuente', 'Grosor'):
                    contorno.set_input(modifier, item.identifier, mesh if item.name == 'Fuente' else width)
        line.visible_diffuse, line.visible_glossy = bool(diffuse), bool(glossy)
        for path in ('hide_render', 'hide_viewport'):
            line.driver_remove(path)
        line.hide_render = line.hide_viewport = True
        for slot in line.material_slots:
            if slot.material:
                uncull(slot.material)
        del line[INK_FLAGS]
    from . import character_kkbp
    character_kkbp.remove_ink(meshes)


# ---------------------------------------------------------------- light

def camera_background(root):
    """The colour Studio's camera clears to, or None when it shows a sky."""
    import json
    from pathlib import Path
    from . import studio_scenery
    if root is None:
        return None
    path = Path(bpy.path.abspath(root[studio_scenery.PROP])) / 'escena.json'
    try:
        camera = json.loads(path.read_text(encoding='utf-8-sig')).get('camara') or {}
    except (OSError, ValueError):
        return None
    if camera.get('limpiar') not in ('Color', 'SolidColor') or not camera.get('fondo'):
        return None
    return tuple(studio_scenery.linear_color(camera['fondo'])[:3])


NIGHT_OWN = .08   # what a night keeps of the maps' own light


def set_world(scene, night, root):
    """A copy of the scene's world: Studio's background behind the characters, or a violet night."""
    from . import studio_scenery
    restore_world(scene)
    before = scene.world
    if before is None or before.node_tree is None:
        return
    output = next((n for n in before.node_tree.nodes if n.type == 'OUTPUT_WORLD' and n.is_active_output), None)
    behind = None if night else camera_background(root)
    if output is None or not output.inputs[0].is_linked or not night and behind is None:
        return
    world = before.copy()
    world.name, world[WORLD] = 'Anime world', True
    scene[WORLD_BEFORE], scene.world = before, world
    g = G(world.node_tree)
    if night:
        for node in [n for n in g.n if n.type == 'BACKGROUND']:
            for socket in node.inputs[:2]:
                for link in list(socket.links):
                    g.l.remove(link)
            node.inputs[0].default_value, node.inputs[1].default_value = (.10, .045, .20, 1), .42
        world.light_settings.ao_factor *= NIGHT_OWN
        if studio_scenery.OWN_LIGHT in scene:
            scene[studio_scenery.OWN_LIGHT] = NIGHT_OWN
        return
    output = g.n[output.name]
    flat = g.node('Background')
    flat.inputs[0].default_value = (*behind, 1)
    mix = g.node('MixShader')
    g.put(mix.inputs[0], g.node('LightPath').outputs['Is Camera Ray'])
    g.l.new(output.inputs[0].links[0].from_socket, mix.inputs[1])
    g.l.new(flat.outputs[0], mix.inputs[2])
    g.l.new(mix.outputs[0], output.inputs[0])


def restore_world(scene):
    from . import studio_scenery
    if scene.world is not None and WORLD in scene.world and scene.get(WORLD_BEFORE) is not None:
        ours, scene.world = scene.world, scene[WORLD_BEFORE]
        if ours.users == 0:
            bpy.data.worlds.remove(ours)
    if WORLD_BEFORE in scene:
        del scene[WORLD_BEFORE]
    if studio_scenery.OWN_LIGHT in scene:
        scene[studio_scenery.OWN_LIGHT] = 1.


def dim_scene(scene, left=.035, tone=(.45, .42, 1.)):
    """Less light from the scene's own lamps. tone None: each keeps its colour."""
    for obj in scene.objects:
        if obj.type == 'LIGHT' and LAMP not in obj and not obj.get(FILL) and DIMMED not in obj:
            obj[DIMMED] = [obj.data.energy, *obj.data.color]
            obj.data.energy *= left
            if tone is not None:
                obj.data.color = tone


def dim_world(scene, left):
    """Less light from the world, on a copy that restore_world takes away."""
    before = scene.world
    if before is None or before.node_tree is None:
        return
    if WORLD not in before:
        world = before.copy()
        world.name, world[WORLD] = 'Anime world', True
        scene[WORLD_BEFORE], scene.world = before, world
    for node in scene.world.node_tree.nodes:
        if node.type == 'BACKGROUND' and not node.inputs[1].is_linked:
            node.inputs[1].default_value *= left


def undim_scene(scene):
    for obj in scene.objects:
        if obj.type == 'LIGHT' and DIMMED in obj:
            energy, *tone = obj[DIMMED]
            obj.data.energy, obj.data.color = energy, tone
            del obj[DIMMED]


def night_lamps(scene, rig, meshes):
    """Warm key, red rim and cold fill on the character alone, and a violet stain on the wall."""
    from .scenery_light import linked
    bone = next((name for name in HEADS if name in rig.pose.bones), None)
    if bone is None:
        return
    head = rig.matrix_world @ rig.pose.bones[bone].head
    right, up, back = camera_axes(scene)
    mine = linked('Anime light · ' + rig.name, meshes)
    for role, name, offset, size, power, tone, only in (
            ('key', 'Principal', back * .50 - right * .62 + up * .52, .45, 9., (1., .80, .66), True),
            ('rim', 'Contraluz', right * .62 - back * .42 + up * .30, .35, 15., (1., .24, .40), True),
            ('fill', 'Pared', right * .95 - back * .15 + up * .55, .5, 3.2, (.75, .16, .55), False),
            ('fill', 'Cold fill', back * .35 + right * .75 - up * .10, .7, 2.2, (.42, .36, 1.), True)):
        data = bpy.data.lights.new(f'{name} · {rig.name}', 'AREA')
        data.shape, data.size, data.energy, data.color = 'DISK', size, power, tone
        lamp = bpy.data.objects.new(data.name, data)
        lamp[LAMP], lamp[ROLE], lamp[POWER] = rig, role, power
        scene.collection.objects.link(lamp)
        lamp.location = head + offset
        lamp.rotation_euler = (-offset).to_track_quat('-Z', 'Y').to_euler()
        if only:
            lamp.light_linking.receiver_collection = mine


# ---------------------------------------------------------------- per character

def is_anime(rig):
    return STYLE in rig


def is_artist(rig):
    return STYLE in rig and rig[STYLE][-1] == ARTIST


def apply(scene, rig, root=None, light='ESCENA', shine=.6, artist=False, side=1.):
    """Restyles a KKBP character for Cycles. artist: with the hair of the Artist mode. side -1: key light from the
    right of the shot. Returns (materials, notes)."""
    from . import scenery_post, character_pbr
    restore(rig)
    meshes = character_pbr.rig_meshes(scene, rig)
    character_pbr.to_pbr(meshes)
    night, notes, made = light == 'NOCHE', [], {}
    aim(scene, night, side)
    head = next((rig.pose.bones[name].head for name in HEADS if name in rig.pose.bones), Vector())
    scene[TONE_KEY] = (1., 1., 1.) if night else studio_tone(root, rig.matrix_world @ head)
    set_tone(scene, getattr(getattr(scene, 'kkbridge_escenario', None), 'anime_tone', TONE_AMOUNT))
    for obj in meshes:
        for slot in obj.material_slots:
            source = slot.material
            if source is None or ORIGINAL not in source or ANIME in source:
                continue
            if source not in made:
                made[source] = restyle(source, night, shine, artist)
            if made[source] is not None:
                source.use_fake_user = True
                slot.material = made[source]
        if any(slot.material and ANIME in slot.material for slot in obj.material_slots):
            separate_layers(obj)
            if face_attributes(obj):
                smooth_normals(obj)
    count = sum(new is not None for new in made.values())
    if not count:
        restore(rig)
        return 0, ['has no KKBP materials to convert']
    rig[STYLE] = [light, str(shine)] + [ARTIST] * artist
    note = ink(rig, meshes, root)
    if note:
        notes.append(note)
    character_pbr.portrait_fill(scene, rig, meshes)
    character_pbr.fill_visibility(rig, not night)
    scenery_post.refresh_characters(scene)
    settings = getattr(scene, 'kkbridge_escenario', None)
    # the night is ours, not Studio's: its day table would undo it
    scenery_post.set_scenery(scene, 0. if night else getattr(settings, 'scenery_filter', 1.))
    set_world(scene, night, root)
    if night:
        dim_scene(scene)
        night_lamps(scene, rig, meshes)
    else:
        undim_scene(scene)
    if scene.render.engine == 'CYCLES' and SAMPLES not in scene:
        # most of the image is drawn colour, without noise
        scene[SAMPLES] = scene.cycles.samples
        scene.cycles.samples = min(scene.cycles.samples, 32 if scene.cycles.device == 'CPU' else 96)
    return count, notes


def restore(rig):
    """Back to the character's PBR materials."""
    from . import character_showcase, scenery_post, character_pbr
    parts = [obj for obj in rig.children_recursive if obj.type == 'MESH']
    if STYLE not in rig and not any(slot.material and ANIME in slot.material for obj in parts for slot in obj.material_slots) \
            and not any(modifier.name.startswith(LAYERS) for obj in parts for modifier in obj.modifiers):
        return 0
    count, used = 0, set()
    scenes = [scene for scene in bpy.data.scenes if rig.name in scene.objects]
    meshes = {o for scene in scenes for o in character_pbr.rig_meshes(scene, rig)}
    for obj in meshes:
        for slot in obj.material_slots:
            material = slot.material
            if material is not None and ANIME in material:
                slot.material = material.get(PBR) or material.get(PBR_SOURCE)
                used.add(material)
                count += 1
        for modifier in [m for m in obj.modifiers if m.name.startswith((LAYERS, SMOOTH))]:
            group = modifier.node_group
            obj.modifiers.remove(modifier)
            if group is not None and group.users == 0:
                bpy.data.node_groups.remove(group)
        for name in (BLUSH, FACE):
            if name in obj.data.attributes:
                obj.data.attributes.remove(obj.data.attributes[name])
    for material in used:
        if material.users == 0:
            bpy.data.materials.remove(material)
    restore_ink(meshes)
    for lamp in [o for o in bpy.data.objects if o.type == 'LIGHT' and o.get(LAMP) == rig]:
        data = lamp.data
        bpy.data.objects.remove(lamp)
        bpy.data.lights.remove(data)
    character_pbr.fill_visibility(rig, True)
    if STYLE in rig:
        del rig[STYLE]
    for scene in scenes:
        if not any(is_anime(o) for o in scene.objects if o.type == 'ARMATURE'):
            restore_world(scene)
            scenery_post.set_scenery(scene, getattr(getattr(scene, 'kkbridge_escenario', None), 'scenery_filter', 1.))
            undim_scene(scene)
            if SIDE in scene:
                del scene[SIDE]
            if SAMPLES in scene:
                scene.cycles.samples = scene[SAMPLES]
                del scene[SAMPLES]
        # not the same: the first of two Showcase characters may already be in Anime
        if not any(character_showcase.finished(o) for o in scene.objects if o.type == 'ARMATURE'):
            character_showcase.finish_off(scene)
    return count


def characters(context, wanted=None):
    """The KKBP rigs of the selection, or every one of the scene without a selection."""
    from . import character_pbr
    rigs = {obj.find_armature() for obj in character_pbr.character_meshes(context)} - {None}
    if not rigs:
        rigs = {obj.find_armature() for obj in context.scene.objects if obj.type == 'MESH' and any(
            slot.material and (ORIGINAL in slot.material or slot.material.name.startswith('KK '))
            for slot in obj.material_slots)} - {None}
    return sorted((rig for rig in rigs if wanted is None or wanted(rig)), key=lambda o: o.name)


class KKBRIDGE_OT_character_anime(bpy.types.Operator):
    bl_idname = 'kkbridge.character_anime'
    bl_label = 'Apply style'
    bl_description = ('Gives the characters the look chosen above and shows the scene in Cycles. '
                      'On the selected characters, or all of them if none is selected. '
                      'The light is oriented with the camera: press it again if you move it')
    bl_options = {'REGISTER', 'UNDO'}

    rig: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})   # one character by name, whatever is selected

    @classmethod
    def poll(cls, context):
        from . import character_kkbp
        # without a scenery the operator itself switches to Cycles
        return context.mode == 'OBJECT' and (context.scene.render.engine == 'CYCLES'
                                             or character_kkbp.without_scene(context.scene))

    def execute(self, context):
        from . import character_kkbp, studio_scenery, character_shaders as ps
        settings = context.scene.kkbridge_escenario
        rigs = [context.scene.objects[self.rig]] if self.rig in context.scene.objects else characters(context)
        if not rigs:
            self.report({'ERROR'}, 'There are no KKBP characters in the scene.')
            return {'CANCELLED'}
        done, notes = 0, []
        for rig in rigs:
            if any(slot.material and ps.STUDIO in slot.material for obj in ps.meshes_of(rig) for slot in obj.material_slots):
                ps.restore(rig)
            root = ps.scenario_root(context.scene, bpy.path.abspath(rig[ps.FOLDER])) if ps.FOLDER in rig else None
            if root is None:
                root = next(iter(studio_scenery.scenario_tree(context.scene)[0]), None)
            count, extra = character_kkbp.style(context, context.scene, rig, settings.character_style, root)
            done += bool(count)
            notes += [f'{rig.name}: {note}' for note in extra]
        for note in notes:
            self.report({'WARNING'}, note)
        name = context.scene.kkbridge_escenario.bl_rna.properties['character_style'].enum_items[settings.character_style].name
        self.report({'INFO'}, f'{name} style on {done} character(s).')
        return {'FINISHED'} if done else {'CANCELLED'}


class KKBRIDGE_OT_character_anime_off(bpy.types.Operator):
    bl_idname = 'kkbridge.character_anime_off'
    bl_label = 'Back to Realistic'
    bl_description = 'Takes off the look: its lights and its background go away, and the realistic (PBR) materials stay'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and any(is_anime(o) for o in context.scene.objects if o.type == 'ARMATURE')

    def execute(self, context):
        rigs = characters(context, is_anime)
        for rig in rigs:
            restore(rig)
        self.report({'INFO'}, f'{len(rigs)} character(s) back to Realistic.')
        return {'FINISHED'}


CLASSES = (KKBRIDGE_OT_character_anime, KKBRIDGE_OT_character_anime_off)
