"""Drop a picture of Koikatsu on the 3D view and choose what to bring.

What the picture can be:
  a character card (UserData/chara, or from anywhere)    the character, exported by CharaStudio if it is open
  a picture of KKBP's gallery (Export_PMX/Previews)      that character
  a picture of KKBridge's gallery (out/Previews), a preview.png, or a scene file of CharaStudio that was exported
                                                         a menu: everything, one character, the scenery, the motion
  any other picture                                      what Blender does with it

A character that comes from a card lives only in the Blender file. Its textures are packed there, and the data that KKBP
and KKBridge read later from the export goes in a text of the file (KEPT). The export and the .blend that KKBP makes are
temporary, and are deleted when Blender closes unless the user saves them on the computer with the button.

CharaStudio is asked through two files in BepInEx/plugins/KKBridge/blender; see KKBP.StudioMotion.Cards.cs.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import sys
import textwrap
import time
import uuid
import zlib
from pathlib import Path

import bpy

from . import open_scene, character_kkbp, kkbp_scene, gallery, character_toon, character_pbr, kkbp_take, other_take

EXPORTS, MODEL = 'Export_PMX', 'model.pmx'
CARDS = 'cards.json'                        # in Export_PMX: md5 of a card -> its export, of the ones saved on the computer
KEPT = 'kkbridge_kept'                      # on the rig: text of this file with the data of its export
TEMPORARY = 'kkbridge_temporary'            # on the rig: folder of its export, while it is temporary
IMPORT_DIR = 'kkbp_import_dir'
CHARA, CHARA_INSIDE = 'kkbridge_chara', 'kkbridge_chara_inside'     # on a card of the library: its file, and it from UserData/chara
SCENE, SCENE_INSIDE = 'kkbridge_scene', 'kkbridge_scene_inside'     # on a scene of the library: todo.json of its export, and it from OUT
OUT = 'BepInEx/plugins/KKBridge/out'
PARTS = {'characters': 'characters', 'scenery': 'scenery', 'motion': 'motion', 'physics': 'physics', 'camera': 'camera'}
DEFAULT_SCENE = {'Camera', 'Cube', 'Light'}
# seconds: for CharaStudio to answer, to finish, of an old temporary, and that the last message stays at the bottom
ANSWER, LIMIT, LEFTOVER, SHOWN = 8.0, 600.0, 86400.0, 12.0
LOST = 25.0                         # seconds with neither the request nor an answer: it is asked again


# ---------------------------------------------------------------- what the picture is

class OnlyInStudio(ValueError):
    """A scene of CharaStudio that KKBridge has not exported: what to do is explained in a window."""


class Found:
    """What a dropped picture leads to. Everything is optional."""

    def __init__(self, title):
        self.title = title
        self.card = None            # a card that has to be exported
        self.models = []            # (name, folder in Export_PMX)
        self.missing = []           # names without a KKBP export
        self.clothes = None         # an outfit of UserData/coordinate, for the character that is here
        self.folder = self.take = self.export = None


def game_of(path, context):
    root = open_scene.game_root(Path(path))
    if root is None:
        roots = other_take.export_roots(context)
        root = roots[0].parent if roots else None
    return root


def tail(path):
    """What Koikatsu saved after the picture of a PNG."""
    data = Path(path).read_bytes()
    return data[len(gallery.only_picture(Path(path))):]


def character_name(data):
    """Name in the first character of a card, as KKBP writes it: last name and first name."""
    found = []
    for key in (b'\xa8lastname', b'\xa9firstname'):
        at = data.find(key)
        if at < 0:
            return ''
        at += len(key)
        size = data[at]
        if 0xa0 <= size <= 0xbf:
            size, at = size - 0xa0, at + 1
        elif size == 0xd9:
            size, at = data[at + 1], at + 2
        else:
            return ''
        found.append(data[at:at + size].decode('utf-8', 'replace'))
    return ' '.join(found).strip()


def is_card(data):
    return b'KoiKatuChara' in data[:64]


def same_name(root, name, limit=3):
    """Newest exports of the characters with this name."""
    wanted, found = kkbp_scene.norm(name), []
    with os.scandir(root / EXPORTS) as entries:
        for entry in entries:
            if kkbp_scene.norm(re.sub(r'^(\d+_)?(Studio_)?', '', entry.name)) == wanted and entry.is_dir():
                found.append(Path(entry.path))
    found = [folder for folder in sorted(found, key=lambda path: path.name, reverse=True) if folder.name not in Temporary.now]
    return [folder for folder in found if (folder / MODEL).is_file()][:limit]


def export_day(folder):
    date = re.match(r'(\d{4})(\d\d)(\d\d)(\d\d)(\d\d)', folder.name)
    return '{}-{}-{} {}:{}'.format(*date.groups()) if date else folder.name


def previews():
    """KKBP's gallery module, if KKBP is on."""
    return next((module for name, module in list(sys.modules.items())
                 if name.endswith('kkbp.extras.export_previews') and hasattr(module, 'export_of')), None)


def of_export(folder, take=None):
    """What a folder of KKBridge's out has."""
    found = Found('')
    found.folder, found.take = folder, take
    if take:
        name = kkbp_scene.take_name(folder / take)[1]
        model = open_scene.newest_export(open_scene.game_root(folder), name)
        found.title = name
        found.models, found.missing = ([(name, model)], []) if model else ([], [name])
        return found
    scene = folder.parent.name if folder.name == gallery.FRAME else folder.name
    export = found.export = gallery.Export(folder, scene, {entry.name: entry for entry in os.scandir(folder)})
    found.title = gallery.label(export, export.names)
    for character in open_scene.read_plan(folder)[0]:
        if character.export is None:
            found.missing.append(character.label)
        elif character.export not in [model for _name, model in found.models]:
            found.models.append((character.label, character.export))
    return found


