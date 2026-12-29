"""Pair import adapter for KKBridge Retarget profiles."""
import json
import math
from pathlib import Path
import bpy
from mathutils import Matrix, Vector, Quaternion
from . import AXES, MAP, reverse_rotation, sample, unity_euler
from .scene_reference import read_scene


def profile_for(rig):
    if rig is None or rig.type != 'ARMATURE':
        return None
    try:
        from kkbridge_retarget import data
        mapping, profile = data.detect_mapping(rig.data.bones.keys())
        return (mapping, profile) if profile in {'MALE', 'TRACER', 'DVA', 'DZ_LOONA', 'MEI'} else None
    except (ImportError, OSError, ValueError):
        return None


def root_samples(tracks, end, character=None):
    track = tracks.get('全ての親')
    if not track:
        raise ValueError('The global track of the VMD is missing: 全ての親.')
    if any(len(values) != 1 for values in track.values()):
        raise ValueError('The global track has duplicated keys; export the corrected VMD again.')
    times = sorted(track)
    entry = next(e for e in MAP if e['jp'] == '全ての親')
    result = []
    for frame in range(end + 1):
        pos, rot = sample(track, times, frame)[0]
        q_unity = reverse_rotation(entry, rot)
        q = (AXES @ q_unity.to_matrix() @ AXES.transposed()).to_quaternion()
        position = AXES @ (Vector((-pos[0], pos[1], -pos[2])) * 0.08)
        if not all(math.isfinite(v) for v in (*position, *q)):
            raise ValueError('Invalid global transform in the VMD.')
        result.append((position, q))
    if character is not None:
        scale = character['scale']
        if len(scale) != 3 or any(not math.isfinite(v) or v <= 0 for v in scale) or max(scale)-min(scale) > 1e-4:
            raise ValueError('The character of the PNG needs a uniform positive scale.')
        png_q = (AXES @ unity_euler(*character['rotation']).to_matrix() @ AXES.transposed()).to_quaternion()
        png_pos = AXES @ Vector(character['position'])
        p0, q0 = result[0]
        correction = png_q @ q0.inverted()
        result = [(png_pos + correction @ (p-p0), correction @ q) for p,q in result]
    return result


def save_config(cfg):
    values = {}
    for prop in cfg.bl_rna.properties:
        if prop.identifier in {'rna_type', 'maps'} or prop.is_readonly:
            continue
        values[prop.identifier] = getattr(cfg, prop.identifier)
    return values, [(item.source, item.target) for item in cfg.maps]


def restore_config(cfg, state):
    values, maps = state
    for key, value in values.items():
        setattr(cfg, key, value)
    cfg.maps.clear()
    for source, target in maps:
        item = cfg.maps.add()
        item.source, item.target = source, target


def apply_root(rig, root_name, samples, offset, scale):
    from kkbridge_retarget import retarget
    bone = rig.pose.bones[root_name]
    if bone.parent:
        raise ValueError('The global control of this profile has to be a root bone.')
    rig.matrix_world = Matrix.Diagonal(Vector((*scale, 1)))
    bone.rotation_mode = 'QUATERNION'
    rest = bone.bone.matrix_local
    rest_q = rest.to_quaternion()
    object_inverse = rig.matrix_world.inverted()
    action = rig.animation_data.action
    paths = {bone.path_from_id(p) for p in ('location','rotation_euler','rotation_quaternion','rotation_axis_angle')}
    for fc in list(retarget.curves(action)):
        if fc.data_path in paths:
            # Each F-curve belongs to its slot channel bag in layered actions.
            removed = False
            for layer in action.layers:
                for strip in layer.strips:
                    for bag in getattr(strip, 'channelbags', ()):
                        if fc in list(bag.fcurves):
                            bag.fcurves.remove(fc)
                            removed = True
                            break
                    if removed: break
                if removed: break
    previous = None
    for frame, (position, rotation) in enumerate(samples):
        local_q = rest_q.inverted() @ rotation @ rest_q
        if previous is not None:
            local_q.make_compatible(previous)
        previous = local_q.copy()
        bone.location = rest_q.inverted() @ (object_inverse.to_3x3() @ position)
        bone.rotation_quaternion = local_q
        bone.keyframe_insert('location', frame=frame+offset, group=root_name)
        bone.keyframe_insert('rotation_quaternion', frame=frame+offset, group=root_name)
    for fc in retarget.curves(action):
        if fc.data_path in paths:
            for key in fc.keyframe_points:
                key.interpolation = 'LINEAR'
    rig['kkbridge_pair_root_source'] = 'PNG + VMD' if samples else 'VMD'


