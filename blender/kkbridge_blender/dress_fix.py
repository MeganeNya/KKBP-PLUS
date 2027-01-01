"""Fix by hand, for clothes that were put on a character that is not from Koikatsu.

Two things can go wrong, and both are corrected with a click on them, in the pose in which they are seen:
- a hole: the skin was hidden there but no cloth covers it. It is seen again, up to under the cloth around;
- the skin comes through: it is hidden there, and the cloth goes out of the body.
One click corrects the whole patch. Each correction is of one outfit and stays in the .blend: what it does to the skin and
how far it moved the cloth are attributes of the meshes, so it can be taken back, one by one and in any order.
"""
import blf
import bpy
import gpu
import numpy as np
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

from . import dress, dress_fit
from .dress_fit import HIDE, SHOW

FIXES = 'kkbridge_fixes'                # on the collection of an outfit: {number of the correction: HIDE or SHOW}
MARK = 'kkbridge_fix'                   # + outfit + correction: attribute on the skin (HIDE, SHOW) and on the cloth (how far it went)
NAMES = {SHOW: 'Hole closed', HIDE: 'Skin put under the cloth'}
HINTS = {SHOW: 'A hole: click to bring the skin back', HIDE: 'It comes through: click to put it under the cloth',
         0: 'Nothing wrong here'}
COLORS = {SHOW: (1.0, 0.78, 0.2, 1.0), HIDE: (1.0, 0.36, 0.3, 1.0), 0: (0.75, 0.8, 0.9, 0.8)}
STATUS = 'Click where it looks wrong · Shift+click: hide the skin in the circle · Ctrl+click: bring it back · Ctrl+Z: undo · Esc: finish'
ADDS = {'MASK', 'SUBSURF', 'SOLIDIFY', 'MIRROR', 'NODES', 'DECIMATE', 'MULTIRES', 'REMESH', 'BEVEL', 'TRIANGULATE', 'WELD', 'ARRAY',
        'BUILD', 'SCREW', 'SKIN', 'EDGE_SPLIT', 'WIREFRAME', 'BOOLEAN'}     # modifiers that change which vertices there are
BODY = 1.7                              # metres: every distance here is for a body of this height
GROWS = 0.1                             # how far from the patch that was clicked it can go on
LOOSE = 6                               # vertices of skin that are left alone in the middle of a patch: they go too
REACH = 0.08                            # how far from what was sunk the cloth still moves


# ---------------------------------------------------------------- what was corrected

def outfit_of(rig):
    now = dress.worn_by(rig)
    return next((item for item in dress.outfits_of(rig) if item[dress.WORN] == now), None) if now else None


def listed(collection):
    """[(number, HIDE or SHOW)] of an outfit, from the first to the last."""
    return sorted((int(number), kind) for number, kind in collection[FIXES].to_dict().items()) if collection and FIXES in collection else []


def mark_name(collection, number):
    return f'{MARK}_{collection[dress.WORN]}_{number}'


def marks_of(collection, meshes):
    """{mesh of the character: what was corrected in each vertex}: the last correction wins."""
    result = {}
    for number, _kind in listed(collection):
        for obj in meshes:
            attribute = obj.data.attributes.get(mark_name(collection, number))
            if attribute is not None and attribute.data_type == 'INT' and len(attribute.data) == len(obj.data.vertices):
                mark = np.empty(len(obj.data.vertices), np.int32)
                attribute.data.foreach_get('value', mark)
                whole = result.setdefault(obj.name, np.zeros(len(mark), np.int32))
                whole[mark > 0] = mark[mark > 0]
    return result


def character_meshes(scene, rig):
    return [obj for obj in scene.objects if obj.type == 'MESH' and obj.find_armature() == rig
            and not any(dress.WORN in collection for collection in obj.users_collection)]


def write_attribute(obj, name, kind, field, values):
    if name in obj.data.attributes:
        obj.data.attributes.remove(obj.data.attributes[name])
    obj.data.attributes.new(name, kind, 'POINT').data.foreach_set(field, np.ascontiguousarray(values).ravel())


