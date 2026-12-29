"""Optional collision of clothes and hair with the body, on top of the live physics.

This is NOT part of the game: Koikatsu only has a few spheres and capsules, so a raised
thigh goes through the skirt there too. With the option off nothing here runs and the
physics stays as in CharaStudio. With it on, three things happen every frame:

1. Drape: before simulating, every skirt or hair segment that the current pose leaves inside
   the body is swung outwards, by the smallest angle that clears it, and a skirt is then laid
   on the legs like a piece of cloth. It only depends on the pose, so it also works on a still
   frame, and a garment that touches nothing is not changed.
2. Contact: while it swings, a particle cannot enter the body, and once it has swung no segment,
   nor the cloth between two skirt columns, stays across it (rest_on_body).
3. Mesh: a Shrinkwrap modifier takes out the vertices that are still inside (the cloth between
   two bones, a jacket over a bent hip).

The body is measured from the character's own mesh, so it follows its proportions.
"""

import json
import re

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

from .studio_motion import UNITY_TO_BLENDER, kkbp_name


ENABLED = "kkbp_body_collision"
PROXIES = "kkbp_body_collision_proxies"
CHECKED = "kkbp_collision_checked"
MODIFIER = "KKBP · Body collision"
GROUP = "KKBP collision"
ARM_COLLIDER = re.compile(r"arm|wrist|hand|elbow|finger|root", re.I)
SKIN = re.compile(r"\bc[fm]_m_(body|face)", re.I)
INVERSE = np.array(UNITY_TO_BLENDER.inverted())
ALONG = np.array((0.25, 0.5, 0.75, 1.0))        # where a segment is tested
ACROSS = np.array((0.25, 0.5, 0.75))            # and the cloth between two skirt columns
ANGLES = np.radians(np.arange(0, 166, 5.0))
BACK = np.linspace(0, 1, 11)                    # from where the physics left it (0) to the draped pose (1)
RETURN = 0.012                                  # metres per frame it comes back when it only grazes the body
PACE = 0.03                                     # metres per frame a skirt can move besides what the legs move
SPARE = 0.0005                                  # metres a draped garment may still be inside the margin
BLEND = 0.02                                    # metres: how alike in depth two cones must be to share a push


# ---------------------------------------------------------------- the shape of the body
def skin_meshes(rig):
    """The character's skin: mesh objects with the body or face material that follow this rig."""
    for obj in bpy.data.objects:
        if (obj.type == "MESH" and not obj.get(PROXIES) and any(m.type == "ARMATURE" and m.object == rig for m in obj.modifiers)
                and any(slot and re.search(r"\bc[fm]_m_body", slot.name) for slot in obj.data.materials)):
            yield obj


def joint(rig, name):
    """The rig bone that moves like a Koikatsu joint, in KKBP rigs and in KKBridge's VMD skeleton."""
    renamed = kkbp_name(name)
    for key in ("DEF-" + renamed, "ORG-" + renamed, renamed, "DEF-" + name, name):
        if key in rig.data.bones:
            return key
    return None


def skin_points(rig, obj):
    """Rest position (in the space of the rig) of the vertices with skin, plus their triangles' mask."""
    mesh = obj.data
    co = np.empty(len(mesh.vertices) * 3, np.float32)
    mesh.vertices.foreach_get("co", co)
    to_rig = np.array(rig.matrix_world.inverted() @ obj.matrix_world)
    skin = [index for index, slot in enumerate(mesh.materials)
            if slot and SKIN.search(slot.name) and not slot.name.startswith("Outline")]
    material = np.empty(len(mesh.polygons), np.int32)
    mesh.polygons.foreach_get("material_index", material)
    faces = np.isin(material, skin)
    loops = np.empty(len(mesh.loops), np.int32)
    mesh.loops.foreach_get("vertex_index", loops)
    total = np.empty(len(mesh.polygons), np.int32)
    mesh.polygons.foreach_get("loop_total", total)
    used = np.zeros(len(mesh.vertices), bool)
    used[loops[np.repeat(faces, total)]] = True
    return co.reshape(-1, 3) @ to_rig[:3, :3].T + to_rig[:3, 3], used


