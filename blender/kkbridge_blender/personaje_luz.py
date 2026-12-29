"""Studio light colour for KKBP's two-tone materials in Original mode.

The exported ramp drives compatible V9 materials under a single directional
light. Local lights use separate hair and clothing responses. KKBP keeps
its original normal maps, permalight mask, two-tone blend and opacity.
"""
import math

import bpy

from . import escenario_atenuacion as atten
from .escenario import arrange, drive
from .escenario_xukmi import Graph
from .personaje_pbr import material_kind, ORIGINAL

MARK = 'kkbridge_tinte'
TONES = ('Light image', 'Dark image')


# Private copies retain an ID reference so even a saved/reopened file can
# restore the original KKBP shader, including when all of its users switched.
ORIGINAL_SHADER = 'kkbridge_shader_kkbp'
RAMP_SUN = 'kkbridge_sol_rampa'
RAMP_TREE = 'kkbridge_rampa_studio'


def directional_shader(original, sun, ramp):
    """Replace V9's fixed threshold before its permalight masks, on a copy."""
    shade = original.nodes.get('shade')
    if not shade or shade.type != 'GROUP' or not shade.node_tree or shade.node_tree.library:
        return original
    nodes = shade.node_tree.nodes
    curve = nodes.get('ColorRamp.002')
    diffuse = nodes.get('Diffuse BSDF')
    factor = nodes.get('Math')
    mono = nodes.get('RGB to BW')
    measure = nodes.get('Shader to RGB')

    def fed(socket, node):
        return socket.is_linked and socket.links[0].from_node == node

    if not (curve and curve.type == 'VALTORGB' and mono and mono.type == 'RGBTOBW'
            and factor and factor.type == 'MATH' and factor.operation == 'MULTIPLY'
            and measure and measure.type == 'SHADERTORGB' and diffuse and diffuse.type == 'BSDF_DIFFUSE'
            and fed(mono.inputs[0], curve) and fed(curve.inputs[0], factor)
            and fed(factor.inputs[0], measure) and fed(measure.inputs[0], diffuse)
            and factor.inputs[1].is_linked and diffuse.inputs['Normal'].is_linked
            and not diffuse.inputs['Color'].is_linked):
        return original
    # Leave manually edited ramps and different template versions alone.
    stops = curve.color_ramp.elements
    if len(stops) != 3 or curve.color_ramp.interpolation != 'B_SPLINE' or any(
            abs(stop.position - pos) > 1e-5 or any(abs(c - grey) > 1e-5 for c in stop.color[:3])
            for stop, (pos, grey) in zip(stops, ((0., 0.), (.14672026, .01308118), (.19194521, 1.)))):
        return original

    shader = original.copy()
    shader.use_fake_user = False
    shader.name = '.KK · Studio'
    shader[ORIGINAL_SHADER] = original
    shader[RAMP_SUN], shader[RAMP_TREE] = sun, ramp
    tree = shade.node_tree.copy()
    tree.use_fake_user = False
    tree.name = '.Toon shading · Studio'
    shader.nodes['shade'].node_tree = tree
    g = Graph(tree)
    diffuse = g.n['Diffuse BSDF']
    normal = diffuse.inputs['Normal'].links[0].from_socket
    nl = g.f('MAXIMUM', 0., g.v('DOT_PRODUCT', normal, atten.axis(g, sun)))
    lookup = g.n.new('ShaderNodeGroup')
    lookup.node_tree = ramp
    lookup.label = 'Rampa de Studio'
    strength = g.n['Math'].inputs[1].links[0].from_socket
    g._set(lookup.inputs['U'], g.f('MULTIPLY', nl, strength))

    # The native diffuse already includes the fractional shadow fill. Divide
    # out the unoccluded irradiance before applying visibility to the ramp.
    # A visible black key still supplies its direction in Studio.
    albedo = tuple(diffuse.inputs['Color'].default_value[:3])
    expected = g.mul(atten.color(g, sun), tuple(v / math.pi for v in albedo))

    def luminance(color):
        mono = g.n.new('ShaderNodeRGBToBW')
        g._set(mono.inputs[0], color)
        return mono.outputs[0]

    unoccluded = g.f('MULTIPLY', nl, luminance(expected))
    actual = luminance(g.n['Shader to RGB'].outputs['Color'])
    ratio = g.f('DIVIDE', actual, g.f('MAXIMUM', unoccluded, 1e-6), clamp=True)
    visibility = g.f('MAXIMUM', ratio, g.f('LESS_THAN', unoccluded, 1e-6))
    visible = g.n.new('ShaderNodeValue').outputs[0]
    drive(visible, 'default_value', -1, '1-h', [('h', 'OBJECT', sun, 'hide_render')])
    weight = g.f('MULTIPLY', lookup.outputs['Rampa'], g.f('MULTIPLY', visibility, visible))
    g._set(g.n['RGB to BW'].inputs[0], weight)
    arrange(tree)
    return shader


