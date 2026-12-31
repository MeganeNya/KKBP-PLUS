"""Original mode: Studio's outline, the OUTLINE pass of Koikatsu's and xukmi's character shaders.

Before its colour pass each of these shaders draws its mesh again with the vertices pushed out along their
normals and the front faces culled: the dark contour around every character. KKBP draws a Solidify of fixed
thickness (0.0005) with its own colours; this draws Studio's pass.

Width (vertex program): _linewidthG * 0.005 * (0.3 + 0.1 * the vertex's distance to the camera) * a mask
read at the vertex's UV (tex2Dlod, level 0):
  main_hair, main_hair_front   _AlphaMask.r * _MainTex.a * (1 - _DetailMask.b)
  main_opaque, main_skin       1 - _DetailMask.b
  main_alpha                   (1 - _DetailMask.b) * min(max(1 - _alpha_a, _AlphaMask.r),
                                                         max(1 - _alpha_b, _AlphaMask.g), _MainTex.a)
  main_item, main_item_studio, main_item_emission    (1 - _DetailMask.b) * _LineWidthS
  xukmi SkinPlus, MainItemPlus, MainOpaquePlus   (1 - _DetailMask.b) * _LineWidthS
  xukmi HairPlus               _AlphaMask.r * _MainTex.a * (1 - _DetailMask.b) * _LineWidthS
xukmi's shaders draw nothing when _OutlineOn is 0. _linewidthG is Studio's line width setting (a global).

The colour is that of the pass itself: the user's game for its own shaders (game_shaders.py); for xukmi's, the
functions below, which also stand in for the game's when it is not there. Each cuts where its colour pass does.

In Blender each character mesh gets a child "Contorno · <mesh>": geometry nodes take the mesh's evaluated
geometry (Object Info), keep the faces whose material has an outline, split them by material (Unity draws
each material's outline apart), push every vertex along its averaged corner normal by the width at the
active camera's distance, flip them and give them the outline materials, which cull back faces. The masks,
read in Python from the dumped textures at each corner's UV, are the mesh's corner attribute
kk_contorno_ancho; its face attribute kk_contorno is the outline material's slot (-1: none). KKBP's
Solidify is switched off while these are shown and comes back with KKBP's materials (restore)."""
import numpy as np

import bpy
from mathutils import Matrix

from . import scenery_koikatsu as kk
from . import scenery_xukmi as xk
from . import game_shaders
from .studio_scenery import arrange

GROUP = 'KK · Contorno de Studio'
WIDTH = 'kk_contorno_ancho'    # corner attribute of a character mesh: its material's outline mask there
SLOT = 'kk_contorno'           # face attribute: the outline object's material slot, -1 where none
SOURCE = 'kk_contorno_de'      # on an outline object: its mesh
PREFIX = 'Contorno · '
MODIFIER = 'Contorno de Studio'
KKBP_MODIFIER = 'SOLIDIFY'     # KKBP's "Outline Modifier"
STUDIO = 'kk_contorno_studio'  # on an outline material: its dump folder
INDEX = 'kk_contorno_indice'   # material index within that dump, independent of its display name
PREVIOUS = 'kk_contorno_kkbp'  # on a mesh: previous viewport and render flags for KKBP's Solidify

FAMILIES = {
    'Shader Forge/main_hair': 'hair', 'Shader Forge/main_hair_front': 'hair',
    'Shader Forge/main_opaque': 'clothes', 'Shader Forge/main_alpha': 'clothes_alpha',
    'Shader Forge/main_item': 'item', 'Shader Forge/main_skin': 'skin',
    'Shader Forge/main_item_studio': 'item_studio', 'Shader Forge/main_item_emission': 'item_emission',
}
# xukmi's Tess and Reflect variants keep the plain shader's OUTLINE pass
XUKMI = (('xukmi/SkinPlus', 'xukmi_skin'), ('xukmi/MainItemPlus', 'xukmi_item'),
         ('xukmi/MainOpaquePlus', 'xukmi_clothes'), ('xukmi/HairPlus', 'xukmi_hair'),
         ('xukmi/HairFrontPlus', 'xukmi_hair'))
