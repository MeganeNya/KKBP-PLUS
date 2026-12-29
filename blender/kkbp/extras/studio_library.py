"""Animation library from the user's own CharaStudio.

KKBP Studio Poses (job mode, KKBP.StudioJob.cs) records every animation the user ticked, frame by frame: the position
of the waist and the rotation of 52 bones. Here they become actions on the FK controls of a KKBP Rigify rig, marked as
assets, with the picture CharaStudio took of the first frame.

Posing the rig on every frame would take hours. The rotation a control needs only depends on its bone and on the bone
its parent follows, so the rig is posed a few times to find out who that parent is (`learn`) and everything else
is arithmetic with numpy. `check` measures the difference with the rig posed for real.
"""

import json
from pathlib import Path
import re

import bpy
import numpy as np
from mathutils import Matrix

from .studio_motion import UNITY_TO_BLENDER, capture_bone, rigify_deform_names, weighted_groups
from .studio_poses import (LIMBS, TAG, WAIST, build_studio_pose_library, catalog_path, control_map, ensure_catalogs,
                           rest_rotations, set_preview)

C3 = np.array(UNITY_TO_BLENDER.to_3x3())
PER_FILE = 100          # actions in one .blend
LOOP, PLAIN = "[Loop] ", "[Animation] "


def clean(name):
    """A name that works as a catalog and as a folder on Windows."""
    return re.sub(r'[<>:"|?*\\\x00-\x1f]', "_", name).strip(" .~") or "_"


def rotations(q):
    """(..., 4) quaternions x y z w -> (..., 3, 3)."""
    q = q / np.linalg.norm(q, axis=-1, keepdims=True)
    x, y, z, w = np.moveaxis(q, -1, 0)
    return np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w),
                     2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w),
                     2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)], -1).reshape(*q.shape[:-1], 3, 3)


def quaternions(m):
    """(n, 3, 3) -> (n, 4) w x y z, without jumps of sign from one frame to the next."""
    d = np.stack([m[:, 0, 0], m[:, 1, 1], m[:, 2, 2]], -1)
    trace = d.sum(-1)
    # The largest of the four components is worked out first: it never divides by something close to zero.
    size = np.stack([trace, *(2 * d[:, i] - trace for i in range(3))], -1)
    best = size.argmax(-1)
    s = np.sqrt(np.maximum(1 + size[np.arange(len(m)), best], 1e-12)) * 2
    a, b, c = m[:, 2, 1] - m[:, 1, 2], m[:, 0, 2] - m[:, 2, 0], m[:, 1, 0] - m[:, 0, 1]
    xy, xz, yz = m[:, 0, 1] + m[:, 1, 0], m[:, 0, 2] + m[:, 2, 0], m[:, 1, 2] + m[:, 2, 1]
    q = np.stack([np.stack([s * s / 4, a, b, c], -1), np.stack([a, s * s / 4, xy, xz], -1),
                  np.stack([b, xy, s * s / 4, yz], -1), np.stack([c, xz, yz, s * s / 4], -1)], 1)[np.arange(len(m)), best] / s[:, None]
    flips = np.cumprod(np.where((q[1:] * q[:-1]).sum(-1) < 0, -1.0, 1.0))
    q[1:] *= flips[:, None]
    return q


def halfway(a, b, weight):
    """Rotations between a and b, as a Copy Rotation constraint of that influence does."""
    out = []
    for x, y in zip(a, b):
        out.append(np.array(Matrix(x).to_quaternion().slerp(Matrix(y).to_quaternion(), weight).to_matrix()))
    return np.array(out)


