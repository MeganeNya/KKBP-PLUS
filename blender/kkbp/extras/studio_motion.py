"""Play final Studio bone matrices on the selected KKBP rig."""

from collections import Counter, defaultdict
from pathlib import Path
from struct import Struct
import json
import math
import re
import statistics

import bpy
from mathutils import Matrix, Vector

from ..importing.modifyarmature import modify_armature
from .game_folder import game_folder
from . import capture_previews, motion_adapt
from .studio_physics import DYNAMIC_BONES, EDIT_BONES, read_export


HEADER = Struct("<8sIII")
LENGTH = Struct("<I")
SAMPLE = Struct("<16f")
POSITION = Struct("<3f")
PARENT = Struct("<i")
BIND = Struct("<i3f")
UNITY_TO_BLENDER = Matrix(((-1, 0, 0, 0), (0, 0, -1, 0),
                           (0, 1, 0, 0), (0, 0, 0, 1)))
BLENDER_TO_UNITY = UNITY_TO_BLENDER.inverted()
HELPER = "kkbp_studio_motion_helper"
DISCONNECTED = "kkbp_studio_motion_disconnected"
CONSTRAINT = "KKBP · Captura de CharaStudio"
MISSING = .2      # part of the bones with vertices that a capture of the same character may not have


CAPTURES = Path("UserData") / "Studio" / "KKBP_Physics"
DEFAULT_GAME = game_folder()


def capture_folder(settings):
    """Where CharaStudio saves .kkmotion files: next to the KKBP export's game, else the known install."""
    if settings.import_dir:
        for parent in Path(bpy.path.abspath(settings.import_dir)).parents:
            if parent.name == "Export_PMX" and (parent.parent / CAPTURES).is_dir():
                return parent.parent / CAPTURES
    return DEFAULT_GAME / CAPTURES if (DEFAULT_GAME / CAPTURES).is_dir() else None


def rigify_deform_names():
    """Unity skinning bone -> vertex group name after KKBP's Rigify conversion."""
    from .rigifyscripts import commons
    names = {}
    for key, value in vars(commons).items():
        if (key.startswith("original") and isinstance(value, str)
                and re.search(r"DeformBone\d?Name$", key)):
            target = key[len("original")].lower() + key[len("original") + 1:]
            renamed = getattr(commons, target, None)
            if isinstance(renamed, str):
                names[value] = renamed
    return names


def weighted_groups(rig):
    """Vertex groups that actually move vertices of a mesh deformed by the rig."""
    names = set()
    for obj in bpy.data.objects:
        if obj.type != "MESH" or not any(mod.type == "ARMATURE" and mod.object == rig for mod in obj.modifiers):
            continue
        used = {group.group for vertex in obj.data.vertices for group in vertex.groups if group.weight > 1e-4}
        names.update(obj.vertex_groups[index].name for index in used)
    return names


def kkbp_name(name):
    return modify_armature.bone_rename_dict.get(name, name)


def capture_bone(rig, name, rigify, weighted):
    """Pick the rig bone that really deforms the mesh for a Unity bone name."""
    renamed = kkbp_name(name)
    side = renamed[:-2] + "." + renamed[-1] if renamed.endswith(("_L", "_R")) else renamed
    # Rigify keeps its own "root", so KKBP renames a clashing bone to "<name> renamed".
    keys = dict.fromkeys(key for key in (rigify.get(name), rigify.get(renamed), name, renamed, side,
                                         name + " renamed") if key)
    bones = [bone for key in keys for bone in (rig.pose.bones.get(key), rig.pose.bones.get("DEF-" + key)) if bone]
    deform = [bone for bone in bones if bone.bone.use_deform]
    return next((bone for bone in deform if bone.name in weighted), next(iter(deform), None))


def matrix(values):
    return Matrix([values[index:index + 4] for index in range(0, 16, 4)])


def read_capture(path):
    return parse_capture(path.read_bytes())


