"""Face control and face library for KKBP characters.

A KKBP face is made of shape keys on the Body mesh ("Eye Smiling", "Mouth Open, Closed",
"Eyebrow Angry", "Tears big"...), which a pose asset cannot touch. So each character gets a
"Cara" (face) control bone: one custom property per face shape key, each driving its key, plus the
gaze, the size of the iris and the blush. A face is then a pose asset that keys only that bone,
and applying it changes the face and nothing else. Blending (right-drag in the Asset Browser)
and keyframing work as with any pose.

Adding the control also corrects KKBP's keys, which carry pieces of other expressions
(studio_faces_keys.py explains it).

CharaStudio's KKBP Studio Poses plugin (button "Export faces") applies every ExpressionControl
face to a character and writes the game's face blend shapes and iris to caras.kkfaces.json, with a
close-up thumbnail of each. "Create face library" turns them into values of the corrected
keys. What a face has beyond the expressions (KKPE sliders) goes to a key of its own, "Mouth
Extra <face>". The library has one pose asset per face in <library>/Caras/ and a .json with the
same values, which the panel uses to apply faces with one click. A face renamed later keeps the
name of that key in "key", so the characters that already have it still work.

The bone, its properties and the files of the library are stored in saved files, so they keep
their first (Spanish) names: Cara = face, Mirada = gaze, Rubor = blush, Caras = faces.

KKBridge's takes mute these drivers while a take is applied (kkbp_take.face_control_drivers).
"""

import json
from pathlib import Path
import re
import shutil
import time

import bpy
import bpy.utils.previews
from mathutils import Vector

from . import face_board
from . import face_presets
from . import studio_faces_keys as face_keys_module
from .studio_faces_keys import EXTRA
from .studio_motion import DEFAULT_GAME
from .studio_poses import DEFAULT_LIBRARY, ensure_catalogs, set_preview


BONE = 'Cara'
MARKER = 'kkbp_cara'                      # on the rig: name of the mesh the control drives
FACES_FILE = Path('UserData') / 'Studio' / 'KKBP_Caras' / 'caras.kkfaces.json'
SHAPES = 'KK_BlendShapeInfo.json'
PREFIXES = ('Eye ', 'Mouth ', 'Eyebrow ', 'Tears ')
TEARS = ('Tears small', 'Tears med', 'Tears big')
FOLDER = 'Caras'                          # of the library, on disk
CATALOG = 'Faces'                         # in the Asset Browser
LIBRARY = 'Caras_ExpressionControl'       # .blend and .json in <library>/Caras
GAZE_X, GAZE_Y, GAZE_CROSS, IRIS, BLUSH = 'Mirada X', 'Mirada Y', 'Mirada cruce', 'Iris tamaño', 'Rubor'
WIDE = 'Eyes wide open'
# control: (rest value, min, max, description)
CONTROLS = {
    GAZE_X: (0.0, -0.4, 0.4, 'Where she looks: + to the character\'s left'),
    GAZE_Y: (0.0, -0.4, 0.4, 'Where she looks: + up'),
    GAZE_CROSS: (0.0, -0.2, 0.2, 'Separates (+) or joins (-) the gaze of both eyes'),
    IRIS: (1.0, 0.3, 1.5, 'Size of the iris and the pupil. 1 is the character\'s own'),
    BLUSH: (0.0, 0.0, 1.0, 'Blush of the cheeks, with the game\'s texture'),
    WIDE: (0.0, 0.0, 1.0, 'Opens the eyes all the way, more than the game does'),
}
EYES = {'Left Eye': 'L', 'Right Eye': 'R'}      # vertex group of KKBP's UV warps -> eye
BLUSH_NODES = 'KKBP Rubor'
BLUSH_UV = 'uv_underhair'                 # the game's third UV set
BLUSH_COLOR = (1.0, 0.4287, 0.4287, 1.0)  # its _overcolor2 (1, 0.686, 0.686) in linear
BLUSH_ALPHA = 0.2                         # and its alpha with the panel's blush at the maximum
TAG = 'KKBP Caras'
WIDGET = 'WGT-Cara'
ALL = 'ALL'                               # the emotion that shows every face
PER_PAGE = 12                             # faces the panel shows at once, so it never grows
PARENTS = ('head', 'ORG-Head', 'Head', 'DEF-Head', 'cf_j_head')

NAMES = {
    'デフォルト': 'Normal', '笑顔': 'Smile', '切ない': 'Wistful', '照れ': 'Embarrassed',
    '怒り': 'Angry', '真剣': 'Serious', 'つまらない': 'Bored', '苦しい': 'Suffering',
    '嫌悪': 'Disgust', '思案': 'Thoughtful', '悲しい': 'Sad', '泣き': 'Crying', '焦り': 'Flustered',
    '落胆': 'Disappointed', '困る': 'Worried', 'ドヤ': 'Smug', '緊張': 'Tense',
    '痛い': 'Pain', '感じ': 'Feeling', '涙Lv': 'Tears ', '頬': 'Blush ',
    '瞳Y': 'Pupils up ', '瞳小': 'Small pupils ',
}


def english(name):
    """'笑顔2' -> 'Smile 2', '涙Lv3' -> 'Tears 3'; unknown names stay as they are."""
    match = re.fullmatch(r'(.*?)(\d+%?)?', name.strip())
    base, number = match.group(1), match.group(2) or ''
    if base in NAMES:
        text = NAMES[base]
        return (text + number if text.endswith(' ') else (text + ' ' + number if number else text)).strip()
    return name


def prop_path(name):
    return f'["{bpy.utils.escape_identifier(name)}"]'


def key_path(name):
    return f'key_blocks["{bpy.utils.escape_identifier(name)}"].value'


def rig_meshes(rig):
    return [o for o in bpy.data.objects if o.type == 'MESH'
            and any(m.type == 'ARMATURE' and m.object == rig for m in o.modifiers)]


