"""Add another KKBP character to the open scene.

KKBP imports one character per .blend: its import code finds objects, materials and
the rig by the scene-wide character name. So each extra character is imported by
KKBP itself in a separate Blender (as KKBP's bulk import does), saved as its own
.blend next to the export folder, and appended here.

If that .blend already exists it is reused (opened in the separate Blender only to
record what is hidden, onto a temporary copy), unless "Import again" is on.
"""
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

import bpy

from . import export_previews

WORKER = Path(__file__).with_name('add_character_worker.py')
CAPA = 'kkbp_capa'
OCULTO = 'kkbp_oculto'
IMPORT_DIR = 'kkbp_import_dir'
EDIT_BONES = 'KK_EditBoneInfo.json'
EXPORT = 'kkbridge_export'  # read by KKBridge's "Take on KKBP character"
SETTINGS = ('shader_dropdown', 'use_rigify', 'sfw_mode', 'fix_seams', 'use_outline',
            'separate_clothes', 'unify_bone_orientation', 'face_control')

CLOSING_TIME = 10  # seconds the other Blender has to close once its result is written


class Job:
    """The import running in the separate Blender (one at a time)."""
    current = None
    message = ''

    def __init__(self, folder, blend, scene, mode, style=False):
        self.style = style      # give it the Cycles style of the panel once it is in the scene
        self.folder, self.blend, self.scene_name, self.mode = folder, blend, scene.name, mode
        self.name = folder.name
        self.work = Path(tempfile.mkdtemp(prefix='kkbp_agregar_'))
        self.result = self.work / 'result.json'
        self.log = self.work / 'log.txt'
        self.target = blend if mode == 'import' else self.work / 'copia.blend'
        # as the panel is now: changing it while this one is imported is already for the next one
        self.settings = {key: getattr(scene.kkbp, key) for key in SETTINGS if hasattr(scene.kkbp, key)}
        (self.work / 'settings.json').write_text(json.dumps(self.settings), encoding='utf-8')
        command = [bpy.app.binary_path, '--no-window-focus']
        if mode == 'reuse':
            command.append(str(blend))
        command += ['--python', str(WORKER), '--', mode, str(folder), str(self.work / 'settings.json'),
                    str(self.target), str(self.result)]
        self.started = time.monotonic()
        with open(self.log, 'w', encoding='utf-8') as log:
            self.process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)

    def status(self):
        seconds = int(time.monotonic() - self.started)
        verb = 'Importing' if self.mode == 'import' else 'Preparing'
        return f'{verb} {self.name}… {seconds // 60}:{seconds % 60:02d}'


def redraw():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def export_folder(path):
    """The KKBP export folder (the one with *_CharacterInfoData.json) for a chosen file or folder."""
    path = Path(bpy.path.abspath(path))
    if path.is_file():
        path = path.parent
    for candidate in (path, *list(path.parents)[:3]):
        if candidate.is_dir() and any(candidate.glob('*_CharacterInfoData.json')):
            return candidate
    return None


def default_directory(context):
    settings = context.scene.kkbp
    if settings.import_dir:
        for parent in Path(bpy.path.abspath(settings.import_dir)).parents:
            if parent.name == 'Export_PMX':
                return parent
    try:
        from .studio_motion import DEFAULT_GAME
        if (DEFAULT_GAME / 'Export_PMX').is_dir():
            return DEFAULT_GAME / 'Export_PMX'
    except ImportError:
        pass
    return None


def apply_view_layer(scene, top):
    """Restore what KKBP had excluded or hidden, from the marks the worker left."""
    for view_layer in scene.view_layers:
        def walk(layer_collection):
            mark = layer_collection.collection.get(CAPA)
            if mark is not None:
                layer_collection.exclude = bool(mark[0])
                layer_collection.hide_viewport = bool(mark[1])
            for child in layer_collection.children:
                walk(child)

        def find(layer_collection):
            if layer_collection.collection == top:
                return layer_collection
            for child in layer_collection.children:
                hit = find(child)
                if hit:
                    return hit
            return None

        top_layer = find(view_layer.layer_collection)
        if top_layer is not None:
            walk(top_layer)
        for obj in top.all_objects:
            if obj.get(OCULTO):
                try:
                    obj.hide_set(True, view_layer=view_layer)
                except RuntimeError:
                    pass


