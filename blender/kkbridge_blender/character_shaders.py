"""Original mode: character materials drawn by Studio's own shaders.

KKBP bakes each material under a white light (pre_light / pre_dark) and Blender mixes the two
bakes. That cannot follow coloured lights, local lights or another ramp, so every scene needed
hand-tuned corrections. Here each KKBP material is replaced by the copy of the shader Studio
really used (main_hair, main_opaque, main_item, xukmi SkinPlus, main_skin...), the same graphs
the scenario importer draws, fed with the material as Studio had it:
every value, and every texture read back from the GPU (clothes' runtime colour composites included).

The data comes from materiales.json, written per character next to EXPORT ALL's take
(KKBridgePersonajeMateriales): renderers by path from the character root, with their layer and
material indices, and materials and textures in EXPORT SCENE's format.

The KKBP material stays in the file and comes back when leaving Original mode. Shaders that
the user's game does not have keep KKBP's material."""
import json
import re
from pathlib import Path

import bpy
import numpy as np

from . import character_face, studio_scenery, scenery_light as luz, scenery_xukmi, scenery_koikatsu, game_shaders, character_outline as contorno

DUMP = 'materiales.json'
KKBP = 'kk_kkbp_slot_'           # + slot index, on the object: the KKBP material that slot had
STUDIO = 'kk_material_studio'    # on a Studio material: its dump folder
INDEX = 'kk_material_indice'     # index in that dump (several instances can have the same name)
RECEIVES = 'kk_recibe_sombra'    # the same material may be used by renderers with different flags
FOLDER = 'kk_materiales_studio'  # on the rig: the folder of its materiales.json
EXPORT = 'kk_kkbp_export'        # on the rig: its KKBP export folder (KK_MaterialDataComplete.json)
# Studio's UV sets as the scenario importer names them, and as KKBP names them on its meshes
UV_NAMES = dict(zip(studio_scenery.UV_SETS, ('uv_main', 'uv_nipple_and_shine', 'uv_underhair', 'uv_eyeshadow')))
CHARACTER_LAYER = 10   # "Chara": the layer of every renderer of a Studio character
NORMALS = 'Normales de Unity'        # the geometry nodes modifier of unity_normals
NORMALS_GROUP = 'KK · Normales de Unity'
NORMALS_OF = 'kk_normales_de'       # on its hidden copy: the name of the mesh it serves
NORMAL_CORNERS = 'kk_esquinas'      # on the copy: the mesh's corner count when it was made
NORMAL_INDEX = 'kk_normal_unity'    # corner attribute of the mesh: its pair of points in the copy
NORMAL_STEP = 0.01                  # metres along the rest normal (any length: the skinning is affine)


def supported(shader):
    kind = studio_scenery.shader_kind(shader)
    if kind in ('koikatsu_standard', 'koikatsu_color'):
        return False
    return kind in ('xukmi_item', 'xukmi_skin', 'xukmi_clothes') or scenery_koikatsu.COMPATIBLE.get(shader, shader) in game_shaders.library()


def unity_name(name):
    """A material's name without the " (Instance)" Unity appends to each runtime copy."""
    while name.endswith(' (Instance)'):
        name = name[:-len(' (Instance)')]
    return name


def kkbp_name(material):
    """The KKBP material name (MaterialName in KK_MaterialDataComplete.json) of a Blender material."""
    if material is None:
        return None
    name = material.name
    if not name.startswith('KK '):
        return None
    name = name[3:]
    name = re.sub(r' - KKBridge facial$', '', name)
    return re.sub(r'\.\d{3}$', '', name)


def tail(path):
    """A renderer path without its first part (the character root, chaF_001 or chaM_001...)."""
    parts = [p for p in path.split('/') if p]
    return '/'.join(parts[1:])


def kkbp_paths(export_dir):
    """MaterialName: (SMRPath, index of the material on its renderer) from KKBP's export."""
    data = json.loads((Path(export_dir) / 'KK_MaterialDataComplete.json').read_text(encoding='utf-8'))
    found = {}
    for entry in data:
        for index, info in enumerate(entry.get('MaterialInformation', [])):
            found.setdefault(info['MaterialName'], (entry['SMRPath'], index))
    return found


