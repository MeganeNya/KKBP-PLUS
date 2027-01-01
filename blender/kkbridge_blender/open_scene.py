"""Open everything that CharaStudio's EXPORT ALL wrote into out/<scene>/, in one click.

EXPORT ALL leaves there:
  todo.json                    the list of characters (and which take is whose)
  escenario/                   EXPORT SCENE
  <n>_<name>_timeline.*        KKBridge's take of every character + camera.vmd
  fisicas/<n>_<name>.kkmotion  Studio's real physics of each character
and each character's KKBP model in Export_PMX/<date>_Studio_<name>.

"Open all" then runs, in order, what the panel already does by hand:
  1. each character: KKBP's import in a separate Blender ("Add another KKBP character"),
     skipped for characters already in this file;
  2. the scenery ("Import scenery");
  3. the take on every character + Studio's camera ("KKBridge scene" > "Import scene");
  4. each character's physics capture ("Import CharaStudio capture").
A folder without todo.json (older exports) also works: characters come from the takes and
their newest KKBP export with the same name.
"""
import json
import math
import re
import sys
from pathlib import Path

import bpy

from . import kkbp_take, other_take, kkbp_scene, studio_scenery, gallery

MANIFEST = 'todo.json'
EDIT_BONES = kkbp_take.EDIT_BONES
TAG = 'kkbridge_todo'              # on a rig: "<out folder>|<orden>", the character it was opened for
TAG_PHYSICS = 'kkbridge_todo_fisicas'
CAPTURE_HELPER = 'kkbp_studio_motion_helper'   # studio_motion.HELPER


def norm(text):
    return kkbp_scene.norm(text)


def add_character_module():
    for name, module in list(sys.modules.items()):
        if name.endswith('kkbp.extras.add_character') and hasattr(module, 'Job'):
            return module
    return None


def game_root(folder):
    """The game folder above out/<scene> (…/BepInEx/plugins/KKBridge/out/<scene>), the one with Export_PMX."""
    for parent in (folder, *folder.parents):
        if (parent / 'Export_PMX').is_dir():
            return parent
    try:
        from importlib import import_module
        game = import_module('bl_ext.user_default.kkbp.extras.studio_motion').DEFAULT_GAME
        if (game / 'Export_PMX').is_dir():
            return game
    except (ImportError, AttributeError):
        pass
    return None


def take_character_id(path):
    try:
        with open(path, encoding='utf-8-sig') as handle:
            match = re.search(r'"characterId"\s*:\s*(\d+)', handle.read(400))
        return int(match.group(1)) if match else 0
    except OSError:
        return 0


def newest_export(root, name):
    """Newest Export_PMX folder of a character with this name."""
    if root is None:
        return None
    wanted, found = norm(name), []
    for folder in (root / 'Export_PMX').iterdir():
        label = re.sub(r'^(\d+_)?(Studio_)?', '', folder.name)
        if folder.is_dir() and norm(label) == wanted and (folder / EDIT_BONES).is_file():
            found.append(folder)
    return max(found, key=lambda p: p.name) if found else None


class Character:
    def __init__(self, order, name, take_id=0, physics=None, export=None, error=None, materials=None):
        self.order, self.name, self.take_id = order, name, take_id
        self.physics, self.export, self.error = physics, export, error
        self.materials = materials   # Studio Motion 1.9+: folder with materiales.json (character_shaders)
        self.rig_name = None
        self.hidden = False

    @property
    def label(self):
        return self.name.strip() or f'character {self.order}'


def hidden_take(folder, materials, take_id):
    """Was the character hidden in the scene during the whole take? Then it does not come to Blender either.

    A name is not an identity: the newest matching PMX may belong to a visible copy of the same
    character. Missing visibility data or a character becoming visible later must keep the fallback.
    """
    if not materials or not take_id:
        return False
    try:
        dump = json.loads((materials / 'materiales.json').read_text(encoding='utf-8-sig'))
        renderers = dump.get('renderers')
        if not renderers or not all(r.get('visible') is False for r in renderers):
            return False
        for path in folder.glob('*' + kkbp_scene.TAKE_SUFFIX):
            if take_character_id(path) == take_id:
                samples = json.loads(path.read_text(encoding='utf-8-sig')).get('samples')
                return bool(samples) and all(frame.get('meshes') and
                                             all(m.get('visible') is False for m in frame['meshes'])
                                             for frame in samples)
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return False


