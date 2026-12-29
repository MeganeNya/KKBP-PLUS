"""The sliders on a character: what is kept in it, and how its meshes and its rig are changed.

Everything is measured from the shape the character had when the sliders were turned on, which is kept in the rig:
nothing accumulates, and putting the sliders back gives the original meshes. Every shape key is moved too, so the
expressions keep closing the eyes and the mouth.

While a slider moves, only the meshes that are seen change. The hidden clothes, the expressions that are not showing
and the bones of the rig are fitted a moment after it is released.
"""

import contextlib
import json

import bpy
import numpy as np
from bpy.app.handlers import persistent
from mathutils import Vector

from . import fitting
from .formulas import BONES, COUNT, PARTS, SMALL, START, VIBRANCY, Shape
from .meshes import edit_rig, grow, in_rig, in_use, moved, read, skinned, stretches, write
from .table import BODY, BODY_COUNT, FACE, FACE_COUNT, GENERAL, SECTIONS

REST = "kk_sliders_rest"              # the skeleton of the game as it was fitted, and what was measured
APPLIED = "kk_sliders_applied"        # values that the meshes that are seen have now
FITTED = "kk_sliders_fitted"          # values that everything else has now
BONES_FIRST = "kk_sliders_bones"      # where the bones of the rig were
LENGTHS = "kk_sliders_lengths"        # and the length of the constraints that stretch
DELAY = 0.35                          # seconds without changes before fitting the rest

_states, _meshes, _busy, _waiting = {}, {}, set(), set()


# ---------------------------------------------------------------- what is kept in the rig
def load(rig):
    """What was fitted in this character, ready to use. None if it has no sliders."""
    text = rig.get(REST)
    if not text:
        return None
    cached = _states.get(rig.session_uid)
    if cached is not None and cached["text"] == text:
        return cached
    state = json.loads(text)
    state["text"] = text
    state["locals"] = [np.array(row, float).reshape(4, 4) for row in state["locals"]]
    worlds = []
    for parent, local in zip(state["parents"], state["locals"]):
        worlds.append(worlds[parent] @ local if parent >= 0 else local)
    state["worlds"], state["inverse"] = worlds, [np.linalg.inv(world) for world in worlds]
    state["index"] = {name: index for index, name in enumerate(state["names"])}
    _states[rig.session_uid] = state
    return state


def kept(rig, key):
    return [float(value) for value in rig.get(key) or START]


def from_kkbp(rig):
    """A character imported with KKBP, that has its own sliders there, with the values of its card."""
    return bool(rig.get("kkbp_sliders_rest")
                or (rig.get("rig") and sum("cf_" in bone.name for bone in rig.data.bones) > 3))


def detail_centers(rig, fit):
    """Prefer the model's own morphs and deform groups over the frontmost surface."""
    back = np.linalg.inv(np.asarray(fit["frame"]).reshape(3, 3)).T
    best = {}
    for obj in skinned(rig):
        mesh = obj.data
        keys = mesh.shape_keys.key_blocks if mesh.shape_keys else ()
        morphs = [k for k in keys if "nipp" in k.name.lower() and
                  any(word in k.name.lower() for word in ("depth", "diameter", "size"))]
        groups = {g.index for g in obj.vertex_groups if "nipp" in g.name.lower() or "breastnip" in g.name.lower()}
        if not (morphs or groups):
            continue
        matrix = np.asarray(in_rig(obj, rig))
        points = fitting.rest_points(obj, rig, matrix) @ back
        def coordinates(key):
            data = np.empty(len(points) * 3, np.float32)
            key.points.foreach_get("co", data)
            return data.reshape(-1, 3)

        def candidates():
            for key in morphs:
                delta = coordinates(key) - coordinates(key.relative_key)
                yield 3 if "depth" in key.name.lower() else 2, np.linalg.norm(delta @ matrix[:3, :3].T @ back, axis=1)
            if groups:
                yield 1, np.array([max((g.weight for g in v.groups if g.group in groups), default=0.)
                                   for v in mesh.vertices])

        for priority, weights in candidates():
            for side, sign in (("L", 1), ("R", -1)):
                anchor = fit["trunk"].get("bust " + side)
                if anchor is None:
                    continue
                near = (points[:, 0] * sign > .01) & (np.linalg.norm(points - anchor, axis=1) < .105)
                peak = weights[near].max(initial=0)
                if peak < 1e-7:
                    continue
                use = near & (weights > peak * .05)
                rank = (priority, "body" in obj.name.lower(), int(use.sum()))
                if side not in best or rank > best[side][0]:
                    center = np.average(points[use], axis=0, weights=weights[use])
                    best[side] = rank, center.tolist()
    return {side: center for side, (_, center) in best.items()}


