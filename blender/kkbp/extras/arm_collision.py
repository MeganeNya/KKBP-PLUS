"""Part of the body collision: the arms rest on the body instead of going through it.

An animation is made for one body. On another one, with a bigger chest or a jacket, the same angles
take the arm inside it. Every frame, after the animation and before drawing:

1. The trunk (skin, and the clothes over it) is posed with the bones, and some points of the surface
   of each arm, sleeve and watch included, are looked for inside it.
2. If there are any, the arm starts from where it was in the last frame, outside, and goes in small
   steps to where the animation wants it. It stops where it touches and slides over the surface. The
   shoulder does not move, the arm keeps its length and the hand its angle with the forearm.
3. The turn goes to three empties that the arm bones follow on top of the animation, in FK and in IK.
   The controls and the keyframes of the animation are never touched.

An arm that touches nothing is not changed. Not covered: the head, and one arm against the other.
"""


import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

from . import body_collision
from .studio_motion import kkbp_name


ENABLED = "kkbp_arm_collision"
CONSTRAINT = "KKBP · Arm collision"
JOINTS = ("cf_j_arm00_", "cf_j_forearm01_", "cf_j_hand_")
ARMPIT = 0.45                       # share of the upper arm, from the shoulder, that always touches the trunk
FADE = 0.15                         # and from there, how long it takes to count in full
CLOTHES = 0.03                      # metres: what is further from the skin is not a garment worn on it
GAP = 0.002
DEEPEST = 0.12                      # metres: how far the surface of the trunk is looked for
NEAR = DEEPEST + 0.03               # the part of the trunk used reaches further, or its cut edge would be the nearest
PALM = 0.10                         # metres from the wrist: the fingers have a pose of their own
STEP, STEPS = 0.012, 14             # metres of every small step, and how many at most
PACE = 0.03                         # metres per frame the correction can change besides what the arm moves


def org_bones(rig, side):
    names = ["ORG-" + kkbp_name(name + side) for name in JOINTS]
    return names if all(name in rig.pose.bones for name in names) else None


def available(rig):
    return any(org_bones(rig, side) for side in "LR")


# ---------------------------------------------------------------- on and off
def set_enabled(rig, enabled, collection=None):
    """`collection`: where the live physics keeps its targets, so that Bake and its X take these too."""
    for side in "LR":
        for name in org_bones(rig, side) or ():
            constraints = rig.pose.bones[name].constraints
            old = constraints.get(CONSTRAINT)
            if old is not None:
                target = old.target
                constraints.remove(old)
                if target is not None:
                    action = target.animation_data.action if target.animation_data else None
                    bpy.data.objects.remove(target, do_unlink=True)
                    if action is not None and action.users == 0:
                        bpy.data.actions.remove(action)
            if not enabled:
                continue
            target = bpy.data.objects.new("KKBP arm · " + name, None)
            collection.objects.link(target)
            target.empty_display_size = 0.02
            target.hide_render = True
            target.hide_set(True)
            constraint = constraints.new("COPY_TRANSFORMS")
            constraint.name = CONSTRAINT
            constraint.target = target
            constraint.mix_mode = "BEFORE_FULL"
    if enabled:
        rig[ENABLED] = True
    elif ENABLED in rig:
        del rig[ENABLED]


