"""Apply a KKBridge take to a character imported with KKBP (Rigify), without copies.

The body comes from the .kkface.json "bodyCapture": the game's exact pose of the
55 mapped bones on every frame, plus the character's place and size in the scene.
An invisible bridge armature holds those bones in the rig's armature space. The
Rigify ORG/tweak/root bones follow it through Copy Transforms placed last in their
stacks, so deformation, Rigify's twist segments, live physics and skeleton
adaptation all see the same pose. The face reuses KKBridge's modules (facial
bones, restored KKR_ keys and iris UVs) directly on the KKBP meshes.
"Quitar toma" puts the character back as it was.
"""
import importlib
import json
import math
import statistics
from pathlib import Path

import bpy
from bpy_extras.io_utils import ImportHelper
from mathutils import Matrix, Quaternion, Vector

from . import MAP, character_face, face_companion, gallery, raw_face
from .native_face import sample as sample_native

CONSTRAINT = 'KKBridge toma'
PROP = 'Seguir toma KKBridge'
STATE = 'kkbridge_toma'
HELPER = 'KKT-'
SOURCE_JSON = 'kkbridge_source_json'
EXPORT = 'kkbridge_export'
EDIT_BONES = 'KK_EditBoneInfo.json'
# Unity TRS -> Blender, the same convention KKBP uses for KK_EditBoneInfo.json.
UNITY_TO_BLENDER = Matrix(((-1, 0, 0, 0), (0, 0, -1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))
BLENDER_TO_UNITY = UNITY_TO_BLENDER.inverted()
FACE_KEYS = ('Eye ', 'Mouth ', 'Eyebrow ', 'eye_', 'kuti_', 'mayuge.')


JOINTS = 'kkbp_joints'      # KKBP Extras: the rig has the game's own joint corrections


def follow_pairs(rig=None):
    """(KKBP Rigify bone, Unity bone whose pose it takes). A rig that untwists the arm and the thigh as the
    game does takes the whole turn of the limb; the others, what the game leaves in its first part."""
    arm, thigh = ('cf_j_arm00', 'cf_j_thigh00') if rig is not None and JOINTS in rig else ('cf_d_arm01', 'cf_d_thigh01')
    pairs = [('root', 'cf_n_height'), ('tweak_Hips', 'cf_j_hips'), ('Pelvis', 'cf_j_waist01'),
             ('tweak_Spine', 'cf_j_spine01'), ('tweak_Chest', 'cf_j_spine02'),
             ('tweak_Upper Chest', 'cf_j_spine03'), ('tweak_Neck', 'cf_j_neck'),
             ('ORG-Neck', 'cf_j_neck'), ('ORG-Head', 'cf_j_head')]
    for s, side in (('L', 'Left'), ('R', 'Right')):
        pairs += [(f'{side} shoulder', f'cf_j_shoulder_{s}'), (f'ORG-{side} arm', f'{arm}_{s}'),
                  (f'ORG-{side} elbow', f'cf_j_forearm01_{s}'), (f'ORG-{side} wrist', f'cf_j_hand_{s}'),
                  (f'ORG-{side} leg', f'{thigh}_{s}'), (f'ORG-{side} knee', f'cf_j_leg01_{s}'),
                  (f'ORG-{side} ankle', f'cf_j_leg03_{s}'), (f'ORG-{side} toe', f'cf_j_toes_{s}')]
        pairs += [(f'ORG-Thumb{i}_{s}', f'cf_j_thumb0{i + 1}_{s}') for i in range(3)]
        for kk, finger in (('index', 'IndexFinger'), ('middle', 'MiddleFinger'),
                           ('ring', 'RingFinger'), ('little', 'LittleFinger')):
            pairs += [(f'ORG-{finger}{i}_{s}', f'cf_j_{kk}0{i}_{s}') for i in (1, 2, 3)]
    return pairs


def kkbp_rig(context):
    obj = context.view_layer.objects.active
    if obj and obj.type == 'MESH':
        obj = next((m.object for m in obj.modifiers if m.type == 'ARMATURE' and m.object), None)
    return obj if obj and obj.type == 'ARMATURE' and obj.get('rig') else None


def rig_meshes(rig):
    return [o for o in bpy.data.objects if o.type == 'MESH'
            and any(m.type == 'ARMATURE' and m.object == rig for m in o.modifiers)]


# The bones of KKBP's face control: the first one, and those of the face board.
FACE_CONTROL, FACE_BOARD = 'pose.bones["Cara"]', ('Face ', 'Board ')


def face_control_drivers(rig):
    """Drivers of KKBP's face control ("Cara" bone and face board, KKBP Extras): a take must mute them,
    because a driver overrides the take's shape-key animation."""
    found = []
    for obj in rig_meshes(rig):
        keys = obj.data.shape_keys
        if keys is None or keys.animation_data is None:
            continue
        for fc in keys.animation_data.drivers:
            if any(t.id == rig and (t.data_path.startswith(FACE_CONTROL) or t.bone_target.startswith(FACE_BOARD))
                   for v in fc.driver.variables for t in v.targets):
                found.append((obj, fc))
    return found


def matrix16(values):
    return Matrix([values[i:i + 4] for i in range(0, 16, 4)])


def unity_matrix(item):
    x, y, z, w = item['rotation']
    return Matrix.LocRotScale(Vector(item['position']), Quaternion((w, x, y, z)).normalized(), None)


def rest_frames(rig, items):
    """Unity rest of every exported bone in the rig's armature space.

    KKBP moves the whole model (bones and meshes alike) a little after import,
    e.g. 1.9 cm down. The shift is measured on the bones both share by name.
    """
    rest, deltas = {}, []
    for name, item in items.items():
        location, rotation, _ = matrix16(item['worldTransform']).decompose()
        rest[name] = (location, rotation)
        bone = rig.data.bones.get(name)
        if bone and not name.startswith(('ORG-', 'DEF-', 'MCH-')):
            deltas.append(bone.head_local - location)
    if len(deltas) < 20:
        raise ValueError('This rig shares no bones with ' + EDIT_BONES + '. Is it the export of this same character?')
    delta = Vector([statistics.median(d[i] for d in deltas) for i in range(3)])
    agreeing = sum((d - delta).length < 1e-3 for d in deltas) / len(deltas)
    if agreeing < .6:
        raise ValueError('The KKBP export does not match this rig. Choose the ' + EDIT_BONES + ' of this character.')
    return {name: Matrix.LocRotScale(location + delta, rotation, None)
            for name, (location, rotation) in rest.items()}, delta


def body_poses(data, rig_inverse):
    """Per frame: captured bone -> world matrix in the rig's armature space."""
    by_jp = {entry['jp']: entry['kk'] for entry in MAP}
    frames = []
    for sample in data['samples']:
        body = sample['body']
        root = unity_matrix(body['root'])
        poses = {'cf_n_height': root}
        for jp, item in body['anchors'].items():
            name = by_jp.get(jp)
            if name and name != 'cf_n_height':
                poses[name] = root @ unity_matrix(item)
        frames.append({name: rig_inverse @ UNITY_TO_BLENDER @ m @ BLENDER_TO_UNITY for name, m in poses.items()})
    return frames


def add_spine02(frames, rest):
    """KKBridge does not capture cf_j_spine02. Its position follows spine01 exactly;
    its rotation takes half of the bend between spine01 and spine03."""
    if not all(n in rest for n in ('cf_j_spine01', 'cf_j_spine02', 'cf_j_spine03')):
        return
    r1, r2, r3 = rest['cf_j_spine01'], rest['cf_j_spine02'], rest['cf_j_spine03']
    for pose in frames:
        if 'cf_j_spine01' not in pose or 'cf_j_spine03' not in pose:
            continue
        below = pose['cf_j_spine01'] @ r1.inverted() @ r2
        above = pose['cf_j_spine03'] @ r3.inverted() @ r2
        rotation = below.to_quaternion().slerp(above.to_quaternion(), .5)
        pose['cf_j_spine02'] = Matrix.LocRotScale(below.translation, rotation, None)


def add_limbs(frames, rest):
    """KKBridge captures the first part of the arm and of the thigh (cf_d_arm01, cf_d_thigh01), which the game has
    already turned back by 0.6 and 0.75 of the twist of the limb. This works out the limb itself."""
    axes = Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0)))      # the game's axes for a bone at rest, in Blender

    def spin(angle, axis):
        return Matrix.Rotation(angle, 3, axis)

    def angles(turn):                                       # Rz * Ry * Rx, as the game reads them
        return (math.atan2(turn[2][1], turn[2][2]), math.asin(max(-1.0, min(1.0, -turn[2][0]))))

    def thigh_twist(turn, near):
        """y with turn = Rz * Ry(y) * Rx(x) * Ry(-0.75 y): the solution closest to the frame before."""
        def off(y):
            return angles(turn @ spin(.75 * y, 'Y'))[1] - y
        steps = [math.radians(a) for a in range(-90, 91, 5)]
        values, found = [off(y) for y in steps], []
        for a, b, fa, fb in zip(steps, steps[1:], values, values[1:]):
            if fa == 0 or fa * fb < 0:
                for _ in range(40):
                    middle = (a + b) / 2
                    value = off(middle)
                    a, b, fa = (middle, b, value) if fa * value > 0 else (a, middle, fa)
                found.append((a + b) / 2)
        return min(found, key=lambda y: abs(y - near)) if found else near

    for side in 'LR':
        for part, limb, above in (('cf_d_arm01_', 'cf_j_arm00_', 'cf_j_shoulder_' + side),
                                  ('cf_d_thigh01_', 'cf_j_thigh00_', 'cf_j_waist01')):
            part, limb = part + side, limb + side
            if not all(name in rest for name in (part, limb, above)):
                continue
            straight = {name: (rest[name].to_3x3() @ axes) for name in (part, limb, above)}
            # What the game leaves in the other two angles of the part is what it has at rest.
            own = straight[limb].inverted() @ straight[part]
            near = 0.0
            for pose in frames:
                if part not in pose or above not in pose:
                    continue
                base = pose[above].to_3x3() @ rest[above].to_3x3().inverted() @ straight[above]
                turn = base.inverted() @ pose[part].to_3x3() @ rest[part].to_3x3().inverted() @ straight[part] @ own.inverted()
                if part.startswith('cf_d_arm01'):
                    local = turn @ spin(1.5 * angles(turn)[0], 'X')
                else:
                    near = thigh_twist(turn, near)
                    local = turn @ spin(.75 * near, 'Y')
                whole = (base @ local) @ straight[limb].inverted() @ rest[limb].to_3x3()
                place = (pose[part] @ rest[part].inverted() @ rest[limb]).translation
                pose[limb] = Matrix.LocRotScale(place, whole.to_quaternion(), None)


