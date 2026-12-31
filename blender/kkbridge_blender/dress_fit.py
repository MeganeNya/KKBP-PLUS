"""Clothes made on Koikatsu's body, fitted to a character that is not from Koikatsu.

They arrive worn by a mannequin: a character of the game with every slider in the middle, which is also the average body
that KK Sliders (kk_sliders/fitting.py) knows how to put inside any character. Three steps:
- place: each vertex goes where its part of the body is in the other character, at the thickness it has there. What hangs
  from one bone (glasses, a bag) keeps its shape;
- room: what would be inside the body goes out, with the cloth around it, so no piece breaks;
- weights: the ones of the character's own bones, taken from its skin, part by part (a sleeve never follows the trunk).
"""
import re

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

COVERED = 'KKBridge under clothes'      # vertex group and modifier: what the clothes hide in the character
MASKS_OFF = 'kkbridge_masks_off'         # on the skin: {outfit: its own Mask modifiers that are off with it}
HEM = 0.06                              # metres that stay behind a hem: on another body it may end higher
GAP = 0.0035                            # metres between the skin and the cloth, on a body of 1.6 m
SEE_THROUGH = re.compile(r'panst|lens|glass', re.I)        # materials of the game that let see what is behind
SKIRT = re.compile(r'(^|[-_])(cf_)?[jds]_?_?sk[_-]', re.I)
PARTS = {'arm': 'upper_arm', 'elbow': 'lower_arm', 'wrist': 'hand', 'leg': 'thigh', 'knee': 'shin', 'ankle': 'foot', 'toe': 'toe'}
FINGERS = {'thumb': 'thumb', 'indexfinger': 'index', 'middlefinger': 'middle', 'ringfinger': 'ring', 'littlefinger': 'little'}


def tools():
    """KK Sliders, which measures the bodies. None if it is not there."""
    try:
        from kk_sliders import fitting, fixes
    except ImportError:
        return None
    return fitting, fixes


def problem(rig):
    """Why clothes cannot be fitted to this character, or None."""
    found = tools()
    if found is None:
        return 'for a character that is not from Koikatsu enable the add-on KK Sliders, which measures its body'
    fitting, fixes = found
    try:
        fitting.model()
        state = fitting.read_state(rig, fixes.read(rig))
    except Exception as error:          # KK Sliders says what it needs
        return f'KK Sliders could not measure {rig.name}: {error}'
    return None if state and state.get('fit') else f'KK Sliders does not find the body of {rig.name}: look at its panel'


# ---------------------------------------------------------------- the mannequin

def group_of(rig, name, index, groups, seen):
    """Part of the body of a bone of KKBP: 'trunk', 'thigh.L'... and, if it is an accessory, the first of its bones: all
    of them go in one piece."""
    if name in seen:
        return seen[name]
    plain = name.removeprefix('DEF-')
    side = 'L' if re.match(r'Left ', plain) or plain.endswith('_L') else 'R'
    limb = re.match(r'(?:Left|Right) (\w+)', plain)
    finger = re.match(r'(\w+Finger|Thumb)(Palm|\d)_[LR]$', plain)
    if plain in index:
        found = groups[index[plain]], ''
    elif limb and limb[1] in PARTS:
        found = f'{PARTS[limb[1]]}.{side}', ''
    elif finger and finger[1].lower() in FINGERS:
        found = (f'hand.{side}' if finger[2] == 'Palm' else f'{FINGERS[finger[1].lower()]}{finger[2]}.{side}'), ''
    elif plain in ('Neck', 'Head'):
        found = plain.lower(), ''
    elif re.match(r'(Hips|Spine|Chest|Upper Chest|cf_[sjd]_)', plain):
        found = 'trunk', ''
    else:
        bone = rig.data.bones.get(name)
        above = bone.parent if bone else None
        part, first = group_of(rig, above.name, index, groups, seen) if above else ('trunk', '')
        found = part, first or (name if bone else '')
    seen[name] = found
    return found


def to_model(rig, base):
    """Matrix from the space of the mannequin's rig to the one of the average body: they only differ in size and place."""
    here, there = [], []
    for name, world in zip(base['names'], base['worlds']):
        bone = next((rig.data.bones[key] for key in (name, 'DEF-' + name) if key in rig.data.bones), None)
        if bone:
            here.append(bone.head_local[:])
            there.append(world[:3, 3])
    if len(here) < 20:
        raise ValueError('that rig is not from KKBP')
    here, there = np.array(here), np.array(there)
    size = np.linalg.norm(there - there.mean(0)) / np.linalg.norm(here - here.mean(0))
    return size, there.mean(0) - here.mean(0) * size


# ---------------------------------------------------------------- meshes

def coordinates(obj, matrix):
    """Its points at rest, with the shape keys that are on: some bodies only have their real shape with them."""
    mesh = obj.data
    points = np.empty(len(mesh.vertices) * 3, np.float32)
    keys = mesh.shape_keys
    (keys.reference_key.points if keys else mesh.vertices).foreach_get('co', points)
    points = points.reshape(-1, 3).astype(float)
    if keys and keys.use_relative and not obj.show_only_shape_key:
        moved, known = np.zeros_like(points), {}

        def of(key):
            if key.name not in known:
                there = np.empty(len(points) * 3, np.float32)
                key.points.foreach_get('co', there)
                known[key.name] = there.reshape(-1, 3).astype(float)
            return known[key.name]
        for key in keys.key_blocks:
            if key != keys.reference_key and not key.mute and abs(key.value) > 1e-4 and not follows_pose(keys, key):
                change = (of(key) - of(key.relative_key)) * key.value
                if key.vertex_group in obj.vertex_groups:
                    group = obj.vertex_groups[key.vertex_group].index
                    change *= np.array([sum(cell.weight for cell in vertex.groups if cell.group == group) for vertex in mesh.vertices])[:, None]
                moved += change
        points += moved
    matrix = np.array(matrix)
    return points @ matrix[:3, :3].T + matrix[:3, 3]