def find_body(rig):
    meshes = [o for o in rig_meshes(rig) if o.data.shape_keys]
    body = next((o for o in meshes if o.get('body')), None)
    if body is None:
        def count(o):
            return sum(k.name.startswith(PREFIXES) for k in o.data.shape_keys.key_blocks)
        body = max(meshes, key=count, default=None)
        if body is not None and count(body) == 0:
            body = None
    return body


def ours(fc, rig):
    return any(t.id == rig and t.data_path.startswith(f'pose.bones["{BONE}"]')
               for v in fc.driver.variables for t in v.targets)


def face_keys(rig, body):
    """Face shape keys the control can drive: not copies, not driven by something else."""
    keys = body.data.shape_keys
    taken = set()
    if keys.animation_data:
        taken = {fc.data_path for fc in keys.animation_data.drivers if not ours(fc, rig)}
    return [kb.name for kb in keys.key_blocks[1:]
            if kb.name.startswith(PREFIXES) and 'copy' not in kb.name.lower()
            and not (kb.name == face_keys_module.DEFAULT and keys.get(face_keys_module.REST))
            and key_path(kb.name) not in taken]


def has_control(rig):
    return rig is not None and rig.type == 'ARMATURE' and BONE in rig.pose.bones and rig.get(MARKER)


# ---------------------------------------------------------------- control bone

def widget(rig):
    """A small face icon (outline, eyes, smile) facing the front of the character."""
    obj = bpy.data.objects.get(WIDGET)
    if obj is not None and obj.type == 'MESH':
        return obj
    import math
    verts, edges = [], []

    def loop(points, closed):
        start = len(verts)
        verts.extend(points)
        edges.extend((start + i, start + i + 1) for i in range(len(points) - 1))
        if closed:
            edges.append((start + len(points) - 1, start))

    def circle(cx, cy, r, n):
        loop([(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n), 0.0)
              for i in range(n)], True)

    circle(0.0, 0.0, 1.0, 32)
    circle(-0.35, 0.25, 0.1, 8)
    circle(0.35, 0.25, 0.1, 8)
    loop([(0.45 * math.cos(a), -0.05 + 0.45 * math.sin(a), 0.0)
          for a in (math.radians(200 + 140 * i / 10) for i in range(11))], False)
    mesh = bpy.data.meshes.new(WIDGET)
    mesh.from_pydata(verts, edges, [])
    obj = bpy.data.objects.new(WIDGET, mesh)
    holder = next((c for c in bpy.data.collections if c.name.startswith('WGTS') and c.objects), None)
    if holder is None:
        holder = bpy.data.collections.get('WGTS_Cara') or bpy.data.collections.new('WGTS_Cara')
        holder.hide_viewport = holder.hide_render = True
        if holder.name not in bpy.context.scene.collection.children:
            bpy.context.scene.collection.children.link(holder)
    holder.objects.link(obj)
    obj.hide_render = True
    return obj


def edit_rig(context, rig, work):
    """Run work(edit_bones) with the rig in Edit Mode, then put the modes back."""
    view_layer = context.view_layer
    if view_layer.objects.get(rig.name) is None:
        raise RuntimeError(f'{rig.name} is not in the active view layer (excluded collection?).')
    previous = view_layer.objects.active
    previous_mode = previous.mode if previous is not None else 'OBJECT'
    if previous is not None and previous_mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    hidden = rig.hide_get()
    rig.hide_set(False)
    view_layer.objects.active = rig
    try:
        bpy.ops.object.mode_set(mode='EDIT')
        work(rig.data.edit_bones)
    finally:
        bpy.ops.object.mode_set(mode='OBJECT')
        rig.hide_set(hidden)
        view_layer.objects.active = previous
        if previous is not None and previous_mode in {'POSE', 'EDIT'} and previous.type == 'ARMATURE':
            try:
                bpy.ops.object.mode_set(mode=previous_mode)
            except RuntimeError:
                pass


def drive(rig, owner, path, expression, index=-1, **variables):
    """A driver on owner.path that reads properties of the "Cara" bone."""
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
    for name, prop in variables.items():
        var = driver.variables.new()
        var.name = name
        var.type = 'SINGLE_PROP'
        var.targets[0].id_type = 'OBJECT'
        var.targets[0].id = rig
        var.targets[0].data_path = f'pose.bones["{BONE}"]{prop_path(prop)}'
    driver.expression = expression


def add_control(pb, name):
    rest, low, high, description = CONTROLS[name]
    if name not in pb:
        pb[name] = rest
    pb.id_properties_ui(name).update(min=low, max=high, soft_min=low, soft_max=high, default=rest, description=description)
    pb.property_overridable_library_set(prop_path(name), True)


def eye_warps(body):
    """KKBP's UV warps of the two irises (its Eye Controller bone moves them): [(modifier, eye)]."""
    return [(m, EYES[m.vertex_group]) for m in body.modifiers if m.type == 'UV_WARP' and m.vertex_group in EYES
            and not m.name.startswith('KKBP sliders')]


def add_eye_controls(rig, body, pb):
    warps = eye_warps(body)
    if not warps:
        return
    for name in (GAZE_X, GAZE_Y, GAZE_CROSS, IRIS):
        add_control(pb, name)
    for modifier, eye in warps:
        path = f'modifiers["{bpy.utils.escape_identifier(modifier.name)}"].'
        drive(rig, body, path + 'offset', f"-(x{'+' if eye == 'L' else '-'}c)", 0, x=GAZE_X, c=GAZE_CROSS)
        drive(rig, body, path + 'offset', '-y', 1, y=GAZE_Y)
        for axis in (0, 1):
            drive(rig, body, path + 'scale', '1/max(s,0.05)', axis, s=IRIS)


def face_materials(body):
    """[(material, KKBP's shader node, material id)] of the skin of the face."""
    found = []
    for material in body.data.materials:
        name = str(material.get('id', '')) if material else ''
        if not name.startswith('cf_m_face_') or material.name.startswith('Outline') or not material.node_tree:
            continue
        shader = next((n for n in material.node_tree.nodes if n.type == 'GROUP' and 'Light image' in n.inputs
                       and n.inputs['Light image'].is_linked), None)
        if shader:
            found.append((material, shader, name))
    return found