def new_channelbag(idblock, id_type, name):
    data = idblock.animation_data_create()
    action = bpy.data.actions.new(name)
    data.action = action
    slot = action.slots.new(id_type=id_type, name=idblock.name)
    data.action_slot = slot
    strip = action.layers.new('KKBridge').strips.new(type='KEYFRAME')
    return action, strip.channelbags.new(slot)


def write_curve(bag, path, index, values, interpolation='LINEAR'):
    fc = bag.fcurves.new(path, index=index)
    fc.keyframe_points.add(len(values))
    fc.keyframe_points.foreach_set('co', [c for frame, value in enumerate(values) for c in (frame, value)])
    for key in fc.keyframe_points:
        key.interpolation = interpolation
    fc.update()


def special_eyes(data, reference):
    """KKBP's comic eyes switch whole meshes, not just the raw facial morphs.

    Use the character's own pattern table and require the matching renderer
    to be visible. Regular expressions and older captures need no extra keys.
    """
    renderers = {f'cf_O_gag_eye_{i:02d}': i for i in range(3)}
    meshes = [(i, renderers[m['name']]) for i, m in enumerate(data['meshes'])
              if m.get('name') in renderers]
    if not meshes or not any(sample['meshes'][i].get('visible')
                             for sample in data['samples'] for i, _ in meshes):
        return {}
    try:
        table = json.loads(reference.with_name('KK_BlendShapeInfo.json').read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}
    if not isinstance(table, list):
        return {}
    eyes = [p for p in table if isinstance(p, dict) and p.get('type') == 'Eye']
    active = []
    for sample in data['samples']:
        status = sample.get('status')
        index = status.get('eyesPtn') if isinstance(status, dict) else None
        pattern = eyes[index] if type(index) is int and 0 <= index < len(eyes) else {}
        name = pattern.get('patternName')
        visible = any(pattern.get('gagEye') == group and sample['meshes'][i].get('visible')
                      for i, group in meshes)
        active.append('Eye ' + name if visible and isinstance(name, str) and name else None)
    # A graphic cannot be interpolated into another one. Hold the last
    # captured switch even for exports that skip intermediate frames.
    channels = {}
    for name in sorted(set(active) - {None}):
        values = [0.] * (data['_frames'][-1] + 1)
        for i, (frame, selected) in enumerate(zip(data['_frames'], active)):
            if selected == name:
                stop = data['_frames'][i+1] if i+1 < len(active) else len(values)
                values[frame:stop] = [1.] * (stop-frame)
        channels[name] = values
    return channels


