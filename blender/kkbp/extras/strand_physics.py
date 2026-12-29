"""Hair, skirt and soft body physics for KKBP Plus, written for this add-on.

A strand is a row of points. Every point remembers where it was, so its speed is the difference (Verlet). In every
step of 1/60 s a point keeps part of its speed, takes the pull of gravity and wind, goes back a little towards the
animated pose, stays out of the colliders and keeps its distance to the point above it.

The settings are the ones the KKBP exporter writes for each strand:
    damping      the share of the speed that is lost in a step
    elasticity   the share of the way back to the pose that is covered in a step
    stiffness    how far from the pose it may go: 0, anywhere; 1, nowhere
    inert        the share of the character's own displacement that does not shake it
    radius       how thick it is for the colliders

Everything is in one space: 4x4 matrices of the animated pose go in, and the matrices of the moved pose come out.
"""

from mathutils import Matrix, Vector

TINY = 1e-9


class Collider:
    """A ball or a capsule that follows a bone. Strands stay outside it or, with `inside`, within it."""

    def __init__(self, center, radius, height, direction, inside):
        self.inside = inside
        self._center, self._radius = Vector(center), radius
        self._reach = max((height - radius) * 0.5, 0.0)
        self._axis = Vector([float(i == direction) for i in range(3)])
        self.world = Matrix()

    @property
    def world(self):
        return self._world

    @world.setter
    def world(self, world):
        self._world = world
        self.size = self._radius * abs(world.col[2].xyz.length)
        self.start = world @ (self._center - self._axis * self._reach)
        self.along = world @ (self._center + self._axis * self._reach) - self.start
        self.long = self.along.length_squared
        self.middle, self.bound = self.start + self.along * 0.5, self.size + self.along.length * 0.5

    def keep(self, point, radius):
        """The point, moved to the surface if it is on the wrong side."""
        if not self.inside and (point - self.middle).length_squared > (self.bound + radius) ** 2:
            return point                    # too far to touch it
        nearest = self.start
        if self.long > TINY:
            nearest = nearest + self.along * min(max((point - nearest).dot(self.along) / self.long, 0.0), 1.0)
        away = point - nearest
        far, limit = away.length, self.size - radius if self.inside else self.size + radius
        if far < TINY or (far <= limit if self.inside else far >= limit):
            return point
        return nearest + away * (limit / far)


class Particle:
    __slots__ = ("name", "parent", "damping", "elasticity", "stiffness", "inert", "radius", "end", "turns", "position", "previous")

    def __init__(self, name, parent, damping, elasticity, stiffness, inert, radius, end_offset, child_count):
        self.name, self.parent = name, parent
        self.damping, self.elasticity, self.stiffness, self.inert, self.radius = damping, elasticity, stiffness, inert, radius
        self.end = Vector(end_offset)
        self.turns = child_count <= 1       # a bone with several children cannot point at all of them
        self.position, self.previous = Vector(), Vector()


