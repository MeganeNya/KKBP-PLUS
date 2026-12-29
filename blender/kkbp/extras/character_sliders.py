"""Koikatsu's body and face sliders on a character that is already in Blender.

A slider of the character maker does not sculpt anything: it moves, turns and scales a few
bones, following the tables and the formulas of the user's own game, which
come with the export (character_sliders_rules.py). Here the same bones are solved again with the new values and the
difference is applied to the meshes with their own skin weights, so the body, the clothes, the
hair and the accessories follow the same bones they follow in the game. Every shape key is moved
too, and the expressions keep closing the eyes and the mouth.

Everything is measured from the shape the character was imported with, which is kept in the rig:
nothing accumulates, and putting the sliders back gives the original meshes.

The panel has two parts. "Easy" is Vibrancy, what it moves and the general sliders of the face and the body. "Advanced" has every slider of the maker, in its
sections (character_sliders_table.py): the game's own, and the scales and positions that the KKABMX mod adds,
which multiply the bone after the game's formulas.

Height is the exception: it scales the rig object, as the game scales the whole skeleton.
"""

import contextlib
import copy
import json
import re
from pathlib import Path

import bpy
import numpy as np
from bpy.app.handlers import persistent
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

from . import body_collision, joint_corrections, physics_transfer
from . import character_sliders_rules as rules
from .character_sliders_table import ADDED_BONES, BODY, BONES, FACE, NIPPLE_BONES, SECTIONS
from .studio_motion import kkbp_name, rigify_deform_names


REST = "kkbp_sliders_rest"            # the imported character: bones, hierarchy and slider values
APPLIED = "kkbp_sliders_applied"      # values the meshes have now
FITTED = "kkbp_sliders_fitted"        # values the rig bones and the physics have now
PHYSICS = "kkbp_sliders_physics"      # softness and weight the live physics has now
INFO = "KK_CharacterInfoData.json"
EDIT_BONES = "KK_EditBoneInfo.json"
HEIGHT = "cf_n_height"
AXES = np.array(((-1, 0, 0), (0, 0, -1), (0, 1, 0)), float)      # Unity to Blender
SWAP = np.array((0, 2, 1))                                       # the same for a scale
PREFIX = re.compile(r"^(?:DEF|ORG|MCH|VIS)-")
SUFFIX = re.compile(r"(?:_(?:fk|ik|tweak|parent|master|widget|swing))+$|\.\d{3}$")
PUSH = "kkbp_sliders_push"            # mesh attribute: how far the clothes were moved to stay outside
NEAR, FAR = 0.03, 0.12                # metres from the body: clothes follow it fully, or not at all
DELAY = 0.35                                                     # seconds without changes before fitting the rig

LOW, HIGH, EASY = -100, 300, 300      # limits of the sliders; Easy goes from -EASY to EASY
FACE_COUNT, BODY_COUNT = 52, 44
SMALL = 0.02                          # smallest scale of a bone: at zero the shape could not be worked back
FLAT = 2e-3                           # scale of what is hidden
HELD = {24, 26, 45, 47, 49, 94, 97}   # bust and thigh turns that SliderUnlocker keeps between 0 and 100

# The "vibrancy" crest of the LewdCrestX mod: what it multiplies the scale of each bone by. 100 is the crest.
VIBRANCY = (
    ("bust", "Bust", {"cf_d_bust01_": 1.25, "cf_d_bnip01_": 1.15, "cf_s_bnip02_": 1.25}),
    ("butt", "Butt", {"cf_s_siri_": 1.25}),
    ("waist", "Waist", {"cf_s_waist01": 0.9}),
    ("hips", "Hips", {"cf_s_waist02": 1.15}),
    ("thighs", "Thighs", {"cf_s_thigh01_": 1.15, "cf_s_thigh02_": 1.15, "cf_s_thigh03_": 1.15}),
    ("height", "Height", {HEIGHT: 1.08}),
)
PARTS = len(VIBRANCY)
# One slider that only lowers the nipples: 100 is the card, 0 the lowest of the game's three sliders of them (their
# places among the body's) and nothing of what KKABMX adds to their bones. Clothes have weights on the same bones.
NIPPLES = (11, 12, 13)
NIPPLE_SCALES = frozenset(row[0] for row in NIPPLE_BONES)
# Keep a reversible matrix even at zero. KKABMX exposes the full 0..300 range.
NIP_MIN = 0.001
NIPPLE = re.compile(r"^cf_[djs]_bnip")
NIPPLE_REST = {"cf_j_bnip02root": 0.003, "cf_s_bnip025": 0.002}      # Z of the ones that no formula places
# What is kept of the sliders: Vibrancy of each part, face, body, and X, Y, Z and length of each bone.
SHAPES = PARTS + FACE_COUNT + BODY_COUNT
COUNT = SHAPES + 4 * len(BONES) + 1    # the last one: how much is left of the nipples, 1 as in the card
BONE = {row[0]: index for index, row in enumerate(BONES)}
# "Easy": the game's own sliders, the same ones as in "Advanced", in few groups and with short names.
GENERAL = {
    "Face": ("face", (
        ("Whole face", ((0, "Face width"), (1, "Upper face depth"), (2, "Upper face height"), (3, "Upper face size"),
                        (4, "Lower face depth"), (5, "Lower face width"))),
        ("Jaw and chin", ((6, "Jaw height"), (7, "Jaw depth"), (8, "Chin height"), (9, "Chin width"), (10, "Chin depth"),
                          (11, "Chin tip height"), (12, "Chin tip depth"), (13, "Chin tip width"))),
        ("Cheeks", ((14, "Cheekbone width"), (15, "Cheekbone depth"), (16, "Cheek width"), (17, "Cheek depth"),
                    (18, "Cheek height"))),
        ("Eyebrows", ((19, "Height"), (20, "Spacing"), (21, "Angle"), (22, "Inner shape"), (23, "Outer shape"))),
        ("Eyes", ((30, "Height"), (31, "Spacing"), (32, "Depth"), (33, "Angle"), (34, "Eye height"), (35, "Eye width"),
                  (36, "Inner corner"), (37, "Outer corner"))),
        ("Eyelids", ((24, "Upper lid 1"), (25, "Upper lid 2"), (26, "Upper lid 3"), (27, "Lower lid 1"),
                     (28, "Lower lid 2"), (29, "Lower lid 3"))),
        ("Nose", ((38, "Tip depth"), (39, "Height"), (40, "Bridge depth"))),
        ("Mouth", ((41, "Height"), (42, "Width"), (43, "Depth"), (44, "Upper lip"), (45, "Lower lip"), (46, "Corners"))),
        ("Ears", ((47, "Size"), (48, "Angle Y"), (49, "Angle Z"), (50, "Upper shape"), (51, "Lower shape"))),
    )),
    "Body": ("body", (
        ("Whole body", ((0, "Height"), (1, "Head size"), (2, "Neck width"), (3, "Neck depth"))),
        ("Bust", ((4, "Size"), (5, "Height"), (6, "Direction"), (7, "Spacing"), (8, "Angle"), (9, "Depth"), (10, "Shape"))),
        ("Torso", ((14, "Upper chest width"), (15, "Upper chest depth"), (16, "Chest width"), (17, "Chest depth"),
                   (18, "Waist width"), (19, "Waist depth"), (20, "Waist height"), (21, "Belly"))),
        ("Hips", ((22, "Upper hip width"), (23, "Upper hip depth"), (24, "Hip width"), (25, "Hip depth"),
                  (26, "Butt size"), (27, "Butt angle"))),
        ("Legs", ((28, "Upper thigh width"), (29, "Upper thigh depth"), (30, "Lower thigh width"),
                  (31, "Lower thigh depth"), (32, "Knee width"), (33, "Knee depth"), (34, "Calves"),
                  (35, "Ankle width"), (36, "Ankle depth"))),
        ("Arms", ((37, "Shoulder width"), (38, "Shoulder depth"), (39, "Upper arm width"), (40, "Upper arm depth"),
                  (41, "Elbow width"), (42, "Elbow depth"), (43, "Forearm"))),
    )),
}
# Sliders that are not in the bones: name, number on a new character, description.
SKIN = ("areola_size", "nip_gloss")
EXTRA = {
    "areola_size": ("Areola Size", 50, "Approximate size on the standard KKBP baked body maps"),
    "nip_gloss": ("Nipple Gloss", 50, "View-dependent highlight on the standard KKBP baked body maps"),
    "iris_x": ("Iris Spacing", 50, "Moves the irises apart or together"),
    "iris_y": ("Iris Vertical Position", 50, "Moves the irises up or down"),
    "iris_w": ("Iris Width", 50, "Width of the iris and the pupil"),
    "iris_h": ("Iris Height", 50, "Height of the iris and the pupil"),
    "bust_soft": ("Breast Softness", 50, "Seen with the live physics on"),
    "bust_weight": ("Breast Weight", 50, "Seen with the live physics on"),
    "butt_stiffness": ("Butt Stiffness", 100, "100 is what the character was exported with. Seen with the live physics on"),
    "butt_elasticity": ("Butt Elasticity", 100, "100 is what the character was exported with. Seen with the live physics on"),
    "butt_damping": ("Butt Dampening", 100, "100 is what the character was exported with. Seen with the live physics on"),
    "butt_weight": ("Butt Weight", 0, "Seen with the live physics on"),
}
IRIS = ("iris_x", "iris_y", "iris_w", "iris_h")
# Joints of the body, from each one to the next: the bones of the rig that have no equal in the game follow them.
LIMBS = [("cf_j_hips", "cf_j_spine01"), ("cf_j_spine01", "cf_j_spine02"), ("cf_j_spine02", "cf_j_spine03"),
         ("cf_j_spine03", "cf_j_neck"), ("cf_j_neck", "cf_j_head"), ("cf_j_head", None),
         ("cf_j_hips", "cf_j_waist01"), ("cf_j_waist01", "cf_j_waist02")]