def build_bridge(context, rig, rest, pairs, sources, name):
    view = context.view_layer
    armature = bpy.data.armatures.new(name)
    armature.display_type = 'STICK'
    bridge = bpy.data.objects.new(name, armature)
    (rig.users_collection[0] if rig.users_collection else context.scene.collection).objects.link(bridge)
    bridge.matrix_world = rig.matrix_world.copy()
    bridge.hide_render = True
    bridge.show_in_front = True
    bridge['kkbridge_toma_de'] = rig.name
    selected, active = tuple(context.selected_objects), view.objects.active
    try:
        for obj in selected:
            obj.select_set(False)
        view.objects.active = bridge
        bridge.select_set(True)
        bpy.ops.object.mode_set(mode='EDIT')
        bones = armature.edit_bones
        for source in sources:
            bone = bones.new(source)
            bone.head, bone.tail = (0, 0, 0), (0, .05, 0)
            bone.matrix = rest[source]
            bone.length = .05
        for target, source in pairs:
            original = rig.data.bones[target]
            helper = bones.new(HELPER + target)
            helper.head, helper.tail = (0, 0, 0), (0, .03, 0)
            helper.matrix = original.matrix_local.copy()
            helper.length = max(original.length, 1e-3)
            helper.parent = bones[source]
        bpy.ops.object.mode_set(mode='OBJECT')
    except Exception:
        if bridge.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        bpy.data.objects.remove(bridge, do_unlink=True)
        if armature.users == 0:
            bpy.data.armatures.remove(armature)
        raise
    finally:
        for obj in selected:
            obj.select_set(True)
        view.objects.active = active
    bridge.select_set(False)
    bridge.hide_set(True)
    return bridge


