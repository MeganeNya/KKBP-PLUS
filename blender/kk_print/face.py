"""Eyes, brows and mouth. The game only paints them, so here the picture becomes relief (and separate colour pieces)."""
import numpy as np

from . import character as ch
from .character import pixels, sample
from .picture import at_least, blur, close_gaps, disc, pieces, without_specks


def head_turn(face):
    """Rotation of the head from the rest pose to the current one (best rigid fit of the whole face)."""
    a, b = np.concatenate([la.bind for la in face]), np.concatenate([la.verts for la in face])
    u, _, w = np.linalg.svd((a - a.mean(0)).T @ (b - b.mean(0)))
    return w.T @ np.diag([1, 1, np.sign(np.linalg.det(w.T @ u.T))]) @ u.T


# ---------------------------------------------------------------- the map of the face
class FaceMap:
    """Front picture of the face at `px` mm per pixel: what is drawn where, and how high it has to stand out."""

    def __init__(self, layers, px=0.05, line=0.45, relief=1.0):
        self.ok = False
        eyes = [la for la in layers if la.kind == "white"]
        face = [la for la in layers if la.kind == "face"]
        if not eyes or not face:
            return
        iris = [la for la in layers if la.kind == "iris"]
        self.px = px
        p = np.concatenate([la.verts for la in eyes])
        # closed lids squash the eyeballs, so the way she looks comes from the rest pose, turned like the head
        turn = head_turn(face) if all(la.bind is not None for la in eyes + face) else None
        still = [(la.verts if turn is None else la.bind, la.tris) for la in eyes]
        n = np.concatenate([np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]]) for v, t in still])
        out = n.sum(0) / np.linalg.norm(n.sum(0))
        # the line between both eyes
        q = np.concatenate([v for v, _ in still])
        q = q - q.mean(0)
        q = q - np.outer(q @ out, out)
        right = np.linalg.svd(q, full_matrices=False)[2][0]
        if right[0] < 0:
            right = -right
        up = np.cross(out, right)
        up /= np.linalg.norm(up)
        if up[2] < 0:
            right, up = -right, -up
        if turn is not None:
            right, up, out = turn @ right, turn @ up, turn @ out
        self.axes = np.stack([right, up, out])
        self.origin = p.mean(0)
        gag = [self.project(la.verts) for la in layers if la.kind == "gag"]
        self.gag = bool(gag)
        # comic eyes take the place of the real ones, which wait deep inside the head; flames burn in front of them
        q = self.project(p)
        self.swapped = self.gag and np.concatenate(gag)[:, 2].mean() - q[:, 2].mean() > 0.4 * np.ptp(q[:, 0])
        drawn = [la for la in layers if la.kind in (("gag", "brow") if self.swapped else ch.DECALS + ch.EYES + ("gag",))]
        q = self.project(np.concatenate([la.verts for la in drawn]))
        chin = self.project(np.concatenate([la.verts for la in face]))
        lo = q[:, :2].min(0) - 1.0
        hi = q[:, :2].max(0) + 1.0
        front = chin[np.abs(chin[:, 0]) < 0.35 * (hi[0] - lo[0])]
        lo[1] = min(lo[1], np.percentile(front[:, 1][front[:, 2] > np.percentile(front[:, 2], 40)], 1))
        self.lo = lo
        self.shape = tuple(np.ceil((hi - lo) / px).astype(int)[::-1])          # rows (v), columns (u)
        self.skin = np.full(self.shape, -np.inf)                                # height of the bare face
        self.alpha, self.rgb = {}, {}
        for la in face:
            self.skin, uv = self.raster(la, self.skin)
            self.face_uv, self.face_layer = uv, la
        self.skin = close_gaps(self.skin, int(round(0.35 / px)))                 # do not look inside the mouth
        base = self.skin.copy()
        eye_depth = np.full(self.shape, -np.inf)
        for la in () if self.swapped else eyes:
            eye_depth, uv = self.raster(la, eye_depth)
        self.opening = eye_depth > base - 0.02                                  # where the eyeball shows
        self.base = np.maximum(base, eye_depth)
        q = self.project(p)                                                      # the whole eyeball: the lids may be shut
        self.eye_low, self.eye_span = q[:, 1].min(), np.ptp(q[:, 0])
        for la in drawn:
            if la.kind == "nose":
                continue
            d, uv = self.raster(la, np.full(self.shape, -np.inf))
            buf = pixels(la.image, {"brow": 512, "gag": 2048}.get(la.kind, 256)) if la.image else None
            hit = np.isfinite(d)
            if la.kind in ch.EYES:
                hit &= d > base - 0.02
            c = np.zeros(self.shape + (4,))
            if buf is not None:
                c[hit] = sample(buf, uv[hit])
            else:
                c[hit] = 1.0
            a = self.alpha.get(la.kind, np.zeros(self.shape))
            old = self.rgb.get(la.kind, np.zeros(self.shape + (3,)))
            use = c[..., 3] > a
            self.alpha[la.kind] = np.where(use, c[..., 3], a)
            self.rgb[la.kind] = np.where(use[..., None], c[..., :3], old)
        self.compose(line / px, relief)
        self.ok = True

    def shows(self, la):
        """Visible area of a layer from the front, in mm2 (teeth and tongue behind closed lips give almost nothing)."""
        d, _ = self.raster(la, np.full(self.shape, -np.inf))
        return float((np.isfinite(d) & (d > self.skin - 0.05)).sum()) * self.px ** 2

    def project(self, p):
        return (p - self.origin) @ self.axes.T

    def pixel(self, p):
        """Row and column (float) of world points, plus their height towards the viewer."""
        q = self.project(p)
        return (q[:, 1] - self.lo[1]) / self.px, (q[:, 0] - self.lo[0]) / self.px, q[:, 2]

    def raster(self, la, depth):
        q = self.project(la.verts)
        p = q[la.tris]
        col, row = (p[..., 0] - self.lo[0]) / self.px, (p[..., 1] - self.lo[1]) / self.px
        depth = depth.copy()
        uvmap = np.zeros(self.shape + (2,))
        area = (col[:, 1] - col[:, 0]) * (row[:, 2] - row[:, 0]) - (col[:, 2] - col[:, 0]) * (row[:, 1] - row[:, 0])
        c0, c1 = np.floor(col.min(1)).astype(int), np.ceil(col.max(1)).astype(int) + 1
        r0, r1 = np.floor(row.min(1)).astype(int), np.ceil(row.max(1)).astype(int) + 1
        H, W = self.shape
        for i in np.flatnonzero((area > 1e-6) & (c1 > 0) & (r1 > 0) & (c0 < W) & (r0 < H)):
            a, b, c, d = max(c0[i], 0), min(c1[i], W), max(r0[i], 0), min(r1[i], H)
            if a >= b or c >= d:
                continue
            x, y = np.arange(a, b) + 0.5, (np.arange(c, d) + 0.5)[:, None]
            w1 = ((x - col[i, 0]) * (row[i, 2] - row[i, 0]) - (col[i, 2] - col[i, 0]) * (y - row[i, 0])) / area[i]
            w2 = ((col[i, 1] - col[i, 0]) * (y - row[i, 0]) - (x - col[i, 0]) * (row[i, 1] - row[i, 0])) / area[i]
            w0 = 1 - w1 - w2
            z = w0 * p[i, 0, 2] + w1 * p[i, 1, 2] + w2 * p[i, 2, 2]
            sel = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6) & (z > depth[c:d, a:b])
            if sel.any():
                depth[c:d, a:b][sel] = z[sel]
                uvmap[c:d, a:b][sel] = (w0[..., None] * la.uv[i, 0] + w1[..., None] * la.uv[i, 1] + w2[..., None] * la.uv[i, 2])[sel]
        return depth, uvmap

    def compose(self, line, relief):
        """Picture -> clean shapes that a nozzle can draw -> heights in mm."""
        zero = np.zeros(self.shape)
        get = lambda k: self.alpha.get(k, zero)
        s = 0.05 / self.px
        smooth = lambda m, r=1.6: blur(m, r * s) > 0.5
        lum = lambda c: c @ np.array([0.3, 0.59, 0.11])
        lash = smooth(get("lash"))
        low = smooth(get("lash_low"), 1.0)
        brow = smooth(get("brow"), 1.0)
        iris = smooth(get("iris")) & self.opening
        self.white = self.opening & ~iris
        lash = self.main_strokes(at_least(self.main_strokes(lash), line))
        low = without_specks(at_least(low, line), 30 * s * s)
        brow = without_specks(at_least(brow, line * 1.1), 60 * s * s)
        self.lash, self.low, self.brow = lash, low & ~lash, brow
        self.iris = iris & ~lash & ~low
        self.white &= ~lash & ~low
        rgb = self.rgb.get("iris", np.zeros(self.shape + (3,)))
        light = blur(lum(rgb), 1.2 * s)
        self.light = light
        # near-white spots: the sparkle of the eye (and the pale crescent many irises have at the bottom)
        pale = without_specks((blur(rgb.min(2), 0.8 * s) > 0.62) & self.iris, 25 * s * s)
        self.glint = at_least(pale, line * 0.8) & self.iris
        dark = without_specks((light < 0.30) & self.iris & ~self.glint, 60 * s * s)
        self.dark = at_least(dark, line * 0.9) & self.iris & ~self.glint
        h = zero.copy()
        for eye in self.eyes_of(self.iris):
            # like a sculpted anime eye: a hollow that is deep under the lash and comes out at the bottom, so that
            # light from above draws the shading; the sparkle stands out of it
            r, c = np.nonzero(eye)
            top, bottom = r.max(), r.min()
            slope = np.clip((np.arange(self.shape[0]) - bottom) / max(top - bottom, 1), 0, 1)[:, None]
            bowl = -(0.24 + 0.30 * slope)
            core = blur(eye.astype(float), line * 0.35)
            h = np.where(eye, bowl * np.clip(core * 1.15, 0, 1), h)
            v = (np.arange(self.shape[0])[:, None] - bottom) / max(top - bottom, 1)
            spark = self.main_strokes(self.glint & eye & (v > 0.45), 0.5)
            h[at_least(spark, line * 1.1) & eye] = 0.12
        h[self.low] = 0.22
        h[self.brow] = 0.32
        h[self.lash] = 0.44
        if self.gag:
            # black strokes like a lash, coloured areas (heart, flame, tear) as a lower plate, white stays at skin level
            seen, tone = get("gag"), self.rgb["gag"]
            ink = smooth(seen * (tone.max(2) < 0.35), 1.0)
            plate = smooth(seen * ((tone.max(2) >= 0.35) & (tone.min(2) < 0.93)), 1.0)
            ink = without_specks(at_least(ink, line), 60 * s * s) & np.isfinite(self.base)
            plate = without_specks(plate, 60 * s * s) & np.isfinite(self.base)
            h[plate] = 0.3
            h[ink] = 0.44
            self.lash = self.lash | ink | plate                                 # they belong to the piece of the eyes
        self.mouth = self.mouth_line(line * 0.8)
        h[self.mouth] = -0.24
        self.height = blur(h, 1.3 * s) * relief
        self.colour = self.picture()

    def eyes_of(self, mask):
        """The two eyes as separate masks (left and right half of the map)."""
        lab = pieces(mask)
        count = np.bincount(lab.ravel())
        count[0] = 0
        return [lab == i for i in np.argsort(-count)[:2] if count[i] > 0]

    def main_strokes(self, mask, share=0.3):
        """Keeps the lash itself and drops the loose crumbs of the eyelid crease above it."""
        lab = pieces(mask)
        count = np.bincount(lab.ravel())
        count[0] = 0
        return mask & (count[lab] >= share * count.max()) if count.max() else mask

    def mouth_line(self, line):
        """The mouth is a thin stroke in the texture of the face, right under the nose."""
        out = np.zeros(self.shape, bool)
        la = self.face_layer
        if la.image is None:
            return out
        c = sample(pixels(la.image, 1024), self.face_uv)[..., :3]
        c[~np.isfinite(self.skin)] = 0
        self.face_rgb = c
        lum = blur(c @ np.array([0.3, 0.59, 0.11]), 1.0 * 0.05 / self.px)
        wide = blur(lum, 0.9 / self.px)
        rows, cols = np.mgrid[0:self.shape[0], 0:self.shape[1]]
        u = cols * self.px + self.lo[0]
        v = rows * self.px + self.lo[1]
        eye_low, span = self.eye_low, self.eye_span
        chin = self.lo[1]
        self.mouth_box = (np.abs(u) < 0.3 * span) & (v < eye_low - 0.18 * (eye_low - chin)) & (v > chin + 0.12 * (eye_low - chin))
        m = self.mouth_box & (wide - lum > 0.035)
        if m.sum() < 10:
            return out
        k = int(0.6 / self.px)                                                   # a pale stroke comes in several bits, side by side
        run = np.cumsum(np.pad(disc(m, 0.1 / self.px), ((0, 0), (k + 1, k))), 1)
        lab = np.where(m, pieces(run[:, 2 * k + 1:] - run[:, :-2 * k - 1] > 0), 0)
        count = np.bincount(lab.ravel())
        count[0] = 0
        m = lab == count.argmax()
        r, c = np.nonzero(m)
        gaps = np.setdiff1d(np.arange(c.min(), c.max() + 1), c)                  # and is drawn through between them
        have = np.unique(c)
        m[np.interp(gaps, have, (np.bincount(c, r) / np.maximum(np.bincount(c), 1))[have]).round().astype(int), gaps] = True
        if self.gaping(disc(m, 0.5 / self.px)):
            return out                                                          # open mouth: it already has its own shape
        return at_least(m, line) if m.sum() * self.px ** 2 > 0.08 else out

    def gaping(self, near, deep=0.5, area=1.0, step=4):
        """True if there is a real hole between the lips, not just a drawn line."""
        z = np.where(np.isfinite(self.skin), self.skin, self.skin[np.isfinite(self.skin)].min())[::step, ::step]
        px = self.px * step
        hole = (close_gaps(z, int(round(3.0 / px))) - z > deep) & self.mouth_box[::step, ::step]
        return (without_specks(hole, area / px ** 2) & near[::step, ::step]).any()

    def lip_plug(self, depth=1.6, step=2):
        """Closes the slit between the lips, so that the mouth can be drawn on a clean surface."""
        if not self.mouth.any():
            return None
        region = disc(self.mouth, 0.55 / self.px)[::step, ::step]
        flat = np.where(np.isfinite(self.skin), self.skin, np.median(self.skin[self.mouth]))
        flat = blur(flat, 0.3 / self.px)[::step, ::step] - 0.02
        r, c = np.nonzero(region)
        H, W = region.shape
        corner = lambda dr, dc: (r + dr) * (W + 1) + c + dc
        quads = np.stack([corner(0, 0), corner(0, 1), corner(1, 1), corner(1, 0)], 1)
        used, q = np.unique(quads, return_inverse=True)
        q = q.reshape(-1, 4)
        i, j = used // (W + 1), used % (W + 1)
        top = flat[np.clip(i, 0, H - 1), np.clip(j, 0, W - 1)]
        u, v = (j * step + 0.5) * self.px + self.lo[0], (i * step + 0.5) * self.px + self.lo[1]
        pts = np.concatenate([np.stack([u, v, top], 1), np.stack([u, v, top - depth], 1)]) @ self.axes + self.origin
        n = len(used)
        e = np.concatenate([q[:, [k, (k + 1) % 4]] for k in range(4)])
        key = e[:, 0] * n + e[:, 1]
        rim = e[~np.isin(key, e[:, 1] * n + e[:, 0])]
        side = np.concatenate([np.stack([rim[:, 1], rim[:, 0], rim[:, 0] + n], 1), np.stack([rim[:, 1], rim[:, 0] + n, rim[:, 1] + n], 1)])
        front = np.concatenate([q[:, [0, 1, 2]], q[:, [0, 2, 3]]])
        return pts, np.concatenate([front, front[:, ::-1] + n, side]).astype(np.int32)

    def picture(self):
        c = getattr(self, "face_rgb", np.ones(self.shape + (3,)) * 0.85).copy()
        for k in ("white", "iris", "lid_shadow", "lash_low", "lash", "brow", "gag"):
            if k in self.alpha:
                a = self.alpha[k][..., None]
                c = c * (1 - a) + self.rgb[k] * a
        return c

    def sticker(self, la):
        """See-through accessories laid on the face (blush, fluff): as solid walls they would bury the eyes."""
        from .surface import cutout
        if la.image is None:
            return False
        d, _ = self.raster(la, np.full(self.shape, -np.inf))
        gap = (d - self.base)[np.isfinite(d) & np.isfinite(self.base)]
        gap = gap[gap > -0.5]
        return len(gap) * self.px ** 2 > 8 and np.median(gap) < 0.7 and cutout(la) is not None

    def glass(self, la):
        """The lens of glasses or a visor: see-through all over and in front of the eyes, which it would bury as a solid
        plate. The frame is another layer and stays."""
        from .surface import see_through
        if self.swapped or not see_through(la):
            return False
        d, _ = self.raster(la, np.full(self.shape, -np.inf))
        over = np.isfinite(d) & self.opening & (d > self.base)
        return over.sum() > 0.1 * max(self.opening.sum(), 1)

    def frame(self, la):
        """The frame of a pair of glasses: a narrow piece in front of both eyes that leaves them in sight. With the wall of
        the clothes it would be a mask."""
        if self.swapped:
            return False
        q = self.project(la.verts)
        q = q[(np.abs(q[:, 0]) < 0.75 * self.eye_span) & (q[:, 2] > np.percentile(self.base[self.opening], 5) if self.opening.any() else 0)]
        if not len(q) or q[:, 0].min() > -0.3 * self.eye_span or q[:, 0].max() < 0.3 * self.eye_span:
            return False
        if np.ptp(q[:, 1]) > 0.7 * self.eye_span or not -0.25 < q[:, 1].mean() / self.eye_span < 0.25:
            return False
        d, _ = self.raster(la, np.full(self.shape, -np.inf))
        return (np.isfinite(d) & self.opening).sum() < 0.5 * max(self.opening.sum(), 1)

    def in_front(self, p, reach=15.0):
        """True for the points between the viewer and the drawn part of the face."""
        r, c, w = self.pixel(p)
        i, j = np.clip(r.astype(int), 0, self.shape[0] - 1), np.clip(c.astype(int), 0, self.shape[1] - 1)
        inside = (r >= 0) & (c >= 0) & (r < self.shape[0]) & (c < self.shape[1])
        d = w - self.base[i, j]
        return inside & (d > -0.3) & (d < reach)

    def at(self, field, p, fill=0.0):
        """Bilinear value of a map at world points."""
        r, c, _ = self.pixel(p)
        r, c = r - 0.5, c - 0.5
        ok = (r >= 0) & (c >= 0) & (r < self.shape[0] - 1.001) & (c < self.shape[1] - 1.001)
        out = np.full(len(p), fill, float)
        r, c = r[ok], c[ok]
        i, j = r.astype(int), c.astype(int)
        a, b = r - i, c - j
        f = field
        out[ok] = (f[i, j] * (1 - a) * (1 - b) + f[i + 1, j] * a * (1 - b) + f[i, j + 1] * (1 - a) * b + f[i + 1, j + 1] * a * b)
        return out


