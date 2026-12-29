"""Studio scenario exported by EXPORT SCENE (KKBP Studio Motion): map, free items, lights, camera.

"Original" mode reproduces what CharaStudio renders, in EEVEE:
- Unity's Standard shader on a Principled BSDF (same GGX, same roughness and F0);
- Unity's ambient probe evaluated on the normal, with a fallback to the ambient colour;
- the Studio lights with Unity's intensities (lights in gamma space, sun = pi * colour);
- Koikatsu's own item shaders (main_item, MainItemPlus) as a toon step to their shadow colour, the
  unlit ones (painted skies) as emission, and the additive and alpha ones blended as in Unity;
- spot profiles and range at the surface, separate receiver and shadow masks, animated lights;
- particles as the still the camera saw, additive or alpha blended;
- the camera effects in the compositor (escenario_post.py): vignette, bloom and the colour LUT.
Everything is converted with the KKBridge take matrix, so it lines up with the characters.
"""
import hashlib
import json
import math
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector

from . import catalogo, escenario_luz as luz, reglas_materiales as rules

# Vector properties declared [Gamma] (the catalogue's flag 32):
# Unity's linear renderer turns their xyz into linear like a colour's. Studio Motion's table writes them
# under "vectores", older exports under "colores"; colour_vectors gives the builders them as colours.
GAMMA_VECTORS = {}
for _shader in ('liquids/kk_volume', 'liquids/kk_volumedisplacement', 'xukmi/MainItem', 'xukmi/MainItemAlphaPlus', 'xukmi/MainItemAlphaPlusTess', 'xukmi/MainItemPlus', 'xukmi/MainItemPlusTess', 'xukmi/MainItemStudioAlphaPlus', 'xukmi/MainItemStudioAlphaPlusTess', 'xukmi/MainItemStudioPlus', 'xukmi/MainItemStudioPlusTess'):
    GAMMA_VECTORS[_shader] = ('_ShadowColor',)
for _shader in ('xukmi/EyePlus', 'xukmi/EyePlusTess'):
    GAMMA_VECTORS[_shader] = ('_overcolor1', '_overcolor2', '_shadowcolor')
for _shader in ('xukmi/EyeWPlus', 'xukmi/EyeWPlusTess'):
    GAMMA_VECTORS[_shader] = ('_Color', '_shadowcolor')
for _shader in ('xukmi/HairFrontPlus', 'xukmi/HairFrontPlusReflect', 'xukmi/HairFrontPlusTess', 'xukmi/HairFrontPlusTessReflect', 'xukmi/HairPlus', 'xukmi/HairPlusReflect', 'xukmi/HairPlusTess', 'xukmi/HairPlusTessReflect'):
    GAMMA_VECTORS[_shader] = ('_Color', '_Color2', '_Color3', '_GlossColor', '_LineColor', '_ShadowColor', '_SpecularColor')
for _shader in ('xukmi/MainAlphaPlus', 'xukmi/MainAlphaPlusTess', 'xukmi/MainOpaquePlus', 'xukmi/MainOpaquePlusTess'):
    GAMMA_VECTORS[_shader] = ('_ShadowColor', '_SpecularColor')
for _shader in ('xukmi/SkinPlus', 'xukmi/SkinPlusReflect', 'xukmi/SkinPlusTess', 'xukmi/SkinPlusTessReflect'):
    GAMMA_VECTORS[_shader] = ('_SpecularColor', '_overcolor1', '_overcolor2', '_overcolor3')


UNITY_TO_BLENDER = Matrix(((-1, 0, 0, 0), (0, 0, -1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))
BLENDER_TO_UNITY = UNITY_TO_BLENDER.inverted()
C3 = np.array([[-1, 0, 0], [0, 0, -1], [0, 1, 0]], np.float32)
# Unity's local +Z (forward) and +Y (up), written in the converted local axes.
UNITY_FORWARD = Vector((0, -1, 0))
UNITY_UP = Vector((0, 0, 1))
AMBIENT_GROUP = 'KK · Ambiente Unity'
PROJECTOR_GROUP = 'KK · Proyectores'
VEIL_GROUP = 'KK · Velos'
# View-layer property: 1 in the layers that only add the point lights (emission and veils off there).
LIGHTS_ONLY = 'kk_solo_luces'
DETAIL_ALBEDO = True
# Mod maps carry their own copy of Unity's Standard shader, built in a gamma-space project: in
# CharaStudio's linear renderer that copy still runs its gamma code (detail x2, dielectric F0 0.22,
# ambient light converted to gamma, sqrt specular). Measured on [MHM] Tavern: 11 materials within 2 %.
GAMMA_STANDARD = True
DIELECTRIC_F0 = {True: 0.220916301, False: 0.04}
# Object properties with the lightmap's unity_LightmapST (scale xy, offset zw), read by an Attribute node
LIGHTMAP_SCALE = 'kk_lm_escala'
LIGHTMAP_OFFSET = 'kk_lm_desplazamiento'


def standard_is_gamma(info):
    """Which build of the Standard shader drew this material. Studio Motion 1.10.0+ measures it in the game
    ("prueba_difusa": the share of the albedo a white light falling head-on gives, 0.96 for the game's own
    linear build, 0.78 for a gamma-space copy); without it the old default (gamma, fitted on a mod map)."""
    if 'gamma' in info:
        return bool(info['gamma'])
    probe = info.get('prueba_difusa')
    if isinstance(probe, (int, float)):
        if 0.9 <= probe <= 1.02:
            return False
        if 0.7 <= probe <= 0.86:
            return True
    return GAMMA_STANDARD
DETAIL_DOUBLE = {True: 2.0, False: 4.59479380}
DETAIL_KEYWORDS = ('_DETAIL_MULX2', '_DETAIL_MUL', '_DETAIL_ADD', '_DETAIL_LERP')
# Unity's default "grey" texture (an empty detail albedo slot): 127/255, decoded from sRGB. Measured in Studio:
# albedo x 0.9737 with _DETAIL_MULX2 (0.21223 x 4.5948 = 0.9752).
DEFAULT_GREY = 0.21223
NO_TILING = {'escala': [1, 1], 'desplazamiento': [0, 0]}


def tiling(info, prop):
    """A texture property's tiling and offset, also for an empty slot (Studio Motion 1.11.0 exports those)."""
    return info['texturas'].get(prop) or (info.get('texturas_vacias') or {}).get(prop) or NO_TILING
PROP = 'kk_escenario'           # on the collection: the export folder
UNITY = 'kk_unity'              # on materials and lights: the original Unity values (JSON)
# Shaders that only rework the picture behind them (grab pass: blur, sharpen, mosaic, refraction) or the
# camera's (vignette): nothing of their own to draw, so they are not imported. Matched by prefix.
# Every xukmi/Effects/* is one (vignette, blur, DOF, colour correction...) except the projector.
# DA/FX/CRTEffect: a camera-covering plane in the overlay queue (5000) that reworks the picture (CRT lines);
# drawn as an unknown opaque shader it turned the whole render black.
SCREEN_EFFECTS = ('xukmi/Effects/', 'Custom/Pixelate', 'MeshWaterFX/', 'DA/FX/')
PROJECTORS = ('xukmi/Effects/ProjectorAdd',)
# yamadamod's round shadows (Custom/Blend/Zero_Subtractive): Blend Zero OneMinusSrcColor, so they darken what
# is behind them by the texture times the colour.
LIT_PARTICLE = 'Ethical Motion/Particles/Unity5/Lit Alpha Blend Soft Particle'
SUBTRACTIVE = ('Custom/Blend/Zero_Subtractive',)
# Koikatsu's own toon shaders for items and mod maps: a flat colour, darkened to the shadow colour on the
# side away from the light (Studio's ramp is a hard step at N.L = 0).
KOIKATSU_TOON = ('Shader Forge/main_item', 'Shader Forge/main_skin', 'xukmi/MainItem', 'xukmi/SkinPlus', 'KKUSS', 'KKUTS',
                 'Az/StandardItem', 'Toony Colors Pro 2/', 'Toony Colors Pro 2 / Standard PBS Cull Off')
# Shaders that ignore the lights: the texture times the colour (painted skies, backdrops).
UNLIT = ('Unlit/', 'Shader Forge/UnlitSkybox', 'Shader Forge/main_texture', 'IBL_Shader', 'Skybox/', 'Lightbeam/')
# Unity's font shaders: TextMesh's own and the one Text Plugin (KK_StudioTextPlugin) ships for its signs
TEXT = ('GUI/Text Shader', 'GUI/3D Text Shader')
XRAY = ('HarvexARC/XRay', 'HarvexARC-XRay')
MIRRORS = ('FX/MirrorReflection',)
TOON_STEP = 0.15   # N.L over which the toon step goes from shadow to light (Studio's gt_ramp_02)
# Blender UV layers of Unity's TEXCOORD0-3 (mesh.uv, uv2, uv3, uv4; "uv0"-"uv3" in escena.json)
UV_SETS = ('UVMap', 'UV2', 'UV3', 'UV4')


def receives_shadows(info):
    """Unity's forward path gives the directional light's screen-space shadow only to what draws at queue 2500
    (Geometry and AlphaTest) or before: a material in the transparent queues (main_alpha at 3040, Studio's
    transparency slider at 3000) is lit as if nothing shadowed it."""
    return info.get('cola', 2000) <= 2500


def is_mosaic(shader):
    """A pixelating censor (Custom/Pixelate and the mosaic shaders of mods)."""
    name = shader.lower()
    return name.startswith('fx/censor') or 'pixelate' in name or 'mosaic' in name or 'mozaic' in name


def shader_kind(shader):
    """How the importer draws a Unity shader: projector, effect, particles, standard, toon, unlit, xray or
    mirror. Anything unknown stays 'standard', as before these kinds existed."""
    if shader in ('Xffect/heat_distortion', 'Effects/Distortion/ParticlesCutOut', 'HOTATE/PrismGeom/Front'):
        return 'refraction'
    if shader.startswith('CalmWater/Calm Water') or shader in (
            'StylizedWater/Desktop', 'MeshWaterFX/MWFXBumpDistortWaterBlend'):
        return 'water'
    if shader.startswith(PROJECTORS):
        return 'projector'
    if shader.startswith(SCREEN_EFFECTS) or is_mosaic(shader):   # mods' mosaics too, whatever their prefix
        return 'effect'
    if shader == LIT_PARTICLE or shader.startswith(('Particles/', 'Mobile/Particles/')):
        return 'particles'
    if shader.startswith(SUBTRACTIVE):
        return 'subtract'
    if shader in TEXT:
        return 'text'
    if shader.startswith('Standard'):
        return 'standard'
    from . import escenario_xukmi
    xukmi = escenario_xukmi.kind(shader)
    if xukmi:
        return xukmi
    for kind, prefixes in (('toon', KOIKATSU_TOON), ('unlit', UNLIT), ('xray', XRAY), ('mirror', MIRRORS)):
        if shader.startswith(prefixes):
            return kind
    # a shader without a copy of its own that copies the frame behind it and redraws it changed (refraction,
    # heat haze, CRT lines): nothing of its own to draw. Shaders drawn on purpose above keep their copy.
    if catalogo.grab(shader):
        return 'effect'
    return 'standard'


def first_property(properties, *names):
    """Prefer the conventional slot, keeping the exported name for Timeline and UV transforms."""
    return next((name for name in names if properties.get(name) is not None), names[0])


def main_color_name(info):
    return rules.select(info['colores'], 'tint')


def main_texture_name(info):
    return rules.select(info['texturas'], 'albedo')


def blend_kind(info):
    """How a non-Standard shader blends, read from its name and render queue as Unity's convention goes:
    'add', 'blend' (alpha), 'cut' (alpha test: queue 2450 and a _Cutoff) or 'opaque'."""
    if info['shader'] in BEAM_SHADERS:
        return 'blend'
    name, queue = info['shader'].lower(), info['cola']
    if (name.endswith('_add') or 'additive' in name or name.startswith(('harvexarc/xray', 'harvexarc-xray'))
            or name.startswith('lightbeam/')):   # light shafts are added on top
        return 'add'
    if 'alpha' in name or 'transparent' in name or queue >= 3000:
        return 'blend'
    if queue >= 2450 and '_Cutoff' in info['valores']:   # IBL_Shader sits at 2450 too, but has no cut-off
        return 'cut'
    return 'opaque'


# ---------------------------------------------------------------- helpers

def srgb_to_linear(value):
    value = max(float(value), 0.0)
    if value <= 0.04045:
        return value / 12.92
    if value <= 1.0:
        return ((value + 0.055) / 1.055) ** 2.4
    return value ** 2.2


def linear_color(rgba, alpha=True):
    out = [srgb_to_linear(c) for c in rgba[:3]]
    return out + [rgba[3]] if alpha else out


def colour_vectors(info):
    """info with its shader's [Gamma] vectors (GAMMA_VECTORS) also among its colours, where the builders
    read them (SkinPlus's _overcolor1-3 and _SpecularColor, MainItemPlus's _ShadowColor...)."""
    names = GAMMA_VECTORS.get(info.get('shader'), ())
    vectors, colors = info.get('vectores') or {}, info.get('colores') or {}
    moved = {name: vectors[name] for name in names if name in vectors and name not in colors}
    return dict(info, colores=dict(colors, **moved)) if moved else info


def unity_world(values):
    m = Matrix([values[i:i + 4] for i in range(0, 16, 4)])
    return UNITY_TO_BLENDER @ m @ BLENDER_TO_UNITY


def place(obj, world):
    """obj.matrix_world = world, also for a sheared world: a non-uniform scale under a rotated child (Studio
    items scaled along one axis, whose parts are turned) is no location, rotation and scale, and Blender
    keeps only those. What the decomposition drops goes into the object's own copy of the mesh, normals
    included, so it renders where Unity draws it."""
    location, rotation, scale = world.decompose()
    kept = Matrix.LocRotScale(location, rotation, scale)
    obj.matrix_world = kept
    residual = kept.inverted_safe() @ world
    if max(abs(residual[i][j] - (1.0 if i == j else 0.0)) for i in range(4) for j in range(4)) < 1e-4:
        return
    mesh = obj.data.copy()
    mesh.name = obj.data.name + ' (shear)'
    # build_mesh sets the normals per vertex: read them back per vertex (corner order changes on a flip)
    corners = np.zeros(len(mesh.loops), np.int32)
    mesh.loops.foreach_get('vertex_index', corners)
    normals = np.zeros((len(mesh.vertices), 3), np.float32)
    normals[corners] = np.array([tuple(c.vector) for c in mesh.corner_normals], np.float32).reshape(-1, 3)
    linear = np.array(residual.to_3x3(), np.float32)
    try:
        inverse = np.linalg.inv(linear)
    except np.linalg.LinAlgError:
        # Zero scales occur on hidden props. Keep surviving axes and let
        # Blender recalculate any normals that collapse to zero.
        inverse = np.linalg.pinv(linear, rcond=1e-6)
    normals = normals @ inverse
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-8)
    mesh.transform(residual)
    if residual.to_3x3().determinant() < 0:
        mesh.flip_normals()
    mesh.normals_split_custom_set_from_vertices(normals.tolist())
    obj.data = mesh


def find_scene_folder(folder):
    folder = Path(bpy.path.abspath(str(folder)))
    for candidate in (folder, folder / 'escenario'):
        if (candidate / 'escena.json').is_file():
            return candidate
    return None


def load(folder):
    data = json.loads((folder / 'escena.json').read_text(encoding='utf-8'))
    raw = (folder / 'mallas.bin').read_bytes()
    return data, raw


# ---------------------------------------------------------------- meshes

def build_mesh(name, info, raw):
    n = info['vertices']
    positions = np.frombuffer(raw, np.float32, n * 3, info['posiciones']).reshape(n, 3) @ C3.T
    faces, slots = [], []
    for slot, sub in enumerate(info['submallas']):
        if not sub:
            continue
        offset, count = sub
        tris = np.frombuffer(raw, np.int32, count, offset).reshape(-1, 3)[:, ::-1]  # mirrored axes: flip winding
        keep = (tris[:, 0] != tris[:, 1]) & (tris[:, 1] != tris[:, 2]) & (tris[:, 0] != tris[:, 2])
        faces.append(tris[keep])
        slots.append(np.full(int(keep.sum()), slot, np.int32))
    faces = np.concatenate(faces) if faces else np.zeros((0, 3), np.int32)
    slots = np.concatenate(slots) if slots else np.zeros(0, np.int32)

    mesh = bpy.data.meshes.new(name)
    mesh.vertices.add(n)
    mesh.vertices.foreach_set('co', positions.ravel())
    mesh.loops.add(len(faces) * 3)
    mesh.loops.foreach_set('vertex_index', faces.ravel())
    mesh.polygons.add(len(faces))
    mesh.polygons.foreach_set('loop_start', np.arange(0, len(faces) * 3, 3, dtype=np.int32))
    mesh.polygons.foreach_set('material_index', slots)
    mesh.polygons.foreach_set('use_smooth', np.ones(len(faces), bool))
    corner = faces.ravel()
    for key, layer in zip(('uv0', 'uv1', 'uv2', 'uv3'), UV_SETS):   # uv2 and uv3: Studio Motion 1.6.3+
        if key in info:
            uv = np.frombuffer(raw, np.float32, n * 2, info[key]).reshape(n, 2)
            mesh.uv_layers.new(name=layer).data.foreach_set('uv', uv[corner].ravel())
    if 'colores' in info:
        colors = np.frombuffer(raw, np.uint8, n * 4, info['colores']).reshape(n, 4).astype(np.float32) / 255
        # raw, also for particles: Unity hands vertex colours to the shader unconverted (checked against
        # CharaStudio: the fire's red/green ratio matches only this way)
    else:
        colors = np.ones((n, 4), np.float32)  # what Unity's shaders read when a mesh has no colours
    # Unity hands vertex colours to the shaders untouched: keep them as raw floats.
    mesh.color_attributes.new('Color', 'FLOAT_COLOR', 'POINT').data.foreach_set('color', colors.ravel())
    mesh.update()
    if 'normales' in info:
        normals = np.frombuffer(raw, np.float32, n * 3, info['normales']).reshape(n, 3) @ C3.T
        lengths = np.linalg.norm(normals, axis=1, keepdims=True)
        normals = np.where(lengths > 1e-8, normals / np.maximum(lengths, 1e-8), (0, 0, 1))
        mesh.normals_split_custom_set_from_vertices(normals.tolist())
    return mesh


def fill_uv_sets(mesh, materials):
    """A shader that reads a UV set the mesh lacks still gets coordinates in CharaStudio: "Magic Johnson" has
    only uv0, and the skin colour layers of its Material Editor copy, on TEXCOORD1 and TEXCOORD2, follow uv0
    (KKBP's bake of that material in the game shows them there). A Blender UV Map node of a missing layer
    reads zeros instead, so each set the materials ask for that the mesh lacks becomes a copy of the nearest
    one below it (seen only on meshes with uv0 alone)."""
    needed = {node.uv_map for material in materials if material is not None and material.node_tree
              for node in material.node_tree.nodes if node.type == 'UVMAP'} & set(UV_SETS[1:])
    if not needed or UV_SETS[0] not in mesh.uv_layers:
        return
    uv = None
    for name in UV_SETS[:max(UV_SETS.index(name) for name in needed) + 1]:
        layer = mesh.uv_layers.get(name)
        if layer is not None:
            uv = np.empty(len(mesh.loops) * 2, np.float32)
            layer.data.foreach_get('uv', uv)
        else:
            mesh.uv_layers.new(name=name, do_init=False).data.foreach_set('uv', uv)