def animate_bridge(bridge, rest, frames, sources, name):
    action, bag = new_channelbag(bridge, 'OBJECT', name)
    for source in sources:
        pb = bridge.pose.bones[source]
        pb.rotation_mode = 'QUATERNION'
        inverse = rest[source].inverted()
        locations, rotations, previous = [], [], None
        for pose in frames:
            location, rotation, _ = (inverse @ pose[source]).decompose()
            if previous is not None:
                rotation.make_compatible(previous)
            previous = rotation
            locations.append(location)
            rotations.append(rotation)
        for i in range(3):
            write_curve(bag, pb.path_from_id('location'), i, [v[i] for v in locations])
        for i in range(4):
            write_curve(bag, pb.path_from_id('rotation_quaternion'), i, [q[i] for q in rotations])
    return action


def add_constraints(rig, bridge, pairs):
    if PROP not in rig.keys():
        rig[PROP] = 1.0
    rig.id_properties_ui(PROP).update(min=0.0, max=1.0, soft_min=0.0, soft_max=1.0,
                                      description='1: the character follows the KKBridge take. 0: back to its own animation')
    for target, _ in pairs:
        constraint = rig.pose.bones[target].constraints.new('COPY_TRANSFORMS')
        constraint.name = CONSTRAINT
        constraint.target, constraint.subtarget = bridge, HELPER + target
        constraint.owner_space = constraint.target_space = 'WORLD'
        constraint.mix_mode = 'REPLACE'
        driver = constraint.driver_add('influence').driver
        driver.type = 'AVERAGE'
        variable = driver.variables.new()
        variable.name = 'toma'
        variable.type = 'SINGLE_PROP'
        variable.targets[0].id = rig
        variable.targets[0].data_path = f'["{PROP}"]'


