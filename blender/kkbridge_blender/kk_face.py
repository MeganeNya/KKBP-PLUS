"""Koikatsu facial expressions onto any character, through an editable table.

Koikatsu stores a face as weights of its own patterns (eye_face.f00_egao_cl =
smiling eyes, closed...). Here they become readable channels (blink of each
eye, smile, vowels, brows, gaze...) and each table row sends one channel to a
shape key, or turns or moves a bone of the target character, with its strength.
Faces without expression shape keys (some characters of games) are moved through their own face
controls (Blink, mouth_ctrl, mouth corners, brows), recognised by name, or
through poses the user saves in Pose Mode. The table lives on the target
armature, so it is filled once per character.
"""
import json
import math
import re
import statistics
from pathlib import Path

import bpy
from mathutils import Euler, Matrix, Quaternion, Vector

from . import standard_face

EYE, MOUTH, BROW = r'eye_face\.f00_', r'kuti_face\.f00_', r'mayuge\.mayu00_'
BOTH = r'_(?:op|cl)$'

# (key, label, [(regex on the KK shape name, weight)])
CHANNELS = [
    ('blink_L', 'Left eye closed', [(EYE + r'.+_cl$', 1), (EYE + r'(?:winkl|gyul|gyul02)_op$', 1)]),
    ('blink_R', 'Right eye closed', [(EYE + r'.+_cl$', 1), (EYE + r'(?:winkr|gyur|gyur02)_op$', 1)]),
    ('eye_smile', 'Smiling eyes', [(EYE + r'(?:egao|bisyou|doya)' + BOTH, 1)]),
    ('eye_angry', 'Angry eyes', [(EYE + r'(?:ikari|keno)' + BOTH, 1)]),
    ('eye_sad', 'Sad eyes', [(EYE + r'(?:kanasi|setunai|komaru|naki|kurusi|rakutan)' + BOTH, 1)]),
    ('eye_surprise', 'Surprised eyes', [(EYE + r'(?:aseri|odoro)' + BOTH, 1)]),
    ('eye_narrow', 'Narrowed eyes', [(EYE + r'(?:sinken|tumara|sian)' + BOTH, 1)]),
    ('eye_shy', 'Shy eyes', [(EYE + r'tere' + BOTH, 1)]),
    ('vowel_a', 'Vocal A', [(MOUTH + r'a_l' + BOTH, 1), (MOUTH + r'a_s' + BOTH, .6)]),
    ('vowel_i', 'Vocal I', [(MOUTH + r'(?:i_l|i_alt_l)' + BOTH, 1), (MOUTH + r'i_s' + BOTH, .6)]),
    ('vowel_u', 'Vocal U', [(MOUTH + r'u_l' + BOTH, 1), (MOUTH + r'u_s' + BOTH, .6)]),
    ('vowel_e', 'Vocal E', [(MOUTH + r'e_l' + BOTH, 1), (MOUTH + r'e_s' + BOTH, .6)]),
    ('vowel_o', 'Vocal O', [(MOUTH + r'o_l' + BOTH, 1), (MOUTH + r'o_s' + BOTH, .6)]),
    ('vowel_n', 'N vowel (lips together)', [(MOUTH + r'n_[ls]' + BOTH, 1)]),
    ('mouth_smile', 'Smile', [(MOUTH + r'(?:egao|niko|uresi|uresi_s|uresi_ss|bisyou|doya|neko)' + BOTH, 1)]),
    ('mouth_sad', 'Sad mouth', [(MOUTH + r'(?:sabisi|kanasi)' + BOTH, 1)]),
    ('mouth_angry', 'Angry mouth', [(MOUTH + r'(?:ikari|ikari02|keno)' + BOTH, 1)]),
    ('mouth_surprise', 'Surprised mouth', [(MOUTH + r'(?:odoro|odoro_s|akire)' + BOTH, 1)]),
    ('kiss', 'Kiss', [(MOUTH + r'(?:kisu|kiss2|hyottoko)' + BOTH, 1)]),
    ('tongue', 'Tongue out', [(MOUTH + r'(?:name|name02|pero|ahe)' + BOTH, 1)]),
    ('mouth_open', 'Open mouth', []),  # weighted below: how open each mouth pattern is
    ('brow_angry', 'Angry eyebrows', [(BROW + r'(?:oko|ikari)' + BOTH, 1), (BROW + r'oko2[LR]' + BOTH, .5)]),
    ('brow_worried', 'Worried eyebrows', [(BROW + r'(?:koma|huan|rakutan)' + BOTH, 1), (BROW + r'sian[LR]' + BOTH, .5)]),
    ('brow_up', 'Raised eyebrows', [(BROW + r'odoro' + BOTH, 1), (BROW + r'gimo[LR]' + BOTH, .5)]),
    ('brow_smug', 'Smug eyebrows', [(BROW + r'doya' + BOTH, 1)]),
    ('brow_flat', 'Serious eyebrows', [(BROW + r'(?:tmara|sinken)' + BOTH, 1)]),
    ('gaze_x', 'Horizontal gaze', []),
    ('gaze_y', 'Vertical gaze', []),
    ('blush', 'Rubor', []),
]
LABELS = {key: label for key, label, _ in CHANNELS}
GAZE_RANGE = .1
GAZE_TURN = (30.0, 10.0)  # degrees the eyes turn sideways and up/down for gaze 1
# How open the mouth is in each Koikatsu mouth pattern ("_op" shapes); closed shapes are 0.
OPENING = {'a_l': .65, 'a_s': .38, 'o_l': .45, 'o_s': .25, 'e_l': .35, 'e_s': .2, 'i_l': .2, 'i_alt_l': .2,
           'i_s': .12, 'u_l': .2, 'u_s': .12, 'odoro': .5, 'odoro_s': .3, 'akire': .35, 'aseri': .3, 'ahe': .6,
           'doki_s': .2, 'doki_ss': .25, 'def': .3, 'name': .3, 'name02': .3, 'kuwae': .3, 'tabe': .25,
           'mogu': .2, 'egao': .25, 'uresi': .25, 'uresi_s': .2, 'uresi_ss': .25, 'ikari': .2, 'ikari02': .2,
           'keno': .15, 'sabisi': .15}

# Shape key names commonly used for each channel (compared without case, spaces or symbols).
GUESS = {
    'blink_L': ['blinkl', 'blinkleft', 'eyeblinkleft', 'leftblink', 'eyeclosel', 'eyecloseleft', 'eyesclosedl', 'fcleyeclosel',
                'winkl', 'winkleft', 'ウィンク', 'blink', 'eyesclosed', 'eyeclose', 'eyesclose', 'closeeyes', 'まばたき'],
    'blink_R': ['blinkr', 'blinkright', 'eyeblinkright', 'rightblink', 'eyeclose r', 'eyecloseright', 'eyesclosedr', 'fcleyecloser',
                'winkr', 'winkright', 'ウィンク右', 'blink', 'eyesclosed', 'eyeclose', 'eyesclose', 'closeeyes', 'まばたき'],
    'eye_smile': ['eyesmile', 'smileeye', 'eyessmile', 'eyehappy', 'happyeyes', 'eyeshappy', 'fcleyejoy', '笑い', 'eyesquint'],
    'eye_angry': ['eyeangry', 'angryeyes', 'eyesangry', 'fcleyeangry', 'じと目'],
    'eye_sad': ['eyesad', 'sadeyes', 'eyessad', 'fcleyesorrow'],
    'eye_surprise': ['eyesurprise', 'eyewide', 'eyeswide', 'surprisedeyes', 'eyewideleft', 'fcleyesurprised', 'びっくり'],
    'eye_narrow': ['eyenarrow', 'eyesnarrow', 'eyehalf', 'halfclosed', 'eyesquint', 'なごみ'],
    'vowel_a': ['a', 'aa', 'vaa', 'vrcvaa', 'visemeaa', 'mtha', 'fclmtha', 'mouth_a', 'あ', 'ah', 'ectrlvaa', 'facsctrlvaa', 'vopen'],
    'vowel_i': ['i', 'ih', 'vih', 'vrcvih', 'visemeih', 'mthi', 'fclmthi', 'い', 'ee', 'ectrlviy', 'ectrlvee', 'facsctrlviy', 'facsctrlvee'],
    'vowel_u': ['u', 'ou', 'vou', 'vrcvou', 'visemeou', 'mthu', 'fclmthu', 'う', 'oo', 'ectrlvuw', 'facsctrlvuw', 'vtighto'],
    'vowel_e': ['e', 'eh', 'veh', 'vrcve', 'vrcveh', 'visemee', 'mthe', 'fclmthe', 'え', 'ectrlveh', 'facsctrlveh'],
    'vowel_o': ['o', 'oh', 'voh', 'vrcvoh', 'visemeoh', 'mtho', 'fclmtho', 'お', 'ectrlvow', 'facsctrlvow'],
    'vowel_n': ['n', 'vrcvpp', 'visemepp', 'ん', 'fclmthsmall', 'ectrlvm', 'facsctrlvm', 'vexplosive', 'mouthclose', 'mouthclosed'],
    'mouth_smile': ['smile', 'mouthsmile', 'happy', 'mouthhappy', 'fclmthjoy', 'にやり', 'にっこり', 'ワ'],
    'mouth_sad': ['frown', 'mouthfrown', 'sad', 'mouthsad', 'fclmthsorrow', '口角下げ'],
    'mouth_angry': ['mouthangry', 'fclmthangry', 'angry', 'anger'],
    'mouth_surprise': ['surprise', 'surprised', 'mouthsurprise', 'fclmthsurprised', 'shock'],
    'kiss': ['kiss', 'pucker', 'mouthpucker', 'lipspucker', 'lipkiss', 'すぼめ'],
    'tongue': ['tongueout', 'tongue', 'ぺろっ', 'てへぺろ'],
    'mouth_open': ['jawopen', 'mouthopen', 'openmouth', 'jaw', 'あ２'],
    'brow_angry': ['browangry', 'angrybrow', 'browsangry', 'browdown', 'browsdown', 'fclbrwangry', '怒り'],
    'brow_worried': ['browworried', 'browsworried', 'browsad', 'browssad', 'worried', 'browinnerup', 'fclbrwsorrow', '困る'],
    'brow_up': ['browup', 'browsup', 'browraise', 'browsraise', 'browraised', 'browsurprise', 'fclbrwsurprised', '上'],
    'blush': ['blush', 'cheekblush', 'redface', '照れ'],
}


