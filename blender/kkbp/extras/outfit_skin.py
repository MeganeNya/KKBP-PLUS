"""The skin follows the outfit that is showing.

Under the clothes the game does not draw the skin, so it cannot poke through when the character bends: each outfit
has a mask for the body, and KKBP's exporter saves them all (cf_m_body_AM_00.png, cf_m_body_AM_01.png...). KKBP only
used cf_m_body_AM.png, which is not there when the exported outfit is another one, and never changed it.

Here the body keeps the mask of each of its outfits, and showing one outfit puts in its mask. Showing none or several
leaves the last one. The materials stay as they are: only the image of the node changes, so playback costs nothing.
The idea comes from KKBP 2026.12.21 (MIT).
"""

import functools
import json
import re
from pathlib import Path

import bpy

MASKS = "kkbp_outfit_masks"         # on the body: {"00": image, ...}
BEFORE = "kkbp_outfit_masks_before"     # the image KKBP had put, to go back
NODE = "_AM.png"
FILE = re.compile(r"cf_m_body_AM_(\d\d)\.png", re.IGNORECASE)


def rig_meshes(rig):
    return [o for o in bpy.data.objects if o.type == "MESH"
            and any(m.type == "ARMATURE" and m.object == rig for m in o.modifiers)]


def body_of(rig):
    return next((o for o in rig_meshes(rig) if o.get("body")), None) if rig else None


def mask_nodes(body):
    """The nodes with the mask in the body's skin and in its outline, also in the copies a style makes."""
    found = []
    for material in body.data.materials:
        if material is None or material.node_tree is None or "cf_m_body" not in material.name:
            continue
        node = material.node_tree.nodes.get(NODE)
        if node is not None and node.type == "TEX_IMAGE":
            found.append(node)
    return found


def installed(rig):
    body = body_of(rig)
    return body is not None and MASKS in body


def install(rig, folder):
    """Stores the masks of the export and puts in the one of the outfit that shows. Returns how many."""
    body = body_of(rig)
    files = {FILE.fullmatch(p.name).group(1): p for p in Path(folder).iterdir() if FILE.fullmatch(p.name)}
    if body is None or not files or not mask_nodes(body):
        return 0
    masks = {}
    for number, path in sorted(files.items()):
        image = next((i for i in bpy.data.images if i.name.split(".png")[0] == path.stem and i.filepath
                      and Path(bpy.path.abspath(i.filepath)).parent == path.parent), None)
        if image is None:
            image = bpy.data.images.load(str(path), check_existing=False)
            image.pack()
        image.colorspace_settings.name = "sRGB"
        masks[number] = image
    if BEFORE not in body:
        before = next((n.image for n in mask_nodes(body)), None)
        if before is not None:
            body[BEFORE] = before
    body[MASKS] = masks
    sync(body, first=True)
    return len(masks)


def remove(rig):
    body = body_of(rig)
    if body is None or MASKS not in body:
        return
    before = body.get(BEFORE)
    for node in mask_nodes(body):
        if before is not None:
            node.image = before
    for key in (MASKS, BEFORE):
        if key in body:
            del body[key]


def showing(body):
    """The numbers of the outfits of this character that can be seen."""
    name = body.get("name")
    numbers = set()
    for obj in bpy.context.view_layer.objects:
        if obj.get("outfit") and obj.get("name") == name and obj.get("id") is not None and obj.visible_get():
            numbers.add(str(obj["id"]).zfill(2))
    return numbers


def sync(body, first=False):
    masks = body[MASKS]
    numbers = {n for n in showing(body) if n in masks}
    if len(numbers) == 1:
        image = masks[next(iter(numbers))]
    elif first:
        image = masks[sorted(numbers or masks.keys())[0]]
    else:
        return
    if image is None:
        return
    for node in mask_nodes(body):
        if node.image != image:
            node.image = image


@bpy.app.handlers.persistent
def follow(scene, depsgraph=None):
    if bpy.context.screen is not None and bpy.context.screen.is_animation_playing:
        return
    for obj in scene.objects:
        if obj.type == "MESH" and MASKS in obj:
            sync(obj)


