"""Import a whole KKBridge scene: every character onto its KKBP character, plus Studio's camera.

A folder from "Export Timeline to VMD" holds one "<n>_<name>_timeline.kkface.json"
(and .vmd) per character, plus camera.vmd. Each take goes to the KKBP character
assigned to it, through kkbp_take, so every character ends up where it was in
the scene. The camera goes in with camera_vmd.py.
"""
import json
import re
from pathlib import Path

import bpy

from . import gallery, kkbp_take, other_take

TAKE_SUFFIX = '.kkface.json'


def is_kkbp_rig(_self, obj):
    return obj.type == 'ARMATURE' and bool(obj.get('rig'))


def is_character(_self, obj):
    """KKBP characters and any other character armature, not our helper armatures."""
    return obj.type == 'ARMATURE' and not other_take.is_helper(obj)


def norm(text):
    return re.sub(r'[\s_\-・.]+', '', str(text)).casefold()


def take_name(path):
    stem = path.name[:-len(TAKE_SUFFIX)]
    match = re.fullmatch(r'(\d+)_(.*?)_?timeline', stem)
    return (int(match.group(1)), match.group(2).strip() or stem) if match else (0, stem)


def has_exact_body(path):
    try:
        with open(path, encoding='utf-8-sig') as handle:
            return '"bodyCapture"' in handle.read(8192)
    except OSError:
        return False


def find_camera(folder):
    exact = folder / 'camera.vmd'
    if exact.is_file():
        return exact
    return next(iter(sorted(p for p in folder.glob('*.vmd') if 'camera' in p.stem.lower())), None)


def rig_changed(self, context):
    """KKBP character: its own export. Any other character: the export of the take's Koikatsu character."""
    if self.rig is None:
        return
    if self.rig.get('rig'):
        self.reference = kkbp_take.known_export(context, self.rig) or self.reference
    else:
        self.reference = other_take.find_source_export(context, self.take)


def scan(context, settings):
    settings.characters.clear()
    settings.camera = ''
    settings.status = ''
    if not settings.folder:
        return
    folder = Path(bpy.path.abspath(settings.folder))
    if folder.is_file():
        folder = folder.parent
    if not folder.is_dir():
        settings.status = 'That folder was not found.'
        return
    takes = sorted((take_name(path), path) for path in folder.glob('*' + TAKE_SUFFIX))
    rigs = [obj for obj in context.scene.objects if is_kkbp_rig(None, obj)]
    used = set()
    for (index, name), path in takes:
        row = settings.characters.add()
        row.take = str(path)
        row.label = f'{index} · {name}' if index else name
        row.exact = has_exact_body(path)
        matches = [rig for rig in rigs if rig.name not in used and norm(rig.get('name', '')) == norm(name)]
        if len(matches) == 1:
            row.rig = matches[0]
            used.add(matches[0].name)
    camera = find_camera(folder)
    settings.camera = str(camera) if camera else ''
    if not takes:
        settings.status = 'There are no KKBridge takes (.kkface.json) in this folder.'
    else:
        settings.status = f'{len(takes)} character(s) in the take' + (', with camera.' if camera else ', without camera.')


def folder_changed(self, context):
    scan(context, self)


class KKBRIDGE_SceneCharacter(bpy.types.PropertyGroup):
    take: bpy.props.StringProperty()
    label: bpy.props.StringProperty()
    exact: bpy.props.BoolProperty()
    rig: bpy.props.PointerProperty(name='Character', type=bpy.types.Object, poll=is_character, update=rig_changed,
                                   description='A KKBP character or any other character, also of other games')
    reference: bpy.props.StringProperty(name='KKBP export', subtype='FILE_PATH',
                                        description=kkbp_take.EDIT_BONES + ' of the KKBP export of the Koikatsu '
                                        'character of this row')


class KKBRIDGE_SceneSettings(bpy.types.PropertyGroup):
    folder: bpy.props.StringProperty(name='Take folder', update=folder_changed,
                                     description='Folder with the .vmd and .kkface.json of "Export Timeline to VMD"')
    characters: bpy.props.CollectionProperty(type=KKBRIDGE_SceneCharacter)
    camera: bpy.props.StringProperty()
    use_camera: bpy.props.BoolProperty(name='Import Studio\'s camera', default=True)
    show_old: bpy.props.BoolProperty(name='Previous method (VMD and prepared character)', default=False,
                                     description='The buttons from before: import and prepare with VMD')
    status: bpy.props.StringProperty()