def norm(text):
    return re.sub(r'[\s_\-.:()]+', '', str(text)).casefold()


def target_meshes(arm):
    return [o for o in bpy.data.objects if o.type == 'MESH'
            and any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers)]


def guessed_count(keys):
    return max(sum(bool(guess_shape(keys, key, set())) for key in GUESS),
               len(standard_face.units([k.name for k in keys.key_blocks[1:]])))


def face_mesh(arm):
    """The mesh whose shape keys look like expressions: most recognised names, visible first.
    Returns (mesh or None, number of recognised channels)."""
    scored = []
    for obj in target_meshes(arm):
        keys = obj.data.shape_keys
        if keys and len(keys.key_blocks) > 1:
            try:
                visible = obj.visible_get()
            except RuntimeError:
                visible = False
            scored.append(((guessed_count(keys), visible, bool(re.match(r'^(body|head|face)([._ ]|$)', obj.name, re.I)), len(keys.key_blocks)), obj))
    if not scored:
        return None, 0
    score, obj = max(scored, key=lambda item: item[0])
    return obj, score[0]


def driven_shapes(keys):
    """Shape keys that a driver moves (a property of the rig, the jaw): their own keyframes would do nothing."""
    data = keys.animation_data
    return {m.group(1) for d in (data.drivers if data else ()) if not d.mute
            and (m := re.match(r'key_blocks\["(.+)"\]\.value$', d.data_path))}


def all_drivers(arm):
    """Drivers of the rig and of the shapes of its meshes."""
    for owner in [arm, arm.data] + [o.data.shape_keys for o in target_meshes(arm) if o.data.shape_keys]:
        if owner.animation_data:
            yield from owner.animation_data.drivers


def rig_properties(arm):
    """Numeric properties of the rig that move something (the sliders of a converted Daz figure)."""
    read = {v.targets[0].data_path for d in all_drivers(arm) for v in d.driver.variables if v.type == 'SINGLE_PROP'}
    return [k for k in arm.keys() if isinstance(arm[k], float) and f'["{k}"]' in read]


class Handles:
    """What an animator would really grab to move a shape or a slider: follows its drivers back to a property
    or a bone that nothing else moves (Daz sliders, the bones of a face panel)."""

    def __init__(self, arm, keys):
        self.arm, self.keys, self.moved, self.known = arm, keys, {}, {}
        for owner in (arm, arm.data, keys):
            for d in (owner.animation_data.drivers if owner is not None and owner.animation_data else ()):
                if not d.mute:
                    self.moved[owner, d.data_path] = d

    def of(self, kind, name):
        """[(kind, name, axis, amount for 1)], or None when no one can be animated."""
        if (kind, name) not in self.known:
            path = f'key_blocks["{name}"].value' if kind == 'SHAPE' else f'["{name}"]'
            self.known[kind, name] = self.trace(self.keys if kind == 'SHAPE' else self.arm, path, 1.0, 0)
        return self.known[kind, name]

    def trace(self, owner, path, amount, depth):
        d = self.moved.get((owner, path))
        if d is None:
            m = re.match(r'\["(.+)"\]$', path)
            if owner == self.keys and owner is not None:
                return [('SHAPE', path[len('key_blocks["'):-len('"].value')], 'X', amount)]
            if owner == self.arm and m and isinstance(self.arm.get(m.group(1)), float):
                return [('PROP', m.group(1), 'X', amount)]
            m = re.match(r'pose\.bones\["(.+?)"\]\.(location|rotation_euler)\[(\d)\]$', path)
            if owner == self.arm and m and not any((self.arm, f'pose.bones["{m.group(1)}"].{p}') in self.moved
                                                   for p in ('location', 'rotation_euler')):
                move = m.group(2) == 'location'
                return [('BONE', m.group(1), ('L' if move else '') + 'XYZ'[int(m.group(3))],
                         amount * 100 if move else math.degrees(amount))]
            return None
        if depth > 5:
            return None
        points = [tuple(k.co) for k in d.keyframe_points]
        if len(points) >= 2 and points[-1][0] != points[0][0]:      # the driver's own curve may stretch the value
            rise = (points[-1][1] - points[0][1]) / (points[-1][0] - points[0][0])
            if abs(rise) < 1e-6:
                return None
            amount /= rise
        variables = {v.name: v for v in d.driver.variables}
        values = {n: 1.0 if v.type == 'TRANSFORMS' and v.targets[0].transform_type.startswith('SCALE') else 0.0
                  for n, v in variables.items()}
        usable = {}
        for n, v in variables.items():
            goal, turn_or_move = v.targets[0], v.targets[0].transform_type
            if v.type == 'SINGLE_PROP' and goal.id in (self.arm, self.arm.data):
                usable[n] = goal.id, goal.data_path
            elif (v.type == 'TRANSFORMS' and goal.id == self.arm and goal.bone_target in self.arm.pose.bones
                  and goal.transform_space == 'LOCAL_SPACE' and re.match(r'(?:LOC|ROT)_[XYZ]$', turn_or_move)):
                usable[n] = self.arm, (f'pose.bones["{goal.bone_target}"].' + ('location' if turn_or_move[0] == 'L' else 'rotation_euler')
                                       + f'[{"XYZ".index(turn_or_move[-1])}]')
        kind = d.driver.type
        text = (d.driver.expression if kind == 'SCRIPTED' else
                '+'.join(variables) if kind in {'SUM', 'AVERAGE'} or len(variables) == 1 else
                f'{kind.lower()}({",".join(variables)})')
        if kind == 'AVERAGE' and variables:
            text = f'({text})/{len(variables)}'
        while usable:
            try:
                pulls = standard_face.pull(text, values, usable)
            except ValueError:
                return None
            out = [self.trace(*usable[n], amount * move, depth + 1) for n, move in pulls.items()]
            if pulls and all(out):
                return [row for rows in out for row in rows]
            if not pulls:
                return None
            for n in [n for n, rows in zip(pulls, out) if not rows]:
                del usable[n]       # that one goes nowhere: with the next that pulls
        return None


def leading_bones(arm):
    """Bones that others or a driver look at: controls that do something, not decoration nor menus."""
    found = {c.subtarget for pb in arm.pose.bones for c in pb.constraints
             if not c.mute and getattr(c, 'subtarget', '') and getattr(c, 'target', None) == arm}
    found |= {m.group(1) for d in all_drivers(arm) for v in d.driver.variables if v.type == 'SINGLE_PROP'
              and (m := re.match(r'pose\.bones\["(.+?)"\]\.(?:location|rotation|scale)', v.targets[0].data_path))}
    return found | {v.targets[0].bone_target for d in all_drivers(arm) for v in d.driver.variables
                    if v.type == 'TRANSFORMS' and v.targets[0].bone_target}


def guess_exact(names, channel, used):
    lookup = {}
    for name in names:
        lookup.setdefault(norm(name), name)
    for candidate in GUESS.get(channel, []):
        found = lookup.get(norm(candidate))
        if found and (found not in used or channel.startswith('blink')):
            return found
    return ''