# ---------------------------------------------------------------- materials

class Nodes:
    """Small helpers to build node trees: values or sockets are accepted everywhere."""
    def __init__(self, tree):
        self.n, self.l = tree.nodes, tree.links

    def _set(self, socket, value):
        if hasattr(value, 'is_output'):
            self.l.new(value, socket)
        elif isinstance(value, (int, float)) and socket.type == 'RGBA':
            socket.default_value = (value, value, value, 1.0)
        else:
            socket.default_value = value

    def math(self, op, a, b=0.0, c=None, clamp=False):
        node = self.n.new('ShaderNodeMath'); node.operation = op; node.use_clamp = clamp
        for socket, value in zip(node.inputs, (a, b, c)):
            if value is not None:
                self._set(socket, value)
        return node.outputs[0]

    def at_least(self, alpha, threshold):
        """Unity's clip(alpha - threshold) retains equality, even at an animated threshold."""
        return self.math('SUBTRACT', 1.0, self.math('LESS_THAN', alpha, threshold))

    def vec(self, op, a, b=None, scale=None):
        node = self.n.new('ShaderNodeVectorMath'); node.operation = op
        self._set(node.inputs[0], a)
        if b is not None:
            self._set(node.inputs[1], b)
        if scale is not None:
            self._set(node.inputs['Scale'], scale)
        return node.outputs['Value'] if op in ('DOT_PRODUCT', 'LENGTH', 'DISTANCE') else node.outputs['Vector']

    def mix(self, blend, factor, a, b):
        node = self.n.new('ShaderNodeMix'); node.data_type = 'RGBA'; node.blend_type = blend
        self._set(node.inputs[0], factor); self._set(node.inputs[6], a); self._set(node.inputs[7], b)
        return node.outputs[2]

    def mul(self, a, b):
        return self.mix('MULTIPLY', 1.0, a, b)


def tagged(name, tag):
    """Groups that hold one scenario's data carry its name, so several scenarios can share a file."""
    title = f'{name} · {tag}' if tag else name
    # Truncating a long UTF-8 name must not disconnect the drivers from their
    # node group, or accidentally pick up the lights of another imported shot.
    encoded = title.encode('utf-8')
    if len(encoded) > 63:
        title = encoded[:50].decode('utf-8', 'ignore') + ' ' + hashlib.blake2s(encoded, digest_size=6).hexdigest()
    return title


def ambient_group(data, gamma, tag='', baked=False, folder=None):
    """Unity's ambient light on one surface, as the Standard shader computes it: uniform SH times the
    diffuse colour, plus the skybox reflection with Fresnel and surface reduction, both times occlusion.
    baked: a lightmapped object (LIGHTMAP_ON), whose diffuse indirect light is the lightmap given in the
    Irradiance input instead of the SH (Unity samples no SH there).
    folder: the export, for the map's baked reflection cubemap (escenario_reflejo), when it has one."""
    from .escenario_atenuacion import ambient as ambient_sh
    from . import escenario_reflejo as reflejo
    sh = luz.ambient_coefficients(data)
    cube = reflejo.cube_info(data) if folder is not None else None
    name = tagged(AMBIENT_GROUP + (' (gamma)' if gamma else '') + (' · lightmap' if baked else ''), tag)
    group = bpy.data.node_groups.get(name)
    # The SH terms are built into the graph: a group left by an earlier import (an older version without
    # the Normal input, or a deleted scenario with the same name) must not be reused.
    key = ','.join(f'{c:.6g}' for c in sh) + ('|cubo ' + json.dumps(cube, sort_keys=True) if cube else '')
    if group is not None and (group.get('kk_sh') != key or 'Normal' not in group.interface.items_tree):
        group.name = name[:50] + ' (previous)'
        group = None
    if group is None:
        group = bpy.data.node_groups.new(name, 'ShaderNodeTree')
        group['kk_sh'] = key
        iface = group.interface
        for name, kind, default in (('Diffuse', 'NodeSocketColor', None), ('Specular', 'NodeSocketColor', None),
                                    ('Reflectivity', 'NodeSocketFloat', 0.04), ('Smoothness', 'NodeSocketFloat', 0.5),
                                    ('Occlusion', 'NodeSocketFloat', 1.0)):
            socket = iface.new_socket(name, in_out='INPUT', socket_type=kind)
            if default is not None:
                socket.default_value = default
        iface.new_socket('Normal', in_out='INPUT', socket_type='NodeSocketVector')
        if baked:
            iface.new_socket('Irradiance', in_out='INPUT', socket_type='NodeSocketColor')
        iface.new_socket('Ambient', in_out='OUTPUT', socket_type='NodeSocketColor')
        n = group.nodes
        g = Nodes(group)
        gin, gout = n.new('NodeGroupInput'), n.new('NodeGroupOutput')
        diffuse_light = n.new('ShaderNodeRGB'); diffuse_light.name = diffuse_light.label = 'Ambiente difuso'
        specular_light = n.new('ShaderNodeRGB'); specular_light.name = specular_light.label = 'Ambiente especular'
        smooth, occlusion = gin.outputs['Smoothness'], gin.outputs['Occlusion']
        grazing = g.math('ADD', smooth, gin.outputs['Reflectivity'], clamp=True)
        facing = n.new('ShaderNodeLayerWeight'); facing.inputs['Blend'].default_value = 0.5
        fresnel = g.mix('MIX', g.math('POWER', facing.outputs['Facing'], 5.0), gin.outputs['Specular'], grazing)
        perceptual = g.math('SUBTRACT', 1.0, smooth)
        roughness = g.math('MULTIPLY', perceptual, perceptual)
        if gamma:   # Unity's approximation of (1 / (r^4 + 1)) ^ (1 / 2.2)
            reduction = g.math('SUBTRACT', 1.0, g.math('MULTIPLY', g.math('MULTIPLY', roughness, perceptual), 0.28))
        else:
            reduction = g.math('DIVIDE', 1.0, g.math('MULTIPLY_ADD', roughness, roughness, 1.0))
        environment = specular_light.outputs[0]
        probe = reflejo.group(data, folder, tag) if cube else None
        if probe is not None:   # the baked cubemap along R at the smoothness' mip, times the HDR factor
            lookup = n.new('ShaderNodeGroup'); lookup.node_tree = probe; lookup.name = lookup.label = 'Reflejo'
            g.l.new(gin.outputs['Normal'], lookup.inputs['Normal'])
            g.l.new(smooth, lookup.inputs['Smoothness'])
            environment = g.mul(lookup.outputs[0], environment)
        specular = g.mul(g.mul(fresnel, environment), g.math('MULTIPLY', reduction, occlusion))
        if baked:
            irradiance = gin.outputs['Irradiance']
        else:
            irradiance = ambient_sh(g, sh, gin.outputs['Normal'], diffuse_light.outputs[0], gamma)
        diffuse = g.mul(g.mul(gin.outputs['Diffuse'], irradiance), occlusion)
        g.l.new(g.mix('ADD', 1.0, diffuse, specular), gout.inputs[0])
    color = (sh[0], sh[9], sh[18])   # uniform SH: the L0 term is the ambient colour (Unity stores it normalised)
    if gamma:   # ShadeSHPerPixel: LinearToGammaSpace(ambient)
        color = tuple(max(1.055 * max(c, 0.0) ** 0.416666667 - 0.055, 0.0) for c in color)
    ambient = data.get('ambiente') or {}
    sky = ambient.get('cielo') or {}
    reflection = ambient.get('reflejos', {}).get('intensidad', 1.0)
    # The default reflection probe is never baked for a Studio map: with an untextured skybox it is
    # black (measured: rough materials match with no ambient specular at all).
    if not sky.get('textura') and ambient.get('reflejos', {}).get('modo', 'Skybox') == 'Skybox':
        reflection = 0.0
    group.nodes['Ambiente difuso'].outputs[0].default_value = color + (1,)
    if 'Reflejo' in group.nodes:   # the cubemap is the light itself: this is unity_SpecCube0_HDR's scale
        f = reflejo.factor(cube)
        group.nodes['Ambiente especular'].outputs[0].default_value = (f, f, f, 1)
    else:
        group.nodes['Ambiente especular'].outputs[0].default_value = tuple(c * reflection for c in color) + (1,)
    return group


def veil_group(tag=''):
    """Factor and colour of the planar soft particles in front of the shaded point (built by escenario_velos)."""
    group = bpy.data.node_groups.get(tagged(VEIL_GROUP, tag))
    if group is None:
        group = bpy.data.node_groups.new(tagged(VEIL_GROUP, tag), 'ShaderNodeTree')
        group.interface.new_socket('Factor', in_out='OUTPUT', socket_type='NodeSocketFloat')
        group.interface.new_socket('Color', in_out='OUTPUT', socket_type='NodeSocketColor')
        group.nodes.new('NodeGroupOutput')
    return group


def emission_switch(tree, socket):
    """socket * (1 - view layer's kk_solo_luces): emission is added once, in the main layer only."""
    n, l = tree.nodes, tree.links
    attr = n.new('ShaderNodeAttribute'); attr.attribute_type = 'VIEW_LAYER'; attr.attribute_name = LIGHTS_ONLY
    keep = n.new('ShaderNodeMath'); keep.operation = 'SUBTRACT'; keep.inputs[0].default_value = 1.0
    l.new(attr.outputs['Fac'], keep.inputs[1])
    mul = n.new('ShaderNodeMix'); mul.data_type = 'RGBA'; mul.blend_type = 'MULTIPLY'; mul.inputs[0].default_value = 1.0
    l.new(socket, mul.inputs[6]); l.new(keep.outputs[0], mul.inputs[7])
    return mul.outputs[2]


DIRECT_GROUP = 'KK · Luz directa Unity'
IMPROVED_EMISSION = 4.0   # "mejorado": the materials' own glow, in a scene lit with real units
OWN_LIGHT = 'kk_luz_propia'   # scene property: how much of the maps' own light Cycles' camera sees (night lowers it)
IMPROVED_PARTICLES = 2.0  # and the particle effects' (fire, glows)


def glossy_node(nodes):
    for idname in ('ShaderNodeBsdfGlossy', 'ShaderNodeBsdfAnisotropic'):
        try:
            node = nodes.new(idname)
        except RuntimeError:
            continue
        node.distribution = 'GGX'
        return node
    raise RuntimeError('There is no Glossy BSDF node')


def direct_light_group(gamma):
    """Unity's direct light on one surface (Standard BRDF1, without the Disney diffuse factor).
    Each view layer of the "original" mode holds a single light, so Shader to RGB of a white Lambert
    gives  light * nl  and of a white GGX lobe  light * V * D * pi * nl, and the gamma variant's
    specular  F0 * sqrt(V * D * pi) * nl * light  is  F0 * sqrt(glossy * lambert)."""
    name = DIRECT_GROUP + (' (gamma)' if gamma else '')
    group = bpy.data.node_groups.get(name)
    if group is not None:
        return group
    group = bpy.data.node_groups.new(name, 'ShaderNodeTree')
    for socket, kind in (('Diffuse', 'NodeSocketColor'), ('Specular', 'NodeSocketColor'),
                         ('Roughness', 'NodeSocketFloat'), ('Normal', 'NodeSocketVector'),
                         ('Highlights', 'NodeSocketFloat')):
        group.interface.new_socket(socket, in_out='INPUT', socket_type=kind)
    group.interface.new_socket('Color', in_out='OUTPUT', socket_type='NodeSocketColor')
    n, l = group.nodes, group.links
    g = Nodes(group)
    inp, out = n.new('NodeGroupInput'), n.new('NodeGroupOutput')
    group.interface.items_tree['Highlights'].default_value = 1.0
    lambert = n.new('ShaderNodeBsdfDiffuse')
    lambert.inputs['Color'].default_value = (1, 1, 1, 1)
    lambert.inputs['Roughness'].default_value = 0.0
    glossy = glossy_node(n)
    glossy.inputs['Color'].default_value = (1, 1, 1, 1)
    l.new(inp.outputs['Roughness'], glossy.inputs['Roughness'])
    l.new(inp.outputs['Normal'], lambert.inputs['Normal']); l.new(inp.outputs['Normal'], glossy.inputs['Normal'])
    lit, lobe = n.new('ShaderNodeShaderToRGB'), n.new('ShaderNodeShaderToRGB')
    l.new(lambert.outputs[0], lit.inputs[0]); l.new(glossy.outputs[0], lobe.inputs[0])
    specular = lobe.outputs['Color']
    if gamma:
        product = g.mul(lobe.outputs['Color'], lit.outputs['Color'])
        rgb = n.new('ShaderNodeSeparateColor'); l.new(product, rgb.inputs[0])
        root = n.new('ShaderNodeCombineColor')
        for i in range(3):
            l.new(g.math('SQRT', g.math('MAXIMUM', rgb.outputs[i], 0.0)), root.inputs[i])
        specular = root.outputs[0]
    specular = g.mix('MIX', inp.outputs['Highlights'], (0, 0, 0, 1), g.mul(inp.outputs['Specular'], specular))
    l.new(g.mix('ADD', 1.0, g.mul(inp.outputs['Diffuse'], lit.outputs['Color']), specular), out.inputs['Color'])
    arrange(group)
    return group


def projector_group(tag=''):
    group = bpy.data.node_groups.get(tagged(PROJECTOR_GROUP, tag))
    if group is None:
        group = bpy.data.node_groups.new(tagged(PROJECTOR_GROUP, tag), 'ShaderNodeTree')
        group.interface.new_socket('Luz', in_out='OUTPUT', socket_type='NodeSocketColor')
        out = group.nodes.new('NodeGroupOutput')
        black = group.nodes.new('ShaderNodeRGB'); black.name = 'Sin proyectores'
        black.outputs[0].default_value = (0, 0, 0, 1)
        group.links.new(black.outputs[0], out.inputs[0])
    return group


def hidden_material(tag=''):
    """For the faces of a screen effect (mosaic, blur...) on an object that is otherwise imported: draws nothing."""
    name = tagged('KK · efecto de pantalla (oculto)', tag)
    material = bpy.data.materials.get(name)
    if material is None:
        material = bpy.data.materials.new(name)
        material.use_nodes = True
        nodes = material.node_tree.nodes
        for node in list(nodes):
            nodes.remove(node)
        out = nodes.new('ShaderNodeOutputMaterial')
        clear = nodes.new('ShaderNodeBsdfTransparent')
        material.node_tree.links.new(clear.outputs[0], out.inputs['Surface'])
        material.surface_render_method = 'DITHERED'
        if hasattr(material, 'use_transparent_shadow'):
            material.use_transparent_shadow = True
        material.diffuse_color = (1, 1, 1, 0)
    return material


# Unity draws a later pass on the very same triangles, and its depth test (LEqual) lets it through. In Blender
# two coincident surfaces fight over the depth test, so each later pass sits this far out along the normals.
PASS_OFFSET = 0.0003   # metres, per pass


def add_pass(obj, count, material, number, tag):
    """A later Unity material pass over obj's last submesh: an object on the same mesh (same shape keys, so
    the same deformation) that follows obj through its parent; its other submeshes draw nothing. Timeline's
    visibility is keyed on it too (escenario_animacion.apply)."""
    overlay = bpy.data.objects.new(f'{obj.name} · pass {number}', obj.data)
    overlay.parent = obj
    overlay.matrix_parent_inverse = Matrix.Identity(4)
    overlay.matrix_basis = Matrix.Identity(4)
    for slot_index, slot in enumerate(overlay.material_slots):
        slot.link = 'OBJECT'
        slot.material = material if slot_index == count - 1 else hidden_material(tag)
    for key in ('kk_capa', 'kk_visible', 'kk_recibe_sombras', 'kk_sol_sombra', luz.CHANNELS):
        if key in obj:
            overlay[key] = obj[key]
    overlay['kk_pasada'] = number
    overlay.visible_shadow = False   # obj already casts this shape's shadow
    overlay.hide_render, overlay.hide_viewport = obj.hide_render, obj.hide_viewport
    push = overlay.modifiers.new('Pass on top', 'DISPLACE')
    push.direction = 'NORMAL'
    push.mid_level = 0.0             # no texture: the whole surface moves by the strength
    push.strength = PASS_OFFSET * (number - 1) / (max(obj.matrix_world.to_scale()) or 1.0)
    return overlay


def visible_value(tree, obj):
    """A Value node that follows obj["kk_visible"] (1 shown, 0 hidden; keyed from Timeline for helpers that
    are drawn by other materials, so their own hide flags can't switch them)."""
    node = tree.nodes.new('ShaderNodeValue')
    node.name = 'Visible ' + obj.name
    node.outputs[0].default_value = float(obj.get('kk_visible', 1.0))
    driver = node.outputs[0].driver_add('default_value').driver
    driver.type = 'AVERAGE'
    var = driver.variables.new()
    var.type = 'SINGLE_PROP'
    var.targets[0].id_type = 'OBJECT'
    var.targets[0].id = obj
    var.targets[0].data_path = '["kk_visible"]'
    return node.outputs[0]


BEAM_SHADERS = ('Lightbeam/Lightbeam', 'Lightbeam/Lightbeam Detail')


def map_fill_emission(info):
    """Studio maps often repeat albedo as ambient fill on walls, floors and foliage."""
    if info['shader'] != 'Standard' or '_EMISSION' not in info['palabras']:
        return False
    if '_EmissionColor' in info.get('kk_animado', ()):
        return False
    textures = info['texturas']
    main = textures.get('_MainTex', {}).get('textura', -1)
    color = info['colores'].get('_EmissionColor', (0, 0, 0))[:3]
    if main < 0 or not 0 < max(color) <= 2.0:
        return False
    if '_EmissionMap' in textures:
        return main == textures['_EmissionMap']['textura']
    # Some maps (Park) add a dim grey constant over the base texture.
    return max(color) <= .30 and max(color) - min(color) < 1e-5


