import json
import math
from pathlib import Path

import bpy
from bpy.app.handlers import persistent
from mathutils import Quaternion

from . import MARKER, AXES, unity_euler, read_vmd, reverse_rotation, hips_scale, import_motion
from .scene_reference import read_scene


def prepared_rig(self, obj):
    if obj.type != 'ARMATURE':
        return False
    if obj.get(MARKER):
        return True
    from .retarget_pair import profile_for
    return profile_for(obj) is not None


def make_reference(rig, character):
    if not character['enable_fk']:
        raise ValueError('This character uses a pose without FK. The reference reader does not support IK yet.')
    from .game_shaders import bones
    table = bones()
    rest = {name: Quaternion(q) for name, q in json.loads(rig['kkbridge_rest_rotations']).items()}
    overrides = {}
    for key, data in character['bones'].items():
        entry = table.get(str(key))
        if entry is None:
            continue
        name, group = entry
        slot = (3 if group <= 4 else 0 if group in (7, 8, 9) else 1 if group == 10
                else 2 if group in (11, 12) else 6 if group == 13 else {5: 4, 6: 5}.get(group))
        if slot is not None and character['active_fk'][slot]:
            overrides[name] = unity_euler(*data['rotation'])
    scene_rotation = unity_euler(*character['rotation'])
    expected, bind = {}, {}

    def visit(bone):
        parent_rest = bind.get(bone.parent.name, Quaternion()) if bone.parent else Quaternion()
        parent_world = expected.get(bone.parent.name, scene_rotation) if bone.parent else scene_rotation
        # Unmapped helper bones inherit their actual bind orientation.
        q = rest.get(bone.name)
        if q is None:
            q = (AXES.transposed() @ bone.matrix_local.to_quaternion().to_matrix() @ AXES).to_quaternion()
        bind[bone.name] = q
        local = overrides.get(bone.name, parent_rest.inverted() @ q)
        expected[bone.name] = parent_world @ local
        for child in bone.children:
            visit(child)

    for bone in rig.data.bones:
        if bone.parent is None:
            visit(bone)
    return {name: list(q) for name, q in expected.items()}


def initial_root(rig, tracks):
    track = tracks.get('全ての親')
    if not track:
        raise ValueError('The global position is missing in one of the VMDs.')
    pos, values = track[min(track)][0]
    from mathutils import Vector
    from . import MAP
    entry = next(e for e in MAP if e['jp'] == '全ての親')
    q = reverse_rotation(entry, values)
    factor = float(rig.get('kkbridge_scene_scale', 1.0))
    _, scale_z = hips_scale(rig)
    pivot = Vector((0, 0, .055 * scale_z * factor))
    p = Vector((-pos[0], pos[1], -pos[2])) * .08 - (q @ pivot - pivot)
    return rig.matrix_world @ (AXES @ (p / factor))


def set_scene_scale(rig, scale):
    if (len(scale) != 3 or any(not math.isfinite(v) or v <= 0 for v in scale)
            or max(scale) - min(scale) > 1e-4):
        raise ValueError('A uniform positive scale of the PNG is supported; this character has a non-uniform or invalid scale.')
    factor = float(scale[0])
    previous = float(rig.get('kkbridge_scene_scale', 1.0))
    if not math.isfinite(previous) or previous <= 0:
        raise ValueError('Invalid previous scale on the character.')
    rig.scale = rig.scale * (factor / previous)
    rig['kkbridge_scene_scale'] = factor


class KKBRIDGE_CharacterEntry(bpy.types.PropertyGroup):
    rig: bpy.props.PointerProperty(name='Armature', type=bpy.types.Object, poll=prepared_rig)
    vmd: bpy.props.StringProperty(name='VMD', subtype='FILE_PATH')
    png_index: bpy.props.IntProperty(name='Number in the PNG', default=1, min=1)


