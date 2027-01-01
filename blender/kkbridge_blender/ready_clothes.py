"""Clothes of Koikatsu that are in the asset library already made: to put them on, CharaStudio is not needed.

They are made once, on an average body (mannequin.png). On a character of Koikatsu, KKBP's sliders give that body the
shape of the character, and the clothes go with it (0.2 mm from the ones that the game makes with its card). On any other
character dress_fit.py does it, as with the clothes that come straight from CharaStudio.

Many outfits bring hair. The game can give it the colours of the character (the mod Hair Accessory Customizer, "Color
Match"), but an export has them painted in its textures. So those pieces are kept without colour, with the mask that says
where each of the three colours goes, and they are painted here: with the colours of the character, or with the ones
that the outfit has of its own.

As a script, it makes the asset with what KKBP has just imported (the launcher, through launcher_library.py):
blender -b character.blend -P ready_clothes.py -- asset.json
asset.json: collection, folder (its export), library, file (clothes), inside (the same, from UserData/coordinate), name,
mode (MATCH or OWN), result (file for the answer).
"""
import json
import re
import sys
import traceback
from importlib import import_module
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix

if __name__ == '__main__':
    sys.path.append(str(Path(__file__).resolve().parent.parent))
    from kkbridge_blender import open_scene, character_library, dress, drop, export_cards, gallery
else:
    from . import open_scene, character_library, drop, export_cards, gallery

READY = 'kkbridge_ready'                # on the collection of the library: its clothes are inside
MODE = 'kkbridge_hair_mode'             # on that collection, and on the hair of a character: MATCH or OWN
HAIR = 'kkbridge_hair'                  # on a material: its light and its shadow without colour, and the mask of its colours
OWN = 'kkbridge_hair_own'               # on it: the three colours that the outfit gives it
FILTER = 'kkbp_game_colours'            # of KKBP Extras (game_colours.py), on the images that went through the game's filter
PART = 'kkbp_part'                      # of KKBP, on the materials: "Accessory 03 · its mesh"
SIZE = 1024                             # of those images: the game's own are 512 or 1024
MATCH_MOD = b'hairaccessorycustomizer'
MATERIALS, CUSTOM_HAIR = 'KK_MaterialDataComplete.json', '/ct_hair'


def extras(name):
    """A module of KKBP Extras, or None."""
    adder = open_scene.add_character_module()
    return import_module(f'{adder.__name__.rsplit(".", 1)[0]}.{name}') if adder else None


# ---------------------------------------------------------------- what the files of the game say

def accessories(file):
    """{slot: its three colours} of the hair that an outfit brings and that takes the colours of who wears it."""
    data = drop.tail(file)
    _head, at = export_cards.text(data, 4)
    _version, at = export_cards.text(data, at)
    _name, at = export_cards.text(data, at)
    at += 4                                             # size of what follows: the clothes, and then the accessories
    at += 4 + int.from_bytes(data[at:at + 4], 'little')
    parts = export_cards.unpack(data, at + 4)[0]['parts']
    found = data.find(MATCH_MOD)
    if found < 0:
        return {}
    value = export_cards.unpack(data, found + len(MATCH_MOD))[0]
    packed = value[1].get('CoordinateHairAccessories') if isinstance(value, list) and len(value) > 1 and value[1] else None
    if not packed:
        return {}
    wanted = export_cards.unpack(packed)[0]
    return {int(slot): [list(color[:3]) for color in parts[int(slot)]['color'][:3]]
            for slot, one in wanted.items() if one.get('ColorMatch') and int(slot) < len(parts)}


def hair_rows(folder):
    """(material, its three colours or None if it is not hair, whether it is of the hair of the character itself) of an export.
    That hair can bring a bow, and the accessories hair."""
    rows = gallery.read_json(Path(folder) / MATERIALS)
    for row in rows if isinstance(rows, list) else ():
        for info in row.get('MaterialInformation', ()):
            names = [name.split(' ')[0] for name in info.get('ShaderPropNames', ())]
            colors = dict(zip(names, info.get('ShaderPropColorValues', ())))
            three = [[colors.get(key, colors['_Color'])[channel] for channel in 'rgb'] for key in ('_Color', '_Color2', '_Color3')] \
                if info.get('isHair') and '_Color' in colors else None
            yield info.get('MaterialName'), three, CUSTOM_HAIR in row.get('SMRPath', '')


def colours_of(folder):
    """The three colours of the hair of the character of an export, or None."""
    return next((colors for _name, colors, own in hair_rows(folder) if own and colors), None)