def find_slot(action, identifier):
    return next((slot for slot in action.slots if slot.identifier == identifier), None) if action else None


def remember_action(idblock):
    data = idblock.animation_data
    action = data.action if data else None
    if action:
        action.use_fake_user = True
    return [action.name if action else None, data.action_slot.identifier if data and data.action_slot else None]


def restore_action(idblock, saved):
    name, identifier = saved
    action = bpy.data.actions.get(name) if name else None
    if action is None and idblock.animation_data is None:
        return
    data = idblock.animation_data_create()
    data.action = action
    slot = find_slot(action, identifier)
    if slot is not None:
        data.action_slot = slot


def studio_motion():
    return importlib.import_module('bl_ext.user_default.kkbp.extras.studio_motion')


def remove_take(context, rig, state=None):
    """Undo apply_take, also from a partial state after an error."""
    if state is None:
        state = json.loads(rig.get(STATE, '{}'))
    if rig.animation_data:
        for fc in list(rig.animation_data.drivers):
            if f'constraints["{CONSTRAINT}"]' in fc.data_path:
                rig.animation_data.drivers.remove(fc)
    for pb in rig.pose.bones:
        for constraint in list(pb.constraints):
            if constraint.name.startswith(CONSTRAINT) and constraint.type == 'COPY_TRANSFORMS':
                pb.constraints.remove(constraint)
    bridge = bpy.data.objects.get(state.get('bridge') or '')
    if bridge is not None and bridge.get('kkbridge_toma_de') == rig.name:
        armature = bridge.data
        bpy.data.objects.remove(bridge, do_unlink=True)
        if armature.users == 0:
            bpy.data.armatures.remove(armature)
    if state.get('disconnected'):
        studio_motion().set_connected(context, rig, state['disconnected'], True)
    if 'rig_action' in state:
        restore_action(rig, state['rig_action'])
    for name, mode in state.get('rotation_modes', {}).items():
        if name in rig.pose.bones:
            rig.pose.bones[name].rotation_mode = mode
    for obj_name, saved, values in state.get('keys', []):
        obj = bpy.data.objects.get(obj_name)
        keys = obj.data.shape_keys if obj else None
        if keys is None:
            continue
        restore_action(keys, saved)
        for key_name, value in values.items():
            if key_name in keys.key_blocks:
                keys.key_blocks[key_name].value = value
    for obj_name, materials in state.get('materials', []):
        obj = bpy.data.objects.get(obj_name)
        if obj is None:
            continue
        for slot, material_name in zip(obj.material_slots, materials):
            slot.material = bpy.data.materials.get(material_name) if material_name else None
    for material_name in state.get('created_materials', []):
        material = bpy.data.materials.get(material_name)
        if material is not None and material.users == 0:
            bpy.data.materials.remove(material)
    for obj_name, modifier_name, viewport, render in state.get('uv_warps', []):
        obj = bpy.data.objects.get(obj_name)
        modifier = obj.modifiers.get(modifier_name) if obj else None
        if modifier is not None:
            modifier.show_viewport, modifier.show_render = viewport, render
    for action_name in state.get('created_actions', []):
        action = bpy.data.actions.get(action_name)
        if action is not None and action.users == 0:
            bpy.data.actions.remove(action)
    for obj_name, data_path in state.get('muted_face_control', []):
        obj = bpy.data.objects.get(obj_name)
        keys = obj.data.shape_keys if obj else None
        fc = keys.animation_data.drivers.find(data_path) if keys and keys.animation_data else None
        if fc is not None:
            fc.mute = False
    if 'scale' in state:
        rig.scale = state['scale']
    if 'source_json' in state:
        if state['source_json'] is None:
            rig.pop(SOURCE_JSON, None)
        else:
            rig[SOURCE_JSON] = state['source_json']
    if 'scene' in state:
        scene = context.scene
        fps, base, start, end, current = state['scene']
        scene.render.fps, scene.render.fps_base = fps, base
        scene.frame_start, scene.frame_end = start, end
        scene.frame_set(current)
    for key in (STATE, PROP):
        rig.pop(key, None)
    character_face.still(rig)
    context.view_layer.update()