for _s in "LR":
    LIMBS += [("cf_j_spine03", f"cf_j_shoulder_{_s}"), (f"cf_j_shoulder_{_s}", f"cf_j_arm00_{_s}"),
              (f"cf_j_arm00_{_s}", f"cf_j_forearm01_{_s}"), (f"cf_j_forearm01_{_s}", f"cf_j_hand_{_s}"),
              ("cf_j_waist02", f"cf_j_thigh00_{_s}"), (f"cf_j_thigh00_{_s}", f"cf_j_leg01_{_s}"),
              (f"cf_j_leg01_{_s}", f"cf_j_leg03_{_s}"), (f"cf_j_leg03_{_s}", f"cf_j_foot_{_s}"),
              (f"cf_j_foot_{_s}", f"cf_j_toes_{_s}"), (f"cf_j_toes_{_s}", None)]
    for _f in ("thumb", "index", "middle", "ring", "little"):
        LIMBS += [(f"cf_j_hand_{_s}", f"cf_j_{_f}01_{_s}"), (f"cf_j_{_f}01_{_s}", f"cf_j_{_f}02_{_s}"),
                  (f"cf_j_{_f}02_{_s}", f"cf_j_{_f}03_{_s}"), (f"cf_j_{_f}03_{_s}", None)]


# ---------------------------------------------------------------- the game's formulas
def key_value(keys, rate, angle):
    """Between two keys, and past the ends, it goes in a straight line."""
    if len(keys) == 1:
        return keys[0]
    if rate < 0 or rate > 1:
        low, high, blend = keys[0], keys[-1], rate
    else:
        place = rate * (len(keys) - 1)
        index = min(int(place), len(keys) - 2)
        low, high, blend = keys[index], keys[index + 1], place - index
    step = high - low
    return low + ((step + 180) % 360 - 180 if angle else step) * blend


def sources(table, values, count, held=()):
    result = [[0.0] * 6 + [1.0] * 3 for _ in range(count)]
    for value, moved in zip(values, table):
        for source, channel, keys in moved:
            turns = 3 <= channel < 6
            rate = min(max(value, 0), 1) if turns and source in held else value
            result[source][channel] = key_value(keys, rate, turns)
    return result


def euler(x, y, z):
    """Quaternion.Euler as a matrix: Unity turns around Z, then X, then Y."""
    (cx, cy, cz), (sx, sy, sz) = np.cos(np.radians((x, y, z))), np.sin(np.radians((x, y, z)))
    return (np.array(((cy, 0, sy), (0, 1, 0), (-sy, 0, cy))) @ np.array(((1, 0, 0), (0, cx, -sx), (0, sx, cx)))
            @ np.array(((cz, -sz, 0), (sz, cz, 0), (0, 0, 1))))


def body_locals(state, body):
    second = state["type"] != 0
    table = state["table"]
    channels = sources(table["body"], body, table["sources"][0], HELD)
    # The second areola bone uses the reciprocal of the first bone's Z scale.
    # Extrapolation crosses zero at about -41.67 in the maker.
    z = channels[55][8]
    if abs(z) < NIP_MIN:
        channels[55][8] = np.copysign(NIP_MIN, z)
    return rules.body_bones(table, channels, table["correct"], second)


def face_locals(state, face, parent_scale):
    table = state["table"]
    head = next(iter(table["face"].values()))              # an export has the head of its character
    return rules.face_bones(table, sources(head, face, table["sources"][1]), state["type"] != 0, *parent_scale)


# ---------------------------------------------------------------- the character's bones
def split(local):
    """A 4x4 local matrix in Blender axes -> position, rotation and scale in Unity axes."""
    size = np.linalg.norm(local[:3, :3], axis=0)
    size[size < 1e-9] = 1e-9
    return AXES.T @ local[:3, 3], AXES.T @ (local[:3, :3] / size) @ AXES, size[SWAP]


def join(position, rotation, scale):
    local = np.eye(4)
    local[:3, 3] = AXES @ position
    local[:3, :3] = AXES @ rotation @ AXES.T * scale[SWAP]
    return local


def changed(local, old, new, signed=False):
    """The imported local matrix with the difference between two results of the formulas. Going through the
    difference keeps what the card adds on its own (ABMX) and gives back the same matrix for the same values."""
    position, rotation, scale = split(local)
    for channel in range(3):
        if channel in new:
            position[channel] += new[channel] - old[channel]
    if 3 in new or 4 in new or 5 in new:
        turn = [euler(*(values.get(channel, 0.0) for channel in (3, 4, 5))) for values in (old, new)]
        rotation = turn[1] @ turn[0].T @ rotation
    for channel in range(6, 9):
        if channel in new and new[channel] != old[channel]:
            before, after = old[channel], new[channel]
            # Negative areola depth can reverse the local Z scale and its reciprocal.
            if signed:
                after = np.copysign(max(abs(after), NIP_MIN), after)
            else:
                after = max(after, SMALL)
            scale[channel - 6] = scale[channel - 6] * after / before if abs(before) > 1e-4 else after
    return join(position, rotation, scale)


def lowered(name, local, old, new, keep):
    """The imported local matrix of a bone of the nipples with the formulas' result for the lowered sliders, and only
    that much of what the card adds on its own (KKABMX)."""
    position, rotation, scale = split(local)
    rest = np.array((0.0, 0.0, NIPPLE_REST.get(name[:-2], 0.0)))
    was, now = (np.array([values.get(axis, rest[axis]) for axis in range(3)]) for values in (old, new))
    before, after = (np.array([values.get(axis, 1.0) for axis in range(6, 9)]) for values in (old, new))
    before, after = (np.where(np.abs(size) < SMALL, SMALL, size) for size in (before, after))
    left, _sizes, right = np.linalg.svd(np.eye(3) * (1 - keep) + rotation * keep)
    extra = np.maximum(np.abs(scale / before), 1e-6) ** keep
    return join(now + (position - was) * keep, left @ right, np.maximum(np.abs(after) * extra, SMALL))


def vibrancy_scales(values):
    """Bone (or its name without the side) -> scale factor."""
    result = {}
    for (_key, _label, bones), part in zip(VIBRANCY, values):
        for bone, crest in bones.items():
            result[bone] = max(1 + (crest - 1) * part / 100, 0.05)
    return result


def bone_changes(values):
    """KKABMX's part: bone -> (X, Y, Z factor in Unity axes, factor of its position). Only what is not at 100."""
    table = np.array(values, float).reshape(-1, 4)
    result = {}
    for index in np.flatnonzero(np.abs(table - 1).max(1) > 1e-9):
        minimum = NIP_MIN if BONES[index][0] in NIPPLE_SCALES else SMALL
        change = np.maximum(table[index, :3], minimum), table[index, 3]
        for bone in BONES[index][:2]:
            if bone:
                result[bone] = change
    return result


class Shape:
    """The bones of one character for a set of slider values."""

    def __init__(self, state, values):
        face, body = values[PARTS:PARTS + FACE_COUNT], values[PARTS + FACE_COUNT:SHAPES]
        names, parents, locals_ = state["names"], state["parents"], state["locals"]
        keep = min(max(values[COUNT - 1], 0.0), 1.0)
        if keep < 1:
            body = [value * keep if index in NIPPLES else value for index, value in enumerate(body)]
        before, after = body_locals(state, state["body"]), body_locals(state, body)
        crest, changes = vibrancy_scales(values[:PARTS]), bone_changes(values[SHAPES:COUNT - 1])
        one = (np.ones(3), 1.0)

        def factor(name):
            size, length = changes.get(name, one)
            return size * (crest.get(name) or crest.get(name[:-1], 1.0)), length

        # Along the axes of the rig. The difference with the imported character is what scales the object.
        self.height = (factor(HEIGHT)[0] * max(after[HEIGHT][6], SMALL) / before[HEIGHT][6])[SWAP]
        self.moves, self.worlds, self.new_locals = {}, {}, {}
        # The card with nothing but the nipples lowered: Skin.transforms goes through it.
        card = original_values(state)[:-1] + [values[COUNT - 1]]
        self.rest = None if keep == 1 else self if list(values) == card else shape_of(state, card)
        heads, points = None, set(state.get("points", ()))
        for index, name in enumerate(names):
            parent = parents[index]
            local = locals_[index]
            if name == "cf_J_FaceBase" and parent >= 0:
                heads = (face_locals(state, state["face"], self.plain(state, parent, before, before)),
                         face_locals(state, face, self.plain(state, parent, before, after)))
            old, new = before.get(name), after.get(name)
            if old is None and heads and name in heads[0]:
                old, new = heads[0][name], heads[1][name]
            size, length = factor(name)
            if name == HEIGHT or index in points:
                old = new = None
                size, length = one
            lower = keep < 1 and index not in points and NIPPLE.match(name)
            if lower:
                size = size ** keep
            grows = np.abs(size - 1).max() > 1e-9 or abs(length - 1) > 1e-9
            if lower or grows or (new is not None and any(abs(new[c] - old[c]) > 1e-9 for c in new)):
                if lower:
                    local = lowered(name, local, old or {}, new or {}, keep)
                elif new is not None:
                    local = changed(local, old, new, signed=bool(NIPPLE.match(name)))
                if grows:
                    local = local.copy()
                    local[:3, :3] *= size[SWAP]
                    local[:3, 3] *= length
                self.new_locals[index] = local
            elif parent not in self.worlds:
                continue
            world = (self.worlds[parent] if parent in self.worlds else state["worlds"][parent]) @ local if parent >= 0 else local
            self.worlds[index] = world
            self.moves[name] = state["shift"] @ world @ state["inverse"][index] @ state["unshift"]

    @staticmethod
    def plain(state, index, before, after):
        """Scale of a bone in the world with the game's own sliders only: the shape of the head is worked out from
        it before Vibrancy and KKABMX change the bones."""
        chain = []
        while index >= 0:
            chain.append(index)
            index = state["parents"][index]
        world = np.eye(4)
        for index in reversed(chain):
            name, local = state["names"][index], state["locals"][index]
            if name in after and name != HEIGHT:
                local = changed(local, before[name], after[name])
            world = world @ local
        return np.linalg.norm(world[:3, :3], axis=0)[SWAP]