LUMA = (0.212599993, 0.715200007, 0.0722000003)


def family(shader):
    if shader in FAMILIES:
        return FAMILIES[shader]
    for prefix, name in XUKMI:
        if shader.startswith(prefix):
            return name
    return None


def drawn(info):
    """Whether Studio draws this material's outline at all."""
    fam = family(info['shader'])
    if fam is None:
        return False
    values = info['valores']
    if fam.startswith('xukmi') and not values.get('_OutlineOn', 1.0):
        return False
    if fam.startswith(('item', 'xukmi')) and values.get('_LineWidthS', 1.0) <= 0:
        return False
    if fam == 'clothes_alpha' and values.get('_outline', 0.0) >= 0.5:
        return False
    return True


# ---------------------------------------------------------------- the width masks

class Sampler:
    """The dump's textures as the vertex program reads them (tex2Dlod at level 0): bilinear, with the
    texture's wrap mode and the material's tiling and offset; colour textures in linear values (Unity's
    linear renderer decodes sRGB textures before filtering)."""

    def __init__(self, builder):
        self.builder = builder
        self.cache = {}

    def pixels(self, index):
        if index not in self.cache:
            image = self.builder.image(index)
            w, h = image.size
            px = np.empty(w * h * 4, np.float32)
            image.pixels.foreach_get(px)
            px = px.reshape(h, w, 4)
            if self.builder.data['texturas'][index]['uso'] == 'color':
                rgb = px[..., :3]
                px[..., :3] = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
            self.cache[index] = px
        return self.cache[index]

    def read(self, info, prop, default, uv):
        entry = info['texturas'].get(prop)
        if entry is None:
            return np.tile(np.array(kk.DEFAULT_TEXTURES[default], np.float32), (len(uv), 1))
        texture = self.builder.data['texturas'][entry['textura']]
        px = self.pixels(entry['textura'])
        h, w = px.shape[:2]
        u = uv[:, 0] * entry['escala'][0] + entry['desplazamiento'][0]
        v = uv[:, 1] * entry['escala'][1] + entry['desplazamiento'][1]
        clamp = texture['repetir'] == 'Clamp'

        def wrap(i, n):
            return np.clip(i, 0, n - 1) if clamp else np.mod(i, n)

        if texture['filtro'] == 'Point':
            return px[wrap(np.floor(v * h).astype(np.int64), h), wrap(np.floor(u * w).astype(np.int64), w)]
        x, y = u * w - 0.5, v * h - 0.5
        x0, y0 = np.floor(x), np.floor(y)
        fx, fy = (x - x0)[:, None], (y - y0)[:, None]
        x0, y0 = x0.astype(np.int64), y0.astype(np.int64)
        xa, xb, ya, yb = wrap(x0, w), wrap(x0 + 1, w), wrap(y0, h), wrap(y0 + 1, h)
        top = px[ya, xa] * (1 - fx) + px[ya, xb] * fx
        bottom = px[yb, xa] * (1 - fx) + px[yb, xb] * fx
        return top * (1 - fy) + bottom * fy


def mask(info, sampler, uv):
    """The outline mask of info's material at the UVs uv (n x 2), per the table of the module."""
    fam = family(info['shader'])
    values = info['valores']
    m = 1.0 - sampler.read(info, '_DetailMask', 'black', uv)[:, 2]
    if fam in ('hair', 'xukmi_hair'):
        m = m * sampler.read(info, '_AlphaMask', 'white', uv)[:, 0] * sampler.read(info, '_MainTex', 'white', uv)[:, 3]
    elif fam == 'clothes_alpha':
        am = sampler.read(info, '_AlphaMask', 'white', uv)
        keep = np.minimum(np.maximum(1.0 - values.get('_alpha_a', 1.0), am[:, 0]),
                          np.maximum(1.0 - values.get('_alpha_b', 1.0), am[:, 1]))
        m = m * np.minimum(keep, sampler.read(info, '_MainTex', 'white', uv)[:, 3])
    if fam and fam.startswith(('item', 'xukmi')):
        m = m * values.get('_LineWidthS', 1.0)
    return np.maximum(m, 0.0)


