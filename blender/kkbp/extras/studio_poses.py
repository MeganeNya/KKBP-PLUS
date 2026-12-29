"""Build a Blender pose asset library from CharaStudio's pose list.

CharaStudio's KKBP Studio Poses plugin (Ctrl+Shift+F9) applies every pose in
UserData/Studio/pose to a character, lets the game solve it (FK, IK, base animation) and
writes the bone rotations to poses.kkposes.json. This operator puts those rotations on the
Rigify FK controls of the selected KKBP rig and saves one single-frame action per pose,
marked as an asset, in <library>/Poses/<pack>/<folder>/, with a catalog for every folder.
"""

from collections import defaultdict
import json
from pathlib import Path
import re
import time
import uuid

import bpy
from mathutils import Matrix, Vector

from .studio_motion import UNITY_TO_BLENDER, DEFAULT_GAME, capture_bone, kkbp_name, rigify_deform_names, weighted_groups
from .studio_physics import EDIT_BONES


POSES_FILE = Path("UserData") / "Studio" / "KKBP_Poses" / "poses.kkposes.json"
DEFAULT_LIBRARY = Path.home() / "Documents" / "Blender" / "Assets" / "Movimientos_CharaStudio_y_KKBP" / "CharaStudio"
CATALOGS = "blender_assets.cats.txt"
TAG = "KKBP Rigify"
WAIST = "cf_s_waist01"
C3 = UNITY_TO_BLENDER.to_3x3()
C3_INV = C3.inverted()
LIMBS = ("Left arm_parent", "Right arm_parent", "Left leg_parent", "Right leg_parent")


def control_map():
    """(Rigify control, Koikatsu bone) in parent-before-child order."""
    pairs = [("torso", "cf_j_hips"), ("Hips_fk", "cf_j_hips"), ("Pelvis", "cf_j_waist01"),
             ("cf_j_waist02", "cf_j_waist02"), ("Spine_fk", "cf_j_spine01"), ("Chest_fk", "cf_j_spine02"),
             ("Upper Chest_fk", "cf_j_spine03"), ("neck", "cf_j_neck"), ("head", "cf_j_head")]
    for side, s in (("Left", "_L"), ("Right", "_R")):
        pairs += [(f"{side} shoulder", "cf_j_shoulder" + s), (f"{side} arm_fk", "cf_j_arm00" + s),
                  (f"{side} elbow_fk", "cf_j_forearm01" + s), (f"{side} wrist_fk", "cf_j_hand" + s)]
        for finger in ("thumb", "index", "middle", "ring", "little"):
            for i in (1, 2, 3):
                kk = f"cf_j_{finger}0{i}{s}"
                pairs.append((kkbp_name(kk), kk))
        pairs += [(f"{side} leg_fk", "cf_j_thigh00" + s), (f"{side} knee_fk", "cf_j_leg01" + s),
                  (f"{side} ankle_fk", "cf_j_foot" + s), (f"{side} toe_fk", "cf_j_toes" + s)]
    return pairs


def unity_rotation(q):
    """Unity quaternion [x, y, z, w] -> Unity rotation matrix (same numbers as Unity's)."""
    from mathutils import Quaternion
    return Quaternion((q[3], q[0], q[1], q[2])).normalized().to_matrix()


def rest_rotations(path):
    """World rest rotations of the Unity bones, from KK_EditBoneInfo.json."""
    items = json.loads(Path(path).read_text(encoding="utf-8"))
    rest = {}
    for item in items:
        values = item.get("worldTransform")
        if not values or len(values) != 16:
            continue
        m = Matrix([values[i:i + 4] for i in range(0, 16, 4)]).to_3x3()
        if abs(m.determinant()) < 1e-12:
            continue
        rest.setdefault(item["boneName"], m.normalized())
    return rest


def latest_reference():
    exports = DEFAULT_GAME / "Export_PMX"
    if not exports.is_dir():
        return ""
    candidates = sorted((p for p in exports.glob(f"*/{EDIT_BONES}")), key=lambda p: p.stat().st_mtime, reverse=True)
    return str(candidates[0]) if candidates else ""


def catalog_path(rel_file):
    """'~Duck/Standing/B HipHold.dat' -> 'Poses/Duck/Standing'."""
    parts = [re.sub(r"^[~\s]+", "", part).strip() or part for part in Path(rel_file).parent.parts]
    return "/".join(["Poses", *[p.replace("/", "_").replace(":", "_") for p in parts]])


def catalog_uuid(path):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "kkbp-studio-poses/" + path))


def library_root(folder):
    """Blender only reads the catalog file at the root of the asset library that holds the folder."""
    folder = Path(folder).resolve()
    for lib in bpy.context.preferences.filepaths.asset_libraries:
        root = Path(bpy.path.abspath(lib.path)).resolve()
        if folder == root or root in folder.parents:
            return root
    return folder