def own_materials(folder):
    return {name for name, _colors, own in hair_rows(folder) if own}


# ---------------------------------------------------------------- the hair

def painted(mesh):
    """The materials of a mesh that can be painted."""
    return [slot.material for slot in mesh.material_slots if slot.material and slot.material.get(HAIR)]


def hair_of(rig, shown=False):
    return [obj for obj in rig.children_recursive if obj.type == 'MESH' and painted(obj) and (not shown or obj.visible_get())]


def pixels(image):
    data = np.empty(len(image.pixels), np.float32)
    image.pixels.foreach_get(data)
    return data.reshape(-1, 4)


def paint(rig, meshes, mode):
    """Gives those pieces the colours of the character (MATCH), or the ones of the outfit (OWN). False if the character has
    no colours that are known: then they are the outfit's."""
    hers = colours_of(rig.get(drop.IMPORT_DIR, '')) if mode == 'MATCH' else None
    colours, table, done, ready = extras('game_colours'), None, set(), {}
    for mesh in meshes:
        for material in painted(mesh):
            if material in done:
                continue
            done.add(material)
            images = material[HAIR]
            nodes = {kind: node for kind in ('light', 'dark') if (node := material.node_tree.nodes.get(f'_{kind}.png'))}
            key = (images['light'].name, tuple(material[OWN]))
            if key in ready:                            # its ink line has the same pictures
                for kind, node in nodes.items():
                    if kind in ready[key]:
                        follow(material, node, ready[key][kind])
                continue
            ready[key] = {}
            mask = pixels(images['mask'])[:, :3]
            tint = np.ones((len(mask), 3), np.float32)
            for channel, color in enumerate(hers or np.array(material[OWN], np.float32).reshape(3, 3)):
                share = mask[:, channel:channel + 1]
                tint += share * ((np.array(color, np.float32) - tint) if channel else (np.array(color, np.float32) - 1))
            for kind, node in nodes.items():
                data = pixels(images[kind])
                data[:, :3] *= tint
                if colours and images[kind].get(FILTER):
                    table = colours.table() if table is None else table
                    colours.through(table, data)
                image = node.image if node.image and node.image.get(MODE) else None
                if image is None:
                    image = bpy.data.images.new(f'{material.get("id", material.name)}_{kind}.png', *images[kind].size, alpha=True)
                    image.alpha_mode = images[kind].alpha_mode
                    image[MODE] = True
                    image[FILTER] = True
                image.pixels.foreach_set(data.ravel())
                image.update()
                image.pack()
                ready[key][kind] = image
                follow(material, node, image)
        mesh[MODE] = 'MATCH' if hers else 'OWN'
    return hers is not None or mode != 'MATCH'


def follow(material, node, image):
    """The same picture in the other versions of the material, which the styles of KKBridge keep."""
    old, node.image = node.image, image
    for other in [value for value in material.values() if isinstance(value, bpy.types.Material) and value.node_tree]:
        for twin in other.node_tree.nodes:
            if twin.type == 'TEX_IMAGE' and (twin.name == node.name or old and twin.image == old):
                twin.image = image


# ---------------------------------------------------------------- on a character of Koikatsu

def reshape(context, rig, first):
    """Give the average body, with its clothes and its bones, the shape of the character. False if its sliders are not known."""
    sliders = extras('character_sliders')
    if sliders is None:
        return False
    for one in (rig, first):
        if not one.get(sliders.REST):
            sliders.install_after_import(context, one)
    state, mine = sliders.load(rig), sliders.load(first)
    if state is None or mine is None:
        return False
    sliders.apply(first, sliders.kept(rig, sliders.APPLIED, state), everything=True)
    sliders.fit(first)
    tall = first.scale[0]
    if abs(tall - 1) > 1e-6:                # its height is in the size of the skeleton: here, in the meshes and the bones
        grow = Matrix.Scale(tall, 4)
        for obj in first.children_recursive:
            if obj.type == 'MESH':
                back = first.matrix_world.inverted() @ obj.matrix_world
                obj.data.transform(back.inverted() @ grow @ back, shape_keys=True)
        first.data.transform(grow)
        first.scale = (1, 1, 1)
    context.view_layer.update()
    return True