def identify(path, context):
    """Found of a picture, None if it is not from Koikatsu, or ValueError with what to tell the user."""
    path = Path(path)
    if path.suffix.lower() != '.png':
        return None
    chosen = gallery.choice(path)
    if chosen is not None:
        if not (chosen[0] / chosen[1] if chosen[1] else chosen[0]).exists():
            raise ValueError('That export was deleted.')
        return of_export(*chosen)
    kkbp = previews()
    model = kkbp.export_of(path) if kkbp else None
    root = game_of(path, context)
    if model is None and root and (root / EXPORTS) in path.parents:         # a texture or preview.png of an export
        inside = root / EXPORTS / path.relative_to(root / EXPORTS).parts[0]
        model = inside if (inside / MODEL).is_file() else None
    if model is not None:
        name = re.sub(r'^(\d+_)?(Studio_)?', '', model.name).strip()
        found = Found(name)
        found.models = [(name, model)]
        return found
    out = other_take.takes_folder(context)
    if out and Path(out) in path.parents and path.parent != Path(out):      # a preview.png of KKBridge
        parts = path.relative_to(out).parts
        frame = len(parts) > 2 and parts[1] == gallery.FRAME
        return of_export(Path(out).joinpath(*parts[:2 if frame else 1]))
    try:
        data = tail(path)
    except (OSError, ValueError):
        return None                 # Blender will say what is wrong with it
    if is_card(data):
        found = Found(character_name(data) or path.stem)
        found.card = path
        return found
    if b'KoiKatuClothes' in data[:64]:
        found = Found(export_cards.coordinate_name(path))
        found.clothes = path
        return found
    if out and (Path(out) / path.stem).is_dir():                            # CharaStudio names the export as the scene
        return of_export(Path(out) / path.stem)
    if b'KoiKatuChara' in data:
        raise OnlyInStudio('this scene has to be exported once in CharaStudio, with EXPORT ALL')
    return None


# ---------------------------------------------------------------- what is temporary

def forget(folder):
    """Delete a temporary export and the .blend that KKBP made with it."""
    shutil.rmtree(folder, ignore_errors=True)
    folder.with_name(folder.name + '.blend').unlink(missing_ok=True)
    folder.with_name(folder.name + '.blend1').unlink(missing_ok=True)


class Temporary:
    """The exports made for this Blender. They are also in a list on disk, for the ones that a crash leaves behind."""
    now = {}                        # name of the export -> {'folder', 'card' (export_cards.key_of), 'name'}

    @staticmethod
    def list_file(root):
        return root / 'BepInEx/plugins/KKBridge/blender/temporary.json'

    @classmethod
    def add(cls, folder, card, name):
        cls.now[folder.name] = {'folder': folder, 'card': card, 'name': name}
        cls.change(folder, time.time())

    @classmethod
    def change(cls, folder, when):
        file = cls.list_file(folder.parent.parent)
        listed = gallery.read_json(file)
        listed.pop(folder.name, None)
        if when:
            listed[folder.name] = when
        gallery.write_json(file, listed)

    @classmethod
    def drop(cls, folder, delete=True):
        cls.now.pop(folder.name, None)
        if delete:
            forget(folder)
        cls.change(folder, None)

    @classmethod
    def clean(cls, root):
        """Take away what a Blender that did not close well left more than a day ago."""
        for name, when in gallery.read_json(cls.list_file(root)).items():
            if name not in cls.now and time.time() - when > LEFTOVER and Path(name).name == name:
                cls.drop(root / EXPORTS / name)

    @classmethod
    def with_card(cls, card):
        return next((entry['folder'] for entry in cls.now.values()
                     if entry['card'] == card and (entry['folder'] / MODEL).is_file()), None)


@bpy.app.handlers.persistent
def closing(*_):
    for entry in list(Temporary.now.values()):
        try:
            Temporary.drop(entry['folder'])
        except OSError as error:
            print(f'KKBridge: {entry["folder"]} could not be deleted: {error}')


# ---------------------------------------------------------------- the data that travels in the Blender file

def keep_data(rig, folder):
    """Put the data of the export (about 1 MB, without pictures nor models) in the Blender file."""
    files = {path.relative_to(folder).as_posix(): path.read_text(encoding='utf-8-sig') for path in folder.rglob('*.json')}
    packed = base64.b85encode(zlib.compress(json.dumps(files, ensure_ascii=False).encode(), 9)).decode()
    text = bpy.data.texts.new(f'KKBridge data of {rig.name}')
    text.from_string('\n'.join([folder.name] + [packed[at:at + 4000] for at in range(0, len(packed), 4000)]))
    rig[KEPT] = text
    unpack(rig)


def unpack(rig):
    """Write that data in the temporary folder of this Blender and point the character to it."""
    text = rig.get(KEPT)
    if not isinstance(text, bpy.types.Text):
        return
    name, *lines = text.as_string().split('\n')
    folder = Path(bpy.app.tempdir) / 'kkbridge' / Path(name).name
    if not (folder / kkbp_take.EDIT_BONES).is_file():
        for file, content in json.loads(zlib.decompress(base64.b85decode(''.join(lines)))).items():
            path = folder / file
            if folder not in path.parents or '..' in path.parts:
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding='utf-8')
    before = rig.get(IMPORT_DIR, '')
    rig[IMPORT_DIR] = str(folder) + '/'
    if (folder / kkbp_take.EDIT_BONES).is_file():
        rig[kkbp_take.EXPORT] = str(folder / kkbp_take.EDIT_BONES)
    for scene in bpy.data.scenes:
        settings = getattr(scene, 'kkbp', None)
        if settings and settings.import_dir and (settings.import_dir == before or Path(settings.import_dir).name == folder.name):
            settings.import_dir = str(folder) + '/'


@bpy.app.handlers.persistent
def opened(*_):
    """A file with characters that live only in it."""
    Work.waiting.clear()            # what was being brought was for the file before
    if Work.now:
        Work.now['cancelled'] = True
    for rig in bpy.data.objects:
        if rig.type != 'ARMATURE' or KEPT not in rig:
            continue
        try:
            unpack(rig)
        except (OSError, ValueError, zlib.error) as error:
            print(f'KKBridge: the data of {rig.name} could not be read: {error}')


# ---------------------------------------------------------------- bringing it

class Turn:
    """CharaStudio has one folder to talk with Blender, and there can be several: yours, and the one of the launcher. The one
    that is talking signs the folder, and the others wait. The launcher signs it too while it records (launcher.py)."""
    SIGN, GONE, DEAD = 'owner.json', 30.0, 180.0    # seconds without news: of who signed, and of CharaStudio
    me = uuid.uuid4().hex

    @staticmethod
    def age(file):
        try:
            return time.time() - file.stat().st_mtime
        except OSError:
            return None

    @classmethod
    def take(cls, talk):
        """Whether it is the turn of this Blender. It has to be asked for again and again, also to keep it."""
        sign = talk / cls.SIGN
        try:
            with open(sign, 'x', encoding='utf-8') as file:
                json.dump({'id': cls.me}, file)
            return True
        except FileExistsError:
            pass
        if gallery.read_json(sign).get('id') == cls.me:
            os.utime(sign)
            return True
        if (cls.age(sign) or 0) > cls.GONE:         # that Blender was closed
            sign.unlink(missing_ok=True)
        return False

    @classmethod
    def free(cls, talk):
        """Whether CharaStudio has nothing of another: a Blender with an older KKBridge does not sign."""
        asked, answer = cls.age(talk / 'request.json'), cls.age(talk / 'status.json')
        if asked is not None and asked < cls.GONE:
            return False
        if answer is None:
            return True
        return answer > (cls.DEAD if gallery.read_json(talk / 'status.json').get('state') == 'working' else 5)

    @classmethod
    def leave(cls, talk):
        if gallery.read_json(talk / cls.SIGN).get('id') == cls.me:
            (talk / cls.SIGN).unlink(missing_ok=True)


