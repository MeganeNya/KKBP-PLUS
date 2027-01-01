"""Export several cards: choose them by their picture, with the outfits to put in, and CharaStudio makes them one by one.

Each character is a KKBP export in Export_PMX, as always. With "Add to the asset library" it is also imported by KKBP in a
Blender apart, and kept as one asset file with its skeleton, its physics and its faces (character_library.py). That goes on
while CharaStudio exports the next card.

The queue and the talk with CharaStudio are the ones of drop.py: an item with a "batch" is kept instead of brought.
"""
import hashlib
import struct
import subprocess
import tempfile
import textwrap
import time
import traceback
from pathlib import Path

import bpy

from . import open_scene, drop, gallery, other_take

SLOTS = ('School uniform', 'Going home', 'Gym clothes', 'Swimsuit', 'Club', 'Casual', 'Pajamas')     # of Koikatsu, in order
OUTFITS = 'KKBridge_outfits.json'               # in the export: names of its outfits
ASSET = 'kkbridge_asset'                        # on the collection of a character of the library: folder of its export
MAP, MAPS = 'kkbridge_map', 'Maps'              # on the collection of a map of the library, and its folder there (map_library.py)
HERE = 'kkbridge_from_library'                  # on its rig, once it is in a file
LIBRARY = 'KKBP Plus'                           # the one the launcher makes
DEFAULT_LIBRARY = Path.home() / 'Documents' / 'Blender' / LIBRARY
WORKER = Path(__file__).with_name('character_library.py')
CLOSING = 10                                    # seconds that KKBP's Blender has to close once its result is written


# ---------------------------------------------------------------- what a card has

def unpack(data, at=0):
    """(value, next) of a MessagePack value: the cards are written in it and Blender does not bring a reader."""
    kind = data[at]
    at += 1

    def size(count):
        return int.from_bytes(data[at:at + count], 'big'), at + count

    def many(count, at, pairs):
        found = []
        for _ in range(count * (2 if pairs else 1)):
            value, at = unpack(data, at)
            found.append(value)
        return ({str(key): value for key, value in zip(found[::2], found[1::2])} if pairs else found), at
    if kind < 0x80:
        return kind, at
    if kind >= 0xe0:
        return kind - 256, at
    if kind < 0x90:
        return many(kind & 15, at, True)
    if kind < 0xa0:
        return many(kind & 15, at, False)
    if kind < 0xc0:
        return data[at:at + (kind & 31)].decode('utf-8', 'replace'), at + (kind & 31)
    if kind in (0xc0, 0xc2, 0xc3):
        return {0xc0: None, 0xc2: False, 0xc3: True}[kind], at
    if kind in (0xca, 0xcb):
        width = 4 if kind == 0xca else 8
        return struct.unpack('>f' if width == 4 else '>d', data[at:at + width])[0], at + width
    if 0xcc <= kind <= 0xd3:
        width = 1 << ((kind - 0xcc) & 3)
        return int.from_bytes(data[at:at + width], 'big', signed=kind >= 0xd0), at + width
    if 0xd4 <= kind <= 0xd8:                    # extensions: nobody here reads them
        return None, at + 1 + (1 << (kind - 0xd4))
    if 0xc7 <= kind <= 0xc9:
        length, at = size(1 << (kind - 0xc7))
        return None, at + 1 + length
    if 0xc4 <= kind <= 0xc6 or 0xd9 <= kind <= 0xdb:
        text = kind >= 0xd9
        length, at = size(1 << (kind - (0xd9 if text else 0xc4)))
        value = data[at:at + length]
        return (value.decode('utf-8', 'replace') if text else value), at + length
    if 0xdc <= kind <= 0xdf:
        length, at = size(2 << (kind & 1))
        return many(length, at, kind >= 0xde)
    raise ValueError('that card is damaged')


def text(data, at):
    """(text, next) of a .NET string."""
    length = shift = 0
    while True:
        byte = data[at]
        at += 1
        length |= (byte & 127) << shift
        shift += 7
        if byte < 128:
            return data[at:at + length].decode('utf-8', 'replace'), at + length


