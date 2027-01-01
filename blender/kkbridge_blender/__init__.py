bl_info = {
    'name': 'KKBridge: import corrected animation',
    'author': 'Codex',
    'version': (0, 30, 0),
    'blender': (5, 2, 0),
    'location': '3D View > N > KKBridge',
    'description': 'Imports body motion and original face channels with VMD and a KKBridge capture.',
    'category': 'Import-Export',
}

import ast
import bisect
import importlib
import json
import math
from pathlib import Path
import struct
import sys

import bpy
from bpy_extras.io_utils import ImportHelper
from mathutils import Matrix, Quaternion, Vector

AXES = Matrix(((-1, 0, 0), (0, 0, -1), (0, 1, 0)))
SWAP = Matrix(((-1, 0, 0), (0, 0, 1), (0, 1, 0)))
MAP = json.loads(Path(__file__).with_name('bridge_map.json').read_text(encoding='utf8'))
MARKER = 'kkbridge_corrected_rig'

for _module in ('raw_face', 'face_companion', 'face_aux'):
    if __name__ + '.' + _module in sys.modules:
        importlib.reload(sys.modules[__name__ + '.' + _module])
if __name__ + '.native_face' in sys.modules:
    importlib.reload(sys.modules[__name__ + '.native_face'])
if __name__ + '.facial' in sys.modules:
    importlib.reload(sys.modules[__name__ + '.facial'])
from .facial import TARGETS as FACIAL_TARGETS, targets_for, frames_for


def get_rig(context):
    obj = context.view_layer.objects.active
    if obj and obj.type == 'ARMATURE':
        return obj
    if obj:
        for mod in obj.modifiers:
            if mod.type == 'ARMATURE' and mod.object:
                return mod.object
    rigs = [o for o in context.scene.objects if o.type == 'ARMATURE' and o.get(MARKER)]
    return rigs[0] if len(rigs) == 1 else None


def related_meshes(scene, rig):
    return [o for o in scene.objects if o.type == 'MESH'
            and any(m.type == 'ARMATURE' and m.object == rig for m in o.modifiers)]


def read_vmd(filepath):
    data = Path(filepath).read_bytes()
    if len(data) < 54 or not data.startswith(b'Vocaloid Motion Data'):
        raise ValueError('The file does not have a valid VMD header.')
    offset = 50

    def count(size):
        nonlocal offset
        if offset + 4 > len(data):
            raise ValueError('The VMD is incomplete.')
        n = struct.unpack_from('<I', data, offset)[0]
        offset += 4
        if n > (len(data) - offset) // size:
            raise ValueError('The VMD has incomplete data.')
        return n

    bones, morphs = {}, {}
    for _ in range(count(111)):
        name = data[offset:offset + 15].split(b'\0')[0].decode('cp932')
        frame, *values = struct.unpack_from('<I7f', data, offset + 15)
        if not all(math.isfinite(x) for x in values) or sum(x*x for x in values[3:]) < 1e-10:
            raise ValueError('The VMD has an invalid transform.')
        bones.setdefault(name, {}).setdefault(frame, []).append((values[:3], values[3:]))
        offset += 111
    for _ in range(count(23)):
        name = data[offset:offset + 15].split(b'\0')[0].decode('cp932')
        frame, value = struct.unpack_from('<If', data, offset + 15)
        if not math.isfinite(value):
            raise ValueError('The VMD has an invalid expression.')
        morphs.setdefault(name, {})[frame] = value
        offset += 23
    if not bones:
        raise ValueError('This VMD has no character motion.')
    end = max(f for track in (*bones.values(), *morphs.values()) for f in track)
    if end > 100000:
        raise ValueError('The VMD goes over this version\'s limit of 100000 frames.')
    return bones, morphs, end


def quaternion(values):
    x, y, z, w = values
    return Quaternion((w, x, y, z)).normalized()


def unity_euler(x, y, z):
    return (Quaternion((0, 1, 0), math.radians(y))
            @ Quaternion((1, 0, 0), math.radians(x))
            @ Quaternion((0, 0, 1), math.radians(z)))


def reverse_rotation(entry, values):
    q = quaternion(values)
    coordinate = quaternion(entry['coordinate'])
    q = quaternion(entry['rest']).inverted() @ (coordinate.inverted() @ q @ coordinate)
    tag = entry['branch']
    angles = {
        0xc17: (0, 90, 90), 0xbf7: (0, 90, 90),
        0xcb9: (0, -90, 90), 0xc78: (0, -90, 90),
        0xbb6: (0, 0, -90), 0xc37: (0, 0, 90),
        0xcf7: (90, 0, 0), 0xd14: (90, 0, 0),
    }.get(tag)
    if angles:
        pre = unity_euler(*angles)
        q = pre.inverted() @ q @ pre
    signs = {
        0xad9: (1, -1, -1), 0xb90: (1, -1, -1),
        0xcb9: (-1, 1, -1), 0xbb6: (-1, 1, -1),
        0xc37: (-1, 1, -1), 0xc78: (-1, -1, 1),
        0xd14: (-1, -1, 1),
    }.get(tag)
    if signs:
        q = Quaternion((q.w, q.x * signs[0], q.y * signs[1], q.z * signs[2]))
    return q.normalized()


# Generic MMD VMDs (any MMD dance, or our own conversions) store each bone's
# rotation relative to the MMD model's rest pose, in the model's global axes:
# world(bone) = world(parent) @ local(bone). MMD is Y-up and left-handed with
# the model facing -Z; swapping Y and Z gives Blender's Z-up with the model
# facing -Y, like KKBP characters. MMD models rest in an A-pose, so the arms
# of the T-posed Koikatsu rig are first lowered to that angle.
MMD_SWAP = Matrix(((1, 0, 0), (0, 0, 1), (0, 1, 0)))
MMD_ARM_DEGREES = 35.0
# MMD bones that sit between two mapped bones; their turn goes into the child.
MMD_INSERTS = {'上半身': ('グルーブ', '腰'), '下半身': ('グルーブ', '腰'),
               '左ひじ': ('左腕捩',), '右ひじ': ('右腕捩',), '左手首': ('左手捩',), '右手首': ('右手捩',)}
ARM_PARTS = ('腕', 'ひじ', '手首', '指')


def vmd_model_name(filepath):
    with open(filepath, 'rb') as handle:
        head = handle.read(50)
    return head[30:50].split(b'\0')[0].decode('cp932', errors='replace')


def is_kkbridge_vmd(filepath, morphs):
    """KKBridge exports name their model KoikatsuModel and carry KKCHARID/KKFACE1."""
    return 'KKCHARID' in morphs or 'KKFACE1' in morphs or vmd_model_name(filepath) == 'KoikatsuModel'


def mmd_rotation(values):
    return (MMD_SWAP @ quaternion(values).to_matrix() @ MMD_SWAP).to_quaternion()


def mmd_offset(values):
    return MMD_SWAP @ Vector(values) * .08


