"""Studio light transport shared by the importer, the timeline and the renderers.

Distances are in the scene's original units. A Unity punctual light is *not* an
inverse-square emitter. Its displayed power in Blender is a reference power.
The Original shaders recover Unity's irradiance at the actual surface point.
"""
import math

import bpy
import numpy as np
from mathutils import Vector

PASS = 'kk_pase_luz'          # 0 base, -1 rendered viewport, positive = export index + 1
PREVIEW = 'kk_vista_luces'
AUX = 'kk_auxiliar_luz'
INDEX = 'kk_indice_luz'
RANGE_MIN = 0.001
FOUR_PI2 = 4 * math.pi ** 2
# Unity 5.6, Forward, ARGBFloat: a white Lambert plane with and without
# a spotlight. Radius is measured on the plane as tan(theta) / tan(outer).
# The inner 60 % is flat. Samples below cover the edge in steps of 2 %.
SPOT_EDGE = (1.0, .999329, .994308, .986435, .968383, .943633, .903548,
             .853468, .787747, .705989, .617578, .519478, .424216, .331121,
             .247059, .171878, .116182, .073533, .040772, .009277, 0.0)


def falloff(distance, reach):
    """Unity 5.6's radial light texture, including its half-texel offset.
    The fade starts at 0.8 of the range. The last texel is black."""
    q = (distance / max(reach, RANGE_MIN)) ** 2
    if q >= 1.0:
        return 0.0
    q = max(0.0, q - 0.5 / 1024)
    return min(1.0, (1.0 - q) / 0.36) / (1.0 + 25.0 * q)


def spot_profile(radius):
    if radius <= .60:
        return 1.0
    if radius >= 1.0:
        return 0.0
    pos = (radius - .60) * 50
    index = min(int(pos), len(SPOT_EDGE) - 2)
    return SPOT_EDGE[index] + (pos - index) * (SPOT_EDGE[index + 1] - SPOT_EDGE[index])


def spot_blend(cone):
    """Match the half-intensity radius for native lamps and non-Studio materials."""
    outer = min(max(cone * .5, math.radians(.5)), math.radians(89.5))
    mid = 1 / math.sqrt(1 + (.824 * math.tan(outer)) ** 2)
    return min(1.0, 2 * (mid - math.cos(outer)) / (1 - math.cos(outer)))


def illuminates(light, layer):
    return bool((int(light.get('mascara', -1)) & 0xFFFFFFFF) & (1 << int(layer)))


CHANNELS = 'kk_soles_sombra'     # of an object: the suns whose shadow it tells apart, at most three, the main one first
MORE_LIGHTS = ('Shader Forge/main_StandardMDK_studio', 'Shader Forge/main_emblem')   # the game's shaders with a pass for them
PIXEL_LIGHTS = 4                 # Studio's limit of lights drawn pixel by pixel, the same at every quality


def more_lights(data, obj, indices, main):
    """The lights after the main one that Unity draws on obj in passes of their own: the Important ones, and
    the brightest of the Auto ones while there are fewer than its limit."""
    from .studio_scenery import unity_world
    if not obj.data.vertices:
        return ()
    points = np.empty(len(obj.data.vertices) * 3, np.float32)
    obj.data.vertices.foreach_get('co', points)
    ends = points.reshape(-1, 3).min(0), points.reshape(-1, 3).max(0)
    corners = [obj.matrix_world @ Vector([ends[i >> axis & 1][axis] for axis in range(3)]) for i in range(8)]
    low, high = ([edge(c[axis] for c in corners) for axis in range(3)] for edge in (min, max))
    always, maybe = [], []
    for index in indices:
        info = data['luces'][index]
        if index == main or info.get('modo') == 'ForceVertex' or info.get('tipo') not in ('Directional', 'Point', 'Spot'):
            continue
        power = info.get('intensidad', 1.0) * max(info.get('color', [1, 1, 1])[:3])
        if info['tipo'] != 'Directional':
            at, reach = unity_world(info['mundo']).to_translation(), max(info.get('alcance', 10.0), 1e-3)
            away = sum(max(low[i] - at[i], 0.0, at[i] - high[i]) ** 2 for i in range(3))
            if away >= reach ** 2:
                continue
            power /= 1 + 25 * away / reach ** 2
        (always if info.get('modo') == 'ForcePixel' else maybe).append((not info.get('activa', True), -power, index))
    room = max(PIXEL_LIGHTS - (main is not None) - len(always), 0)
    return tuple(index for _, _, index in sorted(always) + sorted(maybe)[:room])