# ---------------------------------------------------------------- what is kept in the rig
_states = {}


def load(rig):
    """The imported character, parsed. None if this rig has no sliders."""
    text = rig.get(REST)
    if not text:
        return None
    cached = _states.get(rig.session_uid)
    if cached is not None and cached["text"] == text:
        return cached
    state = json.loads(text)
    if "table" not in state:
        return None
    state["text"], state["table"] = text, rules.ready(state["table"])
    state["locals"] = [np.array(row, float).reshape(4, 4) for row in state["locals"]]
    worlds = []
    for parent, local in zip(state["parents"], state["locals"]):
        worlds.append(worlds[parent] @ local if parent >= 0 else local)
    state["worlds"] = worlds
    state["inverse"] = [np.linalg.inv(world) if abs(np.linalg.det(world)) > 1e-12 else np.eye(4) for world in worlds]
    move = np.eye(4)
    move[:3, 3] = state["offset"]
    state["shift"], state["unshift"] = move, np.linalg.inv(move)
    state["index"] = {name: index for index, name in enumerate(state["names"])}
    _states[rig.session_uid] = state
    return state


def original_values(state):
    return [0.0] * PARTS + list(state["face"]) + list(state["body"]) + [1.0] * (COUNT - SHAPES)


def current(values):
    """Values kept in the rig, also those of earlier versions: until 2026-12-25 there was one Vibrancy and a
    percentage of it for each part, and no bones."""
    values = [float(value) for value in values]
    if len(values) == 1 + SHAPES:
        values = [values[0] * part / 100 for part in values[1:1 + PARTS]] + values[1 + PARTS:]
    # The Easy control was stored after the last KKABMX bone.
    if len(values) == COUNT - 4 * len(ADDED_BONES):
        values[-1:-1] = [1.0] * (4 * len(ADDED_BONES))
    return values + [1.0] * (COUNT - len(values))


def kept(rig, key, state):
    return current(rig.get(key) or original_values(state))


def panel_values(rig):
    sliders = rig.kkbp_sliders
    result = [getattr(sliders, "own_" + key) if sliders.vibrancy_on else 0.0 for key, _label, _bones in VIBRANCY]
    result += [getattr(sliders, f"face_{index:02}") / 100 for index in range(FACE_COUNT)]
    result += [getattr(sliders, f"body_{index:02}") / 100 for index in range(BODY_COUNT)]
    for bone, _right, _label, _axes, _length in BONES:
        minimum = NIP_MIN if bone in NIPPLE_SCALES else SMALL
        whole = max(getattr(sliders, "scale_" + bone) / 100, minimum)
        result += [max(max(axis / 100, minimum) * whole, minimum) for axis in getattr(sliders, "axes_" + bone)]
        result.append(getattr(sliders, "length_" + bone) / 100)
    return result + [sliders.nipples / 100]


_busy = set()


@contextlib.contextmanager
def quiet(rig):
    """Changes to the panel in here do not move the character."""
    was = rig.session_uid in _busy
    _busy.add(rig.session_uid)
    try:
        yield
    finally:
        if not was:
            _busy.discard(rig.session_uid)


def show_original(rig, part="ALL"):
    """Put the sliders of a part ("ALL", "VIBRANCY", "Easy/Face", "Face", "Body" or "Face/Nose") on the values of the card,
    without moving anything."""
    state, sliders = load(rig), rig.kkbp_sliders
    title, _, section = part.partition("/")
    with quiet(rig):
        if part in ("ALL", "VIBRANCY"):
            sliders.vibrancy_on, sliders.vibrancy = True, 0
            for key, _label, _bones in VIBRANCY:
                setattr(sliders, "follow_" + key, True)
                setattr(sliders, "own_" + key, 0)
        if part in ("ALL", "Body", "Body/Nipples"):
            sliders.nipples = 100
        if part == "ALL":
            for kind, count in (("face", FACE_COUNT), ("body", BODY_COUNT)):
                for index in range(count):
                    setattr(sliders, f"{kind}_{index:02}", state[kind][index] * 100)
        if title == "Easy":
            kind, groups = GENERAL[section]
            for _group, rows in groups:
                for index, _label in rows:
                    setattr(sliders, f"{kind}_{index:02}", state[kind][index] * 100)
        for group, sections in SECTIONS.items():
            for name, items in sections:
                if part != "ALL" and (group != title or section not in ("", name)):
                    continue
                for kind, item in items:
                    if kind == "extra":
                        setattr(sliders, item, original_extra(state, item))
                    elif kind == "bone":
                        setattr(sliders, "scale_" + item, 100)
                        setattr(sliders, "axes_" + item, (100, 100, 100))
                        setattr(sliders, "length_" + item, 100)
                    else:
                        setattr(sliders, f"{kind}_{item:02}", state[kind][item] * 100)


def adopt(rig):
    """Bring the sliders of a file saved by an earlier version up to date. The character does not change."""
    state = load(rig)
    old = rig.get(APPLIED)
    if old is not None and len(old) == 1 + SHAPES:
        with quiet(rig):
            for (key, _label, _bones), value in zip(VIBRANCY, current(old)):
                setattr(rig.kkbp_sliders, "own_" + key, value)
                setattr(rig.kkbp_sliders, "follow_" + key, abs(value - rig.kkbp_sliders.vibrancy) < 1e-3)
        for key in (APPLIED, FITTED):
            if key in rig:
                rig[key] = current(rig[key])
    if "extra" in state and "areola_size" not in state["extra"]:
        folder = export_folder(rig)
        if folder:
            data = json.loads(rig[REST])
            values = read_extra(Path(folder))
            with quiet(rig):
                for name in SKIN:
                    data["extra"][name] = values.get(name, EXTRA[name][1])
                    setattr(rig.kkbp_sliders, name, data["extra"][name])
            rig[REST] = json.dumps(data, separators=(",", ":"))
    if "extra" not in state:
        folder = Path(rig.get("kkbp_sliders_folder") or "")
        if not (folder / INFO).is_file():
            folder = export_folder(rig)
        if folder is None:
            return
        kept_state = {**json.loads(rig[REST]), "extra": read_extra(folder)}
        if kept(rig, APPLIED, state) == kept(rig, FITTED, state) == original_values(state):
            try:
                kept_state = read_state(rig, folder)
            except (OSError, ValueError) as error:
                print(f"KKBP character sliders: {rig.name} keeps its old bones: {error}")
        rig[REST] = json.dumps(kept_state, separators=(",", ":"))
        state = load(rig)
        with quiet(rig):
            for name in EXTRA:
                setattr(rig.kkbp_sliders, name, original_extra(state, name))


# ---------------------------------------------------------------- meshes
_meshes = {}


def character_meshes(rig):
    seen = set()
    for obj in bpy.data.objects:
        if (obj.type == "MESH" and obj.data.session_uid not in seen and not obj.get(body_collision.PROXIES)
                and any(mod.type == "ARMATURE" and mod.object == rig for mod in obj.modifiers)):
            seen.add(obj.data.session_uid)
            yield obj


def group_bones(rig, state):
    """Vertex group -> bone of the game."""
    result = {}
    known = state["index"]
    for name, group in rigify_deform_names().items():
        if name in known:
            result[group] = name
    for name in known:
        for key in ("DEF-" + kkbp_name(name), kkbp_name(name), "DEF-" + name, name):
            result.setdefault(key, name)
    # The palm bones of Rigify share the weights of the hand.
    for finger in ("Index", "Middle", "Ring", "Little"):
        for side in "LR":
            if f"cf_s_hand_{side}" in known:
                result[f"DEF-{finger}FingerPalm_{side}"] = f"cf_s_hand_{side}"
    return result


def weights(obj, rig, state):
    """Vertex, game bone and weight of everything that deforms this mesh."""
    deform = {bone.name for bone in rig.data.bones if bone.use_deform}
    bones = group_bones(rig, state)
    index = {group.index: state["index"].get(bones.get(group.name) or SUFFIX.sub("", PREFIX.sub("", group.name)), -1)
             for group in obj.vertex_groups if group.name in deform}
    rows = [(vertex.index, index[item.group], item.weight) for vertex in obj.data.vertices for item in vertex.groups
            if item.group in index and item.weight > 0]
    table = np.array(rows, float).reshape(-1, 3)
    return table[:, 0].astype(int), table[:, 1].astype(int), table[:, 2]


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


