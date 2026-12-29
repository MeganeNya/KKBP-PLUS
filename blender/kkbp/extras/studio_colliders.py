"""Create Blender collision proxies from KKBP's exported sphere and capsule data."""

import bmesh
import bpy
from mathutils import Matrix, Vector


COLLIDER_COLLECTION = "kkbp_studio_colliders"
UNITY_LOCAL = Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0)))


def remove_colliders(rig):
    collection = rig.get(COLLIDER_COLLECTION)
    if collection is None:
        return
    for obj in list(collection.all_objects):
        mesh = obj.data
        bpy.data.objects.remove(obj, do_unlink=True)
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)
    for group in list(collection.children):
        bpy.data.collections.remove(group)
    bpy.data.collections.remove(collection)
    del rig[COLLIDER_COLLECTION]


def make_collider(rig, anchor, entry, rest, collection):
    if entry.get("Bound", 0) != 0 or entry.get("Radius", 0) <= 0:
        return None
    axes = UNITY_LOCAL @ Vector(tuple(int(i == entry.get("Direction", 1)) for i in range(3)))
    if not axes.length:
        return None
    world = Matrix([rest["worldTransform"][i:i + 4] for i in range(0, 16, 4)])
    direction = world.to_3x3() @ axes
    if direction.length < 1e-6:
        return None
    radial_scale = max((world.to_3x3() @ Vector(axis)).length
                       for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1)))
    radius = entry["Radius"] * radial_scale
    half_shaft = max(0.0, entry.get("Height", 0) * direction.length / 2.0 - radius)
    offset = entry.get("Center", {})
    center = world @ (UNITY_LOCAL @ Vector(tuple(offset.get(axis, 0.0) for axis in "xyz")))
    rotation = direction.to_track_quat("Z", "Y")
    to_bone = anchor.bone.matrix_local.inverted_safe()

    mesh = bpy.data.meshes.new("KKBP " + entry["Name"])
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=12, v_segments=8, radius=radius)
    for vert in bm.verts:
        vert.co.z += half_shaft if vert.co.z > 0 else -half_shaft
        vert.co = to_bone @ (center + rotation @ vert.co)
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(mesh.name, mesh)
    collection.objects.link(obj)
    obj.parent = rig
    obj.parent_type = "BONE"
    obj.parent_bone = anchor.name
    obj.location.y = -anchor.bone.length
    obj.display_type = "WIRE"
    obj.hide_render = True
    obj.modifiers.new("KKBP Collision", "COLLISION")
    obj.collision.thickness_outer = min(radius * 0.10, 0.004)
    return obj


def create_colliders(scene, rig, entries, rest_bones, targets, resolve_bone):
    remove_colliders(rig)
    keys = {frozenset(data.get("Colliders", [])) for data, _ in targets.values()}
    wanted = set().union(*keys) if keys else set()
    if not wanted:
        return {}, 0

    collection = bpy.data.collections.new("KKBP Colisiones · " + rig.name)
    scene.collection.children.link(collection)
    rig[COLLIDER_COLLECTION] = collection
    imported = {}
    stable = {}
    for name in ("cf_j_head", "cf_j_neck", "cf_j_spine03", "cf_j_spine02", "cf_j_spine01",
                 "cf_j_hips", "cf_j_waist01", "cf_j_shoulder_L", "cf_j_shoulder_R",
                 "cf_j_arm00_L", "cf_j_arm00_R", "cf_j_forearm01_L", "cf_j_forearm01_R",
                 "cf_j_hand_L", "cf_j_hand_R", "cf_j_thigh00_L", "cf_j_thigh00_R",
                 "cf_j_leg01_L", "cf_j_leg01_R"):
        if name in rest_bones and (anchor := resolve_bone(rig, name)):
            stable[name] = anchor

    for entry in entries:
        name = entry["Name"]
        rest = rest_bones.get(name)
        if name not in wanted or name in imported or not rest:
            continue
        anchor = resolve_bone(rig, name)
        if anchor is None or any(bone.name in targets for bone in (anchor, *anchor.parent_recursive)):
            if not stable:
                continue
            position = Vector(rest["worldPosition"])
            nearest = min(stable, key=lambda key: (position - Vector(rest_bones[key]["worldPosition"])).length)
            anchor = stable[nearest]
        collider = make_collider(rig, anchor, entry, rest, collection)
        if collider:
            imported[name] = collider

    groups = {}
    by_members = {}
    for key in keys:
        members = frozenset(key & imported.keys())
        if not members:
            continue
        if members not in by_members:
            group = bpy.data.collections.new("KKBP Contactos · " + rig.name)
            collection.children.link(group)
            for name in sorted(members):
                group.objects.link(imported[name])
            by_members[members] = group
        groups[key] = by_members[members]
    return groups, len(imported)
