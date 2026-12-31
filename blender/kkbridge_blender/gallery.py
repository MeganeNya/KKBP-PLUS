"""Choose what CharaStudio exported by its picture, as "Import .pmx" of KKBP does with the characters.

Every export already has a picture somewhere: the preview.png that the exporters write or, in the older ones, the
one inside the scene file of CharaStudio. They are gathered in out/Previews, one folder for each kind of import, and
the file browser opens there. Choosing a picture of a scene, a scenery or a Timeline only fills in the folder of its
section: the options can be changed, and its button brings it. A take goes straight to the selected character.
"""
import json
import os
import re
import shutil
import struct
import zlib
from pathlib import Path

import bpy

FOLDER, INDEX, SCENES = 'Previews', 'index.json', 'scene_files.json'
TAKE, FRAME = '.kkface.json', 'fotograma'
# kind: folder of its pictures, words of its button, what it does
KINDS = {
    'ALL': ('Open all', 'Choose a scene by its picture',
            'Shows a picture of every scene exported with EXPORT ALL. The one you choose is only filled in below: '
            'check the options and press "Open all"'),
    'SCENERY': ('Scenery', 'Choose the scenery by its picture',
                'Shows a picture of every scenery exported from CharaStudio. The one you choose is only filled in below: '
                'check the options and press "Import scenery"'),
    'TIMELINE': ('Timeline', 'Choose the Timeline by its picture',
                 'Shows a picture of every take. The one you choose is only filled in below, with the characters of this '
                 'file that have the same names: check them and press "Import scene"'),
    'TAKE': ('Take', 'Choose the take by its picture',
             'Shows a picture of every take, one for each character that was in it. The one you choose is put on '
             'the selected character'),
}
CHOSEN = 'Chosen by its picture. Check the options and press "{}".'
STUDIO_DATE = re.compile(r'(\d{4})_(\d\d)(\d\d)_(\d\d)(\d\d)_\d\d_\d+')
DISPLAY = [('DEFAULT', 'Default', '', 0), ('LIST_VERTICAL', 'Vertical list', '', 1),
           ('LIST_HORIZONTAL', 'Horizontal list', '', 2), ('THUMBNAIL', 'Thumbnails', '', 3)]
SORT = [('DEFAULT', 'Default', '', 0), ('FILE_SORT_ALPHA', 'Name', '', 1), ('FILE_SORT_EXTENSION', 'Extension', '', 2),
        ('FILE_SORT_TIME', 'Date', '', 3), ('FILE_SORT_SIZE', 'Size', '', 4)]


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=0), encoding='utf-8')


# ---------------------------------------------------------------- what is there

class Export:
    """A folder that CharaStudio wrote: out/<scene>, or its fotograma/ (EXPORT FRAME)."""

    def __init__(self, folder, scene, files):
        self.folder, self.scene, self.files = folder, scene, files      # files: name -> DirEntry
        self.date, self.takes, self.names = 0.0, [], []
        self.has_all = 'todo.json' in files
        self.scenery = None
        if 'escenario' in files:
            inside = {entry.name: entry for entry in os.scandir(folder / 'escenario')}
            if 'escena.json' in inside:
                self.scenery = inside
        names = [name for name in files if name.endswith(TAKE)]
        stamps = [files[name] for name in names] + ([files['todo.json']] if self.has_all else [])
        stamps += [self.scenery['escena.json']] if self.scenery else []
        self.date = max((entry.stat().st_mtime for entry in stamps), default=0.0)
        from . import kkbp_scene
        for name in sorted(names):
            index, label = kkbp_scene.take_name(folder / name)
            # an older take does not have the exact body, and KKBridge asks to export it again
            if kkbp_scene.has_exact_body(folder / name):
                self.takes.append((name, index, label))
            self.names.append(label)
        if self.has_all:
            listed = [str(item.get('nombre', '')).strip() for item in read_json(folder / 'todo.json').get('personajes', [])]
            self.names = [name for name in listed if name] or self.names


def exports(out):
    """Every export under KKBridge's out folder, and the takes that are loose in it."""
    found, loose = [], {}
    with os.scandir(out) as entries:
        entries = list(entries)
    for entry in entries:
        if entry.name.endswith(TAKE):
            loose[entry.name] = entry
        if not entry.is_dir() or entry.name == FOLDER:
            continue
        try:
            files = {item.name: item for item in os.scandir(entry.path)}
            found.append(Export(Path(entry.path), entry.name, files))
            if FRAME in files:
                inside = {item.name: item for item in os.scandir(files[FRAME].path)}
                found.append(Export(Path(files[FRAME].path), entry.name, inside))
        except OSError as error:
            print(f'KKBridge gallery: {entry.name}: {error}')
    return found, Export(Path(out), '', loose) if loose else None


