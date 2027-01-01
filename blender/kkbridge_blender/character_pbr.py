"""Physical copies of KKBP materials for Enhanced and RTX.

Keep expression and UV controls, use Studio colours when available and fall
back to the KKBP bake. "Back to KKBP" restores the source materials.
"""
import json
from pathlib import Path

import bpy

SUFFIX = ' · PBR'
ORIGINAL = 'kk_original'          # on a PBR copy: the KKBP material it came from
SOURCE = 'kk_material_origen'    # stable across renaming, old copies use ORIGINAL
OUTLINE_OFF = 'kk_contorno_pbr'   # on a mesh: its toon outline modifiers that PBR turned off (JSON)

KINDS = (
    ('iris', ('hitomi',)),
    ('sclera', ('sirome',)),
    ('decal', ('mayuge', 'eyeline', 'kage', 'matuge', 'eyelash', 'namida', 'tear', 'noseline')),
    ('mouth', ('tooth', 'tang', 'tongue', 'canine', 'mouth')),
    ('skin', ('cf_m_body', 'cf_m_face', 'skin')),
    ('hair', ('hair',)),
)
#          roughness, specular, coat, sheen, subsurface, emission
SETTINGS = {
    'skin':   (0.48, 0.45, 0.0, 0.0, 0.12, 0.0),
    'hair':   (0.4, 0.45, 0.0, 0.0, 0.0, 0.0),
    'iris':   (0.25, 0.5, 0.65, 0.0, 0.0, 0.0),
    'sclera': (0.3, 0.5, 0.4, 0.0, 0.0, 0.0),
    'mouth':  (0.3, 0.5, 0.0, 0.0, 0.0, 0.0),
    'decal':  (0.85, 0.0, 0.0, 0.0, 0.0, 0.0),
    'cloth':  (0.68, 0.4, 0.0, 0.15, 0.0, 0.0),
}


def material_kind(material, obj):
    name = material.name.lower()
    for kind, keys in KINDS:
        if any(k in name for k in keys):
            return kind
    return 'hair' if 'hair' in obj.name.lower() else 'cloth'


def image_node(tree, key):
    """The image node KKBP names after a texture slot (_light.png, _AM.png, _NMP_CNV.png), if it holds a
    real image (KKBP fills unused slots with 'Template: ...' placeholders)."""
    for node in tree.nodes:
        if node.type == 'TEX_IMAGE' and node.image is not None and key in (node.name + ' ' + node.image.name).lower():
            if not node.image.name.startswith('Template') and 'no_eyeshadow' not in node.image.name:
                return node
    return None


def studio_sources(rig):
    """Look up Studio colours by renderer path and slot, never by display name alone."""
    from . import character_shaders as ps, studio_scenery, character_colour
    if not rig or not rig.get(ps.FOLDER) or not rig.get(ps.EXPORT):
        return None
    folder = Path(bpy.path.abspath(rig[ps.FOLDER]))
    try:
        data = json.loads((folder / ps.DUMP).read_text(encoding='utf-8-sig'))
        paths = ps.kkbp_paths(bpy.path.abspath(rig[ps.EXPORT]))
        builder = studio_scenery.MaterialBuilder(folder, data, 'mejorado')
        builder.colour_table = character_colour.scene_table(rig)
        return builder, paths
    except (OSError, KeyError, ValueError, TypeError):
        return None


def studio_color(material, new, kind, sources):
    """Use unlit albedo for skin and the three exported colour zones for hair."""
    if not sources or kind not in ('skin', 'hair'):
        return None
    from . import character_shaders as ps, studio_scenery, scenery_xukmi as xk, character_colour
    builder = sources[0]
    info = character_colour.dumped(material, sources)
    if info is None:
        return None
    slots = info['texturas']
    tree = new.node_tree
    if kind == 'skin' and xk.is_skin(info['shader']) and '_MainTex' in slots:
        main = builder.texture(tree, info, '_MainTex')
        result = xk.skin_diffuse(builder, tree, info, main.outputs['Color'])
    elif kind == 'hair' and studio_scenery.shader_kind(info['shader']) == 'koikatsu_hair' and '_ColorMask' in slots:
        result, _ = builder.koikatsu_color(tree, xk.Graph(tree), info, color_alpha=False)
    else:
        return None
    ps.retarget_uv(new)
    new['kk_albedo_studio'] = info['shader']
    return result