class Skin:
    """One mesh: its weights and its coordinates as they were imported."""

    def __init__(self, obj, rig, state):
        self.count = len(obj.data.vertices)
        self.vertex, self.bone, self.weight = weights(obj, rig, state)
        self.total = np.bincount(self.vertex, self.weight, self.count)
        self.bones = set(self.bone.tolist())
        self.contact = None                  # the skin under each vertex of a garment
        self.original = None
        self.last = None                     # what the sliders wrote last

    def transforms(self, obj, rig, state, shape):
        """Affected vertices and their 3x4 matrix, in the space of the mesh."""
        table = np.tile(np.eye(4)[:3], (len(state["names"]) + 1, 1, 1))
        for name, move in shape.moves.items():
            table[state["index"][name]] = move[:3]
        rest = shape.rest.moves if shape.rest else {}
        after_rest = table.copy()
        for name, move in rest.items():
            after_rest[state["index"][name]] = (shape.moves[name] @ np.linalg.inv(move))[:3]
        still = np.abs(table - np.eye(4)[:3]).max((1, 2)) < 1e-9
        moved = np.zeros(self.count, bool)
        moved[self.vertex[~still[self.bone]]] = True
        chosen = np.flatnonzero(moved)
        if not len(chosen):
            return chosen, None
        place = np.full(self.count, -1)
        place[chosen] = np.arange(len(chosen))
        use = moved[self.vertex]
        rows = place[self.vertex[use]]
        cells = table[self.bone[use]].reshape(-1, 12) * self.weight[use, None]
        matrices = np.stack([np.bincount(rows, cells[:, c], len(chosen)) for c in range(12)], 1)
        matrices = (matrices / self.total[chosen, None]).reshape(-1, 3, 4)
        if rest:
            self.through_rest(state, shape.rest, after_rest, chosen, matrices)
        to_rig = np.array(in_rig(obj, rig))
        if np.abs(to_rig - np.eye(4)).max() > 1e-6:
            full = np.tile(np.eye(4), (len(chosen), 1, 1))
            full[:, :3] = matrices
            matrices = (np.linalg.inv(to_rig) @ full @ to_rig)[:, :3]
        return chosen, matrices

    def through_rest(self, state, rest, table, chosen, matrices):
        """Vertices of the lowered bones: first exactly what the game would have made of the lowered card, and from
        there to the values of the panel. Mixing the moves of the bones is not enough here: a card can have them many
        times larger, and the vertices around are shared with the bust."""
        touched = np.zeros(self.count, bool)
        touched[self.vertex[np.isin(self.bone, [state["index"][name] for name in rest.moves])]] = True
        rows = np.flatnonzero(touched[chosen])
        if not len(rows):
            return
        place = np.full(self.count, -1)
        place[chosen[rows]] = np.arange(len(rows))
        use = place[self.vertex] >= 0
        vertex, bone, weight = place[self.vertex[use]], self.bone[use], self.weight[use, None]
        total = self.total[chosen[rows], None]

        def mix(cells):
            """One 4x4 per vertex from one 3x4 per bone."""
            cells = cells.reshape(-1, 12)[bone] * weight
            full = np.tile(np.eye(4), (len(rows), 1, 1))
            full[:, :3] = (np.stack([np.bincount(vertex, cells[:, c], len(rows)) for c in range(12)], 1) / total).reshape(-1, 3, 4)
            return full

        axes = np.eye(4)
        axes[:3, :3] = AXES
        lowered_ = np.tile(np.eye(4)[:3], (len(state["names"]) + 1, 1, 1))
        for name, move in rest.moves.items():
            lowered_[state["index"][name]] = move[:3]
        first = mix(lowered_)
        # "bind": where the bones were when the game's body was made. With it the skinning is the game's own.
        before, after, known = np.zeros_like(lowered_), np.zeros_like(lowered_), np.zeros(len(lowered_), bool)
        for name, pose in state["table"]["bind"].items():
            index = state["index"].get(name)
            if index is not None:
                pose = axes @ np.vstack((np.reshape(pose, (3, 4)), (0, 0, 0, 1))) @ axes.T
                known[index] = True
                before[index] = (state["shift"] @ state["worlds"][index] @ pose)[:3]
                after[index] = (state["shift"] @ rest.worlds.get(index, state["worlds"][index]) @ pose)[:3]
        exact = np.bincount(vertex, ~known[bone], len(rows)) == 0
        first[exact] = mix(after)[exact] @ np.linalg.inv(mix(before)[exact])
        matrices[rows] = (mix(table) @ first)[:, :3]

    def recover(self, obj, rig, state, before):
        """The imported coordinates. They are worked out from the mesh as it is now, so edits made with
        other tools stay, and are only read again when the mesh is not what the sliders left."""
        mesh = obj.data
        rows = len(mesh.shape_keys.key_blocks) if mesh.shape_keys else 1
        if self.original is not None and len(self.original) == rows and self.last is not None:
            now = np.empty(self.count * 3, np.float32)
            mesh.vertices.foreach_get("co", now)
            if np.abs(self.last - now.reshape(-1, 3)).max() < 1e-6:
                return
        self.original = read(mesh)
        self.contact = None
        push = mesh.attributes.get(PUSH)
        if push is not None and len(push.data) == self.count:
            offset = np.empty(self.count * 3, np.float32)
            push.data.foreach_get("vector", offset)
            self.original -= offset.reshape(-1, 3)
        chosen, matrices = self.transforms(obj, rig, state, before)
        if len(chosen):
            full = np.tile(np.eye(4), (len(chosen), 1, 1))
            full[:, :3] = matrices
            self.original[:, chosen] = moved(self.original, chosen, np.linalg.inv(full)[:, :3])


def moved(coordinates, chosen, matrices):
    """The chosen vertices of every row after their own 3x4 matrix."""
    points = coordinates[:, chosen].transpose(1, 0, 2).astype(float)
    return (points @ matrices[:, :, :3].transpose(0, 2, 1) + matrices[:, None, :, 3]).transpose(1, 0, 2)


def skin_of(obj, rig, state):
    key = obj.data.session_uid
    skin = _meshes.get(key)
    if skin is None or skin.count != len(obj.data.vertices) or skin.state != state["text"]:
        skin = _meshes[key] = Skin(obj, rig, state)
        skin.state = state["text"]
    return skin


def in_use(mesh):
    """Rows of the shape keys that show right now: the rest can wait until the slider is released."""
    blocks = mesh.shape_keys.key_blocks if mesh.shape_keys else ()
    return [index for index, block in enumerate(blocks) if index == 0 or (block.value and not block.mute)] or [0]


def in_rig(obj, rig):
    """Where a mesh is, seen from the rig. Followed from parent to parent: Blender does not keep the
    world matrix of hidden objects (tongue, spare shoes) up to date."""
    matrix, current = Matrix(), obj
    while current is not None and current != rig:
        if current.parent is not None and current.parent_type != "OBJECT":
            break
        matrix = current.matrix_parent_inverse @ current.matrix_basis @ matrix
        current = current.parent
    return matrix if current == rig else rig.matrix_world.inverted_safe() @ obj.matrix_world


def to_rig_space(points, obj, rig, back=False):
    matrix = np.array(in_rig(obj, rig))
    if back:
        matrix = np.linalg.inv(matrix)
    return points @ matrix[:3, :3].T + matrix[:3, 3]


def surface(points, triangles, blend):
    """Points of some triangles and the way out of the body there."""
    a, b, c = (points[triangles[:, corner]] for corner in range(3))
    normal = np.cross(b - a, c - a)
    normal /= np.maximum(np.linalg.norm(normal, axis=1), 1e-12)[:, None]
    return a * blend[:, :1] + b * blend[:, 1:2] + c * blend[:, 2:], normal


class Contact:
    """Which point of the skin is under each vertex of a garment, on the imported character."""

    def __init__(self, skin, obj, body_skin, body, rig, state):
        body.data.calc_loop_triangles()
        wanted = {index for index, slot in enumerate(body.data.materials)
                  if slot and body_collision.SKIN.search(slot.name) and not slot.name.startswith("Outline")}
        triangles = np.array([tuple(t.vertices) for t in body.data.loop_triangles if t.material_index in wanted])
        flesh = to_rig_space(body_skin.original[0].astype(float), body, rig)
        cloth = to_rig_space(skin.original[0].astype(float), obj, rig)
        tree = BVHTree.FromPolygons(flesh.tolist(), triangles.tolist())
        # What hangs from the head (glasses, hairpins) is rigid and stays as the game leaves it.
        above = below(state, "cf_s_head")
        heavy = np.bincount(skin.vertex, skin.weight * np.isin(skin.bone, list(above)), skin.count) < 0.5 * skin.total
        rows, found, place = [], [], []
        for index in np.flatnonzero(heavy):
            hit = tree.find_nearest(cloth[index], FAR)
            if hit[0] is not None:
                rows.append(index)
                found.append(hit[2])
                place.append(hit[0])
        self.rows = np.array(rows, int)
        if not rows:
            return
        self.triangles = triangles[found]
        a, b, c = (flesh[self.triangles[:, corner]] for corner in range(3))
        place = np.array(place)
        area = np.cross(b - a, c - a)
        size = np.maximum(np.einsum("ij,ij->i", area, area), 1e-18)
        second = np.einsum("ij,ij->i", np.cross(c - b, place - b), area) / size
        third = np.einsum("ij,ij->i", np.cross(a - c, place - c), area) / size
        self.blend = np.clip(np.stack((second, third, 1 - second - third), 1), 0, 1)
        point, normal = surface(flesh, self.triangles, self.blend)
        self.height = np.einsum("ij,ij->i", cloth[self.rows] - point, normal)
        away = np.clip((FAR - np.linalg.norm(cloth[self.rows] - point, axis=1)) / (FAR - NEAR), 0, 1)
        self.follow = away * away * (3 - 2 * away)
        # Seams and pleats have several vertices in the same place: they move as one, or the cloth would open.
        _places, self.place = np.unique(np.round(cloth, 5), axis=0, return_inverse=True)
        self.place = self.place.ravel()
        self.places = len(_places)
        edges = np.empty(len(obj.data.edges) * 2, np.int32)
        obj.data.edges.foreach_get("vertices", edges)
        edges = self.place[edges].reshape(-1, 2)
        self.left, self.right = np.concatenate((edges, edges[:, ::-1])).T
        self.links = np.maximum(np.bincount(self.left, minlength=self.places), 1)
        self.members = np.maximum(np.bincount(self.place[self.rows], minlength=self.places), 1)

    def push(self, cloth, flesh):
        """How far to move the garment so that it keeps the distance it had to the skin. Only outwards."""
        if not len(self.rows):
            return np.zeros_like(cloth)
        point, normal = surface(flesh, self.triangles, self.blend)
        missing = self.height - np.einsum("ij,ij->i", cloth[self.rows] - point, normal)
        move = normal * (np.maximum(missing, 0) * self.follow)[:, None]
        gather = lambda index, rows: np.stack([np.bincount(index, rows[:, axis], self.places) for axis in range(3)], 1)
        result = gather(self.place[self.rows], move) / self.members[:, None]
        for _ in range(4):
            result = (result + gather(self.left, result[self.right]) / self.links[:, None]) / 2
        return result[self.place]


