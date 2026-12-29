"""Surface preparation: hide the body under the clothes, round the facets, and find where walls are too thin."""
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from .character import pixels, sample, weld_normals
from .picture import blur


def tree(verts, tris):
    return BVHTree.FromPolygons(verts.tolist(), tris.tolist(), all_triangles=True)


def merged(layers):
    vs, ts, n = [], [], 0
    for la in layers:
        vs.append(la.verts)
        ts.append(la.tris + n)
        n += len(la.verts)
    if not vs:
        return np.zeros((0, 3)), np.zeros((0, 3), np.int32)
    return np.concatenate(vs), np.concatenate(ts)


def neighbours(tris, n):
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    e = np.unique(np.sort(e, 1), axis=0)
    return np.concatenate([e[:, 0], e[:, 1]]), np.concatenate([e[:, 1], e[:, 0]])


def masked(la):
    """Vertices that the game does not draw because clothes cover them (shader rule: visible = min(R, G))."""
    if la.mask is None:
        return np.zeros(len(la.verts), bool)
    c = sample(pixels(la.mask, 512), la.uv)
    hidden = np.minimum(c[..., 0], c[..., 1]) < 0.5
    votes = np.zeros((len(la.verts), 2))
    np.add.at(votes, la.tris.ravel(), np.stack([hidden.ravel(), np.ones(hidden.size)], 1))
    return votes[:, 0] > 0.5 * votes[:, 1]


def cover(la, bvh, margin, outside, inside, may=None, points=None):
    """For every point of a layer: how far it has to sink to lie `margin` mm below the clothes, and whether they cover it.

    may(point, triangle): whether that triangle of the clothes can cover that point at all."""
    verts, normals = points or (la.verts, la.normals)
    need, covered = np.zeros(len(verts)), np.zeros(len(verts), bool)
    for i, (p, n) in enumerate(zip(verts.tolist(), normals.tolist())):
        p, n = Vector(p), Vector(n)
        hit = bvh.ray_cast(p, n, inside)                      # cloth above, seen from its inner side
        if hit[0] is not None and hit[1].dot(n) > 0.15 and (may is None or may(i, hit[2])):
            need[i], covered[i] = margin - hit[3], True
        hit = bvh.ray_cast(p + n * 1e-3, -n, outside)         # cloth below: the skin has come through it
        if hit[0] is not None and hit[1].dot(n) > 0.35 and (may is None or may(i, hit[2])):
            need[i], covered[i] = max(need[i], hit[3] + margin), True
    return need, covered


def can_cover(la, clothes, margin, outside, inside):
    """Tells real covering from limbs that touch because of the pose (a thigh on the sock of the calf, a hand on the skirt).

    A garment that fits the body covers what it already covered in the rest pose. A skirt moves over the legs, so it
    may cover anything but the arms."""
    if la.bind is None:
        return None
    fitted = [c for c in clothes if c.kind != "skirt" and c.bind is not None]
    worn = np.zeros(len(la.verts), bool)
    if fitted:
        n = np.cumsum([0] + [len(c.verts) for c in fitted])
        bvh = tree(np.concatenate([c.bind for c in fitted]), np.concatenate([c.tris + k for c, k in zip(fitted, n)]))
        worn = cover(la, bvh, margin, outside + 0.5, inside + 1.0, points=(la.bind, weld_normals(la.bind, la.tris)))[1]
    free = np.concatenate([np.full(len(c.tris), c.kind == "skirt" or c.bind is None) for c in clothes])
    leg = la.arm.max(1) < 0.5
    return lambda i, tri: worn[i] or (free[tri] and leg[i])


def settle(flag, tris, idx, steps=4):
    """Points surrounded by covered ones are covered too, whatever way they look."""
    n = idx.max() + 1
    a, b = neighbours(idx[tris], n)
    count = np.maximum(np.bincount(a, minlength=n), 1)
    f = np.zeros(n, bool)
    f[idx] = flag
    for _ in range(steps):
        f |= np.bincount(a, f[b], minlength=n) / count >= 0.5
    return f[idx]