class Body:
    """The body as round cones, each one rigid to a bone. Rest coordinates are those of the rig."""

    def __init__(self, rig):
        self.bones, self.kinds, cones = [], [], []

        def add(bone, kind, a, ra, b, rb):
            self.bones.append(bone)
            self.kinds.append(kind)
            cones.append((*a, ra, *b, rb))

        names = {key: joint(rig, key) for key in (
            "cf_j_waist02", "cf_j_waist01", "cf_j_hips", "cf_j_spine01", "cf_j_spine02", "cf_j_spine03", "cf_j_neck",
            "cf_j_head", "cf_j_arm00_L", "cf_j_thigh00_L", "cf_j_thigh00_R", "cf_j_leg01_L", "cf_j_leg01_R",
            "cf_j_foot_L", "cf_j_foot_R")}
        parts = [skin_points(rig, obj) for obj in skin_meshes(rig)]
        points = np.concatenate([p[used] for p, used in parts]) if parts else np.zeros((0, 3))
        place = {key: np.array(rig.data.bones[bone].head_local) for key, bone in names.items() if bone}
        needed = ("cf_j_spine01", "cf_j_neck", "cf_j_head", "cf_j_arm00_L", "cf_j_thigh00_L", "cf_j_thigh00_R",
                  "cf_j_leg01_L", "cf_j_leg01_R", "cf_j_foot_L", "cf_j_foot_R")
        if len(points) < 500 or any(key not in place for key in needed):
            raise ValueError("this character has no recognisable body mesh or joints")
        self.height = height = np.ptp(points[:, 2])
        slab = 0.02 * height
        middle = points[np.abs(points[:, 0]) < 0.006 * height]
        hip = (place["cf_j_thigh00_L"][2] + place["cf_j_thigh00_R"][2]) / 2
        crotch = middle[middle[:, 2] < hip + slab][:, 2].min()

        # Torso, neck and head: one lying capsule per slice, as wide and as deep as the body there.
        pelvis = names["cf_j_waist02"] or names["cf_j_waist01"] or names["cf_j_hips"]
        owners = [(crotch, pelvis, "hips")]
        for key, kind in (("cf_j_spine01", "torso"), ("cf_j_spine02", "torso"), ("cf_j_spine03", "torso"),
                          ("cf_j_neck", "neck"), ("cf_j_head", "head")):
            if names[key]:
                owners.append((place[key][2], names[key], kind))
        limit = abs(place["cf_j_arm00_L"][0])
        for level in np.arange(crotch + slab / 2, points[:, 2].max() - slab / 2, slab):
            section = points[(np.abs(points[:, 2] - level) < 0.75 * slab) & (np.abs(points[:, 0]) < limit)]
            if len(section) < 6:
                continue
            _, bone, kind = [owner for owner in owners if owner[0] <= level][-1]
            wide = np.percentile(np.abs(section[:, 0]), 97)
            front, back = np.percentile(section[:, 1], (3, 97))
            deep = max((back - front) / 2, 0.25 * wide)
            side, radius = max(wide - deep, 0.0), min(deep, wide)
            y = (front + back) / 2
            add(bone, kind, (-side, y, level), radius, (side, y, level), radius)

        # Legs: a chain of cones through the middle of every slice.
        for side in "LR":
            top, knee, ankle = (place[key + side] for key in ("cf_j_thigh00_", "cf_j_leg01_", "cf_j_foot_"))
            mine = points[(points[:, 0] * np.sign(top[0]) > 0) & (points[:, 2] < crotch + slab)]
            for start, end, bone, first in ((top, knee, names["cf_j_thigh00_" + side], True),
                                            (knee, ankle, names["cf_j_leg01_" + side], False)):
                high = min(start[2], crotch)
                rings = []
                for level in np.linspace(high - slab / 2, end[2], 6):
                    section = mine[np.abs(mine[:, 2] - level) < 0.75 * slab]
                    if len(section) < 6:
                        continue
                    low, up = np.percentile(section[:, :2], (2, 98), axis=0)
                    rings.append((np.array((*((low + up) / 2), level)), (up - low).mean() / 2))
                if first and rings:                                  # the crease of the hip, inside the pelvis
                    centre, radius = rings[0]
                    rings.insert(0, (np.array((*centre[:2], (centre[2] + 2 * top[2]) / 3)), 0.9 * radius))
                for (a, ra), (b, rb) in zip(rings, rings[1:]):
                    add(bone, "leg", a, ra, b, rb)

        self.cones = np.array(cones)
        self.kinds = np.array(self.kinds)
        self.unique = sorted(set(self.bones))
        self.index = np.array([self.unique.index(bone) for bone in self.bones])
        self.rest_inverse = {bone: rig.data.bones[bone].matrix_local.inverted_safe() for bone in self.unique}
        self.axis_y = float(np.median(self.cones[self.kinds == "torso"][:, 1]))

    def rest(self):
        """Cones in Unity's space with the character at rest."""
        turn = np.repeat(INVERSE[None], len(self.cones), 0)
        return self._moved(turn)

    def now(self, evaluated):
        """Cones in Unity's space for the current pose."""
        world = evaluated.matrix_world
        moves = np.array([INVERSE @ np.array(world @ evaluated.pose.bones[bone].matrix @ self.rest_inverse[bone])
                          for bone in self.unique])
        return self._moved(moves[self.index])

    def _moved(self, moves):
        size = np.linalg.norm(moves[:, :3, 0], axis=1)
        self.turn = moves[:, :3, :3] / np.maximum(size, 1e-9)[:, None, None]     # of the bone of every cone
        a = np.einsum("nij,nj->ni", moves[:, :3, :3], self.cones[:, 0:3]) + moves[:, :3, 3]
        b = np.einsum("nij,nj->ni", moves[:, :3, :3], self.cones[:, 4:7]) + moves[:, :3, 3]
        return np.column_stack((a, self.cones[:, 3] * size, b, self.cones[:, 7] * size))


def cross(a, b):
    """np.cross for two single vectors, without its cost for such small arrays."""
    (ax, ay, az), (bx, by, bz) = a.tolist(), b.tolist()
    return np.array((ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx))


def depth(points, cones, extra=0.0):
    """How deep every point is inside every cone (negative outside), as (..., cones)."""
    a, ra, b, rb = cones[:, 0:3], cones[:, 3], cones[:, 4:7], cones[:, 7]
    axis = b - a
    square = np.maximum(np.einsum("ni,ni->n", axis, axis), 1e-12)
    offset = points[..., None, :] - a
    along = np.clip(np.einsum("...ni,ni->...n", offset, axis) / square, 0, 1)
    # |offset - along * axis| squared, without building the vectors
    away = np.einsum("...i,...i", offset, offset) + along * (along * square - 2 * np.einsum("...ni,ni->...n", offset, axis))
    return ra + along * (rb - ra) - np.sqrt(np.maximum(away, 0)) + extra