def apply_take(context, rig, take_path, reference_path):
    if context.mode != 'OBJECT':
        raise ValueError('Switch to Object Mode before applying the take.')
    if rig.get('kkbp_studio_motion_helper') is not None:
        raise ValueError('This rig has a .kkmotion capture. Remove it first with "Remove CharaStudio capture".')
    path = Path(bpy.path.abspath(take_path))
    if path.suffix.lower() == '.vmd':
        path = path.with_suffix('.kkface.json')
    if not path.name.endswith('.kkface.json') or not path.is_file():
        raise ValueError('Choose the .kkface.json of the take, or its .vmd with the .kkface.json next to it.')
    reference = Path(bpy.path.abspath(reference_path))
    if reference.name != EDIT_BONES or not reference.is_file():
        raise ValueError('Missing ' + EDIT_BONES + ' of the KKBP export of this character.')
    if not (reference.parent / 'model.pmx').is_file():
        raise ValueError('model.pmx is missing next to ' + EDIT_BONES + '.')
    items = {item['boneName']: item for item in json.loads(reference.read_text(encoding='utf-8-sig'))}
    rest, delta = rest_frames(rig, items)
    missing = sorted(target for target, _ in follow_pairs(rig) if target not in rig.data.bones)
    pairs = [(target, source) for target, source in follow_pairs(rig)
             if target in rig.data.bones and source in rest]
    if len(pairs) < 40:
        raise ValueError('This rig does not have the expected KKBP Rigify bones (missing: ' + ', '.join(missing[:6]) + ').')

    if rig.get(STATE):
        remove_take(context, rig)
    state = {'created_actions': [], 'keys': [], 'uv_warps': [], 'materials': [], 'created_materials': []}
    take = path.name[:-len('.kkface.json')]
    try:
        state['muted_face_control'] = []
        for obj, fc in face_control_drivers(rig):
            if not fc.mute:
                fc.mute = True
                state['muted_face_control'].append([obj.name, fc.data_path])
        state['source_json'] = rig.get(SOURCE_JSON)
        rig[SOURCE_JSON] = str(reference)
        data = face_companion.load(path, rig)
        if not data.get('bodyCapture'):
            raise ValueError('This take is from before October 31 and does not have the exact body. '
                             'Export it again with KKBridge (Export Timeline to VMD).')
        end = data['_frames'][-1]
        # KKBP's model shift also applies to the face calibration.
        for row in data['_rest'].values():
            values = row['worldTransform']
            values[3], values[7], values[11] = values[3] + delta.x, values[7] + delta.y, values[11] + delta.z

        # Size in the scene relative to the exported character.
        scale = data['samples'][0]['body']['root']['lossyScale'][0] / items['cf_n_height']['worldScale'][0]
        state['scale'] = list(rig.scale)
        rig.scale = (scale, scale, scale)
        context.view_layer.update()
        frames = body_poses(data, rig.matrix_world.inverted())
        add_spine02(frames, rest)
        if JOINTS in rig:
            add_limbs(frames, rest)
        pairs = [(target, source) for target, source in pairs if source in frames[0]]
        sources = sorted({source for _, source in pairs} | {n for n in frames[0] if n in rest})

        bridge_name = f'{rig.name} · KKBridge take'
        bridge = build_bridge(context, rig, rest, pairs, sources, bridge_name)
        state['bridge'] = bridge.name
        state['created_actions'].append(animate_bridge(bridge, rest, frames, sources, f'{take} · puente').name)
        state['disconnected'] = studio_motion().set_connected(context, rig, [t for t, _ in pairs], False)
        add_constraints(rig, bridge, pairs)

        # Facial bones, in a new action of the rig.
        state['rig_action'] = remember_action(rig)
        modes = {pb.name: pb.rotation_mode for pb in rig.pose.bones}
        action, bag = new_channelbag(rig, 'OBJECT', f'{take} · face')
        state['created_actions'].append(action.name)
        face_bones = face_companion.apply_bones(
            rig, data, lambda path_, index, values: write_curve(bag, path_, index, values), end)
        state['rotation_modes'] = {n: m for n, m in modes.items() if rig.pose.bones[n].rotation_mode != m}

        # Expressions: original PMX morphs restored as KKR_ keys, animated per frame.
        morphs = face_companion.native_morphs(data, {})
        comic = special_eyes(data, reference)
        restored = 0
        for obj in rig_meshes(rig):
            keys = obj.data.shape_keys
            if not keys or not (obj.get('body') or any(k.name.startswith(FACE_KEYS) for k in keys.key_blocks)):
                continue
            result = raw_face.prepare(obj, rig, morphs)
            linked = {fc.data_path for fc in keys.animation_data.drivers if not fc.mute} if keys.animation_data else set()
            switches = [(keys.key_blocks[name].path_from_id('value'), values)
                        for name, values in comic.items() if name in keys.key_blocks
                        and keys.key_blocks[name].path_from_id('value') not in linked]
            if not result['targets'] and not switches:
                continue
            state['keys'].append([obj.name, remember_action(keys), {k.name: k.value for k in keys.key_blocks}])
            for key in keys.key_blocks:
                if key.name.startswith(FACE_KEYS + ('KKR_',)):
                    key.value = 0
            action, key_bag = new_channelbag(keys, 'KEY', f'{take} · {obj.name}')
            state['created_actions'].append(action.name)
            for path_, values in switches:
                write_curve(key_bag, path_, 0, values, 'CONSTANT')
            for source, target in result['targets'].items():
                if source in morphs:
                    write_curve(key_bag, keys.key_blocks[target].path_from_id('value'), 0,
                                sample_native(morphs[source], end))
                    restored += 1

        # Iris: the game's UV offsets on copies of the eye materials; KKBP's UV warp off.
        snapshot = face_companion.snapshot_materials(rig)
        state['materials'] = [[obj.name, [m.name if m else None for m in materials]]
                              for obj, materials in snapshot['slots']]
        data['_eye_drawings'] = character_face.eye_drawings(reference.parent)
        face_companion.apply_materials(rig, data, snapshot)
        state['created_materials'] = [m.name for m in snapshot['created']]
        for obj in rig_meshes(rig):
            for modifier in obj.modifiers:
                if modifier.type == 'UV_WARP' and (modifier.show_viewport or modifier.show_render):
                    state['uv_warps'].append([obj.name, modifier.name, modifier.show_viewport, modifier.show_render])
                    modifier.show_viewport = modifier.show_render = False

        scene = context.scene
        state['scene'] = [scene.render.fps, scene.render.fps_base, scene.frame_start, scene.frame_end, scene.frame_current]
        scene.render.fps, scene.render.fps_base = 30, 1.0
        scene.frame_start, scene.frame_end = 0, end
        report = face_companion.report(data)
        state['take'] = str(path)
        state['summary'] = {'frames': end + 1, 'bones': len(pairs), 'face_bones': face_bones,
                            'expressions': restored, 'iris': report.get('animatedIrisMaterials', 0),
                            'scale': round(scale, 4), 'missing': missing}
        rig[STATE] = json.dumps(state, ensure_ascii=False)
        rig[EXPORT] = str(reference)  # remembered for the next take, also after "Remove take"
        character_face.animate(rig)   # when it already has Studio's materials
        scene.frame_set(0)
        return state['summary']
    except Exception:
        remove_take(context, rig, state)
        raise


