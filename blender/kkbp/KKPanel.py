import bpy
from bpy.types import PropertyGroup
from bpy.props import (
    FloatProperty,
    EnumProperty,
    BoolProperty,
    IntProperty,
    StringProperty
)

from .interface.dictionary_en import t
from .exporting.material_combiner import globs

from .extras import cycles_styles, low_poly, playback_fps
from .extras import physics_transfer
from .extras.studio_live import outline_playback_changed

class PlaceholderProperties(PropertyGroup):
    #this will let the plugin know where to look for texture / json data
    import_dir: StringProperty(default='')

    game_name: StringProperty(default='KK')

    live_physics_fast: BoolProperty(
        name='Fast mode',
        description=('Live physics: caches each frame, skips distant colliders and does not '
                     're-evaluate the rig (more fps). Off: the previous version, slower'),
        default=True)

    live_physics_game_fps: IntProperty(
        name='Bounce as at (CharaStudio FPS)',
        description=('It does not change the speed of playback: that is "Playback FPS". Live physics: imitates the frames per second CharaStudio runs at. With '
                     'IllusionFixes (KK_Fix_DynamicBones) the bounce of the breasts, buttocks, hair and '
                     'skirt depends on the game\'s FPS. 0 = automatic: the FPS the game had when '
                     'the character was exported with KKBP (or 165)'),
        default=0, min=0, max=480)

    live_physics_collision: BoolProperty(
        name='No clipping on new characters',
        description=('Live physics: keep clothes and hair outside the body. It is not part of the game; '
                     'off gives exactly the physics of CharaStudio'),
        default=True)

    live_physics_arms: BoolProperty(
        name='The arms too on new characters',
        description=('Live physics: the arms rest on the body instead of going through it. Off leaves them '
                     'exactly as the animation has them'),
        default=True)

    outline_playback: EnumProperty(
        name='Outline while playing',
        description=('Which outlines are seen in the viewport while an animation plays. Stopped and in the '
                     'render they are always there'),
        items=(('OFF', 'Off', 'No outline while playing: the fastest'),
               ('BODY', 'No hair', 'The body and the clothes. The hair costs the most'),
               ('FULL', 'Full', 'The whole outline, as in the original KKBP: the slowest')),
        default='OFF', update=outline_playback_changed)

    #This will let the plugin track what objects belong to what character
    character_name: StringProperty(default='')

    edit_material: StringProperty(default='')

    #this lets the plugin time various actions
    total_timer : FloatProperty(default=0)
    timer : FloatProperty(default=0)

    shader_dropdown : EnumProperty(
        items=(
            ("A", t('shader_A'), ''),
            ("C", t('shader_C'), t('shader_C_tt')),
            ("B", t('shader_B'), ''),
            ("D", t('shader_D'), ''),
            ("E", t('shader_E'), t('shader_E_tt')),
        ), name="", default='A', description="Shader")

    use_rigify : BoolProperty(
        description=t('use_rigify_tt'),
        default = True)

    sfw_mode : BoolProperty(
        description=t('sfw_mode_tt'),
        default = False)

    fix_seams : BoolProperty(
        description=t('seams_tt'),
        default = True)
    
    use_outline : BoolProperty(
        description= t('outline_tt'),
        default = True)
    
    separate_clothes : BoolProperty(
        description=t('separate_clothes'),
        default=False)
    
    prep_dropdown : EnumProperty(
    items=(
        ("VRM", t('prep_drop_A'), t('prep_drop_A_tt')),
        #("C", "MikuMikuDance - PMX compatible", " "),
        ("VRC", t('prep_drop_D'), t('prep_drop_D_tt')),
        ("Unreal", t('prep_drop_E'), t('prep_drop_E_tt')),
        ("Koikatsu", t('prep_drop_F'), t('prep_drop_F_tt')),
        ("no_change", t('prep_drop_B'), t('prep_drop_B_tt')),
    ), name="", default='VRM', description=t('prep_drop'))

    simp_dropdown : EnumProperty(
        items=(
            ("A", t('simp_drop_A'), t('simp_drop_A_tt')),
            ("B", t('simp_drop_B'), t('simp_drop_B_tt')),
            ("C", t('simp_drop_C'), t('simp_drop_C_tt')),
        ), name="", default='A', description=t('simp_drop'))

    atlas_dropdown : EnumProperty(
        items=(
            ("Atlas", t('use_atlas'), ""),
            ("skip_eyes", t('atlas_no_eyes'), ""),
            ("all_textures", t('atlas_all'), ""),
            ("None", t('dont_use_atlas'), ""),
        ), name="", default='Atlas', description=t('use_atlas_tt'))
    
    animation_import_type : BoolProperty(
        name="Enable or Disable",
        description=t('animation_type_tt'),
        default = False)
    
    animation_library_scale : BoolProperty(
        description=t('animation_library_scale_tt'),
        default = True)
    
    unify_bone_orientation : BoolProperty(
        description=t('unify_bone_orientation_tt'),
        default = False)

    face_control : BoolProperty(
        name='Face control',
        description=('Adds the "Cara" (face) bone to the character. It moves the shape keys of the face, '
                     'so that the faces of the library can be applied (Faces catalog)'),
        default = True)

    #applied when an import ends (extras/cycles_styles.py); needs the KKBridge add-on
    cycles_style : EnumProperty(
        name='Cycles style', items=cycles_styles.ITEMS, default='OFF',
        description='Look of the character in Cycles. It is applied when the import ends, and with the button next to it')