class Work:
    """The cards and exports that were dropped, one after the other."""
    waiting = []                    # dicts: name, and card or folder
    now = None
    arrived = ''                    # the last character that came
    message, level = '', 'INFO'
    until = 0.0                     # when the bar at the bottom goes back to Blender's own text

    @classmethod
    def add(cls, **item):
        cls.waiting.append(item)
        if not bpy.app.timers.is_registered(step):
            bpy.app.timers.register(step, first_interval=0.1, persistent=True)

    @classmethod
    def say(cls, message, level='INFO'):
        cls.message, cls.level = message, level
        cls.until = time.monotonic() + SHOWN
        print('KKBridge drop:', message)
        redraw()


def redraw():
    """The progress is in the panel and in the bar at the bottom of Blender, which is always in sight."""
    for window in bpy.context.window_manager.windows:
        window.workspace.status_text_set(f'Koikatsu · {Work.message}' if Work.message and time.monotonic() < Work.until else None)
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def step():
    """One look at the character in progress; a timer of Blender."""
    try:
        if Work.now is None:
            if not Work.waiting:
                return None
            item = Work.now = Work.waiting.pop(0)
            item['began'] = time.monotonic()
            item['stage'] = begin(item)
        else:
            item = Work.now
            item['stage'] = globals()['stage_' + item['stage']](item)
        redraw()
    except Exception as error:      # a character that fails does not stop the next ones
        item = Work.now
        if item.get('talk'):
            Turn.leave(item['talk'])
        if item.get('own'):
            Temporary.drop(item['folder'])
        Work.say(f'{item["name"]}: {error}', 'ERROR')
        item['stage'] = None
        if item.get('batch'):       # export_cards.py lists them all at the end
            item['batch'].end(item, error)
            item = None
        if item:
            popup(item['name'], str(error))
    if Work.now is not None and Work.now['stage'] is None:
        Work.now = None
    if Work.now:
        Work.until = time.monotonic() + SHOWN
    if Work.now or Work.waiting:
        return 0.5
    redraw()
    return 1.0 if time.monotonic() < Work.until else None


def begin(item):
    if item.get('folder'):
        return import_stage(item)
    item['md5'] = hashlib.md5(item['card'].read_bytes()).hexdigest()
    root, batch = item['root'], item.get('batch')
    item['key'] = export_cards.key_of(item)             # the same card with other outfits is another export
    saved = gallery.read_json(root / EXPORTS / CARDS).get(item['key'])
    if saved and (root / EXPORTS / saved / MODEL).is_file():
        item['folder'] = root / EXPORTS / saved
        if batch:
            batch.end(item, note='it was already exported')
            return None
        return import_stage(item)
    again = None if batch else Temporary.with_card(item['key'])
    if again:                       # dropped before in this session: what is left of it is used again
        item['folder'], item['card_only'] = again, True
        return import_stage(item)
    Temporary.clean(root)
    item['talk'] = root / 'BepInEx/plugins/KKBridge/blender'
    item['talk'].mkdir(parents=True, exist_ok=True)
    return stage_turn(item)


def stage_turn(item):
    """Ask CharaStudio for it, when it is not making something for another Blender."""
    talk, batch, root = item['talk'], item.get('batch'), item['root']
    if item.get('cancelled'):
        Turn.leave(talk)
        if batch:
            raise RuntimeError('stopped')
        Work.say(f'{item["name"]}: cancelled.')
        return None
    if not Turn.take(talk) or not Turn.free(talk):
        Work.message = f'{item["name"]}: waiting, CharaStudio is making something for another Blender…'
        return 'turn'
    card, item['began'], item['missing'] = item['card'].read_bytes(), time.monotonic(), None
    lost = gallery.read_json(talk / 'status.json')      # Blender was closed before collecting it
    if lost.get('folder') and Path(lost['folder']).name not in Temporary.now:
        forget(root / EXPORTS / Path(lost['folder']).name)
    (talk / 'status.json').unlink(missing_ok=True)
    item['id'] = uuid.uuid4().hex
    item.setdefault('asked', []).append(item['id'])
    (talk / 'card.png').write_bytes(card)
    request = {'id': item['id'], 'card': 'card.png'}
    if item.get('outfits'):
        request['outfits'], request['coordinates'] = [slot for slot, _file, _name in item['outfits']], []
        for slot, file, _name in item['outfits']:
            request['coordinates'].append(f'clothes_{slot}.png' if file else '')
            if file:
                (talk / f'clothes_{slot}.png').write_bytes(Path(file).read_bytes())
    else:                           # Studio always puts on the first outfit, also when the card was saved with another one
        try:
            worn = export_cards.read_card(item['card'])['worn']
        except ValueError:
            worn = 0
        if worn:
            request['outfits'] = [worn]
    gallery.write_json(talk / 'request.new', request)
    os.replace(talk / 'request.new', talk / 'request.json')
    Work.say(f'{item["name"]}: asking CharaStudio…')
    return 'studio'


def clean_talk(item):
    for file in ('card.png', 'status.json', *(path.name for path in item['talk'].glob('clothes_*.png'))):
        (item['talk'] / file).unlink(missing_ok=True)
    Turn.leave(item['talk'])


