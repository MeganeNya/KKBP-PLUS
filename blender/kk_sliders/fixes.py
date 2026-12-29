"""Fix by hand: what the user corrects when a part of a character was taken for another one.

The user clicks on the part that comes out wrong. Its bones go to a list, and there they are left alone (a tail, a
wing) or told which part of the body they are (half a forearm that hangs from the shoulder). The list is kept in the
rig, so it is saved in the .blend, and the character is measured again each time it changes.
"""

import json
import re

import bpy
import numpy as np
from bpy_extras import view3d_utils

from . import fitting, skeleton, sliders as core

FIXES = "kk_sliders_fixes"            # on the rig: [{"name", "bones", "part"}]
PARTS = (("still", "Leave alone", "The sliders do not change its shape: it only goes with the place it is attached to. "
                                  "For tails, wings, weapons..."),
         ("trunk", "Trunk", "It is part of the hips, the belly, the back or the bust"),
         ("neck", "Neck", "It is part of the neck"), ("head", "Head", "It is part of the head"),
         ("upper_arm", "Upper arm", "From the shoulder to the elbow, on its side"),
         ("lower_arm", "Forearm", "From the elbow to the wrist, on its side"),
         ("hand", "Hand", "The hand of its side"), ("thigh", "Thigh", "From the hip to the knee, on its side"),
         ("shin", "Shin", "From the knee to the ankle, on its side"), ("foot", "Foot", "The foot of its side"),
         ("toe", "Toes", "The toes of its side"))
LABELS = {key: label for key, label, _about in PARTS}


# ---------------------------------------------------------------- the list
def read(rig):
    """What was corrected by hand in this character, without the bones that are no longer there."""
    rows = [{**row, "bones": [name for name in row["bones"] if name in rig.data.bones]} for row in json.loads(rig.get(FIXES, "[]"))]
    return [row for row in rows if row["bones"]]


def shown(rig, state):
    """The list of the panel: what was corrected by hand and what was left alone without asking ("auto")."""
    rows = read(rig)
    mine = {name for row in rows for name in row["bones"]}
    for group in state["fit"].get("pieces", {}):
        bones = [name for name in of_group(rig, state, group) if name not in mine]
        if bones:
            rows.append({"name": title(group[len(fitting.STILL):]), "bones": bones, "part": "still", "auto": True})
    return rows


def change(rig, rows):
    """Keep this list and measure the character again. Nothing changes if it cannot be measured that way."""
    rows = [{key: row[key] for key in ("name", "bones", "part")} for row in rows if row["bones"]]
    core.refit(rig, rows)
    rig[FIXES] = json.dumps(rows, separators=(",", ":"))


def add(rig, bones, part=None):
    """Put these bones in the list, first, taking them off where they were. Returns what was added."""
    state = core.load(rig)
    row = {"name": title(bones[0]), "bones": list(bones), "part": part or suggested(rig, state, bones)}
    others = [{**other, "bones": [name for name in other["bones"] if name not in bones]} for other in read(rig)]
    change(rig, [row, *others])
    return row


def title(name):
    words = re.sub(r"^(DEF|ORG|MCH)[-_. ]", "", fitting.stem(name))
    return re.sub(r"[_.]+", " ", words).strip().capitalize() or name


# ---------------------------------------------------------------- which bones, and what they are
def of_group(rig, state, group):
    groups = state["fit"]["groups"]
    return [bone.name for bone in rig.data.bones if bone.use_deform and groups.get(bone.name) == group]


def places(rig):
    """Bone -> its two ends before any slider: the sliders move the bones too."""
    first = json.loads(rig.get(core.BONES_FIRST, "{}"))
    return {bone.name: (np.array(first[bone.name][:3]), np.array(first[bone.name][3:6])) if bone.name in first
            else (np.array(bone.head_local), np.array(bone.tail_local)) for bone in rig.data.bones}


