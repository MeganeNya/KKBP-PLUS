"""The skin follows the outfit that is showing.

Under the clothes the game does not draw the skin, so it cannot poke through when the character bends: each outfit
has a mask for the body, and KKBP's exporter saves them all (cf_m_body_AM_00.png, cf_m_body_AM_01.png...). KKBP only
used cf_m_body_AM.png, which is not there when the exported outfit is another one, and never changed it.

Here the body keeps the mask of each of its outfits, and showing one outfit puts in its mask. Showing none or several
leaves the last one. The materials stay as they are: only the image of the node changes, so playback costs nothing.
The idea comes from KKBP 2026.12.21 (MIT).
"""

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


def register():
    if follow not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(follow)


def unregister():
    if follow in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(follow)
