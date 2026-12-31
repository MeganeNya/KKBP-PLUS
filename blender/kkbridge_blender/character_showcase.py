"""Cycles mode "Showcase": the character lit like a finished 3D illustration.

Anime mode draws most of the picture (emission) and lets the lamps add a little. Here it is the other way round:
real lights shape the character and only a base of drawn colour stays, so shadows never turn grey.
- skin with soft red scattering and a satin highlight, hair with a broad highlight along the strands, cloth with a
  fine weave and fuzz at the edges, wet eyes that reflect the key light;
- a key light, a fill and two rim lights in the scene's own colours, on the character alone;
- the scene's glowing items shine more and light what is around them;
- the camera focuses on the eyes, with wide bloom and more contrast.

It is built on Anime mode (face normals, separated layers, Studio's ink), and character_toon.restore() removes both.

The other finished styles, Reference (character_reference) and Manual (character_manual), are a Look for apply():
their own shaders, lamps and picture on the same construction.
"""
import colorsys
import functools
import json
from pathlib import Path
from typing import NamedTuple

import bpy
from mathutils import Matrix, Vector

from . import character_toon as anime
from . import character_colour as color
from .character_toon import ANIME, G, HEADS, LAMP, PBR, POWER, ROLE, STYLE
from .character_pbr import ORIGINAL

NAME = 'SHOWCASE'
FINISHED = {NAME: 'Showcase', 'REFERENCE': 'Reference', 'MANUAL': 'Manual'}   # the styles made here, as in the panel
CHANGED = 'kk_finished_look'      # on the scene: its picture is one of theirs
FOCUS = 'kk_focus_character'      # on the scene: whose eyes the camera focuses on
BACKDROP = 'Darker backdrop'      # node of the compositor with how much
CAMERA = 'kk_camara_previa'       # on the scene: what the camera had before
NEON = 'kk_neon_previo'           # on a scenery material: its glow before
WEAVE = 'KK · Tela'
FUR = ('kedama', 'fur', 'moko', 'boa', 'fuwa')
COOL, WARM = (.20, .62, 1.), (1., .20, .55)
BLOOM = .34, .08                   # in a dark scene, in a very bright one
ALONE = .20, .10                   # bloom and vignette around a character without a CharaStudio scene
VIGNETTE = .16
TINT = .45                         # how much of a strongly coloured scene light the character takes


class Look(NamedTuple):
    """What sets a finished style apart. Whatever is None is Showcase's own."""
    name: str = NAME
    skin: object = None         # shaders, called as the ones of this module
    hair: object = None
    cloth: object = None
    fur: object = None
    eye: object = None
    plan: object = None         # the lamps, as plan()
    dials: object = None        # called with (g, bsdf) once a material is ready
    light: str = 'ESCENA'       # character_toon.LIGHTS
    side: float = 1.            # -1: key light from the right of the shot
    accents: object = None      # colours of the two rim lights; None: the scene's
    power: dict = {}            # role of a lamp -> times its designed energy
    outline: float = 1.
    blur: float = .015          # diameter of the disc of a far light, as a share of the picture's width; 0: no focus
    glow: float = 1.6           # the scene's glowing items, times Studio's
    bloom: float = 1.
    eased: bool = True          # less bloom in a very bright scene
    vignette: float = 1.
    contrast: str = 'vistoso'   # scenery_post.AGX_LOOKS
    dark: float = 0.            # how much darker everything behind the characters gets


# ---------------------------------------------------------------- materials

def weave(g, uv_map='uv_main', scale=420.):
    """Height of a fine cloth weave, in the character's own UVs."""
    uv = g.node('UVMap', uv_map=uv_map).outputs[0]
    waves = []
    for axis in ('X', 'Y'):
        wave = g.node('TexWave', wave_type='BANDS', bands_direction=axis)
        g.put(wave.inputs['Vector'], uv)
        wave.inputs['Scale'].default_value = scale / 20.
        wave.inputs['Distortion'].default_value = .6
        wave.inputs['Detail'].default_value = 1.
        waves.append(wave.outputs['Fac'])
    return g.f('MULTIPLY', waves[0], waves[1])


