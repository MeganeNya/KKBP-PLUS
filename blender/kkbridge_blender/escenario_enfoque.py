"""The depth of field items of Studio (xukmi's DOF and DOFBokeh) in the compositor.

Measured on CharaStudio's own pictures of a scene, with the item's sliders at different values:
- The blur is a disc whose radius in pixels does not depend on the size of the picture: hypot(31 _Blur + 0.7,
  11.5 _BokehRadius). So a scene looks blurrier on a small Studio screen; here the radius keeps the share of the
  height that it had on the screen it was exported from.
- With x the distance to the plane in focus in units of _FocusRange and h _FocusHardness, a point gets
  min(1, exp((0.3 + 1.4 h / (1 - h)) (x - h))) of that radius (within 0.1 of what was measured)."""
import math

SHADERS = ('xukmi/Effects/DOF', 'xukmi/Effects/DOFBokeh')


def items(data):
    """The materials of the visible items, in render-queue order."""
    found = []
    for obj in (data or {}).get('objetos', ()):
        if obj.get('visible', True):
            found += [m for m in (data['materiales'][i] for i in obj['materiales'] if i >= 0)
                      if m['shader'] in SHADERS and '_FocusDistance' in m['valores'] and '_Blur' in m['valores']][:1]
    return sorted(found, key=lambda m: m.get('cola', 9500))


def lines(c, scene):
    """The height of the picture, also when it is changed later."""
    node = c.n.new('ShaderNodeValue')
    node.label = 'Height of the picture'
    driver = node.outputs[0].driver_add('default_value').driver
    driver.type = 'SCRIPTED'
    for name, path in (('y', 'render.resolution_y'), ('p', 'render.resolution_percentage')):
        var = driver.variables.new()
        var.name = name
        var.targets[0].id_type, var.targets[0].id, var.targets[0].data_path = 'SCENE', scene, path
    driver.expression = 'y * p / 100'
    return node.outputs[0]


def blur(c, image, depth, material, data, scene):
    v = material['valores']
    hardness = min(max(v.get('_FocusHardness', 0.5), 0.0), 0.999)
    away = c.math('DIVIDE', c.math('ABSOLUTE', c.math('SUBTRACT', depth, v['_FocusDistance'])), max(v.get('_FocusRange', 1.0), 1e-4))
    slope = 0.3 + 1.4 * hardness / (1.0 - hardness)
    amount = c.math('POWER', math.e, c.math('MINIMUM', c.math('MULTIPLY', c.math('SUBTRACT', away, hardness), slope), 0.0))
    if v.get('_VisualizeBlur'):
        return amount
    if v['_Blur'] <= 0:
        return image
    radius = math.hypot(31.0 * v['_Blur'] + 0.7, 11.5 * max(v.get('_BokehRadius', 0.0), 0.0))
    share = min(radius / max(((data.get('camara') or {}).get('alto') or 1080), 1), 0.06)
    node = c.n.new('CompositorNodeDefocus')
    node.name = node.label = 'Depth of field · Studio item'
    node.use_zbuffer, node.bokeh, node.blur_max, node.z_scale = False, 'CIRCLE', 256.0, 1.0
    c.l.new(image, node.inputs['Image'])
    c.l.new(c.math('MULTIPLY', amount, c.math('MULTIPLY', lines(c, scene), share)), node.inputs['Z'])
    return node.outputs['Image']