# ---------------------------------------------------------------- shapes that follow the bones
class Skin:
    """Points that follow their bones as the Armature modifier does, all at once."""

    def __init__(self, rig, points, weights):
        """`weights`: for every point, its (bone name, weight) pairs."""
        names = sorted({name for item in weights for name, _ in item})
        self.names = names
        self.lines = [[name, *(bone.name for bone in rig.data.bones[name].parent_recursive)] for name in names]
        order = {name: index for index, name in enumerate(names)}
        width = max((len(item) for item in weights), default=1)
        self.bones = np.zeros((len(points), width), np.int32)
        self.weights = np.zeros((len(points), width))
        for row, item in enumerate(weights):
            total = sum(weight for _, weight in item)
            for column, (name, weight) in enumerate(item):
                self.bones[row, column], self.weights[row, column] = order[name], weight / total
        self.rest = np.column_stack((points, np.ones(len(points))))
        self.inverse = np.array([rig.data.bones[name].matrix_local.inverted_safe() for name in names])

    def now(self, evaluated, simulated):
        """`simulated`: where the physics of this frame leaves its bones (breasts, buttocks). The evaluated pose
        still has them as in the last frame."""
        world, bones = np.array(evaluated.matrix_world), evaluated.pose.bones
        places, turns = world @ np.array([bones[name].matrix for name in self.names]), {}
        for index, line in enumerate(self.lines):
            owner = next((name for name in line if name in simulated), None)
            if owner is not None:
                if owner not in turns:
                    turns[owner] = np.array(simulated[owner]) @ np.linalg.inv(world @ np.array(bones[owner].matrix))
                places[index] = turns[owner] @ places[index]
        moves = places @ self.inverse
        local = np.einsum("nij,nj->ni", moves[self.bones[:, 0], :3], self.rest) * self.weights[:, :1]
        for column in range(1, self.bones.shape[1]):
            used = np.flatnonzero(self.weights[:, column])
            local[used] += np.einsum("nij,nj->ni", moves[self.bones[used, column], :3], self.rest[used]) * self.weights[used, column, None]
        return local


def worn(rig):
    """Clothes and accessories that show now, without hair and without what the physics moves."""
    for obj in body_collision.garments(rig):
        if not obj.get("hair") and not obj.hide_viewport and not obj.hide_get():
            yield obj


def clothed(points, normals, garments):
    """How thick the clothes are over every point of the skin at rest."""
    thick = np.zeros(len(points))
    for tree in garments:
        for index, (point, normal) in enumerate(zip(map(Vector, points.tolist()), map(Vector, normals.tolist()))):
            start, far = point, 0.0
            for _ in range(4):                                        # layers: shirt, jacket, collar
                hit, _, _, step = tree.ray_cast(start, normal, CLOTHES - far)
                if hit is None:
                    break
                far += step + 1e-4
                thick[index] = max(thick[index], far)
                start = point + normal * far
    return thick


class Trunk:
    """The skin of the trunk, neck and legs, as thick as the clothes over it."""

    def __init__(self, rig, garments):
        source = next(body_collision.skin_meshes(rig))
        arms, head = body_collision.arm_weight(rig, source), body_collision.head_weight(rig, source)
        _, skin = body_collision.skin_points(rig, source)
        keep = skin & (arms < 0.05) & (head < 0.5)
        mesh = bmesh.new()
        mesh.from_mesh(source.data)
        mesh.verts.ensure_lookup_table()
        layer = mesh.verts.layers.deform.active
        mesh.transform(rig.matrix_world.inverted() @ source.matrix_world)
        bmesh.ops.delete(mesh, geom=[vert for vert, good in zip(mesh.verts, keep) if not good], context="VERTS")
        bmesh.ops.remove_doubles(mesh, verts=mesh.verts, dist=1e-5)
        body_collision.close_holes(mesh)
        bmesh.ops.triangulate(mesh, faces=mesh.faces)
        mesh.verts.index_update()
        mesh.normal_update()
        names = {group.index: group.name for group in source.vertex_groups
                 if group.name in rig.data.bones and rig.data.bones[group.name].use_deform}
        points = np.array([vert.co for vert in mesh.verts])
        normals = np.array([vert.normal for vert in mesh.verts])
        self.faces = np.array([[vert.index for vert in face.verts] for face in mesh.faces], np.int32)
        weights = [sorted(((names[group], weight) for group, weight in vert[layer].items() if group in names and weight > 0),
                          key=lambda item: -item[1])[:4] for vert in mesh.verts]
        mesh.free()
        fallback = body_collision.joint(rig, "cf_j_spine01")
        thick = clothed(points, normals, garments)
        edges = np.unique(np.sort(self.faces[:, ((0, 1), (1, 2), (2, 0))].reshape(-1, 2), axis=1), axis=0)
        count = np.maximum(np.bincount(edges.ravel(), minlength=len(points)), 1)
        for _ in range(6):                                            # no steps at the edge of a garment: they fold
            around = np.bincount(edges[:, 0], thick[edges[:, 1]], len(points)) + np.bincount(edges[:, 1], thick[edges[:, 0]], len(points))
            thick = (thick + around / count) / 2
        self.skin = Skin(rig, points + normals * thick[:, None],
                         [item or [(fallback, 1.0)] for item in weights])