def active_indices(data):
    """An initially disabled light still needs a layer and linking if Timeline enables it."""
    active = {i for i, light in enumerate(data.get('luces', [])) if light.get('activa', True)}
    for track in (data.get('animacion') or {}).get('luces', []):
        if any(track.get('activa') or []):
            active.add(track['luz'])
    return active


def shadow_strength(info):
    if info.get('sombras', 'None') == 'None':
        return 0.0
    return max(0.0, min(1.0, float(info.get('fuerza_sombra', 1.0))))


def linked(name, objects, exclude=False):
    collection = bpy.data.collections.new(name)
    for obj in objects:
        collection.objects.link(obj)
    if exclude:
        for entry in collection.collection_objects:
            entry.light_linking.link_state = 'EXCLUDE'
    return collection


def follow(source, collection, suffix):
    """Independent shadow settings, same colour, animation, position and cone.
    Helpers are children of the original lamp and never count as exported lights."""
    from .studio_scenery import drive
    data = source.data.copy()
    data.animation_data_clear()
    data.name = f'{source.data.name} · {suffix}'
    child = bpy.data.objects.new(f'{source.name} · {suffix}', data)
    child[AUX] = source.name
    collection.objects.link(child)
    child.parent = source
    for i in range(3):
        drive(data, 'color', i, 'v', [('v', 'LIGHT', source.data, f'color[{i}]')])
    properties = ['energy']
    if data.type == 'SUN':
        properties.append('angle')
    else:
        properties.extend(('cutoff_distance', 'shadow_soft_size'))
        if data.type == 'SPOT':
            properties.extend(('spot_size', 'spot_blend'))
    for prop in properties:
        drive(data, prop, -1, 'v', [('v', 'LIGHT', source.data, prop)])
    for prop in ('hide_render', 'hide_viewport'):
        drive(child, prop, -1, 'v', [('v', 'OBJECT', source, prop)])
    return child


def link_lamp(light, info, collection, objects, mode='original'):
    """Unity independently controls receiving light, casting and receiving shadows.

    EEVEE supports receiver and blocker linking, but no fractional shadow strength.
    Split only a partial shadow into shadowed and unshadowed irradiance. Objects with
    receiveShadows off take the entire irradiance from a shadowless light.
    """
    strength = shadow_strength(info)
    skipped, unshadowed, sampled = [], [], []
    for obj in objects:
        if not illuminates(info, obj.get('kk_capa', 0)):
            skipped.append(obj)
        elif 'kk_sol_sombra' in obj:
            sampled.append(obj)
        elif strength and not obj.get('kk_recibe_sombras', True):
            unshadowed.append(obj)
    if skipped:
        light.light_linking.blocker_collection = linked('Outside mask · ' + light.name, skipped, True)
    # An external receiver may use a separate lamp yet still cast onto the map.
    # Keep blockers independent even if the initial exclusions happen to match.
    if skipped or sampled or unshadowed:
        light.light_linking.receiver_collection = linked('No direct light · ' + light.name,
                                                         skipped + unshadowed + sampled, True)
    if unshadowed:
        fill = follow(light, collection, 'no shadows')
        fill.data.use_shadow = False
        fill.light_linking.receiver_collection = linked('Receive no shadows · ' + light.name, unshadowed)
    if mode == 'original' and light.data.type == 'SUN':
        shadow_sampler(light, collection, [o for o in sampled if o['kk_sol_sombra'] == light[INDEX] and CHANNELS not in o])
        for channel in range(3 if light.data.use_shadow else 0):
            shadow_sampler(light, collection, [o for o in sampled if light[INDEX] == [*o.get(CHANNELS, ()), -1, -1, -1][channel]], channel)
    if mode in ('original', 'rtx') and 0 < strength < 1:
        fill = follow(light, collection, 'shadow lightness')
        fill['kk_relleno'] = True
        fill.data.use_shadow = False
        fill.light_linking.receiver_collection = light.light_linking.receiver_collection
        if mode == 'rtx':
            light.data['kk_cuota'] = strength
            fill.data['kk_cuota'] = 1 - strength
            return
        for prop in ('diffuse_factor', 'specular_factor', 'volume_factor', 'transmission_factor'):
            setattr(light.data, prop, strength)
            setattr(fill.data, prop, 1 - strength)


