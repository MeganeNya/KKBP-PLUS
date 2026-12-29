"""Face board: controls on the face, a labelled panel beside the head and emotion presets.

The controls, the layout of the board and the presets are those of KKBP 2026.12.21 (github.com/kkbp-dev/kkbp,
MIT License, Copyright (c) 2026 KKBP developers), made to work on the characters of this KKBP.

Each expression key already has one driver, which reads its property of the "Cara" bone: that is how the
faces of the library are applied. The board adds its controls to that same driver, so a face is chosen
from the library and then retouched by hand:

    key = clamp(property of "Cara" + control + control..., 0, 1)

studio_faces.add_face_control() writes the drivers again from scratch, so it calls wire() at the end.
On the board only one open mouth is on at a time (the jaw opens the one the grids choose), so the teeth and
the tongue never move twice.
"""

import json
import math

import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

from . import studio_faces_keys

DATA = 'kkbp_face_board'                  # on the rig: what the panel needs, as JSON
LAYER, HIDDEN = 'Face board', 'Face board (hidden)'
OLD = 'Emotions (old mouth)'              # KKBP's mouth pentagon: it looks for keys no exporter makes
OLD_BONES = ('Mouth Widget Controller', 'Face Widget Mouth Guide')
FACE, BOARD, PIVOT = 'Face ', 'Board ', 'MCH-face pivot '
FRAME, LABELS = 'Face board', 'Face board labels'
STRENGTH, LIDS = 'Preset strength', 'Lids follow gaze'
HALF = 'KKBP half '                       # + key + side: that side of the key
TRAVEL = 0.008                            # metres a control of the face moves; the jaw goes twice as far
LIFT = 0.004                              # how far from the skin a control sits
SLIDE = 0.03                              # travel of a slider
ROW, COLUMN, LABEL, TEXT, BETWEEN = 0.0115, 0.092, 0.047, 0.0054, 0.028
GAZE_GAIN = (0.16, 0.12)                  # how far the look grid takes the gaze, sideways and up
FACE_COLOR, EMOTE_COLOR = (0.35, 0.85, 1.0), (1.0, 0.55, 0.35)
FRAME_COLOR, LABEL_COLOR = (0.55, 0.55, 0.6), (0.9, 0.9, 0.92)
COLORS = {'eyes': (0.95, 0.75, 0.2), 'brows': (0.45, 0.8, 1.0), 'mouth': (1.0, 0.45, 0.55), 'mood': (0.6, 1.0, 0.55)}

# What each control moves: role -> the names of its key, ours first and then those of other KKBP exporters.
KEYS = {
    'blink': ('Eye Closed',), 'blink_brows': ('Eyebrow Default, Closed',),
    'wink_l': ('Eye Winking L', 'Eye Wink Left'), 'wink_r': ('Eye Winking R', 'Eye Wink Right'),
    'brows_up': ('Eyebrow Surprised', 'Eyebrow Shocked'), 'brows_down': ('Eyebrow Upset', 'Eyebrow Disappointed', 'Eyebrow Dejected'),
    'brow_down_side': ('Eyebrow Angry',),
    'sad_brows': ('Eyebrow Concerned', 'Eyebrow Worried'), 'sad_eyes': ('Eye Sad',),
    'angry_brows': ('Eyebrow Angry',), 'angry_eyes': ('Eye Angry',),
    'corner_up': ('Mouth Smiling, Closed',), 'corner_down': ('Mouth Angry, Closed',),
    'corner_out': ('Mouth Happy, Closed', 'Mouth Happy (Broad), Closed'),
    'vowel_a': ('Mouth "Ah" Sound (L)', 'Mouth Big A', 'Mouth a Big'), 'vowel_i': ('Mouth "Ee" Sound (L)', 'Mouth Big I', 'Mouth i Big'),
    'vowel_u': ('Mouth "Oo" Sound (L)', 'Mouth Big U', 'Mouth u Big'), 'vowel_e': ('Mouth "Eh" Sound (L)', 'Mouth Big E', 'Mouth e Big'),
    'vowel_o': ('Mouth "Oh" Sound (L)', 'Mouth Big O', 'Mouth o Big'),
    'open_up': ('Mouth Sucking', 'Mouth Hold In Mouth', 'Mouth Hold in Mouth'), 'open_down': ('Mouth Lonely',),
    'open_left': ('Mouth Grumbling', 'Mouth Dissatisfied'), 'open_right': ('Mouth Flustered', 'Mouth Impatient'),
    'mood_up': ('Mouth Smiling, Closed',), 'mood_down': ('Mouth Angry, Closed',),
    'mood_left': ('Mouth Grumbling, Closed', 'Mouth Dissatisfied, Closed'), 'mood_right': ('Mouth Smug, Closed',),
    'mood2_up': ('Mouth Closed Cat Mouth, Closed', 'Mouth Catlike, Closed'), 'mood2_down': ('Mouth Serious 2, Closed',),
    'mood2_left': ('Mouth Disgust', 'Mouth Hate'), 'mood2_right': ('Mouth Nervous S', 'Mouth Excited (Moderate)'),
    'eyes_smiling': ('Eye Smiling',), 'eyes_happy': ('Eye Happy, Closed',), 'eyes_half': ('Eye Bored',), 'eyes_smug': ('Eye Smug',),
    'eyes_doubt': ('Eye Thinking',), 'eyes_angry': ('Eye Angry',), 'eyes_sad': ('Eye Sad',),
    'brows_amazed': ('Eyebrow Worried', 'Eyebrow Anxious'), 'brows_doubt': ('Eyebrow Questioning L', 'Eyebrow Doubt L'),
    'brows_smiling': ('Eyebrow Smug',), 'brows_worried': ('Eyebrow Concerned', 'Eyebrow Worried'), 'brows_angry': ('Eyebrow Angry',),
    'open_smile': ('Mouth Smiling',), 'open_cartoony': ('Mouth Distorted Smile', 'Mouth Cartoony Smile'),
    'open_excited': ('Mouth Nervous', 'Mouth Excited (Broad)'), 'open_angry': ('Mouth Angry',),
    'open_hate': ('Mouth Angry 2',), 'open_serious': ('Mouth Serious 2',), 'open_triangle': ('Mouth Triangle',),
    'open_kiss': ('Mouth Kiss',), 'open_cat': ('Mouth Closed Cat Mouth', 'Mouth Catlike'),
    'open_tongue': ('Mouth Tongue Out.001', 'Mouth Tongue Out'), 'open_playful': ('Mouth Tongue Out', 'Mouth Playful'),
    'tears_small': ('Tears small',), 'tears_med': ('Tears med',), 'tears_big': ('Tears big',),
}
# The drawn eyes, in the order of the slider.
GAGS = ('Eye Circle Eyes 1', 'Eye Circle Eyes 2', 'Eye Spiral Eyes', 'Eye Heart Eyes', 'Eye Fiery Eyes', 'Eye Cartoony Wink',
        'Eye Vertical Line', 'Eye Deformed swallow', 'Eye Horizontal Line', 'Eye Cartoony Crying')