def remove_blush(body):
    for material in body.data.materials:
        tree = material.node_tree if material else None
        for node in [n for n in tree.nodes if n.name.startswith(BLUSH_NODES)] if tree else []:
            if node.type == 'MIX' and node.name.endswith(' image'):      # give the texture back to the input it was mixed into
                source = next((l.from_socket for l in tree.links if l.to_socket == node.inputs[6]), None)
                for link in [l for l in tree.links if l.from_node == node]:
                    if source:
                        tree.links.new(source, link.to_socket)
            if tree.animation_data:
                for fc in [f for f in tree.animation_data.drivers if f.data_path.startswith(f'nodes["{node.name}"]')]:
                    tree.animation_data.drivers.remove(fc)
            tree.nodes.remove(node)


def add_blush(rig, body, pb):
    """Mix the game's blush over the skin, both its light and its dark side."""
    folder = export_folder(rig)
    remove_blush(body)
    for material, shader, name in face_materials(body):
        file = folder / f'{name}_ot2.png' if folder else None
        if file is None or not file.is_file():
            continue
        tree = material.node_tree
        image = next((i for i in bpy.data.images if i.get('kkbp_rubor') == str(file)), None)
        if image is None:
            image = bpy.data.images.load(str(file), check_existing=False)
            image.name = BLUSH_NODES
            image['kkbp_rubor'] = str(file)
            image.pack()

        def node(kind, suffix, x, y):
            new = tree.nodes.new(kind)
            new.name = new.label = f'{BLUSH_NODES} {suffix}'
            new.location = shader.location.x + x, shader.location.y + y
            new.hide = True
            return new
        texture = node('ShaderNodeTexImage', 'textura', -700, 420)
        texture.image = image
        texture.extension = 'CLIP'
        uv = node('ShaderNodeUVMap', 'UV', -900, 420)
        uv.uv_map = BLUSH_UV if BLUSH_UV in body.data.uv_layers else body.data.uv_layers[0].name
        tree.links.new(uv.outputs[0], texture.inputs[0])
        amount = node('ShaderNodeValue', 'valor', -700, 360)
        add_control(pb, BLUSH)
        drive(rig, tree, f'nodes["{amount.name}"].outputs[0].default_value', f'c*{BLUSH_ALPHA}', c=BLUSH)
        factor = node('ShaderNodeMath', 'cantidad', -480, 400)
        factor.operation = 'MULTIPLY'
        tree.links.new(texture.outputs[1], factor.inputs[0])
        tree.links.new(amount.outputs[0], factor.inputs[1])
        tint = node('ShaderNodeMix', 'color', -480, 460)
        tint.data_type = 'RGBA'
        tint.blend_type = 'MULTIPLY'
        tint.inputs[0].default_value = 1.0
        tree.links.new(texture.outputs[0], tint.inputs[6])
        tint.inputs[7].default_value = BLUSH_COLOR
        for offset, side in enumerate(('Light image', 'Dark image')):
            socket = shader.inputs.get(side)
            if socket is None or not socket.is_linked:
                continue
            source = socket.links[0].from_socket
            mix = node('ShaderNodeMix', side, -260, 420 - 60 * offset)
            mix.data_type = 'RGBA'
            tree.links.new(factor.outputs[0], mix.inputs[0])
            tree.links.new(source, mix.inputs[6])
            tree.links.new(tint.outputs[2], mix.inputs[7])
            tree.links.new(mix.outputs[2], socket)


def export_folder(rig):
    """The KKBP export of this character, if its files are still there."""
    folders = [rig.get('kkbp_import_dir')]
    settings = getattr(bpy.context.scene, 'kkbp', None)
    if settings and settings.import_dir and rig.get('name') in (None, settings.character_name):
        folders.append(settings.import_dir)
    for folder in folders:
        if folder and (Path(bpy.path.abspath(folder)) / SHAPES).is_file():
            return Path(bpy.path.abspath(folder))
    return None


def library_file(library=DEFAULT_LIBRARY):
    return Path(library) / FOLDER / f'{LIBRARY}.json'


def library_faces(library=DEFAULT_LIBRARY):
    """The faces the panel offers; [] without a library."""
    path = library_file(library)
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return []
    if _faces.get('stamp') != (str(path), stamp):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            faces = data['faces'] if data.get('format') == 'KKBPCaras' else []
        except (OSError, ValueError, KeyError):
            faces = []
        _faces.update(stamp=(str(path), stamp), faces=faces)
    return _faces['faces']


_faces = {}


def all_faces():
    """The library and the faces that come with KKBP Plus."""
    faces = library_faces()
    if _faces.get('plain') != faces:
        _faces.update(plain=faces, all=face_presets.with_presets(faces))
    return _faces['all']


def extra_key(face):
    """Shape key with what the face has beyond the expressions, or ''."""
    return EXTRA + face.get('key', face['name']) if face.get('extra') else ''


def library_extras(faces):
    return {extra_key(face): face['extra'] for face in faces if face.get('extra')}