def enable(rig):
    """Fit the skeleton of the game inside the character. Returns what was measured in its face."""
    if from_kkbp(rig):
        raise ValueError("This character came with KKBP: its sliders are in the KKBP tab, under Edit character.")
    meshes = list(skinned(rig))
    if not meshes:
        raise ValueError("This rig does not move any mesh.")
    if any(data.library or data.override_library for data in (rig.data, *(obj.data for obj in meshes))):
        raise ValueError("This character is linked from another file. Make it local first: Object > Relations > Make Local.")
    from .fixes import read as by_hand
    state = fitting.read_state(rig, by_hand(rig))
    fitting.remember(rig)
    state["fit"]["detail_centers"] = detail_centers(rig, state["fit"])
    for key in (BONES_FIRST, LENGTHS):
        if key in rig:
            del rig[key]
    rig[REST] = json.dumps(state, separators=(",", ":"))
    rig[APPLIED] = rig[FITTED] = START
    show_start(rig)
    return state["fit"]["found"]


def refit(rig, fixes):
    """Measure the character again with what was corrected by hand. The sliders stay where they are."""
    values = panel_values(rig)
    put(rig, START)
    try:
        state = fitting.read_state(rig, fixes)
        before = load(rig)["fit"]
        state["fit"].update({key: before[key] for key in before.keys() - state["fit"].keys()})
        rig[REST] = json.dumps(state, separators=(",", ":"))
    finally:
        put(rig, values)


def put(rig, values):
    """Give the whole character the shape of these values at once: also what is hidden, and the bones."""
    apply(rig, True, values)
    fit_bones(rig, load(rig), shape_of(load(rig), values))
    rig[FITTED] = values


# ---------------------------------------------------------------- the panel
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


def offered(state, kind, item):
    """Whether this character can have a slider: without a face that was recognised, only the body has them."""
    if kind == "body" and item in (11, 12, 13):
        return all("bust " + side in state["fit"]["trunk"] for side in "LR")
    if kind == "bone":
        index = state["index"].get(item)
        return state["fit"]["face"] or index is None or fitting.model()["groups"][index] != "head"
    return state["fit"]["face"] or kind != "face"


def rows_of(part):
    """The sliders of a part of the panel: "ALL", "VIBRANCY", "Easy/Face", "Face" or "Face/Nose"."""
    title, _, section = part.partition("/")
    if title == "Easy":
        kind, groups = GENERAL[section]
        return [(kind, index) for _name, rows in groups for index, _label in rows]
    return [row for name, sections in SECTIONS.items() for place, items in sections for row in items
            if part == "ALL" or (name == title and section in ("", place))]


def show_start(rig, part="ALL"):
    """Put the sliders of a part back, without moving anything."""
    sliders = rig.kk_sliders
    with quiet(rig):
        if part in ("ALL", "VIBRANCY"):
            sliders.vibrancy_on, sliders.vibrancy = True, 0
            for key, _label, _bones in VIBRANCY:
                setattr(sliders, "follow_" + key, True)
                setattr(sliders, "own_" + key, 0)
        for kind, item in rows_of(part) if part != "VIBRANCY" else ():
            if kind == "bone":
                setattr(sliders, "scale_" + item, 100)
                setattr(sliders, "axes_" + item, (100, 100, 100))
                setattr(sliders, "length_" + item, 100)
            else:
                setattr(sliders, f"{kind}_{item:02}", 50)