def camera_settings(scene, data, camera):
    info = data.get('camara') or {}
    scene.render.resolution_x = info.get('ancho', 1920)
    scene.render.resolution_y = info.get('alto', 1080)
    scene.render.resolution_percentage = 100
    if camera is not None:
        scene.camera = camera
    scene.view_settings.view_transform = 'Standard'
    scene.view_settings.look = 'None'
    scene.view_settings.exposure = 0.0
    scene.view_settings.gamma = 1.0
    scene.render.use_single_layer = False
    scene.render.film_transparent = False


def ambient_coefficients(data):
    """Radiance delivered to Standard surfaces, not Studio's independent toon tint."""
    from .studio_scenery import srgb_to_linear
    ambient = data.get('ambiente') or {}
    sh = list(ambient.get('sh') or [])
    if len(sh) == 27 and any(abs(c) > 1e-7 for c in sh):
        return sh
    # A Studio scene without a skybox can have an empty ambientProbe and STILL
    # light a diffuse plane with the linear ambient colour. Intensity is already
    # accounted for by the renderer and must not be multiplied a second time.
    if ambient.get('cielo') and len(sh) == 27 and ambient.get('modo') == 'Skybox':
        return sh
    sh = [0.0] * 27
    for i, channel in enumerate(ambient.get('color', (0, 0, 0))[:3]):
        sh[i * 9] = srgb_to_linear(channel)
    return sh


def reset_layers(scene):
    """On a second import remove only the extra views created by this add-on."""
    from .studio_scenery import LIGHTS_ONLY
    for layer in list(scene.view_layers)[1:]:
        if layer.get(PREVIEW) or (layer.get(LIGHTS_ONLY) and (PASS in layer or layer.name.startswith('Unity · '))):
            scene.view_layers.remove(layer)


def preview_layer(scene, main, root):
    """All local lights in one viewport. F12 uses the separate passes."""
    from .studio_scenery import LIGHTS_ONLY
    from .scenery_post import find_layer_collection
    view = scene.view_layers.new('Studio · Light view')
    view[PASS] = -1.0
    view[LIGHTS_ONLY] = 0.0
    view[PREVIEW] = True
    view.use = False

    def mirror(parent):
        for child in parent.children:
            if child.collection == root:
                continue
            other = find_layer_collection(main.layer_collection, child.collection)
            if other is not None:
                child.exclude = other.exclude
                child.holdout = other.holdout
                child.hide_viewport = other.hide_viewport
            if not child.exclude:
                mirror(child)

    mirror(view.layer_collection)
    return view


TOON_PENUMBRA = 'kk_penumbra_toon'


def bind_penumbra(source, sampler):
    """Keep the Studio sun intact. Only the white toon sampler broadens soft shadows."""
    from .studio_scenery import drive
    angle = ('v', 'LIGHT', source, 'angle')
    if not source.shadow_filter_radius or not source.use_shadow:
        drive(sampler, 'angle', -1, 'v', [angle])
        return
    if TOON_PENUMBRA not in source:
        source[TOON_PENUMBRA] = 0.0
        source.id_properties_ui(TOON_PENUMBRA).update(
            min=0., max=15., default=0., precision=2,
            description='Minimum angle in degrees for soft toon shadows. Zero goes back to the angle of the light without extra sampling')
    width = ('w', 'LIGHT', source, f'["{TOON_PENUMBRA}"]')
    drive(sampler, 'angle', -1, 'max(v, w * 0.017453292519943295)', [angle, width])
    drive(sampler, 'use_shadow_jitter', -1, 'w > 0', [width])


PORTRAIT_BACKUP = 'kk_muestreo_retrato'
WIDTH_BACKUP = 'kk_penumbra_previa'


def soft_samplers(scene):
    """Include legacy Studio samplers created before the width control existed."""
    for obj in scene.objects:
        parent = obj.parent
        if (AUX in obj and obj.type == 'LIGHT' and obj.data.type == 'SUN'
                and parent and parent.type == 'LIGHT' and parent.data.type == 'SUN'
                and obj.data.use_shadow and parent.data.use_shadow and parent.data.shadow_filter_radius
                and obj.light_linking.receiver_collection
                and obj.light_linking.receiver_collection.name.startswith(('Toon shadow · ', 'Sombra toon · '))):
            yield parent.data, obj.data