def parse_capture(data):
    if len(data) < HEADER.size:
        raise ValueError("The recording is incomplete.")
    magic, fps, bone_count, frames = HEADER.unpack_from(data)
    if magic not in {b"KKBPMOT1", b"KKBPMOT2", b"KKBPMOT3", b"KKBPMOT4"} or not 1 <= fps <= 120 or not 1 <= bone_count <= 8192 or not 1 <= frames <= 3600:
        raise ValueError("The .kkmotion recording is not valid.")
    offset = HEADER.size
    names = []

    def read_name(allow_empty=False):
        nonlocal offset
        if offset + LENGTH.size > len(data):
            raise ValueError("The list of bones is incomplete.")
        length, = LENGTH.unpack_from(data, offset)
        offset += LENGTH.size
        if (not allow_empty and length == 0) or length > 4096 or offset + length > len(data):
            raise ValueError("Invalid bone name in the recording.")
        name = data[offset:offset + length].decode("utf-8")
        offset += length
        return name

    parents = []
    for _ in range(bone_count):
        name = read_name()
        parent, local, instance, bind = "", None, None, None
        if magic == b"KKBPMOT4":
            if offset + LENGTH.size > len(data):
                raise ValueError("The parent of a bone is missing.")
            parent, = PARENT.unpack_from(data, offset)
            offset += PARENT.size
            parents.append(parent)
        elif magic != b"KKBPMOT1":
            parent = read_name(allow_empty=True)
        if magic != b"KKBPMOT1":
            if offset + POSITION.size > len(data):
                raise ValueError("Reference data of a bone is missing.")
            local = UNITY_TO_BLENDER.to_3x3() @ Vector(POSITION.unpack_from(data, offset))
            offset += POSITION.size
        if magic in {b"KKBPMOT3", b"KKBPMOT4"}:
            if offset + BIND.size > len(data):
                raise ValueError("Bind data of a bone is missing.")
            instance, *position = BIND.unpack_from(data, offset)
            if all(math.isfinite(value) for value in position):
                bind = UNITY_TO_BLENDER.to_3x3() @ Vector(position)
            offset += BIND.size
        names.append((name, parent, local, instance, bind))
    if parents:
        # Version 4 stores the parent's index: rebuild the ancestry so equal names
        # (root, N_move, joint6...) can be told apart by their accessory slot.
        resolved = []
        for index, (name, _parent, local, instance, bind) in enumerate(names):
            path, current, guard = [], parents[index], 0
            while 0 <= current < len(names) and current != index and guard < 12:
                path.append(names[current][0])
                current, guard = parents[current], guard + 1
            resolved.append((name, path[0] if path else "", local, instance, bind, tuple(path)))
        names = resolved
    else:
        names = [(*item, (item[1],) if item[1] else ()) for item in names]
    if len(data) != offset + frames * bone_count * SAMPLE.size:
        raise ValueError("The size of the file does not match the number of captured frames.")
    return data, names, offset, fps, frames


def base_name(name):
    return re.sub(r" -?\d+$", "", name.removeprefix("ORG-").removeprefix("DEF-"))


def export_shift(rig, items):
    """KKBP recentres both the skeleton and the mesh. Measure the common
    translation on unchanged controls, as the take importer does; this undoes it."""
    offsets = [rig.data.bones[it["boneName"]].head_local - matrix(it["worldTransform"]).translation
               for it in items if it["boneName"] in rig.data.bones
               and not it["boneName"].startswith(("DEF-", "MCH-", "ORG-"))]
    if len(offsets) >= 20:
        shift = Vector([statistics.median(v[i] for v in offsets) for i in range(3)])
        if sum((v - shift).length < .001 for v in offsets) >= .6 * len(offsets):
            return Matrix.Translation(-shift)
    return Matrix.Identity(4)