def panel_values(rig):
    sliders = rig.kk_sliders
    result = [getattr(sliders, "own_" + key) if sliders.vibrancy_on else 0.0 for key, _label, _bones in VIBRANCY]
    result += [getattr(sliders, f"face_{index:02}") / 100 if index in FACE else 0.5 for index in range(FACE_COUNT)]
    result += [getattr(sliders, f"body_{index:02}") / 100 if index in BODY else 0.5 for index in range(BODY_COUNT)]
    for bone, *_rest in BONES:
        whole = max(getattr(sliders, "scale_" + bone) / 100, SMALL)
        result += [max(max(axis / 100, SMALL) * whole, SMALL) for axis in getattr(sliders, "axes_" + bone)]
        result.append(getattr(sliders, "length_" + bone) / 100)
    # The panel rounds: what is where it started is exactly the original.
    return [first if abs(value - first) < 1e-6 else value for value, first in zip(result, START)]


# ---------------------------------------------------------------- meshes
class Skin:
    """One mesh: its weights on the bones of the game and its coordinates before any slider."""

    def __init__(self, obj, rig, state):
        self.count, self.text = len(obj.data.vertices), state["text"]
        self.vertex, self.bone, self.weight, self.moves, self.over = fitting.weights(obj, rig, state)
        self.total = np.bincount(self.vertex, self.weight, self.count)
        self.original = self.last = None     # `last`: what the sliders wrote

    def surface_detail(self, obj, rig, state, detail):
        # Cache three local displacement fields in rig space, independent of the current pose.
        if not hasattr(self, "fields"):
            fit = fitting.fit_of(state)
            points = fitting.rest_points(obj, rig, in_rig(obj, rig)) @ fit.back
            trunk = state["fit"]["trunk"]
            fields = []
            for side in "LR":
                center = np.asarray(state["fit"].get("detail_centers", {}).get(side, trunk["bust " + side]))
                radius = min(abs(center[0]) * .48, .04)
                if radius < .001:
                    continue
                delta = points - center
                d = np.linalg.norm(delta[:, (0, 2)], axis=1) / radius
                rows = np.flatnonzero((d < 1) & (abs(delta[:, 1]) < radius) & (self.total > 0))
                offset = delta[rows]
                fade = ((1 - d[rows] ** 2) * (1 - (offset[:, 1] / radius) ** 2)) ** 2
                tip = fade * np.exp(-16 * d[rows] ** 2)
                basis = np.zeros((3, len(rows), 3))
                basis[0, :, 1] = -.085 * radius * fade
                basis[1] = offset * (.65 * tip[:, None]) * (1, 0, 1)
                basis[2, :, 1] = -.19 * radius * tip
                fields.append((rows, basis @ fit.frame.T))
            self.fields = fields
        return [(rows, np.einsum("i,ijk->jk", detail, basis)) for rows, basis in self.fields]

    def transforms(self, obj, rig, state, shape):
        """Affected vertices and their 3x4 matrix, in the space of the mesh."""
        table = np.tile(np.eye(4)[:3], (len(state["names"]), 1, 1))
        for name, move in shape.moves.items():
            table[state["index"][name]] = move[:3]
        still = np.abs(table - np.eye(4)[:3]).max((1, 2)) < 1e-9
        touched = np.zeros(self.count, bool)
        touched[self.vertex[~still[self.bone]]] = True
        fields = self.surface_detail(obj, rig, state, shape.detail) if any(shape.detail) and offered(state, "body", 11) else []
        for indices, _ in fields:
            touched[indices] = True
        chosen = np.flatnonzero(touched)
        if not len(chosen):
            return chosen, None
        place = np.full(self.count, -1)
        place[chosen] = np.arange(len(chosen))
        use = touched[self.vertex]
        rows, cells = place[self.vertex[use]], table[self.bone[use]].reshape(-1, 12) * self.weight[use, None]
        matrices = np.stack([np.bincount(rows, cells[:, column], len(chosen)) for column in range(12)], 1)
        matrices = (matrices / self.total[chosen, None]).reshape(-1, 3, 4)
        if self.over is not None:
            matrices[:, :, 3] -= ((matrices[:, :, :3] - np.eye(3)) @ self.over[chosen, :, None])[:, :, 0]
        for indices, displacement in fields:
            at = place[indices]
            matrices[at, :, 3] += (matrices[at, :, :3] @ displacement[:, :, None])[:, :, 0]
        to_rig = np.array(in_rig(obj, rig))
        if np.abs(to_rig - np.eye(4)).max() > 1e-6:
            full = np.tile(np.eye(4), (len(chosen), 1, 1))
            full[:, :3] = matrices
            matrices = (np.linalg.inv(to_rig) @ full @ to_rig)[:, :3]
        return chosen, matrices

    def recover(self, obj, rig, state, before):
        """The original coordinates. They are worked out from the mesh as it is now, so edits made with other tools
        stay, and are only read again when the mesh is not what the sliders left."""
        mesh = obj.data
        rows = len(mesh.shape_keys.key_blocks) if mesh.shape_keys else 1
        if self.original is not None and len(self.original) == rows and self.last is not None:
            now = np.empty(self.count * 3, np.float32)
            mesh.vertices.foreach_get("co", now)
            if np.abs(self.last - now.reshape(-1, 3)).max() < 1e-6:
                return
        self.original = read(mesh)
        chosen, matrices = self.transforms(obj, rig, state, before)
        if len(chosen):
            full = np.tile(np.eye(4), (len(chosen), 1, 1))
            full[:, :3] = matrices
            self.original[:, chosen] = moved(self.original, chosen, np.linalg.inv(full)[:, :3])


