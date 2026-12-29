"""Checks a printer cares about: closed surface, one piece, wall thickness. Includes a tiny slicer made with numpy."""
import numpy as np


def edges_report(t, n):
    """How many edges are not shared by exactly two triangles, and how many of those are wrongly oriented."""
    a = np.concatenate([t[:, 0], t[:, 1], t[:, 2]]).astype(np.int64)
    b = np.concatenate([t[:, 1], t[:, 2], t[:, 0]]).astype(np.int64)
    _, count = np.unique(np.minimum(a, b) * n + np.maximum(a, b), return_counts=True)
    _, directed = np.unique(a * n + b, return_counts=True)
    return int((count != 2).sum()), int((directed != 1).sum())


def slice_mask(v, t, z, lo, shape, px):
    """Solid area of one layer as a picture (rows are y, columns are x), by winding number."""
    p = v[t]
    d = p[..., 2] - z
    s = d >= 0
    k = s.sum(1)
    sel = (k == 1) | (k == 2)
    p, d, s, k = p[sel], d[sel], s[sel], k[sel]
    lone = np.where(k == 1, s.argmax(1), (~s).argmax(1))
    i = np.arange(len(p))
    j, l = (lone + 1) % 3, (lone + 2) % 3

    def cut(a, b):
        f = d[i, a] / (d[i, a] - d[i, b])
        return p[i, a, :2] + f[:, None] * (p[i, b, :2] - p[i, a, :2])
    a, b = cut(lone, j), cut(lone, l)
    turn = k == 1
    a, b = np.where(turn[:, None], a, b), np.where(turn[:, None], b, a)
    H, W = shape
    ya, yb = (a[:, 1] - lo[1]) / px - 0.5, (b[:, 1] - lo[1]) / px - 0.5
    xa, xb = (a[:, 0] - lo[0]) / px, (b[:, 0] - lo[0]) / px
    r0, r1 = np.ceil(np.minimum(ya, yb)).astype(int), np.ceil(np.maximum(ya, yb)).astype(int)
    n = r1 - r0
    which = np.repeat(np.arange(len(a)), n)
    if not len(which):
        return np.zeros(shape, bool)
    row = np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n) + r0[which]
    f = (row - ya[which]) / (yb[which] - ya[which])
    x = xa[which] + f * (xb[which] - xa[which])
    col = np.clip(np.ceil(x - 0.5).astype(int), 0, W)
    ok = (row >= 0) & (row < H)
    acc = np.zeros((H, W + 1), np.int32)
    np.add.at(acc, (row[ok], col[ok]), np.where(yb[which] > ya[which], 1, -1)[ok])
    return np.cumsum(acc, 1)[:, :W] != 0


def thin_share(v, t, width, layers=60, px=0.1):
    """Share of the printed area that belongs to walls thinner than `width` mm, looking at horizontal layers."""
    from .picture import disc, shrink
    lo, hi = v.min(0) - 1, v.max(0) + 1
    shape = (int((hi[1] - lo[1]) / px) + 1, int((hi[0] - lo[0]) / px) + 1)
    total = thin = 0
    worst = []
    r = width / 2 / px
    for z in np.linspace(v[:, 2].min() + 0.3, v[:, 2].max() - 0.3, layers):
        m = slice_mask(v, t, z, lo, shape, px)
        core = disc(shrink(m, r - 0.5), r + 0.5)
        bad = m & ~core
        total += m.sum()
        thin += bad.sum()
        worst.append((bad.sum() * px * px, float(z)))
    return thin / max(total, 1), sorted(worst, reverse=True)[:5]
