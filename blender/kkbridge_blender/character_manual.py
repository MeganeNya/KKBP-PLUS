"""Cycles style "Manual": the user builds the look, part by part, and saves it under a name.

- Every part of the character takes the shader of the style the user likes best: Reference's hair on Anime's skin...
- the lamps, their power, side and colours; the outline, focus, bloom, contrast, background and glowing items.
- "Start from" fills everything in with one of the other styles, so nobody starts from nothing.
- Saved looks are Blender presets (the menu with + and -): they are there in every file, and they also keep the
  import options of the panel, so each user has a way of importing of their own.

1 on a slider is always Showcase's design (0 for the darker background). Sliders move the characters that already have
the style; the menus, the rim colours and the hair shine are built into the shaders and need "Apply style".
"""
import bpy
from bl_operators.presets import AddPresetBase

from . import character_reference as reference, character_showcase as showcase, character_toon as anime

NAME = 'MANUAL'
COLOUR, BLUSH = 'Manual colour', 'Manual blush'      # nodes that the sliders move
SHADERS = (('SHOWCASE', 'Showcase', 'Shaped by real lights over a base of drawn colour'),
           ('REFERENCE', 'Reference', 'More contrast, with a cold light on one edge and a warm one on the other'),
           ('ANIME', 'Anime', 'Drawn, almost without reflections'),
           ('PBR', 'Realistic', 'Like a real thing (PBR material): only what the lights give it'))
HAIR = (*SHADERS[:3], ('ARTIST', 'Artist', 'Smooth, with a thin highlight drawn in zigzag'), SHADERS[3])
LAMPS = (('SHOWCASE', 'Showcase', 'Key, fill and two rim lights on the character alone'),
         ('REFERENCE', 'Reference', 'A smaller key light, almost no fill and two strong rim lights'),
         ('NIGHT', 'Night', 'Lowers the lights of the scene: warm key light, red rim and cold fill'),
         ('SCENE', 'Scene only', 'The lights of the scene and one soft light on the face'))
CONTRAST = (('suave', 'Soft', 'As in Anime, Artist and PBR'), ('vistoso', 'Vivid', 'As in Showcase and Reference'),
            ('punchy', 'Strong', 'The darkest shadows'))
TABS = (('CHARACTER', 'Character', 'Skin, hair, clothes, eyes and outline'), ('LIGHT', 'Light', 'The lamps on the character'),
        ('PICTURE', 'Picture', 'Focus, bloom, contrast and background'))

_drawn = dict(lights='SCENE', blur=0., bloom=.16, vignette=.5, contrast='suave', glow=1.)
STARTS = {
    'SHOWCASE': {},   # the defaults
    'REFERENCE': dict(skin='REFERENCE', hair='REFERENCE', cloth='REFERENCE', lights='REFERENCE',
                      bloom=reference.LOOK.bloom, dark=1.),
    'ANIME': dict(skin='ANIME', hair='ANIME', cloth='ANIME', eyes='ANIME', **_drawn),
    'ARTIST': dict(skin='ANIME', hair='ARTIST', cloth='ANIME', eyes='ANIME', **_drawn),
    'PBR': dict(skin='PBR', hair='PBR', cloth='PBR', eyes='PBR', outline=0., **_drawn),
}
_paused = False     # while a whole look is being filled in


# ---------------------------------------------------------------- the look

def dials(settings):
    """Nodes between a finished shader and its material that the sliders of the character move."""
    def add(g, bsdf):
        for name in ('Base Color', 'Emission Color'):
            socket = bsdf.inputs[name]
            if socket.is_linked:
                source = socket.links[0].from_socket
                node = g.node('HueSaturation', name=COLOUR)
                g.l.new(source, node.inputs['Color'])
                g.l.new(node.outputs[0], socket)
        for source in [n for n in g.n if n.type == 'ATTRIBUTE' and n.attribute_name == anime.BLUSH]:
            targets = [link.to_socket for link in source.outputs['Fac'].links]
            node = g.node('Math', name=BLUSH, operation='MULTIPLY')
            g.l.new(source.outputs['Fac'], node.inputs[0])
            for target in targets:
                g.l.new(node.outputs[0], target)
        turn(g.t, settings)
    return add