def match_bones(rig, names, reference):
    references = {}
    by_base = defaultdict(list)
    rigify = rigify_deform_names()
    weighted = weighted_groups(rig)
    # Rigify renames the Unity skinning groups (cf_s_thigh01_L -> DEF-Left leg). Those
    # bones belong to that Unity bone only, never to a joint that KKBP renamed the same way.
    reserved = {rigify[name]: name for name in rigify if rigify[name] in rig.pose.bones}
    items = read_export(reference)
    # The bind positions used to match duplicate names remain in the original space.
    unshift = export_shift(rig, items)
    for item in items:
        name = item["boneName"]
        bone = capture_bone(rig, name, rigify, weighted)
        ref = matrix(item["worldTransform"])
        if bone is None or not bone.bone.use_deform or abs(ref.determinant()) < 1e-10:
            continue
        if reserved.get(bone.name, name) not in (name, kkbp_name(name)):
            continue
        references[name] = (bone, ref, item.get("position"))
        by_base[base_name(name)].append(name)

    duplicates = Counter(item[0] for item in names)
    result = {}
    unmatched = []
    for index, item in enumerate(names):
        name, _parent, _local, instance, _bind, _path = item
        qualified = f"{name} {instance}"
        if instance is not None and qualified in references:
            bone, ref, _ = references[qualified]
            result.setdefault(bone.name, (index, ref.inverted() @ unshift @ bone.bone.matrix_local))
        else:
            unmatched.append((index, item))

    pending = []
    for index, (name, parent, local, _instance, bind, path) in unmatched:
        variants = dict.fromkeys((name, *by_base.get(name, [])))
        candidates = [candidate for candidate in variants if candidate in references
                      and references[candidate][0].name not in result]
        if name in references and ((duplicates[name] == 1 and len(candidates) <= 1)
                                   or candidates == [name]):
            bone, ref, _ = references[name]
            result.setdefault(bone.name, (index, ref.inverted() @ unshift @ bone.bone.matrix_local))
            continue
        if local is None and bind is None:
            continue
        options = []
        for candidate in candidates:
            bone, ref, position = references[candidate]
            parents = {base_name(b.name) for b in bone.parent_recursive[:3]}
            score = path_score(path, ancestry(bone))
            local_distance = (Vector(position) - local).length if local is not None and position else math.inf
            bind_distance = (ref.translation - bind).length if bind is not None else math.inf
            if local_distance <= 0.03 or bind_distance <= 0.035 or score >= 3:
                distance = bind_distance if bind_distance <= 0.08 else local_distance
                options.append((-score, parent not in parents, distance, bone, ref))
        options.sort(key=lambda option: option[:3])
        if options and (len(options) == 1 or options[0][:2] != options[1][:2]
                        or options[1][2] - options[0][2] > 0.001):
            pending.append((options[0], index))
    claims = defaultdict(list)
    for option, index in pending:
        # Studio can hold an unrendered copy of an accessory chain with the same name,
        # path and place. On a tie, the copy that Unity skins (has a bind pose) wins.
        skinned = names[index][4] is not None
        claims[option[3].name].append((option[:3], not skinned, option, index))
    for bone_name, rivals in claims.items():
        rivals.sort(key=lambda rival: rival[:2])
        if len(rivals) > 1 and rivals[0][:2] == rivals[1][:2]:
            continue
        _, _, (_, _, _, bone, ref), index = rivals[0]
        result.setdefault(bone_name, (index, ref.inverted() @ unshift @ bone.bone.matrix_local))
    return result


def add_followers(rig, matches):
    """Deform bones Unity does not have (Rigify palms, cut from the wrist weights)
    follow their nearest captured ancestor rigidly, as their vertices did in Unity."""
    weighted = weighted_groups(rig)
    followers = {}
    for bone in rig.pose.bones:
        if bone.name in matches or not bone.bone.use_deform or bone.name not in weighted:
            continue
        anchor = next((parent for parent in bone.parent_recursive if parent.name in matches), None)
        if anchor is not None:
            index, correction = matches[anchor.name]
            followers[bone.name] = (index, correction @ anchor.bone.matrix_local.inverted()
                                    @ bone.bone.matrix_local)
    matches.update(followers)
    return followers


def ancestry(bone):
    """Ancestor names of a rig bone without Rigify's DEF/ORG copies of the bone itself."""
    own = base_name(bone.name)
    chain = []
    for parent in bone.parent_recursive:
        name = base_name(parent.name)
        if name != own and (not chain or chain[-1] != name):
            chain.append(name)
    return chain


