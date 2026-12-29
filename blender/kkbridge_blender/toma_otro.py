"""Apply a KKBridge take to a character that is not from Koikatsu (D.Va, any humanoid).

A "source" armature replays the take: one bone per body role (hips, spine,
arms, fingers, legs), in the Koikatsu T-pose of the exported character, scaled
to the target's leg length. Match the hips in rest space so Child Of does
not rotate an initial offset. Keep the captured world hip position on every
frame, independently of the target's proportions and object transform (only
converted to the target's unit when it is not built in metres).

The target follows that armature with KKBP Extras' skeleton adaptation
(adapt_skeleton.build_from): automatic bone detection, A-pose/T-pose alignment
and IK switched off while following. The face comes from the expression table
(cara_kk). "Remove take" undoes all of it.
"""
import importlib
import json
import re
from pathlib import Path

import bpy
from bpy_extras.io_utils import ImportHelper
from mathutils import Matrix, Vector

from . import cara_kk, gallery, toma_kkbp

STATE = 'kkbridge_toma_otro'
SOURCE_TAG = 'kkbridge_fuente_de'
EDIT_BONES = toma_kkbp.EDIT_BONES


def adapt():
    return importlib.import_module('bl_ext.user_default.kkbp.extras.adapt_skeleton')


def role_sources():
    """adapt_skeleton role -> Unity bone recorded by KKBridge."""
    roles = {'hips': 'cf_j_hips', 'spine': 'cf_j_spine01', 'chest': 'cf_j_spine02', 'upper_chest': 'cf_j_spine03',
             'neck': 'cf_j_neck', 'head': 'cf_j_head'}
    for s in ('L', 'R'):
        roles.update({f'shoulder.{s}': f'cf_j_shoulder_{s}', f'upper_arm.{s}': f'cf_d_arm01_{s}',
                      f'lower_arm.{s}': f'cf_j_forearm01_{s}', f'hand.{s}': f'cf_j_hand_{s}',
                      f'thigh.{s}': f'cf_d_thigh01_{s}', f'shin.{s}': f'cf_j_leg01_{s}',
                      f'foot.{s}': f'cf_j_leg03_{s}', f'toe.{s}': f'cf_j_toes_{s}'})
        roles.update({f'thumb{i}.{s}': f'cf_j_thumb0{i + 1}_{s}' for i in range(3)})
        for key in ('index', 'middle', 'ring', 'little'):
            roles.update({f'{key}{i}.{s}': f'cf_j_{key}0{i}_{s}' for i in (1, 2, 3)})
    return roles


ROLE_UNITY = role_sources()


def next_role(role):
    """The joint a role's bone points to, for bone directions in the source armature."""
    chain = {'hips': 'spine', 'spine': 'chest', 'chest': 'upper_chest', 'upper_chest': 'neck', 'neck': 'head'}
    if role in chain:
        return chain[role]
    if '.' not in role:
        return None  # the head: nothing above it
    base, side = role.rsplit('.', 1)
    limbs = {'shoulder': 'upper_arm', 'upper_arm': 'lower_arm', 'lower_arm': 'hand', 'hand': 'middle1',
             'thigh': 'shin', 'shin': 'foot', 'foot': 'toe', 'thumb0': 'thumb1', 'thumb1': 'thumb2'}
    if base in limbs:
        return f'{limbs[base]}.{side}'
    match = re.fullmatch(r'(index|middle|ring|little)([12])', base)
    return f'{match.group(1)}{int(match.group(2)) + 1}.{side}' if match else None


def norm(text):
    return re.sub(r'[\s_\-・.]+', '', str(text)).casefold()


def take_character(path):
    stem = Path(path).name
    for suffix in ('.kkface.json', '.vmd'):
        if stem.lower().endswith(suffix):
            stem = stem[:-len(suffix)]
            break
    match = re.fullmatch(r'\d+_(.*?)_?timeline', stem)
    return (match.group(1).strip() if match else stem) or stem


def takes_folder(context):
    """KKBridge's out folder, where "Export Timeline to VMD" leaves the takes."""
    folder = toma_kkbp.default_folder(context)
    if folder is not None:
        return folder
    for root in export_roots(context):
        out = root.parent / 'BepInEx' / 'plugins' / 'KKBridge' / 'out'
        if out.is_dir():
            return out
    return None


