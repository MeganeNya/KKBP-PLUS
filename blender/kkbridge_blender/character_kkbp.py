"""The Cycles styles on a character imported with KKBP alone, without a CharaStudio scene.

personaje_anime (Anime, Artist), personaje_pbr (PBR) and character_showcase (Showcase, Reference, Manual) were made
for scenes that EXPORT ALL wrote. This module supplies what such a scene brings and a lone character lacks:
- studio(): Cycles, its device, the colour management and the compositor. release() puts back what there was.
- ink(): the black outline. Studio's comes from its material dump; this one is drawn from the character's own
  materials, with the same geometry nodes (personaje_contorno) and an even width.

style() is the way in for every style: the panel's "Apply style" button, Open all and KKBP's importer call it.
"""
import bpy
import numpy as np

from . import personaje_anime as anime
from .personaje_pbr import ORIGINAL, SOURCE, image_node

SAVED = 'kk_before_style'                       # on the scene: engine and colour management from before
SAVED_COMPOSITOR = 'kk_compositor_before_style'
SIMPLE = 'kk_simple_ink'                        # on an outline material made here
# Line colours, linear: almost black, slightly warm on the skin so that fingers do not look cut out
LINES = {'skin': (.050, .016, .013), 'hair': (.010, .006, .007), 'cloth': (.008, .006, .009)}
WIDTHS = {'skin': 1., 'hair': .8, 'cloth': 1.}


def without_scene(scene):
    """True when no scenery of KKBridge is in the scene: the character stands alone."""
    from . import escenario
    return not escenario.scenario_tree(scene)[0]


# ---------------------------------------------------------------- render and picture

def studio(context, scene, finished):
    """Cycles and the picture the styles were designed for. Safe to repeat. finished: the style makes its own picture
    (character_showcase.picture)."""
    from . import character_showcase, escenario_rtx
    view, render = scene.view_settings, scene.render
    if SAVED not in scene:
        scene[SAVED] = [render.engine, view.view_transform, view.look, str(view.exposure), str(view.gamma),
                        str(int(render.use_compositing)), str(scene.cycles.samples), str(int(scene.cycles.use_denoising))]
        if scene.compositing_node_group is not None:
            scene[SAVED_COMPOSITOR] = scene.compositing_node_group
    render.engine = 'CYCLES'
    escenario_rtx.choose_device(context, scene)
    # Blender's default of 4096 samples would take minutes for a picture that is mostly drawn colour
    scene.cycles.samples, scene.cycles.use_denoising = min(scene.cycles.samples, 128), True
    # the compositor below does the tone mapping (AgX), so the view must not do it again
    view.view_transform, view.look, view.exposure, view.gamma = 'Standard', 'None', 0., 1.
    if not finished:
        character_showcase.picture(scene, None)
    show_compositor(context, 'ALWAYS')


def show_compositor(context, when):
    """The rendered viewport with or without the compositor, in every open 3D view."""
    for window in context.window_manager.windows if context.window_manager else ():
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.spaces.active.shading.use_compositor = when


def release(context, scene):
    """Puts back the engine, the colours and the compositor from before the first style."""
    if SAVED not in scene:
        return
    engine, transform, look, exposure, gamma, compositing, samples, denoise = scene[SAVED]
    view, ours = scene.view_settings, scene.compositing_node_group
    scene.render.engine, view.view_transform = engine, transform
    view.look, view.exposure, view.gamma = look, float(exposure), float(gamma)
    scene.compositing_node_group = scene.get(SAVED_COMPOSITOR)
    scene.render.use_compositing = bool(int(compositing))
    scene.cycles.samples, scene.cycles.use_denoising = int(samples), bool(int(denoise))
    if ours is not None and ours != scene.compositing_node_group and ours.users == 0:
        bpy.data.node_groups.remove(ours)
    for key in (SAVED, SAVED_COMPOSITOR):
        if key in scene:
            del scene[key]
    show_compositor(context, 'DISABLED')


# ---------------------------------------------------------------- outline