def path_score(path, chain, limit=12):
    """How many of the captured ancestors appear, in order, above the rig bone."""
    score, position = 0, 0
    for name in path[:limit]:
        # The first accessory root collides with Rigify's "root". Without the
        # alias, matching stops before ca_slotNN and the wrong chain wins.
        names = {name, kkbp_name(name), name + " renamed"}
        found = next((i for i in range(position, min(position + 4, len(chain))) if chain[i] in names), None)
        if found is None:
            break
        score, position = score + 1, found + 1
    return score


def add_curves(bag, bone, channels, times):
    for property_name, values in channels.items():
        for index, component in enumerate(zip(*values)):
            curve = bag.fcurves.new(bone.path_from_id(property_name), index=index)
            keys = curve.keyframe_points
            keys.add(len(times))
            keys.foreach_set("co", [value for pair in zip(times, component) for value in pair])
            for key in keys:
                key.interpolation = "LINEAR"
            curve.update()


def bake_capture(helper, capture, matches, times):
    data, names, offset, _fps, frames = capture
    action = bpy.data.actions.new(helper.name)
    helper.animation_data_create().action = action
    slot = action.slots.new(id_type="OBJECT", name=helper.name)
    helper.animation_data.action_slot = slot
    layer = action.layers.new("CharaStudio")
    bag = layer.strips.new(type="KEYFRAME").channelbag(slot, ensure=True)
    shear_bones = set()
    for name, (index, correction) in matches.items():
        bone = helper.pose.bones[name]
        bone.rotation_mode = "QUATERNION"
        channels = {"location": [], "rotation_quaternion": [], "scale": []}
        previous = None
        for frame in range(frames):
            position = offset + (frame * len(names) + index) * SAMPLE.size
            raw = matrix(SAMPLE.unpack_from(data, position))
            transform = UNITY_TO_BLENDER @ raw @ BLENDER_TO_UNITY @ correction
            if not all(math.isfinite(value) for row in transform for value in row):
                raise ValueError(f"The capture has an invalid matrix for {name}.")
            translate, rotate, scale = transform.decompose()
            if previous is not None:
                rotate.make_compatible(previous)
            previous = rotate
            rebuilt = Matrix.LocRotScale(translate, rotate, scale)
            if max(abs(transform[a][b] - rebuilt[a][b]) for a in range(3) for b in range(3)) > 2e-4:
                shear_bones.add(name)
            channels["location"].append(tuple(translate))
            channels["rotation_quaternion"].append(tuple(rotate))
            channels["scale"].append(tuple(scale))
        add_curves(bag, bone, channels, times)
    return shear_bones


def set_connected(context, rig, names, connected):
    """Connected bones keep their head on the parent's tail even under a constraint."""
    names = [name for name in names if name in rig.data.bones
             and rig.data.bones[name].parent and rig.data.bones[name].use_connect != connected]
    if not names:
        return []
    view = context.view_layer
    selected = tuple(context.selected_objects)
    active = view.objects.active
    previous_mode = context.mode
    hidden = rig.hide_get(view_layer=view)
    if context.object and context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    try:
        rig.hide_set(False, view_layer=view)
        for obj in selected:
            obj.select_set(False)
        view.objects.active = rig
        rig.select_set(True)
        bpy.ops.object.mode_set(mode="EDIT")
        for name in names:
            bone = rig.data.edit_bones[name]
            if connected:
                # Only reconnect where the head still sits on the parent's tail.
                if (bone.head - bone.parent.tail).length > 1e-5:
                    continue
            bone.use_connect = connected
        bpy.ops.object.mode_set(mode="OBJECT")
    finally:
        rig.select_set(False)
        for obj in selected:
            obj.select_set(True)
        view.objects.active = active
        rig.hide_set(hidden, view_layer=view)
        if previous_mode == "POSE" and active == rig:
            bpy.ops.object.mode_set(mode="POSE")
    return names