def parts_of(folder):
    """What the launcher asked for of a scene ({'characters', 'scenery', 'motion', 'physics', 'camera'}), or None: everything."""
    parts = gallery.read_json(folder / MANIFEST).get('datos', {}).get('partes')
    return None if parts is None else set(parts)


def read_plan(folder):
    """(characters, has scenario, has take, warnings) from todo.json, or guessed from the folder."""
    root = game_root(folder)
    warnings = []
    manifest = folder / MANIFEST
    if manifest.is_file():
        data = json.loads(manifest.read_text(encoding='utf-8-sig'))
        characters = []
        for item in data.get('personajes', []):
            export = None
            if item.get('kkbp') and root is not None:
                export = root / 'Export_PMX' / item['kkbp']
            physics = folder / item['fisicas'] if item.get('fisicas') else None
            materials = folder / item['materiales'] if item.get('materiales') else None
            hidden = hidden_take(folder, materials, item.get('id_toma'))
            if hidden:
                export = None
            elif export is None or not (export / EDIT_BONES).is_file():
                export = newest_export(root, item.get('nombre', ''))
            characters.append(Character(item.get('orden', len(characters) + 1), item.get('nombre', ''),
                                        item.get('id_toma', 0), physics if physics and physics.is_file() else None,
                                        export, item.get('error_kkbp'),
                                        materials if materials and (materials / 'materiales.json').is_file() else None))
            character = characters[-1]
            character.hidden = hidden
            if physics and not character.physics:
                warnings.append(f'{character.label}: its physics capture is missing: {physics.name}')
            if materials and not character.materials:
                warnings.append(f'{character.label}: missing {materials.name}/materiales.json')
        warnings += data.get('avisos', [])
        parts = parts_of(folder)
        if parts is not None and 'characters' not in parts:
            characters = []         # only their motion, for the ones of another file
        return characters, bool(data.get('escenario')), bool(data.get('toma')), warnings
    # Older folders: one character per take.
    takes = sorted((kkbp_scene.take_name(p), p) for p in folder.glob('*' + kkbp_scene.TAKE_SUFFIX))
    characters = []
    for (index, name), path in takes:
        physics = next(iter(sorted((folder / 'fisicas').glob(f'{index}_*.kkmotion'))), None) \
            if (folder / 'fisicas').is_dir() else None
        characters.append(Character(index or len(characters) + 1, name, take_character_id(path), physics,
                                    newest_export(root, name)))
    return characters, studio_scenery.find_scene_folder(folder) is not None, bool(takes), warnings


def same_static_camera(camera, vmd, path, folder):
    """Did EXPORT ALL write the same still camera twice? The VMD stores only whole degrees.

    Check the actual imported pose, not just the filename. A VMD can be replaced by hand, have
    several keys, or start away from the pose saved in the scenario. In those cases it wins.
    """
    if (not camera or not vmd or vmd == camera or not path or studio_scenery.UNITY not in camera
            or vmd.get('kkbridge_camera_source') != str(path) or vmd.data.type != 'PERSP'):
        return False
    source = (folder / 'escenario').resolve()
    if not any(c.get(studio_scenery.PROP) and Path(bpy.path.abspath(c[studio_scenery.PROP])).resolve() == source
               and c.get('kk_modo') in ('original', 'rtx') for c in camera.users_collection):
        return False
    if camera.animation_data or camera.data.animation_data:
        return False
    try:
        from .camera_vmd import info
        if info(Path(bpy.path.abspath(path)))['keys'] != 1:
            return False
        fov = float(json.loads(camera[studio_scenery.UNITY])['fov'])
    except (ImportError, OSError, ValueError, KeyError, TypeError):
        return False
    if (abs(math.degrees(vmd.data.angle_y) - int(fov)) > 0.0001
            or abs(math.degrees(camera.data.angle_y) - fov) > 0.0001):
        return False
    a, b = camera.matrix_world, vmd.matrix_world
    return ((a.translation - b.translation).length < 0.0001
            and all((a.col[i].xyz.normalized() - b.col[i].xyz.normalized()).length < 0.0001
                    for i in range(3)))


