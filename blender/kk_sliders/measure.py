"""Measures the average character of Koikatsu, the one that fitting.py puts inside the others.

It comes from KK_AverageBody.json, the base body that KKBP Studio Poses writes from the installed game, with every slider
at 50. The nipples and the genitals are left out; their weights go to the bust and the hips.
"""

import re

import numpy as np

from . import fitting
from .formulas import AXES, HEIGHT, SWAP, euler
from .table import BONES

JOINTS = {"cf_j_hips": "hips", "cf_j_neck": "neck", "cf_j_head": "head"}
GROUPS = {"cf_j_hips": "trunk", "cf_j_neck": "neck", "cf_j_head": "head"}
for side in "LR":
    for bone, role in (("cf_j_arm00", "upper_arm"), ("cf_j_forearm01", "lower_arm"), ("cf_j_hand", "hand"),
                       ("cf_j_thigh00", "thigh"), ("cf_j_leg01", "shin"), ("cf_j_foot", "foot"), ("cf_j_toes", "toe")):
        JOINTS[f"{bone}_{side}"] = GROUPS[f"{bone}_{side}"] = f"{role}.{side}"
    JOINTS[f"cf_j_shoulder_{side}"] = f"shoulder.{side}"
    for finger in fitting.FINGERS:
        for number in (1, 2, 3):
            role = f"{finger}{number - (finger == 'thumb')}.{side}"
            JOINTS[f"cf_j_{finger}0{number}_{side}"] = GROUPS[f"cf_j_{finger}0{number}_{side}"] = role


