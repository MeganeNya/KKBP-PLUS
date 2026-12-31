"""The face as the game draws it, in what a material alone cannot say.

- Gaze: the game moves the iris with the tiling and offset of its textures. KKBridge animates them on KKBP's
  materials (face_companion); animate() does the same on Studio's (character_shaders).
- Drawings inside the iris: the eye patterns "Star Pupils" and "Heart Pupils" lay a texture over the iris
  (ChaControl.ChangeEyesPtn: _expression, and _exppower 1; 0 with every other pattern). The capture has the
  pattern of every frame and KKBP's export has the textures.
- Eyebrows over the fringe: toon_eyew_lod0 marks the stencil where it draws and main_hair_front, drawn later,
  leaves those pixels alone. Blender has no stencil, so the eyebrows move along the ray to the camera until
  they are in front of the fringe: they stay on the same pixel of the picture. Only the vertices with fringe in
  front move, so a hand or another lock of hair still covers the rest."""
import json
import math
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

OVER = 'kk_over_fringe'           # on the object that draws the eyebrows: the name of the mesh they come from
SLOT = 'kk_over_slot_'            # + slot index, on that object: the material that slot had
PUSH = 'kk_push'                  # vertex attribute: metres towards the camera
RENDERER = 'kk_renderer'          # on a Studio material: the game's renderer it comes from
WEIGHT = 'Eye drawing · '         # + texture, label of the value that shows a drawing in the iris
GAZE = 'Gaze · '                  # + texture and lane (scale, then offset), label of a value that moves the iris
HIDDEN = 'Eyebrows · drawn over the fringe'
FACE = ('Shader Forge/toon_eyew_lod0', 'Shader Forge/toon_eye_lod0')
FRINGE = 'Shader Forge/main_hair_front'
IRIS_TEXTURES = ('_MainTex', '_overtex1', '_overtex2', '_overtex3')
REACH, MARGIN, SPREAD = .08, .004, .02   # metres: how far the fringe is looked for, air left, neighbours moved too


# ---------------------------------------------------------------- the capture