def read_card(path):
    """{'name', 'worn', 'outfits': a fingerprint of each one} of a character card, or ValueError with what to tell the user."""
    data = drop.tail(path)
    if len(data) < 8:
        raise ValueError('it is only a picture, it has no metadata')
    mark, at = text(data, 4)
    if mark != '【KoiKatuChara】':
        raise ValueError('it is not a character card of Koikatsu' + (' (it is from Koikatsu Sunshine)' if 'KoiKatuChara' in mark else ''))
    try:
        _version, at = text(data, at)
        at += 4 + int.from_bytes(data[at:at + 4], 'little')                 # the picture of the face
        length = int.from_bytes(data[at:at + 4], 'little')
        blocks = {block['name']: block for block in unpack(data[at + 4:at + 4 + length])[0]['lstInfo']}
        at += 4 + length + 8

        def block(name):
            return unpack(data[at + blocks[name]['pos']:at + blocks[name]['pos'] + blocks[name]['size']])[0]
        outfits = [hashlib.md5(outfit).hexdigest() for outfit in block('Coordinate')]
        worn = block('Status').get('coordinateType') or 0
    except (KeyError, IndexError, TypeError, AttributeError, struct.error):
        raise ValueError('that card is damaged') from None
    return {'name': drop.character_name(data) or Path(path).stem, 'worn': worn if worn < len(outfits) else 0, 'outfits': outfits}


def coordinate_name(path):
    """Name of a clothes file of UserData/coordinate, or ValueError."""
    data = drop.tail(path)
    if len(data) < 8 or not text(data, 4)[0].startswith('【KoiKatuClothes'):
        raise ValueError('it is not a clothes file of Koikatsu')
    _version, at = text(data, text(data, 4)[1])
    return text(data, at)[0].strip() or Path(path).stem


def slot_name(slot):
    return SLOTS[slot] if slot < len(SLOTS) else f'Outfit {slot + 1}'


def different(card):
    """The slots of a card, without the repeated outfits."""
    return [slot for slot, outfit in enumerate(card['outfits']) if outfit not in card['outfits'][:slot]]


def plan(card, mode, ticks, files):
    """[(slot, file or None, name)] to export of a card, and the names of the repeated ones that were left out."""
    if mode == 'CARD':
        return [(card['worn'], None, slot_name(card['worn']))], []
    chosen, repeated, seen = [], [], set()
    for slot in ticks:
        if slot >= len(card['outfits']):
            continue
        if card['outfits'][slot] in seen:
            repeated.append(slot_name(slot))
            continue
        seen.add(card['outfits'][slot])
        chosen.append((slot, None, slot_name(slot)))
    free = [slot for slot in range(len(card['outfits'])) if slot not in {slot for slot, _file, _name in chosen}]
    if len(files) > len(free):
        raise ValueError(f'a character has room for {len(card["outfits"])} outfits')
    chosen += [(slot, file, name) for slot, (file, name) in zip(free, files)]
    return sorted(chosen, key=lambda outfit: outfit[0]), repeated


# ---------------------------------------------------------------- the export

class Batch:
    """The last export of several cards."""
    now, listed = None, True        # listed: in cards.json

    def __init__(self, total, library, settings, keep=True):
        self.total, self.library, self.settings = total, library, settings
        self.keep = keep                # its exports, once they are in the library: the .blend has everything inside
        self.exported = 0
        self.lines = []                 # (went well, text) of what is finished

    def end(self, item, error=None, note=''):
        """A card that CharaStudio finished with."""
        self.exported += 1
        if error:
            self.lines.append((False, f'{item["name"]}: {error}'))
            return
        note = ', '.join(part for part in (note, item.get('note')) if part)
        if self.library:
            Shelf.add(self, item, note)
        else:
            self.lines.append((True, item['name'] + (f' ({note})' if note else '')))

    @property
    def finished(self):
        return len(self.lines) >= self.total

    def asset(self, item, result):
        """(the script that puts in the library what KKBP imported, what to tell it)."""
        return WORKER, {'collection': result['collection'], 'name': item['name'], 'folder': str(item['folder']), 'library': str(self.library),
                        'card': str(item['card']), 'outfits': gallery.read_json(item['folder'] / OUTFITS)}


