"""Reconcile rigid Studio props and static Dynamic Bone chains with KKBP."""
import json
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

from . import kkbp_take


def sync_props(roots, outside):
    """KKBP can include a second copy of a hand prop in the outfit itself."""
    props = [obj for root in roots for obj in root.all_objects if 'kk_adjunto' in obj]
    if not props:
        return
    paths = {obj['kk_adjunto'] for obj in props}
    covered = set()
    for rig in {o for col in outside for o in col.all_objects if o.type == 'ARMATURE' and o.get('rig')}:
        reference = rig.get(kkbp_take.SOURCE_JSON)
        if not reference:
            continue
        try:
            file = Path(bpy.path.abspath(reference)).with_name('KK_SMRData.json')
            records = json.loads(file.read_bytes())
        except (OSError, ValueError):
            continue
        if not isinstance(records, list):
            continue
        for row in records:
            path = row.get('SMRPath', '') if isinstance(row, dict) else ''
            if path not in paths or row.get('SMRBoneNames'):
                continue
            # Match the entire hierarchy as well as an actual weighted
            # vertex group. An empty group exists on every KKBP mesh.
            name = path.rsplit('/', 1)[-1]
            for mesh in kkbp_take.rig_meshes(rig):
                if mesh.hide_render:
                    continue
                group = mesh.vertex_groups.get('DEF-' + name)
                if group and any(g.group == group.index and g.weight > .5
                                 for v in mesh.data.vertices for g in v.groups):
                    covered.add(path)
                    break
    for obj in props:
        if obj.animation_data or obj.library:
            continue
        if obj['kk_adjunto'] in covered:
            if not obj.hide_render and not obj.hide_viewport:
                obj['kk_duplicado'] = True
                obj.hide_viewport = obj.hide_render = True
        elif obj.pop('kk_duplicado', False):
            obj.hide_viewport = obj.hide_render = False


def static_capture(file):
    """Check all recorded transforms, including rotations. Do not touch motion."""
    # The importer has already validated the file. Samples occupy its tail.
    # Read one frame at a time so an animated take costs only two extra frames.
    motion = kkbp_take.studio_motion()
    with file.open('rb') as stream:
        header = stream.read(motion.HEADER.size)
        if len(header) != motion.HEADER.size:
            return False
        magic, _, count, frames = motion.HEADER.unpack(header)
        if magic != b'KKBPMOT4' or not 1 <= count <= 8192 or not 2 <= frames <= 3600:
            return False
        size = count * motion.SAMPLE.size
        stream.seek(-size * frames, 2)
        first = np.frombuffer(stream.read(size), dtype='<f4')
        for _ in range(frames-1):
            frame = np.frombuffer(stream.read(size), dtype='<f4')
            if frame.size != first.size or not np.all(np.abs(frame-first) < 1.e-5):
                return False
    return True


def settle_hair(rig, character, enabled):
    """Fallback for long, rigidly extended hair on stills. Keep the capture editable."""
    helper = rig.get('kkbp_studio_motion_helper')
    if not helper:
        return 0
    # Restore only untouched automatic orientations. A pose edited by
    # the artist after import must not be reset on the next sync.
    for name, values in json.loads(rig.pop('kk_pelo_control', '{}')).items():
        master = rig.pose.bones.get(name)
        if master and all((a-b).length < .0001 for a, b in zip(master.matrix_basis, Matrix(values))):
            master.matrix_basis = Matrix.Identity(4)
    previous = json.loads(rig.get('kk_pelo_estatico', '[]'))
    for name in previous:
        bone = rig.pose.bones.get(name)
        if bone:
            for con in bone.constraints:
                if con.type == 'COPY_TRANSFORMS' and con.target == helper:
                    con.mute = False
    rig.pop('kk_pelo_estatico', None)
    if not enabled:
        return 0
    try:
        data = json.loads((character.export / 'KK_DynamicBoneData.json').read_bytes())
        if not isinstance(data, list) or not data or not static_capture(character.physics):
            return 0
    except (OSError, ValueError, AttributeError):
        return 0
    bpy.context.view_layer.update()
    muted, chains = [], []
    for chain in data:
        if not isinstance(chain, dict):
            continue
        names = chain.get('ParticleBones') or []
        if not isinstance(names, list) or len(names) < 4 or not all(isinstance(n, str) for n in names):
            continue
        bones = [rig.pose.bones.get('DEF-' + n) for n in names]
        if not all(bones) or not any('headside' in p.name.lower() for p in bones[0].parent_recursive):
            continue
        # A long chain extended almost horizontally is often a frozen
        # simulation. Keep short locks and hanging chains in their posed state.
        delta = bones[-1].head - bones[0].head
        if delta.length < .10 or abs(delta.z) > .6 * delta.length:
            continue
        chains.append((names[0], bones))
        for bone in bones:
            for con in bone.constraints:
                if con.type == 'COPY_TRANSFORMS' and con.target == helper and not con.mute:
                    con.mute = True
                    muted.append(bone.name)
    if muted:
        rig['kk_pelo_estatico'] = json.dumps(muted)
        bpy.context.view_layer.update()
        controls = {}
        for name, bones in chains:
            master = rig.pose.bones.get(name + '_master')
            if master and master.matrix_basis.is_identity and bones[0].name in muted:
                gravity(rig, bones, master)
                controls[master.name] = [list(row) for row in master.matrix_basis]
        rig['kk_pelo_control'] = json.dumps(controls)
        bpy.context.view_layer.update()
    return len(muted)


def gravity(rig, bones, master):
    """Ease the Rigify master partway toward gravity without changing segment lengths."""
    fall = rig.matrix_world.to_3x3().inverted_safe() @ Vector((0., 0., -1.))
    delta = bones[-1].head - bones[0].head
    if delta.length < 1e-6:
        return
    rotation = Quaternion().slerp(delta.rotation_difference(fall), .46)
    pivot = Matrix.Translation(master.head)
    master.matrix = pivot @ rotation.to_matrix().to_4x4() @ pivot.inverted() @ master.matrix