class MaterialBuilder:
    def __init__(self, folder, data, mode='original', tag=''):
        self.folder, self.data, self.mode, self.tag = folder, data, mode, tag
        self.images = {}
        self.sources = {}
        self.light_indices = ()
        self.corrections = {}
        self.sun_index = None
        self.shadow_source = None
        self.illustration = False
        self.map_fill = False
        self.clock_scene = None
        self.xukmi_light = False   # set per material by import_scenario: the main light reaches its object
        self.more_lights = ()      # the lights after it that a shader with a pass for them adds, by number
        self.shadow_channels = ()  # the suns whose shadows its object tells apart (escenario_luz.CHANNELS)
        self.xukmi_points = []     # and the point/spot lights xukmi's item shaders take as vertex lights
        self.lightmap = None       # index into data['lightmaps']['mapas'] of the object being built

    def image(self, index):
        if index in self.images:
            return self.images[index]
        info = self.data['texturas'][index]
        path = self.folder / info['archivo']
        image = bpy.data.images.load(str(path), check_existing=True)
        image.colorspace_settings.name = 'sRGB' if info['uso'] == 'color' else 'Non-Color'
        image.alpha_mode = 'CHANNEL_PACKED'
        self.images[index] = image
        return image

    def texture(self, tree, info, prop, uv='UVMap', vector=None, st=None):
        """Image node for a material texture with its tiling and offset, on the UV layer uv or, given vector
        (a socket), on those coordinates. st: the tiling the shader really uses ({'escala', 'desplazamiento'}),
        when it is another property's (Standard reads its main maps with _MainTex_ST)."""
        entry = info['texturas'].get(prop)
        if entry is None:
            return None
        n, l = tree.nodes, tree.links
        node = n.new('ShaderNodeTexImage')
        node.image = self.image(entry['textura'])
        node.label = prop
        texture = self.data['texturas'][entry['textura']]
        node.extension = 'EXTEND' if texture['repetir'] == 'Clamp' else 'REPEAT'
        node.interpolation = 'Closest' if texture['filtro'] == 'Point' else 'Linear'
        if vector is None:
            coords = n.new('ShaderNodeUVMap'); coords.uv_map = uv
            vector = coords.outputs[0]
        scale, offset = (st or entry)['escala'], (st or entry)['desplazamiento']
        if list(scale) != [1, 1] or list(offset) != [0, 0]:
            mapping = n.new('ShaderNodeMapping')
            mapping.inputs['Location'].default_value = (offset[0], offset[1], 0)
            mapping.inputs['Scale'].default_value = (scale[0], scale[1], 1)
            l.new(vector, mapping.inputs[0])
            l.new(mapping.outputs[0], node.inputs[0])
        else:
            l.new(vector, node.inputs[0])
        return node

    def build(self, info):
        info = colour_vectors(info)
        shader = info['shader']
        material = bpy.data.materials.new(info['nombre'])
        material[UNITY] = json.dumps(info, ensure_ascii=False)
        material.use_nodes = True
        kind = shader_kind(shader)
        from . import escenario_mods as mods
        # Relight IBL props and Studio's solid primitives. Leave projected
        # pictures, skies and flat background planes at their painted brightness.
        name = info['nombre'].lower()
        ibl_prop = (shader in ('IBL_Shader', 'IBL_Shader_alpha', 'IBL_Shader_specular', 'IBL_Shader_cutoff')
                    and not any(word in name for word in ('sky', 'backdrop', 'background')))
        solid = shader == 'Shader Forge/main_color' and name.startswith('m_koi_stu_kihon')
        if self.mode in ('mejorado', 'rtx') and (ibl_prop or solid):
            self.standard(material, info, generic=True)
            material['kk_shader_compatible'] = 'IBL object' if ibl_prop else 'Colour volume'
        elif kind == 'refraction':
            mods.refraction(self, material, info)
        elif kind == 'water':
            mods.water(self, material, info)
        elif shader == 'CustomUnlit/Transparent DoubleSide':
            self.unlit(material, info, generic=True)
            material.use_backface_culling = material.use_backface_culling_shadow = False
            material['kk_shader_compatible'] = 'Unlit transparency · double-sided'
        elif shader == 'Custom/Blend/Additive':
            # This colour pass uses One/One. A diffuse BSDF preserves the
            # lamp response without a clear-coat highlight on a black mask.
            self.additive_diffuse(material, info)
        elif shader in ('Custom/AlphaDependingDistance', 'HarvexARC/GlassShader', 'Shader Forge/shadowcast'):
            mods.special_prop(self, material, info)
        elif shader in mods.ANIMATED_FX and mods.ANIMATED_FX[shader] in info['texturas']:
            mods.animated_fx(self, material, info)
        elif shader in ('Legacy Shaders/Diffuse', 'Legacy Shaders/Transparent/Diffuse',
                        'Legacy Shaders/VertexLit', 'Custom/SurfaceShader_VC',
                        'Ciconia Studio/Double Sided/Standard/Diffuse Bump',
                        'Ciconia Studio/Double Sided/Transparent/Diffuse Bump2'):
            mods.diffuse_prop(self, material, info)
        elif shader == 'arktoon/AlphaCutout':
            self.standard(material, info, generic=True)
            material.use_backface_culling = not info['valores'].get('_UseDoubleSided', 0)
            material.use_backface_culling_shadow = info['valores'].get('_ShadowCasterCulling', 2) == 2
            material['kk_shader_compatible'] = 'arktoon · cutout and faces'
        elif shader == 'BTAStandardDSZF':
            self.standard(material, info)
            material.use_backface_culling = material.use_backface_culling_shadow = False
            material['kk_shader_compatible'] = 'Standard · double-sided'
        elif shader == mods.BASE_PAINT:
            self.standard(material, info)
            material['kk_shader_compatible'] = 'Pintura base · Fresnel'
        elif shader == mods.CAR_PAINT and self.mode in ('mejorado', 'rtx'):
            self.standard(material, info, generic=True)
            material['kk_shader_compatible'] = 'Metallic paint · clear coat and Fresnel'
        elif shader in mods.SCROLL and '_MainTex' in info['texturas']:
            mods.scroll(self, material, info)
        elif (shader in BEAM_SHADERS
                and '_MainTex' in info['texturas']):
            mods.lightbeam(self, material, info)
        elif kind == 'particles':
            self.particles(material, info)
        elif kind == 'subtract':
            self.subtract(material, info)
        elif kind in ('xukmi_item', 'xukmi_skin', 'koikatsu_item', 'xukmi_clothes', 'koikatsu_skin'):
            from . import escenario_koikatsu, escenario_xukmi
            if self.mode == 'original':
                {'xukmi_item': escenario_xukmi.item, 'xukmi_skin': escenario_xukmi.skin,
                 'koikatsu_skin': escenario_koikatsu.build, 'koikatsu_item': escenario_koikatsu.build,
                 'xukmi_clothes': escenario_xukmi.clothes_item}[kind](self, material, info)
            else:
                self.toon(material, info)
        elif kind.startswith('koikatsu_'):
            # Koikatsu's own clothing, hair, glasses, eye white, StandardMDK and flat colour shaders
            from . import escenario_koikatsu
            if self.mode == 'original':
                escenario_koikatsu.build(self, material, info)
            elif kind == 'koikatsu_hair':
                self.toon(material, info)
                material['kk_shader_compatible'] = 'Hair · Principled BSDF'
            elif kind == 'koikatsu_standard':
                self.standard(material, info, generic=True)
            elif kind == 'koikatsu_color':
                self.unlit(material, info, generic=True)
            else:
                self.toon(material, info)
        elif kind in ('toon', 'unlit', 'xray', 'mirror', 'text'):
            getattr(self, kind)(material, info)
        elif shader.startswith('Standard'):
            self.standard(material, info)
        else:
            # a shader the importer has no copy of: the catalogue (read from the game's and the mods'
            # bundles) says whether lights reach it and how its colour pass blends and culls
            if catalogo.lit(shader) is False:
                self.unlit(material, info, generic=True)
            else:
                self.standard(material, info, generic=True)
            material['kk_shader_desconocido'] = shader
            material['kk_catalogo'] = 'sí' if catalogo.facts(shader) else 'no'
        if (kind == 'toon' and 'kk_shader_mod' not in material and 'kk_shader_compatible' not in material
                and shader.startswith(('Toony Colors Pro 2/', 'KKUTS', 'KKUSS'))):
            material['kk_shader_desconocido'] = shader
        if 'kk_shader_desconocido' in material or 'kk_shader_compatible' in material:
            material['kk_propiedades_detectadas'] = json.dumps(rules.resolve(info), ensure_ascii=False)
            used = rules.connected_textures(material.node_tree)
            material['kk_texturas_sin_conectar'] = ', '.join(sorted(set(info['texturas']) - used))
        return material

    # ------------------------------------------------ properties Timeline animates

    @staticmethod
    def color_node(tree, info, name, value, always=False, factor=1.0):
        """The colour as a socket of an RGB node "kk:<name>" when Timeline animates it (escenario_animacion
        keys that node), else the plain value; always: a node in any case."""
        if not always and name not in info.get('kk_animado', ()):
            return value
        node = tree.nodes.new('ShaderNodeRGB')
        node.outputs[0].default_value = value
        if name in info.get('kk_animado', ()):
            node.name = node.label = 'kk:' + name
            node['kk_factor'] = factor
        return node.outputs[0]

    @staticmethod
    def value_node(tree, info, name, value, factor=1.0):
        """The same for a number ("_alpha", or "_Color.a" for a colour's alpha)."""
        if name not in info.get('kk_animado', ()):
            return value
        node = tree.nodes.new('ShaderNodeValue')
        node.outputs[0].default_value = value
        node.name = node.label = 'kk:' + name
        node['kk_factor'] = factor
        return node.outputs[0]

    # ------------------------------------------------ Koikatsu's own shaders

    def koikatsu_color(self, tree, g, info, color_alpha=True, color_name='_Color', main_name='_MainTex'):
        """Texture times colour, as Koikatsu's item shaders tint: with a colour mask, its red, green and
        blue channels pick _Color, _Color2 and _Color3; without one, the whole item takes _Color. Skin shaders
        first lay their colour layers (_overtex1-3) over the texture."""
        n, l = tree.nodes, tree.links
        colors = info['colores']
        main = self.texture(tree, info, main_name)
        rgb = lambda name, always=False: self.color_node(
            tree, info, name, linear_color(colors.get(name, [1, 1, 1, 1]))[:3] + [1], always)
        mask = self.texture(tree, info, '_ColorMask')
        if mask:
            sep = n.new('ShaderNodeSeparateColor'); l.new(mask.outputs['Color'], sep.inputs[0])
            if info['shader'] in ('Shader Forge/main_item_studio', 'Shader Forge/main_item_studio_alpha') and any(
                    key.startswith('_PatternMask') for key in info['texturas']):
                from . import escenario_xukmi as xk
                x = xk.MaterialInputs(self, tree, info, xk.Graph(tree))
                tints = [xk.pattern_color(x, i) for i in (1, 2, 3)]
            else:
                tints = [rgb(key) for key in ('_Color', '_Color2', '_Color3')]
            tint = (1, 1, 1, 1)
            for channel, color in enumerate(tints):
                tint = g.mix('MIX', sep.outputs[channel], tint, color)
        else:
            tint = rgb(color_name, always=True)
        opacity = self.value_node(tree, info, color_name + '.a', colors.get(color_name, [1, 1, 1, 1])[3]) if color_alpha else 1.0
        # Studio's transparency slider (main_item_studio_alpha/_add): 0 hides the item. Timeline fades the
        # "screen darkening" planes in front of the camera with it.
        opacity = g.math('MULTIPLY', opacity, self.value_node(tree, info, '_alpha', info['valores'].get('_alpha', 1.0)))
        alpha = g.math('MULTIPLY', opacity, main.outputs['Alpha'] if main else 1.0)
        if main and info['shader'].startswith('Shader Forge/main_item_studio_add'):
            # Studio's coloured round shadows: the texture is a mask in its red channel (green and blue
            # are black, alpha is full), and the item's colour is what shows
            sep = n.new('ShaderNodeSeparateColor'); l.new(main.outputs['Color'], sep.inputs[0])
            return g.mul(tint, g.math('MULTIPLY', sep.outputs[0], 1.0)), alpha
        color = main.outputs['Color'] if main else None
        from . import escenario_xukmi
        if escenario_xukmi.is_skin(info['shader']) and escenario_xukmi.skin_layers(info):
            # a prop given a skin shader takes its skin tone from these layers ("Magic Johnson")
            color = escenario_xukmi.skin_diffuse(self, tree, info, (1.0, 1.0, 1.0) if color is None else color)
        albedo = g.mul(color, tint) if color is not None else tint
        return albedo, alpha

    def blended(self, material, tree, g, info, surface, alpha, blend=None, cutoff_name='_Cutoff'):
        """Wires the surface to the output with the shader's blending: added, alpha blended, cut or opaque."""
        n, l = tree.nodes, tree.links
        out = n.new('ShaderNodeOutputMaterial')
        blend = blend or blend_kind(info)
        material['kk_mezcla'] = blend
        if blend == 'add':
            add = n.new('ShaderNodeAddShader')
            l.new(n.new('ShaderNodeBsdfTransparent').outputs[0], add.inputs[0]); l.new(surface, add.inputs[1])
            surface = add.outputs[0]
            material.surface_render_method = 'BLENDED'
            material.use_transparency_overlap = True
        elif blend in ('blend', 'cut'):
            cut = alpha
            if blend == 'cut':
                threshold = self.value_node(tree, info, cutoff_name, info['valores'].get(cutoff_name, .5))
                if self.illustration:
                    threshold = (g.math('SUBTRACT', threshold, 1e-4) if hasattr(threshold, 'is_output')
                                 else threshold - 1e-4)
                    cut = g.math('GREATER_THAN', alpha, threshold)
                else:
                    cut = g.at_least(alpha, threshold)
                material.surface_render_method = 'DITHERED'
            else:
                material.surface_render_method = 'BLENDED'
                material.use_transparency_overlap = True
            holes = n.new('ShaderNodeMixShader')
            l.new(cut, holes.inputs[0])
            l.new(n.new('ShaderNodeBsdfTransparent').outputs[0], holes.inputs[1]); l.new(surface, holes.inputs[2])
            surface = holes.outputs[0]
        l.new(surface, out.inputs[0])
        arrange(tree)

    def generic_alpha(self, tree, g, info, alpha, slots):
        values = info['valores']
        opacity = slots.get('opacity')
        if opacity:
            alpha = g.math('MULTIPLY', alpha, self.value_node(tree, info, opacity, values[opacity]))
        mask = '_AlphaMask' in info['texturas']
        if 'alpha' in slots or (mask and not {'_alpha_a', '_alpha_b'}.intersection(values)):
            texture = self.texture(tree, info, slots.get('alpha', '_AlphaMask'))
            split = tree.nodes.new('ShaderNodeSeparateColor')
            tree.links.new(texture.outputs['Color'], split.inputs[0])
            alpha = g.math('MULTIPLY', alpha, split.outputs[0])
        elif mask:
            from .escenario_mods import alpha_mask
            from .escenario_xukmi import Graph
            alpha = g.math('MULTIPLY', alpha, alpha_mask(self, tree, Graph(tree), info))
        return alpha

    def pbr_maps(self, tree, info, slots):
        """Standalone red channels override packed maps. Sample each packed map only once."""
        channels = {}
        cache = {}
        packed = 'orm' if 'orm' in slots else 'mr'
        for role, index in (('rough', 1), ('metal', 2), ('smooth', None), ('ao', 0)):
            if role in slots:
                name, index = slots[role], 0
            elif index is not None and packed in slots and (role != 'ao' or packed == 'orm'):
                name = slots[packed]
            else:
                continue
            if name not in cache:
                texture = self.texture(tree, info, name)
                split = tree.nodes.new('ShaderNodeSeparateColor')
                tree.links.new(texture.outputs['Color'], split.inputs[0])
                cache[name] = split.outputs
            channels[role] = cache[name][index]
        return channels

    def generic_normal(self, tree, g, info):
        slot = rules.select(info['texturas'], 'normal')
        bump = self.texture(tree, info, slot)
        if bump is None:
            return None
        normal_map = tree.nodes.new('ShaderNodeNormalMap')
        normal_map.uv_map = 'UVMap'
        values = info['valores']
        scale = rules.select(values, 'strength')
        if rules.normalized(slot) == 'normalmap' and '_NormalMapScale' in values:
            scale = '_NormalMapScale'
        g._set(normal_map.inputs['Strength'], self.value_node(tree, info, scale, values.get(scale, 1.0)))
        tree.links.new(bump.outputs['Color'], normal_map.inputs['Color'])
        return normal_map.outputs[0]

    def material_emission(self, tree, g, info, generic, main_st=None):
        colors, values, keywords = info['colores'], info['valores'], info['palabras']
        glow = None
        emission = rules.select(colors, 'glow') if generic else '_EmissionColor'
        em_slot = rules.select(info['texturas'], 'emission') if generic else '_EmissionMap'
        if '_EMISSION' in keywords or generic and (emission in colors or em_slot in info['texturas']):
            default = [1, 1, 1, 1] if generic and em_slot in info['texturas'] else [0, 0, 0, 1]
            emission_color = linear_color(colors.get(emission, default))
            glow = self.color_node(tree, info, emission, emission_color[:3] + [1], always=True)
            em_tex = self.texture(tree, info, em_slot, st=main_st)
            if em_tex:
                glow = g.mul(glow, em_tex.outputs['Color'])
            if generic:
                mask = self.texture(tree, info, '_EmissionMask')
                if mask:
                    glow = g.mul(glow, mask.outputs['Color'])
                power = rules.select(values, 'power')
                if power in values:
                    glow = g.mul(glow, self.value_node(tree, info, power, values[power]))
        return glow

    def additive_diffuse(self, material, info):
        tree = material.node_tree
        tree.nodes.clear()
        g = Nodes(tree)
        rgb, _ = self.koikatsu_color(tree, g, info, color_alpha=False)
        diffuse = tree.nodes.new('ShaderNodeBsdfDiffuse')
        g._set(diffuse.inputs['Color'], rgb)
        material.use_backface_culling = True
        material['kk_modo'] = self.mode
        material['kk_shader_compatible'] = 'Additive diffuse · One One'
        self.blended(material, tree, g, info, diffuse.outputs[0], 1., 'add')

    def physical_item(self, material, info, albedo, alpha, normal, blend):
        """Approximate painted shadows and highlights without baking a Studio light into the scene."""
        from . import escenario_xukmi as xk, escenario_koikatsu as kk
        tree = material.node_tree
        g = xk.Graph(tree)
        x = xk.MaterialInputs(self, tree, info, g)
        shader = info['shader']
        hair = kk.kind(shader) == 'koikatsu_hair'
        if hair:
            mask = x.texture('_AlphaMask')
            if mask:
                alpha = g.f('MULTIPLY', alpha, x.channels(mask)[0])
            if kk.COMPATIBLE.get(shader, shader) == 'Shader Forge/main_hair_front':
                alpha = g.f('MULTIPLY', alpha, g.at_least(alpha, x.value('_Cutoff', .5)))
                blend = 'blend'
            elif mask or '_MainTex' in info['texturas']:
                blend = 'cut'
            material.use_backface_culling = False

        if not hair and '_AlphaMask' in info['texturas'] and (
                xk.is_skin(shader) or shader.startswith('xukmi/MainAlphaPlus')):
            mask = x.texture('_AlphaMask')
            red, green, _ = x.channels(mask, alpha=False)
            keep = g.f('MINIMUM', g.f('MAXIMUM', 1. - x.value('_alpha_a', 1.), red),
                       g.f('MAXIMUM', 1. - x.value('_alpha_b', 1.), green))
            threshold = .5 if xk.is_skin(shader) else x.value('_Cutoff', .5)
            if xk.is_skin(shader) or x.value('_AlphaOptionCutoff', 1.):
                alpha = g.f('MULTIPLY', alpha, g.at_least(keep, threshold))
                if xk.is_skin(shader):
                    blend = 'cut'
                else:
                    alpha = g.f('MULTIPLY', alpha, x.value('_Alpha', 1.))
                    blend = 'blend'
        rough = self.value_node(tree, info, '_Roughness', x.value('_Roughness', .6))
        if hair and '_HairGloss' in info['texturas']:
            # Relighting uses the second UV set as a gloss mask. Reflections
            # move with the lights instead of a painted white stripe.
            gloss = self.texture(tree, info, '_HairGloss', uv='UV2')
            rough = g.flerp(rough, .18, x.channels(gloss)[0])
        if kk.kind(shader) == 'koikatsu_eye':
            albedo, alpha, _ = kk.eye_highlights(x, albedo, alpha)
            blend = 'blend'
        detail = x.texture('_DetailMask')
        if detail:
            red, green, blue = x.channels(detail, alpha=False)
            # Green marks drawn shadows. Blue suppresses rim highlights.
            shade = x.color('_ShadowColor', [.628, .628, .628, 1])
            weight = g.f('MULTIPLY', green, x.value('_ShadowExtend', .5), clamp=True)
            albedo = g.mul(albedo, g.lerp(1., shade, weight))
            rough = g.flerp(rough, 1., blue)
            if x.value('_UseDetailRAsSpecularMap', 0.):
                rough = g.flerp(rough, .18, red)

        line = x.texture('_LineMask')
        if line:
            _, ink, shadow = x.channels(line, alpha=False)
            # The green channel draws internal strokes. Blue marks shadowed
            # creases. Keep both under the physical light, including on skin.
            scale = x.value('_DetailNormalMapScale', 1.) if xk.is_skin(shader) else 1.
            depth = g.f('MULTIPLY', shadow, scale * x.value('_ShadowExtend', 1.), clamp=True)
            albedo = g.mul(albedo, g.lerp(1., x.color('_ShadowColor', [.628]*3 + [1]), depth))
            width = xk.settings(self.data)['_linewidthG']
            strength = g.f('SUBTRACT', 1., g.f('POWER', max(.01, 1. - .8 * width), ink))
            albedo = g.lerp(albedo, x.color('_LineColor', [0, 0, 0, 1]), strength)
        if kk.kind(shader) == 'koikatsu_glasses' and '_GlassRamp' in info['texturas']:
            # Use facing as a view-dependent approximation of the Unity
            # highlight. Principled supplies the actual lamp reflections.
            geo = g.n.new('ShaderNodeNewGeometry')
            axis = normal if normal is not None else geo.outputs['Normal']
            facing = g.f('ABSOLUTE', g.v('DOT_PRODUCT', axis, geo.outputs['Incoming']))
            u = g.f('MULTIPLY_ADD', g.f('MULTIPLY', facing, g.v('DOT_PRODUCT', axis, (-1., -1., 1.))), .5, .5)
            uv = g.n.new('ShaderNodeCombineXYZ')
            g._set(uv.inputs[0], u)
            ramp = self.texture(tree, info, '_GlassRamp', vector=uv.outputs[0])
            tint = x.color('_Color4', [.502, .502, .502, 1.])
            albedo = g.clamp(g.mad(ramp.outputs['Color'], tint, albedo))
            alpha = g.f('MULTIPLY', alpha, x.alpha_of('_Color4', [1]*4))
            blend = 'blend'

        cap = '_ReflectionMapCap' in info['texturas'] and x.value('_UseMatCapReflection', 1.)
        if cap or '_AnotherRamp' in info['texturas']:
            geo = g.n.new('ShaderNodeNewGeometry')
            x.normal = normal if normal is not None else geo.outputs['Normal']
            if '_AnotherRamp' in info['texturas']:
                # A BSDF has no single light half-vector. Use the view angle
                # for the secondary gloss ramp, leaving direct lighting to Blender.
                facing = g.v('DOT_PRODUCT', x.normal, geo.outputs['Incoming'])
                uv = g.n.new('ShaderNodeCombineXYZ')
                facing = g.f('MAXIMUM', facing, 0.)
                for socket in uv.inputs[:2]:
                    g._set(socket, facing)
                ramp = self.texture(tree, info, '_AnotherRamp', vector=uv.outputs[0])
                rough = g.flerp(rough, .22, x.channels(ramp)[0])
            if cap:
                albedo = g.clamp(xk.reflect_pass(x, albedo))
        return albedo, alpha, rough, blend

    def toon(self, material, info):
        """Shader Forge/main_item*, xukmi/MainItem*Plus and kin. Lit side: the colour; side away from the
        lights: colour * _ShadowColor, weighted by _ShadowExtend (0 = no shading at all). The shadow
        part does not depend on any light, so it goes in the main view layer only, like the ambient."""
        if info['shader'] == 'Shader Forge/main_item_studio_add' and self.mode == 'original':
            from . import game_shaders
            try:
                game_shaders.draw(self, material, info)
                return
            except game_shaders.Unsupported as reason:
                material['kk_aviso_shader'] = f'General look: {reason}'
        tree = material.node_tree
        n, l = tree.nodes, tree.links
        n.clear()
        g = Nodes(tree)
        colors, values = info['colores'], info['valores']
        uts = info['shader'].startswith('KKUTS')
        uss = info['shader'].startswith('KKUSS')
        color_name = first_property(colors, '_BaseColor', '_Color') if uts else '_Color'
        main_name = main_texture_name(info) if uts else '_MainTex'
        albedo, alpha = self.koikatsu_color(tree, g, info, color_name=color_name, main_name=main_name)
        normal = None
        item = self.mode in ('mejorado', 'rtx') and shader_kind(info['shader']) in (
            'koikatsu_item', 'xukmi_item', 'koikatsu_hair', 'koikatsu_glasses', 'koikatsu_clothes', 'xukmi_clothes',
            'koikatsu_skin', 'xukmi_skin', 'koikatsu_eye')
        if item or uss or (uts and values.get('_Is_NormalMapToBase', 1) > 0):
            normal = self.generic_normal(tree, g, info)
        material['kk_modo'] = self.mode
        glow = None
        intensity = values.get('_EmissionIntensity', 0.0) * values.get('_EmissionPower', 1.0)
        # xukmi's shaders glow only where their _EmissionMask says (its default is black, alpha 0)
        em_mask = self.texture(tree, info, '_EmissionMask') if info['shader'].startswith('xukmi/') else None
        if intensity > 0 and '_EmissionColor' in colors and (em_mask or not info['shader'].startswith('xukmi/')):
            em = n.new('ShaderNodeRGB')
            em.outputs[0].default_value = [c * intensity for c in linear_color(colors['_EmissionColor'])[:3]] + [1]
            glow = em.outputs[0]
            if em_mask:
                glow = g.mul(g.mul(glow, em_mask.outputs['Color']),
                             g.math('MULTIPLY', em_mask.outputs['Alpha'], colors['_EmissionColor'][3]))
        if info['shader'] == 'Shader Forge/main_item_ditherd' and '_node_1554' in info['texturas']:
            # Older item shaders name their painted detail texture by node ID.
            detail = self.texture(tree, info, '_node_1554')
            sep = n.new('ShaderNodeSeparateColor')
            l.new(detail.outputs[0], sep.inputs[0])
            tint = linear_color(colors.get('_shadowcolor', [.628] * 3 + [1]))
            albedo = g.mul(albedo, g.mix('MIX', sep.outputs[1], (1., 1., 1., 1.), tint))
            material['kk_shader_compatible'] = 'Painted detail · green channel'
        if uts and '_Emissive_Tex' in info['texturas']:
            glow = self.material_emission(tree, g, info, True)
        if item and glow is None:
            from .escenario_mods import item_glow
            glow = item_glow(self, tree, info, albedo)
        blend = (catalogo.blend(info) if uts else None) or blend_kind(info)
        if blend == 'add':
            # additive items (Studio's coloured round shadows and glows) take no light at all
            surface = self.glow_surface(tree, g, g.mul(albedo, g.math('MULTIPLY', alpha, 1.0)))
        elif self.mode == 'original':
            extend = values.get('_ShadowExtend', 1.0)
            shadow = linear_color(colors.get('_ShadowColor', [0.628, 0.628, 0.628, 1]))[:3]
            floor = [1.0 - extend * (1.0 - c) for c in shadow]     # what the dark side keeps
            lambert = n.new('ShaderNodeBsdfDiffuse')
            lambert.inputs['Color'].default_value = (1, 1, 1, 1)
            if normal is not None:
                l.new(normal, lambert.inputs['Normal'])
            lit = n.new('ShaderNodeShaderToRGB'); l.new(lambert.outputs[0], lit.inputs[0])
            step = n.new('ShaderNodeMix'); step.data_type = 'RGBA'; step.blend_type = 'MULTIPLY'
            step.clamp_result = True; step.inputs[0].default_value = 1.0
            from .escenario_atenuacion import corrected
            l.new(corrected(self, g, lit.outputs['Color']), step.inputs[6])
            step.inputs[7].default_value = (1 / TOON_STEP,) * 3 + (1,)
            direct = g.mul(g.mul(albedo, [1.0 - c for c in floor] + [1]), step.outputs[2])
            ambient = g.mul(albedo, floor + [1])
            if glow is not None:
                ambient = g.mix('ADD', 1.0, ambient, glow)
            surface = self.unity_finish(tree, g, direct, ambient)
        else:
            metallic, roughness = 0.0, 0.6
            if item:
                albedo, alpha, roughness, blend = self.physical_item(material, info, albedo, alpha, normal, blend)
            if uss:
                metallic = self.value_node(tree, info, '_Metallic', values.get('_Metallic', 0.0))
                gloss = self.value_node(tree, info, '_Glossiness', values.get('_Glossiness', 0.4))
                roughness = g.math('SUBTRACT', 1.0, gloss, clamp=True)
            surface = self.physical_surface(tree, g, albedo, metallic, False, 0.04, roughness, normal, 0.5, glow)
        self.blended(material, tree, g, info, surface, alpha, blend)

    def glow_surface(self, tree, g, color, strength=None):
        """Light of its own (unlit shaders, additive glows): main view layer only."""
        shader = tree.nodes.new('ShaderNodeEmission')
        g.l.new(emission_switch(tree, color), shader.inputs['Color'])
        shader.inputs['Strength'].default_value = strength or (1.0 if self.mode == 'original' else IMPROVED_PARTICLES)
        if strength is None:
            self.camera_strength(tree, shader.inputs['Strength'])
        return shader.outputs[0]

    def camera_strength(self, tree, strength):
        """Cycles: the camera sees a glow at Studio's own value; the scene keeps being lit by the raised one."""
        if self.mode != 'rtx':
            return
        bounce = strength.default_value
        camera = tree.nodes.new('ShaderNodeLightPath').outputs['Is Camera Ray']
        tree.links.new(Nodes(tree).math('MULTIPLY_ADD', camera, 1. - bounce, bounce), strength)

    def unlit(self, material, info, generic=False):
        """Texture times colour with no light. generic: a shader the importer has no copy of, blended and
        culled as its colour pass says in the catalogue (multiplied and subtracted ones tint what is behind)."""
        tree = material.node_tree
        tree.nodes.clear()
        g = Nodes(tree)
        if info['shader'] == 'Skybox/Cubemap' and info.get('cielo_cubo'):
            from .escenario_reflejo import sky_strip
            relative = Path(info['cielo_cubo'].replace('\\', '/'))
            path = self.folder / relative
            if not path.is_file():
                path = self.folder / 'texturas' / relative.name
            try:
                color = sky_strip(g, path) if path.is_file() else None
            except (OSError, RuntimeError):
                color = None
            out = tree.nodes.new('ShaderNodeOutputMaterial')
            if color is not None:
                surface = self.glow_surface(tree, g, color, 1.0)
                material['kk_cielo_exr'] = str(path)
            else:
                # Do not cover the other sky layers with a solid white cube.
                material['kk_aviso_shader'] = 'Sky missing or invalid · ' + str(path)
                surface = tree.nodes.new('ShaderNodeBsdfTransparent').outputs[0]
            g.l.new(surface, out.inputs['Surface'])
            return
        # the painted skies carry _Color.a = 0 and still show: their alpha is the texture's
        albedo, alpha = self.koikatsu_color(tree, g, info, color_alpha=generic,
                                            color_name=main_color_name(info) if generic else '_Color',
                                            main_name=main_texture_name(info) if generic else '_MainTex')
        if generic:
            alpha = self.generic_alpha(tree, g, info, alpha, rules.resolve(info))
        blend = (catalogo.blend(info) if generic else None) or blend_kind(info)
        if generic:
            culls = catalogo.culls_back(info)
            material.use_backface_culling = bool(culls)
        if blend in ('multiply', 'subtract'):
            keep = albedo if blend == 'multiply' else g.mix('SUBTRACT', 1.0, (1.0, 1.0, 1.0, 1.0), albedo)
            tint = tree.nodes.new('ShaderNodeBsdfTransparent')
            g.l.new(keep, tint.inputs['Color'])
            material['kk_mezcla'] = blend
            material.surface_render_method = 'BLENDED'
            material.use_transparency_overlap = True
            g.l.new(tint.outputs[0], tree.nodes.new('ShaderNodeOutputMaterial').inputs[0])
            arrange(tree)
            return
        if blend == 'add':
            albedo = g.mul(albedo, g.math('MULTIPLY', alpha, 1.0))
        self.blended(material, tree, g, info, self.glow_surface(tree, g, albedo), alpha, blend)

    def text(self, material, info):
        """Unity's font shaders. GUI/3D Text Shader (Text Plugin's signs): the colour
        saturate(_Color), alpha texture.a * saturate(_Color.a), vertex colours left out. GUI/Text Shader (TextMesh's
        own material): vertex colour * _Color, alpha times texture.a. No light, both faces, blended over what is
        drawn (ZWrite Off), no shadow pass."""
        tree = material.node_tree
        tree.nodes.clear()
        g = Nodes(tree)
        rgba = [min(max(c, 0.0), 1.0) for c in linear_color(info['colores'].get('_Color', [1, 1, 1, 1]))]
        color = self.color_node(tree, info, '_Color', rgba[:3] + [1], always=True)
        alpha = self.value_node(tree, info, '_Color.a', rgba[3])
        if info['shader'] == 'GUI/Text Shader':
            vertex = tree.nodes.new('ShaderNodeVertexColor'); vertex.layer_name = 'Color'
            color = g.mul(color, vertex.outputs['Color'])
            alpha = g.math('MULTIPLY', alpha, vertex.outputs['Alpha'])
        main = self.texture(tree, info, '_MainTex', st=tiling(info, '_MainTex'))
        if main:
            alpha = g.math('MULTIPLY', alpha, main.outputs['Alpha'])
        material.use_backface_culling = False
        self.blended(material, tree, g, info, self.glow_surface(tree, g, color), alpha, 'blend')

    def subtract(self, material, info):
        """Custom/Blend/Zero_Subtractive: the frame behind times 1 - texture * _Color (Blend Zero
        OneMinusSrcColor), a tinted see-through surface with no light of its own."""
        tree = material.node_tree
        n = tree.nodes
        n.clear()
        g = Nodes(tree)
        color = linear_color(info['colores'].get('_Color', [1, 1, 1, 1]))
        source = self.color_node(tree, info, '_Color', color[:3] + [1], always=True)
        main = self.texture(tree, info, '_MainTex')
        if main:
            source = g.mul(source, main.outputs['Color'])
        keep = g.mix('SUBTRACT', 1.0, (1.0, 1.0, 1.0, 1.0), source)
        tint = n.new('ShaderNodeBsdfTransparent')
        g.l.new(keep, tint.inputs['Color'])
        material['kk_mezcla'] = 'restar'
        material.surface_render_method = 'BLENDED'
        material.use_backface_culling = True   # Cull Back
        material.use_transparency_overlap = True
        g.l.new(tint.outputs[0], n.new('ShaderNodeOutputMaterial').inputs[0])
        arrange(tree)

    def xray(self, material, info):
        """HarvexARC/XRay (glass panes, liquids): added on top, InsideColor * InsideSize plus a Fresnel rim
        of RimColor * RimSize. With both sizes at 0 (the usual window glass) it draws nothing."""
        tree = material.node_tree
        n = tree.nodes
        n.clear()
        g = Nodes(tree)
        colors, values = info['colores'], info['valores']
        inside = [c * values.get('_InsideSize', 0.0) for c in linear_color(colors.get('_InsideColor', [0, 0, 0, 1]))[:3]]
        rim = [c * values.get('_RimSize', 0.0) for c in linear_color(colors.get('_RimColor', [0, 0, 0, 1]))[:3]]
        emission = linear_color(colors.get('_EmissionColor', [0, 0, 0, 1]))[:3]
        facing = n.new('ShaderNodeLayerWeight'); facing.inputs['Blend'].default_value = 0.5
        edge = g.math('POWER', facing.outputs['Facing'], 2.0)
        color = g.mix('ADD', 1.0, inside + [1], g.mul(rim + [1], edge))
        color = g.mix('ADD', 1.0, color, emission + [1])
        self.blended(material, tree, g, info, self.glow_surface(tree, g, color), 1.0, 'add')

    def mirror(self, material, info):
        """FX/MirrorReflection*: a sharp mirror, see-through by the texture's alpha times _Color's."""
        tree = material.node_tree
        tree.nodes.clear()
        g = Nodes(tree)
        albedo, alpha = self.koikatsu_color(tree, g, info)
        mirror = glossy_node(tree.nodes)
        mirror.inputs['Roughness'].default_value = 0.0
        g.l.new(albedo, mirror.inputs['Color'])
        self.blended(material, tree, g, info, mirror.outputs[0], alpha, 'blend')

    def unity_normal(self, tree, g, bump, bump_scale, detail, detail_scale, mask, lerp):
        """Standard's NormalInTangentSpace into a Normal Map node: UnpackScaleNormal of each map (xy * scale,
        z = sqrt(1 - saturate(dot(xy, xy))); the exported maps are already unpacked to rgb), the detail one put
        on top with BlendNormals (normalize(n1.xy + n2.xy, n1.z n2.z)) or, for _DETAIL_LERP, replacing it, both
        by the detail mask."""
        n, l = tree.nodes, tree.links

        def unpack(texture, scale):
            rgb = n.new('ShaderNodeSeparateColor'); l.new(texture.outputs['Color'], rgb.inputs[0])
            x = g.math('MULTIPLY', g.math('MULTIPLY_ADD', rgb.outputs[0], 2.0, -1.0), scale)
            y = g.math('MULTIPLY', g.math('MULTIPLY_ADD', rgb.outputs[1], 2.0, -1.0), scale)
            z = g.math('SQRT', g.math('SUBTRACT', 1.0, g.math('ADD', g.math('MULTIPLY', x, x),
                                                                g.math('MULTIPLY', y, y)), clamp=True))
            return x, y, z

        def vector(x, y, z):
            node = n.new('ShaderNodeCombineXYZ')
            for socket, value in zip(node.inputs, (x, y, z)):
                g._set(socket, value)
            return node.outputs[0]

        base = unpack(bump, bump_scale) if bump else (0.0, 0.0, 1.0)
        result = vector(*base)
        if detail:
            dx, dy, dz = unpack(detail, detail_scale)
            if lerp:
                top = vector(dx, dy, dz)
            else:
                top = g.vec('NORMALIZE', vector(g.math('ADD', base[0], dx), g.math('ADD', base[1], dy),
                                                g.math('MULTIPLY', base[2], dz)))
            mix = n.new('ShaderNodeMix'); mix.data_type = 'VECTOR'
            g._set(mix.inputs[0], mask)
            l.new(result, mix.inputs[4]); l.new(top, mix.inputs[5])
            result = mix.outputs[1]
        encode = n.new('ShaderNodeVectorMath'); encode.operation = 'MULTIPLY_ADD'
        l.new(result, encode.inputs[0])
        encode.inputs[1].default_value = encode.inputs[2].default_value = (0.5, 0.5, 0.5)
        normal_map = n.new('ShaderNodeNormalMap'); normal_map.uv_map = 'UVMap'
        l.new(encode.outputs['Vector'], normal_map.inputs['Color'])
        return normal_map.outputs[0]

    def standard(self, material, info, generic=False):
        """Unity's Standard shader. generic: a lit shader the importer has no copy of, drawn as Standard but
        blended and culled as its colour pass says in the catalogue, not by Standard's _Mode."""
        tree = material.node_tree
        n, l = tree.nodes, tree.links
        n.clear()
        out = n.new('ShaderNodeOutputMaterial')
        colors, values, keywords = info['colores'], info['valores'], set(info['palabras'])
        original = self.mode == 'original'

        g = Nodes(tree)
        color_name = main_color_name(info) if generic else '_Color'
        color = linear_color(colors.get(color_name, [1, 1, 1, 1]))
        main = self.texture(tree, info, main_texture_name(info) if generic else '_MainTex')
        albedo = self.color_node(tree, info, color_name, color[:3] + [1], always=True)
        if main:
            albedo = g.mul(albedo, main.outputs['Color'])
        from . import escenario_mods as mods
        paint = info['shader'] == mods.CAR_PAINT and not original
        if paint or info["shader"] == mods.BASE_PAINT:
            albedo = mods.paint_tint(self, tree, info, albedo)
        gamma = standard_is_gamma(info)
        material['kk_variante'] = 'gamma' if gamma else 'lineal'
        material['kk_modo'] = self.mode
        # Standard samples its main maps with _MainTex_ST and the detail maps (albedo and normal) on the detail
        # coordinates: uv0 or uv1 (_UVSec) with _DetailAlbedoMap_ST
        main_st = None if generic else tiling(info, '_MainTex')
        detail_keyword = next((k for k in DETAIL_KEYWORDS if k in keywords), None)
        if generic and '_DetailAlbedoMap' not in info['texturas']:
            detail_keyword = None
        detail_uv = 'UV2' if values.get('_UVSec', 0) >= 0.5 else 'UVMap'
        detail_mask = self.texture(tree, info, '_DetailMask', st=main_st) if detail_keyword else None
        if (not original and info['shader'].startswith('IBL_Shader') and not detail_keyword
                and '_DetailMask' in info['texturas']):
            # Painted occlusion uses the green detail channel. Signed controls
            # can lift the shadows. Keep the relit base nonnegative.
            detail = self.texture(tree, info, '_DetailMask')
            sep = n.new('ShaderNodeSeparateColor')
            l.new(detail.outputs[0], sep.inputs[0])
            strength = self.value_node(tree, info, '_Occlusion', values.get('_Occlusion', 1.))
            weight = g.math('MULTIPLY', strength, sep.outputs[1])
            albedo = g.mul(albedo, g.math('MAXIMUM', 0., g.math('SUBTRACT', 1., weight)))
        if detail_keyword == '_DETAIL_MULX2' and DETAIL_ALBEDO:
            # Unity: albedo *= lerp(1, detail * unity_ColorSpaceDouble, mask), an empty slot reading "grey"
            detail = self.texture(tree, info, '_DetailAlbedoMap', uv=detail_uv)
            doubled = (g.mul(detail.outputs['Color'], DETAIL_DOUBLE[gamma]) if detail
                       else DEFAULT_GREY * DETAIL_DOUBLE[gamma])
            if detail_mask:
                doubled = g.mix('MIX', detail_mask.outputs['Alpha'], 1.0, doubled)
            albedo = g.mul(albedo, doubled)
        alpha = g.math('MULTIPLY', self.value_node(tree, info, color_name + '.a', color[3]), main.outputs['Alpha'] if main else 1.0)

        slots = rules.resolve(info) if generic else {}
        if generic:
            alpha = self.generic_alpha(tree, g, info, alpha, slots)
        # smoothness
        specular_setup = info['shader'] == 'Standard (Specular setup)' or (
            'spec_gloss' in slots and not {'metal_gloss', 'metal', 'orm', 'mr'}.intersection(slots))
        gloss_name = slots.get('spec_gloss', '_SpecGlossMap') if specular_setup else slots.get('metal_gloss', '_MetallicGlossMap')
        gloss_map = self.texture(tree, info, gloss_name, st=main_st)
        channels = self.pbr_maps(tree, info, slots) if generic and not gloss_map else {}
        gloss_scale = values.get('_GlossMapScale', 1.0)
        if gloss_map:
            smooth = g.math('MULTIPLY', gloss_map.outputs['Alpha'], gloss_scale)
        elif values.get('_SmoothnessTextureChannel', 0) >= 0.5 and main:
            smooth = g.math('MULTIPLY', main.outputs['Alpha'], gloss_scale)
        elif 'rough' in channels or 'smooth' in channels:
            smooth = (g.math('SUBTRACT', 1.0, channels['rough'], clamp=True) if 'rough' in channels
                      else g.math('MULTIPLY', channels['smooth'], gloss_scale, clamp=True))
        elif 'roughness' in slots:
            key = slots['roughness']
            rough = self.value_node(tree, info, key, values[key])
            smooth = g.math('SUBTRACT', 1.0, g.math('MINIMUM', 1.0, g.math('MAXIMUM', 0.0, rough)))
        else:
            name = rules.select(values, 'smoothness') if generic else '_Glossiness'
            smooth = g.math('MULTIPLY', self.value_node(tree, info, name, values.get(name, 0.5)), 1.0)
        roughness = g.math('SUBTRACT', 1.0, smooth)

        # diffuse / specular split, as Unity's EnergyConservationBetweenDiffuseAndSpecular
        # ("mejorado" keeps the physical dielectric F0 of 0.04, not this variant's 0.22)
        f0 = DIELECTRIC_F0[gamma] if original else 0.04
        metallic = 0.0
        if specular_setup:
            if gloss_map:
                rgb = n.new('ShaderNodeSeparateColor'); l.new(gloss_map.outputs['Color'], rgb.inputs[0])
                specular = gloss_map.outputs['Color']
                reflectivity = g.math('MAXIMUM', g.math('MAXIMUM', rgb.outputs[0], rgb.outputs[1]), rgb.outputs[2])
            else:
                spec = linear_color(colors.get('_SpecColor', [0.2, 0.2, 0.2, 1]))
                node = n.new('ShaderNodeRGB'); node.outputs[0].default_value = spec[:3] + [1]
                specular = node.outputs[0]
                reflectivity = g.math('MULTIPLY', max(spec[:3]), 1.0)
            diffuse = g.mul(albedo, g.math('SUBTRACT', 1.0, reflectivity))
        else:
            if gloss_map:
                rgb = n.new('ShaderNodeSeparateColor'); l.new(gloss_map.outputs['Color'], rgb.inputs[0])
                metallic = rgb.outputs[0]
            elif 'metal' in channels:
                metallic = channels['metal']
            elif 'metallic' in slots and slots['metallic'] != '_Metallic':
                key = slots['metallic']
                metallic = self.value_node(tree, info, key, values[key])
            else:   # Standard declares [Gamma] _Metallic: a linear project sends GammaToLinear(value) (measured)
                metallic = srgb_to_linear(values.get('_Metallic', 0.0))
            one_minus = g.math('MULTIPLY', g.math('SUBTRACT', 1.0, metallic), 1.0 - f0)
            diffuse = g.mul(albedo, one_minus)
            specular = g.mix('MIX', metallic, f0, albedo)
            reflectivity = g.math('SUBTRACT', 1.0, one_minus)
        highlights = 0.0 if '_SPECULARHIGHLIGHTS_OFF' in keywords else 1.0

        # normal map: Standard reads it only with _NORMALMAP (NormalInTangentSpace, with the detail normal)
        normal = None
        if generic:
            normal = self.generic_normal(tree, g, info)
        elif '_NORMALMAP' in keywords:
            bump = self.texture(tree, info, '_BumpMap', st=main_st)
            detail_normal = None
            if detail_keyword:
                coords = n.new('ShaderNodeUVMap'); coords.uv_map = detail_uv
                detail_normal = self.texture(tree, info, '_DetailNormalMap', vector=coords.outputs[0],
                                             st=tiling(info, '_DetailAlbedoMap'))
            if bump or detail_normal:
                normal = self.unity_normal(tree, g, bump, values.get('_BumpScale', 1.0), detail_normal,
                                           values.get('_DetailNormalMapScale', 1.0),
                                           detail_mask.outputs['Alpha'] if detail_mask else 1.0,
                                           detail_keyword == '_DETAIL_LERP')

        glow = self.material_emission(tree, g, info, generic, main_st)

        if original:
            surface_out = self.unity_surface(tree, g, info, gamma, albedo, diffuse, specular, reflectivity,
                                             smooth, roughness, normal, highlights, glow, channels.get('ao'))
        else:
            # Principled has no indirect-only AO input. Approximate cavity shading
            # on the base colour, keeping emission independent.
            ao = channels.get('ao')
            occlusion = self.texture(tree, info, '_OcclusionMap', st=main_st)
            if occlusion:
                sep = n.new('ShaderNodeSeparateColor')
                l.new(occlusion.outputs['Color'], sep.inputs[0])
                ao = sep.outputs[1]
            if ao is not None:
                strength = self.value_node(tree, info, '_OcclusionStrength', values.get('_OcclusionStrength', 1.))
                albedo = g.mix('MULTIPLY', strength, albedo, ao)
            surface_out = self.physical_surface(tree, g, albedo, metallic, specular_setup, reflectivity,
                                                roughness, normal, highlights, glow)
            if self.map_fill and glow is not None:
                material['kk_emision_relleno'] = IMPROVED_EMISSION

            if paint:
                mods.clear_coat(self, tree, info, surface_out)

        # render mode (the cut-out goes outside the veils, or they would show in the holes)
        mode = int(values.get('_Mode', 0))
        blend = catalogo.blend(info) if generic else None
        if generic and blend is None and not mode and not keywords.intersection(
                {'_ALPHATEST_ON', '_ALPHABLEND_ON', '_ALPHAPREMULTIPLY_ON'}):
            blend = blend_kind(info)
            if blend == 'opaque' and ('alpha' in slots or 'opacity' in slots or '_AlphaMask' in info['texturas']):
                blend = 'cut' if '_Cutoff' in values else 'blend'
        cut = None
        if blend == 'add':
            add = n.new('ShaderNodeAddShader')
            l.new(n.new('ShaderNodeBsdfTransparent').outputs[0], add.inputs[0]); l.new(surface_out, add.inputs[1])
            surface_out = add.outputs[0]
            material.surface_render_method = 'BLENDED'
            material.use_transparency_overlap = True
        elif blend == 'cut' or blend is None and ('_ALPHATEST_ON' in keywords or mode == 1):
            if info['shader'] == 'arktoon/AlphaCutout':
                key = '_CutoutCutoutAdjust'
                cut = g.at_least(alpha, self.value_node(tree, info, key, values.get(key, .5)))
            else:
                cut = g.math('GREATER_THAN', alpha, values.get('_Cutoff', 0.5) - 1e-4)
            material.surface_render_method = 'DITHERED'
        elif blend in ('blend', 'multiply', 'subtract') or blend is None and (
                mode in (2, 3) or '_ALPHABLEND_ON' in keywords or '_ALPHAPREMULTIPLY_ON' in keywords):
            cut = alpha
            material.surface_render_method = 'BLENDED'
            material.use_transparency_overlap = True
        if cut is not None:
            holes = n.new('ShaderNodeMixShader'); transparent = n.new('ShaderNodeBsdfTransparent')
            l.new(cut, holes.inputs[0])
            l.new(transparent.outputs[0], holes.inputs[1]); l.new(surface_out, holes.inputs[2])
            surface_out = holes.outputs[0]
        l.new(surface_out, out.inputs[0])
        if '_PARALLAXMAP' in keywords and '_ParallaxMap' in info['texturas']:
            # Unity Standard uses green. Shift the
            # already tiled surface UVs, never the height lookup or lightmaps.
            from .escenario_mods import parallax_offset
            from .escenario_xukmi import Graph
            graph = Graph(tree)
            height = self.texture(tree, info, '_ParallaxMap', st=main_st)
            strength = self.value_node(tree, info, '_Parallax', values.get('_Parallax', .02))
            offset = parallax_offset(graph, n.new('ShaderNodeNewGeometry'),
                                     graph.sep(height.outputs['Color'])[1], strength)
            slots_to_shift = {main_texture_name(info) if generic else '_MainTex', '_BumpMap', '_MetallicGlossMap', '_SpecGlossMap', '_EmissionMap',
                              '_OcclusionMap', '_DetailMask', '_DetailAlbedoMap', '_DetailNormalMap'}
            if generic:
                slots_to_shift.update(name for role, name in slots.items()
                                      if role in ('normal', 'rough', 'smooth', 'metal', 'orm', 'mr', 'emission', 'alpha'))
            for node in list(n):
                if node.type == 'TEX_IMAGE' and node.label in slots_to_shift:
                    coords = node.inputs['Vector']
                    graph._set(coords, graph.add(coords.links[0].from_socket, offset))
        # The Standard shader culls back faces, also in its shadow pass: single-sided walls let
        # the light in from outside, exactly as in CharaStudio.
        culls = catalogo.culls_back(info) if generic else None
        material.use_backface_culling = True if culls is None else culls
        material.use_backface_culling_shadow = material.use_backface_culling
        if generic and blend:
            material['kk_mezcla'] = blend
        arrange(tree)

    def unity_surface(self, tree, g, info, gamma, albedo, diffuse, specular, reflectivity, smooth,
                      roughness, normal, highlights, glow, packed_ao=None):
        """CharaStudio's look: Unity's direct light (one light per view layer), plus the ambient, the
        projectors and the emission (switched off in the per-light layers), under the veils."""
        n, l = tree.nodes, tree.links
        values = info['valores']
        if normal is None:
            normal = n.new('ShaderNodeNewGeometry').outputs['Normal']
        direct = n.new('ShaderNodeGroup'); direct.node_tree = direct_light_group(gamma)
        direct.name = 'Luz directa'
        for key, value in (('Diffuse', diffuse), ('Specular', specular), ('Roughness', roughness),
                           ('Normal', normal), ('Highlights', highlights)):
            g._set(direct.inputs[key], value)
        # occlusion (Unity applies it to the ambient light only)
        occlusion = self.texture(tree, info, '_OcclusionMap')
        occ = n.new('ShaderNodeMix'); occ.data_type = 'FLOAT'
        occ.inputs[0].default_value = values.get('_OcclusionStrength', 1.0)
        occ.inputs[2].default_value = 1.0
        if occlusion:
            sep = n.new('ShaderNodeSeparateColor')
            l.new(occlusion.outputs['Color'], sep.inputs[0])
            l.new(sep.outputs[1], occ.inputs[3])
        elif packed_ao is not None:
            l.new(packed_ao, occ.inputs[3])
        else:
            occ.inputs[3].default_value = 1.0
        baked = self.lightmap_irradiance(tree, g, normal, gamma)
        ambient = n.new('ShaderNodeGroup')
        ambient.node_tree = ambient_group(self.data, gamma, self.tag, baked=baked is not None, folder=self.folder)
        for key, value in (('Diffuse', diffuse), ('Specular', specular), ('Reflectivity', reflectivity),
                           ('Smoothness', smooth), ('Occlusion', occ.outputs[0]), ('Normal', normal)):
            g._set(ambient.inputs[key], value)
        if baked is not None:
            g._set(ambient.inputs['Irradiance'], baked)
        extra = ambient.outputs[0]
        if glow is not None:
            extra = g.mix('ADD', 1.0, extra, glow)
        from .escenario_atenuacion import corrected
        return self.unity_finish(tree, g, corrected(self, g, direct.outputs['Color'], normal), extra)

    def lightmap_irradiance(self, tree, g, normal, gamma):
        """Unity's baked indirect light for a lightmapped object (UnityGI_Base with LIGHTMAP_ON, as the
        source of Unity's shaders, MIT, has it): the lightmap at uv2 * unity_LightmapST.xy + .zw, decoded as RGBM with
        unity_Lightmap_HDR (x * a^y * rgb; a gamma-space build: x * a * rgb) and, in directional mode,
        times the half Lambert on the baked dominant direction (dot(n, dir.xyz - 0.5) + 0.5) over its
        rebalancing factor max(dir.w, 1e-4). None when the object has no lightmap."""
        maps = self.data.get('lightmaps') or {}
        entries = maps.get('mapas') or []
        if self.lightmap is None or not (0 <= self.lightmap < len(entries)) or not entries[self.lightmap]:
            return None
        entry = entries[self.lightmap]
        if entry.get('color', -1) < 0:
            return None
        n, l = tree.nodes, tree.links
        hdr = maps.get('hdr') or [34.493242, 2.2, 0.0, 1.0]
        uv = n.new('ShaderNodeUVMap'); uv.uv_map = UV_SETS[1]
        scale = n.new('ShaderNodeAttribute'); scale.attribute_type = 'OBJECT'
        scale.attribute_name = LIGHTMAP_SCALE
        offset = n.new('ShaderNodeAttribute'); offset.attribute_type = 'OBJECT'
        offset.attribute_name = LIGHTMAP_OFFSET
        st = n.new('ShaderNodeVectorMath'); st.operation = 'MULTIPLY_ADD'
        l.new(uv.outputs[0], st.inputs[0]); l.new(scale.outputs['Vector'], st.inputs[1])
        l.new(offset.outputs['Vector'], st.inputs[2])
        coords = st.outputs['Vector']

        def sample(index, label):
            node = n.new('ShaderNodeTexImage'); node.image = self.image(index); node.label = label
            node.extension = 'EXTEND'; node.interpolation = 'Linear'
            l.new(coords, node.inputs[0])
            return node

        color = sample(entry['color'], 'unity_Lightmap')
        alpha = color.outputs['Alpha']
        factor = g.math('MULTIPLY', alpha, hdr[0]) if gamma else \
            g.math('MULTIPLY', g.math('POWER', alpha, hdr[1]), hdr[0])
        baked = g.mul(color.outputs['Color'], factor)
        if entry.get('direccion', -1) >= 0:
            direction = sample(entry['direccion'], 'unity_LightmapInd')
            d = n.new('ShaderNodeSeparateColor'); l.new(direction.outputs['Color'], d.inputs[0])
            xyz = n.new('ShaderNodeSeparateXYZ'); g._set(xyz.inputs[0], normal)
            # Unity x, y, z = -Blender X, Blender Z, -Blender Y
            dot = g.math('MULTIPLY', g.math('SUBTRACT', d.outputs[0], 0.5), g.math('MULTIPLY', xyz.outputs[0], -1.0))
            dot = g.math('MULTIPLY_ADD', g.math('SUBTRACT', d.outputs[1], 0.5), xyz.outputs[2], dot)
            dot = g.math('MULTIPLY_ADD', g.math('SUBTRACT', d.outputs[2], 0.5), g.math('MULTIPLY', xyz.outputs[1], -1.0), dot)
            half_lambert = g.math('DIVIDE', g.math('ADD', dot, 0.5), g.math('MAXIMUM', direction.outputs['Alpha'], 1e-4))
            baked = g.mul(baked, half_lambert)
        return baked

    def unity_finish(self, tree, g, direct, extra):
        """direct (the lights, every view layer) + extra (ambient and glow, main layer only), under the
        veils, with the projectors on top, as an emission."""
        n, l = tree.nodes, tree.links
        projectors = n.new('ShaderNodeGroup'); projectors.node_tree = projector_group(self.tag)
        projectors.name = 'Proyectores'
        lit = g.mix('ADD', 1.0, direct, emission_switch(tree, extra))
        # planar soft particles in front of this point (Studio's round shadow used as a veil):
        # lit * (1 - factor) + colour, as Unity blends them over the finished surface; the projectors'
        # light (fitted on the finished image) goes on top
        veils = n.new('ShaderNodeGroup'); veils.node_tree = veil_group(self.tag); veils.name = 'Velos'
        on_top = g.mix('ADD', 1.0, veils.outputs['Color'], projectors.outputs[0])
        veiled = g.mix('ADD', 1.0, g.mix('MIX', veils.outputs['Factor'], lit, (0, 0, 0, 1)),
                       emission_switch(tree, on_top))
        shader = n.new('ShaderNodeEmission'); l.new(veiled, shader.inputs['Color'])
        shader.inputs['Strength'].default_value = 1.0
        return shader.outputs[0]

    def physical_surface(self, tree, g, albedo, metallic, specular_setup, reflectivity, roughness, normal,
                         highlights, glow):
        """"Enhanced": a plain Principled BSDF that takes any light (no baked ambient, veils or projectors)."""
        n, l = tree.nodes, tree.links
        bsdf = n.new('ShaderNodeBsdfPrincipled')
        l.new(albedo, bsdf.inputs['Base Color'])
        g._set(bsdf.inputs['Roughness'], roughness)
        g._set(bsdf.inputs['Metallic'], metallic)
        if specular_setup:
            root = g.math('SQRT', g.math('MINIMUM', reflectivity, 0.95))
            l.new(g.math('DIVIDE', g.math('ADD', 1.0, root), g.math('SUBTRACT', 1.0, root)), bsdf.inputs['IOR'])
        else:
            bsdf.inputs['IOR'].default_value = 1.5
        bsdf.inputs['Specular IOR Level'].default_value = 0.5 * highlights
        if normal is not None:
            l.new(normal, bsdf.inputs['Normal'])
        if glow is not None:
            l.new(glow, bsdf.inputs['Emission Color'])
            strength = bsdf.inputs['Emission Strength']
            strength.default_value = IMPROVED_EMISSION
            if self.mode == 'rtx':
                # The camera sees Studio's own value: curtains four times brighter burnt out. A map's ambient
                # fill does not light the room a second time; what really glows does.
                strength.default_value = bounce = 0. if self.map_fill else IMPROVED_EMISSION
                level = n.new('ShaderNodeAttribute')
                level.attribute_type, level.attribute_name = 'VIEW_LAYER', OWN_LIGHT
                camera = n.new('ShaderNodeLightPath').outputs['Is Camera Ray']
                l.new(g.math('MULTIPLY', level.outputs['Fac'],
                             g.math('MULTIPLY_ADD', camera, 1. - bounce, bounce)), strength)
        return bsdf.outputs[0]

    def particles(self, material, info):
        """Particles/Additive and Particles/Alpha Blended: unlit, 2 * tint * vertex colour * texture."""
        tree = material.node_tree
        n, l = tree.nodes, tree.links
        n.clear()
        out = n.new('ShaderNodeOutputMaterial')
        tint = linear_color(info['colores'].get('_TintColor', [0.5, 0.5, 0.5, 0.5]))
        # Mobile/Particles/* have no tint: texture * vertex colour, which is what 2 * tint gives at 0.5 gray
        doubled = [2 * c for c in tint[:3]] + [2 * tint[3]]
        if '_TintColor' not in info['colores'] and info['shader'].startswith('Mobile/'):
            doubled = [1.0, 1.0, 1.0, 1.0]
        main = self.texture(tree, info, '_MainTex')
        vcol = n.new('ShaderNodeVertexColor'); vcol.layer_name = 'Color'
        tint_socket = self.color_node(tree, info, '_TintColor', doubled[:3] + [1], always=True, factor=2.0)
        rgb = n.new('ShaderNodeMix'); rgb.data_type = 'RGBA'; rgb.blend_type = 'MULTIPLY'; rgb.inputs[0].default_value = 1
        l.new(tint_socket, rgb.inputs[6]); l.new(vcol.outputs['Color'], rgb.inputs[7])
        rgb2 = n.new('ShaderNodeMix'); rgb2.data_type = 'RGBA'; rgb2.blend_type = 'MULTIPLY'; rgb2.inputs[0].default_value = 1
        l.new(rgb.outputs[2], rgb2.inputs[6])
        if main:
            l.new(main.outputs['Color'], rgb2.inputs[7])
        else:
            rgb2.inputs[7].default_value = (1, 1, 1, 1)
        # soft particles: the importer bakes Unity's fade into the attribute kk_suave
        soft = n.new('ShaderNodeAttribute'); soft.attribute_type = 'GEOMETRY'; soft.attribute_name = 'kk_suave'
        faded = n.new('ShaderNodeMath'); faded.operation = 'MULTIPLY'
        l.new(vcol.outputs['Alpha'], faded.inputs[0]); l.new(soft.outputs['Fac'], faded.inputs[1])
        a1 = n.new('ShaderNodeMath'); a1.operation = 'MULTIPLY'
        g = Nodes(tree)
        g._set(a1.inputs[0], self.value_node(tree, info, '_TintColor.a', doubled[3], factor=2.0))
        l.new(faded.outputs[0], a1.inputs[1])
        a2 = n.new('ShaderNodeMath'); a2.operation = 'MULTIPLY'
        a2.use_clamp = not info['shader'].endswith('Particles/Additive')   # blended alpha must stay in 0..1
        l.new(a1.outputs[0], a2.inputs[0])
        if main:
            l.new(main.outputs['Alpha'], a2.inputs[1])
        else:
            a2.inputs[1].default_value = 1.0
        transparent = n.new('ShaderNodeBsdfTransparent')
        emission = n.new('ShaderNodeEmission')
        emission.inputs['Strength'].default_value = 1.0 if self.mode == 'original' else IMPROVED_PARTICLES
        if info['shader'].endswith('Particles/Additive'):
            if self.mode == 'rtx':
                # Compensate the linear tint on additive sprites without
                # removing their texture alpha, depth fade or vertex animation.
                emission.inputs['Strength'].default_value = IMPROVED_EMISSION
            self.camera_strength(tree, emission.inputs['Strength'])
            scaled = n.new('ShaderNodeMix'); scaled.data_type = 'RGBA'; scaled.blend_type = 'MULTIPLY'
            scaled.inputs[0].default_value = 1
            l.new(rgb2.outputs[2], scaled.inputs[6])
            gray = n.new('ShaderNodeCombineColor')
            for i in range(3):
                l.new(a2.outputs[0], gray.inputs[i])
            l.new(gray.outputs[0], scaled.inputs[7])
            l.new(emission_switch(tree, scaled.outputs[2]), emission.inputs['Color'])
            add = n.new('ShaderNodeAddShader')
            l.new(transparent.outputs[0], add.inputs[0]); l.new(emission.outputs[0], add.inputs[1])
            l.new(add.outputs[0], out.inputs[0])
        else:
            self.camera_strength(tree, emission.inputs['Strength'])
            l.new(emission_switch(tree, rgb2.outputs[2]), emission.inputs['Color'])
            mix = n.new('ShaderNodeMixShader')
            l.new(a2.outputs[0], mix.inputs[0])
            l.new(transparent.outputs[0], mix.inputs[1]); l.new(emission.outputs[0], mix.inputs[2])
            l.new(mix.outputs[0], out.inputs[0])
        material.surface_render_method = 'BLENDED'
        material.use_transparency_overlap = True
        arrange(tree)


