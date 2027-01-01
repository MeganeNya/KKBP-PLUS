"""Put clothes of Koikatsu on a character: an outfit dragged from the asset library, or a clothes file.

CharaStudio puts them on and exports them, and KKBP imports that in a Blender apart, as with a card. What is worn depends
on the character:
  one of Koikatsu    its own card, so the clothes come already with its body; they stay as one more of its outfits
  any other          an average body (mannequin.png), and dress_fit.py takes the clothes to the shape of this one
Everything else of that export is thrown away. Then the clothes get the style that the character has.
"""
import json
import re
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

from . import open_scene, character_kkbp, character_showcase, drop, export_cards, gallery, character_toon, character_pbr

CLOTHES = 'kkbridge_clothes'            # on the collection of an outfit of the library: its clothes file
INSIDE = 'kkbridge_clothes_inside'      # the same, from UserData/coordinate
CARD = 'kkbridge_card'                  # on a rig: the card it is from
NAME = 'kkbridge_outfit_name'           # on the meshes of an outfit that was put on
FACES = 'kkbridge_faces'                # on that collection: how many faces the whole outfit has
SEEN = 'kkbridge_clothes_seen'          # on the rig: the clothes that its skin was last hidden for
WORN = 'kkbridge_outfit'                # on the collection of an outfit of a character that is not from Koikatsu: its number
MANNEQUIN = Path(__file__).with_name('mannequin.png')
BODY = 'body'
MASKS, MASK_BEFORE = 'kkbp_outfit_masks', 'kkbp_outfit_masks_before'      # of KKBP (outfit_skin.py), on the body
PHYSICS = ('KK_DynamicBoneData.json', 'KK_DynamicBoneColliderData.json')
FAR = 0.6                               # metres from a character to where the outfit was dropped
KINDS = ('objects', 'meshes', 'armatures', 'collections', 'materials', 'node_groups', 'images', 'textures', 'texts', 'actions',
         'curves', 'lights', 'cameras', 'shape_keys')


# ---------------------------------------------------------------- on whom

def from_koikatsu(rig):
    """KKBP marks the body, and the skeleton keeps bones of the game. IMPORT_DIR is no use here: the characters that come in
    with KKBP's own import button do not have it."""
    return any(obj.get(BODY) for obj in rig.children_recursive) and any(bone.name.startswith('cf_') for bone in rig.data.bones)


def characters(scene):
    """The skeletons of the scene that move a mesh and can be seen."""
    moved = {obj.find_armature() for obj in scene.objects if obj.type == 'MESH'} - {None}
    return [rig for rig in moved if rig.name in scene.objects and rig.visible_get()
            or any(child.type == 'MESH' and child.visible_get() for child in rig.children_recursive)]


def distance(rig, point):
    """From a point to the bones of a character, as it is posed now."""
    inside = rig.matrix_world.inverted() @ point
    near = min(((bone.head + bone.tail) / 2 - inside).length for bone in rig.pose.bones if bone.bone.use_deform)
    return near * max(abs(side) for side in rig.matrix_world.to_scale())


def target(context, point=None):
    """The character at that place; without a place, or far from all, the selected one or the only one."""
    rigs = [rig for rig in characters(context.scene) if any(bone.use_deform for bone in rig.data.bones)]
    if point is not None and rigs:
        closest = min(rigs, key=lambda rig: distance(rig, point))
        if distance(closest, point) < FAR:
            return closest
    active = context.view_layer.objects.active
    chosen = active if active and active.type == 'ARMATURE' else active.find_armature() if active and active.type == 'MESH' else None
    return chosen if chosen in rigs else rigs[0] if len(rigs) == 1 else None


# ---------------------------------------------------------------- the order

class Dressing:
    """An outfit on its way. For export_cards.py and drop.py it is a batch of one card, which nobody lists nor keeps."""
    listed = False
    waiting, now = [], None

    def __init__(self, rig, name, clothes, settings):
        self.rig, self.name, self.clothes, self.settings = rig.name, name, clothes, settings

    def end(self, item, error=None, note=''):
        if error:
            drop.Work.say(f'{self.name}: {error}', 'ERROR')
            drop.popup(self.name, str(error))
            return
        Dressing.waiting.append({'batch': self, 'name': item['name'], 'folder': Path(item['folder']), 'fresh': 'talk' in item})
        if not bpy.app.timers.is_registered(step):
            bpy.app.timers.register(step, first_interval=0.1, persistent=True)


