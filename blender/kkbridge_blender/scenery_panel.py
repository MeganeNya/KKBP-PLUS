"""KKBridge panel: "Import scenery", the map, items, lights and camera written by EXPORT SCENE."""
from pathlib import Path

import bpy

from . import character_manual, character_showcase, kkbp_scene, studio_scenery, scenery_light as luz, scenery_post, scenery_rtx as rtx, gallery, character_toon, character_pbr

MODES = (
    ('original', 'Original (as in CharaStudio)',
     'Rebuilds Studio\'s lights and shadows in EEVEE. F12 composes every spotlight and applies the camera effects'),
    ('mejorado', 'Enhanced (PBR · EEVEE)',
     'PBR materials that accept any light, ray tracing, global illumination and AgX tone'),
    ('rtx', 'RTX (Cycles · OptiX)',
     'Ray tracing, bounces and PBR reflections. Uses OptiX if available, with CUDA or CPU as fallback'),
)


def scenario_folder(context):
    """The chosen folder, or else the take folder of "KKBridge scene" (EXPORT SCENE writes its
    escenario/ next to the take)."""
    candidates = [context.scene.kkbridge_escenario.folder]
    takes = getattr(context.scene, 'kkbridge_escena', None)
    if takes is not None:
        candidates.append(takes.folder)
    for candidate in candidates:
        if candidate:
            found = studio_scenery.find_scene_folder(Path(bpy.path.abspath(candidate)))
            if found is not None:
                return found
    return None


def change_tone(self, context):
    character_toon.set_tone(self.id_data, self.anime_tone)


def change_scenery(self, context):
    scenery_post.set_scenery(self.id_data, self.scenery_filter)


class KKBRIDGE_ScenarioSettings(bpy.types.PropertyGroup):
    folder: bpy.props.StringProperty(
        name='Scenery folder',
        description='The out/<scene> folder (or its escenario/) that EXPORT SCENE created. '
                    'Empty: the one of the take in "KKBridge scene"')
    mode: bpy.props.EnumProperty(name='Mode', items=MODES, default='original')
    # Keep mode as the single source of truth for older files and scripts.
    def get_engine(self):
        return int(self.mode == 'rtx')

    def set_engine(self, value):
        if value and self.mode != 'rtx':
            self['last_eevee_mode'] = self.mode
            self.mode = 'rtx'
        elif not value and self.mode == 'rtx':
            self.mode = self.get('last_eevee_mode', 'original')

    engine: bpy.props.EnumProperty(
        name='Render engine when importing',
        items=(('BLENDER_EEVEE', 'Eevee', 'Studio\'s original or enhanced PBR materials', 0),
               ('CYCLES', 'Cycles', 'PBR materials with light bounces and reflections. Uses OptiX, CUDA or CPU', 1)),
        get=get_engine, set=set_engine)
    eevee_style: bpy.props.EnumProperty(
        name='Style', items=MODES[:2],
        get=lambda self: int(self.mode == 'mejorado'),
        set=lambda self, value: setattr(self, 'mode', MODES[value][0]))

    character_style: bpy.props.EnumProperty(
        name='Characters in Cycles', default='SHOWCASE',
        items=(('ANIME', 'Anime', 'Drawn skin, hair, clothes and eyes, with blush and Studio\'s black ink'),
               ('PBR', 'Realistic', 'Skin, hair and cloth like real things (PBR materials): they take any light, without outline'),
               ('SHOWCASE', 'Showcase', 'Finished illustration: real key and rim lights in the scene\'s colours, satin skin, '
                'cloth weave, glowing items that light the scene, focus on the eyes and wide bloom'),
               ('ARTIST', 'Artist', 'Anime in the style of 3D anime artists: smooth hair with a thin highlight drawn in '
                'zigzag and strong rims'),
               ('REFERENCE', 'Reference', 'Showcase with a darker background, a cold and a warm rim light, crisp hair '
                'highlights and lavender shadows'),
               ('MANUAL', 'Manual', 'Your own look: choose the style of every part, the lights and the picture, and save it')))
    manual: bpy.props.PointerProperty(type=character_manual.KKBRIDGE_ManualSettings)
    anime_light: bpy.props.EnumProperty(name='Light', items=character_toon.LIGHTS, default='ESCENA')
    anime_shine: bpy.props.FloatProperty(
        name='Hair shine', default=.6, min=0., max=2., soft_max=1.5, subtype='FACTOR',
        description='0: fully matte. Applied when importing or with "Apply style"')
    anime_tone: bpy.props.FloatProperty(
        name='Studio light colour', default=character_toon.TONE_AMOUNT, min=0., max=1., subtype='FACTOR',
        description='How much Studio\'s coloured lights tint the lit part of the character. With white light '
                    'nothing changes. Changes at once',
        update=change_tone)
    scenery_filter: bpy.props.FloatProperty(
        name='Studio filter on the scenery', default=1., min=0., max=1., subtype='FACTOR',
        description='The colour filter of Studio\'s camera on the scenery. The characters already have it '
                    'in their textures. 0: only the light of Cycles. Changes at once',
        update=change_scenery)

    animation: bpy.props.BoolProperty(
        name='Import object animations', default=True,
        description='What Timeline animates: objects that move, appear, disappear or deform, '
                    'colours and transparencies, lights and camera. Off: everything stays still as in the '
                    'exported instant')
    isolate: bpy.props.BoolProperty(
        name='Only Studio lights', default=True,
        description='Sets aside the previous local lights and the default cube, without deleting them. '
                    'You can restore them with the button of the panel')
    status: bpy.props.StringProperty()


