"""CharaStudio's own joint corrections on the rig of a KKBP character.

KKBP moves the elbows, knees, shoulders and hips with hand-made copies of rotation and straight-line drivers.
CharaStudio does it with exact rules (joint_rules.py). install() silences KKBP's and builds the game's with
hidden helper bones and drivers; remove() takes them away and gives KKBP's back.

The construction (_Plan and what follows it) comes from KKBP 2026.12.21, importer/kkbp/joint_corrections.py
(https://github.com/kkbp-dev/kkbp), Copyright (c) 2024 KKBP developers, MIT License (LICENSE.md). What is new here
is how the bones are found: that importer reads them from its own export format, and this one from the
KK_EditBoneInfo.json that the character sliders already keep in the rig, with the sliders' current values.

- `JC-F <bone>`, a child of the bone, rests on the game's own axes for it.
- `JC-I <bone>` sits on the parent's `JC-F` and copies the rotation of the bone's: its local rotation is the game's.
- `JC-M <bone>` is the joint where the game has it, turned as the rig turns it: Rigify needs KKBP's rig to have
  the hip, the knee and the elbow some millimetres away, and the rules measure from the game's.
- `JC-P`, `JC-A` and `JC-Q` measure where a bone is seen from another.
- `JC-R <name>` holds one input or value of the rules in its X location, so that each driver stays short and simple
  enough to run without Python.
- `JC-H <bone>` has the game's local transform of a corrected bone as its channels, and `JC-T <bone>` under it is
  where that bone must be: the bone copies it.
"""

from __future__ import annotations

import json
import math
import re

import bpy
from mathutils import Matrix, Quaternion, Vector

from . import joint_rules as rules_mod

COLLECTION = "Joint corrections (MCH)"
CONSTRAINT = "Joint correction"
STATE = "kkbp_joints"                   # on the rig: what was silenced, to give it back
PREFIX = "JC-"
HELPER_LENGTH = 0.02
# glTF axes (Y up), the ones of the helper bones, into Blender's (Z up).
TO_BLENDER = Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0)))
BLENDER_ORDER = {order: order[::-1].upper() for order in rules_mod.ORDERS}
_EXPRESSION_LIMIT = 255
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# KKBP also turns these with the legs; the game never does.
EXTRA = ("cf_s_waist02", "cf_d_leg03_L", "cf_d_leg03_R")
# Where the rig has the joint in the same place as the game.
ROOTS = {"cf_j_shoulder_L", "cf_j_shoulder_R", "cf_j_waist02"}
# KKBP hangs these from a segment of Rigify's limb, which turns a little less; in the game they are part of the joint,
# and the backs of the knee and of the elbow move far enough from them to notice.
RIGID = {"cf_s_leg01_L", "cf_s_leg01_R", "cf_s_forearm01_L", "cf_s_forearm01_R"}
# Bones with a handle of KKBP on top: they hang from the helper instead of copying it.
CARRIED = {"cf_d_bust00": ("cf_d_bust00", "Breasts handle")}


def rig_names():
    """Bone of the game -> bone of KKBP's finished rig that moves as it does."""
    names = {"cf_n_height": "root", "cf_j_spine02": "ORG-Chest", "cf_j_spine03": "ORG-Upper Chest",
             "cf_j_neck": "ORG-Neck", "cf_j_head": "ORG-Head"}
    for s, side in (("L", "Left"), ("R", "Right")):
        names.update({f"cf_j_shoulder_{s}": f"{side} shoulder", f"cf_j_arm00_{s}": f"ORG-{side} arm",
                      f"cf_j_forearm01_{s}": f"ORG-{side} elbow", f"cf_j_hand_{s}": f"ORG-{side} wrist",
                      f"cf_j_middle01_{s}": f"ORG-MiddleFinger1_{s}", f"cf_j_thigh00_{s}": f"ORG-{side} leg",
                      f"cf_j_leg01_{s}": f"ORG-{side} knee", f"cf_j_leg03_{s}": f"ORG-{side} ankle"})
    return names