def execute(context, settings, entries):
    from kkbridge_retarget import retarget, data
    from . import read_vmd
    cfg = context.scene.kkbridge
    original_cfg = save_config(cfg)
    plans = []
    characters = read_scene(bpy.path.abspath(settings.png)) if settings.png else None
    indices = [entry.png_index-1 for entry in entries]
    if characters and (len(set(indices)) != len(indices) or any(i < 0 or i >= len(characters) for i in indices)):
        raise ValueError('Assign to every character a different, valid number of the PNG.')
    for entry, index in zip(entries, indices):
        rig = entry.rig
        profile = profile_for(rig)
        if not profile:
            raise ValueError('Do not mix native and retarget rigs in the same import.')
        if rig.library or rig.parent or not rig.visible_get() or rig.hide_select:
            raise ValueError('The rig has to be local, visible, selectable and without a parent.')
        if not entry.vmd:
            raise ValueError('Select a VMD for every character.')
        path = Path(bpy.path.abspath(entry.vmd))
        face = path.with_suffix('.kkface.json')
        if not path.is_file() or not face.is_file():
            raise ValueError('Every VMD needs its .kkface.json next to it.')
        tracks, morphs, end = read_vmd(str(path))
        doc = data.load_face(face)
        if doc['samples'][-1]['frame'] != end:
            raise ValueError('The VMD and the face JSON have different lengths.')
        mapping, name = profile
        root = mapping.get('全ての親')
        if not root or rig.data.bones[root].parent:
            raise ValueError('The profile has no compatible global root control.')
        scale = rig.matrix_world.to_scale()
        if any(v <= 0 for v in scale) or max(scale)-min(scale) > 1e-4:
            raise ValueError('The rig needs a uniform positive scale.')
        character = characters[index] if characters else None
        from kkbridge_retarget import body_motion
        raw_body = body_motion.validate(doc, {'last_frame': end}, name, getattr(cfg, 'allow_legacy_body', False))
        if raw_body:
            body_motion.check_vmd_reference(doc, path)
        points = body_motion.root_samples(doc, character) if raw_body else root_samples(tracks, end, character)
        if character:
            old = float(rig.get('kkbridge_pair_png_scale', 1))
            scale = scale * (character['scale'][0] / old)
        plans.append((rig,path,face,end,root,points,scale,character))
    if len({p[0].as_pointer() for p in plans}) != len(plans):
        raise ValueError('Do not repeat the same rig on several rows.')
    if len({p[3] for p in plans}) > 1 and not settings.allow_different_lengths:
        raise ValueError('The VMDs have different lengths.')
    positions = [p[5][0][0] for p in plans]
    distance = max(((p-q).length for i,p in enumerate(positions) for q in positions[i+1:]), default=0)
    if distance > 5 and not settings.allow_wide_separation:
        raise ValueError('Characters more than 5 units apart; check the PNG and the VMDs.')
    backups = []
    old_scene = (context.scene.frame_start,context.scene.frame_end,context.scene.render.fps,context.scene.render.fps_base,context.scene.frame_current)
    try:
        for rig,path,face,end,root,points,scale,character in plans:
            cfg.rig = rig
            retarget.detect(cfg)
            backups.append((rig,retarget.snapshot(context,cfg),rig.matrix_world.copy(),{k:rig[k] for k in rig.keys() if k.startswith('kkbridge_pair_')}))
        for rig,path,face,end,root,points,scale,character in plans:
            cfg.rig = rig
            retarget.detect(cfg)
            cfg.vmd_path, cfg.json_path = str(path), str(face)
            cfg.current_pose = False
            cfg.scale = 0.08
            retarget.import_pair(context,cfg)
            apply_root(rig,root,points,cfg.offset,scale)
            rig['kkbridge_pair_png_scale'] = character['scale'][0] if character else float(rig.get('kkbridge_pair_png_scale',1))
            rig['kkbridge_pair_root_source'] = str(settings.png) if character else str(path)
        context.scene.frame_start = original_cfg[0]['offset']
        context.scene.frame_end = max(p[3] for p in plans) + original_cfg[0]['offset']
        context.scene.frame_set(context.scene.frame_start)
        settings.status = f'{len(plans)} retarget characters imported and placed. Reference: '+('PNG + VMD.' if characters else 'VMD global.')
    except Exception:
        for rig,backup,matrix,props in reversed(backups):
            retarget.restore(context,backup)
            rig.matrix_world = matrix
            for key in list(rig.keys()):
                if key.startswith('kkbridge_pair_'): del rig[key]
            for key,value in props.items(): rig[key]=value
        context.scene.frame_start,context.scene.frame_end,context.scene.render.fps,context.scene.render.fps_base,frame = old_scene
        context.scene.frame_set(frame)
        raise
    finally:
        restore_config(cfg,original_cfg)
        context.view_layer.update()