def portrait_shadows(scene):
    """Toggle the tested EEVEE preset. Preserve higher sampling and artist-defined widths."""
    eevee = scene.eevee
    if PORTRAIT_BACKUP in scene:
        saved = scene[PORTRAIT_BACKUP]
        eevee.shadow_ray_count = saved['rays']
        eevee.shadow_step_count = saved['steps']
        for obj in scene.objects:
            if obj.type == 'LIGHT' and WIDTH_BACKUP in obj.data:
                obj.data[TOON_PENUMBRA] = obj.data[WIDTH_BACKUP]
                del obj.data[WIDTH_BACKUP]
                obj.data.update_tag()
        del scene[PORTRAIT_BACKUP]
        return False
    pairs = list(soft_samplers(scene))
    if not pairs:
        return False
    scene[PORTRAIT_BACKUP] = dict(rays=eevee.shadow_ray_count, steps=eevee.shadow_step_count)
    eevee.shadow_ray_count = max(4, eevee.shadow_ray_count)
    eevee.shadow_step_count = max(12, eevee.shadow_step_count)
    for source, sampler in pairs:
        if TOON_PENUMBRA not in source:
            bind_penumbra(source, sampler)
        if WIDTH_BACKUP not in source:
            source[WIDTH_BACKUP] = source[TOON_PENUMBRA]
        source[TOON_PENUMBRA] = 5.
        source.update_tag()
    return True


def shadow_sampler(light, collection, receivers, channel=None):
    """White, normalized copy visible exclusively to Studio's custom toon shaders (red, green or blue with a
    channel, for the objects that tell apart the shadows of several suns).

    Shader to RGB measures the fraction of the sun that is visible, including
    off-camera blockers. The light can even be black: its direction and its
    occlusion are still meaningful to Studio. No energy is added to the image.
    """
    if not receivers:
        return
    from .studio_scenery import drive
    name = f'Shadow · {light.name}' if channel is None else f'Shadow {"RGB"[channel]} · {light.name}'
    data = bpy.data.lights.new(name, 'SUN')
    data.color = (1.0, 1.0, 1.0) if channel is None else [float(i == channel) for i in range(3)]
    data.energy = math.pi
    data.specular_factor = data.volume_factor = data.transmission_factor = 0.0
    data.use_shadow = True
    data.shadow_filter_radius = light.data.shadow_filter_radius
    # EEVEE moves each shadow lookup off the surface by its texel (normal offset, PCF cone): with the default
    # 1 mm texel that shrinks the shadow of close casters, the hair's on the face. A fine cap lets EEVEE use
    # the screen's own resolution and puts the edges where Unity's are (KKSCENE_072803: face 0.0152 → 0.0138)
    data.shadow_maximum_resolution = 0.0002
    data.angle = light.data.angle
    obj = bpy.data.objects.new(data.name, data)
    obj[AUX] = light.name
    obj.parent = light
    collection.objects.link(obj)
    obj.light_linking.receiver_collection = linked('Toon shadow · ' + light.name, receivers)
    obj.light_linking.blocker_collection = light.light_linking.blocker_collection
    for prop in ('hide_render', 'hide_viewport'):
        drive(obj, prop, -1, 'v', [('v', 'OBJECT', light, prop)])
    bind_penumbra(light.data, data)


SAVED = 'kk_visibilidad_previa'


def default_cube(scene, obj):
    """Only the unmodified factory cube, alongside the factory camera and light."""
    return (obj.type == 'MESH' and obj.name in {'Cube', 'Cubo'} and obj.data.name == obj.name
            and not obj.parent and not obj.modifiers and not obj.constraints and not obj.animation_data
            and not obj.data.shape_keys and not obj.data.animation_data
            and len(obj.data.polygons) == 6 and len(obj.data.vertices) == 8
            and all(abs(abs(v) - 1.0) < 1e-6 for vert in obj.data.vertices for v in vert.co)
            and all(abs(obj.matrix_world[i][j] - int(i == j)) < 1e-6 for i in range(4) for j in range(4))
            and any(o.type == 'LIGHT' and o.name in {'Light', 'Luz'} for o in scene.objects)
            and any(o.type == 'CAMERA' and o.name in {'Camera', 'Cámara'} for o in scene.objects)
            and all(m is None or m.name == 'Material' for m in obj.data.materials))