def mmd_arm_alignment(rig, degrees=MMD_ARM_DEGREES):
    """Per side: the turn that lowers the rig's rest arm to MMD's A-pose."""
    bones, result = rig.data.bones, {}
    angle = math.radians(degrees)
    for side, jp in (('L', '左'), ('R', '右')):
        arm, elbow = bones.get('cf_d_arm01_' + side), bones.get('cf_j_forearm01_' + side)
        if arm is None or elbow is None or (elbow.head_local - arm.head_local).length < 1e-6:
            continue
        direction = (elbow.head_local - arm.head_local).normalized()
        sign = 1.0 if direction.x >= 0 else -1.0
        result[jp] = direction.rotation_difference(Vector((sign * math.cos(angle), 0, -math.sin(angle))))
    return result


def mmd_frame(frame, ordered, tracks, times, rest_b, align):
    """One frame of a generic MMD VMD: armature-space rotation of each mapped
    bone, the center offset and the root offset (metres, Blender axes)."""
    def turn(name):
        if name not in tracks:
            return Quaternion()
        return mmd_rotation(sample(tracks[name], times[name], frame)[0][1])

    def offset(name):
        if name not in tracks:
            return Vector()
        return mmd_offset(sample(tracks[name], times[name], frame)[0][0])

    world, targets = {}, {}
    for entry in ordered:
        jp, name = entry['jp'], entry['kk']
        if '目' in jp:
            continue
        q = world.get(entry['parent'], Quaternion()) if entry['parent'] else Quaternion()
        for extra in MMD_INSERTS.get(jp, ()):
            q = q @ turn(extra)
        q = q @ turn(jp)
        world[jp] = q
        if name in rest_b:
            lowered = align.get(jp[:1]) if any(part in jp for part in ARM_PARTS) else None
            targets[name] = (q @ lowered if lowered is not None else q) @ rest_b[name]
    return targets, offset('センター') + offset('グルーブ'), offset('全ての親')


def anchor_rotation(anchor):
    """Root-relative Unity rotation of a capture anchor, or None if unusable."""
    if not isinstance(anchor, dict):
        return None
    values = anchor.get('rotation')
    if (not isinstance(values, list) or len(values) != 4
            or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in values)
            or sum(v*v for v in values) < 1e-10):
        return None
    return quaternion(values)


def ordered_mapping():
    by_name, ordered = {e['jp']: e for e in MAP}, []

    def add(entry):
        if entry in ordered:
            return
        if entry['parent']:
            add(by_name[entry['parent']])
        ordered.append(entry)

    for entry in MAP:
        add(entry)
    return ordered, by_name


def sample(track, times, frame):
    if frame in track:
        return track[frame]
    index = bisect.bisect_left(times, frame)
    if index == 0:
        return track[times[0]]
    if index == len(times):
        return track[times[-1]]
    lo, hi = times[index-1], times[index]
    factor = (frame-lo) / (hi-lo)
    results = []
    for pos, rot in track[lo]:
        q = quaternion(rot)
        pos2, rot2 = max(track[hi], key=lambda k: abs(q.dot(quaternion(k[1]))))
        q2 = quaternion(rot2)
        q2.make_compatible(q)
        blended = q.slerp(q2, factor)
        results.append((list(Vector(pos).lerp(Vector(pos2), factor)),
                        [blended.x, blended.y, blended.z, blended.w]))
    return results


def aliases_from_kkbp():
    try:
        arm = importlib.import_module('bl_ext.user_default.kkbp.importing.modifyarmature')
        commons = importlib.import_module('bl_ext.user_default.kkbp.extras.rigifyscripts.commons')
    except ImportError as error:
        raise ValueError('To prepare a Rigify character, enable KKBP in Blender.') from error
    aliases = {v: k for k, v in arm.modify_armature.bone_rename_dict.items()}
    aliases['DEF-root renamed'] = 'root'
    source = Path(commons.__file__).with_name('rigify_before.py').read_text(encoding='utf8')
    for node in ast.walk(ast.parse(source)):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == 'renameAllVertexGroups' and len(node.args) == 2
                and all(isinstance(a, ast.Attribute) for a in node.args)):
            old, new = [getattr(commons, a.attr) for a in node.args]
            aliases[new] = aliases.get(old, old)
    # Rigify creates metacarpal controls absent from the original Koikatsu rig.
    # The VMD skeleton keeps these neutral palm weights on the native hand.
    for side in ('L', 'R'):
        for finger in ('Index', 'Middle', 'Ring', 'Little'):
            name = f'{finger}FingerPalm_{side}'
            aliases[name] = f'cf_j_hand_{side}'
            aliases['DEF-' + name] = f'cf_j_hand_{side}'
    return aliases


def add_accessory_aliases(aliases, original_names):
    # KKBP renames accessories that collide with its control names (e.g. Head).
    # Keep the main Head -> cf_j_head alias and restore the renamed accessory.
    for name in original_names:
        aliases.setdefault(name + ' renamed', name)
        aliases.setdefault('DEF-' + name + ' renamed', name)
    return aliases