class KKBRIDGE_PairSettings(bpy.types.PropertyGroup):
    characters: bpy.props.CollectionProperty(type=KKBRIDGE_CharacterEntry)
    list_version: bpy.props.IntProperty(default=0, options={'HIDDEN'})
    # Retain old RNA fields solely to migrate saved 0.3.0 configurations.
    rig_a: bpy.props.PointerProperty(name='Character 1', type=bpy.types.Object, poll=prepared_rig)
    rig_b: bpy.props.PointerProperty(name='Character 2', type=bpy.types.Object, poll=prepared_rig)
    vmd_a: bpy.props.StringProperty(name='VMD of character 1', subtype='FILE_PATH')
    vmd_b: bpy.props.StringProperty(name='VMD of character 2', subtype='FILE_PATH')
    png: bpy.props.StringProperty(name='Scene PNG (optional)', subtype='FILE_PATH')
    png_a: bpy.props.IntProperty(name='Number of character 1 in the PNG', default=1, min=1)
    png_b: bpy.props.IntProperty(name='Number of character 2 in the PNG', default=2, min=1)
    png_names: bpy.props.StringProperty(options={'HIDDEN'})
    png_loaded: bpy.props.StringProperty(options={'HIDDEN'})
    allow_different_lengths: bpy.props.BoolProperty(name='Allow different lengths', default=False)
    allow_wide_separation: bpy.props.BoolProperty(name='Allow characters far apart', default=False)
    status: bpy.props.StringProperty(options={'HIDDEN'})


def ensure_characters(settings):
    if settings.list_version < 1:
        if not settings.characters:
            for suffix in ('a', 'b'):
                rig, vmd = getattr(settings, 'rig_' + suffix), getattr(settings, 'vmd_' + suffix)
                if rig is not None or vmd:
                    entry = settings.characters.add()
                    entry.rig, entry.vmd = rig, vmd
                    entry.png_index = getattr(settings, 'png_' + suffix)
        settings.list_version = 1
    if not settings.characters:
        settings.characters.add().png_index = 1


@persistent
def initialize_lists(*args):
    for scene in bpy.data.scenes:
        ensure_characters(scene.kkbridge_pair)


@persistent
def initialize_scene(scene, *args):
    ensure_characters(scene.kkbridge_pair)


def initialize_when_ready():
    # Addon activation runs inside RestrictBlend: scene data is unavailable.
    if not hasattr(bpy.types.Scene, 'kkbridge_pair'):
        return None
    if not hasattr(bpy.data, 'scenes'):
        return 0.1
    initialize_lists()
    return None


def register_handlers():
    if hasattr(bpy.data, 'scenes'):
        initialize_lists()
    elif not bpy.app.timers.is_registered(initialize_when_ready):
        bpy.app.timers.register(initialize_when_ready, first_interval=0.1)
    for handlers, callback in ((bpy.app.handlers.load_post, initialize_lists),
                               (bpy.app.handlers.depsgraph_update_post, initialize_scene)):
        if callback not in handlers:
            handlers.append(callback)


def unregister_handlers():
    if bpy.app.timers.is_registered(initialize_when_ready):
        bpy.app.timers.unregister(initialize_when_ready)
    for handlers, callback in ((bpy.app.handlers.load_post, initialize_lists),
                               (bpy.app.handlers.depsgraph_update_post, initialize_scene)):
        if callback in handlers:
            handlers.remove(callback)


class KKBRIDGE_OT_add_character(bpy.types.Operator):
    bl_idname = 'kkbridge.add_character'
    bl_label = 'Add character'
    bl_description = 'Adds another character to the import list'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = context.scene.kkbridge_pair
        ensure_characters(settings)
        used = {entry.png_index for entry in settings.characters}
        next_index = 1
        while next_index in used:
            next_index += 1
        settings.characters.add().png_index = next_index
        settings.status = ''
        return {'FINISHED'}