# Controls on the face: name -> (range up and down, range sideways, drawing).
CONTROLS = {
    'lids': ((-TRAVEL, TRAVEL), None, 'updown'),
    'lid L': ((-TRAVEL, TRAVEL), None, 'updown'), 'lid R': ((-TRAVEL, TRAVEL), None, 'updown'),
    'brow mid': ((-TRAVEL, TRAVEL), None, 'updown'),
    'brow L': ((-TRAVEL, TRAVEL), None, 'updown'), 'brow R': ((-TRAVEL, TRAVEL), None, 'updown'),
    'emote': ((-TRAVEL, TRAVEL), None, 'emote'),
    'jaw': ((-2 * TRAVEL, 0.0), None, 'down'),
    'corner L': ((-TRAVEL, TRAVEL), (0.0, TRAVEL), 'corner L'), 'corner R': ((-TRAVEL, TRAVEL), (-TRAVEL, 0.0), 'corner R'),
}
WIDE = 'eyes_wide'                        # not a key: the eyes wider than the game opens them
# (control, axis, direction, role, side of the key or None for all of it)
MOVES = (
    ('lids', 'Y', -1, 'blink', None), ('lids', 'Y', -1, 'blink_brows', None),
    ('lids', 'Y', 1, WIDE, 'L'), ('lids', 'Y', 1, WIDE, 'R'),
    ('lid L', 'Y', -1, 'wink_l', None), ('lid L', 'Y', 1, WIDE, 'L'),
    ('lid R', 'Y', -1, 'wink_r', None), ('lid R', 'Y', 1, WIDE, 'R'),
    ('brow mid', 'Y', 1, 'brows_up', None), ('brow mid', 'Y', -1, 'brows_down', None),
    ('brow L', 'Y', 1, 'brows_up', 'L'), ('brow L', 'Y', -1, 'brow_down_side', 'L'),
    ('brow R', 'Y', 1, 'brows_up', 'R'), ('brow R', 'Y', -1, 'brow_down_side', 'R'),
    ('emote', 'Y', 1, 'sad_brows', None), ('emote', 'Y', 1, 'sad_eyes', None),
    ('emote', 'Y', -1, 'angry_brows', None), ('emote', 'Y', -1, 'angry_eyes', None),
    ('corner L', 'Y', 1, 'corner_up', 'L'), ('corner L', 'Y', -1, 'corner_down', 'L'), ('corner L', 'X', 1, 'corner_out', 'L'),
    ('corner R', 'Y', 1, 'corner_up', 'R'), ('corner R', 'Y', -1, 'corner_down', 'R'), ('corner R', 'X', -1, 'corner_out', 'R'),
)
BLEND = {WIDE: 0.008, 'brows_up': 0.008, 'brow_down_side': 0.008, 'corner_up': 0.006, 'corner_down': 0.006, 'corner_out': 0.006}

# Grids of the board: (name, title, half its size, colour, {direction: (role, label)})
GRIDS = (
    ('look', 'LOOK', 0.022, 'eyes', {}),
    ('shape', 'MOUTH SHAPE', 0.016, 'mouth', {'up': ('vowel_i', 'I'), 'down': ('vowel_o', 'O'), 'left': ('vowel_e', 'E'), 'right': ('vowel_u', 'U')}),
    ('mood', 'MOOD', 0.016, 'mood', {'up': ('mood_up', 'smile'), 'down': ('mood_down', 'frown'), 'left': ('mood_left', 'pout'), 'right': ('mood_right', 'smirk')}),
    ('mood2', 'MOOD 2', 0.016, 'mood', {'up': ('mood2_up', ':3'), 'down': ('mood2_down', 'press'), 'left': ('mood2_left', 'grit'), 'right': ('mood2_right', 'tight')}),
    ('open', 'OPEN MOOD', 0.016, 'mouth', {'up': ('open_up', 'gape'), 'down': ('open_down', 'sad'), 'left': ('open_left', 'pout'), 'right': ('open_right', 'huff')}),
)
JAW_GRIDS = ('shape', 'open')             # they choose what the jaw opens; a preset places them, it does not scale them
DIRECTIONS = {'up': ('Y', 1), 'down': ('Y', -1), 'left': ('X', -1), 'right': ('X', 1)}
GAG = 'gag'
# Columns of sliders: (title, colour, rows of (role, label), or (None, subtitle))
COLUMNS = (
    ('EYES', 'eyes', (('eyes_smiling', 'Smiling'), ('eyes_happy', 'Happy, Closed'), ('eyes_half', 'Bored'), ('eyes_smug', 'Smug'),
                      ('eyes_doubt', 'Doubt'), ('eyes_angry', 'Angry'), ('eyes_sad', 'Sad'), (None, 'GAG EYES'), (GAG, 'Type'))),
    ('BROWS', 'brows', (('brows_amazed', 'Anxious'), ('brows_doubt', 'Doubt'), ('brows_smiling', 'Smug'), ('brows_worried', 'Worried'),
                        ('brows_angry', 'Angry'), (None, 'TEARS'), ('tears_small', 'Small'), ('tears_med', 'Medium'), ('tears_big', 'Big'))),
    ('OPEN MOUTH', 'mouth', (('open_smile', 'Smiling'), ('open_cartoony', 'Cartoony'), ('open_excited', 'Excited'), ('open_angry', 'Angry'),
                             ('open_hate', 'Hate'), ('open_serious', 'Serious'), ('open_triangle', 'Triangle'), ('open_kiss', 'Kiss'),
                             ('open_cat', 'Catlike'), ('open_tongue', 'Tongue Out'), ('open_playful', 'Playful'))),
)
PRESETS = {
    'Happy': {'eyes_smiling': 1.0, 'open_smile': 1.0, 'brows_smiling': 1.0},
    'Laugh': {'eyes_happy': 1.0, 'open_cartoony': 1.0, 'brows_up': 0.5},
    'Gentle smile': {'eyes_smiling': 0.6, 'mood_up': 1.0, 'brows_smiling': 0.5},
    'Sad': {'eyes_sad': 1.0, 'brows_worried': 1.0, 'mood_down': 1.0},
    'Crying': {'eyes_sad': 1.0, 'blink': 0.3, 'brows_worried': 1.0, 'open_down': 1.0, 'tears_med': 1.0},
    'Angry': {'eyes_angry': 1.0, 'brows_angry': 1.0, 'open_angry': 1.0},
    'Surprised': {WIDE: 1.0, 'brows_up': 1.0, 'vowel_o': 1.0},
    'Embarrassed': {'eyes_half': 0.4, 'brows_worried': 0.6, 'mood_left': 1.0},
    'Smug': {'eyes_smug': 1.0, 'brows_doubt': 0.5, 'mood_right': 1.0},
    'Sleepy': {'blink': 0.55, 'brows_down': 1.0, 'vowel_a': 0.25},
    'Pained': {'eyes_happy': 0.8, 'brows_worried': 1.0, 'mood2_down': 1.0},
}


