"""Reading and writing the meshes and the bones of a character."""

import bpy
import numpy as np
from mathutils import Matrix


def skinned(rig):
    """The meshes that this rig moves, each one once."""
    seen = set()
    for obj in bpy.data.objects:
        if obj.type == "MESH" and obj.data.session_uid not in seen and len(obj.data.vertices) \
                and any(mod.type == "ARMATURE" and mod.object == rig for mod in obj.modifiers):
            seen.add(obj.data.session_uid)
            yield obj


def in_rig(obj, rig):
    """Where a mesh is, seen from the rig. Followed from parent to parent: Blender does not keep the world matrix of
    hidden objects up to date."""
    matrix, current = Matrix(), obj
    while current is not None and current != rig:
        if current.parent is not None and current.parent_type != "OBJECT":
            break
        matrix = current.matrix_parent_inverse @ current.matrix_basis @ matrix
        current = current.parent
    return matrix if current == rig else rig.matrix_world.inverted_safe() @ obj.matrix_world


def world(obj):
    """The world matrix worked out now: Blender only updates its own after the next redraw."""
    if obj.parent is None:
        return obj.matrix_basis.copy()
    if obj.parent_type == "OBJECT":
        return world(obj.parent) @ obj.matrix_parent_inverse @ obj.matrix_basis
    return obj.matrix_world.copy()


def grow(rig, factor):
    """Scale the whole character. The meshes that move with the rig but are not its children (hair of some characters)
    would stay behind, so they get the same change."""
    alone = []
    for obj in skinned(rig):
        above = obj.parent
        while above is not None and above != rig and above not in alone:
            above = above.parent
        if above is None:
            alone.append(obj)
    before = world(rig)
    rig.scale = [size * more for size, more in zip(rig.scale, factor)]
    change = world(rig) @ before.inverted_safe()
    for obj in alone:
        old = world(obj)
        obj.matrix_basis = obj.matrix_basis @ old.inverted_safe() @ change @ old


def read(mesh):
    """Coordinates of every shape key (or of the mesh): keys x vertices x 3."""
    blocks = mesh.shape_keys.key_blocks if mesh.shape_keys else None
    count = len(mesh.vertices)
    result = np.empty((len(blocks) if blocks else 1, count * 3), np.float32)
    if blocks:
        for row, block in zip(result, blocks):
            block.points.foreach_get("co", row)
    else:
        mesh.vertices.foreach_get("co", result[0])
    return result.reshape(len(result), count, 3)


def write(mesh, coordinates, rows):
    blocks = mesh.shape_keys.key_blocks if mesh.shape_keys else None
    if blocks:
        for row, index in zip(coordinates, rows):
            blocks[index].points.foreach_set("co", row.ravel())
    mesh.vertices.foreach_set("co", coordinates[0].ravel())
    mesh.update()


def in_use(mesh):
    """Rows of the shape keys that show right now: the rest can wait until the slider is released."""
    blocks = mesh.shape_keys.key_blocks if mesh.shape_keys else ()
    return [index for index, block in enumerate(blocks) if index == 0 or (block.value and not block.mute)] or [0]


def moved(coordinates, chosen, matrices):
    """The chosen vertices of every row after their own 3x4 matrix."""
    points = coordinates[:, chosen].transpose(1, 0, 2).astype(float)
    return (points @ matrices[:, :, :3].transpose(0, 2, 1) + matrices[:, None, :, 3]).transpose(1, 0, 2)


def edit_rig(context, rig, work):
    """Run work(edit_bones) with the rig in Edit Mode, then put the modes back."""
    view_layer = context.view_layer
    if view_layer.objects.get(rig.name) is None:
        raise RuntimeError(f"{rig.name} is not in the active view layer (excluded collection?).")
    previous = view_layer.objects.active
    previous_mode = previous.mode if previous is not None else "OBJECT"
    if previous is not None and previous_mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    hidden = rig.hide_get()
    rig.hide_set(False)
    view_layer.objects.active = rig
    try:
        bpy.ops.object.mode_set(mode="EDIT")
        work(rig.data.edit_bones)
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")
        rig.hide_set(hidden)
        view_layer.objects.active = previous
        if previous is not None and previous_mode in {"POSE", "EDIT"} and previous.type == "ARMATURE":
            try:
                bpy.ops.object.mode_set(mode=previous_mode)
            except RuntimeError:
                pass


def stretches(rig, bones):
    """Constraints of these bones with a length that Blender only takes once (how much a limb stretches, how far its
    foot can go), the name of that length and how far their target is."""
    for bone in bones:
        pose = rig.pose.bones.get(bone)
        for constraint in pose.constraints if pose else ():
            length = {"STRETCH_TO": "rest_length", "LIMIT_DISTANCE": "distance"}.get(constraint.type)
            if length is None or constraint.target != rig:
                continue
            target = rig.data.bones.get(constraint.subtarget)
            if target is None:
                continue
            end = target.head_local.lerp(target.tail_local, constraint.head_tail)
            yield bone + "|" + constraint.name, constraint, length, (end - pose.bone.head_local).length