def facial_alpha(tree, texture, kind):
    """Recover the original cutout when KKBP baked a translucent background."""
    alpha = texture.outputs['Alpha']
    image = texture.image
    if kind not in ('decal', 'iris', 'sclera') or image.source != 'FILE':
        return alpha
    path = Path(bpy.path.abspath(image.filepath, library=image.library))
    if path.parent.name != 'pre_light' or not path.name.endswith('_light.png'):
        return alpha
    original = path.parent.parent / (path.name[:-len('_light.png')] + '_MT_CT.png')
    if not original.is_file() or not image.size[0]:
        return alpha
    import numpy as np
    pixels = np.empty(len(image.pixels), dtype=np.float32)
    image.pixels.foreach_get(pixels)
    # Faulty bakes have a floor of 138/255, including fully transparent texels.
    # Preserve valid soft edges and intentional uniform opacity.
    if pixels.size < 4 or abs(float(pixels[3::4].min()) - 138 / 255) > .001:
        return alpha
    try:
        source = bpy.data.images.load(str(original), check_existing=True)
    except RuntimeError:
        return alpha
    if not source.size[0] or source.depth not in (32, 64, 128):
        return alpha
    mask = tree.nodes.new('ShaderNodeTexImage')
    mask.image = source
    mask.label = 'KKBP face mask'
    mask.extension = texture.extension
    mask.interpolation = texture.interpolation
    vector = texture.inputs['Vector']
    if vector.is_linked:
        tree.links.new(vector.links[0].from_socket, mask.inputs['Vector'])
    return mask.outputs['Alpha']


def relief(nodes, links, texture):
    """The normal of one of the game's maps, as a colour for the Normal Map node. Unity keeps x in the alpha and y in the
    green, which the file has with gamma, and the third one has to be worked out."""
    image = texture.image
    if image.colorspace_settings.name != 'sRGB' or image.alpha_mode != 'CHANNEL_PACKED':
        texture.image = image.copy()                    # the KKBP material uses the other one
        texture.image.colorspace_settings.name, texture.image.alpha_mode = 'sRGB', 'CHANNEL_PACKED'
    split, join = nodes.new('ShaderNodeSeparateColor'), nodes.new('ShaderNodeCombineColor')
    links.new(texture.outputs['Color'], split.inputs[0])

    def math(operation, first, second, third=None):
        node = nodes.new('ShaderNodeMath')
        node.operation = operation
        for socket, value in zip(node.inputs, (first, second, third)):
            if hasattr(value, 'is_output'):
                links.new(value, socket)
            elif value is not None:
                socket.default_value = value
        return node.outputs[0]
    x, y = texture.outputs['Alpha'], split.outputs[1]
    left = 1.
    for side in x, y:
        side = math('MULTIPLY_ADD', side, 2., -1.)
        left = math('SUBTRACT', left, math('MULTIPLY', side, side))
    z = math('MULTIPLY_ADD', math('SQRT', math('MAXIMUM', left, 0.), None), .5, .5)
    for socket, value in zip(join.inputs, (x, y, z)):
        links.new(value, socket)
    return join.outputs[0]


