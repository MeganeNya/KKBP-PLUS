"""KK Print: turns a Koikatsu character into STL files that are ready to print."""
bl_info = {
    "name": "KK Print (Koikatsu to STL)",
    "author": "Claude Code",
    "version": (1, 3, 0),
    "blender": (5, 2, 0),
    "location": "3D View > Sidebar > KK Print",
    "description": "One click: a watertight printable figure of a Koikatsu character, whole and in pieces",
    "category": "Import-Export",
}

import os
import re
import time

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, PointerProperty, StringProperty


class KKPrintSettings(bpy.types.PropertyGroup):
    height: FloatProperty(name="Height (mm)", default=160, min=60, max=250, precision=0, description="Height of the character when standing, without the base. Seated or lying poses keep the same scale")
    wall: FloatProperty(name="Thinnest wall (mm)", default=1.2, min=0.6, max=3, precision=2, description="Hair, skirt and loose cloth are never thinner than this")
    output: EnumProperty(name="Make", default="BOTH", items=(
        ("BOTH", "Whole + pieces", "One STL with everything, and one STL per piece"),
        ("FULL", "Whole figure", "One STL with everything in a single solid"),
        ("PIECES", "Pieces", "One STL per piece: skin, eyes, hair, every garment, base")))
    relax: BoolProperty(name="Lower the arms", default=True, description="Only when the character is still in T pose")
    fill: BoolProperty(name="Fill skirt and sleeves", default=True, description="Stronger, and needs far less support")
    base: BoolProperty(name="Round base", default=True)
    folder: StringProperty(name="Folder", subtype="DIR_PATH", default="", description="Empty: a 'KK Print' folder next to the .blend file")


def out_folder(props, name):
    root = bpy.path.abspath(props.folder) if props.folder else (bpy.path.abspath("//KK Print") if bpy.data.filepath else os.path.expanduser("~/KK Print"))
    return os.path.join(root, name)


def build(context, props, step=lambda k: None):
    """Does the whole job. Returns (folder, list of lines for the user, everything is fine)."""
    import numpy as np
    from . import character, check, export, figure, parts
    rig, objects = character.character_objects(context)
    if not objects:
        raise RuntimeError("Select the character (any of its meshes or its rig) and try again")
    name = re.sub(r"^Rig[ _]+", "", (rig or objects[0]).name)
    name = re.sub(r"[^\w \-]+", "_", name).strip() or "Character"
    start = time.time()
    step(5)
    layers, joints = character.read_layers(context, rig, objects)
    fig = figure.Figure(layers, joints, figure.Settings(
        height=props.height, wall=props.wall, relax=props.relax, solid_skirt=props.fill, base=props.base,
        voxel=max(0.15, 0.2 * props.height / 160)))
    step(15)
    fig.prepare()
    step(30)
    v, t = fig.solid()
    step(60)
    low = [0, 0, v[:, 2].min()]
    folder = out_folder(props, name)
    os.makedirs(folder, exist_ok=True)
    fine, lines = True, []

    def save(path, v, t, what):
        nonlocal fine
        bad = check.edges_report(t, len(v))[0]
        fine &= bad == 0
        export.write_stl(path, v, t)
        lines.append(f"{what}: closed" if not bad else f"{what}: {bad} open edges")
    if props.output != "PIECES":
        save(os.path.join(folder, f"{name}_full.stl"), v - low, t, "Whole figure")
    if props.output != "FULL":
        sub = os.path.join(folder, "pieces")
        os.makedirs(sub, exist_ok=True)
        for f in os.listdir(sub):                                           # pieces of an earlier run of this same character
            if f.startswith(name + "_") and f.endswith(".stl"):
                os.remove(os.path.join(sub, f))
        for p, a, b in parts.split(v, t, parts.patches(fig, v, t)):
            save(os.path.join(sub, f"{name}_{p.name.replace(' ', '_')}.stl"), np.asarray(a) - low, b, p.name)
    lines.append(f"{(v[:, 2].max() - v[:, 2].min()):.0f} mm tall, {figure.signed_volume(v, t).sum() / 1000:.0f} cm3, made in {time.time() - start:.0f} s")
    return folder, lines, fine


class KKPRINT_OT_make(bpy.types.Operator):
    bl_idname = "kkprint.make"
    bl_label = "Make STL"
    bl_description = "Builds the printable figure of the selected character. The scene is not changed"

    def execute(self, context):
        wm = context.window_manager
        wm.progress_begin(0, 100)
        try:
            folder, lines, fine = build(context, context.scene.kk_print, wm.progress_update)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        finally:
            wm.progress_end()
        wm["kk_print_report"] = lines
        wm["kk_print_folder"] = folder
        self.report({"INFO"} if fine else {"WARNING"}, f"KK Print: {lines[-1]}. Saved in {folder}")
        return {"FINISHED"}


class KKPRINT_PT_panel(bpy.types.Panel):
    bl_label = "KK Print"
    bl_idname = "KKPRINT_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "KK Print"

    def draw(self, context):
        col, p = self.layout.column(), context.scene.kk_print
        row = col.row()
        row.scale_y = 1.8
        row.operator("kkprint.make", icon="MESH_MONKEY")
        col.prop(p, "output", text="")
        col.separator()
        for k in ("height", "wall", "relax", "fill", "base", "folder"):
            col.prop(p, k)
        wm = context.window_manager
        if wm.get("kk_print_report"):
            box = col.box()
            for line in wm["kk_print_report"]:
                box.label(text=line, icon="ERROR" if "open edges" in line else "CHECKMARK")
            box.operator("wm.path_open", text="Open folder", icon="FILE_FOLDER").filepath = wm["kk_print_folder"]


CLASSES = (KKPrintSettings, KKPRINT_OT_make, KKPRINT_PT_panel)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.kk_print = PointerProperty(type=KKPrintSettings)


def unregister():
    del bpy.types.Scene.kk_print
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