def put_on(context, clothes, rig, name=None):
    """Start it. ValueError with what to tell the user."""
    clothes = Path(clothes)
    if not clothes.is_file():
        raise ValueError(f'the clothes file is not there any more: {clothes}')
    name = name or export_cards.coordinate_name(clothes)
    adder = open_scene.add_character_module()
    if adder is None:
        raise ValueError('enable KKBP, which imports the clothes')
    if from_koikatsu(rig):
        card = Path(rig.get(CARD, ''))
        if not card.is_file():
            raise LookupError(f'Which card is {rig.get("name") or rig.name} from?')
    else:
        from . import dress_fit
        problem = dress_fit.problem(rig)
        if problem:                     # before CharaStudio works for nothing
            raise ValueError(problem)
        card = MANNEQUIN
    root = drop.game_of(clothes, context)
    if root is None:
        raise ValueError('the folder of the game was not found')
    settings = {key: getattr(context.scene.kkbp, key) for key in adder.SETTINGS if hasattr(context.scene.kkbp, key)}
    drop.Work.add(card=card, root=root, name=name, several=True, outfits=[(0, str(clothes), name)],
                  batch=Dressing(rig, name, clothes, settings))
    drop.Work.say(f'{name}, on {rig.name}: waiting for CharaStudio…')


def start(context, clothes, rig, name=None, report=None):
    """put_on, telling what goes wrong; and asking for the card when it is not known."""
    try:
        if rig is None:
            raise ValueError('drop it on a character, or select one first')
        put_on(context, clothes, rig, name)
    except LookupError as error:
        text, place = error.args[0], {'rig': rig.name, 'clothes': str(clothes)}

        def draw(menu, _context):
            menu.layout.operator_context = 'INVOKE_DEFAULT'
            menu.layout.label(text='CharaStudio puts the clothes on that card, so they come with its body.')
            row = menu.layout.operator(KKBRIDGE_OT_card_of.bl_idname, icon='FILE_IMAGE')
            row.rig, row.clothes = place['rig'], place['clothes']
        bpy.app.timers.register(lambda: drop.show(draw, text, 'QUESTION'), first_interval=0.1)
    except (ValueError, OSError) as error:
        drop.Work.say(f'{name or Path(clothes).stem}: {error}', 'ERROR')
        if report:
            report({'ERROR'}, str(error))
        else:
            drop.popup(name or Path(clothes).stem, str(error))


def step():
    """KKBP imports it apart, and then it goes on the character; a timer of Blender."""
    item = Dressing.now
    try:
        if item is None:
            if not Dressing.waiting:
                return None
            item = Dressing.now = Dressing.waiting.pop(0)
            item['began'] = drop.time.monotonic()
            export_cards.shelf_import(item)
        else:
            drop.Work.message = f'{item["batch"].name}: KKBP is preparing it… {int(drop.time.monotonic() - item["began"])} s'
            drop.Work.until = drop.time.monotonic() + drop.SHOWN
            result = export_cards.import_result(item)
            if result is None:
                return 1.0
            arrive(bpy.context, item, result)
            clean(item)
    except Exception as error:
        if not isinstance(error, (ValueError, RuntimeError)):
            export_cards.traceback.print_exc()
        drop.Work.say(f'{item["batch"].name}: {error}', 'ERROR')
        drop.popup(item['batch'].name, str(error))
        clean(item)
    drop.redraw()
    return 1.0


def cancel():
    for item in Dressing.waiting:
        clean(item)
    Dressing.waiting.clear()
    if Dressing.now:
        if Dressing.now.get('process'):
            Dressing.now['process'].kill()
            Dressing.now['process'].wait()
        clean(Dressing.now)


def clean(item):
    if item.get('work'):
        drop.shutil.rmtree(item['work'], ignore_errors=True)
    if item['fresh']:
        drop.forget(item['folder'])
    if item is Dressing.now:
        Dressing.now = None


# ---------------------------------------------------------------- it arrives

def everything():
    return {kind: set(getattr(bpy.data, kind)) for kind in KINDS if hasattr(bpy.data, kind)}