class KKBRIDGE_OT_import_scenario(bpy.types.Operator):
    bl_idname = 'kkbridge.import_scenario'
    bl_label = 'Import scenery'
    bl_description = 'Imports the map, the objects, the lights and the camera that EXPORT SCENE exported in CharaStudio'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def fail(self, settings, message):
        settings.status = message
        self.report({'ERROR'}, message)
        return {'CANCELLED'}

    def execute(self, context):
        settings = context.scene.kkbridge_escenario
        folder = scenario_folder(context)
        if folder is None:
            return self.fail(settings, 'escena.json was not found: choose the folder that EXPORT SCENE created.')
        if settings.engine == 'CYCLES' and 'cycles' not in context.preferences.addons:
            return self.fail(settings, 'Enable Cycles in Blender or select Eevee before importing.')
        try:
            if luz.F12_VIEW in context.scene:
                luz.f12_view(context, False)  # import replaces the preview layer
            root, data, camera = studio_scenery.import_scenario(context, folder, settings.mode, settings.animation)
            hidden = luz.isolate(context.scene, root, settings.isolate)
            compact = GPU_BACKUP in context.scene and settings.mode != 'rtx'
            if settings.mode == 'original':
                studio_scenery.setup_original_render(context.scene, data, camera, root, folder)
            elif settings.mode == 'rtx':
                rtx.setup(context, data, camera, root)
            else:
                studio_scenery.setup_improved_render(context.scene, data, camera, root, folder)
            scene = context.scene
            if compact:
                reduce_gpu_memory(scene)
            scene.frame_set(0 if data.get('animacion') else scene.frame_current)
            context.view_layer.update()
        except Exception as error:
            return self.fail(settings, f'Could not import: {error}')
        label = 'Cycles' if settings.mode == 'rtx' else 'Eevee · ' + ('Enhanced' if settings.mode == 'mejorado' else 'Original')
        settings.status = f"{root.get('kk_resumen', '')} · {label}"
        if settings.mode == 'rtx':
            settings.status += f" · {context.scene[rtx.DEVICE]}"
            if context.scene.cycles.device == 'CPU':
                self.report({'WARNING'}, context.scene[rtx.DEVICE])
        if hidden:
            settings.status += f' · Set aside: {", ".join(hidden[:4])}'
        if 'kk_animacion' in root:
            settings.status += f" · {root['kk_animacion']}"
        self.report({'INFO'}, settings.status)
        return {'FINISHED'}


class KKBRIDGE_OT_view_lights(bpy.types.Operator):
    bl_idname = 'kkbridge.view_lights'
    bl_label = 'Show Studio lights'
    bl_description = 'Shows the lights of the scenery in the rendered view. F12 adds the camera effects'

    def execute(self, context):
        luz.show_lights(context, rendered=True)
        return {'FINISHED'}