def prepare_character(context, original, json_path, tidy_bones=True):
    if context.mode != 'OBJECT':
        raise ValueError('Switch to Object Mode before preparing the character.')
    meshes = [o for o in related_meshes(context.scene, original) if o.name in context.view_layer.objects]
    if not meshes:
        raise ValueError('The selected armature has no meshes linked to it.')
    folder = Path(json_path).parent
    raw = {d['boneName']: d for d in json.loads(Path(json_path).read_text(encoding='utf8'))}
    if not raw or 'cf_j_hips' not in raw:
        raise ValueError('Select the KK_EditBoneInfo.json file of the character.')
    try:
        pmx = importlib.import_module('bl_ext.blender_org.mmd_tools.core.pmx')
    except ImportError as error:
        raise ValueError('Enable MMD Tools to prepare the character.') from error
    model = pmx.load(str(folder / 'model.pmx'))
    main_names = {b.name for b in model.bones}
    definitions = {b.name: (b, model.bones[b.parent].name if 0 <= b.parent < len(model.bones) else None)
                   for b in model.bones}
    for path in sorted(folder.glob('Outfit */model.pmx')):
        outfit = pmx.load(str(path))
        for b in outfit.bones:
            definitions.setdefault(b.name, (b, outfit.bones[b.parent].name
                                             if 0 <= b.parent < len(outfit.bones) else None))
    aliases = add_accessory_aliases(aliases_from_kkbp(), definitions)
    collection = bpy.data.collections.new(original.name + ' - KKBridge')
    context.scene.collection.children.link(collection)
    armature = bpy.data.armatures.new(original.name + ' - huesos originales')
    rig = bpy.data.objects.new(original.name + ' - KKBridge animation', armature)
    collection.objects.link(rig)
    created = [rig]
    try:
        rig.matrix_world = original.matrix_world.copy()
        for o in context.selected_objects:
            o.select_set(False)
        rig.select_set(True)
        context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode='EDIT')
        rest = {}
        for name, (definition, parent) in definitions.items():
            bone = armature.edit_bones.new(name)
            # Match MMD Tools' XZY positions for the base skeleton and the validated outfit extension.
            z = definition.location[2] if name in main_names else -definition.location[2]
            bone.head = Vector((definition.location[0], z, definition.location[1]))
            bone.tail = bone.head + Vector((0, 0, .035))
            if name in raw:
                values = raw[name]['worldTransform']
                matrix = Matrix([values[i:i+4] for i in range(0, 16, 4)]).to_3x3()
                q = (SWAP @ matrix @ SWAP).to_quaternion().normalized()
                rest[name] = list(q)
                converted = (AXES @ q.to_matrix() @ AXES.transposed()).to_4x4()
                converted.translation = bone.head.copy()
                bone.matrix = converted
                bone.length = .035
        for name, (definition, parent) in definitions.items():
            if parent and parent != name:
                armature.edit_bones[name].parent = armature.edit_bones.get(parent)
        for side in ['L', 'R']:
            for finger in ['Index', 'Middle', 'Ring', 'Little']:
                bone = armature.edit_bones.new(f'DEF-{finger}FingerPalm_{side}')
                parent = armature.edit_bones.get('cf_j_hand_' + side)
                if not parent:
                    raise ValueError('A main bone of the hand is missing in the PMX.')
                bone.matrix = parent.matrix.copy()
                bone.length = .025
                bone.parent = parent
        bpy.ops.object.mode_set(mode='OBJECT')
        for source in meshes:
            obj = source.copy()
            obj.data = source.data.copy()
            collection.objects.link(obj)
            created.append(obj)
            # Numeric Blender suffixes are not a reliable source identity.
            obj['kkbridge_face_aux_source'] = source.name
            obj['kkbridge_face_aux_owner'] = rig.name
            context.view_layer.update()
            matrix = source.matrix_world.copy()
            obj.parent = rig
            obj.matrix_world = matrix
            obj.animation_data_clear()
            if obj.data.shape_keys:
                obj.data.shape_keys.animation_data_clear()
                for key in obj.data.shape_keys.key_blocks:
                    key.value = 0
            for group in list(obj.vertex_groups):
                stripped = group.name.removeprefix('DEF-')
                original_name = aliases.get(group.name, aliases.get(stripped, stripped))
                if original_name in armature.bones:
                    existing = obj.vertex_groups.get(original_name)
                    if existing not in (None, group):
                        # Many Rigify palm groups map to one native hand group.
                        # Preserve their combined influence instead of discarding weights.
                        source_index, target_index = group.index, existing.index
                        additions = []
                        for vertex in obj.data.vertices:
                            weights = {item.group: item.weight for item in vertex.groups}
                            weight = weights.get(source_index, 0.0)
                            if weight > 0:
                                additions.append((vertex.index, min(1.0, weight + weights.get(target_index, 0.0))))
                        for index, weight in additions:
                            existing.add([index], weight, 'REPLACE')
                        obj.vertex_groups.remove(group)
                    else:
                        group.name = original_name
            for mod in list(obj.modifiers):
                if mod.type == 'ARMATURE':
                    mod.object = rig
                elif mod.type == 'UV_WARP':
                    obj.modifiers.remove(mod)
            ignored = {'mmd_edge_scale', 'mmd_vertex_order', 'Body without Tears', 'Body without Gag eyes'}
            missing = {g.index: g.name for g in obj.vertex_groups if g.name not in armature.bones and g.name not in ignored}
            weighted = sorted({missing[g.group] for v in obj.data.vertices for g in v.groups
                               if g.group in missing and g.weight > .01})
            if weighted:
                raise ValueError('This model needs other equivalences: ' + ', '.join(weighted[:5]))
            if source.name.startswith(('Tears', 'Gag Eyes', 'Rigged tongue', 'Tongue (rigged)')):
                obj.hide_render = True
                obj.hide_set(True)
        rig[MARKER] = True
        rig['kkbridge_rest_rotations'] = json.dumps(rest)
        scale = raw['cf_j_hips']['worldScale']
        rig['kkbridge_hips_scale'] = [scale[2], scale[1]]
        rig['kkbridge_source_json'] = str(json_path)
        rig['kkbridge_profile'] = 'KKBridge 0.0.6 / KKBP 5.06'
        # Hide only the source character after successful preparation; keep it recoverable.
        rig['kkbridge_original_visibility'] = json.dumps({o.name: [o.hide_get(), o.hide_render] for o in [original]+meshes})
        for obj in [original] + meshes:
            obj.hide_set(True)
            obj.hide_render = True
        for obj in context.selected_objects:
            obj.select_set(False)
        rig.hide_set(False)
        rig.select_set(True)
        context.view_layer.objects.active = rig
        # Keep only the bones that move something and draw them like an MMD model.
        vmd_skeleton.tidy(context, rig, aliases=aliases, source=original, remove=tidy_bones)
        return rig
    except Exception:
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for obj in created:
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.collections.remove(collection)
        if armature.users == 0:
            bpy.data.armatures.remove(armature)
        context.view_layer.objects.active = original
        original.select_set(True)
        raise


def recover_center_position(position, rotation, scale_y, scale_z):
    # Exact inverse of VmdBoneProcessor's MMD center/pivot compensation.
    p = Vector((-position[0], position[1], -position[2])) * .08
    height, depth = 1.1435 * scale_y, .055 * scale_z
    pivot = Vector((0, .64 - height, -depth))
    return p + Vector((0, height, depth)) - (rotation @ pivot - pivot)


def hips_scale(rig):
    if 'kkbridge_hips_scale' in rig:
        return tuple(rig['kkbridge_hips_scale'])
    path = Path(rig.get('kkbridge_source_json', ''))
    if path.is_file():
        raw = json.loads(path.read_text(encoding='utf8'))
        hips = next((b for b in raw if b.get('boneName') == 'cf_j_hips'), None)
        if hips and 'worldScale' in hips:
            scale = hips['worldScale']
            return scale[2], scale[1]
    # Older projects without their source JSON retain their height as a fallback.
    height = (rig.data.bones['cf_j_hips'].head_local
              - rig.data.bones['cf_n_height'].head_local).z / 1.1435
    return height, height