def arrive(context, item, result):
    batch, scene = item['batch'], context.scene
    rig = scene.objects.get(batch.rig)
    if rig is None:
        raise ValueError(f'{batch.rig} is not in the scene any more')
    if context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    before, frame = everything(), scene.frame_current
    with bpy.data.libraries.load(str(item['work'] / 'character.blend'), link=False) as (_source, into):
        into.collections = [result['collection']]
    top = into.collections[0]
    scene.collection.children.link(top)
    context.view_layer.update()
    try:
        first = next(obj for obj in top.all_objects if obj.type == 'ARMATURE' and obj.get('rig'))
        meshes = [obj for obj in top.all_objects if obj.type == 'MESH' and str(obj.get('id', '')).isdigit()]
        if not any(obj.get('outfit') for obj in meshes):
            raise ValueError('that file has no clothes')
        for image in set(bpy.data.images) - before['images']:
            if image.source == 'FILE' and not image.packed_file and image.has_data:
                image.pack()            # its export is deleted
        style = style_of(scene, rig)
        if from_koikatsu(rig):
            number = add_outfit(context, rig, top, first, meshes, batch.name, item['folder'])
            note = restyle(context, rig, style)
        else:
            number = fit_outfit(context, rig, top, first, [obj for obj in meshes if obj.get('outfit')], batch.name, style)
            note = restyle(context, rig, style) if style not in (None, 'PBR') else ''
        wear(context, rig, number)
    finally:
        scene.frame_set(frame)
        keep = {obj for obj in top.all_objects if obj.find_armature() == rig} if top else set()
        for obj in [obj for obj in top.all_objects if obj not in keep]:
            bpy.data.objects.remove(obj)
        for collection in [*top.children_recursive, top]:
            if collection.name in bpy.data.collections and not collection.all_objects:
                bpy.data.collections.remove(collection)
        left_over(before)
    select(context, rig)
    bpy.ops.ed.undo_push(message=f'Put on {batch.name}')
    drop.Work.say(f'{batch.name} is on {rig.name}, in {int(drop.time.monotonic() - item["began"])} s. {note}'.strip())


def left_over(before):
    """Delete what came with the clothes and nobody uses. What was in the file is not touched."""
    for _ in range(6):
        gone = [item for kind, old in before.items() if kind != 'shape_keys' for item in set(getattr(bpy.data, kind)) - old
                if item.users - bool(item.use_fake_user) <= 0]
        if not gone:
            return
        bpy.data.batch_remove(gone)


def select(context, rig):
    context.view_layer.update()             # some objects were just removed
    for obj in context.view_layer.objects:
        if obj.select_get():
            obj.select_set(False)
    if context.view_layer.objects.get(rig.name):
        rig.select_set(True)
        context.view_layer.objects.active = rig


def base_name(collection):
    return re.sub(r'\.\d{3}$', '', collection.name)


# ---------------------------------------------------------------- a character of Koikatsu: one more outfit

def add_outfit(context, rig, top, first, meshes, name, folder):
    """The clothes were made with its own card: they only have to change skeleton. Returns the number of the outfit."""
    own = [obj for obj in rig.children_recursive if obj.type == 'MESH' and str(obj.get('id', '')).isdigit()]
    number = f'{max((int(obj["id"]) for obj in own), default=-1) + 1:02d}'
    renamed = add_bones(context, rig, first, {group.name for obj in meshes for group in used_groups(obj)})
    home = next((parent for parent in (context.scene.collection, *context.scene.collection.children_recursive)
                 if any(child.name.startswith('Outfit') and any(obj in own for obj in child.all_objects) for child in parent.children)),
                context.scene.collection)
    moved = {}
    for obj in meshes:
        for group in obj.vertex_groups:
            if group.name in renamed:
                group.name = renamed[group.name]
        back = obj.matrix_parent_inverse.copy()
        obj.parent = rig
        obj.matrix_parent_inverse = back
        for modifier in obj.modifiers:
            if getattr(modifier, 'object', None) == first:
                modifier.object = rig
        obj['name'], obj['id'], obj['coord'], obj[NAME] = rig.get('name', ''), number, number, name
        obj.name = re.sub(r'\.\d{3}$', '', obj.name).replace('Outfit 00', f'Outfit {number}').replace(first.get('name', '\0'), rig.get('name', ''))
        for collection in list(obj.users_collection):
            if collection not in moved:
                label = base_name(collection).replace('Outfit 00', f'Outfit {number}').replace(first.get('name', '\0'), rig.get('name', ''))
                moved[collection] = bpy.data.collections.new(label)
                home.children.link(moved[collection])
            collection.objects.unlink(obj)
            moved[collection].objects.link(obj)
    masks(rig, first, number, own)
    physics(rig, folder, number, renamed)
    return number


def used_groups(obj):
    used = {cell.group for vertex in obj.data.vertices for cell in vertex.groups if cell.weight > 0}
    return [group for group in obj.vertex_groups if group.index in used]