class Arm:
    """One arm: its bones, and points all around it, up to the outside of the sleeve."""

    def __init__(self, rig, side, sources):
        self.names = org_bones(rig, side)
        rest = [np.array(rig.data.bones[name].head_local) for name in self.names]
        self.rest = rest
        sign = np.sign(rest[1][0])
        points, parts, along, distance = [], [], [], []
        for obj, place, share, loose in sources:
            mine = np.flatnonzero((share > 0.95) & (place[:, 0] * sign > 0) & ~loose)
            if not len(mine):
                continue
            here = place[mine]
            part, t, away = self.locate(here)
            good = ((part > 0) | (t > ARMPIT)) & (away < np.array((0.09, 0.075, PALM))[part])
            points.append(here[good]), parts.append(part[good]), along.append(t[good]), distance.append(away[good])
        if not points:
            raise ValueError("no skin on the arm")
        points, parts, along, away = (np.concatenate(item) for item in (points, parts, along, distance))
        # One point per patch, the outermost: rings of 2.5 cm in 8 directions, and a grid on the hand.
        best = {}
        for index in range(len(points)):
            if parts[index] < 2:
                axis = rest[parts[index] + 1] - rest[parts[index]]
                offset = points[index] - rest[parts[index]]
                angle = np.arctan2(offset[1], offset[2])
                key = parts[index], int(along[index] * np.linalg.norm(axis) / 0.025), int((angle + np.pi) / (np.pi / 4)) % 8
                value = away[index]
            else:
                key = (2, *np.floor(points[index] / 0.02).astype(int))
                value = 0
            if key not in best or value > best[key][0]:
                best[key] = value, index
        chosen = sorted(index for _, index in best.values())
        self.part, self.along = parts[chosen], along[chosen]
        # in the rest space of the bone of their part, that carries them
        inverse = np.array([rig.data.bones[name].matrix_local.inverted_safe() for name in self.names])[self.part]
        self.points = np.einsum("nij,nj->ni", inverse[:, :3, :3], points[chosen]) + inverse[:, :3, 3]
        # near the armpit it always touches: it only counts from there on
        self.count = np.where(self.part == 0, np.clip((self.along - ARMPIT) / FADE, 0, 1), 1.0)
        self.moved = None

    def locate(self, points):
        """Part of the arm every rest point belongs to (0 upper, 1 forearm, 2 hand), how far along it, and
        its distance to the bone."""
        shoulder, elbow, wrist = self.rest
        result = []
        for start, end in ((shoulder, elbow), (elbow, wrist)):
            axis = end - start
            t = (points - start) @ axis / (axis @ axis)
            result.append((t, np.linalg.norm(points - start - np.clip(t, 0, 1)[:, None] * axis, axis=1)))
        (t0, d0), (t1, d1) = result
        part = np.where(t1 > 1, 2, np.where(t1 > 0, 1, 0))
        hand = np.linalg.norm(points - wrist, axis=1)
        return part, np.choose(part, (t0, t1, np.ones_like(t1))), np.choose(part, (d0, d1, hand))


# ---------------------------------------------------------------- every frame
def between(before, after):
    return Vector(before).rotation_difference(Vector(after)).to_matrix()


