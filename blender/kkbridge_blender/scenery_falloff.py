"""Unity Forward irradiance, evaluated at the material point, before transparency.

EEVEE samples shadows and the BRDF. Each punctual render pass contains a single
source, so the irradiance ratio converts both diffuse and specular lobes without
moving a shadow edge. The ordinary 3D preview has all sources together and uses
the ratio of the two unoccluded sums. Their shadows can overlap differently there.
"""
import math

import bpy

from .studio_scenery import arrange, drive
from .scenery_light import FOUR_PI2, INDEX, PASS, RANGE_MIN, SPOT_EDGE
from .scenery_xukmi import Graph


def transform(socket, source, components, expr):
    """World-space transform driver, including constraints. No Python callbacks."""
    driver = socket.driver_add('default_value').driver
    driver.type = 'SCRIPTED'
    for component in components:
        var = driver.variables.new()
        var.name = component[-1].lower()
        var.type = 'TRANSFORMS'
        target = var.targets[0]
        target.id = source
        target.transform_type = component
        target.transform_space = 'WORLD_SPACE'
        target.rotation_mode = 'QUATERNION'
    driver.expression = expr


def axis(g, source):
    """+Z of a Blender light, the direction *toward* its source."""
    node = g.n.new('ShaderNodeCombineXYZ')
    node.label = 'Spotlight axis'
    for i, expr in enumerate(('2*(x*z+w*y)', '2*(y*z-w*x)', '1-2*(x*x+y*y)')):
        transform(node.inputs[i], source, ('ROT_W', 'ROT_X', 'ROT_Y', 'ROT_Z'), expr)
    return node.outputs[0]


def value(g, source, prop):
    lamp = g.n.new('ShaderNodeValue')
    lamp.label = prop
    output = lamp.outputs[0]
    output.default_value = getattr(source.data, prop)
    drive(output, 'default_value', -1, 'v', [('v', 'LIGHT', source.data, prop)])
    return output


def color(g, source):
    node = g.n.new('ShaderNodeCombineXYZ')
    node.label = source.name
    for i, socket in enumerate(node.inputs):
        drive(socket, 'default_value', -1, 'c*e*(1-h)',
              [('c', 'LIGHT', source.data, f'color[{i}]'), ('e', 'LIGHT', source.data, 'energy'),
               ('h', 'OBJECT', source, 'hide_render')])
    return node.outputs[0]


def unity_radial(g, q):
    """q = (distance / range)^2. Also used in the Cycles light shader."""
    uv = g.f('MAXIMUM', 0.0, g.f('SUBTRACT', q, .5 / 1024))
    fade = g.f('MULTIPLY', g.f('SUBTRACT', 1.0, uv), 1 / .36, clamp=True)
    atten = g.f('DIVIDE', fade, g.f('MULTIPLY_ADD', uv, 25.0, 1.0))
    return g.f('MULTIPLY', atten, g.f('LESS_THAN', q, 1.0))


def cone_profile(g, cosine, half_angle):
    """Default Unity spot cookie projected in the light's tangent plane."""
    cos2 = g.f('MULTIPLY', cosine, cosine)
    tan2 = g.f('DIVIDE', g.f('SUBTRACT', 1.0, cos2, clamp=True), g.f('MAXIMUM', 1e-8, cos2))
    radius = g.f('DIVIDE', g.f('SQRT', tan2), g.f('TANGENT', half_angle))
    curve = g.n.new('ShaderNodeValToRGB')
    curve.label = 'Studio spotlight profile'
    ramp = curve.color_ramp
    ramp.interpolation = 'LINEAR'
    ramp.elements[0].position = .60
    ramp.elements[0].color = (1, 1, 1, 1)
    ramp.elements[1].color = (0, 0, 0, 1)
    for i, power in enumerate(SPOT_EDGE[1:-1], 1):
        ramp.elements.new(.60 + .02 * i).color = (power, power, power, 1.0)
    g._set(curve.inputs[0], radius)
    return g.f('MULTIPLY', curve.outputs[0], g.f('GREATER_THAN', cosine, 0.0))


def cone(g, source, direction):
    half = g.f('MULTIPLY', .5, value(g, source, 'spot_size'))
    outside = g.f('COSINE', half)
    width = g.f('MULTIPLY', g.f('SUBTRACT', 1.0, outside), value(g, source, 'spot_blend'))
    cosine = g.v('DOT_PRODUCT', axis(g, source), direction)
    t = g.f('DIVIDE', g.f('SUBTRACT', cosine, outside), g.f('MAXIMUM', width, 1e-8), clamp=True)
    native = g.f('MULTIPLY', g.f('MULTIPLY', t, t), g.f('MULTIPLY_ADD', t, -2.0, 3.0))
    return native, cone_profile(g, cosine, half)