def restore(scene):
    """Restore only objects which are still hidden by our isolation toggle."""
    if SAVED not in scene:
        return 0
    count = 0
    for item in scene[SAVED].values():
        ob = item.get('obj')
        if ob is None or ob.library:
            continue
        if ob.hide_render:
            ob.hide_render = item['render']
        if ob.hide_viewport:
            ob.hide_viewport = item['viewport']
        count += 1
    del scene[SAVED]
    return count


def isolate(scene, root, enabled):
    """Mute non-Studio lights without deleting them. Never change linked/shared IDs."""
    from .studio_scenery import scenario_tree
    from .scenery_post import find_layer_collection
    roots, inside = scenario_tree(scene)
    # Reimporting a take must not leave the previous copy casting shadows.
    # Keep old collections available for the user, in the current scene only.
    for previous in roots:
        if previous == root:
            continue
        for layer in scene.view_layers:
            item = find_layer_collection(layer.layer_collection, previous)
            if item is not None:
                item.exclude = True
    if not enabled:
        restore(scene)
        return []
    managed = {obj for col in inside for obj in col.objects}
    saved = {}
    for obj in list(scene.objects):
        if obj in managed or (obj.type != 'LIGHT' and not default_cube(scene, obj)):
            continue
        if obj.library or len(obj.users_scene) != 1 or (obj.hide_render and obj.hide_viewport):
            continue
        saved[str(obj.session_uid)] = dict(obj=obj, render=obj.hide_render, viewport=obj.hide_viewport)
    if saved:
        if SAVED not in scene:
            scene[SAVED] = {}
        for key, item in saved.items():
            scene[SAVED][key] = item
            item['obj'].hide_render = True
            item['obj'].hide_viewport = True
    return [entry['obj'].name for entry in saved.values()]


def show_lights(context, rendered=False):
    """Use Studio lighting in Material Preview too. Do not force a GPU preview on load."""
    scene = context.scene
    if context.window:
        target = next((v for v in scene.view_layers if v.get(PREVIEW)), scene.view_layers[0])
        context.window.view_layer = target
        target.update()
    if context.screen:
        for area in context.screen.areas:
            if area.type != 'VIEW_3D':
                continue
            shading = area.spaces.active.shading
            for key in VIEW_LIGHTS:
                setattr(shading, key, True)
            if rendered and (context.area is None or area == context.area or context.area.type != 'VIEW_3D'):
                shading.type = 'RENDERED'


F12_VIEW = 'kk_vista_f12'   # on the scene while "Vista como F12" is on: what to put back


VIEW_LIGHTS = ('use_scene_lights', 'use_scene_world', 'use_scene_lights_render', 'use_scene_world_render')
VIEW_PROPS = ('type', 'use_compositor', *VIEW_LIGHTS)


def view_areas(screen):
    return [area for area in screen.areas if area.type == 'VIEW_3D'] if screen else []


def f12_view(context, enabled):
    """Switch a window to Studio's combined layer without changing the F12 layer set.
    Remember each 3D view separately, including its scene light and world switches.
    A saved preview may be reopened in another workspace or a new Blender process."""
    from .studio_scenery import light_layers
    from .scenery_post import viewport_input
    scene, window = context.scene, context.window
    saved = scene.get(F12_VIEW)
    if not enabled:
        if saved is None:
            return False
        screen = bpy.data.screens.get(saved.get('pantalla', '')) or context.screen
        owner = next((w for w in context.window_manager.windows if w.screen == screen and w.scene == scene), window)
        layer = scene.view_layers.get(saved.get('capa', ''))
        if owner and layer is not None:
            owner.view_layer = layer
        views = saved.get('vistas')
        for index, area in enumerate(view_areas(screen)):
            shading = area.spaces.active.shading
            if views is None:   # 0.16.3, one setting for all areas
                state = {'type': saved.get('sombreado'), 'use_compositor': saved.get('compositor')}
            else:
                state = views.get(str(index), {})
            for key in VIEW_PROPS:
                if key in state:
                    try:
                        setattr(shading, key, state[key])
                    except (TypeError, ValueError):
                        pass   # the render engine or its available modes changed
        del scene[F12_VIEW]
        return True
    if saved is not None:
        return True
    areas = view_areas(context.screen)
    if not window or not areas or scene.render.engine != 'BLENDER_EEVEE':
        return False
    viewport_input(scene)
    target = next((v for v in scene.view_layers if v.get(PREVIEW)), None) or light_layers(scene)[0] or scene.view_layers[0]
    scene[F12_VIEW] = {
        'capa': window.view_layer.name, 'pantalla': context.screen.name,
        'vistas': {str(i): {key: getattr(area.spaces.active.shading, key) for key in VIEW_PROPS}
                   for i, area in enumerate(areas)},
    }
    try:
        window.view_layer = target
        target.update()
        for area in areas:
            shading = area.spaces.active.shading
            for key in VIEW_LIGHTS:
                setattr(shading, key, True)
            shading.type = 'RENDERED'
            shading.use_compositor = 'ALWAYS'
    except Exception:
        f12_view(context, False)
        raise
    return True