def stage_studio(item):
    Turn.take(item['talk'])
    answer = gallery.read_json(item['talk'] / 'status.json')
    waited = time.monotonic() - item['began']
    request = item['talk'] / 'request.json'
    if answer.get('id') in item['asked'] and answer['id'] != item['id']:
        # It was not lost, only slow to answer: the second request would make the same thing again.
        if gallery.read_json(request).get('id') == item['id']:
            request.unlink(missing_ok=True)
            item['id'] = answer['id']
    if answer.get('id') != item['id']:
        # CharaStudio answers as soon as it takes the request, but with the disk busy that can be many seconds. Without
        # request nor answer for longer than that, another Blender wrote over it.
        waiting = request.is_file()
        if waiting or not Turn.free(item['talk']):
            item['missing'] = None
        elif item['missing'] is None:
            item['missing'] = time.monotonic()
        elif time.monotonic() - item['missing'] > LOST and not item.get('cancelled') and item.setdefault('again', 0) < 5:
            item['again'] += 1
            return stage_turn(item)
        if not item.get('cancelled') and (waited < ANSWER or not waiting and item.get('again', 0) < 5):     # nobody took it: it is closed
            return 'studio'
        request.unlink(missing_ok=True)     # it must not start by surprise later
        clean_talk(item)
        if item.get('batch'):
            raise RuntimeError('stopped' if item.get('cancelled') else 'CharaStudio does not answer. Open it, on any scene, and export again.')
        if item.get('cancelled'):
            Work.say(f'{item["name"]}: cancelled.')
            return None
        no_studio(item)
        return None
    if answer.get('state') == 'working':
        if waited > LIMIT:
            raise RuntimeError('CharaStudio did not finish. Look at its window.')
        Work.message = f'{item["name"]}: {answer.get("message", "")} in CharaStudio… {int(waited)} s' \
            + (' (cancelling)' if item.get('cancelled') else '')
        return 'studio'
    clean_talk(item)
    folder = item['root'] / EXPORTS / Path(answer['folder']).name if answer.get('folder') else None
    if item.get('batch'):
        problem = 'stopped' if item.get('cancelled') else None if answer.get('state') == 'done' else \
            answer.get('message') or 'CharaStudio could not export it.'
        if problem:
            if folder:
                forget(folder)
            raise RuntimeError(problem)
        item['folder'] = folder
        export_cards.finish(item)
        return None
    if folder:
        item['folder'], item['own'], item['card_only'] = folder, True, True
        Temporary.add(folder, item['key'], item['name'])
    if answer.get('state') != 'done':
        raise RuntimeError(answer.get('message') or 'CharaStudio could not export it.')
    if item.get('cancelled'):
        Temporary.drop(folder)
        Work.say(f'{item["name"]}: cancelled.')
        return None
    if item.get('outfits'):
        export_cards.write_names(item)
    return import_stage(item)


def no_studio(item):
    """Without CharaStudio only the exports from before can be used, and maybe they are not this same card."""
    others = same_name(item['root'], item['name'])
    text = 'CharaStudio does not answer. Open it (it can be on any scene) and drop the card again.'
    Work.say(f'{item["name"]}: {text}', 'ERROR')

    def draw(menu, _context):
        menu.layout.label(text=text)
        if others:
            menu.layout.separator()
            menu.layout.label(text='Or use what is already exported with that name:')
        for folder in others:
            character_row(menu.layout, f'{item["name"]}, exported {export_day(folder)}', folder)
    show(draw, item['name'], 'ERROR')


def import_stage(item):
    adder = open_scene.add_character_module()
    if adder is None:
        raise RuntimeError('Enable KKBP to import characters.')
    if adder.Job.current is not None:
        Work.say(f'{item["name"]}: waiting for KKBP to finish another character…')
        return 'free'
    context = bpy.context
    if context.mode != 'OBJECT':
        raise RuntimeError('Go back to Object Mode and drop it again.')
    clear_default(context.scene)
    item['rigs'] = {obj.name for obj in bpy.data.objects if obj.type == 'ARMATURE'}
    bpy.ops.kkbp.add_character('EXEC_DEFAULT', directory=str(item['folder']) + '/', filepath='', style=True)
    if adder.Job.current is None:
        raise RuntimeError(adder.Job.message or 'KKBP did not start the import.')
    return 'kkbp'


def stage_free(item):
    if item.get('cancelled'):
        if item.get('own'):
            Temporary.drop(item['folder'])
        Work.say(f'{item["name"]}: cancelled.')
        return None
    return import_stage(item) if open_scene.add_character_module().Job.current is None else 'free'


def stage_kkbp(item):
    job = open_scene.add_character_module().Job
    if job.current is not None:
        if item.get('cancelled'):
            bpy.ops.kkbp.cancel_add_character()
            if item.get('own'):
                Temporary.drop(item['folder'])
            Work.say(f'{item["name"]}: cancelled.')
            return None
        Work.message = f'{item["name"]}: KKBP is preparing it… {int(time.monotonic() - item["began"])} s'
        return 'kkbp'
    if job.message.startswith('Error'):
        raise RuntimeError(job.message)
    rig = next((obj for obj in bpy.data.objects if obj.type == 'ARMATURE' and obj.name not in item['rigs']
                and obj.get(IMPORT_DIR) == str(item['folder']) + '/'), None)
    if rig is None:
        raise RuntimeError('KKBP did not bring the character.')
    Work.arrived = rig.name
    if item.get('card'):
        rig['kkbridge_card'] = str(item['card'])            # dress.CARD: to put other clothes on it
    if item.get('card_only'):
        rig[TEMPORARY] = item['folder'].name
        keep_data(rig, item['folder'])
    if 'shown' in item:             # with several outfits KKBP leaves them all on, one over the other
        bpy.context.view_layer.objects.active = rig
        try:
            bpy.ops.kkbp.show_outfit(number=f'{item["shown"]:02d}')
        except (AttributeError, RuntimeError) as error:
            print(f'KKBridge: {error}')
    bpy.ops.ed.undo_push(message=f'Drop {item["name"]}')
    Work.say(f'{item["name"]} is here, in {int(time.monotonic() - item["began"])} s.')
    return None


def clear_default(scene, but=()):
    """Blender's cube, lamp and camera of a new file, as KKBP's own import does; and its plain colours."""
    others = [obj for obj in bpy.data.objects if obj not in but]
    if bpy.data.filepath or {obj.name for obj in others} != DEFAULT_SCENE:
        return
    for obj in others:
        bpy.data.objects.remove(obj)
    scene.view_settings.view_transform = 'Standard'
    scene.view_settings.look = 'None'


# ---------------------------------------------------------------- menus

def show(draw, title, icon='NONE'):
    window = bpy.context.window or bpy.context.window_manager.windows[0]
    if bpy.app.background:
        return
    with bpy.context.temp_override(window=window):
        bpy.context.window_manager.popup_menu(draw, title=title, icon=icon)


def popup(title, message):
    show(lambda menu, _context: [menu.layout.label(text=line) for line in open_scene.re_wrap(message)], title, 'ERROR')