def move_cloth(obj, change):
    """Move its vertices, in its own space, with the normals that the game gave it."""
    points = np.empty(len(obj.data.vertices) * 3, np.float32)
    obj.data.vertices.foreach_get('co', points)
    points = points.reshape(-1, 3).astype(float)
    dress_fit.keep_normals(obj, Matrix())
    obj.data.vertices.foreach_set('co', (points + change).astype(np.float32).ravel())
    obj.data.update()
    dress_fit.turn_normals(obj, points, points + change)


def keep(context, rig, kind, skin, rows, moved):
    """Write a correction down and show it. moved: {mesh of the outfit: how far each vertex goes}."""
    collection = outfit_of(rig)
    fixes = collection[FIXES].to_dict() if FIXES in collection else {}
    number = max((int(key) for key in fixes), default=0) + 1
    mark = np.zeros(len(skin.data.vertices), np.int32)
    mark[rows] = kind
    write_attribute(skin, mark_name(collection, number), 'INT', 'value', mark)
    for obj, change in moved.items():
        write_attribute(obj, mark_name(collection, number), 'FLOAT_VECTOR', 'vector', change.astype(np.float32))
        move_cloth(obj, change)
    collection[FIXES] = {**fixes, str(number): kind}
    dress.skin_follows(context.scene, rig)
    return number


def take_back(context, rig, number):
    """Undo one correction; the others stay."""
    collection = outfit_of(rig)
    fixes = collection[FIXES].to_dict() if collection and FIXES in collection else {}
    if str(number) not in fixes:
        return False
    name = mark_name(collection, number)
    for obj in [*collection.objects, *character_meshes(context.scene, rig)]:
        attribute = obj.data.attributes.get(name) if obj.type == 'MESH' else None
        if attribute is None:
            continue
        if attribute.data_type == 'FLOAT_VECTOR':
            change = np.empty(len(attribute.data) * 3, np.float32)
            attribute.data.foreach_get('vector', change)
            move_cloth(obj, -change.reshape(-1, 3).astype(float))
        obj.data.attributes.remove(obj.data.attributes[name])
    del fixes[str(number)]
    if fixes:
        collection[FIXES] = fixes
    else:
        del collection[FIXES]
    dress.skin_follows(context.scene, rig)
    return True


# ---------------------------------------------------------------- what is seen now

def skinning(obj, rig):
    """How the pose turns and moves each vertex: a matrix from the mesh at rest to the world."""
    names = {group.index: group.name for group in obj.vertex_groups if group.name in rig.pose.bones}
    vertex, group, weight = dress_fit.weights_of(obj)
    known = np.array([number in names for number in group], bool)
    total, matrices = np.zeros((len(obj.data.vertices), 4, 4)), np.zeros((max(names, default=0) + 1, 4, 4))
    for number, name in names.items():
        bone = rig.pose.bones[name]
        matrices[number] = np.array(bone.matrix @ bone.bone.matrix_local.inverted())
    np.add.at(total, vertex[known], weight[known][:, None, None] * matrices[group[known]])
    size = total[:, 3, 3].copy()
    total[size < 1e-6] = np.eye(4)
    total /= np.maximum(np.where(size < 1e-6, 1, size), 1e-9)[:, None, None]
    found = dress_fit.tools()
    return np.array(rig.matrix_world) @ total @ np.array(found[0].in_rig(obj, rig))


def posed(context, meshes, rig):
    """{mesh: its vertices in the world, in this pose}, with the ones that a modifier hides."""
    off = [modifier for obj in meshes for modifier in obj.modifiers if modifier.type in ADDS and modifier.show_viewport]
    for modifier in off:
        modifier.show_viewport = False
    try:
        graph, result = context.evaluated_depsgraph_get(), {}
        for obj in meshes:
            there = obj.evaluated_get(graph)
            points = np.empty(len(there.data.vertices) * 3, np.float32)
            there.data.vertices.foreach_get('co', points)
            matrix = np.array(there.matrix_world)
            result[obj] = points.reshape(-1, 3).astype(float) @ matrix[:3, :3].T + matrix[:3, 3]
    finally:
        for modifier in off:
            modifier.show_viewport = True
    for obj, points in result.items():
        if len(points) != len(obj.data.vertices):       # a modifier that could not be switched off
            own = np.empty(len(obj.data.vertices) * 3, np.float32)
            obj.data.vertices.foreach_get('co', own)
            own = np.c_[own.reshape(-1, 3), np.ones(len(obj.data.vertices))]
            result[obj] = np.einsum('nij,nj->ni', skinning(obj, rig), own)[:, :3]
    return result


