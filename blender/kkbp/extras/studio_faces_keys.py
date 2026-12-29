"""Clean face keys for KKBP characters.

KKBP builds "Eye Angry", "Mouth Smiling"... by adding up the game's partial blend shapes that
KK_BlendShapeInfo.json lists for each expression. The exporter lists every blend shape that was
on at that moment, so the eye keys also carry the mouth the character had when it was exported
(all of them smile), and the mouth keys carry the eyes that were still blending from the last
expression. Two keys used together then add things that nobody asked for.

KK_ExpressionTable.json, which KKBP Studio Poses 1.16 leaves next to the export, says what each expression of
this character moves open and shut. Without it they are guessed from the list and the names of the blend
shapes (own_rows, mouth_rows). clean_keys() takes the wrong part out of the keys a character already
has and puts the right one in, with the original offsets of its model.pmx. Whatever else a key
holds (KKBP's comic eyes also hide the real ones) stays. KKBP's import does the same.

The list also has the mouth only as open as it was during the export: with the mouth shut, which is
how CharaStudio has it unless the user opens it, "Mouth Open" and every vowel came out shut. The
game always goes through its mouths in the same order, so each one is taken from the table by its
place (mouth_rows).

The game never opens the eyes all the way: its maximum is 0.92, and its look correction takes off
another 0.17 * sqrt(0.2214) even when they look straight ahead. So the eye keys are made at that
opening, and rest_eyes() makes "Eye Default" the face at rest: it stays on, and every other eye key
starts from it instead of from the wide open eyes of the model, so one key at 1 is what the game
shows. (How the game works it out: KKBP 2026.12.21, MIT.)
"""

from array import array
import json
from pathlib import Path

import bpy

REGIONS = {'Eye': 'eye_', 'Mouth': 'kuti_', 'Eyebrow': 'mayuge'}
CLEAN = 'kkbp_caras_limpias'              # on the shape-key datablock
VERSION = 3                               # 1: the eyes all the way open; 2: as open as the game shows them;
                                          # 3: the mouths by their place in the game's list
MOUTHS = 41                               # of that list: the default one twice, then the table from its second entry
OPENING = 0.92 * (1 - 0.17 * 0.221445 ** 0.5)
DEFAULT = 'Eye Default'
REST = 'kkbp_eyes_at_rest'                # on the shape-key datablock: rest_eyes() is on
ROWS = 'kkbp_caras_filas'                 # next to it: clean_rows() as JSON, read by KKBridge to fit a take
EXTRA = 'Mouth Extra '                    # what a library face adds on top of the expressions
TABLE = 'KK_ExpressionTable.json'
_table = {}