def add_bones(context, rig, first, used):
    """The bones that the character does not have: the ones of the accessories. Returns {name: new name} of the ones that
    are there with that name but are another thing."""
    mine, theirs, known, missing = rig.data.bones, first.data.bones, {}, []

    def same(bone):
        if bone.name not in known:
            twin = mine.get(bone.name)
            known[bone.name] = twin is not None and (twin.matrix_local.translation - bone.matrix_local.translation).length < 2e-3 \
                and (bone.parent.name if bone.parent else '') == (twin.parent.name if twin.parent else '') \
                and (bone.parent is None or same(bone.parent))
        return known[bone.name]
    for name in used:
        chain, bone = [], theirs.get(name)
        while bone is not None and not same(bone):
            chain.append(bone)
            bone = bone.parent
        missing += [bone for bone in reversed(chain) if bone not in missing]
    if not missing:
        return {}
    context.view_layer.objects.active = rig
    hidden, rig.hide_viewport = rig.hide_viewport, False
    veiled = rig.hide_get()
    rig.hide_set(False)
    bpy.ops.object.mode_set(mode='EDIT')
    names = {}
    try:
        edit = rig.data.edit_bones
        mirror, rig.data.use_mirror_x = rig.data.use_mirror_x, False
        for bone in missing:
            new = edit.new(bone.name)
            names[bone.name] = new.name
            new.head, new.tail = (0, 0, 0), (0, max(bone.length, 1e-3), 0)
            new.matrix = bone.matrix_local
            new.parent = edit.get(names.get(bone.parent.name, bone.parent.name)) if bone.parent else None
            new.use_deform, new.inherit_scale = bone.use_deform, bone.inherit_scale
            for collection in bone.collections:
                twin = rig.data.collections_all.get(collection.name)
                if twin:
                    twin.assign(new)
        rig.data.use_mirror_x = mirror
    finally:
        bpy.ops.object.mode_set(mode='OBJECT')
        rig.hide_set(veiled)
        rig.hide_viewport = hidden
    for old, new in names.items():
        for constraint in first.pose.bones[old].constraints:
            copy = rig.pose.bones[new].constraints.new(constraint.type)
            for prop in constraint.bl_rna.properties:
                if not prop.is_readonly and prop.identifier not in ('target', 'subtarget'):
                    setattr(copy, prop.identifier, getattr(constraint, prop.identifier))
            if getattr(constraint, 'target', None) == first:
                copy.target = rig
                if hasattr(copy, 'subtarget'):
                    copy.subtarget = names.get(constraint.subtarget, constraint.subtarget)
    return {old: new for old, new in names.items() if old != new}


def masks(rig, first, number, own):
    """The skin that the game hides under this outfit, for KKBP's outfit_skin.py."""
    mine, theirs = (next((obj for obj in side.children_recursive if obj.get(BODY)), None) for side in (rig, first))
    new = dict(theirs[MASKS].items()) if theirs and MASKS in theirs else {}
    image = new.get('00') or next(iter(new.values()), None) or (theirs and mask_image(theirs))
    if mine is None or image is None:
        return
    now = mask_image(mine)
    known = dict(mine[MASKS].items()) if MASKS in mine else {f'{int(obj["id"]):02d}': now for obj in own if now}
    if MASK_BEFORE not in mine and now:
        mine[MASK_BEFORE] = now
    mine[MASKS] = {**known, number: image}


def mask_image(body):
    for material in body.data.materials:
        node = material.node_tree.nodes.get('_AM.png') if material and material.node_tree else None
        if node is not None and node.type == 'TEX_IMAGE' and node.image:
            return node.image
    return None


def physics(rig, folder, number, renamed):
    """Its skirts and ribbons, with the data that travels in the file. An export in the computer is not changed."""
    if drop.KEPT not in rig:
        return
    home = Path(rig.get(drop.IMPORT_DIR, ''))
    if not home.is_dir() or Path(bpy.app.tempdir) not in home.parents:
        return
    plain = {re.sub(r'^(DEF|ORG)-', '', old): re.sub(r'^(DEF|ORG)-', '', new) for old, new in renamed.items()}

    def change(value):
        if isinstance(value, list):
            return [change(one) for one in value]
        if isinstance(value, dict):
            return {key: change(one) for key, one in value.items()}
        return plain.get(value, value) if isinstance(value, str) else value
    for file in PHYSICS:
        try:
            old, new = (json.loads((side / file).read_text(encoding='utf-8-sig')) for side in (home, folder))
        except (OSError, ValueError):
            continue
        if isinstance(old, list) and isinstance(new, list):
            old += [{**change(entry), 'CoordinateType': int(number)} for entry in new if isinstance(entry, dict)]
            (home / file).write_text(json.dumps(old, ensure_ascii=False), encoding='utf-8')
    before = rig[drop.KEPT]
    drop.keep_data(rig, home)
    if isinstance(before, bpy.types.Text) and before.users == 0:
        bpy.data.texts.remove(before)


