"""One skeleton of Koikatsu, fitted inside any character.

The formulas of the game only know the bones of the game, and no other character has them. So the average skeleton of
the game goes inside the character: every joint to the joint that skeleton.py finds, and the bones that shape the
flesh to the same place of the arm, the trunk or the face, at the size it has there.

game.py keeps that average character, measured on the base body of the user's own game: its bones, and points of its skin with what each bone weighs there. Each vertex
of the character looks for its place on that skin and takes the weights from it:
- arms, legs, hands and neck: along the bone, and around it at its own thickness;
- trunk and head: with a smooth warp that takes the landmarks of one to the other (waist, bust, eyes, nose, mouth...);
- what the game does not have (a tail): it is left alone. It goes with the place it is attached to and keeps its shape.
The landmarks are measured on the mesh, the same way in both characters, so no bone of the face is needed.
"""

import json
import re

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from . import game, skeleton
from .meshes import in_rig, skinned
from .table import BODY_COUNT, FACE_COUNT


LAYER = 0.012              # metres from the skin that clothes grow with it; what is further only moves
FIRST = "kk_sliders_first"          # mesh attribute: where each vertex was when the sliders were turned on
FINGERS = ("thumb", "index", "middle", "ring", "little")
HAIR = "cf_J_FaceUp_ty"               # what the hair and the hats hang from in the game
NEIGHBOURS = 12
BINS = np.linspace(0.05, 0.95, 9)     # places along a limb where its thickness is measured
SKIP = re.compile(r"^cf_hit_|^cf_d_sk_|^cm_|_bnip|kokan|_ana$|^cf_J_megane")
EYE = re.compile(r"eye|\u76ee|\u773c|iris|pupil|sclera|cornea|hitomi|sirome", re.I)
NOT_EYE = re.compile(r"lid|lash|brow|line|target|ctrl|control|look|aim|track|corner|socket|shadow|cheek|tear|glass|"
                     r"patch|mask|blink|squint|mch|\u7709|\u307e\u3064", re.I)
STILL = "still:"            # group of a part that is left alone, followed by the name of its first bone
LIMB_PARTS = ("upper_arm", "lower_arm", "hand", "thigh", "shin", "foot", "toe")
TAIL, NOT_TAIL = {"tail", "tails"}, {"hair", "pony", "pig", "twin", "coat", "shirt", "skirt", "dress", "jacket"}
CLOTH = NOT_TAIL | {"cloth", "clothes", "cape", "strap", "belt", "holster", "bag", "armor", "pad", "sleeve"}
BROW = re.compile(r"brow|mayu|\u7709", re.I)

_model = {}


# ---------------------------------------------------------------- the average character of the game
def model():
    """The average character: bones, weights of its skin and landmarks, ready to use."""
    if not _model:
        raw = game.read(game.MODEL)
        worlds = np.array(raw["worlds"], float).reshape(-1, 4, 4)
        skin = np.zeros((len(raw["points"]), len(raw["names"])), np.float32)
        for row, cells in zip(skin, raw["weights"]):
            for bone, weight in zip(cells[::2], cells[1::2]):
                row[bone] = weight
        skin /= skin.sum(1, keepdims=True)
        groups = np.array(raw["groups"])
        _model.update(raw, worlds=worlds, skin=skin, groups=groups, points=np.array(raw["points"], np.float32),
                      index={name: place for place, name in enumerate(raw["names"])},
                      joints={role: np.array(place) for role, place in raw["joints"].items()})
    return _model


def limbs(joints):
    """Group -> where it starts and where it ends. Trunk and head are not here."""
    result = {"neck": ("neck", "head")}
    for side in "LR":
        for group, end in (("upper_arm", "lower_arm"), ("lower_arm", "hand"), ("hand", "middle1"), ("thigh", "shin"),
                           ("shin", "foot"), ("foot", "toe"), ("toe", "")):
            result[f"{group}.{side}"] = (f"{group}.{side}", f"{end}.{side}")
        for finger in FINGERS:
            for number in range(4):
                result[f"{finger}{number}.{side}"] = (f"{finger}{number}.{side}", f"{finger}{number + 1}.{side}")
    return {group: ends for group, ends in result.items() if ends[0] in joints}


def group_of(role):
    """Role of skeleton.py -> part of the body that is measured as a whole."""
    kind, _, side = role.partition(".")
    return "trunk" if kind in ("hips", "spine", "chest", "upper_chest", "shoulder") else role


# ---------------------------------------------------------------- warps
class Warp:
    """Smooth map of space that takes each landmark to its pair (thin plate in three dimensions)."""

    def __init__(self, first, second, stiff=1e-3):
        self.first = np.array(first, float)
        count = len(self.first)
        distance = np.linalg.norm(self.first[:, None] - self.first[None], axis=2)
        table = np.zeros((count + 4, count + 4))
        table[:count, :count] = distance - np.eye(count) * stiff
        table[:count, count] = table[count, :count] = 1
        table[:count, count + 1:] = self.first
        table[count + 1:, :count] = self.first.T
        goal = np.zeros((count + 4, 3))
        goal[:count] = second
        solved = np.linalg.lstsq(table, goal, rcond=1e-10)[0]
        self.pull, self.base, self.linear = solved[:count], solved[count], solved[count + 1:]

    def __call__(self, points):
        points = np.asarray(points, float).reshape(-1, 3)
        result = self.base + points @ self.linear
        for start in range(0, len(points), 20000):
            part = points[start:start + 20000]
            result[start:start + 20000] += np.linalg.norm(part[:, None] - self.first[None], axis=2) @ self.pull
        return result

    def jacobian(self, point):
        """Rows: how each direction of the first space arrives in the second."""
        away = np.asarray(point, float) - self.first
        size = np.maximum(np.linalg.norm(away, axis=1), 1e-6)[:, None]
        return self.linear + (away / size).T @ self.pull


def between(start, end):
    """Smallest rotation from one direction to another."""
    return np.array(Vector(start).rotation_difference(Vector(end)).to_matrix())


class Limb:
    """Map between a limb of the average character and the same one of another: along the bone and around it."""

    def __init__(self, first, second):
        """Each one: start, end, offset of the flesh from the bone at each bin (2 columns) and thickness there."""
        self.start, end, self.offset, self.size = (np.array(first[key], float) for key in ("start", "end", "offset", "size"))
        self.start2, end2, self.offset2, self.size2 = (np.array(second[key], float) for key in ("start", "end", "offset", "size"))
        self.length, self.length2 = np.linalg.norm(end - self.start), np.linalg.norm(end2 - self.start2)
        self.axes = limb_axes(self.start, end)
        self.turn = between(end - self.start, end2 - self.start2)
        self.axes2 = self.axes @ self.turn.T
        rate = self.size2 / self.size
        middle = np.median(rate)
        # Close to a joint the thickness depends on how each character shares out its weights.
        self.rate = np.clip(rate, 0.75 * middle, 1.3 * middle)

    def at(self, places):
        at = lambda row: np.interp(places, BINS, row)
        around = lambda table: np.stack((at(table[:, 0]), at(table[:, 1])), 1)
        return around(self.offset), around(self.offset2), at(self.rate)

    def there(self, points):
        local = (np.asarray(points, float).reshape(-1, 3) - self.start) @ self.axes.T
        place = local[:, 0] / self.length
        first, second, rate = self.at(place)
        around = second + (local[:, 1:] - first) * rate[:, None]
        return self.start2 + np.column_stack((place * self.length2, around)) @ self.axes2

    def back(self, points):
        local = (np.asarray(points, float).reshape(-1, 3) - self.start2) @ self.axes2.T
        place = local[:, 0] / self.length2
        first, second, rate = self.at(place)
        around = first + (local[:, 1:] - second) / rate[:, None]
        return self.start + np.column_stack((place * self.length, around)) @ self.axes

    def scale(self, point):
        place = (np.asarray(point, float) - self.start) @ self.axes[0] / self.length
        return float(self.at(np.array([place]))[2][0])