class KKBRIDGE_OT_f12_view(bpy.types.Operator):
    bl_idname = 'kkbridge.f12_view'
    bl_label = 'F12 view'
    bl_description = ('Shows in the rendered view the same that F12 composes: all of Studio\'s lights '
                      'and the camera effects (colour, bloom, vignette). Press again to go back. '
                      'Does not change the F12 render')

    @classmethod
    def poll(cls, context):
        return luz.F12_VIEW in context.scene or (
            context.scene.render.engine == 'BLENDER_EEVEE' and context.window is not None
            and bool(luz.view_areas(context.screen)) and bool(studio_scenery.scenario_tree(context.scene)[0]))

    def execute(self, context):
        if luz.F12_VIEW in context.scene:
            luz.f12_view(context, False)
            self.report({'INFO'}, 'Normal view restored')
        else:
            if not luz.f12_view(context, True):
                return {'CANCELLED'}
            self.report({'INFO'}, 'F12 view: the animation plays with Studio\'s lights and effects')
        return {'FINISHED'}


class KKBRIDGE_OT_check_device(bpy.types.Operator):
    bl_idname = 'kkbridge.check_rtx_device'
    bl_label = 'Detect GPU for Cycles'
    bl_description = 'Looks for OptiX and CUDA again in this Blender without importing the scenery again'

    def execute(self, context):
        rtx.choose_device(context, context.scene)
        self.report({'INFO'}, context.scene[rtx.DEVICE])
        return {'FINISHED'}


class KKBRIDGE_OT_restore_lights(bpy.types.Operator):
    bl_idname = 'kkbridge.restore_lights'
    bl_label = 'Restore previous lights and objects'
    bl_description = 'Brings back the previous visibility of the local lights and the default cube'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        count = luz.restore(context.scene)
        self.report({'INFO'}, f'Visibility restored on {count} objects')
        return {'FINISHED'}


class KKBRIDGE_OT_refresh_beams(bpy.types.Operator):
    bl_idname = 'kkbridge.refresh_beams'
    bl_label = 'Update light beams'
    bl_description = ('Rebuilds the old Lightbeam materials with their Studio colours. '
                      'Keeps the objects and skips the animated materials')
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        count, skipped = studio_scenery.refresh_beams(context.scene)
        message = f'Light beam materials updated: {count}'
        if skipped:
            message += f' · Skipped because of animation or missing texture: {skipped}'
        context.scene.kkbridge_escenario.status = message
        self.report({'WARNING'} if skipped else {'INFO'}, message)
        return {'FINISHED'}


class KKBRIDGE_OT_portrait_shadows(bpy.types.Operator):
    bl_idname = 'kkbridge.portrait_shadows'
    bl_label = 'Soften face shadows'
    bl_description = ('Sets the toon penumbra to 5° and increases EEVEE\'s shadow sampling. '
                      'Affects everything that receives that toon light. Press again to restore')
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        scene = context.scene
        return scene.render.engine == 'BLENDER_EEVEE' and (
            luz.PORTRAIT_BACKUP in scene or any(luz.soft_samplers(scene)))

    def execute(self, context):
        active = luz.portrait_shadows(context.scene)
        context.view_layer.update()
        self.report({'INFO'}, '5° toon penumbra and stronger sampling' if active else 'Shadows restored')
        return {'FINISHED'}


GPU_BACKUP = 'kk_eevee_ajustes_anteriores'


def reduce_gpu_memory(scene):
    """Leave the output resolution, sample count and material graphs intact."""
    if scene.render.engine != 'BLENDER_EEVEE':
        return
    eevee = scene.eevee
    if GPU_BACKUP not in scene:
        scene[GPU_BACKUP] = dict(pool=eevee.shadow_pool_size, scale=eevee.shadow_resolution_scale,
                                 compositor=scene.render.compositor_device)
    # Fewer pages require a smaller map too, or shadows can disappear.
    eevee.shadow_pool_size = str(min(256, int(eevee.shadow_pool_size)))
    eevee.shadow_resolution_scale = min(.5, eevee.shadow_resolution_scale)
    scene.render.compositor_device = 'CPU'


def restore_gpu_memory(scene):
    previous = scene.get(GPU_BACKUP)
    if previous is not None:
        scene.eevee.shadow_pool_size = previous['pool']
        scene.eevee.shadow_resolution_scale = previous['scale']
        scene.render.compositor_device = previous['compositor']
        del scene[GPU_BACKUP]


class KKBRIDGE_OT_render_memory(bpy.types.Operator):
    bl_idname = 'kkbridge.render_memory'
    bl_label = 'Reduce graphics memory for F12'
    bl_description = ('Switches between the previous settings and compositing on the CPU with shadows '
                      'of lower resolution. Keeps the samples and the output size')
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.scene.render.engine == 'BLENDER_EEVEE' and not bpy.app.is_job_running('RENDER')

    def execute(self, context):
        scene = context.scene
        if GPU_BACKUP in scene:
            restore_gpu_memory(scene)
            self.report({'INFO'}, 'Compositing and shadow settings restored')
        else:
            reduce_gpu_memory(scene)
            self.report({'INFO'}, 'Compositing on the CPU and reduced shadows for EEVEE')
        return {'FINISHED'}