def register_rig_ui(rig):
    """Run the Rigify UI script that came with the rig, unless its panel is already there."""
    text = rig.get('rig_ui')
    rig_id = rig.data.get('rig_id')
    if not isinstance(text, bpy.types.Text):
        return
    if rig_id and hasattr(bpy.types, 'VIEW3D_PT_rig_ui_' + rig_id):
        return
    try:
        exec(compile(text.as_string(), text.name, 'exec'), {'__name__': '__main__'})
    except Exception as error:
        print(f'KKBP: could not turn on the Rigify interface of {rig.name}: {error}')


def append_character(scene, blend, collection_name, folder, face_control=True):
    with bpy.data.libraries.load(str(blend), link=False) as (source, target):
        if collection_name not in source.collections:
            raise RuntimeError(f'Collection "{collection_name}" not found in {Path(blend).name}.')
        target.collections = [collection_name]
    return arrive(scene, target.collections[0], folder, face_control)


def arrive(scene, top, folder, face_control=True):
    """Make at home in the scene a character that was just brought to this file: (its collection, its rig)."""
    scene.collection.children.link(top)
    apply_view_layer(scene, top)
    rig = next((obj for obj in top.all_objects if obj.type == 'ARMATURE' and obj.get('rig')), None)
    if rig is None:
        rig = next((obj for obj in top.all_objects if obj.type == 'ARMATURE' and obj.get('armature')
                    and not obj.name.startswith('Metarig')), None)
    if rig is not None:
        rig[IMPORT_DIR] = str(folder) + '/'
        if (folder / EDIT_BONES).is_file():
            rig[EXPORT] = str(folder / EDIT_BONES)
        register_rig_ui(rig)
    settings = scene.kkbp
    if rig is not None and face_control:
        # A reused .blend may come from before the face control existed.
        try:
            from .studio_faces import add_face_control, has_control
            if not has_control(rig):
                add_face_control(bpy.context, rig)
        except Exception as error:
            print(f'KKBP: could not add the face control to {rig.name}: {error}')
    if rig is not None:
        from . import character_sliders
        character_sliders.install_after_import(bpy.context, rig)
    if not settings.import_dir and rig is not None:
        # First character of this file: let the rest of the KKBP panel work with it.
        settings.import_dir = str(folder) + '/'
        settings.character_name = rig.get('name', '')
    return top, rig


def finish(job):
    Job.current = None
    try:
        result = json.loads(job.result.read_text(encoding='utf-8')) if job.result.is_file() else {}
        if not result.get('ok'):
            reason = result.get('error') or f'the other Blender closed before finishing (code {job.process.returncode})'
            Job.message = f'Error with {job.name}: {reason}. Log: {job.log}'
            return
        scene = bpy.data.scenes.get(job.scene_name) or bpy.context.scene
        top, rig = append_character(scene, job.target, result['collection'], job.folder,
                                    job.settings.get('face_control', False))
        where = f'saved in {job.blend.name}' if job.mode == 'import' else f'of {job.blend.name}'
        Job.message = f"{top.name} added ({where}). {result.get('note') or ''}".strip()
        if rig is not None and bpy.context.view_layer.objects.get(rig.name):
            for obj in bpy.context.view_layer.objects.selected:
                obj.select_set(False)
            rig.select_set(True)
            bpy.context.view_layer.objects.active = rig
            if job.style:
                from . import cycles_styles
                Job.message = f'{Job.message} {cycles_styles.install_after_import(bpy.context, rig)}'.strip()
    except Exception as error:
        Job.message = f'Error bringing in {job.name}: {error}'
    finally:
        # Only the private worker writes its exit snapshot here.
        try:
            (job.work / 'quit.blend').unlink(missing_ok=True)
        except OSError as error:
            print(f'KKBP: could not remove the temporary copy: {error}')
        if job.mode == 'reuse' and job.target.exists():
            job.target.unlink()
        print('KKBP:', Job.message)
        redraw()


def poll_job():
    job = Job.current
    if job is None:
        return None
    if job.process.poll() is None:
        # The result is the last thing the other Blender writes. Sometimes it then hangs while closing: do not wait for it forever.
        try:
            written = time.time() - job.result.stat().st_mtime
        except OSError:
            written = 0
        if written < CLOSING_TIME:
            redraw()
            return 1.0
        job.process.kill()
        job.process.wait()
    finish(job)
    return None