def explain_scene(name):
    """The three steps for a scene that was never exported."""
    def draw(menu, _context):
        layout = menu.layout
        layout.label(text='The picture of a scene only has the list of what is in it.')
        layout.label(text='The models and the motion are in CharaStudio, so it has to export them once:')
        layout.separator()
        layout.label(text='1.  Open this scene in CharaStudio', icon='FILE_FOLDER')
        layout.label(text='2.  Press its KKBridge button, and there EXPORT ALL', icon='EXPORT')
        layout.label(text='3.  Drop this same picture here again', icon='IMAGE_DATA')
        layout.separator()
        layout.label(text='Only the first time. After that it works with CharaStudio closed.', icon='INFO')
    bpy.app.timers.register(lambda: show(draw, f'{name} is still only in CharaStudio', 'INFO'), first_interval=0.1)


def character_row(layout, text, folder):
    row = layout.operator(KKBRIDGE_OT_bring.bl_idname, text=text, icon='ARMATURE_DATA')
    row.folder, row.name = str(folder), text


def looks():
    """[(key, name, description)] of KKBP's panel: the drawn one first. Empty if this KKBP does not have them."""
    settings = getattr(bpy.context.scene, 'kkbp', None)
    if settings is None or 'cycles_style' not in settings.bl_rna.properties:
        return []
    items = settings.bl_rna.properties['cycles_style'].enum_items
    return sorted(((item.identifier, item.name, item.description) for item in items), key=lambda item: item[0] != 'OFF')


def ask_look(name):
    """While the character is on its way: nobody waits for the answer, and without it the look is the one of the panel."""
    if looks():
        bpy.app.timers.register(lambda: show(draw_looks, f'{name} is coming. How should it look?', 'SHADING_RENDERED'), first_interval=0.1)


class Ask:
    """The cards that wait for the answer of their window: CharaStudio has to know the outfits before it starts."""
    cards = []                      # (dict for Work.add, export_cards.read_card of it)
    look = ''                       # the one of the panel before asking


def bring_cards(cards, others=()):
    """Characters of cards (dicts for Work.add). If there are outfits to choose it asks for them and for the look in one
    window; if not they start at once. others: names of what is already on its way."""
    choose = []
    for item in cards:
        try:
            card = export_cards.read_card(item['card'])
        except (ValueError, OSError):
            card = {'outfits': []}  # CharaStudio will say what is wrong with it
        if len(export_cards.different(card)) > 1 and not bpy.app.background:
            choose.append((item, card))
        else:
            Work.add(**item)
    if choose:
        Ask.cards = choose

        def ask():
            with bpy.context.temp_override(window=bpy.context.window or bpy.context.window_manager.windows[0]):
                bpy.ops.kkbridge.drop_outfits('INVOKE_DEFAULT')
        bpy.app.timers.register(ask, first_interval=0.1)        # not while Blender is still handling the drop
        return
    names = [*others, *(item['name'] for item in cards)]
    if names:
        ask_look(names[0] if len(names) == 1 else f'{len(names)} characters')


class KKBRIDGE_OT_drop_outfits(bpy.types.Operator):
    bl_idname = 'kkbridge.drop_outfits'
    bl_label = 'Bring from Koikatsu'
    bl_description = 'Asks for the look and the outfits of the characters that were dropped'
    bl_options = {'INTERNAL'}

    which: bpy.props.EnumProperty(name='Outfits', options={'SKIP_SAVE'}, items=(
        ('CARD', 'The one on each card', 'Each character with the outfit that its card wears'),
        ('ALL', 'All', 'Every outfit of the card, in the same character. The repeated ones come once'),
        ('CHOOSE', 'Choose', 'The outfits that you tick, in the same character')))
    ticks: bpy.props.BoolVectorProperty(name='Outfit', size=32, options={'SKIP_SAVE'}, description='Bring this outfit')

    def invoke(self, context, _event):
        if not Ask.cards:
            return {'CANCELLED'}
        self.which = 'CARD' if Ask.cards[1:] else 'CHOOSE'
        if not Ask.cards[1:]:
            card = Ask.cards[0][1]
            for slot in export_cards.different(card)[:32]:
                self.ticks[slot] = card['outfits'][slot] == card['outfits'][card['worn']]
        Ask.look = context.scene.kkbp.cycles_style if looks() else ''
        title = Ask.cards[0][0]['name'] if not Ask.cards[1:] else f'{len(Ask.cards)} characters'
        return context.window_manager.invoke_props_dialog(self, width=380, title=title, confirm_text='Bring')

    def draw(self, context):
        layout = self.layout
        if looks():
            layout.label(text='How should it look?', icon='SHADING_RENDERED')
            column = layout.column(align=True)
            column.prop(context.scene.kkbp, 'cycles_style', expand=True)
            about = next(about for key, _name, about in looks() if key == context.scene.kkbp.cycles_style)
            for line in textwrap.wrap(about, 62):
                column.label(text=line)
            layout.separator()
        layout.label(text='Which outfits?', icon='MATCLOTH')
        row = layout.row(align=True)
        for key in ('CARD', 'ALL', 'CHOOSE') if Ask.cards[1:] else ('CHOOSE', 'ALL'):
            row.prop_enum(self, 'which', key)
        if self.which == 'CHOOSE':
            slots = sorted({slot for _item, card in Ask.cards for slot in export_cards.different(card)})
            grid = layout.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
            for slot in slots[:32]:
                grid.prop(self, 'ticks', index=slot, text=export_cards.slot_name(slot))
        layout.label(text='More outfits take longer. Change them later in the KKBP panel', icon='INFO')

    def execute(self, _context):
        cards, Ask.cards = Ask.cards, []
        for item, card in cards:
            worn = [slot for slot in export_cards.different(card) if card['outfits'][slot] == card['outfits'][card['worn']]]
            slots = range(len(card['outfits'])) if self.which == 'ALL' else [slot for slot, on in enumerate(self.ticks) if on]
            chosen = [] if self.which == 'CARD' else export_cards.plan(card, 'CHOOSE', slots, [])[0]
            if chosen and [slot for slot, _file, _name in chosen] != worn:      # only the one it wears: the same as always
                slots = [slot for slot, _file, _name in chosen]
                item.update(outfits=chosen, several=True, shown=worn[0] if worn[0] in slots else slots[0])
            Work.add(**item)
        return {'FINISHED'}

    def cancel(self, context):
        if Ask.look:
            context.scene.kkbp.cycles_style = Ask.look
        Work.say(', '.join(item['name'] for item, _card in Ask.cards) + ': cancelled.')
        Ask.cards = []


