"""Draws the faces of a character, in a Blender of its own: face_presets.py starts it.

blender -b --factory-startup -P face_pictures_worker.py -- JOB.json
"""
import json
from math import pi
import os
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Vector

SIZE = 192
job = json.loads(Path(sys.argv[sys.argv.index('--') + 1]).read_text(encoding='utf-8'))
for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj)
with bpy.data.libraries.load(job['character']) as (there, here):
    here.objects = [name for name in there.objects if name == job['rig'] or name in job['meshes']]
scene = bpy.context.scene
for obj in here.objects:
    scene.collection.objects.link(obj)
    obj.hide_render = obj.type != 'MESH'
rig = bpy.data.objects[job['rig']]
face = rig.pose.bones[job['bone']]
for name in job['board']:
    rig.pose.bones[name].location = (0, 0, 0)
keys = {obj.data.shape_keys for obj in here.objects if obj.type == 'MESH' and obj.data.shape_keys}

# The control is in front of the eyes, at 1.6 times the size of the head, and is 0.3 times as long.
bpy.context.view_layer.update()
size = face.bone.length / 0.3
eyes = face.bone.head_local + Vector((0, 1.6 * size, 0))
moved = rig.matrix_world @ face.matrix @ face.bone.matrix_local.inverted()      # the head may be turned by the pose


def aim(data, place, turn):
    obj = bpy.data.objects.new(data.name, data)
    obj.matrix_world = moved @ Matrix.Translation(place) @ Matrix.Rotation(turn, 4, 'X')
    scene.collection.objects.link(obj)
    return obj


scene.camera = aim(bpy.data.cameras.new('camera'), eyes + Vector((0, -8 * size, -0.1 * size)), pi / 2)
scene.camera.data.type = 'ORTHO'
scene.camera.data.ortho_scale = 1.25 * size
scene.camera.data.clip_start = 0.01
sun = bpy.data.lights.new('sun', 'SUN')
sun.energy = pi
aim(sun, eyes, pi / 3)
render = scene.render
render.engine = 'BLENDER_EEVEE'
scene.eevee.taa_render_samples = 8
scene.view_settings.view_transform = 'Standard'
render.use_persistent_data = render.film_transparent = True
render.resolution_x = render.resolution_y = SIZE
render.resolution_percentage = 100
render.image_settings.file_format = 'PNG'
render.image_settings.color_mode = 'RGBA'

for picture, values in job['faces']:
    for name, rest in job['rest'].items():
        face[name] = values.get(name, rest)
    rig.update_tag()
    for key in keys:
        key.update_tag()
    render.filepath = picture + '.new.png'
    bpy.ops.render.render(write_still=True)
    os.replace(render.filepath, picture)            # nobody sees it half written
    print('\nKKBP face', Path(picture).stem, flush=True)