def has_rigify(scene):
    """If the character of this file has a Rigify rig. After an import, the option of the panel is for the next one."""
    settings = scene.kkbp
    if settings.import_dir == '':
        return settings.use_rigify
    return any(obj.type == 'ARMATURE' and obj.get('rig') and obj.get('name') == settings.character_name for obj in scene.objects)

#The main panel
class IMPORTINGHEADER_PT_panel(bpy.types.Panel):
    bl_label = t('import_export')
    bl_category = "KKBP"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    def draw(self,context):
        layout = self.layout

class Tooltip(bpy.types.Operator):
    bl_idname = "kkbp.info"
    bl_label = "tooltip"
    bl_description = "Only one character can be imported per file. " \
    "You can import this character collection into another file by " \
    "using the \"File > Append\" or \"File > Link\" menu entry. If you're using the rigify " \
    "armature and the Rigify UI is missing, you'll have to go to the " \
    "Scripting tab at the top, select the 'RIG-Armature [CharacterName]_ui.py' " \
    "script and click the run button."
    def execute(self, context):
        return {'FINISHED'}

class IMPORTING_PT_panel(bpy.types.Panel):
    bl_parent_id = "IMPORTINGHEADER_PT_panel"
    bl_label = t('import_export')
    bl_category = "KKBP"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_options = {'HIDE_HEADER'}

    def draw(self,context):
        scene = context.scene.kkbp
        layout = self.layout
        splitfac = 0.5
        box = layout.box()
        col = box.column(align=True)
        
        row = col.row(align=True)
        row.operator('kkbp.kkbpimport', text = t('import_model') if context.scene.kkbp.import_dir == '' else "Character imported!", icon='FILE_FOLDER' if context.scene.kkbp.import_dir == '' else 'CHECKBOX_HLT')
        row.enabled = context.scene.kkbp.import_dir == ''
        
        # KKBP imports one character per file; more are imported in a separate Blender and appended.
        from .extras.add_character import draw as draw_add_character
        draw_add_character(col)
        from .extras.outfit_skin import draw as draw_outfits
        draw_outfits(col, context)
        cycles_styles.draw(col, context)

        row = col.row(align = True)
        box = row.box()
        col = box.column(align=True)
        if context.scene.kkbp.import_dir != '':
            col.label(text='Options for the next character')
        
        row = col.row(align=True)
        split = row.split(align = True, factor=splitfac)
        split.prop(context.scene.kkbp, "use_rigify", toggle=True, text = t('use_rigify') if context.scene.kkbp.use_rigify else t('no_rigify'))
        split.prop(context.scene.kkbp, "shader_dropdown")

        row = col.row(align=True)
        split = row.split(align = True, factor=splitfac)
        split.prop(context.scene.kkbp, "use_outline", toggle=True, text = t('outline') if context.scene.kkbp.use_outline else t('no_outline'))
        split.prop(context.scene.kkbp, "separate_clothes", toggle=True, text = t('separate') if context.scene.kkbp.separate_clothes else t('no_separate'))
        
        row = col.row(align=True)
        split = row.split(align = True, factor=splitfac)
        split.prop(context.scene.kkbp, "fix_seams", toggle=True, text = t('seams'))
        split.prop(context.scene.kkbp, "sfw_mode", toggle=True, text = t('sfw_mode'))

        row = col.row(align=True)
        row.prop(context.scene.kkbp, "unify_bone_orientation", toggle=True, text = t('unify_bone_orientation'))

        row = col.row(align=True)
        row.prop(context.scene.kkbp, "face_control", toggle=True, icon='MONKEY')

        