NOT_FACE = re.compile(r'uret|anus|vag|genit|labia|clit|penis|shaft|breast|nipple|butt|glute|toe|foot|hand|finger|fist', re.I)


def guess_shape(keys, channel, used, names=None):
    names = [n for n in ([k.name for k in keys.key_blocks[1:]] if names is None else names) if not NOT_FACE.search(n)]
    lookup = {}
    for name in names:
        lookup.setdefault(norm(name), name)
    found = guess_exact(names, channel, used)
    if found:
        return found
    for candidate in GUESS.get(channel, []):
        word = norm(candidate)
        if len(word) < 4:
            continue  # "a", "oh"... only as exact names
        matches = [name for key, name in lookup.items() if word in key and name not in used]
        if len(matches) == 1:
            return matches[0]
    return ''


def bone_tokens(name):
    return {t.lower() for t in re.findall(r'[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+', name)}


def side_of(name):
    """'L', 'R' or None, also for names like BrowOuter.L.001, lHand or LeftEye."""
    for side, word in (('L', 'left'), ('R', 'right')):
        if (re.match(side.lower() + r'[A-Z]', name) or re.search(r'[._ ]' + side + r'(?:[._ ]\d+)?$', name, re.I)
                or word in bone_tokens(name)):
            return side
    return None


AIMERS = {'DAMPED_TRACK', 'TRACK_TO', 'LOCKED_TRACK'}


def driven_bones(arm):
    """Bones whose own drivers would undo a take keyed on them."""
    data = arm.animation_data
    return {m.group(1) for d in (data.drivers if data else ()) if not d.mute
            and (m := re.match(r'pose\.bones\["(.+?)"\]\.(?:rotation|location)', d.data_path))}


def find_bones(arm):
    """Eye and jaw bones that the face can rotate (deform or controls, not trackers). One with drivers is the
    last resort: `turn_rows` animates what moves it."""
    skip = {'lid', 'lids', 'brow', 'lash', 'lashes', 'target', 'track', 'ik', 'ctrl', 'control', 'mch', 'org',
            'socket', 'end', 'nub', 'eyebrow', 'eyelid', 'tgt', 'tracker', 'close', 'closed', 'blink', 'open'}
    eyes, jaw, rank, other_jaw = {}, None, {}, None
    driven, driven_jaw = driven_bones(arm), None
    aimed = {c.subtarget for pb in arm.pose.bones for c in pb.constraints
             if c.type in AIMERS and not c.mute and c.subtarget}
    grip = lambda n: (arm.pose.bones[n].custom_shape is None, 'master' not in bone_tokens(n), len(bone_tokens(n)))
    for bone in arm.data.bones:
        toks = bone_tokens(bone.name)
        if '(drv)' in bone.name or ('eye' in toks and bone.name in aimed):
            continue    # what the eye looks at (Rigify's eye.L) is not the eye
        aims = any(c.type in AIMERS and not c.mute for c in arm.pose.bones[bone.name].constraints)
        if 'eye' in toks and aims:
            toks = toks - {'mch'}       # the bone that turns the eyeball of a Rigify face
        if bone.name in driven and toks & {'jaw', 'jawbone'} and not toks & {'mch', 'org', 'end', 'ret'} and side_of(bone.name) is None:
            driven_jaw = driven_jaw or bone.name
        if bone.name in driven and 'eye' not in toks:
            continue
        if toks & {'jaw', 'jawbone'} and not toks & {'mch', 'org', 'def', 'ik', 'target', 'end', 'ret', 'track'} and side_of(bone.name) is None:
            best = grip(bone.name)
            if other_jaw is None or best < other_jaw[0]:
                other_jaw = best, bone.name
        if toks & skip:
            continue
        side = ('L' if re.search(r'(^l(?=[A-Z])|[._ ]l$|left)', bone.name, re.I) else
                'R' if re.search(r'(^r(?=[A-Z])|[._ ]r$|right)', bone.name, re.I) else None)
        if ('eye' in toks or 'eyeball' in toks) and side:
            # The bone that aims at a target is the eyeball; its parent may carry the eyelids too.
            score = 3 if bone.name in driven else 0 if aims else 2 if 'def' in toks else 1
            if side not in eyes or score < rank[side]:
                eyes[side], rank[side] = bone.name, score
        elif not toks & {'def', 'ret'} and 'jaw' in toks and side_of(bone.name) is None and jaw is None:
            jaw = bone.name  # one jaw in the middle, not cheek helpers like JawClench.L
    if other_jaw and (jaw is None or (other_jaw[0] < grip(jaw) and not other_jaw[0][0])):
        jaw = other_jaw[1]      # the control that an animator would grab
    return eyes, jaw or driven_jaw


def turn_rows(arm, handles, name, axis, degrees):
    """[(kind, shape, bone, axis, amount)] that turn an eye or a jaw: the bone itself or, when drivers hold it,
    the target it looks at or the slider behind its drivers."""
    letter, amount = turn(arm, name, axis, degrees)
    driven, bones = driven_bones(arm), arm.data.bones

    def pushed(goal, pivot):
        """The control that is looked at travels so that what looks at it turns that much."""
        ahead = bones[goal].head_local - bones[pivot].head_local
        side, cm = move(arm, goal, axis.cross(ahead).normalized(), ahead.length * math.tan(math.radians(abs(degrees))))
        return [('BONE', '', goal, side, round(cm if degrees > 0 else -cm, 3))]

    if name not in driven:
        # Auto-Rig Pro's c_jawbone.x opens the mouth by moving: the jaw looks at it.
        looks = next((pb.name for pb in arm.pose.bones for c in pb.constraints
                      if c.type in AIMERS and not c.mute and c.subtarget == name and c.target == arm
                      and not any(p.name == name for p in pb.bone.parent_recursive)
                      and (bones[name].head_local - pb.bone.head_local).length > 1e-4), None)
        return pushed(name, looks) if looks else [('BONE', '', name, letter, amount)]
    for c in arm.pose.bones[name].constraints:
        if c.type in AIMERS and not c.mute and c.target == arm and c.subtarget in bones and c.subtarget not in driven:
            return pushed(c.subtarget, name)
    found = handles.trace(arm, f'pose.bones["{name}"].rotation_euler[{"XYZ".index(letter)}]', math.radians(amount), 0)
    return [(kind, '' if kind == 'BONE' else goal, goal if kind == 'BONE' else '', where, round(much, 4))
            for kind, goal, where, much in found or []]


CONTROL_WORDS = {'ctrl', 'control', 'ctl', 'master', 'mstr'}


