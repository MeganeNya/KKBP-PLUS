"""Optional path-traced PBR look. The default Original import never changes Cycles devices."""
import math

import bpy

from . import escenario_luz as luz
from .escenario import PROP, LIGHTS_ONLY, OWN_LIGHT, arrange, light_collections, sync_light_layers
from .escenario_atenuacion import unity_radial, value
from .escenario_xukmi import Graph

DEVICE = 'kk_dispositivo_render'
AMBIENT_REACH = .4


def choose_device(context, scene):
    """Prefer an actual OptiX device. A build flag or CPU entry alone is not a GPU."""
    addon = context.preferences.addons.get('cycles')
    if addon is None:
        raise RuntimeError('Enable Cycles in Blender to use the RTX mode')
    prefs = addon.preferences
    previous = prefs.compute_device_type
    backends = {entry[0] for entry in prefs.get_device_types(context)}
    for backend in ('OPTIX', 'CUDA'):
        if backend not in backends:
            continue
        changed = []
        try:
            cards = [d for d in prefs.get_devices_for_type(backend) if d.type == backend]
            if not cards:
                continue
            # Respect an existing selection. If no device has been chosen, prefer RTX.
            active = [d for d in cards if d.use]
            if not active:
                card = next((d for d in cards if 'RTX' in d.name.upper()), cards[0])
                card.use = True
                changed.append(card)
                active = [card]
            prefs.compute_device_type = backend
            if not prefs.has_active_device():
                raise RuntimeError('No active device was found')
            scene.cycles.device = 'GPU'
            names = ', '.join(d.name for d in active)
            label = 'OptiX' if backend == 'OPTIX' else 'CUDA'
            scene[DEVICE] = f'{label} · {names}'
            return backend
        except (AttributeError, RuntimeError, ValueError, TypeError) as exc:
            print('KKBridge:', backend, exc)
            prefs.compute_device_type = previous
            for card in changed:
                card.use = False
    scene.cycles.device = 'CPU'
    reason = 'this build does not include OptiX' if 'OPTIX' not in backends else 'no NVIDIA GPU available'
    scene[DEVICE] = f'CPU · {reason}'
    return 'CPU'


def lighting(obj):
    """Cycles ignores EEVEE's distance cutoff. Override its inverse square term
    with the sampled Studio falloff on *every* ray, including GI and reflections.
    A real spot retains its editable cone. The native edge matches the measured
    half-light radius and the area of the source gives natural penumbrae.
    """
    data = obj.data
    fraction = data.get('kk_cuota', 1.0)
    if data.type == 'SUN':
        if data.angle > 0:
            data.angle = math.radians(.55)
        if fraction == 1.0:
            return
    elif data.shadow_soft_size:
        data.shadow_soft_size = min(.075, data.cutoff_distance * .006)
    data.use_nodes = True
    tree = data.node_tree
    tree.nodes.clear()
    g = Graph(tree)
    output = g.n.new('ShaderNodeOutputLight')
    emitter = g.n.new('ShaderNodeEmission')
    emitter.inputs['Color'].default_value = (1, 1, 1, 1)
    g._set(output.inputs['Surface'], emitter.outputs[0])
    if data.type == 'SUN':
        emitter.inputs['Strength'].default_value = fraction
    else:
        path = g.n.new('ShaderNodeLightPath')
        dist = path.outputs['Ray Length']
        reach = g.f('MAXIMUM', luz.RANGE_MIN, value(g, obj, 'cutoff_distance'))
        ratio = g.f('DIVIDE', dist, reach)
        attenuation = unity_radial(g, g.f('MULTIPLY', ratio, ratio))
        d0 = data['kk_d0']
        ref = g.f('ADD', 1.0 / (d0 * d0), g.f('DIVIDE', 25.0, g.f('MULTIPLY', reach, reach)))
        constant = g.n.new('ShaderNodeLightFalloff')
        constant.label = 'Studio range'
        g._set(constant.inputs['Strength'], g.f('MULTIPLY', attenuation, ref))
        g._set(emitter.inputs['Strength'], g.f('MULTIPLY', constant.outputs['Constant'], fraction))
    arrange(tree)