class EXPORTING_PT_panel(bpy.types.Panel):
    bl_parent_id = "IMPORTING_PT_panel"
    bl_label = 'Exporting'
    bl_options = {'HIDE_HEADER'}
    bl_category = "KKBP"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    
    def draw(self,context):
        scene = context.scene.kkbp
        layout = self.layout
        splitfac = 0.5
        rigify = has_rigify(context.scene)
        
        box = layout.box()
        col = box.column(align=True)
        row = col.row(align=True)
        row.operator('kkbp.exportprep', 
                     text = t('prep') if not rigify else t('bad_prep'), 
                    icon = 'MODIFIER' if not rigify or bpy.app.version[0:2] == (4,2) else 'WARNING_LARGE')
        row.enabled = context.scene.kkbp.import_dir != '' and not rigify and globs.pil_exist != 'restart'
        row = col.row(align=True)
        split = row.split(align=True, factor=splitfac)
        split.prop(context.scene.kkbp, "simp_dropdown")
        split.prop(context.scene.kkbp, "prep_dropdown")
        row.enabled = context.scene.kkbp.import_dir != '' and not rigify and globs.pil_exist != 'restart'
        row = col.row(align=True)
        if globs.pil_exist == 'no':
            row.operator('kkbp.get_pillow', text = t('pillow'), icon='FILE_REFRESH')
        elif globs.pil_exist == 'restart':
            col = col.box().column()
            col.label(text='Installation complete')
            col.label(text='Please restart Blender')
        else:
            row.prop(context.scene.kkbp, "atlas_dropdown")
        row.enabled = context.scene.kkbp.import_dir != '' and not rigify