# ---------------------------------------------------------------- any other character

def fit_outfit(context, rig, top, first, clothes, name, style):
    from . import dress_fit
    worn = [int(collection[WORN]) for collection in outfits_of(rig)]
    number = f'{max(worn, default=0) + 1:02d}'
    wear(context, rig, None)                # measured with its own clothes
    body = next(obj for obj in top.all_objects if obj.get(BODY))
    report = dress_fit.fit(clothes, body, first, rig, number)
    print('KKBridge clothes:', name, report)
    collection = bpy.data.collections.new(f'{name} · {rig.name}')
    collection[WORN], collection[NAME] = number, name
    next((parent for parent in rig.users_collection), context.scene.collection).children.link(collection)
    if style is not None:                   # KKBP's are drawn: next to the materials of most characters they look flat
        character_pbr.to_pbr(clothes, unity_relief=True)
    for obj in clothes:
        obj.name, obj['name'], obj[NAME] = f'{name} · {rig.name}', rig.name, name
        for old in list(obj.users_collection):
            old.objects.unlink(obj)
        collection.objects.link(obj)
        for key in ('outfit', 'id', 'coord'):
            if key in obj:
                del obj[key]
    return number


def outfits_of(rig):
    """The outfits that a character that is not from Koikatsu was given."""
    found = {collection for obj in rig.children_recursive if obj.type == 'MESH' for collection in obj.users_collection if WORN in collection}
    return sorted(found, key=lambda collection: collection[WORN])


def worn_by(rig):
    """The number of the one it has on, or None."""
    return next((collection[WORN] for collection in outfits_of(rig) if not collection.hide_viewport), None)


def wear(context, rig, number):
    """Change to one of its outfits; None is its own clothes, of a character that is not from Koikatsu."""
    if from_koikatsu(rig):
        select(context, rig)
        if hasattr(bpy.types, 'KKBP_OT_show_outfit'):
            bpy.ops.kkbp.show_outfit(number=number)
        return
    from . import dress_fit
    for collection in outfits_of(rig):
        collection.hide_viewport = collection.hide_render = collection[WORN] != number
    dress_fit.wear([obj for obj in context.scene.objects if obj.type == 'MESH' and obj.find_armature() == rig], number)
    context.view_layer.update()


# ---------------------------------------------------------------- the skin under the clothes

def left_of(rig, number):
    """[(mesh, it is seen)] of what is left of an outfit, without its ink lines, and if that is all of it."""
    from . import character_outline as contorno
    collection = next((item for item in outfits_of(rig) if item[WORN] == number), None)
    meshes = [obj for obj in collection.objects if obj.type == 'MESH' and contorno.SOURCE not in obj] if collection else []
    parts = [(obj, obj.visible_get() and not obj.hide_render) for obj in meshes]
    total = sum(len(obj.data.polygons) for obj in meshes)
    return collection, parts, total


def clothes_now(rig):
    """What a character has on, in one text: when it changes, the skin under the clothes has to be looked at again."""
    number = worn_by(rig)
    _collection, parts, total = left_of(rig, number)
    return f'{number} {total} ' + ' '.join(sorted(obj.name for obj, on in parts if on)) if outfits_of(rig) else ''


def skin_follows(scene, rig):
    """The skin is seen again where its clothes were taken off, hidden or deleted. Without any outfit left it is as it was
    before, with its own clothes."""
    from . import dress_fit
    meshes = [obj for obj in scene.objects if obj.type == 'MESH' and obj.find_armature() == rig
              and not any(WORN in collection for collection in obj.users_collection)]
    number = worn_by(rig)
    if not outfits_of(rig):
        dress_fit.wear(meshes, None)
    elif number is not None:
        collection, parts, total = left_of(rig, number)
        collection[FACES] = max(total, collection.get(FACES, 0))
        dress_fit.uncover(rig, meshes, parts, number, total == collection[FACES] and all(on for _obj, on in parts))
    rig[SEEN] = clothes_now(rig)


def dressed(scene):
    """The characters, not from Koikatsu, that have skin hidden under clothes of ours."""
    from . import dress_fit
    return {obj.find_armature() for obj in scene.objects if obj.type == 'MESH' and dress_fit.COVERED in obj.modifiers} - {None}


def look_again():
    context = bpy.context
    if context.mode == 'OBJECT':
        for rig in dressed(context.scene):
            if rig.get(SEEN) != clothes_now(rig):
                skin_follows(context.scene, rig)