def follows_pose(keys, key):
    """Does a bone that moves drive this shape key? It is not the shape at rest."""
    path = f'key_blocks["{key.name}"].value'
    return any(driver.data_path == path and any(variable.type != 'SINGLE_PROP' for variable in driver.driver.variables)
               for driver in (keys.animation_data.drivers if keys.animation_data else ()))


def weights_of(obj):
    """Vertex, group and weight of a mesh, in three rows."""
    cells = [(vertex.index, cell.group, cell.weight) for vertex in obj.data.vertices for cell in vertex.groups if cell.weight > 1e-4]
    vertex, group, weight = zip(*cells) if cells else ((), (), ())
    return np.array(vertex, int), np.array(group, int), np.array(weight, float)


def edges_of(mesh):
    edges = np.empty(len(mesh.edges) * 2, np.int32)
    mesh.edges.foreach_get('vertices', edges)
    return edges.reshape(-1, 2)


def welded(points, edges, near=1e-5):
    """The seams of a KKBP mesh are open: vertices in the same place count as one. Returns the number of each vertex."""
    keys = np.round(points / near).astype(np.int64)
    _, number = np.unique(keys, axis=0, return_inverse=True)
    return number.ravel(), int(number.max()) + 1


class Cloth:
    """Averages over the edges of the cloth, with its seams closed."""

    def __init__(self, points, edges):
        self.number, self.count = welded(points, edges)
        pairs = self.number[edges]
        pairs = np.unique(np.sort(pairs[pairs[:, 0] != pairs[:, 1]], axis=1), axis=0)
        self.a, self.b = pairs[:, 0], pairs[:, 1]
        self.degree = np.maximum(np.bincount(pairs.ravel(), minlength=self.count), 1)[:, None]
        self.copies = np.bincount(self.number, minlength=self.count)[:, None]

    def join(self, values):
        out = np.zeros((self.count, values.shape[1]))
        np.add.at(out, self.number, values)
        return out / self.copies

    def smooth(self, values, times, keep=0.5):
        for _ in range(times):
            around = np.zeros_like(values)
            np.add.at(around, self.a, values[self.b])
            np.add.at(around, self.b, values[self.a])
            values = keep * values + (1 - keep) * around / self.degree
        return values

    def islands(self):
        """Number of the loose piece of each joined vertex."""
        label = np.arange(self.count)
        while True:
            low = label.copy()
            np.minimum.at(low, self.a, label[self.b])
            np.minimum.at(low, self.b, label[self.a])
            low = low[low]
            if (low == label).all():
                return label
            label = low


def opaque_faces(obj, start=0):
    thin = {number for number, slot in enumerate(obj.material_slots) if slot.material and SEE_THROUGH.search(slot.material.name)}
    return [[start + index for index in face.vertices] for face in obj.data.polygons if face.material_index not in thin]


def garments(obj):
    """For each material, a number for the garment it is of: KKBP names them "KK cf_m_bra_01 8380 00 · Look"."""
    names = [re.sub(r'( \d+)+( ·.*)?$', '', slot.material.name) if slot.material else '' for slot in obj.material_slots] or ['']
    known = sorted(set(names))
    return [known.index(name) for name in names]


def without_inner(obj, points, tree, foot):
    """Take away what another layer of the same outfit has over it, up to HEM behind the edge: in the game it is there and
    nobody sees it, but on another body it would come through. tree: the skin of the mannequin. foot: the vertices of the
    feet, where nothing is kept under the shoe.
    Returns how many went away, and which of the ones that stay have another layer over them."""
    outer = BVHTree.FromPolygons(points.tolist(), opaque_faces(obj))
    under = np.zeros(len(points), bool)
    for row, point in enumerate(points):
        near, normal, _face, distance = tree.find_nearest(Vector(point), 0.06)
        if near is None:
            continue
        way = (Vector(point) - near).normalized() if distance > 0.004 and (Vector(point) - near).dot(normal) > 0 else normal
        hit = outer.ray_cast(Vector(point) + way * 0.0004, way, 0.05)[0]
        under[row] = hit is not None
    cloth = Cloth(points, edges_of(obj.data))
    garment, names = np.zeros(len(points), int), garments(obj)
    for face in obj.data.polygons:
        garment[list(face.vertices)] = names[face.material_index]
    for one in np.unique(garment[under]):               # one that is inside of others and touches them comes out on another body
        mine = garment == one
        if under[mine].mean() > 0.6 and np.count_nonzero(~mine):
            others = BVHTree.FromPolygons(points.tolist(), [face for face in opaque_faces(obj) if garment[face[0]] != one])
            found = [others.find_nearest(Vector(point), 0.05) for point in points[mine]]
            over = np.array([distance if near is not None else 1.0 for near, _normal, _face, distance in found])
            if (over < 0.05).mean() > 0.6:
                under[np.flatnonzero(mine)[over < 0.008]] = True
    gone = under.copy()
    # layers of clothes that touch each other are welded in one piece: here each garment goes on its own
    label = cloth.islands()[cloth.number] * len(names) + garment
    for piece in np.unique(label[under]):               # near a hem, what goes under it stays
        mine = label == piece
        rows = np.flatnonzero(mine & ~under)
        if len(rows) < 0.03 * mine.sum():
            gone |= mine
        else:
            inside = np.flatnonzero(mine & under)
            gone[inside] = (distance_to(points[rows], points[inside]) > HEM) | foot[inside]
    if gone.any():
        work = bmesh.new()
        work.from_mesh(obj.data)
        work.verts.ensure_lookup_table()
        bmesh.ops.delete(work, geom=[work.verts[int(row)] for row in np.flatnonzero(gone)], context='VERTS')
        work.to_mesh(obj.data)
        work.free()
        obj.data.update()
    return int(gone.sum()), under[~gone]


