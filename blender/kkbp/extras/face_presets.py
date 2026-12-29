"""The 150 faces that come with KKBP Plus: 30 emotions with five faces each, for any KKBP character.

face_presets.json has only the values of the controls that studio_faces.py makes, so they work without CharaStudio. The
faces of the user's own library go first, and a face that is already in it is not repeated.

The faces come without pictures: "Pictures with this character" takes them with the character of the user. Another Blender
draws them in the background from a copy (face_pictures_worker.py), so the open file is not touched.
"""
import json
from pathlib import Path
import subprocess

import bpy

FACES = Path(__file__).with_name('face_presets.json')
WORKER = Path(__file__).with_name('face_pictures_worker.py')
PICTURES = Path(bpy.utils.user_resource('DATAFILES', path='kkbp/faces'))
CHARACTER, JOB, LOG = PICTURES / 'character.blend', PICTURES / 'job.json', PICTURES / 'log.txt'
_presets = []


def presets():
    if not _presets:
        _presets.extend(json.loads(FACES.read_text(encoding='utf-8'))['faces'])
    return _presets


def with_presets(faces):
    """These faces and, after them, the ones of KKBP Plus that they do not have."""
    sources, taken, out = {face['source'] for face in faces}, {face['name'].lower() for face in faces}, list(faces)
    for face in presets():
        if face['source'] in sources:
            continue
        family, number = face['name'].rsplit(' ', 1)
        while f'{family} {number}'.lower() in taken:
            number = int(number) + 1
        taken.add(f'{family} {number}'.lower())
        out.append({**face, 'name': f'{family} {number}'})
    return out


def picture(face):
    return PICTURES / f"{face['source']}.png"


def draw_button(box, icons, faces):
    """A whole button until there are pictures, and then an icon next to the title."""
    face = next((face for face in faces if face.get('preset')), None)
    if face is None:
        return
    if picture(face).is_file():
        icons.operator(take_face_pictures.bl_idname, text='', icon='RENDER_STILL', emboss=False)
    else:
        box.row().operator(take_face_pictures.bl_idname, icon='RENDER_STILL')


def start(rig):
    """Leaves a copy of the character and what each face moves, and opens the Blender that draws them."""
    from . import face_board, studio_faces as faces
    PICTURES.mkdir(parents=True, exist_ok=True)
    meshes = [obj for obj in faces.rig_meshes(rig) if obj.visible_get()]
    bpy.data.libraries.write(str(CHARACTER), {rig, *meshes}, path_remap='ABSOLUTE')
    controls = [name for name in rig.pose.bones[faces.BONE].keys() if name in faces.CONTROLS or name.startswith(faces.PREFIXES)]
    rested = any(obj.data.shape_keys and obj.data.shape_keys.get(faces.face_keys_module.REST) for obj in meshes)
    jobs = []
    for face in presets():
        values = {name: value for name, value in face['values'].items() if not (rested and name == faces.face_keys_module.DEFAULT)}
        if face.get('extra'):
            values[faces.extra_key(face)] = 1.0
        jobs.append([str(picture(face)), values])
    JOB.write_text(json.dumps({
        'character': str(CHARACTER), 'rig': rig.name, 'meshes': [obj.name for obj in meshes], 'bone': faces.BONE,
        'board': json.loads(rig[face_board.DATA])['controls'] if face_board.installed(rig) else [],
        'rest': {name: faces.CONTROLS[name][0] if name in faces.CONTROLS else 0.0 for name in controls}, 'faces': jobs}), encoding='utf-8')
    with open(LOG, 'w', encoding='utf-8') as log:
        return subprocess.Popen([bpy.app.binary_path, '-b', '--factory-startup', '-P', str(WORKER), '--', str(JOB)],
                                stdout=log, stderr=subprocess.STDOUT)


def finish():
    """How many pictures were made."""
    CHARACTER.unlink(missing_ok=True)
    JOB.unlink(missing_ok=True)
    return LOG.read_text(encoding='utf-8', errors='replace').count('\nKKBP face ')


class take_face_pictures(bpy.types.Operator):
    bl_idname = 'kkbp.take_face_pictures'
    bl_label = 'Pictures with this character'
    bl_description = ('Takes a picture of each face with the selected character, for the buttons of the faces. It works in the '
                      'background: you can go on meanwhile, and your file is not touched')

    process = None

    @classmethod
    def poll(cls, context):
        from . import studio_faces as faces
        return cls.process is None and faces.has_control(faces.selected_rig(context))

    def execute(self, context):
        from . import studio_faces as faces
        take_face_pictures.process = start(faces.selected_rig(context))
        self.timer = context.window_manager.event_timer_add(1.0, window=context.window)
        context.window_manager.modal_handler_add(self)
        context.workspace.status_text_set('KKBP: taking the pictures of the faces…')
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type != 'TIMER' or self.process.poll() is None:
            return {'PASS_THROUGH'}
        context.window_manager.event_timer_remove(self.timer)
        context.workspace.status_text_set(None)
        take_face_pictures.process = None
        made, wanted = finish(), len(presets())
        for window in context.window_manager.windows:
            for area in window.screen.areas:
                area.tag_redraw()
        if made < wanted:
            self.report({'ERROR'}, f'{made} of {wanted} pictures were made. The reason is in {LOG}')
        else:
            self.report({'INFO'}, f'{made} faces with their picture')
        return {'FINISHED'}