def pieces(tris, idx):
    """Connected piece of every vertex."""
    root = np.arange(idx.max() + 1)
    w = idx[tris]
    while True:
        low = root[w].min(1)
        new = root.copy()
        for k in range(3):
            np.minimum.at(new, w[:, k], low)
        new = new[new]
        if (new == root).all():
            return root[idx]
        root = new


def whole_pieces(flag, verts, tris, idx, size=8.0):
    """Buttons and other small pieces go as a whole: covered when most of it is."""
    root = pieces(tris, idx)
    ids, inv = np.unique(root, return_inverse=True)
    share = np.bincount(inv, flag) / np.bincount(inv)
    lo, hi = np.full((len(ids), 3), np.inf), np.full((len(ids), 3), -np.inf)
    np.minimum.at(lo, inv, verts)
    np.maximum.at(hi, inv, verts)
    small = np.linalg.norm(hi - lo, axis=1) < size
    return np.where(small[inv], share[inv] > 0.4, flag)


def drop_faces(la, gone):
    """Takes some triangles out of a layer."""
    la.tris, la.uv, la.corner_normals = la.tris[~gone], la.uv[~gone], la.corner_normals[~gone]


def fair(la, free, steps=14):
    """Irons out the free points of a skin: the relief of a body has no place under a dress."""
    idx = weld(la.verts)
    n = idx.max() + 1
    a, b = neighbours(idx[la.tris], n)
    count = np.maximum(np.bincount(a, minlength=n), 1)[:, None]
    p, move = np.zeros((n, 3)), np.zeros(n, bool)
    p[idx] = la.verts
    move[idx] = free
    for _ in range(steps):
        m = np.stack([np.bincount(a, p[b, k], minlength=n) for k in range(3)], 1) / count
        p[move] = m[move]
    la.verts = p[idx]
    la.refresh()


def tuck_under(skin, clothes, margin=0.4, outside=2.5, inside=6.0, sink=1.2, trust_mask=True):
    """Keeps what the clothes cover from showing through them.

    The game hides it with a transparency mask; in a solid it would come out. Hidden underwear and hidden parts of a
    shirt are taken out, the hidden skin is ironed and sunk until it lies `margin` mm below the clothes.
    outside: how far the skin may already stick out; inside: how far above the skin the cloth may be;
    sink: extra depth for the points that the game itself marks as hidden; without trust_mask they also need to have
    cloth above.
    """
    for la in skin:
        others = [c for c in clothes if c is not la]
        cv, ct = merged(others)
        if not len(ct):
            continue
        bvh = tree(cv, ct)
        idx = weld(la.verts)
        dark = masked(la)
        may = can_cover(la, others, margin, outside, inside)
        _, covered = cover(la, bvh, margin, outside, inside, may)
        shirt = la.kind not in ("body", "face", "underwear")      # the game says which part of a shirt is hidden
        covered = settle(covered | dark if trust_mask else covered, la.tris, idx) & (dark | (not shirt))
        if la.kind not in ("body", "face"):
            hidden = whole_pieces(covered if la.kind == "underwear" else covered & dark, la.verts, la.tris, idx)
            gone = hidden[la.tris].all(1)
            drop_faces(la, gone)
            if not len(la.tris) or (la.kind == "underwear" and gone.mean() > 0.85):      # only crumbs are left
                drop_faces(la, np.ones(len(la.tris), bool))
                continue
        elif la.kind == "body":
            fair(la, covered)
        push, again = cover(la, bvh, margin, outside, inside, may)
        covered |= again & (dark | (not shirt))
        push = np.where(covered, push, 0.0)
        push = np.maximum(np.maximum(push, 0), np.where(dark & covered, sink, 0.0))
        # spread to the ring around, so that no edge between two sunk points comes out
        a, b = neighbours(la.tris, len(push))
        for _ in range(2):
            m = push.copy()
            np.maximum.at(m, a, push[b] * 0.8)
            push = np.where(covered, m, push)
        la.verts = la.verts - la.normals * push[:, None]
        la.refresh()