def below(state, name):
    """Indices of a bone and everything that hangs from it."""
    found = {state["index"].get(name)}
    for index, parent in enumerate(state["parents"]):
        if parent in found:
            found.add(index)
    return found - {None}


def shape_of(state, values):
    """The bones for these values; the last ones are kept, because each change needs the previous too."""
    recent = state.setdefault("recent", [])
    for known, shape in recent:
        if known == values:
            return shape
    shape = Shape(state, values)
    recent.insert(0, (list(values), shape))
    del recent[3:]
    return shape


def shape_meshes(rig, state, values, applied, everything):
    shape, before = shape_of(state, values), shape_of(state, applied)
    moves = {*shape.moves, *before.moves}
    if everything:                           # the expressions that were not showing are still as they were fitted
        moves.update(shape_of(state, kept(rig, FITTED, state)).moves)
    if not moves:
        return shape.height / before.height
    affected = {state["index"][name] for name in moves}
    body = next(body_collision.skin_meshes(rig), None)
    # The body goes first: the clothes are fitted on it.
    meshes = sorted(character_meshes(rig), key=lambda obj: obj != body)
    flesh, body_skin = None, None
    for obj in meshes:
        skin = skin_of(obj, rig, state)
        garment = bool(obj.get("outfit")) and flesh is not None
        if skin.bones.isdisjoint(affected) and not garment:
            continue
        skin.recover(obj, rig, state, before)
        chosen, matrices = skin.transforms(obj, rig, state, shape)
        rows = list(range(len(skin.original))) if everything else in_use(obj.data)
        result = skin.original[rows]
        if len(chosen):
            result[:, chosen] = moved(result, chosen, matrices)
        if obj == body:
            flesh, body_skin = to_rig_space(result[0].astype(float), obj, rig), skin
        elif garment:
            if skin.contact is None:
                skin.contact = Contact(skin, obj, body_skin, body, rig, state)
            cloth = to_rig_space(result[0].astype(float), obj, rig)
            push = skin.contact.push(cloth, flesh) if rig.kkbp_sliders.fit_clothes else np.zeros_like(cloth)
            offset = (to_rig_space(cloth + push, obj, rig, back=True) - result[0]).astype(np.float32)
            result += offset
            attribute = obj.data.attributes.get(PUSH) or obj.data.attributes.new(PUSH, "FLOAT_VECTOR", "POINT")
            attribute.data.foreach_set("vector", offset.ravel())
        write(obj.data, result, rows)
        skin.last = result[0].copy()
    return shape.height / before.height


def apply(rig, values=None, everything=False):
    """Give the character the shape of these values (the panel's by default)."""
    state = load(rig)
    values = panel_values(rig) if values is None else list(values)
    # The panel rounds: what is at its original number is exactly the original.
    values = [first if abs(value - first) < 1e-6 else value for value, first in zip(values, original_values(state))]
    grown = shape_meshes(rig, state, values, kept(rig, APPLIED, state), everything)
    if np.abs(grown - 1).max() > 1e-9:
        rig.scale = [size * more for size, more in zip(rig.scale, grown)]
    rig[APPLIED] = values


# ---------------------------------------------------------------- iris
IRIS_WARP = "KKBP sliders iris "


def iris_tiling(rate):
    """How many times the texture of the eye fits across it: the game's line, that only goes from 0 to 100. Past
    100 the iris keeps growing without ever turning around."""
    return 2.8 - 2 * rate if rate <= 1 else 0.8 / (1 + 2.5 * (rate - 1))


def apply_iris(rig):
    """The game moves and scales the texture of the eyes; here a UV warp does it over the one KKBP brings, that
    already has the values of the card."""
    from .studio_faces import eye_warps
    state, sliders = load(rig), rig.kkbp_sliders
    now = [getattr(sliders, name) / 100 for name in IRIS]
    card = [original_extra(state, name) / 100 for name in IRIS]
    same = max(abs(a - b) for a, b in zip(now, card)) < 1e-6
    for body in [obj for obj in character_meshes(rig) if eye_warps(obj)]:
        for warp, eye in eye_warps(body):
            name = IRIS_WARP + eye
            ours = body.modifiers.get(name)
            if same:
                if ours is not None:
                    body.modifiers.remove(ours)
                continue
            if ours is None:
                ours = body.modifiers.new(name, "UV_WARP")
                ours.vertex_group, ours.uv_layer, ours.center = warp.vertex_group, warp.uv_layer, (0.5, 0.5)
                body.modifiers.move(body.modifiers.find(name), body.modifiers.find(warp.name))
            tiling = [iris_tiling(rate) for rate in now[2:]]
            ours.scale = [new / iris_tiling(rate) for new, rate in zip(tiling, card[2:])]
            side = -1 if eye == "L" else 1            # Blender moves before it scales
            ours.offset = (side * 0.09796 * (now[0] - card[0]) / tiling[0], -0.1541 * (now[1] - card[1]) / tiling[1])
        if not same:
            for material in body.data.materials:
                if material and material.node_tree and "hitomi" in material.name:
                    for node in material.node_tree.nodes:
                        # A smaller iris would repeat around itself.
                        if node.type == "TEX_IMAGE" and node.name in ("_light.png", "_dark.png"):
                            node.extension = "CLIP"


# ---------------------------------------------------------------- rig bones and physics
def rig_bones(rig, state):
    """Rig bone -> bone of the game it swings from: hair, skirt, bust and accessories, never the limbs,
    that follow the joints."""
    limbs = set(rigify_deform_names().values())
    for bone in rig.data.bones:
        if bone.name in limbs:
            continue
        name = SUFFIX.sub("", PREFIX.sub("", bone.name))
        if name in state["index"]:
            yield bone.name, name


def follow_joints(state, shape):
    """Function that takes points of the imported rig to where the joints of the body are now. None if no joint
    has moved: only KKABMX moves them."""
    places = [state["index"][name] for name in dict.fromkeys(name for pair in LIMBS for name in pair if name)
              if name in state["index"]]
    row = {state["names"][place]: number for number, place in enumerate(places)}
    moves = np.array([shape.moves.get(state["names"][place], np.eye(4)) for place in places])
    if np.abs(moves - np.eye(4)).max() < 1e-7:
        return None
    rest = np.array([(state["shift"] @ state["worlds"][place])[:3, 3] for place in places])
    # Chained near-zero scales can collapse the IK controls. Keep the local
    # offsets of those controls while still moving them with their joints.
    collapsed = np.linalg.svd(moves[:, :3, :3], compute_uv=False)[:, -1] < 1e-3
    now = np.einsum("nij,nj->ni", moves[:, :3, :3], rest) + moves[:, :3, 3]
    moves[collapsed, :3, :3] = np.eye(3)
    pairs = np.array([(row[a], row[b if b in row else a]) for a, b in LIMBS if a in row])
    first, second = pairs.T
    along = rest[second] - rest[first]
    length = np.maximum((along ** 2).sum(1), 1e-12)

    def place(point):
        rate = np.clip(((point - rest[first]) * along).sum(1) / length, 0, 1)
        near = rest[first] + along * rate[:, None]
        best = np.argmin(((point - near) ** 2).sum(1))
        a, b, rate = first[best], second[best], rate[best]
        turn = moves[a, :3, :3] * (1 - rate) + moves[b, :3, :3] * rate
        return now[a] * (1 - rate) + now[b] * rate + turn @ (point - near[best])

    return place


def stretches(rig, bones):
    """Constraints of these bones with a length that Blender only takes once (how much a limb stretches, how far
    its foot can go), the name of that length and how far their target is."""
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
            distance = (end - pose.bone.head_local).length
            yield bone + "|" + constraint.name, constraint, length, distance


def fit_bones(rig, state, shape):
    """Move the rest position of the bones that hang from what the sliders moved."""
    from .studio_faces import edit_rig
    first = json.loads(rig.get(REST + "_rig", "{}"))
    names = {bone: name for bone, name in rig_bones(rig, state)}
    place = follow_joints(state, shape)
    others = [bone.name for bone in rig.data.bones if bone.name not in names and bone.parent is not None
              and (place or bone.name in first)]
    names = {bone: name for bone, name in names.items() if name in shape.moves or bone in first}
    if not names and not others:
        return
    for bone in (*names, *others):
        if bone not in first:
            data_ = rig.data.bones[bone]
            first[bone] = [round(x, 7) for x in (*data_.head_local, *data_.tail_local, *data_.matrix_local.col[2].xyz)]
    if others:
        lengths = json.loads(rig.get(REST + "_stretch", "{}"))
        for key, constraint, length, distance in stretches(rig, others):
            lengths.setdefault(key, [getattr(constraint, length), distance])
        rig[REST + "_stretch"] = json.dumps(lengths)
    rig[REST + "_rig"] = json.dumps(first)

    def turned(row, head, tail):
        """The up direction of a bone after its direction changed."""
        before, after = Vector(row[3:6] - row[:3]), Vector(tail - head)
        if before.length < 1e-9 or after.length < 1e-9:
            return Vector(row[6:])
        return before.rotation_difference(after) @ Vector(row[6:])

    def work(edit_bones):
        mirror, rig.data.use_mirror_x = rig.data.use_mirror_x, False
        for bone, name in names.items():
            edit = edit_bones[bone]
            row = np.array(first[bone])
            move = shape.moves.get(name)
            if move is None:
                head, tail, up = row[:3], row[3:6], row[6:]
            else:
                left, _size, right = np.linalg.svd(move[:3, :3])
                turn = left @ right
                head = move[:3, :3] @ row[:3] + move[:3, 3]
                tail = head + turn @ (row[3:6] - row[:3])
                up = turn @ row[6:]
            edit.head, edit.tail = head, tail
            edit.align_roll(up)
        for bone in others:
            edit = edit_bones[bone]
            row = np.array(first[bone])
            head, tail, up = row[:3], row[3:6], row[6:]
            if place:
                head, tail = place(row[:3]), place(row[3:6])
                if np.linalg.norm(tail - head) < 1e-4:      # Blender deletes a bone without length
                    tail = head + (row[3:6] - row[:3])
                up = turned(row, head, tail)
            edit.head, edit.tail = head, tail
            edit.align_roll(up)
        rig.data.use_mirror_x = mirror

    edit_rig(bpy.context, rig, work)
    for key, constraint, length, distance in stretches(rig, others):
        value, before = lengths.get(key, (0, 0))
        if before > 1e-6:
            setattr(constraint, length, value * distance / before)