class KKBRIDGE_OT_remove_character(bpy.types.Operator):
    bl_idname = 'kkbridge.remove_character'
    bl_label = 'Remove from the list'
    bl_description = 'Removes this row of the list; the character is not deleted from the scene'
    bl_options = {'REGISTER', 'UNDO'}
    index: bpy.props.IntProperty(default=0, min=0)

    def execute(self, context):
        settings = context.scene.kkbridge_pair
        if len(settings.characters) <= 1 or self.index >= len(settings.characters):
            return {'CANCELLED'}
        settings.characters.remove(self.index)
        settings.status = ''
        return {'FINISHED'}


class KKBRIDGE_OT_pair_png(bpy.types.Operator):
    bl_idname = 'kkbridge.read_pair_png'
    bl_label = 'Read characters of the PNG'

    def execute(self, context):
        settings = context.scene.kkbridge_pair
        try:
            characters = read_scene(bpy.path.abspath(settings.png))
            labels = [f"{i + 1}. {'Hombre' if c['sex'] == 0 else 'Female'}: {c['name']}"
                      for i, c in enumerate(characters)]
            settings.png_names = json.dumps(labels, ensure_ascii=False)
            settings.png_loaded = settings.png
            self.report({'INFO'}, ' | '.join(labels))
        except Exception as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


def snapshot(rigs, scene):
    meshes = {o.data.shape_keys for o in scene.objects if o.type == 'MESH' and o.data.shape_keys}
    state = {'rigs': [], 'keys': [], 'face_extra': [], 'actions': {a: a.use_fake_user for a in bpy.data.actions},
             'scene': (scene.frame_start, scene.frame_end, scene.render.fps, scene.render.fps_base,
                       scene.frame_current, scene.frame_subframe)}
    for rig in rigs:
        animation = rig.animation_data
        props = {k: (v.to_list() if hasattr(v, 'to_list') else v) for k, v in rig.items() if k.startswith('kkbridge')}
        state['rigs'].append((rig, animation is not None,
                             animation.action if animation else None,
                             animation.action_slot if animation else None, props,
                             [(b, b.rotation_mode, b.matrix_basis.copy()) for b in rig.pose.bones],
                             rig.matrix_world.copy()))
    from . import face_companion
    from array import array
    for rig in rigs:
        state['face_extra'].append(('materials', face_companion.snapshot_materials(rig)))
    for obj in scene.objects:
        if obj.type != 'MESH' or not obj.data.shape_keys:
            continue
        keys = obj.data.shape_keys
        coordinates = {}
        for key in keys.key_blocks:
            if key.name.startswith('KKR_'):
                coords = array('f', [0.0]) * (len(key.data)*3)
                key.data.foreach_get('co', coords)
                coordinates[key.name] = coords
        state['face_extra'].append(('geometry', (obj, set(keys.key_blocks.keys()), coordinates, {k: keys[k] for k in keys.keys() if k.startswith('kkbridge_raw_face')})))
    for keys in meshes:
        animation = keys.animation_data
        state['keys'].append((keys, animation is not None, animation.action if animation else None,
                              animation.action_slot if animation else None,
                              [(k, k.value) for k in keys.key_blocks]))
    state['face_objects'] = {o for o in scene.objects}
    state['face_visibility'] = [(o, o.hide_get(), o.hide_render, {k: o[k] for k in o.keys() if k.startswith('kkbridge_face_aux')}) for o in scene.objects]
    state['face_materials'] = set(bpy.data.materials)
    return state