def pbr_material(material, kind, sources=None, repair=(False, False, False), unity_relief=False):
    """repair: character_colour's verdict on its bake (wrong colour, lost transparency, opaque source). unity_relief: read
    the normal map as the game does; without it, as the styles were designed with."""
    from . import studio_scenery, character_colour as color, character_shaders as ps
    tree = material.node_tree
    light, mask, normal = image_node(tree, '_light'), image_node(tree, '_am.png'), image_node(tree, '_nmp_cnv.png')
    new = material.copy()
    new.name = material.name + SUFFIX
    new[ORIGINAL] = material.name
    new[SOURCE] = material
    new['kk_tipo_pbr'] = kind
    nodes, links = new.node_tree.nodes, new.node_tree.links
    # Preserve upstream UV transforms, actions and drivers. Iris expression groups
    # downstream of the KKBP shader must still control the final visibility.
    shader = nodes.get('shader')
    receivers = [link.to_socket for link in shader.outputs['Shader'].links] if (
        shader and shader.outputs.get('Shader')) else []
    if not receivers:
        out = next((n for n in nodes if n.type == 'OUTPUT_MATERIAL' and n.is_active_output), None)
        if not out:
            out = nodes.new('ShaderNodeOutputMaterial')
        receivers = [out.inputs['Surface']]
    if shader:
        nodes.remove(shader)
    roughness, specular, coat, sheen, subsurface, emission = SETTINGS[kind]
    # The KKBP bake already contains iris highlights. A second clearcoat
    # reflection can cover the pupil under a small bright Cycles emitter.
    cycles = bpy.context.scene.render.engine == 'CYCLES'
    if cycles and kind == 'iris':
        roughness, specular, coat = .32, .21, .12
        new['kk_iris_cycles'] = True
    elif cycles and kind == 'skin':
        roughness, specular, subsurface = .56, .31, .18
    elif cycles and kind == 'hair':
        roughness, specular, sheen = .36, .46, .08
    elif cycles and kind == 'sclera':
        roughness, specular, coat = .42, .22, .09
    if cycles and kind in ('skin', 'hair', 'iris', 'sclera', 'decal'):
        new['kk_retrato_cycles'] = True
    bsdf = nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.location = (300, 0)
    for socket in receivers:
        links.new(bsdf.outputs[0], socket)
    if light is not None:
        texture = nodes[light.name]
        info = color.dumped(material, sources)
        base, clean, part = texture.outputs['Color'], None, None
        faded = nodes.get('Eyeshadow' + texture.name)       # KKBP Extras' eyeshadow slider, on the face
        if faded is not None:
            base = next(s for s in faded.outputs if s.enabled)
        try:
            if repair[0]:
                clean = color.source_colour(sources[0], new.node_tree, info, kind)
            if kind in ('cloth', 'skin') and info:
                part = color.kept(sources[0], new.node_tree, info)
        except (OSError, RuntimeError, KeyError, TypeError, IndexError, ValueError) as error:
            new['kk_aviso_color'] = str(error)
        if clean is not None:
            base = clean[0]
            new[color.REPAIRED] = 'transparencia y color' if repair[1] else 'color'
        start = nodes.new('NodeReroute')
        start.name = start.label = color.BASE
        links.new(base, start.inputs[0])
        try:
            source = studio_color(material, new, kind, sources)
        except (OSError, RuntimeError, KeyError, TypeError, IndexError, ValueError) as error:
            new['kk_aviso_albedo'] = str(error)
            source = None
        if source is not None and kind == 'hair' and clean is not None:
            source = None      # the bake's strands are as wrong as its colour
        elif source is not None and kind == 'hair':
            # The colour zones alone lack the painted strand detail of the KKBP bake.
            mix = nodes.new('ShaderNodeMixRGB')
            mix.label = 'Studio colour · hair'
            mix.inputs[0].default_value = .3
            links.new(texture.outputs['Color'], mix.inputs[1])
            links.new(source, mix.inputs[2])
            source = mix.outputs[0]
        links.new(source if source is not None else base, bsdf.inputs['Base Color'])
        new.use_transparent_shadow = True
        alpha = facial_alpha(new.node_tree, texture, kind) if cycles else texture.outputs['Alpha']
        if repair[1] and clean is not None:
            alpha = clean[1] if hasattr(clean[1], 'is_output') else texture.outputs['Alpha']
        if repair[2] and kind in ('cloth', 'skin', 'mouth', 'sclera'):
            # A bake of an opaque texture can hold 90% alpha: everything shows a little through it. The alpha
            # stays linked: without it Cycles gives the colour multiplied by it (grey eye whites).
            solid = nodes.new('ShaderNodeMath')
            solid.operation = 'MAXIMUM'
            solid.inputs[1].default_value = 1.
            links.new(texture.outputs['Alpha'], solid.inputs[0])
            alpha = solid.outputs[0]
        if part is not None:
            multiply = nodes.new('ShaderNodeMath')
            multiply.operation = 'MULTIPLY'
            multiply.label = 'Studio clothes mask'
            links.new(alpha, multiply.inputs[0])
            links.new(part, multiply.inputs[1])
            alpha = multiply.outputs[0]
        elif mask is not None:
            multiply = nodes.new('ShaderNodeMath')
            multiply.operation = 'MULTIPLY'
            links.new(alpha, multiply.inputs[0])
            links.new(color.dressed(new.node_tree, nodes[mask.name]), multiply.inputs[1])
            alpha = multiply.outputs[0]
        if cycles and kind in ('decal', 'iris'):
            # Painted eye layers sit over the face. Their cutout must not
            # cast a second shadow onto the cornea or skin underneath.
            path = nodes.new('ShaderNodeLightPath')
            cutout = nodes.new('ShaderNodeMath')
            cutout.operation = 'SUBTRACT'
            cutout.use_clamp = True
            cutout.label = 'Transparency of the face layer'
            links.new(alpha, cutout.inputs[0])
            links.new(path.outputs['Is Shadow Ray'], cutout.inputs[1])
            alpha = cutout.outputs[0]
        links.new(alpha, bsdf.inputs['Alpha'])
        ps.retarget_uv(new)
        if emission > 0:
            links.new(base, bsdf.inputs['Emission Color'])
            bsdf.inputs['Emission Strength'].default_value = emission
    elif 'kk_color' in material:   # a plain-colour material made outside KKBP
        bsdf.inputs['Base Color'].default_value = tuple(material['kk_color'])[:3] + (1.0,)
    bsdf.inputs['Roughness'].default_value = roughness
    bsdf.inputs['Specular IOR Level'].default_value = specular
    bsdf.inputs['Coat Weight'].default_value = coat
    bsdf.inputs['Coat Roughness'].default_value = .16 if cycles and kind in ('iris', 'sclera') else .05
    bsdf.inputs['Sheen Weight'].default_value = sheen
    bsdf.inputs['Sheen Roughness'].default_value = 0.5
    if subsurface > 0:
        bsdf.subsurface_method = 'RANDOM_WALK'
        bsdf.inputs['Subsurface Weight'].default_value = subsurface
        bsdf.inputs['Subsurface Radius'].default_value = (1.0, 0.35, 0.2)
        bsdf.inputs['Subsurface Scale'].default_value = .006 if cycles else .012
    if kind == 'hair':
        tangent = nodes.new('ShaderNodeTangent')
        tangent.direction_type = 'UV_MAP'
        tangent.uv_map = 'uv_main'
        links.new(tangent.outputs[0], bsdf.inputs['Tangent'])
        (bsdf.inputs.get('Anisotropic') or bsdf.inputs['Anisotropic IOR Level']).default_value = .68 if cycles else .45
    if normal is not None and kind != 'decal':
        normal_node = nodes[normal.name]
        if not unity_relief and normal_node.image.colorspace_settings.name != 'Non-Color':
            # Avoid changing the source material when it shares an image datablock.
            normal_node.image = normal_node.image.copy()
            normal_node.image.colorspace_settings.name = 'Non-Color'
        mapper = nodes.new('ShaderNodeNormalMap')
        mapper.inputs['Strength'].default_value = .35 if cycles and kind == 'skin' else .6
        links.new(relief(nodes, links, normal_node) if unity_relief else normal_node.outputs['Color'], mapper.inputs['Color'])
        links.new(mapper.outputs['Normal'], bsdf.inputs['Normal'])
    studio_scenery.arrange(new.node_tree)
    return new