def arrange(tree):
    """Rough left-to-right layout, so the trees are readable when opened."""
    depth = {}
    upstream = {}
    for link in tree.links:
        upstream.setdefault(link.to_node, []).append(link.from_node)

    def walk(node, d):
        if depth.get(node, -1) >= d:
            return
        depth[node] = d
        for previous in upstream.get(node, ()):
            walk(previous, d + 1)

    for node in tree.nodes:
        if node.type in ('OUTPUT_MATERIAL', 'OUTPUT_LIGHT', 'GROUP_OUTPUT'):
            walk(node, 0)
    # Updating location one node at a time dirties the whole graph on
    # large scenes. Send the same layout in one RNA update per tree.
    rows = {}
    positions = np.empty((len(tree.nodes), 2), dtype=np.float32)
    for i, node in enumerate(tree.nodes):
        d = depth.get(node, 0)
        positions[i] = (-260 * d, -rows.get(d, 0) * 220)
        rows[d] = rows.get(d, 0) + 1
    if positions.size:
        tree.nodes.foreach_set('location', positions.ravel())


# ---------------------------------------------------------------- lights and camera

def unity_light_color(info, linear_intensity):
    color, intensity = info['color'], info['intensidad']
    if linear_intensity:
        return [srgb_to_linear(c) * intensity for c in color[:3]]
    return [srgb_to_linear(c * intensity) for c in color[:3]]


