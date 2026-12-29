"""CharaStudio's camera in Blender's compositor, for the "original" look.

All measured against CharaStudio's own captures of [MHM] Tavern (KKSCENE_080211):
- point and spot passes arrive already attenuated in the material (escenario_atenuacion.py).
  The compositor only adds them. The Position pass is still used by spatial effects.
- Amplify Occlusion: an approximation from EEVEE's own ambient occlusion pass, before bloom and grading.
- BloomAndFlares (Add): blur(max(colour - threshold, 0)) * intensity, a small blur.
- Amplify Color: the full LUT on sRGB-encoded, clamped colour, then back to linear; with a blend LUT
  ("lut_mezcla"), the two lookups mixed by its blend amount. Bloom then LUT: 0.47 levels of 255 of error.
"""
import math
from pathlib import Path

import bpy

GROUP = 'KK · Cámara de Studio'
# BloomAndFlares' blur: 2 x 2 separable 7-tap passes at quarter resolution; this sigma in full-resolution
# pixels at 1080 lines is the one checked against Studio's captures (Tavern: 0.47 levels of 255).
BLOOM_SIGMA_1080 = 4.0
# The Blur node's Gaussian: its size is 3 sigma (measured 2026-12-14 on an impulse: 3.02-3.03 at 6-24 px).
BLUR_SIZE_PER_SIGMA = 3.0


class Comp:
    def __init__(self, tree):
        self.n, self.l = tree.nodes, tree.links

    def set(self, socket, value):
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
                self.set(socket, value)
        return node.outputs[0]

    def mix(self, blend, factor, a, b, clamp=False):
        node = self.n.new('ShaderNodeMix'); node.data_type = 'RGBA'; node.blend_type = blend
        node.clamp_result = clamp
        self.set(node.inputs[0], factor); self.set(node.inputs[6], a); self.set(node.inputs[7], b)
        return node.outputs[2]


def srgb_curve(c, n, image, encode):
    """The sRGB transfer curve per channel, with math nodes (Convert Colorspace passes images through
    unchanged in this compositor)."""
    rgb = n.new('CompositorNodeSeparateColor'); c.l.new(image, rgb.inputs[0])
    out = n.new('CompositorNodeCombineColor')
    for i in range(3):
        x = rgb.outputs[i]
        if encode:
            linear = c.math('MULTIPLY', x, 12.92)
            curve = c.math('MULTIPLY_ADD', c.math('POWER', c.math('MAXIMUM', x, 0.0), 1 / 2.4), 1.055, -0.055)
            select = c.math('GREATER_THAN', x, 0.0031308)
        else:
            linear = c.math('DIVIDE', x, 12.92)
            curve = c.math('POWER', c.math('DIVIDE', c.math('ADD', c.math('MAXIMUM', x, 0.0), 0.055), 1.055), 2.4)
            select = c.math('GREATER_THAN', x, 0.04045)
        c.l.new(c.math('MULTIPLY_ADD', select, c.math('SUBTRACT', curve, linear), linear), out.inputs[i])
    return out.outputs[0]


def find_layer_collection(layer_collection, collection):
    if layer_collection.collection == collection:
        return layer_collection
    for child in layer_collection.children:
        hit = find_layer_collection(child, collection)
        if hit:
            return hit
    return None


