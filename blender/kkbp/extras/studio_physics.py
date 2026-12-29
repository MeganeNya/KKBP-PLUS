"""Use the Dynamic Bone data already included in KKBP exports."""

import json
import math
from pathlib import Path

import bpy

from ..importing.modifyarmature import modify_armature
from .studio_colliders import create_colliders


DYNAMIC_BONES = "KK_DynamicBoneData.json"
COLLIDERS = "KK_DynamicBoneColliderData.json"
EDIT_BONES = "KK_EditBoneInfo.json"
BODY = "KK_ChaFileCustomBody.json"
OWNER = "kkbp_studio_physics"


def read_export(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, list) or any(not isinstance(entry, dict) for entry in data):
        raise ValueError(f"Unexpected format in {path.name}.")
    return data


def rig_bone(rig, name):
    renamed = modify_armature.bone_rename_dict.get(name, name)
    side_name = renamed[:-2] + "." + renamed[-1] if renamed.endswith(("_L", "_R")) else renamed
    names = dict.fromkeys((name, renamed, side_name))
    matches = [rig.pose.bones.get(candidate) for key in names for candidate in (key, "DEF-" + key)]
    return next((bone for bone in matches if bone and bone.bone.use_deform),
                next((bone for bone in matches if bone), None))


def fraction(value):
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        return 0.0
    return max(0.0, min(1.0, value))


def particle_value(entry, property_name, index):
    series = entry.get("Particle" + property_name, [])
    return series[index] if index < len(series) else entry.get(property_name, 0.0)


def outfit_index(context, rig, entries, coordinate):
    available = {entry.get("CoordinateType", 0) for entry in entries}
    if coordinate >= 0 and coordinate in available:
        return coordinate
    if coordinate < 0:
        if len(available) == 1:
            return next(iter(available))
        visible = {int(obj["id"]) for obj in rig.children_recursive
                   if obj.get("outfit") and str(obj.get("id")).isdigit()
                   and obj.visible_get(view_layer=context.view_layer)}
        if len(visible) == 1 and visible <= available:
            return next(iter(visible))
    raise ValueError("Select a single visible outfit or choose its index when opening the JSON.")


def targets_from_export(rig, entries):
    targets = {}
    missing = set()
    for entry in entries:
        particles = entry.get("ParticleBones") or [entry.get("Root")]
        excluded = set(entry.get("Exclusions") or [])
        for index, name in enumerate(particles):
            if (not isinstance(name, str) or not name or name in excluded
                    or name.split()[0].endswith("_end")):
                continue
            bone = rig_bone(rig, name)
            if bone:
                targets.setdefault(bone.name, (entry, index))
            else:
                missing.add(name)
    return targets, missing


def body_values(path):
    if not path.is_file():
        return None
    settings = {item.get("Name"): item.get("Value") for item in read_export(path)}
    try:
        return fraction(float(settings["bustSoftness"])), fraction(float(settings["bustWeight"]))
    except (KeyError, TypeError, ValueError):
        return None


def dynamics_settings(bone, entry, index, body, collisions):
    proxy = bone.bbdObject
    modifier = next((mod for mod in proxy.modifiers if mod.type == "SOFT_BODY"), None)
    constraint = bone.constraints.get("BoneDynamics-damped-" + bone.name)
    if modifier is None or constraint is None:
        return False

    damping = fraction(particle_value(entry, "Damping", index))
    stiffness = fraction(particle_value(entry, "Stiffness", index))
    elasticity = fraction(particle_value(entry, "Elasticity", index))
    inert = fraction(particle_value(entry, "Inert", index))
    weight = fraction(entry.get("Weight", 1.0))
    gravity = entry.get("Gravity") or {}
    force = entry.get("Force") or {}
    vertical = -(gravity.get("y", 0.0) + force.get("y", 0.0))
    body_fallback = (body is not None and entry.get("Root", "").startswith("cf_d_bust01_")
                     and weight == 0.0 and entry.get("ObjectScale") == 0
                     and not entry.get("ParticleDamping"))
    if body_fallback:
        softness, body_weight = body
        damping, stiffness = 0.32, 0.46 - 0.28 * softness
        elasticity, inert = 0.10 + 0.20 * softness, 0.35
        weight, vertical = 0.52, body_weight * 0.0007

    # The Unity parameters and Blender's soft-body sliders have different scales.
    bone.boneDamping = 8.0 + 32.0 * damping
    bone.boneStiffness = 0.5 + 0.45 * stiffness
    bone.boneElasticity = 0.15 * elasticity
    bone.boneStrength = 0.82 + 0.12 * stiffness - 0.06 * inert
    bone.toggleDynamics = 0.62 * weight
    bone.boneGravity = max(-0.12, min(0.12, vertical * 50.0))
    settings = modifier.settings
    settings.goal_friction = bone.boneDamping
    settings.goal_spring = bone.boneStiffness
    settings.pull = 1.0 - bone.boneElasticity
    settings.push = 1.0 - bone.boneElasticity
    settings.goal_min = bone.boneStrength
    settings.goal_max = 1.0
    settings.effector_weights.all = 0.0
    settings.effector_weights.gravity = bone.boneGravity
    settings.collision_collection = collisions.get(frozenset(entry.get("Colliders", [])))
    settings.use_edge_collision = settings.collision_collection is not None
    settings.use_face_collision = settings.collision_collection is not None
    constraint.influence = bone.toggleDynamics
    return weight > 0.0