class Skeleton:
    """The bones of the game under a KKBP rig, in the game's terms and with the sliders as they are now."""

    def __init__(self, rig):
        from . import character_sliders as sliders
        state = sliders.load(rig)
        if state is None:
            raise ValueError("this character does not know its KKBP export")
        shape = sliders.shape_of(state, sliders.kept(rig, sliders.APPLIED, state))
        self.names, self.parents, self.by_name = state["names"], state["parents"], state["index"]
        self._world = lambda i: Matrix((state["shift"] @ shape.worlds.get(i, state["worlds"][i])).tolist())
        self._local = lambda i: Matrix([list(row) for row in shape.new_locals.get(i, state["locals"][i])])

    def parent(self, name):
        index = self.parents[self.by_name[name]] if name in self.by_name else -1
        return self.names[index] if index >= 0 else None

    def frame(self, name, offset=(0.0, 0.0, 0.0)):
        """The game's frame of a bone, or of a point `offset` from it along its axes (Unity's), in the rig's space."""
        place, turn, _size = self._world(self.by_name[name]).decompose()
        axes = turn.to_matrix() @ TO_BLENDER
        matrix = axes.to_4x4()
        matrix.translation = place + axes @ Vector((-offset[0], offset[1], offset[2]))
        return matrix

    def game_scale(self, name):
        if not name:
            return 1.0, 1.0, 1.0
        x, y, z = self._world(self.by_name[name]).to_3x3().col
        return x.length, z.length, y.length

    def rest_pose(self, names):
        pose, todo = rules_mod.Pose(), list(names)
        while todo:
            name = todo.pop()
            if name in pose.bones or name not in self.by_name:
                continue
            place, turn, size = self._local(self.by_name[name]).decompose()
            pose.bones[name] = rules_mod.Bone(self.parent(name), (-place.x, place.z, -place.y),
                                              (turn.x, -turn.z, turn.y, turn.w), (size.x, size.z, size.y))
            if pose.bones[name].parent:
                todo.append(pose.bones[name].parent)
        return pose


# ---------------------------------------------------------------- on and off

def installed(rig):
    return rig is not None and STATE in rig


def silence(rig, bones):
    """Turns off what KKBP does to these bones, and returns what it was."""
    kept = {"constraints": [], "drivers": []}
    for name in bones:
        pose = rig.pose.bones.get(name)
        if pose is None:
            continue
        for constraint in pose.constraints:
            if constraint.type == "COPY_ROTATION" and not constraint.mute:
                constraint.mute = True
                kept["constraints"].append([name, constraint.name])
        path = pose.path_from_id("location")
        for curve in rig.animation_data.drivers if rig.animation_data else ():
            if curve.data_path == path and not curve.mute:
                curve.mute = True
                kept["drivers"].append([path, curve.array_index])
        pose.location = (0.0, 0.0, 0.0)
    return kept


def clear(rig):
    """Takes the helper bones, their drivers and the constraints away."""
    from .studio_faces import edit_rig
    if rig.animation_data:
        for curve in list(rig.animation_data.drivers):
            if curve.data_path.startswith(f'pose.bones["{PREFIX}'):
                rig.animation_data.drivers.remove(curve)
    for pose in rig.pose.bones:
        constraint = pose.constraints.get(CONSTRAINT)
        if constraint is not None:
            pose.constraints.remove(constraint)
    helpers = [bone.name for bone in rig.data.bones if bone.name.startswith(PREFIX)]
    if helpers:
        def work(edit_bones):
            for bones in CARRIED.values():
                for name in bones:
                    if name in edit_bones and edit_bones[name].parent and edit_bones[name].parent.name.startswith(PREFIX):
                        edit_bones[name].parent = edit_bones.get("ORG-Upper Chest")
            for name in helpers:
                edit_bones.remove(edit_bones[name])
        edit_rig(bpy.context, rig, work)
    collection = rig.data.collections_all.get(COLLECTION)
    if collection is not None:
        rig.data.collections.remove(collection)