def face_controls(arm):
    """Control bones of a face moved by bones instead of shape keys, recognised by name:
    blink (one for both eyes or one per eye), mouth master, mouth corners, brows, tongue.
    Bones that copy another bone's position are left out: they follow, they don't lead."""
    found = {'blink': {}, 'mouth': None, 'corner': {}, 'brow': {'L': [], 'R': []}, 'tongue': None,
             'lids': {s: {'up': [], 'down': []} for s in 'LR'}}
    corner_rank, lips, leading = {}, {'L': [], 'R': []}, leading_bones(arm)
    crease = {'cheek', 'nose', 'crease', 'nasolabial', 'below', 'offset', 'retain'}
    for bone in arm.data.bones:
        name = bone.name
        toks = bone_tokens(name)
        if toks & {'mch', 'org', 'def'}:
            continue
        lid = toks & {'lid', 'lids', 'eyelid', 'eyelids'}
        if any(not c.mute and c.type in {'COPY_LOCATION', 'COPY_TRANSFORMS', 'CHILD_OF', 'ARMATURE'}
               and not (lid and c.influence < .55 and not bone_tokens(getattr(c, 'subtarget', '')) & lid)
               for c in arm.pose.bones[name].constraints):
            continue
        side = side_of(name)
        if '(drv)' in name:
            continue
        if lid and side and not toks & {'offset', 'twk', 'crease'}:
            place = ('up' if toks & {'t', 'top', 'up', 'upper'} else
                     'down' if toks & {'b', 'bot', 'bottom', 'low', 'lower', 'down'} else None)
            if place and not any(not c.mute and c.type == 'COPY_ROTATION' and bone_tokens(getattr(c, 'subtarget', '')) & lid
                                 for c in arm.pose.bones[name].constraints):
                found['lids'][side][place].append(name)
            continue
        if side and toks & {'lip', 'lips', 'mouth'} and not toks & crease:
            lips[side].append(name)
        rank = None
        closes = 'blink' in toks or (toks & {'eye', 'eyes'} and toks & {'close', 'closed', 'closer'})
        if closes and name in leading and 'menu' not in toks:
            found['blink'].setdefault(side, name)
        elif ('mouth' in toks and toks & CONTROL_WORDS and side is None
              and not toks & {'up', 'upper', 'low', 'lower', 'top', 'bottom', 'corner'}):
            # "mouth_ctrl" leads; longer names (mouth_str_ctrl) are partial handles.
            if found['mouth'] is None or len(toks) < len(bone_tokens(found['mouth'])):
                found['mouth'] = name
        elif ('corner' in toks and toks & {'mouth', 'lip', 'lips'} and side
              and not toks & ({'low', 'lower', 'up', 'upper', 'copy', 'maxi', 'jaw'} | crease)):
            rank = 0 if 'mouth' in toks else 1
        elif 'lips' in toks and side and not toks & ({'t', 'b', 'top', 'bot', 'up', 'upper', 'low', 'lower', 'roll'} | crease):
            rank = 1    # Rigify's lips.L and Auto-Rig Pro's c_lips_smile.l are the corners
        elif {'lip', 'end'} <= toks and side and not toks & crease:
            rank = 1    # lip_end.L.001 of the new Rigify faces
        if rank is not None:
            rank = rank, len(toks)
            if side not in found['corner'] or rank < corner_rank[side]:
                found['corner'][side], corner_rank[side] = name, rank
        elif toks & {'brow', 'brows', 'eyebrow'} and side and not toks & {'mid', 'middle', 'center', 'centre'}:
            found['brow'][side].append(name)
        elif 'tongue' in toks and toks & CONTROL_WORDS:
            found['tongue'] = found['tongue'] or name
    for side, names in lips.items():
        if side not in found['corner'] and len(names) >= 2:     # no name says corner: the one farthest from the middle
            spread = [abs(arm.data.bones[n].head_local.x) for n in names]
            if max(spread) > 1.3 * min(spread):
                found['corner'][side] = names[spread.index(max(spread))]
    for side, names in found['brow'].items():       # Rigify's brow.B is the skin under the brow, not the brow
        top = [n for n in names if 't' in bone_tokens(n)]
        if top:
            found['brow'][side] = [n for n in names if 'b' not in bone_tokens(n)]
    for places in found['lids'].values():
        for place, names in places.items():         # one control that moves the whole lid beats its points
            whole = [n for n in names if sum(
                not c.mute and c.type in {'ACTION', 'TRANSFORM', 'COPY_ROTATION'} and getattr(c, 'subtarget', '') == n
                for pb in arm.pose.bones for c in pb.constraints) >= 2]
            if whole:
                places[place] = whole[:1]
    return found


def lid_rows(arm, controls, eyes, sides='LR'):
    """(channel, bone, axis, amount) of eyelids without a blink control: points along the lid that travel to the
    other lid (Rigify), or lids that turn around the eye (Auto-Rig Pro, Daz)."""
    bones, u = arm.data.bones, face_unit(arm, eyes)
    up, left, forward = character_axes(arm, eyes)
    flat = lambda v: v - left * v.dot(left)
    out = []
    shares = (('eye_smile', .5), ('eye_narrow', .4), ('eye_shy', .3), ('eye_angry', .25), ('eye_sad', .25), ('eye_surprise', -.2))
    for side in sides:
        tops, lows = controls['lids'][side]['up'], controls['lids'][side]['down']
        if not tops or side not in eyes:
            continue
        center = bones[eyes[side]].head_local
        radius = min((bones[n].tail_local - center).length for n in tops + lows)
        hung = lambda names: [n for n in names if not any(p.name in names for p in bones[n].parent_recursive)]
        roots = hung(tops) + hung(lows)
        turns = [n for n in roots if (bones[n].head_local - center).length < max(.13 * u, .4 * radius)]
        if len(turns) > len(roots) / 2:
            tops, lows = hung(tops), hung(lows)     # a lid that hangs from another lid turns with it
            aim = lambda names: sum((flat(bones[n].tail_local - center).normalized() for n in names), Vector())
            gap = math.degrees(aim(tops).angle(aim(lows), .6)) if lows and aim(tops).length > 1e-6 and aim(lows).length > 1e-6 else 35.0
            for n in tops:
                axis, degrees = turn(arm, n, left, max(15.0, min(70.0, gap)) * (.9 if lows else 1))
                out.append((f'blink_{side}', n, axis, round(degrees, 2)))
                out += [(channel, n, axis, round(degrees * share, 2)) for channel, share in shares]
            for n in lows:
                axis, degrees = turn(arm, n, left, -.1 * max(15.0, min(70.0, gap)))
                out.append((f'blink_{side}', n, axis, round(degrees, 2)))
            continue
        across = lambda n: bones[n].head_local.dot(left)
        rail = sorted(lows, key=across)

        def below(n):
            """The point of the lower lid under an upper one."""
            x, spots = across(n), [bones[m].head_local for m in rail]
            for a, b, m, k in zip(spots, spots[1:], rail, rail[1:]):
                if across(m) <= x <= across(k) and across(k) - across(m) > 1e-6:
                    return a.lerp(b, (x - across(m)) / (across(k) - across(m)))
            return min(spots, key=lambda p: abs(p.dot(left) - x)) if spots else bones[n].head_local - up * .18 * u

        goes = {}
        for n in sorted(tops, key=lambda n: len(bones[n].parent_recursive)):
            way = flat(below(n) - bones[n].head_local)
            # the corners of the eye stay: what is above the lower lid or has none under it
            if way.dot(up) >= 0 or (rail and not across(rail[0]) - .03 * u < across(n) < across(rail[-1]) + .03 * u):
                way = Vector()
            goes[n] = way
            carried = next((goes[p.name] for p in bones[n].parent_recursive if p.name in goes), Vector())
            way = way - carried     # what its own parent already moves
            if way.length < .02 * u:
                continue
            for c in arm.pose.bones[n].constraints:     # a point tied to the eye without offset loses part of its way
                if c.type == 'COPY_LOCATION' and not c.mute and not c.use_offset and c.influence < .55:
                    way = way / (1 - c.influence)
            axes = arm.data.bones[n].matrix_local.to_3x3() if bones[n].use_local_location else Matrix.Identity(3)
            parts = [(abs(way.dot(axes.col[i])), 'L' + 'XYZ'[i], way.dot(axes.col[i]) * 90) for i in range(3)]
            for size, axis, cm in parts:
                if size > .1 * way.length:
                    out.append((f'blink_{side}', n, axis, round(cm, 3)))
            _, axis, cm = max(parts)
            out += [(channel, n, axis, round(cm * share, 3)) for channel, share in shares]
    return out


def face_unit(arm, eyes):
    """Distance between the eyes: the size of the face, for movements that suit any rig."""
    if 'L' in eyes and 'R' in eyes:
        distance = (arm.data.bones[eyes['L']].head_local - arm.data.bones[eyes['R']].head_local).length
        if distance > 1e-4:
            return distance
    return .06


def face_center(arm, eyes):
    if 'L' in eyes and 'R' in eyes:
        return (arm.data.bones[eyes['L']].head_local + arm.data.bones[eyes['R']].head_local) / 2
    return Vector()


def character_axes(arm, eyes):
    """The character's up, left and forward in armature space. Up comes from the world, left
    from its eyes, so a character turned in the scene or an FBX rig still gets its own axes."""
    to_armature = arm.matrix_world.to_3x3().inverted_safe()
    up = (to_armature @ Vector((0, 0, 1))).normalized()
    left = Vector()
    if 'L' in eyes and 'R' in eyes:
        left = arm.data.bones[eyes['L']].head_local - arm.data.bones[eyes['R']].head_local
        left -= up * left.dot(up)
    if left.length < 1e-6:
        left = to_armature @ Vector((1, 0, 0))
        left -= up * left.dot(up)
    left.normalize()
    return up, left, left.cross(up)


def turn(arm, name, axis, degrees):
    """Table row values ('X'|'Y'|'Z', degrees) that turn a bone `degrees` around `axis`
    (armature space, right-hand rule), using the bone's own axis closest to it."""
    axes = arm.data.bones[name].matrix_local.to_3x3().normalized()
    dots = [axes.col[i].dot(axis) for i in range(3)]
    i = max(range(3), key=lambda k: abs(dots[k]))
    return 'XYZ'[i], degrees if dots[i] > 0 else -degrees


def move(arm, name, direction, distance):
    """Table row values ('LX'|'LY'|'LZ', centimetres) that move a bone `distance` along
    `direction` (armature space), using the bone's own axis closest to it."""
    bone = arm.data.bones[name]
    if bone.use_local_location:
        axes = bone.matrix_local.to_3x3()
    else:
        axes = bone.parent.matrix_local.to_3x3() if bone.parent else Matrix.Identity(3)
    dots = [axes.col[i].dot(direction) for i in range(3)]
    i = max(range(3), key=lambda k: abs(dots[k]))
    return 'L' + 'XYZ'[i], math.copysign(distance * 100, dots[i])