# ---------------------------------------------------------------- one strand of hair or column of a skirt
class Strand:
    def __init__(self, data, locals_, rest_base, body, shift):
        self.key = data["root"], len(data["particles"])
        self.parents = [item["parent"] for item in data["particles"]]
        self.ends = [None if item["name"] else np.array(item["end_offset"], float) for item in data["particles"]]
        self.base = rest_base
        self.shift = shift                                            # mesh minus Unity's reference, at rest
        ring = re.search(r"_sk_(\d+)_", data["root"])
        self.column = int(ring[1]) if ring else None
        world = []
        for index, item in enumerate(data["particles"]):
            above = rest_base if index == 0 else world[item["parent"]]
            world.append(above @ locals_[index] if locals_[index] is not None else None)
        points = self.points(world)
        self.start = points[0]
        # What it can touch: a skirt the legs, hair the trunk; anything else, trunk and legs.
        height = (UNITY_TO_BLENDER @ Vector(points[0]))[2]
        cones = body.rest()
        neck = min((UNITY_TO_BLENDER @ Vector(c[:3]))[2] for c, kind in zip(cones, body.kinds) if kind == "neck")
        kinds = (("hips", "leg") if self.column is not None else
                 ("torso", "hips", "neck", "head") if height > neck else ("torso", "hips", "leg"))
        self.cones = np.flatnonzero(np.isin(body.kinds, kinds))
        self.margin = (0.006 if self.column is not None else 0.004) * body.height / 1.6
        self.limit = len(ANGLES) if self.column is not None else int(np.searchsorted(ANGLES, np.radians(111)))
        cones = cones[self.cones]
        # Outwards: away from the axis of the body, seen from the base of the strand.
        centre = np.array(UNITY_TO_BLENDER.inverted() @ Vector((0.0, body.axis_y, 0.0)))
        vertical = np.array(UNITY_TO_BLENDER.inverted() @ Vector((0.0, 0.0, 1.0)))
        to_base = np.linalg.inv(np.array(rest_base)[:3, :3])
        self.out, self.allowed = [None], [None]
        self.facing = np.zeros(3)                                     # the same way out, in the space of the rig
        for index in range(1, len(points)):
            a, b = points[self.parents[index]], points[index]
            out = (a + b) / 2 - centre
            out -= vertical * (out @ vertical)
            self.out.append(to_base @ (out / max(np.linalg.norm(out), 1e-9)))
            self.facing += np.array(UNITY_TO_BLENDER)[:3, :3] @ out
            self.allowed.append(self.excess(a + ALONG[:, None] * (b - a), cones))
        self.allowed_point = self.excess(np.array(points), cones)
        self.rest_points = points
        self.rest_cones = cones

    def excess(self, points, cones):
        """What already touched at rest is allowed to: standing still, nothing changes."""
        return np.maximum(depth(points + self.shift, cones) + self.margin, 0)

    def points(self, world):
        return [np.array(matrix.translation) if matrix is not None
                else np.array(world[self.parents[index]] @ Vector(self.ends[index]))
                for index, matrix in enumerate(world)]

    def begin(self, animated, base, cones):
        """Prepares this frame: `animated` are the Unity matrices of the pose without physics."""
        self.animated = animated
        turn = np.array(base)[:3, :3] @ np.linalg.inv(np.array(self.base)[:3, :3])
        frame = self.frame = np.array(base)[:3, :3]
        self.offset = turn @ self.shift
        self.now = cones[self.cones]
        size = np.linalg.norm(frame[:, 0]) / max(np.linalg.norm(np.array(self.base)[:3, 0]), 1e-9)
        self.free = self.margin * size
        points = self.points(animated)
        self.vectors = [None] + [points[i] - points[self.parents[i]] for i in range(1, len(points))]
        self.outward = [None] + [frame @ out for out in self.out[1:]]
        self.turned = [None] * len(points)                            # filled by fan()
        self.draped = [points[0]] + [None] * (len(points) - 1)
        self.angles = np.zeros(len(points))
        self.moved = False
        self.size = size

    def fan(self, index, angles):
        """The segment swung outwards by every angle: (angles, 3)."""
        vector = self.vectors[index]
        turned = self.turned[index]
        if turned is None:
            hinge = cross(vector, self.outward[index])
            length = np.sqrt(hinge @ hinge)
            turned = self.turned[index] = cross(hinge / length, vector) if length >= 1e-9 else False
        if turned is False:
            return np.repeat(vector[None], len(angles), 0)
        return np.cos(angles)[:, None] * vector + np.sin(angles)[:, None] * turned

    def blocked(self, index, fan):
        """Deepest point of the segment inside the body, for every direction of the fan."""
        start = self.draped[self.parents[index]] + self.offset
        points = start + ALONG[None, :, None] * fan[:, None, :]
        return (depth(points, self.now) + self.free - self.allowed[index] * self.size).max((1, 2))

    def solve(self, index):
        # Most segments are clear as they are: the whole fan is only needed for the others.
        if self.blocked(index, self.vectors[index][None])[0] <= 0:
            self.angles[index] = 0.0
            self.draped[index] = self.draped[self.parents[index]] + self.vectors[index]
            return
        fan = self.fan(index, ANGLES[:self.limit])
        self.angles[index] = first_clear(ANGLES[:self.limit], self.blocked(index, fan))
        self.settle(index)

    def settle(self, index):
        self.draped[index] = self.draped[self.parents[index]] + self.fan(index, self.angles[index:index + 1])[0]
        self.moved = self.moved or self.angles[index] > 1e-4

    def matrices(self):
        """The draped pose as Unity matrices, or the original one if nothing had to move."""
        if not self.moved:
            return self.animated
        turns = [None] * len(self.draped)
        for index in range(1, len(self.draped)):
            parent = self.parents[index]
            before, after = Vector(self.vectors[index]), Vector(self.draped[index] - self.draped[parent])
            if before.length > 1e-6 and after.length > 1e-6:
                turn = before.rotation_difference(after).to_matrix()
            else:                                                    # two bones in the same place
                turn = turns[parent] or Matrix.Identity(3)
            turns[parent] = turns[parent] or turn                    # a bone points to its first child
            turns[index] = None
        for index, turn in enumerate(turns):
            if turn is None:
                turns[index] = turns[self.parents[index]] if index else Matrix.Identity(3)
        result = []
        for matrix, place, turn in zip(self.animated, self.draped, turns):
            if matrix is None:
                result.append(None)
                continue
            moved = (turn @ matrix.to_3x3()).to_4x4()
            moved.translation = Vector(place)
            result.append(moved)
        return result

    def push(self, index, position, cones):
        """Contact during the simulation: a particle that entered the body goes back to its surface."""
        point = np.array(position) + self.offset
        a, ra, b, rb = cones[:, 0:3], cones[:, 3], cones[:, 4:7], cones[:, 7]
        moved = False
        for _ in range(2):
            axis = b - a
            offset = point - a
            along = np.clip((offset * axis).sum(-1) / np.maximum((axis * axis).sum(-1), 1e-12), 0, 1)
            gap = offset - along[:, None] * axis
            far = np.sqrt((gap * gap).sum(-1))
            inside = ra + along * (rb - ra) + self.free - self.allowed_point[index] * self.size - far
            worst = int(inside.argmax())
            if inside[worst] <= 0 or far[worst] < 1e-9:
                break
            point = point + gap[worst] / far[worst] * inside[worst]
            moved = True
        return Vector(point - self.offset) if moved else position


def first_clear(angles, blocked):
    """Smallest angle that leaves the body, interpolated between two samples."""
    clear = np.flatnonzero(blocked <= 0)
    if not len(clear):
        return angles[int(blocked.argmin())]
    first = clear[0]
    if first == 0:
        return angles[0]
    before, after = blocked[first - 1], blocked[first]
    return angles[first - 1] + (angles[first] - angles[first - 1]) * before / max(before - after, 1e-12)