def key_of(item):
    """What an export is known by in cards.json. A card with only its own outfit is the same as a dropped one."""
    if not item.get('several'):
        return item['md5']
    outfits = '+'.join(f'{slot}' + (f'={hashlib.md5(Path(file).read_bytes()).hexdigest()[:12]}' if file else '')
                       for slot, file, _name in item['outfits'])
    return f'{item["md5"]}:{outfits}'


def write_names(item):
    """The names of its outfits, for the menu of KKBP that changes them."""
    gallery.write_json(item['folder'] / OUTFITS, {f'{slot:02d}': name for slot, _file, name in item['outfits']})


def finish(item):
    """CharaStudio made it: it stays, with the names of its outfits."""
    folder = item['folder']
    write_names(item)
    if item['batch'].listed:
        index = gallery.read_json(folder.parent / drop.CARDS)
        index[key_of(item)] = folder.name
        gallery.write_json(folder.parent / drop.CARDS, index)
    drop.Work.say(f'{item["name"]} exported, in {int(time.monotonic() - item["began"])} s.')
    item['batch'].end(item)


def queue(context, batch, cards, ticks, clothes):
    """Put the cards in the queue of drop.py. ticks: the slots to export, or None for the outfit that each card wears."""
    for path in map(Path, cards):
        item = {'name': path.stem, 'batch': batch, 'several': ticks is not None}
        try:
            card = read_card(path)
            item['name'] = card['name']
            item['outfits'], repeated = plan(card, 'CARD' if ticks is None else 'CHOOSE', ticks, clothes)
            if not item['outfits']:
                raise ValueError('it does not have those outfits')
            if repeated:
                item['note'] = 'repeated outfits left out: ' + ', '.join(repeated)
            root = drop.game_of(path, context)
            if root is None:
                raise ValueError('the folder of the game was not found')
            drop.Work.add(card=path, root=root, **item)
        except (ValueError, OSError) as error:
            batch.end(item, error)


def stop():
    """Leave what has not started, and cancel what CharaStudio and the library are doing."""
    for item in drop.Work.waiting:
        if item.get('batch'):
            item['batch'].end(item, 'stopped before it started')
    drop.Work.waiting.clear()
    if drop.Work.now:
        drop.Work.now['cancelled'] = True
    Shelf.cancel()


class Shelf:
    """The characters that wait to be put in the asset library, one after the other."""
    waiting, now = [], None
    taking = False                  # while this file brings one by itself

    @classmethod
    def add(cls, batch, item, note):
        cls.waiting.append({'batch': batch, 'name': item['name'], 'folder': Path(item['folder']), 'card': item['card'], 'note': note, 'outfits': item.get('outfits'),
                            'fresh': 'talk' in item})        # made now, not from another day
        if not bpy.app.timers.is_registered(shelf_step):
            bpy.app.timers.register(shelf_step, first_interval=0.1, persistent=True)

    @classmethod
    def cancel(cls):
        for item in cls.waiting + ([cls.now] if cls.now else []):
            item['batch'].lines.append((False, f'{item["name"]}: exported, but not added to the library'))
        cls.waiting.clear()
        if cls.now:
            cls.now['process'].kill()
            cls.now = None


def shelf_step():
    item = Shelf.now
    try:
        if item is None:
            if not Shelf.waiting:
                return None
            item = Shelf.now = Shelf.waiting.pop(0)
            shelf_import(item)
        elif item['stage'] == 'import':
            shelf_imported(item)
        elif item['process'].poll() is not None:
            shelf_stored(item)
    except Exception as error:          # one that fails does not stop the next ones
        item['batch'].lines.append((False, f'{item["name"]}: exported, but it is not in the library. {error}'))
        Shelf.now = None
    drop.redraw()
    return 1.0


def launch(item, *command):
    with open(item['work'] / 'log.txt', 'a', encoding='utf-8') as log:
        item['process'] = subprocess.Popen([bpy.app.binary_path, *map(str, command)], stdout=log, stderr=subprocess.STDOUT)


