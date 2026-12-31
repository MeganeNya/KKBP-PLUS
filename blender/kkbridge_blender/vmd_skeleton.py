"""Tidy skeleton for the VMD method ("Previous method").

"Prepare" copies every bone of the character's PMX: body, face, hair, skirt,
plus accessory and in-game helper bones (vmdAnimation, colliders, IK poles…)
that move no mesh. This module

1. keeps only the bones that matter: the 55 bones the VMD drives, the bones
   that carry mesh weights (also on the source character's hidden meshes, which
   the face import may clone later), the facial bones, and their ancestors;
2. draws what is left like an MMD model: each bone points at its child, bones
   are grouped and coloured (body, arms, legs, fingers, hair and clothes), and
   face and helper bones start hidden.

Bone orientations are never changed: the drawing only uses custom shapes, so
the VMD conversion, the face capture and the retargeting see the same rig.
"""
import json

import bpy
from mathutils import Vector

from . import MAP
from .face_companion import is_facial_bone

SHAPE = 'KKBridge · forma de hueso'
SHAPE_VERSION = 2
STYLED = 'kkbridge_esqueleto_ordenado'
REMOVED = 'kkbridge_huesos_quitados'
# Bones that the importer keys although they are not in the VMD.
DRIVEN = {'cf_j_arm00_L', 'cf_j_arm00_R', 'cf_j_thigh00_L', 'cf_j_thigh00_R', 'cf_j_spine02'}
# name, (normal, selected, active) colours, visible at start
GROUPS = (
    ('Body', ((0.95, 0.78, 0.20), (1.0, 0.92, 0.55), (1.0, 1.0, 0.80)), True),
    ('Arms', ((0.30, 0.80, 0.35), (0.60, 1.0, 0.60), (0.85, 1.0, 0.85)), True),
    ('Legs', ((0.25, 0.55, 0.95), (0.55, 0.78, 1.0), (0.82, 0.92, 1.0)), True),
    ('Fingers', ((0.95, 0.50, 0.20), (1.0, 0.72, 0.45), (1.0, 0.88, 0.75)), True),
    ('Hair and clothes', ((0.70, 0.40, 0.90), (0.85, 0.65, 1.0), (0.95, 0.85, 1.0)), True),
    ('Face', ((0.95, 0.45, 0.60), (1.0, 0.70, 0.80), (1.0, 0.88, 0.92)), False),
    ('Helpers', ((0.55, 0.55, 0.55), (0.75, 0.75, 0.75), (0.90, 0.90, 0.90)), False),
)


def deformed_meshes(scene, rig):
    return [o for o in scene.objects if o.type == 'MESH'
            and any(m.type == 'ARMATURE' and m.object == rig for m in o.modifiers)]


def weighted_groups(obj):
    """Names of the vertex groups that hold any weight on this mesh."""
    names = {g.index: g.name for g in obj.vertex_groups}
    used = set()
    for vertex in obj.data.vertices:
        for item in vertex.groups:
            if item.weight > 0:
                used.add(item.group)
    return {names[i] for i in used if i in names}


def source_weighted(scene, source_rig, aliases):
    """Bones the source character's meshes weight, hidden ones included,
    translated to the prepared rig's names."""
    result = set()
    for obj in deformed_meshes(scene, source_rig):
        for name in weighted_groups(obj):
            stripped = name.removeprefix('DEF-')
            result.add(aliases.get(name, aliases.get(stripped, stripped)))
    return result


def needed_bones(scene, rig, extra=()):
    bones = rig.data.bones
    keep = {e['kk'] for e in MAP} | DRIVEN | set(extra)
    keep |= {b.name for b in bones if is_facial_bone(b.name)}
    for obj in deformed_meshes(scene, rig):
        keep |= weighted_groups(obj)
    keep &= set(bones.keys())
    for name in list(keep):
        parent = bones[name].parent
        while parent is not None and parent.name not in keep:
            keep.add(parent.name)
            parent = parent.parent
    return keep


