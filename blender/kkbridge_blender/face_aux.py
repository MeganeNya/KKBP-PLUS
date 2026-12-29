"""Recover missing facial auxiliary meshes on an already prepared KKBridge rig.

Older preparation excluded some rigged tongues from its source mesh list.
Ownership is established from the saved original-object manifest, armature
modifiers and a known original body ancestor; character-name similarity alone
never establishes ownership.
"""
import json
import re

import bpy

SOURCE = 'kkbridge_face_aux_source'
OWNER = 'kkbridge_face_aux_owner'
_IGNORED_GROUPS = {'mmd_edge_scale', 'mmd_vertex_order', 'Body without Tears', 'Body without Gag eyes'}


def _armatures(obj):
    return {modifier.object for modifier in obj.modifiers
            if modifier.type == 'ARMATURE' and modifier.object is not None}


def _role(obj):
    # KKBP separation copies custom properties from Body; an actual tongue
    # or tear mesh may consequently retain body=True. Explicit auxiliary
    # roles take precedence over that inherited flag.
    if obj.type != 'MESH' or obj.get('outfit') or obj.get('hair') or obj.get('alt'):
        return None
    if obj.get('tongue') or obj.name.startswith(('Tongue (rigged) ', 'Rigged tongue ')):
        return 'tongue'
    if obj.get('tears') or obj.name.startswith('Tears '):
        return 'tears'
    if obj.get('gag') or obj.get('gag_eye') or obj.name.startswith('Gag Eyes '):
        return 'gag'
    return None


def _ancestor_is(obj, bodies):
    parent = obj.parent
    visited = set()
    while parent is not None and parent not in visited:
        if parent in bodies:
            return True
        visited.add(parent)
        parent = parent.parent
    return False


def _derived_name(name, source):
    return name == source or bool(re.fullmatch(re.escape(source) + r'\.\d{3,}', name))


def _clone(source):
    """Separate seam for neutral failure-injection tests."""
    obj = source.copy()
    try:
        obj.data = source.data.copy()
        return obj
    except Exception:
        bpy.data.objects.remove(obj, do_unlink=True)
        raise


def _set_hidden(obj, hidden):
    # KKBP may exclude the original auxiliary collection from the view layer;
    # excluded originals are already invisible and have no per-layer base.
    if obj.name in bpy.context.view_layer.objects:
        obj.hide_set(hidden)


def plan(rig, aliases=None, scene=None):
    """Validate all actor ownership and bone remaps without any scene edits."""
    scene = scene or bpy.context.scene
    aliases = aliases or {}
    raw = rig.get('kkbridge_original_visibility')
    if not raw:
        return []
    try:
        manifest = json.loads(raw)
    except (TypeError, ValueError) as error:
        raise ValueError('The record of original objects of the character is not valid.') from error
    originals = [scene.objects.get(name) for name in manifest]
    source_rigs = [obj for obj in originals if obj and obj.type == 'ARMATURE' and obj != rig]
    if len(source_rigs) != 1:
        # The user may have removed the old rig after successful preparation.
        # Auxiliary repair is optional then: preserve the prepared auxiliaries
        # and let exact facial import continue using the independently stored
        # PMX path. Never infer another actor's original rig from its name.
        return []
    source_rig = source_rigs[0]
    bodies = {obj for obj in originals if obj and obj.type == 'MESH' and _role(obj) is None
              and (obj.get('body') or obj.name.startswith('Body ')) and source_rig in _armatures(obj)}
    if not bodies:
        return []
    candidates = []
    for source in scene.objects:
        role = _role(source)
        if not role or source_rig not in _armatures(source):
            continue
        if source.name not in manifest and not _ancestor_is(source, bodies):
            continue
        if _armatures(source) != {source_rig}:
            raise ValueError('The face element ' + source.name + ' uses another additional skeleton.')
        existing = [obj for obj in scene.objects
                    if _role(obj) == role and rig in _armatures(obj)
                    and (obj.get(SOURCE) == source.name or _derived_name(obj.name, source.name))]
        if len(existing) > 1:
            raise ValueError('There are several face copies of the same character: ' + source.name)
        groups = {}
        if not existing:
            used_names = set()
            for group in source.vertex_groups:
                stripped = group.name.removeprefix('DEF-')
                target = aliases.get(group.name, aliases.get(stripped, stripped))
                if target in rig.data.bones:
                    groups[group.index] = target
                    used_names.add(target)
                else:
                    groups[group.index] = group.name
            missing = {group.index: groups[group.index] for group in source.vertex_groups
                       if groups[group.index] not in rig.data.bones and groups[group.index] not in _IGNORED_GROUPS}
            weighted = sorted({missing[weight.group] for vertex in source.data.vertices for weight in vertex.groups
                               if weight.group in missing and weight.weight > .01})
            if weighted:
                raise ValueError('Bone equivalences are missing for ' + source.name + ': ' + ', '.join(weighted[:5]))
        visible = manifest.get(source.name, [source.hide_get(), source.hide_render])
        candidates.append({'source': source, 'existing': existing[0] if existing else None, 'groups': groups,
                           'role': role, 'visible': [bool(visible[0]), bool(visible[1])]})
    return candidates