def normals_at(points, faces):
    """Of each vertex, and the faces in triangles."""
    corners = np.array([(face[0], face[index], face[index + 1]) for face in faces for index in range(1, len(face) - 1)], int).reshape(-1, 3)
    out = np.cross(points[corners[:, 1]] - points[corners[:, 0]], points[corners[:, 2]] - points[corners[:, 0]])
    normals = np.zeros_like(points)
    for side in range(3):
        np.add.at(normals, corners[:, side], out)
    return normals / np.maximum(np.linalg.norm(normals, axis=1), 1e-12)[:, None]


def signature(context, rig):
    """It changes with the pose, the clothes and the corrections."""
    pose = sum(np.array(bone.matrix).sum() * (index % 7 + 1) for index, bone in enumerate(rig.pose.bones))
    return (context.scene.frame_current, dress.clothes_now(rig), str(listed(outfit_of(rig))), round(float(pose), 4),
            tuple(round(value, 4) for row in rig.matrix_world for value in row))


class Skin:
    """A mesh of the character as it is now. Lengths are metres of a body of 1.7."""
    outside = {}            # {mesh: its faces that are seen from outside}: it takes a second, and it is always the same

    def __init__(self, obj, points):
        self.name, self.points = obj.name, points
        self.faces = [tuple(face.vertices) for face in obj.data.polygons]
        self.tree = BVHTree.FromPolygons(points.tolist(), self.faces)
        self.normals = normals_at(points, self.faces)
        self.hidden, self.in_shoe = np.zeros(len(points), bool), np.zeros(len(points), bool)
        modifier = obj.modifiers.get(dress_fit.COVERED)
        group = obj.vertex_groups.get(modifier.vertex_group) if modifier and modifier.show_viewport else None
        if group is not None:
            vertex, number, weight = dress_fit.weights_of(obj)
            self.hidden[vertex[(number == group.index) & (weight > 0.5)]] = True
            self.in_shoe[vertex[(number == group.index) & (np.abs(weight - dress_fit.IN_FOOT) < 0.005)]] = True
        self.wrong = None

    def outer(self, obj):
        """The faces that are its surface, and not the inside of the mouth."""
        key = obj.data.session_uid, len(self.faces), len(self.points)
        if key not in Skin.outside:
            rest = dress_fit.coordinates(obj, Matrix())
            shown = dress_fit.seen_from_outside(rest, self.faces)
            Skin.outside[key] = shown if shown.mean() > 0.5 else np.ones(len(self.faces), bool)
        return [face for face, on in zip(self.faces, Skin.outside[key]) if on]