def dump_index(dump, smr_path, index, kkbp_material):
    """The dumped material the KKBP material came from: same renderer, same material name."""
    base = re.sub(r' \d+$', '', kkbp_material)
    wanted = tail(smr_path)
    for renderer in dump['renderers']:
        if tail(renderer['ruta']) != wanted:
            continue
        mats = renderer['materiales']
        names = [unity_name(dump['materiales'][i]['nombre']) if i >= 0 else None for i in mats]
        if base in names:
            return mats[names.index(base)], renderer
        if 0 <= index < len(mats) and mats[index] >= 0:
            return mats[index], renderer
    return None, None


def scenario_root(scene, folder):
    """The imported scenario collection of an EXPORT ALL folder (or of its escenario/), or the only one."""
    roots = studio_scenery.scenario_tree(scene)[0]
    folder = Path(folder)
    for root in roots:
        known = root.get(studio_scenery.PROP)
        if not known:
            continue
        try:
            path = Path(bpy.path.abspath(str(known))).resolve()
        except (OSError, ValueError):
            continue
        if path in (folder.resolve(), (folder / 'escenario').resolve()) or path.parent == folder.resolve():
            return root
    return roots[0] if len(roots) == 1 else None


def scenario_lights(root, data):
    """Export light index: the Blender light the scenario importer made for it."""
    sources = {}
    for obj in root.all_objects:
        if obj.type != 'LIGHT' or luz.INDEX not in obj or luz.AUX in obj or obj.get('kk_relleno'):
            continue
        index = obj[luz.INDEX]
        if index in luz.active_indices(data) and index not in sources:
            sources[index] = obj
    return sources


def vertex_lights(data, sources, position, layer, limit=4):
    """Unity's vertex lights for a character at position (Blender world): see
    scenery_xukmi.vertex_light_indices, which needs an exported object."""
    found = []
    for index, info in enumerate(data.get('luces', [])):
        if index not in sources or info.get('tipo') not in ('Point', 'Spot'):
            continue
        if not luz.illuminates(info, layer):
            continue
        reach = max(info.get('alcance', 10.0), 1e-3)
        dist2 = (studio_scenery.unity_world(info['mundo']).to_translation() - position).length_squared
        power = info.get('intensidad', 1.0) * max(info.get('color', [1, 1, 1])[:3]) / (1 + 25 * dist2 / reach ** 2)
        found.append((not info.get('activa', True), -power, index))
    return tuple(sorted(index for _, _, index in sorted(found)[:limit]))


def retarget_uv(material):
    for node in material.node_tree.nodes:
        if node.type in ('UVMAP', 'NORMAL_MAP', 'TANGENT') and getattr(node, 'uv_map', '') in UV_NAMES:
            node.uv_map = UV_NAMES[node.uv_map]


def meshes_of(rig):
    return [o for o in rig.children_recursive if o.type == 'MESH' and NORMALS_OF not in o
            and character_face.OVER not in o]


