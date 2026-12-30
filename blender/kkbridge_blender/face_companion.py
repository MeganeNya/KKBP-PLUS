"""Additional channels which VMD cannot store, from KKBridge's paired capture.

Every pose is calibrated against the character export, never against frame zero.
Nothing in this module renders or changes a source character.
"""
import bisect
import json
import math
from pathlib import Path

import bpy
from mathutils import Matrix, Quaternion, Vector

# KKBP BoneInfo serializes S * UnityTRS * inverse(S), in row-major order.
S = Matrix(((-1, 0, 0, 0), (0, 0, -1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))
SI = S.inverted()
FACE_PARTS = ('face', 'mouth', 'eye', 'mayu', 'nose', 'chin', 'cheek', 'ear', 'hitomi', 'tang')


def is_facial_bone(name):
    lower = name.lower()
    return lower.startswith(('cf_', 'cm_')) and any(part in lower for part in FACE_PARTS)


def _numbers(values, size, label):
    if (not isinstance(values, list) or len(values) != size
            or not all(isinstance(x, (int, float)) and not isinstance(x, bool)
                       and math.isfinite(x) for x in values)):
        raise ValueError('Invalid face capture: ' + label)
    return values


def _matrix(values):
    _numbers(values, 16, 'reference matrix')
    return Matrix([values[i:i+4] for i in range(0, 16, 4)])


def _trs(sample):
    x, y, z, w = sample['rotation']
    return Matrix.LocRotScale(Vector(sample['position']), Quaternion((w, x, y, z)).normalized(),
                              Vector(sample['scale']))


def _report(data, key, message):
    values = data.setdefault('_report', {}).setdefault(key, [])
    if message not in values:
        values.append(message)


def load(path, rig):
    """Load the adjacent capture, or None for older VMD exports.

    The caller checks characterId against VMD's KKCHARID channel before applying.
    Loading validates the complete file before creating any action or material.
    """
    path = Path(path)
    if not path.name.endswith('.kkface.json'):
        path = path.with_suffix('.kkface.json')
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    if data.get('format') != 'KKBridgeFace' or data.get('version') != 2:
        raise ValueError('Incompatible face capture format: ' + path.name)
    if data.get('firstSampleIsRest') is not False or data.get('fps') != 30:
        raise ValueError('The face capture does not state time and reference correctly.')
    if (not isinstance(data.get('characterId'), int) or isinstance(data['characterId'], bool)
            or not 0 < data['characterId'] < 16000000):
        raise ValueError('Invalid face capture identifier.')
    bones, meshes, materials, samples = [data.get(name) for name in ('bones', 'meshes', 'materials', 'samples')]
    if not all(isinstance(value, list) for value in (bones, meshes, materials, samples)) or not samples:
        raise ValueError('The face capture is incomplete.')
    names, paths = set(), set()
    for meta in bones:
        if not isinstance(meta, dict) or not all(isinstance(meta.get(k), str) for k in ('name', 'path', 'parent', 'parentPath')):
            raise ValueError('The face capture has an invalid bone.')
        if meta['name'] in names or meta['path'] in paths:
            raise ValueError('The face capture has ambiguous bones: ' + meta['name'])
        names.add(meta['name']); paths.add(meta['path'])
    frames = []
    singular_paths = set()
    for sample in samples:
        frame = sample.get('frame')
        if (not isinstance(frame, int) or isinstance(frame, bool) or not 0 <= frame <= 100000
                or frames and frame <= frames[-1]):
            raise ValueError('Invalid frame order in the face capture.')
        frames.append(frame)
        for channel, metadata in [('bones', bones), ('meshes', meshes), ('materials', materials)]:
            if not isinstance(sample.get(channel), list) or len(sample[channel]) != len(metadata):
                raise ValueError('The structure of the face capture changed during the export.')
        for bone_index, bone in enumerate(sample['bones']):
            _numbers(bone.get('position'), 3, 'bone position')
            _numbers(bone.get('rotation'), 4, 'bone rotation')
            _numbers(bone.get('scale'), 3, 'bone scale')
            if sum(v*v for v in bone['rotation']) < 1e-12:
                raise ValueError('Invalid face rotation: ' + bones[bone_index]['name'])
            # Studio permits collapsed helper bones. Preserve the capture and
            # skip only their dependent bone curves; never invent a scale.
            if min(abs(v) for v in bone['scale']) <= 1e-8:
                singular_paths.add(bones[bone_index]['path'])
        for mesh, meta in zip(sample['meshes'], meshes):
            _numbers(mesh.get('weights'), len(meta.get('shapes', [])), 'expression weights')
            if not isinstance(mesh.get('visible'), bool):
                raise ValueError('Visibility of a face mesh is not given.')
            if not all(isinstance(name, str) for name in meta.get('shapes', [])):
                raise ValueError('Invalid face expression name.')
        for mat in sample['materials']:
            if mat is None:
                continue
            if not isinstance(mat, dict):
                raise ValueError('Invalid face material.')
            for value in mat.get('floats', {}).values():
                _numbers([value], 1, 'material property')
            for color in mat.get('colors', {}).values():
                _numbers(color, 4, 'material colour')
            for texture in mat.get('textures', {}).values():
                _numbers(texture.get('offset'), 2, 'UV offset')
                _numbers(texture.get('scale'), 2, 'UV scale')
    if data.get('timingMode') == 'deterministicTimeline30fps':
        if frames != list(range(frames[-1]+1)):
            raise ValueError('The face capture has incomplete frames.')
        for index, sample in enumerate(samples):
            time = sample.get('time')
            if not isinstance(time, (int, float)) or not math.isfinite(time):
                raise ValueError('The face capture has an invalid time.')
            expected = frames[index]/30.0
            tolerance = 1.0/30.0+1e-4 if index == len(samples)-1 else 1e-4
            if abs(time-expected) > tolerance or index and time < samples[index-1]['time']:
                raise ValueError('The face capture is not synchronised to 30 fps.')
    data['_frames'] = frames
    data['_path'] = str(path)
    data['_report'] = {}
    data['_singular_paths'] = singular_paths
    source_path = Path(rig.get('kkbridge_source_json', ''))
    if not source_path.is_file():
        if bones:
            raise ValueError('The character\'s KK_EditBoneInfo.json is needed to calibrate its face bones.')
        data['_rest'] = {}
    else:
        rows = json.loads(source_path.read_text(encoding='utf-8-sig'))
        data['_rest'] = {row['boneName']: row for row in rows}
        # Parse all needed rest matrices now; frame zero is explicitly not rest.
        for meta in bones:
            for name in (meta['name'], meta['parent']):
                if name in data['_rest']:
                    _matrix(data['_rest'][name]['worldTransform'])
                else:
                    _report(data, 'unsupportedBones', name + ': no reference of the character')
        material_path = source_path.with_name('KK_MaterialData.json')
        data['_material_rest'] = json.loads(material_path.read_text(encoding='utf-8-sig')) if material_path.is_file() else []
    return data


def morph_code(name):
    """ASCII hashes remain byte-identical to older VMD transports."""
    value = 2166136261
    for byte in name.encode('utf8'):
        value = ((value ^ byte) * 16777619) & 0xffffffff
    return f'KKF{value:08X}'


def native_morphs(data, morphs):
    """Return all captured mesh channels merged with the VMD dictionary.

    Invisible reference renderers cannot override a visible animated renderer.
    A global PMX channel cannot represent two different simultaneously visible
    values, so conflicting duplicates fail explicitly rather than selecting one
    arbitrarily. The input VMD dictionary is not mutated on success or failure.
    """
    channels, transports = {}, {}
    for mesh_index, meta in enumerate(data['meshes']):
        for shape_index, name in enumerate(meta['shapes']):
            channel = morph_code(name)
            if channel in transports and transports[channel] != name:
                _report(data, 'unsupportedMorphs', name + ': identifier collision with ' + transports[channel])
                raise ValueError('Two face expressions have the same transport identifier.')
            transports[channel] = name
            channels.setdefault(name, []).append((mesh_index, shape_index))
    tracks = {name: {} for name in channels}
    for sample in data['samples']:
        frame = sample['frame']
        for name, occurrences in channels.items():
            active = [(float(sample['meshes'][mesh]['weights'][shape]), mesh)
                      for mesh, shape in occurrences if sample['meshes'][mesh]['visible']]
            if active:
                value = active[0][0]
                tolerance = 1e-6*max(1.0, abs(value))
                if any(abs(other-value) > tolerance for other, _ in active[1:]):
                    renderers = ', '.join(data['meshes'][mesh]['path'] for _, mesh in active)
                    message = name + ': different values on visible meshes, frame ' + str(frame) + ' (' + renderers + ')'
                    _report(data, 'unsupportedMorphs', message)
                    raise ValueError('The expression ' + name + ' has incompatible values on two visible meshes. Cancelled to avoid a wrong face.')
            else:
                value = 0.0
            tracks[name][frame] = value
    result = {name: dict(track) for name, track in morphs.items()}
    for name, track in tracks.items():
        result[morph_code(name)] = track
    if tracks:
        result['KKFACE1'] = {data['samples'][0]['frame']: 1.0,
                             data['samples'][-1]['frame']: 1.0}
    data['_report']['nativeMeshMorphs'] = len(tracks)
    data['_report']['nativeMeshMorphNames'] = sorted(tracks)
    return result


def _sample_bone(data, index, frame):
    frames = data['_frames']
    right = bisect.bisect_right(frames, frame)
    if right == 0:
        return data['samples'][0]['bones'][index]
    if right == len(frames) or frame == frames[right-1]:
        return data['samples'][right-1]['bones'][index]
    left = right-1
    a, b = data['samples'][left]['bones'][index], data['samples'][right]['bones'][index]
    factor = (frame-frames[left])/(frames[right]-frames[left])
    qa = Quaternion((a['rotation'][3], *a['rotation'][:3])).normalized()
    qb = Quaternion((b['rotation'][3], *b['rotation'][:3])).normalized()
    qb.make_compatible(qa)
    q = qa.slerp(qb, factor)
    return {'position': list(Vector(a['position']).lerp(Vector(b['position']), factor)),
            'rotation': [q.x, q.y, q.z, q.w],
            'scale': list(Vector(a['scale']).lerp(Vector(b['scale']), factor))}


def bone_frames(rig, data, end):
    """Return neutral-calibrated local TRS curves, without mutating the rig.

    Destination bone axes need not match Unity axes. Full rest-world calibration
    also preserves different source parent scales and destination rest rotations.
    """
    rest = data['_rest']
    metadata = {meta['path']: (i, meta) for i, meta in enumerate(data['bones'])}
    rest_world = {name: _matrix(value['worldTransform']) for name, value in rest.items()}
    rest_inverse = {}
    for name, matrix in rest_world.items():
        try:
            rest_inverse[name] = matrix.inverted()
        except ValueError:
            pass
    # Validate the whole captured ancestry, including helpers absent from the
    # character's original export. A missing grandparent must not abort every
    # facial channel after the remaining curves have already been prepared.
    ancestry = {}
    checking = set()

    def missing_parent(path):
        if path in ancestry:
            return ancestry[path]
        if path in checking:
            raise ValueError('The hierarchy of the face capture has a cycle.')
        checking.add(path)
        _, meta = metadata[path]
        if meta['name'] in rest_world and meta['name'] not in rest_inverse:
            missing = meta['name'] + ' (reference with zero scale)'
        elif path in data.get('_singular_paths', ()):
            missing = meta['name'] + ' (zero scale)'
        elif meta['parentPath'] in metadata:
            missing = missing_parent(meta['parentPath'])
        else:
            missing = None if meta['parent'] in rest_inverse else meta['parent']
        checking.remove(path)
        ancestry[path] = missing
        return missing

    targets = []
    for index, meta in enumerate(data['bones']):
        name = meta['name']
        if not is_facial_bone(name):
            continue
        if name not in rig.data.bones:
            _report(data, 'unsupportedBones', name + ': does not exist in the armature')
        elif name not in rest_world:
            _report(data, 'unsupportedBones', name + ': the reference of the character is missing')
        elif missing_parent(meta['path']) is not None:
            _report(data, 'unsupportedBones', name + ': branch skipped; reference missing or not invertible: ' + missing_parent(meta['path']))
        else:
            targets.append((index, meta))
    result = {meta['name']: {'location': [], 'rotation_quaternion': [], 'scale': []} for _, meta in targets}
    shears = set()
    for frame in range(end+1):
        source_world, visiting = {}, set()

        def world(path):
            if path in source_world:
                return source_world[path]
            if path in visiting:
                raise ValueError('The hierarchy of the face capture has a cycle.')
            visiting.add(path)
            index, meta = metadata[path]
            parent_path = meta['parentPath']
            if parent_path in metadata:
                parent_world = world(parent_path)
            elif meta['parent'] in rest_world:
                parent_world = rest_world[meta['parent']]
            else:
                visiting.remove(path)
                raise ValueError('The face reference is missing for the parent: ' + meta['parent'])
            value = parent_world @ S @ _trs(_sample_bone(data, index, frame)) @ SI
            visiting.remove(path); source_world[path] = value
            return value

        desired = {}
        for _, meta in targets:
            name = meta['name']
            desired[name] = world(meta['path']) @ rest_inverse[name] @ rig.data.bones[name].matrix_local
        for _, meta in targets:
            name = meta['name']; bone = rig.data.bones[name]
            parent_rest = bone.parent.matrix_local if bone.parent else Matrix.Identity(4)
            parent_pose = desired.get(bone.parent.name, parent_rest) if bone.parent else parent_rest
            local_rest = parent_rest.inverted() @ bone.matrix_local
            basis = local_rest.inverted() @ parent_pose.inverted() @ desired[name]
            location, rotation, scale = basis.decompose()
            rebuilt = Matrix.LocRotScale(location, rotation, scale)
            if max(abs(basis[i][j]-rebuilt[i][j]) for i in range(4) for j in range(4)) > 2e-4:
                shears.add(name)
            previous = result[name]['rotation_quaternion']
            if previous:
                rotation.make_compatible(Quaternion(previous[-1]))
            result[name]['location'].append(tuple(location))
            result[name]['rotation_quaternion'].append(tuple(rotation))
            result[name]['scale'].append(tuple(scale))
    for name in shears:
        _report(data, 'approximatedBones', name + ': deformation with shear that cannot be represented as TRS')
    return result


def apply_bones(rig, data, curve_writer, end):
    """Append facial curves to the caller's existing bone action.

    curve_writer(data_path, component_index, dense_values) is the importer's
    existing curve writer; this function never creates/replaces bone actions.
    """
    curves = bone_frames(rig, data, end)
    for name, channels in curves.items():
        bone = rig.pose.bones[name]
        bone.rotation_mode = 'QUATERNION'
        for channel, samples in channels.items():
            for component in range(len(samples[0])):
                curve_writer(bone.path_from_id(channel), component, [sample[component] for sample in samples])
    data['_report']['animatedBones'] = len(curves)
    return len(curves)


def _meshes(rig):
    return [obj for obj in bpy.data.objects if obj.type == 'MESH'
            and any(mod.type == 'ARMATURE' and mod.object == rig for mod in obj.modifiers)]


def snapshot_materials(rig):
    return {'slots': [(obj, [slot.material for slot in obj.material_slots]) for obj in _meshes(rig)],
            'created': []}


def rollback_materials(snapshot):
    for obj, materials in snapshot['slots']:
        if obj.name in bpy.data.objects:
            for slot, material in zip(obj.material_slots, materials):
                slot.material = material
    for material in snapshot['created']:
        if material.users == 0:
            bpy.data.materials.remove(material)


def _source_material_id(name):
    # Unity can clone the same material repeatedly, appending more than one suffix.
    while True:
        for suffix in (' (Instance)', ' (Clone)'):
            if name.endswith(suffix):
                name = name[:-len(suffix)]
                break
        else:
            return name


def _material_id_candidates(meta):
    name = _source_material_id(meta['name'])
    # KKBP names materials shared between different renderers by appending the
    # source renderer, while Unity may expose just the shared material name.
    return {name, name + '_' + meta['renderer']}


def _texture_baseline(data, name, prop):
    name = _source_material_id(name)
    for mat in data.get('_material_rest', []):
        if mat.get('MaterialName') != name:
            continue
        for item in mat.get('ShaderPropNames', []):
            parts = item.split()
            if len(parts) == 3 and parts[0] == prop + '_ST' and parts[1] == 'Texture_ST':
                values = mat['ShaderPropTextureValues'][int(parts[2])]
                return [values['x'], values['y']], [values['z'], values['w']]
    return None


def _set_linear(action, slot):
    if not action or not slot:
        return
    for layer in action.layers:
        for strip in layer.strips:
            bag = strip.channelbag(slot)
            if bag:
                for curve in bag.fcurves:
                    for point in curve.keyframe_points:
                        point.interpolation = 'LINEAR'


def _material_rows(data, index):
    return [(sample['frame'], sample['materials'][index]) for sample in data['samples']
            if sample['materials'][index] is not None]


def _varies(values):
    return bool(values) and any(value != values[0] for value in values[1:])


def apply_materials(rig, data, snapshot=None):
    """Animate calibrated iris UVs on own material copies, and report gaps.

    Only the coordinates of KKBP's iris picture are changed. Arbitrary Unity shader values
    cannot be guessed safely; changing unsupported channels is reported.
    """
    from . import character_face
    snapshot = snapshot or snapshot_materials(rig)
    mesh_slots = [(obj, slot) for obj in _meshes(rig) for slot in obj.material_slots if slot.material]
    used, animated = set(), 0
    for index, meta in enumerate(data['materials']):
        rows = _material_rows(data, index)
        if not rows:
            continue
        source_name = _source_material_id(meta['name'])
        source_ids = _material_id_candidates(meta)
        exact_renderer_id = source_name + '_' + meta['renderer']
        candidates = [(obj, slot) for obj, slot in mesh_slots
                      if _source_material_id(str(slot.material.get('id', ''))) == exact_renderer_id]
        if not candidates:
            ambiguous = sum(_source_material_id(other['name']) == source_name for other in data['materials']) > 1
            candidates = [(obj, slot) for obj, slot in mesh_slots
                          if _source_material_id(str(slot.material.get('id', ''))) == source_name]
            if ambiguous:
                candidates = []
        # Source material identity is stable across Blender numeric suffixes.
        if not candidates:
            _report(data, 'unsupportedMaterials', source_name + ': no equivalent material')
            continue
        textures = [(frame, row.get('textures', {}).get('_MainTex')) for frame, row in rows]
        textures = [(frame, tex) for frame, tex in textures if tex is not None]
        main_varies = _varies([(tex['offset'], tex['scale']) for _, tex in textures])
        baseline = next((value for name in [exact_renderer_id, source_name]
                         if (value := _texture_baseline(data, name, '_MainTex')) is not None), None)
        supported = meta.get('role') == 'iris' and textures and baseline is not None
        if supported:
            base_offset, base_scale = baseline
            if min(abs(v) for v in base_scale) < 1e-8:
                supported = False
        for obj, slot in candidates:
            key = (obj.as_pointer(), slot.as_pointer())
            if key in used:
                continue
            used.add(key)
            original = slot.material
            if not original.use_nodes or not original.node_tree:
                continue
            material = original.copy()
            material.name = original.name + ' - KKBridge facial'
            material['kkbridge_face_owner'] = rig.name
            slot.material = material; snapshot['created'].append(material)
            tree = material.node_tree
            # KKBP expressions are driven from the imported original body. The
            # prepared mesh has independent keys, so keep drivers on that mesh.
            if tree.animation_data:
                for driver in tree.animation_data.drivers:
                    for variable in driver.driver.variables:
                        for target in variable.targets:
                            if target.id_type == 'KEY' and target.id and obj.data.shape_keys:
                                try:
                                    obj.data.shape_keys.path_resolve(target.data_path)
                                except (ValueError, KeyError):
                                    continue
                                target.id = obj.data.shape_keys
            mapping = character_face.gaze_mapping(tree) if supported else None
            if supported and mapping is None:
                _report(data, 'unsupportedMaterials', source_name + ': no picture of the iris to move')
            elif supported and any(abs(v) > 1e-6 for v in mapping.inputs['Rotation'].default_value):
                _report(data, 'unsupportedMaterials', source_name + ': rotated base UVs')
            elif supported:
                # T_base(D(u)) = T_sample(u). Exported iris images/UVs already
                # include their static T_base, so apply its inverse explicitly.
                if tree.animation_data and tree.animation_data.action:
                    tree.animation_data.action = tree.animation_data.action.copy()
                base_mapping = material.get('kkbridge_face_uv_base')
                if base_mapping:
                    base_mapping = json.loads(base_mapping)
                    base_location, base_mapping_scale = base_mapping['location'], base_mapping['scale']
                else:
                    base_location = tuple(mapping.inputs['Location'].default_value)
                    base_mapping_scale = tuple(mapping.inputs['Scale'].default_value)
                    material['kkbridge_face_uv_base'] = json.dumps({'location': base_location, 'scale': base_mapping_scale})
                for frame, texture in textures:
                    location, scale = list(base_location), list(base_mapping_scale)
                    for axis in range(2):
                        scale[axis] = base_mapping_scale[axis]*texture['scale'][axis]/base_scale[axis]
                        location[axis] = base_location[axis] + base_mapping_scale[axis]*(texture['offset'][axis]-base_offset[axis])/base_scale[axis]
                    mapping.inputs['Location'].default_value = location
                    mapping.inputs['Scale'].default_value = scale
                    mapping.inputs['Location'].keyframe_insert('default_value', frame=frame)
                    mapping.inputs['Scale'].keyframe_insert('default_value', frame=frame)
                _set_linear(tree.animation_data.action, tree.animation_data.action_slot)
                animated += 1
            if meta.get('role') == 'iris' and any(data.get('_eye_drawings') or ()):
                character_face.animate_kkbp(tree, data, data['_eye_drawings'])
            if not supported and main_varies:
                _report(data, 'unsupportedMaterials', source_name + ': animated UVs without iris calibration')
        for category in ('floats', 'colors'):
            properties = set().union(*(row.get(category, {}).keys() for _, row in rows))
            for prop in properties:
                if _varies([row.get(category, {}).get(prop) for _, row in rows]):
                    _report(data, 'unsupportedMaterials', source_name + ': ' + prop)
        for prop in set().union(*(row.get('textures', {}).keys() for _, row in rows)):
            vals = [row.get('textures', {}).get(prop) for _, row in rows]
            if prop != '_MainTex' and _varies(vals):
                _report(data, 'unsupportedMaterials', source_name + ': ' + prop)
            if prop == '_MainTex' and _varies([v.get('texture') if v else None for v in vals]):
                _report(data, 'unsupportedMaterials', source_name + ': texture change')
        if _varies([row.get('visible') for _, row in rows]):
            _report(data, 'unsupportedMaterials', source_name + ': visibility per material')
    data['_report']['animatedIrisMaterials'] = animated
    for prop in ('hohoAkaRate', 'tearsLv', 'hideEyesHighlight', 'tongueState'):
        if _varies([sample.get('status', {}).get(prop) for sample in data['samples']]):
            _report(data, 'unsupportedMaterials', 'face state: ' + prop)
    return snapshot


def report(data):
    return dict(data.get('_report', {}))