def lighting(sources, ambient, kind=None, ramp=None, sun=None, illustration=False):
    tree = bpy.data.node_groups.new('KK · Luz de personaje', 'ShaderNodeTree')
    for name in TONES:
        for side in ('INPUT', 'OUTPUT'):
            tree.interface.new_socket(name, in_out=side, socket_type='NodeSocketColor')
    tree.interface.new_socket('Reflejo', in_out='INPUT', socket_type='NodeSocketFloat')
    tree.interface.new_socket('Intensidad', in_out='INPUT', socket_type='NodeSocketFloat')
    if ramp:
        strength = tree.interface.new_socket('Sombra toon', in_out='INPUT', socket_type='NodeSocketFloat')
        strength.min_value, strength.max_value, strength.default_value = 0., 1., 1.
    g = Graph(tree)
    inputs = g.n.new('NodeGroupInput').outputs
    out = g.n.new('NodeGroupOutput')
    geo = g.n.new('ShaderNodeNewGeometry').outputs
    # Linear RGB. Baked KKBP already contains a neutral key light.
    # Keep a white unit key neutral, even with no point lights.
    # Shader Forge uses max(ambient, 0.4 + 0.6 * _LightColor0).
    base = .4 if kind == 'directional' else .45
    key = base
    points = 0.0

    def lookup(facing, bias):
        curve = g.n.new('ShaderNodeGroup')
        curve.node_tree = ramp
        curve.label = 'Rampa de Studio'
        g._set(curve.inputs['U'], g.f('ADD', facing, bias))
        return curve.outputs['Rampa']

    # A black Directional Chara still defines the toon boundary in Studio.
    # Its rotation, not its energy, controls the shadow under the sleeves.
    if kind == 'cloth':
        visible = g.n.new('ShaderNodeValue').outputs[0]
        drive(visible, 'default_value', -1, '1-h', [('h', 'OBJECT', sun, 'hide_render')])
        amount = g.f('MULTIPLY', inputs['Sombra toon'], visible)
        facing = g.v('DOT_PRODUCT', geo['Normal'], atten.axis(g, sun))
        band = lookup(facing, -.10)
        shade = g.flerp(1., g.flerp(.26, 1., g.f('MULTIPLY', band, band)), amount)

    incident = 0.0
    for source in sources:
        if source.data.type == 'SUN':
            key = g.mad(atten.color(g, source), (1 - base) / math.pi, key)
        else:
            direction, _, unity = atten.punctual(g, source, geo['Position'])
            # KKBP handles the toon terminator. Wrap the diffuse response
            # to avoid shading the silhouette twice.
            facing = g.v('DOT_PRODUCT', geo['Normal'], direction)
            wrap = g.f('MULTIPLY_ADD', facing, .5, .5, clamp=True)
            color = atten.color(g, source)
            if kind == 'hair':
                incident = g.mad(color, unity, incident)
                # A nearby lamp can break across the bangs independently of
                # a distant fill. Apply the ramp before adding the two lights.
                band = lookup(facing, .31)
                wrap = g.flerp(wrap, g.f('MULTIPLY', wrap, g.flerp(.06, 1.06, band)), inputs['Sombra toon'])
            elif kind == 'cloth':
                # Compress the smooth Lambert gradient inside the lit band.
                flat = g.f('MULTIPLY_ADD', facing, .045, .68, clamp=True)
                wrap = g.flerp(wrap, flat, amount)
            points = g.mad(color, g.f('MULTIPLY', unity, wrap), points)
    key = g.v('MAXIMUM', key, ambient)
    if kind == 'hair':
        # Keep local highlights visible where several bright lights overlap.
        limit = g.flerp(1.42, 1.87, inputs['Sombra toon'])
        points = g.clamp(points, hi=limit)
    else:
        points = g.clamp(points, hi=1.42)
    shine = g.mul(points, inputs['Reflejo'])
    if kind == 'hair':
        # Desaturate grazing reflections. Scale by actual incoming light so
        # the silhouette stays dark if all lights are off.
        nv = g.v('DOT_PRODUCT', geo['Normal'], geo['Incoming'])
        edge = g.f('SUBTRACT', 1., nv, clamp=True)
        rim = g.f('MULTIPLY', edge, inputs['Sombra toon'])
        incoming = g.f('MINIMUM', 2., g.v('LENGTH', incident))
        reflection = g.f('MULTIPLY', inputs['Reflejo'], incoming)
        shine = g.mad(reflection, g.f('MULTIPLY', rim, .20), shine)
    for name in TONES:
        # Ease the light response on bright texels to keep the baked
        # highlights legible after Studio bloom and colour grading.
        light = g.n.new('ShaderNodeRGBToBW')
        g._set(light.inputs[0], inputs[name])
        fade = g.f('MULTIPLY', light.outputs[0], 2., clamp=True)
        gain = g.flerp(inputs['Intensidad'], .36, fade)
        tint = g.mad(points, gain, key)
        result = g.mad(inputs[name], tint, shine)
        if kind == 'cloth':
            # KKBP already darkens folds and cuffs via its second texture.
            # Avoid applying the entire Studio shadow twice on the dark side.
            weight = shade if name == 'Light image' else g.flerp(1., shade, .27)
            result = g.mul(result, weight)
        if illustration:
            if kind == 'skin':
                # Lift the dark tone towards the key colour, keeping the
                # texture detail that an extra white point light would clip.
                rgb = g.lerp(inputs[name], inputs['Light image'], .65)
                peak = g.sep(rgb)[0]
                neutral = g.mul((1., .88, .82), peak)
                result = g.mul(g.lerp(rgb, neutral, .68), tint)
            elif kind == 'cloth':
                result = g.lerp(result, g.mul(inputs['Light image'], tint), .58)
            elif kind == 'hair':
                result = g.lerp(result, g.mul(inputs[name], key), .58)
        g._set(out.inputs[name], result)
    arrange(tree)
    return tree