def reset_static_hair(rig):
    """Release unedited KKBridge controls when replacing or removing a capture."""
    if not rig.get("kk_pelo_estatico"):
        return
    for name, values in json.loads(rig.pop("kk_pelo_control", "{}")).items():
        master = rig.pose.bones.get(name)
        if master and all((a-b).length < .0001 for a, b in zip(master.matrix_basis, Matrix(values))):
            master.matrix_basis = Matrix.Identity(4)
    rig.pop("kk_pelo_estatico", None)


def remove_capture(context, rig):
    reset_static_hair(rig)
    helper = rig.get(HELPER)
    for bone in rig.pose.bones:
        for constraint in list(bone.constraints):
            if constraint.name.startswith(CONSTRAINT) and constraint.type == "COPY_TRANSFORMS":
                bone.constraints.remove(constraint)
    if helper is not None:
        discard_helper(helper)
    set_connected(context, rig, json.loads(rig.get(DISCONNECTED, "[]")), True)
    for key in (HELPER, DISCONNECTED):
        if key in rig:
            del rig[key]


def discard_helper(helper):
    data = helper.data
    action = helper.animation_data.action if helper.animation_data else None
    bpy.data.objects.remove(helper, do_unlink=True)
    if data.users == 0:
        bpy.data.armatures.remove(data)
    if action is not None and action.users == 0:
        bpy.data.actions.remove(action)


PLACEMENT = "KKBP · Colocación en la escena"
CAPTURE_ROOT = "KKBP · Origen de la captura"
TAKE_ROOT = "cf_n_height"


def take_bridge(rig):
    """The KKBridge take armature placing this rig in its Studio scene, if any."""
    try:
        state = json.loads(rig.get("kkbridge_toma", "{}"))
    except (TypeError, ValueError):
        return None
    bridge = bpy.data.objects.get(state.get("bridge") or "")
    if (bridge is None or bridge.type != "ARMATURE" or bridge.get("kkbridge_toma_de") != rig.name
            or TAKE_ROOT not in bridge.pose.bones):
        return None
    return bridge


def capture_root_index(names):
    """The character's own cf_n_height (not the MMD exporter's copy under vmdAnimation)."""
    found = [index for index, item in enumerate(names) if item[0] == TAKE_ROOT and "vmdAnimation" not in item[5]]
    return next((index for index in found if names[index][5][:1] == ("cf_j_root",)), found[0] if found else None)


def follow_take_placement(context, rig, helper, capture, times, reference):
    """A capture is relative to the ChaControl object; a KKBridge take places cf_n_height in
    the scene. They differ when the scene author turned or moved the character object and
    compensated on cf_j_root (Chika - Doritos: object turned 180°, cf_j_root -180°).
    Capture bones are parented to CAPTURE_ROOT = cf_n_height^-1 (from the capture, at the
    export's height scale), under PLACEMENT, which copies the take's cf_n_height."""
    bridge = take_bridge(rig)
    data, names, offset, _fps, frames = capture
    index = capture_root_index(names)
    if bridge is None or index is None or PLACEMENT in helper.data.bones:
        return False
    height = next((item for item in read_export(reference) if item.get("boneName") == TAKE_ROOT), None)
    if height is None:
        return False
    scale = Matrix.Scale(height["worldScale"][0], 4)  # the take's bridge keeps no scale
    view = context.view_layer
    selected = tuple(context.selected_objects)
    active = view.objects.active
    previous_mode = context.mode
    hidden = helper.hide_get(view_layer=view)
    if previous_mode == "POSE":
        bpy.ops.object.mode_set(mode="OBJECT")
    try:
        helper.hide_set(False, view_layer=view)
        for obj in selected:
            obj.select_set(False)
        view.objects.active = helper
        helper.select_set(True)
        bpy.ops.object.mode_set(mode="EDIT")
        bones = helper.data.edit_bones
        tops = [bone for bone in bones if bone.parent is None]
        placement, origin = bones.new(PLACEMENT), bones.new(CAPTURE_ROOT)
        for bone in (placement, origin):
            bone.head, bone.tail = (0, 0, 0), (0, 0.1, 0)  # identity rest, like the capture bones
        origin.parent = placement
        for bone in tops:
            bone.parent = origin
            bone.use_connect = False
        bpy.ops.object.mode_set(mode="OBJECT")
    finally:
        helper.select_set(False)
        for obj in selected:
            obj.select_set(True)
        view.objects.active = active
        helper.hide_set(hidden, view_layer=view)
        if previous_mode == "POSE" and active is not None and active.type == "ARMATURE":
            bpy.ops.object.mode_set(mode="POSE")
    bone = helper.pose.bones[CAPTURE_ROOT]
    bone.rotation_mode = "QUATERNION"
    channels = {"location": [], "rotation_quaternion": [], "scale": []}
    previous = None
    for frame in range(frames):
        raw = matrix(SAMPLE.unpack_from(data, offset + (frame * len(names) + index) * SAMPLE.size))
        translate, rotate, size = (scale @ (UNITY_TO_BLENDER @ raw @ BLENDER_TO_UNITY).inverted()).decompose()
        if previous is not None:
            rotate.make_compatible(previous)
        previous = rotate
        channels["location"].append(tuple(translate))
        channels["rotation_quaternion"].append(tuple(rotate))
        channels["scale"].append(tuple(size))
    animation = helper.animation_data
    bag = animation.action.layers[0].strips[0].channelbag(animation.action_slot, ensure=True)
    add_curves(bag, bone, channels, times)
    # The bridge shares the rig's object matrix and the helper sits at the origin, as the
    # rig's capture constraints (POSE space) expect, so the placement is copied in POSE space.
    constraint = helper.pose.bones[PLACEMENT].constraints.new("COPY_TRANSFORMS")
    constraint.name = PLACEMENT
    constraint.target, constraint.subtarget = bridge, TAKE_ROOT
    constraint.owner_space = constraint.target_space = "POSE"
    constraint.mix_mode = "REPLACE"
    return True