def limb_axes(start, end):
    """Rows: along the bone, and two directions around it (the first one towards the front)."""
    along = (end - start) / np.linalg.norm(end - start)
    front = np.array((0.0, -1.0, 0.0)) if abs(along[1]) < 0.9 else np.array((0.0, 0.0, 1.0))
    front = front - along * (front @ along)
    front /= np.linalg.norm(front)
    return np.stack((along, front, np.cross(along, front)))


# ---------------------------------------------------------------- measuring a character
class Figure:
    """A character ready to be measured, in the axes of the game: the left hand at +X, the front at -Y, up at +Z."""

    def __init__(self, points, triangles, parts, weights, joints, eyes, brows):
        self.points = np.asarray(points, float)         # vertices of what is measured
        self.triangles = np.asarray(triangles, int)
        self.parts = np.asarray(parts, int)             # number of the object and material of each triangle
        self.weights = weights                          # group -> weight of each vertex
        self.joints = joints                            # role -> place
        self.eyes = eyes                                # side -> (place of the eye, vertices of the eyeball)
        self.brows = brows                              # vertices of the eyebrows, if they are apart
        self.found = []
        self.mouth = None                               # height of the mouth, when it is already known

    def tree(self, chosen):
        chosen = np.flatnonzero(chosen)
        triangles = self.triangles[chosen]
        used, places = np.unique(triangles, return_inverse=True)
        return Rays(BVHTree.FromPolygons(self.points[used].tolist(), places.reshape(-1, 3).tolist()), chosen)

    def only_body(self, skin):
        """From now on, measure the body and not the clothes on top of it: a big boot is not a thick leg. Where the mesh
        of the face has no body (many characters have it cut under the clothes), the clothes are still what there is."""
        mine = [number for number, (name, _slot) in enumerate(self.named) if name == self.named[skin][0]]
        own = np.zeros(len(self.points), bool)
        own[np.unique(self.triangles[np.isin(self.parts, mine)])] = True
        ends = {**limbs(self.joints), "trunk": ("hips", "neck")}
        for group, weight in self.weights.items():
            start, end = (self.joints.get(role) for role in ends.get(group, ("", "")))
            flesh = self.points[own & (weight > 0.5)]
            if group == "head" or start is None or len(flesh) < 12:
                continue
            if end is not None:
                place = (flesh - start) @ (end - start) / max((end - start) @ (end - start), 1e-9)
                if np.histogram(place, 8, (0.05, 0.95))[0].min() < 3:
                    continue
            self.weights[group] = weight * own

    # -------- arms, legs and neck
    def limb(self, group, ends):
        """What Limb needs. None if this character does not have it."""
        start = self.joints[ends[0]]
        weight = self.weights.get(group)
        flesh = self.points[weight > 0.5] if weight is not None else np.zeros((0, 3))
        end = self.joints.get(ends[1])
        if end is None:
            if len(flesh) < 3:
                return None
            far = flesh[np.argmax(np.linalg.norm(flesh - start, axis=1))]
            end = start + (flesh.mean(0) - start) * np.linalg.norm(far - start) / max(np.linalg.norm(flesh.mean(0) - start), 1e-6)
        if np.linalg.norm(end - start) < 1e-4:
            return None
        local = (flesh - start) @ limb_axes(start, end).T
        place, around = local[:, 0] / np.linalg.norm(end - start), local[:, 1:]
        offset, size, known = np.zeros((len(BINS), 2)), np.zeros(len(BINS)), np.zeros(len(BINS), bool)
        width = 0.09 if group.split(".")[0] in ("upper_arm", "lower_arm", "thigh", "shin") else 0.5
        for row, middle in enumerate(BINS):
            near = around[np.abs(place - middle) < width]
            if len(near) >= 6:
                low, high = np.percentile(near, (3, 97), axis=0)
                offset[row] = (low + high) / 2
                size[row] = np.median(np.linalg.norm(near - offset[row], axis=1))
                known[row] = size[row] > 1e-5
        if not known.any():
            return None
        if width == 0.5:                       # neither long nor round: one measure is enough
            offset[:], size[:], known[:] = np.median(offset[known], 0), np.median(size[known]), True
        for table in (offset[:, 0], offset[:, 1], size):
            table[:] = np.interp(BINS, BINS[known], table[known])
        return {"start": start.tolist(), "end": end.tolist(), "offset": offset.tolist(), "size": size.tolist()}

    # -------- trunk
    def trunk(self):
        """Landmarks of the trunk: name -> place."""
        joints, result = self.joints, {}
        hip = (joints["thigh.L"] + joints["thigh.R"]) / 2
        neck, arm = joints["neck"], (joints["upper_arm.L"] + joints["upper_arm.R"]) / 2
        for name in ("thigh.L", "thigh.R", "upper_arm.L", "upper_arm.R", "neck"):
            result[name] = joints[name]
        flesh = self.weights["trunk"] + 0.999 * sum(self.weights.get(f"thigh.{side}", 0) for side in "LR")
        tree = self.tree(flesh[self.triangles].min(1) > 0.5)
        height, half = arm[2] - hip[2], np.linalg.norm(joints["upper_arm.L"] - joints["upper_arm.R"]) / 2
        axis = lambda z: np.array((0.0, np.interp(z, (hip[2], arm[2]), (hip[1], arm[1])), z))
        # From inside out: the first thing found is the skin, or the inner side of the clothes.
        sides = {"front": (0, -1, 0), "back": (0, 1, 0), "left": (1, 0, 0), "right": (-1, 0, 0)}

        def around(name, z):
            for side, direction in sides.items():
                hit = tree.first(axis(z), direction, half * 2.5)
                if hit is not None:
                    result[f"{name} {side}"] = hit

        levels = np.linspace(hip[2] + 0.18 * height, hip[2] + 0.62 * height, 23)
        widths = []
        for z in levels:
            hits = [tree.first(axis(z), sides[side], half * 2.5) for side in ("left", "right")]
            widths.append(hits[0][0] - hits[1][0] if hits[0] is not None and hits[1] is not None else np.inf)
        widths = np.array(widths)
        waist = levels[int(np.argmin(np.where(np.isfinite(widths), widths, 9e9)))] if np.isfinite(widths).any() \
            else hip[2] + 0.4 * height
        # The bust: what stands out the most between the waist and the arms, on each side.
        apex = {}
        for side, sign in (("L", 1), ("R", -1)):
            best = None
            for z in np.linspace(max(waist, hip[2] + 0.45 * height), hip[2] + 0.98 * height, 30):
                for x in np.linspace(0.2, 0.85, 14) * half * sign:
                    hit = tree.first(axis(z) + (x, 0, 0), sides["front"], half * 3)
                    if hit is not None and (best is None or hit[1] < best[1]):
                        best = hit
            if best is not None:
                apex[side] = best
        if len(apex) == 2:
            level = (apex["L"][2] + apex["R"][2]) / 2
            side = (apex["L"][0] - apex["R"][0]) / 2
            for name, sign in (("L", 1), ("R", -1)):
                result[f"bust {name}"] = np.array((sign * side, (apex["L"][1] + apex["R"][1]) / 2, level))
            around("chest", level)
            around("ribs", (level + waist) / 2)
            above = (level + neck[2]) / 2
            for side_ in ("front", "back"):
                hit = tree.first(axis(above), sides[side_], half * 2.5)
                if hit is not None:
                    result[f"collar {side_}"] = hit
        around("waist", waist)
        around("hips", hip[2])
        result.pop("hips back", None)          # between the buttocks, that have their own landmarks
        around("belly", (hip[2] + waist) / 2)
        low = {}
        for side, sign in (("L", 1), ("R", -1)):
            best = None
            for z in np.linspace(hip[2] - 0.22 * height, waist, 26):
                for x in np.linspace(0.15, 0.7, 9) * half * sign:
                    hit = tree.first(np.array((x, hip[1], z)), sides["back"], half * 3)
                    if hit is not None and (best is None or hit[1] > best[1]):
                        best = hit
            if best is not None:
                low[side] = best
        if len(low) == 2:
            mean = (low["L"] * (1, 1, 1) + low["R"] * (-1, 1, 1)) / 2
            result["butt L"], result["butt R"] = mean, mean * (-1, 1, 1)
        return result

    # -------- head
    def head(self):
        """Landmarks of the head: name -> place, and the part that is the skin of the face."""
        joints, result = self.joints, {}
        inside = self.weights["head"][self.triangles].min(1) > 0.5
        cloud = self.points[np.unique(self.triangles[inside])]
        base = joints["head"]
        size = np.linalg.norm(joints["upper_arm.L"] - joints["upper_arm.R"])
        eyes = {side: place for side, (place, _ball) in self.eyes.items()}
        if len(eyes) == 2:
            apart = abs(eyes["L"][0] - eyes["R"][0])
            level, depth = (eyes["L"][2] + eyes["R"][2]) / 2, (eyes["L"][1] + eyes["R"][1]) / 2
        else:
            top = np.percentile(cloud[:, 2], 99.5)
            level, apart = base[2] + 0.45 * (top - base[2]), 0.3 * (top - base[2])
            depth = np.percentile(cloud[:, 1], 5)
        front = cloud[:, 1].min() - size
        balls = np.zeros(len(self.points), bool)
        for _place, ball in self.eyes.values():
            balls[ball] = True
        is_eye = balls[self.triangles].all(1)
        # The skin of the face is what is seen from the front between the eyes and the mouth.
        everything, votes = self.tree(inside & ~is_eye), {}
        for z in np.linspace(level - 0.25 * apart, level - 1.1 * apart, 18):
            for x in np.linspace(-0.3, 0.3, 9) * apart:
                hit = everything.triangle((x, front, z), (0, 1, 0), 9 * size)
                if hit is not None:
                    part = self.parts[hit]
                    votes[part] = votes.get(part, 0) + 1
        if not votes:
            return result, None
        skin = max(votes, key=votes.get)
        face = inside & (self.parts == skin)
        tree = self.tree(face)
        look = lambda x, z: tree.first((x, front, z), (0, 1, 0), 9 * size)

        # Profile, from between the eyes down to the throat.
        middle = (joints["head"][1] + depth) / 2 if joints["head"][1] > depth else depth + 0.6 * apart
        step = apart / 60
        profile = []
        z = level
        while z > level - 2.6 * apart:
            hit = look(0, z)
            if hit is None and profile:
                break
            if hit is not None:
                if profile and hit[1] - profile[-1][1] > 0.22 * apart and z < level - 0.7 * apart:
                    break                      # the chin ended and this is already the neck
                profile.append(hit)
            z -= step
        profile = np.array(profile)
        if len(profile) < 12:
            return result, skin
        result["bridge"] = profile[0]
        chin = profile[-1]
        # The chin turns under little by little: its end is where the surface looks down.
        slope = np.gradient(profile[:, 1], -profile[:, 2] + 1e-9 * np.arange(len(profile)))
        turned = np.flatnonzero((slope > 1.0) & (profile[:, 2] < level - 0.7 * apart))
        for row in turned:
            if (slope[row:] > 0.7).mean() > 0.9:
                chin = profile[row]
                break
        result["chin"] = chin
        long = level - chin[2]
        rows = np.flatnonzero((profile[:, 2] < level - 0.18 * long) & (profile[:, 2] > level - 0.72 * long))
        nose = profile[rows[np.argmin(profile[rows, 1])]] if len(rows) else profile[len(profile) // 3]
        result["nose"] = nose
        result["chin front"] = profile[np.argmin(np.abs(profile[:, 2] - (chin[2] + 0.12 * long)))]
        # The mouth: the deepest point between the two lips.
        rows = np.flatnonzero((profile[:, 2] < nose[2] - 0.18 * (nose[2] - chin[2])) &
                              (profile[:, 2] > nose[2] - 0.68 * (nose[2] - chin[2])))
        mouth = None if self.mouth is None else profile[np.argmin(np.abs(profile[:, 2] - self.mouth))]
        if mouth is None and len(rows) > 6:
            y = profile[rows, 1]
            best = 0.004 * apart
            for row in range(2, len(rows) - 2):
                out = min(y[row] - y[:row].min(), y[row] - y[row + 1:].min())
                if out > best:
                    best, mouth = out, profile[rows[row]]
        self.found.append("mouth" if mouth is not None else "mouth (by proportion)")
        if mouth is None:
            mouth = profile[np.argmin(np.abs(profile[:, 2] - (nose[2] - 0.42 * (nose[2] - chin[2]))))]
        long = nose[2] - chin[2]
        lips = profile[np.abs(profile[:, 2] - mouth[2]) < 0.16 * long]
        result["mouth"] = np.array((0.0, lips[:, 1].min(), mouth[2]))
        # Its corners: as far as the line between the lips can be followed to the sides.
        def crease(x, near):
            rows = [look(x, z) for z in np.linspace(near + 0.13 * long, near - 0.13 * long, 27)]
            if any(row is None for row in rows):
                return None
            y = np.array([row[1] for row in rows])
            y = y - np.linspace(y[0], y[-1], len(y))          # the face goes back towards the sides
            deep = [min(y[row] - y[:row].min(), y[row] - y[row + 1:].min()) for row in range(1, len(rows) - 1)]
            row = int(np.argmax(deep))
            return deep[row], rows[row + 1]

        if self.found[-1] == "mouth" and self.mouth is None:
            for side, sign in (("L", 1), ("R", -1)):
                first, last, level_ = crease(0, mouth[2]), None, mouth[2]
                for x in np.arange(0.02, 0.6, 0.01) * apart * sign if first else ():
                    now = crease(x, level_)
                    if now is None or now[0] < max(0.12 * first[0], 0.002 * apart):
                        break
                    last, level_ = now[1], now[1][2]
                if last is not None and abs(last[0]) > 0.1 * apart:
                    result[f"lips {side}"] = last

        # Outline seen from the front, without the ears: how wide the face is at the depth of the cheeks.
        cheek = depth + 0.55 * (max(base[1], depth + 0.5 * apart) - depth)
        for name, z in (("eyes", level), ("nose", nose[2]), ("mouth", mouth[2]), ("jaw", (mouth[2] + chin[2]) / 2)):
            for side, sign in (("L", 1), ("R", -1)):
                hit = tree.first((sign * 4 * size, cheek, z), (-sign, 0, 0), 9 * size)
                if hit is not None and hit[0] * sign > 0.3 * apart:
                    result[f"{name} side {side}"] = hit
        hit = look(0, level + 0.75 * apart)
        if hit is not None:
            result["forehead"] = hit
        top = tree.first((0, middle, cloud[:, 2].max() + size), (0, 0, -1), 9 * size)
        if top is not None and top[2] > level + 0.9 * apart:
            result["top"] = top
        back = tree.first((0, cloud[:, 1].max() + size, level), (0, -1, 0), 9 * size)
        if back is not None and back[1] > depth + 1.2 * apart:
            result["back"] = back
        # The ears: what stands out from the sides of the head behind the cheeks.
        flesh = self.points[np.unique(self.triangles[face])]
        for side, sign in (("L", 1), ("R", -1)):
            edge = result.get(f"eyes side {side}")
            if edge is None:
                continue
            near = flesh[(flesh[:, 0] * sign > abs(edge[0]) * 0.98) & (flesh[:, 1] > cheek)
                         & (flesh[:, 2] < level + 0.7 * apart) & (flesh[:, 2] > mouth[2] - 0.1 * apart)]
            tip = near[np.argmax(near[:, 0] * sign)] if len(near) else None
            if tip is not None and abs(tip[0]) > abs(edge[0]) + 0.08 * apart:
                out = near[near[:, 0] * sign > abs(edge[0]) + 0.35 * (abs(tip[0]) - abs(edge[0]))]
                result[f"ear {side}"] = (out.min(0) + out.max(0)) / 2
        if "ear L" in result and "ear R" in result:
            self.found.append("ears")

        # The opening of the eyes: what is seen of the eyeball from the front.
        both = self.tree(face | (inside & is_eye))
        for side, (place, ball) in self.eyes.items():
            cells = []
            if len(ball):
                for z in np.linspace(level - 0.55 * apart, level + 0.55 * apart, 67):
                    for x in np.linspace(-0.6, 0.6, 73) * apart + place[0]:
                        hit = both.hit((x, front, z), (0, 1, 0), 9 * size)
                        if hit is not None and is_eye[hit[1]] and balls[self.triangles[hit[1]]].all():
                            cells.append(hit[0])
            if len(cells) > 12:
                cells = np.array(cells)
                sign = 1 if side == "L" else -1
                x = cells[:, 0] * sign
                inner, outer = cells[x < x.min() + 0.06 * np.ptp(x)].mean(0), cells[x > x.max() - 0.06 * np.ptp(x)].mean(0)
                column = cells[np.abs(x - (x.min() + x.max()) / 2) < 0.12 * np.ptp(x)]
                result[f"eye in {side}"], result[f"eye out {side}"] = inner, outer
                result[f"eye up {side}"] = column[np.argmax(column[:, 2])]
                result[f"eye down {side}"] = column[np.argmin(column[:, 2])]
                self.found.append("eye " + side)
            else:
                hit = look(place[0], place[2])
                result[f"eye {side}"] = hit if hit is not None else place
                self.found.append(f"eye {side} (only its place)")
        # The eyebrows, if they are apart or have bones.
        for side, sign in (("L", 1), ("R", -1)):
            near = self.points[self.brows]
            near = near[near[:, 0] * sign > 0.05 * apart] if len(near) else near
            if len(near) >= 2:
                result[f"brow {side}"] = (near.min(0) + near.max(0)) / 2
        # What should be equal on both sides is made equal.
        for name in list(result):
            if name.endswith(" L") and name[:-1] + "R" in result:
                mean = (result[name] + result[name[:-1] + "R"] * (-1, 1, 1)) / 2
                result[name], result[name[:-1] + "R"] = mean, mean * (-1, 1, 1)
        return result, skin


class Rays:
    def __init__(self, tree, chosen):
        self.bvh, self.chosen = tree, chosen

    def hit(self, origin, direction, distance):
        place, _normal, index, _far = self.bvh.ray_cast(Vector(origin), Vector(direction), distance)
        return None if place is None else (np.array(place), self.chosen[index])

    def first(self, origin, direction, distance):
        found = self.hit(origin, direction, distance)
        return None if found is None else found[0]

    def triangle(self, origin, direction, distance):
        found = self.hit(origin, direction, distance)
        return None if found is None else found[1]


# ---------------------------------------------------------------- reading a character of Blender
def axes_of(arm, found):
    """Rotation and scale from the axes of the game to those of the rig."""
    at = lambda role: np.array(arm.data.bones[found[role][0]].head_local)
    up = at("head") - at("hips")
    left = at("upper_arm.L") - at("upper_arm.R")
    snapped = np.zeros(3)
    snapped[np.argmax(np.abs(up))] = np.sign(up[np.argmax(np.abs(up))])
    up = snapped if up @ snapped > 0.93 * np.linalg.norm(up) else up / np.linalg.norm(up)
    left = left - up * (left @ up)
    left /= np.linalg.norm(left)
    size = (at("head") - (at("foot.L") + at("foot.R")) / 2) @ up
    joints = model()["joints"]
    size /= joints["head"][2] - (joints["foot.L"][2] + joints["foot.R"][2]) / 2
    if size <= 0:
        raise ValueError("The head of this character is not above its feet.")
    return np.stack((left, np.cross(up, left), up), 1) * size


def rig_groups(arm, found, fixes=()):
    """Bone of the rig -> part of the body it moves. `fixes`: what was corrected by hand, see fixes.py."""
    bones = arm.data.bones
    roles = {name: role for role, names in found.items() for name in names}
    place = {role: np.array(bones[names[0]].head_local) for role, names in found.items()}
    pieces = {}
    parents = {"spine": "hips", "chest": "spine", "upper_chest": "chest", "neck": "upper_chest", "head": "neck"}
    for role, start in place.items():
        ends = [other for other in place if other != role and (parents.get(other) == role or other == limbs(place).get(role, ("", ""))[1])]
        end = place[ends[0]] if ends else np.array(bones[found[role][-1]].tail_local)
        pieces[role] = start, end
    result, size = {}, np.linalg.norm(place["head"] - place["hips"])
    middle_of = lambda bone: (np.array(bone.head_local) + np.array(bone.tail_local)) / 2

    def distance(point, role):
        start, end = pieces[role]
        along = end - start
        rate = np.clip((point - start) @ along / max(along @ along, 1e-12), 0, 1)
        return np.linalg.norm(point - start - along * rate)

    def nearest(point, among=None):
        return min(((distance(point, role), role) for role in among or pieces), key=lambda row: row[0])

    def limb(part, bone):
        """The limb of the side of this bone, and how far it is."""
        side = side_of(bone.name)
        sides = [f"{part}.{letter}" for letter in "LR" if f"{part}.{letter}" in place and side in (None, letter)]
        return nearest(middle_of(bone), sides) if sides else (np.inf, None)

    for bone in bones:
        above = bone
        while above is not None and above.name not in roles:
            above = above.parent
        middle = middle_of(bone)
        if above is not None and (above == bone or roles[above.name] != "hips"):
            result[bone.name] = group_of(roles[above.name])
        else:
            # It hangs from the hips or from nothing: many rigs have the skin bones there, far from what they move.
            far, role = nearest(middle)
            result[bone.name] = group_of(role if above is None or far < 0.12 * size else "hips")
        if bone.name in roles or result[bone.name] != "trunk":
            continue
        words = set(skeleton.tokens(bone.name)[0])
        if words & TAIL and not words & NOT_TAIL or "\u5c3b\u5c3e" in bone.name:
            result[bone.name] = STILL
        elif bone.use_deform:
            # Half an arm or a shin that hangs from the shoulder or the hips through the controls: its name tells.
            part, extra = skeleton.bone_part(bone.name)
            if part in LIMB_PARTS and extra < 2 and not words & CLOTH:
                far, role = limb(part, bone)
                if far < 0.3 * size:
                    result[bone.name] = role
        elif above is not None and roles[above.name].startswith("shoulder."):
            # The controls of an arm that is made that way go with the arm.
            far, role = nearest(middle)
            if far < 0.12 * size and role.split(".")[-1] == roles[above.name][-1]:
                result[bone.name] = group_of(role)

    chosen = {}
    for fix in fixes:
        for name in fix["bones"]:
            if name in bones:
                chosen[name] = STILL if fix["part"] == "still" else limb(fix["part"], bones[name])[1] or fix["part"]
    result.update(chosen)
    with_controls(arm, result, chosen, roles)
    name_pieces(arm, result, nearest, 0.07 * size)
    return result


def with_controls(arm, groups, chosen, roles):
    """The controls of a part that is left alone go with it: what only carries its bones, what hangs from them and what
    their constraints follow."""
    still = {name for name, group in groups.items() if group == STILL}
    if not still:
        return
    free = {bone.name for bone in arm.data.bones if not bone.use_deform and bone.name not in roles and bone.name not in chosen}
    for bone in arm.data.bones:
        if bone.name in free:
            below = [child.name for child in bone.children_recursive if child.use_deform]
            if below and still.issuperset(below):
                groups[bone.name] = STILL
    for name in still:
        for constraint in arm.pose.bones[name].constraints:
            if getattr(constraint, "target", None) == arm and getattr(constraint, "subtarget", "") in free:
                groups[constraint.subtarget] = STILL
    for bone in arm.data.bones:                    # the parents come before their children
        if bone.name in free and bone.parent is not None and groups[bone.parent.name] == STILL:
            groups[bone.name] = STILL


def name_pieces(arm, groups, nearest, close):
    """Each part that is left alone gets the name of its first bone: the one that is closest to the body."""
    still = [bone for bone in arm.data.bones if groups[bone.name] == STILL]
    links = {bone.name: bone.name for bone in still}

    def root(name):
        while links[name] != name:
            name = links[name]
        return name

    def join(one, other):
        links[root(one)] = root(other)

    stems = {}
    for bone in still:
        above = bone.parent
        while above is not None and above.name not in links:
            above = above.parent
        if above is not None:
            join(bone.name, above.name)
        near = stems.setdefault(stem(bone.name), [])
        for other in near:
            touch = min((bone.head_local - other.tail_local).length, (bone.tail_local - other.head_local).length,
                        (bone.head_local - other.head_local).length)
            if touch < close and side_of(bone.name) == side_of(other.name):
                join(bone.name, other.name)
        near.append(bone)
    pieces = {}
    for bone in still:
        pieces.setdefault(root(bone.name), []).append(bone)
    for some in pieces.values():
        some = [bone for bone in some if bone.use_deform] or some
        first = min(some, key=lambda bone: (round(nearest(np.array(bone.head_local))[0], 5), len(bone.parent_recursive), bone.name))
        for name in [name for name in links if root(name) == root(first.name)]:
            groups[name] = STILL + first.name


def stem(name):
    """The name without its number, its letter and its side: DEF_TAIL.03 and DEF_FOREARM_B.L are DEF_TAIL and DEF_FOREARM."""
    previous = None
    while previous != name:
        previous, name = name, re.sub(r"[\s_.\-]*(\d+|(?<=[\s_.\-])[A-Za-z]|[Ll]eft|[Rr]ight)$", "", name) or name
    return name


def rest_points(obj, rig, matrix):
    """Vertices of a mesh as they were when the sliders were turned on, in the space of the rig."""
    count = len(obj.data.vertices)
    result = np.empty(count * 3, np.float32)
    kept = obj.data.attributes.get(FIRST)
    if kept is not None and len(kept.data) == count:
        kept.data.foreach_get("vector", result)
    elif obj.data.shape_keys:
        obj.data.shape_keys.reference_key.points.foreach_get("co", result)
    else:
        obj.data.vertices.foreach_get("co", result)
    matrix = np.array(matrix)
    return result.reshape(-1, 3) @ matrix[:3, :3].T + matrix[:3, 3]


def vertex_weights(obj, groups):
    """Group of the body -> weight of each vertex, adding up to 1. And the weight of each bone."""
    count, names = len(obj.data.vertices), {group.index: group.name for group in obj.vertex_groups if group.name in groups}
    known = np.zeros(max(len(obj.vertex_groups), 1), bool)
    known[list(names)] = True
    amounts = np.fromiter((len(vertex.groups) for vertex in obj.data.vertices), int, count)
    cells = [(item.group, item.weight) for vertex in obj.data.vertices for item in vertex.groups]
    table = np.array(cells, float).reshape(-1, 2)
    vertex, group, weight = np.repeat(np.arange(count), amounts), table[:, 0].astype(int), table[:, 1]
    use = (group < len(known)) & (weight > 0)
    use[use] = known[group[use]]
    vertex, group, weight = vertex[use], group[use], weight[use]
    total = np.bincount(vertex, weight, count)
    weight = weight / np.maximum(total[vertex], 1e-9)
    bones = {names[index]: (vertex[group == index], weight[group == index]) for index in np.unique(group)}
    result = {}
    for bone, (rows_, values) in bones.items():
        part = result.setdefault(groups[bone], np.zeros(count))
        np.add.at(part, rows_, values)
    return result, bones


def side_of(name):
    words, _raw = skeleton.tokens(name)
    left, right = {"l", "left"} & set(words) or "\u5de6" in name, {"r", "right"} & set(words) or "\u53f3" in name
    return None if bool(left) == bool(right) else "L" if left else "R"


def measure(arm, found, fixes=()):
    """The character as a Figure. The meshes that are seen or, if the body is hidden, all of them."""
    meshes = list(skinned(arm))
    seen = [obj for obj in meshes if obj.visible_get()]
    try:
        return figure_of(seen, arm, found, fixes)
    except ValueError:
        if len(seen) == len(meshes):
            raise
    return figure_of(meshes, arm, found, fixes)


def figure_of(meshes, arm, found, fixes):
    groups = rig_groups(arm, found, fixes)
    deform = {name: group for name, group in groups.items() if arm.data.bones[name].use_deform}
    frame = axes_of(arm, found)
    back = np.linalg.inv(frame).T
    joints = {role: np.array(arm.data.bones[names[0]].head_local) @ back for role, names in found.items()}
    points, triangles, parts, table, named, start = [], [], [], {}, [], 0
    eye_bones, eye_parts, brows, every = {"L": [], "R": []}, [], [], []
    for obj in meshes:
        place = rest_points(obj, arm, in_rig(obj, arm)) @ back
        weights, bones = vertex_weights(obj, deform)
        count = len(place)
        for group, values in weights.items():
            table.setdefault(group, []).append((start, values))
        head = weights.get("head", np.zeros(count)) > 0.5
        obj.data.calc_loop_triangles()
        corners = np.empty(len(obj.data.loop_triangles) * 3, np.int32)
        slots = np.empty(len(obj.data.loop_triangles), np.int32)
        obj.data.loop_triangles.foreach_get("vertices", corners)
        obj.data.loop_triangles.foreach_get("material_index", slots)
        corners = corners.reshape(-1, 3)
        for slot in np.unique(slots):
            material = obj.data.materials[slot] if slot < len(obj.data.materials) else None
            mine = slots == slot
            triangles.append(corners[mine] + start)
            parts.append(np.full(mine.sum(), len(named)))
            label = (material.name if material else "") + " " + obj.name
            vertices = np.unique(corners[mine])
            vertices = vertices[head[vertices]]
            if len(vertices):
                if EYE.search(label) and not NOT_EYE.search(label):
                    eye_parts.append(vertices + start)
                if BROW.search(label):
                    brows.append(vertices + start)
            named.append([obj.name, int(slot)])
        for bone, (rows, values) in bones.items():
            strong = rows[values > 0.5]
            if deform.get(bone) == "head" and len(strong):
                if EYE.search(bone) and not NOT_EYE.search(bone) and side_of(bone):
                    eye_bones[side_of(bone)].append((bone, strong + start))
                if BROW.search(bone):
                    brows.append(strong + start)
        points.append(place)
        start += count
    if not points:
        raise ValueError("This rig does not move any mesh.")
    points = np.concatenate(points)
    weights = {}
    for group, rows in table.items():
        weights[group] = np.zeros(start)
        for first, values in rows:
            weights[group][first:first + len(values)] += values
    if "head" not in weights or "trunk" not in weights:
        raise ValueError("The meshes of this rig do not have a head and a trunk.")
    eyes = eye_places(arm, groups, back, points, eye_bones, eye_parts)
    figure = Figure(points, np.concatenate(triangles), np.concatenate(parts), weights, joints, eyes,
                    np.unique(np.concatenate(brows)) if brows else np.zeros(0, int))
    figure.named = named
    return figure, frame, groups


def eye_places(arm, groups, back, points, eye_bones, eye_parts):
    """Side -> place of the eye and its vertices: from the bones, or from the meshes and materials called so."""
    result = {}
    parts = np.unique(np.concatenate(eye_parts)) if eye_parts else np.zeros(0, int)
    for side, sign in (("L", 1), ("R", -1)):
        if eye_bones[side]:
            _bone, ball = max(eye_bones[side], key=lambda row: len(row[1]))
            near = points[ball]
            result[side] = (near.min(0) + near.max(0)) / 2, ball
            continue
        ball = parts[points[parts, 0] * sign > 0]
        names = [bone for bone in arm.data.bones if groups[bone.name] == "head" and EYE.search(bone.name)
                 and not NOT_EYE.search(bone.name) and side_of(bone.name) == side]
        if len(ball) > 8:
            near = points[ball]
            result[side] = (near.min(0) + near.max(0)) / 2, ball
        elif names:
            result[side] = np.array(min(names, key=lambda bone: len(bone.name)).head_local) @ back, np.zeros(0, int)
    if len(result) == 1:                  # one eye was found, and the other one is its reflection
        side, (place, _ball) = next(iter(result.items()))
        result["R" if side == "L" else "L"] = place * (-1, 1, 1), np.zeros(0, int)
    return result


# ---------------------------------------------------------------- fitting the average character inside
class Fit:
    """Maps between the average character and this one, from what is kept in the rig."""

    def __init__(self, kept):
        base = model()
        self.kept = kept
        self.frame = np.array(kept["frame"], float).reshape(3, 3)
        self.back = np.linalg.inv(self.frame).T
        self.maps = {}
        for group, second in kept["limbs"].items():
            self.maps[group] = Limb(base["limbs"][group], second)
        for part in ("trunk", "head"):
            names = [name for name in kept[part] if name in base["landmarks"][part]]
            first = [base["landmarks"][part][name] for name in names]
            second = [kept[part][name] for name in names]
            self.maps[part] = Smooth(first, second)

    def map(self, group):
        """The map of a group, or of the closest thing this character has."""
        kind, _, side = group.partition(".")
        for name in (group, f"hand.{side}" if kind[:-1] in FINGERS else "", f"foot.{side}" if kind == "toe" else "",
                     f"lower_arm.{side}" if kind == "hand" or kind[:-1] in FINGERS else "",
                     f"shin.{side}" if kind in ("foot", "toe") else "", "head" if kind == "neck" else "", "trunk"):
            if name in self.maps:
                return self.maps[name]


class Smooth:
    """The warp of the trunk or the head, in both directions."""

    def __init__(self, first, second):
        for stiff in (1e-4, 3e-3, 2e-2, 1e-1):
            self.there, self.back = Warp(first, second, stiff), Warp(second, first, stiff)
            if min(np.linalg.det(self.there.jacobian(point)) for point in first) > 0.03 \
                    and min(np.linalg.det(self.back.jacobian(point)) for point in second) > 0.03:
                break
        self.turn = np.eye(3)

    def scale(self, point):
        return float(np.clip(np.cbrt(max(np.linalg.det(self.there.jacobian(point)), 1e-3)), 0.4, 2.5))


def folds(landmarks):
    """Smallest growth of the warp of the head at its landmarks: below zero it turns the face inside out."""
    first = model()["landmarks"]["head"]
    names = [name for name in landmarks if name in first]
    warp = Smooth([first[name] for name in names], [landmarks[name] for name in names])
    return min(min(np.linalg.det(way.jacobian(point)) for point in way.first) for way in (warp.there, warp.back))


def fitted_bones(kept):
    """The bones of the average character inside this one."""
    base, fit = model(), Fit(kept)
    joints = {role: np.array(place) for role, place in kept["joints"].items()}
    result = []
    for name, group, world in zip(base["names"], base["groups"], base["worlds"]):
        place = fit.map(group)
        role = base["joint_bones"].get(name)
        point = joints[role] if role in joints else place.there(world[:3, 3])[0]
        size = place.scale(world[:3, 3])
        new = np.eye(4)
        new[:3, 3] = fit.frame @ point
        new[:3, :3] = fit.frame @ place.turn @ world[:3, :3] * size
        result.append(new)
    return result


def true_head(arm, found):
    """Some rigs have a control called head next to the bone that has the face: the head is the one with the eyes."""
    bones, used = arm.data.bones, skeleton.weighted_bones(arm)
    eyes = lambda bone: any(EYE.search(child.name) and not NOT_EYE.search(child.name) for child in bone.children_recursive)
    if eyes(bones[found["head"][0]]):
        return
    others = [bone for bone in bones if "head" in skeleton.tokens(bone.name)[0] and bone.name in used and not skeleton.is_control(bone.name)
              and eyes(bone)]
    if others:
        found["head"] = [others[0].name, *found["head"]]


def read_state(arm, fixes=()):
    """What the sliders need from a character that is not from the game."""
    try:
        found, _notes = skeleton.detect(arm)
    except RuntimeError as error:
        raise ValueError(str(error)) from error
    missing = [role for role in ("hips", "neck", "head", "upper_arm.L", "upper_arm.R", "lower_arm.L", "lower_arm.R",
                                 "thigh.L", "thigh.R", "shin.L", "shin.R", "foot.L", "foot.R") if role not in found]
    if missing:
        raise ValueError("I do not find these parts of the skeleton: " + ", ".join(missing))
    true_head(arm, found)
    figure, frame, groups = measure(arm, found, fixes)
    head, skin = figure.head()
    # Without the eyes nothing says which part is the face, and a warp that folds would break it.
    face = bool(len(figure.eyes) == 2 and len(head) > 8 and folds(head) > 0.03)
    if face and skin is not None:
        figure.only_body(skin)
    if not face:
        base = model()
        head = {name: figure.joints["head"] + np.array(place) - base["joints"]["head"]
                for name, place in base["landmarks"]["head"].items()}
        figure.found, skin = ["nothing, so only the body has sliders"], None
    kept = {"frame": np.round(frame, 7).ravel().tolist(), "groups": groups, "roles": found,
            "joints": {role: place.tolist() for role, place in figure.joints.items() if role in model()["joints"]},
            "limbs": {}, "trunk": rounded(figure.trunk()), "head": rounded(head),
            "skin": figure.named[skin] if skin is not None else None, "found": figure.found, "face": face}
    kept["pieces"] = pieces_of(arm, groups, found, figure, np.linalg.inv(frame).T)
    for group, ends in limbs(figure.joints).items():
        measured = figure.limb(group, ends) if group in model()["limbs"] else None
        if measured:
            kept["limbs"][group] = measured
    kept["limbs"] = json.loads(json.dumps(kept["limbs"]), parse_float=lambda text: round(float(text), 6))
    base = model()
    worlds = fitted_bones(kept)
    locals_ = [np.linalg.inv(worlds[parent]) @ world if parent >= 0 else world for parent, world in zip(base["parents"], worlds)]
    return {"names": base["names"], "parents": base["parents"],
            "locals": [[round(x, 7) for x in local.ravel().tolist()] for local in locals_],
            "fit": kept}


def pieces_of(arm, groups, found, figure, back):
    """Each part that is left alone -> where it is attached (the skin that it shares with the body or, if it is a loose
    mesh, its first bone) and to which part of the body."""
    result = {}
    ends = {role: np.array(arm.data.bones[names[0]].head_local) for role, names in found.items()}
    for group in sorted({group for group in groups.values() if group.startswith(STILL)}):
        bone = arm.data.bones[group[len(STILL):]]
        place, above = np.array(bone.head_local), bone.parent
        while above is not None and (not above.use_deform or groups[above.name].startswith(STILL)):
            above = above.parent
        body = groups[above.name] if above is not None else group_of(min(ends, key=lambda role: np.linalg.norm(ends[role] - place)))
        share, own = figure.weights.get(group, np.zeros(1)), figure.weights.get(body, np.zeros(1))
        ring = figure.points[np.flatnonzero((share > 0.15) & (own > 0.15))] if len(share) == len(own) == len(figure.points) else ()
        if len(ring) > 5:
            ring = ring[np.linspace(0, len(ring) - 1, min(len(ring), 40)).astype(int)]
        else:
            ring = np.array([place @ back])
        result[group] = {"at": np.round(ring, 6).tolist(), "group": body}
    return result


def rounded(landmarks):
    return {name: [round(float(x), 6) for x in place] for name, place in landmarks.items()}


def remember(arm):
    """Keep in each mesh where its vertices are now: the weights are looked up from there."""
    for obj in skinned(arm):
        remember_mesh(obj.data)


def remember_mesh(mesh):
    old = mesh.attributes.get(FIRST)
    if old is not None:
        mesh.attributes.remove(old)
    place = np.empty(len(mesh.vertices) * 3, np.float32)
    if mesh.shape_keys:
        mesh.shape_keys.reference_key.points.foreach_get("co", place)
    else:
        mesh.vertices.foreach_get("co", place)
    mesh.attributes.new(FIRST, "FLOAT_VECTOR", "POINT").data.foreach_set("vector", place)


# ---------------------------------------------------------------- weights
def fit_of(state):
    if "maps" not in state:
        state["maps"] = Fit(state["fit"])
    return state["maps"]


def look_up(state, group, points, apart=None):
    """What each bone of the game weighs at some points of a part of the body (points x bones). `apart` receives how far
    each point is from the skin, as a vector."""
    base = model()
    if not (base["groups"] == group).any():            # a palm bone
        group = "hand." + group.partition(".")[2]
    part = base["groups"] == group
    chosen = np.flatnonzero(base["skin"][:, part].sum(1) > 0.02)
    result = np.zeros((len(points), len(base["names"])), np.float32)
    places = fit_of(state).map(group).back(points).astype(np.float32)
    near, share = base["points"][chosen], base["skin"][chosen][:, part].sum(1)
    count = min(NEIGHBOURS, len(chosen))
    middle = near.mean(0)
    near, places_ = near - middle, places - middle
    long = (near ** 2).sum(1)
    used = np.flatnonzero(base["skin"][chosen].any(0))
    skin = base["skin"][np.ix_(chosen, used)]
    for start in range(0, len(points), 4000):
        rows, moved_ = places[start:start + 4000], places_[start:start + 4000]
        distance = np.maximum((moved_ ** 2).sum(1)[:, None] + long - 2 * moved_ @ near.T, 0)
        best = np.argpartition(distance, count - 1, axis=1)[:, :count]
        far = np.take_along_axis(distance, best, 1)
        limit = far.max(1, keepdims=True) * 1.05 + 1e-10
        weight = (1 - far / limit) ** 2 * share[best]
        weight /= np.maximum(weight.sum(1, keepdims=True), 1e-12)
        result[start:start + 4000, used] = (weight[:, None] @ skin[best])[:, 0]
        if apart is not None:
            apart[start:start + 4000] = rows - middle - (weight[:, None] @ near[best])[:, 0]
        if group == "head":
            # The head of the game has nothing under the hair: up there everything hangs from the same bone.
            away = np.clip((np.sqrt(far.min(1)) - 0.012) / 0.025, 0, 1) * np.clip((rows[:, 2] - base["eyes"]) / 0.02, 0, 1)
            away = (away * away * (3 - 2 * away))[:, None]
            result[start:start + 4000] *= 1 - away
            result[start:start + 4000, base["index"][HAIR]] += away[:, 0]
    return result


def attached(state, group):
    """Where a part that is left alone is attached, and what each bone of the game weighs there."""
    known = state.setdefault("attached", {})
    if group not in known:
        piece = state["fit"]["pieces"][group]
        places = np.array(piece["at"])
        share = look_up(state, piece["group"], places).sum(0)
        known[group] = places.mean(0), share / share.sum()
    return known[group]


def body_tree(state, arm):
    """The skin of the character before any slider, to look for the closest point."""
    if "body" not in state:
        obj = bpy.data.objects.get((state["fit"]["skin"] or [""])[0])
        state["body"] = None
        if obj is not None and obj.type == "MESH":
            points = rest_points(obj, arm, in_rig(obj, arm)) @ fit_of(state).back
            state["body"] = BVHTree.FromPolygons(points.tolist(), [tuple(face.vertices) for face in obj.data.polygons])
    return state["body"]


def thickness(state, arm, group, points):
    """What thick clothes stand out from the skin, as vectors: a slider pushes that part, but does not make it bigger.
    Without this, a coat or a big boot would grow much more than the body under it."""
    apart = np.zeros((len(points), 3))
    look_up(state, group, points, apart)
    size = np.linalg.norm(apart, axis=1)
    limb, tree = fit_of(state).map(group), body_tree(state, arm)
    thick = np.flatnonzero(size > LAYER)
    if not len(thick):
        return apart * 0
    result, there = np.zeros_like(apart), limb.back(points[thick])
    whole = limb.there(there) - limb.there(there - apart[thick])
    length = np.maximum(np.linalg.norm(whole, axis=1), 1e-9)
    # The body can be thicker here than the average one: then the distance to its own skin is the good one.
    gap = np.array([tree.find_nearest(point)[3] or 0 for point in points[thick].tolist()]) if tree else length
    layer = LAYER * length / size[thick]
    result[thick] = whole * (np.maximum(np.minimum(gap, length) - layer, 0) / length)[:, None]
    return result


def weights(obj, arm, state):
    """Vertex, bone of the game and weight, what each bone of the rig moves, and what each vertex stands out from the
    skin (None if nothing does)."""
    kept, base, fit = state["fit"], model(), fit_of(state)
    bones = arm.data.bones
    groups = {name: group for name, group in kept["groups"].items() if name in bones and bones[name].use_deform}
    points = rest_points(obj, arm, in_rig(obj, arm)) @ fit.back
    parts, by_bone = vertex_weights(obj, groups)
    table = np.zeros((len(points), len(base["names"])), np.float32)
    clothes = obj.name != (kept["skin"] or [""])[0]
    over = np.zeros((len(points), 3))
    for group, values in parts.items():
        rows = np.flatnonzero(values > 1e-3)
        if not len(rows):
            continue
        if group.startswith(STILL):
            # The place of the body where it is attached moves it, and what stands out from there does not grow.
            place, share = attached(state, group)
            table[rows] += share * values[rows, None]
            over[rows] += (points[rows] - place) * values[rows, None]
            continue
        found = head_weights(obj, state, points, rows, by_bone) if group == "head" else look_up(state, group, points[rows])
        table[rows] += found * values[rows, None]
        if clothes and group != "head":
            over[rows] += thickness(state, arm, group, points[rows]) * values[rows, None]
    table[table < 2e-3] = 0
    vertex, bone = np.nonzero(table)
    over = over @ np.linalg.inv(fit.back) if np.abs(over).max(initial=0) > 1e-6 else None
    return vertex, bone, table[vertex, bone].astype(float), by_bone, over


def head_weights(obj, state, points, rows, by_bone):
    """The skin of the face takes the weights of its place. The eyeballs, the hair and the hats go in one piece."""
    kept, base = state["fit"], model()
    result = look_up(state, "head", points[rows])
    place = np.full(len(points), -1)
    place[rows] = np.arange(len(rows))
    slots = np.full(len(points), -1)
    corner = np.empty(len(obj.data.loops), np.int32)
    obj.data.loops.foreach_get("vertex_index", corner)
    faces = np.empty(len(obj.data.polygons), np.int32)
    totals = np.empty(len(obj.data.polygons), np.int32)
    obj.data.polygons.foreach_get("material_index", faces)
    obj.data.polygons.foreach_get("loop_total", totals)
    slots[corner] = np.repeat(faces, totals)
    back = fit_of(state).map("head").back
    skin = base["skin"][:, base["groups"] == "head"].sum(1) > 0.5
    near = base["points"][skin & (base["points"][:, 1] < -0.005)]
    names = [material.name if material else "" for material in obj.data.materials] or [""]
    balls = np.zeros(len(points), bool)
    for slot in np.unique(slots[rows]):
        if [obj.name, int(slot)] == kept["skin"]:
            continue
        mine = rows[slots[rows] == slot]
        label = (names[slot] if 0 <= slot < len(names) else "") + " " + obj.name
        if EYE.search(label) and not NOT_EYE.search(label):
            balls[mine] = True
            continue
        some = mine[np.linspace(0, len(mine) - 1, min(len(mine), 400)).astype(int)]
        there = back(points[some]).astype(np.float32)
        away = np.sqrt(((there[:, None] - near[None]) ** 2).sum(2).min(1))
        if (away < 0.012).mean() < 0.8:                  # not a detail of the face: hair, hats, headphones
            result[place[mine]] = 0
            result[place[mine], base["index"][HAIR]] = 1
    for bone, (vertices, values) in by_bone.items():
        if kept["groups"].get(bone) == "head" and EYE.search(bone) and not NOT_EYE.search(bone) and side_of(bone):
            balls[vertices[values > 0.5]] = True
    ball = np.flatnonzero(balls & (place >= 0))
    for side, rows_ in (("L", ball[points[ball, 0] >= 0]), ("R", ball[points[ball, 0] < 0])):
        result[place[rows_]] = 0
        result[place[rows_], base["index"][f"cf_J_Eye_rz_{side}"]] = 1
    return result


# ---------------------------------------------------------------- bones of the rig
def bone_moves(arm, state, shape, meshes):
    """Bone of the rig -> 4x4 that it gets, in the space of the rig. Arms, legs and back go with the joints of the
    game; the bones of the face and the bust go with the flesh they move, and the controls with what is around them.
    `meshes`: (vertex, bone of the game, weight, what each bone of the rig moves), the skin of the face first."""
    base, fit, kept = model(), fit_of(state), state["fit"]
    table = np.tile(np.eye(4), (len(state["names"]), 1, 1))
    for name, move in shape.moves.items():
        table[state["index"][name]] = move
    joint = {role: table[state["index"][name]] for name, role in base["joint_bones"].items()}
    spine = [(base["worlds"][state["index"][name]][2, 3], table[state["index"][name]])
             for name in ("cf_j_hips", "cf_j_spine01", "cf_j_spine02", "cf_j_spine03", "cf_j_neck")]
    spine_map = fit.map("trunk")
    roles = {name: role for role, names in kept["roles"].items() for name in names}
    result, flesh, loose = {}, set(), []
    for bone in arm.data.bones:
        if bone.parent is None:
            continue
        group, role = kept["groups"].get(bone.name, "trunk"), roles.get(bone.name)
        if group.startswith(STILL):
            place, share = attached(state, group)
            place, step = fit.frame @ place, np.tensordot(share, table, 1)
            result[bone.name] = np.eye(4)
            result[bone.name][:3, 3] = step[:3, :3] @ place + step[:3, 3] - place
        elif role in joint:
            result[bone.name] = joint[role]
        elif group in joint:
            result[bone.name] = joint[group]
        elif role is None and group in ("trunk", "head"):
            flesh.add(bone.name)
        else:
            loose.append(bone)
    for vertex, game, weight, by_bone in meshes:
        mine = flesh & by_bone.keys()
        if not mine:
            continue
        count = int(vertex.max()) + 1 if len(vertex) else 0
        cells = table[game].reshape(-1, 16) * weight[:, None]
        total = np.bincount(vertex, weight, count)
        each = np.stack([np.bincount(vertex, cells[:, column], count) for column in range(16)], 1) / np.maximum(total, 1e-9)[:, None]
        for name in mine:
            rows, share = by_bone[name]
            strong = (share > 0.35 * share.max()) & (rows < count)
            rows, share = rows[strong], share[strong] ** 2
            rows, share = rows[total[rows] > 0], share[total[rows] > 0]
            if len(rows):
                result[name] = (share @ each[rows] / share.sum()).reshape(4, 4)
                flesh.discard(name)
    loose += [arm.data.bones[name] for name in flesh]
    if loose:
        points = np.array([bone.head_local for bone in loose]) @ fit.back
        heads = look_up(state, "head", points)
        inside = fit.map("head").back(points)
        heights = spine_map.back(points)[:, 2]
        for bone, face, place, height in zip(loose, heads, inside, heights):
            if kept["groups"].get(bone.name) != "head":
                result[bone.name] = next((move for level, move in reversed(spine) if height > level - 0.01), spine[0][1])
            elif place[1] > -0.03:             # inside the head: what turns it, not its skin
                result[bone.name] = table[state["index"][HAIR if place[2] > base["eyes"] else "cf_j_head"]]
            else:
                result[bone.name] = np.tensordot(face / face.sum(), table, 1)
    return result