def distance_to(some, points):
    tree = KDTree(len(some))
    for number, point in enumerate(some):
        tree.insert(point, number)
    tree.balance()
    return np.array([tree.find(point)[2] for point in points])


# ---------------------------------------------------------------- the three steps

class Foot:
    """Shoes go from one foot to the other as a box: the sole stays flat, and only turns to where the foot points."""

    def __init__(self, first, second):
        """Each one: ankle, toe joint and skin of the foot."""
        self.start, self.axes, low, high = self.box(*first)
        self.start2, self.axes2, low2, high2 = self.box(*second)
        self.rate = (high2 - low2) / np.maximum(high - low, 1e-6)
        self.rate[2] = np.sqrt(self.rate[0] * self.rate[1])     # up to where the foot reaches depends on the weights of each one
        self.low, self.low2 = low, low2

    @staticmethod
    def box(ankle, toe, skin):
        front = (toe - ankle) * (1, 1, 0)
        front /= np.linalg.norm(front)
        axes = np.stack((front, np.array((-front[1], front[0], 0.0)), np.array((0.0, 0.0, 1.0))))
        local = (skin - ankle) @ axes.T
        return ankle, axes, local.min(0), local.max(0)

    def there(self, points):
        local = (points - self.start) @ self.axes.T
        return self.start2 + (self.low2 + (local - self.low) * self.rate) @ self.axes2


def place(points, share, names, fit, rigid, feet):
    """Where each vertex (in the average body) goes in the other character. share: vertex x group."""
    out, total = np.zeros_like(points), np.zeros(len(points))
    for column, group in enumerate(names):
        rows = np.flatnonzero(share[:, column] > 1e-3)
        if len(rows):
            kind, _, side = group.partition('.')
            way = feet[side] if kind in ('foot', 'toe') and side in feet else fit.map(group)
            out[rows] += share[rows, column, None] * way.there(points[rows])
            total[rows] += share[rows, column]
    out /= np.maximum(total, 1e-9)[:, None]
    for rows, group in rigid:                           # accessories: turned and scaled whole, around their middle
        middle, way = points[rows].mean(0), fit.map(group)
        size = way.scale(middle)
        turn = way.turn.T if hasattr(way, 'length') else np.eye(3)
        out[rows] = way.there(middle[None])[0] + (points[rows] - middle) @ turn * size
    return out


def signed(tree, points):
    """Distance to a closed body, negative inside, with the direction to go out."""
    depth, way = np.empty(len(points)), np.empty((len(points), 3))
    for row, point in enumerate(points):
        near, normal, _face, distance = tree.find_nearest(Vector(point))
        if near is None:
            depth[row], way[row] = 1.0, 0.0
            continue
        side = (Vector(point) - near).dot(normal)
        depth[row] = distance if side >= 0 else -distance
        away = (Vector(point) - near) * (1 if side >= 0 else -1)
        way[row] = normal if distance < 0.004 or away.dot(normal) < 0 else away.normalized()
    return depth, way


def room(cloth, points, before, tree, fixed, under, rounds=12):
    """Take the cloth out of the body. before: how far each vertex was from the mannequin's skin. under: the ones with
    another layer over them, which go close to the skin."""
    joined, wanted = cloth.join(points), np.clip(cloth.join(before[:, None])[:, 0], GAP, 0.02)
    low = cloth.smooth(cloth.join(under[:, None].astype(float)), 3)
    first, loose = joined.copy(), ~(cloth.join(fixed[:, None].astype(float))[:, 0] > 0.5)
    for step in range(rounds):
        depth, way = signed(tree, joined)
        need = np.where(loose, np.maximum(np.minimum(wanted, GAP * 2.5) - depth, 0), 0)
        if need.max() < 2e-4:
            break
        push = way * need[:, None]
        if step < rounds - 3:                            # the cloth around goes too, and at the end only what is still inside
            size = np.linalg.norm(push, axis=1)
            soft = cloth.smooth(push, 6)
            length = np.linalg.norm(soft, axis=1)
            push = np.where((size > length)[:, None], push, soft)
        joined += push
    moved = cloth.smooth(joined - first, 3)
    joined = first + moved
    depth, way = signed(tree, joined)
    joined += way * np.where(loose, np.maximum(GAP * 0.8 - depth, 0), 0)[:, None]
    depth, way = signed(tree, joined)
    joined -= way * np.where(loose, np.clip(depth - GAP * 0.3, 0, 0.01), 0)[:, None] * low
    return joined[cloth.number], depth


def out_of_skin(points, before, tree):
    """An accessory goes out whole, until it is as deep in the skin as it was in the mannequin."""
    points = points.copy()
    for _ in range(6):
        depth, way = signed(tree, points)
        need = np.clip(before, -0.01, 0.004) - depth
        bad = need > 5e-4
        if bad.mean() < 0.03:
            break
        push = (way[bad] * need[bad, None]).sum(0)
        size = np.linalg.norm(push)
        if size < 1e-6:
            break
        points += push / size * min(np.percentile(need[bad], 80), 0.01)
    return points


