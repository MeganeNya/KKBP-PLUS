"""Restore independent native PMX vertex morphs removed by KKBP.

No expression fitting is used. Original vertex identities are checked against
the rest mesh. KKBP's seam weld can average the identity group, so its fallback
uses both rest coordinates and material identity, then checks that coincident
source vertices have identical morph offsets before choosing either one.
"""
from array import array
import hashlib
import importlib
import json
import math
import re
from pathlib import Path

from mathutils import Vector
from mathutils.kdtree import KDTree

PREFIX = 'KKR_'
FINGERPRINT = 'kkbridge_raw_face_fingerprint'
MANIFEST = 'kkbridge_raw_face_manifest'
_MODEL_CACHE = {}
# Largest offset difference (m) averaged on KKBP's welded face/body seam.
SEAM_LIMIT = 0.005


def code(name):
    value = 2166136261
    for byte in name.encode('utf8'):
        value = ((value ^ byte) * 16777619) & 0xffffffff
    return f'KKF{value:08X}'


def _load(path):
    stat = path.stat()
    identity = (str(path.resolve()), stat.st_size, stat.st_mtime_ns)
    if identity not in _MODEL_CACHE:
        pmx = importlib.import_module('bl_ext.blender_org.mmd_tools.core.pmx')
        model = pmx.load(str(path))
        _MODEL_CACHE.clear()
        _MODEL_CACHE[identity] = (model, pmx.VertexMorph)
    return identity, _MODEL_CACHE[identity]


def _material_name(material):
    # Blender numbers the repeated names of the PMX (three tongues: cf_m_tang, .001, .002)
    return re.sub(r'\.\d{3}$', '', str(material.get('id', material.name))) if material else ''


def _materials(obj, model):
    source = [set() for _ in model.vertices]
    first = 0
    for mat in model.materials:
        count = mat.vertex_count // 3
        for face in model.faces[first:first + count]:
            for index in face:
                source[index].add(mat.name)
        first += count
    target = [set() for _ in obj.data.vertices]
    for face in obj.data.polygons:
        mat = obj.data.materials[face.material_index] if face.material_index < len(obj.data.materials) else None
        name = _material_name(mat)
        for index in face.vertices:
            target[index].add(name)
    return source, target


def _iris_shift(obj, basis, source_co, order, tolerance):
    """{vertex: translation} of the irises KKBP brings forward (separate_coincident_irises).

    Some face mods have the iris exactly on the white of the eye. The importer moves each of those irises as one piece
    a fraction of a millimetre, in every shape key: the displacements of the expressions are still the original ones.
    Anything but one same small move for the whole iris is left for the normal check to reject.
    """
    irises = {}
    for face in obj.data.polygons:
        mat = obj.data.materials[face.material_index] if face.material_index < len(obj.data.materials) else None
        name = _material_name(mat)
        if 'cf_m_hitomi_' in name:
            irises.setdefault(name, set()).update(face.vertices)
    shifts, n = {}, len(source_co)
    for vertices in irises.values():
        moves = []
        for index in vertices:
            weight = next((g.weight for g in obj.data.vertices[index].groups if g.group == order.index), None)
            source = round(weight * n) if weight is not None and math.isfinite(weight) else -1
            if 0 <= source < n:
                moves.append(Vector(basis[index]) - source_co[source])
        if not moves:
            continue
        shift = sum(moves, Vector()) / len(moves)
        if tolerance < shift.length < .001 and all((move - shift).length <= tolerance for move in moves):
            shifts.update(dict.fromkeys(vertices, shift))
    return shifts


def _basis(obj):
    keys = obj.data.shape_keys
    if keys and keys.key_blocks:
        block = keys.reference_key
        return [tuple(v.co) for v in block.data]
    return [tuple(v.co) for v in obj.data.vertices]


def welded_pair(matches, mean_index, vertices, uv_set):
    """Identify two welded UV splits among coincident copies of the same material.

    KKBP averages mmd_vertex_order when welding. Only accept a unique pair
    explaining both UV islands and the saved mean. Otherwise retain all
    candidates for the normal per-morph ambiguity check.
    """
    if len(matches) <= 2 or len(uv_set) != 2 or not math.isfinite(mean_index):
        return matches
    pairs = []
    for pos, first in enumerate(matches):
        for second in matches[pos+1:]:
            if abs((first + second) / 2 - mean_index) > .01:
                continue
            source = {(round(vertices[i].uv[0], 5), round(1 - vertices[i].uv[1], 5))
                      for i in (first, second)}
            if source == uv_set:
                pairs.append([first, second])
    return pairs[0] if len(pairs) == 1 else matches