class Rig:
    """What has to be known of a rig to put the recordings on it."""

    def __init__(self, rig, reference, names, rest_waist):
        rest = rest_rotations(reference)
        self.rig, self.names, self.rest_waist = rig, names, rest_waist
        self.rest_u = rest
        self.pairs = [(c, kk) for c, kk in control_map() if c in rig.pose.bones and kk in rest and kk in names]
        self.undo = np.array([np.array(rest[n].inverted()) if n in rest else np.eye(3) for n in names])
        self.rest = {c: np.array(rig.pose.bones[c].bone.matrix_local.to_3x3().normalized()) for c, _ in self.pairs}
        self.waist = capture_bone(rig, WAIST, rigify_deform_names(), weighted_groups(rig))
        if self.waist is None or not rest_waist or rest_waist[1] < 1e-4:
            raise RuntimeError("The hips of this rig could not be measured")
        self.waist_rest = np.array(self.waist.bone.head_local)
        self.scale = float(self.waist_rest[2]) / rest_waist[1]
        self.torso = np.array(rig.pose.bones["torso"].bone.head_local)
        self.parents = {}

    def deltas(self, q):
        """How much every bone has turned from its rest, in Blender's axes: (frames, bones, 3, 3)."""
        return C3 @ (rotations(q) @ self.undo) @ C3.T

    def pose(self, layer, q, waist):
        """The rig posed for real, one control after another, as the pose library does. Slow."""
        pose = {"name": "calibration", "file": "calibration", "waist": [float(v) for v in waist],
                "bones": {n: [float(v) for v in q[i]] for i, n in enumerate(self.names)}}
        action = build_studio_pose_library.build_pose(None, self.rig, layer, pose, self.pairs, self.rest_u, self.waist,
                                                      self.rest_waist, self.scale)
        bpy.data.actions.remove(action)
        return {c: self.rig.pose.bones[c].matrix_basis.copy() for c, _ in self.pairs}

    def learn(self, layer, frames=4):
        """Finds the bone each control hangs from, on made-up frames where every bone turns its own way.

        On recorded frames two bones can turn almost the same, and the wrong one of them was taken."""
        random = np.random.default_rng(0)
        axis = random.normal(size=(frames, len(self.names), 3))
        half = np.radians(random.uniform(15, 40, axis.shape[:2] + (1,))) / 2
        turned = rotations(np.concatenate([axis / np.linalg.norm(axis, axis=-1, keepdims=True) * np.sin(half), np.cos(half)], -1))
        q = np.stack([quaternions(m)[:, [1, 2, 3, 0]] for m in turned @ np.swapaxes(self.undo, 1, 2)])
        waist = np.tile(np.array(self.rest_waist, float), (frames, 1))
        D = self.deltas(q)
        index = {n: i for i, n in enumerate(self.names)}
        real = [self.pose(layer, q[f], waist[f]) for f in range(len(q))]
        worst = 0.0
        for control, kk in self.pairs:
            R = self.rest[control]
            basis = np.array([np.array(r[control].to_3x3().normalized()) for r in real])
            wanted = D[:, index[kk]] @ R @ np.swapaxes(basis, 1, 2) @ R.T
            errors = {None: np.abs(wanted - np.eye(3)).max(), **{i: np.abs(wanted - D[:, i]).max() for i in index.values()}}
            best = min(errors, key=errors.get)
            follow = self.rig.pose.bones[control].parent.constraints.get("Copy Rotation") if errors[best] > 0.001 else None
            if follow:      # the neck of Rigify: part of the way between the chest and the torso
                hips = index["cf_j_hips"]
                errors = {(i, follow.influence): np.abs(wanted - halfway(D[:, i], D[:, hips], follow.influence)).max() for i in index.values()}
                best = min(errors, key=errors.get)
            self.parents[control] = best
            worst = max(worst, errors[best])
            if errors[best] > 0.02:
                raise RuntimeError(f"{control} does not follow any bone of the recording ({errors[best]:.3f})")
        return worst

    def solve(self, q, waist):
        """{control: (frames, 4) quaternions} and the location of the torso, for a whole recording."""
        D = self.deltas(q)
        index = {n: i for i, n in enumerate(self.names)}
        out = {}
        for control, kk in self.pairs:
            R, parent = self.rest[control], self.parents[control]
            if isinstance(parent, tuple):
                before = halfway(D[:, parent[0]], D[:, index["cf_j_hips"]], parent[1])
            else:
                before = np.eye(3)[None] if parent is None else D[:, parent]
            turn = np.swapaxes(before, 1, 2) @ D[:, index[kk]]
            out[control] = quaternions(R.T @ turn @ R)
        goal = self.waist_rest + self.scale * (waist - np.array(self.rest_waist)) @ C3.T
        hips = D[:, index["cf_j_hips"]]
        moved = goal - (self.torso + (hips @ (self.waist_rest - self.torso)))
        return out, moved @ self.rest["torso"]

    def check(self, layer, q, waist):
        """Largest difference with the rig posed for real: (degrees, metres)."""
        turns, places = self.solve(q, waist)
        angle = distance = 0.0
        for f in range(len(q)):
            real = self.pose(layer, q[f], waist[f])
            for control, basis in real.items():
                a, b = np.array(basis.to_quaternion().normalized()), turns[control][f]
                angle = max(angle, np.degrees(2 * np.arccos(min(1.0, abs(float(a @ b))))))
            distance = max(distance, float(np.abs(np.array(real["torso"].translation) - places[f]).max()))
        return angle, distance


def read(folder, item, bones):
    """(frames, 3) waist and (frames, bones, 4) rotations of one animation."""
    kind = np.dtype([("waist", "<f4", 3), ("q", "<i2", (bones, 4))])
    data = np.fromfile(Path(folder) / item["file"], kind, item["frames"], offset=item["offset"])
    return data["waist"].astype(float), data["q"].astype(float) / 32767


def curve(bag, path, i, values, group):
    # A channel that does not move is one key: most of the fingers of most animations.
    if np.ptp(values) < 2e-4:
        values = values[:1]
    fcurve = bag.fcurves.new(path, index=i, group_name=group)
    fcurve.keyframe_points.add(len(values))
    points = np.empty((len(values), 2), np.float32)
    points[:, 0] = np.arange(1, len(values) + 1)
    points[:, 1] = values
    fcurve.keyframe_points.foreach_set("co", points.ravel())
    fcurve.keyframe_points.foreach_set("interpolation", np.ones(len(values), np.int32))     # linear
    fcurve.update()