def install(rig):
    """The game's joint corrections on this rig, from scratch. Returns how many bones they move."""
    from .studio_faces import edit_rig
    clear(rig)
    game = Skeleton(rig)
    names = rig_names()
    bone_of = {name: names.get(name, name) for name in game.names if names.get(name, name) in rig.data.bones}
    rules = rules_mod.RULES
    missing = {name for name in rules.bones() if name not in bone_of or name not in game.by_name}
    framed = {i.bone for i in rules.inputs.values() if i.kind == "euler"} | {o.bone for o in rules.outputs}
    # The rest of a bone is read in its parent's frame, so the parent has to be there too.
    missing |= {name for name in framed - missing if game.parent(name) not in bone_of}
    rules = rules.without(missing - {"cf_n_height"})
    if not rules.outputs:
        raise ValueError("this rig does not have the bones that the game corrects")
    plan = _Plan(rig, game, rules, bone_of)
    edit_rig(bpy.context, rig, lambda edit_bones: plan.make_bones(edit_bones))
    if STATE not in rig:
        rig[STATE] = json.dumps(silence(rig, [out.bone for out in plan.outputs] + list(EXTRA)))
    plan.wire(rig)
    collection = rig.data.collections.new(COLLECTION)
    for name in plan.helpers:
        bone = rig.data.bones[name]
        for other in list(bone.collections):
            other.unassign(bone)
        collection.assign(bone)
        bone.hide = True
    collection.is_visible = False
    return len(plan.outputs)


def remove(rig):
    """Back to KKBP's own corrections."""
    clear(rig)
    kept = json.loads(rig.get(STATE, "{}"))
    for name, constraint in kept.get("constraints", ()):
        pose = rig.pose.bones.get(name)
        if pose is not None and constraint in pose.constraints:
            pose.constraints[constraint].mute = False
    for path, index in kept.get("drivers", ()):
        curve = rig.animation_data.drivers.find(path, index=index) if rig.animation_data else None
        if curve is not None:
            curve.mute = False
    rig.pop(STATE, None)


def refit(rig):
    """Builds them again after something moved the bones at rest (the character sliders)."""
    if installed(rig):
        install(rig)


def install_after_import(rig):
    """Called when KKBP finishes importing: new characters have the game's joints from the start."""
    if rig is None or installed(rig) or not rig.get("rig") or "ORG-Left arm" not in rig.data.bones:
        return
    try:
        print(f"KKBP: the game's joint corrections on {install(rig)} bones of {rig.name}")
    except Exception as error:
        remove(rig)
        print(f"KKBP: could not put the game's joint corrections on {rig.name}: {error}")


# ---------------------------------------------------------------- construction