def known_skin(obj, state):
    skin = _meshes.get(obj.data.session_uid)
    return skin if skin and skin.count == len(obj.data.vertices) and skin.text == state["text"] else None


def skin_of(obj, rig, state):
    skin = known_skin(obj, state)
    if skin is None:
        skin = _meshes[obj.data.session_uid] = Skin(obj, rig, state)
    return skin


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


def apply(rig, everything=False, values=None):
    """Give the character the shape of the panel, or of `values`. `everything`: also what is hidden and what is not
    showing."""
    state, values = load(rig), panel_values(rig) if values is None else values
    shape, before, rest = (shape_of(state, row) for row in (values, kept(rig, APPLIED), kept(rig, FITTED)))
    # Older files must undo their existing displacement with the same centers first.
    if "detail_centers" not in state["fit"] and any(shape.detail) and not (any(before.detail) or any(rest.detail)):
        saved = json.loads(state["text"])
        saved["fit"]["detail_centers"] = detail_centers(rig, saved["fit"])
        rig[REST] = json.dumps(saved, separators=(",", ":"))
        state = load(rig)
    if any(item.moves or any(item.detail) for item in ((shape, before, rest) if everything else (shape, before))):
        for obj in list(skinned(rig)):
            hidden, now = not obj.visible_get(), before
            if hidden and not everything:
                continue
            if fitting.FIRST not in obj.data.attributes:       # a mesh that came later, made for the first shape
                fitting.remember_mesh(obj.data)
                now = shape_of(state, START)
            elif hidden:
                now = rest
            skin = skin_of(obj, rig, state)
            skin.recover(obj, rig, state, now)
            chosen, matrices = skin.transforms(obj, rig, state, shape)
            rows = list(range(len(skin.original))) if everything else in_use(obj.data)
            result = skin.original[rows]
            if len(chosen):
                result[:, chosen] = moved(result, chosen, matrices)
            write(obj.data, result, rows)
            skin.last = result[0].copy()
    grown = shape.height / before.height
    if np.abs(grown - 1).max() > 1e-9:
        grow(rig, grown)
    rig[APPLIED] = values


