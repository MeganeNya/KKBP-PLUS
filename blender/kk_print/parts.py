"""Splits the finished solid into closed pieces: skin, eyes, hair, every garment and the base.

Every piece is what lies nearest to its own visible surface, so the pieces fill the figure exactly: no gaps, no overlaps.
"""
import re
from dataclasses import dataclass

import numpy as np

from . import character as ch
from . import surface as sf
from .volume import Graph

NAMES = {"underwear": "Underwear", "skirt": "Skirt", "socks": "Socks", "shoes": "Shoes", "gloves": "Gloves", "hair": "Hair"}


@dataclass
class Patch:
    """A stretch of visible surface that will become one piece."""
    name: str
    verts: np.ndarray
    tris: np.ndarray
    detail: bool = False                # the eyes: shallow and cut with a fine grid
    area: float = 0.0


def area_of(v, t):
    return np.linalg.norm(np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]]), axis=1).sum() / 2


# ---------------------------------------------------------------- what is visible
def visible_only(v, t, solid, depth=0.35):
    """Drops the triangles that ended up inside of the figure: too deep, or looking away from the surface above them."""
    p = v[t]
    n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    keep = np.zeros(len(t), bool)
    for i, (c, m) in enumerate(zip(p.mean(1).tolist(), n.tolist())):
        hit = solid.find_nearest(c, depth)
        keep[i] = hit[0] is not None and hit[1][0] * m[0] + hit[1][1] * m[1] + hit[1][2] * m[2] > 0.1
    return t[keep]


def compact(v, t):
    used, idx = np.unique(t, return_inverse=True)
    return v[used], idx.reshape(-1, 3).astype(np.int32)