POINT_DISTANCE = 3.0   # where a Blender point light (1/d^2) is made to match Unity's 1/(1 + 25 d^2/r^2)


def light_values(kind, info, linear_intensity, distance=None):
    """Colour and energy of the Blender light (kind SUN, POINT or SPOT) for the Unity values in info.
    distance: the light's kk_d0, kept when Timeline animates an imported light."""
    color = unity_light_color(info, linear_intensity)
    peak = max(color)
    out = {'color': [c / (peak or 1.0) for c in color]}
    if kind == 'SUN':
        out['energy'] = math.pi * peak    # Unity: albedo * colour * N.L; Blender sun: albedo/pi * E * N.L
        return out
    rng = max(info['alcance'], 1e-3)
    d = distance if distance is not None else min(POINT_DISTANCE, rng * 0.8)
    attenuation = 1.0 / (1.0 + 25.0 * (d / rng) ** 2)
    out.update(energy=4 * math.pi ** 2 * d * d * attenuation * peak, d0=d, cutoff=rng)
    if kind == 'SPOT':
        out['spot_size'] = math.radians(min(179.0, max(1.0, info['angulo'])))
        out['spot_blend'] = luz.spot_blend(out['spot_size'])
    return out


def build_light(info, linear_intensity):
    kind = {'Directional': 'SUN', 'Point': 'POINT', 'Spot': 'SPOT'}.get(info['tipo'])
    if kind is None:
        return None
    values = light_values(kind, info, linear_intensity)
    light = bpy.data.lights.new(info['nombre'], kind)
    light.color = values['color']
    light.energy = values['energy']
    light.use_shadow = luz.shadow_strength(info) > 0
    light['kk_fuerza_sombra'] = luz.shadow_strength(info)
    soft = info.get('sombras') == 'Soft'
    light.shadow_filter_radius = 1.5 if soft else 0.0
    if kind == 'SUN':
        light.angle = math.radians(0.25) if soft else 0.0
    else:
        light['kk_d0'] = values['d0']
        light.shadow_soft_size = min(0.01, values['cutoff'] * 0.001) if soft else 0.0
        light.use_custom_distance = True
        light.cutoff_distance = values['cutoff']
        if kind == 'SPOT':
            light.spot_size = values['spot_size']
            light.spot_blend = values['spot_blend']
    if 'cerca_sombra' in info:
        light.shadow_buffer_clip_start = max(.001, info['cerca_sombra'])
    light[UNITY] = json.dumps(info, ensure_ascii=False)
    obj = bpy.data.objects.new(info['nombre'], light)
    m = unity_world(info['mundo'])
    location = m.to_translation()
    forward = (m.to_3x3() @ UNITY_FORWARD).normalized()
    up = (m.to_3x3() @ UNITY_UP).normalized()
    obj.matrix_world = look_matrix(location, forward, up)
    return obj