class Chain:
    """One strand, or several that share their first bone."""

    contact = None                          # the body of the character, given by body_collision.py
    fast = True
    most_steps = 3                          # in one frame: a slow computer loses time instead of getting slower

    def __init__(self, particles, gravity, force, update_rate=60.0, weight=1.0, colliders=()):
        self.particles, self.colliders = particles, list(colliders)
        self.gravity, self.force = Vector(gravity), Vector(force)
        self.step = 1.0 / update_rate if update_rate > 0 else 0.0
        self.weight = weight
        self.ready = False

    # -- the pose

    def offsets(self, world):
        """From every point to the one above it, in the animated pose."""
        result = [None]
        for index, particle in enumerate(self.particles[1:], 1):
            above = world[particle.parent]
            result.append((above @ particle.end if world[index] is None else world[index].translation) - above.translation)
        return result

    def reset(self, world, position):
        """On the pose and at rest."""
        for index, particle in enumerate(self.particles):
            place = world[particle.parent] @ particle.end if world[index] is None else world[index].translation
            particle.position, particle.previous = place.copy(), place.copy()
        self.hanging = world[0].to_3x3().normalized().inverted() @ self.gravity     # as the root sees it now
        self.place, self.time, self.ready = position.copy(), 0.0, True

    # -- the movement

    def update(self, world, position, scale, delta_time):
        self.frame(world, position, scale, delta_time)
        return self.apply(world, scale)

    def frame(self, world, position, scale, delta_time):
        """`world` can be a function: the pose is only asked for in the frames that move."""
        pose = None if callable(world) else world
        if not self.ready:
            pose = pose or world()
            self.reset(pose, position)
        moved, self.place = position - self.place, position.copy()
        self.time += delta_time
        steps = 0 if self.step else 1
        while self.step and self.time >= self.step and steps < self.most_steps:
            self.time -= self.step
            steps += 1
        if not steps:
            return
        if steps == self.most_steps:
            self.time = 0.0
        pose = pose or world()
        offsets, pull = self.offsets(pose), self.pull(pose[0], scale)
        near = [c for c in self.colliders if c.size > 0]
        for _ in range(steps):
            self.drift(pose, pull, moved)
            self.hold(offsets, near, scale)
            moved = Vector()

    def pull(self, root, scale):
        """Gravity and wind. The strand was made hanging: gravity only counts as far as the root has turned from there."""
        gravity = self.gravity
        if gravity.length_squared > TINY * TINY:
            down = root.to_3x3().normalized() @ self.hanging
            gravity = gravity * (1.0 - max(gravity.dot(down) / gravity.length_squared, 0.0))
        return (gravity + self.force) * scale

    def drift(self, pose, pull, moved):
        root = self.particles[0]
        root.previous, root.position = root.position, pose[0].translation.copy()
        for particle in self.particles[1:]:
            carried = moved * particle.inert
            speed = particle.position - particle.previous
            particle.previous = particle.position + carried
            particle.position = particle.previous + speed * (1.0 - particle.damping) + pull

    def hold(self, offsets, colliders, scale):
        particles, contact = self.particles, self.contact
        for index in range(1, len(particles)):
            particle, offset = particles[index], offsets[index]
            above, length = particles[particle.parent].position, offset.length
            target, point = above + offset, particle.position
            point = point + (target - point) * particle.elasticity
            if particle.stiffness > 0:
                back = target - point
                far, limit = back.length, length * (1.0 - particle.stiffness) * 2.0
                if far > limit:
                    point = point + back * ((far - limit) / far)
            radius = particle.radius * scale
            for collider in colliders:
                point = collider.keep(point, radius)
            if contact is not None:
                point = contact.push(index, point)
            back = point - above
            far = back.length
            particle.position = above + back * (self.distance(particle, length, far) / far) if far > TINY else point

    def distance(self, particle, length, far):
        """How far from the point above it stays, when it was at `length` and has gone to `far`."""
        return length

    # -- back to the bones

    def apply(self, world, scale=None):
        """{index: matrix} of the bones: each one points at the next point."""
        moved = {0: world[0].copy()}
        for index, particle in enumerate(self.particles[1:], 1):
            up, above = particle.parent, self.particles[particle.parent]
            parent = moved[up]
            if above.turns:
                rest = particle.end if world[index] is None else world[up].inverted_safe() @ world[index].translation
                now, wanted = parent.to_3x3() @ rest, particle.position - above.position
                if now.length_squared > TINY and wanted.length_squared > TINY:
                    place = parent.translation.copy()
                    parent = now.rotation_difference(wanted).to_matrix().to_4x4() @ parent
                    parent.translation = place
                    moved[up] = parent
            if world[index] is not None:
                matrix = parent @ (world[up].inverted_safe() @ world[index])
                matrix.translation = particle.position
                moved[index] = matrix
        return moved


class SoftPoint:
    """A point of a soft part of the body. The settings that Koikatsu's exports have, by the name KKBP Plus gives them."""

    def __init__(self, data):
        self.name, self.parent = data.get("name"), data.get("parent", -1)
        self.damping, self.elasticity, self.stiffness = data.get("damping", 0.0), data.get("elasticity", 0.0), data.get("stiffness", 0.0)
        self.inert, self.radius = data.get("inert", 0.0), data.get("radius", 0.0)
        self.end = Vector(data.get("endOffset") or (0, 0, 0))
        self.offset = self.end if self.name is None else Vector(data.get("localPosition") or (0, 0, 0))
        self.turns = bool(data.get("rotationCalc"))
        self.shrink, self.stretch = data.get("keepLengthMin", 0.0), data.get("keepLengthMax", 0.0)     # shares of the distance
        self.position, self.previous = Vector(), Vector()


class SoftChain(Chain):
    """A soft part of the body: its bones move from their place, a little, besides turning."""

    def __init__(self, particles, gravity, force, update_rate=60.0, weight=1.0, colliders=(), reflect_speed=1.0, heavy_loops=3):
        super().__init__(particles, gravity, force, update_rate, weight, colliders)
        self.most_steps = max(int(heavy_loops), 1)

    def pull(self, root, scale):
        return (self.gravity + self.force) * scale

    def offsets(self, world):
        """The distances are the ones of the body at rest, not the ones of the pose."""
        return [None] + [world[p.parent].to_3x3() @ p.offset for p in self.particles[1:]]

    def distance(self, particle, length, far):
        return min(max(far, length + particle.shrink * far), length + particle.stretch * far)