def own_hair(rig, number):
    """Every outfit of KKBP has the hair of the character too. Returns those meshes, copied for this one."""
    folder = rig.get(drop.IMPORT_DIR, '')
    mine = own_materials(folder)
    meshes = [obj for obj in rig.children_recursive if obj.type == 'MESH' and str(obj.get('id', '')).isdigit()]
    source = min((int(obj['id']) for obj in meshes if 'kkbridge_outfit_name' not in obj), default=None)
    copies = []
    for obj in meshes:
        if source is None or int(obj['id']) != source or obj.get('kkbridge_hair_copy'):
            continue
        keep = {index for index, slot in enumerate(obj.material_slots) if slot.material and in_game(slot.material) in mine}
        if not keep or not any(face.material_index in keep for face in obj.data.polygons):
            continue
        copy = obj.copy()
        copy.data = obj.data.copy()
        cut(copy, keep)
        copy['id'] = copy['coord'] = number
        copy['kkbridge_hair_copy'] = True
        copies.append(copy)
    return copies


def name_of(material):
    """Its name in the game. The ink lines are other materials, with the same one after "Outline"."""
    known = material.get('id')
    return known if isinstance(known, str) else re.sub(r'^(KK|Outline) ', '', material.name)


def in_game(material):
    """That name in the lists of the export: KKBP calls "x 5720 00", "x 5720 01"… the other ones of a mesh that the game calls the same."""
    return re.sub(r'( \d{3,}) \d\d$', r'\1', name_of(material))


def cut(obj, keep):
    """Leave only the faces of those materials."""
    import bmesh
    mesh = bmesh.new()
    try:
        mesh.from_mesh(obj.data)
        bmesh.ops.delete(mesh, geom=[face for face in mesh.faces if face.material_index not in keep], context='FACES')
        bmesh.ops.delete(mesh, geom=[vertex for vertex in mesh.verts if not vertex.link_faces], context='VERTS')
        mesh.to_mesh(obj.data)
    finally:
        mesh.free()


def unpack(rig):
    """The data of its export, in a folder of this Blender."""
    drop.unpack(rig)
    return Path(rig.get(drop.IMPORT_DIR, ''))


# ---------------------------------------------------------------- the panel

class KKBRIDGE_OT_hair_colour(bpy.types.Operator):
    bl_idname = 'kkbridge.hair_colour'
    bl_label = 'Hair of the outfit'
    bl_options = {'INTERNAL', 'UNDO'}

    rig: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    mode: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def description(cls, _context, properties):
        return 'The hair that came with the outfit takes the colours of the hair of this character' if properties.mode == 'MATCH' \
            else 'The hair that came with the outfit has the colours that its author gave it'

    def execute(self, context):
        rig = bpy.data.objects.get(self.rig)
        context.window.cursor_set('WAIT') if context.window else None
        try:
            if not paint(rig, hair_of(rig, shown=True), self.mode):
                self.report({'WARNING'}, 'The colours of the hair of this character are not known.')
        finally:
            context.window.cursor_set('DEFAULT') if context.window else None
        return {'FINISHED'}


def draw(layout, rig):
    hair = hair_of(rig, shown=True)
    if hair and rig.get(drop.IMPORT_DIR):
        row = layout.row(align=True)
        row.label(text='Its hair:')
        for mode, text in (('MATCH', 'My colours'), ('OWN', 'Original')):
            button = row.operator(KKBRIDGE_OT_hair_colour.bl_idname, text=text, depress=hair[0].get(MODE) == mode)
            button.rig, button.mode = rig.name, mode


CLASSES = (KKBRIDGE_OT_hair_colour,)


# ---------------------------------------------------------------- made for the library