def look_matrix(location, forward, up):
    """Blender lights and cameras look down their local -Z, with +Y up."""
    z = -forward
    x = up.cross(z).normalized()
    y = z.cross(x)
    rot = Matrix((x, y, z)).transposed()
    return Matrix.Translation(location) @ rot.to_4x4()


def sort_origin(obj, delta):
    """Change EEVEE's sort point without moving a single world-space vertex."""
    world = obj.matrix_world.copy()
    try:
        inverse = world.to_3x3().inverted()
    except ValueError:   # zero scale
        return
    if obj.data.users > 1:
        obj.data = obj.data.copy()
    obj.data.transform(Matrix.Translation(-(inverse @ delta)))
    obj['kk_pivote_original'] = list(world.translation)
    world.translation += delta
    obj.matrix_world = world


def order_text(data, by_index, camera, apart=False):
    """Text Plugin draws an enlarged copy under the glyphs. If the two
    pivots coincide, EEVEE can draw the backing over the letters instead.
    Keep animated and already separated signs as exported.
    apart: move the backing itself, for Cycles, which has no drawing order: two copies in one plane mix.
    """
    if not camera or camera.animation_data or camera.parent or camera.constraints:
        return
    groups = {}
    for i, obj in by_index.items():
        info = data['objetos'][i]
        slots = info['materiales']
        if (len(slots) != 1 or slots[0] < 0 or not info.get('ruta') or obj.parent or obj.animation_data
                or obj.constraints or obj.data.shape_keys or 'kk_pivote_original' in obj):
            continue
        mat = data['materiales'][slots[0]]
        if mat['shader'] != 'GUI/3D Text Shader':
            continue
        key = (info['ruta'], tuple(info['mundo']), mat.get('cola'), len(obj.data.vertices))
        groups.setdefault(key, []).append(obj)
    forward = camera.matrix_world.to_quaternion() @ Vector((0, 0, -1))
    for copies in groups.values():
        if len(copies) != 2:
            continue
        small, large = sorted(copies, key=lambda ob: sum(p.area for p in ob.data.polygons))
        if sum(p.area for p in large.data.polygons) <= sum(p.area for p in small.data.polygons) * 1.0001:
            continue
        depth = (large.matrix_world.translation - camera.matrix_world.translation).dot(forward)
        if depth > 0 and apart:
            large.location += forward * depth * .001
        elif depth > 0:
            sort_origin(large, forward * depth * .001)


def order_effects(objects, camera):
    """EEVEE sorts transparent meshes by origin. For a fixed Studio camera,
    place late effects ahead of the subtractive planes in that sort, without
    moving their vertices in world space. Leave animated transforms alone.
    """
    if not camera or camera.animation_data or camera.parent or camera.constraints:
        return
    forward = camera.matrix_world.to_quaternion() @ Vector((0, 0, -1))
    filters, effects = [], []
    for obj in objects:
        if (len(obj.material_slots) != 1 or obj.hide_render or obj.parent or obj.animation_data
                or obj.constraints or obj.data.shape_keys or 'kk_pivote_original' in obj):
            continue
        mat = obj.material_slots[0].material
        blend = mat.get('kk_mezcla') if mat else None
        if blend not in ('restar', 'add', 'cut') or UNITY not in mat:
            continue
        depth = (obj.matrix_world.translation - camera.matrix_world.translation).dot(forward)
        if depth <= 0:
            continue
        info = json.loads(mat[UNITY])
        queue = info.get('cola', 0)
        if blend == 'restar':
            filters.append((queue, depth))
        elif blend == 'add' or (
                info['shader'] in ('Shader Forge/main_item_studio', 'Shader Forge/main_item_emission')
                and info['valores'].get('_EmissionPower', 0) > 0):
            effects.append((queue, depth, obj, mat))
    if not filters:
        return
    nearest = min(d for _, d in filters)
    last = max(q for q, _ in filters)
    # Higher queues draw last. Within a queue preserve back-to-front depth.
    late = sorted((entry for entry in effects if entry[0] > last), key=lambda e: (-e[0], e[1]))
    for rank, (_, depth, obj, mat) in enumerate(late, 1):
        if mat.get('kk_mezcla') == 'cut':
            mat.surface_render_method = 'BLENDED'
            mat.use_transparency_overlap = False
        target = nearest * rank / (len(late) + 1)
        sort_origin(obj, forward * (target - depth))


def build_camera(data):
    info = data.get('camara')
    if not info:
        return None
    cam = bpy.data.cameras.new('Studio camera (export)')
    cam.sensor_fit = 'VERTICAL'
    cam.angle_y = math.radians(info['fov'])
    cam.clip_start, cam.clip_end = info['cerca'], info['lejos']
    obj = bpy.data.objects.new(cam.name, cam)
    m = unity_world(info['mundo'])
    forward = (m.to_3x3() @ UNITY_FORWARD).normalized()
    up = (m.to_3x3() @ UNITY_UP).normalized()
    obj.matrix_world = look_matrix(m.to_translation(), forward, up)
    obj[UNITY] = json.dumps(info, ensure_ascii=False)
    return obj


# ---------------------------------------------------------------- import

def is_planar(mesh, tolerance=1e-4):
    if len(mesh.vertices) < 3 or len(mesh.polygons) == 0:
        return False
    points = np.empty(len(mesh.vertices) * 3, np.float32)
    mesh.vertices.foreach_get('co', points)
    points = points.reshape(-1, 3)
    points -= points.mean(0)
    singular = np.linalg.svd(points, compute_uv=False)
    return singular[2] <= tolerance * max(singular[0], 1e-9)


def helper_only(obj):
    """A projector box or veil plane: the scenario materials draw its effect, so the object itself never
    renders. hide_render keeps it out of final renders, but the viewport's Rendered and Material Preview
    modes ignore both that and display_type, so its ray visibility is turned off too. In Solid mode it
    stays as an outline (moving a projector's box moves its light)."""
    obj.display_type = 'BOUNDS'
    obj.hide_render = True
    obj.visible_camera = obj.visible_shadow = obj.visible_diffuse = obj.visible_glossy = False
    obj.visible_transmission = obj.visible_volume_scatter = False
    obj.hide_probe_volume = obj.hide_probe_sphere = obj.hide_probe_plane = True