def bind_distance(copy, source, anchor):
    """Keep the native light for external materials calibrated while a take plays.

    External shaders cannot evaluate the Studio attenuation per fragment. Use an
    animated torso bone, or the centre of the representative mesh, as a reference.
    All driver expressions are Blender's simple expressions and work with autoexec off.
    """
    from .studio_scenery import drive
    obj, centre = anchor
    rig = obj.find_armature()
    bone = None
    if rig:
        bone = next((name for name in ('cf_j_spine02', 'cf_j_spine01', 'Spine', 'cf_j_hips', 'Hips')
                     if name in rig.pose.bones), None)
    target = rig if bone else obj
    delta = (0, 0, 0) if bone else centre - obj.matrix_world.translation
    copy['kk_distancia'] = (centre - source.matrix_world.translation).length
    distance = drive(copy, '["kk_distancia"]', -1, '0', []).driver
    terms = []
    for i, axis in enumerate('XYZ'):
        for name, reference in (('s', source), ('t', target)):
            var = distance.variables.new()
            var.type = 'TRANSFORMS'
            var.name = name + axis.lower()
            t = var.targets[0]
            t.id = reference
            if name == 't' and bone:
                t.bone_target = bone
            t.transform_type = 'LOC_' + axis
            t.transform_space = 'WORLD_SPACE'
        terms.append(f'(s{axis.lower()}-t{axis.lower()}-({delta[i]:.8g}))**2')
    distance.expression = 'sqrt(' + '+'.join(terms) + ')'
    # At the cutoff the individual surface points still inside the cone should
    # fade out natively. Bound the calibration distance to avoid a singular gain.
    copy['kk_distancia2_relativa'] = 1.0
    drive(copy, '["kk_distancia2_relativa"]', -1,
          'min(.95,max(.001,d/max(.001,r)))**2',
          [('d', 'OBJECT', copy, '["kk_distancia"]'), ('r', 'LIGHT', source.data, 'cutoff_distance')])
    drive(copy.data, 'energy', -1,
          'e*q*(r*r/(b*b)+25)*min(1,(1-q+.00048828125)/.36)/((1+25*max(0,q-.00048828125))*(1-q*q)**2)',
          [('e', 'LIGHT', source.data, 'energy'), ('q', 'OBJECT', copy, '["kk_distancia2_relativa"]'),
           ('r', 'LIGHT', source.data, 'cutoff_distance'), ('b', 'LIGHT', source.data, '["kk_d0"]')])


def exclude_external(source, collection, receivers, masked=False):
    """A masked character neither receives nor blocks light. One lit by a
    calibrated copy still casts onto the map. Keep user-added links intact."""
    for prop, targets in (('receiver_collection', receivers),
                          ('blocker_collection', receivers if masked else [])):
        links = getattr(source.light_linking, prop)
        if links is None:
            if not targets:
                continue
            links = bpy.data.collections.new('Scenery only · ' + source.name)
            setattr(source.light_linking, prop, links)
            for helper in collection.objects:
                if helper.get(AUX) != source.name:
                    continue
                if ((prop == 'receiver_collection' and helper.get('kk_relleno'))
                        or (prop == 'blocker_collection' and helper.data.use_shadow)):
                    setattr(helper.light_linking, prop, links)
        key = 'kk_exclusiones_externas'
        owned = set(links.get(key, {}).values())
        for child in list(links.children):
            if child in owned and child not in targets:
                links.children.unlink(child)
        present = set(links.children)
        for child in targets:
            if child not in present:
                links.children.link(child)
                owned.add(child)
        for child, entry in zip(links.children, links.collection_children):
            if child in owned:
                entry.light_linking.link_state = 'EXCLUDE'
        links[key] = {str(i): c for i, c in enumerate(targets) if c in owned}