def last_clear(shares, blocked):
    """Smallest share of the way back from which everything is clear, between two samples. It looks from
    the draped end: what jumped to the other side of a leg in one frame has to come back over it."""
    still = np.flatnonzero(blocked > 0)
    if not len(still):
        return 0.0
    last = still[-1]
    if last == len(shares) - 1:
        return shares[-1]
    before, after = blocked[last], blocked[last + 1]
    return shares[last] + (shares[last + 1] - shares[last]) * before / max(before - after, 1e-12)


def settle_particles(particles, points):
    """Moves the particles of a chain, which lose the speed that took them into the body."""
    for particle, point in zip(particles, points):
        point = Vector(point)
        move = point - particle.position
        far = move.length
        if far < 1e-7:
            continue
        speed = particle.position - particle.previous
        speed -= move * (min(speed.dot(move), 0.0) / (far * far))
        particle.position, particle.previous = point, point - speed


class Contacts:
    """Every strand of one character, plus the cloth between neighbouring columns of its skirt."""

    def __init__(self, rig, runtime):
        self.body = Body(rig)
        # Unity's reference and the rig differ by a small step (KKBP lowers the model to the floor).
        steps = [np.array(rest.translation) - np.array(runtime.unity[name][2].translation)
                 for name, (_, rest) in runtime.outputs.items()]
        shift = INVERSE[:3, :3] @ (np.median(steps, 0) if steps else np.zeros(3))
        self.strands, self.chains = {}, []
        for data, chain, locals_ in runtime.chains:
            strand = None
            if data.get("kind") != "ver02" and len(data["particles"]) > 1:
                key = data["root"], len(data["particles"])
                strand = self.strands.get(key)
                if strand is None:
                    base = UNITY_TO_BLENDER.inverted() @ runtime.unity[data["base"]][2] @ UNITY_TO_BLENDER
                    strand = self.strands[key] = Strand(data, locals_, base, self.body, shift)
            self.chains.append(strand)
        columns = {}
        for strand in self.strands.values():
            if strand.column is not None:
                columns.setdefault(len(strand.parents), {})[strand.column] = strand
        self.rings = [[ring[key] for key in sorted(ring)] for ring in columns.values() if len(ring) > 2]
        self.pairs = {}
        for ring in self.rings:
            for one, two in zip(ring, ring[1:] + ring[:1]):
                self.pairs[one.key, two.key] = [None] + [
                    one.excess(self.between(one.rest_points, two.rest_points, one.parents[index], index).reshape(-1, 3),
                               one.rest_cones) for index in range(1, len(one.parents))]
        self.cones = None
        self.shown = {}                                               # where every skirt was in the last frame
        self.away = {}                                                # how far from its draped pose each one was shown

    @staticmethod
    def between(one, two, parent, index):
        """Points of the cloth stretched between two columns, along one segment."""
        a = one[parent] + ALONG[:, None] * (one[index] - one[parent])
        b = two[parent] + ALONG[:, None] * (two[index] - two[parent])
        return a[None] + ACROSS[:, None, None] * (b - a)[None]

    def drape(self, evaluated, inputs, bases):
        """Replaces the pose of every strand that touches the body. `inputs` as in Runtime.advance."""
        self.cones = self.body.now(evaluated)
        started = set()
        for strand, (animated, _, _), base in zip(self.chains, inputs, bases):
            if strand is not None and strand.key not in started:
                strand.begin(animated, base, self.cones)
                started.add(strand.key)
        in_ring = {strand.key for ring in self.rings for strand in ring}
        for strand in self.strands.values():
            if strand.key not in in_ring:
                for index in range(1, len(strand.parents)):
                    strand.solve(index)
        for ring in self.rings:
            for index in range(1, len(ring[0].parents)):
                for strand in ring:
                    strand.solve(index)
                for _ in range(2):
                    for one, two in zip(ring, ring[1:] + ring[:1]):
                        self.lift_cloth(one, two, index)
            # The leg often meets the cloth between two columns before it meets any of them.
            if any(strand.moved for strand in ring) or self.touches(ring):
                self.lay(ring)
        shared = {key: strand.matrices() for key, strand in self.strands.items() if key in started}
        return [(shared[strand.key] if strand is not None else animated, position, scale)
                for strand, (animated, position, scale) in zip(self.chains, inputs)]

    def lift_cloth(self, one, two, index):
        """If the cloth between two columns cuts the body, the lower column goes up to meet the other."""
        low, high = (one, two) if one.angles[index] <= two.angles[index] else (two, one)
        if high.angles[index] - low.angles[index] < 0.02:
            return
        allowed = self.pairs[one.key, two.key][index]
        parent = one.parents[index]
        angles = np.linspace(low.angles[index], high.angles[index], 9)
        ends = low.draped[parent] + low.fan(index, angles)
        fixed_start, fixed_end = high.draped[parent], high.draped[index]
        start = low.draped[parent]
        a = start + ALONG[None, :, None] * (ends[:, None] - start)
        b = fixed_start + ALONG[:, None] * (fixed_end - fixed_start)
        across = ACROSS if low is one else 1 - ACROSS
        points = a[:, None] + across[None, :, None, None] * (b[None, None] - a[:, None])
        inside = depth(points.reshape(len(angles), -1, 3) + low.offset, low.now)
        blocked = (inside + low.free - allowed[None] * low.size).max((1, 2))
        low.angles[index] = first_clear(angles, blocked)
        low.settle(index)


    @staticmethod
    def close(group):
        """Which of its cones a skirt, or one lone strand, can reach now."""
        one = group[0]
        reach = max(sum(np.linalg.norm(vector) for vector in strand.vectors[1:]) for strand in group) + one.free
        roots = np.array([strand.draped[0] for strand in group])
        return np.flatnonzero((depth(roots + one.offset, one.now) > -reach).any(0))

    def near(self, group):
        """Those cones, and how deep it already was at rest in each
        one: (strands, segments, across, along, cones)."""
        one, close, joined = group[0], self.close(group), len(group) > 2
        allowed = np.array([[np.concatenate([strand.allowed[index][None]] + ([
            self.pairs[strand.key, following.key][index].reshape(len(ACROSS), len(ALONG), -1)] if joined else []))
            for index in range(1, len(one.parents))]
            for strand, following in zip(group, group[1:] + group[:1])])[..., close] * one.size
        return one.now[close], allowed

    @staticmethod
    def cloth(group, points, cones, allowed):
        """How deep the cloth from every strand to the next one is, tested as in near(). `points` can be
        many shapes at once: (..., strands, levels, 3)."""
        one, joined = group[0], len(group) > 2
        across = np.concatenate(([0.0], ACROSS)) if joined else np.zeros(1)
        top, low = points[..., one.parents[1:], :], points[..., 1:, :]
        line = top[..., None, :] + ALONG[:, None] * (low - top)[..., None, :]
        following = line[..., np.roll(np.arange(len(group)), -1), :, :, :]
        patch = line[..., None, :, :] + across[:, None, None] * (following - line)[..., None, :, :]
        return depth(patch + one.offset, cones) + one.free - allowed

    def touches(self, ring):
        cones, allowed = self.near(ring)
        return len(cones) > 0 and self.cloth(ring, np.array([strand.draped for strand in ring]), cones, allowed).max() > 0

    def forget(self):
        """A new start: another action, or a jump to another frame."""
        self.shown.clear()
        self.away.clear()

    def rest_on_body(self, chains):
        """After the simulation: what ended up across the body goes back towards its draped pose, which
        is clear of it, just until it is out. Without this a skirt slid down both sides of a raised thigh,
        with every particle outside and the cloth between them through it. `chains`: one per strand."""
        same = {}
        for strand, chain in zip(self.chains, chains):
            if strand is not None:
                same.setdefault(strand.key, []).append(chain)
        in_ring = {strand.key for ring in self.rings for strand in ring}
        groups = [ring for ring in self.rings] + [[strand] for key, strand in self.strands.items() if key not in in_ring]
        for group in groups:
            if any(strand.key not in same for strand in group):
                continue
            swung = np.array([[particle.position for particle in same[strand.key][-1].particles] for strand in group])
            placed = self.put_back(group, swung)
            if len(group) > 2:
                placed = self.calm(group, swung, placed)
            if placed is None:
                continue
            for strand, points in zip(group, placed):
                for chain in same[strand.key]:
                    settle_particles(chain.particles, points)

    def calm(self, ring, swung, placed):
        """A leg that hardly moves can still change the best place for the cloth from one side to the other.
        The skirt goes there over a few frames, never much faster than the legs. All seen from the hips."""
        turn = np.linalg.inv(ring[0].frame)
        root = ring[0].draped[0]
        points = (swung if placed is None else placed)
        here = (points - root) @ turn.T
        legs = np.concatenate((ring[0].now[:, 0:3], ring[0].now[:, 4:7])) - root
        legs = legs @ turn.T
        before, self.shown[ring[0].key] = self.shown.get(ring[0].key), (here, legs)
        if before is None or not any(strand.moved for strand in ring):
            return placed
        move = here - before[0]
        far = np.linalg.norm(move, axis=2).max(1)                                 # per column
        most = PACE * ring[0].size / np.linalg.norm(ring[0].frame[:, 0]) + np.linalg.norm(legs - before[1], axis=1).max()
        if (far <= most).all():
            return placed
        here = before[0] + move * np.minimum(1, most / np.maximum(far, 1e-9))[:, None, None]
        here[:, 0] = (points[:, 0] - root) @ turn.T
        slowed = self.lengths(ring, here @ ring[0].frame.T + root)
        self.shown[ring[0].key] = ((slowed - root) @ turn.T, legs)
        return slowed

    @staticmethod
    def lengths(group, line):
        """The same shapes (..., strands, levels, 3) with every segment as long as it is."""
        result = line.copy()
        for index in range(1, line.shape[-2]):
            parent = group[0].parents[index]
            step = line[..., index, :] - line[..., parent, :]
            size = np.maximum(np.linalg.norm(step, axis=-1, keepdims=True), 1e-9)
            length = np.array([np.linalg.norm(strand.vectors[index]) for strand in group])[:, None]
            result[..., index, :] = result[..., parent, :] + step * (length / size)
        return result

    def put_back(self, group, swung):
        """The simulated points (strands, levels, 3) of a skirt, or of one lone strand, out of the body.
        None if nothing had to move."""
        one = group[0]
        count = len(group)
        good = np.array([strand.draped for strand in group])
        cones, allowed = self.near(group)
        if not len(cones):
            return None
        joined = count > 2
        other = np.roll(np.arange(count), -1)

        def at(shares):
            """Every strand moved its share of the way (..., strands), with its segments as long as they are."""
            return self.lengths(group, swung + shares[..., None, None] * (good - swung))

        def inside(points):
            return self.cloth(group, points, cones, allowed)

        blocked = inside(at(np.repeat(BACK[:, None], count, 1)))
        # what the draped pose could not avoid is not asked of the swinging one, point by point
        spare = np.maximum(blocked[-1], 0) + SPARE * one.size
        blocked = (blocked - spare).max((-1, -2, -3, -4))                         # (shares, strands)
        needed = np.array([last_clear(BACK, column) for column in blocked.T])
        before = np.roll(np.arange(count), 1)
        shares = np.maximum(needed, needed[before]) if joined else needed
        for _ in range(3 if joined else 0):                                       # two neighbours that move differently
            late = (inside(at(shares)) - spare).max((-1, -2, -3, -4)) > 0
            if not late.any():
                break
            both = np.maximum(shares, shares[other])
            raised = shares.copy()
            raised[late] = np.maximum(raised[late], both[late])
            np.maximum.at(raised, other[late], both[late])
            if np.array_equal(raised, shares):
                break
            shares = raised
        # A cloth that only grazes the body does not jump back in one frame: it comes over a few.
        away = np.linalg.norm(good - swung, axis=2).max(1)
        deep = np.maximum(blocked[0], 0)
        deep = np.maximum(deep, deep[before]) if joined else deep
        for index, strand in enumerate(group):
            seen = self.away.get(strand.key)
            if seen is not None and shares[index] > 0:
                least = seen - (RETURN * one.size + 2 * deep[index])
                shares[index] = min(shares[index], max(1 - least / max(away[index], 1e-9), 0)) if least > 0 else shares[index]
            self.away[strand.key] = (1 - shares[index]) * away[index]
        return at(shares) if shares.any() else None

    def lay(self, ring, steps=26, stretch=1.25):
        """Lays a raised skirt on the body: as close to its own shape as the legs, the length of the
        cloth and the neighbouring columns allow."""
        count, levels = len(ring), len(ring[0].parents)
        offset, free, size = ring[0].offset, ring[0].free, ring[0].size
        place = np.array([strand.draped for strand in ring])                      # (columns, levels, 3)
        shape = np.array([[np.zeros(3)] + strand.vectors[1:] for strand in ring])
        length = np.linalg.norm(shape, axis=2)
        other = np.roll(np.arange(count), -1)
        rest = np.array([strand.rest_points for strand in ring]) * size
        widest = np.linalg.norm(rest - rest[other], axis=2) * stretch
        cones, allowed = self.near(ring)
        if not len(cones):
            return
        across = np.concatenate(([0.0], ACROSS))
        # The side of every cone where each part of the skirt belongs: the front of the skirt on the front
        # of the thigh, wherever the thigh points now.
        facing = np.array([strand.facing / max(np.linalg.norm(strand.facing), 1e-9) for strand in ring])
        facing = facing[:, None] + across[:, None] * (facing[other] - facing)[:, None]             # (columns, across, 3)
        side = np.einsum("nij,caj->cani", self.body.turn[ring[0].cones[self.close(ring)]], facing)
        # how much of a push at every test point goes to each corner of its patch: (points, corners)
        before = np.roll(np.arange(count), 1)
        shares = np.stack([np.outer(side, part).ravel() for side in (1 - across, across)
                           for part in (1 - ALONG, ALONG)], 1)
        worst = None
        columns_, across_ = np.arange(count)[:, None, None, None, None], np.arange(len(across))[None, None, :, None, None]
        for step in range(steps):
            # first its shape and the width of the cloth, at the end only the contact and the length
            pull = 0.06 if step < steps - 8 else 0.0
            hold = 0.35 if step < steps - 6 else 0.0
            for index in range(1, levels):
                place[:, index] += pull * (place[:, index - 1] + shape[:, index] - place[:, index])
            gap = place[other] - place
            wide = np.linalg.norm(gap, axis=2)
            excess = np.where(wide > widest, (wide - widest) / np.maximum(wide, 1e-9), 0)[..., None] * gap * hold
            excess[:, 0] = 0
            place += excess
            place -= excess[before]
            # contact, shared among the four corners of every patch of cloth
            top, low = place[:, :-1], place[:, 1:]
            one = top[:, :, None] + ALONG[:, None] * (low - top)[:, :, None]      # (columns, segments, along, 3)
            two = one[other]
            patch = one[:, :, None] + across[:, None, None] * (two - one)[:, :, None]
            if step % 5 == 0 or step >= steps - 8:
                inside = depth(patch + offset, cones, free - allowed)
                worst = np.argpartition(inside, -2, -1)[..., -2:] if len(cones) > 1 else np.zeros((*inside.shape[:-1], 1), int)
                spare = free - np.take_along_axis(allowed, worst, -1)
                chosen = cones[worst]
                belongs = side[columns_, across_, worst]
            push, amount = blend(*outwards((patch + offset)[..., None, :], chosen, spare, belongs), BLEND * size)
            if not amount.any() and pull == 0.0 and not excess.any():
                break
            weight = (push * amount[..., None]).reshape(count, levels - 1, -1, 3)
            total = weight.swapaxes(2, 3) @ shares                                # (columns, segments, 3, corners)
            much = (amount > 0).reshape(count, levels - 1, -1) @ shares
            move, times = np.zeros_like(place), np.zeros(place.shape[:2])
            for corner, (columns, shift) in enumerate(((None, 0), (None, 1), (before, 0), (before, 1))):
                rows = slice(shift, shift + levels - 1)
                pushed, touched = total[..., corner], much[..., corner]
                move[:, rows] += pushed if columns is None else pushed[columns]
                times[:, rows] += touched if columns is None else touched[columns]
            move[:, 0] = 0
            place += 1.4 * move / np.maximum(times, 0.35)[..., None]
            for index in range(1, levels):                                       # cloth keeps its length
                line = place[:, index] - place[:, index - 1]
                now = np.maximum(np.linalg.norm(line, axis=1), 1e-9)
                place[:, index] = place[:, index - 1] + line * (length[:, index] / now)[:, None]
        for strand, points in zip(ring, place):
            strand.draped = list(points)
            strand.moved = True