def moved_items(rig, items):
    """KK_EditBoneInfo.json with the bones where the sliders leave them, for the physics."""
    state = load(rig)
    if state is None:
        return items
    shape = shape_of(state, kept(rig, APPLIED, state))
    result = []
    for item in items:
        index = state["index"].get(item["boneName"])
        if index in shape.worlds:
            item = dict(item, worldTransform=shape.worlds[index].ravel().tolist())
            if index in shape.new_locals:
                item["transform"] = shape.new_locals[index].ravel().tolist()
        result.append(item)
    return result


def physics_values(rig):
    """Softness and weight of the panel, and the size of the bust, that also counts."""
    state = load(rig)
    names = [name for name in EXTRA if name not in IRIS + SKIN]
    return ([getattr(rig.kkbp_sliders, name) for name in names] + [kept(rig, APPLIED, state)[PARTS + FACE_COUNT + 4]],
            [original_extra(state, name) for name in names] + [state["body"][4]])


def moved_physics(rig, ver02):
    """KK_DynamicBoneVer02Data.json with the softness and the weight of the panel, for the physics."""
    if load(rig) is None or not ver02:
        return ver02
    now, card = physics_values(rig)
    if max(abs(a - b) for a, b in zip(now, card)) < 1e-4 and not rig.get(physics_transfer.TAKEN):
        return ver02
    soft, weight, stiffness, elasticity, damping, pull = (value / 100 for value in now[:6])
    size = max(now[6], 0)
    ver02 = copy.deepcopy(ver02)
    for chain in ver02.get("chains", []):
        particles = [particle for particle in chain.get("particles", []) if particle.get("name")]
        if not particles:
            continue
        if "bust" in particles[0]["name"] and physics_transfer.fit_bust(rig, chain, soft, weight, size):
            continue
        if "bust" in particles[0]["name"] and (now[:2] != card[:2] or now[6] != card[6]):
            # BustSoft and BustGravity of the game.
            rate = min(max(soft * size + 0.01, 0), 1)
            for key, curve in (("damping", (0.2, 0.1, 0.1)), ("elasticity", (0.2, 0.15, 0.05)), ("stiffness", (1, 0.1, 0.01))):
                value = float(np.interp(rate, (0, 0.5, 1), curve))
                for particle in particles:
                    particle[key] = value
            chain["gravity"] = [0, -0.005 * weight * size * max(soft, 0) * 0.5, 0]
        elif "siri" in particles[0]["name"]:
            for key, factor in (("stiffness", stiffness), ("elasticity", elasticity), ("damping", damping)):
                for particle in particles:
                    particle[key] = min(max(particle[key] * factor, 0), 1)
            gravity = list(chain.get("gravity") or (0, 0, 0))
            chain["gravity"] = [gravity[0], gravity[1] - 0.001 * pull, gravity[2]]
    return ver02


def fit(rig):
    """After the last change: the expressions that were not showing, rig bones, live physics and body collision."""
    from . import studio_live
    state = load(rig)
    if state is None:
        return
    values = kept(rig, APPLIED, state)
    moved_ = kept(rig, FITTED, state) != values
    now, card = physics_values(rig)
    soft = list(rig.get(PHYSICS) or card) != now
    if not moved_ and not soft:
        return
    if moved_:
        shape_meshes(rig, state, values, values, True)
        joint_corrections.clear(rig)
        fit_bones(rig, state, shape_of(state, values))
        joint_corrections.refit(rig)
    collides = bool(rig.get(body_collision.ENABLED))
    if rig.get(studio_live.CONFIG):
        if rig.get(studio_live.BAKED):
            rig[studio_live.STALE] = True          # measured when it is baked again
        else:
            studio_live.refit(bpy.context, rig)
    if collides and moved_:
        body_collision.set_enabled(rig, False)
        body_collision.set_enabled(rig, True)
    rig[FITTED] = values
    rig[PHYSICS] = now


_waiting = set()


def fit_later():
    for name in list(_waiting):
        _waiting.discard(name)
        rig = bpy.data.objects.get(name)
        if rig is not None and rig.get(REST):
            try:
                fit(rig)
            except Exception as error:
                print(f"KKBP character sliders: could not fit the rig {name}: {error}")
    return None


def schedule(rig):
    _waiting.add(rig.name)
    if bpy.app.background:
        return
    if bpy.app.timers.is_registered(fit_later):
        bpy.app.timers.unregister(fit_later)
    bpy.app.timers.register(fit_later, first_interval=DELAY)


@persistent
def after_undo(_scene, _depsgraph=None):
    for rig in bpy.data.objects:
        if rig.type == "ARMATURE" and rig.get(REST) and list(rig.get(FITTED) or []) != list(rig.get(APPLIED) or []):
            schedule(rig)


def adopt_all():
    for rig in bpy.data.objects:
        if rig.type == "ARMATURE" and rig.get(REST):
            try:
                adopt(rig)
            except Exception as error:
                print(f"KKBP character sliders: could not update {rig.name}: {error}")
    return None


@persistent
def before_save(*_args):
    if _waiting:
        fit_later()


@persistent
def forget(*_args):
    _states.clear()
    _meshes.clear()
    _waiting.clear()


@persistent
def after_load(*_args):
    forget()
    adopt_all()


# ---------------------------------------------------------------- turning it on
def export_folder(rig):
    """The export of this character, also when the game was moved to another drive."""
    from . import studio_faces
    from .studio_motion import DEFAULT_GAME
    found = studio_faces.export_folder(rig)
    if found:
        return found
    settings = getattr(bpy.context.scene, "kkbp", None)
    for folder in (rig.get("kkbp_import_dir"), settings.import_dir if settings else ""):
        if folder:
            moved_folder = DEFAULT_GAME / "Export_PMX" / Path(folder.replace("\\", "/")).name
            if (moved_folder / EDIT_BONES).is_file():
                return moved_folder
    return None


def read_json(path):
    content = json.loads(path.read_text(encoding="utf-8-sig"))
    return content


def named(rows):
    return {row.get("Name"): row.get("Value") for row in rows} if isinstance(rows, list) else {}


def read_extra(folder):
    """Numbers of the card for the sliders that are not in the bones."""
    values = {}
    for name, rows in (("KK_ChaFileCustomFace.json", {"iris_x": "pupilX", "iris_y": "pupilY", "iris_w": "pupilWidth",
                                                      "iris_h": "pupilHeight"}),
                       ("KK_ChaFileCustomBody.json", {"areola_size": "areolaSize", "nip_gloss": "nipGlossPower",
                                                      "bust_soft": "bustSoftness", "bust_weight": "bustWeight"})):
        card = named(read_json(folder / name)) if (folder / name).is_file() else {}
        for slider_name, key in rows.items():
            try:
                values[slider_name] = round(float(card[key]) * 100, 4)
            except (KeyError, TypeError, ValueError):
                pass
    return values


def original_extra(state, name):
    return state.get("extra", {}).get(name, EXTRA[name][1])


def read_state(rig, folder):
    """What the sliders need from the export of this character."""
    from .studio_live import unity_parents
    folder = Path(folder)
    for name in (INFO, EDIT_BONES):
        if not (folder / name).is_file():
            raise ValueError(f"Missing {name} in {folder}. Export the character again with KKBP.")
    table = rules.read(folder)
    info = read_json(folder / INFO)
    info = info[0] if isinstance(info, list) else info
    face, body = info.get("ShapeInfoFace") or [], info.get("ShapeInfoBody") or []
    if len(face) < FACE_COUNT or len(body) < BODY_COUNT:
        raise ValueError("This export does not keep the values of the sliders. Export the character again with KKBP.")
    items = read_json(folder / EDIT_BONES)
    unique, seen = [], set()
    for item in items:
        if item["boneName"] not in seen:
            seen.add(item["boneName"])
            unique.append(item)
    worlds = {item["boneName"]: np.array(item["worldTransform"], float).reshape(4, 4) for item in unique}
    offsets = [np.array(rig.data.bones[name].head_local) - world[:3, 3] for name, world in worlds.items()
               if name in rig.data.bones]
    if len(offsets) < 20:
        raise ValueError("That export does not belong to this rig.")
    offset = np.median(offsets, 0)
    if np.mean(np.linalg.norm(np.array(offsets) - offset, axis=1) < 2e-3) < 0.6:
        raise ValueError("The bones of that export are not where this rig has them: it is another character, "
                         "or the rig was edited.")
    parents = unity_parents(unique)
    names = [item["boneName"] for item in unique]
    # A stretched head hides who some of its bones hang from, but it is the same in every character.
    for name, parent in table["parents"].items():
        if name in worlds and parent in worlds:
            parents.setdefault(name, parent)
    index = {name: place for place, name in enumerate(names)}
    links = [index[parents[name]] if parents.get(name) in index and index[parents[name]] < place else -1
             for place, name in enumerate(names)]
    # A bone without a parent hangs from its own place in the world.
    locals_ = [item["transform"] if link >= 0 else item["worldTransform"] for item, link in zip(unique, links)]
    # Some characters hide a part (the mouth, for a mod to put its own) with a scale of zero: all of it is in one
    # point, that only has to follow the first bone above that is not hidden.
    points = []
    for place, name in enumerate(names):
        size = np.linalg.svd(worlds[name][:3, :3], compute_uv=False)
        if size[0] > FLAT:
            if size[2] < FLAT and links[place] >= 0:          # flat in one direction: it cannot be worked back
                left, sizes, right = np.linalg.svd(np.array(locals_[place], float).reshape(4, 4)[:3, :3])
                local = np.array(locals_[place], float).reshape(4, 4)
                local[:3, :3] = left @ np.diag(np.where(sizes < FLAT, 1, sizes)) @ right
                locals_[place] = local.ravel().tolist()
            continue
        above = links[place]
        while above in points:
            above = links[above]
        links[place] = above
        points.append(place)
        local = np.eye(4)
        local[:3, 3] = worlds[name][:3, 3]
        locals_[place] = (np.linalg.inv(worlds[names[above]]) @ local if above >= 0 else local).ravel().tolist()
    head = named(read_json(folder / "KK_ChaFileCustomFace.json")) if (folder / "KK_ChaFileCustomFace.json").is_file() else {}
    shape = named(read_json(folder / "KK_ChaFileCustomBody.json")) if (folder / "KK_ChaFileCustomBody.json").is_file() else {}
    return {"names": names, "parents": links, "locals": [[round(x, 7) for x in row] for row in locals_],
            "offset": offset.tolist(), "face": [round(x, 6) for x in face[:FACE_COUNT]],
            "body": [round(x, 6) for x in body[:BODY_COUNT]],
            "head": str(head.get("headId", "0")).zfill(2), "type": int(shape.get("typeBone") or 0),
            "points": points, "extra": read_extra(folder), "table": table}