class add_character(bpy.types.Operator):
    bl_idname = 'kkbp.add_character'
    bl_label = 'Add another KKBP character'
    bl_description = ('Imports another character exported with KKBP and brings it to this scene. KKBP imports it in a '
                      'separate Blender (it opens and closes by itself) and saves it as a .blend next to its '
                      'Export_PMX folder. Choose the picture of the character')
    bl_options = {'REGISTER'}

    directory: bpy.props.StringProperty(subtype='DIR_PATH')
    filepath: bpy.props.StringProperty(subtype='FILE_PATH')
    filter_glob: bpy.props.StringProperty(default='*.pmx;*.json;*.png', options={'HIDDEN'})
    display_type: bpy.props.EnumProperty(items=export_previews.DISPLAY, options={'HIDDEN', 'SKIP_SAVE'})
    sort_method: bpy.props.EnumProperty(items=export_previews.SORT, options={'HIDDEN', 'SKIP_SAVE'})
    reimport: bpy.props.BoolProperty(
        name='Import again',
        description=('Import again with KKBP even if the .blend of this character already exists next to its '
                     'folder (it is replaced). Off: use that .blend as it is'),
        default=False)
    # only from the panel: KKBridge's "Open all" calls this operator too, and applies its own style afterwards
    style: bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and Job.current is None

    def invoke(self, context, event):
        self.style = True
        return export_previews.open_browser(self, context, default_directory(context))

    def draw(self, context):
        export_previews.draw_help(self.layout)
        self.layout.prop(self, 'reimport')
        folder = export_folder(self.filepath or self.directory) if self.filepath or self.directory else None
        if folder and not self.reimport and (folder.parent / (folder.name + '.blend')).is_file():
            column = self.layout.column(align=True)
            column.label(text='Imported before: it comes as it was.', icon='INFO')
            column.label(text='For the options of the panel,')
            column.label(text='turn on Import again.')

    def execute(self, context):
        chosen = self.filepath or self.directory
        folder = export_previews.export_of(chosen) or export_folder(chosen)
        if folder is None:
            self.report({'ERROR'}, 'That is not a KKBP folder (it has no *_CharacterInfoData.json). '
                                   'Go into the folder of the character inside Export_PMX.')
            return {'CANCELLED'}
        blend = folder.parent / (folder.name + '.blend')
        mode = 'reuse' if blend.is_file() and not self.reimport else 'import'
        if mode == 'import':
            from ..importing.importbuttons import export_problem
            problem = export_problem(folder)
            if problem:
                self.report({'ERROR'}, problem)
                return {'CANCELLED'}
        current = context.scene.kkbp.import_dir
        if current and Path(bpy.path.abspath(current)).resolve() == folder.resolve():
            self.report({'WARNING'}, 'That character is the one KKBP imported in this file; another copy will be added.')
        Job.message = ''
        try:
            Job.current = Job(folder, blend, context.scene, mode, self.style)
        except OSError as error:
            self.report({'ERROR'}, f'Could not open another Blender: {error}')
            return {'CANCELLED'}
        bpy.app.timers.register(poll_job, first_interval=1.0)
        self.report({'INFO'}, Job.current.status() + ' Another Blender window will open and close by itself.')
        return {'FINISHED'}


class cancel_add_character(bpy.types.Operator):
    bl_idname = 'kkbp.cancel_add_character'
    bl_label = 'Cancel'
    bl_description = 'Closes the separate Blender that is importing the character'

    @classmethod
    def poll(cls, context):
        return Job.current is not None

    def execute(self, context):
        job = Job.current
        Job.current = None
        job.process.kill()
        Job.message = f'Import of {job.name} cancelled.'
        redraw()
        return {'FINISHED'}


def draw(layout):
    """Rows for the KKBP import panel."""
    job = Job.current
    row = layout.row(align=True)
    if job is not None:
        row.label(text=job.status(), icon='TIME')
        row.operator(cancel_add_character.bl_idname, text='', icon='X')
    else:
        row.operator(add_character.bl_idname, icon='ADD')
    if Job.message:
        layout.label(text=Job.message, icon='ERROR' if Job.message.startswith('Error') else 'CHECKMARK')