def create_helper(context, matches, capture, times, name):
    view = context.view_layer
    selected = tuple(context.selected_objects)
    active = view.objects.active
    previous_mode = context.mode
    helper = bpy.data.objects.new(name, bpy.data.armatures.new(name))
    context.scene.collection.objects.link(helper)
    helper.hide_render = True
    if previous_mode == "POSE":
        bpy.ops.object.mode_set(mode="OBJECT")
    try:
        for obj in selected:
            obj.select_set(False)
        view.objects.active = helper
        helper.select_set(True)
        bpy.ops.object.mode_set(mode="EDIT")
        for name in matches:
            bone = helper.data.edit_bones.new(name)
            bone.tail.y = 0.1
        bpy.ops.object.mode_set(mode="OBJECT")
        helper.select_set(False)
        shears = bake_capture(helper, capture, matches, times)
    except Exception:
        if helper.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        discard_helper(helper)
        raise
    finally:
        for obj in selected:
            obj.select_set(True)
        view.objects.active = active
        if previous_mode == "POSE":
            bpy.ops.object.mode_set(mode="POSE")
    helper.hide_set(True, view_layer=view)
    return helper, shears


def for_other_body(rig, capture, reference, matches):
    """(capture, matches) with only the motion of the joints when the capture is of another character or the sliders
    changed this one; None when it can be put as it is."""
    from . import character_sliders

    exported = read_export(reference)
    now = character_sliders.moved_items(rig, exported)
    body, rest = motion_adapt.Body(capture), motion_adapt.rests(now)
    if not body.complete(rest):
        return None
    reason = motion_adapt.other_body(body, motion_adapt.rests(exported), rest)
    if reason is None:
        weighted = [name for name in weighted_groups(rig) if name in rig.data.bones and rig.data.bones[name].use_deform]
        if sum(name not in matches for name in weighted) <= MISSING * len(weighted):
            return None
        reason = "another hair or outfit"
    adapted, joints, size = motion_adapt.adapt(rig, body, rest, export_shift(rig, now))
    print(f"KKBP capture adapted to {rig.name} ({reason}): {len(joints)} joints, steps x{size:.3f}")
    return adapted, joints