def outwards(points, cones, extra, side):
    """The way out of the cone chosen for every point (same leading shape), and how far. Near the surface
    it is the shortest one; deep inside, towards the side where that part of the cloth belongs. With the
    shortest one alone the cloth over a raised thigh opened to both sides, with its middle left inside."""
    a, ra, b, rb = cones[..., 0:3], cones[..., 3], cones[..., 4:7], cones[..., 7]
    axis = b - a
    offset = points - a
    square = np.maximum(np.einsum("...i,...i", axis, axis), 1e-12)
    along = np.clip(np.einsum("...i,...i", offset, axis) / square, 0, 1)
    gap = offset - along[..., None] * axis
    far = np.sqrt(np.einsum("...i,...i", gap, gap))
    radius = ra + along * (rb - ra) + extra
    amount = np.maximum(radius - far, 0)
    share = np.clip((amount / np.maximum(radius, 1e-9) - 0.2) / 0.4, 0, 1)
    way = gap / np.maximum(far, 1e-9)[..., None]
    if not share.any():
        return way, amount
    side = side - (np.einsum("...i,...i", side, axis) / square)[..., None] * axis
    side = side / np.maximum(np.sqrt(np.einsum("...i,...i", side, side)), 1e-9)[..., None]
    way = way + share[..., None] * (side - way)
    way = way / np.maximum(np.sqrt(np.einsum("...i,...i", way, way)), 1e-9)[..., None]
    ahead = np.einsum("...i,...i", gap, way)
    leaves = np.sqrt(np.maximum(ahead * ahead + radius * radius - far * far, 0)) - ahead
    return way, np.where(amount > 0, np.maximum(leaves, 0), 0)


