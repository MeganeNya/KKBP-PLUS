"""The joint corrections of Koikatsu, as data and as maths: what CharaStudio's ExpressionBone does every frame to
the elbows, knees, shoulders, hips, wrists and twist bones, read from the pose of the limbs.

Taken from KKBP 2026.12.21 (https://github.com/kkbp-dev/kkbp, importer/kkbp/profiles: gamemath.py, corrections.py
and kk.py), Copyright (c) 2024 KKBP developers, MIT License (LICENSE.md). Its authors checked the rules against
801 poses recorded in the game. Here the three files are one, with only the Koikatsu rules.

The space is Unity's (left-handed, Y up), quaternions are (x, y, z, w), angles are degrees and the position of a
bone is in the unscaled units of its parent. An input is a component of the rotation of a bone ("euler"), where a
point is seen from another bone ("point") or something of the rest pose; outputs are applied in order.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping

Vec = tuple[float, float, float]
Quat = tuple[float, float, float, float]

IDENTITY: Quat = (0.0, 0.0, 0.0, 1.0)
_AXES = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}
# The games' RotationOrder names give the order of the product: "zyx" is Rz * Ry * Rx.
ORDERS = ("xyz", "xzy", "yxz", "yzx", "zxy", "zyx")
# Unity's own Euler angles (Quaternion.Euler, eulerAngles) are Ry * Rx * Rz.
UNITY = "yxz"


def add(a: Vec, b: Vec) -> Vec:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def sub(a: Vec, b: Vec) -> Vec:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def mul(a: Vec, b: Vec) -> Vec:
    return (a[0] * b[0], a[1] * b[1], a[2] * b[2])


def div(a: Vec, b: Vec) -> Vec:
    return (a[0] / b[0], a[1] / b[1], a[2] / b[2])


def qmul(a: Quat, b: Quat) -> Quat:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz)


def qinv(q: Quat) -> Quat:
    return (-q[0], -q[1], -q[2], q[3])


def qnorm(q: Quat) -> Quat:
    n = math.sqrt(sum(c * c for c in q)) or 1.0
    return (q[0] / n, q[1] / n, q[2] / n, q[3] / n)


def rotate(q: Quat, v: Vec) -> Vec:
    x, y, z, w = q
    # v + 2w(q x v) + 2 q x (q x v)
    cx, cy, cz = y * v[2] - z * v[1], z * v[0] - x * v[2], x * v[1] - y * v[0]
    dx, dy, dz = y * cz - z * cy, z * cx - x * cz, x * cy - y * cx
    return (v[0] + 2 * (w * cx + dx), v[1] + 2 * (w * cy + dy), v[2] + 2 * (w * cz + dz))


def axis_angle(axis: str, degrees: float) -> Quat:
    h = math.radians(degrees) / 2
    s = math.sin(h)
    a = _AXES[axis]
    return (a[0] * s, a[1] * s, a[2] * s, math.cos(h))


def from_euler(order: str, e: Vec) -> Quat:
    """`ConvertRotation.ConvertDegreeToQuaternion`: the product of the three axis turns in `order`."""
    q = IDENTITY
    for axis in order:
        q = qmul(q, axis_angle(axis, e["xyz".index(axis)]))
    return q


def matrix(q: Quat) -> tuple[Vec, Vec, Vec]:
    """Rows of the rotation matrix, as Unity's Matrix4x4.TRS gives them (m[row][column])."""
    x, y, z, w = qnorm(q)
    return ((1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
            (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
            (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)))


def to_euler(order: str, q: Quat) -> Vec:
    """`ConvertRotation.ConvertDegreeFromQuaternion`, with its own branch at the pole."""
    m = matrix(q)

    def clamp(v):
        return max(-1.0, min(1.0, v))

    if order == "yzx":
        n = m[1][0]
        z = math.asin(clamp(n))
        if n > 0.9999:
            x, y = 0.0, math.atan2(m[0][2], m[2][2])
        else:
            x, y = math.atan2(-m[1][2], m[1][1]), math.atan2(-m[2][0], m[0][0])
    elif order == "zxy":
        n = m[2][1]
        x = math.asin(clamp(n))
        if n > 0.9999:
            y, z = 0.0, math.atan2(m[1][0], m[0][0])
        else:
            y, z = math.atan2(-m[2][0], m[2][2]), math.atan2(-m[0][1], m[1][1])
    elif order == "zyx":
        n = -m[2][0]
        y = math.asin(clamp(n))
        if n > 0.9999:
            x, z = 0.0, math.atan2(-m[0][1], m[1][1])
        else:
            x, z = math.atan2(m[2][1], m[2][2]), math.atan2(m[1][0], m[0][0])
    elif order == "yxz":
        n = -m[1][2]
        x = math.asin(clamp(n))
        if n > 0.9999:
            z, y = 0.0, math.atan2(-m[2][0], m[0][0])
        else:
            y, z = math.atan2(m[0][2], m[2][2]), math.atan2(m[1][0], m[1][1])
    else:
        raise ValueError(f"Euler order {order!r} isn't one the corrections use")
    return (math.degrees(x), math.degrees(y), math.degrees(z))


# --- Euler angles from a quaternion, as the game works them out -------------------------------

def _element(row, col):
    """Rotation matrix element m[row][col] of the game's quaternion, written with the Blender
    quaternion components w, x, y, z of a glTF-space frame: the game's y and z are their negatives."""
    # in the game's components: products of two, as in gamemath.matrix
    table = {
        (0, 0): "1-2*(y*y+z*z)", (0, 1): "2*(z*w-x*y)", (0, 2): "-2*(x*z+y*w)",
        (1, 0): "-2*(x*y+z*w)", (1, 1): "1-2*(x*x+z*z)", (1, 2): "2*(y*z-x*w)",
        (2, 0): "2*(y*w-x*z)", (2, 1): "2*(y*z+x*w)", (2, 2): "1-2*(x*x+y*y)",
    }
    return table[(row, col)]


def _neg(e):
    return f"-({e})"


def euler_expression(order: str, axis: int) -> str:
    """A simple driver expression for one Euler angle, in degrees, as `ConvertRotation` gives it
    (gamemath.to_euler), from variables w, x, y, z."""
    m = _element
    clamp = "asin(max(-1,min(1,{})))"
    if order == "yzx":
        n = m(1, 0)
        main = {0: f"atan2({_neg(m(1, 2))},{m(1, 1)})", 1: f"atan2({_neg(m(2, 0))},{m(0, 0)})", 2: clamp.format(n)}
        pole = {0: "0", 1: f"atan2({m(0, 2)},{m(2, 2)})", 2: clamp.format(n)}
    elif order == "zxy":
        n = m(2, 1)
        main = {0: clamp.format(n), 1: f"atan2({_neg(m(2, 0))},{m(2, 2)})", 2: f"atan2({_neg(m(0, 1))},{m(1, 1)})"}
        pole = {0: clamp.format(n), 1: "0", 2: f"atan2({m(1, 0)},{m(0, 0)})"}
    elif order == "zyx":
        n = _neg(m(2, 0))
        main = {0: f"atan2({m(2, 1)},{m(2, 2)})", 1: clamp.format(n), 2: f"atan2({m(1, 0)},{m(0, 0)})"}
        pole = {0: "0", 1: clamp.format(n), 2: f"atan2({_neg(m(0, 1))},{m(1, 1)})"}
    elif order == "yxz":
        n = _neg(m(1, 2))
        main = {0: clamp.format(n), 1: f"atan2({m(0, 2)},{m(2, 2)})", 2: f"atan2({m(1, 0)},{m(1, 1)})"}
        pole = {0: clamp.format(n), 1: f"atan2({_neg(m(2, 0))},{m(0, 0)})", 2: "0"}
    else:
        raise ValueError(order)
    if main[axis] == pole[axis]:
        return f"degrees({main[axis]})"
    return f"degrees({pole[axis]} if {n}>0.9999 else {main[axis]})"


# ---------------------------------------------------------------- rules

FUNCTIONS = MappingProxyType({
    "sin": math.sin, "cos": math.cos, "tan": math.tan, "atan2": math.atan2, "radians": math.radians,
    "degrees": math.degrees, "abs": abs, "min": min, "max": max,
})
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_KEYWORDS = frozenset(("if", "else", "and", "or", "not"))


class CorrectionError(Exception):
    """A profile's CORRECTIONS is wrong."""


@dataclass(frozen=True)
class Input:
    kind: str  # euler, point, rest_position or rest_scale
    bone: str
    axis: int
    order: str | None = None  # euler
    offset: Vec | None = None  # point
    frame: tuple | None = None  # point


@dataclass(frozen=True)
class Output:
    kind: str  # position, rotation or scale
    bone: str
    formulas: Mapping[int, str]  # axis -> formula
    order: str | None = None  # rotation


@dataclass(frozen=True)
class Corrections:
    inputs: Mapping[str, Input]
    values: Mapping[str, str]
    outputs: tuple[Output, ...]

    def names(self, formula: str) -> tuple[str, ...]:
        """The inputs and values a formula uses, in the order they first appear."""
        found = []
        for name in _NAME.findall(formula):
            if name not in FUNCTIONS and name not in _KEYWORDS and name not in found:
                found.append(name)
        return tuple(found)

    def bones(self) -> set[str]:
        """Every bone the rules name."""
        found = {o.bone for o in self.outputs}
        for i in self.inputs.values():
            found.add(i.bone)
            if i.frame is not None:
                found.update(b for b in i.frame[1:] if isinstance(b, str))
        return found

    def without(self, missing) -> "Corrections":
        """The rules that can still run on a skeleton that lacks the `missing` bones: an output goes
        if its bone or anything a formula of it reads is missing."""
        missing = set(missing)
        bad = {name for name, i in self.inputs.items()
               if i.bone in missing or (i.frame and any(b in missing for b in i.frame[1:] if isinstance(b, str)))}
        changed = True
        while changed:
            changed = False
            for name, formula in self.values.items():
                if name not in bad and any(n in bad for n in self.names(formula)):
                    bad.add(name)
                    changed = True
        outputs = tuple(o for o in self.outputs if o.bone not in missing
                        and not any(n in bad for f in o.formulas.values() for n in self.names(f)))
        used = set()
        todo = [n for o in outputs for f in o.formulas.values() for n in self.names(f)]
        while todo:
            n = todo.pop()
            if n not in used:
                used.add(n)
                todo.extend(self.names(self.values[n]) if n in self.values else ())
        return Corrections(inputs=MappingProxyType({k: v for k, v in self.inputs.items() if k in used}),
                           values=MappingProxyType({k: v for k, v in self.values.items() if k in used}),
                           outputs=outputs)


def axis_index(game, where, axis):
    if axis not in "xyz" or len(axis) != 1:
        raise CorrectionError(f"profile {game}: CORRECTIONS {where} has no axis {axis!r}")
    return "xyz".index(axis)


def parse(game: str, data) -> Corrections:
    """A profile module's CORRECTIONS as checked, read-only rules."""
    try:
        inputs = {}
        for name, spec in data["inputs"].items():
            kind = spec[0]
            if kind == "euler":
                _, bone, order, axis = spec
                if order not in ORDERS:
                    raise CorrectionError(f"profile {game}: CORRECTIONS input {name} has unknown order {order!r}")
                inputs[name] = Input(kind, bone, axis_index(game, name, axis), order=order)
            elif kind == "point":
                _, bone, offset, frame, axis = spec
                if frame[0] not in ("under", "bone", "at"):
                    raise CorrectionError(f"profile {game}: CORRECTIONS input {name} has unknown frame {frame[0]!r}")
                inputs[name] = Input(kind, bone, axis_index(game, name, axis),
                                     offset=tuple(float(c) for c in offset) if offset else None,
                                     frame=tuple(tuple(float(c) for c in p) if isinstance(p, (tuple, list)) else p
                                                 for p in frame))
            elif kind in ("rest_position", "rest_scale"):
                _, bone, axis = spec
                inputs[name] = Input(kind, bone, axis_index(game, name, axis))
            else:
                raise CorrectionError(f"profile {game}: CORRECTIONS input {name} has unknown kind {kind!r}")
        values = dict(data["values"])
        outputs = []
        for spec in data["outputs"]:
            kind, bone = spec[0], spec[1]
            if kind == "rotation":
                order, formulas = spec[2], spec[3]
                if order not in ORDERS:
                    raise CorrectionError(f"profile {game}: CORRECTIONS output {bone} has unknown order {order!r}")
            elif kind in ("position", "scale"):
                order, formulas = None, spec[2]
            else:
                raise CorrectionError(f"profile {game}: CORRECTIONS output {bone} has unknown kind {kind!r}")
            outputs.append(Output(kind, bone, MappingProxyType({axis_index(game, bone, a): f for a, f in formulas.items()}),
                                  order=order))
        rules = Corrections(MappingProxyType(inputs), MappingProxyType(values), tuple(outputs))
    except (KeyError, TypeError, ValueError, IndexError) as ex:
        raise CorrectionError(f"profile {game}: CORRECTIONS is malformed ({ex})") from None
    overlap = set(inputs) & set(values)
    if overlap:
        raise CorrectionError(f"profile {game}: CORRECTIONS names {sorted(overlap)} are both inputs and values")
    for where, formula in [*values.items(), *((o.bone, f) for o in outputs for f in o.formulas.values())]:
        try:
            compile(formula, "<formula>", "eval")
        except SyntaxError as ex:
            raise CorrectionError(f"profile {game}: CORRECTIONS formula for {where} doesn't parse ({ex.msg})") from None
        unknown = [n for n in rules.names(formula) if n not in inputs and n not in values]
        if unknown:
            raise CorrectionError(f"profile {game}: CORRECTIONS formula for {where} uses unknown {', '.join(unknown)}")
    return rules


# --- evaluation -------------------------------------------------------------------------

@dataclass
class Bone:
    parent: str | None
    position: Vec
    rotation: Quat
    scale: Vec = (1.0, 1.0, 1.0)


@dataclass
class Pose:
    """Bones by name with their local transforms, in the game's space and units."""

    bones: dict[str, Bone] = field(default_factory=dict)

    def copy(self) -> "Pose":
        return Pose({n: Bone(b.parent, b.position, b.rotation, b.scale) for n, b in self.bones.items()})

    def _chain(self, name):
        chain = []
        while name is not None and name in self.bones:
            chain.append(self.bones[name])
            name = self.bones[name].parent
        return chain

    def to_world(self, name: str, point: Vec) -> Vec:
        """Transform.TransformPoint: a point in the bone's own space, in the root's."""
        for b in self._chain(name):
            point = add(rotate(b.rotation, mul(point, b.scale)), b.position)
        return point

    def to_local(self, name: str, point: Vec) -> Vec:
        """Transform.InverseTransformPoint."""
        for b in reversed(self._chain(name)):
            point = div(rotate(qinv(b.rotation), sub(point, b.position)), b.scale)
        return point

    def world_rotation(self, name: str) -> Quat:
        q = IDENTITY
        for b in self._chain(name):
            q = qmul(b.rotation, q)
        return q


def read(rules: Corrections, pose: Pose, i: Input, rest: Pose | None = None) -> float:
    """One input, as the game reads it from the pose."""
    if i.kind == "euler":
        return to_euler(i.order, pose.bones[i.bone].rotation)[i.axis]
    if i.kind == "rest_position":
        return (rest or pose).bones[i.bone].position[i.axis]
    if i.kind == "rest_scale":
        return (rest or pose).bones[i.bone].scale[i.axis]
    point = pose.to_world(i.bone, (0.0, 0.0, 0.0))
    if i.offset:
        point = add(point, rotate(pose.world_rotation(i.bone), i.offset))
    kind = i.frame[0]
    if kind == "bone":
        return pose.to_local(i.frame[1], point)[i.axis]
    if kind == "under":
        return sub(pose.to_local(i.frame[1], point), i.frame[2])[i.axis]
    origin = pose.to_world(i.frame[1], (0.0, 0.0, 0.0))
    return rotate(qinv(pose.world_rotation(i.frame[2])), sub(point, origin))[i.axis]


class _Names(dict):
    """Formula names, worked out when a formula first asks for them."""

    def __init__(self, rules, pose, rest, given=None):
        super().__init__(FUNCTIONS)
        self.rules, self.pose, self.rest = rules, pose, rest
        self.update(given or {})

    def __missing__(self, name):
        if name in self.rules.inputs:
            value = read(self.rules, self.pose, self.rules.inputs[name], self.rest)
        else:
            value = eval(self.rules.values[name], {"__builtins__": {}}, self)  # noqa: S307 (profile data)
        self[name] = value
        return value


def formula_values(rules: Corrections, pose: Pose, names, rest: Pose | None = None) -> dict[str, float]:
    """The values of inputs or values by name, read from `pose` as it stands."""
    env = _Names(rules, pose, rest)
    return {n: env[n] for n in names}


def evaluate(rules: Corrections, pose: Pose, rest: Pose | None = None, given=None) -> Pose:
    """`pose` after one run of the game's corrections. `rest` is where the rest_ inputs are read;
    `given` sets inputs by name instead of reading them."""
    pose = pose.copy()
    for o in rules.outputs:
        env = _Names(rules, pose, rest, given)  # afresh: an earlier output may be a later one's input
        new = {axis: float(eval(f, {"__builtins__": {}}, env)) for axis, f in o.formulas.items()}  # noqa: S307
        bone = pose.bones[o.bone]
        if o.kind == "rotation":
            e = list(to_euler(o.order, bone.rotation))
            for axis, v in new.items():
                e[axis] = v
            bone.rotation = from_euler(o.order, tuple(e))
        else:
            v = list(bone.position if o.kind == "position" else bone.scale)
            for axis, value in new.items():
                v[axis] = value
            if o.kind == "position":
                bone.position = tuple(v)
            else:
                bone.scale = tuple(v)
    return pose


# ---------------------------------------------------------------- Koikatsu

def _corrections():
    """Studio's `ExpressionBone.LateUpdate` (the notes at the top say how to read this, and
    docs/design/joint-corrections.md of that repository where it comes from). `m` is 1 on the left and -1 on the right,
    for the signs the game mirrors. Bones are named exactly: no Bone Role or Group marks them."""
    inputs = {
        "height": ("rest_scale", "cf_n_height", "y"),
        **{f"spine_{a}": ("euler", "cf_j_spine03", "zyx", a) for a in "xyz"},
        "head_x": ("euler", "cf_j_head", "zyx", "x"),
        "head_z": ("euler", "cf_j_head", "zyx", "z"),
    }
    values, outputs = {}, []
    for s, m in (("L", "1"), ("R", "(-1)")):
        sign = 1.0 if s == "L" else -1.0
        elbow_frame = ("under", f"cf_j_shoulder_{s}", (0.0, 0.3, 0.0))
        knee_frame = ("under", "cf_j_waist02", (-0.083 * sign, 0.4, -0.008))
        inputs.update({
            f"arm_x_{s}": ("euler", f"cf_j_arm00_{s}", "zyx", "x"),
            f"elbow_{s}": ("euler", f"cf_j_forearm01_{s}", "zxy", "y"),
            f"hand_x_{s}": ("euler", f"cf_j_hand_{s}", "zyx", "x"),
            f"thigh_y_{s}": ("euler", f"cf_j_thigh00_{s}", "zyx", "y"),
            f"knee_{s}": ("euler", f"cf_j_leg01_{s}", "zyx", "x"),
            f"ankle_y_{s}": ("euler", f"cf_j_leg03_{s}", "zyx", "y"),
            # the elbow, seen from a point above the shoulder
            f"elbow_py_{s}": ("point", f"cf_j_forearm01_{s}", None, elbow_frame, "y"),
            f"elbow_pz_{s}": ("point", f"cf_j_forearm01_{s}", None, elbow_frame, "z"),
            f"arm_px_{s}": ("rest_position", f"cf_j_arm00_{s}", "x"),
            # the middle finger, seen from the wrist with the forearm's rotation
            f"finger_y_{s}": ("point", f"cf_j_middle01_{s}", None, ("at", f"cf_j_hand_{s}", f"cf_j_forearm01_{s}"), "y"),
            # a point on the back of the hand, seen from the forearm
            **{f"back_{a}_{s}": ("point", f"cf_j_hand_{s}", (-0.01 * sign, 0.01, 0.0), ("bone", f"cf_j_forearm01_{s}"), a)
               for a in "yz"},
            # the knee, seen from the hip with the waist's rotation, and from a point above the hip
            f"knee_up_{s}": ("point", f"cf_j_leg01_{s}", None, ("at", f"cf_j_thigh00_{s}", "cf_j_waist02"), "y"),
            **{f"knee_p{a}_{s}": ("point", f"cf_j_leg01_{s}", None, knee_frame, a) for a in "xyz"},
        })
        values.update({
            f"sd_{s}": f"max(0, 0.3 - abs(elbow_py_{s}))",
            f"wf_{s}": f"radians(max(0, finger_y_{s}) * 100)",
            f"vx_{s}": f"knee_px_{s} * -10",
            f"vz_{s}": f"knee_pz_{s} * -10",
            f"k_{s}": f"8.849 + knee_py_{s} * 10",
            f"n_{s}": f"max(0, knee_up_{s} / height * 10)",
        })
        outputs += [
            ("position", f"cf_d_shoulder02_{s}", {
                "x": f"arm_px_{s} - {m} * (sd_{s} + abs(elbow_pz_{s})) * 0.03",
                "y": f"sd_{s} * 0.2",
                "z": f"elbow_pz_{s} * -0.06"}),
            ("rotation", f"cf_d_shoulder02_{s}", "yzx", {"y": f"{m} * elbow_pz_{s} * 50", "z": f"{m} * sd_{s} * -250"}),
            ("rotation", f"cf_d_arm01_{s}", "zyx", {"x": f"arm_x_{s} * -0.6"}),
            ("rotation", f"cf_d_arm02_{s}", "zyx", {"x": f"arm_x_{s} * -0.5"}),
            ("rotation", f"cf_d_arm03_{s}", "zyx", {"x": f"arm_x_{s} * -0.125"}),
            ("rotation", f"cf_s_elbo_{s}", "zxy", {"y": f"elbow_{s} * -0.5"}),
            ("position", f"cf_s_elbo_{s}", {
                "x": f"sin(elbow_{s} * 0.015) * 0.022",
                "z": f"-0.025 + {m} * sin((elbow_{s} - 1) * 0.006) * 0.018"}),
            ("rotation", f"cf_s_elboback_{s}", "zxy", {"y": f"elbow_{s} * -0.5"}),
            ("position", f"cf_s_elboback_{s}", {
                "x": f"tan(elbow_{s} * 0.0039) * -1.2",
                "z": f"0.03 + {m} * (sin(elbow_{s} * 0.009) * 0.76 - tan(elbow_{s} * 0.0022) * 1.6)"}),
            ("position", f"cf_d_hand_{s}", {"x": f"{m} * (sin(wf_{s}) * 1.5 - 0.025)", "y": f"sin(wf_{s}) * 1.5"}),
            ("rotation", f"cf_d_wrist_{s}", "yxz", {"x": f"degrees(atan2(back_z_{s}, back_y_{s}))"}),
            ("rotation", f"cf_d_forearm02_{s}", "zyx", {"x": f"hand_x_{s} * 0.45"}),
            ("position", f"cf_s_leg_{s}", {
                "x": f"({m} + vx_{s} * 0.2 + {m} * (abs(vz_{s} * 1.1) - k_{s}) * 0.06) * -0.1",
                "y": f"(1 + k_{s} * 0.4 + {m} * vx_{s} * 0.2 + n_{s} * 0.6) * 0.1",
                "z": f"(vz_{s} * -0.2 + {m} * vx_{s} * 0.05 - n_{s} * 0.4) * 0.1"}),
            ("rotation", f"cf_s_leg_{s}", "zyx", {
                "x": f"vz_{s} * 6 - {m} * vx_{s} * 2 - n_{s} * 5",
                "y": f"vx_{s} * -12 - {m} * vz_{s} * 3",
                "z": f"-vx_{s}"}),
            ("scale", f"cf_s_leg_{s}", {
                "x": f"1 + abs(vz_{s}) * 0.2",
                "y": f"1 + n_{s} * 0.4",
                "z": f"1 + abs(vz_{s}) * 0.3 + n_{s} * 0.3"}),
            ("position", f"cf_d_siri_{s}", {
                "x": f"({m} * -0.7 + vx_{s} * 0.01 - {m} * (abs(vx_{s}) * 0.02 + abs(vz_{s}) * 0.005)) * 0.1",
                "y": f"(k_{s} * 0.01 + abs(vz_{s}) * 0.02 + {m} * vx_{s} * 0.04) * 0.1",
                "z": f"(k_{s} * -0.03 - (vz_{s} - n_{s} * 3) * 0.03 - abs(vx_{s}) * 0.02) * 0.1"}),
            ("scale", f"cf_d_siri_{s}", {"x": f"1 + abs(vz_{s}) * 0.02", "y": f"1 + n_{s} * 0.01"}),
            ("rotation", f"cf_d_thigh01_{s}", "zyx", {"y": f"thigh_y_{s} * -0.75"}),
            ("rotation", f"cf_d_thigh02_{s}", "zyx", {"y": f"thigh_y_{s} * -0.5"}),
            ("rotation", f"cf_d_thigh03_{s}", "zyx", {"y": f"thigh_y_{s} * -0.25"}),
            ("rotation", f"cf_s_kneeB_{s}", "zyx", {"x": f"knee_{s} * -0.5", "z": f"{m} * knee_{s} * 0.1"}),
            ("position", f"cf_s_kneeB_{s}", {
                "y": f"(knee_{s} * -0.048 + sin(knee_{s} * 0.01) * 1.1) * 0.1",
                "z": f"(-0.6 - sin(knee_{s} * 0.0115) * 4 + tan(knee_{s} * 0.0032) * 5) * 0.1"}),
            ("rotation", f"cf_d_kneeF_{s}", "zyx", {"x": f"knee_{s} * -0.5"}),
            ("position", f"cf_d_kneeF_{s}", {
                "y": f"(sin(knee_{s} * 0.012) * 1.8 - tan(knee_{s} * 0.00335) * 4.5) * 0.1",
                "z": f"(0.4 + knee_{s} * 0.0125 - tan(knee_{s} * 0.0032) * 4.5) * 0.1"}),
            ("rotation", f"cf_d_leg02_{s}", "zyx", {"y": f"ankle_y_{s} * 0.5"}),
        ]
    outputs += [
        ("rotation", "cf_d_bust00", "zyx", {a: f"spine_{a} * -0.35" for a in "xyz"}),
        ("position", "cf_d_bust00", {"y": "(spine_x * 0.003 - 0.081) * 0.1", "z": "spine_x * 0.0004"}),
        ("position", "a_n_neck", {"x": "head_z * 0.0002", "z": "(-0.08 - head_x * 0.002) * 0.1"}),
    ]
    return {"inputs": inputs, "values": values, "outputs": outputs}


RULES = parse("KK", _corrections())