def lift_patches(la, others, idx, size=16.0, height=0.35, reach=1.6):
    """Badges and pocket flaps drawn right on the cloth: raised to an even relief, or they would half drown in it."""
    root = pieces(la.tris, idx)
    for r in np.unique(root[la.tris[:, 0]]):
        pick = np.flatnonzero(root == r)
        p = la.verts[pick]
        if np.linalg.norm(np.ptp(p, axis=0)) > size:
            continue
        above = [others.ray_cast(Vector(q) + Vector(m) * 0.3, Vector(m), 6.0)[0] is not None for q, m in zip(p.tolist(), la.normals[pick].tolist())]
        if np.mean(above) > 0.3:                                # it lies under other clothes
            continue
        near = [others.find_nearest(Vector(q), reach) for q in p.tolist()]
        if np.mean([h[0] is not None for h in near]) < 0.9:
            continue
        up = np.array([list(h[1]) if h[0] is not None else (0, 0, 0) for h in near], float)
        gap = np.array([(Vector(q) - h[0]).dot(h[1]) if h[0] is not None else height for q, h in zip(p.tolist(), near)])
        if ((la.normals[pick] * up).sum(1) < 0.3).mean() > 0.5 or np.ptp(gap) > 2.0:
            continue
        lift = height - np.percentile(gap, 20)
        if lift > 0:
            la.verts[pick] = p + up * np.maximum(height - gap, 0)[:, None]


def relief(layers, height=0.55, rounds=2):
    """Collars, lapels, knots: a sheet that lies almost touching another one rises to a step the nozzle can print."""
    for _ in range(rounds):
        bvh = tree(*merged(layers))
        for la in layers:
            push = np.zeros(len(la.verts))
            for i, (p, n) in enumerate(zip(la.verts.tolist(), la.normals.tolist())):
                p, n = Vector(p), Vector(n)
                hit = bvh.ray_cast(p - n * 0.02, -n, height)
                if hit[0] is None or hit[1].dot(n) < 0.3:
                    continue
                if bvh.ray_cast(p + n * 0.02, n, 1.0)[0] is None:          # nothing on top: this one is in sight
                    push[i] = height - hit[3] - 0.02
            if push.any():
                push = np.maximum(soften(push, la.tris, weld(la.verts), 2), 0.6 * push)
                la.verts = la.verts + la.normals * push[:, None]
                la.refresh()


def crease_normals(verts, tris, angle=52.0, tol=1e-4):
    """One normal per triangle corner, averaged over the neighbours that bend less than `angle`."""
    _, idx = np.unique(np.round(verts / tol).astype(np.int64), axis=0, return_inverse=True)
    idx = idx.ravel()
    a, b, c = (verts[tris[:, i]] for i in range(3))
    fn = np.cross(b - a, c - a)
    area = np.linalg.norm(fn, axis=1)
    unit = fn / np.maximum(area, 1e-20)[:, None]
    corner = idx[tris].ravel()                   # welded vertex of every corner
    face = np.repeat(np.arange(len(tris)), 3)
    order = np.argsort(corner, kind="stable")
    corner, face = corner[order], face[order]
    fu, w = unit[face], np.sqrt(area[face])
    acc = fu * w[:, None]
    limit = np.cos(np.radians(angle))
    k = 1
    while True:
        same = corner[k:] == corner[:-k]
        if not same.any():
            break
        i = np.flatnonzero(same)
        j = i + k
        ok = (fu[i] * fu[j]).sum(1) > limit
        i, j = i[ok], j[ok]
        np.add.at(acc, i, fu[j] * w[j][:, None])
        np.add.at(acc, j, fu[i] * w[i][:, None])
        k += 1
    acc /= np.maximum(np.linalg.norm(acc, axis=1, keepdims=True), 1e-20)
    out = np.empty_like(acc)
    out[order] = acc
    return out.reshape(-1, 3, 3)


def weld(verts, tol=1e-3):
    """Index of the shared position of every vertex (the game splits vertices along UV seams)."""
    _, idx = np.unique(np.round(verts / tol).astype(np.int64), axis=0, return_inverse=True)
    return idx.ravel()


def soften(values, tris, idx, steps=3):
    """Averages a per-vertex value with its neighbours, across UV seams."""
    n = idx.max() + 1
    a, b = neighbours(idx[tris], n)
    count = np.bincount(a, minlength=n) + 1.0
    v = np.zeros(n)
    v[idx] = values
    for _ in range(steps):
        v = (v + np.bincount(a, v[b], minlength=n)) / count
    return v[idx]


