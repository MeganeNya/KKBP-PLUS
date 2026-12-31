"""Timeline's animation of the scenario (the "animacion" part of escena.json, Studio Motion 1.5.0+).

The exporter samples Timeline at 30 FPS from its 0 and keeps only what changes: object placement and
visibility, Material Editor colours and values, lights, the camera and the vertex states of deformed
skinned items. Here each becomes keyframes, on the same frames as KKBridge's camera.vmd and
_timeline.vmd (frame 0 = Timeline's 0, converted to the scene's frame rate).

Materials: the builder leaves a node named "kk:<property>" for each animated property it uses
(MaterialBuilder.color_node / value_node); its value is keyed here.
"""
import math

import bpy
import numpy as np

from .studio_scenery import C3, UNITY_FORWARD, UNITY_UP, linear_color, look_matrix, srgb_to_linear, unity_world, light_values

LAYER = 'Timeline'


def animated_properties(data):
    """{material index: property names} for MaterialBuilder (colours also as "<name>.a")."""
    anim = data.get('animacion') or {}
    out = {}
    for entry in anim.get('materiales', []):
        names = set(entry.get('valores', {}))
        for name in entry.get('colores', {}):
            names |= {name, name + '.a'}
        out[entry['material']] = sorted(names)
    return out


class Keys:
    """One layered action per datablock, written straight into its F-curves."""

    def __init__(self, frames):
        self.frames = np.asarray(frames, np.float32)
        self.bags = {}

    def bag(self, idblock, id_type):
        key = idblock.as_pointer()
        if key not in self.bags:
            data = idblock.animation_data_create()
            action = bpy.data.actions.new(f'Timeline · {idblock.name}')
            data.action = action
            slot = action.slots.new(id_type=id_type, name=idblock.name)
            data.action_slot = slot
            strip = action.layers.new(LAYER).strips.new(type='KEYFRAME')
            self.bags[key] = strip.channelbags.new(slot)
        return self.bags[key]

    def curve(self, idblock, id_type, path, index, values, constant=False):
        values = np.asarray(values, np.float32)
        # drop keys inside flat stretches: linear and constant curves look the same without them
        keep = np.ones(len(values), bool)
        if len(values) > 2:
            flat = (np.abs(values[1:-1] - values[:-2]) < 1e-6) & (np.abs(values[1:-1] - values[2:]) < 1e-6)
            keep[1:-1] = ~flat
        frames, values = self.frames[keep], values[keep]
        fc = self.bag(idblock, id_type).fcurves.new(path, index=index)
        fc.keyframe_points.add(len(values))
        fc.keyframe_points.foreach_set('co', np.column_stack((frames, values)).ravel())
        mode = 'CONSTANT' if constant else 'LINEAR'
        for key in fc.keyframe_points:
            key.interpolation = mode
        fc.update()


def matrices(flat, count):
    values = np.asarray(flat, np.float64).reshape(count, 16)
    return [unity_world(list(v)) for v in values]


def key_placement(keys, obj, worlds):
    """Location, rotation (Euler kept continuous) and scale of every frame."""
    loc, rot, scale = [], [], []
    previous = None
    for m in worlds:
        t, q, s = m.decompose()
        e = q.to_euler('XYZ', previous) if previous is not None else q.to_euler('XYZ')
        previous = e
        loc.append(t); rot.append(e); scale.append(s)
    obj.rotation_mode = 'XYZ'
    for path, series in (('location', loc), ('rotation_euler', rot), ('scale', scale)):
        array = np.array([list(v) for v in series], np.float32)
        for i in range(3):
            keys.curve(obj, 'OBJECT', path, i, array[:, i])


def key_hidden(keys, idblock, id_type, visible):
    hidden = 1.0 - np.asarray(visible, np.float32)
    keys.curve(idblock, id_type, 'hide_render', 0, hidden, constant=True)
    keys.curve(idblock, id_type, 'hide_viewport', 0, hidden, constant=True)