def limit_along(arm, name, axis, sign):
    """How far the rig itself lets the bone move on that axis and side (metres), if it says."""
    a = axis[-1].lower()
    for c in arm.pose.bones[name].constraints:
        if c.type == 'LIMIT_LOCATION' and not c.mute and c.owner_space == 'LOCAL':
            if sign > 0 and getattr(c, f'use_max_{a}'):
                return abs(getattr(c, f'max_{a}')) or None
            if sign < 0 and getattr(c, f'use_min_{a}'):
                return abs(getattr(c, f'min_{a}')) or None
    # A control that plays actions (eyelids) says where each one ends.
    ends = [abs(c.max) for pb in arm.pose.bones for c in pb.constraints
            if c.type == 'ACTION' and not c.mute and c.target == arm and c.subtarget == name
            and c.target_space == 'LOCAL' and c.transform_channel == 'LOCATION_' + a.upper()
            and c.max * sign > 0 and abs(c.min) < 1e-6]
    return statistics.median(ends) if ends else None


def control_rows(arm, controls, eyes):
    """(channel, bone, axis, amount) rows for a face moved by control bones. Directions come
    from each bone's axes, sizes from the distance between the eyes, and the rig's own limits
    are kept (a control for blinking can close the eyes 1 cm down)."""
    bones = arm.data.bones
    u = face_unit(arm, eyes)
    up, left, forward = character_axes(arm, eyes)
    down, center = -up, face_center(arm, eyes)
    rows = []

    def add(channel, name, direction, distance):
        axis, amount = move(arm, name, direction, distance)
        rows.append((channel, name, axis, round(amount, 3)))

    def reach(name, direction, default):
        axis, amount = move(arm, name, direction, 1.0)
        return limit_along(arm, name, axis, 1 if amount > 0 else -1) or default

    blink = controls['blink']
    lids = {side: blink[side] for side in ('L', 'R') if side in blink}
    if len(lids) < 2 and None in blink:
        lids = {'L': blink[None], 'R': blink[None]}
    distinct = sorted(set(lids.values()))
    shared = len(distinct) == 1 and len(lids) == 2  # one control for both eyes: a wink half-closes them
    for side, name in lids.items():
        add(f'blink_{side}', name, down, reach(name, down, .18 * u) * (.5 if shared else 1))
    for name in distinct:
        close = reach(name, down, .18 * u)
        for channel, share in (('eye_smile', .6), ('eye_narrow', .4), ('eye_shy', .3), ('eye_angry', .25),
                               ('eye_sad', .25)):
            add(channel, name, down, close * share)
        add('eye_surprise', name, up, reach(name, up, .1 * u) * .6)

    mouth = controls['mouth']
    if mouth:
        add('mouth_open', mouth, down, min(.65 * u, reach(mouth, down, .65 * u)))

    for side, name in sorted(controls['corner'].items()):
        out = left if (bones[name].head_local - center).dot(left) >= 0 else -left
        for channel, direction, share in (
                ('vowel_i', out, .06), ('vowel_u', -out, .09), ('vowel_u', forward, .03), ('vowel_e', out, .04),
                ('vowel_o', -out, .06), ('mouth_smile', up, .09), ('mouth_smile', out, .03), ('mouth_sad', down, .07),
                ('mouth_angry', down, .04), ('mouth_angry', out, .03), ('mouth_surprise', -out, .05),
                ('kiss', -out, .12), ('kiss', forward, .04)):
            add(channel, name, direction, share * u)

    for side in ('L', 'R'):
        names = controls['brow'][side]
        if not names:
            continue
        # In a brow with a hierarchy only its top control raises it whole (moving every
        # level would add up), and its innermost control frowns.
        brow = {b.name for b in bones if bone_tokens(b.name) & {'brow', 'brows', 'eyebrow'}}
        top = [n for n in names if not any(p.name in brow for p in bones[n].parent_recursive)]
        handles = names
        if top and len(top) < len(names):
            handles = [n for n in names if bone_tokens(n) & {'ctrl', 'control', 'ctl'}] or top
            names = top
        inner = min(handles, key=lambda n: abs((bones[n].head_local - center).dot(left)))
        inward = -left if (bones[inner].head_local - center).dot(left) >= 0 else left
        for name in names:
            add('brow_up', name, up, .07 * u)
        add('brow_worried', inner, up, .07 * u)
        add('brow_angry', inner, down, .05 * u)
        add('brow_angry', inner, inward, .03 * u)
        for name in names:
            if name != inner:
                add('brow_smug', name, up, .05 * u)
        add('brow_flat', inner, down, .03 * u)

    if controls['tongue']:
        add('tongue', controls['tongue'], forward, .45 * u)
    rows += lid_rows(arm, controls, eyes, [side for side in 'LR' if side not in lids])
    return rows


ORDER = {key: index for index, (key, _, _) in enumerate(CHANNELS)}


def add_row(table, channel, kind, shape='', bone='', axis='X', amount=1.0):
    """New row placed after the other rows of its channel, so the table stays grouped."""
    row = table.add()
    row.channel, row.kind, row.shape, row.bone, row.axis, row.amount = channel, kind, shape, bone, axis, amount
    last = len(table) - 1
    place = next((i for i, other in enumerate(table) if ORDER.get(other.channel, 99) > ORDER[channel]), last)
    if place < last:
        table.move(last, place)
    return table[place]


def raven_controls(arm):
    # Identify the rig even after appending or renaming it.
    return all(n in arm.pose.bones for n in ('LM', 'LL', 'bip_head')) and all(
        prefix + side in arm.pose.bones for side in ('L', 'R')
        for prefix in ('ELU_', 'ELL_', 'EB_', 'EB1_', 'EB2_', 'EB3_', 'LL1_', 'LU1_', 'LCL_', 'LCU_'))


def raven_table(arm):
    # Several meshes carry copies of the same shape names. Drive the actual
    # weighted facial bones, never the copied keys on clothing.
    table = arm.kkbridge_cara
    up = Vector((0, 0, 1))
    unit = (arm.data.bones['EB_L'].head_local - arm.data.bones['EB_R'].head_local).length

    def lift(channel, name, fraction):
        axis, amount = move(arm, name, up, unit * abs(fraction))
        add_row(table, channel, 'BONE', bone=name, axis=axis, amount=amount if fraction > 0 else -amount)

    lift('mouth_open', 'LL', -.20)
    lift('mouth_open', 'LM', .04)
    for side in ('L', 'R'):
        for prefix, degrees in (('ELU_', 20), ('ELL_', -9)):
            add_row(table, 'blink_' + side, 'BONE', bone=prefix + side, axis='X', amount=degrees)
        lift('mouth_open', 'LL1_' + side, -.14)
        lift('mouth_open', 'LU1_' + side, .03)
        for prefix in ('LCL_', 'LCU_'):
            lift('mouth_smile', prefix + side, .065)
            lift('mouth_sad', prefix + side, -.055)
        for i, amount in enumerate((.075, .018, -.025), 1):
            name = f'EB{i}_{side}'
            lift('brow_worried', name, amount)
            lift('brow_angry', name, -amount)
            lift('brow_up', name, .08)
        for channel, axis, degrees in (('gaze_x', up, -30), ('gaze_y', Vector((1, 0, 0)), 10)):
            name = 'EB_' + side
            key, value = turn(arm, name, axis, degrees)
            add_row(table, channel, 'BONE', bone=name, axis=key, amount=value)
    return {'shapes': 0, 'moves': len(table), 'eyes': 2, 'mouth': 'LL'}


def ensure_table(arm):
    rows = arm.kkbridge_cara
    if not rows:
        fill_table(arm)
    elif raven_controls(arm):
        # Upgrade only the old automatic table. Keep user edits intact.
        old = {'blink_L': 'Blink', 'blink_R': 'Blink', 'mouth_smile': 'Smile', 'brow_up': 'BrowRaise'}
        if (len(rows) == len(CHANNELS) - 2 and
                {r.channel for r in rows} == set(ORDER) - {'gaze_x', 'gaze_y'} and
                all(r.kind == 'SHAPE' and r.shape == old.get(r.channel, '') and
                    r.amount == (.5 if r.channel.startswith('blink_') else 1.) for r in rows)):
            fill_table(arm)