def prune(context, rig, keep):
    """Delete every bone outside keep. keep is closed under ancestors, so a
    removed bone never leaves a kept child behind."""
    removed = [b.name for b in rig.data.bones if b.name not in keep]
    if not removed:
        return []
    view = context.view_layer
    active, hidden = view.objects.active, rig.hide_get()
    rig.hide_set(False)
    view.objects.active = rig
    bpy.ops.object.mode_set(mode='EDIT')
    try:
        edit = rig.data.edit_bones
        for name in removed:
            bone = edit.get(name)
            if bone is not None:
                edit.remove(bone)
    finally:
        bpy.ops.object.mode_set(mode='OBJECT')
        view.objects.active = active
        rig.hide_set(hidden)
    gone = set(removed)
    for obj in deformed_meshes(context.scene, rig):
        for group in [g for g in obj.vertex_groups if g.name in gone]:
            obj.vertex_groups.remove(group)
    return removed


def shape_object():
    """Shared MMD-style bone: a slim octahedron from (0,0,0) to (0,1,0)."""
    obj = bpy.data.objects.get(SHAPE)
    if obj is not None and obj.type == 'MESH' and obj.get('kkbridge_forma') == SHAPE_VERSION:
        return obj
    mesh = bpy.data.meshes.new(SHAPE)
    w = .07
    verts = [(0, 0, 0), (w, w, 0), (0, w, w), (-w, w, 0), (0, w, -w), (0, 1, 0)]
    faces = [(0, 2, 1), (0, 3, 2), (0, 4, 3), (0, 1, 4), (5, 1, 2), (5, 2, 3), (5, 3, 4), (5, 4, 1)]
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    if obj is not None and obj.type == 'MESH':
        old, obj.data = obj.data, mesh
        if old.users == 0:
            bpy.data.meshes.remove(old)
    else:
        obj = bpy.data.objects.new(SHAPE, mesh)
    # Not linked to any scene; the fake user keeps it when the file is saved.
    obj.use_fake_user = True
    obj['kkbridge_forma'] = SHAPE_VERSION
    return obj


def group_of(bone, jp_of, weighted):
    name = bone.name
    jp = jp_of.get(name)
    if jp:
        if '目' in jp:
            return 'Face'
        if '指' in jp:
            return 'Fingers'
        if any(part in jp for part in ('肩', '腕', 'ひじ', '手首')):
            return 'Arms'
        if any(part in jp for part in ('足', 'ひざ')):
            return 'Legs'
        return 'Body'
    if name in ('cf_j_arm00_L', 'cf_j_arm00_R'):
        return 'Arms'
    if name in ('cf_j_thigh00_L', 'cf_j_thigh00_R'):
        return 'Legs'
    if name == 'cf_j_spine02':
        return 'Body'
    if name.startswith('cf_j_toes'):
        return 'Fingers'
    if name.startswith(('cf_s_', 'cf_d_')):
        return 'Helpers'
    if is_facial_bone(name):
        return 'Face'
    lower = name.lower()
    if name in weighted and ('hair' in lower or name.startswith('cf_j_sk_') or not name.startswith('cf_')):
        return 'Hair and clothes'
    return 'Helpers'