def import_camera(context, path):
    from . import camera_vmd
    previous = context.scene.camera
    obj, status = camera_vmd.import_camera(context, path)
    # Preserve MMD's animated field of view. Use the previous Studio camera
    # only as a fallback when the angle property has not initialized yet.
    if obj.data.animation_data:
        fallback = previous.data.angle_y if previous and previous.type == 'CAMERA' else 0.785398
        if not 0.0 < fallback < 3.141593:
            fallback = 0.785398
        for curve in obj.data.animation_data.drivers:
            driver = curve.driver
            if curve.data_path == 'lens' and 'tan(angle/2)' in driver.expression:
                driver.expression = driver.expression.replace(
                    'tan(angle/2)', f'tan((angle if angle > 0 else {fallback:.9f})/2)')
                context.view_layer.update()
    return ' ' + status


class KKBRIDGE_OT_scan_scene(bpy.types.Operator):
    bl_idname = 'kkbridge.scan_scene_kkbp'
    bl_label = 'Read the folder'
    bl_description = 'Reads the characters and the camera of the folder again'

    def execute(self, context):
        scan(context, context.scene.kkbridge_escena)
        return {'FINISHED'}


def has_take(rig, take):
    """Whether this rig already follows a take with this file name (the same export,
    even if the folder was renamed or exported again into its own scene folder)."""
    for key in (kkbp_take.STATE, other_take.STATE):
        try:
            state = json.loads(rig.get(key) or '{}')
        except (TypeError, ValueError):
            continue
        if state.get('take') and Path(state['take']).name == Path(take).name:
            return True
    return False


class KKBRIDGE_OT_import_scene_kkbp(bpy.types.Operator):
    bl_idname = 'kkbridge.import_scene_kkbp'
    bl_label = 'Import scene'
    bl_description = ('Applies the take to every assigned KKBP character, in its place of the scene, '
                      'and imports Studio\'s camera')
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def fail(self, settings, message):
        settings.status = message
        self.report({'ERROR'}, message)
        return {'CANCELLED'}

    def execute(self, context):
        settings = context.scene.kkbridge_escena
        rows = [row for row in settings.characters if row.rig is not None]
        if not rows:
            return self.fail(settings, 'Assign its KKBP character to every character of the take you want to import.')
        names = [row.rig.name for row in rows]
        if len(set(names)) != len(names):
            return self.fail(settings, 'Do not assign the same KKBP character to two characters of the take.')
        for row in rows:
            if not row.exact:
                return self.fail(settings, f'{row.label}: the take is from before October 31. Export it again.')
            if row.rig.get('rig') and not row.reference:
                return self.fail(settings, f'{row.label}: its KKBP export is missing ({kkbp_take.EDIT_BONES}).')
        # A rig that already follows this same take is left alone, so adding a second
        # character and pressing "Import scene" again keeps the first one (and its
        # .kkmotion capture, which forbids re-applying a take) as it is.
        kept = [row for row in rows if has_take(row.rig, row.take)]
        rows = [row for row in rows if row not in kept]
        if not rows:
            return self.fail(settings, 'All the assigned characters already have this take. To change it use '
                                       '"Change take" on each one.')
        applied, frames = [], []
        try:
            for row in rows:
                if row.rig.get('rig'):
                    summary = kkbp_take.apply_take(context, row.rig, row.take, row.reference)
                else:
                    summary = other_take.apply_take_other(context, row.rig, row.take, row.reference)
                applied.append(row.rig)
                frames.append(summary['frames'])
        except Exception as error:
            for rig in reversed(applied):
                if rig.get('rig'):
                    kkbp_take.remove_take(context, rig)
                else:
                    other_take.remove_take_other(context, rig)
            label = rows[len(applied)].label
            return self.fail(settings, f'{label}: {error} No take was applied.')
        note = ''
        if settings.use_camera and settings.camera:
            try:
                note = import_camera(context, settings.camera)
            except Exception as error:
                note = f' The camera could not be imported: {error}'
        scene = context.scene
        scene.frame_start, scene.frame_end = 0, max(scene.frame_end, max(frames) - 1)
        scene.frame_set(0)
        from . import studio_scenery
        if studio_scenery.scenario_tree(scene)[0]:
            studio_scenery.sync_light_layers(scene)
        settings.status = f'{len(rows)} character(s) in place, {max(frames)} frames.{note}'
        if kept:
            settings.status += ' Already had this take (no changes): ' + ', '.join(row.rig.name for row in kept) + '.'
        self.report({'INFO'}, settings.status + ' Press Space to play.')
        return {'FINISHED'}