def known_export(context, rig):
    """KK_EditBoneInfo.json of this rig's KKBP export, when it can be known."""
    remembered = rig.get(EXPORT)
    if remembered and Path(remembered).is_file():
        return remembered
    settings = getattr(context.scene, 'kkbp', None)
    if settings and settings.import_dir and rig.get('name') == settings.character_name:
        path = Path(bpy.path.abspath(settings.import_dir)) / EDIT_BONES
        if path.is_file():
            return str(path)
        from .game_paths import game_folder                  # the game was moved to another drive
        path = game_folder() / 'Export_PMX' / Path(settings.import_dir.replace('\\', '/')).name / EDIT_BONES
        if path.is_file():
            return str(path)
    return ''


def default_folder(context):
    settings = getattr(context.scene, 'kkbp', None)
    if settings and settings.import_dir:
        for parent in Path(bpy.path.abspath(settings.import_dir)).parents:
            if parent.name == 'Export_PMX':
                out = parent.parent / 'BepInEx' / 'plugins' / 'KKBridge' / 'out'
                if out.is_dir():
                    return out
    from .game_paths import game_folder
    out = game_folder() / 'BepInEx/plugins/KKBridge/out'
    if out.is_dir():
        return out
    return None


class KKBRIDGE_OT_apply_take_kkbp(bpy.types.Operator, ImportHelper):
    bl_idname = 'kkbridge.apply_take_kkbp'
    bl_label = 'Apply take to this KKBP character'
    bl_description = ('Moves the KKBP character with a KKBridge take (exact body, face, '
                      'place and size in the scene), without copying the character')
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = '.json'
    filter_glob: bpy.props.StringProperty(default='*.kkface.json;*.vmd', options={'HIDDEN'})
    reference: bpy.props.StringProperty(name='KKBP export', subtype='FILE_PATH',
                                        description=EDIT_BONES + ' of the KKBP export of this character')

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and kkbp_rig(context) is not None

    def invoke(self, context, event):
        rig = kkbp_rig(context)
        self.reference = known_export(context, rig) or self.reference
        folder = default_folder(context)
        if folder is not None and not self.filepath:
            self.filepath = str(folder) + '/'
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def draw(self, context):
        self.layout.label(text='Choose the .kkface.json of the take', icon='FILE')
        self.layout.prop(self, 'reference')

    def execute(self, context):
        rig = kkbp_rig(context)
        try:
            summary = apply_take(context, rig, self.filepath, self.reference)
        except Exception as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        from . import studio_scenery
        if studio_scenery.scenario_tree(context.scene)[0]:
            studio_scenery.sync_light_layers(context.scene)
        context.view_layer.objects.active = rig
        rig.select_set(True)
        self.report({'INFO'}, f"Take applied: {summary['frames']} frames, {summary['bones']} body bones, "
                              f"{summary['face_bones']} face bones, {summary['expressions']} expressions, "
                              f"size {summary['scale']}. Press Space to play.")
        return {'FINISHED'}