def walls(la, skin, reach, far=30.0):
    """How thick each wall is and which of its two sides looks outwards.

    Returns h, the distance to the opposite wall (inf for a single sheet), and s in -1..1: 1 on the outer side,
    -1 on the side that looks at the body, 0 when both sides are in the open. `skin` is a BVH of the body and head.
    """
    bvh = tree(la.verts, la.tris)
    n = len(la.verts)
    h, mate = np.full(n, np.inf), np.full(n, -1)
    front, behind = np.ones(n), np.ones(n)
    for i, (p, nn) in enumerate(zip(la.verts.tolist(), la.normals.tolist())):
        p, d = Vector(p), Vector(nn)
        hit = bvh.ray_cast(p - d * 0.01, -d, reach)
        if hit[0] is not None and hit[1].dot(d) < -0.1:
            h[i], mate[i] = hit[3] + 0.01, hit[2]
        if skin is not None:
            hit = skin.ray_cast(p + d * 0.05, d, far)
            if hit[0] is not None:
                front[i] = hit[3] / far
            if mate[i] < 0:
                hit = skin.ray_cast(p - d * 0.05, -d, far)
                if hit[0] is not None:
                    behind[i] = hit[3] / far
    two = mate >= 0
    s = np.ones(n)
    other = front[la.tris[mate[two]]].mean(1)
    s[two] = np.clip((front[two] - other) * 4, -1, 1)
    # single sheets are modelled facing outwards; turn round only the ones that clearly look at the body
    s[~two] = np.where(behind[~two] - front[~two] > 0.3, -1.0, 1.0)
    idx = weld(la.verts)
    s = np.clip(soften(s, la.tris, idx, 3) * 1.3, -1, 1)
    return h, s


def sink(h, s, r):
    """Distance to move each point inwards so that, once the sheet grows by r on both sides, its outer face stays put."""
    single = ~np.isfinite(h)
    half = np.minimum(np.where(single, r, h / 2), r)
    d = half + s * (r - half)
    return np.where(single, r * np.where(s < 0, -1.0, 1.0), d)


def pull_borders(la, r):
    """Open borders of a sheet go inwards by r: they come back to their place when the sheet gets its thickness."""
    idx = weld(la.verts)
    w = idx[la.tris]
    i = np.concatenate([la.tris[:, [0, 1, 2]], la.tris[:, [1, 2, 0]], la.tris[:, [2, 0, 1]]])
    e = np.sort(np.concatenate([w[:, [0, 1]], w[:, [1, 2]], w[:, [2, 0]]]), 1)
    key = e[:, 0].astype(np.int64) * (idx.max() + 1) + e[:, 1]
    _, inv, count = np.unique(key, return_inverse=True, return_counts=True)
    rim = i[(count[inv.ravel()] == 1) & (e[:, 0] != e[:, 1])]
    if not len(rim):
        return la.verts
    a, b, c = la.verts[rim[:, 0]], la.verts[rim[:, 1]], la.verts[rim[:, 2]]
    along = (b - a) / np.maximum(np.linalg.norm(b - a, axis=1, keepdims=True), 1e-9)
    inward = (c - a) - ((c - a) * along).sum(1, keepdims=True) * along
    size = np.linalg.norm(inward, axis=1)
    inward /= np.maximum(size, 1e-9)[:, None]
    n = idx.max() + 1
    acc, lim = np.zeros((n, 3)), np.full(n, np.inf)
    for k in (0, 1):
        np.add.at(acc, idx[rim[:, k]], inward)
        np.minimum.at(lim, idx[rim[:, k]], size * 0.5)
    acc /= np.maximum(np.linalg.norm(acc, axis=1, keepdims=True), 1e-9)
    move = acc * np.minimum(np.where(np.isfinite(lim), lim, 0.0), r)[:, None]
    return la.verts + move[idx]