class Look:
    def __init__(self, context, rig):
        self.rig, self.signature = rig.name, signature(context, rig)
        _collection, parts, _total = dress.left_of(rig, dress.worn_by(rig))
        clothes = [obj for obj, on in parts if on and len(obj.data.polygons)]
        meshes = [obj for obj in character_meshes(context.scene, rig) if obj.visible_get() and len(obj.data.polygons)]
        where = posed(context, clothes + meshes, rig)
        main = max(meshes, key=lambda obj: (dress_fit.COVERED in obj.modifiers, len(obj.data.vertices)))
        fitting, _fixes = dress_fit.tools()
        rest = dress_fit.coordinates(main, fitting.in_rig(main, rig))
        self.unit = np.ptp(rest, axis=0).max() / BODY * rig.matrix_world.median_scale
        self.skins = [Skin(obj, where[obj] / self.unit) for obj in meshes]
        self.main = next(skin for skin in self.skins if skin.name == main.name)
        self.clothes, points, faces = [], [], []
        for obj in clothes:
            self.clothes.append((obj.name, len(points), len(points) + len(obj.data.vertices)))
            faces += dress_fit.opaque_faces(obj, len(points))
            points += (where[obj] / self.unit).tolist()
        self.cloth, self.cloth_faces = np.array(points, float).reshape(-1, 3), faces
        self.tree = BVHTree.FromPolygons(points, faces) if faces else None
        points, faces = [], []                          # and what is seen of the character
        for skin in self.skins:
            faces += [[len(points) + index for index in face] for face in skin.faces if not skin.hidden[list(face)].all()]
            points += skin.points.tolist()
        self.seen = BVHTree.FromPolygons(points, faces)

    def wrong(self, skin):
        """faults() of a mesh, once for each look."""
        if skin.wrong is None:
            outer = np.zeros(len(skin.points), bool)
            outer[[index for face in skin.outer(bpy.data.objects[skin.name]) for index in face]] = True
            rows = np.flatnonzero(outer)
            wrong = np.zeros(len(outer), np.int8)
            wrong[rows] = dress_fit.faults(self.tree, self.seen, skin.points[rows], skin.normals[rows], skin.hidden[rows])
            wrong[skin.in_shoe & (wrong == SHOW)] = 0
            edges = dress_fit.edges_of(bpy.data.objects[skin.name].data)
            skin.wrong = dress_fit.without_specks(skin.points, skin.faces, edges, wrong)
        return skin.wrong

    def first(self, origin, way):
        """What is under the mouse: the mesh of the character and the place on it. Its hidden skin is there too."""
        origin, best = Vector(origin) / self.unit, (None, None, np.inf)
        for skin in self.skins:
            place, _normal, face, far = skin.tree.ray_cast(origin, way)
            if place is not None and far < best[2] - (0 if skin == self.main else 1e-4):
                best = skin, place, far
        place, _normal, _face, far = self.tree.ray_cast(origin, way) if self.tree else (None, None, None, np.inf)
        if place is not None and far < best[2] - 1e-4:
            return self.main, place         # cloth: what is wrong can be right beside it
        return best[:2]

    def patch(self, skin, place, size):
        """What is wrong closest to the place, up to size: HIDE, SHOW or 0, and the whole patches of it that are there."""
        wrong = self.wrong(skin)
        away = np.linalg.norm(skin.points - np.array(place), axis=1)
        rows = np.flatnonzero((wrong > 0) & (away < size))
        if not len(rows):
            return 0, rows
        start = rows[away[rows].argmin()]
        kind, edges = int(wrong[start]), dress_fit.edges_of(bpy.data.objects[skin.name].data)
        return kind, np.concatenate([patch for patch in dress_fit.patches(skin.points, edges, wrong, kind) if np.isin(patch, rows).any()])

    def around(self, skin, kind, rows):
        """The patch and what has to go with it, under the cloth, so that no edge is seen."""
        if kind == SHOW:
            return dress_fit.beside(self.tree, skin.points, skin.normals, skin.hidden, rows)
        low, high = skin.points[rows].min(0) - GROWS, skin.points[rows].max(0) + GROWS
        near = np.flatnonzero(((skin.points > low) & (skin.points < high)).all(1) & ~skin.hidden)
        near = near[dress_fit.distance_to(skin.points[rows], skin.points[near]) < GROWS]
        edges = dress_fit.edges_of(bpy.data.objects[skin.name].data)
        mine = np.zeros(len(skin.points), np.int8)      # where the cloth is crumpled inside, the patch goes on
        mine[[row for row in near if self.deep(skin, row)]] = HIDE
        mine[rows] = HIDE
        whole = [patch for patch in dress_fit.patches(skin.points, edges, mine, HIDE) if np.isin(patch, rows).any()]
        found = np.zeros(len(skin.points), bool)
        found[np.concatenate((rows, *whole))] = True
        cloth, covered = dress_fit.Cloth(skin.points, edges), np.zeros(len(skin.points), bool)
        covered[near] = dress_fit.over_it(self.tree, skin.points[near], skin.normals[near], 0.05)
        for _ in range(2):                              # and its neighbours, which are under the cloth around
            side = np.zeros(cloth.count, bool)
            side[cloth.number[found]] = True
            touched = side.copy()
            touched[cloth.a[side[cloth.b]]] = touched[cloth.b[side[cloth.a]]] = True
            found |= touched[cloth.number] & covered
        seen = ~(found | skin.hidden)                   # and the loose points that are left in the middle of it
        label = dress_fit.Cloth(skin.points, edges[seen[edges].all(1)])
        label = label.islands()[label.number]
        rim = np.zeros(len(skin.points), bool)
        rim[edges[found[edges].any(1)].ravel()] = True
        for piece in np.unique(label[rim & seen]):
            some = seen & (label == piece)
            if some.sum() <= LOOSE:
                found |= some
        return np.flatnonzero(found)

    def deep(self, skin, row):
        """How far the cloth is sunk under this vertex, if nothing of it is over it."""
        point, out = Vector(skin.points[row]), Vector(skin.normals[row])
        covered = self.tree.ray_cast(point + out * 3e-4, out, 0.04)[0] is not None
        return 0 if covered else dress_fit.sunk(self.tree, point, out, wide=True)

    def push(self, rows, skin):
        """{mesh of the outfit: how far each vertex goes, in its own space}. Under these rows of the skin the cloth goes out
        what it was sunk there, and less and less towards the skin around, where it is well."""
        rig, result, sunk = bpy.data.objects[self.rig], {}, np.zeros(len(skin.points))
        for row in rows:
            deep = self.deep(skin, row)
            sunk[row] = deep + dress_fit.GAP if deep else 0
        if not sunk.any():
            return result
        low, high = skin.points[rows].min(0) - REACH, skin.points[rows].max(0) + REACH
        inside = lambda points: np.flatnonzero(((points > low) & (points < high)).all(1))
        around, near = inside(skin.points), inside(self.cloth)
        if not len(near):
            return result
        tree = KDTree(len(around))
        for number, row in enumerate(around):
            tree.insert(skin.points[row], number)
        tree.balance()
        ways, change = skin.normals[around] * sunk[around][:, None], np.zeros_like(self.cloth)
        for row in near:
            found = tree.find_n(self.cloth[row], 12)
            pull = np.array([1 / (distance + 0.004) ** 2 for _co, _number, distance in found])
            change[row] = (pull / pull.sum()) @ ways[[number for _co, number, _distance in found]]
        far = np.full(len(self.cloth), np.inf)
        far[near] = dress_fit.distance_to(skin.points[rows[sunk[rows] > 0]], self.cloth[near])
        change *= np.clip((REACH - far) / (REACH * 0.5), 0, 1)[:, None]
        edges = np.array([(face[corner - 1], face[corner]) for face in self.cloth_faces for corner in range(len(face))], int)
        cloth = dress_fit.Cloth(self.cloth, edges)
        change = cloth.smooth(cloth.join(change), 4)[cloth.number] * self.unit
        for name, start, end in self.clothes:
            own = change[start:end]
            if np.abs(own).max() > 1e-5 * self.unit:
                turn = skinning(bpy.data.objects[name], rig)[:, :3, :3]
                result[bpy.data.objects[name]] = np.linalg.solve(turn, own[:, :, None])[:, :, 0]
        return result

    def fix(self, context, origin, way, size, force=0):
        """Correct what is under the mouse. Returns what was done and how many vertices, or None and what to tell the user."""
        rig = bpy.data.objects[self.rig]
        skin, place = self.first(origin, way)
        if skin is None:
            return None, 'That is not this character'
        if force:
            inside = np.linalg.norm(skin.points - np.array(place), axis=1) < size
            kind, rows = force, np.flatnonzero(inside & (skin.hidden == (force == SHOW)))
            if not len(rows):
                return None, 'The skin is already seen here' if force == SHOW else 'There is no skin in the circle'
        else:
            kind, rows = self.patch(skin, place, size)
            if not kind:
                return None, 'Nothing wrong found here. To decide yourself: Shift+click hides the skin, Ctrl+click brings it back'
            rows = self.around(skin, kind, rows)
        moved = self.push(rows, skin) if kind == HIDE and not force and self.tree else {}
        keep(context, rig, kind, bpy.data.objects[skin.name], rows, moved)
        return kind, len(rows)