def chain_of(rig, state, name):
    """The bones that make one part with this one, and the same ones of the other side. A joint of the body goes alone."""
    groups, bones = state["fit"]["groups"], rig.data.bones
    if groups.get(name, "").startswith(fitting.STILL):
        return of_group(rig, state, groups[name])
    joints = {joint for names in state["fit"]["roles"].values() for joint in names}
    chosen = {name}
    if name not in joints:
        side = fitting.side_of(name)
        some = {bone.name for bone in bones if bone.use_deform and bone.name not in joints and fitting.side_of(bone.name) == side
                and (groups.get(bone.name) == groups.get(name) or fitting.stem(bone.name) == fitting.stem(name))}
        ends, roles = places(rig), state["fit"]["roles"]
        near = 0.1 * np.linalg.norm(ends[roles["head"][0]][0] - ends[roles["hips"][0]][0])

        def above(bone):
            return next((parent.name for parent in bone.parent_recursive if parent.use_deform), None)

        def linked(one, other):
            """One after the other: they touch, and they hang from each other or are called the same."""
            touch = min(np.linalg.norm(ends[one.name][0] - ends[other.name][1]), np.linalg.norm(ends[one.name][1] - ends[other.name][0]))
            return touch < near and (above(one) == other.name or above(other) == one.name
                                     or fitting.stem(one.name) == fitting.stem(other.name))

        new = [name]
        while new:
            bone = bones[new.pop()]
            for other in list(some - chosen):
                if linked(bone, bones[other]):
                    chosen.add(other)
                    new.append(other)
    chosen |= {other for other in map(bpy.utils.flip_name, chosen) if other in bones and bones[other].use_deform}
    return [name, *sorted(chosen - {name})]


def suggested(rig, state, bones):
    """What a part that came out wrong probably is: the arm or the leg that its name says or on which it lies or, far from
    them, nothing of the body."""
    fit, joints = fitting.fit_of(state), {role: np.array(place) for role, place in state["fit"]["joints"].items()}
    name, now = bones[0], state["fit"]["groups"].get(bones[0], "").partition(".")[0]
    said, extra = skeleton.bone_part(name)
    start, end = places(rig)[name]
    point, size = (start + end) / 2 @ fit.back, np.linalg.norm(joints["head"] - joints["hips"])
    best = 0.12 * size, "still"
    for role, (start, end) in fitting.limbs(joints).items():
        part = role.partition(".")[0]
        if part in fitting.LIMB_PARTS and end in joints and part != now:
            start, along = joints[start], joints[end] - joints[start]
            rate = np.clip((point - start) @ along / max(along @ along, 1e-12), 0, 1)
            away = np.linalg.norm(point - start - along * rate)
            if part == said and extra < 2 and away < 0.3 * size:
                return part
            best = min(best, (away, part))
    return best[1]


def bone_at(context, rig, origin, direction):
    """The bone that moves the most what is first on this line of the scene. None if it is not of this character."""
    graph = context.evaluated_depsgraph_get()
    hit, place, _normal, _face, obj, matrix = context.scene.ray_cast(graph, origin, direction)
    if not hit or obj.type != "MESH" or not any(mod.type == "ARMATURE" and mod.object == rig for mod in obj.original.modifiers):
        return None
    mesh = obj.evaluated_get(graph).data
    points = np.empty(len(mesh.vertices) * 3, np.float32)
    mesh.vertices.foreach_get("co", points)
    away = ((points.reshape(-1, 3) - np.array(matrix.inverted() @ place, np.float32)) ** 2).sum(1)
    names, total = obj.original.vertex_groups, {}
    for index in np.argsort(away)[:4]:
        for item in mesh.vertices[int(index)].groups:
            name = names[item.group].name if item.group < len(names) else ""
            if name in rig.data.bones and rig.data.bones[name].use_deform:
                total[name] = total.get(name, 0) + item.weight
    return max(total, key=total.get) if total else None


# ---------------------------------------------------------------- buttons
def ready(context):
    from . import rig_of
    rig = rig_of(context)
    return rig if rig is not None and rig.get(core.REST) and context.mode in {"OBJECT", "POSE"} else None


class Changes:
    """What the buttons of the list share."""
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    @classmethod
    def poll(cls, context):
        return ready(context) is not None

    def attempt(self, work, *arguments):
        try:
            return work(*arguments) or True
        except (ValueError, KeyError, IndexError, np.linalg.LinAlgError) as error:
            self.report({"ERROR"}, f"It cannot be measured like that, nothing was changed: {error}")
            return None

    def added(self, rig, bones):
        row = self.attempt(add, rig, bones)
        if row:
            self.report({"INFO"}, f'{row["name"]}: {LABELS[row["part"]]}. If it is something else, change it in the list')
        return {"FINISHED"} if row else {"CANCELLED"}