def existing_rig(scene, folder, character, used):
    """A KKBP rig of this file that already is this character (opened before, or imported by hand)."""
    tag = f'{folder}|{character.order}'
    rigs = [obj for obj in scene.objects if obj.type == 'ARMATURE' and obj.get('rig') and obj.name not in used]
    for rig in rigs:
        if rig.get(TAG) == tag:
            return rig
    if character.export is not None:
        for rig in rigs:
            known = rig.get('kkbp_import_dir')
            if not rig.get(TAG) and known and Path(bpy.path.abspath(known)).resolve() == character.export.resolve():
                return rig
    return None


class KKBRIDGE_TodoSettings(bpy.types.PropertyGroup):
    folder: bpy.props.StringProperty(
        name='EXPORT ALL folder',
        description='The out/<scene> folder that EXPORT ALL created in CharaStudio (the one with todo.json)')
    scenario: bpy.props.BoolProperty(name='Scenery', default=True,
                                     description='Imports the scenery (EXPORT SCENE) with the settings of "Import scenery"')
    physical_materials: bpy.props.BoolProperty(
        name='PBR characters', default=True,
        description='In Enhanced and RTX, prepares materials that respond to Blender\'s lights. KKBP\'s are kept')
    portrait: bpy.props.BoolProperty(
        name='Portrait fill light', default=False,
        description='One soft light per character, linked to its head and editable in Blender')
    physics: bpy.props.BoolProperty(name='Studio physics', default=True,
                                    description='Applies to each character the .kkmotion recording of its physics in Studio')
    settle: bpy.props.BoolProperty(default=True, options={'HIDDEN'})  # choice saved in files up to 0.16.3
    settle_mode: bpy.props.EnumProperty(
        name='Still hair', default='AUTO',
        items=[('AUTO', 'Automatic', 'Keeps the capture in Original and relaxes the hair in illustrations and Enhanced'),
               ('CAPTURE', 'Studio physics', 'Keeps the posture of the capture, even if the hair is still'),
               ('RELAX', 'Relax', 'In a still take, lets the long, very spread locks fall')])
    status: bpy.props.StringProperty()