def character_meshes(context):
    """The meshes of the selected characters: a selected armature brings all its meshes."""
    meshes = set()
    for obj in context.selected_objects:
        armature = obj if obj.type == 'ARMATURE' else obj.find_armature() if obj.type == 'MESH' else None
        if armature is not None:
            meshes |= {o for o in context.scene.objects if o.type == 'MESH' and o.find_armature() == armature}
        if obj.type == 'MESH':
            meshes.add(obj)
    return sorted(meshes, key=lambda o: o.name)


def is_outline(modifier):
    return 'outline' in modifier.name.lower()


def original_material(material):
    if SOURCE in material:
        return material[SOURCE]
    if ORIGINAL in material:
        return bpy.data.materials.get(material[ORIGINAL])
    return None


ANIME = 'kk_anime'   # on a restyled copy (character_toon): never the PBR one


def to_pbr(meshes, unity_relief=False):
    from . import character_shaders as ps, character_colour
    converted, sources, copies, repairs = {}, {}, {}, {}
    known_kinds = {}
    for copy in bpy.data.materials:
        if ORIGINAL in copy and ANIME not in copy:
            source = original_material(copy)
            if source and copy.get('kk_tipo_pbr') in ('skin', 'hair', 'iris', 'sclera', 'decal'):
                # The original may have been renamed after the first conversion.
                known_kinds[source] = copy['kk_tipo_pbr']
                for_cycles = bool(copy.get('kk_retrato_cycles') or copy.get('kk_iris_cycles'))
                if for_cycles != (bpy.context.scene.render.engine == 'CYCLES'):
                    continue
            if source and (source not in copies or copy.name == source.name + SUFFIX):
                copies[source] = copy
    for obj in meshes:
        rig = obj.find_armature()
        if rig not in sources:
            sources[rig] = studio_sources(rig)
            repairs[rig] = character_colour.verdicts(
                {slot.material: known_kinds.get(slot.material) or material_kind(slot.material, o)
                 for o in meshes if o.find_armature() == rig for slot in o.material_slots
                 if slot.material and slot.material.node_tree and ORIGINAL not in slot.material
                 and ps.STUDIO not in slot.material and slot.material not in copies}, sources[rig])
        changed = False
        for slot in obj.material_slots:
            material = slot.material
            if material is None or material.node_tree is None or ORIGINAL in material or ps.STUDIO in material:
                continue
            if 'outline' in material.name.lower():
                continue
            # Gag eyes, tears and auxiliary face cards have their own animated
            # shaders. A plain Principled replacement would make opaque geometry.
            if material not in copies and 'kk_color' not in material and (
                    (material not in known_kinds and not material.name.startswith('KK ')) or
                    image_node(material.node_tree, '_light') is None):
                continue
            if material not in converted:
                converted[material] = copies.get(material) or pbr_material(
                    material, known_kinds.get(material) or material_kind(material, obj), sources[rig],
                    repairs[rig].get(material, (False, False, False)), unity_relief)
            material.use_fake_user = True
            slot.material = converted[material]
            changed = True
        if changed:
            hidden = json.loads(obj.get(OUTLINE_OFF, '{}'))
            for modifier in obj.modifiers:
                if is_outline(modifier) and (modifier.show_render or modifier.show_viewport):
                    hidden[modifier.name] = [modifier.show_viewport, modifier.show_render]
                    modifier.show_viewport = modifier.show_render = False
            if hidden:
                obj[OUTLINE_OFF] = json.dumps(hidden)
    for rig in sources:
        if rig:
            fill_visibility(rig, True)
    return len(converted)