def fill_table(arm):
    """Default table. A face with expression shape keys gets one shape row per channel
    (guessed when possible). A face moved by control bones gets their movements.
    The eyes look around with their bones."""
    table = arm.kkbridge_cara
    table.clear()
    mesh, recognised = face_mesh(arm)
    if raven_controls(arm):
        arm.kkbridge_cara_mesh = mesh
        return raven_table(arm)
    eyes, jaw = find_bones(arm)
    controls = face_controls(arm)
    lids = any(places['up'] for places in controls['lids'].values())
    bone_face = bool(controls['blink'] or controls['mouth'] or controls['corner'] or lids)
    use_shapes = mesh is not None and (recognised > 0 or not bone_face)
    rows, guessed, filled = [], 0, set()
    keys = mesh.data.shape_keys if use_shapes else None
    # What a driver moves is animated where the driver looks: the sliders of the rig, or its bones.
    handles = Handles(arm, keys)
    free = [k.name for k in keys.key_blocks[1:] if handles.of('SHAPE', k.name)] if keys else []
    sliders = [name for name in rig_properties(arm) if handles.of('PROP', name)]
    by_slider, by_shape = standard_face.units(sliders), standard_face.units(free)
    standard, kind = ((by_slider, 'PROP') if standard_face.is_standard(by_slider) else
                      (by_shape, 'SHAPE') if standard_face.is_standard(by_shape) else ({}, ''))
    part = {name for sides in standard.values() for some in sides.values() for name, _ in some}
    used, exact = set(), {}
    for channel, _, _ in CHANNELS:      # whole names first: "Brow Angry" belongs to the brows, not to the angry mouth
        exact[channel] = [(name, how, 1.0) for how, names in (('SHAPE', free), ('PROP', sliders))
                          if (name := guess_exact([n for n in names if n not in part], channel, used))][:1]
        used |= {name for name, _, _ in exact[channel]}
    for channel, _, _ in CHANNELS:
        if channel in ('gaze_x', 'gaze_y'):
            continue
        found = exact[channel]
        if not found and standard:
            found = [(name, kind, amount) for name, amount in standard_face.rows(standard, channel)]
        if not found and keys and (not standard or channel in ('tongue', 'blush')):
            found = [(name, 'SHAPE', 1.0) for name in [guess_shape(keys, channel, used, free)] if name]
        if found:
            filled.add(channel)
            guessed += 1
            used |= {name for name, _, _ in found} if not standard or found[0][0] not in part else set()
            for name, how, amount in found:
                for real, target, axis, one in handles.of(how, name):
                    bone = real == 'BONE'
                    rows.append((channel, real, '' if bone else target, target if bone else '', axis, round(one * amount, 4)))
    # Only one key closes both eyes: each eye moves half, so a wink half-closes them.
    closes = [[row for row in rows if row[0] == f'blink_{s}'] for s in 'LR']
    if all(len(c) == 1 for c in closes) and closes[0][0][1:] == closes[1][0][1:] and not standard.get('blink'):
        rows = [(*row[:5], row[5] / 2) if row[0].startswith('blink') else row for row in rows]
    moves = 0
    if bone_face:
        by_bone = [row for row in control_rows(arm, controls, eyes) if row[0] not in filled]
        rows += [(channel, 'BONE', '', bone, axis, amount) for channel, bone, axis, amount in by_bone]
        filled |= {row[0] for row in by_bone}
        moves = len(by_bone)
    if use_shapes:      # what nobody moves stays in sight, empty, to be filled by hand
        rows += [(key, 'SHAPE', '', '', 'X', 1.0) for key, _, _ in CHANNELS
                 if key not in filled and key not in ('gaze_x', 'gaze_y')
                 and not (key == 'mouth_open' and jaw and not controls['mouth'])]
    arm.kkbridge_cara_mesh = mesh if any(row[1] == 'SHAPE' for row in rows) else None
    up, left, _ = character_axes(arm, eyes)
    for side in ('L', 'R'):
        if side in eyes:
            # Measured on KKBridge's own eye capture (chikadance, both eyes, r 0.97-0.99): gaze_x 1
            # turns the eyes about 30° to the character's right (around "up", negative), gaze_y 1
            # about 10° down (around "left", positive).
            rows += [('gaze_x', *row) for row in turn_rows(arm, handles, eyes[side], up, -GAZE_TURN[0])]
            rows += [('gaze_y', *row) for row in turn_rows(arm, handles, eyes[side], left, GAZE_TURN[1])]
    if jaw and not controls['mouth'] and 'mouth_open' not in filled:
        rows += [('mouth_open', *row) for row in turn_rows(arm, handles, jaw, left, 20.0)]  # chin down
    rows.sort(key=lambda row: ORDER[row[0]])
    for channel, kind, shape, bone, axis, amount in rows:
        row = table.add()
        row.channel, row.kind, row.shape, row.bone, row.axis, row.amount = channel, kind, shape, bone, axis, amount
    return {'shapes': guessed, 'moves': moves, 'eyes': len(eyes),
            'mouth': controls['mouth'] or (jaw if 'mouth_open' not in filled else '')}


def gaps(arm):
    """Labels of the gestures that show most and that no row of the table moves."""
    moved = {row.channel for row in arm.kkbridge_cara if (row.bone if row.kind == 'BONE' else row.shape)}
    main = ('blink_L', 'blink_R', 'mouth_open', 'mouth_smile', 'brow_up', 'gaze_x')
    return [LABELS[key].lower() for key in main if key not in moved]


# ---------------------------------------------------------------- reading the take

def material_baseline(export_folder, renderer):
    """Rest _MainTex offset/scale of an iris material, from KK_MaterialData.json."""
    path = Path(export_folder) / 'KK_MaterialData.json' if export_folder else None
    if not path or not path.is_file():
        return None
    for material in json.loads(path.read_text(encoding='utf-8-sig')):
        name = material.get('MaterialName', '')
        if renderer.lower().rstrip('0123456789') not in name.lower() and 'hitomi' not in name.lower():
            continue
        for item in material.get('ShaderPropNames', []):
            parts = item.split()
            if len(parts) == 3 and parts[0] == '_MainTex_ST':
                values = material['ShaderPropTextureValues'][int(parts[2])]
                return (values['x'], values['y']), (values['z'], values['w'])
    return None


def channel_frames(doc, export_folder=None, closed_smile=False):
    """Per channel, one value per frame (0..1; gaze in texture units)."""
    samples = doc['samples']
    meshes = [(i, m) for i, m in enumerate(doc['meshes']) if m.get('name') in ('cf_O_face', 'cf_O_mayuge')]
    compiled = [(key, [(re.compile(rx), w) for rx, w in rules]) for key, _, rules in CHANNELS if rules]
    opening = re.compile(MOUTH + r'(.+)_op$')
    iris = [(i, m) for i, m in enumerate(doc['materials']) if m.get('role') == 'iris']
    base = {}
    for i, meta in iris:
        found = material_baseline(export_folder, meta.get('renderer', ''))
        first = next((s['materials'][i] for s in samples if s['materials'][i]), None)
        tex = (first or {}).get('textures', {}).get('_MainTex')
        base[i] = found or ((0.0, 0.0), tuple(tex['scale']) if tex else (1.0, 1.0))
    values = {key: [] for key, _, _ in CHANNELS}
    smiles = []
    for sample in samples:
        weights = {}
        for index, meta in meshes:
            state = sample['meshes'][index]
            if not state.get('visible', True):
                continue
            for name, weight in zip(meta['shapes'], state['weights']):
                weights.setdefault(name, weight)
        # egao_op already draws closed crescents. Other smile variants can
        # keep the eyes open. Apply after subtracting the resting blink.
        smiles.append(min(1., weights.get('eye_face.f00_egao_op', 0.) + weights.get('eye_face.f00_egao_cl', 0.)))
        for key, rules in compiled:
            total = sum(w * weight for name, weight in weights.items() for rx, w in rules if rx.match(name))
            values[key].append(min(1.0, total))
        values['mouth_open'].append(min(1.0, sum(OPENING.get(m.group(1), .15) * weight
                                                 for name, weight in weights.items() if (m := opening.match(name)))))
        gx, gy, count = 0.0, 0.0, 0
        for index, meta in iris:
            row = sample['materials'][index]
            tex = (row or {}).get('textures', {}).get('_MainTex')
            if not tex:
                continue
            (bx, by), (sx, sy) = base[index]
            gx += (tex['offset'][0] - bx) / (sx or 1.0)
            gy += (tex['offset'][1] - by) / (sy or 1.0)
            count += 1
        # Koikatsu's iris moves about ±0.1 of its texture: that range becomes ±1.
        values['gaze_x'].append(gx / count / GAZE_RANGE if count else 0.0)
        values['gaze_y'].append(gy / count / GAZE_RANGE if count else 0.0)
        values['blush'].append(float(sample.get('status', {}).get('hohoAkaRate', 0) or 0))
    # Koikatsu's anime eyes rest partly closed (eyesOpenMax 0.84 puts "closed" at 0.2-0.35 all
    # the take). The target's eye is open at rest, so a blink is the closing beyond the take's
    # usual openness. Capped at 0.4: eyes kept shut on purpose (asleep) stay shut.
    for key in ('blink_L', 'blink_R'):
        usual = min(.4, statistics.median(values[key])) if values[key] else 0.0
        if usual > .01:
            values[key] = [max(0.0, (v - usual) / (1 - usual)) for v in values[key]]
        if closed_smile:
            values[key] = [max(v, min(1., smile / .6)) for v, smile in zip(values[key], smiles)]
    return values