def display_vectors(rig, jp_of, group):
    """Armature-space vector each bone is drawn along: to its main child,
    or continuing its parent when it is a tip."""
    bones = rig.data.bones
    kk_of = {e['jp']: e['kk'] for e in MAP}
    height = max((b.head_local.z for b in bones), default=1.6) or 1.6
    minimum = .008 * height
    vectors = {}

    def descendants(bone):
        return 1 + sum(descendants(c) for c in bone.children)

    def candidates(bone):
        children = [c for c in bone.children if group[c.name] != 'Helpers' or group[bone.name] == 'Helpers']
        jp = jp_of.get(bone.name)
        if jp:
            mapped = [bones[kk_of[e['jp']]] for e in MAP
                      if e['parent'] == jp and kk_of[e['jp']] in bones and '目' not in e['jp']]
            if mapped:
                children = mapped
        return children

    def child_target(bone, origin, depth=0):
        children = candidates(bone)
        if not children:
            return None
        # A centred child (neck above the chest) beats the shoulders beside it.
        centred = [c for c in children if abs(c.head_local.x) < .01]
        if 1 < len(children) and len(centred) == 1 and abs(bone.head_local.x) < .01:
            target = centred[0]
        elif len(children) == 1 or group[bone.name] in ('Hair and clothes', 'Helpers'):
            target = max(children, key=descendants)
        else:
            return sum((c.head_local for c in children), Vector()) / len(children)
        # A helper sitting on the same spot (thigh00 over thigh01): look one level further.
        if (target.head_local - origin).length < minimum and depth < 4:
            further = child_target(target, origin, depth + 1)
            if further is not None:
                return further
        return target.head_local

    def visit(bone, parent_vector):
        target = child_target(bone, bone.head_local)
        vector = target - bone.head_local if target is not None else None
        if vector is None or vector.length < minimum:
            if parent_vector is not None and parent_vector.length >= minimum:
                # Finger tips look like the segment before them; skirt and hair tips stay short.
                share = .8 if group[bone.name] == 'Fingers' else .35
                vector = parent_vector.normalized() * max(share * parent_vector.length, minimum)
            else:
                vector = Vector((0, 0, .06 * height))
        if jp_of.get(bone.name) == '頭':
            vector = Vector((0, 0, .1 * height))
        elif jp_of.get(bone.name) == '全ての親':
            # MMD's root is a short bone on the floor, not a pole up to the hips.
            vector = Vector((0, 0, .06 * height))
        vectors[bone.name] = vector
        for child in bone.children:
            visit(child, vector)

    for bone in bones:
        if bone.parent is None:
            visit(bone, None)
    return vectors


def style(scene, rig):
    arm = rig.data
    jp_of = {e['kk']: e['jp'] for e in MAP}
    weighted = set()
    for obj in deformed_meshes(scene, rig):
        weighted |= weighted_groups(obj)
    group = {b.name: group_of(b, jp_of, weighted) for b in arm.bones}
    collections = {}
    for name, colours, visible in GROUPS:
        collection = arm.collections.get(name) or arm.collections.new(name)
        collection.is_visible = visible
        collections[name] = (collection, colours)
    shape = shape_object()
    vectors = display_vectors(rig, jp_of, group)
    for bone in arm.bones:
        collection, (normal, select, active) = collections[group[bone.name]]
        for other in list(bone.collections):
            if other != collection:
                other.unassign(bone)
        collection.assign(bone)
        bone.color.palette = 'CUSTOM'
        bone.color.custom.normal, bone.color.custom.select, bone.color.custom.active = normal, select, active
        bone.color.custom.show_colored_constraints = False
        vector = vectors[bone.name]
        local = bone.matrix_local.to_3x3().inverted() @ vector
        pose = rig.pose.bones[bone.name]
        pose.custom_shape = shape
        pose.use_custom_shape_bone_size = False
        pose.custom_shape_scale_xyz = (local.length,) * 3
        pose.custom_shape_rotation_euler = Vector((0, 1, 0)).rotation_difference(local.normalized()).to_euler()
        pose.custom_shape_translation = (0, 0, 0)
        pose.color.palette = 'DEFAULT'
    arm.display_type = 'OCTAHEDRAL'
    arm.show_bone_custom_shapes = True
    arm.show_bone_colors = True
    rig.show_in_front = True
    rig[STYLED] = True
    return {name: sum(1 for g in group.values() if g == name) for name, _, _ in GROUPS}


def source_rig(scene, rig):
    try:
        manifest = json.loads(rig.get('kkbridge_original_visibility', '{}'))
    except ValueError:
        return None
    for name in manifest:
        obj = scene.objects.get(name)
        if obj is not None and obj.type == 'ARMATURE' and obj != rig:
            return obj
    return None


def tidy(context, rig, aliases=None, source=None, remove=True):
    """Prune (optional) and style a prepared rig. Returns a short report."""
    scene = context.scene
    extra = set()
    source = source or source_rig(scene, rig)
    if source is not None and aliases:
        extra = source_weighted(scene, source, aliases)
    removed = []
    if remove:
        if source is not None and not aliases:
            raise ValueError('Enable KKBP to know which bones the original character uses.')
        removed = prune(context, rig, needed_bones(scene, rig, extra))
        rig[REMOVED] = len(removed) + int(rig.get(REMOVED, 0))
    counts = style(scene, rig)
    return {'removed': len(removed), 'bones': len(rig.data.bones), 'groups': counts}