def apply_dynamics(context, rig, targets, body, collisions):
    scene = context.scene
    for bone in rig.pose.bones:
        proxy = bone.bbdObject
        if bone.name in targets or not proxy or not proxy.get(OWNER):
            continue
        for constraint in list(bone.constraints):
            if getattr(constraint, "target", None) == proxy and constraint.name.startswith("BoneDynamics-"):
                bone.constraints.remove(constraint)
        mesh = proxy.data
        bone.bbdObject = None
        bone.dynamics = False
        bpy.data.objects.remove(proxy, do_unlink=True)
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)
    new = [rig.pose.bones[name] for name in targets
           if not rig.pose.bones[name].bbdObject and not rig.pose.bones[name].dynamics]
    initial_mode = rig.mode
    initial_objects = tuple(context.selected_objects)
    scene_options = {key: getattr(scene, key) for key in
                     ("chainMode", "clothMode", "dynamicParent", "boneStretch")}
    backups = {key: scene.get(key) for key in scene_options}
    if new:
        try:
            for key in scene_options:
                scene[key] = False
            if initial_mode != "POSE":
                bpy.ops.object.mode_set(mode="POSE")
            with context.temp_override(selected_pose_bones=new):
                result = bpy.ops.object.add_physics()
            if "FINISHED" not in result:
                raise RuntimeError("Bone Dynamics Pro could not create the simulation.")
            for bone in new:
                if bone.bbdObject:
                    bone.bbdObject[OWNER] = True
        finally:
            for key, value in backups.items():
                if value is None:
                    del scene[key]
                else:
                    scene[key] = value
            if context.object and context.object.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            for obj in context.selected_objects:
                obj.select_set(False)
            for obj in initial_objects:
                obj.select_set(True)
            context.view_layer.objects.active = rig
            if initial_mode == "POSE":
                bpy.ops.object.mode_set(mode="POSE")

    applied = 0
    with context.temp_override(selected_pose_bones=[]):
        for name, (entry, index) in targets.items():
            bone = rig.pose.bones[name]
            if bone.bbdObject and bone.bbdObject.get(OWNER):
                applied += dynamics_settings(bone, entry, index, body, collisions)
    return applied


class apply_studio_physics(bpy.types.Operator):
    bl_idname = "kkbp.apply_studio_physics"
    bl_label = "Apply CharaStudio physics"
    bl_description = "Select KK_DynamicBoneData.json to apply CharaStudio's physics"
    bl_options = {"REGISTER", "UNDO"}

    filepath: bpy.props.StringProperty(subtype="FILE_PATH")
    filter_glob: bpy.props.StringProperty(default=DYNAMIC_BONES, options={"HIDDEN"})
    coordinate: bpy.props.IntProperty(name="Outfit index", min=-1, default=-1,
                                     description="-1 uses the visible outfit or the only one exported")

    @classmethod
    def poll(cls, context):
        obj = context.object
        return (obj is not None and obj.type == "ARMATURE" and obj.mode in {"OBJECT", "POSE"}
                and bool(obj.get("rig") or obj.get("armature")))

    def invoke(self, context, event):
        settings = context.scene.kkbp
        folder = context.object.get("kkbp_import_dir")  # characters added with "Add another KKBP character"
        if not folder and settings.import_dir and context.object.get("name") == settings.character_name:
            folder = settings.import_dir
        if not folder and context.object.get("kkbridge_source_json"):  # KKBridge VMD skeleton
            folder = str(Path(context.object["kkbridge_source_json"]).parent)
        if folder:
            self.filepath = str(Path(bpy.path.abspath(folder)) / DYNAMIC_BONES)
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def draw(self, context):
        self.layout.label(text=f"Choose the {DYNAMIC_BONES} of this character.")
        self.layout.prop(self, "coordinate")

    def execute(self, context):
        rig = context.object
        if not hasattr(bpy.types.PoseBone, "bbdObject"):
            self.report({"ERROR"}, "Enable Bone Dynamics Pro in Blender's preferences.")
            return {"CANCELLED"}
        try:
            path = Path(bpy.path.abspath(self.filepath))
            if path.name != DYNAMIC_BONES:
                raise ValueError(f"Choose the {DYNAMIC_BONES} of the export of this rig.")
            entries = read_export(path)
            if not entries:
                raise ValueError("The export has no Dynamic Bone chains.")
            collider_file = path.with_name(COLLIDERS)
            colliders = read_export(collider_file) if collider_file.is_file() else []
            coordinate = outfit_index(context, rig, entries, self.coordinate)
            targets, missing = targets_from_export(
                rig, (entry for entry in entries if entry.get("CoordinateType", 0) == coordinate))
            if not targets:
                raise ValueError("No bones of this export were found in the active rig.")
            rest_file = path.with_name(EDIT_BONES)
            rest_bones = ({item["boneName"]: item for item in read_export(rest_file)}
                          if rest_file.is_file() else {})
            body = body_values(path.with_name(BODY))
            collisions, collider_count = create_colliders(
                context.scene, rig, [item for item in colliders if item.get("CoordinateType", 0) == coordinate],
                rest_bones, targets, rig_bone)
            applied = apply_dynamics(context, rig, targets, body, collisions)
        except (OSError, ValueError, TypeError, RuntimeError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}

        rig["kkbp_dynamic_bones_json"] = json.dumps(entries, ensure_ascii=False)
        rig["kkbp_dynamic_colliders_json"] = json.dumps(colliders, ensure_ascii=False)
        skipped = len(targets) - applied + len(missing)
        self.report({"INFO"}, f"Physics active on {applied} bones. "
                              f"{collider_count} colliders. Skipped or inactive: {skipped}.")
        return {"FINISHED"}