def _cone(count=18):
    """Directions of a half sphere around +Z, the axis first."""
    k = np.arange(count)
    z = np.sqrt(1 - k / count * 0.96)
    a = k * 2.399963
    return np.stack([np.cos(a) * np.sqrt(1 - z * z), np.sin(a) * np.sqrt(1 - z * z), z], 1)


def seen(verts, tris, bvh, reach=25.0, rays=18):
    """True for the triangles with at least one free line of sight to the outside."""
    p = verts[tris]
    c = p.mean(1)
    n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    up = np.where(np.abs(n[:, 2:3]) < 0.9, [[0, 0, 1.0]], [[1.0, 0, 0]])
    x = np.cross(up, n)
    x /= np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-12)
    y = np.cross(n, x)
    out = np.zeros(len(tris), bool)
    left = np.arange(len(tris))
    for d in _cone(rays):
        w = (x[left] * d[0] + y[left] * d[1] + n[left] * d[2])
        o = c[left] + n[left] * 0.02
        free = np.array([bvh.ray_cast(Vector(a), Vector(b), reach)[0] is None for a, b in zip(o.tolist(), w.tolist())], bool)
        out[left[free]] = True
        left = left[~free]
        if not len(left):
            break
    return out


def covered_share(la, clothes, reach=8.0):
    """How much of a layer has cloth above it."""
    cv, ct = merged([c for c in clothes if c is not la])
    if not len(ct):
        return 0.0
    bvh = tree(cv, ct)
    return float(np.mean([bvh.ray_cast(Vector(p), Vector(n), reach)[0] is not None for p, n in zip(la.verts.tolist(), la.normals.tolist())]))


_LATTICE = {}


def lattice(n):
    """Barycentric grid of a triangle split n times per side."""
    if n not in _LATTICE:
        pts, at = [], {}
        for i in range(n + 1):
            for j in range(n + 1 - i):
                at[i, j] = len(pts)
                pts.append(((n - i - j) / n, i / n, j / n))
        tri = []
        for i in range(n):
            for j in range(n - i):
                tri.append((at[i, j], at[i + 1, j], at[i, j + 1]))
                if i + j < n - 1:
                    tri.append((at[i + 1, j], at[i + 1, j + 1], at[i, j + 1]))
        _LATTICE[n] = np.array(pts), np.array(tri, np.int32)
    return _LATTICE[n]


def tessellate(la, edge, depth=None, alpha=None, smooth=0.75, limit=24):
    """Splits the triangles down to `edge` mm following the rounded surface (Phong tessellation).

    depth: per-vertex arrays to interpolate, e.g. how far to sink each wall. alpha: soft transparency map; the surface
    is cut along its middle line. Returns points, inward unit normals, interpolated depth arrays, uv and triangles.
    """
    p = la.verts[la.tris]
    n = crease_normals(la.verts, la.tris)
    s = la.normals[la.tris]
    side = np.linalg.norm(p - np.roll(p, 1, 1), axis=2).max(1)
    level = np.clip(np.ceil(side / edge), 1, limit).astype(int)
    depth = np.zeros((len(la.verts), 0)) if depth is None else depth
    dv = depth[la.tris]
    out = [[], [], [], [], []]
    total = 0
    for lv in np.unique(level):
        sel = level == lv
        bary, tri = lattice(int(lv))
        P, N = p[sel], n[sel]
        flat = np.einsum("kb,tbc->tkc", bary, P)
        proj = flat[:, :, None, :] - np.einsum("tkbc,tbc->tkb", flat[:, :, None, :] - P[:, None], N)[..., None] * N[:, None]
        q = (1 - smooth) * flat + smooth * np.einsum("kb,tkbc->tkc", bary, proj)
        inward = np.einsum("kb,tbc->tkc", bary, s[sel])
        inward /= -np.maximum(np.linalg.norm(inward, axis=2, keepdims=True), 1e-20)
        uv = np.einsum("kb,tbc->tkc", bary, la.uv[sel])
        dd = np.einsum("kb,tbc->tkc", bary, dv[sel])
        m, k = len(P), len(bary)
        out[0].append(q.reshape(-1, 3))
        out[1].append(inward.reshape(-1, 3))
        out[2].append(dd.reshape(-1, dd.shape[-1]))
        out[3].append(uv.reshape(-1, 2))
        out[4].append((tri[None] + (np.arange(m) * k)[:, None, None]).reshape(-1, 3) + total)
        total += m * k
    q, inward, dd, uv, t = [np.concatenate(x) for x in out]
    if alpha is None:
        return q, inward, dd, uv, t
    q, inward, dd, uv, t = cut_along(q, inward, dd, uv, t, bilinear(alpha, uv) - 0.5)
    if len(t):                                                  # specks of the picture that are not worth printing
        idx = weld(q)
        root = pieces(t, idx)[t[:, 0]]
        area = np.linalg.norm(np.cross(q[t[:, 1]] - q[t[:, 0]], q[t[:, 2]] - q[t[:, 0]]), axis=1) / 2
        ids, inv = np.unique(root, return_inverse=True)
        t = t[np.bincount(inv, area)[inv] > min(2.0, 0.2 * area.sum())]
    return q, inward, dd, uv, t