def setup(context, data, camera, root):
    from . import escenario_post
    scene = context.scene
    scene.render.engine = 'CYCLES'
    backend = choose_device(context, scene)
    cycles = scene.cycles
    cycles.samples = 256 if backend != 'CPU' else 96
    cycles.preview_samples = 32
    cycles.use_adaptive_sampling = True
    cycles.adaptive_threshold = .015
    cycles.use_preview_adaptive_sampling = True
    cycles.max_bounces = 10
    cycles.diffuse_bounces = 4
    cycles.glossy_bounces = 4
    cycles.transmission_bounces = 8
    # A single exported particle mesh can contain dozens of overlapping quads.
    # Cutting these transparent paths short draws black slabs behind the flames.
    quads = sum((data['mallas'][o['malla']]['vertices'] + 3) // 4
                for o in data['objetos'] if o.get('tipo') == 'Particulas')
    # Fur made of cards (pom-poms, cuffs) piles up more than 16 layers: its edge came out black.
    cycles.transparent_max_bounces = min(512, 64 + quads)
    cycles.volume_bounces = 2
    cycles.caustics_reflective = False
    cycles.caustics_refractive = False
    cycles.use_light_tree = True
    cycles.sample_clamp_indirect = 8.0
    cycles.use_denoising = True
    cycles.denoising_input_passes = 'RGB_ALBEDO_NORMAL'
    cycles.use_preview_denoising = True
    prefs = context.preferences.addons['cycles'].preferences
    cycles.preview_denoiser = ('OPTIX' if backend == 'OPTIX' and prefs.has_optixdenoiser_gpu_devices()
                                else 'AUTO')
    cycles.denoiser = 'OPENIMAGEDENOISE'
    if hasattr(cycles, 'denoising_use_gpu'):
        cycles.denoising_use_gpu = backend != 'CPU' and prefs.has_oidn_gpu_devices()

    luz.camera_settings(scene, data, camera)
    luz.reset_layers(scene)
    main = scene.view_layers[0]
    main[LIGHTS_ONLY] = 0.0
    main[luz.PASS] = 0.0
    main.use = True
    scene.world = bpy.data.worlds.new(f'RTX world · {root.name}')
    scene.world.use_nodes = True
    nodes = scene.world.node_tree.nodes
    bg = next(n for n in nodes if n.type == 'BACKGROUND')
    sh = luz.ambient_coefficients(data)
    bg.inputs['Color'].default_value = tuple(max(0, sh[i * 9]) for i in range(3)) + (1.0,)
    bg.inputs['Strength'].default_value = 1.0
    # Unity's ambient reaches inside a closed room; path tracing stops it at the walls. Only what is nearer
    # than AMBIENT_REACH shades it here.
    cycles.use_fast_gi, cycles.fast_gi_method = True, 'ADD'
    ambient = scene.world.light_settings
    ambient.distance = AMBIENT_REACH
    ambient.ao_factor = sum(c * w for c, w in zip(bg.inputs['Color'].default_value, (.2126, .7152, .0722)))
    scene[OWN_LIGHT] = 1.
    # When the map used albedo as baked fill, lift indirect daylight without
    # brightening the visible sky or reintroducing emission on receivers.
    if any(slot.material and 'kk_emision_relleno' in slot.material
           for obj in root.all_objects if obj.type == 'MESH' for slot in obj.material_slots):
        path = nodes.new('ShaderNodeLightPath')
        lift = nodes.new('ShaderNodeMath')
        lift.operation = 'MULTIPLY_ADD'
        lift.label = 'Diffuse ambient fill'
        lift.inputs[1].default_value = .45
        lift.inputs[2].default_value = 1.
        scene.world.node_tree.links.new(path.outputs['Is Diffuse Ray'], lift.inputs[0])
        scene.world.node_tree.links.new(lift.outputs[0], bg.inputs['Strength'])
        lift.location = (bg.location.x - 230, bg.location.y - 100)
        path.location = (lift.location.x - 230, lift.location.y)
    for collection, source in light_collections(root):
        for obj in collection.objects:
            if obj.type == 'LIGHT':
                lighting(obj)
    # Use the imported camera effects even when a VMD later replaces the camera.
    effects = (data.get('camara') or {}).get('efectos') or {}
    escenario_post.build_improved(scene, exposure=0.0, bloom=.055, vignette=.08,
                                  data=data, folder=root[PROP], camera_effects=effects,
                                  filter_scenery=getattr(getattr(scene, 'kkbridge_escenario', None),
                                                         'scenery_filter', 1.))
    sync_light_layers(scene)
    return scene[DEVICE]