def turn(tree, settings):
    for node in tree.nodes:
        if node.name.startswith(COLOUR):
            node.inputs['Saturation'].default_value = settings.colour
            node.inputs['Value'].default_value = settings.brightness
        elif node.name.startswith(BLUSH):
            node.inputs[1].default_value = settings.blush


def power(settings):
    return dict(key=settings.key, fill=settings.fill, rim=settings.rim)


def look(settings):
    """The settings as character_showcase builds them. None: Showcase's own part."""
    night = settings.lights == 'NIGHT'

    def plain(*_):   # the PBR copy as it is
        pass
    return showcase.Look(
        NAME,
        skin={'SHOWCASE': None, 'REFERENCE': reference.skin, 'PBR': plain,
              'ANIME': lambda g, bsdf, base, face, accents: anime.skin(g, bsdf, base, night, face)}[settings.skin],
        hair={'SHOWCASE': None, 'REFERENCE': reference.hair, 'PBR': plain,
              'ANIME': lambda g, bsdf, base, shine, accents: anime.hair(g, bsdf, base, night, shine),
              'ARTIST': lambda g, bsdf, base, shine, accents: anime.artist_hair(g, bsdf, base, night, shine)}[settings.hair],
        cloth={'SHOWCASE': None, 'REFERENCE': reference.cloth, 'PBR': plain,
               'ANIME': lambda g, bsdf, base, accents: anime.cloth(g, bsdf, base, night)}[settings.cloth],
        fur={'SHOWCASE': None, 'REFERENCE': None, 'PBR': plain,
             'ANIME': lambda g, bsdf, base, accents: anime.cloth(g, bsdf, base, night)}[settings.cloth],
        eye={'SHOWCASE': None, 'REFERENCE': None, 'PBR': plain,
             'ANIME': lambda g, bsdf, base, kind: anime.eye(g, bsdf, base, night, kind)}[settings.eyes],
        plan={'SHOWCASE': None, 'REFERENCE': reference.plan}.get(settings.lights, lambda *_: ()),
        dials=dials(settings), light='NOCHE' if night else 'ESCENA', side=-1. if settings.side == 'RIGHT' else 1.,
        accents=(tuple(settings.rim_a), tuple(settings.rim_b)) if settings.own_rims else None, power=power(settings),
        outline=settings.outline, blur=.015 * settings.blur, glow=settings.glow, bloom=settings.bloom,
        vignette=settings.vignette, contrast=settings.contrast, dark=settings.dark)


# ---------------------------------------------------------------- sliders

def styled(scene):
    return [o for o in scene.objects if o.type == 'ARMATURE' and showcase.finished(o) == NAME]


def scenery(scene):
    from . import studio_scenery
    return next(iter(studio_scenery.scenario_tree(scene)[0]), None)


def change_character(self, context):
    from . import character_pbr
    if _paused:
        return
    for rig in styled(self.id_data):
        meshes = character_pbr.rig_meshes(self.id_data, rig)
        for material in {slot.material for obj in meshes for slot in obj.material_slots}:
            if material is not None and anime.ANIME in material:
                turn(material.node_tree, self)
        anime.ink_width(meshes, self.outline)


def change_light(self, context):
    if not _paused and styled(self.id_data):
        showcase.lamp_power(self.id_data, power(self))


def change_glow(self, context):
    if not _paused and styled(self.id_data):
        showcase.neon(scenery(self.id_data), self.glow)


def change_picture(self, context):
    """Focus, compositor and background. The scene's own light has to be back before it is dimmed again."""
    scene = self.id_data
    rigs = [] if _paused else styled(scene)
    if not rigs:
        return
    root, now = scenery(scene), look(self)
    showcase.focus_on(scene, scene.get(showcase.FOCUS) or rigs[0], now.blur)
    showcase.picture(scene, root, now)
    night = self.lights == 'NIGHT'
    if not night:
        anime.undim_scene(scene)
    anime.set_world(scene, night, root)
    showcase.darker(scene, root, now.dark)