def faces():
    from . import studio_faces            # it imports this module
    return studio_faces


# ---------------------------------------------------------------- keys

def key_of(keys, role):
    """The key of this character for a role, or None."""
    return next((name for name in KEYS.get(role, ()) if name in keys.key_blocks), None)


def moves(keys, role):
    """False when the head, one of a mod, has the key but it does nothing."""
    import numpy as np
    block = keys.key_blocks[key_of(keys, role)]
    if role.startswith('tears'):            # they move another mesh
        return True
    return np.abs(coordinates(block) - coordinates(block.relative_key)).max() > 0.0003


def coordinates(block):
    import numpy as np
    values = np.empty(len(block.data) * 3, dtype=np.float32)
    block.data.foreach_get('co', values)
    return values.reshape(-1, 3)


def half_name(name, side):
    return f'{HALF}{name} {side}'


def make_halves(body):
    """One side of the keys that a control moves on one side only; made again from the key, in case it changed.
    The other side fades out around the middle of the face. The character's left is +X."""
    import numpy as np
    keys = body.data.shape_keys
    wanted = {}
    for _control, _axis, _sign, role, side in MOVES:
        if side:
            name = key_of(keys, role)
            if role == WIDE and keys.get(studio_faces_keys.REST):
                name = studio_faces_keys.DEFAULT        # taking it away opens the eyes all the way
            if name:
                wanted[half_name(name, side)] = (name, side, BLEND[role], role == WIDE)
    for block in [k for k in keys.key_blocks if k.name.startswith(HALF) and k.name not in wanted]:
        body.shape_key_remove(block)
    for half, (name, side, blend, away) in wanted.items():
        block, source = keys.key_blocks.get(half), keys.key_blocks[name]
        if block is None:
            block = body.shape_key_add(name=half, from_mix=False)
            block.value = 0.0
        rest, moved = coordinates(source.relative_key), coordinates(source)
        if away:
            rest, moved = moved, rest
        block.relative_key = source if away else source.relative_key
        amount = np.clip((coordinates(keys.reference_key)[:, 0] + blend) / (2 * blend), 0.0, 1.0)
        amount = amount * amount * (3 - 2 * amount)
        if side == 'R':
            amount = 1.0 - amount
        block.data.foreach_set('co', (rest + (moved - rest) * amount[:, None]).ravel())
    body.data.update()


# ---------------------------------------------------------------- drivers

class Terms:
    """What the controls add to each key: [(expression with {placeholders}, {placeholder: variable})]."""

    def __init__(self):
        self.keys = {}

    def add(self, key, expression, variables):
        self.keys.setdefault(key, []).append((expression, variables))


def channel(bone, axis):
    return ('BONE', bone, f'LOC_{axis}')


def prop(bone, name):
    return ('PROP', f'pose.bones["{bone}"]{faces().prop_path(name)}', None)


def along(bone, axis, sign, travel):
    """0 at rest, 1 when the bone has moved all its way in that direction."""
    return f'max(0,{{c}}*{round(sign / travel, 4)})', {'c': channel(bone, axis)}


def write(rig, owner, path, expression, variables, index=-1):
    """A driver on owner.path. It keeps the one there is, because a KKBridge take may have muted it."""
    data = owner.animation_data
    fc = data.drivers.find(path, index=max(index, 0)) if data else None
    if fc is None:
        fc = owner.driver_add(path, index)
    while fc.modifiers:
        fc.modifiers.remove(fc.modifiers[0])
    driver = fc.driver
    driver.type = 'SCRIPTED'
    while driver.variables:
        driver.variables.remove(driver.variables[0])
    for name, (kind, what, transform) in variables.items():
        var = driver.variables.new()
        var.name = name
        var.type = 'TRANSFORMS' if kind == 'BONE' else 'SINGLE_PROP'
        target = var.targets[0]
        if kind != 'BONE':
            target.id_type = 'OBJECT'
        target.id = rig
        if kind == 'BONE':
            target.bone_target, target.transform_type, target.transform_space = what, transform, 'LOCAL_SPACE'
        else:
            target.data_path = what
    driver.expression = expression
    if len(expression) > 255 or not driver.is_simple_expression:
        raise RuntimeError(f'the driver of {path} is not valid: {expression}')
    return fc


def join(first, terms):
    """(expression, variables) of a key: its property of "Cara", if it has one, and what the controls add."""
    parts, variables = [], {}
    if first:
        parts.append(first[0])
        variables.update(first[1])
    for number, (expression, used) in enumerate(terms):
        parts.append(expression.format(**{name: f'{name}{number}' for name in used}))
        variables.update({f'{name}{number}': what for name, what in used.items()})
    return f"clamp({'+'.join(parts)},0,1)", variables