def deepen(g, colour, power):
    """More body for colours, whites untouched: AgX washes bright pastels out."""
    node = g.node('Gamma')
    g.put(node.inputs['Color'], colour)
    node.inputs['Gamma'].default_value = power
    return node.outputs[0]


def bump(g, height, strength, distance, normal=None):
    node = g.node('Bump')
    node.inputs['Strength'].default_value = strength
    node.inputs['Distance'].default_value = distance
    g.put(node.inputs['Height'], height)
    if normal is not None:
        g.put(node.inputs['Normal'], normal)
    return node.outputs[0]


def surface(g, bsdf, colour, drawn, glow, **values):
    """colour answers to the lights; glow * drawn is what stays without any."""
    sockets = bsdf.inputs
    if g.tint != (1., 1., 1.):
        glow = g.mix('MULTIPLY', 1., glow, (*g.tint, 1.))
    for name in ('Base Color', 'Emission Color', 'Emission Strength', 'Normal', 'Tangent', 'Roughness'):
        for link in list(sockets[name].links):
            g.l.remove(link)
    g.put(sockets['Base Color'], colour)
    g.put(sockets['Emission Color'], glow)
    defaults = {'Emission Strength': drawn, 'Roughness': .6, 'Specular IOR Level': .3, 'Coat Weight': 0.,
                'Sheen Weight': 0., 'Subsurface Weight': 0., 'Anisotropic': 0., 'Anisotropic IOR Level': 0.}
    for name, value in {**defaults, **{k.replace('_', ' '): v for k, v in values.items()}}.items():
        if name in sockets:
            g.put(sockets[name], value)


def rim_glow(g, normal, colour, amount, low=.45, high=.95):
    """A soft halo at the silhouette, on the side of the rim light."""
    edge = g.f('MULTIPLY', g.step(g.facing(), low, high), g.step(g.dot(normal, g.aim('Contraluz')), -.2, .7))
    return g.mix('MULTIPLY', 1., (*colour, 1.), g.f('MULTIPLY', edge, amount))


def skin(g, bsdf, base, face, accents):
    normal = g.node('NewGeometry').outputs['Normal']
    if face:
        soft = g.node('Attribute', attribute_name=anime.SOFT).outputs['Vector']
        world = g.node('VectorTransform', vector_type='NORMAL', convert_from='OBJECT', convert_to='WORLD')
        g.put(world.inputs[0], soft)
        weight = g.f('MULTIPLY', g.node('Attribute', attribute_name=anime.FACE).outputs['Fac'], .9)
        normal = g.v('NORMALIZE', g.v('ADD', g.v('SCALE', normal, g.f('SUBTRACT', 1., weight)),
                                      g.v('SCALE', world.outputs[0], weight)))
    base = g.mix('MULTIPLY', 1., g.hsv(base, 1.22, .93), (1., .90, .87))
    if face:
        blush = g.node('Attribute', attribute_name=anime.BLUSH).outputs['Fac']
        base = g.mix('MULTIPLY', g.f('MULTIPLY', blush, .62), base, (1.05, .44, .42))
    # the drawn base turns rose where the key light does not reach
    lit = g.step(g.dot(normal, g.aim('Principal')), -.45, .85)
    glow = g.mix('MULTIPLY', 1., base, g.ramp(lit, ((0, (.62, .25, .27)), (.5, (.95, .62, .58)), (1, (1., .92, .88))),
                                              'B_SPLINE'))
    glow = g.mix('ADD', 1., glow, rim_glow(g, normal, (1., .40, .42), .55))
    surface(g, bsdf, base, .34 if face else .24, glow, Roughness=.44, Specular_IOR_Level=.36, Coat_Weight=.10,
            Coat_Roughness=.28, Subsurface_Weight=.22, Subsurface_Radius=(1., .32, .20), Subsurface_Scale=.012,
            Normal=normal)