def slider(name, text, update, default=1., top=2., limit=None):
    return bpy.props.FloatProperty(name=name, description=text, default=default, min=0., max=limit or 2 * top, soft_max=top,
                                   precision=2, step=5, update=update)


class KKBRIDGE_ManualSettings(bpy.types.PropertyGroup):
    tab: bpy.props.EnumProperty(name='Section', items=TABS)

    skin: bpy.props.EnumProperty(name='Skin', items=SHADERS, description='Style that draws the skin')
    hair: bpy.props.EnumProperty(name='Hair', items=HAIR, description='Style that draws the hair')
    cloth: bpy.props.EnumProperty(name='Clothes', items=SHADERS, description='Style that draws clothes and accessories')
    eyes: bpy.props.EnumProperty(name='Eyes', items=(SHADERS[0], *SHADERS[2:]), description='Style that draws the eyes')
    shine: bpy.props.FloatProperty(
        name='Hair shine', default=.6, min=0., max=2., soft_max=1.5, precision=2,
        description='0: fully matte, 0.6: as designed. Needs "Apply style"')
    blush: slider('Blush', 'Red on cheeks and nose. 0: none', change_character)
    colour: slider('Colour', 'Saturation of the character. 0: black and white', change_character)
    brightness: slider('Brightness', 'Brightness of the character, not of its background', change_character)
    outline: slider('Outline', 'Width of the black outline. 0: none', change_character)

    lights: bpy.props.EnumProperty(name='Lamps', items=LAMPS, description='The lamps that light the character')
    side: bpy.props.EnumProperty(
        name='Key light', items=(('LEFT', 'From left', 'From the left of the picture'),
                                  ('RIGHT', 'From right', 'From the right of the picture')),
        description='Side the main light comes from. The drawn shadows change with it')
    key: slider('Key', 'Power of the main light', change_light, top=3.)
    fill: slider('Fill', 'Power of the light that opens the shadows', change_light, top=3.)
    rim: slider('Rim', 'Power of the lights at the edges, from behind', change_light, top=3.)
    own_rims: bpy.props.BoolProperty(
        name='Own rim colours', default=False,
        description='Off: the strongest cold and warm colours of the scene\'s lights')
    rim_a: bpy.props.FloatVectorProperty(name='Shadow side', subtype='COLOR', size=3, min=0., max=1., default=showcase.COOL,
                                         description='Edge opposite the main light')
    rim_b: bpy.props.FloatVectorProperty(name='Light side', subtype='COLOR', size=3, min=0., max=1., default=showcase.WARM,
                                         description='Edge on the side of the main light')

    blur: slider('Background blur', 'The camera focuses on the eyes and blurs what is far. 0: everything sharp', change_picture)
    bloom: slider('Bloom', 'Halo around what is bright. Less by itself in a very bright scene', change_picture)
    vignette: slider('Vignette', 'Darker corners', change_picture, top=4.)
    contrast: bpy.props.EnumProperty(name='Contrast', items=CONTRAST, default='vistoso', update=change_picture,
                                     description='Contrast and colour of the whole picture')
    dark: slider('Darker background', 'Less light behind the characters. 0: as it is, 1: as in Reference. '
                 'Less by itself in a dark scene', change_picture, default=0., top=1.5)
    glow: slider('Glowing items', 'Light sticks, signs and screens of the scenery. 1: as in Studio', change_glow, default=1.6, top=4.)


VALUES = [name for name in KKBRIDGE_ManualSettings.__annotations__ if name != 'tab']


# ---------------------------------------------------------------- whole looks

def pause(on):
    global _paused
    _paused = on


def refresh(context):
    """A whole look was filled in: the characters that already have the style take it."""
    if styled(context.scene) and bpy.ops.kkbridge.character_anime.poll():
        context.scene.kkbridge_escenario.character_style = NAME
        bpy.ops.kkbridge.character_anime('EXEC_DEFAULT')