def restore(state, scene):
    def animation(obj, existed, action, slot):
        if not existed:
            obj.animation_data_clear()
        else:
            obj.animation_data_create()
            obj.animation_data.action = action
            if action and slot:
                obj.animation_data.action_slot = slot
    for rig, existed, action, slot, props, bones, matrix_world in state['rigs']:
        animation(rig, existed, action, slot)
        rig.matrix_world = matrix_world
        for key in list(rig.keys()):
            if key.startswith('kkbridge'):
                del rig[key]
        for key, value in props.items():
            rig[key] = value
        for bone, mode, matrix in bones:
            bone.rotation_mode, bone.matrix_basis = mode, matrix
    for keys, existed, action, slot, values in state['keys']:
        animation(keys, existed, action, slot)
        for key, value in values:
            key.value = value
    from . import face_companion
    for kind, value in reversed(state.get('face_extra', [])):
        if kind == 'materials':
            face_companion.rollback_materials(value)
        else:
            obj, old_names, coordinates, props = value
            keys = obj.data.shape_keys
            if not keys:
                continue
            for key in list(keys.key_blocks):
                if key.name.startswith('KKR_') and key.name not in old_names:
                    obj.shape_key_remove(key)
            for name, coords in coordinates.items():
                keys.key_blocks[name].data.foreach_set('co', coords)
            for name in list(keys.keys()):
                if name.startswith('kkbridge_raw_face'):
                    del keys[name]
            for name, prop in props.items():
                keys[name] = prop
    for obj in list(scene.objects):
        if obj not in state.get('face_objects', set()) and any(k.startswith('kkbridge_face_aux') for k in obj.keys()):
            data = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if data.users == 0:
                bpy.data.meshes.remove(data)
    for obj, hidden, hidden_render, props in state.get('face_visibility', []):
        try:
            obj.hide_set(hidden)
        except RuntimeError:
            pass
        obj.hide_render = hidden_render
        for key in list(obj.keys()):
            if key.startswith('kkbridge_face_aux'):
                del obj[key]
        for key, value in props.items():
            obj[key] = value
    for material in list(bpy.data.materials):
        if material not in state.get('face_materials', set()) and material.get('kkbridge_face_owner') and material.users == 0:
            bpy.data.materials.remove(material)
    for action in list(bpy.data.actions):
        if action in state['actions']:
            action.use_fake_user = state['actions'][action]
        else:
            action.use_fake_user = False
            if action.users == 0:
                bpy.data.actions.remove(action)
    start, end, fps, base, frame, subframe = state['scene']
    scene.frame_start, scene.frame_end = start, end
    scene.render.fps, scene.render.fps_base = fps, base
    scene.frame_set(frame, subframe=subframe)