def terms_of(rig, body):
    """(Terms, {role: how a preset reaches it: [(bone, axis number, place at full strength)]})."""
    keys, bones = body.data.shape_keys, rig.pose.bones
    terms, reach = Terms(), {}
    shared = {}
    for control, axis, sign, role, side in MOVES:
        shared.setdefault((control, axis, sign), set()).add(role)
    for control, axis, sign, role, side in MOVES:
        bone = FACE + control
        if bone not in bones:
            continue
        name = studio_faces_keys.DEFAULT if role == WIDE else key_of(keys, role)
        name = half_name(name, side) if side and name else name
        if name not in keys.key_blocks:
            continue
        terms.add(name, *along(bone, axis, sign, TRAVEL))
        together = shared[control, axis, sign] in ({role}, {'blink', 'blink_brows'})
        if together and (not side or control == 'lids') and (bone, int(axis == 'Y'), sign * TRAVEL) not in reach.get(role, ()):
            reach.setdefault(role, []).append((bone, int(axis == 'Y'), sign * TRAVEL))

    half = {name: size for name, _title, size, _colour, _directions in GRIDS}
    for grid, _title, size, _colour, directions in GRIDS:
        bone = BOARD + grid
        if grid in JAW_GRIDS or bone not in bones:
            continue
        for direction, (role, _label) in directions.items():
            axis, sign = DIRECTIONS[direction]
            name = key_of(keys, role)
            if name:
                terms.add(name, *along(bone, axis, sign, size))
                reach[role] = [(bone, int(axis == 'Y'), sign * size)]

    jaw = FACE + 'jaw'
    if jaw in bones:
        a, b = round(1 / half['shape'], 3), round(1 / half['open'], 3)
        opened = f'min(1,max(0,{{j}}*{round(-1 / (2 * TRAVEL), 3)}))'
        free = f'max(0,1-abs({{a}}*{b})-abs({{b}}*{b}))'       # 1 while the open mood is in its middle
        first = f'max(1,abs({{x}}*{a})+abs({{y}}*{a}))'
        second = f'max(1,abs({{a}}*{b})+abs({{b}}*{b}))'
        moved = {'j': channel(jaw, 'Y'), 'x': channel(BOARD + 'shape', 'X'), 'y': channel(BOARD + 'shape', 'Y'),
                 'a': channel(BOARD + 'open', 'X'), 'b': channel(BOARD + 'open', 'Y')}
        places = {'vowel_a': (f'max(0,1-abs({{x}}*{a})-abs({{y}}*{a}))', (0.0, 0.0))}
        for direction, (role, _label) in next(g for g in GRIDS if g[0] == 'shape')[4].items():
            axis, sign = DIRECTIONS[direction]
            places[role] = (f"max(0,{{{axis.lower()}}}*{sign * a})/{first}",
                            (sign * half['shape'], 0.0) if axis == 'X' else (0.0, sign * half['shape']))
        for role, (weight, place) in places.items():
            name = key_of(keys, role)
            if name:
                terms.add(name, f'{opened}*{free}*{weight}', moved)
                reach[role] = [(jaw, 1, -2 * TRAVEL), (BOARD + 'shape', 0, place[0]), (BOARD + 'shape', 1, place[1])]
        for direction, (role, _label) in next(g for g in GRIDS if g[0] == 'open')[4].items():
            axis, sign = DIRECTIONS[direction]
            name = key_of(keys, role)
            if name:
                variable = 'a' if axis == 'X' else 'b'
                terms.add(name, f'{opened}*max(0,{{{variable}}}*{sign * b})/{second}', {k: moved[k] for k in 'jab'})
                reach[role] = [(jaw, 1, -2 * TRAVEL), (BOARD + 'open', int(axis == 'Y'), sign * half['open'])]

    for _title, _colour, rows in COLUMNS:
        for role, _label in rows:
            bone = f'{BOARD}{role}'
            if role is None or bone not in bones:
                continue
            if role == GAG:
                gags = [name for name in GAGS if name in keys.key_blocks]
                for number, name in enumerate(gags):
                    low, high = ((n + 0.5) * SLIDE / len(gags) for n in (number, number + 1))
                    test = f'{{c}}>{low:.5f}' + (f' and {{c}}<={high:.5f}' if name != gags[-1] else '')
                    terms.add(name, f'(1 if {test} else 0)', {'c': channel(bone, 'X')})
            else:
                terms.add(key_of(keys, role), *along(bone, 'X', 1, SLIDE))
                reach[role] = [(bone, 0, SLIDE)]
    if BOARD + 'look' in bones and 'blink' in reach:           # looking down lowers the lids a little
        terms.add(key_of(keys, 'blink'), f"{{f}}*max(0,{{c}}*{round(-1 / half['look'], 3)})",
                  {'f': prop(FRAME, LIDS), 'c': channel(BOARD + 'look', 'Y')})
    return terms, reach


def wire(rig):
    """Add the controls to the drivers of the face. Call it again whenever the face control is written again."""
    if not installed(rig):
        return
    face = faces()
    body = face.find_body(rig)
    make_halves(body)
    keys, bone = body.data.shape_keys, rig.pose.bones[face.BONE]
    terms, reach = terms_of(rig, body)
    for name, found in terms.keys.items():
        first = ('r', {'r': prop(face.BONE, name)}) if name in bone else None
        if first is None and not name.startswith(HALF):
            continue                      # something else moves this key
        write(rig, keys, face.key_path(name), *join(first, found))
    look = BOARD + 'look'
    size = GRIDS[0][2]
    for modifier, eye in face.eye_warps(body) if look in rig.pose.bones else ():
        path = f'modifiers["{bpy.utils.escape_identifier(modifier.name)}"].offset'
        write(rig, body, path, f"-(x{'+' if eye == 'L' else '-'}c+j*{round(GAZE_GAIN[0] / size, 3)})",
              {'x': prop(face.BONE, face.GAZE_X), 'c': prop(face.BONE, face.GAZE_CROSS), 'j': channel(look, 'X')}, 0)
        write(rig, body, path, f'-(y+j*{round(GAZE_GAIN[1] / size, 3)})',
              {'y': prop(face.BONE, face.GAZE_Y), 'j': channel(look, 'Y')}, 1)
    presets = {}
    for preset, roles in PRESETS.items():
        presets[preset] = [[bone_name, axis, place if bone_name in (BOARD + 'shape', BOARD + 'open') else place * amount,
                            bone_name not in (BOARD + 'shape', BOARD + 'open')]
                           for role, amount in roles.items() for bone_name, axis, place in reach.get(role, ())]
    data = json.loads(rig[DATA])
    data.update(presets=presets, moved=sorted(n for n in terms.keys if not n.startswith(HALF)))
    rig[DATA] = json.dumps(data)


# ---------------------------------------------------------------- drawings: (points, edges)

def loop(points):
    return list(points), [(i, (i + 1) % len(points)) for i in range(len(points))]


def circle(radius, count=24):
    return loop([(radius * math.cos(2 * math.pi * i / count), radius * math.sin(2 * math.pi * i / count)) for i in range(count)])


def rectangle(x0, y0, x1, y1):
    return loop([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])


def arrows(size, gap, up=True, down=True, side=0):
    points, edges = [], []

    def chevron(*three):
        start = len(points)
        points.extend(three)
        edges.extend(((start, start + 1), (start + 1, start + 2)))
    if up:
        chevron((-size, gap), (0.0, gap + size), (size, gap))
    if down:
        chevron((-size, -gap), (0.0, -gap - size), (size, -gap))
    if side:
        chevron((side * gap, -size), (side * (gap + size), 0.0), (side * gap, size))
    return points, edges


def combine(*drawings):
    points, edges = [], []
    for some, lines in drawings:
        start = len(points)
        points.extend(some)
        edges.extend((a + start, b + start) for a, b in lines)
    return points, edges