class KKBRIDGE_OT_open_all(bpy.types.Operator):
    bl_idname = 'kkbridge.open_all'
    bl_label = 'Open all'
    bl_description = ('Brings everything EXPORT ALL exported: every character with KKBP (in a separate Blender that '
                      'closes by itself), the scenery, the take of every character with Studio\'s camera, and their physics')
    bl_options = {'REGISTER'}

    running = False

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and not cls.running

    def status(self, context, message, level='INFO'):
        context.scene.kkbridge_todo.status = message
        print('KKBridge · Open all:', message)
        if level != 'INFO':
            self.report({level}, message)
        for area in context.screen.areas if context.screen else ():
            if area.type == 'VIEW_3D':
                area.tag_redraw()

    def invoke(self, context, event):
        return self.execute(context)

    def execute(self, context):
        settings = context.scene.kkbridge_todo
        if not settings.folder:
            self.status(context, 'Choose the out/<scene> folder that EXPORT ALL created.', 'ERROR')
            return {'CANCELLED'}
        folder = Path(bpy.path.abspath(settings.folder))
        if folder.is_file():
            folder = folder.parent
        if folder.name == 'escenario' and (folder.parent / MANIFEST).is_file():
            folder = folder.parent
        if not folder.is_dir():
            self.status(context, 'That folder was not found.', 'ERROR')
            return {'CANCELLED'}
        try:
            self.characters, self.has_scenario, self.has_take, self.warnings = read_plan(folder)
        except (OSError, ValueError) as error:
            self.status(context, f'Could not read {MANIFEST}: {error}', 'ERROR')
            return {'CANCELLED'}
        if not self.characters and not self.has_scenario:
            self.status(context, 'There is nothing of EXPORT ALL in that folder (no todo.json, no takes, no scenery).', 'ERROR')
            return {'CANCELLED'}
        self.folder, self.parts = folder, parts_of(folder)
        self.has_take = self.has_take and bool(self.characters)
        self.adder = add_character_module()
        self.step = 'personajes'
        self.index = 0
        self.waiting = False
        self.done = []
        self.problems = []
        type(self).running = True
        self.timer = context.window_manager.event_timer_add(0.5, window=context.window)
        context.window_manager.modal_handler_add(self)
        self.status(context, f'Opening {folder.name}…')
        return {'RUNNING_MODAL'}

    def finish(self, context):
        context.window_manager.event_timer_remove(self.timer)
        type(self).running = False
        message = ' · '.join(self.done) or 'Nothing new to open.'
        problems = self.problems + [f'Studio: {w}' for w in self.warnings]
        if problems:
            message += ' · Warnings: ' + '; '.join(problems)
        self.status(context, message, 'WARNING' if self.problems else 'INFO')
        if not self.problems:
            self.report({'INFO'}, message + ' Press Space to play.')
        return {'FINISHED'}

    def modal(self, context, event):
        if event.type == 'ESC' and event.value == 'PRESS':
            self.problems.append('cancelled with Esc')
            if self.adder is not None and self.adder.Job.current is not None:
                self.adder.Job.current.process.kill()
                self.adder.Job.current = None
            return self.finish(context)
        if event.type != 'TIMER':
            return {'PASS_THROUGH'}
        try:
            more = getattr(self, 'step_' + self.step)(context)
        except Exception as error:
            self.problems.append(f'{self.step}: {error}')
            more = False
        return {'RUNNING_MODAL'} if more else self.finish(context)

    # ---------------------------------------------------------------- 1. characters

    def step_personajes(self, context):
        scene = context.scene
        if self.waiting:
            job = self.adder.Job
            if job.current is not None:
                character = self.characters[self.index]
                self.status(context, f'Character {self.index + 1}/{len(self.characters)}: {job.current.status()} '
                                     '(Esc to cancel)')
                return True
            self.waiting = False
            character = self.characters[self.index]
            if job.message.startswith('Error'):
                self.problems.append(f'{character.label}: {job.message}')
            else:
                rig = context.view_layer.objects.active
                if rig is not None and rig.type == 'ARMATURE' and rig.get('rig'):
                    rig[TAG] = f'{self.folder}|{character.order}'
                    character.rig_name = rig.name
                    self.done.append(f'{character.label} imported')
            self.index += 1
            return True
        used = {c.rig_name for c in self.characters if c.rig_name}
        while self.index < len(self.characters):
            character = self.characters[self.index]
            if character.hidden:
                self.done.append(f'{character.order}. {character.label} hidden during the whole take')
                self.index += 1
                continue
            rig = existing_rig(scene, self.folder, character, used)
            if rig is not None:
                rig[TAG] = f'{self.folder}|{character.order}'
                character.rig_name = rig.name
                used.add(rig.name)
                self.index += 1
                continue
            if character.export is None:
                reason = character.error or 'there is no KKBP export with that name in Export_PMX'
                self.problems.append(f'{character.label}: no model ({reason})')
                self.index += 1
                continue
            if self.adder is None:
                self.problems.append('enable KKBP (with its extras) to import the characters')
                self.index = len(self.characters)
                break
            if self.adder.Job.current is not None:
                self.status(context, 'Wait: KKBP is already importing another character…')
                return True
            for obj in context.view_layer.objects.selected:
                obj.select_set(False)
            try:
                result = bpy.ops.kkbp.add_character('EXEC_DEFAULT', directory=str(character.export) + '/', filepath='')
            except RuntimeError as error:       # one that fails does not stop the rest of the scene
                self.problems.append(f'{character.label}: {str(error).strip()}')
                self.index += 1
                continue
            if 'FINISHED' not in result or self.adder.Job.current is None:
                self.problems.append(f'{character.label}: KKBP did not start the import ({self.adder.Job.message})')
                self.index += 1
                continue
            self.waiting = True
            self.status(context, f'Character {self.index + 1}/{len(self.characters)}: {self.adder.Job.current.status()}')
            return True
        self.step = 'escenario'
        return True

    # ---------------------------------------------------------------- 2. scenario

    def step_escenario(self, context):
        self.step = 'toma'
        settings = context.scene.kkbridge_todo
        if not (settings.scenario and self.has_scenario):
            return True
        found = studio_scenery.find_scene_folder(self.folder)
        if found is None:
            self.problems.append('there is no escenario/escena.json')
            return True
        for root in studio_scenery.scenario_tree(context.scene)[0]:
            known = root.get(studio_scenery.PROP)
            try:
                if known and Path(bpy.path.abspath(str(known))).resolve() in (found.resolve(), self.folder.resolve()):
                    selected = context.scene.kkbridge_escenario
                    if root.get('kk_modo') != selected.mode or context.scene.render.engine != selected.engine:
                        self.problems.append('The scenery is already open. Use a new file to import with another engine or style.')
                    return True   # already opened in this file
            except (OSError, ValueError):
                pass
        self.status(context, 'Importing the scenery…')
        context.scene.kkbridge_escenario.folder = str(found)
        camera = context.scene.camera
        result = bpy.ops.kkbridge.import_scenario('EXEC_DEFAULT')
        if camera and not self.wants_camera():
            context.scene.camera = camera
        if 'FINISHED' in result:
            self.done.append('scenery')
        else:
            self.problems.append('scenery: ' + context.scene.kkbridge_escenario.status)
        return True

    # ---------------------------------------------------------------- 3. take + camera

    def step_toma(self, context):
        self.step = 'fisicas'
        if not self.has_take:
            return True
        scene = context.scene
        settings = scene.kkbridge_escena
        self.status(context, 'Applying the take to each character…')
        settings.folder = str(self.folder)   # reads the folder (update callback)
        kkbp_scene.scan(context, settings)
        by_id = {c.take_id: c for c in self.characters if c.take_id and c.rig_name}
        assigned = set()
        hidden = {c.take_id for c in self.characters if c.hidden}
        rows = []
        for row in settings.characters:
            row.rig = None
            take_id = take_character_id(row.take)
            if take_id not in hidden:
                rows.append((row, take_id))
        # The take's characterId tells exactly whose it is; else the same name, in Studio's order.
        for row, take_id in rows:
            character = by_id.get(take_id)
            if character is not None and character.rig_name not in assigned:
                self.assign(context, row, character)
                assigned.add(character.rig_name)
        for row, _ in rows:
            if row.rig is not None:
                continue
            name = kkbp_scene.take_name(Path(row.take))[1]
            character = next((c for c in self.characters if c.rig_name and c.rig_name not in assigned
                              and norm(c.name) == norm(name)), None)
            if character is not None:
                self.assign(context, row, character)
                assigned.add(character.rig_name)
        missing = [row.label for row, _ in rows if row.rig is None]
        if missing:
            self.problems.append('takes without a character: ' + ', '.join(missing))
        if not assigned:
            return True
        # Only keep a sampled camera from this same import. Manual VMD
        # imports and folders without a camera track retain their own behavior.
        camera = scene.camera
        source = camera.get('kk_camara_timeline') if camera else None
        keep = (settings.use_camera and context.scene.kkbridge_todo.scenario and source
                and Path(source) == (self.folder / 'escenario').resolve())
        before = settings.use_camera
        settings.use_camera = before and not keep and self.wants_camera()
        try:
            result = bpy.ops.kkbridge.import_scene_kkbp('EXEC_DEFAULT')
        finally:
            settings.use_camera = before
        if 'FINISHED' in result:
            note = ' Timeline camera.' if keep else ''
            if (not keep and settings.use_camera and self.wants_camera() and scene.kkbridge_todo.scenario
                    and same_static_camera(camera, scene.camera, settings.camera, self.folder)):
                scene.camera = camera
                note = ' Still camera with Studio\'s exact angle.'
            self.done.append(settings.status + note)
        elif 'already have this take' not in settings.status:
            self.problems.append('take: ' + settings.status)
        return True

    def wants_camera(self):
        return self.parts is None or 'camera' in self.parts

    def assign(self, context, row, character):
        rig = context.scene.objects.get(character.rig_name)
        if rig is None:
            return
        row.rig = rig
        if not row.reference and character.export is not None:
            row.reference = str(character.export / EDIT_BONES)

    # ---------------------------------------------------------------- 4. physics

    def step_fisicas(self, context):
        self.physics(context)
        self.step = 'materiales'
        return True

    def physics(self, context):
        if not context.scene.kkbridge_todo.physics:
            return False
        try:
            bpy.ops.kkbp.import_studio_motion.get_rna_type()
        except KeyError:
            if any(c.physics for c in self.characters):
                self.problems.append('enable KKBP to apply the physics')
            return False
        from .character_accessories import settle_hair
        from .character_shaders import scenario_root
        settings = context.scene.kkbridge_todo
        if not settings.is_property_set('settle_mode') and settings.is_property_set('settle'):
            settings.settle_mode = 'RELAX' if settings.settle else 'CAPTURE'
        root = scenario_root(context.scene, self.folder)
        # A still take can contain a deliberate hair pose. The automatic
        # gravity fallback remains useful for colour-card illustrations.
        settle = settings.settle_mode == 'RELAX' or (
            settings.settle_mode == 'AUTO' and (root is None or root.get('kk_ilustracion')
                                                 or context.scene.kkbridge_escenario.mode != 'original'))
        applied = relaxed = 0
        for character in self.characters:
            rig = context.scene.objects.get(character.rig_name) if character.rig_name else None
            if character.physics is None or rig is None or character.export is None:
                continue
            if rig.get(CAPTURE_HELPER) is not None and rig.get(TAG_PHYSICS) == str(character.physics):
                relaxed += settle_hair(rig, character, settle)
                continue   # already applied
            self.status(context, f'Physics of {character.label}…')
            for obj in context.view_layer.objects.selected:
                obj.select_set(False)
            if context.view_layer.objects.get(rig.name) is None:
                self.problems.append(f'{character.label}: its rig is not in this view layer, no physics')
                continue
            rig.select_set(True)
            context.view_layer.objects.active = rig
            # Blender raises RuntimeError when an operator reports ERROR, even on CANCELLED.
            try:
                result = bpy.ops.kkbp.import_studio_motion(
                    'EXEC_DEFAULT', filepath=str(character.physics), reference=str(character.export / EDIT_BONES),
                    first_frame=0, rig_session_uid=str(rig.session_uid))
            except RuntimeError as error:
                self.problems.append(f'{character.label}: its physics were not applied ({error})')
                continue
            if 'FINISHED' in result:
                rig[TAG_PHYSICS] = str(character.physics)
                relaxed += settle_hair(rig, character, settle)
                applied += 1
            else:
                self.problems.append(f'{character.label}: its physics were not applied')
        if relaxed:
            self.done.append(f'{relaxed} hair bones at rest')
        if applied:
            scene = context.scene
            # The capture sets a preview range of its own length: the take's range is the one that matters.
            scene.use_preview_range = False
            scene.frame_set(0)
            self.done.append(f'physics on {applied} character(s)')
        return False


    # ---------------------------------------------------------------- 5. Studio's materials

    def step_materiales(self, context):
        """Original mode: each character drawn by Studio's own shaders (character_shaders)."""
        from . import character_shaders
        scene = context.scene
        root = character_shaders.scenario_root(scene, self.folder)
        applied = 0
        settings = scene.kkbridge_todo
        mode = scene.kkbridge_escenario.mode
        physical = (settings.scenario and settings.physical_materials and mode in ('mejorado', 'rtx')
                    and root is not None and root.get('kk_modo') == mode)
        style = scene.kkbridge_escenario.character_style
        styled = physical and mode == 'rtx' and style != 'PBR'
        for character in self.characters:
            rig = scene.objects.get(character.rig_name) if character.rig_name else None
            if rig is None:
                continue
            if character.materials and character.export:
                rig[character_shaders.FOLDER] = str(character.materials)
                rig[character_shaders.EXPORT] = str(character.export)
            if physical:
                from . import character_kkbp, character_toon, character_pbr
                try:
                    meshes = character_pbr.rig_meshes(scene, rig)
                    character_pbr.to_pbr(meshes)
                    if any(slot.material and character_pbr.ORIGINAL in slot.material
                           for obj in meshes for slot in obj.material_slots):
                        applied += 1
                        if styled:
                            self.status(context, f'{style.capitalize()} style on {character.label}…')
                            _, notes = character_kkbp.style(context, scene, rig, style, root)
                            self.problems += [f'{character.label}: {note}' for note in notes]
                            continue
                        if mode == 'rtx':
                            for obj in meshes:
                                character_toon.separate_layers(obj)   # painted eyelashes: Cycles mixes them with the skin
                        if settings.portrait and not character_pbr.portrait_fill(scene, rig, meshes):
                            self.problems.append(f'{character.label}: the head bone for the fill light is missing')
                except Exception as error:
                    self.problems.append(f'{character.label}: PBR materials: {error}')
                continue
            if root is None or mode != 'original' or not character.materials or not character.export:
                continue
            self.status(context, f'Studio materials of {character.label}…')
            try:
                count, kept, notes = character_shaders.apply(scene, rig, character.materials, root, character.export)
            except Exception as error:
                self.problems.append(f'{character.label}: Studio materials: {error}')
                continue
            self.problems += [f'{character.label}: {note}' for note in notes]
            if count:
                applied += 1
        if applied:
            label = style.lower() if styled else 'PBR' if physical else 'from Studio'
            self.done.append(f'materials {label} in {applied} character(s)')
        return False