def body_weights(rig, meshes, groups, inside):
    """Of the skin of the character: points, bones x weight, and the share of each part of the body."""
    bones = [bone.name for bone in rig.data.bones if bone.use_deform or bone.name in groups]
    column, places, rows = {name: number for number, name in enumerate(bones)}, [], []
    for obj in meshes:
        points = coordinates(obj, inside(obj, rig))
        table = np.zeros((len(points), len(bones)), np.float32)
        names = {group.index: column[group.name] for group in obj.vertex_groups if group.name in column}
        vertex, group, weight = weights_of(obj)
        known = np.array([g in names for g in group], bool)
        np.add.at(table, (vertex[known], np.array([names[g] for g in group[known]], int)), weight[known])
        good = table.sum(1) > 1e-3
        places.append(points[good])
        rows.append(table[good] / table[good].sum(1, keepdims=True))
    return bones, np.concatenate(places), np.concatenate(rows)


def new_weights(points, share, names, skin, rows, bones, groups, near=6):
    """Weights of the cloth: from the closest skin of the same part of the body."""
    result = np.zeros((len(points), len(bones)), np.float32)
    part_of = np.array([groups.get(name, '') for name in bones])
    fall = {'hand': 'lower_arm', 'toe': 'foot', 'neck': 'trunk', 'head': 'neck'}
    for column, group in enumerate(names):
        mine = np.flatnonzero(share[:, column] > 0.02)
        if not len(mine):
            continue
        kind, dot, side = group.partition('.')
        own = np.flatnonzero(rows[:, part_of == group].sum(1) > 0.3)
        while len(own) < near and (kind in fall or kind[:-1] in FINGERS.values()):
            kind = fall.get(kind, 'hand')
            own = np.flatnonzero(rows[:, part_of == kind + (dot + side if kind not in ('neck', 'trunk') else '')].sum(1) > 0.3)
        if len(own) < near:
            continue
        tree = KDTree(len(own))
        for number, index in enumerate(own):
            tree.insert(skin[index], number)
        tree.balance()
        for row in mine:
            found = tree.find_n(points[row], near)
            pull = np.array([1 / max(distance, 1e-4) for _co, _index, distance in found])
            result[row] += share[row, column] * (pull / pull.sum()) @ rows[own[[index for _co, index, _d in found]]]
    total = result.sum(1, keepdims=True)
    if (total[:, 0] < 1e-6).any():
        result[total[:, 0] < 1e-6, bones.index(next(name for name in bones if groups.get(name) == 'trunk'))] = 1
    return result / np.maximum(result.sum(1, keepdims=True), 1e-9)


def write_weights(obj, table, bones, keep=8, least=0.01):
    obj.vertex_groups.clear()
    order = np.argsort(-table, axis=1)[:, :keep]
    small = np.zeros_like(table)
    np.put_along_axis(small, order, np.take_along_axis(table, order, 1), 1)
    small[small < least] = 0
    small /= np.maximum(small.sum(1, keepdims=True), 1e-9)
    for column in np.flatnonzero(small.max(0) > 0):
        group = obj.vertex_groups.new(name=bones[column])
        for row in np.flatnonzero(small[:, column] > 0):
            group.add((int(row),), float(small[row, column]), 'REPLACE')


# ---------------------------------------------------------------- all together