def make_action(name, turns, places, frames, loop):
    action = bpy.data.actions.new(name)
    slot = action.slots.new("OBJECT", "Rig")
    bag = action.layers.new("Layer").strips.new(type="KEYFRAME").channelbag(slot, ensure=True)
    for control, q in turns.items():
        path = f'pose.bones["{bpy.utils.escape_identifier(control)}"]'
        for i in range(4):
            curve(bag, path + ".rotation_quaternion", i, q[:, i], control)
        if control == "torso":
            for i in range(3):
                curve(bag, path + ".location", i, places[:, i], control)
    for limb in LIMBS:
        curve(bag, f'pose.bones["{limb}"]["IK_FK"]', 0, np.ones(1), limb)
    if frames > 1:
        action.use_frame_range = True
        action.frame_start, action.frame_end = 1, frames
        action.use_cyclic = loop        # the last frame is the first one again
    return action


def alone(rig):
    """A scene with the rig and nothing else: the meshes are not worked out again for every control."""
    scene = bpy.data.scenes.new("KKBP library")
    scene.collection.objects.link(rig)
    bpy.context.window.scene = scene
    rig.animation_data_create()
    rig.animation_data.action = None
    return scene.view_layers[0]


def animations(source):
    """(names of the bones, rest of the waist, items) of the animations recorded by the job."""
    source = Path(source)
    data = json.loads((source / "animations.json").read_text(encoding="utf-8"))
    count = len(data["bones"])
    return data["bones"], data["rest_waist"], [{
        "catalog": "Animations/" + "/".join(clean(p.replace("/", "_")) for p in item["folder"].split("/", 1)), "name": item["name"], "loop": item["loop"],
        "still": item["frames"] == 1, "picture": item.get("preview") and source / item["preview"],
        "about": ("One-frame pose" if item["frames"] == 1 else f"{item['frames']} frames at {data['fps']} fps") + " · " + item["folder"],
        "read": lambda item=item: read(source, item, count)} for item in data["animations"]]


def poses(file):
    """The same for the still poses (poses.kkposes.json)."""
    file = Path(file)
    data = json.loads(file.read_text(encoding="utf-8"))
    names = list(data["poses"][0]["bones"]) if data["poses"] else []

    def load(pose):
        return np.array([pose["waist"]], float), np.array([[pose["bones"][n] for n in names]], float)
    return names, data["rest_waist"], [{
        "catalog": "/".join(clean(p) for p in catalog_path(pose["file"]).split("/")), "name": pose["name"], "loop": False, "still": True,
        "picture": pose.get("preview") and file.parent / pose["preview"], "about": "One-frame pose · " + pose["file"],
        "read": lambda pose=pose: load(pose)} for pose in data["poses"]]


def build(rig, layer, recording, reference, library, loops=True, progress=lambda done, total, text: None):
    """Writes the assets of a recording, animations(...) or poses(...), in the library."""
    names, rest_waist, items = recording
    library = Path(library)
    if not items:
        return {"assets": 0}
    solver = Rig(rig, reference, names, rest_waist)
    solver.learn(layer)
    picks = [items[i]["read"]() for i in np.linspace(0, len(items) - 1, 8).astype(int)]     # to check it
    waist = np.array([w[len(w) // 3] for w, _ in picks])
    q = np.array([r[len(r) // 3] for _, r in picks])
    angle, distance = solver.check(layer, q, waist)
    if angle > 0.5 or distance > 0.002:
        raise RuntimeError(f"The rig does not follow the recording: {angle:.2f} degrees, {distance * 1000:.1f} mm")

    groups = {}
    for item in items:
        groups.setdefault(item["catalog"], []).append(item)
    catalogs = ensure_catalogs(library, groups)
    done = written = looped = 0
    for catalog, members in groups.items():
        folder = library / catalog
        folder.mkdir(parents=True, exist_ok=True)
        for start in range(0, len(members), PER_FILE):
            actions = []
            for item in members[start:start + PER_FILE]:
                done += 1
                progress(done, len(items), f"{catalog} · {item['name']}")
                w, r = item["read"]()
                loop = bool(item["loop"] and loops and not item["still"])
                action = make_action(("" if item["still"] else LOOP if loop else PLAIN) + item["name"], *solver.solve(r, w), len(w), loop)
                action.asset_mark()
                action.asset_data.catalog_id = catalogs.get(catalog, "")
                for tag in (TAG, "Pose" if item["still"] else "Loop" if loop else "Animation"):
                    action.asset_data.tags.new(tag, skip_if_exists=True)
                action.asset_data.description = item["about"]
                if item["picture"]:
                    set_preview(action, item["picture"])
                looped += loop
                actions.append(action)
            name, number = clean(Path(catalog).name), 1
            while (file := folder / (f"{name} {number}.blend" if number > 1 else f"{name}.blend")).exists():
                number += 1         # what the library already had stays
            bpy.data.libraries.write(str(file), set(actions), fake_user=True, compress=True)
            written += len(actions)
            for action in actions:
                bpy.data.actions.remove(action)
    return {"assets": written, "loops": looped, "groups": len(groups), "angle": round(float(angle), 3), "mm": round(distance * 1000, 2)}
