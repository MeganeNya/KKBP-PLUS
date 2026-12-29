"""KK Sliders: Koikatsu's face and body sliders for any character."""
bl_info = {
    "name": "KK Sliders (face and body sliders for any character)",
    "author": "Claude Code",
    "version": (1, 1, 0),
    "blender": (5, 2, 0),
    "location": "3D View > Sidebar > KK Sliders",
    "description": "The face and body sliders of Koikatsu's character maker on any character with a humanoid skeleton",
    "category": "Rigging",
    "license": "GPL-3.0-or-later",
}

from types import SimpleNamespace

import bpy
from numpy.linalg import LinAlgError

from . import fixes, game, sliders as core
from .formulas import VIBRANCY
from .table import BODY, BONES, FACE, GENERAL, SECTIONS

LOW, HIGH = -100, 300


def rig_of(context):
    """The character of the active object, or the only one in the scene that has sliders."""
    obj = context.object
    while obj is not None:
        if obj.type == "ARMATURE":
            return obj
        rig = next((mod.object for mod in getattr(obj, "modifiers", ()) if mod.type == "ARMATURE" and mod.object), None)
        obj = rig or obj.parent
    rigs = [rig for rig in context.scene.objects if rig.type == "ARMATURE" and rig.get(core.REST)]
    return rigs[0] if len(rigs) == 1 else None


# ---------------------------------------------------------------- sliders
def changing(self):
    """The rig of these sliders, unless it is the panel that is being filled in."""
    rig = self.id_data
    return None if rig.session_uid in core._busy or not rig.get(core.REST) else rig


def on_change(self, _context):
    if rig := changing(self):
        core.apply(rig)
        core.schedule(rig)


def on_vibrancy(self, context):
    if rig := changing(self):
        with core.quiet(rig):
            for key, _label, _bones in VIBRANCY:
                if getattr(self, "follow_" + key):
                    setattr(self, "own_" + key, self.vibrancy)
        on_change(self, context)


def on_part(key):
    """Moving a part by hand takes it off Vibrancy."""
    def update(self, context):
        if rig := changing(self):
            with core.quiet(rig):
                setattr(self, "follow_" + key, False)
            on_change(self, context)
    return update


def on_follow(key):
    def update(self, context):
        if rig := changing(self):
            with core.quiet(rig):
                setattr(self, "own_" + key, self.vibrancy if getattr(self, "follow_" + key) else 0)
            on_change(self, context)
    return update


def slider(name, description, default=50.0, low=LOW, high=HIGH, update=on_change, **more):
    kind = bpy.props.FloatVectorProperty if "size" in more else bpy.props.FloatProperty
    return kind(name=name, description=description, default=default, min=low, max=high, soft_min=low, soft_max=high,
                precision=0, step=100, update=update, options=set(), **more)


def properties():
    result = {
        "vibrancy_on": bpy.props.BoolProperty(
            name="Vibrancy", default=True, update=on_change, options=set(),
            description="Off: the character without Vibrancy. The numbers are kept"),
        "vibrancy": slider("Vibrancy", "Curvier in one go. 0 is the character as it is and negative values do the opposite. "
                                       "It moves the parts that are ticked below", 0.0, -HIGH, HIGH, on_vibrancy)}
    for key, label, _bones in VIBRANCY:
        result["follow_" + key] = bpy.props.BoolProperty(
            name=label, default=True, update=on_follow(key), options=set(),
            description=f"On: Vibrancy moves the {label.lower()}. Off: Vibrancy leaves it alone and it has its own value")
        result["own_" + key] = slider(label, f"{label} on its own, also with Vibrancy at 0. Moving it takes it off Vibrancy",
                                      0.0, -HIGH, HIGH, on_part(key))
    for kind, names in (("face", FACE), ("body", BODY)):
        for index, name in names.items():
            if kind == "body" and index in (11, 12, 13):
                result[f"body_{index:02}"] = slider(name, "Estimated from the bust surface. 50 restores the original", low=0, high=100)
                continue
            result[f"{kind}_{index:02}"] = slider(name, "50 is the character as it was. The same slider as in Koikatsu's maker")
    for bone, _right, label, _axes, length in BONES:
        about = f"100 is the character as it was. Slider of the KKABMX mod ({bone})"
        result["scale_" + bone] = slider(label, "The three axes together. " + about, 100.0)
        result["axes_" + bone] = slider(label, "One axis. " + about, (100.0,) * 3, size=3)
        result["length_" + bone] = slider(length or label, about, 100.0)
    return result


KKSliders = type("KKSLIDERS_Values", (bpy.types.PropertyGroup,), {"__annotations__": properties()})