def draw_looks(menu, context):
    now = context.scene.kkbp.cycles_style
    menu.layout.operator_context = 'EXEC_DEFAULT'
    for key, name, about in looks():
        row = menu.layout.operator(KKBRIDGE_OT_drop_look.bl_idname, text=f'{name}:  {about[0].lower()}{about[1:]}',
                                   icon='RADIOBUT_ON' if key == now else 'RADIOBUT_OFF')
        row.look = key
    menu.layout.separator()
    menu.layout.label(text='You can change it later, in KKBridge > Look of the selected character', icon='INFO')


def draw_choices(layout, context, found):
    layout.operator_context = 'EXEC_DEFAULT'

    def row(kind, text, icon, take=''):
        button = layout.operator(gallery.KKBRIDGE_OT_gallery.bl_idname, text=text, icon=icon)
        button.kind, button.folder, button.take = kind, str(found.folder), take
    export = found.export
    parts = open_scene.parts_of(found.folder) if export else None           # None: exported with the button, whole
    if export and export.folder.name != gallery.FRAME and (export.has_all or export.names) and (parts is None or {'characters', 'scenery'} & parts):
        what = [word for part, word in PARTS.items() if parts is None or part in parts]
        layout.operator(KKBRIDGE_OT_drop_scene.bl_idname, text='Everything: ' + ' and '.join((', '.join(what[:-1]), what[-1]) if what[1:] else what),
                        icon='PACKAGE').folder = str(found.folder)
        layout.separator()
    for name, folder in found.models[:12]:
        character_row(layout, f'Only {name}', folder)
    if export and export.scenery:
        row('SCENERY', 'Only the scenery', 'SCENE_DATA')
    if export and export.takes:
        row('TIMELINE', 'Only the motion, on the characters of this file', 'ACTION')
    if found.take:
        rig = kkbp_take.kkbp_rig(context) or other_take.target_armature(context)
        if rig:
            row('TAKE', f'Only the motion, on {rig.name}', 'ACTION', found.take)
        else:
            layout.label(text='For the motion, drop it with a character selected', icon='INFO')
    for name in dict.fromkeys(found.missing):
        layout.label(text=f'{name} has no KKBP export', icon='INFO')


def out_of_library(full_name, key, inside_key, place):
    """What the library brought is only a picture and the place of a file: (that file, its name, where it was dropped), and
    nothing of it stays in this Blender. None if it is not there any more."""
    collection = next((item for item in bpy.data.collections if item.name_full == full_name), None)
    if collection is None:
        return None
    context, name = bpy.context, collection.name
    path, inside = Path(collection.get(key, '')), collection.get(inside_key, '')
    empties = [obj for obj in context.scene.objects if obj.type == 'EMPTY' and obj.instance_collection == collection]
    point = empties[-1].matrix_world.translation.copy() if empties else None
    for obj in empties:
        bpy.data.objects.remove(obj)
    if collection.library is None:
        bpy.data.collections.remove(collection)
    else:
        bpy.data.orphans_purge(do_local_ids=False, do_linked_ids=True, do_recursive=True)
    if not path.is_file() and inside:       # the game is somewhere else now
        root = game_of(path, context)
        path = root / 'UserData' / place / inside if root else path
    return path, name, point


def card_from_library(full_name):
    """A character of the library that was not exported yet: the same as dropping its card."""
    found = out_of_library(full_name, CHARA, CHARA_INSIDE, 'chara')
    if found is None:
        return
    path, name, _point = found
    root = game_of(path, bpy.context)
    if root is None or not path.is_file():
        popup(name, f'Its card is not there any more: {path}')
        return
    bring_cards([{'name': name, 'card': path, 'root': root}])


def scene_from_library(full_name):
    """A whole scene of the library (launcher_library.py): what CharaStudio exported of it is in the game, and it asks what to bring."""
    found = out_of_library(full_name, SCENE, SCENE_INSIDE, f'../{OUT}')
    if found is None:
        return
    path, name, _point = found
    if not path.is_file():
        popup(name, f'What CharaStudio exported of this scene is not there any more: {path.parent}. Make it again with the launcher, in Scenes.')
        return
    scene = of_export(path.parent)
    show(lambda menu, context: draw_choices(menu.layout, context, scene), name, 'IMAGE_DATA')