def sync(outside, sources, ambient, ramp=None, illustration=False):
    """Share one group per response. Bypass on switching away from Original."""
    sun = max((o for o in sources if o.data.type == 'SUN'),
              key=lambda o: (not o.hide_render, o.data.energy), default=None)
    local = any(o.data.type in ('POINT', 'SPOT') for o in sources)
    directional = ramp and sun and len(sources) == 1 and not illustration
    shaders = {}
    replaced = set()
    groups = {}
    old = set()
    count = 0
    materials = {slot.material: obj for col in outside for obj in col.all_objects
                 if obj.type == 'MESH' for slot in obj.material_slots if slot.material}
    for mat, obj in materials.items():
        tree = mat.node_tree
        if not tree or mat.library or ORIGINAL in mat:
            continue
        shader = tree.nodes.get('shader')
        if not shader or shader.type != 'GROUP' or not shader.node_tree:
            continue
        if not all(shader.inputs.get(k) and shader.inputs[k].is_linked for k in TONES):
            continue
        previous = shader.node_tree
        original = previous.get(ORIGINAL_SHADER)
        if original and (not directional or ambient is None or previous.get(RAMP_SUN) != sun
                         or previous.get(RAMP_TREE) != ramp):
            shader.node_tree = original
            replaced.add(previous)
        node = next((n for n in tree.nodes if n.get(MARK)), None)
        if node:
            old.add(node.node_tree)
        if ambient is None:
            if node:
                for k in TONES:
                    if node.inputs[k].is_linked:
                        source = node.inputs[k].links[0].from_socket
                        for link in list(node.outputs[k].links):
                            tree.links.new(source, link.to_socket)
                tree.nodes.remove(node)
            continue
        if not any(k in mat for k in ('body', 'hair', 'outfit')):
            continue
        if not shader.node_tree.name.startswith('.KK'):
            continue
        # Only insert on KKBP's unmodified texture inputs. Leave hand-graded
        # materials and other add-ons' colour corrections in place.
        if not node and any(shader.inputs[k].links[0].from_node.type != 'TEX_IMAGE' for k in TONES):
            continue
        kind = material_kind(mat, obj)
        variant = None
        if directional and not mat.name.startswith('Outline '):
            base = shader.node_tree.get(ORIGINAL_SHADER) or shader.node_tree
            if base not in shaders:
                shaders[base] = shader.node_tree if base != shader.node_tree else directional_shader(base, sun, ramp)
            if shader.node_tree != shaders[base]:
                shader.node_tree = shaders[base]
            if shader.node_tree != base:
                variant = 'directional'
        elif ramp and local and not mat.name.startswith('Outline '):
            if kind == 'hair' and 'hair' in mat:
                variant = 'hair'
            elif kind == 'cloth' and 'outfit' in mat and sun:
                variant = 'cloth'
            elif illustration and kind == 'skin':
                variant = 'skin'
        if variant not in groups:
            groups[variant] = lighting(sources, ambient, variant, ramp if variant in ('cloth', 'hair') else None, sun, illustration)
        group = groups[variant]
        count += 1
        if node:
            # Preserve edited socket values, links and node placement on resync.
            node.node_tree = group
            continue
        node = tree.nodes.new('ShaderNodeGroup')
        node.node_tree = group
        node[MARK] = True
        node.label = 'Luz de Studio'
        node.location = (shader.location.x - 240, shader.location.y + 260)
        node.inputs['Reflejo'].default_value = {'hair': .103, 'cloth': .017}.get(kind, 0)
        node.inputs['Intensidad'].default_value = {'hair': .88, 'cloth': 1.18}.get(kind, .38)
        for k in TONES:
            dst = shader.inputs[k]
            tree.links.new(dst.links[0].from_socket, node.inputs[k])
            tree.links.new(node.outputs[k], dst)
    for previous in replaced:
        if not previous.users:
            nested = previous.nodes['shade'].node_tree
            bpy.data.node_groups.remove(previous)
            if nested and not nested.users:
                bpy.data.node_groups.remove(nested)
    for previous in old:
        if previous and not previous.users:
            bpy.data.node_groups.remove(previous)
    return count