def together(names):
    """Haruno Chika x2 + Moe"""
    return ' + '.join(name + (f' x{names.count(name)}' if names.count(name) > 1 else '') for name in dict.fromkeys(names))


def label(export, names=()):
    """Words under the picture: the scene and who is in it. A scene that only has the date Studio gave it starts by who."""
    date = STUDIO_DATE.fullmatch(export.scene)
    scene = '{}-{}-{} {}.{}'.format(*date.groups()) if date else export.scene
    if export.folder.name == FRAME:
        scene += ' (frame)'
    parts = [scene, together(list(names))]
    return ' - '.join(part for part in (reversed(parts) if date else parts) if part)


def items(out, kind):
    """(words, folder, take or None, export, date, names) of everything that this kind of import can bring."""
    found, loose = exports(out)
    rows = []
    for export in found:
        if kind == 'ALL' and export.folder.name != FRAME and (export.has_all or export.names):
            rows.append((label(export, export.names), export.folder, None, export, export.date, export.names))
        elif kind == 'SCENERY' and export.scenery:
            rows.append((label(export), export.folder, None, export, export.date, export.names))
        elif kind == 'TIMELINE' and export.takes:
            names = [name for _file, _index, name in export.takes]
            rows.append((label(export, names), export.folder, None, export, export.date, names))
        elif kind == 'TAKE':
            rows += single(export)
    if loose and kind in ('TIMELINE', 'TAKE'):
        rows += single(loose)
    return rows


def single(export):
    names = [name for _file, _index, name in export.takes]
    rows = []
    for file, index, name in export.takes:
        who = f'{name} {index}' if names.count(name) > 1 else name
        where = label(export) if export.scene else 'loose take'
        rows.append((f'{who} - {where}', export.folder, file, export, export.files[file].stat().st_mtime, [name]))
    return rows


# ---------------------------------------------------------------- their pictures

class Pictures:
    """Finds a picture for each export, looking in the farther places only when the near ones have none."""

    def __init__(self, out, gallery):
        self.out, self.gallery = out, gallery
        self.game = next((folder for folder in out.parents if (folder / 'UserData').is_dir()), None)
        self.known = read_json(gallery / SCENES)        # scene -> its file, '' if there is none
        self.walked = self.portraits = None

    def scene_file(self, export):
        name = export.scene
        if not name or self.game is None:
            return None
        known = self.known.get(name)
        if known is None or (known and not Path(known).is_file()):
            if self.walked is None:                     # CharaStudio names the export as the scene file
                self.walked = {}
                for data in ('Studio', 'studio'):
                    for folder, _folders, files in os.walk(self.game / 'UserData' / data / 'scene'):
                        for file in files:
                            if file.lower().endswith('.png'):
                                self.walked.setdefault(file[:-4], os.path.join(folder, file))
            known = self.known[name] = self.walked.get(name, '')
            write_json(self.gallery / SCENES, self.known)
        return Path(known) if known else None

    def portrait(self, names):
        """The picture that KKBP's gallery has of one of these characters, the newest."""
        from .kkbp_scene import norm
        if self.portraits is None:
            self.portraits = {}
            folder = self.game / 'Export_PMX' / FOLDER if self.game else None
            if folder and folder.is_dir():
                for picture, export in sorted(read_json(folder / INDEX).items(), key=lambda pair: pair[1]):
                    self.portraits[norm(re.sub(r'^(\d+_)?(Studio_)?', '', export))] = folder / picture
        for name in names:
            path = self.portraits.get(norm(name))
            if path is not None and path.is_file():
                return path
        return None

    def find(self, kind, export, names):
        whole = export.folder / 'preview.png' if 'preview.png' in export.files and export.scene else None
        empty = export.folder / 'escenario/preview.png' if export.scenery and 'preview.png' in export.scenery else None
        near, far = (empty, whole) if kind == 'SCENERY' else (whole, empty)
        return near or self.scene_file(export) or far or self.portrait(names)


def only_picture(path):
    """The picture of a PNG without what Koikatsu saves after it (a scene file can take many megabytes)."""
    with open(path, 'rb') as file:
        data = [file.read(8)]
        if data[0] != b'\x89PNG\r\n\x1a\n':
            raise ValueError(f'{path.name} is not a PNG')
        while True:
            head = file.read(8)
            if len(head) < 8:
                raise ValueError(f'{path.name} is cut')
            size, kind = struct.unpack('>I4s', head)
            data += (head, file.read(size + 4))
            if kind == b'IEND':
                return b''.join(data)