def build(scene, data, folder, main_layer, point_layers, source=None, camera_effects=True):
    """point_layers: [(view layer, light object)]. source: an image to use instead of the render (tests).
    camera_effects False: only what Unity draws in the scene (the light layers and xukmi's FX items), the
    picture before the camera's own effects (bloom, Amplify Color, vignette), as Studio's linear capture."""
    name = f'{GROUP} · {scene.name}'   # one per scene: it reads that scene's render layers
    # A user may have edited or shared the previous compositor with another scene.
    tree = bpy.data.node_groups.new(name, 'CompositorNodeTree')
    tree.interface.new_socket('Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    c = Comp(tree)
    n = tree.nodes
    out = n.new('NodeGroupOutput')
    from . import escenario_enfoque
    depth = occlusion = None
    camera = data.get('camara') or {}
    effects = (camera.get('efectos') or {}) if camera_effects else {}
    dof = effects.get('profundidad_campo')
    ao = effects.get('oclusion') or {}
    if source is not None:
        node = n.new('CompositorNodeImage'); node.image = source
        image = node.outputs['Image']
    else:
        if escenario_enfoque.items(data):
            main_layer.use_pass_z = True
        if dof:
            main_layer.use_pass_z = True
        use_ao = (ao.get('ApplyMethod') == 'PostEffect' and ao.get('Radius', 0) > 0
                  and ao.get('Intensity', 0) > 0 and hasattr(main_layer.eevee, 'ambient_occlusion_distance'))
        if use_ao:
            main_layer.use_pass_ambient_occlusion = True
            main_layer.eevee.ambient_occlusion_distance = ao['Radius'] * .5
        node = n.new('CompositorNodeRLayers'); node.scene = scene; node.layer = main_layer.name
        image = node.outputs['Image']
        if use_ao:
            occlusion = node.outputs.get('Ambient Occlusion')
        if main_layer.use_pass_z:
            depth = node.outputs['Depth']
        for layer, light in point_layers:
            node = n.new('CompositorNodeRLayers'); node.scene = scene; node.layer = layer.name
            node.label = light.name
            image = c.mix('ADD', 1.0, image, node.outputs['Image'])

    for material in escenario_enfoque.items(data) if depth is not None else ():
        image = escenario_enfoque.blur(c, image, depth, material, data, scene)
    if occlusion is not None:
        image = ambient_occlusion(c, image, occlusion, ao)

    bloom = effects.get('bloom')
    if bloom and bloom.get('intensidad', 0) > 0:
        rgb = n.new('CompositorNodeSeparateColor'); c.l.new(image, rgb.inputs[0])
        bright = n.new('CompositorNodeCombineColor')
        for i in range(3):
            c.l.new(c.math('MAXIMUM', c.math('SUBTRACT', rgb.outputs[i], bloom['umbral']), 0.0), bright.inputs[i])
        blur = n.new('CompositorNodeBlur'); blur.name = 'Bloom'
        blur.inputs['Type'].default_value = 'Gaussian'
        size = BLOOM_SIGMA_1080 * BLUR_SIZE_PER_SIGMA * scene.render.resolution_y / 1080 \
            * bloom.get('dispersion', 0.8) / 0.8 * math.sqrt(max(bloom.get('iteraciones', 2), 1) / 2)
        blur.inputs['Size'].default_value = (size, size)
        c.l.new(bright.outputs[0], blur.inputs['Image'])
        image = c.mix('ADD', bloom['intensidad'], image, blur.outputs[0])

    image = studio_table(c, n, image, folder, effects.get('color'))

    image = vignette(c, n, image, effects.get('vineta'), scene)
    image = depth_of_field(c, image, depth, dof, effects.get('distancia_focal'))

    c.l.new(image, out.inputs[0])
    if source is None:
        viewport_input(scene, tree)
    scene.compositing_node_group = tree
    scene.render.use_compositing = True
    refresh_characters(scene)
    return tree


def studio_table(c, n, image, folder, grade):
    """Amplify Color: Studio's colour table over a scene-linear picture."""
    lut_path = Path(folder) / grade['lut'] if grade and grade.get('lut') else None
    blend_path = Path(folder) / grade['lut_mezcla'] if grade and grade.get('lut_mezcla') else None
    amount = min(1., max(0., grade.get('mezcla', 0.))) if grade else 0.
    # At full blend only the second LUT contributes. Skip two full-frame
    # UV lookups and the mix, even when the primary table was not exported.
    if amount == 1. and blend_path is not None and blend_path.is_file():
        lut_path, amount = blend_path, 0.
    if lut_path is not None and lut_path.is_file():
        lut = bpy.data.images.load(str(lut_path), check_existing=True)
        lut.colorspace_settings.name = 'Non-Color'
        exposure = grade.get('exposicion', 1.0)
        clamped = c.mix('MULTIPLY', 1.0, image, exposure, clamp=True)
        rgb = n.new('CompositorNodeSeparateColor'); c.l.new(srgb_curve(c, n, clamped, True), rgb.inputs[0])
        r, gch, b = rgb.outputs[0], rgb.outputs[1], rgb.outputs[2]
        # Amplify Color's lookup: 32 slices of 32 x 32 side by side
        slice_pos = c.math('MULTIPLY', b, 31.0)
        x0 = c.math('ADD', c.math('MULTIPLY_ADD', r, 31 / 1024, 0.5 / 1024),
                    c.math('DIVIDE', c.math('FLOOR', slice_pos), 32.0))
        y = c.math('MULTIPLY_ADD', gch, 0.96875, 0.015625)
        # with a blend LUT, Amplify Color looks up lerp(LutTexture, LutBlendTexture, BlendAmount) (its
        # blend cache): the same as mixing the two lookups
        luts = [(lut, 1.0)]
        if blend_path is not None and blend_path.is_file() and amount > 0:
            second = bpy.data.images.load(str(blend_path), check_existing=True)
            second.colorspace_settings.name = 'Non-Color'
            luts.append((second, amount))
        graded = None
        for table, weight in luts:
            samples = []
            for offset in (0.0, 1 / 32):
                uv = n.new('ShaderNodeCombineXYZ')
                c.l.new(c.math('ADD', x0, offset), uv.inputs[0]); c.l.new(y, uv.inputs[1])
                uv.inputs[2].default_value = 1.0   # Map UV reads the third component as alpha
                lookup = n.new('CompositorNodeImage'); lookup.image = table
                mapped = n.new('CompositorNodeMapUV')
                mapped.inputs['Interpolation'].default_value = 'Bilinear'
                c.l.new(lookup.outputs['Image'], mapped.inputs['Image']); c.l.new(uv.outputs[0], mapped.inputs['UV'])
                samples.append(mapped.outputs[0])
            result = c.mix('MIX', c.math('FRACT', slice_pos), samples[0], samples[1])
            graded = result if graded is None else c.mix('MIX', weight, graded, result)
        image = srgb_curve(c, n, graded, False)
    return image


VIEWPORT_INPUT = 'KK · Vista como F12'


def viewport_input(scene, tree=None):
    """Let the rendered viewport show the same picture as F12 through this tree.

    The viewport compositor reads only the view layer the window shows; every other Render Layers node is
    empty there (Blender's draw/engines/compositor). F12 likewise leaves the layers it does not render
    empty. So the preview layer (every light together, not rendered by F12) is added to each output of the
    main layer: in F12 it adds nothing, in the viewport the main layer adds nothing. Colour and depth are
    summed, alpha is the larger of the two, so F12's numbers stay exactly what they were.
    Returns False when there is no tree to patch, or no preview layer (the main layer already holds every
    light: the viewport just shows it)."""
    from .escenario_luz import PREVIEW
    tree = tree or scene.compositing_node_group
    if tree is None or not tree.name.startswith(GROUP):
        return False
    preview = next((v for v in scene.view_layers if v.get(PREVIEW)), None)
    if preview is None:
        return False
    nodes = [n for n in tree.nodes if n.bl_idname == 'CompositorNodeRLayers']
    if any(n.layer == preview.name for n in nodes):
        return True
    from .escenario import light_layers
    first = light_layers(scene)[0] or scene.view_layers[0]
    main = next((n for n in nodes if n.layer == first.name), None)
    if main is None:
        return False
    preview.use_pass_position = first.use_pass_position
    preview.use_pass_z = first.use_pass_z
    if first.use_pass_ambient_occlusion:
        preview.use_pass_ambient_occlusion = True
        preview.eevee.ambient_occlusion_distance = first.eevee.ambient_occlusion_distance
    c = Comp(tree)
    extra = tree.nodes.new('CompositorNodeRLayers')
    extra.name = extra.label = VIEWPORT_INPUT
    extra.scene, extra.layer = scene, preview.name
    extra.location = main.location.x, main.location.y - 400
    for output in main.outputs:
        if not output.enabled or not output.is_linked or output.name not in extra.outputs:
            continue
        other = extra.outputs[output.name]
        targets = [link.to_socket for link in output.links]
        if output.type == 'RGBA':
            a = c.n.new('CompositorNodeSeparateColor'); c.l.new(output, a.inputs[0])
            b = c.n.new('CompositorNodeSeparateColor'); c.l.new(other, b.inputs[0])
            joined = c.n.new('CompositorNodeCombineColor')
            for i in range(4):
                c.l.new(c.math('MAXIMUM' if i == 3 else 'ADD', a.outputs[i], b.outputs[i]), joined.inputs[i])
            total = joined.outputs[0]
        elif output.type == 'VECTOR':
            a = c.n.new('ShaderNodeSeparateXYZ'); c.l.new(output, a.inputs[0])
            b = c.n.new('ShaderNodeSeparateXYZ'); c.l.new(other, b.inputs[0])
            joined = c.n.new('ShaderNodeCombineXYZ')
            for i in range(3):
                c.l.new(c.math('ADD', a.outputs[i], b.outputs[i]), joined.inputs[i])
            total = joined.outputs[0]
        else:
            total = c.math('MAXIMUM' if output.name == 'Alpha' else 'ADD', output, other)
        for target in targets:
            c.l.new(total, target)
    return True


def ambient_occlusion(c, image, visibility, settings):
    """Match the contrast of Amplify's post pass using EEVEE visibility.

    EEVEE returns zero off the geometry (including the sky), not maximum
    occlusion. Reject these samples before filtering and again after it.
    The distance, bias and contrast are approximate, fitted to linear
    capture pairs with only Amplify Occlusion toggled.
    """
    valid = c.math('GREATER_THAN', visibility, .00001)
    amount = c.math('MULTIPLY', valid, c.math('SUBTRACT', 1., visibility, clamp=True))
    if settings.get('BlurEnabled'):
        size = settings.get('BlurRadius', 0) * math.sqrt(max(0, settings.get('BlurPasses', 1)))
        if size > 0:
            blur = c.n.new('CompositorNodeBlur')
            blur.name = blur.label = 'Oclusión · suavizado'
            blur.inputs['Type'].default_value = 'Gaussian'
            radius = min(64., size * .75 * BLUR_SIZE_PER_SIGMA)
            blur.inputs['Size'].default_value = (radius, radius)
            c.l.new(amount, blur.inputs['Image'])
            amount = c.math('MULTIPLY', valid, blur.outputs['Image'])
    bias = min(.95, max(0., settings.get('Bias', .25) * .15))
    weight = c.math('DIVIDE', c.math('SUBTRACT', amount, bias), 1.-bias, clamp=True)
    contrast = max(.01, settings.get('PowerExponent', 1.) * 1.5)
    strength = c.math('MULTIPLY', c.math('POWER', weight, contrast), .55 * settings['Intensity'], clamp=True)
    tint = tuple(settings.get('Tint', (0., 0., 0., 1.))[:3]) + (1.,)
    result = c.mix('MULTIPLY', strength, image, tint)
    result.node.name = result.node.label = 'Oclusión ambiental · Studio'
    return result


def depth_of_field(c, image, depth, effect, focus):
    """Approximate the DiscBlur pass of Unity's DepthOfField with the compositor's circular kernel.
    Focal size is a band around the focal plane. Outside it the circle grows with reciprocal depth.
    The depth texture and the camera target are both in scene units."""
    if not effect or depth is None or not focus or focus <= 0:
        return image
    aperture = min(max(float(effect.get('aperture', 0.0)), 0.0), 0.999)
    width = max(float(effect.get('maxBlurSize', 0.0)), 0.0)
    if not aperture or not width:
        return image
    delta = c.math('SUBTRACT', 1.0, c.math('DIVIDE', focus, c.math('MAXIMUM', depth, 1e-5)))
    offset = c.math('ABSOLUTE', delta) if effect.get('nearBlur') else delta
    outside = c.math('SUBTRACT', offset, max(0.0, effect.get('focalSize', 0.0)))
    circle = c.math('MULTIPLY', outside, aperture / (1.0 - aperture), clamp=True)
    # The half-resolution disc with maxBlurSize 2 has sigma ~3 px on the full frame.
    # A uniform disc of radius R has sigma R/2 in either axis.
    radius = min(32.0, width * (1.5 if effect.get('highResolution') else 3.0))
    node = c.n.new('CompositorNodeDefocus')
    node.name = node.label = 'Profundidad de campo · Studio'
    node.use_zbuffer, node.bokeh, node.blur_max, node.z_scale = False, 'CIRCLE', radius, 1.0
    c.l.new(image, node.inputs['Image'])
    c.l.new(c.math('MULTIPLY', circle, radius), node.inputs['Z'])
    return node.outputs['Image']


def vignette(c, n, image, settings, scene):
    """Unity's VignetteAndChromaticAberration (Standard Assets), after Amplify Color as on Studio's camera:
    with d = dot(2 uv - 1, 2 uv - 1), the corners blend towards a blurred copy by saturate(_Blur * d) and
    the picture is multiplied by 1 - d * _Intensity, where _Intensity = 1 / (1 - intensity) - 1 and
    _Blur = 1 / (1 - blur) - 1 (measured on CharaStudio: 1 - 0.106 d for intensity 0.1).
    The blurred copy: half resolution, two passes of the 7-tap separable blur at blurSpread / 512."""
    if not settings:
        return image
    intensity = min(float(settings.get('intensity', 0.0)), 0.999)
    blur = min(float(settings.get('blur', 0.0)), 0.999)
    if intensity <= 0 and blur <= 0:
        return image
    coords = n.new('CompositorNodeImageCoordinates'); c.l.new(image, coords.inputs[0])
    xyz = n.new('ShaderNodeSeparateXYZ'); c.l.new(coords.outputs['Normalized'], xyz.inputs[0])
    u = c.math('MULTIPLY_ADD', xyz.outputs[0], 2.0, -1.0)
    v = c.math('MULTIPLY_ADD', xyz.outputs[1], 2.0, -1.0)
    d = c.math('MULTIPLY_ADD', u, u, c.math('MULTIPLY', v, v))
    if blur > 0:
        amount = 1.0 / (1.0 - blur) - 1.0
        # each pass: taps at 1, 2, 3 steps (0.15, 0.10, 0.05 a side) = sigma 1.41 steps; a step is
        # blurSpread / 512 of the height; two passes, plus the half-resolution copy
        step = float(settings.get('blurSpread', 0.75)) / 512 * scene.render.resolution_y
        sigma = math.sqrt(2 * (1.41 * step) ** 2 + 0.5 ** 2)
        soft = n.new('CompositorNodeBlur'); soft.name = 'Viñeta · desenfoque'
        soft.inputs['Type'].default_value = 'Gaussian'
        size = sigma * BLUR_SIZE_PER_SIGMA
        soft.inputs['Size'].default_value = (size, size)
        c.l.new(image, soft.inputs['Image'])
        image = c.mix('MIX', c.math('MULTIPLY', d, amount, clamp=True), image, soft.outputs[0])
    if intensity > 0:
        mask = c.math('SUBTRACT', 1.0, c.math('MULTIPLY', d, 1.0 / (1.0 - intensity) - 1.0))
        image = c.mix('MULTIPLY', 1.0, image, mask)
    return image


# ---------------------------------------------------------------- "mejorado": filmic camera

IMPROVED_GROUP = 'KK · Cámara mejorada'
# Minimal AgX (Benjamin Wrensch's fit of Blender's AgX): it works with any OCIO configuration, also
# the fallback one some Linux builds end up with (only "Standard").
AGX_INSET = ((0.842479062253094, 0.0784335999999992, 0.0792237451477643),
             (0.0423282422610123, 0.878468636469772, 0.0791661274605434),
             (0.0423756549057051, 0.0784336, 0.879142973793104))
AGX_OUTSET = ((1.19687900512017, -0.0980208811401368, -0.0990297440797205),
              (-0.0528968517574562, 1.15190312990417, -0.0989611768448433),
              (-0.0529716355144438, -0.0980434501171241, 1.15107367264116))
AGX_EV = (-12.47393, 4.026069)
AGX_CURVE = (15.5, -40.14, 31.96, -6.868, 0.4298, 0.1191, -0.00232)   # x^6 ... x^0
AGX_LOOKS = {'base': (1.0, 1.0), 'punchy': (1.35, 1.4), 'suave': (1.15, 1.15),
             'vistoso': (1.40, 1.40)}   # power, saturation


def matrix(c, n, image, rows):
    rgb = n.new('CompositorNodeSeparateColor'); c.l.new(image, rgb.inputs[0])
    out = n.new('CompositorNodeCombineColor')
    for i, row in enumerate(rows):
        value = c.math('MULTIPLY', rgb.outputs[0], row[0])
        value = c.math('MULTIPLY_ADD', rgb.outputs[1], row[1], value)
        value = c.math('MULTIPLY_ADD', rgb.outputs[2], row[2], value)
        c.l.new(value, out.inputs[i])
    return out.outputs[0]


def agx(c, n, image, look='suave'):
    """Scene-linear in, display-linear out (the Standard view then encodes it to sRGB exactly)."""
    power, saturation = AGX_LOOKS[look]
    low, high = AGX_EV
    inset = matrix(c, n, image, AGX_INSET)
    rgb = n.new('CompositorNodeSeparateColor'); c.l.new(inset, rgb.inputs[0])
    graded = n.new('CompositorNodeCombineColor')
    channels = []
    for i in range(3):
        x = c.math('LOGARITHM', c.math('MAXIMUM', rgb.outputs[i], 1e-10), 2.0)
        x = c.math('DIVIDE', c.math('SUBTRACT', c.math('MINIMUM', c.math('MAXIMUM', x, low), high), low), high - low)
        y = AGX_CURVE[0]
        for k in AGX_CURVE[1:]:
            y = c.math('MULTIPLY_ADD', y, x, k) if not isinstance(y, float) else c.math('MULTIPLY_ADD', x, y, k)
        channels.append(c.math('POWER', c.math('MAXIMUM', y, 0.0), power))
    # saturation around the luma (ASC CDL "sat")
    luma = c.math('MULTIPLY', channels[0], 0.2126)
    luma = c.math('MULTIPLY_ADD', channels[1], 0.7152, luma)
    luma = c.math('MULTIPLY_ADD', channels[2], 0.0722, luma)
    for i, ch in enumerate(channels):
        c.l.new(c.math('MULTIPLY_ADD', c.math('SUBTRACT', ch, luma), saturation, luma), graded.inputs[i])
    outset = matrix(c, n, graded.outputs[0], AGX_OUTSET)
    rgb = n.new('CompositorNodeSeparateColor'); c.l.new(outset, rgb.inputs[0])
    clamped = n.new('CompositorNodeCombineColor')
    for i in range(3):
        c.l.new(c.math('MINIMUM', c.math('MAXIMUM', rgb.outputs[i], 0.0), 1.0), clamped.inputs[i])
    return srgb_curve(c, n, clamped.outputs[0], False)


MATTE = 'Personajes'                       # the compositor's mask of the characters
SCENERY = 'Filtro de Studio en el fondo'   # and the node that holds how much of the table the scenery takes
# Path-traced shade is still darker than Studio's toon shade on its items, and the table crushes it to black.
# Lift: x * (1 + FILL * exp(-luma / FILL_END)). Fitted on seven scenes against Studio's captures (2026-12-21):
# mean Lab difference of the scenery 21.7 without the table, 12.6 with it, the maps' own light and the ambient.
FILL, FILL_END = 1., .09
SHOULDER = .8


def scenery(c, n, image, folder, grade):
    """The scenery as Studio's camera shows it: shade lifted, highlights eased and its colour table. Studio cuts
    every channel at 1 on its own, so a strong orange glow over the sky ends pale yellow, not orange; but the
    bounced light of a lamp in a room would lose its colour too. Half of the easing goes channel by channel, half
    keeps the hue. No AgX, which greys white backdrops."""
    rgb = n.new('CompositorNodeSeparateColor'); c.l.new(image, rgb.inputs[0])
    luma = c.math('MULTIPLY', rgb.outputs[0], .2126)
    luma = c.math('MULTIPLY_ADD', rgb.outputs[1], .7152, luma)
    luma = c.math('MAXIMUM', c.math('MULTIPLY_ADD', rgb.outputs[2], .0722, luma), 0.)
    lift = c.math('MULTIPLY_ADD', c.math('EXPONENT', c.math('DIVIDE', luma, -FILL_END)), FILL, 1.)

    def ease(value):
        over = c.math('MAXIMUM', c.math('SUBTRACT', value, SHOULDER), 0.)
        soft = c.math('MULTIPLY', c.math('EXPONENT', c.math('DIVIDE', over, SHOULDER - 1.)), 1. - SHOULDER)
        return c.math('MINIMUM', value, c.math('SUBTRACT', 1., soft))

    lifted = [c.math('MULTIPLY', c.math('MAXIMUM', rgb.outputs[i], 0.), lift) for i in range(3)]
    top = c.math('MAXIMUM', c.math('MAXIMUM', c.math('MAXIMUM', lifted[0], lifted[1]), lifted[2]), 1e-6)
    hue = c.math('DIVIDE', ease(top), top)
    eased = n.new('CompositorNodeCombineColor')
    for i, value in enumerate(lifted):
        both = c.math('MULTIPLY_ADD', value, hue, ease(value))
        c.l.new(c.math('MULTIPLY', both, .5), eased.inputs[i])
    return studio_table(c, n, eased.outputs[0], folder, grade)


def character_roots(scene):
    """The topmost object of every KKBP character: Cryptomatte's asset name for all its parts."""
    from . import escenario
    from .personaje_pbr import ORIGINAL
    mine = {obj for root in escenario.scenario_tree(scene)[0] for obj in root.all_objects}
    names = set()
    for obj in scene.objects:
        if obj.type != 'MESH' or obj in mine or not any(
                slot.material and (ORIGINAL in slot.material or slot.material.name.startswith('KK '))
                for slot in obj.material_slots):
            continue
        rig = obj.find_armature()
        if rig is None:
            continue
        while rig.parent is not None:
            rig = rig.parent
        names.add(rig.name)
    return sorted(names)


def refresh_characters(scene):
    """The characters left out of the scenery's filter: their textures already hold Studio's colours."""
    tree = scene.compositing_node_group
    node = tree.nodes.get(MATTE) if tree is not None else None
    if node is None:
        return
    names = ','.join(character_roots(scene))
    if node.matte_id != names:
        node.matte_id = names


def set_scenery(scene, amount):
    """How much of Studio's table the scenery takes, 0-1. False: this compositor has no such filter."""
    tree = scene.compositing_node_group
    node = tree.nodes.get(SCENERY) if tree is not None else None
    if node is None:
        return False
    node.inputs[1].default_value = amount
    return True


def filtered(c, n, camera_image, image, scene, folder, grade, amount):
    """The scenery through Studio's table; the characters stay as the camera shows them."""
    layer = scene.view_layers[0]
    layer.use_pass_cryptomatte_asset = True
    matte = n.new('CompositorNodeCryptomatteV2')
    matte.name = matte.label = MATTE
    matte.source, matte.scene = 'RENDER', scene
    matte.layer_name = f'{layer.name}.CryptoAsset'
    # Without the pass (some viewports) the mask is empty and the characters would be coloured twice: no filter
    seen = n.new('CompositorNodeLevels'); c.l.new(matte.outputs['Pick'], seen.inputs[0])
    share = n.new('ShaderNodeMath'); share.name = share.label = SCENERY
    share.operation = 'MULTIPLY'
    c.l.new(c.math('GREATER_THAN', seen.outputs['Maximum'], 0.), share.inputs[0])
    share.inputs[1].default_value = amount
    outside = c.math('SUBTRACT', 1., matte.outputs['Matte'], clamp=True)
    return c.mix('MIX', c.math('MULTIPLY', outside, share.outputs[0]), camera_image,
                 scenery(c, n, image, folder, grade))


def build_improved(scene, exposure=0.0, bloom=0.08, vignette=0.18, look='suave', *, data=None, folder=None, camera_effects=None,
                   filter_scenery=None):
    """Render > exposure > bloom (Glare) > lens vignette > AgX. filter_scenery 0-1: the scenery takes Studio's
    colour table instead of AgX."""
    name = f'{IMPROVED_GROUP} · {scene.name}'
    tree = bpy.data.node_groups.new(name, 'CompositorNodeTree')
    tree.interface.new_socket('Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    c = Comp(tree)
    n = tree.nodes
    out = n.new('NodeGroupOutput')
    from . import escenario_enfoque
    main = scene.view_layers[0]
    camera_effects = camera_effects or {}
    dof = camera_effects.get('profundidad_campo')
    if dof:
        main.use_pass_z = True
    if escenario_enfoque.items(data):
        main.use_pass_z = True
    layers = n.new('CompositorNodeRLayers')
    layers.scene = scene
    layers.layer = main.name
    image = layers.outputs['Image']
    for material in escenario_enfoque.items(data):
        image = escenario_enfoque.blur(c, image, layers.outputs.get('Depth'), material, data, scene)
    image = c.mix('MULTIPLY', 1.0, image, 2.0 ** exposure)
    if bloom > 0:
        glare = n.new('CompositorNodeGlare'); glare.name = 'Bloom'
        glare.inputs['Type'].default_value = 'Bloom'
        glare.inputs['Quality'].default_value = 'High'
        glare.inputs['Threshold'].default_value = 1.0
        glare.inputs['Strength'].default_value = bloom
        glare.inputs['Size'].default_value = 0.7
        c.l.new(image, glare.inputs['Image'])
        image = glare.outputs[0]
    if vignette > 0:
        coords = n.new('CompositorNodeImageCoordinates'); c.l.new(image, coords.inputs[0])
        xyz = n.new('ShaderNodeSeparateXYZ'); c.l.new(coords.outputs['Normalized'], xyz.inputs[0])
        u = c.math('MULTIPLY_ADD', xyz.outputs[0], 2.0, -1.0)
        v = c.math('MULTIPLY_ADD', xyz.outputs[1], 2.0, -1.0)
        radius = c.math('SQRT', c.math('MULTIPLY_ADD', u, u, c.math('MULTIPLY', v, v)))
        keep = c.math('SUBTRACT', 1.0, c.math('MULTIPLY', c.math('POWER', c.math('DIVIDE', radius, math.sqrt(2)), 2.5), vignette))
        image = c.mix('MULTIPLY', 1.0, image, c.math('MAXIMUM', keep, 0.0))
    if dof:
        image = depth_of_field(c, image, layers.outputs.get('Depth'), dof, camera_effects.get('distancia_focal'))
    from .personaje_color import blended_table
    table = blended_table(folder, camera_effects.get('color')) if folder else None
    linear, image = image, agx(c, n, image, look)
    if filter_scenery is not None and table is not None:
        image = filtered(c, n, image, linear, scene, folder, camera_effects['color'], filter_scenery)
    # AgX replaces Studio's colour table, but a table without any colour is a black and white picture
    if table is not None and float((table.max(2) - table.min(2)).mean()) < .02:
        grey = n.new('CompositorNodeRGBToBW'); grey.label = 'Blanco y negro de Studio'
        c.l.new(image, grey.inputs[0])
        image = grey.outputs[0]
    c.l.new(image, out.inputs[0])
    scene.compositing_node_group = tree
    scene.render.use_compositing = True
    refresh_characters(scene)
    return tree