def key_deformation(keys, obj, info, raw):
    """Each vertex state is a shape key; the frame that shows it has it at 1 (linear crossfade between)."""
    mesh = obj.data
    n = info['vertices']
    if len(mesh.vertices) != n:
        return False
    if mesh.shape_keys is None:
        obj.shape_key_add(name='Exported', from_mix=False)
    shown = np.asarray(info['fotogramas'], np.int32)
    for s, offset in enumerate(info['estados']):
        positions = np.frombuffer(raw, np.float32, n * 3, offset).reshape(n, 3) @ C3.T
        block = obj.shape_key_add(name=f'Timeline {s:03d}', from_mix=False)
        block.data.foreach_set('co', positions.ravel())
        block.slider_max = 1.0
        keys.curve(mesh.shape_keys, 'KEY', f'key_blocks["{block.name}"].value', 0, (shown == s).astype(np.float32))
    return True


def key_light(keys, obj, base, track, count, linear):
    light = obj.data
    if 'mundo' in track:
        worlds = []
        for m in matrices(track['mundo'], count):
            forward = (m.to_3x3() @ UNITY_FORWARD).normalized()
            up = (m.to_3x3() @ UNITY_UP).normalized()
            worlds.append(look_matrix(m.to_translation(), forward, up))
        key_placement(keys, obj, worlds)
    if any(k in track for k in ('color', 'intensidad', 'alcance', 'angulo')):
        colors, energies, spots, blends, ranges = [], [], [], [], []
        for f in range(count):
            info = dict(base)
            if 'color' in track:
                info['color'] = track['color'][f * 4:f * 4 + 4]
            for field in ('intensidad', 'alcance', 'angulo'):
                if field in track:
                    info[field] = track[field][f]
            values = light_values(light.type, info, linear, distance=light.get('kk_d0'))
            colors.append(values['color'])
            energies.append(values['energy'])
            spots.append(values.get('spot_size', 0.0))
            blends.append(values.get('spot_blend', 0.0))
            ranges.append(values.get('cutoff', 0.0))
        colors = np.array(colors, np.float32)
        for i in range(3):
            keys.curve(light, 'LIGHT', 'color', i, colors[:, i])
        keys.curve(light, 'LIGHT', 'energy', 0, energies)
        if light.type == 'SPOT' and 'angulo' in track:
            keys.curve(light, 'LIGHT', 'spot_size', 0, spots)
            keys.curve(light, 'LIGHT', 'spot_blend', 0, blends)
        if light.type in ('POINT', 'SPOT') and 'alcance' in track:
            keys.curve(light, 'LIGHT', 'cutoff_distance', 0, ranges)
    if 'activa' in track:
        key_hidden(keys, obj, 'OBJECT', track['activa'])


def key_camera(keys, camera, track, count):
    if 'mundo' in track:
        worlds = []
        for m in matrices(track['mundo'], count):
            forward = (m.to_3x3() @ UNITY_FORWARD).normalized()
            up = (m.to_3x3() @ UNITY_UP).normalized()
            worlds.append(look_matrix(m.to_translation(), forward, up))
        key_placement(keys, camera, worlds)
    if 'fov' in track:
        camera.data.sensor_fit = 'VERTICAL'
        keys.curve(camera.data, 'CAMERA', 'lens', 0,
                   [camera.data.sensor_height / (2 * math.tan(math.radians(v) / 2)) for v in track['fov']])