def shelf_import(item):
    """KKBP imports it in a Blender apart, as with "Add another KKBP character"."""
    adder = open_scene.add_character_module()
    if adder is None:
        raise RuntimeError('Enable KKBP to import characters.')
    item['work'] = Path(tempfile.mkdtemp(prefix='kkbridge_library_'))
    item['result'], item['stage'] = item['work'] / 'result.json', 'import'
    gallery.write_json(item['work'] / 'settings.json', item['batch'].settings)
    launch(item, '-b', '--python', adder.WORKER, '--', 'import', item['folder'], item['work'] / 'settings.json',
           item['work'] / 'character.blend', item['result'])


def import_result(item):
    """What KKBP's Blender says, once it is finished; None before."""
    if item['process'].poll() is None:
        # the result is the last thing it writes, and sometimes it hangs while closing
        if not item['result'].is_file() or time.time() - item['result'].stat().st_mtime < CLOSING:
            return None
        item['process'].kill()
        item['process'].wait()
    result = gallery.read_json(item['result'])
    if not result.get('ok'):
        raise RuntimeError(result.get('error') or f'KKBP closed before finishing. Log: {item["work"] / "log.txt"}')
    return result


def shelf_imported(item):
    result = import_result(item)
    if result is None:
        return
    item['stage'], item['stored'] = 'store', item['work'] / 'stored.json'
    worker, settings = item['batch'].asset(item, result)
    gallery.write_json(item['work'] / 'asset.json', {**settings, 'result': str(item['stored'])})
    launch(item, '-b', '--factory-startup', item['work'] / 'character.blend', '-P', worker, '--', item['work'] / 'asset.json')


def shelf_stored(item):
    stored = gallery.read_json(item['stored'])
    if not stored.get('ok'):
        raise RuntimeError(stored.get('error') or f'Log: {item["work"] / "log.txt"}')
    drop.shutil.rmtree(item['work'], ignore_errors=True)
    if not item['batch'].keep and item['fresh']:
        drop.forget(item['folder'])
        file = item['folder'].parent / drop.CARDS
        gallery.write_json(file, {key: name for key, name in gallery.read_json(file).items() if name != item['folder'].name})
    item['batch'].lines.append((True, f'{item["name"]}, in the library' + (f' ({item["note"]})' if item['note'] else '')))
    Shelf.now = None
    refresh_libraries()


def library_of(context):
    """The folder of the library KKBP Plus of this Blender, or where the launcher would put it."""
    for library in context.preferences.filepaths.asset_libraries:
        if library.name == LIBRARY and library.path:
            return Path(bpy.path.abspath(library.path))
    return DEFAULT_LIBRARY


def add_library(context, folder):
    """Have it in the Asset Browser of this Blender."""
    folder.mkdir(parents=True, exist_ok=True)
    libraries = context.preferences.filepaths.asset_libraries
    if not any(library.path and Path(bpy.path.abspath(library.path)) == folder for library in libraries):
        bpy.ops.preferences.asset_library_add(directory=str(folder))
        libraries[-1].name = LIBRARY


def refresh_libraries():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == 'FILE_BROWSER' and area.ui_type == 'ASSETS':
                with bpy.context.temp_override(window=window, area=area):
                    if bpy.ops.asset.library_refresh.poll():
                        bpy.ops.asset.library_refresh()


# ---------------------------------------------------------------- the list and its buttons

class KKBRIDGE_PG_file(bpy.types.PropertyGroup):
    """A chosen card or clothes file; "name" is what is shown."""
    path: bpy.props.StringProperty()
    detail: bpy.props.StringProperty()


