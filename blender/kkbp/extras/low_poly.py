"""Clothes and hair with fewer faces in the viewport, so that animations play faster; the render keeps the full ones.

Each copy is made once, from the finished piece at its rest pose, and keeps its weights, materials and modifiers, so it
moves like the original. The originals are only hidden from the viewport: taking the copies away leaves the character as
it was. The idea comes from the official KKBP (https://github.com/kkbp-dev/kkbp, release 2026.12.21, MIT licence); there
the copies go in a collection of their own and have no outline.
"""

import bpy

from .outfit_skin import rig_meshes

COPY = "kkbp_low_poly"              # on the copy: the name of its original. On the rig: the share of faces
HIDDEN = "kkbp_low_poly_hidden"     # on the original: hidden by us
RATIOS = ((0.5, "50%"), (0.25, "25%"), (0.1, "10%"))
SMALL = 300                         # faces: pieces under this stay as they are


def pieces(rig):
    return [o for o in rig_meshes(rig) if (o.get("outfit") or o.get("hair")) and not o.get(COPY)
            and len(o.data.polygons) >= SMALL and (not o.hide_viewport or o.get(HIDDEN)) and o.library is None]


def copies(rig):
    return [o for o in rig_meshes(rig) if o.get(COPY)]


def reduced(context, obj, ratio):
    """The mesh of `obj` at rest, in the shape its keys give it, with that share of its faces."""
    shown = [(m, m.show_viewport) for m in obj.modifiers]
    for modifier, _was in shown:
        modifier.show_viewport = False
    fewer = obj.modifiers.new("Low poly", "DECIMATE")
    fewer.ratio = ratio
    try:
        depsgraph = context.evaluated_depsgraph_get()
        return bpy.data.meshes.new_from_object(obj.evaluated_get(depsgraph), preserve_all_data_layers=True, depsgraph=depsgraph)
    finally:
        obj.modifiers.remove(fewer)
        for modifier, was in shown:
            modifier.show_viewport = was


def install(context, rig, ratio):
    """Returns the faces before and after."""
    remove(rig)
    before = after = 0
    for obj in pieces(rig):
        copy = obj.copy()
        context.scene.collection.objects.link(copy)         # always in the view layer, whatever is hidden
        copy.hide_viewport = False
        old = copy.data
        copy.data = mesh = reduced(context, copy, ratio)
        mesh.name = f"{old.name} low poly"
        copy.name, copy[COPY], copy.hide_render = f"{obj.name} low poly", obj.name, True
        for collection in obj.users_collection:
            if copy.name not in collection.objects:
                collection.objects.link(copy)
        if context.scene.collection not in obj.users_collection[:]:
            context.scene.collection.objects.unlink(copy)
        try:
            copy.hide_set(obj.hide_get())
        except RuntimeError:                                # its outfit is not in this view layer
            pass
        obj.hide_viewport = obj[HIDDEN] = True
        before, after = before + len(old.polygons), after + len(mesh.polygons)
    rig[COPY] = ratio
    return before, after


def remove(rig):
    for copy in copies(rig):
        mesh = copy.data
        bpy.data.objects.remove(copy)
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)
    for obj in rig_meshes(rig):
        if HIDDEN in obj:
            obj.hide_viewport = False
            del obj[HIDDEN]
    if COPY in rig:
        del rig[COPY]


class low_poly(bpy.types.Operator):
    bl_idname = "kkbp.low_poly"
    bl_label = "Low poly in the viewport"
    bl_description = ("Clothes and hair with this share of their faces while you work, so that it plays faster. The render "
                      "uses the full ones. After changing the clothes or the sliders, press it again")
    bl_options = {"REGISTER", "UNDO"}

    ratio: bpy.props.FloatProperty(name="Faces", default=0.25, min=0.0, max=1.0, subtype="FACTOR")

    @classmethod
    def poll(cls, context):
        return context.mode in {"OBJECT", "POSE"} and rig_of(context) is not None

    def execute(self, context):
        rig = rig_of(context)
        if not self.ratio or self.ratio >= 1:
            remove(rig)
            self.report({"INFO"}, "Clothes and hair with all their faces")
        else:
            before, after = install(context, rig, self.ratio)
            self.report({"INFO"}, f"Clothes and hair in the viewport: {before} faces down to {after}. The render keeps all of them")
        return {"FINISHED"}


def rig_of(context):
    from .game_look import rig_of as find
    return find(context)


def draw(layout, context):
    rig = rig_of(context)
    now = rig.get(COPY, 0.0) if rig else 0.0
    column = layout.column(align=True)
    column.label(text="Low poly in the viewport")
    row = column.row(align=True)
    row.operator("kkbp.low_poly", text="Off", depress=not now).ratio = 0.0
    for ratio, text in RATIOS:
        row.operator("kkbp.low_poly", text=text, depress=abs(now - ratio) < 1e-6).ratio = ratio