# ---------------------------------------------------------------- changing the outfit

NAMES = "KKBridge_outfits.json"         # in the export, when KKBridge made it with several outfits
SLOTS = ("School uniform", "Going home", "Gym clothes", "Swimsuit", "Club", "Casual", "Pajamas")   # of Koikatsu


@functools.lru_cache(maxsize=32)
def names_in(folder):
    try:
        return json.loads((Path(folder) / NAMES).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def outfits(rig):
    """{number: its collections} of a character. Its hair pieces and variations are in the same ones or in others."""
    found = {}
    name = rig.get("name")
    for obj in rig.children_recursive:
        if obj.type == "MESH" and obj.get("outfit") and obj.get("name", name) == name and str(obj.get("id", "")).isdigit():
            for collection in obj.users_collection:
                found.setdefault(str(obj["id"]).zfill(2), set()).add(collection)
    return found


def outfit_name(rig, number):
    slot = int(number)
    given = next((obj["kkbridge_outfit_name"] for obj in rig.children_recursive     # clothes that KKBridge put on later
                  if obj.get("kkbridge_outfit_name") and str(obj.get("id", "")).zfill(2) == number), None)
    if given:
        return given
    return names_in(rig.get("kkbp_import_dir", "")).get(number) or (SLOTS[slot] if slot < len(SLOTS) else f"Outfit {slot + 1}")


def layers(view_layer, collections):
    def walk(layer):
        for child in layer.children:
            if child.collection in collections:
                yield child
            yield from walk(child)
    return list(walk(view_layer.layer_collection))


def shown(context, rig):
    """The numbers of the outfits that are on."""
    return [number for number, collections in sorted(outfits(rig).items())
            if any(not layer.exclude and not layer.hide_viewport for layer in layers(context.view_layer, collections))]


class show_outfit(bpy.types.Operator):
    bl_idname = "kkbp.show_outfit"
    bl_label = "Change outfit"
    bl_description = ("Shows this outfit of the character and hides the others. If you use live physics, apply it again: "
                      "each outfit has its own skirt and ribbons")
    bl_options = {"REGISTER", "UNDO"}

    number: bpy.props.StringProperty(options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        from .game_look import rig_of
        return context.mode in {"OBJECT", "POSE"} and rig_of(context) is not None

    def execute(self, context):
        from .game_look import rig_of
        rig = rig_of(context)
        mine = outfits(rig)
        if self.number not in mine:
            self.report({"ERROR"}, "This character does not have that outfit")
            return {"CANCELLED"}
        for number, collections in mine.items():
            for layer in layers(context.view_layer, collections - (mine[self.number] if number != self.number else set())):
                layer.exclude = number != self.number
                if number == self.number:
                    layer.hide_viewport = layer.collection.hide_viewport = layer.collection.hide_render = False
        context.view_layer.update()
        body = body_of(rig)
        if body is not None and MASKS in body:
            sync(body)
        return {"FINISHED"}


class KKBP_MT_outfits(bpy.types.Menu):
    bl_idname = "KKBP_MT_outfits"
    bl_label = "Outfits"

    def draw(self, context):
        from .game_look import rig_of
        rig = rig_of(context)
        now = shown(context, rig) if rig else []
        for number in sorted(outfits(rig)) if rig else ():
            self.layout.operator("kkbp.show_outfit", text=outfit_name(rig, number),
                                 icon="RADIOBUT_ON" if number in now else "RADIOBUT_OFF").number = number


def draw(layout, context):
    """A row for the import panel, when the character has several outfits."""
    from .game_look import rig_of
    rig = rig_of(context)
    if rig is None or len(outfits(rig)) < 2:
        return
    now = shown(context, rig)
    layout.menu("KKBP_MT_outfits", icon="MATCLOTH",
                text="Outfit: " + (outfit_name(rig, now[0]) if len(now) == 1 else "none" if not now else f"{len(now)} at once"))


def register():
    if follow not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(follow)


def unregister():
    if follow in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(follow)
