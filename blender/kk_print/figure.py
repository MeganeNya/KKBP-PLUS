"""From character layers to one watertight, printable solid. All sizes are millimetres of the printed figure."""
import time
from dataclasses import dataclass

import numpy as np

from . import character as ch
from . import surface as sf
from .face import FaceMap, carve
from .volume import Graph, decimate, polish

GARMENTS = ("cloth", "skirt", "socks", "shoes", "gloves")


@dataclass
class Settings:
    height: float = 160.0               # height of the character standing, without the base
    largest: float = 250.0              # no side of the figure is longer than this: it has to fit in the printer
    wall: float = 1.2                   # thinnest wall allowed for hair, skirt and loose cloth
    voxel: float = 0.2                  # surface resolution
    solid_skirt: bool = True            # fill skirts and sleeves instead of leaving a hollow shell
    recess: float = 3.0                 # how far up inside the hem the filling starts
    relax: bool = True                  # lower the arms of a character that is still in T pose
    base: bool = True
    base_height: float = 3.0
    triangles: int = 700000             # Bambu Studio starts to complain at one million
    crack: float = 0.7                  # gaps narrower than this are closed: the nozzle would weld them badly anyway
    fillet: int = 1                     # passes of rounding for inner corners
    polish: int = 4                     # passes of smoothing for voxel noise
    log: object = print


def signed_volume(v, t):
    a, b, c = (v[t[:, i]].astype(np.float64) for i in range(3))
    return np.einsum("ij,ij->i", a, np.cross(b, c)) / 6.0


def islands(n, tris):
    """Connected component of every vertex, by pointer jumping."""
    parent = np.arange(n)
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]]])
    while True:
        a, b = parent[e[:, 0]], parent[e[:, 1]]
        diff = a != b
        if not diff.any():
            return parent
        lo, hi = np.minimum(a, b)[diff], np.maximum(a, b)[diff]
        np.minimum.at(parent, hi, lo)
        while True:
            nxt = parent[parent]
            if (nxt == parent).all():
                break
            parent = nxt
        e = e[diff]


def keep_faces(v, t, mask):
    t = t[mask]
    used, idx = np.unique(t, return_inverse=True)
    return v[used], idx.reshape(-1, 3).astype(np.int32)


# ---------------------------------------------------------------- filling
def rasterize(points, lo, shape, cell):
    grid = np.zeros(shape, bool)
    i = np.floor((points - lo) / cell).astype(int)
    ok = ((i >= 0) & (i < shape)).all(1)
    i = i[ok]
    grid[i[:, 0], i[:, 1], i[:, 2]] = True
    return grid


def _run(ext, block, axis, back):
    """Lets the outside flow along one axis until it meets a wall."""
    if back:
        ext, block = np.flip(ext, axis), np.flip(block, axis)
    n = ext.shape[axis]
    idx = np.arange(1, n + 1, dtype=np.int16).reshape([-1 if a == axis else 1 for a in range(ext.ndim)])
    last_ext = np.maximum.accumulate(ext * idx, axis)
    last_block = np.maximum.accumulate(block * idx, axis)
    out = last_ext > last_block
    return np.flip(out, axis) if back else out


def enclosed(block):
    """Cells that a horizontal slice shuts in: flood every slice from its border and keep what stays dry."""
    ext = np.zeros_like(block)
    ext[0], ext[-1], ext[:, 0], ext[:, -1] = True, True, True, True
    ext &= ~block
    count = -1
    while True:
        for axis in (0, 1):
            for back in (False, True):
                ext |= _run(ext, block, axis, back)
        now = int(ext.sum())
        if now == count:
            break
        count = now
    return ~ext & ~block


def grow(a, steps=1, axes=(0, 1, 2)):
    for _ in range(steps):
        out = a.copy()
        for ax in axes:
            s1 = [slice(None)] * a.ndim
            s2 = [slice(None)] * a.ndim
            s1[ax], s2[ax] = slice(1, None), slice(None, -1)
            out[tuple(s1)] |= a[tuple(s2)]
            out[tuple(s2)] |= a[tuple(s1)]
        a = out
    return a