# ---------------------------------------------------------------- buttons

def ready(context):
    rig = dress.target(context)
    return rig if rig is not None and context.mode in {'OBJECT', 'POSE'} and not dress.from_koikatsu(rig) and outfit_of(rig) else None


class Picking:
    """The tool while it is on."""
    on, stop, handle = None, False, None
    mouse, circle, kind, text = (0, 0), 0.0, 0, ''


def draw_tool(area):
    if Picking.on is None or bpy.context.area is None or bpy.context.area.as_pointer() != area or not Picking.circle:
        return
    x, y = Picking.mouse
    turn = np.linspace(0, 2 * np.pi, 49)
    shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    shader.bind()
    shader.uniform_float('viewportSize', gpu.state.viewport_get()[2:])
    points = [(x + np.cos(a) * Picking.circle, y + np.sin(a) * Picking.circle, 0) for a in turn]
    batch = batch_for_shader(shader, 'LINE_STRIP', {'pos': points})
    for width, color in (4.5, (0, 0, 0, 0.55)), (2.2, COLORS[Picking.kind]):
        shader.uniform_float('lineWidth', width)
        shader.uniform_float('color', color)
        batch.draw(shader)
    scale = bpy.context.preferences.system.ui_scale
    blf.size(0, 13 * scale)
    wide, left, edge = blf.dimensions(0, Picking.text)[0], x + Picking.circle + 16 * scale, 8 * scale
    flat = gpu.shader.from_builtin('UNIFORM_COLOR')     # dark under the words: clothes are often white
    flat.bind()
    flat.uniform_float('color', (0.05, 0.06, 0.09, 0.88))
    low, high = y - 12 * scale, y + 13 * scale
    batch_for_shader(flat, 'TRIS', {'pos': [(left - edge, low), (left + wide + edge, low), (left + wide + edge, high), (left - edge, high)]},
                     indices=[(0, 1, 2), (0, 2, 3)]).draw(flat)
    gpu.state.blend_set('NONE')
    blf.color(0, *COLORS[Picking.kind][:3], 1)
    blf.position(0, left, y - 4.5 * scale, 0)
    blf.draw(0, Picking.text)