# ---------------------------------------------------------------- buttons
class KKSLIDERS_OT_enable(bpy.types.Operator):
    bl_idname = "kk_sliders.enable"
    bl_label = "Enable sliders"
    bl_description = "Measures the selected character and gives it the sliders. It does not change until you move one"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return rig_of(context) is not None

    def execute(self, context):
        try:
            found = core.enable(rig_of(context))
        except (ValueError, KeyError, IndexError, LinAlgError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"}, "Sliders ready. Measured in the face: " + ", ".join(found))
        return {"FINISHED"}


class KKSLIDERS_OT_reset(bpy.types.Operator):
    bl_idname = "kk_sliders.reset"
    bl_label = "Back to the original"
    bl_description = "Put these sliders back where the character is as it was"
    bl_options = {"REGISTER", "UNDO"}

    part: bpy.props.StringProperty(default="ALL", options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        rig = rig_of(context)
        return rig is not None and bool(rig.get(core.REST))

    def execute(self, context):
        rig = rig_of(context)
        core.show_start(rig, self.part)
        core.apply(rig)
        core.fit(rig)
        return {"FINISHED"}


# ---------------------------------------------------------------- panel
class KKSLIDERS_PT_panel(bpy.types.Panel):
    bl_label = "KK Sliders"
    bl_idname = "KKSLIDERS_PT_panel"
    bl_category = "KK Sliders"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"

    def draw(self, context):
        layout, rig = self.layout, rig_of(context)
        if game.draw(layout):
            return
        if rig is None:
            layout.label(text="Select a character", icon="ARMATURE_DATA")
            return
        if core.from_kkbp(rig):
            # Draw the native controls with their own reset operators and card defaults.
            native = getattr(bpy.types, "KKBP_PT_character_sliders", None)
            if native and hasattr(native, "draw_section"):
                native.draw(SimpleNamespace(layout=layout, draw_section=native.draw_section), context)
            else:
                layout.label(text="Enable KKBP Extras to edit this character", icon="INFO")
            return
        state = core.load(rig)
        if state is None:
            column = layout.column()
            column.scale_y = 1.5
            column.operator("kk_sliders.enable", icon="OPTIONS")
            return
        sliders = rig.kk_sliders
        row = layout.row()
        row.label(text=rig.name, icon="OUTLINER_OB_ARMATURE")
        self.back(row, "ALL", emboss=True)
        if not state["fit"]["face"]:
            layout.label(text="Face not recognised: only the body", icon="INFO")
        self.draw_easy(layout, state, sliders)
        header, advanced = layout.panel("kk_sliders_advanced", default_closed=True)
        header.label(text="Advanced")
        for title, sections in SECTIONS.items() if advanced else ():
            rows = [(name, [item for item in items if core.offered(state, *item)]) for name, items in sections]
            rows = [(name, items) for name, items in rows if items]
            if not rows:
                continue
            header, group = advanced.panel("kk_sliders_" + title, default_closed=True)
            header.label(text=title)
            self.back(header, title)
            for name, items in rows if group else ():
                header, section = group.panel(f"kk_sliders_{title}_{name}", default_closed=True)
                header.label(text=name)
                self.back(header, f"{title}/{name}")
                if section:
                    self.draw_section(section, sliders, items)
        header, by_hand = layout.panel("kk_sliders_by_hand", default_closed=True)
        header.label(text="Fix by hand")
        if by_hand:
            fixes.draw(by_hand, context, rig, state)

    @staticmethod
    def back(layout, part, emboss=False):
        layout.operator("kk_sliders.reset", text="", icon="LOOP_BACK", emboss=emboss).part = part

    def draw_easy(self, layout, state, sliders):
        header, easy = layout.panel("kk_sliders_easy", default_closed=False)
        header.label(text="Easy")
        if not easy:
            return
        row = easy.row(align=True)
        row.scale_y = 1.5
        row.prop(sliders, "vibrancy_on", text="")
        cell = row.row(align=True)
        cell.active = sliders.vibrancy_on
        cell.prop(sliders, "vibrancy", slider=True)
        self.back(row, "VIBRANCY", emboss=True)
        column = easy.column(align=True)
        column.active = sliders.vibrancy_on
        for key, _label, _bones in VIBRANCY:
            row = column.row(align=True)
            row.prop(sliders, "follow_" + key, text="")
            row.prop(sliders, "own_" + key, slider=True)
        for title, (kind, groups) in GENERAL.items():
            if not core.offered(state, kind, 0):
                continue
            header, group = easy.panel("kk_sliders_easy_" + title, default_closed=True)
            header.label(text=title)
            self.back(header, "Easy/" + title)
            for name, rows in groups if group else ():
                if not any(core.offered(state, kind, index) for index, _ in rows):
                    continue
                header, section = group.panel(f"kk_sliders_easy_{title}_{name}", default_closed=True)
                header.label(text=name)
                if section:
                    column = section.column(align=True)
                    for index, label in rows:
                        column.prop(sliders, f"{kind}_{index:02}", text=label, slider=True)

    @staticmethod
    def draw_section(layout, sliders, items):
        column = layout.column(align=True)
        for kind, item in items:
            if kind != "bone":
                column.prop(sliders, f"{kind}_{item:02}", slider=True)
                continue
            _bone, _right, label, axes, length = LABELS[item]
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


LABELS = {row[0]: row for row in BONES}
CLASSES = (game.KKSLIDERS_OT_game, KKSliders, KKSLIDERS_OT_enable, KKSLIDERS_OT_reset, *fixes.CLASSES, KKSLIDERS_PT_panel)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Object.kk_sliders = bpy.props.PointerProperty(type=KKSliders)
    core.register()


def unregister():
    core.unregister()
    del bpy.types.Object.kk_sliders
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