def hair(g, bsdf, base, shine, accents):
    normal = g.node('NewGeometry').outputs['Normal']
    uv = g.node('UVMap', uv_map='uv_main').outputs[0]

    def strands(across, along, seed):
        place = g.node('Mapping')
        g.put(place.inputs[0], uv)
        place.inputs['Scale'].default_value = (across, along, 1)
        place.inputs['Location'].default_value = (seed, seed, 0)
        noise = g.node('TexNoise')
        noise.inputs['Scale'].default_value, noise.inputs['Detail'].default_value = 1, 2
        g.put(noise.inputs['Vector'], place.outputs[0])
        return noise.outputs[0]
    fine, lock = strands(560, 1.2, 3.), strands(170, .9, 14.)
    base = g.hsv(base, 1.02, .70)
    base = g.mix('MULTIPLY', g.step(lock, .36, .60, .40, 0.), base, (.58, .42, .48))
    base = g.mix('SCREEN', g.step(fine, .52, .70, 0., .16), base, g.mix('MULTIPLY', 1., base, (1.3, 1.1, 1.)))
    # a band of light around the head, broken lock by lock, in the hair's own colour
    jitter = g.f('MULTIPLY', g.f('SUBTRACT', lock, .5), .42)
    height = g.f('ADD', g.dot(normal, g.aim('Arriba')), jitter)
    band = g.f('SUBTRACT', 1., g.step(g.f('ABSOLUTE', g.f('SUBTRACT', height, .50)), .02, .20))
    band = g.f('MULTIPLY', g.f('MULTIPLY', band, g.step(fine, .38, .60, .35, 1.)),
               g.step(g.dot(normal, g.aim('Cámara')), .10, .70))
    band = g.f('MULTIPLY', band, shine)
    lit = g.step(g.dot(normal, g.aim('Principal')), -.35, .95)
    glow = g.mix('MULTIPLY', 1., base, g.ramp(lit, ((0, (.40, .26, .38)), (1, (1., .95, .92))), 'EASE'))
    glow = g.mix('ADD', 1., glow, g.mix('MULTIPLY', 1., g.mix('SCREEN', .35, base, (1., .86, .76)),
                                        g.f('MULTIPLY', band, 1.5)))
    glow = g.mix('ADD', 1., glow, rim_glow(g, normal, accents[0], .9, .50, .95))
    relief = bump(g, fine, .10, .002)
    surface(g, bsdf, base, .30, glow, Roughness=.58, Specular_IOR_Level=.12, Sheen_Weight=.04, Sheen_Roughness=.5,
            Normal=relief)


def cloth(g, bsdf, base, accents):
    kept = bsdf.inputs['Normal'].links[0].from_socket if bsdf.inputs['Normal'].is_linked else None
    normal = g.node('NewGeometry').outputs['Normal']
    base = deepen(g, g.hsv(base, 1.30, 1.08), 1.9)
    # where something blocks the key light, violet instead of grey
    open_ = anime.cast(g, normal, .30, .006, True, .10, clear=.025)
    shade = g.mix('MIX', open_, (.60, .46, 1.04), (1., 1., 1.))
    base = g.mix('MULTIPLY', .8, base, shade)
    lit = g.step(g.dot(normal, g.aim('Principal')), -.45, .85)
    # shadows keep colour: whites fall to lilac, never to grey
    glow = g.mix('MULTIPLY', 1., base, g.ramp(lit, ((0, (.46, .30, .92)), (.5, (.92, .76, 1.08)), (1, (1.02, .98, 1.))),
                                              'EASE'))
    glow = g.mix('MULTIPLY', 1., glow, shade)
    glow = g.mix('ADD', 1., glow, rim_glow(g, normal, accents[0], 1.3, .66, .97))
    surface(g, bsdf, base, .36, glow, Roughness=.62, Specular_IOR_Level=.26, Sheen_Weight=.06, Sheen_Roughness=.35,
            Normal=bump(g, weave(g), .10, .0008, kept))