def use_table(folder):
    """Reads the expressions of the character exported to this folder; the next ones asked for are its own."""
    global _table
    try:
        _table = json.loads((Path(bpy.path.abspath(str(folder))) / TABLE).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        _table = {}


def game_table():
    return _table


def closed_name(raw):
    return raw.replace('_op', '_cl')


def exported_row(pattern, defaults, opened=True):
    """What KKBP's import adds up for this expression, mistakes included."""
    row = {}
    for name, weight in zip(pattern['blendShapeName'], pattern['blendShapeWeight']):
        if pattern['type'] == 'Mouth' and name in defaults:
            continue
        raw = name if opened else closed_name(name)
        if not opened and raw == name:
            continue
        row[raw] = float(weight) / 100.0   # KKBP assigns each key, it does not add repeats
    return row


def game_rows(pattern):
    """(open, closed) blend shapes of an expression by the game's table; None if this head has others."""
    prefix = REGIONS[pattern['type']]
    weights = {n: float(w) for n, w in zip(pattern['blendShapeName'], pattern['blendShapeWeight']) if n.startswith(prefix)}
    best, score = None, 0.0
    for entry in game_table().get(pattern['type'], ()):
        value = sum(weights.get(raw, 0.0) for raw in entry['open'])
        if value > score + 1e-6:
            best, score = entry, value
    if best is None or score < 0.5 * sum(weights.values()):
        return None
    return {raw: 1.0 for raw in best['open']}, {raw: 1.0 for raw in best['closed']}


def mouth_rows(pattern, place):
    """Same for the mouth in that place of the game's list, however open it was during the export. A part
    of the head with other blend shapes than the table's uses its own, open and closed."""
    entry = game_table()['Mouth'][max(0, place - 1)] if game_table() else {'open': (), 'closed': ()}
    known, parts = {*entry['open'], *entry['closed']}, {}
    for name, weight in zip(pattern['blendShapeName'], pattern['blendShapeWeight']):
        if name.startswith(REGIONS['Mouth']) and weight:
            parts.setdefault(name.split('.')[0], {})[name] = float(weight)
    other = {part for part, weights in parts.items() if not known.issuperset(weights)}
    opened, closed = ({raw: 1.0 for raw in entry[state] if raw.split('.')[0] not in other} for state in ('open', 'closed'))
    for part in other:
        total = sum(parts[part].values())
        for name, weight in parts[part].items():
            for row, raw in ((opened, name.replace('_cl', '_op')), (closed, closed_name(name))):
                row[raw] = row.get(raw, 0.0) + weight / total
    return opened, closed


def own_rows(pattern):
    """Same for a head whose blend shapes are not in the game's table: only its own region, fully open."""
    prefix, parts = REGIONS[pattern['type']], {}
    for name, weight in zip(pattern['blendShapeName'], pattern['blendShapeWeight']):
        if name.startswith(prefix) and weight:
            parts.setdefault(name.split('.')[0], {})[name] = float(weight)
    opened = {}
    for weights in parts.values():
        moving = {n: w for n, w in weights.items() if not n.rstrip('0123456789').endswith('_cl')} or weights
        total = sum(moving.values())
        opened.update({n: w / total for n, w in moving.items()})
    return opened, {closed_name(n): w for n, w in opened.items()}


def mouth_places(patterns):
    """{id(pattern): place in the game's list} of the mouths; {} if this is not the game's list."""
    mouths = [p for p in patterns if p.get('type') == 'Mouth']
    return {id(p): i for i, p in enumerate(mouths)} if len(mouths) == MOUTHS else {}


def expressions(patterns):
    """[(key name, pattern, opened?)] with the names KKBP's import ends up with."""
    used, output = {}, []
    for pattern in patterns:
        if pattern.get('type') not in REGIONS:
            continue
        for opened in ((True, False) if pattern['type'] in ('Mouth', 'Eyebrow') else (True,)):
            name = f"{pattern['type']} {pattern['patternName'].replace('デフォルト', 'Default')}" + ('' if opened else ', Closed')
            count = used.get(name, 0)
            used[name] = count + 1
            output.append((f'{name}.{count:03d}' if count else name, pattern, opened))
    return output


def clean_rows(patterns, version=VERSION):
    """Expression key -> {KK blend shape: weight}, as the game moves them."""
    output, places = {}, mouth_places(patterns) if version >= 3 else {}
    for name, pattern, opened in expressions(patterns):
        rows = mouth_rows(pattern, places[id(pattern)]) if id(pattern) in places else game_rows(pattern) or own_rows(pattern)
        row = rows[0] if opened else rows[1]
        if pattern['type'] == 'Eye' and version >= 2:
            row = {raw: OPENING * rows[0].get(raw, 0.0) + (1 - OPENING) * rows[1].get(raw, 0.0)
                   for raw in {**rows[0], **rows[1]}}
        output[name] = row
    return output


def mark_clean(keys, patterns):
    keys[CLEAN] = VERSION
    keys[ROWS] = json.dumps(clean_rows(patterns))


def corrections(patterns, version=0):
    """Expression key -> what must be added to KKBP's key (0), or to one an earlier version of this
    file made, to leave only what the game moves."""
    defaults, clean, output = set(patterns[0]['blendShapeName']), clean_rows(patterns), {}
    earlier = clean_rows(patterns, version) if version else {}
    for name, pattern, opened in expressions(patterns):
        wrong = earlier[name] if version else {} if pattern['type'] == 'Eyebrow' and not opened else exported_row(pattern, defaults, opened)
        row = {raw: clean[name].get(raw, 0.0) - wrong.get(raw, 0.0) for raw in {*clean[name], *wrong}}
        output[name] = {raw: weight for raw, weight in row.items() if abs(weight) > 1e-6}
    return output


# ---------------------------------------------------------------- original offsets

def original_offsets(obj, rig, folder, names):
    """{KK blend shape: {vertex: (x, y, z)}} of this mesh, read from the export's model.pmx."""
    from . import raw_face
    marker, previous = 'kkbridge_source_json', rig.get('kkbridge_source_json')
    rig[marker] = str(Path(folder) / 'KK_EditBoneInfo.json')
    try:
        plan = raw_face.plan(obj, rig, {raw_face.code(name): None for name in names})
    finally:
        if previous is None:
            del rig[marker]
        else:
            rig[marker] = previous
    return {plan['raw_names'][code]: plan['deltas'][target] for code, target in plan['targets'].items()
            if plan['raw_names'][code] in names}


def add_offsets(block, row, offsets, reference=None):
    """Add row's blend shapes to a key; with a reference key, start again from it."""
    values = array('f', [0.0]) * (len(block.data) * 3)
    (reference or block).data.foreach_get('co', values)
    moved = False
    for raw, weight in row.items():
        for index, delta in offsets.get(raw, {}).items():
            moved = True
            for axis in range(3):
                values[index * 3 + axis] += weight * delta[axis]
    if moved or reference is not None:
        block.data.foreach_set('co', values)
    return moved


def follow(keys, name, leader):
    """Drive a key of the tears with the same key of the body, as KKBP does with the others."""
    path = f'key_blocks["{bpy.utils.escape_identifier(name)}"].value'
    fc = (keys.animation_data.drivers.find(path) if keys.animation_data else None) or keys.driver_add(path)
    while fc.modifiers:
        fc.modifiers.remove(fc.modifiers[0])
    driver = fc.driver
    driver.type = 'AVERAGE'
    while driver.variables:
        driver.variables.remove(driver.variables[0])
    var = driver.variables.new()
    var.type = 'SINGLE_PROP'
    var.targets[0].id_type = 'KEY'
    var.targets[0].id = leader
    var.targets[0].data_path = path


def clean_keys(rig, body, folder, extras):
    """Leave each expression key with only its own part, add the closed brows and the library's
    extras ({name: {blend shape: weight}}). Returns the number of expression keys corrected."""
    folder = Path(folder)
    use_table(folder)
    patterns = json.loads((folder / 'KK_BlendShapeInfo.json').read_text(encoding='utf-8-sig'))
    leader, corrected = body.data.shape_keys, 0
    fixes, closed = corrections(patterns, leader.get(CLEAN, 0)), {n for n, p, opened in expressions(patterns) if p['type'] == 'Eyebrow' and not opened}
    dirty = leader.get(CLEAN) != VERSION   # the tears are split from the body, so they share its state
    tears = [o for o in bpy.data.objects if o.type == 'MESH' and o.get('tears') and o.data.shape_keys
             and any(m.type == 'ARMATURE' and m.object == rig for m in o.modifiers)]
    for obj in [body] + tears:
        keys = obj.data.shape_keys
        rows = dict(extras)
        if dirty:
            rows.update({n: row for n, row in fixes.items() if n in closed})
            for block in keys.key_blocks:   # KKBP's eye and mouth widgets move copies of some keys
                name = block.name.removesuffix(' (Copy)').removesuffix(' copy')
                if name in fixes:
                    rows[block.name] = fixes[name]
        if not rows:
            continue
        offsets = original_offsets(obj, rig, folder, {raw for row in rows.values() for raw in row})
        if obj == body and not any(offsets.values()):
            raise RuntimeError(f'the model.pmx of {folder.name} does not have the face of this character')
        for name, row in rows.items():
            block = keys.key_blocks.get(name)
            started = block is None
            if started:
                block = obj.shape_key_add(name=name, from_mix=False)
                block.name = name
                block.value = 0.0
            fresh = started or name in extras
            if add_offsets(block, row, offsets, keys.reference_key if fresh else None) and obj == body and not fresh:
                corrected += 1
            if started and obj != body:
                follow(keys, name, leader)
        for block in [k for k in keys.key_blocks if k.name.startswith(EXTRA) and k.name not in extras]:
            keys.driver_remove(f'key_blocks["{bpy.utils.escape_identifier(block.name)}"].value')
            obj.shape_key_remove(block)
        mark_clean(keys, patterns)
        obj.data.update()
    return corrected


# ---------------------------------------------------------------- the eyes at rest

def face_meshes(rig):
    """The meshes of this character with eye keys: the body and its tears."""
    return [o for o in bpy.data.objects if o.type == 'MESH' and o.data.shape_keys
            and DEFAULT in o.data.shape_keys.key_blocks
            and any(m.type == 'ARMATURE' and m.object == rig for m in o.modifiers)]


def rest_eyes(rig, on=True):
    """Make "Eye Default" the face at rest, or go back to the wide open eyes. The face control, when
    there is one, has to be added again afterwards (add_face_control)."""
    for obj in face_meshes(rig):
        keys = obj.data.shape_keys
        default = keys.key_blocks[DEFAULT]
        for block in keys.key_blocks[1:]:
            if block.name.startswith('Eye ') and block != default:
                block.relative_key = default if on else keys.reference_key
        default.value = 1.0 if on else 0.0
        if on:
            keys[REST] = True
        elif REST in keys:
            del keys[REST]
        obj.data.update()
