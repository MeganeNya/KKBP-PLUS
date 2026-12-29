"""The camera.vmd of KKBridge, imported with MMD Tools."""
import importlib
import math
from pathlib import Path
import struct

import bpy


def mmd_importer(context):
    for name in context.preferences.addons.keys():
        if name == 'mmd_tools' or name.endswith('.mmd_tools'):
            return importlib.import_module(name + '.core.vmd.importer').VMDImporter
    raise ValueError('Enable MMD Tools before importing the camera.')


def curves(action):
    try:
        return list(action.fcurves)
    except AttributeError:      # layered actions, from Blender 5
        return [curve for layer in action.layers for strip in layer.strips for bag in getattr(strip, 'channelbags', []) for curve in bag.fcurves]


def info(path):
    """{keys, first_frame, last_frame} of a camera VMD. ValueError if it is not one, or it is broken."""
    raw = Path(path).read_bytes()
    if not raw.startswith(b'Vocaloid Motion Data 0002'):
        raise ValueError('A valid VMD 0002 is needed.')
    frames = set()
    try:
        at = 50
        for stride in (111, 23):                        # bones and faces, which a camera file does not have
            at += 4 + struct.unpack_from('<I', raw, at)[0] * stride
        count = struct.unpack_from('<I', raw, at)[0]
        for number in range(count):
            frame, *numbers, angle, flat = struct.unpack_from('<I7f24xIB', raw, at + 4 + number * 61)
            if frame > 1000000 or not all(map(math.isfinite, numbers)) or not 1 <= angle <= 179 or flat > 1:
                raise ValueError('The camera has invalid frames or values.')
            frames.add(frame)
    except struct.error:
        raise ValueError('The VMD is incomplete.') from None
    if not count:
        raise ValueError('The VMD has no camera keys; choose a camera.vmd.')
    if len(frames) != count:
        raise ValueError('The camera has duplicated frames.')
    return {'keys': count, 'first_frame': min(frames), 'last_frame': max(frames)}


def import_camera(context, path):
    """(the new camera, already the scene's, and what to say)."""
    path = Path(bpy.path.abspath(path))
    found = info(path)
    importer = mmd_importer(context)
    scene = context.scene
    now = scene.frame_current
    camera = bpy.data.objects.new('KKBridge - Camera ' + path.stem, bpy.data.cameras.new('KKBridge - ' + path.stem))
    scene.collection.objects.link(camera)
    try:
        scene.frame_set(0)                              # MMD Tools adds the current frame
        importer(filepath=str(path), scale=0.08, frame_margin=0, use_nla=False, detect_camera_changes=True).assign(
            camera, action_name='KKBridge - ' + path.stem)
        root = camera.parent
        if root is None:
            raise RuntimeError('MMD Tools did not create the camera animation.')
    except Exception:
        for obj in (camera.parent, camera):
            if obj is not None:
                bpy.data.objects.remove(obj, do_unlink=True)
        scene.frame_set(now)
        raise
    # KKBridge writes the roll with the sign of Unity, which is the opposite.
    for curve in curves(root.animation_data.action) if root.animation_data and root.animation_data.action else ():
        if curve.data_path == 'rotation_euler' and curve.array_index == 1:
            for key in curve.keyframe_points:
                for point in (key.co, key.handle_left, key.handle_right):
                    point.y *= -1
            curve.update()
    for obj in (camera, root):
        obj['kkbridge_camera_source'] = str(path)
    root.name = 'KKBridge - Camera motion ' + path.stem
    render = scene.render
    render.fps, render.fps_base = 30, 1.0
    render.resolution_x, render.resolution_y, render.pixel_aspect_x, render.pixel_aspect_y = 1920, 1080, 1, 1     # CharaStudio's
    scene.frame_start, scene.frame_end = min(scene.frame_start, found['first_frame']), max(scene.frame_end, found['last_frame'])
    scene.camera = camera
    scene.frame_set(now)
    context.view_layer.update()
    return camera, f"Camera imported: {found['keys']} key{'s' * (found['keys'] != 1)}{' (still camera)' * (found['keys'] == 1)}."