def line_material(source, kind):
    """A flat, dark copy of a PBR material: it keeps its transparency, so cut-out cloth gets a cut-out line."""
    new = source.copy()
    new.name = 'Simple ink · ' + str(source.get(ORIGINAL, source.name))
    for key in (ORIGINAL, SOURCE, 'kk_tipo_pbr'):   # or it would pass for the PBR copy of the character's material
        if key in new:
            del new[key]
    new[SIMPLE] = True
    g = anime.G(new.node_tree)
    bsdf = next((n for n in g.n if n.type == 'BSDF_PRINCIPLED' and n.outputs[0].is_linked), None)
    out = next((n for n in g.n if n.type == 'OUTPUT_MATERIAL' and n.is_active_output), None)
    if bsdf is None or out is None:
        bpy.data.materials.remove(new)
        return None
    alpha = bsdf.inputs['Alpha']
    line = g.node('Emission')
    line.inputs[0].default_value = (*LINES[kind], 1.)
    mix = g.node('MixShader')
    g.put(mix.inputs[0], alpha.links[0].from_socket if alpha.is_linked else alpha.default_value)
    g.l.new(g.node('BsdfTransparent').outputs[0], mix.inputs[1])
    g.l.new(line.outputs[0], mix.inputs[2])
    g.l.new(mix.outputs[0], out.inputs['Surface'])
    return new


def face_width(mesh, slots):
    """Line width of every vertex: 0 on the front of the face, where eyes, nose and lips are already painted."""
    width = np.ones(len(mesh.vertices), np.float32)
    keys = 'hitomi_00_cf_ohitomi_l', 'hitomi_00_cf_ohitomi_r'
    if any(key not in slots for key in keys):
        return width
    points = np.empty(len(mesh.vertices) * 3, np.float32)
    mesh.vertices.foreach_get('co', points)
    points = points.reshape(-1, 3)
    eyes = []
    for key in keys:
        used = {v for polygon in mesh.polygons if polygon.material_index == slots[key] for v in polygon.vertices}
        if not used:
            return width
        eyes.append(points[sorted(used)].mean(0))
    apart = float(np.linalg.norm(eyes[0] - eyes[1]))
    middle = (eyes[0] + eyes[1]) / 2
    across, high = np.abs(points[:, 0] - middle[0]) / apart, (points[:, 2] - middle[2]) / apart
    front = points[:, 1] < middle[1] + .35 * apart
    width[front & (across < .95) & (high > -1.05) & (high < .55)] = 0.
    return width


def hidden_corners(mesh, material):
    """Face corners that the clothes hide: the mask of personaje_color.dressed, read here point by point.
    A line around them would show through the clothes where the body pokes out."""
    node, layer = image_node(material.node_tree, '_am.png'), mesh.uv_layers.get('uv_main') or mesh.uv_layers.active
    if node is None or layer is None:
        return None
    wide, high = node.image.size
    pixels = np.empty(wide * high * 4, np.float32)
    node.image.pixels.foreach_get(pixels)
    drawn = pixels.reshape(high, wide, 4)[:, :, :2].min(2) > .5
    uv = np.empty(len(mesh.loops) * 2, np.float32)
    layer.data.foreach_get('uv', uv)
    uv = uv.reshape(-1, 2) % 1.
    return ~drawn[(uv[:, 1] * high).astype(int).clip(0, high - 1), (uv[:, 0] * wide).astype(int).clip(0, wide - 1)]