def import_scenario(context, folder, mode='original', animation=True):
    folder = find_scene_folder(folder)
    if folder is None:
        raise ValueError('There is no escena.json in that folder (export with EXPORT SCENE in CharaStudio).')
    data, raw = load(folder)
    # Until every mesh, light and track is valid, keep the previous scene
    # renderable. A truncated export must not leave extra lamps behind.
    scene = context.scene
    timing = (scene.render.fps, scene.render.fps_base, scene.frame_start, scene.frame_end)
    pools = (bpy.data.collections, bpy.data.objects, bpy.data.meshes, bpy.data.cameras,
             bpy.data.lights, bpy.data.actions, bpy.data.node_groups, bpy.data.materials, bpy.data.images,
             bpy.data.curves, bpy.data.fonts)
    existing = {item.session_uid for pool in pools for item in pool}
    try:
        return _build_scenario(context, folder, data, raw, mode, animation)
    except Exception:
        created = [item for pool in pools for item in pool if item.session_uid not in existing]
        if created:
            bpy.data.batch_remove(ids=created)
        scene.render.fps, scene.render.fps_base, scene.frame_start, scene.frame_end = timing
        raise


def available_textures(folder, data):
    """Use empty slots for missing material files. Indices into texturas must stay stable."""
    missing = {i for i, tex in enumerate(data['texturas']) if not (folder / tex['archivo']).is_file()}
    if not missing:
        return data, []
    materials = []
    for material in data['materiales']:
        slots = material['texturas']
        kept = {k: v for k, v in slots.items() if v['textura'] not in missing}
        if len(kept) < len(slots):
            empty = dict(material.get('texturas_vacias') or {})
            for k in slots.keys() - kept.keys():
                empty[k] = {key: value for key, value in slots[k].items() if key != 'textura'}
            material = dict(material, texturas=kept, texturas_vacias=empty)
        materials.append(material)
    shading = data.get('sombreado') or {}
    if shading.get('_RampG') in missing:
        shading = dict(shading, _RampG=-1)
    result = dict(data, materiales=materials, sombreado=shading)
    maps = data.get('lightmaps') or {}
    if maps.get('mapas'):
        entries = []
        for entry in maps['mapas']:
            if entry and entry.get('color') in missing:
                entry = None  # fall back to ambient light
            elif entry and entry.get('direccion') in missing:
                entry = dict(entry, direccion=-1)
            entries.append(entry)
        result['lightmaps'] = dict(maps, mapas=entries)
    return result, sorted({data['texturas'][i]['archivo'] for i in missing})


def _build_scenario(context, folder, data, raw, mode, animation):
    name = 'Scenery · ' + (data['mapa'].get('nombre') or 'Studio')
    root = bpy.data.collections.new(name)
    root[PROP] = str(folder)
    data, missing = available_textures(folder, data)
    root['kk_texturas_ausentes'] = '\n'.join(missing)
    context.scene.collection.children.link(root)
    parts = {key: bpy.data.collections.new(f'{label} · {name}') for key, label in
             (('map', 'Map'), ('item', 'Objects'), ('lights', 'Studio lights'), ('off', 'Lights off'), ('fx', 'Effects'))}
    for col in parts.values():
        root.children.link(col)

    from . import escenario_animacion
    skipped_animation = bool(data.get('animacion')) and not animation
    if skipped_animation:   # "Import object animations" off: everything as at the exported instant
        data['animacion'] = None
    for index, names in escenario_animacion.animated_properties(data).items():
        data['materiales'][index]['kk_animado'] = names
    builder = MaterialBuilder(folder, data, mode, root.name)
    builder.clock_scene = context.scene if animation else None
    from . import escenario_xukmi
    ramp_index = (data.get('sombreado') or {}).get('_RampG')
    if mode == 'original' and isinstance(ramp_index, int) and 0 <= ramp_index < len(data['texturas']):
        root['kk_rampa_personaje'] = escenario_xukmi.ramp_group(builder, escenario_xukmi.settings(data))
    # Illustration scenes use unlit colour cards behind the character and
    # paint light and shadow on top. KKBP already grades its baked textures.
    if mode == 'original' and (data.get('mapa') or {}).get('id') == -1:
        shaders = {m['shader'] for m in data['materiales']}
        if ('Shader Forge/main_color' in shaders and any(s.startswith(SUBTRACTIVE) for s in shaders)
                and 'Shader Forge/main_item_studio_add' in shaders):
            builder.illustration = True
            root['kk_ilustracion'] = True
    by_index, helpers, lights_by_index = {}, set(), {}
    active = luz.active_indices(data)
    linear = data.get('luces_intensidad_lineal', False)
    for light_index, info in enumerate(data['luces']):
        light = build_light(info, linear)
        if light is None:
            continue
        light[luz.INDEX] = light_index
        lights_by_index[light_index] = light
        if light_index in active:
            own = bpy.data.collections.new(f"Light · {info['nombre']}")
            parts['lights'].children.link(own)
            own.objects.link(light)
            builder.sources[light_index] = light
        else:
            parts['off'].objects.link(light)
        if not info.get('activa', True):
            light.hide_render = True
            light.hide_viewport = True
    materials = {}
    skipped_shaders = set()
    meshes = {}
    projector_objects = []
    veil_objects = []
    particle_objects = []
    opaque_objects = []
    imported = []
    pass_objects = {}   # export index: its later material passes (add_pass)
    mosaics = 0         # unsupported mosaic variants
    for obj_index, obj_info in enumerate(data['objetos']):
        mats = obj_info['materiales']
        shaders = {data['materiales'][i]['shader'] for i in mats if i >= 0}
        # screen effects draw nothing of their own: an object made only of them is skipped, but one with an
        # effect on just some submeshes (a mosaic censor over a prop) keeps the rest and hides those faces.
        effect_slots = {i for i in mats if i >= 0 and shader_kind(data['materiales'][i]['shader']) == 'effect'}
        if effect_slots:
            skipped_shaders |= {data['materiales'][i]['shader'] for i in effect_slots}
            if any(is_mosaic(data['materiales'][i]['shader']) for i in effect_slots):
                mosaics += 1
            if all(i < 0 or i in effect_slots for i in mats):
                continue
            shaders -= {data['materiales'][i]['shader'] for i in effect_slots}
        index = obj_info['malla']
        if index not in meshes:
            meshes[index] = build_mesh(data['mallas'][index]['nombre'] or obj_info['nombre'], data['mallas'][index], raw)
        mesh = meshes[index]
        obj = bpy.data.objects.new(obj_info['nombre'], mesh)
        place(obj, unity_world(obj_info['mundo']))
        layer = int(obj_info.get('capa', 0))
        obj['kk_objeto_exportado'] = obj_index
        obj['kk_capa'] = layer
        path = obj_info.get('ruta', '')
        if mode == 'original' and obj_info['origen'] == 'item' and '/BodyTop/' in path:
            obj['kk_adjunto'] = path.removeprefix('CommonSpace')
        obj['kk_recibe_sombras'] = obj_info.get('recibe_sombras', True)
        used = [data['materiales'][i] for i in mats if i >= 0]
        if mode == 'rtx' and used and not any(receives_shadows(m) for m in used):
            obj['kk_recibe_sombras'] = False   # the Original decides it per material (receives, below)
        lightmap = obj_info.get('lightmap') if mode == 'original' else None
        lightmap_index = None
        if lightmap and 0 <= lightmap['indice'] < len((data.get('lightmaps') or {}).get('mapas') or []) \
                and data['lightmaps']['mapas'][lightmap['indice']]:
            lightmap_index = lightmap['indice']
            st = lightmap['escala_desplazamiento']
            obj[LIGHTMAP_SCALE] = (st[0], st[1], 0.0)
            obj[LIGHTMAP_OFFSET] = (st[2], st[3], 0.0)
        indices = tuple(i for i in builder.sources if luz.illuminates(data['luces'][i], layer))
        sun = escenario_xukmi.main_light(data, indices)
        more = luz.more_lights(data, obj, indices, sun) if mode == 'original' and shaders & set(luz.MORE_LIGHTS) else ()
        suns = [i for i in (sun, *more) if i is not None and builder.sources[i].data.type == 'SUN']
        if (mode == 'original' and any(builder.sources[i].data.use_shadow for i in suns)
                and obj['kk_recibe_sombras'] and any(escenario_xukmi.kind(s) for s in shaders)
                and all(shader_kind(s) not in ('standard', 'toon', 'mirror') for s in shaders)):
            obj['kk_sol_sombra'] = suns[0]
            if len(suns) > 1:
                obj[luz.CHANNELS] = suns[:3]
        by_index[obj_index] = obj
        obj['kk_visible'] = 1.0 if obj_info.get('visible', True) else 0.0   # helpers: Timeline keys this
        if shaders & set(PROJECTORS):
            helper_only(obj)
            obj['kk_proyector'] = json.dumps(data['materiales'][mats[0]], ensure_ascii=False)
            projector_objects.append(obj)
            helpers.add(obj)
            parts['fx'].objects.link(obj)
            continue
        two_sided = obj_info['sombras'] == 'TwoSided'

        def material_for(i):
            if i < 0:
                return None
            if i in effect_slots:
                return hidden_material(root.name)
            kind = shader_kind(data['materiales'][i]['shader'])
            toon = mode == 'original' and escenario_xukmi.kind(data['materiales'][i]['shader'])
            selected = sun if toon else None
            points = escenario_xukmi.vertex_light_indices(data, obj_info, active=active) if (
                toon in escenario_xukmi.VERTEX_LIT) else ()
            direct = indices if mode == 'original' and (
                kind in ('standard', 'toon') or data['materiales'][i]['shader'] == LIT_PARTICLE) else ()
            receives = bool(toon and 'kk_sol_sombra' in obj) and receives_shadows(data['materiales'][i])
            baked = lightmap_index if kind == 'standard' else None   # Standard and the shaders drawn as it
            fill = mode == 'rtx' and obj_info['origen'] == 'map' and map_fill_emission(data['materiales'][i])
            added = more if data['materiales'][i]['shader'] in luz.MORE_LIGHTS else ()
            channels = tuple(obj.get(luz.CHANNELS, ())) if receives else ()
            variant = (two_sided, selected, points, direct, receives, baked, fill, added, channels)
            if (i, variant) not in materials:
                builder.map_fill = fill
                builder.lightmap = baked
                builder.light_indices = direct
                builder.sun_index = selected
                builder.xukmi_light = selected is not None
                builder.xukmi_points = list(points)
                builder.shadow_source = builder.sources.get(selected) if receives else None
                if builder.shadow_source and not builder.shadow_source.data.use_shadow:     # only one of the others has it
                    builder.shadow_source = None
                builder.more_lights, builder.shadow_channels = added, channels
                definition = data['materiales'][i]
                material = builder.build(definition)
                # Overlay cutouts (e.g. speed lines) are absent from Unity's
                # camera depth texture. Dithered EEVEE surfaces write Z and
                # would incorrectly keep the overlay sharply in focus.
                if (mode == 'original' and definition['shader'] == 'Shader Forge/main_item_studio'
                        and definition.get('cola', 0) >= 4000
                        and ((data.get('camara') or {}).get('efectos') or {}).get('profundidad_campo')):
                    material.surface_render_method = 'BLENDED'
                    material.use_transparency_overlap = True
                if two_sided:   # Unity renders both faces of this object into the shadow maps
                    material.name += ' · shadow both sides'
                    material.use_backface_culling_shadow = False
                if toon and selected is None:
                    material.name += ' · no main light'
                if points:
                    material.name += ' · %d point lights' % len(points)
                if baked is not None:
                    material.name += ' · lightmap %d' % baked
                materials[i, variant] = material
            return materials[i, variant]

        # Unity draws the materials past a renderer's submesh count on its LAST submesh again, one pass each,
        # in order: Material Editor's material copies, a mosaic over a prop... A Blender face has one material,
        # so that submesh takes the first of those passes that draws something (screen effects draw nothing
        # here) and each later one becomes an overlay object on the same mesh (add_pass).
        count = len(data['mallas'][index]['submallas'])
        slot_mats, passes = list(mats), []
        if 0 < count < len(mats):
            slot_mats = list(mats[:count])
            drawn = [i for i in [mats[count - 1]] + list(mats[count:]) if i >= 0 and i not in effect_slots]
            if drawn:
                slot_mats[count - 1] = drawn[0]
                passes = drawn[1:]
        wanted = [material_for(i) for i in slot_mats]
        if obj.data.users == 1:
            for material in wanted:
                obj.data.materials.append(material)
        elif list(obj.data.materials) != wanted:
            # the same mesh with other materials (two Studio planes, one black and one with a picture):
            # this object keeps its own in object-linked slots
            for slot, material in zip(obj.material_slots, wanted):
                slot.link = 'OBJECT'
                slot.material = material
        obj.visible_shadow = obj_info['sombras'] != 'Off'
        if all(shader_kind(sh) in ('subtract', 'text') or sh in BEAM_SHADERS for sh in shaders):   # a transparent-queue shader: casts no shadow
            obj.visible_shadow = False
        if shaders and all(sh.startswith(('Skybox/', 'Shader Forge/UnlitSkyboxTest')) for sh in shaders):
            obj.visible_shadow = False   # a sky around the scene has no shadow pass: it must not block the sun
        if mode == 'rtx' and shaders and all(
                sh.startswith('Skybox/') or sh.endswith('Particles/Additive') for sh in shaders):
            # Unity composites these surfaces over the camera image. The
            # ambient probe and real lamps already provide scene lighting.
            obj.visible_diffuse = obj.visible_volume_scatter = False
            obj.visible_shadow = False
            if all(sh.endswith('Particles/Additive') for sh in shaders):
                obj.visible_glossy = False
        if obj_info['sombras'] == 'ShadowsOnly':   # invisible, it only casts shadows
            obj.visible_camera = obj.visible_diffuse = obj.visible_glossy = False
            obj.visible_transmission = obj.visible_volume_scatter = False
        particle_shader = any(shader_kind(sh) == 'particles' for sh in shaders)
        if particle_shader and LIT_PARTICLE not in shaders and obj_info['tipo'] != 'Particulas' and len(mats) == 1 and is_planar(mesh):
            # Drawn by the scenario materials (escenario_velos), with Unity's soft-particle fade.
            helper_only(obj)
            obj['kk_velo'] = json.dumps(data['materiales'][mats[0]], ensure_ascii=False)
            veil_objects.append(obj)
            helpers.add(obj)
            parts['fx'].objects.link(obj)
            continue
        if particle_shader:
            obj.visible_shadow = False   # unlit transparent shaders have no shadow pass in Unity
            particle_objects.append(obj)
        elif obj_info['sombras'] != 'ShadowsOnly' and any(
                m is not None and m.surface_render_method != 'BLENDED' for m in (slot.material for slot in obj.material_slots)):
            opaque_objects.append(obj)   # what Unity's depth texture holds (soft particles)
        target = parts['fx'] if obj_info['tipo'] == 'Particulas' or particle_shader else parts[obj_info['origen']]
        target.objects.link(obj)
        imported.append(obj)
        if not obj_info.get('visible', True):   # hidden at the exported instant; Timeline shows it later
            obj.hide_render = obj.hide_viewport = True
        for number, i in enumerate(passes, start=2):
            overlay = add_pass(obj, count, material_for(i), number, root.name)
            target.objects.link(overlay)
            imported.append(overlay)
            pass_objects.setdefault(obj_index, []).append(overlay)
    for obj in imported:   # once every object has its materials (shared meshes, object slots, passes)
        fill_uv_sets(obj.data, [slot.material for slot in obj.material_slots])

    for index, light in builder.sources.items():
        luz.link_lamp(light, data['luces'][index], light.users_collection[0], imported, mode)
        if light.data.type == 'SUN':
            escenario_xukmi.bind_light(root.name, light, index)
    escenario_xukmi.bind_points(root.name, lights_by_index)
    camera = build_camera(data)
    if camera:
        root.objects.link(camera)
        # Explicit Timeline transforms beat the second, quantized VMD camera.
        track = (data.get('animacion') or {}).get('camara') or {}
        if track.get('mundo'):
            camera['kk_camara_timeline'] = str(folder.resolve())
    from . import escenario_proyectores, escenario_velos
    escenario_proyectores.setup(projector_objects, data, root.name)
    escenario_velos.setup(veil_objects, data, builder, camera)
    escenario_velos.bake_soft_fade(particle_objects, opaque_objects, data, camera, key=context.scene.name)
    root['kk_modo'] = mode
    shadow = (data.get('sombreado') or {}).get('_ambientshadowG')
    if shadow:
        root['kk_ambiente_toon'] = shadow[:3]
    animation = escenario_animacion.apply(context.scene, data, raw, by_index, helpers, lights_by_index, camera,
                                          [(i, m) for (i, _), m in materials.items()], pass_objects)
    if mode == 'original':
        if builder.illustration and not data.get('animacion'):
            for i, obj in by_index.items():
                slots = data['objetos'][i]['materiales']
                if not slots or any(index < 0 for index in slots):
                    continue
                info = [data['materiales'][index] for index in slots]
                if all(m['shader'] == 'xukmi/MainItemPlus' and m['valores'].get('_OutlineOn', 0)
                       and m['valores'].get('_AnotherRampFull', 0) >= .999 for m in info):
                    width = info[0]['valores'].get('_LineWidthS', 1.) * (data.get('sombreado') or {}).get('_linewidthG', .5)
                    if width > 0:
                        escenario_xukmi.add_ink(obj, min(2., width * 2))
        if not any(m.get('nombre') == 'TextMesh' for m in data.get('mallas') or []):
            # exports older than Studio Motion 1.11.1 left Text Plugin's signs out: rebuilt, roughly, from the PNG
            from . import escenario_rotulos
            root['kk_rotulos'] = escenario_rotulos.add_labels(folder, data, by_index, parts['item'], builder)
        order_effects(imported, camera)
    order_text(data, by_index, camera, apart=mode == 'rtx')

    if animation:
        root['kk_animacion'] = animation
    elif skipped_animation:
        root['kk_animacion'] = 'Timeline animation not imported'
    # shaders drawn by the general rules (no copy of their own) and screen effects left out, by name
    generic = sorted({m['kk_shader_desconocido'] for m in materials.values() if 'kk_shader_desconocido' in m})
    outside = [s for s in generic if not catalogo.facts(s)]
    warnings = sorted({m['kk_aviso_shader'] for m in materials.values() if 'kk_aviso_shader' in m})
    root['kk_avisos_shaders'] = ' · '.join(warnings)
    root['kk_shaders_generales'] = ', '.join(generic)
    # Count Unity materials once, even when different light sets create several Blender variants.
    report = {}
    for (index, _), material in materials.items():
        profile = material.get('kk_shader_compatible')
        if not profile and 'kk_shader_desconocido' not in material:
            continue
        shader = data['materiales'][index]['shader']
        row = report.setdefault(shader, dict(perfil=profile or 'general', materiales=set(), pendientes=set()))
        row['materiales'].add(index)
        if material.get('kk_texturas_sin_conectar'):
            row['pendientes'].update(material['kk_texturas_sin_conectar'].split(', '))
    for row in report.values():
        row['materiales'] = len(row['materiales'])
        row['pendientes'] = sorted(row['pendientes'])
    root['kk_informe_materiales'] = json.dumps(report, ensure_ascii=False, sort_keys=True)

    from . import escenario_enfoque
    composited = {m['shader'] for m in escenario_enfoque.items(data)}
    skipped_shaders -= composited
    map_info = data.get('mapa') or {}
    root['kk_paquete_mapa'] = map_info.get('paquete') or ''
    map_missing = (map_info.get('id', -1) >= 0 and
                   (map_info.get('cargado') is False or
                    any('its geometry was not loaded' in w or 'no cargó su geometría' in w
                        for w in data.get('avisos', []))))
    root['kk_mapa_ausente'] = map_missing
    root['kk_efectos_compositor'] = ', '.join(sorted(composited))
    root['kk_objetos_exportados'] = len(data['objetos'])
    root['kk_objetos_importados'] = len(by_index)
    root['kk_efectos_omitidos'] = ', '.join(sorted(skipped_shaders))
    root['kk_resumen'] = (f"{len(by_index)} of {len(data['objetos'])} objects in 3D, {len(materials)} materials, "
                          f"{sum(1 for i in data['luces'] if i['activa'])} lights on"
                          + (", map missing in Studio" if map_missing else '')
                          + (f", {len(missing)} missing texture(s)" if missing else '')
                          + (f", {len(composited)} effect(s) in the compositor" if composited else '')
                          + (f", {mosaics} mosaic censor(s) removed" if mosaics else '')
                          + (f", {len(skipped_shaders)} screen effect(s) skipped" if skipped_shaders else '')
                          + (f", {len(generic)} shader(s) with general rules" if generic else '')
                          + (f" ({len(outside)} outside the catalog)" if outside else '')
                          + (' · ' + root['kk_avisos_shaders'] if warnings else ''))
    # Release the previous scene's opt-in shadow settings only after a successful import.
    if luz.PORTRAIT_BACKUP in context.scene:
        luz.portrait_shadows(context.scene)
    return root, data, camera