def fur(g, bsdf, base, accents):
    """Cards of pom-poms and cuffs: they let light through instead of shading each other grey."""
    base = g.mix('SCREEN', .15, g.hsv(base, 1., .92), (1., .95, .97))
    normal = g.node('NewGeometry').outputs['Normal']
    lit = g.step(g.dot(normal, g.aim('Principal')), -.8, .8)
    glow = g.mix('MULTIPLY', 1., base, g.ramp(lit, ((0, (.80, .68, .86)), (1, (1., .96, .97))), 'EASE'))
    glow = g.mix('ADD', 1., glow, rim_glow(g, normal, accents[0], .35))
    surface(g, bsdf, base, .34, glow, Roughness=.9, Specular_IOR_Level=.05, Sheen_Weight=.15, Sheen_Roughness=.3,
            Transmission_Weight=0.)


def eye(g, bsdf, base, kind):
    if kind == 'iris':   # lit from inside at the bottom, darker under the lid
        up = g.dot(g.node('NewGeometry').outputs['Normal'], g.aim('Arriba'))
        colour = g.hsv(base, 1.18, 1.22)
        glow = g.mix('MULTIPLY', 1., colour, g.step(up, -.35, .35, 1.25, .92))
        surface(g, bsdf, g.mix('MULTIPLY', 1., base, (.3,) * 3), 1.12, glow, Roughness=.35, Specular_IOR_Level=.2,
                Coat_Weight=.35, Coat_Roughness=.04)
    elif kind == 'sclera':
        surface(g, bsdf, g.mix('MULTIPLY', 1., base, (.5,) * 3), .62, g.mix('MULTIPLY', 1., base, (.99, .95, .98)),
                Roughness=.3, Specular_IOR_Level=.3)
    else:
        surface(g, bsdf, g.mix('MULTIPLY', 1., base, (.3,) * 3), .8, g.mix('MULTIPLY', 1., base, (.42, .20, .22)))


def restyle(source, shine, accents, tint=(1., 1., 1.), look=Look()):
    """The copy of a PBR material in a finished style; None when it has no texture to start from."""
    kind = source.get('kk_tipo_pbr')
    if kind not in ('skin', 'hair', 'cloth', 'iris', 'sclera', 'decal'):
        return None
    bsdf = next((n for n in source.node_tree.nodes if n.type == 'BSDF_PRINCIPLED' and n.outputs[0].is_linked), None)
    if bsdf is None or not bsdf.inputs['Base Color'].is_linked:
        return None
    new = source.copy()
    new.name = f'{source[ORIGINAL]} · {FINISHED[look.name]}'
    new[ANIME], new[PBR] = True, source
    g = G(new.node_tree)
    g.tint = tint if kind not in ('iris', 'sclera', 'decal') else (1., 1., 1.)
    bsdf = g.n[bsdf.name]
    start = g.n.get(color.BASE) or g.n.get('_light.png')
    base = start.outputs[0] if start else bsdf.inputs['Base Color'].links[0].from_socket
    for node in g.n:
        if node.type == 'TEX_IMAGE' and node.image is None:
            node.mute = True
    name = new.name.lower()
    if kind == 'skin':
        (look.skin or skin)(g, bsdf, base, 'face' in name, accents)
    elif kind == 'hair' and '_hair_' in name.replace('acs_m_hair_', ''):
        (look.hair or hair)(g, bsdf, base, shine, accents)
    elif kind in ('cloth', 'hair'):   # KKBP takes accessories worn in the hair for hair
        furry = any(word in name for word in FUR)
        ((look.fur or fur) if furry else (look.cloth or cloth))(g, bsdf, base, accents)
    else:
        (look.eye or eye)(g, bsdf, base, kind)
    if look.dials:
        look.dials(g, bsdf)
    return new


# ---------------------------------------------------------------- light

def scene_data(root):
    from . import studio_scenery
    if root is None:
        return {}
    try:
        return json.loads((Path(bpy.path.abspath(root[studio_scenery.PROP])) / 'escena.json').read_text(encoding='utf-8-sig'))
    except (OSError, ValueError, KeyError):
        return {}