def control_drawing(control, kind):
    if kind == 'emote':
        size = 0.0065
        return combine(loop([(size, 0.0), (0.0, size), (-size, 0.0), (0.0, -size)]), arrows(size * 0.45, size * 1.3))
    if kind == 'down':
        size = 0.007 if control == 'jaw' else 0.005
        return combine(circle(size, 16), arrows(size * 0.45, size * 1.35, up=False))
    if kind.startswith('corner'):
        return combine(circle(0.004, 16), arrows(0.0016, 0.006, side=1 if kind.endswith('L') else -1))
    return combine(circle(0.005, 16), arrows(0.00225, 0.00675))


def widget_name(rig, bone):
    return f'WGT-{rig.name} {bone}'


def draw_bone(rig, bone, mesh, color, wire=1.5):
    name = widget_name(rig, bone)
    old = bpy.data.objects.get(name)
    if old is not None:
        bpy.data.objects.remove(old)
    if isinstance(mesh, tuple):
        points, edges = mesh
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata([(x, y, 0.0) for x, y in points], edges, [])
    mesh.name = name
    obj = bpy.data.objects.new(name, mesh)
    obj.hide_render = True
    holder = next(iter(faces().widget(rig).users_collection))
    holder.objects.link(obj)
    pose = rig.pose.bones[bone]
    pose.custom_shape, pose.use_custom_shape_bone_size, pose.custom_shape_wire_width = obj, False, wire
    pose.color.palette = 'CUSTOM'
    pose.color.custom.normal = color
    pose.color.custom.select = tuple(min(1.0, c + 0.35) for c in color)
    pose.color.custom.active = (1.0, 1.0, 1.0)


# Letters of single strokes, 4 wide and 6 high: the outlines of a real font cannot be read at this size.
STROKES = {
    'A': '00 26 40|12 32', 'B': '00 06 36 45 44 33 03|33 42 41 30 00', 'C': '45 36 16 05 01 10 30 41', 'D': '00 06 26 44 42 20 00',
    'E': '40 00 06 46|03 33', 'F': '00 06 46|03 33', 'G': '45 36 16 05 01 10 30 41 43 23', 'H': '00 06|40 46|03 43',
    'I': '10 30|20 26|16 36', 'J': '01 10 30 41 46', 'K': '00 06|46 03 40', 'L': '06 00 40', 'M': '00 06 23 46 40', 'N': '00 06 40 46',
    'O': '10 01 05 16 36 45 41 30 10', 'P': '00 06 36 45 44 33 03', 'Q': '10 01 05 16 36 45 41 30 10|22 40',
    'R': '00 06 36 45 44 33 03|23 40', 'S': '01 10 30 41 42 33 13 04 05 16 36 45', 'T': '06 46|26 20', 'U': '06 01 10 30 41 46',
    'V': '06 20 46', 'W': '06 10 24 30 46', 'X': '00 46|06 40', 'Y': '06 23 46|23 20', 'Z': '06 46 00 40',
    '2': '05 16 36 45 44 00 40', '3': '05 16 36 45 44 33 13|33 42 41 30 10 01', ',': '21 10', ':': '21 22|24 25',
}


def labels_mesh(texts, to_bone):
    """One mesh with every label: (text, place, size, where the place is: LEFT, CENTER or RIGHT)."""
    points, edges = [], []
    for text, place, size, align in texts:
        high = size * 0.8 / 6
        wide, step = high * 0.75, high * 4.3
        x = -{'LEFT': 0.0, 'CENTER': 0.5, 'RIGHT': 1.0}[align] * (len(text) * step - step + wide * 4)
        for letter in text.upper():
            for stroke in STROKES[letter].split('|') if letter in STROKES else ():
                first = len(points)
                points.extend(tuple(to_bone @ (place + Vector((x + int(px) * wide, 0.0, (int(py) - 3) * high)))) for px, py in stroke.split())
                edges.extend((i, i + 1) for i in range(first, len(points) - 1))
            x += step
    mesh = bpy.data.meshes.new('KKBP labels')
    mesh.from_pydata(points, edges, [])
    return mesh


# ---------------------------------------------------------------- where everything goes

class Head:
    """The face at rest, in the space of the rig, whatever the pose is."""

    def __init__(self, rig, body):
        keys = body.data.shape_keys
        to_rig = rig.matrix_world.inverted() @ body.matrix_world
        rest = coordinates(keys.key_blocks[studio_faces_keys.DEFAULT] if keys.get(studio_faces_keys.REST) else keys.reference_key)
        self.points = [to_rig @ Vector(p) for p in rest.tolist()]
        self.tree = BVHTree.FromPolygons(self.points, [tuple(p.vertices) for p in body.data.polygons])
        self.bones, self.eyes = rig.data.bones, {}
        for side, name in (('L', 'Left Eye'), ('R', 'Right Eye')):
            found = self.iris(body, side, name)
            if not found:
                raise RuntimeError(f'the eyes of {body.name} were not found')
            low, high = (Vector(f(p[i] for p in found) for i in range(3)) for f in (min, max))
            self.eyes[side] = (sum(found, Vector()) / len(found), low.y, (high.x - low.x) / 2, (high.z - low.z) / 2)

    def iris(self, body, side, name):
        """The points of one iris: what its bone moves, or in a head of a mod the faces with its material."""
        group = body.vertex_groups.get(name)
        found = [self.points[v.index] for v in body.data.vertices
                 if any(g.group == group.index and g.weight > 0.5 for g in v.groups)] if group else []
        if not found:
            slots = {i for i, s in enumerate(body.material_slots) if s.material and "hitomi" in s.material.name.lower()
                     and not s.material.name.startswith("Outline ")}
            wanted = {i for p in body.data.polygons if p.material_index in slots for i in p.vertices}
            found = [self.points[i] for i in wanted if (self.points[i].x > 0) == (side == 'L')]
        return found

    def bone(self, name):
        found = next((self.bones[n] for n in (name, 'ORG-' + name, 'DEF-' + name) if n in self.bones), None)
        return found.head_local if found else None

    def on_skin(self, x, z, otherwise):
        hit = self.tree.ray_cast(Vector((x, -2.0, z)), Vector((0.0, 1.0, 0.0)))[0]
        return Vector((x, (hit.y if hit else otherwise) - LIFT, z))

    def places(self):
        out, front = {}, min(eye[1] for eye in self.eyes.values())
        for side, sign in (('L', 1), ('R', -1)):
            centre, near, _width, height = self.eyes[side]
            brow = self.bone(f'cf_J_MayuMid_s_{side}') or centre + Vector((0.0, 0.0, height * 2.2))
            out[f'brow {side}'] = self.on_skin(brow.x, brow.z + 0.004, brow.y)
            out[f'lid {side}'] = self.on_skin(centre.x + sign * 0.004, centre.z + height * 0.95, near)
            corner = self.bone(f'cf_J_Mouth_{side}')
            if corner:
                out[f'corner {side}'] = self.on_skin(corner.x + sign * 0.01, corner.z, corner.y)
        out['brow mid'] = self.on_skin(0.0, (out['brow L'].z + out['brow R'].z) / 2, out['brow L'].y)
        out['emote'] = out['brow mid'] + Vector((0.0, 0.0, 0.02))
        out['lids'] = self.on_skin(0.0, (self.eyes['L'][0].z + self.eyes['R'][0].z) / 2, front)
        chin = self.bone('cf_J_ChinTip_Base')
        if chin:
            out['jaw'] = self.on_skin(0.0, chin.z + 0.004, chin.y)
        return out