def write_attributes(obj, slots, sampler, uv_name):
    """slots: {material slot of obj: (dump material, outline slot)}. Writes WIDTH and SLOT on obj's mesh."""
    mesh = obj.data
    polys = len(mesh.polygons)
    material = np.empty(polys, np.int32)
    mesh.polygons.foreach_get('material_index', material)
    sizes = np.empty(polys, np.int32)
    mesh.polygons.foreach_get('loop_total', sizes)
    corner_material = np.repeat(material, sizes)
    uv = np.zeros(len(mesh.loops) * 2, np.float32)
    layer = mesh.uv_layers.get(uv_name) or (mesh.uv_layers[0] if mesh.uv_layers else None)
    if layer is not None:
        layer.data.foreach_get('uv', uv)
    uv = uv.reshape(-1, 2)
    width = np.zeros(len(mesh.loops), np.float32)
    face_slot = np.full(polys, -1, np.int32)
    for slot, (info, outline) in slots.items():
        faces = material == slot
        if not faces.any():
            continue
        face_slot[faces] = outline
        corners = corner_material == slot
        width[corners] = mask(info, sampler, uv[corners])
    for name, kind_, domain, values in ((WIDTH, 'FLOAT', 'CORNER', width), (SLOT, 'INT', 'FACE', face_slot)):
        attribute = mesh.attributes.get(name)
        if attribute is not None and (attribute.data_type != kind_ or attribute.domain != domain):
            mesh.attributes.remove(attribute)
            attribute = None
        if attribute is None:
            attribute = mesh.attributes.new(name, kind_, domain)
        attribute.data.foreach_set('value', values)
    mesh.update()


# ---------------------------------------------------------------- the geometry

