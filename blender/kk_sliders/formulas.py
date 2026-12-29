"""What each slider does to the bones of the game.

A slider of the character maker does not sculpt anything: it moves, turns and scales a few bones, following tables and
formulas of the game, which game.py takes from the user's own. Here the bones are solved with the values of the panel.
"""

import numpy as np

from . import game, rules
from .table import BODY_COUNT, BONES, FACE_COUNT

HEIGHT = "cf_n_height"
AXES = np.array(((-1, 0, 0), (0, 0, -1), (0, 1, 0)), float)      # Unity to Blender
SWAP = np.array((0, 2, 1))                                       # the same for a scale
SMALL = 0.02                          # smallest scale of a bone: at zero the shape could not be worked back
HELD = {24, 26, 45, 47, 49, 94, 97}   # bust and thigh turns that the SliderUnlocker mod keeps between 0 and 100

# The "vibrancy" crest of the LewdCrestX mod: what it multiplies the scale of each bone by. 100 is the crest.
VIBRANCY = (
    ("bust", "Bust", {"cf_d_bust01_": 1.25}),
    ("butt", "Butt", {"cf_s_siri_": 1.25}),
    ("waist", "Waist", {"cf_s_waist01": 0.9}),
    ("hips", "Hips", {"cf_s_waist02": 1.15}),
    ("thighs", "Thighs", {"cf_s_thigh01_": 1.15, "cf_s_thigh02_": 1.15, "cf_s_thigh03_": 1.15}),
    ("height", "Height", {HEIGHT: 1.08}),
)
# The values of a character: Vibrancy of each part, face, body, and X, Y, Z and length of each bone.
PARTS = len(VIBRANCY)
SHAPES = PARTS + FACE_COUNT + BODY_COUNT
COUNT = SHAPES + 4 * len(BONES)
START = [0.0] * PARTS + [0.5] * (FACE_COUNT + BODY_COUNT) + [1.0] * (4 * len(BONES))

_data = {}


def data():
    if not _data:
        _data.update(rules.ready(game.read(game.FORMULAS)))
        _data["average"] = solve([0.5] * FACE_COUNT, [0.5] * BODY_COUNT)
    return _data


def key_value(keys, rate, angle):
    """The game's own interpolation; past the ends it goes on in a straight line, like the SliderUnlocker mod."""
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
            result[source][channel] = key_value(keys, min(max(value, 0), 1) if turns and source in held else value, turns)
    return result


def solve(face, body):
    """Bone -> channels: 0-2 position, 3-5 rotation in degrees, 6-8 scale, in Unity's axes."""
    channels = sources(_data["body"], body, _data["sources"][0], HELD)
    bones = rules.body_bones(_data, channels, [[0.0] * 9] * _data["corrections"], 0)
    neck = [bones["cf_s_head"][channel] for channel in (6, 7, 8)]          # the head undoes its scale
    return {**bones, **rules.face_bones(_data, sources(_data["face"], face, _data["sources"][1]), 0, *neck)}


def euler(x, y, z):
    """Quaternion.Euler as a matrix: Unity turns around Z, then X, then Y."""
    (cx, cy, cz), (sx, sy, sz) = np.cos(np.radians((x, y, z))), np.sin(np.radians((x, y, z)))
    return (np.array(((cy, 0, sy), (0, 1, 0), (-sy, 0, cy))) @ np.array(((1, 0, 0), (0, cx, -sx), (0, sx, cx)))
            @ np.array(((cz, -sz, 0), (sz, cz, 0), (0, 0, 1))))


def changed(local, old, new):
    """A local matrix with the difference between two results of the formulas: the same values give the same matrix."""
    size = np.maximum(np.linalg.norm(local[:3, :3], axis=0), 1e-9)
    position, rotation, scale = AXES.T @ local[:3, 3], AXES.T @ (local[:3, :3] / size) @ AXES, size[SWAP]
    for channel in range(3):
        if channel in new:
            position[channel] += new[channel] - old[channel]
    if 3 in new or 4 in new or 5 in new:
        turn = [euler(*(values.get(channel, 0.0) for channel in (3, 4, 5))) for values in (old, new)]
        rotation = turn[1] @ turn[0].T @ rotation
    for channel in range(6, 9):
        if channel in new and new[channel] != old[channel]:
            after = max(new[channel], SMALL)
            scale[channel - 6] = scale[channel - 6] * after / old[channel] if abs(old[channel]) > 1e-4 else after
    result = np.eye(4)
    result[:3, 3] = AXES @ position
    result[:3, :3] = AXES @ rotation @ AXES.T * scale[SWAP]
    return result


def factors(values):
    """Vibrancy and the bones of KKABMX: bone (or its name without the side) -> factor, and bone -> (X, Y, Z factor in
    Unity's axes, factor of its position). Only what is not at 100."""
    crest = {}
    for (_key, _label, bones), part in zip(VIBRANCY, values):
        for bone, most in bones.items():
            crest[bone] = max(1 + (most - 1) * part / 100, 0.05)
    table, own = np.array(values[SHAPES:COUNT], float).reshape(-1, 4), {}
    for index in np.flatnonzero(np.abs(table - 1).max(1) > 1e-9):
        for bone in BONES[index][:2]:
            if bone:
                own[bone] = np.maximum(table[index, :3], SMALL), table[index, 3]
    return crest, own


class Shape:
    """The fitted bones for a set of values: `moves`, what each one does to its flesh, and `height`, the scale of the
    whole character along the axes of the rig."""

    def __init__(self, state, values):
        before = data()["average"]
        body = values[PARTS + FACE_COUNT:SHAPES]
        # The universal skeleton has no bnip bones. Use the measured surface instead.
        self.detail = tuple(2 * value - 1 for value in body[11:14])
        body[11:14] = [0.5] * 3
        after = solve(values[PARTS:PARTS + FACE_COUNT], body)
        crest, own = factors(values)
        one = (np.ones(3), 1.0)

        def factor(name):
            size, length = own.get(name, one)
            return size * (crest.get(name) or crest.get(name[:-1], 1.0)), length

        self.height = (factor(HEIGHT)[0] * max(after[HEIGHT][6], SMALL) / before[HEIGHT][6])[SWAP]
        self.moves, worlds = {}, {}
        for index, (name, parent, local) in enumerate(zip(state["names"], state["parents"], state["locals"])):
            old, new = before.get(name), after.get(name)
            size, length = factor(name)
            grows = np.abs(size - 1).max() > 1e-9 or abs(length - 1) > 1e-9
            moves = new is not None and any(abs(new[channel] - old[channel]) > 1e-9 for channel in new)
            if moves:
                local = changed(local, old, new)
            if grows:
                local = local.copy()
                local[:3, :3] *= size[SWAP]
                local[:3, 3] *= length
            if not moves and not grows and parent not in worlds:
                continue
            above = worlds[parent] if parent in worlds else state["worlds"][parent] if parent >= 0 else np.eye(4)
            worlds[index] = above @ local
            self.moves[name] = worlds[index] @ state["inverse"][index]