# ---------------------------------------------------------------- bones of the rig
def fit_bones(rig, state, shape):
    """Move the rest position of the bones that go with what the sliders moved."""
    first, lengths = (json.loads(rig.get(key, "{}")) for key in (BONES_FIRST, LENGTHS))
    face = (state["fit"]["skin"] or [""])[0]
    meshes = sorted(skinned(rig), key=lambda obj: (obj.name != face, not obj.visible_get()))
    skins = [skin_of(obj, rig, state) for obj in meshes]
    moves = fitting.bone_moves(rig, state, shape, [(skin.vertex, skin.bone, skin.weight, skin.moves) for skin in skins])
    bones = [name for name, move in moves.items() if name in first or np.abs(move - np.eye(4)).max() > 1e-6]
    if not bones:
        return
    for name in bones:
        if name not in first:
            bone = rig.data.bones[name]
            first[name] = [round(x, 7) for x in (*bone.head_local, *bone.tail_local, *bone.matrix_local.col[2].xyz)]
    for key, constraint, length, distance in stretches(rig, bones):
        lengths.setdefault(key, [getattr(constraint, length), distance])
    rig[BONES_FIRST], rig[LENGTHS] = json.dumps(first), json.dumps(lengths)

    def work(edit_bones):
        mirror, rig.data.use_mirror_x = rig.data.use_mirror_x, False
        ends = {}
        for name in bones:
            row, move = np.array(first[name]), moves[name]
            head, tail = (move[:3, :3] @ point + move[:3, 3] for point in (row[:3], row[3:6]))
            before, after = Vector(row[3:6] - row[:3]), Vector(tail - head)
            if after.length < 0.05 * before.length or after.length < 1e-6:     # Blender deletes a bone without length
                tail, after = head + (row[3:6] - row[:3]), before
            ends[name] = head, tail, before.rotation_difference(after) @ Vector(row[6:])
        for name, (head, tail, up) in ends.items():
            edit = edit_bones[name]
            joined = next((child.name for child in edit.children if child.use_connect and child.name in ends), None)
            edit.head, edit.tail = head, ends[joined][0] if joined else tail
            edit.align_roll(up)
        rig.data.use_mirror_x = mirror

    edit_rig(bpy.context, rig, work)
    for key, constraint, length, distance in stretches(rig, bones):
        value, before = lengths.get(key, (0, 0))
        if before > 1e-6:
            setattr(constraint, length, value * distance / before)


# ---------------------------------------------------------------- after the last change
def fit(rig):
    values = kept(rig, APPLIED)
    if kept(rig, FITTED) != values:
        apply(rig, everything=True)
        fit_bones(rig, load(rig), shape_of(load(rig), values))
        rig[FITTED] = values


def warming(rig):
    """The clothes are studied one at a time, so that Blender keeps answering. True if one was missing."""
    if not bpy.app.background:
        state = load(rig)
        for obj in skinned(rig):
            if fitting.FIRST in obj.data.attributes and known_skin(obj, state) is None:
                skin_of(obj, rig, state)
                return True
    return False


def fit_later():
    for name in list(_waiting):
        rig = bpy.data.objects.get(name)
        ready = rig is not None and rig.get(REST)
        if ready and warming(rig):
            return 0.01
        _waiting.discard(name)
        if ready:
            try:
                fit(rig)
            except Exception as error:
                print(f"KK Sliders: could not fit the rig {name}: {error}")
    return None


def schedule(rig):
    _waiting.add(rig.name)
    if not bpy.app.background:
        if bpy.app.timers.is_registered(fit_later):
            bpy.app.timers.unregister(fit_later)
        bpy.app.timers.register(fit_later, first_interval=DELAY)


@persistent
def after_undo(_scene, _depsgraph=None):
    for rig in bpy.data.objects:
        if rig.type == "ARMATURE" and rig.get(REST) and kept(rig, FITTED) != kept(rig, APPLIED):
            schedule(rig)


@persistent
def before_save(*_args):
    while _waiting:
        fit_later()


@persistent
def after_load(*_args):
    for memory in (_states, _meshes, _waiting):
        memory.clear()


HANDLERS = (("undo_post", after_undo), ("redo_post", after_undo), ("save_pre", before_save), ("load_post", after_load))


def register():
    for name, function in HANDLERS:
        getattr(bpy.app.handlers, name).append(function)


def unregister():
    if bpy.app.timers.is_registered(fit_later):
        bpy.app.timers.unregister(fit_later)
    for name, function in HANDLERS:
        listed = getattr(bpy.app.handlers, name)
        if function in listed:
            listed.remove(function)
    after_load()