def export_roots(context):
    roots = []
    settings = getattr(context.scene, 'kkbp', None)
    if settings and settings.import_dir:
        for parent in Path(bpy.path.abspath(settings.import_dir)).parents:
            if parent.name == 'Export_PMX':
                roots.append(parent)
                break
    from .rutas import game_folder
    detected = game_folder() / 'Export_PMX'
    if detected.is_dir() and detected not in roots:
        roots.append(detected)
    try:
        game = importlib.import_module('bl_ext.user_default.kkbp.extras.studio_motion').DEFAULT_GAME
        if (game / 'Export_PMX').is_dir() and game / 'Export_PMX' not in roots:
            roots.append(game / 'Export_PMX')
    except (ImportError, AttributeError):
        pass
    return roots


def find_source_export(context, take_path):
    """KK_EditBoneInfo.json of the newest KKBP export named like the take's character."""
    wanted = norm(take_character(take_path))
    found = []
    for root in export_roots(context):
        for folder in root.iterdir():
            label = re.sub(r'^(\d+_)?(Studio_)?', '', folder.name)
            if folder.is_dir() and norm(label) == wanted and (folder / EDIT_BONES).is_file():
                found.append(folder)
    return str(max(found, key=lambda p: p.name) / EDIT_BONES) if found else ''


def is_helper(obj):
    return bool(obj.get('kkbridge_toma_de') or obj.get(SOURCE_TAG) or obj.get('kkbp_adapt_target') or obj.hide_select)


def target_armature(context):
    obj = context.view_layer.objects.active
    if obj is not None and obj.type == 'MESH':
        obj = obj.find_armature() or obj.parent
    if obj is None or obj.type != 'ARMATURE' or obj.get('rig') or is_helper(obj):
        return None
    return obj


def build_source(context, target, doc, items, mapping, name):
    """Armature that replays the take in the target's size.
    Returns (object, leg scale, action)."""
    rest_unity = {}
    for unity in set(ROLE_UNITY.values()):
        if unity in items:
            location, rotation, _ = toma_kkbp.matrix16(items[unity]['worldTransform']).decompose()
            rest_unity[unity] = (location, rotation)
    tw = target.matrix_world
    th = lambda role: tw @ target.data.bones[mapping[role][0]].head_local
    kk = lambda role: rest_unity[ROLE_UNITY[role]][0]
    scale = 1.0
    if all(r in mapping for r in ('thigh.L', 'shin.L', 'foot.L')):
        length = (th('thigh.L') - th('shin.L')).length + (th('shin.L') - th('foot.L')).length
        kk_length = (kk('thigh.L') - kk('shin.L')).length + (kk('shin.L') - kk('foot.L')).length
        scale = length / kk_length
    hip = ROLE_UNITY['hips']
    if hip not in rest_unity:
        raise ValueError('The hips are missing in the reference export.')
    offset = th('hips') - scale * kk('hips')
    rest = {unity: Matrix.LocRotScale(offset + location * scale, rotation, None)
            for unity, (location, rotation) in rest_unity.items()}
    frames = toma_kkbp.body_poses(doc, Matrix.Identity(4))
    scene_scale = doc['samples'][0]['body']['root']['lossyScale'][0] / items['cf_n_height']['worldScale'][0]
    ratio = scale / scene_scale
    # The take is in metres. A character built in another unit (centimetres: scale around 100)
    # needs the captured hip position in its own unit too; otherwise it sinks to the floor.
    unit = 1.0 if 1 / 3 < scale < 3 else scale
    for index, pose in enumerate(frames):
        if hip not in pose:
            raise ValueError(f'The hips are missing on frame {index} of the take.')
        pivot = pose[hip].translation.copy()
        for bone, matrix in pose.items():
            if bone in (hip, 'cf_n_height'):
                matrix.translation = matrix.translation * unit
            else:
                matrix.translation = pivot * unit + (matrix.translation - pivot) * ratio
    toma_kkbp.add_spine02(frames, rest)
    roles = [role for role, unity in ROLE_UNITY.items() if unity in rest and unity in frames[0]]

    armature = bpy.data.armatures.new(name)
    armature.display_type = 'STICK'
    source = bpy.data.objects.new(name, armature)
    (target.users_collection[0] if target.users_collection else context.scene.collection).objects.link(source)
    source[SOURCE_TAG] = target.name
    source.hide_render = True
    view = context.view_layer
    selected, active = tuple(context.selected_objects), view.objects.active
    try:
        for obj in selected:
            obj.select_set(False)
        view.objects.active = source
        source.select_set(True)
        bpy.ops.object.mode_set(mode='EDIT')
        heads = {role: rest[ROLE_UNITY[role]].translation for role in roles}
        for role in roles:
            bone = armature.edit_bones.new(role)
            bone.head = heads[role]
            following = next_role(role)
            if following in heads and (heads[following] - heads[role]).length > 1e-4:
                bone.tail = heads[following]
            elif role in ('head', 'neck', 'hips'):
                bone.tail = heads[role] + Vector((0, 0, .1 * scale))
            else:
                parent = next((r for r in roles if next_role(r) == role), None)
                direction = (heads[role] - heads[parent]) if parent else Vector((0, 0, .05))
                if direction.length < 1e-6:
                    direction = Vector((0, 0, .05))
                bone.tail = heads[role] + direction.normalized() * max(.02 * scale, direction.length * .5)
        bpy.ops.object.mode_set(mode='OBJECT')
    except Exception:
        if source.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        bpy.data.objects.remove(source, do_unlink=True)
        if armature.users == 0:
            bpy.data.armatures.remove(armature)
        raise
    finally:
        for obj in selected:
            obj.select_set(True)
        view.objects.active = active
    source.select_set(False)

    action, bag = toma_kkbp.new_channelbag(source, 'OBJECT', f"{doc['_take']} · fuente")
    for role in roles:
        unity = ROLE_UNITY[role]
        bone_rest = source.data.bones[role].matrix_local
        inverse, turn = bone_rest.inverted(), rest[unity].to_quaternion().inverted() @ bone_rest.to_quaternion()
        pb = source.pose.bones[role]
        pb.rotation_mode = 'QUATERNION'
        locations, rotations, previous = [], [], None
        for pose in frames:
            world = Matrix.LocRotScale(pose[unity].translation, pose[unity].to_quaternion() @ turn, None)
            location, rotation, _ = (inverse @ world).decompose()
            if previous is not None:
                rotation.make_compatible(previous)
            previous = rotation
            locations.append(location)
            rotations.append(rotation)
        for i in range(3):
            toma_kkbp.write_curve(bag, pb.path_from_id('location'), i, [v[i] for v in locations])
        for i in range(4):
            toma_kkbp.write_curve(bag, pb.path_from_id('rotation_quaternion'), i, [q[i] for q in rotations])
    return source, scale, action