class KKBRIDGE_OT_fix_clothes(bpy.types.Operator):
    bl_idname = 'kkbridge.fix_clothes'
    bl_label = 'Fix by hand'
    bl_description = ('Click on a hole, or on the skin that comes through the clothes: the whole patch is corrected. '
                      'It stays on until you press Esc, and you can turn the view meanwhile')
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return ready(context) is not None

    def invoke(self, context, _event):
        if Picking.on is not None:
            Picking.stop = True
            return {'FINISHED'}
        if context.area is None or context.area.type != 'VIEW_3D':
            return {'CANCELLED'}
        self.rig, self.look = ready(context).name, None
        Picking.on, Picking.stop, Picking.circle = self.rig, False, 0.0
        Picking.handle = bpy.types.SpaceView3D.draw_handler_add(draw_tool, (context.area.as_pointer(),), 'WINDOW', 'POST_PIXEL')
        context.workspace.status_text_set(STATUS)
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def leave(self, context):
        if Picking.handle is not None:
            bpy.types.SpaceView3D.draw_handler_remove(Picking.handle, 'WINDOW')
        Picking.on, Picking.handle = None, None
        context.workspace.status_text_set(None)
        for window in context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == 'VIEW_3D':
                    area.tag_redraw()

    def cancel(self, context):
        self.leave(context)

    def line(self, context, event):
        """The line under the mouse, if it is on the view and not on a panel of it."""
        area = context.area
        inside = [region for region in area.regions if region.width > 1 and region.height > 1
                  and 0 <= event.mouse_x - region.x < region.width and 0 <= event.mouse_y - region.y < region.height] if area else []
        if len(inside) != 1 or inside[0].type != 'WINDOW':
            return None
        region, view = inside[0], area.spaces.active.region_3d
        place = event.mouse_x - region.x, event.mouse_y - region.y
        return region, view, place, view3d_utils.region_2d_to_origin_3d(region, view, place), view3d_utils.region_2d_to_vector_3d(region, view, place)

    def fresh(self, context, rig):
        if self.look is None or self.look.signature != signature(context, rig):
            self.look = Look(context, rig)
        return self.look

    def hover(self, context, rig, line, size):
        region, view, place, origin, way = line
        look = self.fresh(context, rig)
        skin, point = look.first(origin, way)
        Picking.mouse, Picking.circle, Picking.kind, Picking.text = place, 0.0, 0, ''
        if skin is None:
            return
        world = Vector(point) * look.unit
        side = view.view_rotation @ Vector((1, 0, 0)) * size * look.unit
        ends = [view3d_utils.location_3d_to_region_2d(region, view, at) for at in (world, world + side)]
        if all(ends):
            Picking.circle = max((ends[1] - ends[0]).length, 4)
            Picking.kind = look.patch(skin, point, size)[0]
            Picking.text = HINTS[Picking.kind]

    def modal(self, context, event):
        rig = bpy.data.objects.get(self.rig)
        if Picking.stop or rig is None or outfit_of(rig) is None or context.mode not in {'OBJECT', 'POSE'} \
                or event.type in {'ESC', 'RET', 'NUMPAD_ENTER'} or event.type == 'RIGHTMOUSE' and self.line(context, event):
            self.leave(context)
            return {'FINISHED'}
        if event.type == 'Z' and event.ctrl and not event.shift:
            if event.value == 'PRESS':
                last = listed(outfit_of(rig))
                if last:
                    take_back(context, rig, last[-1][0])
                    self.done(context, f'Taken back: {NAMES[last[-1][1]]}')
            return {'RUNNING_MODAL'}
        if event.type not in {'MOUSEMOVE', 'LEFTMOUSE'} or context.screen.is_animation_playing:
            return {'PASS_THROUGH'}
        line, size = self.line(context, event), context.scene.kkbridge_fix_size
        if line is None:
            if Picking.circle:
                Picking.circle = 0.0
                context.area.tag_redraw()
            return {'PASS_THROUGH'}
        if event.type == 'MOUSEMOVE':
            self.hover(context, rig, line, size)
            context.area.tag_redraw()
            return {'PASS_THROUGH'}
        if event.value != 'PRESS':
            return {'RUNNING_MODAL'}
        if event.alt:
            return {'PASS_THROUGH'}                     # turning the view without a middle button
        kind, said = self.fresh(context, rig).fix(context, line[3], line[4], size, SHOW if event.ctrl else HIDE if event.shift else 0)
        if kind is None:
            context.workspace.status_text_set(f'{said} · Esc: finish')
        else:
            self.done(context, NAMES[kind])
            self.hover(context, rig, line, size)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def done(self, context, text):
        bpy.ops.ed.undo_push(message=f'Clothes: {text}')
        context.workspace.status_text_set(f'{text} · {STATUS}')