def fit(clothes, body, mannequin, rig, number='00'):
    """Fit the meshes of an outfit to `rig`, which is not from Koikatsu. body: the skin of the mannequin. The meshes stay
    in the rig. number: of this outfit in the character. Returns {'inside': share of the cloth that is still in the skin, 'meshes': the skin and clothes under it}."""
    found = tools()
    if found is None:
        raise ValueError('This character is not from Koikatsu: enable the add-on KK Sliders, which measures its body.')
    fitting, fixes = found
    base, state = fitting.model(), fitting.read_state(rig, fixes.read(rig))
    maps = fitting.Fit(state['fit'])
    groups, seen = state['fit']['groups'], {}
    size, move = to_model(mannequin, base)
    meshes = [obj for obj in fitting.skinned(rig) if obj not in clothes]
    meshes = [obj for obj in meshes if obj.visible_get()] or meshes
    skin_mesh = main_body(meshes, state)
    skin_points = coordinates(skin_mesh, fitting.in_rig(skin_mesh, rig))
    skin_faces = [tuple(face.vertices) for face in skin_mesh.data.polygons]
    first_tree = BVHTree.FromPolygons(coordinates(body, fitting.in_rig(body, mannequin)).tolist(),
                                      [tuple(face.vertices) for face in body.data.polygons])
    bones, skin, rows = body_weights(rig, [skin_mesh], groups, fitting.in_rig)
    report, ready = {'skin': skin_mesh.name}, []
    feet, own = {}, skin_points @ maps.back
    for side, sign in ('L', 1), ('R', -1):
        ends = f'foot.{side}', f'toe.{side}'
        if all(end in state['fit']['joints'] for end in ends):      # the skin close to the floor, up to the ankle
            sole = lambda points: points[(points[:, 0] * sign > 0) & (points[:, 2] < points[:, 2].min() + 0.05)]
            feet[side] = Foot((*(base['joints'][end] for end in ends), sole(base['points'].astype(float))),
                              (*(np.array(state['fit']['joints'][end]) for end in ends), sole(own)))
    for obj in clothes:
        obj.data = obj.data.copy() if obj.data.users > 1 else obj.data
        if obj.data.shape_keys:
            obj.shape_key_clear()
        points = coordinates(obj, fitting.in_rig(obj, mannequin))
        ankle = base['joints']['foot.L'][2]
        inner, under = without_inner(obj, points, first_tree, (points * size + move)[:, 2] < ankle + 0.03)
        points = coordinates(obj, fitting.in_rig(obj, mannequin))
        vertex, group, weight = weights_of(obj)
        names = {item.index: item.name for item in obj.vertex_groups}
        parts = {number: group_of(mannequin, name, base['index'], base['groups'], seen) for number, name in names.items()
                 if name in mannequin.data.bones}
        known = np.array([g in parts for g in group], bool)
        vertex, group, weight = vertex[known], group[known], weight[known]
        kinds = sorted({part for part, _ in parts.values()})
        share = np.zeros((len(points), len(kinds)))
        np.add.at(share, (vertex, np.array([kinds.index(parts[g][0]) for g in group], int)), weight)
        alone = np.zeros(len(points))
        np.add.at(alone, vertex, weight * np.array([bool(parts[g][1]) for g in group], float))
        share /= np.maximum(share.sum(1, keepdims=True), 1e-9)
        hung, rigid = alone > 0.9, []
        if hung.any():
            firsts = sorted({first for _part, first in parts.values()})
            holder, strong = np.full(len(points), -1), np.argsort(weight)
            holder[vertex[strong]] = [firsts.index(parts[g][1]) for g in group[strong]]
            rigid = [(np.flatnonzero(hung & (holder == number)), next(part for part, first in parts.values() if first == firsts[number]))
                     for number in np.unique(holder[hung])]
        there = place(points * size + move, share, kinds, maps, rigid, feet) @ maps.frame.T
        ready.append((obj, there, share, kinds, hung, rigid, signed(first_tree, points)[0], under, inner))
    private = private_parts(skin_mesh, own, groups, state['fit']['joints'])
    stay, report['put away'], trimmed, bound, uncovered = own_clothes(rig, ready, meshes, skin_mesh, skin_points, fitting.in_rig, number, private, maps.back)
    # The cloth goes over the skin and over what the character keeps on.
    points, faces = skin_points.tolist(), list(skin_faces)
    for obj in stay:
        gone = trimmed.get(obj.name, np.zeros(len(obj.data.vertices))) > 0.5
        faces += [[len(points) + index for index in face.vertices] for face in obj.data.polygons if not gone[list(face.vertices)].any()]
        points += coordinates(obj, fitting.in_rig(obj, rig)).tolist()
    tree = BVHTree.FromPolygons(points, faces)
    for obj, there, share, kinds, hung, rigid, before, under, inner in ready:
        cloth = Cloth(there, edges_of(obj.data))
        shoe = np.zeros(len(there), bool)               # a shoe keeps its shape: what is hidden is the foot
        foot = share[:, [kind.partition('.')[0] in ('foot', 'toe') for kind in kinds]].sum(1) > 0.5
        label = cloth.islands()[cloth.number]
        for piece in np.unique(label[foot]):
            mine = foot & (label == piece)
            shoe[mine] = np.median(before[mine]) > 0.004
        there, _depth = room(cloth, there, before, tree, hung | shoe, under)
        for rows_, _group in rigid:
            there[rows_] = out_of_skin(there[rows_], before[rows_], tree)
        table = new_weights(there, share, kinds, skin, rows, bones, groups)
        table = cloth.smooth(cloth.join(table), 4)[cloth.number]
        for rows_, _group in rigid:                      # in one piece
            table[rows_] = table[rows_].mean(0)
        depth = signed(tree, there)[0][~hung]
        report[obj.name] = {'vertices': len(there), 'inner taken away': inner, 'inside': float((depth < 0).mean()) if len(depth) else 0.0,
                            'deepest': float(min(depth.min(), 0)) if len(depth) else 0.0}
        put(obj, rig, there, table, bones)
    floor = own[:, 2].min()

    def foot(sign):
        def inside(points):
            points = points @ maps.back
            return (points[:, 0] * sign > 0) & (points[:, 2] < floor + 0.065)
        return inside
    close = private.hips | private.chest               # and the folds between those points
    close |= distance_to(skin_points[close], skin_points) < 0.01
    report['hidden'] = cover(rig, clothes, [skin_mesh, *stay], fitting.in_rig, [foot(1), foot(-1)], number, trimmed, bound, close,
                             {obj.name: hung for obj, _there, _share, _kinds, hung, *_ in ready})
    report['skin shown'] = uncovered
    return report


class Private:
    """What is never left without cloth: rows of the skin, the heights between which own shorts can be cut, and the ones
    where an own top is."""

    def __init__(self, hips, chest, crotch, lowest, top):
        self.hips, self.chest, self.crotch, self.lowest, self.top = hips, chest, crotch, lowest, top


def private_parts(skin_mesh, own, groups, joints):
    """own: the points of the skin as KK Sliders measures bodies: standing, looking at -Y, in metres."""
    share = {}
    names = {group.index: str(groups.get(group.name, '')).partition('.')[0] for group in skin_mesh.vertex_groups}
    vertex, group, weight = weights_of(skin_mesh)
    for part in 'trunk', 'thigh':
        share[part] = np.zeros(len(own))
        mine = np.array([names.get(g) == part for g in group], bool)
        np.add.at(share[part], vertex[mine], weight[mine])
    hip, knee, neck, hips = (float(np.array(joints[name])[2]) for name in ('thigh.L', 'shin.L', 'neck', 'hips'))
    leg, chest, height = hip - knee, neck - hips, own[:, 2]
    trunk = share['trunk'] > 0.5
    middle = trunk & (np.abs(own[:, 0]) < 0.03 * leg)
    crotch = min(float(height[middle].min()) if middle.any() else hip, hip - 0.12 * leg)
    crotch = max(crotch, hip - 0.25 * leg)
    lower = (share['trunk'] + share['thigh'] > 0.5) & (height > crotch - 0.02 * leg) & (height < hip + 0.1 * leg)
    upper, tips = np.zeros(len(own), bool), []
    for side in 1, -1:
        front = np.flatnonzero(trunk & (own[:, 0] * side > 0.1 * chest) & (height > hips + 0.35 * chest) & (height < hips + 0.85 * chest))
        if len(front):
            tip = own[front[np.argmin(own[front, 1])]]
            tips.append(tip[2])
            upper |= trunk & (np.linalg.norm(own - tip, axis=1) < 0.13 * chest)
    around = (min(tips) - 0.2 * chest, max(tips) + 0.1 * chest) if tips else (hips, neck)
    return Private(lower, upper, crotch, hip - 0.3 * leg, around)