def eye_drawings(export_dir):
    """Texture laid over the iris by each eye pattern ('' for most), in the game's order."""
    try:
        table = json.loads((Path(export_dir) / 'KK_BlendShapeInfo.json').read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return []
    if not isinstance(table, list):
        return []
    return [(p.get('expressionMaterialTex') or '') if p.get('isExpression') else ''
            for p in table if isinstance(p, dict) and p.get('type') == 'Eye']


def drawing_files(export_dir):
    """{texture: picture} of the drawings KKBP exported."""
    files = {}
    for name in dict.fromkeys(n for n in eye_drawings(export_dir) if n):
        found = sorted(Path(export_dir).glob(f'*_{name}_EXPR.png'))
        if found:
            files[name] = found[0]
    return files


def drawing_frames(data, drawings):
    """The drawing over the iris on each frame from 0 to the last one ('' for none)."""
    frames = [sample['frame'] for sample in data['samples']]
    shown = [''] * (frames[-1] + 1)
    for i, sample in enumerate(data['samples']):
        pattern = (sample.get('status') or {}).get('eyesPtn')
        name = drawings[pattern] if type(pattern) is int and 0 <= pattern < len(drawings) else ''
        stop = frames[i + 1] if i + 1 < len(frames) else len(shown)
        shown[frames[i]:stop] = [name] * (stop - frames[i])
    return shown


_captures = {}


def capture(path):
    """What animate() needs of a .kkface.json: {renderer: {property: offset and scale per frame}} and samples'
    patterns. Changing the lights builds the materials again, and the files are large: the last ones are kept."""
    path = Path(path)
    key = str(path), path.stat().st_mtime_ns
    if key not in _captures:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        frames = [sample['frame'] for sample in data['samples']]
        every = np.arange(frames[-1] + 1)
        eyes = {}
        for index, meta in enumerate(data['materials']):
            if meta.get('role') != 'iris':
                continue
            for prop in IRIS_TEXTURES:
                rows = [(f, s['materials'][index]['textures'][prop]) for f, s in zip(frames, data['samples'])
                        if s['materials'][index] and prop in s['materials'][index].get('textures', {})]
                if rows:
                    values = np.array([[*row['offset'], *row['scale']] for _, row in rows], float)
                    eyes.setdefault(meta['renderer'], {})[prop] = np.stack(
                        [np.interp(every, [f for f, _ in rows], values[:, k]) for k in range(4)], 1)
        small = {'samples': [{'frame': s['frame'], 'status': {'eyesPtn': (s.get('status') or {}).get('eyesPtn')}}
                             for s in data['samples']]}
        while len(_captures) >= 4:
            _captures.pop(next(iter(_captures)))
        _captures[key] = eyes, small
    return _captures[key]


# ---------------------------------------------------------------- the iris of Studio's materials

def is_iris(info):
    from .scenery_koikatsu import COMPATIBLE
    return COMPATIBLE.get(info['shader'], info['shader']) == FACE[1]


def drawing_nodes(g, material, drawings, where, now='', power=1.0):
    """[(picture, how much of it shows, its weight)] of the drawings in the iris, now being the one in the export."""
    made = []
    for name, path in drawings.items():
        image = g.n.new('ShaderNodeTexImage')
        image.image = bpy.data.images.load(str(path), check_existing=True)
        image.image.alpha_mode = 'CHANNEL_PACKED'
        image.extension, image.label = 'EXTEND', 'Eye drawing'
        g.l.new(where, image.inputs[0])
        weight = g.n.new('ShaderNodeValue')
        weight.label = WEIGHT + name
        weight.outputs[0].default_value = material[weight.label] = float(power) if name == now else 0.0
        made.append((image.outputs['Color'], g.f('MULTIPLY', image.outputs['Alpha'], weight.outputs[0]), weight.outputs[0]))
    return made


def gaze_node(g, prop, lane, value):
    node = g.n.new('ShaderNodeValue')
    node.label = f'{GAZE}{prop}.{lane}'
    node.outputs[0].default_value = value
    return node.outputs[0]


def iris_materials(rig):
    from . import studio_scenery, character_shaders as ps

    def iris(material):
        return material and material.get(RENDERER) and studio_scenery.UNITY in material and is_iris(json.loads(material[studio_scenery.UNITY]))
    found = {}
    for obj in ps.meshes_of(rig):
        for slot in obj.material_slots:
            material = slot.material
            if iris(material):
                found[material.name] = material
    for obj in rig.children_recursive:      # an iris drawn over the fringe is no longer in its mesh
        if OVER in obj:
            for key in obj.keys():
                if key.startswith(SLOT) and iris(obj[key]):
                    found[obj[key].name] = obj[key]
    return list(found.values())


def tiling(tree, node):
    """The Mapping before a texture node, made when its tiling was the plain one."""
    link = node.inputs[0].links[0] if node.inputs[0].links else None
    if link and link.from_node.type == 'MAPPING':
        return link.from_node
    mapping = tree.nodes.new('ShaderNodeMapping')
    if link:
        tree.links.new(link.from_socket, mapping.inputs[0])
    tree.links.new(mapping.outputs[0], node.inputs[0])
    return mapping


def still(rig):
    """The irises as they were in the export: no movement."""
    from . import studio_scenery
    for material in iris_materials(rig):
        tree = material.node_tree
        if tree.animation_data and tree.animation_data.action:
            action = tree.animation_data.action
            tree.animation_data_clear()
            if action.users == 0:
                bpy.data.actions.remove(action)
        info = json.loads(material[studio_scenery.UNITY])
        moved = any(node.type == 'VALUE' and node.label.startswith(GAZE) for node in tree.nodes)
        for node in list(tree.nodes):
            entry = info['texturas'].get(node.label) if node.type == 'TEX_IMAGE' and not moved else None
            if node.type == 'VALUE' and node.label.startswith(GAZE):
                prop, lane = node.label[len(GAZE):].rsplit('.', 1)
                entry = info['texturas'][prop]
                node.outputs[0].default_value = (*entry['escala'], *entry['desplazamiento'])[int(lane)]
            elif entry and node.label in IRIS_TEXTURES:
                mapping = tiling(tree, node)
                mapping.inputs['Location'].default_value = (*entry['desplazamiento'], 0)
                mapping.inputs['Scale'].default_value = (*entry['escala'], 1)
            elif node.type == 'VALUE' and node.label.startswith(WEIGHT):
                node.outputs[0].default_value = material.get(node.label, 0.0)


def animate(rig):
    """The take's gaze and iris drawings on Studio's materials. Returns how many eyes move."""
    from . import kkbp_take, character_shaders as ps
    still(rig)
    state = json.loads(rig.get(kkbp_take.STATE, '{}'))
    take = state.get('take')
    materials = iris_materials(rig)
    if not materials or not take or not Path(take).is_file():
        return 0
    eyes, samples = capture(take)
    shown = drawing_frames(samples, eye_drawings(rig.get(ps.EXPORT, '')))
    count = 0
    for material in materials:
        channels = eyes.get(material[RENDERER])
        if not channels:
            continue
        tree, bag = material.node_tree, None

        def curve(socket, index, values, interpolation='LINEAR'):
            nonlocal bag
            target = socket.default_value
            if np.ptp(values) < 1e-7:
                if index is None:
                    socket.default_value = values[0]
                else:
                    target[index] = values[0]
                return
            if bag is None:
                _, bag = kkbp_take.new_channelbag(tree, 'NODETREE', f'{material.name} · gaze')
            kkbp_take.write_curve(bag, socket.path_from_id('default_value'), index or 0,
                                  [float(v) for v in values], interpolation)

        moved = any(node.type == 'VALUE' and node.label.startswith(GAZE) for node in tree.nodes)
        for node in list(tree.nodes):
            if node.type == 'VALUE' and node.label.startswith(GAZE):
                prop, lane = node.label[len(GAZE):].rsplit('.', 1)
                if prop in channels:            # the capture has the offset first
                    curve(node.outputs[0], None, channels[prop][:, (int(lane) + 2) % 4])
            elif node.type == 'TEX_IMAGE' and node.label in channels and not moved:
                mapping, values = tiling(tree, node), channels[node.label]
                for axis in range(2):
                    curve(mapping.inputs['Location'], axis, values[:, axis])
                    curve(mapping.inputs['Scale'], axis, values[:, 2 + axis])
            elif node.type == 'VALUE' and node.label.startswith(WEIGHT):
                name = node.label[len(WEIGHT):]
                curve(node.outputs[0], None, np.array([float(n == name) for n in shown]), 'CONSTANT')
        count += 1
    return count


def gaze_mapping(tree):
    """The Mapping that moves the iris picture of a KKBP material. KKBP's own UV Scale did it until its pictures
    were joined to the UV map directly (its eyes move with UV Warp modifiers): then one is put in between."""
    found = None
    for name in ('_light.png', '_dark.png'):
        picture = tree.nodes.get(name)
        if picture is None or picture.type != 'TEX_IMAGE':
            continue
        socket = picture.inputs[0]
        while socket.links and socket.links[0].from_node.type == 'REROUTE':
            socket = socket.links[0].from_node.inputs[0]
        source = socket.links[0].from_socket if socket.links else None
        if source is not None and source.node.type == 'MAPPING' and source.node.vector_type == 'POINT':
            found = found or source.node
            continue
        if found is None:
            found = tree.nodes.new('ShaderNodeMapping')
            found.name = found.label = 'KKBridge gaze'
            if source is None:
                source = tree.nodes.new('ShaderNodeUVMap').outputs[0]
            tree.links.new(source, found.inputs[0])
        tree.links.new(found.outputs[0], socket)
    return found


def animate_kkbp(tree, data, drawings, frames=None):
    """The iris drawings on a copy of KKBP's eye material: its driver follows KKBP's own eye shapes, which a
    take leaves at rest. The group's input takes 0 for the first drawing, 1 for the second, 2 for none."""
    group = next((n for n in tree.nodes if n.type == 'GROUP' and n.node_tree
                  and {'Expression 1', 'Expression 2'} <= set(n.node_tree.nodes.keys())), None)
    if group is None:
        return False
    images = [group.node_tree.nodes[f'Expression {i}'].image for i in (1, 2)]
    shown = frames if frames is not None else drawing_frames(data, drawings)
    number = {name: next((i for i, image in enumerate(images) if image and f'_{name}_EXPR' in image.name), 2)
              for name in set(shown) if name}
    values = [number.get(name, 2) for name in shown]
    socket = group.inputs[0]
    socket.driver_remove('default_value')
    socket.default_value = values[0]
    last = None
    for frame, value in enumerate(values):
        if value != last:
            socket.default_value = value
            socket.keyframe_insert('default_value', frame=frame)
            last = value
    path = socket.path_from_id('default_value')
    slot = tree.animation_data.action_slot
    for layer in tree.animation_data.action.layers:
        for strip in layer.strips:
            bag = strip.channelbag(slot)
            for fc in bag.fcurves if bag else ():
                if fc.data_path == path:
                    for key in fc.keyframe_points:
                        key.interpolation = 'CONSTANT'
    return True


# ---------------------------------------------------------------- the eyebrows over the fringe

def hidden_material():
    material = bpy.data.materials.get(HIDDEN)
    if material is None:
        material = bpy.data.materials.new(HIDDEN)
        material.use_nodes = True
        nodes = material.node_tree.nodes
        nodes.clear()
        clear = nodes.new('ShaderNodeBsdfTransparent')
        material.node_tree.links.new(clear.outputs[0], nodes.new('ShaderNodeOutputMaterial').inputs['Surface'])
        material.surface_render_method = 'BLENDED'
        material.diffuse_color = (1, 1, 1, 0)
    return material


def remove_over(rig):
    """The eyebrows back in their mesh."""
    for over in [o for o in rig.children_recursive if OVER in o]:
        obj = bpy.data.objects.get(over[OVER])
        if obj is not None:
            for key in list(over.keys()):
                index = int(key[len(SLOT):]) if key.startswith(SLOT) else -1
                if 0 <= index < len(obj.material_slots) and obj.material_slots[index].material == bpy.data.materials.get(HIDDEN):
                    obj.material_slots[index].material = over[key]
            if PUSH in obj.data.attributes:
                obj.data.attributes.remove(obj.data.attributes[PUSH])
        mesh = over.data
        groups = [m.node_group for m in over.modifiers if m.type == 'NODES' and m.node_group]
        bpy.data.objects.remove(over)
        for block, home in [(mesh, bpy.data.meshes), *((g, bpy.data.node_groups) for g in groups)]:
            if block.users == 0:
                home.remove(block)


def posed(obj, depsgraph):
    """World points of obj's own vertices in the current pose, and its faces with their material."""
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    try:
        points = np.empty(len(mesh.vertices) * 3, np.float32)
        mesh.vertices.foreach_get('co', points)
        points = points.reshape(-1, 3)
        matrix = np.array(evaluated.matrix_world)
        points = points @ matrix[:3, :3].T + matrix[:3, 3]
        faces = [(tuple(p.vertices), p.material_index) for p in mesh.polygons]
    finally:
        evaluated.to_mesh_clear()
    return points, faces


def needed_push(points, faces, tree, scale):
    """Metres each vertex of these faces needs to be in front of the fringe from anywhere in front of the face."""
    normal = Vector((0, 0, 0))
    for face in faces:
        a, b, c = (Vector(points[i]) for i in face[:3])
        normal += (b - a).cross(c - a)
    if normal.length < 1e-12:
        return {}
    turn = normal.normalized().to_track_quat('Z', 'Y').to_matrix()
    rays = [turn @ Vector((0, 0, 1))]
    for tilt in (15, 30, 45):
        for around in range(0, 360, 45):
            t, a = math.radians(tilt), math.radians(around)
            rays.append(turn @ Vector((math.sin(t) * math.cos(a), math.sin(t) * math.sin(a), math.cos(t))))
    vertices = sorted({i for face in faces for i in face})
    push = np.zeros(len(vertices))
    reach = REACH * scale
    for n, index in enumerate(vertices):
        origin = Vector(points[index])
        for ray in rays:
            done = 0.0
            while done < reach:             # the outermost of the layers of hair
                hit = tree.ray_cast(origin + ray * (done + 1e-5), ray, reach - done)
                if hit[0] is None:
                    break
                done += hit[3] + 1e-5
            push[n] = max(push[n], done)
    if not push.any():
        return {}
    push[push > 0] += MARGIN * scale
    where = points[vertices]                # neighbours too: a face half in front would be cut by the hair
    near = np.linalg.norm(where[:, None] - where[None], axis=2) < SPREAD * scale
    return dict(zip(vertices, (near * push[None]).max(1).tolist()))


def displace(material, largest):
    """The material's faces move PUSH metres along the ray to the camera."""
    tree = material.node_tree
    output = next(n for n in tree.nodes if n.type == 'OUTPUT_MATERIAL')
    if not output.inputs['Displacement'].links:
        push = tree.nodes.new('ShaderNodeAttribute')
        push.attribute_name = PUSH
        view = tree.nodes.new('ShaderNodeNewGeometry')
        move = tree.nodes.new('ShaderNodeVectorMath')
        move.operation = 'SCALE'
        tree.links.new(view.outputs['Incoming'], move.inputs[0])
        tree.links.new(push.outputs['Fac'], move.inputs['Scale'])
        tree.links.new(move.outputs[0], output.inputs['Displacement'])
    material.displacement_method = 'DISPLACEMENT'
    if hasattr(material, 'max_vertex_displacement'):
        material.max_vertex_displacement = max(material.max_vertex_displacement, largest * 1.1)


def over_group(obj, materials):
    """Geometry nodes: these material slots of obj as it is posed."""
    group = bpy.data.node_groups.new('Eyebrows over the fringe · ' + obj.name, 'GeometryNodeTree')
    group.interface.new_socket('Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
    group.interface.new_socket('Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
    n, l = group.nodes, group.links
    source = n.new('GeometryNodeObjectInfo')
    source.transform_space = 'RELATIVE'
    source.inputs['Object'].default_value = obj
    index = n.new('GeometryNodeInputMaterialIndex')
    join = n.new('GeometryNodeJoinGeometry')
    for slot, material in sorted(materials.items(), reverse=True):   # Join takes the last link first
        same = n.new('FunctionNodeCompare')
        same.data_type, same.operation = 'INT', 'EQUAL'
        numbers = [s for s in same.inputs if s.type == 'INT']
        l.new(index.outputs[0], numbers[0])
        numbers[1].default_value = slot
        part = n.new('GeometryNodeSeparateGeometry')
        part.domain = 'FACE'
        l.new(source.outputs['Geometry'], part.inputs[0])
        l.new(same.outputs[0], part.inputs['Selection'])
        paint = n.new('GeometryNodeSetMaterial')
        paint.inputs['Material'].default_value = material
        l.new(part.outputs[0], paint.inputs['Geometry'])
        l.new(paint.outputs[0], join.inputs[0])
    l.new(join.outputs[0], n.new('NodeGroupOutput').inputs[0])
    return group


def over_fringe(rig, assigned, shown):
    """assigned: mesh -> {slot: dumped material}; shown: mesh -> does Studio draw it. Returns the new objects."""
    from .scenery_koikatsu import COMPATIBLE
    remove_over(rig)

    def shader(info):
        return COMPATIBLE.get(info['shader'], info['shader'])

    fringe = {obj: {i for i, info in slots.items() if shader(info) == FRINGE}
              for obj, slots in assigned.items() if shown.get(obj, True)}
    fringe = {obj: slots for obj, slots in fringe.items() if slots}
    if not fringe:
        return []
    first = min(assigned[obj][i]['cola'] for obj, slots in fringe.items() for i in slots)
    face = {obj: {i for i, info in slots.items() if shader(info) in FACE and info['cola'] < first}
            for obj, slots in assigned.items()}
    face = {obj: slots for obj, slots in face.items() if slots}
    if not face:
        return []
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    points, faces = [], []
    for obj, slots in fringe.items():
        own, polygons = posed(obj, depsgraph)
        faces += [tuple(i + len(points) for i in polygon) for polygon, slot in polygons if slot in slots]
        points += own.tolist()
    if not faces:
        return []
    tree = BVHTree.FromPolygons(points, faces)
    made = []
    for obj, slots in face.items():
        own, polygons = posed(obj, depsgraph)
        count = len(obj.data.vertices)
        if len(own) < count:
            continue
        scale = float(np.cbrt(abs(np.linalg.det(np.array(obj.matrix_world)[:3, :3]))))
        mine = [polygon for polygon, slot in polygons if slot in slots and max(polygon) < count]
        push = needed_push(own, mine, tree, scale)
        if not push:
            continue
        values = np.zeros(count, np.float32)
        values[list(push)] = list(push.values())
        attribute = obj.data.attributes.new(PUSH, 'FLOAT', 'POINT')
        attribute.data.foreach_set('value', values)
        materials = {i: obj.material_slots[i].material for i in slots}
        over = bpy.data.objects.new('Eyebrows over the fringe · ' + obj.name,
                                    bpy.data.meshes.new('Eyebrows over the fringe · ' + obj.name))
        over[OVER] = obj.name
        for i, material in materials.items():
            over[SLOT + str(i)] = material
            displace(material, float(values.max()))
            obj.material_slots[i].material = hidden_material()
        for collection in obj.users_collection:
            collection.objects.link(over)
        over.parent = obj.parent
        over.matrix_parent_inverse = Matrix()
        over.visible_shadow = False
        over.hide_select = True
        over.hide_render = obj.hide_render
        over.modifiers.new('Eyebrows', 'NODES').node_group = over_group(obj, materials)
        made.append(over)
    return made
