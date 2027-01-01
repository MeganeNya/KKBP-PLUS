"""The skin follows the outfit that is showing.

Under the clothes the game does not draw the skin, so it cannot poke through when the character bends: each outfit
has a mask for the body, and KKBP's exporter saves them all (cf_m_body_AM_00.png, cf_m_body_AM_01.png...). KKBP only
used cf_m_body_AM.png, which is not there when the exported outfit is another one, and never changed it.

Here the body keeps the mask of each of its outfits, and showing one outfit puts in its mask. Without clothes, or without
the top, which is what the masks are for, the skin is whole. Showing several leaves the last one. The materials stay as they are: only the image of the node changes, so playback costs nothing.
The idea comes from KKBP 2026.12.21 (MIT).

An outfit comes as one mesh. split() makes an object of each part of the game (top, skirt, shoes, each accessory...), so
that one can be taken off alone.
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
WHOLE = "KKBP whole skin"               # the mask that hides nothing
STUDIO_MASK = "Studio clothes mask"     # KKBridge's node for the mask, in its Cycles looks
PART = "kkbp_part"                      # on a material: the part of the outfit it is from; on a mesh: the only one it has
TOP = "Top"
HAS_TOP = "kkbp_part_has_top"           # on a part: it is known which one of its outfit is the top
PARTS = {"ct_clothesTop": TOP, "ct_clothesBot": "Bottom", "ct_bra": "Bra", "ct_shorts": "Underwear", "ct_gloves": "Gloves",
         "ct_panst": "Pantyhose", "ct_socks": "Socks", "ct_shoes_inner": "Indoor shoes", "ct_shoes_outer": "Shoes"}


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
    mark_parts(rig, folder)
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
    """The numbers of the outfits of this character that can be seen and cover the skin: the ones with their top on."""
    name = body.get("name")
    numbers = set()
    for obj in bpy.context.view_layer.objects:
        if obj.get("outfit") and obj.get("name") == name and obj.get("id") is not None and obj.visible_get() \
                and (obj.get(PART, TOP) == TOP or not obj.get(HAS_TOP)):
            numbers.add(str(obj["id"]).zfill(2))
    return numbers


def whole_skin():
    image = bpy.data.images.get(WHOLE)
    if image is None:
        image = bpy.data.images.new(WHOLE, 8, 8)
        image.generated_color = (1.0, 1.0, 1.0, 1.0)
    return image


def sync(body, first=False):
    masks = body[MASKS]
    seen = showing(body)
    numbers = {n for n in seen if n in masks}
    if len(numbers) == 1:
        image = masks[next(iter(numbers))]
    elif first:
        image = masks[sorted(numbers or masks.keys())[0]]
    elif not seen:
        image = whole_skin()
    else:
        return
    if image is None:
        return
    for node in mask_nodes(body):
        if node.image != image:
            node.image = image
    bare = image.name.startswith(WHOLE)
    for material in body.data.materials:
        for node in material.node_tree.nodes if material and material.node_tree else ():
            if node.label == STUDIO_MASK and node.mute != bare:
                node.mute = bare


@bpy.app.handlers.persistent
def follow(scene, depsgraph=None):
    if bpy.context.screen is not None and bpy.context.screen.is_animation_playing:
        return
    for obj in scene.objects:
        if obj.type == "MESH" and MASKS in obj:
            sync(obj)


# ---------------------------------------------------------------- the parts of an outfit

def part_name(path, renderer):
    """What a renderer of the game is, from its place in the character: None if it is not clothes."""
    steps = path.split("/")
    for step in steps:
        if step in PARTS:
            return PARTS[step]
        if step.startswith("ca_slot") and step[7:].isdigit():       # the game counts them from 1
            thing = re.sub(r"\s+-?\d+$|\(Clone\)", "", renderer).strip(" _")
            return f"Accessory {int(step[7:]) + 1:02d} · {thing}"
    return None


def mark_parts(rig, folder):
    """Writes on each material of the clothes which part it is, from the export: the file is not needed later."""
    try:
        listed = json.loads((Path(folder) / "KK_SMRData.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return 0
    known, loose, first = {}, {}, {}        # loose: without the number, which is another one in each export
    for entry in listed:
        name = part_name(entry.get("SMRPath", ""), entry.get("SMRName", ""))
        slot = entry.get("SMRPath", "").partition("ca_slot")[2].partition("/")[0]
        if name and slot:       # an accessory can have several pieces: they go together, with the name of the first
            name = first.setdefault((entry.get("CoordinateType"), slot), name)
        for material in entry.get("SMRMaterialNames", ()) if name else ():
            known.setdefault(material, name)
            loose.setdefault(re.sub(r" -?\d+$", "", material), set()).add(name)
    count = 0
    for obj in rig_meshes(rig):
        for slot in obj.material_slots if obj.get("outfit") is not None else ():
            material = slot.material
            if material is None or PART in material:
                continue
            name = next((known[text] for text in names_of(material) if text in known), None)
            if name is None:
                plain = (loose.get(re.sub(r" -?\d+$", "", text), ()) for text in names_of(material))
                name = next((next(iter(names)) for names in plain if len(names) == 1), None)
            if name:
                material[PART] = name
                count += 1
    return count


def names_of(material):
    """The names that a material can have in the export. KKBP writes "KK " in front, and what it is for behind."""
    yield material.name
    for text in (str(material.get("name", "")), str(material.get("id", "")), material.name.removeprefix("KK ")):
        yield text
        yield re.sub(r"\.\d{3}$", "", text)


def part_of(material):
    """The part of a material, also of the copies that a look makes."""
    while material is not None:
        if PART in material:
            return material[PART]
        source = material.get("kk_material_origen")
        material = source if isinstance(source, bpy.types.Material) and source != material else None
    return None


def split(context, meshes):
    """One object for each part of these meshes. Every one keeps the bones, the shapes, the modifiers and the materials of
    the whole outfit. Returns the parts."""
    made = []
    for obj in meshes:
        slots = [part_of(slot.material) or re.sub(r"^KK (\w+_m_)?| -?\d+(\.\d+)?$", "", slot.material.name).replace("_", " ").strip()
                 if slot.material else "Rest" for slot in obj.material_slots]
        used = {polygon.material_index for polygon in obj.data.polygons}
        parts = list(dict.fromkeys(name for index, name in enumerate(slots) if index in used))
        if len(parts) < 2:
            if parts:
                obj[PART] = parts[0]
            made.append(obj)
            continue
        base = obj.name
        for other in context.selected_objects:
            other.select_set(False)
        context.view_layer.objects.active = obj
        obj.select_set(True)
        for name in parts[1:]:
            chosen = [index for index, part in enumerate(slots) if part == name]
            before = set(context.view_layer.objects)
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.reveal(select=False)
            bpy.ops.mesh.select_mode(type="FACE")
            bpy.ops.mesh.select_all(action="DESELECT")
            bpy.ops.object.mode_set(mode="OBJECT")
            faces = [polygon.material_index in chosen for polygon in obj.data.polygons]
            obj.data.polygons.foreach_set("select", faces)
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.separate(type="SELECTED")
            bpy.ops.object.mode_set(mode="OBJECT")
            for piece in set(context.view_layer.objects) - before:
                piece[PART], piece.name = name, f"{name} · {base}"
                piece.select_set(False)
                made.append(piece)
        obj[PART], obj.name = parts[0], f"{parts[0]} · {base}"
        made.append(obj)
    if any(obj[PART] == TOP for obj in made if PART in obj):
        for obj in made:
            obj[HAS_TOP] = True
    return made


def export_of(context, rig):
    """The folder it was imported from. The panel only remembers the last one, so it has to be of this character."""
    options = context.scene.kkbp
    folder = rig.get("kkbp_import_dir", "") or (options.import_dir if options.character_name == rig.get("name") else "")
    return bpy.path.abspath(folder) if folder else ""


def worn(context, rig):
    """The meshes of the outfit that is on, without its hidden variations."""
    return [obj for obj in rig_meshes(rig) if obj.get("outfit") and obj.name in context.view_layer.objects and
            (obj.visible_get() or PART in obj and any(not layer.exclude for layer in layers(context.view_layer, set(obj.users_collection))))]


class split_outfit(bpy.types.Operator):
    bl_idname = "kkbp.split_outfit"
    bl_label = "Split into parts"
    bl_description = ("Makes one object of each part of the outfit that is on: top, skirt, shoes, each accessory... Then you can "
                      "take one off, for example a tail")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        from .game_look import rig_of
        return context.mode == "OBJECT" and rig_of(context) is not None

    def execute(self, context):
        from .game_look import rig_of
        rig = rig_of(context)
        meshes = [obj for obj in worn(context, rig) if PART not in obj]
        if not meshes:
            self.report({"ERROR"}, "Show the outfit first. If it is already in parts, click one and delete it")
            return {"CANCELLED"}
        mark_parts(rig, export_of(context, rig))
        parts = split(context, meshes)
        rig.select_set(True)
        context.view_layer.objects.active = rig
        self.report({"INFO"}, f"{len(parts)} parts")
        return {"FINISHED"}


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
    row = layout.row(align=True)
    row.operator("kkbp.split_outfit", text="", icon="MOD_EXPLODE")
    row.menu("KKBP_MT_outfits", icon="MATCLOTH",
             text="Outfit: " + (outfit_name(rig, now[0]) if len(now) == 1 else "none" if not now else f"{len(now)} at once"))


def register():
    if follow not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(follow)


def unregister():
    if follow in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(follow)