def add_face_control(context, rig, extras=None):
    """Add (or complete) the "Cara" bone and its drivers and correct KKBP's face keys.
    Returns (body, number of keys, what could not be done or '')."""
    body = find_body(rig)
    if body is None:
        raise RuntimeError(f'{rig.name} has no mesh with the shape keys of the face (Body).')
    note, folder = '', export_folder(rig)
    if folder is None:
        note = 'Its KKBP export was not found, so its expressions stay as KKBP made them.'
    else:
        try:
            face_keys_module.clean_keys(rig, body, folder, library_extras(all_faces()) if extras is None else extras)
        except Exception as error:
            note = f'Its expressions could not be corrected: {error}.'
    names = face_keys(rig, body)
    if not names:
        raise RuntimeError(f'{body.name} has no free Eye/Mouth/Eyebrow shape keys.')

    if BONE not in rig.data.bones:
        def make(edit_bones):
            parent = next((edit_bones[n] for n in PARENTS if n in edit_bones), None)
            size = max(parent.length, 0.05) if parent is not None else 0.1
            eye = edit_bones.get('cf_J_Eye_tz')
            center = eye.head.copy() if eye is not None else (parent.center if parent is not None else Vector())
            bone = edit_bones.new(BONE)
            bone.head = center + Vector((0.0, -1.6 * size, 0.0))
            bone.tail = bone.head + Vector((0.0, 0.0, 0.3 * size))
            bone.roll = 0.0
            bone.use_deform = False
            bone.parent = parent
        edit_rig(context, rig, make)
        # It only stores the values of the face and nobody moves it, so its icon starts hidden: "Face values" in Rig Layers shows it.
        collection = face_board.bone_collection(rig, BONE, 6, False)
        if hasattr(collection, 'rigify_ui_title'):
            collection.rigify_ui_title = 'Face values'
        collection.assign(rig.data.bones[BONE])

    pb = rig.pose.bones[BONE]
    pb.lock_location = pb.lock_rotation = pb.lock_scale = (True, True, True)
    pb.lock_rotation_w = True
    pb.custom_shape = widget(rig)
    pb.custom_shape_scale_xyz = (1.5, 1.5, 1.5)
    pb.color.palette = 'THEME09'

    keys = body.data.shape_keys
    for name in names:
        block = keys.key_blocks[name]
        if name not in pb:
            pb[name] = float(block.value)
        ui = pb.id_properties_ui(name)
        ui.update(min=min(block.slider_min, 0.0), max=max(block.slider_max, 1.0), soft_min=0.0, soft_max=1.0,
                  default=float(block.value), description=f'Shape key «{name}" of {body.name}')
        pb.property_overridable_library_set(prop_path(name), True)
        drive(rig, keys, key_path(name), 'c', c=name)
    if keys.get(face_keys_module.REST):         # the eyes of the game are there without a key
        pb.pop(face_keys_module.DEFAULT, None)
        add_control(pb, WIDE)
        drive(rig, keys, key_path(face_keys_module.DEFAULT), '1-w', w=WIDE)
    else:
        pb.pop(WIDE, None)
    add_eye_controls(rig, body, pb)
    add_blush(rig, body, pb)
    rig[MARKER] = body.name
    face_board.wire(rig)                        # its controls are part of the drivers written above
    return body, len(names), note


def remove_face_control(context, rig):
    """Take the control away; the shape keys keep the values they had."""
    if face_board.installed(rig):
        face_board.remove(context, rig)
    for obj in rig_meshes(rig):
        keys = obj.data.shape_keys
        if keys is None or keys.animation_data is None:
            continue
        for fc in list(keys.animation_data.drivers):
            if ours(fc, rig):
                block = keys.path_resolve(fc.data_path.rsplit('.', 1)[0], False)
                value = getattr(block, 'value', None)
                keys.animation_data.drivers.remove(fc)
                if value is not None:
                    block.value = value
        remove_blush(obj)
    for obj in rig_meshes(rig):
        for fc in [f for f in obj.animation_data.drivers if ours(f, rig)] if obj.animation_data else []:
            obj.animation_data.drivers.remove(fc)
        if obj.type == 'MESH':
            for modifier, _eye in eye_warps(obj):
                modifier.offset, modifier.scale = (0.0, 0.0), (1.0, 1.0)
    if BONE in rig.data.bones:
        edit_rig(context, rig, lambda edit_bones: edit_bones.remove(edit_bones[BONE]))
    collection = rig.data.collections.get(BONE)
    if collection is not None and not collection.bones:
        rig.data.collections.remove(collection)
    rig.pop(MARKER, None)
    shape = bpy.data.objects.get(WIDGET)
    if shape is not None and shape.users <= len(shape.users_collection):
        bpy.data.objects.remove(shape)


def install_after_import(context):
    """Called by KKBP's import when the "Face control" option is on."""
    name = context.scene.kkbp.character_name
    rigs = [o for o in context.scene.objects if o.type == 'ARMATURE' and not o.name.startswith('Metarig')
            and (o.get('rig') or o.get('armature'))]
    rig = next((o for o in rigs if o.get('rig') and o.get('name') == name), None) \
        or next((o for o in rigs if o.get('rig')), None) or next(iter(rigs), None)
    if rig is None or has_control(rig):
        return
    try:
        body, count, note = add_face_control(context, rig)
        print(f'KKBP: face control on {rig.name} ({count} shape keys of {body.name}) {note}')
        print(f'KKBP: face board on {rig.name}: {face_board.install(context, rig)} expressions')
    except Exception as error:
        print(f'KKBP: could not add the face control to {rig.name}: {error}')


# ---------------------------------------------------------------- fitting game faces

def recipes(patterns, allowed):
    """Expression key -> {KK blend shape: weight}, for the keys the control moves."""
    return {name: row for name, row in face_keys_module.clean_rows(patterns).items() if name in allowed and row}


def chosen_names(face, patterns):
    """Keys of the expressions the panel had on (KKBP has several that move the same), the comic eyes'
    key if they were on, and the keys of drawn eyes and pupils that this face does not have."""
    lists, names, comic, drawn = {}, set(), None, set()
    for name, pattern, _opened in face_keys_module.expressions(patterns):
        order = lists.setdefault(pattern['type'], [])
        if not order or order[-1][0] is not pattern:
            order.append((pattern, []))
        order[-1][1].append(name)
        if pattern.get('gagEye', -1) >= 0 or pattern.get('isExpression'):
            drawn.add(name)
    for kind, field in (('Eye', 'eyesPtn'), ('Mouth', 'mouthPtn'), ('Eyebrow', 'eyebrowPtn')):
        index = face.get(field, -1)
        if 0 <= index < len(lists.get(kind, [])):
            names.update(lists[kind][index][1])
            if kind == 'Eye' and lists[kind][index][0].get('gagEye', -1) >= 0:
                comic = lists[kind][index][1][0]
    return names, comic, drawn - names


