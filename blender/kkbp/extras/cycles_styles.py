"""The Cycles styles (Showcase, Reference, Anime, Artist, Realistic and the user's own) from KKBP's own panel.

The styles themselves live in the KKBridge add-on (kkbridge_blender: character_toon, character_pbr,
character_showcase, character_reference, character_manual and, for a character without a CharaStudio scene,
character_kkbp). This module only offers them
here and applies the chosen one when an import ends. KKBP works the same without KKBridge: the row just explains
what is missing.
"""
import bpy

# the numbers are what a saved .blend keeps: never change them
ITEMS = tuple((key, name, text, 'NONE', number) for key, name, text, number in (
    ('SHOWCASE', 'Showcase', 'Finished illustration: key and rim lights, satin skin, cloth weave, focus and bloom', 0),
    ('REFERENCE', 'Reference', 'Showcase with a darker background, a cold and a warm rim light and crisp hair highlights', 5),
    ('ANIME', 'Anime', 'Drawn skin, hair, clothes and eyes, with blush and a black ink outline', 1),
    ('ARTIST', 'Artist', 'Anime in the style of 3D anime artists: thin drawn hair highlight and strong rims', 2),
    ('PBR', 'Realistic', 'Skin, hair and cloth like real things (PBR materials): they take any light, without outline', 3),
    ('MANUAL', 'Manual', 'Your own look: choose the style of every part, the lights and the picture, and save it', 6),
    ('OFF', 'Drawn, as in the game', 'The materials of KKBP, in Eevee', 4),
))


def available(scene):
    """KKBridge is enabled and recent enough to style a character of KKBP alone."""
    if not hasattr(scene, 'kkbridge_escenario'):
        return False
    try:
        return 'rig' in bpy.ops.kkbridge.character_anime.get_rna_type().properties
    except (KeyError, AttributeError):
        return False


def apply(context, rig=None):
    """Gives the chosen style to one rig, or to the selected characters. Returns a message, '' when there was nothing to do."""
    scene = context.scene
    style = scene.kkbp.cycles_style
    if style == 'OFF' or not available(scene):
        return ''
    if context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    if not bpy.ops.kkbridge.character_anime.poll():
        return ''   # a CharaStudio scene opened for EEVEE: its engine is not ours to change
    try:
        scene.kkbridge_escenario.character_style = style
    except TypeError:
        return 'This KKBridge is older and lacks that style: update it.'
    result = bpy.ops.kkbridge.character_anime('EXEC_DEFAULT', rig=rig.name if rig else '')
    name = next(item[1] for item in ITEMS if item[0] == style)
    return f'{name} style applied (Cycles).' if 'FINISHED' in result else f'The {name} style could not be applied.'


def install_after_import(context, rig=None):
    """Called when an import ends. A style that fails must never spoil the import."""
    try:
        message = apply(context, rig)
    except Exception as error:
        message = f'The Cycles style could not be applied: {error}'
    if message:
        print('KKBP:', message)
    return message


def imported_rig(context):
    """The armature that carries the character that was just imported (the Rigify one if there is one)."""
    name = context.scene.kkbp.character_name
    rigs = [o for o in context.scene.objects if o.type == 'ARMATURE' and o.get('name') == name
            and any(child.type == 'MESH' and child.find_armature() == o for child in context.scene.objects)]
    return next((o for o in rigs if o.get('rig')), rigs[0] if rigs else None)


class apply_cycles_style(bpy.types.Operator):
    bl_idname = 'kkbp.apply_cycles_style'
    bl_label = 'Apply to character'
    bl_description = ('Gives the selected characters, or all of them if none is selected, the style on the left. '
                      'It also switches the scene to Cycles. Press it again after moving the camera: '
                      'the lights are placed from the camera')
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and available(context.scene)

    def execute(self, context):
        if context.scene.kkbp.cycles_style == 'OFF':
            return self.back_to_kkbp(context)
        message = apply(context)
        self.report({'INFO'} if 'applied (' in message else {'ERROR'}, message or 'This scene does not use Cycles.')
        return {'FINISHED'} if 'applied (' in message else {'CANCELLED'}

    def back_to_kkbp(self, context):
        """KKBridge's button works on the selection, so without one every character is selected for a moment."""
        chosen = list(context.selected_objects)
        if not chosen:
            for obj in context.view_layer.objects:
                if obj.type == 'ARMATURE' and not obj.hide_get():
                    obj.select_set(True)
        try:
            result = bpy.ops.kkbridge.character_kkbp('EXEC_DEFAULT') if context.selected_objects else {'CANCELLED'}
        finally:
            if not chosen:
                for obj in context.selected_objects:
                    obj.select_set(False)
        self.report({'INFO'}, 'KKBP materials back.')
        return result


def draw(layout, context):
    """The row of KKBP's import panel."""
    if not available(context.scene):
        layout.label(text='Cycles styles need the KKBridge add-on', icon='INFO')
        return
    row = layout.row(align=True)
    row.prop(context.scene.kkbp, 'cycles_style', text='')
    row.operator(apply_cycles_style.bl_idname, icon='SHADING_RENDERED')
    if context.scene.kkbp.cycles_style == 'MANUAL' and hasattr(bpy.types, 'KKBRIDGE_PT_manual'):
        layout.popover('KKBRIDGE_PT_manual', text='Settings of my look', icon='OPTIONS')