class _Plan:
    def __init__(self, armature, game, rules, bone_of):
        self.armature, self.game, self.rules, self.bone_of = armature, game, rules, bone_of
        self.helpers: list[str] = []
        self._specs: dict[str, dict] = {}  # helper name -> how to make it
        self.outputs = _merge(rules.outputs)
        self.registers: dict[str, str] = {}
        self.limbs = {*rig_names(), *ROOTS}
        self.constants: dict[str, float] = {}
        rest = game.rest_pose(rules.bones())
        unturned = {o.bone for o in self.outputs if not o.order}
        for name, i in rules.inputs.items():
            # A correction bone's own rotation, where no correction turns it, is its rest one: its
            # constraint holds it there, as nothing but an animation would turn it in the game.
            if i.kind in ("rest_position", "rest_scale") or (i.kind == "euler" and i.bone in unturned):
                self.constants[name] = rules_mod.read(rules, rest, i)
        self.rest = rest
        _check_cycles(rules, game, self.outputs, self.constants)

    # helpers ---------------------------------------------------------------------------------
    def _helper(self, name, **spec):
        if name not in self._specs:
            self._specs[name] = spec
            self.helpers.append(name)
        return name

    def frame(self, bone):
        """`JC-F <bone>`: on the game's axes of the bone, following it."""
        carrier = bone if bone not in RIGID else self.game.parent(bone)
        return self._helper(f"JC-F {bone}", parent=self.bone_of[carrier], matrix=self.game.frame(bone))

    def measured(self, bone):
        """`JC-M <bone>`: the joint of a limb at the game's distance from the one above, or `JC-F` at its root."""
        if bone in ROOTS:
            return self.frame(bone)
        parent = self.game.parent(bone)
        while parent not in self.limbs:
            parent = self.game.parent(parent)
        return self._helper(f"JC-M {bone}", parent=self.measured(parent), matrix=self.game.frame(bone),
                            copy=("COPY_ROTATION", self.frame(bone)))

    def euler_reader(self, bone):
        parent = self.game.parent(bone)
        return self._helper(f"JC-I {bone}", parent=self.frame(parent), matrix=self.game.frame(parent),
                            copy=("COPY_ROTATION", self.frame(bone)), mode="QUATERNION")

    def point(self, bone, offset):
        if not offset:
            return self.measured(bone)
        key = ",".join(f"{c:g}" for c in offset)
        return self._helper(f"JC-P {bone} {key}", parent=self.measured(bone), matrix=self.game.frame(bone, offset))

    def measuring_frame(self, frame):
        kind = frame[0]
        if kind == "bone":
            return self.measured(frame[1]), self.game.game_scale(frame[1])
        if kind == "under":
            bone, o = frame[1], frame[2]
            s = self.game.game_scale(bone)
            offset = (o[0] * s[0], o[1] * s[1], o[2] * s[2])
            key = ",".join(f"{c:g}" for c in o)
            return self._helper(f"JC-P {bone} {key}", parent=self.measured(bone), matrix=self.game.frame(bone, offset)), s
        at, turned = frame[1], frame[2]
        m = self.game.frame(turned)
        m.translation = self.game.frame(at).translation
        return self._helper(f"JC-A {at} {turned}", parent=self.measured(turned), matrix=m,
                            copy=("COPY_LOCATION", self.measured(at))), (1.0, 1.0, 1.0)

    def point_reader(self, i):
        frame, scale = self.measuring_frame(i.frame)
        target = self.point(i.bone, i.offset)
        name = self._helper(f"JC-Q {target[5:]} in {frame[5:]}", parent=frame, matrix=self._specs[frame]["matrix"],
                            copy=("COPY_LOCATION", target))
        return name, scale

    def register(self, name):
        if name not in self.registers:
            self.registers[name] = self._helper(f"JC-R {name}", parent=None, matrix=Matrix.Identity(4))
        return self.registers[name]

    # building ----------------------------------------------------------------------------------
    def make_bones(self, edit_bones):
        # Plan every helper first: reading the rules makes them.
        self._readers = {}
        for name, i in self.rules.inputs.items():
            if name in self.constants:
                continue
            if i.kind == "euler":
                self._readers[name] = ("euler", self.euler_reader(i.bone))
            else:
                self._readers[name] = ("point", *self.point_reader(i))
            self.register(name)
        for name in self.rules.values:
            self.register(name)
        self._holders = {}
        for out in self.outputs:
            for k in range(len(out.steps) - 1):
                self.register(f"{out.safe}_u{k}")
                for a in range(3):
                    self.register(f"{out.safe}_v{k}{a}")
            parent = self.game.parent(out.bone)
            pf = self.frame(parent)
            parent_frame = self.game.frame(parent)
            h = self._helper(f"JC-H {out.bone}", parent=pf, matrix=parent_frame, mode=out.mode)
            offset = parent_frame @ self.game.frame(out.bone).inverted() @ edit_bones[self.bone_of[out.bone]].matrix
            t = self._helper(f"JC-T {out.bone}", parent=h, matrix=offset)
            if out.bone in CARRIED:          # its rest has to be the bone's own, for what hangs from it
                t = self._helper(f"JC-C {out.bone}", parent=pf, matrix=edit_bones[self.bone_of[out.bone]].matrix.copy(),
                                 copy=("COPY_TRANSFORMS", t))
            self._holders[out.bone] = (h, t)
        for name in self.helpers:
            spec = self._specs[name]
            eb = edit_bones.get(name) or edit_bones.new(name)
            eb.head, eb.tail, eb.roll = (0.0, 0.0, 0.0), (0.0, HELPER_LENGTH, 0.0), 0.0
            eb.matrix = spec["matrix"]
            eb.use_deform = False
            eb.use_connect = False
        for name in self.helpers:
            parent = self._specs[name]["parent"]
            if parent is not None:
                edit_bones[name].parent = edit_bones[parent]
        for out in self.outputs:
            for name in CARRIED.get(out.bone, ()):
                if name in edit_bones:
                    edit_bones[name].parent = edit_bones[self._holders[out.bone][1]]

    def wire(self, armature):
        pose = armature.pose.bones
        for name in self.helpers:
            spec = self._specs[name]
            pb = pose[name]
            pb.rotation_mode = spec.get("mode") or "QUATERNION"
            if "copy" in spec:
                kind, target = spec["copy"]
                c = pb.constraints.new(kind)
                c.name = CONSTRAINT
                c.target, c.subtarget = armature, target
                c.target_space = c.owner_space = "WORLD"
        # registers: one driver each, in the X location of its own bone
        for name, reg in self.registers.items():
            if name in self.rules.inputs:
                kind = self._readers[name][0]
                if kind == "euler":
                    i = self.rules.inputs[name]
                    variables = [(c, ("bone", self._readers[name][1], f"ROT_{c.upper()}", "LOCAL_SPACE", "QUATERNION"))
                                 for c in "wxyz"]
                    expression = rules_mod.euler_expression(i.order, i.axis)
                else:
                    _, reader, scale = self._readers[name]
                    i = self.rules.inputs[name]
                    axis = "XYZ"[i.axis]
                    variables = [("v", ("bone", reader, f"LOC_{axis}", "LOCAL_SPACE", None))]
                    sign = "-" if i.axis == 0 else ""
                    expression = f"{sign}v/{_num(scale[i.axis])}"
            elif name in self.rules.values:
                expression, variables = self._formula(self.rules.values[name])
            else:
                continue  # a rotation step's, driven with its output
            _driver(armature, pose[reg], "location", 0, expression, variables)
        # outputs: the holder's channels are the game's local transform of the correction bone
        for out in self.outputs:
            h, t = self._holders[out.bone]
            ph = pose[h]
            parent_scale = self.game.game_scale(self.game.parent(out.bone))
            p, q, s = self.rest.bones[out.bone].position, self.rest.bones[out.bone].rotation, self.rest.bones[out.bone].scale
            for axis in range(3):
                mirror = -1.0 if axis == 0 else 1.0
                factor = mirror * parent_scale[axis]
                if axis in out.position:
                    expression, variables = self._formula(out.position[axis], f"({{}})*{_num(factor)}")
                    _driver(armature, ph, "location", axis, expression, variables)
                else:
                    ph.location[axis] = p[axis] * factor
            if out.order:
                self._rotation(armature, ph, out, rules_mod.to_euler(out.order, q))
            if not out.order:
                x, y, z, w = q
                ph.rotation_quaternion = (w, x, -y, -z)
            for axis in range(3):
                if axis in out.scale:
                    expression, variables = self._formula(out.scale[axis], f"({{}})/{_num(s[axis])}")
                    _driver(armature, ph, "scale", axis, expression, variables)
            if out.bone in CARRIED:
                continue                     # hangs from the helper, so its handle still moves it
            c = pose[self.bone_of[out.bone]].constraints.new("COPY_TRANSFORMS")
            c.name = CONSTRAINT
            c.target, c.subtarget = armature, t
            c.target_space = c.owner_space = "WORLD"

    def _term(self, term):
        kind, value = term
        if kind == "const":
            return f"({_num(value)})", []
        if kind == "formula":
            text, variables = self._formula(value)
            return f"({text})", variables
        return value, [(value, ("register", self.registers[value]))]

    def _rotation(self, armature, holder, out, rest_euler):
        """The holder's Euler channels after the bone's rotation steps. Before each later step the
        game reads the angles back in their usual form, so a middle angle past ±90° comes back as
        180° less it, with the other two turned by 180°."""
        pose = armature.pose.bones
        mid = "xyz".index(out.order[1])
        state = [("const", rest_euler[a]) for a in range(3)]
        for k, step in enumerate(out.steps):
            u = [("formula", step[a]) if a in step else state[a] for a in range(3)]
            if k == len(out.steps) - 1:
                break
            middle = f"{out.safe}_u{k}"
            text, variables = self._term(u[mid])
            _driver(armature, pose[self.registers[middle]], "location", 0, text, variables)
            m_vars = [(middle, ("register", self.registers[middle]))]
            state = []
            for a in range(3):
                name = f"{out.safe}_v{k}{a}"
                if a == mid:
                    expression = f"((180 if {middle}>0 else -180)-{middle} if abs({middle})>90 else {middle})"
                    variables = m_vars
                else:
                    text, variables = self._term(u[a])
                    expression = f"({text}+180 if abs({middle})>90 else {text})"
                    variables = variables + m_vars
                _driver(armature, pose[self.registers[name]], "location", 0, expression, variables)
                state.append(("reg", name))
        for a in range(3):
            mirror = -1.0 if a else 1.0
            if u[a][0] == "const":
                holder.rotation_euler[a] = math.radians(mirror * u[a][1])
            else:
                text, variables = self._term(u[a])
                _driver(armature, holder, "rotation_euler", a, f"radians({_num(mirror)}*{text})", variables)

    def _formula(self, formula, wrap="{}"):
        """A rule's formula as a driver expression with its variables, constants written in."""
        names = self.rules.names(formula)
        text = _WORD.sub(lambda m: f"({_num(self.constants[m.group(0)])})" if m.group(0) in self.constants
                         else m.group(0), formula)
        variables = [(n, ("register", self.registers[n])) for n in names if n not in self.constants]
        return wrap.format(text), variables