class KKBRIDGE_OT_unfix_clothes(bpy.types.Operator):
    bl_idname = 'kkbridge.unfix_clothes'
    bl_label = 'Take it back'
    bl_description = 'The clothes and the skin are there as they were before this correction'
    bl_options = {'UNDO', 'INTERNAL'}

    number: bpy.props.IntProperty(name='Correction', description='0: all of them', options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return ready(context) is not None

    def execute(self, context):
        rig = ready(context)
        numbers = [number for number, _kind in reversed(listed(outfit_of(rig))) if self.number in (0, number)]
        for number in numbers:
            take_back(context, rig, number)
        return {'FINISHED'} if numbers else {'CANCELLED'}


def draw(layout, context, rig):
    collection = outfit_of(rig)
    if collection is None:
        return
    column = layout.column(align=True)
    column.label(text='Holes, or skin coming through?', icon='INFO')
    row = column.row()
    row.scale_y = 1.4
    row.operator(KKBRIDGE_OT_fix_clothes.bl_idname, text='Finish' if Picking.on else 'Fix by hand', icon='CHECKMARK' if Picking.on else 'EYEDROPPER',
                 depress=Picking.on is not None)
    if Picking.on:
        column.prop(context.scene, 'kkbridge_fix_size')
    fixes = listed(collection)
    for count, (number, kind) in list(enumerate(fixes, 1))[-6:]:
        row = column.row(align=True)
        row.label(text=f'{count}. {NAMES[kind]}')
        row.operator(KKBRIDGE_OT_unfix_clothes.bl_idname, text='', icon='X').number = number
    if len(fixes) > 1:
        column.operator(KKBRIDGE_OT_unfix_clothes.bl_idname, text=f'Take back all {len(fixes)}', icon='LOOP_BACK').number = 0


def register_props():
    bpy.types.Scene.kkbridge_fix_size = bpy.props.FloatProperty(
        name='Circle', description='How close to the click it looks for what is wrong, on a body of 1.7 m. With Shift or Ctrl, what it changes',
        default=0.04, min=0.005, max=0.25, subtype='DISTANCE', unit='LENGTH')


def unregister_props():
    if Picking.handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(Picking.handle, 'WINDOW')
        Picking.on, Picking.handle = None, None
    if hasattr(bpy.types.Scene, 'kkbridge_fix_size'):
        del bpy.types.Scene.kkbridge_fix_size


CLASSES = (KKBRIDGE_OT_fix_clothes, KKBRIDGE_OT_unfix_clothes)