def import_motion(context, rig, filepath, use_scene_position=True, use_capture=True):
    if not rig or not rig.get(MARKER):
        raise ValueError('First prepare the character with button 1.')
    tracks, morphs, end = read_vmd(filepath)
    from . import face_companion
    companion = face_companion.load(filepath, rig)
    if companion is None and 'KKCHARID' in morphs:
        raise ValueError('The .kkface.json file of this export is missing. Keep it next to its VMD.')
    if companion is not None:
        identity = morphs.get('KKCHARID', {})
        if not identity or any(abs(value-companion['characterId']) > 0.1 for value in identity.values()):
            raise ValueError('The VMD and its face capture are from different exports. Export them together again.')
        if companion['_frames'][-1] != end:
            raise ValueError('The VMD and its face capture have different lengths. Export them together again.')
        morphs = face_companion.native_morphs(companion, morphs)
    rest = {name: Quaternion(values) for name, values in json.loads(rig['kkbridge_rest_rotations']).items()}
    ordered, by_jp = ordered_mapping()
    # EyeTarget has a nonlinear conversion and is intentionally excluded in this version.
    available = [e for e in ordered if e['jp'] not in ('左目', '右目')
                 and e['jp'] in tracks and e['kk'] in rig.pose.bones and e['kk'] in rest]
    if not available:
        raise ValueError('This VMD does not match the compatible KKBridge bones.')
    times = {name: sorted(track) for name, track in tracks.items()}
    rest_b = {b.name: b.matrix_local.to_quaternion() for b in rig.data.bones}
    base_scale_y, base_scale_z = hips_scale(rig)
    scene_scale = float(rig.get('kkbridge_scene_scale', 1.0))
    if not math.isfinite(scene_scale) or scene_scale <= 0:
        raise ValueError('Invalid scene scale on the character.')
    scale_y, scale_z = base_scale_y * scene_scale, base_scale_z * scene_scale
    rest_center = (rig.data.bones['cf_j_hips'].head_local
                   - rig.data.bones['cf_n_height'].head_local)
    rest_center_unity = AXES.transposed() @ rest_center
    skeleton = []

    def visit(bone):
        skeleton.append(bone)
        for child in bone.children:
            visit(child)

    for bone in rig.data.bones:
        if not bone.parent:
            visit(bone)
    generic = not is_kkbridge_vmd(filepath, morphs)
    if generic:
        # Every mapped bone gets keys: unkeyed ones still carry their parent's turn.
        available = [e for e in ordered if '目' not in e['jp'] and e['kk'] in rig.pose.bones]
        align = mmd_arm_alignment(rig)
    rotations = {e['kk']: [] for e in available}
    locations = []
    root_locations = []
    import_root = (use_scene_position and '全ての親' in tracks
                   and 'cf_n_height' in rotations)
    previous = {}
    previous_center_position = None
    reference_rotations = json.loads(rig.get('kkbridge_reference_rotations', '{}'))
    previous_world = {}
    # Exports since Oct 31 carry the game's exact pose of the 55 VMD bones in the
    # .kkface.json. The VMD stores fewer keys and the gaps are filled by slerp,
    # so where the capture exists its rotations replace the decoded ones.
    # Validated against the decode: identical on keyed frames (root-relative).
    capture = {}
    if use_capture and companion is not None and companion.get('bodyCapture'):
        for item in companion['samples']:
            body = item.get('body')
            if isinstance(body, dict) and isinstance(body.get('anchors'), dict):
                capture[item['frame']] = body['anchors']
    exact_frames = 0
    # Compute the complete motion before touching the existing action.
    for frame in range(end + 1):
        if generic:
            targets, center_offset, root_offset = mmd_frame(frame, ordered, tracks, times, rest_b, align)
        else:
            world, targets, selected_positions = {}, {}, {}
            for entry in available:
                name, jp = entry['kk'], entry['jp']
                parent = world.get(entry['parent'], Quaternion())
                samples = sample(tracks[jp], times[jp], frame)
                candidates = [parent @ reverse_rotation(entry, values) for pos, values in samples]
                if len(candidates) == 1:
                    index = 0
                elif '指' in jp or '足先' in jp:
                    parent_name = by_jp[entry['parent']]['kk']
                    expected = parent @ rest.get(parent_name, Quaternion()).inverted() @ rest[name]
                    index = max(range(len(candidates)), key=lambda i: abs(expected.dot(candidates[i])))
                else:
                    index = min(range(len(candidates)), key=lambda i: abs(rest[name].dot(candidates[i])))
                if name == 'cf_j_hips' and len(candidates) > 1:
                    # Equal rotations cannot identify the center track. Keep the first
                    # frame's existing choice, then follow its position through reordered keys.
                    best = abs(rest[name].dot(candidates[index]))
                    tied = [i for i, candidate in enumerate(candidates)
                            if abs(abs(rest[name].dot(candidate)) - best) <= 1e-7]
                    if previous_center_position is not None:
                        index = min(tied, key=lambda i: (Vector(samples[i][0]) - previous_center_position).length_squared)
                    else:
                        index = min(tied, key=lambda i: (
                            recover_center_position(samples[i][0], parent.inverted() @ candidates[i], scale_y, scale_z)
                            - rest_center_unity * scene_scale).length_squared)
                    previous_center_position = Vector(samples[index][0])
                if name in reference_rotations and len(candidates) > 1:
                    ref = previous_world.get(name, Quaternion(reference_rotations[name]))
                    scores = [abs(ref.dot(candidate)) for candidate in candidates]
                    best_ref = max(scores)
                    if scores[index] < best_ref - 1e-7:
                        index = max(range(len(candidates)), key=lambda i: scores[i])
                q = candidates[index]
                if jp == 'センター':
                    # The center position undoes the exporter's pivot with the VMD's own rotation.
                    vmd_center = q
                anchor = capture.get(frame, {}).get(jp) if jp != '全ての親' else None
                exact = anchor_rotation(anchor)
                if exact is not None:
                    q = world.get('全ての親', Quaternion()) @ exact
                world[jp] = q
                previous_world[name] = q.copy()
                targets[name] = (AXES @ q.to_matrix() @ AXES.transposed()).to_quaternion()
                selected_positions[name] = samples[index][0]
        for side in ['L', 'R']:
            for source, target in [('cf_d_arm01_', 'cf_j_arm00_'), ('cf_d_thigh01_', 'cf_j_thigh00_')]:
                src, dst = source + side, target + side
                if src in targets and dst in rest_b:
                    targets[dst] = targets[src] @ rest_b[src].inverted() @ rest_b[dst]
                    rotations.setdefault(dst, [])
        current_world = {}
        for bone in skeleton:
            parent = current_world.get(bone.parent.name) if bone.parent else None
            local_rest = rest_b[bone.parent.name].inverted() @ rest_b[bone.name] if bone.parent else rest_b[bone.name]
            current = targets.get(bone.name, parent @ local_rest if parent else rest_b[bone.name])
            current_world[bone.name] = current
            if bone.name in targets:
                q = local_rest.inverted() @ (parent.inverted() @ current if parent else current)
                if bone.name in previous:
                    q.make_compatible(previous[bone.name])
                previous[bone.name] = q.copy()
                if not all(math.isfinite(x) for x in q):
                    raise ValueError('The conversion produced an invalid rotation.')
                rotations[bone.name].append(tuple(q))
        if generic:
            locations.append(tuple(rest_b['cf_j_hips'].inverted() @ center_offset))
            if import_root:
                root_locations.append(tuple(rest_b['cf_n_height'].inverted() @ root_offset))
            continue
        if frame in capture:
            exact_frames += 1
        p = selected_positions.get('cf_j_hips')
        if p is None:
            locations.append((0, 0, 0))
        else:
            parent_q = world.get('全ての親', Quaternion())
            center_q = parent_q.inverted() @ vmd_center
            relative = recover_center_position(p, center_q, scale_y, scale_z)
            locations.append(tuple(rest_b['cf_j_hips'].inverted()
                                   @ (AXES @ (relative / scene_scale) - rest_center)))
        if import_root:
            p = selected_positions['cf_n_height']
            # Use the same scene origin for all characters; never subtract frame 0.
            # Animate the root bone so its meshes and descendants move together.
            position = Vector((-p[0], p[1], -p[2])) * .08
            pivot = Vector((0, 0, .055 * scale_z))
            position -= world['全ての親'] @ pivot - pivot
            root_locations.append(tuple(rest_b['cf_n_height'].inverted()
                                        @ (AXES @ (position / scene_scale) - rig.data.bones['cf_n_height'].head_local)))
    rig.animation_data_create()
    old_action, old_slot = rig.animation_data.action, rig.animation_data.action_slot
    old_pose = [(p.name, p.matrix_basis.copy(), p.rotation_mode) for p in rig.pose.bones]
    old_frame = context.scene.frame_current
    new_action = bpy.data.actions.new(Path(filepath).stem + ' - KKBridge corrected')
    changed_keys = []
    raw_receipts = []
    raw_reports = []
    auxiliary_receipt = None
    material_state = face_companion.snapshot_materials(rig) if companion is not None else None
    try:
        if 'KKFACE1' in morphs:
            from . import face_aux
            auxiliary_receipt = face_aux.ensure_auxiliaries(rig, aliases=aliases_from_kkbp(), scene=context.scene)
        rig.animation_data.action = new_action
        for p in rig.pose.bones:
            p.matrix_basis = Matrix.Identity(4)
        slot = new_action.slots.new(id_type='OBJECT', name=rig.name)
        rig.animation_data.action_slot = slot
        layer = new_action.layers.new('Motion')
        strip = layer.strips.new(type='KEYFRAME')
        bag = strip.channelbags.new(slot)

        def curve(path, index, values):
            fc = bag.fcurves.new(path, index=index)
            fc.keyframe_points.add(len(values))
            fc.keyframe_points.foreach_set('co', [value for f, v in enumerate(values) for value in (f, v)])
            for key in fc.keyframe_points:
                key.interpolation = 'LINEAR'
            fc.update()

        for name, values in rotations.items():
            rig.pose.bones[name].rotation_mode = 'QUATERNION'
            for index in range(4):
                curve(rig.pose.bones[name].path_from_id('rotation_quaternion'), index, [q[index] for q in values])
        for index in range(3):
            curve(rig.pose.bones['cf_j_hips'].path_from_id('location'), index, [p[index] for p in locations])
        if import_root:
            for index in range(3):
                curve(rig.pose.bones['cf_n_height'].path_from_id('location'), index,
                      [p[index] for p in root_locations])
        if companion is not None:
            face_companion.apply_bones(rig, companion, curve, end)
        for obj in related_meshes(context.scene, rig):
            keys = obj.data.shape_keys
            native = 'KKFACE1' in morphs
            if not keys:
                continue
            if native:
                if not obj.get('body') and not any(k.name.startswith(('Eye ', 'Mouth ', 'Eyebrow ', 'eye_', 'kuti_', 'mayuge.')) for k in keys.key_blocks):
                    continue
            elif obj.name.startswith(('Tears', 'Gag Eyes', 'Rigged tongue', 'Tongue (rigged)')):
                continue
            active = targets_for(keys, morphs)
            keys.animation_data_create()
            changed_keys.append((keys, keys.animation_data.action, keys.animation_data.action_slot,
                                 [(k.name, k.value) for k in keys.key_blocks]))
            if keys.animation_data.action:
                keys.animation_data.action.use_fake_user = True
            keys.animation_data.action = None
            for target in set(FACIAL_TARGETS.values()) | set(active.values()):
                if target in keys.key_blocks:
                    keys.key_blocks[target].value = 0
            if native:
                from . import raw_face
                from .native_face import sample as sample_native
                result = raw_face.prepare(obj, rig, morphs)
                raw_receipts.append((obj, result))
                raw_reports.append(result.get('report', {}))
                for key in keys.key_blocks:
                    if key.name.startswith(('Eye ', 'Mouth ', 'Eyebrow ', 'KKR_', 'eye_', 'kuti_', 'mayuge.')):
                        key.value = 0
                facial_frames = {target: list(enumerate(sample_native(morphs[source], end)))
                                 for source, target in result['targets'].items() if source in morphs}
            else:
                facial_frames = frames_for(keys, morphs, end)
            for target, samples in facial_frames.items():
                key = keys.key_blocks[target]
                for frame, value in samples:
                    key.value = value
                    key.keyframe_insert('value', frame=frame)
            action = keys.animation_data.action
            if action and keys.animation_data.action_slot:
                for layer in action.layers:
                    for strip in layer.strips:
                        bag = strip.channelbag(keys.animation_data.action_slot)
                        if bag:
                            for fc in bag.fcurves:
                                for point in fc.keyframe_points:
                                    point.interpolation = 'LINEAR'
        if companion is not None:
            face_companion.apply_materials(rig, companion, material_state)
        new_action.use_fake_user = True
        if old_action:
            old_action.use_fake_user = True
        scene = context.scene
        scene.frame_start, scene.frame_end = 0, max(1, end)
        scene.render.fps, scene.render.fps_base = 30, 1.0
        scene.frame_set(0)
        rig['kkbridge_last_vmd'] = str(filepath)
        rig['kkbridge_scene_position'] = bool(import_root)
        rig['kkbridge_hips_scale'] = [base_scale_y, base_scale_z]
        rig['kkbridge_frame_count'] = end + 1
        rig['kkbridge_duplicate_keys'] = sum(len(v)-1 for track in tracks.values() for v in track.values())
        rig['kkbridge_unmapped_morphs'] = json.dumps(sorted(
            (set() if 'KKFACE1' in morphs else set(morphs)) - {source for obj in related_meshes(context.scene, rig)
                           if obj.data.shape_keys
                           for source in targets_for(obj.data.shape_keys, morphs)}), ensure_ascii=False)
        rig['kkbridge_face_exact'] = 'KKFACE1' in morphs
        rig['kkbridge_body_exact_frames'] = exact_frames
        rig['kkbridge_vmd_generic'] = generic
        legs_fk = sum(len(tracks.get(jp, {})) for jp in ('左足', '右足', '左ひざ', '右ひざ'))
        legs_ik = sum(len(tracks.get(jp, {})) for jp in ('左足ＩＫ', '右足ＩＫ'))
        rig['kkbridge_vmd_ik_only'] = bool(generic and legs_ik > 2 and legs_fk <= 4)
        rig['kkbridge_face_geometry_report'] = json.dumps(raw_reports, ensure_ascii=False)
        rig['kkbridge_face_aux_report'] = json.dumps(auxiliary_receipt.get('report', {}) if auxiliary_receipt else {}, ensure_ascii=False)
        rig['kkbridge_face_companion'] = companion is not None
        rig['kkbridge_face_channel_report'] = json.dumps(face_companion.report(companion) if companion is not None else {'missingCapture': '.kkface.json is missing for face bones and gaze'}, ensure_ascii=False)
        rig['kkbridge_native_face'] = 'KKFACE1' in morphs
        rig['kkbridge_native_face_fit_error'] = 0.0
        context.view_layer.update()
        return end + 1
    except Exception:
        rig.animation_data.action = old_action
        if old_action and old_slot:
            rig.animation_data.action_slot = old_slot
        for name, matrix, mode in old_pose:
            rig.pose.bones[name].rotation_mode = mode
            rig.pose.bones[name].matrix_basis = matrix
        for keys, action, slot, values in changed_keys:
            keys.animation_data.action = action
            if action and slot:
                keys.animation_data.action_slot = slot
            for name, value in values:
                keys.key_blocks[name].value = value
        for obj, result in reversed(raw_receipts):
            raw_face.rollback(obj, result)
        if material_state is not None:
            face_companion.rollback_materials(material_state)
        if auxiliary_receipt is not None:
            face_aux.rollback(auxiliary_receipt)
        context.scene.frame_set(old_frame)
        if new_action.users == 0:
            bpy.data.actions.remove(new_action)
        raise