# ---------------------------------------------------------------- applying

TRACKERS = {'DAMPED_TRACK', 'TRACK_TO', 'LOCKED_TRACK', 'COPY_ROTATION', 'IK', 'CHILD_OF'}


def bake(context, arm, doc, export_folder, new_channelbag, write_curve, remember_action):
    """Write the face of the take on `arm` following its table. Returns the state to undo it."""
    ensure_table(arm)
    values = channel_frames(doc, export_folder, closed_smile=raven_controls(arm))
    frames = len(doc['samples'])
    state = {'keys': [], 'pose': {}, 'muted': [], 'created_actions': [], 'rig_action': None}
    mesh = arm.kkbridge_cara_mesh
    keys = mesh.data.shape_keys if mesh is not None and mesh.data.shape_keys else None
    shapes, bones, sliders = {}, {}, {}
    for row in arm.kkbridge_cara:
        if row.channel not in values:
            continue
        if row.kind == 'SHAPE' and keys and row.shape in keys.key_blocks:
            shapes.setdefault(row.shape, []).append((row.channel, row.amount))
        elif row.kind == 'BONE' and row.bone in arm.pose.bones:
            bones.setdefault(row.bone, []).append((row.channel, row.axis, row.amount))
        elif row.kind == 'PROP' and isinstance(arm.get(row.shape), float):
            sliders.setdefault(row.shape, []).append((row.channel, row.amount))

    def total(sources, low, high):
        return [max(low, min(high, sum(amount * values[channel][f] for channel, amount in sources))) for f in range(frames)]

    if shapes:
        state['keys'] = [mesh.name, remember_action(keys), {k.name: k.value for k in keys.key_blocks}]
        action, bag = new_channelbag(keys, 'KEY', f"{doc.get('_take', 'Take')} · face {mesh.name}")
        state['created_actions'].append(action.name)
        for name, sources in shapes.items():
            block = keys.key_blocks[name]
            low, high = block.slider_min, block.slider_max
            write_curve(bag, block.path_from_id('value'), 0, total(sources, low, high))
        # lashes, tears, tongue or brows on their own meshes carry the same shapes
        for other in target_meshes(arm):
            more = other.data.shape_keys
            if more is None or more == keys or any(more.name == saved[0] for saved in state.get('more_keys', [])):
                continue
            same = [n for n in shapes if n in more.key_blocks and n not in driven_shapes(more)]
            if not same:
                continue
            state.setdefault('more_keys', []).append([more.name, remember_action(more), {n: more.key_blocks[n].value for n in same}])
            action, bag = new_channelbag(more, 'KEY', f"{doc.get('_take', 'Take')} · face {other.name}")
            state['created_actions'].append(action.name)
            for name in same:
                block = more.key_blocks[name]
                write_curve(bag, block.path_from_id('value'), 0, total(shapes[name], block.slider_min, block.slider_max))
    if bones or sliders:
        state['rig_action'] = remember_action(arm)
        action, bag = new_channelbag(arm, 'OBJECT', f"{doc.get('_take', 'Take')} · face {arm.name}")
        state['created_actions'].append(action.name)
        state['sliders'] = {name: arm[name] for name in sliders}
        for name, sources in sliders.items():
            limits = arm.id_properties_ui(name).as_dict()
            write_curve(bag, f'["{bpy.utils.escape_identifier(name)}"]', 0,
                        total(sources, max(-1.0, limits.get('min', -1.0)), min(1.0, limits.get('max', 1.0))))
        for name, sources in bones.items():
            pb = arm.pose.bones[name]
            state['pose'][name] = [pb.rotation_mode, list(pb.location), list(pb.rotation_quaternion),
                                   list(pb.rotation_euler), list(pb.rotation_axis_angle)]
            turns = [(channel, axis, amount) for channel, axis, amount in sources if axis in ('X', 'Y', 'Z')]
            moves = [(channel, axis[1], amount) for channel, axis, amount in sources if axis in ('LX', 'LY', 'LZ')]
            if turns:
                # Turned by the take: trackers (the eyes' Damped Track...) would undo it.
                for constraint in pb.constraints:
                    if not constraint.mute and constraint.type in TRACKERS:
                        constraint.mute = True
                        state['muted'].append([name, constraint.name])
                pb.rotation_mode = 'QUATERNION'
                rotations, previous = [], None
                for f in range(frames):
                    angles = [0.0, 0.0, 0.0]
                    for channel, axis, degrees in turns:
                        angles['XYZ'.index(axis)] += math.radians(degrees) * values[channel][f]
                    q = Euler(angles, 'XYZ').to_quaternion()
                    if previous is not None:
                        q.make_compatible(previous)
                    previous = q
                    rotations.append(q)
                for i in range(4):
                    write_curve(bag, pb.path_from_id('rotation_quaternion'), i, [q[i] for q in rotations])
            if moves:
                # Moved controls keep their own limits and constraints (Blink, mouth_ctrl).
                for axis in sorted({axis for _, axis, _ in moves}):
                    i = 'XYZ'.index(axis)
                    write_curve(bag, pb.path_from_id('location'), i,
                                [sum(cm / 100 * values[channel][f] for channel, a, cm in moves if a == axis)
                                 for f in range(frames)])
    state['summary'] = {'shapes': len(shapes) + len(sliders), 'bones': len(bones)}
    return state


def unbake(arm, state, restore_action):
    if state.get('keys'):
        name, saved, previous = state['keys']
        mesh = bpy.data.objects.get(name)
        keys = mesh.data.shape_keys if mesh is not None else None
        if keys is not None:
            restore_action(keys, saved)
            for key_name, value in previous.items():
                if key_name in keys.key_blocks:
                    keys.key_blocks[key_name].value = value
    for name, saved, previous in state.get('more_keys', []):
        keys = bpy.data.shape_keys.get(name)
        if keys is not None:
            restore_action(keys, saved)
            for key_name, value in previous.items():
                if key_name in keys.key_blocks:
                    keys.key_blocks[key_name].value = value
    if state.get('rig_action') is not None:
        restore_action(arm, state['rig_action'])
    for name, value in state.get('sliders', {}).items():
        if name in arm.keys():
            arm[name] = value
    for name, mode in state.get('bones', {}).items():  # states saved before 0.7.1
        if name in arm.pose.bones:
            arm.pose.bones[name].rotation_mode = mode
    for name, (mode, location, quaternion, euler, axis_angle) in state.get('pose', {}).items():
        pb = arm.pose.bones.get(name)
        if pb is not None:
            pb.rotation_mode = mode
            pb.location, pb.rotation_quaternion = location, quaternion
            pb.rotation_euler, pb.rotation_axis_angle = euler, axis_angle
    for bone, constraint in state.get('muted', []):
        pb = arm.pose.bones.get(bone)
        if pb is not None and constraint in pb.constraints:
            pb.constraints[constraint].mute = False
    for name in state.get('created_actions', []):
        action = bpy.data.actions.get(name)
        if action is not None and action.users == 0:
            bpy.data.actions.remove(action)


def rotation_of(pb):
    """The pose bone's rotation as XYZ Euler angles, whatever its rotation mode."""
    if pb.rotation_mode == 'QUATERNION':
        return pb.rotation_quaternion.to_euler('XYZ')
    if pb.rotation_mode == 'AXIS_ANGLE':
        angle, *axis = pb.rotation_axis_angle
        return Quaternion(Vector(axis), angle).to_euler('XYZ') if Vector(axis).length else Euler()
    if pb.rotation_mode == 'XYZ':
        return pb.rotation_euler
    return pb.rotation_euler.to_quaternion().to_euler('XYZ')


# ---------------------------------------------------------------- table UI

CHANNEL_ITEMS = [(key, label, '') for key, label, _ in CHANNELS]
AXIS_ITEMS = [('X', 'Rotate X', 'Rotates the bone on its X axis (degrees)'),
              ('Y', 'Rotate Y', 'Rotates the bone on its Y axis (degrees)'),
              ('Z', 'Rotate Z', 'Rotates the bone on its Z axis (degrees)'),
              ('LX', 'Move X', 'Moves the bone on its X axis (centimetres)'),
              ('LY', 'Move Y', 'Moves the bone on its Y axis (centimetres)'),
              ('LZ', 'Move Z', 'Moves the bone on its Z axis (centimetres)')]