def accent_colours(root):
    """Two rim colours: the strongest cool and the strongest warm hue among Studio's lamps."""
    from . import studio_scenery
    best = {}
    for info in scene_data(root).get('luces') or []:
        tone = studio_scenery.linear_color(info['color'])[:3]
        hue, saturation, _ = colorsys.rgb_to_hsv(*(min(max(c, 0.), 1.) for c in tone))
        if not info.get('activa', True) or saturation < .35:
            continue
        side = 'cool' if .28 < hue < .78 else 'warm'
        weight = info['intensidad'] * saturation
        if weight > best.get(side, (0.,))[0]:
            best[side] = weight, colorsys.hsv_to_rgb(hue, min(saturation, .85), 1.)
    return best.get('cool', (0, COOL))[1], best.get('warm', (0, WARM))[1]


def light_tint(scene):
    """Colour of the scene's light on the character: white under nearly white light, warm in a warm room."""
    tone = tuple(scene.get(anime.TONE_KEY, (1., 1., 1.)))
    strong = min(max((max(tone) - min(tone) - .2) / .6, 0.), 1.)
    return tuple(1. + (value - 1.) * TINT * strong for value in tone)


def head_of(rig):
    bone = next((name for name in HEADS if name in rig.pose.bones), None)
    return rig.matrix_world @ (rig.pose.bones[bone].head + rig.pose.bones[bone].tail) / 2 if bone else None


def plan(right, up, back, accents, tint):
    """The four lamps: role, name, place from the chest, size, energy and colour."""
    def tinted(tone):
        return tuple(a * b for a, b in zip(tone, tint))
    return (('key', 'Key', back * 1.10 - right * .85 + up * .75, .60, 14.5, tinted((1., .95, .94))),
            ('fill', 'Fill', back * 1.20 + right * .95 - up * .15, 1.4, 3.6, tinted((.62, .46, 1.))),
            ('rim', 'Rim cool', right * .95 - back * .95 + up * .50, .50, 30., accents[0]),
            ('rim', 'Rim warm', right * -1.0 - back * .90 + up * .35, .50, 14., accents[1]))


def lamps(scene, rig, meshes, lights):
    """Puts the lamps of a plan around the character, for it alone."""
    from .scenery_light import linked
    head = head_of(rig)
    if head is None or not lights:
        return
    mine = linked('Showcase light · ' + rig.name, meshes)
    chest = head - Vector((0, 0, .30))
    for role, name, offset, size, power, tone in lights:
        data = bpy.data.lights.new(f'{name} · {rig.name}', 'AREA')
        data.shape, data.size, data.energy, data.color = 'DISK', size, power, tone
        lamp = bpy.data.objects.new(data.name, data)
        lamp[LAMP], lamp[ROLE], lamp[POWER] = rig, role, power
        scene.collection.objects.link(lamp)
        lamp.location = chest + offset
        lamp.rotation_euler = (-offset).to_track_quat('-Z', 'Y').to_euler()
        lamp.light_linking.receiver_collection = mine
        lamp.light_linking.blocker_collection = mine
        lamp.visible_camera = False


def lamp_power(scene, power):
    """The lamps of the styles times power[role]. Live."""
    for lamp in scene.objects:
        if lamp.type == 'LIGHT' and lamp.get(LAMP) is not None and POWER in lamp:
            lamp.data.energy = lamp[POWER] * power.get(lamp[ROLE], 1.)