class KKBRIDGE_OT_manual_start(bpy.types.Operator):
    bl_idname = 'kkbridge.manual_start'
    bl_label = 'Start from'
    bl_description = 'Fills in all the settings with those of another style, to change from there only what you want'
    bl_options = {'REGISTER', 'UNDO'}

    style: bpy.props.EnumProperty(name='Style', items=(*SHADERS[:3], HAIR[3], SHADERS[3]))

    def execute(self, context):
        settings = context.scene.kkbridge_escenario.manual
        pause(True)
        try:
            for name in VALUES:
                settings.property_unset(name)
            for name, value in STARTS[self.style].items():
                setattr(settings, name, value)
        finally:
            pause(False)
        refresh(context)
        return {'FINISHED'}


class KKBRIDGE_MT_manual_looks(bpy.types.Menu):
    bl_label = 'My looks'
    preset_subdir = 'kkbridge/looks'
    preset_operator = 'script.execute_preset'
    draw = bpy.types.Menu.draw_preset

    @staticmethod
    def reset_cb(context, _path):
        pause(True)

    @staticmethod
    def post_cb(context, _path):
        pause(False)
        refresh(context)


class KKBRIDGE_OT_manual_save(AddPresetBase, bpy.types.Operator):
    bl_idname = 'kkbridge.manual_save'
    bl_label = 'Save my look'
    bl_description = ('Saves these settings under a name, together with the import options of the panel (scenery, physics, '
                      'still hair, animations, filter). It appears in the menu in every file')
    preset_menu = 'KKBRIDGE_MT_manual_looks'
    preset_subdir = 'kkbridge/looks'
    preset_defines = ['scenario = bpy.context.scene.kkbridge_escenario', 'manual = scenario.manual',
                      'todo = bpy.context.scene.kkbridge_todo']
    preset_values = [*(f'manual.{name}' for name in VALUES),
                     *(f'scenario.{name}' for name in ('animation', 'isolate', 'anime_tone', 'scenery_filter')),
                     *(f'todo.{name}' for name in ('scenario', 'physical_materials', 'physics', 'settle_mode'))]


def draw(layout, settings):
    """The settings, below the row of styles and in KKBP's popover."""
    row = layout.row(align=True)
    row.menu(KKBRIDGE_MT_manual_looks.__name__, text=KKBRIDGE_MT_manual_looks.bl_label)
    row.operator(KKBRIDGE_OT_manual_save.bl_idname, text='Save', icon='ADD')
    row.operator(KKBRIDGE_OT_manual_save.bl_idname, text='', icon='REMOVE').remove_active = True
    layout.operator_menu_enum(KKBRIDGE_OT_manual_start.bl_idname, 'style', text='Start from another style')
    layout.row(align=True).prop(settings, 'tab', expand=True)
    column = layout.column(align=True)

    def rows(*names):
        for name in names:
            column.prop(settings, name, slider=True)
    if settings.tab == 'CHARACTER':
        rows('skin', 'hair', 'cloth', 'eyes')
        column.separator()
        rows('shine', 'blush', 'colour', 'brightness', 'outline')
    elif settings.tab == 'LIGHT':
        rows('lights')
        column.row(align=True).prop(settings, 'side', expand=True)
        if settings.lights != 'SCENE':
            column.separator()
            rows('key', 'fill', 'rim')
        column.separator()
        rows('own_rims')
        if settings.own_rims:
            rows('rim_a', 'rim_b')
    else:
        rows('contrast')
        column.separator()
        rows('blur', 'bloom', 'vignette', 'dark', 'glow')
    layout.label(text='After a menu: Apply style', icon='INFO')


class KKBRIDGE_PT_manual(bpy.types.Panel):
    """For other panels (KKBP's), as a popover."""
    bl_idname = 'KKBRIDGE_PT_manual'
    bl_label = 'Manual style'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'HEADER'
    bl_ui_units_x = 14

    def draw(self, context):
        draw(self.layout, context.scene.kkbridge_escenario.manual)


CLASSES = (KKBRIDGE_ManualSettings, KKBRIDGE_OT_manual_start, KKBRIDGE_OT_manual_save, KKBRIDGE_MT_manual_looks,
           KKBRIDGE_PT_manual)