def ensure_auxiliaries(rig, aliases=None, scene=None):
    """Clone only missing facial auxiliaries and return a reversible receipt."""
    scene = scene or bpy.context.scene
    plans = plan(rig, aliases=aliases, scene=scene)
    receipt = {'created': [], 'visibility': [], 'marked': [], 'report': []}
    if not plans and rig.get('kkbridge_original_visibility'):
        manifest = json.loads(rig['kkbridge_original_visibility'])
        source_rigs = [scene.objects.get(name) for name in manifest
                       if scene.objects.get(name) and scene.objects[name].type == 'ARMATURE'
                       and scene.objects[name] != rig]
        if len(source_rigs) != 1:
            receipt['report'].append({'kind': 'unavailable', 'created': False,
                                      'reason': 'original_rig_removed_or_unverifiable'})
    collection = rig.users_collection[0] if rig.users_collection else scene.collection
    try:
        for item in plans:
            source = item['source']
            obj = item['existing']
            if obj is None:
                obj = _clone(source)
                receipt['created'].append((obj, obj.data))
                collection.objects.link(obj)
                matrix = source.matrix_world.copy()
                obj.parent = rig
                obj.matrix_world = matrix
                obj.animation_data_clear()
                if obj.data.shape_keys:
                    obj.data.shape_keys.animation_data_clear()
                    for block in obj.data.shape_keys.key_blocks:
                        block.value = 0.0
                for modifier in list(obj.modifiers):
                    if modifier.type == 'ARMATURE':
                        modifier.object = rig
                    elif modifier.type == 'UV_WARP':
                        obj.modifiers.remove(modifier)
                # Temporary names avoid Blender adding suffixes while a
                # later group still occupies the requested destination name.
                groups = [(obj.vertex_groups[index], name) for index, name in item['groups'].items()]
                for group, _ in groups:
                    group.name = '__KKBRIDGE_AUX_GROUP_' + str(group.index)
                # Merge many-to-one aliases such as Rigify palm controls.
                destinations = {}
                for group, name in groups:
                    if name not in destinations:
                        group.name = name
                        destinations[name] = group
                        continue
                    target_group = destinations[name]
                    source_index, target_index = group.index, target_group.index
                    additions = []
                    for vertex in obj.data.vertices:
                        weights = {item.group: item.weight for item in vertex.groups}
                        weight = weights.get(source_index, 0.0)
                        if weight > 0:
                            additions.append((vertex.index, min(1.0, weight + weights.get(target_index, 0.0))))
                    for index, weight in additions:
                        target_group.add([index], weight, 'REPLACE')
                    obj.vertex_groups.remove(group)
                obj.hide_render = item['visible'][1]
                _set_hidden(obj, item['visible'][0])
                # Drivers/state in the facial companion own auxiliary
                # appearance after import. Preserve the source's initial
                # visibility until that state is applied.
                obj[SOURCE] = source.name
                obj[OWNER] = rig.name
            else:
                receipt['marked'].append((obj, {SOURCE: obj.get(SOURCE), OWNER: obj.get(OWNER)}))
                obj[SOURCE] = source.name
                obj[OWNER] = rig.name
            receipt['report'].append({'source': source.name, 'target': obj.name, 'kind': item['role'],
                                      'created': item['existing'] is None})
        # Originals are hidden only after every clone/remap succeeded.
        for item in plans:
            source = item['source']
            receipt['visibility'].append((source, source.hide_get(), source.hide_render))
            _set_hidden(source, True)
            source.hide_render = True
        return receipt
    except Exception:
        rollback(receipt)
        raise


def rollback(receipt):
    if not receipt:
        return
    for obj, hidden, render_hidden in reversed(receipt.get('visibility', [])):
        _set_hidden(obj, hidden)
        obj.hide_render = render_hidden
    for obj, props in reversed(receipt.get('marked', [])):
        for name, value in props.items():
            if value is None:
                if name in obj:
                    del obj[name]
            else:
                obj[name] = value
    for obj, mesh in reversed(receipt.get('created', [])):
        bpy.data.objects.remove(obj, do_unlink=True)
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)