def fit_face(table, morphs, chosen=(), parts=None, comic=None, absent=()):
    """Key values that rebuild the game's eyes, mouth and brows (bounded least squares, each region
    on its own), and the blend shapes they leave out. Returns ({key: value}, {blend shape: rest}).
    parts: the pieces of the face the file measured (it skips the tears when there are none)."""
    # comic: key of the drawn eyes that replace the real ones; absent: drawn ones this face does not have.
    import numpy as np
    parts = parts or {raw.split('.')[0] for raw in morphs}
    values, rest = {}, {}
    for kind, prefix in face_keys_module.REGIONS.items():
        if kind == 'Eye' and any(raw.endswith('_gag') for raw in table.get(comic, ())):
            values[comic] = 1.0             # a switch: the real eyes are hidden behind the drawing
            continue                        # (not the flames, drawn over the real eyes)
        wanted = {raw: float(weight) for raw, weight in morphs.items() if raw.startswith(prefix)}
        # Only expressions with something on; of several that move the same, the one the panel had.
        targets = {}
        for name in sorted((t for t in table if t.startswith(kind + ' ') and t not in absent), key=lambda t: (t not in chosen, t)):
            row = {raw: weight for raw, weight in table[name].items() if raw.split('.')[0] in parts}
            if row and any(raw in wanted for raw in row):
                targets.setdefault(tuple(sorted(row.items())), name)
        rows = [dict(key) for key in targets]
        names = list(targets.values())
        raws = sorted(set(wanted) | {raw for row in rows for raw in row})
        if not raws:
            continue
        left = np.array([wanted.get(raw, 0.0) for raw in raws])
        if names:
            a = np.array([[row.get(raw, 0.0) for row in rows] for raw in raws])
            importance = np.array([1.0 if '_face.' in raw or raw.startswith('mayuge') else 0.3 for raw in raws])
            weighted = a * importance[:, None]
            gram, rhs = weighted.T @ weighted, weighted.T @ (left * importance)
            x = np.zeros(len(names))
            for _ in range(2000):
                largest = 0.0
                for i in range(len(x)):
                    new = min(1.0, max(0.0, x[i] + (rhs[i] - gram[i] @ x) / gram[i, i]))
                    largest = max(largest, abs(new - x[i]))
                    x[i] = new
                if largest < 1e-7:
                    break
            left = left - a @ x
            values.update({name: float(v) for name, v in zip(names, x) if v > 1e-3})
        rest.update({raw: round(float(v), 4) for raw, v in zip(raws, left) if abs(v) > 0.02})
    return values, rest


def eye_values(face, neutral):
    """Gaze and iris size of a face, from the game's texture offset and scale of each iris."""
    look, sizes = {}, []
    for eye in 'LR':
        now, base = face.get('iris', {}).get(eye), neutral.get(eye)
        if not now or not base or min(abs(v) for v in base[2:] + now[2:]) < 1e-6:
            return {}
        zoom = [now[2 + i] / base[2 + i] for i in (0, 1)]
        # The iris is seen where the texture's centre falls: KKBP's warp moves it by -offset.
        look[eye] = [-((now[i] - base[i]) / base[2 + i] - 0.5 * (1.0 - zoom[i])) / zoom[i] for i in (0, 1)]
        sizes += zoom
    left, right = look['L'], look['R']
    return {GAZE_X: (left[0] + right[0]) / 2, GAZE_CROSS: (left[0] - right[0]) / 2,
            GAZE_Y: (left[1] + right[1]) / 2, IRIS: len(sizes) / sum(sizes)}


def read_faces(data, patterns, allowed, library=()):
    """Library entries [{name, source, catalog, values, extra, preview}] of a caras.kkfaces.json.
    The faces that are already in the library keep their name and their category."""
    table = recipes(patterns, allowed)
    if not table:
        raise ValueError(f'the character does not have the expressions described in {SHAPES}')
    faces = data.get('faces', [])
    parts = {raw.split('.')[0] for face in faces for raw in face.get('morphs', {})}
    known = {face['source']: face for face in library}
    taken = {face['name'].lower() for face in library}
    own_names = {face.get('name', '').lower() for face in faces if english(face.get('name', '')) == face.get('name', '')}
    entries, seen, repeated = [], {}, []
    for index, face in enumerate(faces):
        source = face.get('name', '')
        before = known.get(source)
        if before:
            label = before['name']
        else:
            label = english(source) or f'Face {index + 1}'
            if label != source and label.lower() in own_names | taken:
                label += ' (KK)'        # the game's own faces next to yours with the same name
            label, copy = label[:1].upper() + label[1:], 2
            while label.lower() in taken:
                label, copy = f'{label.rsplit(" #", 1)[0]} #{copy}', copy + 1
            taken.add(label.lower())
        own = parts if face.get('tears') else {p for p in parts if not p.startswith('eye_na')}
        chosen, comic, absent = chosen_names(face, patterns)
        values, extra = fit_face(table, face.get('morphs', {}), chosen, own, comic, absent)
        level = int(face.get('tears', 0))
        if 1 <= level <= len(TEARS):
            values[TEARS[level - 1]] = 1.0
        if data.get('irisRest'):
            values.update(eye_values(face, data['irisRest']))
        if face.get('blush'):
            values[BLUSH] = float(face['blush'])
        values = {name: round(value, 4) for name, value in values.items()
                  if abs(value - CONTROLS.get(name, (0.0,))[0]) > 1e-3}
        # The panel comes with several copies of the neutral face (tears 0, blush 0%...). Yours all stay.
        signature = json.dumps([values, extra], sort_keys=True)
        if english(source) != source:
            if signature in seen:
                repeated.append(f'{label} = {seen[signature]}')
                continue
            seen[signature] = label
        entries.append({'name': label, 'source': source, 'values': values, 'extra': extra, 'preview': face.get('preview')})
        if before and before.get('key'):
            entries[-1]['key'] = before['key']

    def family_of(name):
        return re.sub(r'[ _]*\d+%?( \(KK\))?( #\d+)?$', '', name)
    names = {entry['name'] for entry in entries} | {face['name'] for face in library if english(face['source']) == face['source']}
    families = {}
    for name in names:
        families[family_of(name)] = families.get(family_of(name), 0) + 1
    for entry in entries:
        family = family_of(entry['name'])
        if entry['source'] in known:
            entry['catalog'] = known[entry['source']]['catalog']
        elif english(entry['source']) != entry['source']:
            entry['catalog'] = f'{CATALOG}/Koikatsu'
        elif families[family] >= 3:
            entry['catalog'] = f"{CATALOG}/{family.replace('/', '-')}"
        else:
            entry['catalog'] = f'{CATALOG}/Others'
    return entries, repeated