def turned(before, after, hinge_before, hinge_after, firm):
    """Turn that takes a segment to its new direction and keeps the elbow bending on its own plane."""
    turn = between(before, after)
    axis = Vector(after).normalized()
    old, new = turn @ Vector(hinge_before), Vector(hinge_after)
    old, new = old - axis * old.dot(axis), new - axis * new.dot(axis)
    if firm <= 0 or old.length < 1e-9 or new.length < 1e-9:
        return turn
    angle = old.angle(new) * (1 if old.cross(new).dot(axis) > 0 else -1)
    return Matrix.Rotation(angle * firm, 3, axis) @ turn


class Arms:
    """Both arms of one character against its trunk."""

    def __init__(self, rig):
        source = next(body_collision.skin_meshes(rig), None)
        if source is None:
            raise ValueError("this character has no recognisable body mesh")
        simulated = body_collision.simulated_bones(rig)
        trees, sources = [], []
        place, skin = body_collision.skin_points(rig, source)
        sources.append((source, place, body_collision.arm_weight(rig, source), ~skin))
        for obj in worn(rig):
            place = body_collision.rest_points(rig, obj)
            arm = body_collision.arm_weight(rig, obj)
            loose = body_collision.weight_on(rig, obj, simulated) > 0.05
            sources.append((obj, place, arm, loose))
            faces = [tuple(face.vertices) for face in obj.data.polygons
                     if not loose[list(face.vertices)].any() and (arm[list(face.vertices)] < 0.5).all()]
            if faces:
                trees.append(BVHTree.FromPolygons(place.tolist(), faces))
        self.trunk = Trunk(rig, trees)
        self.arms = [Arm(rig, side, sources) for side in "LR" if org_bones(rig, side)]
        if not self.arms:
            raise ValueError("this rig has no Rigify arms")
        self.chest = body_collision.joint(rig, "cf_j_spine03") or body_collision.joint(rig, "cf_j_spine02")
        self.spine = (body_collision.joint(rig, "cf_j_hips") or self.chest, body_collision.joint(rig, "cf_j_neck") or self.chest)
        self.reset()

    def reset(self):
        for arm in self.arms:
            arm.moved = None
        self.seen = None

    def animated(self, evaluated, depsgraph):
        """The arms as the animation has them, without the correction of the last frame."""
        world, result = np.array(evaluated.matrix_world), []
        for arm in self.arms:
            bones, places = [evaluated.pose.bones[name] for name in arm.names], []
            for bone in bones:
                place = world @ np.array(bone.matrix)
                constraint = bone.constraints.get(CONSTRAINT)
                if constraint is not None and constraint.target is not None:
                    place = np.linalg.inv(np.array(constraint.target.evaluated_get(depsgraph).matrix_world)) @ place
                places.append(place)
            places = np.array(places)
            mine = places[arm.part]
            points = np.einsum("nij,nj->ni", mine[:, :3, :3], arm.points) + mine[:, :3, 3]
            result.append((*places[:, :3, 3], points))
        return result

    def solve(self, evaluated, depsgraph, simulated):
        """Moves the empties of every arm."""
        poses = self.animated(evaluated, depsgraph)
        self.seen = np.array([pose[:3] for pose in poses])
        chest = np.array(evaluated.matrix_world @ evaluated.pose.bones[self.chest].matrix)
        size = np.linalg.norm(chest[:3, 0])
        surface = self.trunk.skin.now(evaluated, simulated)
        low, high = (evaluated.matrix_world @ evaluated.pose.bones[name].head for name in self.spine)
        spine = low, (high - low).normalized(), (high - low).length
        for arm, (shoulder, elbow, wrist, points) in zip(self.arms, poses):
            tree = self.around(surface, points, size)
            new = self.rest(tree, spine, chest, arm, shoulder, elbow, wrist, points, size) if tree else (elbow, wrist)
            self.place(arm, evaluated, shoulder, elbow, wrist, *self.calm(arm, chest, shoulder, elbow, wrist, *new))

    def around(self, surface, points, size):
        """The part of the trunk next to an arm, or None."""
        low, high = points.min(0) - NEAR * size, points.max(0) + NEAR * size
        near = ((surface > low) & (surface < high)).all(1)
        faces = self.trunk.faces[near[self.trunk.faces].any(1)]
        return BVHTree.FromPolygons(surface.tolist(), faces.tolist()) if len(faces) else None

    def rest(self, tree, spine, chest, arm, shoulder, elbow, wrist, points, size):
        """Where the elbow and the wrist stop on their way to the animated pose."""
        upper, fore = np.linalg.norm(elbow - shoulder), np.linalg.norm(wrist - elbow)

        def lengths(low, end):
            low = shoulder + (low - shoulder) * (upper / max(np.linalg.norm(low - shoulder), 1e-9))
            return low, low + (end - low) * (fore / max(np.linalg.norm(end - low), 1e-9))

        def touching(low, end):
            """How much the points inside ask of the elbow and the wrist, and the deepest one."""
            turns = [np.array(between(elbow - shoulder, low - shoulder)), np.array(between(wrist - elbow, end - low))]
            now = np.where((arm.part == 0)[:, None], (points - shoulder) @ turns[0].T + shoulder,
                           (points - elbow) @ turns[1].T + low)
            push, rows = [], []
            for index, point in enumerate(map(Vector, now.tolist())):
                if arm.count[index] <= 0:
                    continue
                near, normal, _, far = tree.find_nearest(point, DEEPEST * size)
                if near is None:
                    continue
                inside = (near - point).dot(normal) > 0
                if inside and far > 0.004 * size:                     # the way out from the spine has to agree
                    away = point - spine[0] - spine[1] * min(max((point - spine[0]).dot(spine[1]), 0.0), spine[2])
                    hit, way, _, _ = tree.ray_cast(point, away)
                    inside = hit is not None and way.dot(away) > 0
                    if not inside:
                        continue
                depth = GAP * size + (far if inside else -far)
                if depth > 0:
                    push.append(normal * (depth * arm.count[index]))
                    rows.append(index)
            if not push:
                return None, None, 0.0
            push, rows = np.array(push), np.array(rows)
            deep = np.linalg.norm(push, axis=1)
            t, is_upper = arm.along[rows], arm.part[rows] == 0
            share = np.maximum((1 - t) ** 2 + t ** 2, 1e-6)
            asked = []
            for lever in (np.where(is_upper, 1 / np.maximum(t, 0.3), (1 - t) / share), np.where(is_upper, 0, t / share)):
                weight = deep * lever
                asked.append((push * (lever * weight)[:, None]).sum(0) / max(weight.sum(), 1e-12))
            return asked[0], asked[1], deep.max()

        def leave(low, end, rounds):
            for _ in range(rounds):
                one, two, deep = touching(low, end)
                if deep < 0.0004 * size:
                    break
                low, end = lengths(low + one, end + two)
            return low, end

        def walk(low, end):
            """From there to the animated pose in small steps, stopping where it touches."""
            far = max(np.linalg.norm(elbow - low), np.linalg.norm(wrist - end))
            steps = int(min(max(np.ceil(far / (STEP * size)), 3), STEPS))
            for left in range(steps, 0, -1):
                low, end = lengths(low + (elbow - low) / left, end + (wrist - end) / left)
                low, end = leave(low, end, 2)
            return leave(low, end, 6)

        def away(point):
            point = Vector(point) - spine[0]
            return np.array((point - spine[1] * min(max(point.dot(spine[1]), 0.0), spine[2])).normalized())

        deep = touching(elbow, wrist)[2]
        if deep <= GAP * size:                                        # outside: only a graze, or nothing
            return leave(elbow, wrist, 3) if deep else (elbow, wrist)
        if arm.moved is not None:                                     # where it was, seen from the chest
            low, end = arm.shown @ chest[:3, :3].T + chest[:3, 3]
            low, end = walk(*lengths(low, end))
            if touching(low, end)[2] < 0.008 * size:
                return low, end
        # A still frame, or it got stuck: come from outside by several sides and keep the best one.
        best = None
        for way in (away((elbow + wrist) / 2), away(elbow), away(wrist), away(shoulder) + away((elbow + wrist) / 2), away(shoulder)):
            low, end = elbow, wrist
            for _ in range(12):
                low, end = lengths(low + way * 0.025 * size, end + way * 0.025 * size)
                if touching(low, end)[2] <= GAP * size:
                    low, end = walk(low, end)
                    cost = 8 * max(touching(low, end)[2] - GAP * size, 0) + np.linalg.norm(low - elbow) + np.linalg.norm(end - wrist)
                    if best is None or cost < best[0]:
                        best = cost, low, end
                    break
        return best[1:] if best else leave(elbow, wrist, 6)

    def calm(self, arm, chest, shoulder, elbow, wrist, low, end):
        """The correction does not jump: seen from the chest, it changes little more than the arm moves."""
        inverse = np.linalg.inv(chest[:3, :3])
        here = np.array((elbow, wrist)) @ inverse.T - chest[:3, 3] @ inverse.T
        shift = np.array((low - elbow, end - wrist)) @ inverse.T
        if arm.moved is not None:
            before, place = arm.moved
            most = PACE + np.linalg.norm(here - place, axis=1).max()
            change = shift - before
            far = np.linalg.norm(change, axis=1).max()
            if far > most:
                shift = before + change * (most / far)
                low, end = elbow + shift[0] @ chest[:3, :3].T, wrist + shift[1] @ chest[:3, :3].T
                low = shoulder + (low - shoulder) * (np.linalg.norm(elbow - shoulder) / np.linalg.norm(low - shoulder))
                end = low + (end - low) * (np.linalg.norm(wrist - elbow) / np.linalg.norm(end - low))
        arm.moved = shift, here
        arm.shown = (np.array((low, end)) - chest[:3, 3]) @ inverse.T
        return low, end

    def place(self, arm, evaluated, shoulder, elbow, wrist, low, end):
        rig = evaluated.original
        matrices = [Matrix.Identity(4)] * 3
        if max(np.abs(low - elbow).max(), np.abs(end - wrist).max()) > 1e-5:
            upper, fore, new_upper, new_fore = elbow - shoulder, wrist - elbow, low - shoulder, end - low
            hinge, new_hinge = body_collision.cross(upper, fore), body_collision.cross(new_upper, new_fore)
            scale = np.linalg.norm(upper) * np.linalg.norm(fore)
            bend = min(np.linalg.norm(hinge), np.linalg.norm(new_hinge)) / max(scale, 1e-9)
            firm = min(max((bend - 0.2) / 0.3, 0.0), 1.0)
            first = turned(upper, new_upper, hinge, new_hinge, firm)
            second = turned(fore, new_fore, hinge, new_hinge, firm)

            def about(turn, before, after):
                return Matrix.Translation(Vector(after)) @ turn.to_4x4() @ Matrix.Translation(-Vector(before))

            matrices = [about(first, shoulder, shoulder), about(second, elbow, low), about(second, wrist, end)]
        for name, matrix in zip(arm.names, matrices):
            constraint = rig.pose.bones[name].constraints.get(CONSTRAINT)
            if constraint is None or constraint.target is None:
                continue
            target = constraint.target
            if max(abs(a - b) for one, two in zip(target.matrix_world, matrix) for a, b in zip(one, two)) > 1e-6:
                target.matrix_world = matrix

    def changed(self, evaluated, depsgraph):
        """The pose of the arms is not the one that was solved: it was edited on a still frame."""
        return self.seen is None or np.abs(np.array([pose[:3] for pose in self.animated(evaluated, depsgraph)]) - self.seen).max() > 1e-4