def ensure_catalogs(library, paths):
    file = library_root(library) / CATALOGS
    text = file.read_text(encoding="utf-8") if file.exists() else "VERSION 1\n"
    known = set()
    for line in text.splitlines():
        if line and not line.startswith(("#", "VERSION")) and line.count(":") >= 2:
            known.add(line.split(":")[1])
    wanted = set()
    for path in paths:
        parts = path.split("/")
        wanted.update("/".join(parts[:i]) for i in range(1, len(parts) + 1))
    new = sorted(wanted - known)
    if new:
        if not text.endswith("\n"):
            text += "\n"
        text += "".join(f"{catalog_uuid(p)}:{p}:{p.replace('/', ' - ')}\n" for p in new)
        file.write_text(text, encoding="utf-8")
    ids = {}
    for line in text.splitlines():
        if line and not line.startswith(("#", "VERSION")) and line.count(":") >= 2:
            cid, cpath = line.split(":")[:2]
            ids[cpath] = cid
    return ids


def set_preview(action, path):
    """Use the thumbnail CharaStudio rendered for this pose as the asset preview."""
    if not path.exists():
        return False
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        preview = action.preview_ensure()
        preview.image_size = image.size
        preview.image_pixels_float = image.pixels[:]
    finally:
        bpy.data.images.remove(image)
    return True


def rotation_path(pb):
    if pb.rotation_mode == "QUATERNION":
        return "rotation_quaternion"
    if pb.rotation_mode == "AXIS_ANGLE":
        return "rotation_axis_angle"
    return "rotation_euler"