@bpy.app.handlers.persistent
def follow(scene, _depsgraph=None):
    """Clothes are also hidden or deleted by hand. The change is made a moment later, out of Blender's own update."""
    screen = bpy.context.screen
    if screen is None or screen.is_animation_playing or bpy.context.mode != 'OBJECT' or bpy.app.timers.is_registered(look_again):
        return
    if any(rig.get(SEEN) != clothes_now(rig) for rig in dressed(scene)):
        bpy.app.timers.register(look_again, first_interval=0.05)


def register_props():
    bpy.app.handlers.depsgraph_update_post.append(follow)


def unregister_props():
    handlers = bpy.app.handlers.depsgraph_update_post
    for old in list(handlers):
        if getattr(old, '__name__', '') == 'follow' and getattr(old, '__module__', '') == __name__:
            handlers.remove(old)
    if bpy.app.timers.is_registered(look_again):
        bpy.app.timers.unregister(look_again)


# ---------------------------------------------------------------- the style

def style_of(scene, rig):
    """The style of the panel that a character has now, or None with KKBP's materials: the new clothes take it. One that is
    not from Koikatsu has a style once it was put on its clothes; before that they are like its own materials, drawn or not."""
    kind = rig.get(character_toon.STYLE)
    if kind is not None:
        return kind[0] if kind[0] in character_showcase.FINISHED else \
            character_toon.ARTIST if kind[-1] == character_toon.ARTIST else 'ANIME'
    if not from_koikatsu(rig):
        return None if is_drawn(rig) else 'PBR'
    return 'PBR' if any(slot.material and character_pbr.ORIGINAL in slot.material
                        for obj in character_pbr.rig_meshes(scene, rig) for slot in obj.material_slots) else None


def is_drawn(rig):
    """Is most of its own surface like a drawing, with steps of light instead of real light? Eyes and brows that are only
    painted do not decide."""
    known = {}

    def kinds(tree):
        if tree not in known:
            known[tree] = set()
            for node in tree.nodes:
                known[tree] |= kinds(node.node_tree) if node.type == 'GROUP' and node.node_tree else {node.type}
        return known[tree]
    given = {obj for collection in outfits_of(rig) for obj in collection.objects}
    drawn = whole = 0.
    for obj in rig.children_recursive:
        if obj.type != 'MESH' or obj in given or not obj.visible_get():
            continue
        area, index = np.empty(len(obj.data.polygons), np.float32), np.empty(len(obj.data.polygons), np.int32)
        obj.data.polygons.foreach_get('area', area)
        obj.data.polygons.foreach_get('material_index', index)
        size = obj.matrix_world.median_scale ** 2
        for number, slot in enumerate(obj.material_slots):
            if slot.material is None or slot.material.node_tree is None:
                continue
            found, part = kinds(slot.material.node_tree), float(area[index == number].sum()) * size
            whole += part
            if 'SHADERTORGB' in found or 'EMISSION' in found and not any(
                    kind.startswith('BSDF_') and kind != 'BSDF_TRANSPARENT' for kind in found):
                drawn += part
    return drawn > whole / 2


def restyle(context, rig, style):
    """The new outfit comes with KKBP's materials: the character gets its style again, whole."""
    if style is None:
        return ''
    settings = context.scene.kkbridge_escenario
    before, settings.character_style = settings.character_style, style
    try:
        bpy.ops.kkbridge.character_anime('EXEC_DEFAULT', rig=rig.name)
    except RuntimeError as error:
        return f'Its style could not be put on: {error}'
    finally:
        settings.character_style = before
    return ''


# ---------------------------------------------------------------- dragged from the library

def dropped(full_name):
    """An outfit of the library is only its picture and the place of its file: it goes on the character where it fell."""
    found = drop.out_of_library(full_name, CLOTHES, INSIDE, 'coordinate')
    if found is None:
        return
    context, (path, name, point) = bpy.context, found
    start(context, path, target(context, point), name)


# ---------------------------------------------------------------- the panel