def install(rig, folder):
    """Read the export of this character and leave its sliders ready, on the values of the card."""
    rig[REST] = json.dumps(read_state(rig, folder), separators=(",", ":"))
    rig["kkbp_sliders_folder"] = str(folder)
    for key in (APPLIED, FITTED, PHYSICS, REST + "_rig", REST + "_stretch"):
        if key in rig:
            del rig[key]
    rig[APPLIED] = rig[FITTED] = original_values(load(rig))
    show_original(rig)


def install_after_import(context, rig=None):
    """Called when KKBP finishes importing: new characters have their sliders from the start."""
    if rig is None:
        name = context.scene.kkbp.character_name
        rigs = [obj for obj in context.scene.objects if obj.type == "ARMATURE" and not obj.name.startswith("Metarig")
                and (obj.get("rig") or obj.get("armature"))]
        rig = next((obj for obj in rigs if obj.get("rig") and obj.get("name") == name), None) \
            or next((obj for obj in rigs if obj.get("rig")), None) or next(iter(rigs), None)
    if rig is None or rig.get(REST):
        return
    try:
        folder = export_folder(rig)
        if folder:
            install(rig, folder)
            print(f"KKBP: character sliders ready on {rig.name}")
    except Exception as error:
        print(f"KKBP: could not prepare the character sliders of {rig.name}: {error}")


# ---------------------------------------------------------------- panel
def rig_of(context):
    """The character of the active object, or the only one in the scene that can have sliders."""
    obj = context.object
    while obj is not None:
        if obj.type == "ARMATURE":
            return obj
        rig = next((mod.object for mod in getattr(obj, "modifiers", ()) if mod.type == "ARMATURE" and mod.object), None)
        obj = rig or obj.parent
    rigs = [rig for rig in context.scene.objects if rig.type == "ARMATURE" and rig.get("rig")]
    return rigs[0] if len(rigs) == 1 else None


def from_game(rig):
    """The bones of Koikatsu keep part of their names in every version of KKBP. Other characters use KK Sliders."""
    return bool(rig.get("rig")) or any(PREFIX.sub("", bone.name).startswith("cf_") for bone in rig.data.bones)


def changing(self):
    """The rig of these sliders, unless it is the panel that is being filled in."""
    rig = self.id_data
    return None if rig.session_uid in _busy or not rig.get(REST) else rig


def on_change(self, _context):
    if rig := changing(self):
        apply(rig)
        schedule(rig)


def on_vibrancy(self, context):
    if rig := changing(self):
        with quiet(rig):
            for key, _label, _bones in VIBRANCY:
                if getattr(self, "follow_" + key):
                    setattr(self, "own_" + key, self.vibrancy)
        on_change(self, context)


def on_part(key):
    """Moving a part by hand takes it off Vibrancy."""
    def update(self, context):
        if rig := changing(self):
            with quiet(rig):
                setattr(self, "follow_" + key, False)
            on_change(self, context)
    return update


def on_follow(key):
    def update(self, context):
        if rig := changing(self):
            with quiet(rig):
                setattr(self, "own_" + key, self.vibrancy if getattr(self, "follow_" + key) else 0)
            on_change(self, context)
    return update


def skin_nodes(tree, layers):
    """Warp the baked KKBP light and dark maps locally. Preserve the original UV and alpha links."""
    anchor = layers[0]
    def node(kind, label, x, y, operation=None):
        n = tree.nodes.new("ShaderNode" + kind)
        n.name = "KKBP " + label
        n.location = anchor.location.x + x, anchor.location.y + y
        n.hide = True
        if operation:
            n.operation = operation
        return n

    link = tree.links.new
    uv = anchor.inputs[0].links[0].from_socket
    coords = uv
    masks = []
    size = node("Value", "Areola Size", -1100, -580).outputs[0]
    gloss = node("Value", "Nipple Gloss", -1100, -640).outputs[0]
    # Centres in the standard KK body atlas. Fade the displacement to zero outside each patch.
    for side, u, y in (("L", .20245, -320), ("R", .11080, -460)):
        delta = node("VectorMath", "Offset " + side, -1100, y, "SUBTRACT")
        link(uv, delta.inputs[0])
        delta.inputs[1].default_value = (u, .8453, 0)
        radius = node("VectorMath", "Radius " + side, -930, y, "LENGTH")
        link(delta.outputs[0], radius.inputs[0])
        mask = node("MapRange", "Falloff " + side, -760, y)
        mask.interpolation_type = "SMOOTHSTEP"
        link(radius.outputs["Value"], mask.inputs[0])
        mask.inputs[1].default_value, mask.inputs[2].default_value = .006, .023
        mask.inputs[3].default_value, mask.inputs[4].default_value = 1, 0
        masks.append(mask.outputs[0])
        amount = node("Math", "Size " + side, -590, y, "MULTIPLY")
        link(size, amount.inputs[0])
        link(mask.outputs[0], amount.inputs[1])
        shift = node("VectorMath", "Shift " + side, -420, y, "SCALE")
        link(delta.outputs[0], shift.inputs[0])
        link(amount.outputs[0], shift.inputs["Scale"])
        warp = node("VectorMath", "Warp " + side, -240, y, "ADD")
        link(coords, warp.inputs[0])
        link(shift.outputs[0], warp.inputs[1])
        coords = warp.outputs[0]
    area = node("Math", "Area", -760, -640, "ADD")
    for i, mask in enumerate(masks):
        link(mask, area.inputs[i])
    view = node("NewGeometry", "View", -940, -740)
    facing = node("VectorMath", "Facing", -760, -740, "DOT_PRODUCT")
    link(view.outputs["Normal"], facing.inputs[0])
    link(view.outputs["Incoming"], facing.inputs[1])
    shine = node("Math", "Highlight", -580, -740, "POWER")
    link(facing.outputs["Value"], shine.inputs[0])
    shine.inputs[1].default_value = 12
    factor = node("Math", "Local shine", -410, -740, "MULTIPLY")
    link(area.outputs[0], factor.inputs[0])
    link(shine.outputs[0], factor.inputs[1])
    for layer in layers:
        link(coords, layer.inputs[0])
        mix = node("MixRGB", "Shine " + layer.name, 280, layer.location.y - anchor.location.y, None)
        mix.blend_type = "ADD"
        link(factor.outputs[0], mix.inputs[0])
        link(gloss, mix.inputs[2])
        color = layer.outputs["Color"]
        for wire in list(color.links):
            link(mix.outputs[0], wire.to_socket)
        link(color, mix.inputs[1])


def apply_skin(rig):
    state, sliders = load(rig), rig.kkbp_sliders
    size, gloss = [(getattr(sliders, k) - original_extra(state, k)) / 100 for k in SKIN]
    for obj in character_meshes(rig):
        if "uv_nipple_and_shine" not in obj.data.uv_layers:
            continue
        for slot in obj.material_slots:
            mat = slot.material
            if not mat or "cf_m_body" not in mat.name or "Outline" in mat.name or not mat.node_tree:
                continue
            tree = mat.node_tree
            if "KKBP Areola Size" not in tree.nodes:
                if max(abs(size), abs(gloss)) < 1e-6:
                    continue
                layers = [tree.nodes.get(k) for k in ("_light.png", "_dark.png")]
                if not all(n and n.type == "TEX_IMAGE" and n.inputs[0].is_linked for n in layers):
                    continue
                if layers[0].inputs[0].links[0].from_socket != layers[1].inputs[0].links[0].from_socket:
                    continue
                if mat.users > 1:
                    slot.link = "OBJECT"
                    slot.material = mat.copy()
                    tree = slot.material.node_tree
                    layers = [tree.nodes[n.name] for n in layers]
                skin_nodes(tree, layers)
            tree.nodes["KKBP Areola Size"].outputs[0].default_value = -.45 * np.tanh(size)
            tree.nodes["KKBP Nipple Gloss"].outputs[0].default_value = .35 * np.tanh(gloss)


def on_skin(self, _context):
    if rig := changing(self):
        apply_skin(rig)


def on_iris(self, _context):
    if rig := changing(self):
        apply_iris(rig)


def on_physics(self, _context):
    if rig := changing(self):
        schedule(rig)


def slider(name, description, default=50.0, low=LOW, high=HIGH, update=on_change, **more):
    kind = bpy.props.FloatVectorProperty if "size" in more else bpy.props.FloatProperty
    return kind(name=name, description=description, default=default, min=low, max=high, soft_min=low, soft_max=high,
                precision=0, step=100, update=update, options=set(), **more)