class _Output:
    """One correction bone's outputs merged: the last formula for each position and scale channel,
    and its rotations in one Euler order as steps. Each step sets some angles and keeps the others as
    the game reads them back, which matters when a step leaves the middle angle past ±90° (SVS)."""

    def __init__(self, bone):
        self.bone = bone
        self.position, self.scale = {}, {}
        self.steps: list[dict] = []
        self.order = None

    @property
    def rotation(self):
        merged = {}
        for step in self.steps:
            merged.update(step)
        return merged

    @property
    def safe(self):
        return re.sub(r"\W", "_", self.bone)

    @property
    def mode(self):
        return BLENDER_ORDER[self.order] if self.order else "QUATERNION"


def _merge(outputs):
    merged = {}
    for o in outputs:
        m = merged.setdefault(o.bone, _Output(o.bone))
        if o.kind == "rotation":
            if m.order not in (None, o.order):
                raise rules_mod.CorrectionError(f"CORRECTIONS turn {o.bone} in two Euler orders")
            m.order = o.order
            m.steps.append(dict(o.formulas))
        else:
            (m.position if o.kind == "position" else m.scale).update(o.formulas)
    return list(merged.values())


def _check_cycles(rules, game, outputs, constants):
    """A correction that reads a bone it moves, or one below it, would make a dependency cycle."""
    def ancestors(name):
        while name is not None:
            yield name
            name = game.parent(name)

    def inputs_of(formula, seen):
        for n in rules.names(formula):
            if n in rules.inputs:
                seen.add(n)
            elif n in rules.values and n not in seen:
                seen.add(n)
                inputs_of(rules.values[n], seen)
        return seen

    for out in outputs:
        used = set()
        for f in [*out.position.values(), *out.rotation.values(), *out.scale.values()]:
            inputs_of(f, used)
        for n in used:
            i = rules.inputs.get(n)
            if i is None or n in constants:
                continue
            bones = [i.bone] + [b for b in (i.frame or ())[1:] if isinstance(b, str)]
            if any(out.bone in ancestors(b) for b in bones):
                raise rules_mod.CorrectionError(f"the correction of {out.bone} reads {n}, which it moves")