def node_group():
    """Geometry nodes of an outline object: the source mesh's outline hull, see the module."""
    group = bpy.data.node_groups.get(GROUP)
    if group is not None:
        return group
    group = bpy.data.node_groups.new(GROUP, 'GeometryNodeTree')
    group.interface.new_socket('Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
    group.interface.new_socket('Fuente', in_out='INPUT', socket_type='NodeSocketObject')
    width = group.interface.new_socket('Grosor', in_out='INPUT', socket_type='NodeSocketFloat')
    width.default_value = 0.005 * xk.FALLBACK_SETTINGS['_linewidthG']
    group.interface.new_socket('Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
    n, l = group.nodes, group.links
    gin, gout = n.new('NodeGroupInput'), n.new('NodeGroupOutput')

    def node(kind_, **props):
        new = n.new(kind_)
        for key, value in props.items():
            setattr(new, key, value)
        return new

    def math(op, a, b, c=None, vector=False):
        new = node('ShaderNodeVectorMath' if vector else 'ShaderNodeMath', operation=op)
        for socket, value in zip(new.inputs, (a, b, c)):
            if value is None:
                continue
            if hasattr(value, 'is_output'):
                l.new(value, socket)
            else:
                socket.default_value = value
        return new.outputs[1 if vector and op in ('DISTANCE', 'LENGTH', 'DOT_PRODUCT') else 0]

    source = node('GeometryNodeObjectInfo', transform_space='RELATIVE')
    l.new(gin.outputs['Fuente'], source.inputs['Object'])
    slot = node('GeometryNodeInputNamedAttribute', data_type='INT')
    slot.inputs['Name'].default_value = SLOT
    keep = node('FunctionNodeCompare', data_type='INT', operation='GREATER_EQUAL')
    l.new(slot.outputs['Attribute'], keep.inputs['A'])
    keep.inputs['B'].default_value = 0
    faces = node('GeometryNodeSeparateGeometry', domain='FACE')
    l.new(source.outputs['Geometry'], faces.inputs['Geometry'])
    l.new(keep.outputs['Result'], faces.inputs['Selection'])
    split = node('GeometryNodeSplitToInstances', domain='FACE')
    l.new(faces.outputs['Selection'], split.inputs['Geometry'])
    l.new(slot.outputs['Attribute'], split.inputs['Group ID'])
    real = node('GeometryNodeRealizeInstances')
    l.new(split.outputs['Instances'], real.inputs['Geometry'])

    # the vertex normal Unity has: the mesh's (custom) corner normals, averaged on the point
    normal = node('GeometryNodeInputNormal')
    corner = node('GeometryNodeFieldOnDomain', domain='CORNER', data_type='FLOAT_VECTOR')
    l.new(normal.outputs['Normal'], corner.inputs[0])
    direction = math('NORMALIZE', corner.outputs[0], None, vector=True)

    me = node('GeometryNodeObjectInfo', transform_space='ORIGINAL')
    l.new(node('GeometryNodeSelfObject').outputs[0], me.inputs['Object'])
    camera = node('GeometryNodeObjectInfo', transform_space='ORIGINAL')
    l.new(node('GeometryNodeInputActiveCamera').outputs[0], camera.inputs['Object'])
    world = node('FunctionNodeTransformPoint')
    l.new(node('GeometryNodeInputPosition').outputs[0], world.inputs['Vector'])
    l.new(me.outputs['Transform'], world.inputs['Transform'])
    distance = math('DISTANCE', world.outputs[0], camera.outputs['Location'], vector=True)
    factor = math('MULTIPLY', math('MULTIPLY_ADD', distance, 0.1, 0.3), gin.outputs['Grosor'])
    masked = node('GeometryNodeInputNamedAttribute', data_type='FLOAT')
    masked.inputs['Name'].default_value = WIDTH
    amount = math('MULTIPLY', factor, masked.outputs['Attribute'])
    # world units: the push divided by the object's scale
    push = node('ShaderNodeVectorMath', operation='SCALE')
    l.new(direction, push.inputs[0])
    l.new(amount, push.inputs['Scale'])
    offset = math('DIVIDE', push.outputs['Vector'], me.outputs['Scale'], vector=True)
    moved = node('GeometryNodeSetPosition')
    l.new(real.outputs[0], moved.inputs['Geometry'])
    l.new(offset, moved.inputs['Offset'])
    flipped = node('GeometryNodeFlipFaces')
    l.new(moved.outputs[0], flipped.inputs[0])
    indexed = node('GeometryNodeSetMaterialIndex')
    l.new(flipped.outputs[0], indexed.inputs['Geometry'])
    l.new(slot.outputs['Attribute'], indexed.inputs['Material Index'])
    l.new(indexed.outputs[0], gout.inputs['Geometry'])
    group['kk_contorno'] = 1
    return group


def set_input(modifier, identifier, value):
    """A geometry nodes modifier's input: modifier.properties.inputs in Blender 5.2, an ID property before."""
    holder = getattr(getattr(modifier, 'properties', None), 'inputs', None)
    if holder is not None and hasattr(holder, identifier):
        getattr(holder, identifier).value = value
    else:
        modifier[identifier] = value


def outline_object(obj, materials, line_width):
    """The child "Contorno · <obj>" drawing obj's outline with materials (its slots, in SLOT's order)."""
    name = PREFIX + obj.name
    outline = next((o for o in obj.children if o.get(SOURCE) == obj.name), None)
    # the mesh's collections in the scenes, not the light linking ones that list it (outside every scene):
    # an object put there would join their receivers
    tree = set()
    for scene in bpy.data.scenes:
        tree.add(scene.collection)
        tree.update(scene.collection.children_recursive)
    if outline is None:
        outline = bpy.data.objects.new(name, bpy.data.meshes.new(name))
        homes = [c for c in obj.users_collection if c in tree] or [bpy.context.scene.collection]
        for collection in homes:
            collection.objects.link(outline)
        outline.parent = obj
        outline[SOURCE] = obj.name
    for collection in list(outline.users_collection):
        if collection not in tree:
            collection.objects.unlink(outline)
    outline.matrix_parent_inverse = Matrix.Identity(4)
    outline.matrix_basis = Matrix.Identity(4)
    outline.data.materials.clear()
    for material in materials:
        outline.data.materials.append(material)
    # the geometry from Object Info brings the mesh's own materials: slots linked to the object win over them
    for slot, material in zip(outline.material_slots, materials):
        slot.link = 'OBJECT'
        slot.material = material
    modifier = outline.modifiers.get(MODIFIER) or outline.modifiers.new(MODIFIER, 'NODES')
    modifier.node_group = node_group()
    for item in modifier.node_group.interface.items_tree:
        if getattr(item, 'in_out', '') != 'INPUT' or item.name not in ('Fuente', 'Grosor'):
            continue
        set_input(modifier, item.identifier, obj if item.name == 'Fuente' else 0.005 * line_width)
    outline.visible_shadow = False
    for path in ('hide_render', 'hide_viewport'):
        outline.driver_remove(path)
        fcurve = outline.driver_add(path)
        fcurve.driver.type = 'SUM'
        variable = fcurve.driver.variables.new()
        variable.targets[0].id = obj
        variable.targets[0].data_path = path
    outline.hide_set(False)
    return outline


def kkbp_outline(obj, on):
    # KKBP can leave its own outline off, and other Solidify modifiers can have a material offset.
    # Keep the original flags through repeated syncs. Old files lack this property.
    previous = obj.get(PREVIOUS)
    for modifier in obj.modifiers:
        if (modifier.type != KKBP_MODIFIER or not modifier.material_offset
                or not modifier.name.startswith('Outline Modifier')):
            continue
        if on:
            if previous is None:
                modifier.show_viewport = modifier.show_render = True
            elif modifier.name in previous:
                modifier.show_viewport, modifier.show_render = map(bool, previous[modifier.name])
        else:
            if previous is None:
                obj[PREVIOUS] = {}
                previous = obj[PREVIOUS]
            if modifier.name not in previous:
                previous[modifier.name] = [int(modifier.show_viewport), int(modifier.show_render)]
            modifier.show_viewport = modifier.show_render = False
    if on and previous is not None:
        del obj[PREVIOUS]


# ---------------------------------------------------------------- the colours

def light(x):
    """0.6 _LightColor0 + 0.4, or xukmi's 0.6 _LightColor0 + _CustomAmbient."""
    base = x.color('_CustomAmbient', [0.6666667, 0.6666667, 0.6666667, 1])
    return x.g.mad(x.light_color, 0.6, base)


def xukmi_finish(x, color, floor=True):
    """xukmi's last steps: lerp to _OutlineColor by its alpha, then _Saturation."""
    g = x.g
    alpha = x.alpha_of('_OutlineColor', [0, 0, 0, 0])
    if alpha:
        color = g.lerp(color, x.color('_OutlineColor', [0, 0, 0, 0]), alpha)
    saturation = x.value('_Saturation', 1.0)
    if saturation != 1.0:
        luma = g.v('DOT_PRODUCT', color, LUMA)
        color = g.add(g.v('SCALE', color, scale=saturation), g.f('MULTIPLY', luma, 1.0 - saturation))
    return g.v('MAXIMUM', color, (1e-6, 1e-6, 1e-6)) if floor else color


def alpha_masks(x, main):
    """min(max(1 - _alpha_a, _AlphaMask.r), max(1 - _alpha_b, _AlphaMask.g)) and that with _MainTex.a."""
    g = x.g
    mask = kk.Tex(x, '_AlphaMask', 'white')
    keep = g.f('MINIMUM', g.f('MAXIMUM', 1.0 - x.value('_alpha_a', 1.0), mask.r),
               g.f('MAXIMUM', 1.0 - x.value('_alpha_b', 1.0), mask.g))
    return keep, g.f('MINIMUM', keep, main.a)


def lerp_mask(x):
    """lr = lerp(_LineMask.r, _DetailMask.r, _DetailRLineR), and the two textures."""
    g = x.g
    d = kk.Tex(x, '_DetailMask', 'black')
    line = kk.Tex(x, '_LineMask', 'black')
    lr = g.f('MULTIPLY_ADD', g.f('SUBTRACT', d.r, line.r), x.value('_DetailRLineR', 0.0), line.r)
    return lr, d, line


def hair(x):
    g = x.g
    main = kk.Tex(x, '_MainTex', 'white')
    mask = kk.Tex(x, '_AlphaMask', 'white')
    alpha = g.f('MULTIPLY', mask.r, main.a)
    alpha = g.f('MULTIPLY', alpha, 1.0 if x.value('_OutlineOn', 1.0) else 0.0)
    diffuse = g.mul(main.rgb, kk.color_mask(x, ([1, 1, 1, 1], [0.784, 0.784, 0.784, 1], [0.5, 0.5, 0.5, 1])))
    color = g.mul(kk.overlay(g, x.color('_LineColor', [0.5, 0.5, 0.5, 1]), diffuse), light(x))
    return xukmi_finish(x, color, floor=False), alpha, x.value('_Cutoff', 0.5)


def clothes(x):
    g = x.g
    main = kk.Tex(x, '_MainTex', 'white')
    _, alpha = alpha_masks(x, main)
    S = kk.shade_of(x, g.mul(main.rgb, x.color('_ShadowColor', [0.628, 0.628, 0.628, 1])))
    lr, _, _ = lerp_mask(x)
    floor = g.f('MAXIMUM', g.f('SUBTRACT', 1.0, lr), 1.0 - x.value('_ShadowExtendAnother', 0.0))
    shaded = g.clamp(g.v('SCALE', S, scale=floor))
    la = x.settings['_LineColorG'][3]
    color = g.mul(kk.overlay(g, (la, la, la), g.v('SCALE', g.mul(main.rgb, shaded), scale=0.5)), light(x))
    alpha = g.f('MULTIPLY', alpha, 1.0 if x.value('_OutlineOn', 1.0) else 0.0)
    return xukmi_finish(x, color), alpha, x.value('_Cutoff', 0.5) if x.value('_AlphaOptionCutoff', 1.0) else None


def item_strength(x, lr):
    g = x.g
    another = g.f('MULTIPLY_ADD', g.f('SUBTRACT', 1.0, lr), x.value('_AnotherRampFull', 0.0), lr)
    keep_light = g.f('SUBTRACT', 2.0 - x.value('_ShadowExtendAnother', 1.0), another, clamp=True)
    return g.f('MULTIPLY_ADD', keep_light, 0.670000017, 0.330000013)


def item(x):
    """MainItemPlus, which does not take the light."""
    g = x.g
    main = kk.Tex(x, '_MainTex', 'white')
    keep, _ = alpha_masks(x, main)
    alpha = g.f('MINIMUM', keep, g.f('MULTIPLY', main.a, 1.0 if x.value('_OutlineOn', 1.0) else 0.0))
    cutoff = x.value('_Cutoff', 0.5) if x.value('_AlphaOptionCutoff', 1.0) else None
    color = g.mul(main.rgb, kk.color_mask(x, ([1, 1, 1, 1], [1, 1, 1, 1], [1, 1, 1, 1])))
    lr, _, line = lerp_mask(x)
    if '_LineMask' in x.info['texturas']:   # _Clock's rotation of the line mask is left out, as in the colour pass
        color = g.v('SCALE', color, scale=g.f('SUBTRACT', 1.0, line.b))
    S = kk.shade_of(x, g.mul(color, x.color('_ShadowColor', [0.628, 0.628, 0.628, 1])))
    S = g.v('SCALE', S, scale=item_strength(x, lr))
    la = x.settings['_LineColorG'][3]
    line_color = tuple(x.settings['_LineColorG'][:3])
    color = kk.overlay(g, (la, la, la), g.mul(g.mul(color, line_color), S))
    return xukmi_finish(x, color, floor=False), alpha, cutoff


def color_mask_xukmi(x):
    """xukmi's skin colour mask: _ColMask's red, green and blue pick _Col1.._Col3 over _Col0 (black: _Col0)."""
    g = x.g
    colors = []
    for k in range(4):
        c = x.color('_Col%d' % k, [1, 1, 1, 1])
        colors.append(g.v('MAXIMUM', c, (1e-6, 1e-6, 1e-6)) if hasattr(c, 'is_output')
                      else tuple(max(v, 1e-6) for v in c))
    mask = x.texture('_ColMask')
    if not mask:
        return colors[0]
    r, gg, b = x.channels(mask, alpha=False)
    tint = g.lerp(colors[0], colors[1], r)
    tint = g.lerp(tint, colors[2], gg)
    return g.lerp(tint, colors[3], b)


def skin(x):
    g = x.g
    main = kk.Tex(x, '_MainTex', 'white')
    base = g.mul(main.rgb, color_mask_xukmi(x))
    base = xk.skin_diffuse(x.builder, x.tree, x.info, base)
    shade = g.n.new('ShaderNodeGroup')
    shade.node_tree = xk.shade_group()
    g._set(shade.inputs['Color'], base)
    shade.inputs['K'].default_value = 0.66
    g._set(shade.inputs['Profundidad'], x.depth)
    color = g.mul(base, shade.outputs['S'])
    d = kk.Tex(x, '_DetailMask', 'black')
    color = g.v('SCALE', color, scale=g.f('MULTIPLY_ADD', d.g, -0.5, 1.0))
    la = x.settings['_LineColorG'][3]
    color = g.mul(kk.overlay(g, (la, la, la), color), light(x))
    keep, _ = alpha_masks(x, main)
    return xukmi_finish(x, color), g.f('MULTIPLY', keep, 1.0 if x.value('_OutlineOn', 1.0) else 0.0), 0.5


def build_material(builder, info, name):
    """The outline material of info (a dumped material whose shader family() knows)."""
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    fam = family(info['shader'])
    try:
        game_shaders.draw(builder, material, info, outline=True)
    except game_shaders.Unsupported:
        g, x = kk.start(builder, material, info)
        part = next(f for key, f in (('hair', hair), ('clothes', clothes), ('item', item), ('skin', skin)) if key in fam)
        color, alpha, cutoff = part(x)
        if cutoff is None:
            kk.finish(builder, material, info, g, color, 1.0, 'opaque')
        else:
            kk.finish(builder, material, info, g, color, alpha, 'cut', cutoff=cutoff)
    material.use_backface_culling = True
    material.use_backface_culling_shadow = True
    material['kk_contorno_familia'] = fam
    arrange(material.node_tree)
    return material


# ---------------------------------------------------------------- per character

def apply(assigned, builder, dump_folder, uv_name, retarget):
    """assigned: {mesh object: {slot index: dumped material}} for every slot of a rig's meshes whose
    Studio material is known (replaced or not); retarget(material) moves a graph to the meshes' UV names.
    Builds or refreshes the outline objects; returns how many slots have an outline."""
    line_width = xk.settings(builder.data)['_linewidthG']
    # Unity reuses names across material instances with different colours and masks. Blender also
    # truncates and suffixes names. Only the dump index identifies the correct graph on a mode change.
    indices = {id(info): i for i, info in enumerate(builder.data['materiales'])}
    built = {m[INDEX]: m for m in bpy.data.materials if m.get(STUDIO) == str(dump_folder) and INDEX in m}
    sampler = Sampler(builder)
    count = 0
    for obj, slots in assigned.items():
        materials, outline_slots = [], {}
        for slot, info in sorted(slots.items()):
            if not drawn(info):
                continue
            key = indices[id(info)]
            if key not in built:
                label = PREFIX + info['nombre'].replace(' (Instance)', '')
                material = build_material(builder, info, label)
                retarget(material)
                material[STUDIO] = str(dump_folder)
                material[INDEX] = key
                built[key] = material
            material = built[key]
            if material not in materials:
                materials.append(material)
            outline_slots[slot] = (info, materials.index(material))
        if not outline_slots:
            continue
        write_attributes(obj, outline_slots, sampler, uv_name)
        outline_object(obj, materials, line_width)
        kkbp_outline(obj, False)
        count += len(outline_slots)
    return count


def restore(rig):
    """KKBP's outline back, Studio's hidden (leaving Original mode)."""
    meshes = [o for o in rig.children_recursive if o.type == 'MESH']
    # Legacy files without saved flags need the old fallback only while
    # the outline is still driven. Restoring twice must not enable it.
    for obj in meshes:
        if PREVIOUS in obj or any(o.get(SOURCE) == obj.name and o.animation_data and
                                  any(fc.data_path == 'hide_render' for fc in o.animation_data.drivers)
                                  for o in obj.children):
            kkbp_outline(obj, True)
    for obj in meshes:
        if obj.get(SOURCE):
            for path in ('hide_render', 'hide_viewport'):
                obj.driver_remove(path)
            obj.hide_render = obj.hide_viewport = True