class KKBRIDGE_FaceRow(bpy.types.PropertyGroup):
    channel: bpy.props.EnumProperty(name='Koikatsu channel', items=CHANNEL_ITEMS)
    kind: bpy.props.EnumProperty(name='Moves', items=[('SHAPE', 'Expression', 'A shape key of the face'),
                                                      ('BONE', 'Bone', 'Rotates or moves a bone (eyes, eyelids, '
                                                                        'controls of the mouth and the eyebrows)'),
                                                      ('PROP', 'Rig property', 'A slider of the armature, like '
                                                                                    'those of Daz characters')])
    shape: bpy.props.StringProperty(name='Expression')
    bone: bpy.props.StringProperty(name='Bone')
    axis: bpy.props.EnumProperty(name='Motion', items=AXIS_ITEMS)
    amount: bpy.props.FloatProperty(name='Strength', default=1.0, soft_min=-90.0, soft_max=90.0,
                                    description='With the channel at its maximum. Expression: multiplier. '
                                                'Rotate: degrees. Move: centimetres')


def table_owner(context):
    """The armature whose table the panel shows, also when one of its meshes is selected."""
    obj = context.object
    if obj is not None and obj.type == 'MESH':
        obj = obj.find_armature() or obj.parent
    return obj if obj is not None and obj.type == 'ARMATURE' else None


class KKBRIDGE_OT_face_fill(bpy.types.Operator):
    bl_idname = 'kkbridge.face_fill'
    bl_label = 'Fill automatically'
    bl_description = ('Creates the table again by recognising the expressions (shape keys) of the character or, if its face '
                      'moves with bones, its controls of eyelids, mouth, eyebrows and tongue')
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return table_owner(context) is not None

    def execute(self, context):
        arm = table_owner(context)
        found = fill_table(arm)
        arm.kkbridge_cara_ver = True
        parts = []
        if found['shapes']:
            parts.append(f"{found['shapes']} expressions recognised")
        if found['moves']:
            parts.append(f"{found['moves']} movements of face controls")
        parts.append(f"{found['eyes']} eye(s)")
        if found['mouth']:
            parts.append(f"mouth: {found['mouth']}")
        missing = gaps(arm)
        self.report({'WARNING'} if missing else {'INFO'}, ', '.join(parts) + (
            f". Not recognised: {', '.join(missing)}. Choose them in the table." if missing else '. Check the table.'))
        return {'FINISHED'}


class KKBRIDGE_OT_face_row(bpy.types.Operator):
    bl_idname = 'kkbridge.face_row'
    bl_label = 'Row of the expression table'
    bl_options = {'REGISTER', 'UNDO'}
    index: bpy.props.IntProperty(default=-1)
    channel: bpy.props.EnumProperty(name='Koikatsu channel', items=CHANNEL_ITEMS)
    kind: bpy.props.EnumProperty(name='Moves', items=[('SHAPE', 'Expression', ''), ('BONE', 'Bone', ''), ('PROP', 'Rig property', '')])

    @classmethod
    def description(cls, _context, properties):
        return 'Removes this row' if properties.index >= 0 else 'Adds a row: the same channel can move several things'

    @classmethod
    def poll(cls, context):
        return table_owner(context) is not None

    def invoke(self, context, event):
        if self.index >= 0:
            return self.execute(context)
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        arm = table_owner(context)
        table = arm.kkbridge_cara
        if self.index >= 0:
            if self.index < len(table):
                table.remove(self.index)
        else:
            add_row(table, self.channel, self.kind, amount=20.0 if self.kind == 'BONE' else 1.0)
            arm.kkbridge_cara_ver = True
        return {'FINISHED'}


class KKBRIDGE_OT_face_capture(bpy.types.Operator):
    bl_idname = 'kkbridge.face_capture'
    bl_label = 'Store the pose of the face'
    bl_description = ('Pose Mode: stores in a channel of the table how you moved the face controls you have '
                      'selected, and returns them to rest to make the next expression')
    bl_options = {'REGISTER', 'UNDO'}
    channel: bpy.props.EnumProperty(name='Koikatsu channel', items=CHANNEL_ITEMS)
    replace: bpy.props.BoolProperty(name='Replace the bones this channel already had', default=True)

    @classmethod
    def poll(cls, context):
        obj = context.object
        if obj is None or obj.type != 'ARMATURE' or context.mode != 'POSE':
            cls.poll_message_set('In Pose Mode: move the controls of the face, select them and press here')
            return False
        return True

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        arm = context.object
        bones = [pb for pb in (context.selected_pose_bones or []) if pb.id_data == arm]
        moves = []
        for pb in bones:
            moves += [(pb.name, 'L' + 'XYZ'[i], pb.location[i] * 100) for i in range(3) if abs(pb.location[i]) > 1e-6]
            euler = rotation_of(pb)
            moves += [(pb.name, 'XYZ'[i], math.degrees(euler[i])) for i in range(3) if abs(euler[i]) > 1e-5]
        if not moves:
            self.report({'ERROR'}, 'The selected controls are at rest: move them (G or R) and press again.')
            return {'CANCELLED'}
        table = arm.kkbridge_cara
        if self.replace:
            for index in reversed(range(len(table))):
                if table[index].channel == self.channel and table[index].kind == 'BONE':
                    table.remove(index)
        for name, axis, amount in moves:
            add_row(table, self.channel, 'BONE', bone=name, axis=axis, amount=round(amount, 3))
        for pb in bones:
            pb.location = (0, 0, 0)
            pb.rotation_quaternion = (1, 0, 0, 0)
            pb.rotation_euler = (0, 0, 0)
            pb.rotation_axis_angle = (0, 0, 1, 0)
        arm.kkbridge_cara_ver = True
        self.report({'INFO'}, f'"{LABELS[self.channel]}": {len(moves)} movement(s) stored. '
                              'The controls went back to rest.')
        return {'FINISHED'}


def draw_table(layout, arm):
    box = layout.box()
    table = arm.kkbridge_cara
    head = box.row(align=True)
    head.prop(arm, 'kkbridge_cara_ver', emboss=False, text=f'Expression table ({len(table)})',
              icon='TRIA_DOWN' if arm.kkbridge_cara_ver else 'TRIA_RIGHT')
    head.operator(KKBRIDGE_OT_face_fill.bl_idname, text='', icon='VIEWZOOM')
    head.operator(KKBRIDGE_OT_face_capture.bl_idname, text='', icon='POSE_HLT')
    head.operator(KKBRIDGE_OT_face_row.bl_idname, text='', icon='ADD').index = -1
    if not len(table):
        box.label(text='Press the magnifier to create the table.', icon='INFO')
        return
    if not arm.kkbridge_cara_ver:
        return
    mesh = arm.kkbridge_cara_mesh
    keys = mesh.data.shape_keys if mesh is not None and mesh.data.shape_keys else None
    if mesh is not None or any(row.kind == 'SHAPE' for row in table):
        box.prop(arm, 'kkbridge_cara_mesh', text='Face mesh')
    box.label(text='Your own expression: Pose Mode, move and select its controls, pose icon.', icon='INFO')
    previous = None
    for index, row in enumerate(table):
        split = box.split(factor=.34, align=True)
        split.label(text=LABELS.get(row.channel, row.channel) if row.channel != previous else '')
        previous = row.channel
        line = split.row(align=True)
        if row.kind == 'SHAPE':
            if keys:
                line.prop_search(row, 'shape', keys, 'key_blocks', text='')
            else:
                line.prop(row, 'shape', text='')
        elif row.kind == 'PROP':
            line.prop(row, 'shape', text='', icon='PROPERTIES')
        else:
            line.prop_search(row, 'bone', arm.data, 'bones', text='')
            line.prop(row, 'axis', text='')
        line.prop(row, 'amount', text='')
        line.operator(KKBRIDGE_OT_face_row.bl_idname, text='', icon='X').index = index


def register_props():
    bpy.types.Object.kkbridge_cara = bpy.props.CollectionProperty(type=KKBRIDGE_FaceRow)
    bpy.types.Object.kkbridge_cara_mesh = bpy.props.PointerProperty(
        name='Face mesh', type=bpy.types.Object, poll=lambda _self, obj: obj.type == 'MESH')
    bpy.types.Object.kkbridge_cara_ver = bpy.props.BoolProperty(name='Show the expression table', default=False)


def unregister_props():
    for name in ('kkbridge_cara', 'kkbridge_cara_mesh', 'kkbridge_cara_ver'):
        if hasattr(bpy.types.Object, name):
            delattr(bpy.types.Object, name)


CLASSES = (KKBRIDGE_FaceRow, KKBRIDGE_OT_face_fill, KKBRIDGE_OT_face_row, KKBRIDGE_OT_face_capture)