class build_studio_pose_library(bpy.types.Operator):
    bl_idname = "kkbp.build_studio_pose_library"
    bl_label = "Create CharaStudio pose library"
    bl_description = ("Turns poses.kkposes.json (Ctrl+Shift+F9 in CharaStudio) into pose assets "
                      "for the selected rig, in folders and catalogs like the animations")
    bl_options = {"REGISTER"}

    filepath: bpy.props.StringProperty(name="poses.kkposes.json", subtype="FILE_PATH")
    filter_glob: bpy.props.StringProperty(default="*.kkposes.json", options={"HIDDEN"})
    library: bpy.props.StringProperty(name="Library", subtype="DIR_PATH", default=str(DEFAULT_LIBRARY))
    reference: bpy.props.StringProperty(name="Reference KK_EditBoneInfo.json", subtype="FILE_PATH")

    @classmethod
    def poll(cls, context):
        return context.mode in {"OBJECT", "POSE"} and context.object is not None and context.object.type == "ARMATURE"

    def invoke(self, context, event):
        settings = context.scene.kkbp
        if not self.reference:
            if settings.import_dir and (Path(bpy.path.abspath(settings.import_dir)) / EDIT_BONES).exists():
                self.reference = str(Path(bpy.path.abspath(settings.import_dir)) / EDIT_BONES)
            else:
                self.reference = latest_reference()
        default = DEFAULT_GAME / POSES_FILE
        if not self.filepath and default.exists():
            self.filepath = str(default)
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        rig = context.object
        missing = [name for name in ("torso", *LIMBS) if name not in rig.pose.bones]
        if missing:
            self.report({"ERROR"}, "The active object is not a KKBP Rigify rig (missing: " + ", ".join(missing) + ").")
            return {"CANCELLED"}
        try:
            data = json.loads(Path(bpy.path.abspath(self.filepath)).read_text(encoding="utf-8"))
            if data.get("format") != "KKBPStudioPoses":
                raise ValueError("is not a KKBP Studio Poses file")
            rest_u = rest_rotations(bpy.path.abspath(self.reference))
        except Exception as error:
            self.report({"ERROR"}, f"Could not read: {error}")
            return {"CANCELLED"}
        library = Path(bpy.path.abspath(self.library))
        if not library.is_dir():
            self.report({"ERROR"}, f"The library folder does not exist: {library}")
            return {"CANCELLED"}

        pairs = [(c, kk) for c, kk in control_map() if c in rig.pose.bones and kk in rest_u]
        waist = capture_bone(rig, WAIST, rigify_deform_names(), weighted_groups(rig))
        rest_waist_u = data.get("rest_waist")
        scale = None
        if waist is not None and rest_waist_u and rest_waist_u[1] > 1e-4:
            scale = waist.bone.head_local.z / rest_waist_u[1]
        else:
            self.report({"WARNING"}, "The hips could not be measured: the poses will not move the torso.")

        source_folder = Path(bpy.path.abspath(self.filepath)).parent
        groups = defaultdict(list)
        for pose in data.get("poses", []):
            groups[catalog_path(pose["file"])].append(pose)
        catalog_ids = ensure_catalogs(library, groups)

        # Work in a scene that only holds the rig, so heavy meshes are not evaluated per bone.
        window = context.window
        original_scene = window.scene
        temp = bpy.data.scenes.new("KKBP poses (temporary)")
        temp.collection.objects.link(rig)
        saved_basis = {pb.name: pb.matrix_basis.copy() for pb in rig.pose.bones}
        saved_props = {name: rig.pose.bones[name].get("IK_FK") for name in LIMBS}
        rig.animation_data_create()
        saved_action = rig.animation_data.action
        saved_slot = getattr(rig.animation_data, "action_slot", None)
        rig.animation_data.action = None
        window.scene = temp
        layer = temp.view_layers[0]

        wm = context.window_manager
        total = sum(len(v) for v in groups.values())
        wm.progress_begin(0, max(total, 1))
        written, count, previews = 0, 0, 0
        started = time.monotonic()
        try:
            for cpath, poses in sorted(groups.items()):
                actions = []
                for pose in poses:
                    count += 1
                    wm.progress_update(count)
                    action = self.build_pose(rig, layer, pose, pairs, rest_u, waist, rest_waist_u, scale)
                    if action is None:
                        continue
                    action.asset_mark()
                    action.asset_data.catalog_id = catalog_ids.get(cpath, "")
                    action.asset_data.tags.new(TAG, skip_if_exists=True)
                    action.asset_data.description = (cpath.replace("Poses/", "CharaStudio > Poses > ", 1).replace("/", " > ")
                                                     + ". One-frame pose.")
                    action.use_fake_user = True
                    if pose.get("preview") and set_preview(action, source_folder / pose["preview"]):
                        previews += 1
                    actions.append(action)
                if actions:
                    folder = library / Path(cpath)
                    folder.mkdir(parents=True, exist_ok=True)
                    target = folder / ("Poses_" + Path(cpath).name + ".blend")
                    bpy.data.libraries.write(str(target), set(actions), fake_user=True, compress=True)
                    written += len(actions)
                    print(f"KKBP poses: {len(actions)} -> {target}")
                for action in actions:
                    bpy.data.actions.remove(action)
        finally:
            wm.progress_end()
            rig.animation_data.action = saved_action
            if saved_slot is not None and saved_action is not None:
                try:
                    rig.animation_data.action_slot = saved_slot
                except Exception:
                    pass
            for name, basis in saved_basis.items():
                rig.pose.bones[name].matrix_basis = basis
            for name, value in saved_props.items():
                if value is not None:
                    rig.pose.bones[name]["IK_FK"] = value
            window.scene = original_scene
            temp.collection.objects.unlink(rig)
            bpy.data.scenes.remove(temp)
            context.view_layer.update()

        failed = len(data.get("failed", []))
        seconds = round(time.monotonic() - started)
        lines = [f"{written} poses in {len(groups)} folders · {previews} thumbnails · {seconds // 60} min {seconds % 60} s",
                 f"Saved in {library / 'Poses'}",
                 "Reload the Asset Browser and open the Poses catalog."]
        if failed:
            lines.append(f"{failed} poses could not be read in CharaStudio.")
        ok = written > 0 and not failed
        self.report({"INFO"}, lines[0])

        def draw(menu, _context):
            for line in lines:
                menu.layout.label(text=line)
        context.window_manager.popup_menu(draw, title="Done" if ok else "Finished with warnings",
                                          icon="CHECKMARK" if ok else "ERROR")
        return {"FINISHED"}

    def build_pose(self, rig, layer, pose, pairs, rest_u, waist, rest_waist_u, scale):
        bones = pose.get("bones", {})
        for pb in rig.pose.bones:
            pb.matrix_basis = Matrix.Identity(4)
        for name in LIMBS:
            rig.pose.bones[name]["IK_FK"] = 1.0
        layer.update()

        keyed = []
        for control, kk in pairs:
            q = bones.get(kk)
            if q is None:
                continue
            pb = rig.pose.bones[control]
            delta = C3 @ (unity_rotation(q) @ rest_u[kk].inverted()) @ C3_INV
            target = delta @ pb.bone.matrix_local.to_3x3().normalized()
            head = pb.matrix.translation.copy()
            pb.matrix = Matrix.Translation(head) @ target.to_4x4()
            if control != "torso":
                pb.location = (0.0, 0.0, 0.0)
            layer.update()
            if control == "torso" and scale is not None and pose.get("waist") and waist is not None:
                moved = Vector(pose["waist"]) - Vector(rest_waist_u)
                goal = waist.bone.head_local + scale * (C3 @ moved)
                current = waist.matrix.translation
                pb.matrix = Matrix.Translation(goal - current) @ pb.matrix
                layer.update()
            keyed.append(pb)
        if not keyed:
            return None

        action = bpy.data.actions.new(pose.get("name") or Path(pose["file"]).stem)
        rig.animation_data.action = action
        for pb in keyed:
            pb.keyframe_insert(rotation_path(pb), frame=1, group=pb.name)
            if pb.name == "torso":
                pb.keyframe_insert("location", frame=1, group=pb.name)
        for name in LIMBS:
            rig.pose.bones[name].keyframe_insert('["IK_FK"]', frame=1, group=name)
        rig.animation_data.action = None
        return action