def skeleton(raw, average):
    """Names, parents and worlds of the bones of the game with every slider at 50, in the axes of Blender."""
    names, parents, worlds = [], [], []
    for name, above, *numbers in raw["bones"]:
        if name in names:
            continue
        position, (x, y, z, w), scale = np.array(numbers[:3], float), numbers[3:7], np.array(numbers[7:], float)
        rotation = np.array(((1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
                             (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
                             (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y))))
        channels = average.get(name, {})
        for channel in range(3):
            position[channel] = channels.get(channel, position[channel])
        if 3 in channels or 4 in channels or 5 in channels:
            rotation = euler(*(channels.get(channel, 0.0) for channel in (3, 4, 5)))
        scale = np.array([channels.get(channel, scale[channel - 6]) for channel in (6, 7, 8)])
        if name == HEIGHT:
            scale[:] = 1
        local = np.eye(4)
        local[:3, 3] = AXES @ position
        local[:3, :3] = AXES @ rotation @ AXES.T * scale[SWAP]
        parents.append(names.index(above) if above in names else -1)
        worlds.append(worlds[parents[-1]] @ local if parents[-1] >= 0 else local)
        names.append(name)
    return names, parents, worlds


def skin_of(raw, index, worlds):
    """Points of the skin where the bones take them, their (point, bone, weight), triangles, and the material of each one."""
    points, rows, triangles, slots, materials = [], [], [], [], []
    count = 0
    for mesh in raw["meshes"]:
        flat = np.array(mesh["points"], float).reshape(-1, 3)
        four = np.array(mesh["weights"], float).reshape(-1, 4, 2)
        binds = np.array(mesh["bind"], float).reshape(-1, 3, 4)
        bones = np.array([index.get(name, -1) for name in mesh["bones"]])
        own, total = np.zeros((len(flat), 3)), four[:, :, 1].sum(1)
        for bone, weight in (four[:, place].T for place in range(4)):
            bone = bone.astype(int)
            near = np.einsum("nij,nj->ni", binds[bone], np.column_stack((flat, np.ones(len(flat))))) @ AXES.T
            matrix = np.array(worlds)[bones[bone]]
            own += (np.einsum("nij,nj->ni", matrix[:, :3, :3], near) + matrix[:, :3, 3]) * weight[:, None]
            use = weight > 0
            rows.append(np.column_stack((np.flatnonzero(use) + count, bones[bone][use], weight[use])))
        points.append(own / np.maximum(total, 1e-9)[:, None])
        triangles.append(np.array(mesh["triangles"]).reshape(-1, 3)[:, ::-1] + count)       # Unity turns them the other way
        slots.append(np.full(len(triangles[-1]), len(materials)))
        materials.append(mesh["material"])
        count += len(flat)
    return np.concatenate(points), np.concatenate(rows), np.concatenate(triangles), np.concatenate(slots), materials


def average_character(raw, average):
    """The average character: its bones, points of its skin with what each bone weighs there, and its landmarks. raw is
    KK_AverageBody.json and average the bones with every slider at 50."""
    names, parents, worlds = skeleton(raw, average)
    index = {name: place for place, name in enumerate(names)}
    points, rows, triangles, slots, materials = skin_of(raw, index, worlds)
    vertex, bone, weight = rows[:, 0].astype(int), rows[:, 1].astype(int), rows[:, 2]

    # Which bones are kept: the ones with skin or with a slider, and what they hang from.
    skin = {}
    for place in range(len(names)):
        above = place
        while above >= 0 and (fitting.SKIP.search(names[above]) or names[above].startswith("k_f_")):
            above = parents[above]
        skin[place] = above
    bone = np.array([skin[place] if place >= 0 else -1 for place in bone])
    wanted = {place for place in bone if place >= 0} | {index[name] for name in JOINTS if name in index}
    wanted |= {index[name] for row in BONES for name in row[:2] if name in index and not fitting.SKIP.search(name) and name != HEIGHT}
    root = index["cf_j_hips"]

    def above(place):
        place = parents[place]
        while place >= 0 and names[place].startswith("k_f_"):
            place = parents[place]
        return place

    for place in list(wanted):
        while place != root and place >= 0:
            wanted.add(place)
            place = above(place)
    wanted = sorted(place for place in wanted if place >= root and not names[place].startswith("cf_t_"))
    place = {bone_: row for row, bone_ in enumerate(wanted)}
    kept_names = [names[bone_] for bone_ in wanted]
    links = [-1 if bone_ == root else place[above(bone_)] for bone_ in wanted]
    groups = []
    for bone_ in wanted:
        while names[bone_] not in GROUPS:
            bone_ = above(bone_)
        groups.append(GROUPS[names[bone_]])

    count = len(points)
    dense = np.zeros((count, len(wanted)))
    use = np.array([bone_ in place for bone_ in bone])
    np.add.at(dense, (vertex[use], np.array([place[bone_] for bone_ in bone[use]])), weight[use])
    dense /= np.maximum(dense.sum(1, keepdims=True), 1e-9)
    of = lambda pattern: np.unique(triangles[np.array([bool(re.search(pattern, name)) for name in materials])[slots]])
    group_table = {group: dense[:, np.array(groups) == group].sum(1) for group in dict.fromkeys(groups)}
    joints = {role: worlds[index[name]][:3, 3] for name, role in JOINTS.items() if name in index}
    eyes = {}
    balls = of("sirome|hitomi")
    for side, sign in (("L", 1), ("R", -1)):
        ball = balls[points[balls, 0] * sign > 0]
        place_ = worlds[index[f"cf_J_Eye_rz_{side}"]][:3, 3].copy()
        place_[2] = (points[ball, 2].min() + points[ball, 2].max()) / 2
        eyes[side] = place_, ball
    figure = fitting.Figure(points, triangles, slots, group_table, joints, eyes, of("mayuge"))
    # Its mouth is a line without depth: the skin that its corners move says where it is. Not the bones, which are lower.
    corners = {side: points[np.argsort(-dense[:, place[index[f"cf_J_Mouth_{side}"]]])[:4]].mean(0) for side in "LR"}
    figure.mouth = (corners["L"][2] + corners["R"][2]) / 2
    head, _part = figure.head()
    head["lips L"], head["lips R"] = corners["L"], corners["R"]
    limbs = {}
    for group, ends in fitting.limbs(joints).items():
        measured = figure.limb(group, ends)
        if measured:
            limbs[group] = {key: np.round(value, 5).tolist() for key, value in measured.items()}

    # Points of the skin: near ones are joined, closer together in the face and the hands.
    used = np.unique(np.concatenate([of("body|face|mayuge|eyeline_00_up|eyeline_down|tooth|tang")]))
    used = used[dense[used].sum(1) > 0.5]
    fine = (points[used, 2] > joints["head"][2] - 0.04) & (np.abs(points[used, 0]) < 0.12) | (np.abs(points[used, 0]) > 0.5)
    cell = np.where(fine, 0.003, 0.012)
    strongest = dense[used].argmax(1)
    keys = np.column_stack((np.round(points[used] / cell[:, None]), fine, np.array(sorted(set(groups))).searchsorted(np.array(groups)[strongest])))
    _keys, inverse = np.unique(keys, axis=0, return_inverse=True)
    inverse = inverse.ravel()
    amount = np.bincount(inverse)
    joined = np.stack([np.bincount(inverse, points[used, axis]) / amount for axis in range(3)], 1)
    shares = np.stack([np.bincount(inverse, dense[used, column]) / amount for column in range(dense.shape[1])], 1)
    # Both sides are made equal: each point brings its reflection.
    swap = [kept_names.index(name[:-2] + {"_L": "_R", "_R": "_L"}[name[-2:]]) if name[-2:] in ("_L", "_R") else row
            for row, name in enumerate(kept_names)]
    left = joined[:, 0] >= 0
    joined = np.concatenate((joined[left], joined[left] * (-1, 1, 1)))
    shares = np.concatenate((shares[left], shares[left][:, swap]))
    rows = []
    for share in shares:
        best = np.argsort(-share)[:6]
        best = best[share[best] > 0.01]
        rows.append([x for index in best for x in (int(index), round(float(share[index]), 3))])
    return {
        "about": "Average character of Koikatsu for the sliders of kk_sliders. Made by measure.py",
        "names": kept_names, "parents": links, "groups": groups,
        "worlds": [np.round(worlds[bone_], 6).ravel().tolist() for bone_ in wanted],
        "joints": fitting.rounded(joints), "joint_bones": {name: role for name, role in JOINTS.items() if name in kept_names},
        "eyes": round(float(eyes["L"][0][2]), 5), "limbs": limbs, "landmarks": {"trunk": fitting.rounded(figure.trunk()), "head": fitting.rounded(head)},
        "points": np.round(joined, 4).tolist(), "weights": rows,
    }