class KKBRIDGE_OT_card_of(bpy.types.Operator):
    bl_idname = 'kkbridge.card_of'
    bl_label = 'Choose its card'
    bl_description = 'The card this character was made from. It is remembered in the file'
    bl_options = {'INTERNAL'}

    filepath: bpy.props.StringProperty(subtype='FILE_PATH', options={'HIDDEN', 'SKIP_SAVE'})
    filter_glob: bpy.props.StringProperty(default='*.png', options={'HIDDEN'})
    filter_folder: bpy.props.BoolProperty(default=True, options={'HIDDEN'})
    display_type: bpy.props.EnumProperty(items=(('THUMBNAIL', 'Pictures', ''),), options={'HIDDEN', 'SKIP_SAVE'})
    rig: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    clothes: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def invoke(self, context, _event):
        roots = export_cards.other_take.export_roots(context)
        folder = roots[0].parent / 'UserData' / 'chara' / 'female' if roots else None
        if folder and folder.is_dir():
            self.filepath = str(folder) + '/'
        self.display_type = 'THUMBNAIL'
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        rig = context.scene.objects.get(self.rig)
        try:
            export_cards.read_card(self.filepath)
        except (ValueError, OSError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        if rig is None:
            return {'CANCELLED'}
        rig[CARD] = self.filepath
        start(context, self.clothes, rig, report=self.report)
        return {'FINISHED'}


class KKBRIDGE_OT_put_on(bpy.types.Operator):
    bl_idname = 'kkbridge.put_on'
    bl_label = 'Put on clothes'
    bl_description = ('Choose an outfit of Koikatsu by its picture and CharaStudio, which must be open, puts it on the selected '
                      'character. It can be of Koikatsu or not')
    bl_options = {'INTERNAL'}

    filepath: bpy.props.StringProperty(subtype='FILE_PATH', options={'HIDDEN', 'SKIP_SAVE'})
    filter_glob: bpy.props.StringProperty(default='*.png', options={'HIDDEN'})
    filter_folder: bpy.props.BoolProperty(default=True, options={'HIDDEN'})
    display_type: bpy.props.EnumProperty(items=(('THUMBNAIL', 'Pictures', ''),), options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return context.mode in {'OBJECT', 'POSE'} and target(context) is not None and not working()

    def invoke(self, context, _event):
        roots = export_cards.other_take.export_roots(context)
        folder = roots[0].parent / 'UserData' / 'coordinate' if roots else None
        if folder and folder.is_dir():
            self.filepath = str(folder) + '/'
        self.display_type = 'THUMBNAIL'
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        start(context, bpy.path.abspath(self.filepath), target(context), report=self.report)
        return {'FINISHED'}


class KKBRIDGE_OT_wear(bpy.types.Operator):
    bl_idname = 'kkbridge.wear'
    bl_label = 'Change clothes'
    bl_description = 'Shows this outfit on the character and puts the others away'
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    rig: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    number: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        rig = context.scene.objects.get(self.rig)
        if rig is None:
            return {'CANCELLED'}
        wear(context, rig, self.number or None)
        return {'FINISHED'}


PART = 'kkbp_part'                      # of KKBP (outfit_skin.py), on a mesh that is only one part of an outfit


def splitter():
    """KKBP's module that separates the parts, if this KKBP has it."""
    return next((module for name, module in list(drop.sys.modules.items())
                 if name.endswith('kkbp.extras.outfit_skin') and hasattr(module, 'split')), None)


def pieces(rig):
    """The parts of the outfits of a character that are not of an outfit that is put away."""
    if from_koikatsu(rig):
        shown = [obj for obj in rig.children_recursive if PART in obj and obj.get('outfit') and obj.name in bpy.context.view_layer.objects]
    else:
        now = worn_by(rig)
        shown = [obj for collection in outfits_of(rig) if collection[WORN] == now for obj in collection.objects if PART in obj]
    return sorted(shown, key=lambda obj: (str(obj[PART]).startswith('Accessory'), str(obj[PART])))


def clicked(context, parts):
    """The part that was clicked in the 3D view. With a drawn look the click can fall on its ink line, which is another object."""
    active = context.view_layer.objects.active
    if active is None or not active.select_get():
        return None
    return next((part for part in parts if active == part or any(line == active for _mesh, line in character_toon.outlines([part]))), None)


class KKBRIDGE_OT_split(bpy.types.Operator):
    bl_idname = 'kkbridge.split_outfit'
    bl_label = 'Split into parts'
    bl_description = ('Makes one object of each part of the outfit that is on: top, skirt, shoes, each accessory... '
                      'Then you can take one off, for example a tail')
    bl_options = {'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and splitter() is not None and target(context) is not None

    def execute(self, context):
        rig, module = target(context), splitter()
        style, koikatsu = style_of(context.scene, rig), from_koikatsu(rig)
        meshes = module.worn(context, rig) if koikatsu else [obj for collection in outfits_of(rig) if collection[WORN] == worn_by(rig)
                                                             for obj in collection.objects if obj.type == 'MESH']
        meshes = [obj for obj in meshes if PART not in obj]
        if not meshes:
            self.report({'ERROR'}, 'There is no outfit in one piece on this character')
            return {'CANCELLED'}
        redo = style is not None and character_toon.is_anime(rig)      # its drawn outline is made from whole meshes
        if redo:
            character_toon.restore(rig)
        module.mark_parts(rig, module.export_of(context, rig))
        count = len(module.split(context, meshes))
        if redo:
            restyle(context, rig, style)
        select(context, rig)
        self.report({'INFO'}, f'{count} parts')
        return {'FINISHED'}


class KKBRIDGE_OT_part(bpy.types.Operator):
    bl_idname = 'kkbridge.outfit_part'
    bl_label = 'Take off or put on'
    bl_description = 'Takes this part off, or puts it back. Nothing is deleted'
    bl_options = {'UNDO', 'INTERNAL'}

    name: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        obj = context.scene.objects.get(self.name)
        if obj is None:
            return {'CANCELLED'}
        off = not obj.hide_render
        for one in (obj, *(line for mesh, line in character_toon.outlines([obj]))):
            one.hide_render = one.hide_viewport = off
            if not off:
                one.hide_set(False)
        rig = obj.find_armature()
        if rig is not None and not from_koikatsu(rig):  # the body of Koikatsu follows its clothes on its own
            context.view_layer.update()
            skin_follows(context.scene, rig)
        return {'FINISHED'}


class KKBRIDGE_OT_dress_cancel(bpy.types.Operator):
    bl_idname = 'kkbridge.dress_cancel'
    bl_label = 'Stop'
    bl_description = 'The character stays as it is'
    bl_options = {'INTERNAL'}

    def execute(self, _context):
        drop.Work.waiting[:] = [item for item in drop.Work.waiting if not isinstance(item.get('batch'), Dressing)]
        if drop.Work.now and isinstance(drop.Work.now.get('batch'), Dressing):
            drop.Work.now['cancelled'] = True
        cancel()
        return {'FINISHED'}


def working():
    return bool(Dressing.now or Dressing.waiting
                or any(isinstance(item.get('batch'), Dressing) for item in [drop.Work.now or {}, *drop.Work.waiting]))


class KKBRIDGE_PT_clothes(bpy.types.Panel):
    bl_idname = 'KKBRIDGE_PT_clothes'
    bl_label = 'Clothes'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'KKBridge'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout, rig = self.layout, target(context)
        if working():
            column = layout.column(align=True)
            lines = export_cards.wrap(drop.Work.message)
            row = column.row(align=True)
            row.label(text=lines[0], icon='TIME')
            row.operator(KKBRIDGE_OT_dress_cancel.bl_idname, text='', icon='X')
            for line in lines[1:]:
                column.label(text=line)
            return
        if rig is None:
            layout.label(text='Select a character', icon='INFO')
            return
        layout.label(text=rig.name, icon='ARMATURE_DATA')
        if not from_koikatsu(rig):
            now, outfits = worn_by(rig), outfits_of(rig)
            column = layout.column(align=True)
            for number, name in [('', 'Its own clothes')] + [(item[WORN], item.get(NAME, item.name)) for item in outfits] if outfits else ():
                button = column.operator(KKBRIDGE_OT_wear.bl_idname, text=name, icon='RADIOBUT_ON' if number == (now or '') else 'RADIOBUT_OFF')
                button.rig, button.number = rig.name, number
        elif hasattr(bpy.types, 'KKBP_MT_outfits'):
            layout.menu('KKBP_MT_outfits', text='Change outfit', icon='MATCLOTH')
        layout.operator(KKBRIDGE_OT_put_on.bl_idname, icon='ADD')
        parts = pieces(rig)
        if parts:
            touched = clicked(context, parts)
            if touched is not None:
                layout.operator(KKBRIDGE_OT_part.bl_idname, text=f'{"Put back" if touched.hide_render else "Take off"}: {touched[PART]}', icon='RESTRICT_SELECT_OFF').name = touched.name
            column = layout.column(align=True)
            column.label(text='Click a part, or untick it:')
            for obj in parts:
                column.operator(KKBRIDGE_OT_part.bl_idname, text=str(obj[PART]), depress=not obj.hide_render,
                                icon='CHECKBOX_DEHLT' if obj.hide_render else 'CHECKBOX_HLT').name = obj.name
        elif splitter() is not None:
            layout.operator(KKBRIDGE_OT_split.bl_idname, icon='MOD_EXPLODE')
        layout.label(text='Or drag one from the library onto it' if context.mode == 'OBJECT' else 'To drag one, go to Object Mode')


CLASSES = (KKBRIDGE_OT_card_of, KKBRIDGE_OT_put_on, KKBRIDGE_OT_wear, KKBRIDGE_OT_split, KKBRIDGE_OT_part, KKBRIDGE_OT_dress_cancel, KKBRIDGE_PT_clothes)