class KKBRIDGE_OT_drop(bpy.types.Operator):
    bl_idname = 'kkbridge.drop'
    bl_label = 'Bring from Koikatsu'
    bl_description = 'Brings the character of a card, or what a picture of KKBridge or KKBP shows'
    bl_options = {'INTERNAL'}

    directory: bpy.props.StringProperty(subtype='DIR_PATH', options={'HIDDEN', 'SKIP_SAVE'})
    files: bpy.props.CollectionProperty(type=bpy.types.OperatorFileListElement, options={'HIDDEN', 'SKIP_SAVE'})
    filepath: bpy.props.StringProperty(subtype='FILE_PATH', options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        paths = [Path(self.directory) / file.name for file in self.files if file.name] or [Path(self.filepath)]
        menus, cards, coming = [], [], []
        for path in paths:
            try:
                path = Path(bpy.path.abspath(str(path)))
                found = identify(path, context)
                if found is None:
                    if not give_back(context, path):
                        self.report({'ERROR'}, f'{path.name} has nothing of Koikatsu')
                    continue
                root = game_of(path, context)
                if root is None:
                    raise ValueError('The folder of the game was not found.')
            except OnlyInStudio as error:
                self.report({'WARNING'}, f'{path.stem}: {error}')
                explain_scene(path.stem)
                continue
            except (ValueError, OSError) as error:
                self.report({'ERROR'}, f'{path.name}: {error}')
                continue
            if found.clothes:
                export_cards.dress.start(context, found.clothes, export_cards.dress.target(context), found.title, self.report)
            elif found.card:
                cards.append({'name': found.title, 'card': found.card, 'root': root})
            elif found.folder is None:
                Work.add(name=found.title, folder=found.models[0][1], root=root)
                coming.append(found.title)
            else:
                menus.append(found)
        if menus:
            for item in cards:      # Blender shows one menu at a time: with several scenes, the first
                Work.add(**item)
            found = menus[0]        # and not while it is still handling the drop: it would close at once
            bpy.app.timers.register(lambda: show(lambda menu, ctx: draw_choices(menu.layout, ctx, found), found.title,
                                                 'IMAGE_DATA'), first_interval=0.1)
        else:
            bring_cards(cards, coming)
        return {'FINISHED'}


class KKBRIDGE_OT_drop_look(bpy.types.Operator):
    bl_idname = 'kkbridge.drop_look'
    bl_label = 'Look'
    bl_description = 'The character comes with this look, and the next ones too'
    bl_options = {'INTERNAL'}

    look: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        context.scene.kkbp.cycles_style = self.look         # KKBP gives it when the import ends
        if not (Work.now or Work.waiting) and Work.level != 'ERROR':
            rig = bpy.data.objects.get(Work.arrived)        # it was already here
            if rig:
                for obj in context.selected_objects:
                    obj.select_set(False)
                rig.select_set(True)
                context.view_layer.objects.active = rig
                return bpy.ops.kkbp.apply_cycles_style()
        return {'FINISHED'}


class KKBRIDGE_OT_drop_scene(bpy.types.Operator):
    bl_idname = 'kkbridge.drop_scene'
    bl_label = 'Bring the whole scene'
    bl_description = 'Brings the whole scene. It asks for the look first'
    bl_options = {'INTERNAL'}

    folder: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    look: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        scenario = context.scene.kkbridge_escenario
        if not self.look:
            folder, now = self.folder, scenario.character_style if scenario.mode == 'rtx' else 'STUDIO'
            rows = [('STUDIO', 'As in CharaStudio', 'the lights and materials of the game, in Eevee')] + [
                (item.identifier, item.name, item.description[0].lower() + item.description[1:])
                for item in scenario.bl_rna.properties['character_style'].enum_items]

            def draw(menu, _context):
                menu.layout.operator_context = 'EXEC_DEFAULT'
                for key, name, about in rows:
                    row = menu.layout.operator(KKBRIDGE_OT_drop_scene.bl_idname, text=f'{name}:  {about}',
                                               icon='RADIOBUT_ON' if key == now else 'RADIOBUT_OFF')
                    row.folder, row.look = folder, key
            bpy.app.timers.register(lambda: show(draw, 'How should the scene look?', 'SHADING_RENDERED'), first_interval=0.1)
            return {'FINISHED'}
        if self.look == 'STUDIO':
            scenario.mode = 'original'
        else:
            scenario.mode, scenario.character_style = 'rtx', self.look
        return bpy.ops.kkbridge.gallery('EXEC_DEFAULT', kind='ALL', folder=self.folder)


class KKBRIDGE_OT_bring(bpy.types.Operator):
    bl_idname = 'kkbridge.bring_character'
    bl_label = 'Bring this character'
    bl_description = 'Adds this character to the file, imported by KKBP in the background'
    bl_options = {'INTERNAL'}

    folder: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    name: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, _context):
        folder = Path(self.folder)
        name = re.sub(r'^(\d+_)?(Studio_)?', '', folder.name).strip()
        Work.add(name=name, folder=folder)
        ask_look(name)
        return {'FINISHED'}


class KKBRIDGE_OT_drop_cancel(bpy.types.Operator):
    bl_idname = 'kkbridge.drop_cancel'
    bl_label = 'Cancel'
    bl_description = 'Stops the characters that were dropped. What was exported for them is deleted'
    bl_options = {'INTERNAL'}

    def execute(self, _context):
        Work.waiting.clear()
        if Work.now:
            Work.now['cancelled'] = True
        return {'FINISHED'}


def temporary_of(rig):
    entry = Temporary.now.get(rig.get(TEMPORARY, '')) if rig else None
    return entry if entry and (entry['folder'] / MODEL).is_file() else None


class KKBRIDGE_OT_keep(bpy.types.Operator):
    bl_idname = 'kkbridge.keep_character'
    bl_label = 'Save on the computer'
    bl_description = ('Keeps the KKBP export of this character and its .blend (about 80 MB), to bring it to other files '
                      'without CharaStudio. Without this it is only in this Blender file')
    bl_options = {'INTERNAL'}

    rig: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, _context):
        rig = bpy.data.objects.get(self.rig)
        entry = temporary_of(rig)
        if entry is None:
            self.report({'ERROR'}, 'Its export is not there any more. Drop the card again to save it.')
            return {'CANCELLED'}
        folder = entry['folder']
        index = gallery.read_json(folder.parent / CARDS)
        index[entry['card']] = folder.name
        gallery.write_json(folder.parent / CARDS, index)
        Temporary.drop(folder, delete=False)
        self.report({'INFO'}, f'{entry["name"]} saved in {folder}')
        return {'FINISHED'}


def materials_of(objects):
    """Their materials, and the versions of them that KKBridge's styles remember."""
    found, more = set(), {slot.material for obj in objects for slot in obj.material_slots if slot.material}
    while more:
        found |= more
        more = {value for item in more for value in item.values() if isinstance(value, bpy.types.Material)} - found
    return found


class KKBRIDGE_OT_discard(bpy.types.Operator):
    bl_idname = 'kkbridge.discard_character'
    bl_label = 'Take it out'
    bl_description = 'Removes this character from the file, and everything that was made to bring it'
    bl_options = {'INTERNAL', 'UNDO'}

    rig: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        rig = bpy.data.objects.get(self.rig)
        top = next((child for child in context.scene.collection.children if rig and rig.name in child.all_objects), None)
        if top is None:
            self.report({'ERROR'}, 'That character is not in this scene.')
            return {'CANCELLED'}
        if any(obj != rig and obj.type == 'ARMATURE' and (obj.get('rig') or obj.get(IMPORT_DIR)) for obj in top.all_objects):
            self.report({'ERROR'}, 'There is another character in the same collection. Delete it by hand.')
            return {'CANCELLED'}
        name, entry, text = rig.get(TEMPORARY), temporary_of(rig), rig.get(KEPT)
        character_toon.restore(rig)                    # its Cycles style has lights of its own
        fill = [obj for obj in bpy.data.objects if obj.type == 'LIGHT' and obj.get(character_pbr.FILL) == rig]
        materials = materials_of(top.all_objects)
        data = {obj.data for obj in top.all_objects if obj.data}
        data.update(lamp.data for lamp in fill)
        inside = [top, *top.children_recursive]
        bpy.data.batch_remove({*top.all_objects, *fill, *inside})
        bpy.data.batch_remove([item for item in data if item.users == 0])
        users = bpy.data.user_map(subset=materials)     # KKBridge keeps the ones of a character from being cleaned up
        bpy.data.batch_remove([item for item in materials if not users.get(item, set()) - materials])
        if not character_kkbp.styled(context.scene):
            character_kkbp.release(context, context.scene)
        if isinstance(text, bpy.types.Text) and text.users <= 1:
            bpy.data.texts.remove(text)
        if entry and not any(obj.get(TEMPORARY) == name for obj in bpy.data.objects):
            Temporary.drop(entry['folder'])
        settings = getattr(context.scene, 'kkbp', None)
        if settings and settings.import_dir and Path(settings.import_dir).name == name:
            settings.import_dir = settings.character_name = ''
        return {'FINISHED'}


