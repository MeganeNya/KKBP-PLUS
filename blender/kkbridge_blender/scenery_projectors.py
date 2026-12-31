"""Additive light projectors (xukmi/Effects/ProjectorAdd): a box that adds a soft warm glow onto
whatever is inside it, with no shading, shadows or albedo.

Every scenario material carries the shared node group "KK · Proyectores": for each projector it reads
the surface position in the box's own space (Texture Coordinate > Object, the box spans -0.5..0.5)
and returns  colour * alpha * strength * (1 - |p * (2 / scale)|) ** power  inside the box.
Fitted against CharaStudio ([MHM] Tavern, captures with and without the projectors): the light is the
projector's linear colour exactly (no albedo), falling off as an ellipsoid twice as long along the
box's local X; error 0.006 on a mean of 0.026.
"""
import json

from .studio_scenery import Nodes, linear_color, projector_group, visible_value

FALLOFF = {'scale': (2.0, 1.0, 1.0), 'power': 2.5, 'strength': 0.65}


def setup(projectors, data, tag=''):
    group = projector_group(tag)
    n = group.nodes
    for node in list(n):
        if node.type != 'GROUP_OUTPUT':
            n.remove(node)
    out = next(node for node in n if node.type == 'GROUP_OUTPUT')
    g = Nodes(group)
    total = None
    for obj in projectors:
        info = json.loads(obj['kk_proyector'])
        color = linear_color(info['colores'].get('_Color', [1, 1, 1, 1]))
        coords = n.new('ShaderNodeTexCoord'); coords.object = obj
        local = coords.outputs['Object']
        scaled = g.vec('MULTIPLY', local, tuple(2.0 / k for k in FALLOFF['scale']))
        ramp = g.math('POWER', g.math('SUBTRACT', 1.0, g.vec('LENGTH', scaled), clamp=True), FALLOFF['power'])
        corner = n.new('ShaderNodeSeparateXYZ'); g.l.new(g.vec('ABSOLUTE', local), corner.inputs[0])
        far = g.math('MAXIMUM', g.math('MAXIMUM', corner.outputs[0], corner.outputs[1]), corner.outputs[2])
        inside = g.math('MULTIPLY', ramp, g.math('LESS_THAN', far, 0.5))
        inside = g.math('MULTIPLY', inside, visible_value(group, obj))   # Timeline switches it on and off
        amount = g.math('MULTIPLY', inside, color[3] * FALLOFF['strength'])
        amount.node.name = 'Intensidad ' + obj.name
        light = g.mix('MIX', amount, (0.0, 0.0, 0.0, 1.0), tuple(color[:3]) + (1.0,))
        total = light if total is None else g.mix('ADD', 1.0, total, light)
    if total is None:
        black = n.new('ShaderNodeRGB'); black.outputs[0].default_value = (0, 0, 0, 1)
        total = black.outputs[0]
    g.l.new(total, out.inputs[0])
    group['kk_falloff'] = json.dumps(FALLOFF)