def blend(push, amount, width):
    """One push out of the two deepest cones. Taking only the deepest one would make the cloth jump when
    a point is just as deep in two neighbouring pieces of a leg."""
    share = np.maximum(amount - amount.max(-1, keepdims=True) + width, 0) * (amount > 0)
    share /= np.maximum(share.sum(-1, keepdims=True), 1e-12)
    way = ((share * amount)[..., None] * push).sum(-2)
    far = np.sqrt(np.einsum("...i,...i", way, way))
    return way / np.maximum(far, 1e-9)[..., None], far


class Contact:
    """What a DynamicBone chain needs to keep its particles out of the body."""

    __slots__ = ("strand", "cones")

    def __init__(self, strand):
        self.strand = strand
        self.cones = None

    def place(self, cones):
        self.cones = cones[self.strand.cones]

    def push(self, index, position):
        return self.strand.push(index, position, self.cones)


# ---------------------------------------------------------------- the last millimetres, on the mesh
def garments(rig):
    """Clothes and hair of the character: every other mesh that follows its rig."""
    skin = set(skin_meshes(rig))
    for obj in bpy.data.objects:
        if (obj.type == "MESH" and obj not in skin and not obj.get(PROXIES)
                and any(m.type == "ARMATURE" and m.object == rig for m in obj.modifiers)
                and not re.match(r"(Gag Eyes|Tears|Tongue|Hitbox)", obj.name, re.I)):
            yield obj