def properties():
    result = {
        "vibrancy_on": bpy.props.BoolProperty(
            name="Vibrancy", default=True, update=on_change, options=set(),
            description="Off: the character without Vibrancy. The numbers are kept"),
        "vibrancy": slider("Vibrancy", "The vibrancy crest of LewdCrestX: 100 is the crest, 0 the character as it is, "
                                       "negative values do the opposite. It moves the parts that are ticked below",
                           0.0, -EASY, EASY, on_vibrancy),
        "fit_clothes": bpy.props.BoolProperty(
            name="Keep clothes outside the body", default=True, update=on_change, options=set(),
            description="Clothes keep the distance they had to the skin when a slider makes the body grow under them. "
                        "Off: exactly what the game does")}
    result["nipples"] = slider("Nipples", "Lowers them on the body and on the clothes over them, for a card that has them too "
                                          "marked: 100 is the card, 0 is smooth. The size of the bust does not change",
                               100.0, 0, 100)
    for key, label, _bones in VIBRANCY:
        result["follow_" + key] = bpy.props.BoolProperty(
            name=label, default=True, update=on_follow(key), options=set(),
            description=f"On: Vibrancy moves the {label.lower()}. Off: Vibrancy leaves it alone and it has its own value")
        result["own_" + key] = slider(label, f"{label} on its own, also with Vibrancy at 0. 100 is what the crest does. "
                                             "Moving it takes it off Vibrancy", 0.0, -EASY, EASY, on_part(key))
    for kind, names, count in (("face", FACE, FACE_COUNT), ("body", BODY, BODY_COUNT)):
        for index in range(count):
            result[f"{kind}_{index:02}"] = slider(names.get(index, "Kept from the card"),
                                                  "The same slider and numbers as in Koikatsu's maker",
                                                  high=200 if kind == "body" and index in NIPPLES else HIGH)
    for bone, _right, label, _axes, length in BONES:
        about = f"{bone}. Slider of the KKABMX mod: 100 is the character as it was imported"
        low = 0 if bone in NIPPLE_SCALES else LOW
        result["scale_" + bone] = slider(label, "The three axes together. " + about, 100.0, low=low)
        result["axes_" + bone] = slider(label, "One axis. " + about, (100.0,) * 3, low=low, size=3)
        result["length_" + bone] = slider(length or label, about, 100.0)
    for name, (label, value, about) in EXTRA.items():
        update = on_skin if name in SKIN else on_iris if name in IRIS else on_physics
        result[name] = slider(label, about, float(value), high=200 if name in SKIN else HIGH, update=update)
    return result


CharacterSliders = type("KKBP_CharacterSliders", (bpy.types.PropertyGroup,), {"__annotations__": properties()})


class enable_character_sliders(bpy.types.Operator):
    bl_idname = "kkbp.enable_character_sliders"
    bl_label = "Enable character sliders"
    bl_description = "Read the slider values of this character from its KKBP export"
    bl_options = {"REGISTER", "UNDO"}

    directory: bpy.props.StringProperty(subtype="DIR_PATH", options={"SKIP_SAVE"})
    filter_folder: bpy.props.BoolProperty(default=True, options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return rig_of(context) is not None

    def invoke(self, context, _event):
        folder = export_folder(rig_of(context))
        if folder is None:
            context.window_manager.fileselect_add(self)
            return {"RUNNING_MODAL"}
        self.directory = str(folder)
        return self.execute(context)

    def execute(self, context):
        rig = rig_of(context)
        folder = Path(bpy.path.abspath(self.directory)) if self.directory else export_folder(rig)
        try:
            if folder is None:
                raise ValueError("Choose the folder of this character in Export_PMX.")
            install(rig, folder)
        except (OSError, ValueError, KeyError, TypeError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class reset_character_sliders(bpy.types.Operator):
    bl_idname = "kkbp.reset_character_sliders"
    bl_label = "Back to the card"
    bl_description = "Put the sliders back on the values the character was imported with"
    bl_options = {"REGISTER", "UNDO"}

    part: bpy.props.StringProperty(default="ALL", options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        rig = rig_of(context)
        return rig is not None and bool(rig.get(REST))

    def execute(self, context):
        rig = rig_of(context)
        show_original(rig, self.part)
        apply(rig)
        apply_iris(rig)
        apply_skin(rig)
        fit(rig)
        return {"FINISHED"}


class SLIDERS_PT_panel(bpy.types.Panel):
    bl_label = "Edit character"
    bl_idname = "KKBP_PT_character_sliders"
    bl_category = "KKBP"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"

    def draw(self, context):
        layout = self.layout
        rig = rig_of(context)
        if rig is None:
            layout.label(text="Select a character", icon="ARMATURE_DATA")
            return
        if not rig.get(REST):
            if from_game(rig):
                layout.operator("kkbp.enable_character_sliders", icon="OPTIONS")
            else:
                layout.label(text="This one is not from Koikatsu", icon="INFO")
                layout.label(text="Use the KK Sliders add-on")
            return
        sliders = rig.kkbp_sliders
        row = layout.row()
        row.label(text=rig.get("name") or rig.name, icon="OUTLINER_OB_ARMATURE")
        row.operator("kkbp.reset_character_sliders", text="", icon="LOOP_BACK").part = "ALL"
        layout.prop(sliders, "fit_clothes")

        header, easy = layout.panel("kkbp_sliders_easy", default_closed=False)
        header.label(text="Easy")
        if easy:
            row = easy.row(align=True)
            row.scale_y = 1.5
            row.prop(sliders, "vibrancy_on", text="")
            cell = row.row(align=True)
            cell.active = sliders.vibrancy_on
            cell.prop(sliders, "vibrancy", slider=True)
            row.operator("kkbp.reset_character_sliders", text="", icon="LOOP_BACK").part = "VIBRANCY"
            column = easy.column(align=True)
            column.active = sliders.vibrancy_on
            for key, _label, _bones in VIBRANCY:
                row = column.row(align=True)
                row.prop(sliders, "follow_" + key, text="")
                row.prop(sliders, "own_" + key, slider=True)
            for title, (kind, groups) in GENERAL.items():
                header, group = easy.panel("kkbp_sliders_easy_" + title, default_closed=True)
                header.label(text=title)
                header.operator("kkbp.reset_character_sliders", text="", icon="LOOP_BACK", emboss=False).part = "Easy/" + title
                for name, rows in groups if group else ():
                    header, section = group.panel(f"kkbp_sliders_easy_{title}_{name}", default_closed=True)
                    header.label(text=name)
                    if section:
                        column = section.column(align=True)
                        for index, label in rows:
                            column.prop(sliders, f"{kind}_{index:02}", text=label, slider=True)

        header, advanced = layout.panel("kkbp_sliders_advanced", default_closed=True)
        header.label(text="Advanced")
        for title, sections in SECTIONS.items() if advanced else ():
            header, group = advanced.panel("kkbp_sliders_" + title, default_closed=True)
            header.label(text=title)
            header.operator("kkbp.reset_character_sliders", text="", icon="LOOP_BACK", emboss=False).part = title
            for name, items in sections if group else ():
                header, section = group.panel(f"kkbp_sliders_{title}_{name}", default_closed=True)
                header.label(text=name)
                header.operator("kkbp.reset_character_sliders", text="", icon="LOOP_BACK", emboss=False).part = f"{title}/{name}"
                if section:
                    # Older files can have a saved Easy reduction. Keep it accessible until reset.
                    if name == "Nipples" and sliders.nipples < 100:
                        section.prop(sliders, "nipples", text="Legacy reduction (100 = off)", slider=True)
                    self.draw_section(section, sliders, items)

        from . import studio_live
        if rig.get(studio_live.BAKED) and (rig.get(studio_live.STALE) or list(rig.get(FITTED) or []) != list(rig.get(APPLIED) or [])):
            layout.label(text="Physics are baked: bake them again", icon="INFO")

    @staticmethod
    def draw_section(layout, sliders, items):
        column = layout.column(align=True)
        for kind, item in items:
            if kind != "bone":
                column.prop(sliders, item if kind == "extra" else f"{kind}_{item:02}", slider=True)
                continue
            _bone, _right, label, axes, length = BONES[BONE[item]]
            block = layout.column(align=True)
            if len(axes.replace("L", "")) == 3:
                block.prop(sliders, "scale_" + item, slider=True)
                row = block.row(align=True)
                for index, axis in enumerate("XYZ"):
                    row.prop(sliders, "axes_" + item, index=index, text=axis, slider=True)
            else:
                for index, axis in enumerate("XYZ"):
                    if axis in axes:
                        block.prop(sliders, "axes_" + item, index=index, text=f"{label} {axis}", slider=True)
            if "L" in axes:
                block.prop(sliders, "length_" + item, slider=True)


CLASSES = (CharacterSliders, enable_character_sliders, reset_character_sliders, SLIDERS_PT_panel)
HANDLERS = (("undo_post", after_undo), ("redo_post", after_undo), ("save_pre", before_save), ("load_post", after_load))


def register_props():
    bpy.types.Object.kkbp_sliders = bpy.props.PointerProperty(type=CharacterSliders)
    for name, function in HANDLERS:
        handlers = getattr(bpy.app.handlers, name)
        if function not in handlers:
            handlers.append(function)
    # When the add-on is loaded again with a file open. While Blender starts there are no objects yet.
    if not bpy.app.background:
        bpy.app.timers.register(adopt_all, first_interval=0.5)


def unregister_props():
    for name, function in HANDLERS:
        handlers = getattr(bpy.app.handlers, name)
        if function in handlers:
            handlers.remove(function)
    for function in (fit_later, adopt_all):
        if bpy.app.timers.is_registered(function):
            bpy.app.timers.unregister(function)
    forget()
    del bpy.types.Object.kkbp_sliders