def neon(root, amount):
    """The glow of the scenery's items (light sticks, signs) times amount, for the camera and for the scene. Live."""
    from . import studio_scenery
    if root is None:
        return 0
    count = 0
    for material in {slot.material for obj in root.all_objects if obj.type == 'MESH' for slot in obj.material_slots}:
        if material is None or studio_scenery.UNITY not in material:
            continue
        if NEON in material and NEON in material.node_tree.nodes:
            material.node_tree.nodes[NEON].inputs[1].default_value = amount
            count += 1
            continue
        info = json.loads(material[studio_scenery.UNITY])
        if not info['shader'].startswith('Shader Forge/main_item') or info['valores'].get('_EmissionPower', 0) <= 0:
            continue
        bsdf = next((n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
        strength = bsdf.inputs['Emission Strength'] if bsdf else None
        if strength is None or not strength.is_linked:
            continue
        source = strength.links[0].from_socket
        boost = material.node_tree.nodes.new('ShaderNodeMath')
        boost.operation, boost.name = 'MULTIPLY', NEON
        boost.inputs[1].default_value = amount
        material.node_tree.links.new(source, boost.inputs[0])
        material.node_tree.links.new(boost.outputs[0], strength)
        material[NEON] = True
        count += 1
    return count


def neon_off(root):
    for material in {slot.material for obj in root.all_objects if obj.type == 'MESH' for slot in obj.material_slots}:
        if material is None or NEON not in material:
            continue
        node = material.node_tree.nodes.get(NEON)
        if node is not None:
            source, targets = node.inputs[0].links[0].from_socket, [l.to_socket for l in node.outputs[0].links]
            for target in targets:
                material.node_tree.links.new(source, target)
            material.node_tree.nodes.remove(node)
        del material[NEON]


# ---------------------------------------------------------------- camera

def focus(scene, rig, blur):
    """Focus on the eyes. blur: diameter of the disc of a far light, as a share of the picture's width."""
    camera, head = scene.camera, head_of(rig)
    if camera is None or head is None:
        return
    lens = camera.data
    if CAMERA not in scene:
        scene[CAMERA] = [float(lens.dof.use_dof), lens.dof.focus_distance, lens.dof.aperture_fstop,
                         float(lens.dof.aperture_blades)]
        scene['kk_foco_previo'] = lens.dof.focus_object
    distance = -(camera.matrix_world.inverted() @ head).z - .08
    lens.dof.use_dof, lens.dof.focus_object, lens.dof.focus_distance = True, None, distance
    focal = lens.lens / 1000.
    # disc of a point at infinity on the sensor = focal^2 / (N * (distance - focal))
    lens.dof.aperture_fstop = max(focal ** 2 / (blur * lens.sensor_width / 1000. * max(distance - focal, .05)), .1)
    lens.dof.aperture_blades = 0


def focus_off(scene):
    if FOCUS in scene:
        del scene[FOCUS]
    if CAMERA not in scene:
        return
    if scene.camera is not None:
        dof = scene.camera.data.dof
        used, distance, stop, blades = scene[CAMERA]
        dof.use_dof, dof.focus_distance, dof.aperture_fstop = bool(used), distance, stop
        dof.aperture_blades, dof.focus_object = int(blades), scene.get('kk_foco_previo')
    for key in (CAMERA, 'kk_foco_previo'):
        if key in scene:
            del scene[key]


def into_focus(scene, objects):
    """Moves objects along the camera's lines of sight to the plane in focus: same place and size in the picture, but
    sharp. For titles and signs that float in front of the character. Returns how many it moved."""
    camera, count = scene.camera, 0
    eye, inverse = camera.matrix_world.translation.copy(), camera.matrix_world.inverted()
    for obj in objects:
        centre = obj.matrix_world @ (sum((Vector(corner) for corner in obj.bound_box), Vector()) / 8)
        depth = -(inverse @ centre).z
        if depth <= 1e-3:   # behind the camera
            continue
        focus = camera.data.dof.focus_distance
        if camera.data.type == 'ORTHO':   # parallel lines of sight: straight ahead, same size
            ahead = -camera.matrix_world.col[2].to_3d().normalized()
            move = Matrix.Translation(ahead * (focus - depth))
        else:
            move = Matrix.Translation(eye) @ Matrix.Scale(focus / depth, 4) @ Matrix.Translation(-eye)
        obj.matrix_world = move @ obj.matrix_world
        count += 1
    return count


@functools.lru_cache(maxsize=8)
def measured(path, changed):
    """Of a picture: the share that is almost white, and its mean brightness. changed: its date, for the cache."""
    import numpy as np
    image = bpy.data.images.load(path)
    pixels = np.empty(len(image.pixels), dtype=np.float32)
    image.pixels.foreach_get(pixels)
    bpy.data.images.remove(image)
    light = pixels.reshape(-1, 4)[::37, :3] @ np.array((.2126, .7152, .0722))
    return float((light > .85).mean()), float(light.mean())


def brightness(root):
    """measured() on Studio's preview of the scene; an ordinary scene when there is none."""
    from . import studio_scenery
    if root is not None:
        folder = Path(bpy.path.abspath(root[studio_scenery.PROP]))
        for path in (folder / 'preview.png', folder.parent / 'preview.png'):
            if path.is_file():
                return measured(str(path), path.stat().st_mtime)
    return 0., .45


def bloom_for(root):
    """Wide bloom, but less in a very bright scene, where it would veil the character."""
    return BLOOM[0] + (BLOOM[1] - BLOOM[0]) * min(max((brightness(root)[0] - .06) / .14, 0.), 1.)


def darkness_for(root, amount):
    """amount, but less in a scene that is already dark: it must not go black."""
    return amount * min(max((brightness(root)[1] - .10) / .40, 0.), 1.)


def backdrop(scene, amount):
    """Darkens all but the characters, in the compositor: skies and signs that no lamp lights too. It falls by its
    own brightness, so lit whites stay and every hue is kept. Live."""
    from . import scenery_post as post
    tree = scene.compositing_node_group
    if tree is None:
        return
    dial = tree.nodes.get(BACKDROP)
    if dial is not None:
        dial.inputs[0].default_value = amount
        return
    end = next((n for n in tree.nodes if n.type == 'GROUP_OUTPUT'), None)
    if amount <= 0 or end is None or not end.inputs[0].is_linked:
        return
    c, n, image = post.Comp(tree), tree.nodes, end.inputs[0].links[0].from_socket
    matte = n.get(post.MATTE)
    if matte is None:
        layer = scene.view_layers[0]
        layer.use_pass_cryptomatte_asset = True
        matte = n.new('CompositorNodeCryptomatteV2')
        matte.name = matte.label = post.MATTE
        matte.source, matte.scene = 'RENDER', scene
        matte.layer_name = f'{layer.name}.CryptoAsset'
    value = c.math('MULTIPLY', amount, 1.)
    value.node.name = value.node.label = BACKDROP
    # without the pass (some viewports) the mask is empty: rather nothing than a dark character
    seen = n.new('CompositorNodeLevels')
    c.l.new(matte.outputs['Pick'], seen.inputs[0])
    outside = c.math('MULTIPLY', c.math('SUBTRACT', 1., matte.outputs['Matte'], clamp=True),
                     c.math('GREATER_THAN', seen.outputs['Maximum'], 0.))
    grey = n.new('CompositorNodeRGBToBW')
    c.l.new(image, grey.inputs[0])
    fall = c.math('MULTIPLY', c.math('POWER', c.math('MAXIMUM', grey.outputs[0], 1e-4), c.math('MULTIPLY', value, .62)),
                  c.math('MULTIPLY_ADD', value, -.05, 1.))
    c.l.new(c.mix('MIX', outside, image, c.mix('MULTIPLY', 1., image, fall)), end.inputs[0])
    post.refresh_characters(scene)


def darker(scene, root, amount):
    """Less light on the scenery and a darker picture behind the characters. After character_toon.apply, which
    leaves the scene's own light as it was."""
    amount = darkness_for(root, amount)
    if amount > 0:
        anime.dim_scene(scene, 1. - .20 * amount, None)
        anime.dim_world(scene, 1. - .20 * amount)
    backdrop(scene, amount)


def picture(scene, root, look=None):
    """The compositor again: wide bloom and AgX with more contrast, or Cycles' usual one without a look."""
    from . import character_kkbp, studio_scenery, scenery_post
    data = scene_data(root)
    alone = character_kkbp.without_scene(scene) and character_kkbp.SAVED in scene
    if not data and not alone:
        return
    old = scene.compositing_node_group
    if look is None:
        style = dict(bloom=.055, vignette=.08)
    else:
        bloom, vignette = ALONE if alone else (bloom_for(root) if look.eased else BLOOM[0], VIGNETTE)
        style = dict(bloom=bloom * look.bloom, vignette=vignette * look.vignette, look=look.contrast)
    if alone:
        scenery_post.build_improved(scene, **style)
    else:
        effects = dict((data.get('camara') or {}).get('efectos') or {})
        if look is not None and look.blur > 0:
            # the camera already blurs for real: Studio's own blur on top veils the character and frays its edge
            effects.pop('profundidad_campo', None)
        scenery_post.build_improved(
            scene, exposure=0., data=data, folder=root[studio_scenery.PROP], camera_effects=effects,
            filter_scenery=getattr(getattr(scene, 'kkbridge_escenario', None), 'scenery_filter', 1.), **style)
    if old is not None and old != scene.get(character_kkbp.SAVED_COMPOSITOR) and old != scene.compositing_node_group \
            and old.users == 0:
        bpy.data.node_groups.remove(old)


# ---------------------------------------------------------------- per character

def finished(rig):
    """Which of the styles of FINISHED the character has, or None."""
    return rig[STYLE][0] if STYLE in rig and rig[STYLE][0] in FINISHED else None


def focus_on(scene, rig, blur):
    """Focus on the first character that got the style; the others do not take it away."""
    whose = scene.get(FOCUS)
    if whose is None or whose.name not in scene.objects or not finished(whose):
        whose = rig
    if blur <= 0:
        focus_off(scene)
    elif whose == rig:
        focus(scene, rig, blur)
    scene[FOCUS] = whose   # also without focus: the slider of Manual can bring it back


def apply(scene, rig, root=None, shine=.6, look=Look()):
    """Returns (materials, notes)."""
    from . import character_pbr
    count, notes = anime.apply(scene, rig, root, look.light, shine, side=look.side)
    if not count:
        return count, notes
    accents, tint = look.accents or accent_colours(root), light_tint(scene)
    meshes, made = character_pbr.rig_meshes(scene, rig), {}
    for obj in meshes:
        for slot in obj.material_slots:
            drawn = slot.material
            if drawn is None or ANIME not in drawn:
                continue
            if drawn not in made:
                made[drawn] = restyle(drawn[PBR], shine, accents, tint, look)
            if made[drawn] is not None:
                slot.material = made[drawn]
    for drawn in made:
        if drawn.users == 0:
            bpy.data.materials.remove(drawn)
    rig[STYLE] = [look.name, str(shine)]
    lights = (look.plan or plan)(*anime.camera_axes(scene), accents, tint)
    if lights:   # they replace the soft fill light
        character_pbr.fill_visibility(rig, False)
        lamps(scene, rig, meshes, lights)
    lamp_power(scene, look.power)
    if look.outline != 1.:
        anime.ink_width(meshes, look.outline)
    scene[CHANGED] = look.name
    neon(root, look.glow)
    focus_on(scene, rig, look.blur)
    picture(scene, root, look)
    darker(scene, root, look.dark)
    # real light has noise, unlike Anime's drawn colour
    scene.cycles.samples = max(scene.cycles.samples, 64 if scene.cycles.device == 'CPU' else 256)
    return count, notes


def finish_off(scene):
    """Called by character_toon.restore once no character with a finished style is left."""
    if CAMERA not in scene and CHANGED not in scene:   # files saved before 0.19 only have the first
        return
    from . import studio_scenery
    focus_off(scene)
    if CHANGED in scene:
        del scene[CHANGED]
    root = next(iter(studio_scenery.scenario_tree(scene)[0]), None)
    if root is not None:
        neon_off(root)
    picture(scene, root)