class EXTRAS_PT_panel(bpy.types.Panel):
    bl_label = t('extras')
    bl_category = "KKBP"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_options = {'DEFAULT_CLOSED'}
    
    def draw(self,context):
        layout = self.layout
        scene = context.scene.kkbp
        splitfac = 0.6
        rigify = has_rigify(context.scene)
        
        box = layout.box()
        box.label(text='Default physics of the character', icon='PHYSICS')
        row = box.row(align=True)
        row.operator('kkbp.apply_live_physics', text='Live physics (KK_DynamicBoneData.json)')
        live = bool(context.object and context.object.get('kkbp_live_physics'))
        if live:
            row.operator('kkbp.stop_live_physics', text='', icon='X')
        collides = bool(context.object.get('kkbp_body_collision')) if live else scene.live_physics_collision
        row = box.row(align=True)
        row.operator('kkbp.physics_style', text='No clipping', depress=collides).style = 'CLEAN'
        row.operator('kkbp.physics_style', text='As in CharaStudio', depress=not collides).style = 'STUDIO'
        if live:
            if collides:
                arms = bool(context.object.get('kkbp_arm_collision'))
                box.operator('kkbp.toggle_arm_collision', text='The arms too', depress=arms,
                             icon='CHECKBOX_HLT' if arms else 'CHECKBOX_DEHLT')
            box.prop(scene, 'live_physics_fast')
            box.prop(scene, 'live_physics_game_fps')
            row = box.row(align=True)
            if context.object.get('kkbp_live_baked'):
                row.operator('kkbp.bake_live_physics', text='Baked · bake again', icon='CHECKMARK')
                row.operator('kkbp.unbake_live_physics', text='', icon='LOOP_BACK')
            else:
                row.operator('kkbp.bake_live_physics', text='Bake (plays at normal speed)', icon='REC')
            physics_transfer.draw(box, context.object)
        elif context.object and not (context.object.get('kkbp_studio_motion_helper') is not None
                                     and not context.object['kkbp_studio_motion_helper'].get('kkbp_adapted')):
            box.operator('kkbp.bake_live_physics', text='Bake (plays at normal speed)', icon='REC')
        playback_fps.draw(box, context.scene)
        col = box.column(align=True)
        col.label(text='Outline while playing')
        col.row(align=True).prop(scene, 'outline_playback', expand=True)
        low_poly.draw(box, context)

        box = layout.box()
        box.label(text='Physics of a CharaStudio scene', icon='SCENE_DATA')
        row = box.row(align=True)
        row.enabled = context.object is not None and context.object.type == 'ARMATURE'
        row.operator('kkbp.import_studio_motion', text='Import capture (.kkmotion)', icon='ACTION')
        if context.object and context.object.get('kkbp_studio_motion_helper') is not None:
            row.operator('kkbp.remove_studio_motion', text='', icon='X')
            adapted = context.object['kkbp_studio_motion_helper'].get('kkbp_adapted')
            box.label(text='Adapted to this body: bake above' if adapted else 'Physics included: no bake needed', icon='INFO')

        from .extras.studio_faces import draw_panel as draw_faces_panel
        draw_faces_panel(layout, context)

        from .extras.adapt_skeleton import draw_panel as draw_adapt_panel
        draw_adapt_panel(layout, context)

        box = layout.box()
        col = box.column(align=True)
        row = col.row(align=True)
        split = row.split(align=True, factor=splitfac)
        split.label(text = t('single_animation'))
        split.operator('kkbp.importanimation', text = '', icon = 'ARMATURE_DATA')
        row.enabled = rigify and context.scene.kkbp.import_dir != ''
        row = col.row(align=True)
        split = row.split(align=True, factor=splitfac)
        split.label(text="")
        split.prop(context.scene.kkbp, "animation_import_type", toggle=True, text = t('animation_mix') if scene.animation_import_type else t('animation_koi'))
        row.enabled = rigify and context.scene.kkbp.import_dir != ''

        col = box.column(align=True)
        row = col.row(align=True)
        split = row.split(align=True, factor=splitfac)
        split.label(text=t('animation_library'))
        split.operator('kkbp.createanimassetlib', text = '', icon = 'ARMATURE_DATA')
        row.enabled = rigify and context.scene.kkbp.import_dir != ''
        row = col.row(align=True)
        split = row.split(align=True, factor=splitfac)
        split.label(text="")
        split.prop(context.scene.kkbp, "animation_library_scale", toggle=True, text = t('animation_library_scale'))
        row.enabled = rigify and context.scene.kkbp.import_dir != ''
        # only repairs the pictures; animations are chosen in the Asset Browser
        row = col.row(align=True)
        split = row.split(align=True, factor=splitfac)
        split.label(text='Redo library pictures')
        split.operator('kkbp.apply_animation_previews', text = '', icon = 'IMAGE_DATA')

        col = box.column(align=True)
        row = col.row(align=True)
        split = row.split(align=True, factor=splitfac)
        split.label(text='Snap IKs of selected rig')
        split.operator('kkbp.iksnap', text = '', icon = 'LINKED')
        row.enabled = True if (bpy.context.object.get('rig') and bpy.context.object.get('name')) else False

        from .extras import game_look
        game_look.draw(layout, context)

        box = layout.box()
        col = box.column(align=True)
        row = col.row(align=True)
        split = row.split(align=True, factor=splitfac)
        split.label(text=t('sep_eye'))
        split.operator('kkbp.linkshapekeys', text = '', icon='HIDE_OFF')
        row.enabled = context.scene.kkbp.import_dir != ''

        box = layout.box()
        col = box.column(align=True)
        row = col.row(align=True)
        split = row.split(align=True, factor=splitfac)
        split.label(text=t('rigify_convert'))
        split.operator('kkbp.rigifyconvert', text = '', icon='MOD_ARMATURE')
        row.enabled = not rigify and context.scene.kkbp.import_dir != ''

        box = layout.box()
        col = box.column(align=True)
        row = col.row(align=True)
        split = row.split(align=True, factor=splitfac)
        split.label(text=t('matcomb'))
        split.operator('kkbp.matcombsetup', text = '', icon='NODETREE')
        row.enabled = context.scene.kkbp.import_dir != ''
        row = col.row(align=True)
        split = row.split(align=True, factor=splitfac)
        split.label(text=t('mat_comb_switch'))
        split.operator('kkbp.matcombswitch', text = '', icon='FILE_REFRESH')
        row.enabled = context.scene.kkbp.import_dir != ''

        box = layout.box()
        col = box.column(align=True)
        row = col.row(align=True)
        split = row.split(align=True, factor=splitfac)
        split.label(text=t('bulk_launch'))
        split.operator('kkbp.bulklaunch', text = '', icon='WINDOW')
        row.enabled = context.scene.kkbp.import_dir == ''
        
        #check https://ui.blender.org/icons/ for all icon names