def shapes_file(context, rig):
    for folder in (rig.get('kkbp_import_dir'), context.scene.kkbp.import_dir):
        if folder:
            path = Path(bpy.path.abspath(folder)) / SHAPES
            if path.is_file():
                return str(path)
    return ''


# ---------------------------------------------------------------- operators

def selected_rig(context):
    obj = context.object
    if obj is not None and obj.type == 'MESH':
        obj = next((m.object for m in obj.modifiers if m.type == 'ARMATURE' and m.object), None)
    return obj if obj is not None and obj.type == 'ARMATURE' else None


class add_face_control_op(bpy.types.Operator):
    bl_idname = 'kkbp.add_face_control'
    bl_label = 'Add face control'
    bl_description = ('Adds the "Cara" (face) bone to the selected rig. It moves the shape keys of the face. '
                      'The faces of the library are applied on that bone')
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return selected_rig(context) is not None

    def execute(self, context):
        rig = selected_rig(context)
        try:
            body, count, note = add_face_control(context, rig)
        except Exception as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        self.report({'WARNING'} if note else {'INFO'},
                    f'Face control ready: bone "{BONE}" with {count} shape keys of {body.name}. {note}'.strip())
        return {'FINISHED'}


class remove_face_control_op(bpy.types.Operator):
    bl_idname = 'kkbp.remove_face_control'
    bl_label = 'Remove face control'
    bl_description = 'Removes the "Cara" (face) bone and its drivers. The shape keys keep the current face'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return has_control(selected_rig(context))

    def execute(self, context):
        remove_face_control(context, selected_rig(context))
        self.report({'INFO'}, 'Face control removed.')
        return {'FINISHED'}


class build_face_library(bpy.types.Operator):
    bl_idname = 'kkbp.build_face_library'
    bl_label = 'Create face library'
    bl_description = ('Only needed after pressing "Export faces" in CharaStudio (Ctrl+Shift+F11): adds those faces '
                      'to the library, here and in the Asset Browser')
    bl_options = {'REGISTER'}

    filepath: bpy.props.StringProperty(name='caras.kkfaces.json', subtype='FILE_PATH')
    filter_glob: bpy.props.StringProperty(default='*.kkfaces.json', options={'HIDDEN'})
    library: bpy.props.StringProperty(name='Library', subtype='DIR_PATH', default=str(DEFAULT_LIBRARY))
    shapes: bpy.props.StringProperty(name='the character\'s KK_BlendShapeInfo.json', subtype='FILE_PATH')

    @classmethod
    def poll(cls, context):
        return context.mode in {'OBJECT', 'POSE'} and selected_rig(context) is not None

    def invoke(self, context, event):
        if not self.shapes:
            self.shapes = shapes_file(context, selected_rig(context))
        default = DEFAULT_GAME / FACES_FILE
        if not self.filepath and default.exists():
            self.filepath = str(default)
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        rig = selected_rig(context)
        started = time.monotonic()
        try:
            source = Path(bpy.path.abspath(self.filepath))
            data = json.loads(source.read_text(encoding='utf-8'))
            if data.get('format') != 'KKBPStudioFaces':
                raise ValueError('is not a KKBP Studio Faces file')
            shapes = Path(bpy.path.abspath(self.shapes))
            if shapes.name != SHAPES or not shapes.is_file():
                raise ValueError(f'missing {SHAPES} from the KKBP export of this character')
            face_keys_module.use_table(shapes.parent)
            patterns = json.loads(shapes.read_text(encoding='utf-8-sig'))
        except Exception as error:
            self.report({'ERROR'}, f'Could not read: {error}')
            return {'CANCELLED'}
        library = Path(bpy.path.abspath(self.library))
        if not library.is_dir():
            self.report({'ERROR'}, f'The library folder does not exist: {library}')
            return {'CANCELLED'}
        try:
            body, _count, note = add_face_control(context, rig)
            if note:
                raise RuntimeError(note)
            allowed = {name for name in face_keys(rig, body) if not name.startswith(EXTRA)}
            entries, repeated = read_faces(data, patterns, allowed, library_faces(library))
            if not entries:
                raise ValueError('the file has no faces')
            # The extras of this file: also on this character, so its actions can key them.
            sources = {entry['source'] for entry in entries}
            kept_faces = [face for face in library_faces(library) if face['source'] not in sources]
            body, _count, note = add_face_control(context, rig, library_extras(face_presets.with_presets(entries + kept_faces)))
            if note:
                raise RuntimeError(note)
        except Exception as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        try:
            kept = write_library(context, rig, body, library, source.parent, entries)
        except Exception as error:
            self.report({'ERROR'}, f'Could not save the library: {error}')
            return {'CANCELLED'}

        seconds = round(time.monotonic() - started)
        lines = [f'{len(entries)} faces · {seconds} s', f'Saved in {library / FOLDER}',
                 'Below, in "CharaStudio faces", they are applied with one click.',
                 f'In the Asset Browser: Pose Mode, select the bone "{BONE}" and double-click the face.']
        if kept:
            lines.append(f'{kept} faces you already had that are not in this export stay as they were.')
        if repeated:
            lines.append(f'{len(repeated)} were skipped for being the same as another.')
            print('KKBP repeated faces:', '; '.join(repeated))
        if not data.get('complete'):
            lines.append('This export comes from an old KKBP Studio Poses: without sliders, eyebrows or gaze.')
        self.report({'INFO'}, lines[0])

        def draw(menu, _context):
            for line in lines:
                menu.layout.label(text=line)
        if not bpy.app.background:      # without a window Blender crashes on a popup
            context.window_manager.popup_menu(draw, title='Done', icon='CHECKMARK')
        return {'FINISHED'}