class KKBRIDGE_OT_browse_todo(bpy.types.Operator):
    bl_idname = 'kkbridge.browse_todo'
    bl_label = 'Choose folder'
    bl_description = 'Opens KKBridge\'s out folder to choose the scene exported by EXPORT ALL'
    bl_options = {'INTERNAL'}

    directory: bpy.props.StringProperty(subtype='DIR_PATH', options={'HIDDEN', 'SKIP_SAVE'})
    filter_folder: bpy.props.BoolProperty(default=True, options={'HIDDEN', 'SKIP_SAVE'})

    def invoke(self, context, event):
        folder = other_take.takes_folder(context)
        if folder is not None:
            self.directory = str(folder) + '/'
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        context.scene.kkbridge_todo.folder = self.directory
        return {'FINISHED'}


def draw_options(box, context):
    settings = context.scene.kkbridge_todo
    row = box.row(align=True)
    row.prop(settings, 'scenario', toggle=True)
    row.prop(settings, 'physics', toggle=True)
    if settings.scenario:
        from .scenery_panel import draw_engine
        draw_engine(box, context.scene.kkbridge_escenario, short=True)
    if settings.physics:
        box.prop(settings, 'settle_mode')
    if settings.scenario and context.scene.kkbridge_escenario.mode in ('mejorado', 'rtx'):
        box.prop(settings, 'physical_materials')
        scenario = context.scene.kkbridge_escenario
        if settings.physical_materials and not (scenario.mode == 'rtx' and scenario.character_style != 'PBR'):
            box.prop(settings, 'portrait')