class KKBRIDGE_OT_sync_light_layers(bpy.types.Operator):
    bl_idname = 'kkbridge.sync_light_layers'
    bl_label = 'Fit lights to the characters'
    bl_description = ('Updates the masks when characters are added to their collections. In Original it also '
                      'applies the colour of the lights to KKBP\'s two tones and keeps the transparency')
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return bool(studio_scenery.scenario_tree(context.scene)[0])

    def execute(self, context):
        settings = context.scene.kkbridge_escenario
        settings.status = studio_scenery.sync_light_layers(context.scene)
        self.report({'INFO'}, settings.status)
        return {'FINISHED'}


class KKBRIDGE_OT_into_focus(bpy.types.Operator):
    bl_idname = 'kkbridge.into_focus'
    bl_label = 'Bring selection into focus'
    bl_description = ('Select a title or a sign that the style leaves blurred and press this: it becomes sharp and keeps '
                      'its place and size in the picture')
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        camera = context.scene.camera
        return (camera is not None and camera.type == 'CAMERA' and camera.data.dof.use_dof
                and any(o.type == 'MESH' for o in context.selected_objects))

    def execute(self, context):
        count = character_showcase.into_focus(context.scene, [o for o in context.selected_objects if o.type == 'MESH'])
        self.report({'INFO'} if count else {'WARNING'}, f'{count} object(s) in focus')
        return {'FINISHED'} if count else {'CANCELLED'}


def draw_engine(box, settings, short=False):
    """short: the settings of Manual behind a button, where there is another copy of them below."""
    box.row(align=True).prop(settings, 'engine', expand=True)
    if settings.engine == 'BLENDER_EEVEE':
        box.prop(settings, 'eevee_style', text='')
    else:
        styles = box.column(align=True)
        for pair in (('ANIME', 'ARTIST'), ('PBR', 'SHOWCASE'), ('REFERENCE', 'MANUAL')):
            row = styles.row(align=True)
            for name in pair:
                row.prop_enum(settings, 'character_style', name)
        if settings.character_style in ('ANIME', 'ARTIST'):
            row = box.row(align=True)
            row.prop(settings, 'anime_light', text='')
            row.prop(settings, 'anime_shine')
            box.prop(settings, 'anime_tone')
        elif settings.character_style in ('SHOWCASE', 'REFERENCE'):
            box.prop(settings, 'anime_shine')
        elif settings.character_style == 'MANUAL':
            if short:
                box.popover(character_manual.KKBRIDGE_PT_manual.bl_idname, text='Settings of my look', icon='OPTIONS')
            else:
                character_manual.draw(box.box(), settings.manual)
        box.prop(settings, 'scenery_filter')
        box.label(text='Uses OptiX, CUDA or CPU', icon='INFO')


def draw_options(box, settings, short=False):
    draw_engine(box, settings, short)
    box.prop(settings, 'animation')
    box.prop(settings, 'isolate')


def draw_look(box, context, settings):
    """The looks for Cycles, always in view: a character without scenery is taken to Cycles by the button itself."""
    apply, off = character_toon.KKBRIDGE_OT_character_anime, character_toon.KKBRIDGE_OT_character_anime_off
    column = box.column(align=True)
    column.prop(settings, 'character_style', text='')
    row = column.row(align=True)
    row.operator(apply.bl_idname, icon='BRUSH_DATA')
    if off.poll(context):
        row.operator(off.bl_idname, icon='X')
    if context.mode == 'OBJECT' and not apply.poll(context):
        box.label(text='Import the scenery in Cycles to use it', icon='INFO')