def blocks_mesh(solid, lo, cell):
    """Closed surface of a set of cells."""
    solid = np.pad(solid, 1)
    shape = np.array(solid.shape) + 1
    quads = []
    corner = {0: ((0, 0, 0), (0, 1, 0), (0, 1, 1), (0, 0, 1)), 1: ((0, 0, 0), (0, 0, 1), (1, 0, 1), (1, 0, 0)),
              2: ((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0))}
    for ax in range(3):
        a = np.take(solid, np.arange(solid.shape[ax] - 1), ax)
        b = np.take(solid, np.arange(1, solid.shape[ax]), ax)
        for sel, flip in ((a & ~b, False), (~a & b, True)):
            c = np.argwhere(sel)
            if not len(c):
                continue
            c[:, ax] += 1
            q = np.stack([c + np.array(o) for o in corner[ax]], 1)
            quads.append(q[:, ::-1] if flip else q)
    if not quads:
        return np.zeros((0, 3)), np.zeros((0, 3), np.int32)
    q = np.concatenate(quads)
    key = (q[..., 0] * shape[1] + q[..., 1]) * shape[2] + q[..., 2]
    u, idx = np.unique(key, return_inverse=True)
    idx = idx.reshape(-1, 4)
    v = np.stack([u // shape[2] // shape[1], u // shape[2] % shape[1], u % shape[2]], 1).astype(float)
    v = (v - 1) * cell + lo
    return v, np.concatenate([idx[:, [0, 1, 2]], idx[:, [0, 2, 3]]]).astype(np.int32)


def hull_cells(ij, shape, inset):
    """Cells inside the convex outline of some cells of a slice, `inset` cells away from it."""
    p = np.unique(ij, axis=0)
    if len(p) < 3:
        return np.zeros(shape, bool)

    def half(q):
        h = []
        for x in q.tolist():
            while len(h) > 1 and (h[-1][0] - h[-2][0]) * (x[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (x[0] - h[-2][0]) <= 0:
                h.pop()
            h.append(x)
        return h[:-1]
    h = np.array(half(p) + half(p[::-1]), float)
    if len(h) < 3:
        return np.zeros(shape, bool)
    x, y = np.mgrid[0:shape[0], 0:shape[1]]
    out = np.ones(shape, bool)
    for a, b in zip(h, np.roll(h, -1, 0)):
        d = b - a
        out &= (d[0] * (y - a[1]) - d[1] * (x - a[0])) / max(np.linalg.norm(d), 1e-9) >= inset
    return out


def fill_inside(points, recess, axis=2, cell=0.4, top=0.6, skirt=None, lean=None, bed=None):
    """Filling for skirts, sleeves, jackets and hair: whatever a closed ring of cloth surrounds, slice by slice.

    The ring has to be closed a little further along the axis on both sides too: that leaves the hem looking hollow.
    lean: points and inward directions of cloth that lies on something. The gap behind it, up to 4 mm, is filled too;
    `bed` are the points of the skin it may rest on.
    Returns the cells to fill (reaching into the walls), the cells of the open air, the corner and the cell size.
    """
    order = [a for a in range(3) if a != axis] + [axis]
    p = points[:, order]
    lo, hi = p.min(0) - 3 * cell, p.max(0) + 3 * cell
    shape = tuple(np.ceil((hi - lo) / cell).astype(int))
    block = rasterize(p, lo, shape, cell)
    inside = enclosed(block)
    if skirt is not None and len(skirt):
        # a skirt lifted on one side is an open ring there: close it with a straight line, well inside of the pleats
        cells = np.floor((skirt[:, order] - lo) / cell).astype(int)
        for k in np.unique(cells[:, 2]):
            if 0 <= k < shape[2]:
                hull = hull_cells(cells[cells[:, 2] == k][:, :2], shape[:2], 2.4 / cell)
                if (hull & ~inside[:, :, k] & ~block[:, :, k]).sum() > 0.15 * hull.sum():
                    inside[:, :, k] |= hull & ~block[:, :, k]
    ok = inside | block
    rest = np.zeros_like(ok)
    if lean is not None and len(lean[0]):
        core = inside | rasterize(bed[:, order], lo, shape, cell)
        steps = np.arange(1, int(4.0 / cell) + 1)
        at = np.floor((lean[0][:, None, order] + lean[1][:, None, order] * (steps * cell)[None, :, None] - lo) / cell).astype(int)
        at = np.clip(at, 0, np.array(shape) - 1)
        hit = core[at[..., 0], at[..., 1], at[..., 2]]
        before = hit.any(1)[:, None] & (np.arange(len(steps))[None] < hit.argmax(1)[:, None])
        rest[tuple(at[before].T)] = True
        whole = rest | ok
        for s in (1, 2):                                      # stay below the upper rim of a collar
            up = np.zeros_like(whole)
            up[:, :, :-s] = whole[:, :, s:]
            rest &= up
    air = ~(ok | rest)
    out = inside.copy()
    ends = (recess, top) if axis == 2 else (recess, recess)
    for sign, length in zip((1, -1), ends):
        for s in range(1, int(round(length / cell)) + 1):
            shifted = np.zeros_like(ok)
            if sign > 0:
                shifted[:, :, s:] = ok[:, :, :-s]
            else:
                shifted[:, :, :-s] = ok[:, :, s:]
            out &= shifted
    out |= rest
    out = grow(out, 1, (0, 1)) & (out | block)            # sideways into the walls, never up to a rim
    back = np.argsort(order)
    return out.transpose(back), air.transpose(back), lo[back], cell


# ---------------------------------------------------------------- figure
@dataclass
class Skin:
    """One layer split into small triangles: the visible shape and its sunk versions, ready to get their thickness."""
    layer: ch.Layer
    shape: np.ndarray
    fine: np.ndarray
    thick: np.ndarray
    arm: np.ndarray
    uv: np.ndarray
    tris: np.ndarray
    keep_fine: np.ndarray = None
    keep_thick: np.ndarray = None
    rim: bool = False                   # frame of a pair of glasses, with a wall of its own
    inward: np.ndarray = None           # unit vectors towards the back of the wall
    depths: np.ndarray = None           # sheets only: thin, sunk, exact, small, pull towards the rim (3), outer side


class Figure:
    def __init__(self, layers, joints, settings):
        self.set = settings
        self.layers = layers
        self.timer = time.time()
        if settings.relax and ch.is_t_pose(joints):
            ch.lower_arms(layers, joints)
            self.say("arms lowered from T pose")
        lo = self.floor(layers)
        hi = max(la.verts[:, 2].max() for la in layers)
        # the size comes from the standing character: seated or lying down she keeps the same scale
        rest = [la.rest for la in layers if la.rest]
        tall = max(b for _, b in rest) - min(a for a, _ in rest) if rest else hi - lo
        every = np.concatenate([la.verts for la in layers])
        self.scale = min(settings.height / tall, settings.largest / np.ptp(every, axis=0).max())
        centre = np.concatenate([la.verts for la in layers if la.kind in ("face", "body", "shoes")] or [layers[0].verts])
        origin = np.array([(centre[:, 0].min() + centre[:, 0].max()) / 2, (centre[:, 1].min() + centre[:, 1].max()) / 2, lo])
        for la in layers:
            la.verts = (la.verts - origin) * self.scale
            la.bind = None if la.bind is None else la.bind * self.scale
            la.refresh()
        self.face = FaceMap(layers)
        if any(la.kind == "gag" for la in layers):
            gone = ("gag",) + (ch.EYES + ch.DECALS if self.face.ok and self.face.swapped else ())
            self.layers = [la for la in layers if la.kind not in gone]
        self.say("face map" if self.face.ok else "no Koikatsu eyes found: the face keeps its plain shape")

    @staticmethod
    def floor(layers, drop=0.08):
        """Height of the ground. She stands or sits on her body, not on the tips of long hair or on the hem of a skirt:
        what hangs lower than that lies flat on the ground."""
        low = lambda some: min((la.verts[:, 2].min() for la in some), default=np.inf)
        ground = low(la for la in layers if la.kind in ("body", "face", "socks", "shoes"))
        tall = max(la.verts[:, 2].max() for la in layers) - low(layers)
        cloth = low(la for la in layers if la.kind not in ("hair", "skirt"))
        if not np.isfinite(ground) or cloth < ground - drop * tall:           # a weapon or a prop that goes below her
            ground = min(cloth, low(layers) if not np.isfinite(cloth) else cloth)
        for la in layers:
            la.verts[:, 2] = np.maximum(la.verts[:, 2], ground)
        return ground

    def say(self, text):
        now = time.time()
        self.set.log(f"[KK Print] {now - self.timer:5.1f}s  {text}")
        self.timer = now

    def of(self, *kinds):
        return [la for la in self.layers if la.kind in kinds]

    def prepare(self):
        """Body under the clothes, then every wall sunk to the middle of its future thickness."""
        clothes = self.of(*GARMENTS)
        sf.tuck_under(self.of("body", "face", "underwear"), clothes)
        sf.tuck_under([la for la in clothes if la.mask is not None], clothes, outside=0.8, inside=4.0, trust_mask=False)
        self.say("body hidden under the clothes")
        gone = [la for la in self.of("tooth", "tongue") if not self.face.ok or self.face.shows(la) < 0.4]     # closed mouth
        gone += [la for la in self.of("cloth") if sf.unseen(la) or (self.face.ok and (self.face.sticker(la) or self.face.glass(la)))]
        self.layers = [la for la in self.layers if len(la.tris) and not any(la is g for g in gone)]
        for la in self.of("cloth"):
            rest = sf.merged([o for o in self.of(*GARMENTS) if o is not la])
            if len(rest[1]):
                sf.lift_patches(la, sf.tree(*rest), sf.weld(la.verts))
                la.refresh()
        sf.relief(self.of("cloth"))
        self.fine, self.thick = max(0.22, 1.1 * self.set.voxel), self.set.wall / 2
        self.rim = min(max(0.35, self.fine), self.thick)        # two lines of the nozzle: glasses rest on the face and the hair
        skin = sf.tree(*sf.merged(self.of(*ch.SKIN)))
        self.skins = []
        for la in self.layers:
            if la.kind in ch.DECALS:
                continue
            solid = la.kind in ch.SKIN + ch.EYES + ("tooth", "tongue")
            h, s = sf.walls(la, None if solid else skin, 2.6 * self.thick)
            alpha = None if solid else sf.cutout(la, 0.5 if np.linalg.norm(np.ptp(la.verts, axis=0)) < 16 else 0.25)
            if solid:
                idx = sf.weld(la.verts)
                if la.kind == "face":
                    # the inside of the mouth moves away from the lips instead of pushing them out
                    lit = np.zeros(len(la.verts))
                    np.maximum.at(lit, la.tris.ravel(), np.repeat(sf.seen(la.verts, la.tris, sf.tree(la.verts, la.tris)), 3).astype(float))
                    d = np.where(sf.soften(lit, la.tris, idx, 1) > 0.5, self.fine, -0.3)
                    ears = np.abs(self.side_of(la.verts)) > 0.8
                    d = np.where(ears, np.minimum(h / 2, self.fine), d)
                else:
                    # fingers grow until they can be printed; the rest keeps its exact shape
                    need = 1.5 if la.kind == "body" else 0.0
                    thin = np.where(np.isfinite(h), np.maximum(need - h, 0) / 2, 0)
                    d = np.minimum(h / 2, self.fine) - sf.soften(thin, la.tris, idx, 2)
                q, inward, dd, uv, t = sf.tessellate(la, 0.5, np.column_stack([d, la.arm]), alpha)
                self.skins.append(Skin(la, q, q + inward * dd[:, :1], None, dd[:, 1:3], uv, t, inward=inward))
                continue
            rim = la.kind == "cloth" and self.face.ok and self.face.frame(la)
            small = self.small_parts(la)
            thin = np.minimum(h / 2, self.fine) * np.where(~np.isfinite(h) & (s < 0), -1.0, 1.0)
            sunk = sf.sink(h, s, self.rim if rim else self.thick)
            exact = sf.soften((small | (h > 1.7 * self.thick)).astype(float), la.tris, sf.weld(la.verts), 1)
            exact = np.where(small, 1.0, exact)
            pull = np.where(small[:, None], 0.0, sf.pull_borders(la, self.thick) - la.verts)
            q, inward, dd, uv, t = sf.tessellate(la, 0.5, np.column_stack([la.arm, thin, np.where(small, thin, sunk), exact, small, pull, s]), alpha)
            self.skins.append(Skin(la, q, None, None, dd[:, :2], uv, t, inward=inward, depths=dd[:, 2:], rim=rim))
        self.say(f"{len(self.skins)} pieces rounded, {sum(len(s.tris) for s in self.skins)} triangles")
        self.blocks = self.filling()
        self.give_walls()

    def give_walls(self):
        """Cloth that rests on the solid inside keeps its crisp shape; only what hangs free gets the full wall."""
        for sk in self.skins:
            if sk.depths is None:
                continue
            thin, sunk, exact, small, side = sk.depths[:, 0:1], sk.depths[:, 1:2], sk.depths[:, 2], sk.depths[:, 3], sk.depths[:, 7]
            back = np.zeros(len(sk.shape))
            if sk.layer.kind != "hair":
                for solid, lo, cell in self.cells:
                    i = np.floor((sk.shape - lo) / cell).astype(int)
                    ok = ((i >= 0) & (i < solid.shape)).all(1)
                    back[ok] = np.maximum(back[ok], solid[tuple(i[ok].T)])
                back = sf.soften(back, sk.tris, sf.weld(sk.shape), 6)
            exact = np.maximum(exact, back)
            if sk.layer.kind == "cloth":
                self.set.log(f"  {sk.layer.name}: {100 * back.mean():.0f}% rests on something")
            q = sk.shape + sk.depths[:, 4:7] * (1 - back[:, None])
            # crisp version for the massive parts; towards its end it dives into the thick wall, so no edge shows
            k = np.clip((exact[:, None] - 0.5) * 2, 0, 1)
            k = k * k * (3 - 2 * k)
            sk.fine = q + sk.inward * (thin * k + np.where(np.abs(sunk) > np.abs(thin), sunk, thin) * (1 - k))
            sk.thick = q + sk.inward * sunk
            sk.keep_fine = exact[sk.tris].min(1) > 0.5
            sk.keep_thick = (small[sk.tris].min(1) < 0.5) & (back[sk.tris].min(1) < 0.8)
            if sk.rim:
                sk.keep_fine, sk.keep_thick = np.zeros(len(sk.tris), bool), np.ones(len(sk.tris), bool)

    def side_of(self, verts):
        """Sideways position on the head, from -1 to 1."""
        x = verts[:, 0] if not self.face.ok else self.face.project(verts)[:, 0]
        return (x - (x.max() + x.min()) / 2) / max(np.ptp(x) / 2, 1e-6)

    def small_parts(self, la, size=5.0):
        """Buttons and other small details that rest on something bigger: they need no wall of their own."""
        idx = sf.weld(la.verts)
        root = islands(idx.max() + 1, idx[la.tris])[idx]
        ids, inv = np.unique(root, return_inverse=True)
        lo, hi = np.full((len(ids), 3), np.inf), np.full((len(ids), 3), -np.inf)
        np.minimum.at(lo, inv, la.verts)
        np.maximum.at(hi, inv, la.verts)
        small = (np.linalg.norm(hi - lo, axis=1) < size)
        if la.kind == "hair" or not small.any():
            return np.zeros(len(la.verts), bool)
        others = [(o.verts, o.tris) for o in self.layers if o is not la and o.kind not in ch.DECALS]
        big = ~small[inv[la.tris[:, 0]]]
        if big.any():
            others.append((la.verts, la.tris[big]))
        vs, ts, n = [], [], 0
        for v, t in others:
            vs.append(v)
            ts.append(t + n)
            n += len(v)
        bvh = sf.tree(np.concatenate(vs), np.concatenate(ts))
        for k in np.flatnonzero(small):
            pts = la.verts[inv == k]
            near = min((bvh.find_nearest(p, 0.6)[3] or 9.0) for p in pts[:: max(1, len(pts) // 60)].tolist())
            small[k] = near < 0.5
        return small[inv]

    def filling(self):
        """Solid inside of the garments and of the hair, kept just under the visible surface."""
        self.cells = []
        if not self.set.solid_skirt:
            return []
        groups = {"torso": [], "left arm": [], "right arm": []}
        lean = {g: [] for g in groups}
        bed = np.concatenate([sk.shape for sk in self.skins if sk.layer.kind in ch.SKIN] or [np.zeros((0, 3))])
        for sk in self.skins:
            if sk.layer.kind in ("tooth", "tongue") + ch.EYES:
                continue
            c = sk.shape[sk.tris]
            pts = np.concatenate([c.reshape(-1, 3), c.mean(1), (c + np.roll(c, 1, 1)).reshape(-1, 3) / 2])
            nrm = np.cross(c[:, 1] - c[:, 0], c[:, 2] - c[:, 0])
            mine = np.zeros((len(sk.tris), 2)) if sk.layer.arm.max() <= 0.5 else sk.arm[sk.tris].mean(1)
            rep = np.concatenate([np.repeat(mine, 3, 0), mine, np.repeat(mine, 3, 0)])
            if sk.layer.kind in ("cloth", "underwear"):
                side = sk.depths[:, 7]
                aim = sk.inward * np.where(side < 0, -1.0, 1.0)[:, None]
                own = np.zeros((len(sk.shape), 2)) if sk.layer.arm.max() <= 0.5 else sk.arm
                for g, pick in (("torso", own.max(1) <= 0.55), ("left arm", own[:, 0] > 0.45), ("right arm", own[:, 1] > 0.45)):
                    pick = pick & (np.abs(side) > 0.3)
                    lean[g].append((sk.shape[pick], aim[pick]))
            for k, g in enumerate(("left arm", "right arm")):
                if (mine[:, k] > 0.45).any():
                    groups[g].append((pts[rep[:, k] > 0.45], c[mine[:, k] > 0.45], nrm[mine[:, k] > 0.45]))
            groups["torso"].append((pts[rep.max(1) <= 0.55], c[mine.max(1) <= 0.55], nrm[mine.max(1) <= 0.55]))
        out = []
        for name, data in groups.items():
            pts = np.concatenate([d[0] for d in data]) if data else np.zeros((0, 3))
            if len(pts) < 100:
                continue
            axis = 2
            if name != "torso":
                spread = np.ptp(pts, axis=0)
                axis = 2 if spread[2] > 0.6 * spread.max() else int(np.argmax(spread))
            skirt = [sk.shape[sk.tris].mean(1) for sk in self.skins if sk.layer.kind == "skirt"] if name == "torso" else []
            solid, air, lo, cell = fill_inside(pts, self.set.recess if name == "torso" else 1.0, axis, skirt=np.concatenate(skirt) if skirt else None,
                                               lean=[np.concatenate(x) for x in zip(*lean[name])] if lean[name] else None, bed=bed)
            if name == "torso" and self.face.ok:
                # locks of hair across the face close a ring with it: keep the eyes and the mouth free
                at = np.argwhere(solid)
                clear = self.face.in_front((at + 0.5) * cell + lo)
                solid[tuple(at[clear].T)] = False
            if not solid.any():
                continue
            self.cells.append((grow(solid, 3), lo, cell))
            v, t = blocks_mesh(solid, lo, cell)
            tri, nrm = np.concatenate([d[1] for d in data]), np.concatenate([d[2] for d in data])
            out.append((self.under(v, tri, nrm, air, lo, cell), t))
        self.say(f"filling: {len(out)} blocks")
        return out

    def under(self, v, tri, nrm, air, lo, cell, margin=0.25):
        """Moves the points of the filling that reach the visible surface to `margin` mm below it."""
        nrm = nrm / np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
        c = tri.mean(1)
        shown = np.zeros(len(c), bool)
        for k in (0.8, 1.6):
            i = np.clip(np.floor((c + nrm * k * cell - lo) / cell).astype(int), 0, np.array(air.shape) - 1)
            shown |= air[i[:, 0], i[:, 1], i[:, 2]]
        tri = tri[shown]
        if not len(tri):
            return v
        bvh = sf.tree(tri.reshape(-1, 3), np.arange(len(tri) * 3).reshape(-1, 3))
        out = v.copy()
        for i, p in enumerate(v.tolist()):
            q, n, _, d = bvh.find_nearest(p, 1.2)
            if q is None:
                continue
            side = (p[0] - q[0]) * n[0] + (p[1] - q[1]) * n[1] + (p[2] - q[2]) * n[2]
            depth = d if side > 0 else -d
            if depth > -margin:
                out[i] = (q[0] - n[0] * margin, q[1] - n[1] * margin, q[2] - n[2] * margin)
        return out

    def solid(self):
        """Union of everything. Returns one closed mesh without inner cavities."""
        s = self.set
        g = Graph()
        parts = []
        for r, pick in ((self.fine, lambda k: (k.fine, k.tris if k.keep_fine is None else k.tris[k.keep_fine])),
                        (self.thick, lambda k: (k.thick, k.tris[k.keep_thick] if k.thick is not None and not k.rim else None)),
                        (self.rim, lambda k: (k.thick, k.tris if k.rim else None))):
            vs, ts, n = [], [], 0
            for sk in self.skins:
                v, t = pick(sk)
                if t is None or not len(t):
                    continue
                vs.append(v)
                ts.append(t + n)
                n += len(v)
            if not vs:
                continue
            grid = g.sdf(np.concatenate(vs), np.concatenate(ts), s.voxel, band=int(np.ceil(r / s.voxel)) + 3)
            parts.append(g.sdf_of(g.to_mesh(grid, r), s.voxel))
        for v, t in self.blocks:
            parts.append(g.smooth(g.sdf(v, t, s.voxel, band=5), 1, 3))
        lips = self.face.lip_plug() if self.face.ok else None
        if lips:
            parts.append(g.sdf(*lips, s.voxel))
        if s.base:
            parts.append(g.sdf(*self.base_mesh(), s.voxel))
        v, t = g.run(g.to_mesh(g.fillet(g.close(g.union(*parts), s.crack), s.fillet)))
        self.say(f"solid: {len(t)} triangles")
        v, t = self.clean(v, t)
        v = polish(v, t, self.set.polish)
        self.say("surface polished")
        v, t = decimate(v, t, s.triangles)
        self.say(f"simplified to {len(t)} triangles")
        v, t = carve(v, t, self.face)
        self.say(f"eyes and mouth in relief: {len(t)} triangles")
        return v, t

    def base_mesh(self, sink=0.5, sides=128):
        """Round stand under the feet and the centre of gravity. The soles go `sink` mm into it so that they fuse."""
        s = self.set
        low = np.concatenate([sk.shape[sk.shape[:, 2] < 4.0] for sk in self.skins])
        c = (low[:, :2].min(0) + low[:, :2].max(0)) / 2
        reach = np.linalg.norm(low[:, :2] - c, axis=1).max() + 4.0
        r = max(reach, 0.17 * s.height)
        # it also has to reach under the centre of gravity, or a seated or leaning figure falls over
        area, middle = zip(*((np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1), p.mean(1)) for p in (sk.shape[sk.tris] for sk in self.skins)))
        area = np.concatenate(area)
        weight = area @ np.concatenate(middle)[:, :2] / area.sum()
        safe, far = 0.1 * s.height, np.linalg.norm(weight - c)
        if far + safe > r:
            wide = (far + reach + safe) / 2
            if wide > safe and far > 1e-6:
                c, r = c + (weight - c) * (wide - reach) / far, max(wide, 0.17 * s.height)
        a = np.arange(sides) * 2 * np.pi / sides
        ring = np.stack([np.cos(a), np.sin(a)], 1)
        z0, z1 = sink - s.base_height, sink
        rows = ((r - 0.5, z0), (r, z0 + 0.5), (r, z1 - 0.6), (r - 0.6, z1))
        v = np.concatenate([np.column_stack([ring * q + c, np.full(sides, z)]) for q, z in rows] + [[[*c, z0], [*c, z1]]])
        i = np.arange(sides)
        j = (i + 1) % sides
        t = []
        for k in range(len(rows) - 1):
            a, b = k * sides, (k + 1) * sides
            t += [np.stack([a + i, a + j, b + j], 1), np.stack([a + i, b + j, b + i], 1)]
        n = len(rows) * sides
        t += [np.stack([np.full(sides, n), j, i], 1), np.stack([np.full(sides, n + 1), n - sides + i, n - sides + j], 1)]
        self.base_disc = (c, r, z0, z1)
        return v, np.concatenate(t).astype(np.int32)

    def clean(self, v, t, smallest=6.0):
        """Drops inner cavities and crumbs, and ties floating parts (accessories) to the figure."""
        comp = islands(len(v), t)[t[:, 0]]
        ids, idx = np.unique(comp, return_inverse=True)
        vol = np.bincount(idx, signed_volume(v, t))
        self.cavities = int((vol < -1).sum())
        main = int(vol.argmax())
        loose = [i for i in np.flatnonzero(vol > smallest) if i != main]
        v0, t0 = keep_faces(v, t, idx == main)
        self.tied = 0
        if not loose:
            self.say(f"one piece, {self.cavities} inner cavities closed")
            return v0, t0
        bvh = sf.tree(v0, t0)
        g = Graph()
        vox = self.set.voxel
        parts = [g.sdf(v0, t0, vox)]
        for i in loose:
            a, b = keep_faces(v, t, idx == i)
            step = max(1, len(a) // 4000)
            near = [(bvh.find_nearest(p), p) for p in a[::step].tolist()]
            near = min(((h[3], tuple(h[0]), p) for h, p in near if h[0] is not None), default=None)
            if near is None:
                continue
            gap, q, p = near
            if gap > 0.15 * self.set.height:
                self.say(f"a part {gap:.0f} mm away from the figure was left out")
                continue
            parts += [g.sdf(a, b, vox), g.sdf(*capsule(np.array(p), np.array(q), 0.8), vox)]
            self.tied += 1
        v, t = g.run(g.to_mesh(g.union(*parts)))
        comp = islands(len(v), t)[t[:, 0]]
        ids, idx = np.unique(comp, return_inverse=True)
        vol = np.bincount(idx, signed_volume(v, t))
        self.say(f"{self.tied} floating parts tied to the figure")
        return keep_faces(v, t, idx == vol.argmax())


def capsule(a, b, r, sides=16, extra=0.6):
    """Small rod from a to b that goes a little into both ends."""
    d = b - a
    n = np.linalg.norm(d)
    d = d / n if n > 1e-6 else np.array([0, 0, 1.0])
    a, b = a - d * extra, b + d * extra
    x = np.cross(d, [1, 0, 0] if abs(d[0]) < 0.8 else [0, 1, 0])
    x /= np.linalg.norm(x)
    y = np.cross(d, x)
    k = np.arange(sides) * 2 * np.pi / sides
    ring = np.cos(k)[:, None] * x + np.sin(k)[:, None] * y
    v = np.concatenate([a + ring * r, b + ring * r, [a - d * r * 0.6, b + d * r * 0.6]])
    i = np.arange(sides)
    j = (i + 1) % sides
    t = np.concatenate([np.stack([i, j, sides + j], 1), np.stack([i, sides + j, sides + i], 1),
                        np.stack([np.full(sides, 2 * sides), j, i], 1), np.stack([np.full(sides, 2 * sides + 1), sides + i, sides + j], 1)])
    return v, t.astype(np.int32)