def character_json_path(filepath):
    path = Path(bpy.path.abspath(filepath))
    if not path.is_file() or path.name.lower() != 'kk_editboneinfo.json':
        raise ValueError('Choose the KK_EditBoneInfo.json file, not a folder.')
    if not (path.parent / 'model.pmx').is_file():
        raise ValueError('model.pmx is missing next to the JSON. Unpack the complete export of the character.')
    return path


def import_and_prepare_character(context, filepath, tidy_bones=True):
    path = character_json_path(filepath)
    if context.mode != 'OBJECT':
        raise ValueError('Switch to Object Mode before importing the character.')
    if not hasattr(context.scene, 'kkbp'):
        raise ValueError('Enable KKBP before using the full import.')
    try:
        common = importlib.import_module('bl_ext.user_default.kkbp.common')
        importlib.import_module('bl_ext.blender_org.mmd_tools.core.pmx')
    except ImportError as error:
        raise ValueError('Enable KKBP and MMD Tools before importing.') from error
    # KKBP 9.5 redirects to the parent directory when no Outfit folder exists.
    if not any(p.is_dir() and 'Outfit ' in p.name for p in path.parent.iterdir()):
        raise ValueError('Select the complete export: an Outfit folder is missing next to the JSON.')
    raw = json.loads(path.read_text(encoding='utf8'))
    if not isinstance(raw, list) or not any(isinstance(b, dict) and b.get('boneName') == 'cf_j_hips' for b in raw):
        raise ValueError('The JSON does not have the skeleton of a Koikatsu character.')
    info = json.loads((path.parent / 'KK_CharacterInfoData.json').read_text(encoding='utf8'))
    character_name = info[0]['Name']
    # Match KKBP's byte limit so an existing character is never mistaken for the import.
    if len(character_name.encode()) >= 40:
        character_name = character_name.encode()[:40].decode(errors='ignore')
    if any(o.get('name') == character_name and (o.get('armature') or o.get('rig'))
           for o in context.scene.objects):
        raise ValueError('This character is already imported. Use Prepare imported character.')
    config = json.loads((path.parent / 'KK_KKBPExporterConfig.json').read_text(encoding='utf8'))
    if config.get('exportCurrentPose'):
        raise ValueError('Export the character without exportCurrentPose to prepare the VMD skeleton.')
    previous_objects = {o.as_pointer() for o in context.scene.objects}
    settings = context.scene.kkbp
    previous_rigify = settings.use_rigify
    previous_style = getattr(settings, 'cycles_style', None)
    try:
        settings.use_rigify = True
        if previous_style is not None:
            settings.cycles_style = 'OFF'   # the preparation below works on KKBP's own materials
        result = bpy.ops.kkbp.kkbpimport('EXEC_DEFAULT', filepath=str(path.parent / 'model.pmx'))
    finally:
        settings.use_rigify = previous_rigify
        if previous_style is not None:
            settings.cycles_style = previous_style
    if result != {'FINISHED'}:
        raise ValueError('KKBP did not finish the import. Check its error message.')
    rig = common.get_rig()
    if (rig is None or rig.type != 'ARMATURE' or rig.as_pointer() in previous_objects
            or rig.name not in context.view_layer.objects
            or not related_meshes(context.scene, rig)):
        raise ValueError('KKBP did not create a new Rigify rig with meshes. Check its import log.')
    if context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    # The existing preparation keeps the KKBP source recoverable on failure.
    return prepare_character(context, rig, str(path), tidy_bones)