PLACES = (('CARDS', 'Chara cards', 'The characters of the game, UserData/chara'),
          ('CLOTHES', 'Outfits (coordinates)', 'The clothes saved in the game, UserData/coordinate. Drop one on a character and they wear it'),
          ('CHARACTERS', 'Characters already exported', 'KKBP\'s pictures, Export_PMX/Previews'),
          ('ALL', 'Whole scenes', 'Characters, scenery, motion and camera, of every scene of EXPORT ALL'),
          ('SCENERY', 'Only the scenery', 'The place of every scene that was exported, without characters'),
          ('TIMELINE', 'Only the motion, all the characters', 'The motion of every scene, for as many characters as it has'),
          ('TAKE', 'Only the motion, one character', 'A scene with several characters has one picture for each: drop the one you want on yours'))


class KKBRIDGE_OT_pictures(bpy.types.Operator):
    bl_idname = 'kkbridge.open_pictures'
    bl_label = 'Open the pictures to drag'
    bl_description = 'Opens the folder of the pictures in the file manager, to drag them from there to the 3D view'
    bl_options = {'INTERNAL'}

    place: bpy.props.EnumProperty(items=PLACES)

    def execute(self, context):
        out = other_take.takes_folder(context)
        roots = other_take.export_roots(context)
        game = roots[0].parent if roots else (open_scene.game_root(Path(out)) if out else None)
        folder = None
        try:
            if self.place == 'CARDS' and game:
                folder = next((path for path in (game / 'UserData/chara/female', game / 'UserData/chara') if path.is_dir()), None)
            elif self.place == 'CLOTHES' and game:
                folder = next((path for path in (game / 'UserData/coordinate',) if path.is_dir()), None)
            elif self.place == 'CHARACTERS' and game and previews():
                folder = previews().prepare(game / EXPORTS)
            elif self.place in gallery.KINDS and out:
                folder = gallery.prepare(Path(out), self.place)
        except OSError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        if folder is None:
            self.report({'ERROR'}, 'There are no pictures of that yet.')
            return {'CANCELLED'}
        bpy.ops.wm.path_open(filepath=str(folder))
        return {'FINISHED'}


# Blender gives a dropped picture to these two, by the view it falls on. While KKBridge is on it receives it in their
# place, and gives them back every one that is not from Koikatsu: with two receivers Blender asks with a menu each time.
BLENDERS = {'VIEW3D_FH_empty_image': 'object.empty_image_add',
            'VIEW3D_FH_camera_background_image': 'view3d.camera_background_image_add'}


def blenders():
    """(class, operator) of the ones that this Blender has."""
    module = sys.modules.get('bl_operators.view3d')
    return [(getattr(module, name), operator) for name, operator in BLENDERS.items() if hasattr(module, name)]


def give_back(context, path):
    """Do with a picture what Blender does without KKBridge. False if it would do nothing."""
    for handler, operator in blenders():
        if handler.poll_drop(context):
            module, function = operator.split('.')
            getattr(getattr(bpy.ops, module), function)('INVOKE_DEFAULT', True, filepath=str(path))
            return True
    return False


class KKBRIDGE_FH_picture(bpy.types.FileHandler):
    bl_idname = 'KKBRIDGE_FH_picture'
    bl_label = 'Bring from Koikatsu, or add the image'
    bl_import_operator = 'kkbridge.drop'
    bl_file_extensions = next((handler.bl_file_extensions for handler, _operator in blenders()), '.png')

    @classmethod
    def poll_drop(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D'


class KKBRIDGE_PT_drop(bpy.types.Panel):
    bl_idname = 'KKBRIDGE_PT_drop'
    bl_label = 'Drag a picture to the 3D view'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'KKBridge'

    def draw(self, context):
        box = self.layout
        box.operator_menu_enum(KKBRIDGE_OT_pictures.bl_idname, 'place', text='Open the pictures to drag', icon='FILE_FOLDER')
        if Work.now or Work.waiting:
            row = box.row(align=True)
            row.label(text=Work.message, icon='TIME')
            row.operator(KKBRIDGE_OT_drop_cancel.bl_idname, text='', icon='X')
            if Work.waiting:
                box.label(text=f'{len(Work.waiting)} more waiting')
        elif Work.message:
            for line in open_scene.re_wrap(Work.message):
                box.label(text=line, icon='ERROR' if Work.level == 'ERROR' else 'CHECKMARK')
        for rig in context.scene.objects:
            if rig.type != 'ARMATURE' or not temporary_of(rig):
                continue
            column = box.column(align=True)
            column.label(text=f'{temporary_of(rig)["name"]}: only in this file', icon='ARMATURE_DATA')
            row = column.row(align=True)
            row.operator(KKBRIDGE_OT_keep.bl_idname, text='Save on PC', icon='FILE_TICK').rig = rig.name
            row.operator(KKBRIDGE_OT_discard.bl_idname, icon='TRASH').rig = rig.name


CLASSES = (KKBRIDGE_OT_drop, KKBRIDGE_OT_drop_outfits, KKBRIDGE_OT_drop_look, KKBRIDGE_OT_drop_scene, KKBRIDGE_OT_bring, KKBRIDGE_OT_drop_cancel, KKBRIDGE_OT_keep, KKBRIDGE_OT_discard,
           KKBRIDGE_OT_pictures, KKBRIDGE_FH_picture, KKBRIDGE_PT_drop)
HANDLERS = ((bpy.app.handlers.load_post, opened), (bpy.app.handlers.exit_pre, closing))


def register_props():
    for handlers, function in HANDLERS:
        handlers.append(function)
    for handler, _operator in blenders():
        if handler.is_registered:
            bpy.utils.unregister_class(handler)


def unregister_props():
    for handler, _operator in blenders():
        if not handler.is_registered:
            bpy.utils.register_class(handler)
    for handlers, function in HANDLERS:
        for old in list(handlers):
            if getattr(old, '__name__', '') == function.__name__ and getattr(old, '__module__', '') == __name__:
                handlers.remove(old)


from . import export_cards  # noqa: E402  (it uses this module)