def blank():
    """A plain card, for an export without any picture: its name is under it."""
    wide, high = 320, 180
    lines = b''.join(b'\0' + bytes((58 + 40 * y // high, 62 + 40 * y // high, 74 + 44 * y // high)) * wide for y in range(high))
    chunks = ((b'IHDR', struct.pack('>IIBBBBB', wide, high, 8, 2, 0, 0, 0)), (b'IDAT', zlib.compress(lines)), (b'IEND', b''))
    return b'\x89PNG\r\n\x1a\n' + b''.join(struct.pack('>I', len(data)) + name + data + struct.pack('>I', zlib.crc32(name + data))
                                           for name, data in chunks)


def file_name(words, used):
    words = re.sub(r'[\x00-\x1f<>:"/\\|?*]', '_', words).strip(' .') or 'No name'
    while len(words.encode()) > 180:
        words = words[:-1]
    name, number = words + '.png', 2
    while name.casefold() in used:
        name, number = f'{words} ({number}).png', number + 1
    used.add(name.casefold())
    return name


def prepare(out, kind):
    """Folder with the pictures of this kind of import, up to date. None if there is nothing to show."""
    rows = items(out, kind)
    if not rows:
        return None
    gallery = out / FOLDER
    folder = gallery / KINDS[kind][0]
    folder.mkdir(parents=True, exist_ok=True)
    pictures, before, index, used = Pictures(out, gallery), read_json(folder / INDEX), {}, set()
    drawn = set(os.listdir(folder))
    for words, target, take, export, date, names in sorted(rows, key=lambda row: (row[4], row[0])):
        name = file_name(words, used)
        source = pictures.find(kind, export, names)
        entry = {'folder': target.relative_to(out).as_posix(), 'take': take, 'date': date,
                 'picture': f'{source}|{source.stat().st_mtime_ns}' if source else ''}
        index[name] = entry
        if before.get(name) == entry and name in drawn:
            continue
        path = folder / name
        try:
            path.write_bytes(only_picture(source) if source else blank())
        except (OSError, ValueError) as error:
            print(f'KKBridge gallery: {error}')
            path.write_bytes(blank())
        os.utime(path, (date, date))                    # the browser puts the newest exports first
    for name in drawn - set(index) - {INDEX}:           # that export was deleted or has another name now
        if name in before:
            (folder / name).unlink(missing_ok=True)
    if index != before:
        write_json(folder / INDEX, index)
    return folder


def choice(path):
    """(folder of the export, file of its take or None) of a picture of the gallery; None for any other file."""
    path = Path(bpy.path.abspath(str(path)))
    if path.parent.parent.name != FOLDER:
        return None
    entry = read_json(path.parent / INDEX).get(path.name)
    return (path.parent.parent.parent / entry['folder'], entry['take']) if entry else None


# ---------------------------------------------------------------- choose and import

class KKBRIDGE_OT_gallery(bpy.types.Operator):
    bl_idname = 'kkbridge.gallery'
    bl_label = 'Choose'
    bl_options = {'UNDO'}

    kind: bpy.props.EnumProperty(items=[(key, words[0], words[2]) for key, words in KINDS.items()],
                                 options={'HIDDEN', 'SKIP_SAVE'})
    filepath: bpy.props.StringProperty(subtype='FILE_PATH', options={'HIDDEN', 'SKIP_SAVE'})
    # from the menu of a dropped picture (drop.py), which already knows the export
    folder: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    take: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    filter_glob: bpy.props.StringProperty(default='*.png', options={'HIDDEN'})
    display_type: bpy.props.EnumProperty(items=DISPLAY, options={'HIDDEN', 'SKIP_SAVE'})
    sort_method: bpy.props.EnumProperty(items=SORT, options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def description(cls, _context, properties):
        if properties.folder:       # in the menu of a dropped picture
            return 'Brings it from the export of this picture, with the settings of the KKBridge tab'
        return KINDS[properties.kind][2]

    @classmethod
    def poll(cls, context):
        from .open_scene import KKBRIDGE_OT_open_all
        return context.mode == 'OBJECT' and not KKBRIDGE_OT_open_all.running

    def fail(self, message):
        self.report({'ERROR'}, message)
        return {'CANCELLED'}

    def invoke(self, context, event):
        from .other_take import takes_folder
        out = takes_folder(context)
        if out is None:
            return self.fail('KKBridge\'s out folder was not found. Choose the folder with the button beside it.')
        try:
            folder = prepare(Path(out), self.kind)
        except OSError as error:
            return self.fail(f'The pictures could not be prepared: {error}')
        if folder is None:
            return self.fail('CharaStudio has not exported anything of this kind yet.')
        self.filepath = str(folder) + '/'
        self.display_type, self.sort_method = 'THUMBNAIL', 'FILE_SORT_TIME'
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def draw(self, context):
        layout = self.layout
        layout.label(text='Choose the picture', icon='IMAGE_DATA')
        if self.kind != 'TAKE':
            layout.label(text='Nothing is imported yet', icon='INFO')
        if self.kind == 'ALL':
            from . import open_scene
            open_scene.draw_options(layout, context)
        elif self.kind == 'SCENERY':
            from . import scenery_panel
            scenery_panel.draw_options(layout, context.scene.kkbridge_escenario, short=True)
        elif self.kind == 'TIMELINE':
            layout.prop(context.scene.kkbridge_escena, 'use_camera')
        else:
            layout.label(text='For the selected character', icon='USER')

    def execute(self, context):
        chosen = (Path(self.folder), self.take or None) if self.folder else choice(self.filepath)
        if chosen is None:
            return self.fail('Choose one of the pictures.')
        folder, take = chosen
        if not (folder / take if take else folder).exists():
            return self.fail('That export was deleted.')
        if self.kind != 'TAKE':
            getattr(self, 'choose_' + self.kind.lower())(context, folder, take)
            if not self.folder:                         # from the panel: its button brings it when the options are ready
                return {'FINISHED'}
        try:
            return getattr(self, 'import_' + self.kind.lower())(context, folder, take)
        except RuntimeError as error:                   # Blender raises what the other operator reports as an error
            return self.fail(re.sub(r'^Error:\s*', '', str(error)).strip())

    def ready(self, settings, button):
        settings.status = CHOSEN.format(button)
        if not self.folder:
            self.report({'INFO'}, settings.status)

    def choose_all(self, context, folder, _take):
        settings = context.scene.kkbridge_todo
        settings.folder = str(folder)
        self.ready(settings, 'Open all')

    def choose_scenery(self, context, folder, _take):
        settings = context.scene.kkbridge_escenario
        settings.folder = str(folder)
        self.ready(settings, 'Import scenery')

    def choose_timeline(self, context, folder, take):
        from . import kkbp_take, other_take
        settings = context.scene.kkbridge_escena
        settings.folder = str(folder)                   # reads the folder and finds who is who by name
        if take:                                        # a loose one: the others there are of other scenes
            for index in reversed(range(len(settings.characters))):
                if Path(settings.characters[index].take).name != take:
                    settings.characters.remove(index)
            settings.camera = ''
        rows = settings.characters
        if len(rows) == 1 and rows[0].rig is None:
            rows[0].rig = kkbp_take.kkbp_rig(context) or other_take.target_armature(context)
        missing = [row.label for row in rows if row.rig is None]
        if missing:
            settings.status = 'Say who is who above and press "Import scene".'
            self.report({'WARNING'}, 'Choose in the panel the character for: ' + ', '.join(missing))
        else:
            self.ready(settings, 'Import scene')

    def import_all(self, _context, _folder, _take):
        bpy.ops.kkbridge.open_all('INVOKE_DEFAULT')
        return {'FINISHED'}

    def import_scenery(self, context, _folder, _take):
        bpy.ops.kkbridge.import_scenario('EXEC_DEFAULT')
        self.report({'INFO'}, context.scene.kkbridge_escenario.status)
        return {'FINISHED'}

    def import_timeline(self, context, _folder, _take):
        settings = context.scene.kkbridge_escena
        if any(row.rig is None for row in settings.characters):
            return {'FINISHED'}                         # the panel asks who is who
        bpy.ops.kkbridge.import_scene_kkbp('EXEC_DEFAULT')
        self.report({'INFO'}, settings.status + ' Press Space to play.')
        return {'FINISHED'}

    def import_take(self, context, folder, take):
        from . import kkbp_take, other_take
        rig, other = kkbp_take.kkbp_rig(context), other_take.target_armature(context)
        if rig is not None:
            bpy.ops.kkbridge.apply_take_kkbp('EXEC_DEFAULT', filepath=str(folder / take),
                                             reference=kkbp_take.known_export(context, rig))
        elif other is not None:
            other.kkbridge_otro_toma = str(folder / take)       # finds its export too
            if not other.kkbridge_otro_export:
                self.report({'WARNING'}, 'Choose the KKBP export of the character of that take in the panel, and press "Apply take".')
                return {'FINISHED'}
            bpy.ops.kkbridge.apply_take_other('EXEC_DEFAULT')
        else:
            return self.fail('Select a character first.')
        self.report({'INFO'}, 'Take applied. Press Space to play.')
        return {'FINISHED'}


def button(layout, kind):
    row = layout.row()
    row.scale_y = 1.4
    row.operator(KKBRIDGE_OT_gallery.bl_idname, text=KINDS[kind][1], icon='IMAGE_DATA').kind = kind


CLASSES = (KKBRIDGE_OT_gallery,)