def face_patches(face, step=2):
    """The front of the face in two pieces, skin and eyes (with lashes and brows), taken from the picture of the face."""
    f = face
    eyes = f.brow | f.lash | f.low | f.iris | f.white
    z = np.where(np.isfinite(f.base), f.base, np.nan) + f.height
    H, W = (np.array(f.shape) - 1) // step
    r, c = np.mgrid[0:H, 0:W] * step
    drawn = eyes[r + step // 2, c + step // 2]
    ok = np.isfinite(z[r, c] + z[r + step, c] + z[r, c + step] + z[r + step, c + step])
    rows, cols = np.mgrid[0:H + 1, 0:W + 1] * step
    pts = np.stack([(cols + 0.5) * f.px + f.lo[0], (rows + 0.5) * f.px + f.lo[1], np.nan_to_num(z[rows, cols], nan=0)], -1).reshape(-1, 3)
    pts = pts @ f.axes + f.origin
    a = (np.arange(H)[:, None] * (W + 1) + np.arange(W))
    quads = np.stack([a, a + 1, a + W + 2, a + W + 1], -1)
    for name, sel in (("Skin", ok & ~drawn), ("Eyes", ok & drawn)):
        if sel.any():
            q = quads[sel]
            yield name, *compact(pts, np.concatenate([q[:, [0, 1, 2]], q[:, [0, 2, 3]]]))


def in_face_window(face, v, t):
    """Triangles of the head that the picture of the face already covers."""
    r, c, w = face.pixel(v[t].mean(1))
    H, W = face.shape
    i, j = np.clip(r.astype(int), 0, H - 1), np.clip(c.astype(int), 0, W - 1)
    return (r > 2) & (c > 2) & (r < H - 3) & (c < W - 3) & (w > face.base[i, j] - 0.6)


def patches(figure, v, t, least=60.0):
    """All visible stretches of surface, one per piece. Badges and buttons under `least` mm2 stay on their garment."""
    solid = sf.tree(v, t)
    found = {}

    def add(name, q, tri, detail=False):
        if not len(tri):
            return
        q, tri = compact(q, tri)
        old = found.get(name)
        if old:
            q, tri = join([(old.verts, old.tris), (q, tri)])
        found[name] = Patch(name, q, tri, detail, area_of(q, tri))

    face = figure.face
    if face.ok:
        for name, q, tri in face_patches(face):
            add(name, q, visible_only(q, tri, solid), name == "Eyes")
    used = set()
    for sk in figure.skins:
        la = sk.layer
        if la.kind in ch.EYES + ("tooth", "tongue") and face.ok:
            continue
        shape, tri = sk.shape, visible_only(sk.shape, sk.tris, solid)
        if la.kind == "face" and face.ok:
            tri = tri[~in_face_window(face, shape, tri)]
        if sk.thick is not None:                                            # the back of a sheet belongs to it as well
            inner = 2 * sk.thick - sk.shape
            tri = np.concatenate([tri, visible_only(inner, sk.tris[:, ::-1], solid) + len(shape)])
            shape = np.concatenate([shape, inner])
        if la.kind in ch.SKIN + ch.EYES + ("tooth", "tongue"):
            name = "Skin"
        else:
            name = NAMES.get(la.kind) or pretty(la.name)
            stem, k = name, 2
            while la.kind not in ("hair", "underwear") and name in used:
                name, k = f"{stem} {k}", k + 1
            used.add(name)
        add(name, shape, tri)
    if figure.set.base:
        add("Base", *figure.base_mesh())
    small = [p for p in found.values() if p.area < least and not p.detail and p.name != "Base"]
    big = [p for p in found.values() if p.area >= least and not p.detail and p.name != "Base"]
    trees = [sf.tree(p.verts, p.tris) for p in big] if small and big else []
    for p in small if big else ():
        c = p.verts[:: max(1, len(p.verts) // 60)].tolist()
        host = big[int(np.argmin([np.median([tr.find_nearest(q)[3] for q in c]) for tr in trees]))]
        host.verts, host.tris = join([(host.verts, host.tris), (p.verts, p.tris)])
        host.area += p.area
        del found[p.name]
    return list(found.values())


def pretty(name):
    """cf_m_top_jacket06 8070 -> Jacket"""
    s = re.sub(r"^(cf|cm|ct|p|o)_(m_)?", "", name)
    s = re.sub(r"\s\d+$|\.\d+$", "", s)
    s = re.sub(r"^(top|bot|acs|ac)_", "", s)
    s = re.sub(r"[_\d]+", " ", s).strip()
    return (s[:1].upper() + s[1:]) or "Garment"


# ---------------------------------------------------------------- cutting
def near_box(p, lo, hi):
    c = p.verts[p.tris]
    return p.tris[((c.max(1) > lo) & (c.min(1) < hi)).all(1)]


def math(g, op, a, b):
    return g.node("ShaderNodeMath", {0: a, 1: b}, operation=op).outputs[0]


def join(patches_):
    vs, ts, n = [], [], 0
    for v, t in patches_:
        vs.append(v)
        ts.append(t + n)
        n += len(v)
    return np.concatenate(vs), np.concatenate(ts)


def halves(group):
    """Two groups of pieces with a similar amount of surface."""
    a, b, wa, wb = [], [], 0.0, 0.0
    for i, p in sorted(group, key=lambda x: -x[1].area):
        if wa <= wb:
            a.append((i, p))
            wa += p.area
        else:
            b.append((i, p))
            wb += p.area
    return (a, b) if wa <= wb else (b, a)


class Splitter:
    """Cuts a solid in two again and again, until every group of patches has become a single piece."""

    def __init__(self, g, voxel, fine, depth):
        self.g, self.voxel, self.fine, self.depth = g, voxel, fine, depth
        self.out = []

    def room(self, solid, voxel):
        """Voxels of a solid plus a small margin, so that the cutter sticks out of it."""
        g = self.g
        n = g.node("GeometryNodeMeshToDensityGrid", {"Mesh": solid, "Density": 1.0, "Voxel Size": voxel, "Gradient Width": voxel})
        n = g.node("GeometryNodeGridDilateAndErode", {"Grid": n.outputs[0], "Steps": 3}, data_type="FLOAT")
        return g.node("GeometryNodeGridVoxelize", {"Grid": n.outputs[0]}, data_type="FLOAT").outputs[0], "FLOAT"

    def box(self, lo, hi, voxel):
        res = np.maximum(np.ceil((hi - lo) / voxel).astype(int), 2)
        n = self.g.node("GeometryNodeCubeGridTopology", {"Bounds Min": tuple(lo.tolist()), "Bounds Max": tuple((lo + res * voxel).tolist()),
                                                          "Resolution X": int(res[0]), "Resolution Y": int(res[1]), "Resolution Z": int(res[2])})
        return n.outputs[0], "BOOLEAN"

    def region(self, mine, others, room, voxel, depth=None):
        """Closed mesh around the points that are nearer to `mine` than to `others`."""
        g = self.g
        near = g.node("GeometryNodeProximity", {0: g.geometry(*mine)}, target_element="FACES").outputs["Distance"]
        far = g.node("GeometryNodeProximity", {0: g.geometry(*others)}, target_element="FACES").outputs["Distance"]
        value = math(g, "SUBTRACT", far, near)
        if depth:
            value = math(g, "MINIMUM", value, math(g, "SUBTRACT", depth, near))
        grid, kind = room
        f = g.node("GeometryNodeFieldToGrid", data_type=kind)
        f.grid_items.new("FLOAT", "phi")
        g.tree.links.new(grid, f.inputs["Topology"])
        g.tree.links.new(value, f.inputs["phi"])
        grid = g.node("GeometryNodeSetGridBackground", {"Grid": f.outputs["phi"], "Background": -float(voxel), "Update Inactive": True}, data_type="FLOAT")
        return g.to_mesh(grid.outputs[0])

    def cut(self, solid, region):
        g = self.g
        a = g.node("GeometryNodeMeshBoolean", operation="INTERSECT", solver="MANIFOLD")
        b = g.node("GeometryNodeMeshBoolean", operation="DIFFERENCE", solver="MANIFOLD")
        for x in (solid, region):
            g.tree.links.new(x, a.inputs["Mesh 2"])
        g.tree.links.new(solid, b.inputs["Mesh 1"])
        g.tree.links.new(region, b.inputs["Mesh 2"])
        return a.outputs[0], b.outputs[0]

    def divide(self, solid, group, voxel):
        if len(group) == 1:
            i = group[0][0]
            self.out.append(self.g.node("GeometryNodeStoreNamedAttribute", {"Geometry": solid, "Name": "piece", "Value": i},
                                        data_type="INT", domain="POINT").outputs[0])
            return
        a, b = halves(group)
        flat = lambda k: join([(p.verts, p.tris) for _, p in k])
        inside, outside = self.cut(solid, self.region(flat(a), flat(b), self.room(solid, voxel), voxel))
        self.divide(inside, a, voxel)
        self.divide(outside, b, voxel)

    def start(self, solid, pieces):
        details = [(i, p) for i, p in enumerate(pieces) if p.detail]
        big = [(i, p) for i, p in enumerate(pieces) if not p.detail]
        if details:
            mine = join([(p.verts, p.tris) for _, p in details])
            pad = self.depth + 3 * self.fine
            lo, hi = mine[0].min(0) - pad, mine[0].max(0) + pad
            others = [compact(p.verts, near_box(p, lo - self.depth, hi + self.depth)) for _, p in big]
            region = self.region(mine, join([o for o in others if len(o[1])]), self.box(lo, hi, self.fine), self.fine, self.depth)
            inside, solid = self.cut(solid, region)
            self.divide(inside, details, self.fine)
        self.divide(solid, big, self.voxel)
        j = self.g.node("GeometryNodeJoinGeometry")
        for o in self.out:
            self.g.tree.links.new(o, j.inputs[0])
        return j.outputs[0]


def split(v, t, pieces, voxel=0.4, fine=0.1, depth=1.4):
    """Cuts the solid into one closed mesh per piece. Returns a list of (patch, verts, tris)."""
    g = Graph()
    v, t, data = g.run(Splitter(g, voxel, fine, depth).start(g.geometry(v, t), pieces), ("piece",))
    own = data["piece"][t[:, 0]]
    return share_crumbs([(p, *compact(v, t[own == i])) for i, p in enumerate(pieces) if (own == i).any()])


# ---------------------------------------------------------------- repairs
def untangle(v, t, nudge=0.003):
    """Separates the places where a piece touches itself along an edge (4 triangles on it), which slicers report as errors."""
    v, t = np.asarray(v, float), np.asarray(t, np.int64)
    for _ in range(12):
        n = len(v)
        a = np.concatenate([t[:, 0], t[:, 1], t[:, 2]])
        b = np.concatenate([t[:, 1], t[:, 2], t[:, 0]])
        key = np.minimum(a, b) * n + np.maximum(a, b)
        u, inv, count = np.unique(key, return_inverse=True, return_counts=True)
        bad = np.flatnonzero(count > 2)
        if not len(bad):
            break
        where = np.flatnonzero(count[inv] > 2)
        faces = {}
        for h in where.tolist():
            faces.setdefault(int(inv[h]), []).append(h)
        busy, drop, new_t, new_v = set(), [], [], []
        m = len(t)
        for e in bad.tolist():
            hs = faces[e]
            tri = [h % m for h in hs]
            if any(f in busy for f in tri):
                continue
            busy.update(tri)
            x, y = int(u[e] // n), int(u[e] % n)
            d = v[y] - v[x]
            d = d / max(np.linalg.norm(d), 1e-12)
            p = np.cross(d, [1, 0, 0] if abs(d[0]) < 0.8 else [0, 1, 0])
            p /= np.linalg.norm(p)
            q = np.cross(d, p)
            info = []
            for h, f in zip(hs, tri):
                k = h // m
                w = int(t[f, (k + 2) % 3])
                r = v[w] - v[x]
                info.append((np.arctan2(r @ q, r @ p), int(t[f, k]) == x, f, w))
            back = [i for i in info if not i[1]]
            for ang, _, f, w in [i for i in info if i[1]]:
                if not back:
                    break
                mate = min(back, key=lambda i: (ang - i[0]) % (2 * np.pi))
                back.remove(mate)
                _, _, g, z = mate
                drop += [f, g]
                if z == w:                                                  # two triangles back to back cancel out
                    continue
                wedge = (v[w] - v[x]) / max(np.linalg.norm(v[w] - v[x]), 1e-12) + (v[z] - v[x]) / max(np.linalg.norm(v[z] - v[x]), 1e-12)
                wedge -= d * (wedge @ d)
                size = np.linalg.norm(wedge)
                if ((ang - mate[0]) % (2 * np.pi)) > np.pi:
                    wedge = -wedge                                          # the solid fills the wide side
                mid = len(v) + len(new_v)
                new_v.append((v[x] + v[y]) / 2 + (wedge / size * nudge if size > 1e-9 else 0))
                new_t += [(x, mid, w), (mid, y, w), (y, mid, z), (mid, x, z)]
        keep = np.ones(m, bool)
        keep[drop] = False
        t = np.concatenate([t[keep], np.array(new_t, np.int64).reshape(-1, 3)])
        v = np.concatenate([v, np.array(new_v).reshape(-1, 3)])
    return v, t.astype(np.int32)


def share_crumbs(result, dust=0.02, crumb=1.5):
    """Loose bits that the cut leaves behind go to the piece they touch, and dust disappears."""
    from .figure import islands, signed_volume
    kept, loose = [], []
    for i, (p, v, t) in enumerate(result):
        comp = islands(len(v), t)[t[:, 0]]
        _, own = np.unique(comp, return_inverse=True)
        vol = np.bincount(own, signed_volume(v, t))
        limit = dust if p.detail else min(crumb, 0.2 * vol.max())            # a lower lash is small on purpose
        big = vol >= limit
        big[vol.argmax()] = True
        for k in np.flatnonzero(~big & (vol > dust)):
            loose.append((i, *compact(v, t[own == k])))
        kept.append([p, [compact(v, t[big[own]])]])
    trees = [sf.tree(*k[1][0]) for k in kept] if loose else []
    for i, v, t in loose:
        c = v[t].mean(1)
        c = c[:: max(1, len(c) // 40)]
        score = [np.median([tr.find_nearest(q)[3] for q in c.tolist()]) if j != i else 1e9 for j, tr in enumerate(trees)]
        kept[int(np.argmin(score))][1].append((v, t))
    return [(p, *untangle(*join(m))) for p, m in kept]