def outside(skin_mesh, skin_points, ways, rows):
    """Which of these rows can be seen from somewhere if there are no clothes. Some bodies have more skin inside."""
    tree = BVHTree.FromPolygons(skin_points.tolist(), [tuple(face.vertices) for face in skin_mesh.data.polygons])
    turn = np.arange(64) + 0.5
    down, around = np.arccos(1 - turn / 32), np.pi * (1 + 5 ** 0.5) * turn
    rays = np.stack([np.cos(around) * np.sin(down), np.sin(around) * np.sin(down), np.cos(down)], 1)
    out = np.zeros(len(skin_points), bool)
    for row in np.flatnonzero(rows):
        front = rays @ ways[row]
        start = Vector(skin_points[row] + ways[row] * 0.0015)
        out[row] = any(tree.ray_cast(start, Vector(rays[ray]), 3)[0] is None for ray in np.argsort(-front) if front[ray] > 0.15)
    return out


def own_clothes(rig, ready, meshes, skin_mesh, skin_points, inside, number, private, back):
    """What the character was wearing where the new clothes go is put away whole, and its skin is seen again where it was cut
    under it. If the new clothes leave the hips or the breasts without cloth, what it had there stays: at the hips, as shorts.
    Returns (the ones that stay, names of the ones put away, {name: rows that are cut from one that stays}, {name: rows of it
    that are needed, whatever is over them}, how much skin is seen again)."""
    points, faces = [], []
    for obj, there, _share, _kinds, hung, *_ in ready:  # glasses and hats do not count: under them the hair stays
        faces += [face for face in opaque_faces(obj, len(points)) if not hung[face[0] - len(points)]]
        points += there.tolist()
    tree = BVHTree.FromPolygons(points, faces)
    dressed = np.array([tree.find_nearest(Vector(point), 0.04)[0] is not None for point in skin_points.tolist()])
    ways = normals_of(skin_mesh, inside(skin_mesh, rig))

    def seen(rows, tight):
        """Which of these rows have no new cloth over them. tight: right over them, because a skirt goes up."""
        bare = np.zeros(len(skin_points), bool)
        for row in np.flatnonzero(rows):                # the ray starts under the skin: the cloth may still be in it
            bare[row] = tree.ray_cast(Vector(skin_points[row] - ways[row] * 0.025), Vector(ways[row]), 0.05 if tight else 0.25)[0] is None
        return bare
    for zone in private.hips, private.chest:
        zone &= outside(skin_mesh, skin_points, ways, zone)
    # The skin can come cut under its own clothes. A mask that a driver moves cannot be put off: there everything stays as it was.
    cut, driven = cut_by_its_masks(skin_mesh, False), cut_by_its_masks(skin_mesh, True)
    stuck = seen(driven, False)
    needs = [bare if bare.sum() > 0.03 * max(zone.sum(), 1) else np.zeros(len(bare), bool)
             for zone, bare in ((private.hips, seen(private.hips, True)), (private.chest, seen(private.chest, False)))]
    near = KDTree(len(skin_points))
    for row, point in enumerate(skin_points):
        near.insert(point, row)
    near.balance()
    stay, away, trimmed, worn = [], [], {}, []
    for obj in meshes:
        if obj == skin_mesh:
            continue
        places = coordinates(obj, inside(obj, rig))
        found = [near.find(point) for point in places[::max(1, len(places) // 1500)]]
        rows = np.array([index for _co, index, _distance in found])
        close = np.median([distance for _co, _index, distance in found])
        over = dressed[rows].mean()
        if over > 0.6 and close < 0.06:
            worn.append((obj, places, rows))
        elif close < 0.02:
            stay.append(obj)

    def over_need(places, obj, need):
        """Which of the rows that need cloth have this one over them, or in the place of the skin where that is cut."""
        cloth = BVHTree.FromPolygons(places.tolist(), [tuple(face.vertices) for face in obj.data.polygons])
        return np.array([cloth.ray_cast(Vector(skin_points[row] - ways[row] * 0.005), Vector(ways[row]), 0.05)[0] is not None
                         or bool(cut[row]) and cloth.find_nearest(Vector(skin_points[row]), 0.03)[0] is not None
                         for row in np.flatnonzero(need)[::max(1, int(need.sum()) // 400)]])
    whole = {obj.name for obj, _places, rows in worn if stuck[rows].mean() >= 0.05}
    line, parts, held = cut_line(private, back, tree, skin_points, ways), {}, np.zeros(len(skin_points), bool)
    for need, zone, low, high in ((needs[0], private.hips, line, np.inf), (needs[1], private.chest, *private.top)):
        if not need.any():
            continue
        tall = (skin_points @ back)[:, 2]
        held |= zone & (tall > low + 0.006) & (tall < high - 0.006)     # here the skin that was cut does not come back
        covers = {obj.name: over_need(places, obj, need) for obj, places, _rows in worn}
        done = np.zeros(len(next(iter(covers.values()), ())), bool)
        while covers:                                   # the fewest that cover it
            name = max(covers, key=lambda name: (covers[name] & ~done).sum())
            new = covers.pop(name) & ~done
            if new.mean() < 0.05:
                break
            done |= new
            parts.setdefault(name, []).append((low, high, need))
    kept, kept_faces, bound = [], [], {}                # the own clothes that are still there

    def keep(obj, places, here=None):
        start = sum(map(len, kept))
        kept_faces.extend([start + index for index in face.vertices] for face in obj.data.polygons if here is None or here[list(face.vertices)].all())
        kept.append(places)
    for obj, places, _rows in worn:
        if obj.name in whole:
            stay.append(obj)
            keep(obj, places)
        elif obj.name in parts:
            height, bound[obj.name] = (places @ back)[:, 2], np.zeros(len(places), bool)
            gone = np.ones(len(places))                 # over 0.5 it is cut, and in between it is how far: the edge is straight
            for low, high, need in parts[obj.name]:
                gone = np.minimum(gone, np.clip(0.5 + np.maximum(low - height, height - high) / 0.1, 0, 1))
                bound[obj.name] |= distance_to(skin_points[need], places) < 0.04
            trimmed[obj.name] = gone
            stay.append(obj)
            keep(obj, places, gone < 0.5)
        else:
            hide(obj, np.ones(len(places)), number)
            away.append(obj.name)
    seen_again = 0
    if cut.any() and (away or trimmed):
        for obj in stay:
            if obj.name not in whole and obj.name not in trimmed:
                keep(obj, coordinates(obj, inside(obj, rig)))
        still, rows = np.zeros(len(cut), bool), np.flatnonzero(cut)
        if kept_faces:                                  # the skin starts a bit inside the edge of what stays
            held &= cut
            held[held] = distance_to(np.concatenate(kept), skin_points[held]) < 0.03
            still[rows] = over_it(BVHTree.FromPolygons(np.concatenate(kept).tolist(), kept_faces), skin_points[rows], ways[rows], 0.03)
            open_, inner = np.flatnonzero(cut & ~still), np.flatnonzero(still)
            still[inner] = distance_to(skin_points[open_], skin_points[inner]) > 0.012 if len(open_) else True
            still |= held
        seen_again = int((cut & ~still).sum())
        own_masks(skin_mesh, number, [modifier.name for modifier in skin_mesh.modifiers if cuts(skin_mesh, modifier) and not is_driven(skin_mesh, modifier)])
        trimmed[skin_mesh.name] = still.astype(float)
    return stay, away, trimmed, bound, seen_again


def cut_line(private, back, tree, skin_points, ways):
    """Where own shorts end: a bit over the hem of the new clothes, between the crotch and the upper part of the thigh."""
    own = skin_points @ back
    line, outward = private.lowest, (ways @ np.linalg.inv(np.array(back).T))[:, 0] * np.sign(own[:, 0]) > -0.3
    for low in np.arange(private.lowest, private.crotch - 0.02, 0.01):     # between the legs there is only the other leg
        rows = np.flatnonzero((own[:, 2] >= low) & (own[:, 2] < low + 0.01) & (np.abs(own[:, 0]) < 0.2) & outward)
        hit = [tree.ray_cast(Vector(skin_points[row]), Vector(ways[row]), 0.3)[0] is not None for row in rows]
        if rows.size and np.mean(hit) < 0.95:
            line = low + 0.02
    return min(line, private.crotch - 0.03)


def is_driven(obj, modifier):
    drivers = obj.animation_data.drivers if obj.animation_data else ()
    return any(f'modifiers["{modifier.name}"].show_' in driver.data_path for driver in drivers)


def cuts(obj, modifier):
    """Is this one of its own masks, and does it hide something now?"""
    return (modifier.type == 'MASK' and modifier.mode == 'VERTEX_GROUP' and modifier.vertex_group in obj.vertex_groups
            and modifier.name != COVERED and modifier.show_viewport)


def own_masks(obj, number, names):
    """These masks of the character are off with this outfit; wear() does it."""
    known = obj[MASKS_OFF].to_dict() if MASKS_OFF in obj else {}
    obj[MASKS_OFF] = {**known, number: names}


def cut_by_its_masks(obj, driven):
    """The vertices that other Mask modifiers of the mesh take away: the ones moved by a driver, or the rest."""
    gone = np.zeros(len(obj.data.vertices), bool)
    for modifier in obj.modifiers:
        if not cuts(obj, modifier) or is_driven(obj, modifier) != driven:
            continue
        group = obj.vertex_groups[modifier.vertex_group]
        inside = np.array([any(cell.group == group.index and cell.weight > modifier.threshold for cell in vertex.groups)
                           for vertex in obj.data.vertices])
        gone |= inside if modifier.invert_vertex_group else ~inside
    return gone


def normals_of(obj, matrix):
    normals = np.array([vertex.normal[:] for vertex in obj.data.vertices]) @ np.array(matrix.to_3x3().inverted())
    return normals / np.maximum(np.linalg.norm(normals, axis=1), 1e-9)[:, None]


def over_it(tree, places, normals, reach):
    """The points that have cloth right over them, and not only near: past the hem there is none in front nor behind. The ones
    that come a bit through it count too."""
    under = np.zeros(len(places), bool)
    for row, (point, normal) in enumerate(zip(places, normals)):
        point, normal = Vector(point), Vector(normal)
        near, _normal, _face, distance = tree.find_nearest(point, reach)
        if near is not None:
            under[row] = (distance < 0.002 or abs((near - point).dot(normal)) > 0.8 * distance
                          or tree.ray_cast(point, normal, reach)[0] is not None
                          or distance < 0.015 and tree.ray_cast(point, -normal, reach)[0] is not None)
    return under


def hide(obj, amount, number):
    """With a Mask modifier: nothing is deleted. Each outfit has its own vertex group, and wear() chooses. amount: for each
    vertex, hidden if it is over 0.5; the edge goes where it is 0.5, also in the middle of a face."""
    name, modifier = f'{COVERED} {number}', obj.modifiers.get(COVERED)
    if not (amount > 0.5).any():
        return
    amount = amount.astype(float)
    if np.isin(amount, (0, 1)).all():                   # without an edge of its own, the whole faces go
        ends = edges_of(obj.data)
        ends = ends[(amount[ends] > 0.5).sum(1) == 1].ravel()
        amount[ends[amount[ends] < 0.5]] = 0.45
    group = obj.vertex_groups.new(name=name)
    for value in np.unique(amount[amount > 0]):
        group.add(np.flatnonzero(amount == value).tolist(), float(value), 'REPLACE')
    if modifier is None:
        modifier = obj.modifiers.new(COVERED, 'MASK')
    modifier.vertex_group, modifier.invert_vertex_group, modifier.threshold, modifier.use_smooth = name, True, 0.5, True
    # right after the skeleton: what comes later may add vertices
    last = max((number for number, item in enumerate(obj.modifiers) if item.type == 'ARMATURE'), default=-1)
    obj.modifiers.move(obj.modifiers.find(COVERED), min(last + 1, len(obj.modifiers) - 1))


def wear(meshes, number):
    """Hide of the character what this outfit has over it; None: nothing, it wears its own clothes."""
    for obj in meshes:
        if MASKS_OFF in obj:                            # its own masks: the skin that was cut under its own clothes
            known = obj[MASKS_OFF].to_dict()
            for name in {name for names in known.values() for name in names}:
                if name in obj.modifiers:
                    on = name not in known.get(number, ())
                    obj.modifiers[name].show_viewport = obj.modifiers[name].show_render = on
        modifier = obj.modifiers.get(COVERED)
        if modifier:
            on = f'{COVERED} {number}' in obj.vertex_groups
            modifier.show_viewport = modifier.show_render = on
            if on:
                modifier.vertex_group = f'{COVERED} {number}'


def cover(rig, clothes, meshes, inside, feet, number, also, never, close, loose, reach=0.03):
    """Hide what the clothes have over it, as the game does, so it never comes through when the character moves. Nothing is
    deleted: it is a Mask modifier. Behind tights and lenses everything stays. feet: for each one, a function that
    says which points are in it; if the shoe has most of the skin, the foot is hidden whole. The skin is the first of the
    meshes. also: {mesh: rows} that are hidden too; never: the ones that are not. close: rows
    of the skin that are hidden up to the hem. loose: for each of the clothes, the points of what only hangs from a bone, like
    glasses or a pin, that hides nothing. Returns {mesh: vertices hidden}."""
    points, faces, hidden = [], [], {}
    for obj in clothes:
        faces += [face for face in opaque_faces(obj, len(points)) if not loose[obj.name][face[0] - len(points)]]
        points += coordinates(obj, inside(obj, rig)).tolist()
    tree = BVHTree.FromPolygons(points, faces) if faces else None
    for obj in meshes if tree else ():
        matrix = inside(obj, rig)
        places = coordinates(obj, matrix)
        ways = normals_of(obj, matrix)
        under = over_it(tree, places, ways, reach)
        if obj == meshes[0]:
            around, shape = KDTree(len(places)), np.flatnonzero(close)
            for row in shape:
                around.insert(places[row], row)
            around.balance()
            for row in np.flatnonzero(close & ~under):  # here the skin never comes through, however small what stands out is
                way = Vector(ways[[index for _co, index, _distance in around.find_range(places[row], 0.03)]].mean(0)).normalized()
                under[row] = (tree.find_nearest(Vector(places[row]), 0.005)[0] is not None
                              or any(tree.ray_cast(Vector(places[row]), sign * way, 0.03)[0] is not None for sign in (1, -1)))
            feet = [foot for foot in feet if foot(places).any() and under[foot(places)].mean() > 0.3]      # a sandal covers less
        rows = np.flatnonzero(under)                    # behind the hem the body stays
        if len(rows) and not under.all():
            under[rows] = distance_to(places[~under], places[rows]) > (np.where(close[rows], 0.004, 0.025) if obj == meshes[0] else 0.025)
        for foot in feet:
            under |= foot(places)
        if obj.name in never:
            under &= ~never[obj.name]
        amount = np.maximum(under, also.get(obj.name, 0.0))
        hide(obj, amount, number)
        hidden[obj.name] = int((amount > 0.5).sum())
    return hidden


def main_body(meshes, state):
    """The skin: the mesh that has weights in more parts of the body, and the biggest of them."""
    groups = state['fit']['groups']

    def parts(obj):
        names = {group.index: groups.get(group.name) for group in obj.vertex_groups}
        used = {cell.group for vertex in list(obj.data.vertices)[::7] for cell in vertex.groups if cell.weight > 0.3}
        return len({names.get(number) for number in used} - {None})
    return max(meshes, key=lambda obj: (parts(obj) // 4, len(obj.data.vertices)))


def put(obj, rig, points, table, bones):
    obj.data.vertices.foreach_set('co', points.astype(np.float32).ravel())
    obj.data.update()
    write_weights(obj, table, bones)
    obj.parent, obj.parent_type = rig, 'OBJECT'
    obj.matrix_parent_inverse, obj.matrix_basis = Matrix(), Matrix()
    for modifier in obj.modifiers:
        if modifier.type == 'ARMATURE':
            modifier.object = rig