def remove_take_other(context, target, state=None):
    if state is None:
        state = json.loads(target.get(STATE, '{}'))
    a = adapt()
    if target.get(a.K_PROXY) is not None or target.get(a.K_BRIDGE) is not None:
        a.remove_adaptation(target)
    source = bpy.data.objects.get(state.get('source') or '')
    if source is not None and source.get(SOURCE_TAG) == target.name:
        armature = source.data
        bpy.data.objects.remove(source, do_unlink=True)
        if armature.users == 0:
            bpy.data.armatures.remove(armature)
    cara_kk.unbake(target, state.get('face', {}), toma_kkbp.restore_action)
    for name in state.get('created_actions', []):
        action = bpy.data.actions.get(name)
        if action is not None and action.users == 0:
            bpy.data.actions.remove(action)
    if 'scene' in state:
        scene = context.scene
        fps, base, start, end, current = state['scene']
        scene.render.fps, scene.render.fps_base = fps, base
        scene.frame_start, scene.frame_end = start, end
        scene.frame_set(current)
    target.pop(STATE, None)
    context.view_layer.update()


def load_take(path):
    path = Path(bpy.path.abspath(path))
    if path.suffix.lower() == '.vmd':
        path = path.with_suffix('.kkface.json')
    if not path.name.endswith('.kkface.json') or not path.is_file():
        raise ValueError('Choose the .kkface.json of the take, or its .vmd with the .kkface.json next to it.')
    doc = json.loads(path.read_text(encoding='utf-8-sig'))
    if not doc.get('bodyCapture'):
        raise ValueError('This take is from before October 31 and does not have the exact body. Export it again.')
    doc['_take'] = path.name[:-len('.kkface.json')]
    return path, doc


def leave_pose_mode(context):
    """Many characters are saved in Pose Mode; the take works in Object Mode."""
    if context.mode == 'POSE':
        bpy.ops.object.mode_set(mode='OBJECT')