class KKBRIDGE_OT_import_prepare(bpy.types.Operator, ImportHelper):
    bl_idname = 'kkbridge.import_prepare_character'
    bl_label = '1. Import character and prepare VMD'
    bl_description = 'Imports with KKBP and prepares the KKBridge skeleton in a single step'
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = '.json'
    filter_glob: bpy.props.StringProperty(default='*.json', options={'HIDDEN'})
    filter_json: bpy.props.BoolProperty(default=True, options={'HIDDEN'})
    filemode: bpy.props.IntProperty(default=8, options={'HIDDEN'})
    tidy_bones: bpy.props.BoolProperty(
        name='Remove unused bones', default=True,
        description='Removes the bones that move no mesh (accessories, helpers of the game). '
                    'The 55 bones of the VMD, the face, the hair and the clothes stay')

    def invoke(self, context, event):
        if not self.filepath:
            self.filepath = 'KK_EditBoneInfo.json'
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def draw(self, context):
        self.layout.label(text='Select KK_EditBoneInfo.json', icon='FILE')
        self.layout.label(text='Imports with KKBP and prepares for VMD.')
        self.layout.label(text='Uses KKBP\'s material options.')
        self.layout.prop(self, 'tidy_bones')

    def execute(self, context):
        try:
            import_and_prepare_character(context, self.filepath, self.tidy_bones)
        except Exception as error:
            self.report({'ERROR'}, str(error))
            # KKBP may already have imported a recoverable source character.
            # FINISHED keeps an undo step for the combined operation.
            return {'FINISHED'}
        self.report({'INFO'}, 'Character imported and prepared. Now press 2. Import VMD.')
        return {'FINISHED'}