def beside_the_hair(rig, start, low, high):
    """Where the board starts so that the hair is not behind its labels (long side tails), within reason."""
    widest, back = start, rig.matrix_world.inverted()
    for obj in faces().rig_meshes(rig):
        if obj.get('hair') and obj.visible_get():
            points = coordinates(obj.data.shape_keys.reference_key) if obj.data.shape_keys else None
            points = [Vector(p) for p in points.tolist()] if points is not None else [v.co for v in obj.data.vertices]
            matrix = back @ obj.matrix_world
            sides = [p.x for p in (matrix @ v for v in points) if low < p.z < high]
            widest = max([widest] + sides)
    return min(widest + (0.02 if widest > start else 0.0), start + 0.2)


class Layout:
    """The board: where its grids, sliders and labels go, in the space of the rig."""

    def __init__(self, rig, keys, head):
        centre, _front, width, _height = head.eyes['L']
        self.x = beside_the_hair(rig, max(centre.x + width, 0.05) + 0.06, centre.z - 0.12, centre.z + 0.1)
        self.y = min(eye[1] for eye in head.eyes.values()) - 0.01
        self.top = centre.z + 0.1
        biggest = max(g[2] for g in GRIDS)
        grids = 0.02 + 2 * biggest + 0.014
        self.rows, longest = [], 0        # (role, label, colour, place)
        for number, (_title, colour, rows) in enumerate(COLUMNS):
            row = 0
            for role, label in rows:
                if role == GAG and not any(n in keys.key_blocks for n in GAGS) or role not in (None, GAG) and not (
                        key_of(keys, role) and moves(keys, role)):
                    continue
                x, z = self.x + 0.006 + number * COLUMN, self.top - grids - 0.014 - (row + 1) * ROW + 0.004
                self.rows.append((role, label, colour, Vector((x + (LABEL if role else 0.0), self.y - 0.001, z if role else z - 0.002))))
                row += 1
            longest = max(longest, row)
        self.titles = [(title, Vector((self.x + 0.006 + i * COLUMN, self.y - 0.0015, self.top - grids - 0.006)))
                       for i, (title, _colour, _rows) in enumerate(COLUMNS)]
        self.height = grids + 0.014 + longest * ROW + 0.008
        self.width = max(sum(2 * g[2] + BETWEEN for g in GRIDS), len(COLUMNS) * COLUMN) + 0.006
        self.corner = Vector((self.x, self.y, self.top - self.height))
        self.grids, x = {}, self.x + 0.006
        for name, _title, half, _colour, _directions in GRIDS:
            self.grids[name] = Vector((x + half + 0.008, self.y - 0.001, self.top - 0.022 - biggest))
            x += 2 * half + BETWEEN


# ---------------------------------------------------------------- bones

def new_bone(bones, name, head, parent, length):
    bone = bones.new(name)
    bone.head, bone.tail = head, head + Vector((0.0, 0.0, length))
    bone.align_roll(Vector((0.0, -1.0, 0.0)))        # sideways is X and up is Y
    bone.use_deform = False
    bone.parent = parent
    return bone


def bone_collection(rig, name, row=0, visible=True):
    found = rig.data.collections_all.get(name) or rig.data.collections.new(name)
    if hasattr(found, 'rigify_ui_row'):              # Rigify is on: a button in "Rig Layers"
        found.rigify_ui_row = row
    found.is_visible = visible
    return found


def hold(pose, x=None, y=None):
    """The bone moves only inside these limits (None: that way is closed)."""
    pose.lock_location = (x is None, y is None, True)
    pose.lock_rotation, pose.lock_scale, pose.lock_rotation_w = (True,) * 3, (True,) * 3, True
    if x is None and y is None:
        return
    limit = pose.constraints.new('LIMIT_LOCATION')
    limit.owner_space, limit.use_transform_limit = 'LOCAL', True
    for axis, limits in (('x', x), ('y', y)):
        if limits is not None:
            for side, value in zip(('min', 'max'), limits):
                setattr(limit, f'use_{side}_{axis}', True)
                setattr(limit, f'{side}_{axis}', value)


def our_bones(rig):
    data = json.loads(rig.get(DATA, '{}'))
    return [n for n in data.get('controls', []) + data.get('others', []) if n in rig.data.bones]


def installed(rig):
    return rig is not None and rig.type == 'ARMATURE' and bool(rig.get(DATA)) and FRAME in rig.pose.bones


