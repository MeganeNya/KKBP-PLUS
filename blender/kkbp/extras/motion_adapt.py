"""A CharaStudio capture (.kkmotion) on a body that is not the one that was captured.

A capture holds the final place of every bone. On its own character that is exact; on another one, or after the sliders
of "Edit character", it stretches the mesh to the captured body. Here only the turns of the joints are taken, on the
bones of this body, and the way it travels in steps of the size of its legs. What belongs to each character (skin
helpers, face, hair, skirt, breasts) is not taken: the rig moves the first ones and the live physics the others.
"""

import numpy as np
from mathutils import Matrix

ADAPTED = "kkbp_adapted"            # on the helper armature: it carries only the motion of the joints
JOINTS = "kkbp_joints"              # on the rig: joint_corrections.py is on
LEGS = [(f"cf_j_{a}_{s}", f"cf_j_{b}_{s}") for s in "LR" for a, b in (("thigh00", "leg01"), ("leg01", "leg03"))]
# Not the forearm: the exporter of the character maker leaves the hand 2 cm closer to the elbow than Studio's.
LIMBS = LEGS + [("cf_j_arm00_L", "cf_j_forearm01_L"), ("cf_j_arm00_R", "cf_j_forearm01_R")]
SAME = .03                          # a slightly different height is still the same character
TO_BLENDER = np.array(((-1.0, 0, 0), (0, 0, -1.0), (0, 1.0, 0)))


def pairs(rig):
    """(bone of KKBP's rig, bone of the game whose pose it takes). A rig with the game's joint corrections untwists
    the arm and the thigh itself; the others take what the game leaves in the first part of the limb."""
    arm, thigh = ("cf_j_arm00", "cf_j_thigh00") if JOINTS in rig else ("cf_d_arm01", "cf_d_thigh01")
    found = [("root", "cf_n_height"), ("tweak_Hips", "cf_j_hips"), ("Pelvis", "cf_j_waist01"),
             ("tweak_Spine", "cf_j_spine01"), ("tweak_Chest", "cf_j_spine02"), ("tweak_Upper Chest", "cf_j_spine03"),
             ("tweak_Neck", "cf_j_neck"), ("ORG-Neck", "cf_j_neck"), ("ORG-Head", "cf_j_head")]
    for s, side in (("L", "Left"), ("R", "Right")):
        found += [(f"{side} shoulder", f"cf_j_shoulder_{s}"), (f"ORG-{side} arm", f"{arm}_{s}"),
                  (f"ORG-{side} elbow", f"cf_j_forearm01_{s}"), (f"ORG-{side} wrist", f"cf_j_hand_{s}"),
                  (f"ORG-{side} leg", f"{thigh}_{s}"), (f"ORG-{side} knee", f"cf_j_leg01_{s}"),
                  (f"ORG-{side} ankle", f"cf_j_leg03_{s}"), (f"ORG-{side} toe", f"cf_j_toes_{s}")]
        found += [(f"ORG-Thumb{i}_{s}", f"cf_j_thumb0{i + 1}_{s}") for i in range(3)]
        found += [(f"ORG-{finger}{i}_{s}", f"cf_j_{name}0{i}_{s}") for i in (1, 2, 3) for name, finger in
                  (("index", "IndexFinger"), ("middle", "MiddleFinger"), ("ring", "RingFinger"), ("little", "LittleFinger"))]
    return [(target, joint) for target, joint in found if target in rig.pose.bones]


def rests(items):
    return {item["boneName"]: np.array(item["worldTransform"], float).reshape(4, 4) for item in items}


def turns(matrices):
    """The rotation of each matrix, without its scale or shear."""
    u, _sizes, v = np.linalg.svd(matrices[..., :3, :3])
    return u @ v