#Add a button to the materials tab that lets you update all hair material settings at once
class HAIR_PT_panel(bpy.types.Panel):
    #bl_parent_id = "EEVEE_MATERIAL_PT_surface"
    bl_label = "kkbp_hair"
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = "material"
    bl_options = {'HIDE_HEADER'}
    COMPAT_ENGINES = {'BLENDER_EEVEE'}

    def draw(self, context):
        layout = self.layout
        mat = context.material
        if mat:
            if mat.get('hair') and mat.get('edit'):
                layout.operator('kkbp.linkhair', text = t('link_hair'), icon='NODETREE')

#Add a button to the materials tab that lets you edit a material, like in KKBP 8.0
class EDIT_PT_panel(bpy.types.Panel):
    #bl_parent_id = "EEVEE_MATERIAL_PT_surface"
    bl_label = "kkbp_edit"
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = "material"
    bl_options = {'HIDE_HEADER'}
    COMPAT_ENGINES = {'BLENDER_EEVEE'}

    def draw(self, context):
        layout = self.layout
        mat = context.material
        if mat:
            if mat.get('edit'):
                split = layout.split(align=True, factor=0.33)
                split.operator('kkbp.resetmaterial', text = 'Reset', icon='NODETREE')
                split.operator('kkbp.cancelmaterial',text = 'Cancel', icon='NODETREE')
                split.operator('kkbp.savematerial',  text = 'Save', icon='NODETREE')
            elif mat.get('hair') or mat.get('outfit') or mat.get('body'):
                layout.operator('kkbp.editmaterial', text = 'Edit material', icon='NODETREE')

def register():
    bpy.utils.register_class(PlaceholderProperties)
    bpy.utils.register_class(IMPORTINGHEADER_PT_panel)
    bpy.utils.register_class(IMPORTING_PT_panel)
    bpy.utils.register_class(EXPORTING_PT_panel)
    bpy.utils.register_class(EXTRAS_PT_panel)
    bpy.utils.register_class(HAIR_PT_panel)
    bpy.utils.register_class(EDIT_PT_panel)

def unregister():
    bpy.utils.unregister_class(EDIT_PT_panel)
    bpy.utils.unregister_class(HAIR_PT_panel)
    bpy.utils.unregister_class(EXTRAS_PT_panel)
    bpy.utils.unregister_class(EXPORTING_PT_panel)
    bpy.utils.unregister_class(IMPORTING_PT_panel)
    bpy.utils.unregister_class(IMPORTINGHEADER_PT_panel)
    bpy.utils.unregister_class(PlaceholderProperties)

if __name__ == "__main__":
    #unregister()
    register()