def apply_take_other(context, target, take_path, reference_path=''):
    leave_pose_mode(context)
    if context.mode != 'OBJECT':
        raise ValueError('Switch to Object Mode before applying the take.')
    path, doc = load_take(take_path)
    reference = Path(bpy.path.abspath(reference_path)) if reference_path else None
    if reference is None or not reference.is_file():
        found = find_source_export(context, path)
        if not found:
            raise ValueError(f'The KKBP export of "{take_character(path)}" was not found in Export_PMX. '
                             f'Choose it with the folder of "Export" ({EDIT_BONES}).')
        reference = Path(found)
    items = {item['boneName']: item for item in json.loads(reference.read_text(encoding='utf-8-sig'))}
    a = adapt()
    if target.get(STATE):
        remove_take_other(context, target)
    if len(target.kkbp_adapt_items):
        mapping = a.items_to_map(target)
    else:
        mapping, _ = a.detect(target)
        a.map_to_items(target, mapping)
    mapping = {role: bones for role, bones in mapping.items() if bones}
    if 'hips' not in mapping:
        raise ValueError('The hips of this character were not found. Check "Character bones".')

    state = {'created_actions': []}
    try:
        source, scale, action = build_source(context, target, doc, items, mapping,
                                                   f'{target.name} · fuente KKBridge')
        state['source'] = source.name
        state['created_actions'].append(action.name)
        a.remove_adaptation(target)
        role_src = {bone.name: bone.name for bone in source.data.bones}
        mapping = a.filter_mapping(target, mapping, role_src, source)
        driven, notes = a.build_from(context, target, source, mapping, role_src)
        context.view_layer.objects.active = target
        source.select_set(False)
        target.select_set(True)
        source.hide_set(True)

        if not len(target.kkbridge_cara):
            cara_kk.fill_table(target)
        state['face'] = cara_kk.bake(context, target, doc, reference.parent, toma_kkbp.new_channelbag,
                                     toma_kkbp.write_curve, toma_kkbp.remember_action)
        missing = cara_kk.gaps(target)
        if missing:
            notes.append(f"Face parts not recognised: {', '.join(missing)}. Choose them in the face table.")
        scene = context.scene
        state['scene'] = [scene.render.fps, scene.render.fps_base, scene.frame_start, scene.frame_end,
                          scene.frame_current]
        end = len(doc['samples']) - 1
        scene.render.fps, scene.render.fps_base = 30, 1.0
        scene.frame_start, scene.frame_end = 0, end
        state['take'] = str(path)
        state['reference'] = str(reference)
        state['summary'] = {'frames': end + 1, 'bones': driven, 'scale': round(scale, 3),
                            'shapes': state['face']['summary']['shapes'],
                            'face_bones': state['face']['summary']['bones'], 'notes': notes}
        target[STATE] = json.dumps(state, ensure_ascii=False)
        # The panel shows what was applied (the take's update looks for an export,
        # so the one actually used goes last).
        target.kkbridge_otro_toma = str(path)
        target.kkbridge_otro_export = str(reference)
        scene.frame_set(0)
        return state['summary']
    except Exception:
        remove_take_other(context, target, state)
        raise


def rebake_face(context, target):
    state = json.loads(target.get(STATE, '{}'))
    if not state.get('take'):
        raise ValueError('First apply a take to this character.')
    _, doc = load_take(state['take'])
    cara_kk.unbake(target, state.get('face', {}), toma_kkbp.restore_action)
    state['face'] = cara_kk.bake(context, target, doc, Path(state['reference']).parent, toma_kkbp.new_channelbag,
                                 toma_kkbp.write_curve, toma_kkbp.remember_action)
    state['summary']['shapes'] = state['face']['summary']['shapes']
    state['summary']['face_bones'] = state['face']['summary']['bones']
    target[STATE] = json.dumps(state, ensure_ascii=False)
    context.scene.frame_set(context.scene.frame_current)
    return state['summary']


def take_changed(self, context):
    """Choosing a take looks for its character's KKBP export by name."""
    if self.kkbridge_otro_toma:
        self.kkbridge_otro_export = find_source_export(context, self.kkbridge_otro_toma)