def small(file, name, filtered, alpha):
    image = bpy.data.images.load(str(file), check_existing=False)
    image.name = name
    image.alpha_mode = alpha
    if max(image.size) > SIZE:
        image.scale(*(side * SIZE // max(image.size) for side in image.size))
    image.pack()
    image.filepath_raw = ''
    image.use_fake_user = False
    if filtered:
        image[FILTER] = True
    return image


def without_colour(material, folder, colours, done):
    """Its textures, as the game paints them on white, and the mask. done: {name in the game: images}, for its ink line."""
    known = name_of(material)
    files = {'light': folder / 'pre_light' / f'{known}_light.png', 'dark': folder / 'pre_dark' / f'{known}_dark.png', 'mask': folder / f'{known}_CM.png'}
    nodes = {kind: material.node_tree.nodes.get(f'_{kind}.png') for kind in ('light', 'dark')}
    if not all(file.is_file() for file in files.values()) or not nodes['light'] or not nodes['light'].image:
        return False
    filtered = any(image.get(FILTER) for image in bpy.data.images)          # KKBP does it to all or to none
    images = done.get(known) or {kind: small(file, f'{known} {kind}', filtered and kind != 'mask', nodes['light'].image.alpha_mode) for kind, file in files.items()}
    if known not in done:
        done[known], largest = images, max(tuple(image.size) for image in images.values())
        for image in images.values():
            if tuple(image.size) != largest:
                image.scale(*largest)
                image.pack()
    material[HAIR] = images
    material[OWN] = [channel for color in colours for channel in color]
    for node in nodes.values():
        if node:
            node.image = None                   # it is painted when somebody wears it
    return True


def build(settings):
    """The clothes of a character that KKBP just imported, as an asset. Returns its file."""
    folder, library, file = Path(settings['folder']), Path(settings['library']), Path(settings['file'])
    top = bpy.data.collections[settings['collection']]
    rig = next(obj for obj in top.all_objects if obj.type == 'ARMATURE' and obj.get('rig'))
    body = next(obj for obj in top.all_objects if obj.get(dress.BODY))
    clothes = [obj for obj in top.all_objects if obj.type == 'MESH' and str(obj.get('id', '')).isdigit()]
    hair, matched, white = own_materials(folder), accessories(file), colours_of(folder)
    other = {name for name, colors, _own in hair_rows(folder) if colors and colors != white}       # a bow of that hair has its own colour
    for obj in clothes:                         # the hair of the average body is not of the outfit
        its = {index for index, slot in enumerate(obj.material_slots) if slot.material and in_game(slot.material) in hair}
        if its:
            cut(obj, set(range(len(obj.material_slots))) - its)
    for obj in [obj for obj in clothes if not obj.data.polygons]:
        clothes.remove(obj)
        bpy.data.objects.remove(obj)
    if not any(obj.get('outfit') for obj in clothes):
        raise ValueError('that file has no clothes')
    done = {}
    for obj in clothes:
        for material in {slot.material for slot in obj.material_slots if slot.material and slot.material.get('hair')}:
            part = re.match(r'Accessory (\d+)', str(material.get(PART, '')))
            if part and int(part[1]) - 1 in matched and in_game(material) not in other:
                without_colour(material, folder / 'Outfit 00', matched[int(part[1]) - 1], done)
    for bone in rig.pose.bones:                 # the shapes of its handles are 500 objects
        bone.custom_shape = None
    for obj in [obj for obj in top.all_objects if obj != rig and obj != body and obj not in clothes]:
        bpy.data.objects.remove(obj)
    for collection in [item for item in top.children_recursive if not item.all_objects]:
        bpy.data.collections.remove(collection)
    for material in {slot.material for slot in body.material_slots if slot.material and slot.material.node_tree}:
        for node in material.node_tree.nodes:   # only what the clothes hide of the skin is needed
            if node.type == 'TEX_IMAGE' and node.name != '_AM.png':
                node.image = None
    for image in bpy.data.images:
        if image.source == 'FILE' and not image.packed_file and image.users and image.has_data:
            image.pack()
    character_library.keep_data(rig, folder)
    top[dress.CLOTHES], top[dress.INSIDE], top[READY], top[MODE] = str(file), settings['inside'], 1, settings['mode']
    top.asset_mark()
    top.asset_data.catalog_id = character_library.catalog(library, settings['catalog'])
    top.asset_data.description = 'Drop it on a character. The clothes are inside: CharaStudio is not needed'
    for tag in ('Koikatsu', 'Outfit', '3D'):
        top.asset_data.tags.new(tag, skip_if_exists=True)
    character_library.card_picture(top, file)
    shelf = library / dress.SHELF
    index_file = shelf / dress.SHELF_INDEX
    index = character_library.read_index(index_file)
    old = next((name for name, entry in index.items() if entry.get('file') == settings['inside'] and (shelf / name).is_file()), None)
    target = shelf / old if old else character_library.free_name(shelf, settings['name'])
    top.name = target.stem
    character_library.save(top, target)
    index = character_library.read_index(index_file)
    character_library.write_index(index_file, {**index, target.name: {'file': settings['inside'], 'size': file.stat().st_size, 'ready': True}})
    return target


def main():
    settings, answer = json.loads(Path(sys.argv[sys.argv.index('--') + 1]).read_text(encoding='utf-8')), {'ok': False}
    try:
        answer.update(ok=True, file=str(build(settings)))
    except Exception as error:
        traceback.print_exc()
        answer['error'] = str(error)
    Path(settings['result']).write_text(json.dumps(answer), encoding='utf-8')


if __name__ == '__main__':
    main()