class KKBRIDGE_PG_export(bpy.types.PropertyGroup):
    cards: bpy.props.CollectionProperty(type=KKBRIDGE_PG_file)
    clothes: bpy.props.CollectionProperty(type=KKBRIDGE_PG_file)
    mode: bpy.props.EnumProperty(name='Outfits', items=(
        ('CARD', 'Only the one on the card', 'Each character with the outfit that its card wears'),
        ('ALL', 'All their outfits', 'Every outfit of the card, all in the same character: in Blender you change from one to another. The repeated '
                                     'ones come once'),
        ('CHOOSE', 'Choose outfits', 'The outfits that you tick, all in the same character: in Blender you change from one to another')))
    outfits: bpy.props.BoolVectorProperty(name='Outfits', size=len(SLOTS), default=(True,) + (False,) * (len(SLOTS) - 1),
                                          description='Put this outfit of the card in the character')
    library: bpy.props.BoolProperty(
        name='Add to the asset library', default=False,
        description='KKBP also imports each character in another Blender, and it stays in the Asset Browser, ready to drag to any '
                    'file. It takes about a minute more for each one')


def settings_of(context):
    return context.window_manager.kkbridge_export


class Chooser:
    """File browser with pictures, for one or several files."""
    bl_options = {'INTERNAL'}
    directory: bpy.props.StringProperty(subtype='DIR_PATH', options={'HIDDEN', 'SKIP_SAVE'})
    files: bpy.props.CollectionProperty(type=bpy.types.OperatorFileListElement, options={'HIDDEN', 'SKIP_SAVE'})
    filter_glob: bpy.props.StringProperty(default='*.png', options={'HIDDEN'})
    filter_folder: bpy.props.BoolProperty(default=True, options={'HIDDEN'})
    display_type: bpy.props.EnumProperty(items=(('THUMBNAIL', 'Pictures', ''),), options={'HIDDEN', 'SKIP_SAVE'})
    sort_method: bpy.props.EnumProperty(items=(('FILE_SORT_TIME', 'Newest first', ''),), options={'HIDDEN', 'SKIP_SAVE'})
    places = ()

    def invoke(self, context, _event):
        roots = other_take.export_roots(context)
        folder = next((roots[0].parent / place for place in self.places if (roots[0].parent / place).is_dir()), None) if roots else None
        if folder:
            self.directory = str(folder) + '/'
        self.display_type, self.sort_method = 'THUMBNAIL', 'FILE_SORT_TIME'
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def draw(self, _context):
        column = self.layout.column(align=True)
        column.label(text=self.help, icon='IMAGE_DATA')
        column.label(text='Several: Ctrl or Shift + click')

    def execute(self, context):
        chosen, bad = self.chosen(settings_of(context)), []
        known = {file.path for file in chosen}
        for file in self.files:
            path = Path(bpy.path.abspath(self.directory)) / file.name
            if not file.name or not path.is_file() or str(path) in known:
                continue
            try:
                name, detail = self.read(path)
            except (ValueError, OSError) as error:
                bad.append(f'{path.name}: {error}')
                continue
            entry = chosen.add()
            entry.name, entry.path, entry.detail = name, str(path), detail
        for line in bad:
            self.report({'WARNING'}, line)
        drop.redraw()
        return {'FINISHED'}


class KKBRIDGE_OT_choose_cards(Chooser, bpy.types.Operator):
    bl_idname = 'kkbridge.choose_cards'
    bl_label = 'Choose chara cards'
    bl_description = 'Adds character cards to the list, chosen by their picture'
    help = 'Choose the chara cards'
    places = ('UserData/chara/female', 'UserData/chara')

    def chosen(self, settings):
        return settings.cards

    def read(self, path):
        card = read_card(path)
        return card['name'], slot_name(card['worn'])


class KKBRIDGE_OT_choose_clothes(Chooser, bpy.types.Operator):
    bl_idname = 'kkbridge.choose_clothes'
    bl_label = 'Add clothes from a file'
    bl_description = 'Adds outfits of UserData/coordinate, chosen by their picture. Every character of the list gets them'
    help = 'Choose the clothes'
    places = ('UserData/coordinate',)

    def chosen(self, settings):
        return settings.clothes

    def read(self, path):
        return coordinate_name(path), ''