def to_kkbp(meshes):
    from . import character_toon
    for rig in {obj.find_armature() for obj in meshes}:
        if rig:
            character_toon.restore(rig)
    restored = 0
    rigs = set()
    for obj in meshes:
        if OUTLINE_OFF in obj:
            for name, (viewport, render) in json.loads(obj[OUTLINE_OFF]).items():
                modifier = obj.modifiers.get(name)
                if modifier is not None:
                    modifier.show_viewport, modifier.show_render = viewport, render
            del obj[OUTLINE_OFF]
        for slot in obj.material_slots:
            material = slot.material
            if material is not None and ORIGINAL in material:
                original = original_material(material)
                if original is not None:
                    material.use_fake_user = True   # the PBR copy, and any changes to it, for the next "Realistic materials"
                    slot.material = original
                    restored += 1
                    rigs.add(obj.find_armature())
    for rig in rigs:
        if rig:
            fill_visibility(rig, False)
    return restored


FILL = 'kk_relleno_retrato'
HIDDEN_FILL = 'kk_relleno_oculto'


def fill_visibility(rig, active):
    for light in bpy.data.objects:
        if light.type != 'LIGHT' or light.get(FILL) != rig:
            continue
        if active and HIDDEN_FILL in light:
            light.hide_viewport, light.hide_render = map(bool, light[HIDDEN_FILL])
            del light[HIDDEN_FILL]
        elif not active and HIDDEN_FILL not in light:
            light[HIDDEN_FILL] = [int(light.hide_viewport), int(light.hide_render)]
            light.hide_viewport = light.hide_render = True