def _num(v):
    return f"{v:.9g}"


def _driver(armature, owner, prop, index, expression, variables):
    if len(expression) > _EXPRESSION_LIMIT:
        raise rules_mod.CorrectionError(f"a joint-correction driver on {owner.name} is longer than Blender allows")
    owner.driver_remove(prop, index)
    fcurve = owner.driver_add(prop, index)
    driver = fcurve.driver
    driver.type = "SCRIPTED"
    seen = set()
    for name, (kind, *what) in variables:
        if name in seen:
            continue
        seen.add(name)
        var = driver.variables.new()
        var.name = name
        var.type = "TRANSFORMS"
        t = var.targets[0]
        t.id = armature
        if kind == "register":
            t.bone_target, t.transform_type, t.transform_space = what[0], "LOC_X", "TRANSFORM_SPACE"
        else:
            bone, ttype, space, mode = what
            t.bone_target, t.transform_type, t.transform_space = bone, ttype, space
            if mode:
                t.rotation_mode = mode
    driver.expression = expression
    # A new driver curve maps the value through keyframes (0, 0) and (1, 1) with an ease between, or
    # through a Generator; with neither, the driver's value is used as it is.
    for m in list(fcurve.modifiers):
        fcurve.modifiers.remove(m)
    while fcurve.keyframe_points:
        fcurve.keyframe_points.remove(fcurve.keyframe_points[0], fast=True)
    return fcurve