def lights_collection(root):
    return next((c for c in root.children if c.name.startswith(('Studio lights', 'Luces de Studio'))), None)


def light_collections(root):
    """(collection, light) of the scenario's own Studio lights (not their copies for the characters)."""
    lights = lights_collection(root)
    if lights is None:
        return []
    return [(c, o) for c in lights.children if CHARACTER_LIGHT not in c
            for o in c.objects if o.type == 'LIGHT' and CHARACTER_LIGHT not in o and luz.AUX not in o]


def setup_original_render(scene, data, camera, root, folder):
    """EEVEE as Unity's forward renderer: no ray tracing or GI, black world, Standard view;
    one extra view layer per point light and CharaStudio's camera effects in the compositor."""
    from . import escenario_post
    scene.render.engine = 'BLENDER_EEVEE'
    eevee = scene.eevee
    eevee.use_raytracing = False
    eevee.use_fast_gi = False
    eevee.use_shadows = True
    # A full 512 MB pool (2048 pages) makes EEVEE drop shadow pages at random ("Shadow buffer full"):
    # [SK] Access Denied needs 2803 pages. 1 GB holds 4096.
    eevee.shadow_pool_size = '1024'
    eevee.taa_render_samples = 64
    eevee.shadow_ray_count = 2
    eevee.shadow_step_count = 8
    luz.camera_settings(scene, data, camera)
    name = f'Unity world · {scene.name}'   # its own world: other scenes keep theirs
    world = bpy.data.worlds.new(name)
    scene.world = world
    world.use_nodes = True
    background = next((n for n in world.node_tree.nodes if n.type == 'BACKGROUND'), None)
    if background:
        background.inputs['Color'].default_value = (0, 0, 0, 1)
        background.inputs['Strength'].default_value = 0.0
    luz.reset_layers(scene)
    main = scene.view_layers[0]
    main[LIGHTS_ONLY] = 0.0
    main[luz.PASS] = 0.0
    main.use = True
    lights = light_collections(root)
    layers = []
    for collection, light in lights:
        if light.data.type not in ('POINT', 'SPOT'):
            continue
        name = f'Unity · {light.name}'
        layer = scene.view_layers.new(name)
        layer.use = True
        layer[luz.PASS] = float(light[luz.INDEX] + 1)
        layer[LIGHTS_ONLY] = 1.0
        layers.append((layer, light))
    own = {layer: light for layer, light in layers}
    for view_layer in scene.view_layers:
        for collection, light in lights:
            found = escenario_post.find_layer_collection(view_layer.layer_collection, collection)
            if found is None:
                continue
            # (bpy wrappers are compared with ==: the same view layer can come as different objects)
            if view_layer in own:       # a point light's layer: only that light
                found.exclude = light != own[view_layer]
            else:                       # the main layer: every light but the corrected point lights
                found.exclude = light.data.type in ('POINT', 'SPOT') and view_layer == main
    if layers:
        luz.preview_layer(scene, main, root)
    escenario_post.build(scene, data, folder, main, layers)
    sync_light_layers(scene)
    return layers


CHARACTER_LIGHT = 'kk_luz_personajes'   # on a point light's copy for the characters: the light it copies


unity_falloff = luz.falloff


def scenario_tree(scene):
    """The scenario root collections in this scene and every collection under them."""
    roots = [c for c in scene.collection.children_recursive if PROP in c]
    inside = set()
    for root in roots:
        inside.add(root)
        inside.update(root.children_recursive)
    return roots, inside


def refresh_beams(scene):
    """Replace only static, legacy beam slots. Reuse packed images even if
    the original export folder has moved. Keep shared mesh materials intact.
    """
    replacements = {}
    skipped = set()
    for root in scenario_tree(scene)[0]:
        mode = root.get('kk_modo', 'original')
        for obj in root.all_objects:
            if obj.type != 'MESH' or not obj.is_editable:
                continue
            changed = False
            for slot in obj.material_slots:
                old = slot.material
                if not old or old.get('kk_haz') or UNITY not in old or 'Lightbeam/' not in old[UNITY]:
                    continue
                info = json.loads(old[UNITY])
                if info['shader'] not in BEAM_SHADERS:
                    continue
                if old not in replacements:
                    tree = old.node_tree
                    if (not tree or tree.animation_data or old.animation_data
                            or info.get('kk_animado') or '_DetailTex' in info['texturas']):
                        skipped.add(old)
                        continue
                    builder = MaterialBuilder(None, {}, mode, root.name)
                    for node in tree.nodes:
                        if node.type == 'TEX_IMAGE' and node.image and node.label in info['texturas']:
                            builder.images[info['texturas'][node.label]['textura']] = node.image
                    if info['texturas'].get('_MainTex', {}).get('textura') not in builder.images:
                        skipped.add(old)
                        continue
                    replacements[old] = builder.build(info)
                slot.link = 'OBJECT'
                slot.material = replacements[old]
                changed = True
            if changed and all(s.material and s.material.get('kk_haz') for s in obj.material_slots):
                obj.visible_shadow = False
    return len(replacements), len(skipped)


def outside_collections(scene, inside):
    """The highest collections that hold nothing of a scenario: characters and the user's own things."""
    out = []

    def visit(collection):
        for child in collection.children:
            if child in inside:
                continue
            if any(c in inside for c in child.children_recursive):
                visit(child)
            else:
                out.append(child)
    visit(scene.collection)
    return out


def light_layers(scene):
    """(main view layer, [the point lights' view layers]) of the "original" mode, or (None, [])."""
    layers = [v for v in scene.view_layers if v.name.startswith('Unity · ') and v.get(LIGHTS_ONLY, 0.0) >= 0.5]
    if not layers:
        return None, []
    main = next((v for v in scene.view_layers if v.get(LIGHTS_ONLY, 1.0) < 0.5), scene.view_layers[0])
    return main, layers


def needs_light_sync(scene):
    """Something outside the scenario (a character added later) still shows in a point light's layer."""
    from .escenario_post import find_layer_collection
    main, layers = light_layers(scene)
    if not layers:
        return False
    _, inside = scenario_tree(scene)
    for collection in outside_collections(scene, inside):
        for layer in layers:
            found = find_layer_collection(layer.layer_collection, collection)
            if found is not None and not found.exclude and not found.holdout:
                return True
    return False


def character_anchor(light, collections, view_layer):
    """Median distance from the light to the rendered meshes of those collections, as posed now (evaluated
    bounding box centres: a take moves the meshes through the rig, not the objects). Hidden in the viewport
    still counts: what matters is the render."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    origin = light.matrix_world.translation
    distances = []
    for collection in collections:
        for obj in collection.all_objects:
            if obj.type != 'MESH' or obj.hide_render or view_layer.objects.get(obj.name) is None:
                continue
            posed = obj.evaluated_get(depsgraph)
            centre = sum((posed.matrix_world @ Vector(corner) for corner in posed.bound_box), Vector()) / 8
            distances.append(((centre - origin).length, obj, centre))
    distances.sort(key=lambda item: item[0])
    return distances[len(distances) // 2][1:] if distances else None


def drive(target_id, path, index, expression, variables):
    """A driver on target_id.path[index]; variables: [(name, id_type, id, data_path)]."""
    curve = target_id.driver_add(path, index) if index >= 0 else target_id.driver_add(path)
    driver = curve.driver
    driver.type = 'SCRIPTED'
    for var in list(driver.variables):
        driver.variables.remove(var)
    for name, id_type, idblock, data_path in variables:
        var = driver.variables.new()
        var.name, var.type = name, 'SINGLE_PROP'
        var.targets[0].id_type = id_type
        var.targets[0].id = idblock
        var.targets[0].data_path = data_path
    driver.expression = expression
    return curve


def character_light(root, light, receivers, anchor):
    """Native lamp for objects imported separately, following the light and the rig."""
    lights = lights_collection(root)
    copy = next((o for c in lights.children if c.get(CHARACTER_LIGHT) == light.name
                 for o in c.objects if o.get(CHARACTER_LIGHT) == light.name), None)
    if copy is None:
        own = bpy.data.collections.new(f'Light · {light.name} · characters')
        own[CHARACTER_LIGHT] = light.name
        lights.children.link(own)
        copy = luz.follow(light, own, 'personajes')
        copy[CHARACTER_LIGHT] = light.name
        copy.light_linking.receiver_collection = bpy.data.collections.new(f'Characters · {light.name}')
        copy.light_linking.blocker_collection = light.light_linking.blocker_collection
        strength = light.data.get('kk_fuerza_sombra', 1.0)
        if 0.0 < strength < 1.0:
            fill = luz.follow(copy, own, 'shadow lightness')
            fill.data.use_shadow = False
            fill.light_linking.receiver_collection = copy.light_linking.receiver_collection
            for prop in ('diffuse_factor', 'specular_factor', 'volume_factor', 'transmission_factor'):
                setattr(fill.data, prop, 1 - strength)
    if anchor:
        luz.bind_distance(copy, light, anchor)
    linked = copy.light_linking.receiver_collection
    for child in list(linked.children):
        if child not in receivers:
            linked.children.unlink(child)
    for child in receivers:
        if child not in linked.children.values():
            linked.children.link(child)
    return copy


def sync_light_layers(scene):
    """Apply Studio's character mask to outside collections in every mode.
    In Original, map materials correct each point or spot pass at the surface.
    Ordinary external materials are holdouts there and take light from a fitted
    copy in the main view and preview. Repeat after adding characters."""
    from .escenario_post import find_layer_collection
    main, layers = light_layers(scene)
    if main is None:
        main = scene.view_layers[0]
    roots, inside = scenario_tree(scene)
    roots = [root for root in roots if not getattr(
        find_layer_collection(main.layer_collection, root), 'exclude', True)]
    if not roots:
        return ''
    outside = outside_collections(scene, inside)
    from . import personaje_accesorios
    personaje_accesorios.sync_props(roots, outside)
    has_subjects = any(o.type in {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META', 'VOLUME'} and not o.hide_render
                       for c in outside for o in c.all_objects)

    def mirror(layer_collection):
        for child in layer_collection.children:
            if child.collection in inside:
                if PROP in child.collection and child.collection not in roots:
                    child.exclude = True
                continue
            twin = find_layer_collection(main.layer_collection, child.collection)
            if twin is not None:
                child.exclude = twin.exclude
                child.indirect_only = twin.indirect_only
                child.holdout = twin.holdout
            if not child.exclude:
                mirror(child)

    def hold(layer_collection):
        if layer_collection.exclude:
            return
        layer_collection.holdout = True
        for child in layer_collection.children:
            hold(child)

    for layer in layers:
        mirror(layer.layer_collection)
        for collection in outside:
            found = find_layer_collection(layer.layer_collection, collection)
            if found is not None:
                hold(found)

    copies = 0
    sources = []
    ambient = None
    for root in roots:
        original = root.get('kk_modo') == 'original' and scene.render.engine == 'BLENDER_EEVEE'
        if original:
            ambient = tuple(root.get('kk_ambiente_toon', (0., 0., 0.)))
        for collection, light in light_collections(root):
            if UNITY not in light.data:
                continue
            reaches_characters = luz.illuminates(json.loads(light.data[UNITY]), 10)
            if reaches_characters and original:
                sources.append(light)
            fit = bool(layers) and light.data.type in ('POINT', 'SPOT')
            exclude = not reaches_characters or (fit and has_subjects)
            luz.exclude_external(light, collection, outside if exclude else [], masked=not reaches_characters)
            if not fit:
                continue
            existing = [c for c in lights_collection(root).children if c.get(CHARACTER_LIGHT) == light.name]
            if not has_subjects or not reaches_characters:
                for own in existing:   # no characters any more: no copy
                    for obj in list(own.objects):
                        bpy.data.objects.remove(obj)
                    bpy.data.collections.remove(own)
                continue
            copy = character_light(root, light, outside, character_anchor(light, outside, main))
            copies += 1
            own = copy.users_collection[0]
            for view_layer in scene.view_layers:
                found = find_layer_collection(view_layer.layer_collection, own)
                if found is not None:
                    found.exclude = view_layer != main and not view_layer.get(luz.PREVIEW)

    # characters drawn by Studio's own shaders (or back to KKBP's materials) before KKBP's light sync,
    # which then sees only the materials still KKBP's
    from . import personaje_shaders
    personaje_shaders.sync(scene, roots, ambient is not None)
    from . import personaje_luz, escenario_xukmi
    ramp = None
    if ambient is not None and len(roots) == 1:
        root = roots[0]
        # Older imports share the ramp with scenario materials by name.
        ramp = root.get('kk_rampa_personaje') or bpy.data.node_groups.get(
            tagged(escenario_xukmi.RAMP_GROUP, root.name))
    illustration = len(roots) == 1 and roots[0].get('kk_ilustracion', False)
    count = personaje_luz.sync(outside, sources, ambient, ramp, illustration)
    tint = f' · {count} KKBP materials with Studio light' if count else ''
    if not layers:
        return 'Studio light masks updated.' + tint
    # lights that are not Studio's also light the scenario in the point lights' layers, and get added again
    foreign = sorted({o.name for c in outside for o in c.all_objects
                      if o.type == 'LIGHT' and not o.hide_render}
                     | {o.name for o in scene.collection.objects if o.type == 'LIGHT' and not o.hide_render})
    summary = (f'{len(outside)} collection(s) outside the scenery as holdout in {len(layers)} light layer(s)'
               + (f', {copies} point light(s) for the characters' if copies else ''))
    if foreign:
        summary += '. Lights that are not from Studio (they add to the scene): ' + ', '.join(foreign)
    return summary + tint


def setup_improved_render(scene, data, camera, root, folder, exposure=0.0, fog=0.0, sun_boost=3.0):
    """"Enhanced": EEVEE with ray tracing, global illumination and soft shadows; the world is a sky of
    Unity's ambient colour; the scenario's lights keep their colour and position; AgX in the compositor."""
    from . import escenario_post
    scene.render.engine = 'BLENDER_EEVEE'
    eevee = scene.eevee
    eevee.use_raytracing = True
    eevee.ray_tracing_method = 'SCREEN'
    eevee.ray_tracing_options.resolution_scale = '2'
    eevee.ray_tracing_options.use_denoise = True
    eevee.use_fast_gi = True
    eevee.fast_gi_method = 'GLOBAL_ILLUMINATION'
    eevee.use_shadows = True
    eevee.shadow_ray_count = 2
    eevee.shadow_step_count = 8
    # The 512 MB default pool fills up with the soft shadows of a lit map: EEVEE then drops shadow pages at
    # random, so light leaks onto walls and the leaks change from frame to frame (flicker). 1 GB holds them.
    eevee.shadow_pool_size = '1024'
    eevee.use_volumetric_shadows = True
    eevee.volumetric_tile_size = '4'
    eevee.volumetric_samples = 64
    eevee.taa_render_samples = 64
    luz.camera_settings(scene, data, camera)
    luz.reset_layers(scene)
    # the sky: Unity's ambient colour lights the room through its openings (and GI does the rest)
    name = f'Enhanced world · {scene.name}'
    world = bpy.data.worlds.new(name)
    scene.world = world
    world.use_nodes = True
    nodes = world.node_tree.nodes
    background = next((n for n in nodes if n.type == 'BACKGROUND'), None) or nodes.new('ShaderNodeBackground')
    sh = luz.ambient_coefficients(data)
    background.inputs['Color'].default_value = (max(sh[0], 0.0), max(sh[9], 0.0), max(sh[18], 0.0), 1.0)
    background.inputs['Strength'].default_value = 1.0
    output = next((n for n in nodes if n.type == 'OUTPUT_WORLD'), None) or nodes.new('ShaderNodeOutputWorld')
    world.node_tree.links.new(background.outputs[0], output.inputs['Surface'])
    for link in list(output.inputs['Volume'].links):
        world.node_tree.links.remove(link)
    if fog > 0:
        volume = nodes.new('ShaderNodeVolumePrincipled')
        volume.inputs['Density'].default_value = fog
        volume.inputs['Anisotropy'].default_value = 0.5
        world.node_tree.links.new(volume.outputs[0], output.inputs['Volume'])

    # one view layer with every light; soft shadows
    main = scene.view_layers[0]
    main[LIGHTS_ONLY] = 0.0
    main[luz.PASS] = 0.0
    main.use = True
    main.use_pass_position = False
    for collection, light in light_collections(root):
        from .escenario_post import find_layer_collection
        found = find_layer_collection(main.layer_collection, collection)
        if found is not None:
            found.exclude = False
        if light.data.type == 'SUN':
            light.data.energy *= sun_boost
            light.data.angle = math.radians(1.5)
        else:
            light.data.shadow_soft_size = max(light.data.shadow_soft_size, 0.08)
    escenario_post.build_improved(scene, exposure, data=data, folder=folder)
    sync_light_layers(scene)