def draw(layout, context):
    settings = context.scene.kkbridge_escenario
    box = layout.box()
    box.label(text='Studio scenery (EXPORT SCENE)', icon='WORLD')
    gallery.button(box, 'SCENERY')
    kkbp_scene.folder_row(box, 'kkbridge_escenario')
    draw_options(box, settings)
    box.operator(KKBRIDGE_OT_import_scenario.bl_idname, icon='IMPORT')
    roots = studio_scenery.scenario_tree(context.scene)[0]
    has_scenario = bool(roots)
    if has_scenario:
        box.operator(KKBRIDGE_OT_view_lights.bl_idname, icon='SHADING_RENDERED')
        on = luz.F12_VIEW in context.scene
        box.operator(KKBRIDGE_OT_f12_view.bl_idname, icon='RENDER_STILL', depress=on,
                     text='Leave F12 view' if on else KKBRIDGE_OT_f12_view.bl_label)
        box.operator(KKBRIDGE_OT_refresh_beams.bl_idname, icon='FILE_REFRESH')
        if context.scene.render.engine == 'BLENDER_EEVEE':
            if KKBRIDGE_OT_portrait_shadows.poll(context):
                active = luz.PORTRAIT_BACKUP in context.scene
                box.operator(KKBRIDGE_OT_portrait_shadows.bl_idname, icon='LIGHT_SUN', depress=active,
                             text='Restore previous shadows' if active else KKBRIDGE_OT_portrait_shadows.bl_label)
            for root in roots:
                for _, lamp in studio_scenery.light_collections(root):
                    if luz.TOON_PENUMBRA in lamp.data:
                        box.prop(lamp.data, f'["{luz.TOON_PENUMBRA}"]',
                                 text=f'Toon penumbra (°) · {lamp.name}', slider=True)
            label = ('Restore compositing and shadows' if GPU_BACKUP in context.scene
                     else KKBRIDGE_OT_render_memory.bl_label)
            box.operator(KKBRIDGE_OT_render_memory.bl_idname, text=label, icon='MEMORY')
    if context.scene.render.engine == 'CYCLES' and rtx.DEVICE in context.scene:
        box.label(text=context.scene[rtx.DEVICE], icon='INFO')
        box.operator(KKBRIDGE_OT_check_device.bl_idname, icon='FILE_REFRESH')
    if luz.SAVED in context.scene:
        box.operator(KKBRIDGE_OT_restore_lights.bl_idname, icon='HIDE_OFF')
    if has_scenario:
        if studio_scenery.needs_light_sync(context.scene):
            box.label(text='Some characters are not fitted to Studio\'s lights', icon='ERROR')
        box.operator(KKBRIDGE_OT_sync_light_layers.bl_idname, icon='LIGHT_POINT')
    if settings.status:
        box.label(text=settings.status)
    box = layout.box()
    box.label(text='Look of the selected character', icon='USER')
    draw_look(box, context, settings)
    row = box.row(align=True)
    row.operator(character_pbr.KKBRIDGE_OT_character_pbr.bl_idname, icon='SHADING_RENDERED')
    row.operator(character_pbr.KKBRIDGE_OT_character_kkbp.bl_idname, icon='LOOP_BACK')
    if context.scene.render.engine == 'CYCLES' and character_showcase.CAMERA in context.scene:
        box.operator(KKBRIDGE_OT_into_focus.bl_idname, icon='CAMERA_DATA')
    if settings.mode != 'original':
        box.operator(character_pbr.KKBRIDGE_OT_portrait.bl_idname, icon='LIGHT_AREA')


@bpy.app.handlers.persistent
def before_render(scene, *_):
    """Characters added after the scenario keep their own colours too."""
    scenery_post.refresh_characters(scene)


def register_props():
    bpy.types.Scene.kkbridge_escenario = bpy.props.PointerProperty(type=KKBRIDGE_ScenarioSettings)
    remove_handler()
    bpy.app.handlers.render_init.append(before_render)


def remove_handler():
    # by name: a reloaded module has another function object
    for callback in [h for h in bpy.app.handlers.render_init
                     if h.__name__ == before_render.__name__ and h.__module__ == __name__]:
        bpy.app.handlers.render_init.remove(callback)


def unregister_props():
    remove_handler()
    if hasattr(bpy.types.Scene, 'kkbridge_escenario'):
        del bpy.types.Scene.kkbridge_escenario


CLASSES = (*character_manual.CLASSES, KKBRIDGE_ScenarioSettings, KKBRIDGE_OT_portrait_shadows, KKBRIDGE_OT_render_memory, KKBRIDGE_OT_refresh_beams, KKBRIDGE_OT_import_scenario, KKBRIDGE_OT_sync_light_layers,
           KKBRIDGE_OT_view_lights, KKBRIDGE_OT_f12_view, KKBRIDGE_OT_restore_lights, KKBRIDGE_OT_check_device, KKBRIDGE_OT_into_focus, *character_pbr.CLASSES, *character_toon.CLASSES)