class KKBRIDGE_OT_prepare(bpy.types.Operator, ImportHelper):
    bl_idname = 'kkbridge.prepare_character'
    bl_label = 'Prepare imported character'
    bl_description = 'Select KK_EditBoneInfo.json in the exported folder of the character'
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = '.json'
    filter_glob: bpy.props.StringProperty(default='*.json', options={'HIDDEN'})
    filter_json: bpy.props.BoolProperty(default=True, options={'HIDDEN'})
    filemode: bpy.props.IntProperty(default=8, options={'HIDDEN'})
    tidy_bones: bpy.props.BoolProperty(
        name='Remove unused bones', default=True,
        description='Removes the bones that move no mesh (accessories, helpers of the game). '
                    'The 55 bones of the VMD, the face, the hair and the clothes stay')

    def invoke(self, context, event):
        if not self.filepath:
            self.filepath = 'KK_EditBoneInfo.json'
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def draw(self, context):
        self.layout.label(text='Select KK_EditBoneInfo.json', icon='FILE')
        self.layout.label(text='It has to be next to model.pmx.')
        self.layout.prop(self, 'tidy_bones')

    def execute(self, context):
        rig = get_rig(context)
        if not rig:
            self.report({'ERROR'}, 'Select the character or its armature.')
            return {'CANCELLED'}
        try:
            json_path = character_json_path(self.filepath)
            prepare_character(context, rig, str(json_path), self.tidy_bones)
            self.report({'INFO'}, 'Character prepared. Now press 2. Import VMD.')
            return {'FINISHED'}
        except Exception as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}


class KKBRIDGE_OT_tidy(bpy.types.Operator):
    bl_idname = 'kkbridge.tidy_skeleton'
    bl_label = 'Tidy skeleton'
    bl_description = ('Removes the bones that move nothing and draws the rest like an MMD model: '
                      'connected, in groups and with colours. The animation does not change')
    bl_options = {'REGISTER', 'UNDO'}
    tidy_bones: bpy.props.BoolProperty(name='Remove unused bones', default=True)

    def execute(self, context):
        rig = get_rig(context)
        if not rig or not rig.get(MARKER):
            self.report({'ERROR'}, 'Select a character prepared for VMD.')
            return {'CANCELLED'}
        if context.mode != 'OBJECT':
            self.report({'ERROR'}, 'Switch to Object Mode.')
            return {'CANCELLED'}
        try:
            aliases = add_accessory_aliases(aliases_from_kkbp(), rig.data.bones.keys())
        except ValueError:
            aliases = None
        try:
            result = vmd_skeleton.tidy(context, rig, aliases=aliases, remove=self.tidy_bones)
        except Exception as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        self.report({'INFO'}, f"Skeleton tidied: {result['bones']} bones"
                              + (f", {result['removed']} unused removed" if result['removed'] else ''))
        return {'FINISHED'}


class KKBRIDGE_OT_import(bpy.types.Operator, ImportHelper):
    bl_idname = 'kkbridge.import_motion'
    bl_label = '2. Import VMD'
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = '.vmd'
    filter_glob: bpy.props.StringProperty(default='*.vmd', options={'HIDDEN'})
    use_scene_position: bpy.props.BoolProperty(
        name='Use scene position', default=True,
        description='Imports the global offset of the VMD to place characters of the same scene')
    use_capture: bpy.props.BoolProperty(
        name='Use the game\'s exact pose', default=True,
        description='If the .kkface.json is next to the VMD, takes from it the exact rotation of every bone '
                    'on every frame (the VMD stores fewer keys and fills the gaps)')

    def draw(self, context):
        self.layout.prop(self, 'use_scene_position')
        self.layout.prop(self, 'use_capture')

    def execute(self, context):
        from .pair_import import snapshot, restore
        state = None
        try:
            rig = get_rig(context)
            if rig:
                state = snapshot([rig], context.scene)
            frames = import_motion(context, rig, self.filepath, self.use_scene_position, self.use_capture)
            self.report({'INFO'}, f'Imported {frames} frames. Press Space to play.')
            return {'FINISHED'}
        except Exception as error:
            if state is not None:
                restore(state, context.scene)
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}


class KKBRIDGE_PT_panel(bpy.types.Panel):
    bl_label = 'KKBridge animation'
    bl_idname = 'KKBRIDGE_PT_panel'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'KKBridge'

    def draw(self, context):
        layout = self.layout
        open_scene.draw(layout, context)
        kkbp_scene.draw(layout, context)
        scenery_panel.draw(layout, context)
        if not other_take.draw(layout, context):
            kkbp_take.draw(layout, context)
        layout.separator()
        settings = context.scene.kkbridge_escena
        layout.prop(settings, 'show_old', emboss=False, icon='TRIA_DOWN' if settings.show_old else 'TRIA_RIGHT')
        if not settings.show_old:
            return
        rig = get_rig(context)
        layout.operator(KKBRIDGE_OT_import_prepare.bl_idname, icon='IMPORT')
        layout.separator()
        if rig and rig.get(MARKER):
            layout.label(text='Character prepared', icon='CHECKMARK')
            if not rig.get(vmd_skeleton.STYLED):
                layout.operator(KKBRIDGE_OT_tidy.bl_idname, icon='BONE_DATA')
            else:
                layout.label(text=f'Skeleton tidied: {len(rig.data.bones)} bones', icon='BONE_DATA')
            layout.operator(KKBRIDGE_OT_import.bl_idname, icon='IMPORT')
            if hasattr(bpy.types, 'KKBP_OT_apply_live_physics'):
                # KKBP's DynamicBone simulation: hair, skirt, breasts and accessories.
                row = layout.row(align=True)
                live = rig.get('kkbp_live_physics')
                row.operator('kkbp.apply_live_physics', icon='PHYSICS',
                             text='Live physics on' if live else 'Live physics (hair, skirt, breasts)')
                if live:
                    row.operator('kkbp.stop_live_physics', text='', icon='X')
                    row = layout.row(align=True)
                    if rig.get('kkbp_live_baked'):
                        row.operator('kkbp.bake_live_physics', text='Baked · bake again', icon='CHECKMARK')
                        row.operator('kkbp.unbake_live_physics', text='', icon='LOOP_BACK')
                    else:
                        row.operator('kkbp.bake_live_physics', text='Bake (smooth playback)', icon='REC')
            if rig.get('kkbridge_last_vmd'):
                layout.label(text=Path(rig['kkbridge_last_vmd']).name)
                layout.label(text=f"{rig.get('kkbridge_frame_count', 0)} frames · 30 fps")
                if rig.get('kkbridge_vmd_generic'):
                    layout.label(text='MMD VMD (arms from a 35° A-pose)', icon='INFO')
                    if rig.get('kkbridge_vmd_ik_only'):
                        layout.label(text='Legs with IK: this method does not move them yet', icon='ERROR')
                if rig.get('kkbridge_body_exact_frames'):
                    layout.label(text='Body: the game\'s exact pose', icon='CHECKMARK')
                if rig.get('kkbridge_native_face'):
                    layout.label(text='Original face deformations' if rig.get('kkbridge_face_exact') else 'Native expressions on every frame', icon='CHECKMARK')
                    if rig.get('kkbridge_face_exact') and not rig.get('kkbridge_face_companion'):
                        layout.label(text='The gaze and bone capture is missing (.kkface.json)', icon='INFO')
                    report = json.loads(rig.get('kkbridge_face_channel_report', '{}'))
                    details = json.loads(rig.get('kkbridge_face_geometry_report', '[]'))
                    count = sum(part.get('restored', 0) for part in details)
                    if count:
                        layout.label(text=f"Face: {count} original deformations")
                    if report.get('animatedBones'):
                        layout.label(text=f"Face bones: {report['animatedBones']}")
                    if report.get('animatedIrisMaterials'):
                        layout.label(text=f"Gaze: {report['animatedIrisMaterials']} eyes")
                    gaps = sum(len(report.get(k, [])) for k in ('unsupportedBones', 'unsupportedMaterials', 'unsupportedMorphs', 'approximatedBones'))
                    if gaps:
                        layout.label(text=f"{gaps} channel(s) need an extra equivalence", icon='ERROR')
                    if rig.get('kkbridge_native_face_fit_error', 0) > 0.05:
                        layout.label(text='Part of the face needs extra equivalences', icon='INFO')
                else:
                    layout.label(text='MMD expressions: approximate equivalence', icon='INFO')
                unmapped = json.loads(rig.get('kkbridge_unmapped_morphs', '[]'))
                if unmapped:
                    layout.label(text=f'{len(unmapped)} expression(s) without equivalence', icon='INFO')
        else:
            layout.label(text='If you already imported it with KKBP:')
            layout.operator(KKBRIDGE_OT_prepare.bl_idname, icon='ARMATURE_DATA')
            layout.label(text='Choose KK_EditBoneInfo.json.')
        layout.separator()
        draw_pair(layout, context)
        layout.separator()
        layout.label(text='Then: Space to play.')
        layout.label(text='Ctrl + S to save your project.')