class Body:
    """The joints of the captured character, in Blender's axes."""

    def __init__(self, capture):
        data, names, offset, self.fps, self.frames = capture
        self.samples = np.frombuffer(data, "<f4", self.frames * len(names) * 16, offset).reshape(self.frames, len(names), 4, 4)
        self.index, self.above = {}, {}
        for index, (name, parent, _local, _instance, _bind, path) in enumerate(names):
            if name.startswith("cf_") and not any(p == "vmdAnimation" or p.startswith("ca_slot") for p in path):
                if name not in self.index:
                    self.index[name], self.above[name] = index, parent

    def places(self, name):
        return self.samples[:, self.index[name], :3, 3].astype(float) @ TO_BLENDER.T

    def turns(self, name):
        return turns(TO_BLENDER @ self.samples[:, self.index[name], :3, :3].astype(float) @ TO_BLENDER.T)

    def length(self, a, b):
        return float(np.median(np.linalg.norm(self.places(a) - self.places(b), axis=1)))

    def complete(self, rest):
        """Whether it has what is needed to move another body (the first captures had no parents)."""
        needed = {"cf_n_height", "cf_j_hips", *(name for pair in LIMBS for name in pair)}
        return needed <= self.index.keys() and needed <= rest.keys() and bool(self.above["cf_j_hips"])


def other_body(body, exported, now):
    """Why the capture cannot be put as it is on this character, or None. `exported` and `now`: the bones at rest as
    KKBP exported them and with the sliders of the character."""
    if any(abs(body.length(a, b) / max(np.linalg.norm(now[a][:3, 3] - now[b][:3, 3]), 1e-6) - 1) > SAME for a, b in LIMBS):
        return "another body"
    if any(np.abs(now[name] - rest).max() > 1e-3 for name, rest in exported.items()
           if name in now and name.startswith(("cf_j_", "cf_d_", "cf_s_"))):
        return "sliders changed"
    return None


def adapt(rig, body, now, shift):
    """The capture and the matches that studio_motion.create_helper() takes, for the body of this rig."""
    wanted = [(target, joint) for target, joint in pairs(rig) if joint in body.index and joint in now]
    turn, place = {}, {}

    def turned(name):
        if name not in turn:
            turn[name] = body.turns(name) @ turns(now[name]).T
        return turn[name]

    def placed(name):
        """Where the joint is, seen from the hips: the bones of this body with the captured turns."""
        if name == "cf_j_hips":
            return np.zeros((body.frames, 3))
        if name not in place:
            above = body.above[name]
            while above not in now or above not in body.index:
                above = body.above[above]
            place[name] = placed(above) + turned(above) @ (now[name][:3, 3] - now[above][:3, 3])
        return place[name]

    size = (sum(np.linalg.norm(now[a][:3, 3] - now[b][:3, 3]) for a, b in LEGS)
            / sum(body.length(a, b) for a, b in LEGS))
    hips = [f"cf_j_thigh00_{s}" for s in "LR"]
    travel = size * sum(body.places(name) for name in hips) / 2 - sum(placed(name) for name in hips) / 2

    joints = list(dict.fromkeys(joint for _target, joint in wanted))
    samples = np.zeros((body.frames, len(joints), 4, 4))
    samples[..., 3, 3] = 1
    for index, name in enumerate(joints):
        where = size * body.places(name) if name == "cf_n_height" else travel + placed(name)
        samples[:, index, :3, :3] = TO_BLENDER.T @ turned(name) @ turns(now[name]) @ TO_BLENDER
        samples[:, index, :3, 3] = where @ TO_BLENDER
    matches = {}
    for target, joint in wanted:
        rest = np.eye(4)
        rest[:3, :3], rest[:3, 3] = turns(now[joint]), now[joint][:3, 3]
        matches[target] = (joints.index(joint), Matrix(rest.tolist()).inverted() @ shift @ rig.data.bones[target].matrix_local)
    return (samples.astype("<f4").tobytes(), joints, 0, body.fps, body.frames), matches, size