def weight_on(rig, obj, chosen):
    """Share of every vertex's weight that is on the bones in `chosen`."""
    names = {group.index: group.name for group in obj.vertex_groups if group.name in rig.data.bones}
    result = np.zeros(len(obj.data.vertices), np.float32)
    for index, vertex in enumerate(obj.data.vertices):
        total = part = 0.0
        for item in vertex.groups:
            name = names.get(item.group)
            if name is not None:
                total += item.weight
                if name in chosen:
                    part += item.weight
        if total > 0:
            result[index] = part / total
    return result


def arm_weight(rig, obj):
    """Weight on both arms, told by where the bones rest: beyond the shoulder joint and above the hip."""
    limits = [abs(rig.data.bones[bone].head_local.x) for name in ("cf_j_arm00_L", "cf_j_arm00_R")
              if (bone := joint(rig, name))]
    hip = joint(rig, "cf_j_thigh00_L")
    limit = min(limits) - 1e-4 if limits else 1e9
    floor = rig.data.bones[hip].head_local.z if hip else 0.0
    return weight_on(rig, obj, {bone.name for bone in rig.data.bones
                                if abs(bone.head_local.x) > limit and bone.head_local.z > floor
                                and not re.search(r"_sk_|hair", bone.name, re.I)})


def head_weight(rig, obj, simulated=()):
    """Weight on the head and whatever is fixed to it (face, hats, the root of the hair), but not on
    `simulated` bones: the rest never moves against the head, so it needs no collision."""
    key = joint(rig, "cf_j_head")
    if key is None:
        return np.zeros(len(obj.data.vertices), np.float32)
    plain = re.sub(r"^(DEF|ORG|MCH)-", "", key)
    names = {prefix + plain for prefix in ("", "DEF-", "ORG-", "MCH-")}
    fixed = {bone.name for bone in rig.data.bones if bone.name not in simulated
             and (bone.name in names or any(above.name in names for above in bone.parent_recursive))}
    return weight_on(rig, obj, fixed)


def simulated_bones(rig):
    return set(json.loads(rig.get("kkbp_live_physics", "{}")).get("outputs", {}).values())


def close_holes(mesh):
    """Caps every hole with a low dome, facing the same way as the skin around it. A flat cap would
    leave a sharp rim, where the nearest face does not tell inside from outside."""
    waiting = {edge for edge in mesh.edges if edge.is_boundary}
    layer = mesh.verts.layers.deform.active
    while waiting:
        edge = waiting.pop()
        ring, stack = [edge], list(edge.verts)
        while stack:
            for other in stack.pop().link_edges:
                if other in waiting:
                    waiting.discard(other)
                    ring.append(other)
                    stack.extend(other.verts)
        corners = {vert for edge in ring for vert in edge.verts}
        if len(ring) < 3 or len(corners) < 3:
            continue
        middle = sum((vert.co for vert in corners), Vector()) / len(corners)
        out = Vector()
        for edge in ring:
            first = edge.link_loops[0]
            out += (first.link_loop_next.vert.co - middle).cross(first.vert.co - middle)
        size = sum((vert.co - middle).length for vert in corners) / len(corners)
        centre = mesh.verts.new(middle + out.normalized() * 0.4 * size)
        if layer:                                                  # it moves with its ring
            total = {}
            for vert in corners:
                for group, weight in vert[layer].items():
                    total[group] = total.get(group, 0.0) + weight / len(corners)
            for group, weight in total.items():
                centre[layer][group] = weight
        for edge in ring:
            loop = edge.link_loops[0]
            first, second = loop.vert, loop.link_loop_next.vert     # opposite to the face that is there
            mesh.faces.new((second, first, centre))
    mesh.normal_update()


TRUNK, SLEEVES = "KKBP collision body", "KKBP collision arms"


def make_proxy(rig, name, keep, collection):
    """Hidden copy of the skin without outline or shape keys: what the modifiers collide with.
    It is closed, so that there is always an inside and an outside."""
    sources = list(skin_meshes(rig))
    obj = sources[0].copy()
    obj.data = sources[0].data.copy()
    obj.name = obj.data.name = name
    obj.animation_data_clear()
    if obj.data.shape_keys:
        obj.shape_key_clear()
    for modifier in list(obj.modifiers):
        if modifier.type != "ARMATURE":
            obj.modifiers.remove(modifier)
    obj[PROXIES] = name
    _, skin = skin_points(rig, sources[0])
    keep = keep & skin
    mesh = bmesh.new()
    mesh.from_mesh(obj.data)
    mesh.verts.ensure_lookup_table()
    bmesh.ops.delete(mesh, geom=[vert for vert, good in zip(mesh.verts, keep) if not good], context="VERTS")
    bmesh.ops.remove_doubles(mesh, verts=mesh.verts, dist=1e-5)
    close_holes(mesh)
    mesh.to_mesh(obj.data)
    mesh.free()
    obj.data.materials.clear()
    collection.objects.link(obj)
    obj.display_type = "WIRE"
    obj.hide_render = True
    obj.hide_viewport = True
    return obj