def key_material(keys, material, entry):
    """Keys the "kk:<property>" nodes the builder left; returns the properties it found no node for."""
    tree = material.node_tree
    missing = []
    for name, flat in entry.get('colores', {}).items():
        values = np.asarray(flat, np.float32).reshape(-1, 4)
        node = tree.nodes.get('kk:' + name)
        alpha = tree.nodes.get('kk:' + name + '.a')
        if node is None and alpha is None:
            missing.append(name)
            continue
        if node is not None:
            factor = node.get('kk_factor', 1.0)
            linear = np.array([linear_color(list(v), alpha=False) for v in values], np.float32) * factor
            for i in range(3):
                keys.curve(tree, 'NODETREE', f'nodes["{node.name}"].outputs[0].default_value', i, linear[:, i])
        if alpha is not None:
            keys.curve(tree, 'NODETREE', f'nodes["{alpha.name}"].outputs[0].default_value', 0,
                       values[:, 3] * alpha.get('kk_factor', 1.0))
    for name, flat in entry.get('valores', {}).items():
        node = tree.nodes.get('kk:' + name)
        if node is None:
            missing.append(name)
            continue
        keys.curve(tree, 'NODETREE', f'nodes["{node.name}"].outputs[0].default_value', 0,
                   np.asarray(flat, np.float32) * node.get('kk_factor', 1.0))
    return missing


def apply(scene, data, raw, objects, helpers, lights, camera, materials, passes=None):
    """objects/lights: {export index: Blender object}; helpers: objects drawn by other materials (veils,
    projectors), which only take their placement; materials: [(material index, Blender material)];
    passes: {export index: overlay objects of its later material passes}, which follow their object through
    their parent and take its visibility here.
    Returns a short summary for the scenario collection, or '' when there is nothing animated."""
    anim = data.get('animacion')
    if not anim:
        return ''
    count = anim['fotogramas']
    # All VMD and Studio camera actions use Timeline's 30 Hz, even when the
    # scenario is imported first into a new 24 Hz file.
    scene.render.fps = 30
    scene.render.fps_base = 1.0
    scene.frame_start = min(0, scene.frame_start)
    rate = scene.render.fps / scene.render.fps_base
    keys = Keys([f * rate / anim['fps'] for f in range(count)])
    animated, deformed, notes = 0, 0, []
    for entry in anim.get('objetos', []):
        obj = objects.get(entry['objeto'])
        if obj is None:
            continue
        animated += 1
        if 'mundo' in entry:
            key_placement(keys, obj, matrices(entry['mundo'], count))
        if 'visible' in entry:
            if obj in helpers:   # drawn by other materials: they read obj["kk_visible"] through a driver
                keys.curve(obj, 'OBJECT', '["kk_visible"]', 0, np.asarray(entry['visible'], np.float32), constant=True)
            else:
                key_hidden(keys, obj, 'OBJECT', entry['visible'])
                for overlay in (passes or {}).get(entry['objeto'], ()):
                    key_hidden(keys, overlay, 'OBJECT', entry['visible'])
        if 'deformacion' in entry and key_deformation(keys, obj, entry['deformacion'], raw):
            deformed += 1
    linear = data.get('luces_intensidad_lineal', False)
    for entry in anim.get('luces', []):
        obj = lights.get(entry['luz'])
        if obj is not None:
            key_light(keys, obj, data['luces'][entry['luz']], entry, count, linear)
    if camera is not None and anim.get('camara'):
        key_camera(keys, camera, anim['camara'], count)
    by_index = {}
    for index, material in materials:
        by_index.setdefault(index, []).append(material)
    missing = set()
    for entry in anim.get('materiales', []):
        for material in by_index.get(entry['material'], []):
            missing |= {f"{material.name}: {name}" for name in key_material(keys, material, entry)}
    if missing:
        notes.append('animated properties without equivalent: ' + ', '.join(sorted(missing)[:8])
                     + (' …' if len(missing) > 8 else ''))
    last = keys.frames[-1] if len(keys.frames) else 0
    scene.frame_end = max(scene.frame_end, int(math.ceil(last)))
    summary = (f"Timeline: {anim['duracion']:.1f} s, {animated} animated objects"
               + (f" ({deformed} with deformation)" if deformed else '')
               + (f", {len(anim.get('materiales', []))} materials" if anim.get('materiales') else '')
               + (", camera" if anim.get('camara') else ''))
    return summary + ('. ' + '; '.join(notes) if notes else '')
