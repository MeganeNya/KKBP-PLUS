"""Runs inside a separate Blender started by add_character.py.

Arguments after "--": mode (import | reuse), the character's KKBP export folder,
a JSON file with the panel settings, the .blend to save and the JSON result file.

import: runs KKBP's own import on the export, like KKBP's bulk import does.
reuse:  Blender was opened on a .blend that already has the character.

Either way the character's view-layer state (excluded collections, hidden objects)
is written onto the collections and objects themselves, because Append keeps
custom properties but not view-layer state. Then the file is saved for Append.
"""
import json
import sys
import traceback
from pathlib import Path

import bpy

CAPA = 'kkbp_capa'          # collection: [exclude, hide_viewport] in the view layer
OCULTO = 'kkbp_oculto'      # object: hidden (eye icon) in the view layer
IMPORT_DIR = 'kkbp_import_dir'
ONLY_CLOTHES = 'kkbp_only_clothes'  # as in game_colours.py
OPTIONS = 'kkbp_import_options'   # scene of the saved .blend: the options it was imported with


def character_rigs(scene):
    """(top collection, rig) for every KKBP character directly under the scene."""
    found = []
    for collection in scene.collection.children:
        for obj in collection.all_objects:
            if obj.type == 'ARMATURE' and (obj.get('rig') or (obj.get('armature') and not obj.name.startswith('Metarig'))):
                found.append((collection, obj))
                break
    return found


def mark_view_layer(scene, top):
    view_layer = scene.view_layers[0]

    def walk(layer_collection):
        for child in layer_collection.children:
            child.collection[CAPA] = [int(child.exclude), int(child.hide_viewport)]
            walk(child)

    def find(layer_collection):
        if layer_collection.collection == top:
            return layer_collection
        for child in layer_collection.children:
            hit = find(child)
            if hit:
                return hit
        return None

    top_layer = find(view_layer.layer_collection)
    if top_layer is not None:
        top[CAPA] = [0, int(top_layer.hide_viewport)]
        walk(top_layer)
    for obj in top.all_objects:
        if OCULTO in obj:
            del obj[OCULTO]
        try:
            if obj.hide_get(view_layer=view_layer):
                obj[OCULTO] = 1
        except RuntimeError:
            pass  # the object sits in an excluded collection


def main():
    mode, folder, settings_path, output, result_path = sys.argv[sys.argv.index('--') + 1:][:5]
    result = {'ok': False}
    try:
        # This Blender only exists for this import: never let it write the user's preferences.
        bpy.context.preferences.use_preferences_save = False
        # A failed import can leave a dirty model and an invisible Save dialog in this worker.
        bpy.context.preferences.view.use_save_prompt = False
        bpy.context.preferences.filepaths.temporary_directory = str(Path(result_path).parent)
        scene = bpy.context.scene
        folder = str(Path(folder)) + '/'
        wanted = json.loads(Path(settings_path).read_text(encoding='utf-8'))
        if mode == 'import':
            # bpy.ops also creates proxies for unregistered operators.
            try:
                bpy.ops.mmd_tools.import_model.get_rna_type()
            except KeyError:
                raise RuntimeError('MMD Tools is missing in the importing Blender. Enable it to read the PMX.')
            kkbp = scene.kkbp
            if wanted.pop(ONLY_CLOTHES, False):     # an outfit for the library: nobody will see its face
                scene[ONLY_CLOTHES] = True
                wanted['face_control'] = False
            for key, value in wanted.items():
                try:
                    setattr(kkbp, key, value)
                except Exception as error:
                    print(f'Setting {key} not applied: {error}')
            kkbp.import_dir = folder
            if hasattr(kkbp, 'cycles_style'):
                kkbp.cycles_style = 'OFF'   # the scene that receives the character applies it, with its own camera
            outcome = bpy.ops.kkbp.kkbpimport('EXEC_DEFAULT')
            if 'FINISHED' not in outcome:
                raise RuntimeError('KKBP cancelled the import (see the log).')
            scene[OPTIONS] = json.dumps(wanted)
        note = scene.get('kkbp_import_note', '')
        if mode == 'reuse':
            used = json.loads(scene.get(OPTIONS) or '{}')
            # a missing face control is added when the character arrives
            other = [key for key, value in wanted.items() if used.get(key, value) != value and (key, value) != ('face_control', True)]
            if other:
                note = f'{note} It keeps the options of its first import; turn on Import again to use the ones of the panel.'.strip()
        rigs = character_rigs(scene)
        if not rigs:
            raise RuntimeError('There is no KKBP character in the file.')
        chosen = next((pair for pair in rigs if pair[1].get(IMPORT_DIR) == folder), None)
        if chosen is None and mode == 'import':
            name = scene.kkbp.character_name
            chosen = next((pair for pair in rigs if pair[1].get('name') == name), None)
        top, rig = chosen or rigs[0]
        rig[IMPORT_DIR] = folder
        mark_view_layer(scene, top)
        bpy.ops.wm.save_as_mainfile(filepath=output)
        result.update(ok=True, collection=top.name, rig=rig.name, character=rig.get('name', top.name),
                      others=len(rigs) - 1, note=note)
    except Exception as error:
        result.update(error=str(error), traceback=traceback.format_exc())
        traceback.print_exc()
    finally:
        Path(result_path).write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
        bpy.ops.wm.quit_blender()


main()