DISTANCE = 0.0015


def build_proxies(rig):
    """The two hidden bodies the modifiers collide with. They overlap around the shoulder, so that
    no garment meets the cut."""
    source = next(skin_meshes(rig), None)
    if source is None:
        return None
    collection = bpy.data.collections.new("KKBP collision · " + rig.name)
    # Not linked to the scene on purpose: the modifiers evaluate them all the same, and the user and
    # the tools that look for the meshes of a character never come across them.
    rig[PROXIES] = collection
    for name, keep in zip((TRUNK, SLEEVES), halves(rig, source)):
        make_proxy(rig, name, keep, collection)
    return collection


def halves(rig, source):
    """Which vertices of the skin go to each body: trunk with legs and neck, and arms. The head is left
    out: it has no back in Koikatsu, and the hair is kept off it by its bones."""
    arms, head = arm_weight(rig, source), head_weight(rig, source)
    return (arms < 0.9) & (head < 0.5), arms > 0.1


def proxies(rig):
    collection = rig.get(PROXIES)
    found = {obj.get(PROXIES): obj for obj in collection.objects} if collection else {}
    return (found[TRUNK], found[SLEEVES]) if len(found) == 2 else None


def add_modifiers(rig):
    """Shrinkwrap on every garment and hair mesh that does not have it yet. Returns how many joined."""
    waiting = [obj for obj in garments(rig) if CHECKED not in obj]
    if not waiting:
        return 0
    if proxies(rig) is None:
        remove_proxies(rig)
        if build_proxies(rig) is None:
            return 0
    pair = proxies(rig)
    trees = [BVHTree.FromPolygons(rest_points(rig, proxy).tolist(), [tuple(p.vertices) for p in proxy.data.polygons])
             for proxy in pair]
    for obj in waiting:
        wrap(rig, obj, pair, trees)
        obj[CHECKED] = True
    return len(waiting)


RAYS = [Vector(way).normalized() for way in ((1, 0.2, 0.1), (-1, 0.1, 0.2), (0.1, 1, 0.2), (0.2, -1, 0.1),
                                            (0.1, 0.2, 1), (0.2, 0.1, -1), (1, 1, 1), (-1, -1, 1), (1, -1, -1))]


def buried(tree, point):
    """True inside the body, also far from its surface, where the nearest normal alone is not
    enough: most rays leave it through the back of a face."""
    leaving = 0
    for way in RAYS:
        _, normal, _, _ = tree.ray_cast(point, way)
        leaving += normal is not None and normal.dot(way) > 0
    return leaving * 2 > len(RAYS)


def wrap(rig, obj, pair, trees):
    """Only the vertices that rest outside the body are kept outside: a sole, a strap under the
    skin or the root of the hair stay where the garment has them."""
    points, arm = rest_points(rig, obj), arm_weight(rig, obj) > 0.5
    # What is fixed to the head never moves against it: there it is left alone. Long hair without
    # physics does need the collision, from the neck down.
    neck = rig.data.bones[joint(rig, "cf_j_head") or rig.data.bones[0].name].head_local.z
    fixed = head_weight(rig, obj, simulated_bones(rig))
    share = 1 - fixed * (1 - np.clip((neck - points[:, 2]) / 0.04, 0, 1))
    weights = np.zeros((2, len(points)), np.float32)
    for index, point in enumerate(map(Vector, points.tolist())):
        if share[index] < 0.05:
            continue
        side = int(arm[index])
        near, normal, _, gap = trees[side].find_nearest(point)
        if near is not None and (point - near).dot(normal) > 0 and not buried(trees[side], point):
            weights[side, index] = min(gap / DISTANCE, 1.0) * share[index]
    place = next((i for i, m in enumerate(obj.modifiers) if m.type == "SOLIDIFY"), len(obj.modifiers))
    active = obj.vertex_groups.active_index
    for which, proxy in enumerate(pair):
        levels = np.round(weights[which], 1)
        if not levels.any():
            continue
        suffix = " (arms)" if which else ""
        group = obj.vertex_groups.new(name=GROUP + suffix)
        for level in np.unique(levels[levels > 0]):
            group.add(np.flatnonzero(levels == level).tolist(), float(level), "REPLACE")
        modifier = obj.modifiers.new(MODIFIER + suffix, "SHRINKWRAP")
        modifier.target = proxy
        modifier.wrap_method = "NEAREST_SURFACEPOINT"
        modifier.wrap_mode = "OUTSIDE"
        modifier.offset = DISTANCE * rig.matrix_world.to_scale()[0]
        modifier.vertex_group = group.name
        modifier.show_expanded = False
        obj.modifiers.move(len(obj.modifiers) - 1, place)
        place += 1
    obj.vertex_groups.active_index = active


def rest_points(rig, obj):
    co = np.empty(len(obj.data.vertices) * 3, np.float32)
    obj.data.vertices.foreach_get("co", co)
    to_rig = np.array(rig.matrix_world.inverted() @ obj.matrix_world)
    return co.reshape(-1, 3) @ to_rig[:3, :3].T + to_rig[:3, 3]


def remove_proxies(rig):
    collection = rig.get(PROXIES)
    if collection is not None:
        for obj in list(collection.objects):
            mesh = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)
        bpy.data.collections.remove(collection)
    if PROXIES in rig:
        del rig[PROXIES]


def remove_modifiers(rig):
    for obj in list(garments(rig)):
        for modifier in [m for m in obj.modifiers if m.name.startswith(MODIFIER)]:
            obj.modifiers.remove(modifier)
        for group in [g for g in obj.vertex_groups if g.name.startswith(GROUP)]:
            obj.vertex_groups.remove(group)
        if CHECKED in obj:
            del obj[CHECKED]
    remove_proxies(rig)


def set_enabled(rig, enabled):
    """Turns the option on or off for one character. Off leaves it exactly as it was."""
    if enabled:
        rig[ENABLED] = True
        return add_modifiers(rig)
    remove_modifiers(rig)
    if ENABLED in rig:
        del rig[ENABLED]
    return 0