# ---------------------------------------------------------------- relief on the finished solid
def split_long(v, t, marked, limit):
    """Splits the edges of the marked triangles until none is longer than `limit`. The mesh stays closed."""
    v, t, marked = v.astype(np.float64), t.astype(np.int64), marked.copy()
    for _ in range(12):
        touched = np.zeros(len(v), bool)
        touched[t[marked].ravel()] = True
        near = np.flatnonzero(touched[t].sum(1) >= 2)
        s = t[near]
        n = len(v)
        e = np.stack([s[:, [0, 1]], s[:, [1, 2]], s[:, [2, 0]]], 1)
        key = e.min(2) * n + e.max(2)
        u, inv = np.unique(key, return_inverse=True)
        inv = inv.reshape(-1, 3)
        a, b = v[u // n], v[u % n]
        own = np.zeros(len(u), bool)
        own[inv[marked[near]].ravel()] = True
        cut = own & (np.linalg.norm(a - b, axis=1) > limit)
        if not cut.any():
            break
        ids = np.full(len(u), -1, np.int64)
        ids[cut] = n + np.arange(cut.sum())
        v = np.concatenate([v, (a[cut] + b[cut]) / 2])
        m = ids[inv]
        k = (m >= 0).sum(1)
        out, tag = [], []
        flag = marked[near]
        sel = k == 3
        q, h = s[sel], m[sel]
        for f in ((q[:, 0], h[:, 0], h[:, 2]), (h[:, 0], q[:, 1], h[:, 1]), (h[:, 2], h[:, 1], q[:, 2]), (h[:, 0], h[:, 1], h[:, 2])):
            out.append(np.stack(f, 1))
            tag.append(flag[sel])
        for i in range(3):
            j, l = (i + 1) % 3, (i + 2) % 3
            sel = (k == 1) & (m[:, i] >= 0)                       # only edge i-j is split
            q, h = s[sel], m[sel, i]
            for f in ((q[:, i], h, q[:, l]), (h, q[:, j], q[:, l])):
                out.append(np.stack(f, 1))
                tag.append(flag[sel])
            sel = (k == 2) & (m[:, i] < 0)                        # edges j-l and l-i are split
            q, hj, hl = s[sel], m[sel, j], m[sel, l]
            for f in ((q[:, l], hl, hj), (hl, q[:, i], q[:, j]), (hl, q[:, j], hj)):
                out.append(np.stack(f, 1))
                tag.append(flag[sel])
        rest = np.ones(len(t), bool)
        rest[near[k > 0]] = False
        t = np.concatenate([t[rest]] + out)
        marked = np.concatenate([marked[rest]] + tag)
    return v, t.astype(np.int32), marked


def carve(v, t, face, size=0.09, reach=0.45):
    """Raises the lashes and brows, and sinks the iris and the mouth line, on the closed solid."""
    if not face.ok:
        return v, t
    active = blur((np.abs(face.height) > 0.01).astype(float), 0.2 / face.px) > 0.02
    base = np.where(np.isfinite(face.base), face.base, -1e3)

    def lifted(p):
        r, c, w = face.pixel(p)
        i, j = np.clip(r.astype(int), 0, face.shape[0] - 1), np.clip(c.astype(int), 0, face.shape[1] - 1)
        inside = (r >= 0) & (c >= 0) & (r < face.shape[0]) & (c < face.shape[1])
        return w - base[i, j], inside & active[i, j]
    c = v[t].mean(1)
    n = np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]])
    high, inside = lifted(c)
    mark = inside & (high < reach + 0.2) & (high > -1.0) & (n @ face.axes[2] > 0)
    v, t, mark = split_long(v, t, mark, size)
    ids = np.unique(t[mark])
    p = v[ids]
    high, inside = lifted(p)
    fade = np.clip((reach - high) / 0.15, 0, 1) * inside
    move = face.at(face.height, p) * fade
    up = np.flatnonzero(move > 0.03)
    if len(up):
        from .surface import tree
        from mathutils import Vector
        bvh = tree(v, t)
        d = Vector(face.axes[2])
        for i, q in zip(up.tolist(), (p[up] + face.axes[2] * 0.06).tolist()):
            hit = bvh.ray_cast(Vector(q), d, 1.0)
            if hit[0] is not None:                                # a lock of hair right in front of it
                move[i] = min(move[i], max(hit[3] - 0.12, 0.0))
    v[ids] += move[:, None] * face.axes[2]
    return v, t