def ink(rig, meshes):
    """Outline objects for the character's skin, hair and clothes. Returns how many meshes got one."""
    from . import escenario_xukmi, personaje_contorno as contorno
    made, count = {}, 0
    for obj in meshes:
        materials, slots = [], {}
        for index, slot in enumerate(obj.material_slots):
            source = slot.material.get(anime.PBR) if slot.material and anime.ANIME in slot.material else None
            kind = source.get('kk_tipo_pbr') if source else None
            if kind not in LINES:
                continue
            if source not in made:
                made[source] = line_material(source, kind)
            if made[source] is None:
                continue
            if made[source] not in materials:
                materials.append(made[source])
            slots[index] = materials.index(made[source]), WIDTHS[kind], source
        if not slots:
            continue
        mesh = obj.data
        owner, sizes = np.empty(len(mesh.polygons), np.int32), np.empty(len(mesh.polygons), np.int32)
        corners = np.empty(len(mesh.loops), np.int32)
        mesh.polygons.foreach_get('material_index', owner)
        mesh.polygons.foreach_get('loop_total', sizes)
        mesh.loops.foreach_get('vertex_index', corners)
        line, share = np.full(len(owner), -1, np.int32), np.zeros(len(owner), np.float32)
        face_of = np.repeat(np.arange(len(owner)), sizes)
        for index, (place, width, source) in slots.items():
            line[owner == index], share[owner == index] = place, width
            hidden = hidden_corners(mesh, source)
            if hidden is not None:
                line[face_of[hidden & (owner[face_of] == index)]] = -1
        points = face_width(mesh, anime.slots_named(obj, 'hitomi_00_cf_ohitomi_l', 'hitomi_00_cf_ohitomi_r'))
        width = np.repeat(share, sizes) * points[corners]
        for name, kind, domain, values in ((contorno.WIDTH, 'FLOAT', 'CORNER', width), (contorno.SLOT, 'INT', 'FACE', line)):
            attribute = mesh.attributes.get(name)
            if attribute is not None and (attribute.data_type != kind or attribute.domain != domain):
                mesh.attributes.remove(attribute)
                attribute = None
            attribute = attribute or mesh.attributes.new(name, kind, domain)
            attribute.data.foreach_set('value', values)
        contorno.outline_object(obj, materials, escenario_xukmi.FALLBACK_SETTINGS['_linewidthG'])
        count += 1
    return count


def remove_ink(meshes):
    """Deletes the outlines made here. Studio's own only get hidden (personaje_anime.restore_ink)."""
    from . import personaje_contorno as contorno
    for mesh, line in anime.outlines(meshes):
        materials = {slot.material for slot in line.material_slots if slot.material}
        if not any(SIMPLE in material for material in materials):
            continue
        data = line.data
        bpy.data.objects.remove(line)
        bpy.data.meshes.remove(data)
        for material in materials:
            if material.users == 0:
                bpy.data.materials.remove(material)
        for name in (contorno.WIDTH, contorno.SLOT):
            if name in mesh.data.attributes:
                mesh.data.attributes.remove(mesh.data.attributes[name])


# ---------------------------------------------------------------- the way in

def style(context, scene, rig, name, root=None):
    """Gives a KKBP character one of the styles of the panel (character_style). Returns (materials, notes)."""
    from . import character_manual, character_reference, character_showcase, personaje_pbr
    settings = scene.kkbridge_escenario
    if without_scene(scene):
        studio(context, scene, name in character_showcase.FINISHED)
    if name == 'SHOWCASE':
        return character_showcase.apply(scene, rig, root, settings.anime_shine)
    if name == 'REFERENCE':
        return character_showcase.apply(scene, rig, root, settings.anime_shine, character_reference.LOOK)
    if name == 'MANUAL':
        return character_showcase.apply(scene, rig, root, settings.manual.shine, character_manual.look(settings.manual))
    if name == 'PBR':
        anime.restore(rig)
        meshes = personaje_pbr.rig_meshes(scene, rig)
        personaje_pbr.to_pbr(meshes)
        for obj in meshes:
            anime.separate_layers(obj)   # eyelashes and eyelids lie on the skin: Cycles would mix them in patches
        count = sum(bool(slot.material and ORIGINAL in slot.material) for obj in meshes for slot in obj.material_slots)
        if not count:
            return 0, ['has no KKBP materials to convert']
        personaje_pbr.portrait_fill(scene, rig, meshes)
        return count, []
    return anime.apply(scene, rig, root, settings.anime_light, settings.anime_shine, name == anime.ARTIST)


def styled(scene):
    """Is any character of the scene still in one of the styles?"""
    from .personaje_pbr import rig_meshes
    return any(slot.material and ORIGINAL in slot.material for rig in scene.objects if rig.type == 'ARMATURE'
               for obj in rig_meshes(scene, rig) for slot in obj.material_slots)
