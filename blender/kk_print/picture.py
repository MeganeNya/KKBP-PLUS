"""Small image toolbox in numpy (Blender ships without scipy)."""
import numpy as np


def blur(a, sigma):
    if sigma <= 0.3:
        return a.astype(float)
    r = int(np.ceil(3 * sigma))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    out = a.astype(float)
    for ax in (0, 1):
        pad = [(0, 0)] * out.ndim
        pad[ax] = (r, r)
        src = np.pad(out, pad, mode="edge")
        acc = np.zeros_like(out)
        for i, w in enumerate(k):
            s = [slice(None)] * out.ndim
            s[ax] = slice(i, i + out.shape[ax])
            acc += w * src[tuple(s)]
        out = acc
    return out


def disc(mask, r):
    """Grows a mask by r pixels with a round brush."""
    if r < 0.5:
        return mask.copy()
    out = mask.copy()
    n = int(np.floor(r))
    p = np.pad(mask, n)
    h, w = mask.shape
    for dy in range(-n, n + 1):
        half = int(np.floor(np.sqrt(max(r * r - dy * dy, 0))))
        row = p[n + dy:n + dy + h]
        c = np.concatenate([np.zeros((h, 1), np.int32), np.cumsum(row, 1, dtype=np.int32)], 1)
        out |= (c[:, n + half + 1:n + half + 1 + w] - c[:, n - half:n - half + w]) > 0
    return out


def shrink(mask, r):
    return ~disc(~mask, r)


def at_least(mask, width):
    """Thickens only the thin strokes of a drawing up to `width` pixels."""
    r = width / 2
    core = np.zeros_like(mask)
    level = mask.copy()
    for k in range(int(np.ceil(r))):
        nxt = shrink(mask, k + 1)
        core |= level & ~disc(nxt, 1.5)
        level = nxt
    return mask | disc(core, r)


def pieces(mask):
    """Label of every connected spot of a mask (0 = background)."""
    lab = np.where(mask, np.arange(1, mask.size + 1).reshape(mask.shape), 0)
    while True:
        old = lab
        for ax in (0, 1):
            for back in (False, True):
                a = np.flip(lab, ax) if back else lab
                m = np.flip(mask, ax) if back else mask
                # carry the largest label along each unbroken run
                a = _carry(a, m, ax)
                lab = np.flip(a, ax) if back else a
        if (lab == old).all():
            return lab


def _carry(a, m, ax):
    a, m = np.moveaxis(a, ax, 1), np.moveaxis(m, ax, 1)
    start = m & ~np.pad(m, ((0, 0), (1, 0)))[:, :-1]
    run = np.cumsum(start, 1) + np.arange(a.shape[0])[:, None] * (a.shape[1] + 1)
    best = np.zeros((a.shape[1] + 1) * a.shape[0] + 1, a.dtype)
    np.maximum.at(best, run[m], a[m])
    out = np.where(m, best[run], 0)
    return np.moveaxis(out, 1, ax)


def without_specks(mask, area):
    lab = pieces(mask)
    count = np.bincount(lab.ravel())
    return mask & (count[lab] >= area)


def close_gaps(z, r):
    """Fills cracks narrower than about 2 r pixels in a height map (grey closing)."""
    def spread(a, pick):
        for ax in (0, 1):
            for _ in range(r):
                b = np.pad(a, [(1, 1) if i == ax else (0, 0) for i in range(2)], mode="edge")
                lo, hi = [slice(None)] * 2, [slice(None)] * 2
                lo[ax], hi[ax] = slice(0, -2), slice(2, None)
                a = pick(a, pick(b[tuple(lo)], b[tuple(hi)]))
        return a
    return spread(spread(z, np.maximum), np.minimum)