class KKBRIDGE_OT_choose_take_other(bpy.types.Operator, ImportHelper):
    bl_idname = 'kkbridge.choose_take_other'
    bl_label = 'Choose the take'
    bl_description = 'Choose the .kkface.json of the take (KKBridge\'s out folder). Its export is found by itself'
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = '.json'
    filter_glob: bpy.props.StringProperty(default='*.kkface.json;*.vmd', options={'HIDDEN'})

    @classmethod
    def poll(cls, context):
        return target_armature(context) is not None

    def invoke(self, context, event):
        current = target_armature(context).kkbridge_otro_toma
        folder = Path(bpy.path.abspath(current)).parent if current else takes_folder(context)
        if folder is not None and Path(folder).is_dir():
            self.filepath = str(folder) + '/'
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        target = target_armature(context)
        path = Path(self.filepath)
        if path.suffix.lower() == '.vmd':
            path = path.with_suffix('.kkface.json')
        if not path.name.endswith('.kkface.json') or not path.is_file():
            self.report({'ERROR'}, 'Choose the .kkface.json of the take (or its .vmd, with the .kkface.json next to it).')
            return {'CANCELLED'}
        target.kkbridge_otro_toma = str(path)
        export = target.kkbridge_otro_export
        if export:
            self.report({'INFO'}, f'Take of {take_character(path)}. Export: {Path(export).parent.name}.')
        else:
            self.report({'WARNING'}, f'The KKBP export of "{take_character(path)}" was not found. '
                                     'Choose it with the folder of "Export".')
        return {'FINISHED'}


class KKBRIDGE_OT_choose_export_other(bpy.types.Operator, ImportHelper):
    bl_idname = 'kkbridge.choose_export_other'
    bl_label = 'Choose the export'
    bl_description = (f'Choose the {EDIT_BONES} of the KKBP export (Export_PMX folder) of the Koikatsu '
                      'character that made the take')
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = '.json'
    filter_glob: bpy.props.StringProperty(default=EDIT_BONES, options={'HIDDEN'})

    @classmethod
    def poll(cls, context):
        return target_armature(context) is not None

    def invoke(self, context, event):
        current = target_armature(context).kkbridge_otro_export
        roots = export_roots(context)
        folder = Path(bpy.path.abspath(current)).parent if current else (roots[0] if roots else None)
        if folder is not None and Path(folder).is_dir():
            self.filepath = str(folder) + '/'
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        path = Path(self.filepath)
        if path.is_dir():
            path = path / EDIT_BONES
        if path.name != EDIT_BONES or not path.is_file():
            self.report({'ERROR'}, f'Choose the {EDIT_BONES} of the folder of the character in Export_PMX.')
            return {'CANCELLED'}
        target_armature(context).kkbridge_otro_export = str(path)
        return {'FINISHED'}


class KKBRIDGE_OT_apply_take_other(bpy.types.Operator):
    bl_idname = 'kkbridge.apply_take_other'
    bl_label = 'Apply take'
    bl_description = ('Makes this character (not from Koikatsu) dance the chosen take: exact body '
                      'fitted to its proportions, in its place of the scene, and the face with the expression table')
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        target = target_armature(context)
        if target is None or context.mode not in {'OBJECT', 'POSE'}:
            return False
        if not target.kkbridge_otro_toma:
            cls.poll_message_set('First choose the take (.kkface.json) with its folder button')
            return False
        return True

    def execute(self, context):
        target = target_armature(context)
        try:
            summary = apply_take_other(context, target, target.kkbridge_otro_toma, target.kkbridge_otro_export)
        except Exception as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        self.report({'INFO'}, f"Take applied: {summary['frames']} frames, {summary['bones']} bones follow the "
                              f"body, {summary['shapes']} expressions and {summary['face_bones']} face bones. "
                              f"Press Space to play.")
        return {'FINISHED'}


class KKBRIDGE_OT_remove_take_other(bpy.types.Operator):
    bl_idname = 'kkbridge.remove_take_other'
    bl_label = 'Remove take'
    bl_description = 'Brings the character back to how it was before applying the take'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        target = target_armature(context)
        return context.mode in {'OBJECT', 'POSE'} and target is not None and bool(target.get(STATE))

    def execute(self, context):
        target = target_armature(context)
        leave_pose_mode(context)
        remove_take_other(context, target)
        self.report({'INFO'}, 'Take removed.')
        return {'FINISHED'}