def rig_meshes(scene, rig):
    return [o for o in scene.objects if o.type == 'MESH' and o.find_armature() == rig]


def portrait_fill(scene, rig, meshes):
    """A linked softbox. Place it once from the shot, then follow the animated
    head in world space without orbiting it on every camera or neck rotation."""
    from mathutils import Vector
    from .scenery_light import linked
    existing = next((o for o in scene.objects if o.type == 'LIGHT' and o.get(FILL) == rig), None)
    if existing:
        return existing
    if not meshes:
        return None
    bone = next((name for name in ('DEF-Head', 'cf_j_head', 'Head', 'head') if name in rig.pose.bones), None)
    if not bone:
        return None
    basis = scene.camera.matrix_world.to_quaternion() if scene.camera else None
    cycles = scene.render.engine == 'CYCLES'
    offset = Vector((-.38, .14, .80) if cycles else (-.46, .19, .75))
    if basis:
        offset = basis @ offset
    data = bpy.data.lights.new('Soft fill · ' + rig.name, 'AREA')
    data.shape = 'DISK'
    data.energy = 11.5 if cycles else 7.
    data.size = 1.15 if cycles else .95
    data.color = (1., .73, .59) if cycles else (1., .57, .40)
    data.use_shadow = True
    data.use_shadow_jitter = True
    data.shadow_maximum_resolution = .0003
    light = bpy.data.objects.new(data.name, data)
    light[FILL] = rig
    scene.collection.objects.link(light)
    light.light_linking.receiver_collection = linked('Fill · ' + rig.name, meshes)
    light.location = offset
    light.rotation_euler = (-offset).to_track_quat('-Z', 'Y').to_euler()
    follow = light.constraints.new('COPY_LOCATION')
    follow.target, follow.subtarget = rig, bone
    follow.use_offset = True
    return light


class KKBRIDGE_OT_portrait(bpy.types.Operator):
    bl_idname = 'kkbridge.portrait_fill'
    bl_label = 'Portrait fill light'
    bl_description = 'Adds or selects an area light that follows the head and only lights the PBR character'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        rigs = {obj.find_armature() for obj in character_meshes(context)}
        lights = []
        for rig in rigs:
            if rig is None:
                continue
            meshes = rig_meshes(context.scene, rig)
            if not any(s.material and ORIGINAL in s.material for o in meshes for s in o.material_slots):
                continue
            light = portrait_fill(context.scene, rig, meshes)
            if light:
                lights.append(light)
        if not lights:
            self.report({'WARNING'}, 'Select a PBR character with a head bone.')
            return {'CANCELLED'}
        context.view_layer.update()
        for obj in context.selected_objects:
            obj.select_set(False)
        for light in lights:
            light.select_set(True)
        context.view_layer.objects.active = lights[0]
        return {'FINISHED'}


class KKBRIDGE_OT_character_pbr(bpy.types.Operator):
    bl_idname = 'kkbridge.character_pbr'
    bl_label = 'Realistic materials'
    bl_description = ('Only the materials of Realistic (PBR), in Eevee or in Cycles, without adding lights. '
                      'KKBP\'s materials stay in the file')
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and bool(context.selected_objects)

    def execute(self, context):
        meshes = character_meshes(context)
        if not meshes:
            self.report({'ERROR'}, 'Select the armature or a mesh of the character.')
            return {'CANCELLED'}
        count = to_pbr(meshes)
        self.report({'INFO'}, f'{count} realistic materials on {len(meshes)} meshes (no toon outline).')
        return {'FINISHED'}


class KKBRIDGE_OT_character_kkbp(bpy.types.Operator):
    bl_idname = 'kkbridge.character_kkbp'
    bl_label = 'Back to KKBP'
    bl_description = 'Gives the selected characters their KKBP materials and their outline back'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and bool(context.selected_objects)

    def execute(self, context):
        count = to_kkbp(character_meshes(context))
        from . import character_kkbp
        if not character_kkbp.styled(context.scene):
            character_kkbp.release(context, context.scene)   # engine and colours of a character without scenery
        self.report({'INFO'}, f'{count} material slots given back to KKBP.')
        return {'FINISHED'}


CLASSES = (KKBRIDGE_OT_portrait, KKBRIDGE_OT_character_pbr, KKBRIDGE_OT_character_kkbp)