class KKBRIDGE_OT_import_pair(bpy.types.Operator):
    bl_idname = 'kkbridge.import_pair'
    bl_label = 'Import and place characters'
    bl_description = 'Loads all the characters of the list with global position and the optional PNG reference'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = context.scene.kkbridge_pair
        state = None
        try:
            if context.mode != 'OBJECT':
                raise ValueError('Switch to Object Mode before importing the characters.')
            ensure_characters(settings)
            entries = list(settings.characters)
            rigs = [entry.rig for entry in entries]
            if any(r is not None and not r.get(MARKER) for r in rigs):
                from . import retarget_pair
                retarget_pair.execute(context, settings, entries)
                self.report({'INFO'}, settings.status)
                return {'FINISHED'}
            if any(r is None or not r.get(MARKER) or r.name not in context.view_layer.objects for r in rigs):
                raise ValueError('Choose a prepared KKBridge armature on every row or remove the empty rows.')
            if len({r.as_pointer() for r in rigs}) != len(rigs):
                raise ValueError('Do not repeat the same armature on several rows.')
            if any(not entry.vmd for entry in entries):
                raise ValueError('Select a VMD for every character or remove the empty rows.')
            files = [Path(bpy.path.abspath(entry.vmd)) for entry in entries]
            data = [read_vmd(p) for p in files]
            ends = [d[2] for d in data]
            if len(set(ends)) > 1 and not settings.allow_different_lengths:
                lengths = ', '.join(str(end + 1) for end in ends)
                raise ValueError(f'The VMDs have different lengths: {lengths} frames. Check that they are from the same scene; you can allow different lengths if it is on purpose.')
            positions = [initial_root(rig, motion[0]) for rig, motion in zip(rigs, data)]
            distance = max(((p - other).length for i, p in enumerate(positions)
                            for other in positions[i + 1:]), default=0)
            if distance > 5 and not settings.allow_wide_separation:
                raise ValueError(f'The VMDs place the characters {distance:.2f} units apart. Check that they belong to the same scene or turn on Allow characters far apart.')
            references = None
            scales = [(1.0, 1.0, 1.0) for _ in rigs]
            if settings.png:
                characters = read_scene(bpy.path.abspath(settings.png))
                indices = [entry.png_index - 1 for entry in entries]
                if len(set(indices)) != len(indices) or any(i < 0 or i >= len(characters) for i in indices):
                    raise ValueError('Assign to every character a different number of the PNG list.')
                references = []
                for rig, i, motion in zip(rigs, indices, data):
                    character = characters[i]
                    if character['enable_fk']:
                        references.append(make_reference(rig, character))
                    elif all(len(samples) == 1 for track in motion[0].values() for samples in track.values()):
                        # A clean baked VMD already contains the solved IK pose.
                        # The PNG is still useful for scene scale, not as an IK solver.
                        references.append({})
                    else:
                        raise ValueError('This PNG uses IK and the VMD has duplicated bones. Export again with the corrected exporter to apply its scale without an FK reference.')
                scales = [characters[i]['scale'] for i in indices]
            state = snapshot(rigs, context.scene)
            for rig, scale in zip(rigs, scales):
                set_scene_scale(rig, scale)
            context.view_layer.update()
            if references:
                for rig, ref in zip(rigs, references):
                    rig['kkbridge_reference_rotations'] = json.dumps(ref)
                    rig['kkbridge_reference_png'] = bpy.path.abspath(settings.png)
            else:
                # Omitting a PNG must not silently reuse a different scene's calibration.
                for rig in rigs:
                    for key in ('kkbridge_reference_rotations', 'kkbridge_reference_png'):
                        if key in rig:
                            del rig[key]
            for rig, path in zip(rigs, files):
                import_motion(context, rig, str(path), use_scene_position=True)
            context.scene.frame_end = max(ends)
            context.scene.frame_set(0)
            settings.status = f'{len(rigs)} character(s) imported: {max(ends) + 1} frames.'
            self.report({'INFO'}, settings.status)
            return {'FINISHED'}
        except Exception as error:
            if state is not None:
                restore(state, context.scene)
            settings.status = str(error)
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}


def draw_pair(layout, context):
    settings = context.scene.kkbridge_pair
    box = layout.box()
    box.label(text='Character animation', icon='GROUP')
    for index, entry in enumerate(settings.characters):
        card = box.box()
        row = card.row()
        row.label(text=f'Character {index + 1}')
        remove = row.row()
        remove.enabled = len(settings.characters) > 1
        remove.operator('kkbridge.remove_character', text='', icon='X').index = index
        card.prop(entry, 'rig')
        card.prop(entry, 'vmd')
        if settings.png:
            card.prop(entry, 'png_index')
    box.operator('kkbridge.add_character', text='Add character', icon='ADD')
    box.prop(settings, 'png')
    if settings.png:
        box.operator('kkbridge.read_pair_png', icon='FILE_IMAGE')
        if settings.png_loaded == settings.png and settings.png_names:
            for name in json.loads(settings.png_names):
                box.label(text=name)
    box.prop(settings, 'allow_different_lengths')
    box.prop(settings, 'allow_wide_separation')
    box.operator('kkbridge.import_pair', icon='ACTION')
    if settings.status:
        box.label(text=settings.status)


CLASSES = (KKBRIDGE_CharacterEntry, KKBRIDGE_PairSettings,
           KKBRIDGE_OT_add_character, KKBRIDGE_OT_remove_character,
           KKBRIDGE_OT_pair_png, KKBRIDGE_OT_import_pair)