def draw(layout, context):
    settings = context.scene.kkbridge_todo
    box = layout.box()
    box.label(text='Open all (CharaStudio\'s EXPORT ALL)', icon='PACKAGE')
    gallery.button(box, 'ALL')
    row = box.row(align=True)
    row.prop(settings, 'folder', text='')
    row.operator(KKBRIDGE_OT_browse_todo.bl_idname, text='', icon='FILE_FOLDER')
    draw_options(box, context)
    box.operator(KKBRIDGE_OT_open_all.bl_idname, icon='IMPORT')
    if settings.status:
        for line in re_wrap(settings.status):
            box.label(text=line)


def re_wrap(text, width=70):
    lines, line = [], ''
    for part in text.split(' · '):
        if line and len(line) + len(part) + 3 > width:
            lines.append(line)
            line = part
        else:
            line = f'{line} · {part}' if line else part
    if line:
        lines.append(line)
    return lines


CLASSES = (KKBRIDGE_TodoSettings, KKBRIDGE_OT_open_all, KKBRIDGE_OT_browse_todo)


def register_props():
    bpy.types.Scene.kkbridge_todo = bpy.props.PointerProperty(type=KKBRIDGE_TodoSettings)


def unregister_props():
    if hasattr(bpy.types.Scene, 'kkbridge_todo'):
        del bpy.types.Scene.kkbridge_todo
    KKBRIDGE_OT_open_all.running = False