if __name__ + '.pair_import' in sys.modules:
    sys.modules[__name__ + '.pair_import'].unregister_handlers()
    # Reload dependencies before consumers: Blender retains imported submodules
    # when replacing an addon ZIP in a running session.
    if __name__ + '.scene_reference' in sys.modules:
        importlib.reload(sys.modules[__name__ + '.scene_reference'])
    pair_import = importlib.reload(sys.modules[__name__ + '.pair_import'])
else:
    from . import pair_import

PAIR_CLASSES = pair_import.CLASSES
draw_pair = pair_import.draw_pair
KKBRIDGE_PairSettings = pair_import.KKBRIDGE_PairSettings

# Takes on KKBP characters and on any other character. Dependencies first, so a
# reloaded module never keeps references to a stale one.
for _module in ('game_paths', 'game_bundle', 'game_program', 'camera_vmd', 'gallery', 'kkbp_take', 'kk_face', 'other_take', 'kkbp_scene', 'studio_scenery', 'scenery_projectors',
                'scenery_light', 'scenery_xukmi', 'game_shaders', 'scenery_koikatsu', 'scenery_falloff', 'scenery_mods',
                'scenery_animation', 'scenery_veils', 'scenery_focus', 'scenery_post', 'scenery_rtx',
                'character_colour', 'character_pbr', 'character_toon', 'character_kkbp', 'character_showcase',
                'character_reference', 'character_manual',
                'scenery_panel', 'vmd_skeleton', 'open_scene', 'drop', 'export_cards', 'dress', 'dress_fit', 'dress_fix'):
    if __name__ + '.' + _module in sys.modules:
        importlib.reload(sys.modules[__name__ + '.' + _module])
from . import gallery, kkbp_take, kk_face, other_take, kkbp_scene, scenery_panel, vmd_skeleton, open_scene, drop, export_cards, ready_clothes, dress, dress_fix, library_news

CLASSES = (*PAIR_CLASSES, *kkbp_take.CLASSES, *kk_face.CLASSES, *other_take.CLASSES, *kkbp_scene.CLASSES,
           *scenery_panel.CLASSES, *open_scene.CLASSES, *gallery.CLASSES, *drop.CLASSES, *export_cards.CLASSES, *ready_clothes.CLASSES, *dress.CLASSES, *dress_fix.CLASSES,
           KKBRIDGE_OT_import_prepare, KKBRIDGE_OT_prepare, KKBRIDGE_OT_tidy, KKBRIDGE_OT_import, KKBRIDGE_PT_panel)


def registered_class(cls):
    # RNA can still hold the previous Python class after a module reload.
    # Looking up that actual class avoids unregistering a fresh, unregistered one.
    for base in (bpy.types.PropertyGroup, bpy.types.Operator, bpy.types.Panel, bpy.types.Menu, bpy.types.FileHandler):
        if issubclass(cls, base):
            identifier = cls.__name__
            if base is bpy.types.Operator:
                namespace, name = cls.bl_idname.split('.', 1)
                identifier = namespace.upper() + '_OT_' + name
            elif base in (bpy.types.Panel, bpy.types.FileHandler):
                identifier = cls.bl_idname
            return base.bl_rna_get_subclass_py(identifier, None)
    return None


def unregister():
    pair_import.unregister_handlers()
    # Old callback objects are different from the freshly reloaded functions.
    for callbacks in (bpy.app.handlers.load_post, bpy.app.handlers.depsgraph_update_post):
        for callback in list(callbacks):
            if (getattr(callback, '__module__', '') == __name__ + '.pair_import'
                    and getattr(callback, '__name__', '') in ('initialize_lists', 'initialize_scene')):
                callbacks.remove(callback)
    if hasattr(bpy.types.Scene, 'kkbridge_pair'):
        del bpy.types.Scene.kkbridge_pair
    kkbp_scene.unregister_props()
    scenery_panel.unregister_props()
    open_scene.unregister_props()
    drop.unregister_props()
    export_cards.unregister_props()
    dress.unregister_props()
    dress_fix.unregister_props()
    kk_face.unregister_props()
    other_take.unregister_props()
    library_news.unregister()
    for cls in reversed(CLASSES):
        registered = registered_class(cls)
        if registered is not None:
            bpy.utils.unregister_class(registered)


def register():
    # Also recover from a previously interrupted/partial registration.
    unregister()
    try:
        for cls in CLASSES:
            bpy.utils.register_class(cls)
        bpy.types.Scene.kkbridge_pair = bpy.props.PointerProperty(type=KKBRIDGE_PairSettings)
        kkbp_scene.register_props()
        scenery_panel.register_props()
        open_scene.register_props()
        drop.register_props()
        export_cards.register_props()
        dress.register_props()
        dress_fix.register_props()
        kk_face.register_props()
        other_take.register_props()
        pair_import.register_handlers()
        library_news.register()
    except Exception:
        unregister()
        raise