def normals_group():
    """Geometry nodes of unity_normals: each corner's normal is normalize(P1 - P0), P0 and P1 the points
    2i and 2i + 1 of the posed copy ("Fuente"), i the corner's NORMAL_INDEX."""
    group = bpy.data.node_groups.get(NORMALS_GROUP)
    if group is not None:
        return group
    group = bpy.data.node_groups.new(NORMALS_GROUP, 'GeometryNodeTree')
    group.interface.new_socket('Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
    group.interface.new_socket('Fuente', in_out='INPUT', socket_type='NodeSocketObject')
    group.interface.new_socket('Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
    n, l = group.nodes, group.links
    gin, gout = n.new('NodeGroupInput'), n.new('NodeGroupOutput')
    info = n.new('GeometryNodeObjectInfo')
    info.transform_space = 'RELATIVE'
    l.new(gin.outputs['Fuente'], info.inputs['Object'])
    index = n.new('GeometryNodeInputNamedAttribute')
    index.data_type = 'INT'
    index.inputs['Name'].default_value = NORMAL_INDEX
    position = n.new('GeometryNodeInputPosition')
    points = []
    for extra in (0.0, 1.0):
        twice = n.new('ShaderNodeMath')
        twice.operation = 'MULTIPLY_ADD'
        l.new(index.outputs['Attribute'], twice.inputs[0])
        twice.inputs[1].default_value = 2.0
        twice.inputs[2].default_value = extra
        sample = n.new('GeometryNodeSampleIndex')
        sample.data_type = 'FLOAT_VECTOR'
        sample.domain = 'POINT'
        l.new(info.outputs['Geometry'], sample.inputs['Geometry'])
        l.new(position.outputs[0], next(i for i in sample.inputs if i.name == 'Value' and i.enabled))
        l.new(twice.outputs[0], sample.inputs['Index'])
        points.append(next(o for o in sample.outputs if o.enabled))
    offset = n.new('ShaderNodeVectorMath')
    offset.operation = 'SUBTRACT'
    l.new(points[1], offset.inputs[0])
    l.new(points[0], offset.inputs[1])
    direction = n.new('ShaderNodeVectorMath')
    direction.operation = 'NORMALIZE'
    l.new(offset.outputs[0], direction.inputs[0])
    normal = n.new('GeometryNodeSetMeshNormal')
    normal.mode = 'FREE'
    normal.domain = 'CORNER'
    l.new(gin.outputs['Geometry'], normal.inputs['Mesh'])
    l.new(direction.outputs[0], normal.inputs['Custom Normal'])
    l.new(normal.outputs[0], gout.inputs['Geometry'])
    return group


def normal_points(obj, name):
    """The copy's mesh: for each distinct (vertex, rest corner normal) of obj, the vertex at rest and the
    vertex moved NORMAL_STEP along that normal, both with the vertex's weights; and obj's corners' index into
    them (NORMAL_INDEX)."""
    import bmesh
    me = obj.data
    loops, count = len(me.loops), len(me.vertices)
    corner_vertex = np.empty(loops, np.int32)
    me.loops.foreach_get('vertex_index', corner_vertex)
    corner_normal = np.empty(loops * 3, np.float32)
    me.corner_normals.foreach_get('vector', corner_normal)
    corner_normal = corner_normal.reshape(-1, 3)
    rest = np.empty(count * 3, np.float32)
    (me.shape_keys.reference_key.data if me.shape_keys else me.vertices).foreach_get('co', rest)
    rest = rest.reshape(-1, 3)
    pairs = np.concatenate([corner_vertex[:, None].astype(np.int64),
                            np.round(corner_normal * 4096).astype(np.int64)], 1)
    unique, first, inverse = np.unique(pairs, axis=0, return_index=True, return_inverse=True)
    bm = bmesh.new()
    bm.from_mesh(me)
    for layer in list(bm.verts.layers.shape):
        bm.verts.layers.shape.remove(layer)
    bm.verts.ensure_lookup_table()
    old = list(bm.verts)
    for vertex, corner in zip(unique[:, 0], first):
        point = rest[vertex]
        bm.verts.new(point, old[vertex])
        bm.verts.new(point + NORMAL_STEP * corner_normal[corner], old[vertex])
    bmesh.ops.delete(bm, geom=old, context='VERTS')
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    return mesh, inverse.ravel().astype(np.int32)


def unity_normals(rig):
    """Unity's normals on the character's meshes, as its skinning makes them: each bind normal times the
    blended bone matrix (M n, then normalized), not the inverse transpose, and blendshapes leave them alone
    (Koikatsu's carry no normal deltas). Blender's custom normals follow the deformed surface instead: with
    the body and face sliders' bones scaled unevenly, and with expressions, they turn up to tens of degrees
    away (KKSCENE_072803, face: 13.6 deg at the 90th percentile, 2.2 with this; the toon ramp's terminator
    moves with them).
    For linear blend skinning M n = deform(p + n) - deform(p): a hidden copy holds, for each vertex and rest
    corner normal, the point at rest and the point moved along the normal, with the vertex's weights, posed
    by the same armature; a geometry nodes modifier right after obj's armature sets each corner's normal
    from them (NORMALS_GROUP)."""
    tree = set()
    for scene in bpy.data.scenes:
        tree.add(scene.collection)
        tree.update(scene.collection.children_recursive)
    count = 0
    for obj in meshes_of(rig):
        armature = next((m for m in obj.modifiers if m.type == 'ARMATURE' and m.object is not None), None)
        if armature is None or not obj.data.loops:
            continue
        me = obj.data
        # the Data Transfer of the first version: its copy shares obj's mesh
        for old in [o for o in bpy.data.objects if o.get(NORMALS_OF) == obj.name and o.data == me]:
            bpy.data.objects.remove(old)
        modifier = obj.modifiers.get(NORMALS)
        if modifier is not None and modifier.type != 'NODES':
            obj.modifiers.remove(modifier)
            modifier = None
        source = next((o for o in bpy.data.objects if o.get(NORMALS_OF) == obj.name), None)
        attribute = me.attributes.get(NORMAL_INDEX)
        if source is not None and (attribute is None or source.get(NORMAL_CORNERS) != len(me.loops)):
            mesh = source.data
            bpy.data.objects.remove(source)
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)
            source = None
        if source is None:
            mesh, index = normal_points(obj, 'Normals · ' + obj.name)
            if attribute is not None:
                me.attributes.remove(attribute)
            attribute = me.attributes.new(NORMAL_INDEX, 'INT', 'CORNER')
            attribute.data.foreach_set('value', index)
            source = bpy.data.objects.new('Normals · ' + obj.name, mesh)
            source[NORMALS_OF] = obj.name
            source[NORMAL_CORNERS] = len(me.loops)
            for group in obj.vertex_groups:   # the weights refer to obj's groups by index
                source.vertex_groups.new(name=group.name)
            homes = [c for c in obj.users_collection if c in tree] or [bpy.context.scene.collection]
            for collection in homes:
                collection.objects.link(source)
        source.parent = obj.parent
        source.parent_type = obj.parent_type
        source.parent_bone = obj.parent_bone
        source.matrix_parent_inverse = obj.matrix_parent_inverse.copy()
        source.matrix_basis = obj.matrix_basis.copy()
        for extra in [m for m in source.modifiers if m.type != 'ARMATURE']:
            source.modifiers.remove(extra)
        deform = next((m for m in source.modifiers if m.type == 'ARMATURE'), None) or \
            source.modifiers.new('Armature', 'ARMATURE')
        for key in ('object', 'use_vertex_groups', 'use_bone_envelopes', 'use_deform_preserve_volume',
                    'use_multi_modifier', 'vertex_group', 'invert_vertex_group'):
            setattr(deform, key, getattr(armature, key))
        source.hide_render = True
        source.visible_shadow = False
        try:
            source.hide_set(True)
        except RuntimeError:   # not in the active view layer
            pass
        modifier = modifier or obj.modifiers.new(NORMALS, 'NODES')
        modifier.node_group = normals_group()
        for item in modifier.node_group.interface.items_tree:
            if getattr(item, 'in_out', '') == 'INPUT' and item.name == 'Fuente':
                contorno.set_input(modifier, item.identifier, source)
        names = [m.name for m in obj.modifiers]
        target = names.index(armature.name) + 1
        if names.index(NORMALS) != target:
            obj.modifiers.move(names.index(NORMALS), target)
        count += 1
    return count


def restore_normals(rig):
    """Undo unity_normals: Blender's own normals again."""
    for obj in rig.children_recursive:
        if obj.type != 'MESH' or NORMALS_OF in obj:
            continue
        if NORMALS in obj.modifiers:
            obj.modifiers.remove(obj.modifiers[NORMALS])
        if NORMAL_INDEX in obj.data.attributes:
            obj.data.attributes.remove(obj.data.attributes[NORMAL_INDEX])
    for obj in [o for o in rig.children_recursive if NORMALS_OF in o]:
        mesh = obj.data
        bpy.data.objects.remove(obj)
        if mesh is not None and mesh.users == 0:
            bpy.data.meshes.remove(mesh)


def shadow_receivers(light, objects, collection):
    """The character meshes join the toon shadow sampler of the main light (scenery_light.shadow_sampler);
    the other lights stop reaching them, since their graph computes all light and its measurement of the
    shadow must see the sampler alone."""
    sampler = next((o for o in light.children if o.get(luz.AUX) == light.name and o.name.startswith(('Shadow ·', 'Sombra ·'))), None)
    if sampler is None:
        luz.shadow_sampler(light, collection, objects)
        sampler = next((o for o in light.children if o.get(luz.AUX) == light.name and o.name.startswith(('Shadow ·', 'Sombra ·'))), None)
    elif sampler.light_linking.receiver_collection is not None:
        for obj in objects:
            if obj.name not in sampler.light_linking.receiver_collection.objects:
                sampler.light_linking.receiver_collection.objects.link(obj)
    return sampler


def exclude_from_lights(scene, objects, keep):
    """Every other light (scenario, KKBP's own, helpers) stops lighting these objects."""
    for light in scene.objects:
        if light.type != 'LIGHT' or light == keep:
            continue
        linking = light.light_linking
        if linking.receiver_collection is None:
            linking.receiver_collection = luz.linked('No light · Studio characters · ' + light.name, [], True)
        col = linking.receiver_collection
        for obj in objects:
            if obj.name not in col.objects:
                col.objects.link(obj)
                # collection_objects follows the order of objects
                col.collection_objects[list(col.objects).index(obj)].light_linking.link_state = 'EXCLUDE'


def apply(scene, rig, dump_folder, root, export_dir):
    """Replace the rig's KKBP materials by Studio's. Returns (replaced, kept) counts and notes."""
    dump_folder = Path(dump_folder)
    dump = json.loads((dump_folder / DUMP).read_text(encoding='utf-8'))
    folder = Path(bpy.path.abspath(root[studio_scenery.PROP]))
    data = json.loads((folder / 'escena.json').read_text(encoding='utf-8'))
    # _RampG indexes the scenario textures, never the character dump.
    source = studio_scenery.MaterialBuilder(folder, data, 'original', root.name)
    scenery_xukmi.ramp_group(source, scenery_xukmi.settings(data))
    merged = dict(data)
    merged['materiales'], merged['texturas'] = dump['materiales'], dump['texturas']
    builder = studio_scenery.MaterialBuilder(dump_folder, merged, 'original', root.name)
    builder.sources = scenario_lights(root, data)
    builder.eye_drawings = character_face.drawing_files(export_dir)
    character_face.remove_over(rig)
    paths = kkbp_paths(export_dir)

    position = rig.matrix_world.translation
    indices = tuple(i for i in builder.sources if luz.illuminates(data['luces'][i], CHARACTER_LAYER))
    sun = scenery_xukmi.main_light(data, indices)
    points = vertex_lights(data, builder.sources, position, CHARACTER_LAYER)
    lamp = builder.sources.get(sun)
    shadows = lamp is not None and lamp.data.use_shadow

    replaced, kept, notes = 0, set(), []
    compatible, absent = set(), set()
    assigned = {}   # mesh: {slot: dumped material}, for the outlines (character_outline)
    shown = {}      # mesh: does Studio draw any of its renderers?
    # materials of an earlier apply (back in Original mode after Enhanced): the same ones again
    built = {(m[INDEX], m[RECEIVES]): m for m in bpy.data.materials
             if m.get(STUDIO) == str(dump_folder) and INDEX in m and RECEIVES in m}
    for obj in meshes_of(rig):
        for slot in obj.material_slots:
            material = slot.material
            if material is None:
                continue
            already = STUDIO in material
            name = kkbp_name(obj.get(KKBP + str(slot.slot_index)) if already else material)
            if name is None:
                continue
            if name not in paths:
                # KKBP names the Blender copies of a material instance several renderers share "<name> 00",
                # "<name> 01"; its JSON lists the instance once per renderer, without the suffix (the same
                # Unity material: the same properties)
                shared = re.sub(r' \d{2}$', '', name)
                if shared not in paths:
                    if re.search(r' \d+$', shared):   # a game material (KKBP's own Gag eyes... have no id)
                        notes.append(f'{name}: not in KK_MaterialDataComplete.json')
                    continue
                name = shared
            smr_path, index = paths[name]
            i, renderer = dump_index(dump, smr_path, index, name)
            if i is None:
                notes.append(f'{name}: not in {DUMP}')
                continue
            info = dump['materiales'][i]
            assigned.setdefault(obj, {})[slot.slot_index] = info
            shown[obj] = shown.get(obj, False) or renderer.get('visible', True)
            shader = info['shader']
            if already:
                if 'kk_shader_compatible' in material:
                    compatible.add(shader)
                continue
            if not supported(shader):
                kept.add(shader)
                continue
            # Preserve the working KKBP slot if an incomplete dump lacks an image.
            missing = [dump['texturas'][entry['textura']]['archivo'] for entry in info['texturas'].values()
                       if not (dump_folder / dump['texturas'][entry['textura']]['archivo']).is_file()]
            if missing:
                absent.update(missing)
                kept.add(shader)
                continue
            if shader in scenery_koikatsu.COMPATIBLE:
                if not info['texturas'] or (shader.startswith('xukmi/Eye') and '_MainTex' not in info['texturas']):
                    kept.add(shader)
                    continue
                compatible.add(shader)
            receives = shadows and renderer.get('recibe_sombras', True) and studio_scenery.receives_shadows(info)
            label = 'Studio · ' + name + ('' if receives or not shadows else ' · no shadow')
            if (i, receives) not in built:
                builder.sun_index = sun
                builder.xukmi_light = sun is not None
                builder.xukmi_points = list(points) if scenery_xukmi.kind(info['shader']) in scenery_xukmi.VERTEX_LIT else []
                builder.light_indices = ()
                builder.shadow_source = lamp if receives else None
                new = builder.build(info)
                new.name = label
                retarget_uv(new)
                new[STUDIO] = str(dump_folder)
                new[INDEX], new[RECEIVES] = i, receives
                built[i, receives] = new
            built[i, receives][character_face.RENDERER] = tail(smr_path).rsplit('/', 1)[-1]
            obj[KKBP + str(slot.slot_index)] = material
            slot.material = built[i, receives]
            replaced += 1
    show_alternates(scene, {o: v for o, v in shown.items() if o.get('alt')})
    for obj in assigned:
        stacked = stack_layers(obj)
        if stacked:
            notes.append(f'{obj.name}: {stacked} repeated transparent faces, stacked as in Unity')
    # every mesh with a Studio material, also from an earlier apply: sync_light_layers redoes the links
    touched = [o for o in meshes_of(rig) if any(k.startswith(KKBP) for k in o.keys())]
    try:
        character_face.animate(rig)
        touched += character_face.over_fringe(rig, assigned, shown)
    except Exception as error:   # the eyes stay still or the eyebrows behind the fringe
        notes.append(f'Studio face: {error}')
    # The scenario import drives only the light groups that existed then: a light that reaches
    # characters alone (Directional Chara) gets its group here, with the material that uses it.
    for index, light in builder.sources.items():
        if light.data.type == 'SUN':
            scenery_xukmi.bind_light(root.name, light, index)
    scenery_xukmi.bind_points(root.name, {i: builder.sources[i] for i in points})
    if touched and shadows:
        sampler = shadow_receivers(lamp, touched, lamp.users_collection[0])
        exclude_from_lights(scene, touched, keep=sampler)
    # Studio's outline in place of KKBP's
    builder.sun_index, builder.xukmi_light, builder.xukmi_points = sun, sun is not None, []
    builder.light_indices, builder.shadow_source = (), None
    try:
        contorno.apply(assigned, builder, dump_folder, UV_NAMES['UVMap'], retarget_uv)
    except Exception as error:   # the character keeps KKBP's outline
        notes.append(f'Studio outline: {error}')
    try:
        unity_normals(rig)
    except Exception as error:   # Blender's own normals stay
        notes.append(f'Unity normals: {error}')
    rig['kk_shaders_compatibles'] = ', '.join(sorted(compatible))
    rig['kk_shaders_con_kkbp'] = ', '.join(sorted(kept))
    rig['kk_texturas_ausentes'] = '\n'.join(sorted(absent))
    if absent:
        notes.append(f'{len(absent)} missing character texture(s), the affected KKBP materials are kept')
    return replaced, sorted(kept), notes


COPY_SLOT = 'kk_capas_origen'   # face attribute: the slot of a coincident copy moved to the hidden slot (-1: none)


def copy_material():
    """For coincident copies of dithered faces: draws nothing. Blended, not dithered: a dithered face at the
    depth of another writes its own closure there (all transparent: black) after the depth prepass let the
    other through."""
    name = 'KK · copia coincidente (oculta)'
    material = bpy.data.materials.get(name)
    if material is None:
        material = bpy.data.materials.new(name)
        material.use_nodes = True
        nodes = material.node_tree.nodes
        nodes.clear()
        clear = nodes.new('ShaderNodeBsdfTransparent')
        material.node_tree.links.new(clear.outputs[0], nodes.new('ShaderNodeOutputMaterial').inputs['Surface'])
        material.surface_render_method = 'BLENDED'
        if hasattr(material, 'use_transparent_shadow'):
            material.use_transparent_shadow = True
        material.diffuse_color = (1, 1, 1, 0)
    return material


def unstack_layers(obj):
    """Undoes stack_layers: the copies back in their slots, the attributes and the hidden slot gone."""
    mesh = obj.data
    if COPY_SLOT in mesh.attributes:
        count = len(mesh.polygons)
        origin = np.zeros(count, np.int32)
        mesh.attributes[COPY_SLOT].data.foreach_get('value', origin)
        index = np.zeros(count, np.int32)
        mesh.polygons.foreach_get('material_index', index)
        moved = origin >= 0
        index[moved] = origin[moved]
        mesh.polygons.foreach_set('material_index', index)
        mesh.attributes.remove(mesh.attributes[COPY_SLOT])
    for name in (scenery_xukmi.LAYERS,):
        if name in mesh.attributes:
            mesh.attributes.remove(mesh.attributes[name])
    hidden = bpy.data.materials.get('KK · copia coincidente (oculta)')
    while hidden is not None and len(mesh.materials) and mesh.materials[len(mesh.materials) - 1] == hidden:
        mesh.materials.pop(index=len(mesh.materials) - 1)
    mesh.update()


def stack_layers(obj):
    """Faces of dithered blends (main_alpha...) that coincide (a mod's a and b pieces shown at once, a flipped copy
    for the back): Unity draws each, ZTest LEqual letting a copy over the face it repeats, so they add up as
    layers. In Blender the first face of each group keeps the number of its copies in scenery_xukmi.LAYERS
    (alpha 1 - (1 - a)^(1 + copies)) and the copies go to a hidden blended slot (their slot in COPY_SLOT):
    dithered, they would add nothing (one threshold for all) and the shading pass would let a copy's closure
    over the face. Returns the number of groups."""
    from mathutils.kdtree import KDTree
    unstack_layers(obj)
    mesh = obj.data
    slots = [i for i, slot in enumerate(obj.material_slots) if slot.material is not None
             and slot.material.get('kk_mezcla') == 'blend' and slot.material.surface_render_method == 'DITHERED']
    count = len(mesh.polygons)
    if not slots or count < 2:
        return 0
    index = np.zeros(count, np.int32)
    mesh.polygons.foreach_get('material_index', index)
    faces = np.nonzero(np.isin(index, slots))[0]
    if len(faces) < 2:
        return 0
    centers = np.zeros(count * 3, np.float32)
    mesh.polygons.foreach_get('center', centers)
    centers = centers.reshape(-1, 3)
    tree = KDTree(len(faces))
    for k, face in enumerate(faces):
        tree.insert(centers[face], k)
    tree.balance()
    extra = np.zeros(count, np.float32)
    origin = np.full(count, -1, np.int32)
    done = np.zeros(len(faces), bool)
    groups = 0
    for k, face in enumerate(faces):
        if done[k]:
            continue
        near = [j for _, j, _ in tree.find_range(centers[face], 5e-5) if not done[j]]
        for j in near:
            done[j] = True
            if faces[j] != face:
                origin[faces[j]] = index[faces[j]]
        extra[face] = len(near) - 1
        groups += len(near) > 1
    if not groups:
        return 0
    mesh.materials.append(copy_material())
    hidden = len(mesh.materials) - 1
    moved = origin >= 0
    index[moved] = hidden
    mesh.polygons.foreach_set('material_index', index)
    mesh.attributes.new(scenery_xukmi.LAYERS, 'FLOAT', 'FACE').data.foreach_set('value', extra)
    mesh.attributes.new(COPY_SLOT, 'INT', 'FACE').data.foreach_set('value', origin)
    mesh.update()
    return groups


def show_alternates(scene, shown):
    """KKBP puts the clothes of the other states (shifted top or bottom, indoor shoes...) in an Alts collection
    it excludes, though they may be what Studio draws: its exporter takes only the renderers Studio has on,
    so a character in shifted bloomers comes without its bloomers. shown: alternate mesh -> does Studio draw
    it (the renderers' visible in the dump). The ones it draws are shown, the rest hidden."""
    from .scenery_post import find_layer_collection
    for obj, visible in shown.items():
        obj.hide_render = not visible
        for layer in scene.view_layers:
            if visible:
                for collection in obj.users_collection:
                    found = find_layer_collection(layer.layer_collection, collection)
                    if found is not None and found.exclude:
                        found.exclude = False
            try:
                obj.hide_set(not visible, view_layer=layer)
            except RuntimeError:   # not in this view layer
                pass


def restore(rig):
    """Put the KKBP materials back (leaving Original mode), and KKBP's outline and normals."""
    character_face.remove_over(rig)
    contorno.restore(rig)
    restore_normals(rig)
    count = 0
    for obj in meshes_of(rig):
        unstack_layers(obj)
        for slot in obj.material_slots:
            key = KKBP + str(slot.slot_index)
            if key in obj and obj[key] is not None:
                slot.material = obj[key]
                del obj[key]
                count += 1
    return count


def sync(scene, roots, original):
    """From studio_scenery.sync_light_layers: in Original mode the rigs that have Studio's materials
    (FOLDER) get them, again linked to the lights; in the other modes they get KKBP's back."""
    summary = []
    for rig in scene.objects:
        if rig.type != 'ARMATURE' or FOLDER not in rig:
            continue
        if not original:
            restore(rig)
            if rig.pop('kk_reanudar_pbr', False):
                from . import character_pbr
                character_pbr.to_pbr(character_pbr.rig_meshes(scene, rig))
            continue
        folder, export = Path(rig[FOLDER]), Path(rig.get(EXPORT, ''))
        root = scenario_root(scene, folder.parent.parent) if len(roots) != 1 else roots[0]
        if root is None or not (folder / DUMP).is_file() or not (export / 'KK_MaterialDataComplete.json').is_file():
            continue
        from . import character_pbr
        if character_pbr.to_kkbp(character_pbr.rig_meshes(scene, rig)):
            rig['kk_reanudar_pbr'] = True
        count, kept, notes = apply(scene, rig, folder, root, export)
        summary += notes
    return summary