def write_library(context, rig, body, library, pictures, entries):
    """Save the faces as pose assets and as a .json for the panel. Faces of the library that this
    export does not bring are kept. Returns how many."""
    folder = library / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    target, listing = folder / f'{LIBRARY}.blend', library_file(library)
    pb = rig.pose.bones[BONE]
    names = [n for n in face_keys(rig, body)] + [n for n in CONTROLS if n in pb]
    rest = {name: CONTROLS[name][0] if name in CONTROLS else 0.0 for name in names}
    sources = {entry['source'] for entry in entries}
    catalog_ids = ensure_catalogs(library, sorted({entry['catalog'] for entry in entries}))

    kept_actions, kept_faces = [], []
    if target.is_file():
        with bpy.data.libraries.load(str(target), link=False) as (there, here):
            here.actions = list(there.actions)
        for action in here.actions:
            source = re.search(r'ExpressionControl > (.*?)\. (?:Solo la cara|Face only)', action.asset_data.description) if action.asset_data else None
            if source is None or source.group(1) in sources:
                bpy.data.actions.remove(action)
            else:
                kept_actions.append(action)
        kept_faces = [face for face in library_faces(library) if face['source'] not in sources]

    saved_values = {name: pb.get(name) for name in names}
    rig.animation_data_create()
    saved_action = rig.animation_data.action
    saved_slot = getattr(rig.animation_data, 'action_slot', None)
    rig.animation_data.action = None
    actions = []
    wm = context.window_manager
    wm.progress_begin(0, len(entries) + 1)
    try:
        # A face sets every control, so nothing of the one before is left behind.
        for action in kept_actions:
            present = {fc.data_path for fc in action_curves(action)}
            missing = [n for n in names if f'pose.bones["{BONE}"]{prop_path(n)}' not in present]
            if missing:
                rig.animation_data.action = action
                if rig.animation_data.action_slot is None and action.slots:
                    rig.animation_data.action_slot = action.slots[0]
                for name in missing:
                    pb[name] = rest[name]
                    pb.keyframe_insert(prop_path(name), frame=1, group=BONE)
                rig.animation_data.action = None
        for index, entry in enumerate(entries):
            wm.progress_update(index)
            values = dict(entry['values'])
            if entry['extra']:
                values[extra_key(entry)] = 1.0
            action = bpy.data.actions.new(entry['name'])
            actions.append(action)
            rig.animation_data.action = action
            for name in names:
                pb[name] = float(values.get(name, rest[name]))
                pb.keyframe_insert(prop_path(name), frame=1, group=BONE)
            rig.animation_data.action = None
            action.asset_mark()
            action.asset_data.catalog_id = catalog_ids.get(entry['catalog'], '')
            action.asset_data.tags.new(TAG, skip_if_exists=True)
            action.asset_data.description = (f"CharaStudio > ExpressionControl > {entry['source']}. "
                                             f'Face only (bone "{BONE}").')
            action.use_fake_user = True
            if entry['preview']:
                set_preview(action, pictures / entry['preview'])
        bpy.data.libraries.write(str(target), set(actions + kept_actions), fake_user=True, compress=True)
        thumbnails = folder / 'miniaturas'
        thumbnails.mkdir(exist_ok=True)
        for entry in entries:
            if entry['preview'] and (pictures / entry['preview']).is_file():
                picture = thumbnails / (re.sub(r'[^\w ()%.-]', '_', entry['name']) + '.png')
                shutil.copyfile(pictures / entry['preview'], picture)
                entry['preview'] = f'miniaturas/{picture.name}'
            else:
                entry['preview'] = None
        listing.write_text(json.dumps({'format': 'KKBPCaras', 'version': 1, 'faces': entries + kept_faces},
                                      ensure_ascii=False, indent=1), encoding='utf-8')
    finally:
        wm.progress_end()
        for action in actions + kept_actions:
            bpy.data.actions.remove(action)
        for name, value in saved_values.items():
            if value is not None:
                pb[name] = value
        rig.animation_data.action = saved_action
        if saved_slot is not None and saved_action is not None:
            try:
                rig.animation_data.action_slot = saved_slot
            except Exception:
                pass
        context.view_layer.update()
    return len(kept_actions)


def action_curves(action):
    for layer in action.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                yield from bag.fcurves


# ---------------------------------------------------------------- one-click faces

_previews = None


def thumbnail(face):
    """Icon of a face's picture, loaded once."""
    global _previews
    if face.get('preview'):
        path = library_file().parent / face['preview']
    elif face.get('preset'):
        path = face_presets.picture(face)
    else:
        return 0
    if _previews is None:
        _previews = bpy.utils.previews.new()
    try:
        key = f'{path}:{path.stat().st_mtime_ns}'
        return (_previews[key] if key in _previews else _previews.load(key, str(path), 'IMAGE')).icon_id
    except (OSError, KeyError):
        return 0


def set_face(rig, values, extra_name, amount=1.0, key=False):
    """Put a face on the "Cara" bone. amount < 1 leaves it halfway from the neutral face.
    The face board goes back to its place, so the face is the one of the picture."""
    face_board.to_rest(rig)
    if key:
        face_board.key_controls(rig)
    pb = rig.pose.bones[BONE]
    values = dict(values)
    if any(obj.data.shape_keys and obj.data.shape_keys.get(face_keys_module.REST) for obj in rig_meshes(rig)):
        values.pop(face_keys_module.DEFAULT, None)          # the eyes of the game are there without a control
    if extra_name:
        values[extra_name] = 1.0
    names = {n for n in pb.keys() if n in CONTROLS or n.startswith(PREFIXES)}
    for name in names:
        rest = CONTROLS[name][0] if name in CONTROLS else 0.0
        pb[name] = rest + (float(values.get(name, rest)) - rest) * amount
        if key:
            pb.keyframe_insert(prop_path(name), group=BONE)
    rig.update_tag()
    for obj in rig_meshes(rig):
        if obj.data.shape_keys:
            obj.data.shape_keys.update_tag()
    return sorted(set(values) - names)