def plan(obj, rig, morphs):
    """Read and validate a complete restoration plan without mutating Blender."""
    if obj.type != 'MESH':
        return None
    source_json = rig.get('kkbridge_source_json', '')
    if not source_json:
        raise ValueError('The original PMX folder of the character is missing; prepare the character again.')
    path = Path(source_json).parent / 'model.pmx'
    if not path.is_file():
        raise ValueError('The original PMX of the character was not found: ' + str(path))
    identity, (model, vertex_morph_type) = _load(path)
    native = {}
    for morph in model.morphs:
        if not isinstance(morph, vertex_morph_type):
            continue
        try:
            transport = code(morph.name)
        except UnicodeEncodeError:
            continue
        # Include previously restored channels so an omitted all-zero channel
        # is reset on reimport rather than retaining its previous animation.
        if transport not in morphs and not (obj.data.shape_keys and obj.data.shape_keys.key_blocks.get(PREFIX + transport[3:])):
            continue
        if transport in native and native[transport][0].name != morph.name:
            raise ValueError('Collision between identifiers of original expressions.')
        # KKBP exports the same channel once per renderer (e.g. the face and
        # its discarded highlight duplicate). Their vertex ranges differ:
        # replacing one record by another would remove the visible face.
        native.setdefault(transport, []).append(morph)
    if not native:
        return {'targets': {}, 'raw_names': {}, 'created': [], 'report': {'restored': 0, 'source': str(path)}, 'deltas': {}}
    order = obj.vertex_groups.get('mmd_vertex_order')
    if not order:
        raise ValueError('The mesh ' + obj.name + ' does not keep the original PMX indices (mmd_vertex_order).')
    basis = _basis(obj)
    n = len(model.vertices)
    if not n:
        raise ValueError('The original PMX has no vertices.')
    source_co = [Vector((v.co[0], v.co[2], v.co[1])) for v in model.vertices]
    source_mats, target_mats = _materials(obj, model)
    tree = KDTree(n)
    for i, co in enumerate(source_co):
        tree.insert(co, i)
    tree.balance()
    tolerance = 3e-5
    # Tears and gag meshes are translated rigidly backwards by KKBP. This
    # changes the rest position but not the original morph displacement.
    translated_aux = bool(obj.get('tears') or obj.get('gag') or obj.name.startswith(('Tears ', 'Gag Eyes ')))
    translation = Vector()
    if translated_aux:
        differences = []
        for vertex in obj.data.vertices:
            weight = next((g.weight for g in vertex.groups if g.group == order.index), None)
            index = round(weight * n) if weight is not None and math.isfinite(weight) else -1
            if 0 <= index < n:
                differences.append(Vector(basis[vertex.index]) - source_co[index])
        if differences:
            # A constant translation is the only permitted auxiliary edit.
            translation = sum(differences, Vector()) / len(differences)
            if any((delta - translation).length > tolerance for delta in differences):
                raise ValueError('The auxiliary geometry ' + obj.name + ' does not match its original PMX.')
    iris = _iris_shift(obj, basis, source_co, order, tolerance)
    candidates = []
    welded = 0
    uv_sets = None
    fallback = 0
    max_error = 0.0
    fingerprint = hashlib.sha256(('native-pmx-geometry-v1' + repr(identity)).encode())
    for vertex in obj.data.vertices:
        co = Vector(basis[vertex.index]) - iris.get(vertex.index, translation)
        weight = next((g.weight for g in vertex.groups if g.group == order.index), None)
        index = round(weight * n) if weight is not None and math.isfinite(weight) else -1
        valid_id = (0 <= index < n and (source_co[index] - co).length <= tolerance
                    and (not target_mats[vertex.index] or source_mats[index] & target_mats[vertex.index]))
        if valid_id:
            matches = [index]
            distance = (source_co[index] - co).length
        else:
            fallback += 1
            found = [(i, distance) for _, i, distance in tree.find_range(co, tolerance)
                     if not target_mats[vertex.index] or source_mats[i] & target_mats[vertex.index]]
            if not found:
                raise ValueError('The mesh ' + obj.name + ' does not match its original PMX (vertex ' + str(vertex.index) + ').')
            distance = min(d for _, d in found)
            # Distinct nearby vertices must not be averaged. Coincident UV
            # splits remain candidates and are verified for every channel.
            matches = sorted(i for i, d in found if d <= distance + 2e-7)
            if len(matches) > 2 and weight is not None and 'uv_main' in obj.data.uv_layers:
                if uv_sets is None:
                    layer = obj.data.uv_layers['uv_main'].data
                    uv_sets = {}
                    for loop in obj.data.loops:
                        uv = layer[loop.index].uv
                        uv_sets.setdefault(loop.vertex_index, set()).add((round(uv.x, 5), round(uv.y, 5)))
                pair = welded_pair(matches, weight * n, model.vertices, uv_sets.get(vertex.index, set()))
                if len(pair) == 2:
                    welded += 1
                    matches = pair
        candidates.append(matches)
        max_error = max(max_error, distance)
        fingerprint.update(repr((basis[vertex.index], matches)).encode())
    targets, names, deltas = {}, {}, {}
    relevant = 0
    seam_vertices, seam_spread = set(), 0.0
    for transport, records in native.items():
        morph = records[0]
        offsets = {}
        for record in records:
            record_offsets = {}
            for offset in record.offsets:
                converted = Vector((offset.offset[0], offset.offset[2], offset.offset[1]))
                if offset.index in record_offsets:
                    record_offsets[offset.index] += converted
                else:
                    record_offsets[offset.index] = converted
            for index, converted in record_offsets.items():
                if index in offsets and (offsets[index] - converted).length > 1e-6:
                    raise ValueError('The PMX has incompatible data for ' + morph.name + '.')
                offsets[index] = converted
        sparse = {}
        for index, matches in enumerate(candidates):
            values = [offsets.get(i, Vector()) for i in matches]
            delta = values[0]
            spread = max((value - delta).length for value in values)
            if spread > 1e-6:
                # KKBP welds the face/neck seam: one vertex stands for a face
                # vertex (moved by mouth morphs) and a coincident body vertex
                # (still). KKBP averaged their positions, so average their
                # offsets too. Only tiny seam differences are accepted.
                if spread > SEAM_LIMIT:
                    raise ValueError('The mesh ' + obj.name + ' has ambiguous vertices for ' + morph.name + '; that expression cannot be recovered exactly.')
                delta = sum(values, Vector()) / len(values)
                seam_vertices.add(index)
                seam_spread = max(seam_spread, spread)
            if delta.length_squared > 1e-20:
                sparse[index] = tuple(delta)
        target = PREFIX + transport[3:]
        exists = obj.data.shape_keys and obj.data.shape_keys.key_blocks.get(target)
        if sparse or exists:
            relevant += 1
            targets[transport] = target
            names[transport] = morph.name
            deltas[target] = sparse
    fingerprint.update(repr(sorted((transport, records[0].name, len(records)) for transport, records in native.items())).encode())
    return {'targets': targets, 'raw_names': names, 'created': [], 'deltas': deltas, 'basis': basis,
            'fingerprint': fingerprint.hexdigest(),
            'report': {'restored': relevant, 'source': str(path), 'source_channels': len(native),
                       'vertices': len(basis), 'coordinate_fallbacks': fallback, 'welded_pairs': welded, 'maximum_rest_error': max_error,
                       'auxiliary_translation': tuple(translation),
                       'seam_averaged': len(seam_vertices), 'seam_max_spread': seam_spread}}