def punctual(g, source, position):
    """Direction and scalar attenuation for a Studio point light or spotlight."""
    loc = g.n.new('ShaderNodeCombineXYZ')
    loc.label = 'Spotlight position'
    for i, component in enumerate('XYZ'):
        loc.inputs[i].default_value = source.location[i]
        transform(loc.inputs[i], source, ('LOC_' + component,), component.lower())
    offset = g.sub(loc.outputs[0], position)
    direction = g.v('NORMALIZE', offset)
    d2 = g.v('DOT_PRODUCT', offset, offset)
    reach = g.f('MAXIMUM', RANGE_MIN, value(g, source, 'cutoff_distance'))
    r2 = g.f('MULTIPLY', reach, reach)
    q = g.f('DIVIDE', d2, r2)
    # EEVEE already fades to zero over the custom influence radius.
    cutoff = g.f('SUBTRACT', 1.0, g.f('MULTIPLY', q, q), clamp=True)
    native = g.f('DIVIDE', g.f('MULTIPLY', cutoff, cutoff), g.f('MAXIMUM', d2, 1e-8))
    d0 = source.data['kk_d0']
    reference_inv = g.f('ADD', 1.0 / (d0 * d0), g.f('DIVIDE', 25.0, r2))
    unity = g.f('MULTIPLY', unity_radial(g, q), reference_inv)
    if source.data.type == 'SPOT':
        edge, profile = cone(g, source, direction)
        native = g.f('MULTIPLY', native, edge)
        unity = g.f('MULTIPLY', unity, profile)
    native = g.f('MULTIPLY', native, 1.0 / FOUR_PI2)
    unity = g.f('MULTIPLY', unity, 1.0 / FOUR_PI2)
    return direction, native, unity


def irradiance(g, source, position, normal, current_pass):
    """Unshadowed EEVEE and Unity RGB for this lamp, masked by render layer."""
    if source.data.type == 'SUN':
        direction = axis(g, source)
        native = unity = 1.0 / math.pi
        index = 0.0
    else:
        direction, native, unity = punctual(g, source, position)
        index = source[INDEX] + 1
    # Pass -1 shows all the lights. The isolated passes only take their own.
    active = g.f('ADD', g.f('LESS_THAN', current_pass, -.5),
                 g.f('COMPARE', current_pass, index, .25))
    nl = g.f('MAXIMUM', g.v('DOT_PRODUCT', normal, direction), 1e-5)
    rgb = g.v('SCALE', color(g, source), scale=g.f('MULTIPLY', nl, active))
    return g.v('SCALE', rgb, scale=native), g.v('SCALE', rgb, scale=unity)


def correction_group(builder):
    """Reuse one graph per set of lights which reach the mesh's Unity layer."""
    indices = builder.light_indices
    if indices in builder.corrections:
        return builder.corrections[indices]
    sources = [builder.sources[i] for i in indices]
    if not any(source.data.type in ('POINT', 'SPOT') for source in sources):
        return None
    group = bpy.data.node_groups.new(f'KK · Atenuación · {builder.tag}', 'ShaderNodeTree')
    builder.corrections[indices] = group
    group.interface.new_socket(name='Normal', in_out='INPUT', socket_type='NodeSocketVector')
    group.interface.new_socket(name='Factor', in_out='OUTPUT', socket_type='NodeSocketVector')
    g = Graph(group)
    normal = g.n.new('NodeGroupInput').outputs[0]
    position = g.n.new('ShaderNodeNewGeometry').outputs['Position']
    layer = g.n.new('ShaderNodeAttribute')
    layer.attribute_type = 'VIEW_LAYER'
    layer.attribute_name = PASS
    total_native = total_unity = None
    for source in sources:
        native, unity = irradiance(g, source, position, normal, layer.outputs['Fac'])
        total_native = native if total_native is None else g.add(total_native, native)
        total_unity = unity if total_unity is None else g.add(total_unity, unity)
    ratio = g.v('DIVIDE', g.add(total_unity, 1e-12), g.add(total_native, 1e-12))
    g._set(g.n.new('NodeGroupOutput').inputs[0], ratio)
    arrange(group)
    return group


def corrected(builder, g, direct, normal=None):
    group = correction_group(builder)
    if group is None:
        return direct
    node = g.n.new('ShaderNodeGroup')
    node.node_tree = group
    node.label = 'Studio intensity and cone'
    if normal is None:
        normal = g.n.new('ShaderNodeNewGeometry').outputs['Normal']
    g._set(node.inputs[0], normal)
    return g.mul(direct, node.outputs[0])


def ambient(g, sh, normal, base, gamma):
    """Unity SphericalHarmonicsL2.Evaluate on the actual shaded normal.
    Unity x,y,z correspond to -Blender X, Blender Z, -Blender Y."""
    if not any(abs(sh[i]) > 1e-6 for i in range(27) if i % 9):
        return base
    xyz = g.n.new('ShaderNodeSeparateXYZ')
    g._set(xyz.inputs[0], normal)
    x, y, z = g.math('MULTIPLY', xyz.outputs[0], -1), xyz.outputs[2], g.math('MULTIPLY', xyz.outputs[1], -1)
    m = g.math
    terms = (1, y, z, x, m('MULTIPLY', x, y), m('MULTIPLY', y, z),
             m('MULTIPLY_ADD', m('MULTIPLY', z, z), 3, -1), m('MULTIPLY', z, x),
             m('SUBTRACT', m('MULTIPLY', x, x), m('MULTIPLY', y, y)))
    result = g.n.new('ShaderNodeCombineXYZ')
    for channel in range(3):
        s = sh[channel * 9:channel * 9 + 9]
        c = s[0]
        for k in range(1, 9):
            if abs(s[k]) > 1e-7:
                c = m('MULTIPLY_ADD', terms[k], s[k], c)
        c = m('MAXIMUM', c, 0)
        if gamma:
            c = m('MAXIMUM', 0, m('MULTIPLY_ADD', m('POWER', c, 1 / 2.4), 1.055, -.055))
        g._set(result.inputs[channel], c)
    return result.outputs[0]