class KKBRIDGE_OT_rebake_face_other(bpy.types.Operator):
    bl_idname = 'kkbridge.rebake_face_other'
    bl_label = 'Apply the table to the face'
    bl_description = 'Writes the face of the take again with the current expression table'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        target = target_armature(context)
        return context.mode in {'OBJECT', 'POSE'} and target is not None and bool(target.get(STATE))

    def execute(self, context):
        target, posing = target_armature(context), context.mode == 'POSE'
        leave_pose_mode(context)
        try:
            summary = rebake_face(context, target)
        except Exception as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        finally:
            if posing:      # the table is adjusted in Pose Mode
                bpy.ops.object.mode_set(mode='POSE')
        self.report({'INFO'}, f"Face applied: {summary['shapes']} expressions and {summary['face_bones']} bones.")
        return {'FINISHED'}


def draw(layout, context):
    target = target_armature(context)
    if target is None:
        return False
    box = layout.box()
    box.label(text=f'Take on {target.name}', icon='OUTLINER_OB_ARMATURE')
    gallery.button(box, 'TAKE')
    raw = target.get(STATE)
    take, export = target.kkbridge_otro_toma, target.kkbridge_otro_export
    col = box.column(align=True)
    row = col.row(align=True)
    row.label(text=Path(take).name if take else 'Choose the take (.kkface.json)', icon='FILE' if take else 'TRIA_RIGHT')
    row.operator(KKBRIDGE_OT_choose_take_other.bl_idname, text='', icon='FILEBROWSER')
    row = col.row(align=True)
    if export:
        row.label(text='Export: ' + Path(export).parent.name, icon='CHECKMARK')
    elif take:
        row.label(text='Export: not found, choose it', icon='ERROR')
    else:
        row.label(text='Export: found by itself', icon='FILE_FOLDER')
    row.operator(KKBRIDGE_OT_choose_export_other.bl_idname, text='', icon='FILEBROWSER')
    if raw:
        state = json.loads(raw)
        summary = state.get('summary', {})
        box.label(text=f"Applied: {summary.get('frames', 0)} frames · {summary.get('bones', 0)} bones · "
                       f"scale {summary.get('scale', 1)}", icon='CHECKMARK')
        if summary.get('floor'):
            box.label(text=f"Feet on the ground: lowered {summary['floor']} cm (Koikatsu shoes)", icon='INFO')
        for note in summary.get('notes', [])[:4]:
            for i in range(0, len(note), 60):
                box.label(text=note[i:i + 60], icon='BLANK1' if i else 'INFO')
        prop = adapt().PROP
        if prop in target:
            box.prop(target, f'["{prop}"]', text='Follow the take', slider=True)
        row = box.row(align=True)
        row.operator(KKBRIDGE_OT_apply_take_other.bl_idname, text='Apply again', icon='FILE_REFRESH')
        row.operator(KKBRIDGE_OT_remove_take_other.bl_idname, icon='X')
    else:
        box.operator(KKBRIDGE_OT_apply_take_other.bl_idname, icon='PLAY')
    cara_kk.draw_table(box, target)
    if raw:
        box.operator(KKBRIDGE_OT_rebake_face_other.bl_idname, icon='SHAPEKEY_DATA')
    items = getattr(target, 'kkbp_adapt_items', ())
    if len(items):
        bones = box.box()
        bones.prop(target, 'kkbridge_otro_huesos', emboss=False,
                   icon='TRIA_DOWN' if target.kkbridge_otro_huesos else 'TRIA_RIGHT',
                   text=f'Character bones ({sum(bool(item.bone) for item in items)} detected)')
        if target.kkbridge_otro_huesos:
            col = bones.column(align=True)
            for item in items:
                col.prop_search(item, 'bone', target.data, 'bones', text=item.label)
            bones.label(text='If you change any, press "Apply again".')
    return True


def register_props():
    bpy.types.Object.kkbridge_otro_toma = bpy.props.StringProperty(
        name='Take', update=take_changed, description='.kkface.json of the KKBridge take')
    bpy.types.Object.kkbridge_otro_export = bpy.props.StringProperty(
        name='Export', description=f'{EDIT_BONES} of the KKBP export of the Koikatsu character of the take')
    bpy.types.Object.kkbridge_otro_huesos = bpy.props.BoolProperty(name='Show the bones of the character', default=False)


def unregister_props():
    for name in ('kkbridge_otro_toma', 'kkbridge_otro_export', 'kkbridge_otro_huesos'):
        if hasattr(bpy.types.Object, name):
            delattr(bpy.types.Object, name)


CLASSES = (KKBRIDGE_OT_choose_take_other, KKBRIDGE_OT_choose_export_other, KKBRIDGE_OT_apply_take_other,
           KKBRIDGE_OT_remove_take_other, KKBRIDGE_OT_rebake_face_other)