def apply(obj, result):
    """Apply a fully validated plan; return targets, source names and report."""
    if not result or not result['targets']:
        return result
    keys = obj.data.shape_keys
    result['replaced'] = {}
    result['previous_props'] = {name: keys.get(name) if keys else None for name in (FINGERPRINT, MANIFEST)}
    if keys and keys.get(FINGERPRINT) == result['fingerprint'] and all(keys.key_blocks.get(name) for name in result['targets'].values()):
        result['report']['cached'] = True
        return result
    created = []
    try:
        if keys is None:
            obj.shape_key_add(name='Basis', from_mix=False)
            keys = obj.data.shape_keys
            created.append('Basis')
        basis = array('f', (value for co in result['basis'] for value in co))
        for name, sparse in result['deltas'].items():
            block = keys.key_blocks.get(name)
            if block is None:
                block = obj.shape_key_add(name=name, from_mix=False)
                created.append(name)
            else:
                previous = array('f', [0.0]) * (len(block.data) * 3)
                block.data.foreach_get('co', previous)
                result['replaced'][name] = previous
            coords = basis[:]
            for index, delta in sparse.items():
                for axis in range(3):
                    coords[index * 3 + axis] += delta[axis]
            block.data.foreach_set('co', coords)
            block.relative_key = keys.reference_key
            block.slider_min = -10.0
            block.slider_max = 10.0
            block.value = 0.0
        keys[FINGERPRINT] = result['fingerprint']
        keys[MANIFEST] = json.dumps(result['raw_names'], ensure_ascii=False)
        result['created'] = created
        result['report']['cached'] = False
        return result
    except Exception:
        result['created'] = created
        rollback(obj, result)
        raise


def prepare(obj, rig, morphs):
    return apply(obj, plan(obj, rig, morphs))


def rollback(obj, result):
    """Undo restoration after a later actor/import fails (animation is external)."""
    if not result:
        return
    keys = obj.data.shape_keys
    if keys:
        for name, coordinates in result.get('replaced', {}).items():
            block = keys.key_blocks.get(name)
            if block:
                block.data.foreach_set('co', coordinates)
    for name in reversed(result.get('created', [])):
        keys = obj.data.shape_keys
        block = keys.key_blocks.get(name) if keys else None
        if block:
            obj.shape_key_remove(block)
    keys = obj.data.shape_keys
    if keys:
        for name, value in result.get('previous_props', {}).items():
            if value is None:
                if name in keys:
                    del keys[name]
            else:
                keys[name] = value