class KKSLIDERS_OT_pick(Changes, bpy.types.Operator):
    bl_idname = "kk_sliders.pick"
    bl_label = "Click on the wrong part"
    bl_description = ("Then click, on the character, on the part that stretches or breaks. It is added to the list with all "
                      "its bones and those of the other side. Esc or right click to leave")

    def invoke(self, context, _event):
        if context.area is None or context.area.type != "VIEW_3D":
            return {"CANCELLED"}
        self.rig, self.seen = ready(context).name, None
        context.window.cursor_modal_set("EYEDROPPER")
        context.workspace.status_text_set("Click on the part that comes out wrong. Esc: leave")
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def bone(self, context, event):
        """The bone under the mouse, if it is on the view and not on a panel of it."""
        rig = bpy.data.objects.get(self.rig)
        area = context.area
        if rig is None or area is None:
            return None
        inside = [region for region in area.regions if region.width > 1 and region.height > 1
                  and 0 <= event.mouse_x - region.x < region.width and 0 <= event.mouse_y - region.y < region.height]
        if len(inside) != 1 or inside[0].type != "WINDOW":
            return None
        region, view = inside[0], area.spaces.active.region_3d
        place = event.mouse_x - region.x, event.mouse_y - region.y
        return bone_at(context, rig, view3d_utils.region_2d_to_origin_3d(region, view, place),
                       view3d_utils.region_2d_to_vector_3d(region, view, place))

    def leave(self, context):
        context.window.cursor_modal_restore()
        context.workspace.status_text_set(None)

    def cancel(self, context):
        self.leave(context)

    def modal(self, context, event):
        if event.type in {"ESC", "RIGHTMOUSE"}:
            self.leave(context)
            return {"CANCELLED"}
        if event.type != "LEFTMOUSE" or event.value != "PRESS":
            return {"PASS_THROUGH"}
        name = self.bone(context, event)
        if name is None:
            context.workspace.status_text_set("That is not this character. Click on the part that comes out wrong. Esc: leave")
            return {"RUNNING_MODAL"}
        self.leave(context)
        rig = bpy.data.objects[self.rig]
        return self.added(rig, chain_of(rig, core.load(rig), name))


class KKSLIDERS_OT_fix_selected(Changes, bpy.types.Operator):
    bl_idname = "kk_sliders.fix_selected"
    bl_label = "Add the selected bones"
    bl_description = "Adds to the list the bones that are selected in Pose Mode, and only those"

    @classmethod
    def poll(cls, context):
        return ready(context) is not None and bool(context.selected_pose_bones)

    def execute(self, context):
        rig = ready(context)
        bones = [bone.name for bone in context.selected_pose_bones if bone.id_data == rig]
        return self.added(rig, bones) if bones else {"CANCELLED"}


class KKSLIDERS_OT_fix(Changes, bpy.types.Operator):
    bl_idname = "kk_sliders.fix"
    bl_label = "What it is"
    bl_description = "Which part of the body it is, or that the sliders leave it alone"

    index: bpy.props.IntProperty(options={"HIDDEN", "SKIP_SAVE"})
    part: bpy.props.EnumProperty(name="What it is", items=PARTS)

    def execute(self, context):
        rig = ready(context)
        rows = shown(rig, core.load(rig))
        if self.index >= len(rows):
            return {"CANCELLED"}
        rows[self.index] = {**rows[self.index], "part": self.part, "auto": False}
        return {"FINISHED"} if self.attempt(change, rig, [row for row in rows if not row.get("auto")]) else {"CANCELLED"}


class KKSLIDERS_OT_unfix(Changes, bpy.types.Operator):
    bl_idname = "kk_sliders.unfix"
    bl_label = "Take off the list"
    bl_description = "The add-on decides again what this part is"

    index: bpy.props.IntProperty(options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, context):
        rig = ready(context)
        rows = read(rig)
        if self.index >= len(rows):
            return {"CANCELLED"}
        del rows[self.index]
        return {"FINISHED"} if self.attempt(change, rig, rows) else {"CANCELLED"}


def draw(layout, context, rig, state):
    column = layout.column()
    column.label(text="Does a part break?", icon="INFO")
    row = column.row()
    row.scale_y = 1.4
    row.operator(KKSLIDERS_OT_pick.bl_idname, icon="EYEDROPPER")
    if context.mode == "POSE":
        column.operator(KKSLIDERS_OT_fix_selected.bl_idname, icon="BONE_DATA")
    for index, entry in enumerate(shown(rig, state)):
        row = column.box().row(align=True)
        row.label(text=entry["name"] + (" (auto)" if entry.get("auto") else ""))
        row.operator_menu_enum(KKSLIDERS_OT_fix.bl_idname, "part", text=LABELS[entry["part"]]).index = index
        if not entry.get("auto"):
            row.operator(KKSLIDERS_OT_unfix.bl_idname, text="", icon="X").index = index


CLASSES = (KKSLIDERS_OT_pick, KKSLIDERS_OT_fix_selected, KKSLIDERS_OT_fix, KKSLIDERS_OT_unfix)