class KKBRIDGE_OT_export_remove(bpy.types.Operator):
    bl_idname = 'kkbridge.export_remove'
    bl_label = 'Take out of the list'
    bl_description = 'The file is not touched'
    bl_options = {'INTERNAL'}

    kind: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    index: bpy.props.IntProperty(default=-1, options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        chosen = getattr(settings_of(context), self.kind)
        chosen.clear() if self.index < 0 else chosen.remove(self.index)
        return {'FINISHED'}


def wrap(line):
    region = bpy.context.region
    return textwrap.wrap(line, max(24, int((region.width if region else 300) / bpy.context.preferences.system.ui_scale / 7.5) - 4)) or ['']


def busy():
    return bool(drop.Work.now or drop.Work.waiting or Shelf.now or Shelf.waiting)


class KKBRIDGE_OT_export_cards(bpy.types.Operator):
    bl_idname = 'kkbridge.export_cards'
    bl_label = 'Export'
    bl_description = 'CharaStudio, which must be open, makes the characters of the list one by one. Your scene there does not change'
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return bool(settings_of(context).cards) and not busy()

    def execute(self, context):
        settings = settings_of(context)
        ticks = None if settings.mode == 'CARD' else [slot for slot, on in enumerate(settings.outfits) if on or settings.mode == 'ALL']
        clothes = [(file.path, file.name) for file in settings.clothes] if settings.mode == 'CHOOSE' else []
        if settings.mode == 'CHOOSE' and not ticks and not clothes:
            self.report({'ERROR'}, 'Tick at least one outfit.')
            return {'CANCELLED'}
        library, options = None, {}
        if settings.library:
            adder = open_scene.add_character_module()
            if adder is None:
                self.report({'ERROR'}, 'Enable KKBP: it is the one that imports the characters for the library.')
                return {'CANCELLED'}
            options = {key: getattr(context.scene.kkbp, key) for key in adder.SETTINGS if hasattr(context.scene.kkbp, key)}
            library = library_of(context)
            add_library(context, library)
        Batch.now = Batch(len(settings.cards), library, options)
        queue(context, Batch.now, [file.path for file in settings.cards], ticks, clothes)
        return {'FINISHED'}


class KKBRIDGE_OT_export_cancel(bpy.types.Operator):
    bl_idname = 'kkbridge.export_cancel'
    bl_label = 'Stop'
    bl_description = 'Stops here. The characters that are already exported stay'
    bl_options = {'INTERNAL'}

    def execute(self, _context):
        stop()
        return {'FINISHED'}


class KKBRIDGE_PT_export_cards(bpy.types.Panel):
    bl_idname = 'KKBRIDGE_PT_export_cards'
    bl_label = 'Export several cards'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'KKBridge'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout, settings, batch = self.layout, settings_of(context), Batch.now
        if batch and not batch.finished:
            self.progress(layout, batch)
            return
        row = layout.row(align=True)
        row.operator(KKBRIDGE_OT_choose_cards.bl_idname, icon='FILE_IMAGE')
        if settings.cards:
            row.operator(KKBRIDGE_OT_export_remove.bl_idname, text='', icon='TRASH').kind = 'cards'
            self.rows(layout, settings, 'cards', settings.mode == 'CARD')
        column = layout.column(align=True)
        column.prop(settings, 'mode', expand=True)
        if settings.mode == 'CHOOSE':
            box = layout.box()
            grid = box.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
            for slot, name in enumerate(SLOTS):
                grid.prop(settings, 'outfits', index=slot, text=name)
            self.rows(box, settings, 'clothes', False)
            box.operator(KKBRIDGE_OT_choose_clothes.bl_idname, icon='MATCLOTH')
        layout.prop(settings, 'library')
        count = len(settings.cards)
        row = layout.row()
        row.scale_y = 1.4
        row.operator(KKBRIDGE_OT_export_cards.bl_idname, icon='EXPORT',
                     text=f'Export {count} character{"s" * (count != 1)}' if count else 'Export')
        if batch:
            self.results(layout, batch)

    @staticmethod
    def rows(layout, settings, kind, detail):
        column = layout.column(align=True)
        chosen = getattr(settings, kind)
        for index, file in enumerate(chosen[:15]):
            row = column.row(align=True)
            row.label(text=file.name + (f'  ·  {file.detail}' if detail and file.detail else ''),
                      icon='ARMATURE_DATA' if kind == 'cards' else 'MATCLOTH')
            button = row.operator(KKBRIDGE_OT_export_remove.bl_idname, text='', icon='X', emboss=False)
            button.kind, button.index = kind, index
        if len(chosen) > 15:
            column.label(text=f'and {len(chosen) - 15} more')

    def progress(self, layout, batch):
        column = layout.column(align=True)
        row = column.row(align=True)
        row.label(text=f'{len(batch.lines)} of {batch.total} ready', icon='TIME')
        row.operator(KKBRIDGE_OT_export_cancel.bl_idname, text='', icon='X')
        if drop.Work.now:
            for line in wrap(drop.Work.message):
                column.label(text=line)
        if Shelf.now:
            column.label(text=f'Library: {Shelf.now["name"]}' + (f', {len(Shelf.waiting)} more' if Shelf.waiting else ''))
        self.results(layout, batch)

    @staticmethod
    def results(layout, batch):
        column = layout.column(align=True)
        for good, line in batch.lines[-15:]:
            for number, part in enumerate(wrap(line)):
                column.label(text=part, icon=('CHECKMARK' if good else 'ERROR') if number == 0 else 'BLANK1')


# ---------------------------------------------------------------- a character that comes out of the library

@bpy.app.handlers.persistent
def arrived(imported):
    """Blender brought a character of the library to the file. It puts an instance of it, which cannot be posed."""
    if Shelf.taking:
        return
    for item in imported.import_items:
        collection = item.id
        source = item.source_library.filepath if item.source_library else ''
        if isinstance(collection, bpy.types.Collection) and collection.get(dress.CLOTHES):
            bpy.app.timers.register(lambda here=(collection.name_full, item.name, source): dress.dropped(*here), first_interval=0.05)
        elif isinstance(collection, bpy.types.Collection) and collection.get(drop.CHARA):
            bpy.app.timers.register(lambda name=collection.name_full: drop.card_from_library(name), first_interval=0.05)
        elif isinstance(collection, bpy.types.Collection) and collection.get(drop.SCENE):
            bpy.app.timers.register(lambda name=collection.name_full: drop.scene_from_library(name), first_interval=0.05)
        elif isinstance(collection, bpy.types.Collection) and collection.get(ASSET):
            bpy.app.timers.register(lambda here=(collection.name_full, item.name, source): settle(*here), first_interval=0.05)
        elif isinstance(collection, bpy.types.Collection) and is_map(collection, source):
            bpy.app.timers.register(lambda name=collection.name_full: centre(name), first_interval=0.05)


def is_map(collection, source):
    return bool(collection.get(MAP)) or Path(bpy.path.abspath(source)).parent.name == MAPS


def centre(full_name):
    """A map goes where it is in the game, wherever it was dropped: the characters of a scene are placed on it."""
    for obj in bpy.context.scene.objects:
        if obj.type == 'EMPTY' and obj.instance_collection and obj.instance_collection.name_full == full_name:
            obj.location = (0, 0, 0)


class KKBRIDGE_OT_bring(bpy.types.Operator):
    bl_idname = 'kkbridge.bring'
    bl_label = 'Bring from the library'
    bl_description = 'A character comes to the 3D cursor, a map to its place, and an outfit goes on the selected character'
    bl_options = {'INTERNAL', 'UNDO'}

    def invoke(self, context, _event):
        asset = getattr(context, 'asset', None)
        if asset is None or asset.id_type != 'COLLECTION' or 'Koikatsu' not in asset.metadata.tags or not asset.full_library_path:
            return {'PASS_THROUGH'}             # it is from somebody else
        if context.mode != 'OBJECT':
            self.report({'WARNING'}, 'Go to Object Mode first')
            return {'CANCELLED'}
        bring(context, asset.full_library_path, asset.name)
        return {'FINISHED'}


def bring(context, file, name):
    """The same as dragging it, but to the point where it belongs. arrived() does the rest."""
    with bpy.data.libraries.load(str(file), link=True, pack=True) as (_source, into):
        into.collections = [name]
    collection = into.collections[0]
    if collection.get(dress.CLOTHES) or collection.get(drop.CHARA) or collection.get(drop.SCENE):
        return                                  # only the place of a file, or clothes for the selected character
    empty = bpy.data.objects.new(name, None)
    empty.instance_type, empty.instance_collection = 'COLLECTION', collection
    empty.location = (0, 0, 0) if is_map(collection, str(file)) else context.scene.cursor.location
    context.scene.collection.objects.link(empty)


KEYS = []


def add_keys():
    keys = bpy.context.window_manager.keyconfigs.addon
    if keys:
        keymap = keys.keymaps.new(name='Asset Browser Main', space_type='FILE_BROWSER')
        KEYS.append((keymap, keymap.keymap_items.new(KKBRIDGE_OT_bring.bl_idname, 'LEFTMOUSE', 'DOUBLE_CLICK')))


def remove_keys():
    while KEYS:
        keymap, item = KEYS.pop()
        keymap.keymap_items.remove(item)


def settle(full_name, name, source):
    """Change the instance for the character itself, with its skeleton free, where it was dropped.

    By default Blender 5.2 brings an asset "packed": a copy that belongs to the library and cannot be edited. Then the
    character is brought again, as KKBP does. With "Append" in the library's settings what arrived is already its own.
    """
    adder = open_scene.add_character_module()
    collection = next((item for item in bpy.data.collections if item.name_full == full_name), None)
    if adder is None or collection is None:
        return None
    scene = bpy.context.scene
    empties = [obj for obj in scene.objects if obj.type == 'EMPTY' and obj.instance_collection == collection]
    where = empties[-1].location.copy() if empties else None
    for obj in empties:
        bpy.data.objects.remove(obj)
    folder = Path(collection.get(ASSET))
    drop.clear_default(scene, {obj for obj in bpy.data.objects if obj.library} | set(collection.all_objects))
    try:
        foreign = collection.library is not None
        if foreign or collection in scene.collection.children_recursive and any(obj.get(HERE) for obj in collection.all_objects):
            Shelf.taking = True
            if foreign:
                bpy.data.orphans_purge(do_local_ids=False, do_linked_ids=True, do_recursive=True)
            _top, rig = adder.append_character(scene, bpy.path.abspath(source), name, folder)
        else:
            for parent in [scene.collection, *scene.collection.children_recursive]:
                if collection.name in parent.children:
                    parent.children.unlink(collection)
            _top, rig = adder.arrive(scene, collection, folder)
    except (RuntimeError, OSError) as error:
        drop.Work.say(f'{name}: {error}', 'ERROR')
        return None
    finally:
        Shelf.taking = False
    if rig is not None:
        rig[HERE] = True
        if isinstance(rig.get(drop.KEPT), bpy.types.Text) and not (folder / drop.MODEL).is_file():
            drop.unpack(rig)            # its export is not in this computer any more
        if where is not None:
            rig.location = where
        for obj in bpy.context.view_layer.objects.selected:
            obj.select_set(False)
        if bpy.context.view_layer.objects.get(rig.name):
            rig.select_set(True)
            bpy.context.view_layer.objects.active = rig
    bpy.ops.ed.undo_push(message=f'Add {name}')
    drop.Work.say(f'{name} is here, from the library.')
    return None


def register_props():
    bpy.types.WindowManager.kkbridge_export = bpy.props.PointerProperty(type=KKBRIDGE_PG_export)
    bpy.app.handlers.blend_import_post.append(arrived)
    add_keys()


def unregister_props():
    remove_keys()
    if hasattr(bpy.types.WindowManager, 'kkbridge_export'):
        del bpy.types.WindowManager.kkbridge_export
    handlers = bpy.app.handlers.blend_import_post
    for old in list(handlers):
        if getattr(old, '__name__', '') == arrived.__name__ and getattr(old, '__module__', '') == __name__:
            handlers.remove(old)


CLASSES = (KKBRIDGE_OT_bring, KKBRIDGE_PG_file, KKBRIDGE_PG_export, KKBRIDGE_OT_choose_cards, KKBRIDGE_OT_choose_clothes, KKBRIDGE_OT_export_remove,
           KKBRIDGE_OT_export_cards, KKBRIDGE_OT_export_cancel, KKBRIDGE_PT_export_cards)


from . import dress  # noqa: E402  it uses this file