class KKBRIDGE_OT_browse_folder(bpy.types.Operator):
    """Folder picker that always opens in KKBridge's out folder, where the takes and scenarios are,
    instead of the last folder Blender's file browser used."""
    bl_idname = 'kkbridge.browse_folder'
    bl_label = 'Choose folder'
    bl_description = 'Opens KKBridge\'s out folder to choose the take or the scenery'
    bl_options = {'INTERNAL'}

    target: bpy.props.EnumProperty(items=(('kkbridge_escena', 'Take', ''),
                                          ('kkbridge_escenario', 'Scenery', '')),
                                   options={'HIDDEN', 'SKIP_SAVE'})
    directory: bpy.props.StringProperty(subtype='DIR_PATH', options={'HIDDEN', 'SKIP_SAVE'})
    filter_folder: bpy.props.BoolProperty(default=True, options={'HIDDEN', 'SKIP_SAVE'})

    def invoke(self, context, event):
        folder = other_take.takes_folder(context)
        if folder is None:
            current = Path(bpy.path.abspath(getattr(context.scene, self.target).folder or '//'))
            folder = current if current.is_dir() else None
        if folder is not None:
            self.directory = str(folder) + '/'
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        getattr(context.scene, self.target).folder = self.directory
        return {'FINISHED'}


def folder_row(layout, target):
    row = layout.row(align=True)
    row.prop(getattr(bpy.context.scene, target), 'folder', text='')
    row.operator(KKBRIDGE_OT_browse_folder.bl_idname, text='', icon='FILE_FOLDER').target = target
    return row


def draw(layout, context):
    settings = context.scene.kkbridge_escena
    box = layout.box()
    box.label(text='KKBridge scene (new)', icon='SCENE_DATA')
    gallery.button(box, 'TIMELINE')
    row = folder_row(box, 'kkbridge_escena')
    row.operator(KKBRIDGE_OT_scan_scene.bl_idname, text='', icon='FILE_REFRESH')
    for item in settings.characters:
        card = box.box()
        card.label(text=item.label, icon='USER' if item.exact else 'ERROR')
        card.prop(item, 'rig')
        if not item.exact:
            card.label(text='Take from before October 31: export it again', icon='INFO')
        elif item.rig is not None:
            kkbp = bool(item.rig.get('rig'))
            if item.reference:
                card.label(text=('' if kkbp else 'Take of: ') + Path(item.reference).parent.name, icon='FILE_FOLDER')
            elif kkbp:
                card.prop(item, 'reference')
            else:
                card.prop(item, 'reference', text='Export of the character of the take')
    if settings.camera:
        box.prop(settings, 'use_camera', text='Import the camera (' + Path(settings.camera).name + ')')
    box.operator(KKBRIDGE_OT_import_scene_kkbp.bl_idname, icon='IMPORT')
    if settings.status:
        box.label(text=settings.status)


def register_props():
    bpy.types.Scene.kkbridge_escena = bpy.props.PointerProperty(type=KKBRIDGE_SceneSettings)


def unregister_props():
    if hasattr(bpy.types.Scene, 'kkbridge_escena'):
        del bpy.types.Scene.kkbridge_escena


CLASSES = (KKBRIDGE_SceneCharacter, KKBRIDGE_SceneSettings, KKBRIDGE_OT_scan_scene, KKBRIDGE_OT_import_scene_kkbp,
           KKBRIDGE_OT_browse_folder)