class apply_face(bpy.types.Operator):
    bl_idname = 'kkbp.apply_face'
    bl_label = 'Apply this face'
    bl_description = ('Puts the face on the selected character. With auto keying on, '
                      'or with Shift, it also creates the keyframes')
    bl_options = {'REGISTER', 'UNDO'}

    face: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    amount: bpy.props.FloatProperty(name='Strength', default=1.0, min=0.0, max=1.0)
    key: bpy.props.BoolProperty(name='Create keyframes', default=False)

    @classmethod
    def poll(cls, context):
        return has_control(selected_rig(context))

    def invoke(self, context, event):
        self.key = event.shift or context.scene.tool_settings.use_keyframe_insert_auto
        return self.execute(context)

    def execute(self, context):
        rig = selected_rig(context)
        face = next((f for f in all_faces() if f['name'] == self.face), None)
        if face is None:
            self.report({'ERROR'}, f'The library does not have the face "{self.face}".')
            return {'CANCELLED'}
        missing = set_face(rig, face['values'], extra_key(face), self.amount, self.key)
        if missing:
            self.report({'WARNING'}, 'This character lacks controls of this face. Press the update icon of "CharaStudio faces".')
        return {'FINISHED'}


class face_page(bpy.types.Operator):
    bl_idname = 'kkbp.face_page'
    bl_label = 'More faces'
    bl_description = 'Shows the next or the previous faces'
    bl_options = {'INTERNAL'}

    step: bpy.props.IntProperty(default=1, options={'HIDDEN'})

    def execute(self, context):
        wm = context.window_manager
        pages = page_count(chosen_faces(wm.kkbp_emocion))
        wm.kkbp_face_page = (min(wm.kkbp_face_page, pages - 1) + self.step) % pages
        return {'FINISHED'}


def emotion_of(face):
    return face['catalog'].split('/', 1)[-1]


def emotion_order(name):
    return name in ('Others', 'Koikatsu'), name.lower()


def chosen_faces(emotion):
    """The faces of an emotion, or all of them in the order of the menu."""
    if emotion == ALL:
        return sorted(all_faces(), key=lambda face: emotion_order(emotion_of(face)))
    return [face for face in all_faces() if emotion_of(face) == emotion]


def page_count(faces):
    return max(1, -(-len(faces) // PER_PAGE))


def family_items(_self, _context):
    global _families
    faces = all_faces()
    names = sorted({emotion_of(face) for face in faces}, key=emotion_order)
    _families = [(ALL, f'All ({len(faces)})', 'Every face, in pages')] + [(n, n, '') for n in names]
    return _families


_families = []


def register_props():
    def first_page(wm, _context):
        wm.kkbp_face_page = 0
    bpy.types.WindowManager.kkbp_emocion = bpy.props.EnumProperty(name='Emotion', items=family_items, update=first_page)
    bpy.types.WindowManager.kkbp_face_page = bpy.props.IntProperty(name='Page', min=0)


def unregister_props():
    global _previews
    del bpy.types.WindowManager.kkbp_emocion, bpy.types.WindowManager.kkbp_face_page
    if _previews is not None:
        bpy.utils.previews.remove(_previews)
        _previews = None


def draw_panel(layout, context):
    """Big buttons only for what is missing. Once the face works they are small icons next to the title."""
    box = layout.box()
    title = box.row()
    title.label(text='CharaStudio faces', icon='MONKEY')
    rig, faces = selected_rig(context), all_faces()
    if not has_control(rig):
        row = box.row()
        row.enabled = rig is not None
        row.operator(add_face_control_op.bl_idname, icon='BONE_DATA')
        return
    body = bpy.data.objects.get(rig[MARKER])
    keys = body.data.shape_keys if body is not None and body.type == 'MESH' else None
    mixed = keys is not None and keys.get(face_keys_module.CLEAN) != face_keys_module.VERSION
    icons = title.row(align=True)
    icons.alignment = 'RIGHT'
    if mixed:
        box.row().operator(add_face_control_op.bl_idname, text='Update: correct its expressions', icon='ERROR')
    else:
        icons.operator(add_face_control_op.bl_idname, text='', icon='FILE_REFRESH', emboss=False)
    if faces:
        icons.operator(build_face_library.bl_idname, text='', icon='ASSET_MANAGER', emboss=False)
    else:
        box.row().operator(build_face_library.bl_idname, icon='ASSET_MANAGER')
    icons.operator(remove_face_control_op.bl_idname, text='', icon='X', emboss=False)
    if not faces:
        return
    face_presets.draw_button(box, icons, faces)
    wm = context.window_manager
    box.prop(wm, 'kkbp_emocion')
    chosen = chosen_faces(wm.kkbp_emocion)
    pages = page_count(chosen)
    page = min(wm.kkbp_face_page, pages - 1)
    if pages > 1:
        row = box.row(align=True)
        row.operator(face_page.bl_idname, text='', icon='TRIA_LEFT').step = -1
        middle = row.row()
        middle.alignment = 'CENTER'
        middle.label(text=f'{page + 1} / {pages}')
        row.operator(face_page.bl_idname, text='', icon='TRIA_RIGHT').step = 1
    grid = box.grid_flow(row_major=True, columns=3, even_columns=True, even_rows=True, align=True)
    for face in chosen[page * PER_PAGE:(page + 1) * PER_PAGE]:
        cell = grid.column(align=True)
        icon = thumbnail(face)
        if icon:
            cell.template_icon(icon_value=icon, scale=4.5)
        cell.operator(apply_face.bl_idname, text=face['name']).face = face['name']
    face_board.draw(box, context)