def install(context, rig):
    """Add the board to a character that has the face control. Returns how many expressions it moves."""
    face = faces()
    body = face.find_body(rig)
    if not face.has_control(rig) or body is None:
        raise RuntimeError('this character needs the face control first')
    if installed(rig):
        remove(context, rig)
    keys = body.data.shape_keys
    if not key_of(keys, 'blink') or not key_of(keys, 'vowel_a'):
        raise RuntimeError(f'{body.name} does not have the expressions of the game')
    head = Head(rig, body)
    layout, places = Layout(rig, keys, head), head.places()
    rest_eyes = bool(keys.get(studio_faces_keys.REST))
    parent = rig.data.bones[face.BONE].parent
    controls, others = [], [FRAME, LABELS]

    def make(bones):
        above = bones.get(parent.name) if parent else None
        frame = new_bone(bones, FRAME, layout.corner, above, 0.02)
        new_bone(bones, LABELS, layout.corner, frame, 0.02)
        wanted = [(FACE + name, place, above) for name, place in places.items()]
        wanted += [(BOARD + name, place, frame) for name, place in layout.grids.items()]
        wanted += [(BOARD + role, place, frame) for role, _label, _colour, place in layout.rows if role]
        for name, place, holder in wanted:
            # Each one hangs from a hidden bone that ends where it starts: no dashed line up to the head.
            pivot = new_bone(bones, PIVOT + name, place - Vector((0.0, 0.0, 0.002)), holder, 0.002)
            new_bone(bones, name, place, pivot, 0.006)
            controls.append(name)
            others.append(PIVOT + name)
    face.edit_rig(context, rig, make)

    pose = rig.pose.bones
    shown = bone_collection(rig, LAYER, 6)
    hidden = bone_collection(rig, HIDDEN, 0, False)
    for name in controls + [FRAME, LABELS]:
        shown.assign(rig.data.bones[name])
    for name in others[2:]:
        hidden.assign(rig.data.bones[name])
    for name in (FRAME, LABELS):
        rig.data.bones[name].hide_select = True      # only the knobs and the sliders are taken
        hold(pose[name])
    board = pose[FRAME]
    for name, rest, text in ((STRENGTH, 1.0, 'How strong the emotions of the panel are'),
                             (LIDS, 0.4, 'How much the lids close when the LOOK grid of the board goes down')):
        board[name] = rest
        board.id_properties_ui(name).update(min=0.0, max=1.0, soft_min=0.0, soft_max=1.0, default=rest, description=text)
        board.property_overridable_library_set(face.prop_path(name), True)

    for name in places:
        up, side, kind = CONTROLS[name]
        if name.startswith('lid') and not rest_eyes:
            up, kind = (up[0], 0.0), 'down'          # these eyes are already open all the way
        hold(pose[FACE + name], side, up)
        draw_bone(rig, FACE + name, control_drawing(name, kind), EMOTE_COLOR if kind == 'emote' else FACE_COLOR)

    texts, to_frame = [], rig.data.bones[FRAME].matrix_local.inverted()
    lines = [rectangle(-0.002, -0.002, layout.width, layout.height)]
    for name, title, half, colour, directions in GRIDS:
        centre = layout.grids[name]
        at = to_frame @ centre
        lines.append(rectangle(at.x - half, at.y - half, at.x + half, at.y + half))
        lines.append(([(at.x - half, at.y), (at.x + half, at.y), (at.x, at.y - half), (at.x, at.y + half)], [(0, 1), (2, 3)]))
        hold(pose[BOARD + name], (-half, half), (-half, half))
        draw_bone(rig, BOARD + name, combine(circle(half * 0.28), circle(half * 0.09)), COLORS[colour])
        texts.append((title, centre + Vector((-half, -0.0005, half + 0.0105)), 0.0056, 'LEFT'))
        for direction, (role, label) in directions.items():
            x, z = {'up': (0.0, half + 0.0036), 'down': (0.0, -half - 0.0036), 'left': (-half - 0.0012, 0.0), 'right': (half + 0.0012, 0.0)}[direction]
            texts.append((label, centre + Vector((x, -0.0005, z)), 0.0044, {'left': 'RIGHT', 'right': 'LEFT'}.get(direction, 'CENTER')))
    texts.append(('A', layout.grids['shape'] + Vector((0.0, -0.0005, -0.0072)), 0.0042, 'CENTER'))
    for role, label, colour, place in layout.rows:
        if role is None:
            texts.append((label, place, 0.0052, 'LEFT'))
            continue
        at = to_frame @ place
        lines.append(([(at.x, at.y), (at.x + SLIDE, at.y), (at.x, at.y - 0.002), (at.x, at.y + 0.002), (at.x + SLIDE, at.y - 0.002),
                       (at.x + SLIDE, at.y + 0.002)], [(0, 1), (2, 3), (4, 5)]))
        if role == GAG:
            count = sum(n in keys.key_blocks for n in GAGS)
            ticks = [(at.x + SLIDE * (i + 1) / count, at.y + d) for i in range(count) for d in (-0.0012, 0.0012)]
            lines.append((ticks, [(2 * i, 2 * i + 1) for i in range(count)]))
        hold(pose[BOARD + role], (0.0, SLIDE))
        draw_bone(rig, BOARD + role, rectangle(-0.0022, -0.0038, 0.0022, 0.0038), COLORS[colour])
        texts.append((label, place + Vector((0.002 - LABEL, -0.0005, 0.0)), TEXT, 'LEFT'))
    texts += [(title, place, 0.006, 'LEFT') for title, place in layout.titles]
    texts.append(('FACE', Vector((layout.x + layout.width - 0.004, layout.y - 0.0015, layout.top + 0.007)), 0.0072, 'RIGHT'))
    draw_bone(rig, FRAME, combine(*lines), FRAME_COLOR, 1.0)
    draw_bone(rig, LABELS, labels_mesh(texts, rig.data.bones[LABELS].matrix_local.inverted()), LABEL_COLOR, 1.0)

    old = [rig.data.bones[n] for n in OLD_BONES if n in rig.data.bones]
    if old and 'Emotions' in rig.data.collections_all:
        store = bone_collection(rig, OLD, 0, False)
        for bone in old:
            store.assign(bone)
            rig.data.collections_all['Emotions'].unassign(bone)
    rig[DATA] = json.dumps({'controls': controls, 'others': others})
    wire(rig)
    return len(json.loads(rig[DATA])['moved'])


def remove(context, rig):
    """Take the board away and leave the face control as it was."""
    face, names = faces(), our_bones(rig)
    body = face.find_body(rig)
    data = json.loads(rig.get(DATA, '{}'))
    keys = body.data.shape_keys if body else None
    if keys:
        for block in [k for k in keys.key_blocks if k.name.startswith(HALF)]:
            keys.driver_remove(face.key_path(block.name))
            body.shape_key_remove(block)
        bone = rig.pose.bones.get(face.BONE)
        for name in data.get('moved', []) if bone else ():
            if name in keys.key_blocks and name in bone:
                face.drive(rig, keys, face.key_path(name), 'c', c=name)
    face.edit_rig(context, rig, lambda bones: [bones.remove(bones[n]) for n in names if n in bones])
    for name in names:
        shape = bpy.data.objects.get(widget_name(rig, name))
        if shape is not None:
            mesh = shape.data
            bpy.data.objects.remove(shape)
            bpy.data.meshes.remove(mesh)
    if OLD in rig.data.collections_all and 'Emotions' in rig.data.collections_all:
        for bone in list(rig.data.collections_all[OLD].bones):
            rig.data.collections_all['Emotions'].assign(bone)
    for name in (LAYER, HIDDEN, OLD):
        if name in rig.data.collections_all:
            rig.data.collections.remove(rig.data.collections_all[name])
    rig.pop(DATA, None)
    if body and face.BONE in rig.pose.bones:
        face.add_eye_controls(rig, body, rig.pose.bones[face.BONE])


# ---------------------------------------------------------------- using it

def refresh(rig):
    rig.update_tag()
    for obj in faces().rig_meshes(rig):
        obj.update_tag()
        if obj.data.shape_keys:
            obj.data.shape_keys.update_tag()


def to_rest(rig):
    """Every control of the board back to its place. The face chosen from the library stays."""
    for name in json.loads(rig[DATA])['controls'] if installed(rig) else ():
        if name in rig.pose.bones:
            rig.pose.bones[name].location = (0.0, 0.0, 0.0)