def bilinear(img, uv):
    h, w = img.shape
    x, y = (uv[:, 0] % 1.0) * w - 0.5, (uv[:, 1] % 1.0) * h - 0.5
    i, j = np.floor(x).astype(int), np.floor(y).astype(int)
    a, b = x - i, y - j
    g = lambda r, c: img[r % h, c % w]
    return (1 - b) * ((1 - a) * g(j, i) + a * g(j, i + 1)) + b * ((1 - a) * g(j + 1, i) + a * g(j + 1, i + 1))


def cut_along(q, inward, dd, uv, t, level):
    """Keeps the part of the mesh where `level` is positive, with a clean edge through the triangles it crosses."""
    pos = level > 0
    k = pos[t].sum(1)
    keep = [t[k == 3]]
    arrays = [q, inward, dd, uv]
    extra = [[], [], [], []]
    count = len(q)

    def crossing(a, b):
        nonlocal count
        f = (level[a] / (level[a] - level[b]))[:, None]
        for store, arr in zip(extra, arrays):
            store.append(arr[a] + f * (arr[b] - arr[a]))
        ids = np.arange(count, count + len(a))
        count += len(a)
        return ids
    for want in (1, 2):
        s = t[k == want]
        if not len(s):
            continue
        lone = pos[s].argmax(1) if want == 1 else (~pos[s]).argmax(1)
        r = np.arange(len(s))
        a, b, c = s[r, lone], s[r, (lone + 1) % 3], s[r, (lone + 2) % 3]
        ab, ac = crossing(a, b), crossing(a, c)
        keep += [np.stack([a, ab, ac], 1)] if want == 1 else [np.stack([ab, b, c], 1), np.stack([ab, c, ac], 1)]
    q, inward, dd, uv = [np.concatenate([arr] + store) for arr, store in zip(arrays, extra)]
    return q, inward, dd, uv, np.concatenate(keep)


def unseen(la, size=16.0):
    """Small accessories whose picture is completely transparent (glows, effect planes): nobody sees them in the scene."""
    return la.image is not None and np.linalg.norm(np.ptp(la.verts, axis=0)) < size and pixels(la.image, 256)[..., 3].max() < 0.02


def see_through(la):
    """Tinted glass: its picture is nowhere more opaque than half."""
    return la.image is not None and np.percentile(sample(pixels(la.image, 256)[..., 3:4], la.uv.mean(1)), 98) < 0.5


def cutout(la, soft=0.25):
    """Transparency map when the material really has transparent parts, else None. Its edge is `soft` mm wide."""
    if la.image is None:
        return None
    img = pixels(la.image, 1024)[..., 3]
    a = sample(img[..., None], la.uv.mean(1))[:, 0]
    if not (a < 0.5).any() or (a >= 0.5).mean() < 0.02:
        return None
    p, w = la.verts[la.tris], la.uv
    world = np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1).sum()
    flat = np.abs(np.cross(w[:, 1] - w[:, 0], w[:, 2] - w[:, 0])).sum()
    mm = np.sqrt(world / max(flat, 1e-9)) / np.sqrt(img.size)          # size of a texel on the figure
    return blur(img, min(soft / max(mm, 1e-6), 12))