class KKBRIDGE_OT_remove_take_kkbp(bpy.types.Operator):
    bl_idname = 'kkbridge.remove_take_kkbp'
    bl_label = 'Remove take'
    bl_description = 'Leaves the KKBP character as it was before applying the take'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        rig = kkbp_rig(context)
        return context.mode == 'OBJECT' and rig is not None and bool(rig.get(STATE))

    def execute(self, context):
        remove_take(context, kkbp_rig(context))
        self.report({'INFO'}, 'Take removed.')
        return {'FINISHED'}


def draw(layout, context):
    box = layout.box()
    box.label(text='Take on KKBP character (new)', icon='ARMATURE_DATA')
    rig = kkbp_rig(context)
    if rig is None:
        box.label(text='Select the rig of a KKBP character.')
        return
    gallery.button(box, 'TAKE')
    raw = rig.get(STATE)
    if not raw:
        box.operator(KKBRIDGE_OT_apply_take_kkbp.bl_idname, icon='IMPORT')
        return
    state = json.loads(raw)
    summary = state.get('summary', {})
    box.label(text=Path(state.get('take', '')).name, icon='CHECKMARK')
    box.label(text=f"{summary.get('frames', 0)} frames · size {summary.get('scale', 1)}")
    box.label(text=f"Face: {summary.get('face_bones', 0)} bones, {summary.get('expressions', 0)} expressions, "
                   f"{summary.get('iris', 0)} eyes")
    if summary.get('missing'):
        box.label(text=f"{len(summary['missing'])} bone(s) of the rig not found", icon='ERROR')
    box.prop(rig, f'["{PROP}"]', text='Follow the take', slider=True)
    row = box.row()
    row.operator(KKBRIDGE_OT_apply_take_kkbp.bl_idname, text='Change take', icon='FILE_REFRESH')
    row.operator(KKBRIDGE_OT_remove_take_kkbp.bl_idname, icon='X')


CLASSES = (KKBRIDGE_OT_apply_take_kkbp, KKBRIDGE_OT_remove_take_kkbp)