def key_controls(rig):
    for name in json.loads(rig[DATA])['controls'] if installed(rig) else ():
        if name in rig.pose.bones:
            rig.pose.bones[name].keyframe_insert('location', group=LAYER)


def apply_preset(rig, preset, add=False):
    if not add:
        faces().set_face(rig, {}, '')     # also takes the board to rest
    strength = rig.pose.bones[FRAME].get(STRENGTH, 1.0)
    for bone, axis, place, scaled in json.loads(rig[DATA])['presets'][preset]:
        if bone in rig.pose.bones:
            location = rig.pose.bones[bone].location
            location[axis] = location[axis] + place * strength if scaled else place
    refresh(rig)


def rig_with_board(context):
    rig = faces().selected_rig(context)
    return rig if installed(rig) else None


class BoardButton:
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return rig_with_board(context) is not None


class face_board(bpy.types.Operator):
    bl_idname = 'kkbp.face_board'
    bl_label = 'Add face board'
    bl_description = ('Controls on the face and a board next to the head: lids, brows, jaw, mouth, gaze. They are added '
                      'to the face chosen in "CharaStudio faces"')
    bl_options = {'REGISTER', 'UNDO'}

    remove: bpy.props.BoolProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return faces().has_control(faces().selected_rig(context))

    def execute(self, context):
        rig = faces().selected_rig(context)
        try:
            if self.remove:
                remove(context, rig)
                self.report({'INFO'}, 'Face board removed. The faces of the library still work.')
            else:
                self.report({'INFO'}, f'Face board ready: it moves {install(context, rig)} expressions. In Pose Mode, move its controls.')
        except Exception as error:
            self.report({'ERROR'}, f'Face board: {error}')
            return {'CANCELLED'}
        return {'FINISHED'}


class face_board_show(BoardButton, bpy.types.Operator):
    bl_idname = 'kkbp.face_board_show'
    bl_label = 'Show the face board'
    bl_description = 'Shows or hides the controls. They keep working when they are hidden. Showing them goes to Pose Mode'

    def execute(self, context):
        rig = rig_with_board(context)
        layer = rig.data.collections_all[LAYER]
        layer.is_visible = not layer.is_visible
        if layer.is_visible and context.mode == 'OBJECT' and rig.visible_get():
            for obj in context.selected_objects:
                obj.select_set(False)
            rig.select_set(True)
            context.view_layer.objects.active = rig
            bpy.ops.object.mode_set(mode='POSE')
        return {'FINISHED'}


class face_preset(BoardButton, bpy.types.Operator):
    bl_idname = 'kkbp.face_preset'
    bl_label = 'Emotion'
    bl_description = 'Moves the controls of the board to this emotion, to retouch it. With Shift it is added to the face there is'

    preset: bpy.props.StringProperty(options={'HIDDEN'})
    add: bpy.props.BoolProperty(name='Add', options={'SKIP_SAVE'})

    def invoke(self, context, event):
        self.add = event.shift
        return self.execute(context)

    def execute(self, context):
        rig = rig_with_board(context)
        if self.preset not in json.loads(rig[DATA])['presets']:
            return {'CANCELLED'}
        apply_preset(rig, self.preset, self.add)
        return {'FINISHED'}


class face_reset(BoardButton, bpy.types.Operator):
    bl_idname = 'kkbp.face_reset'
    bl_label = 'Reset board'
    bl_description = 'Takes every control of the board back to its place. The face chosen from the library stays. With Shift, that one too'

    everything: bpy.props.BoolProperty(name='Library face too', options={'SKIP_SAVE'})

    def invoke(self, context, event):
        self.everything = event.shift
        return self.execute(context)

    def execute(self, context):
        rig = rig_with_board(context)
        if self.everything:
            faces().set_face(rig, {}, '')
        to_rest(rig)
        refresh(rig)
        return {'FINISHED'}


class face_key(BoardButton, bpy.types.Operator):
    bl_idname = 'kkbp.face_key'
    bl_label = 'Key face'
    bl_description = 'Creates keyframes of the whole face in this frame: the board and the face of the library'

    def execute(self, context):
        rig = rig_with_board(context)
        face = faces()
        bone = rig.pose.bones[face.BONE]
        for name in [n for n in bone.keys() if n in face.CONTROLS or n.startswith(face.PREFIXES)]:
            bone.keyframe_insert(face.prop_path(name), group=face.BONE)
        key_controls(rig)
        return {'FINISHED'}


CLASSES = (face_board, face_board_show, face_preset, face_reset, face_key)


def draw(layout, context):
    """Inside the box of "CharaStudio faces"."""
    face = faces()
    rig = face.selected_rig(context)
    if not face.has_control(rig):
        return
    if not installed(rig):
        layout.operator(face_board.bl_idname, icon='OPTIONS')
        return
    title = layout.row(align=True)
    shown = rig.data.collections_all[LAYER].is_visible
    title.operator(face_board_show.bl_idname, text='Face board', icon='HIDE_OFF' if shown else 'HIDE_ON', depress=shown)
    title.operator(face_reset.bl_idname, text='', icon='LOOP_BACK')
    title.operator(face_key.bl_idname, text='', icon='KEY_HLT')
    title.operator(face_board.bl_idname, text='', icon='X').remove = True
    grid = layout.grid_flow(row_major=True, columns=3, even_columns=True, align=True)
    for preset in json.loads(rig[DATA]).get('presets', ()):
        grid.operator(face_preset.bl_idname, text=preset).preset = preset
    header, more = layout.panel('KKBP_face_more', default_closed=True)
    header.label(text='More of the face')
    if more:
        board, bone = rig.pose.bones[FRAME], rig.pose.bones[face.BONE]
        column = more.column(align=True)
        column.prop(board, face.prop_path(STRENGTH), text='Strength of the emotions', slider=True)
        column.prop(board, face.prop_path(LIDS), text=LIDS, slider=True)
        for name, text in ((face.IRIS, 'Iris size'), (face.BLUSH, 'Blush')):
            if name in bone:
                column.prop(bone, face.prop_path(name), text=text, slider=True)
        moved = set(json.loads(rig[DATA])['moved'])
        for prefix, text in (('Eye ', 'Eyes'), ('Eyebrow ', 'Brows'), ('Mouth ', 'Mouth')):
            names = [n for n in bone.keys() if n.startswith(prefix) and n not in moved and not n.startswith(studio_faces_keys.EXTRA)]
            if names:
                column = more.column(align=True)
                column.label(text=f'{text} the board does not have')
                for name in names:
                    column.prop(bone, face.prop_path(name), text=name.removeprefix(prefix), slider=True)