def start_physics(context, rig, path):
    """The live physics of the character, with the outfit it had. A text with the reason if there is none."""
    from . import studio_live

    if not path.is_file():
        return f"no physics: {path.name} is missing"
    outfit = json.loads(rig[studio_live.CONFIG]).get("coordinate", -1) if rig.get(studio_live.CONFIG) else -1
    try:
        config, _skipped, _ver02 = studio_live.read_config(context, rig, path, outfit)
        if not config["outputs"]:
            return "this character has no physics"
        studio_live.configure(context, rig, config)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        return f"no physics: {error}"
    rig[studio_live.SOURCE] = str(path)
    return ""


class import_studio_motion(bpy.types.Operator):
    bl_idname = "kkbp.import_studio_motion"
    bl_label = "Import CharaStudio capture"
    bl_description = "Apply the already simulated bones of a .kkmotion recording to the rig"
    bl_options = {"REGISTER", "UNDO"}

    filepath: bpy.props.StringProperty(subtype="FILE_PATH")
    filter_glob: bpy.props.StringProperty(default="*.kkmotion;*.png", options={"HIDDEN"})
    display_type: bpy.props.EnumProperty(items=[(key, key.title(), "") for key in ("DEFAULT", "LIST_VERTICAL", "LIST_HORIZONTAL", "THUMBNAIL")],
                                         options={"HIDDEN", "SKIP_SAVE"})
    sort_method: bpy.props.EnumProperty(items=[(key, key.title(), "") for key in ("DEFAULT", "FILE_SORT_ALPHA", "FILE_SORT_EXTENSION",
                                                                                 "FILE_SORT_TIME", "FILE_SORT_SIZE")],
                                        options={"HIDDEN", "SKIP_SAVE"})
    reference: bpy.props.StringProperty(name="Reference KK_EditBoneInfo.json", subtype="FILE_PATH")
    first_frame: bpy.props.IntProperty(name="First frame", default=1)
    rig_session_uid: bpy.props.StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return context.mode in {"OBJECT", "POSE"}

    def invoke(self, context, event):
        rig = context.object
        if rig is None or rig.type != "ARMATURE":
            self.report({"ERROR"}, "Select the rig that will receive the capture.")
            return {"CANCELLED"}
        self.rig_session_uid = str(rig.session_uid)
        settings = context.scene.kkbp
        folder = rig.get("kkbp_import_dir")  # characters added with "Add another KKBP character"
        if not folder and settings.import_dir and rig.get("name") == settings.character_name:
            folder = settings.import_dir
        if folder:
            self.reference = str(Path(bpy.path.abspath(folder)) / EDIT_BONES)
        self.first_frame = context.scene.frame_preview_start if context.scene.use_preview_range else context.scene.frame_start
        folder = capture_folder(settings)
        if folder is not None:
            gallery = None
            try:
                gallery = capture_previews.prepare(folder)
            except OSError as error:
                print(f"KKBP captures: the pictures could not be prepared: {error}")
            self.filepath = str(gallery or folder) + "/"
            if gallery is not None:
                self.display_type, self.sort_method = "THUMBNAIL", "FILE_SORT_TIME"
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def draw(self, context):
        self.layout.label(text="Choose the picture", icon="IMAGE_DATA")
        self.layout.prop(self, "reference")
        self.layout.prop(self, "first_frame")

    def execute(self, context):
        rig = (next((obj for obj in context.view_layer.objects if str(obj.session_uid) == self.rig_session_uid), None)
               if self.rig_session_uid else context.object)
        if rig is None or rig.type != "ARMATURE" or rig.pose is None:
            self.report({"ERROR"}, "Select a rig in this scene and open the importer again.")
            return {"CANCELLED"}
        self.rig_session_uid = str(rig.session_uid)
        scene = context.scene
        try:
            path = Path(bpy.path.abspath(self.filepath))
            if path.suffix.lower() != ".kkmotion":
                path = capture_previews.capture_of(path)
                if path is None:
                    raise ValueError("Choose one of the pictures, or a .kkmotion file.")
                if not path.is_file():
                    raise ValueError("That capture was deleted.")
            reference = Path(bpy.path.abspath(self.reference))
            if reference.name != EDIT_BONES:
                raise ValueError(f"Point to the {EDIT_BONES} of the export of this character.")
            capture = read_capture(path)
            _, names, _, fps, frames = capture
            matches = match_bones(rig, names, reference)
            if not matches:
                raise ValueError("The bones of the recording, the reference and the rig do not match.")
            other = for_other_body(rig, capture, reference, matches)
            if other is not None:
                capture, matches = other
                followers = {}
            else:
                followers = add_followers(rig, matches)
            step = (scene.render.fps / scene.render.fps_base) / fps
            times = [self.first_frame + index * step for index in range(frames)]
            helper, shears = create_helper(context, matches, capture, times, "CharaStudio · " + rig.name)
        except (OSError, ValueError, TypeError, KeyError, RuntimeError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}

        from .studio_live import stop_live

        # Another body keeps its own physics, over the new motion.
        without = start_physics(context, rig, reference.with_name(DYNAMIC_BONES)) if other is not None else ""
        if other is None or without:
            stop_live(rig, context)
        reset_static_hair(rig)
        previous = rig.get(HELPER)
        for bone in rig.pose.bones:
            for constraint in list(bone.constraints):
                if previous is not None and constraint.type == "COPY_TRANSFORMS" and constraint.target == previous:
                    bone.constraints.remove(constraint)
        disconnected = set(json.loads(rig.get(DISCONNECTED, "[]")))
        disconnected.update(set_connected(context, rig, list(matches), False))
        rig[DISCONNECTED] = json.dumps(sorted(disconnected))
        for bone in rig.pose.bones:
            if bone.name in matches:
                constraint = bone.constraints.new("COPY_TRANSFORMS")
                constraint.name = CONSTRAINT
                constraint.target = helper
                constraint.subtarget = bone.name
                constraint.owner_space = "POSE"
                constraint.target_space = "POSE"
                constraint.mix_mode = "REPLACE"
        rig[HELPER] = helper
        if other is not None:
            helper[motion_adapt.ADAPTED] = True
        try:
            placed = other is None and follow_take_placement(context, rig, helper, capture, times, reference)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, IndexError) as error:
            placed = False
            self.report({"WARNING"}, f"Could not place the capture like the KKBridge take: {error}")
        if previous is not None:
            discard_helper(previous)
        scene.use_preview_range = True
        scene.frame_preview_start = self.first_frame
        scene.frame_preview_end = max(self.first_frame, math.floor(times[-1]))
        scene.frame_set(self.first_frame)
        if other is not None:
            self.report({"WARNING" if without else "INFO"}, "The capture is of another body: its motion was adapted to this one"
                        + (f" ({without})." if without else ", with the physics of this character. Press Bake for normal speed."))
            return {"FINISHED"}
        omitted = len(names) - (len(matches) - len(followers))
        weighted = weighted_groups(rig)
        missing = sorted(bone.name for bone in rig.pose.bones
                         if bone.bone.use_deform and bone.name in weighted and bone.name not in matches)
        if missing:
            print("KKBP capture · weighted bones without data in the recording:", ", ".join(missing))
        # Unmatched Studio nodes are normal (KKBP does not export them); only missing
        # data on bones that move vertices is worth a warning.
        self.report({"WARNING" if missing else "INFO"},
                    f"{len(matches) - len(followers)} captured bones, {len(followers)} following their parent, "
                    f"{omitted} of the recording without a match, "
                    f"{len(missing)} weighted bones without data (list in the console), "
                    f"{len(shears)} with approximate shear."
                    + (" Placed as in the scene of the KKBridge take." if placed else ""))
        return {"FINISHED"}


class remove_studio_motion(bpy.types.Operator):
    bl_idname = "kkbp.remove_studio_motion"
    bl_label = "Remove CharaStudio capture"
    bl_description = "Remove the capture from the rig and return the bones to their previous state"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = context.object
        return (obj is not None and obj.type == "ARMATURE" and obj.get(HELPER) is not None
                and context.mode in {"OBJECT", "POSE"})

    def execute(self, context):
        remove_capture(context, context.object)
        return {"FINISHED"}
