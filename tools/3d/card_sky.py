"""The social card's sky, its sea of clouds and its stars, and the summit cut out of its render
(numpy only, so Blender's bundled Python runs it; build_mark.py composes the card from these).

The sky is one computed field, not stacked gradients, so it has no shapes: a horizon, the sun
just set beyond the right edge, a glow that rests on the horizon, widest and tallest near the
sun, and night overhead and on the far side. Below the horizon, a cloud deck seen from above:
a billowy heightfield drawn with the voxel-space method (front to back, per column), so near
clouds are large puffs and far ones crowd into streaks, lit by the low sun (warm faces toward
it, violet shade, soft shadows in the creases) and fading with distance into the horizon's own
haze, so cloud and sky meet without a ruled line. Colours mix in Oklab. Stars go where the
sky is dark.
"""
import math
import random

import numpy as np

# ---------------------------------------------------------------- colour
_M1 = np.array([[0.4122214708, 0.5363325363, 0.0514459929], [0.2119034982, 0.6806995451, 0.1073969566],
                [0.0883024619, 0.2817188376, 0.6299787005]])
_M2 = np.array([[0.2104542553, 0.7936177850, -0.0040720468], [1.9779984951, -2.4285922050, 0.4505937099],
                [0.0259040371, 0.7827717662, -0.8086757660]])


def srgb_to_lin(c):
    c = np.asarray(c, np.float64)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def lin_to_srgb(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


def to_oklab(rgb):
    return np.cbrt(srgb_to_lin(rgb) @ _M1.T) @ _M2.T


def from_oklab(lab):
    return lin_to_srgb(((lab @ np.linalg.inv(_M2).T) ** 3) @ np.linalg.inv(_M1).T)


def hexrgb(h):
    return np.array([int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)])


def ramp(t, stops):
    """Colour at t from (position, hex) stops, in Oklab, eased within each span."""
    pos = np.array([p for p, _ in stops])
    labs = np.array([to_oklab(hexrgb(c)) for _, c in stops])
    t = np.clip(t, pos[0], pos[-1])
    i = np.clip(np.searchsorted(pos, t, side='right') - 1, 0, len(pos) - 2)
    f = (t - pos[i]) / (pos[i + 1] - pos[i])
    f = f * f * (3 - 2 * f)
    return labs[i] + (labs[i + 1] - labs[i]) * f[..., None]


# ---------------------------------------------------------------- filters
def blur(a, sigma):
    """Gaussian blur over the first two axes (edges mirrored, kernel to 4 sigma)."""
    r = int(4 * sigma + 0.5)
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    for axis in (0, 1):
        pad = [(0, 0)] * a.ndim
        pad[axis] = (r, r)
        p = np.pad(a, pad, mode='symmetric')
        n = a.shape[axis]
        a = sum(w * np.take(p, np.arange(i, i + n), axis=axis) for i, w in enumerate(k))
    return a


def box_min(mask, size):
    """Binary erosion by a size x size square (a pixel stays set when its whole square is set)."""
    m = mask.astype(np.int32)
    r = size // 2
    for axis in (0, 1):
        pad = [(0, 0)] * 2
        pad[axis] = (r + 1, r)
        c = np.cumsum(np.pad(m, pad), axis=axis)
        n = m.shape[axis]
        m = np.take(c, np.arange(size, size + n), axis=axis) - np.take(c, np.arange(0, n), axis=axis)
    return m == size * size


class Lattice:
    """Periodic cubic B-spline interpolation of a random 256 x 256 lattice (the same values as
    scipy's map_coordinates with order 3 and grid-wrap: coefficients by FFT, then 4 x 4 taps)."""

    def __init__(self, grid):
        n = grid.shape[0]
        k = np.zeros(n)
        k[[0, 1, -1]] = 4 / 6, 1 / 6, 1 / 6
        fk = np.fft.fft(k)
        self.c = np.real(np.fft.ifft2(np.fft.fft2(grid) / np.outer(fk, fk)))
        self.n = n

    def __call__(self, v, u):
        out = np.zeros(np.shape(u))
        i0, j0 = np.floor(v).astype(np.int64), np.floor(u).astype(np.int64)
        fv, fu = v - i0, u - j0

        def weights(t):
            return ((1 - t) ** 3 / 6, (3 * t ** 3 - 6 * t ** 2 + 4) / 6, (-3 * t ** 3 + 3 * t ** 2 + 3 * t + 1) / 6, t ** 3 / 6)
        wv, wu = weights(fv), weights(fu)
        for a in range(4):
            rows = (i0 + a - 1) % self.n
            acc = np.zeros(np.shape(u))
            for b in range(4):
                acc += wu[b] * self.c[rows, (j0 + b - 1) % self.n]
            out += wv[a] * acc
        return out


def wisps(ys, xs, seed=3):
    """Soft fractal noise at pixel coordinates, stretched sideways like layers of mist (unit
    standard deviation), for breaking up the edge of a fade."""
    rng = np.random.default_rng(seed)
    n = np.zeros(np.shape(xs))
    for o, (fx, fy, amp) in enumerate(((1 / 260, 1 / 80, 1.0), (1 / 120, 1 / 38, 0.5), (1 / 55, 1 / 18, 0.25))):
        lat = Lattice(rng.standard_normal((256, 256)))
        n += amp * lat(ys * fy + 37 * o, xs * fx + 11 * o)
    return n / n.std()


# ---------------------------------------------------------------- the sky
def sky(w, h, horizon, sun_x):
    """The sky above the horizon (and its colours continued below), in Oklab, h x w x 3."""
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float64)
    e = horizon - ys                                    # px above the horizon
    az = np.exp(-np.maximum(sun_x - xs, 0.0) / 560.0)   # the glow's reach along the horizon
    alt = np.clip(e / horizon, 0, 1)
    night = ramp(alt, [(0.0, '#262640'), (0.12, '#1d1e38'), (0.32, '#141831'), (0.6, '#0c1127'), (1.0, '#070a18')])
    he = 30.0 + 118.0 * az                               # the glow's scale height: taller near the sun
    t = np.clip(e, 0, None) / he
    glow = ramp(t, [(0.0, '#ffc27a'), (0.45, '#f59a5c'), (1.1, '#d2705e'), (2.0, '#9a5568'), (3.2, '#5a4170'), (4.5, '#2f2d55')])
    strength = az * np.exp(-np.clip(e, 0, None) / (he * 1.9)) * (1 - 0.55 * alt ** 1.5)   # overhead stays blue
    return night + (glow - night) * (1 - np.exp(-strength * 2.6))[..., None]


def clouds(skyl, horizon, sun_x, seed=12):
    """The cloud deck below the horizon over the sky field. Returns Oklab h x w x 3."""
    h, w = skyl.shape[:2]
    rng = np.random.default_rng(seed)
    octaves = []
    for o in range(6):
        lat = Lattice(rng.standard_normal((256, 256)))
        a = rng.uniform(0, math.pi)
        octaves.append((lat, 2.1 ** o, 0.42 ** o, math.cos(a), math.sin(a), rng.uniform(0, 256, 2)))
    base, amp = 1.0 / 1.25, 0.16                         # lattice cells per world unit; relief

    def height(X, Z, footprint, n_oct):
        # billow noise: rounded puffs with creases; octaves under two pixels fade out
        acc = np.zeros_like(X)
        for lat, f, a, c, s, off in octaves[:n_oct]:
            wgt = np.clip((1.0 / (base * f) / np.maximum(footprint, 1e-6) - 2.0) / 2.0, 0, 1)
            if not np.any(wgt):
                continue
            u = (X * c - Z * s) * base * f + off[0]
            v = (X * s + Z * c) * base * f + off[1]
            acc += a * wgt * np.abs(lat(v, u))
        return amp * np.tanh((acc / 1.05) ** 1.3)

    F, CAM, cx = 1100.0, 2.0, w / 2                      # focal px, camera height over the deck
    ZN, ZF, K = 6.5, 430.0, 1500
    Z = (ZN * (ZF / ZN) ** (np.arange(K) / (K - 1)))[:, None] * np.ones((1, w))
    X = (np.arange(w)[None, :] - cx) * Z / F
    foot = Z / F
    hg = height(X, Z, foot, 4)
    ytop = horizon + F * (CAM - hg) / Z

    e = np.maximum(foot * 2.5, 0.02)                     # soft normals, from the broad octaves
    hx = (height(X + e, Z, foot * 2, 4) - height(X - e, Z, foot * 2, 4)) / (2 * e)
    hz = (height(X, Z + e, foot * 2, 4) - height(X, Z - e, foot * 2, 4)) / (2 * e)
    nrm = np.stack([-hx, np.ones_like(hx), -hz], -1)
    nrm /= np.linalg.norm(nrm, axis=-1, keepdims=True)
    L = np.array([1.0, 0.07, 0.42])                      # toward the sun: right, a hair up, beyond
    L /= np.linalg.norm(L)
    wrap = np.clip((nrm @ L + 0.45) / 1.45, 0, 1) ** 1.2
    shadow = np.ones_like(hg)
    lxz = math.hypot(L[0], L[2])
    for t in np.geomspace(0.04, 1.8, 14):
        hs = height(X + L[0] / lxz * t, Z + L[2] / lxz * t, foot + t * 0.02, 3)
        shadow = np.minimum(shadow, np.clip(1 - (hs - (hg + t * L[1] / lxz)) / 0.06, 0, 1))
    shadow = 0.35 + 0.65 * shadow

    az = np.exp(-np.maximum(sun_x - np.arange(w), 0) / 560.0)[None, :] * np.ones_like(hg)
    sun = srgb_to_lin(np.array([1.0, 0.62, 0.42]))
    sky_light = srgb_to_lin(np.array([0.25, 0.21, 0.35]))
    deep = srgb_to_lin(np.array([0.085, 0.07, 0.125]))
    amb = deep + (sky_light - deep) * (np.clip(hg / amp, 0, 1) ** 0.7)[..., None]
    lin = amb * (0.6 + 0.4 * nrm[..., 1:2]) + sun * ((0.05 + 1.1 * az ** 1.3) * wrap * shadow)[..., None] * 0.42
    lin += sun * (az ** 2 * np.clip(1 - nrm[..., 1], 0, 1) * 0.16)[..., None]     # thin edges glow near the sun
    cl = to_oklab(lin_to_srgb(lin))
    fog = np.clip((1 - np.exp(-Z / 115.0)) * 1.08, 0, 1) ** 1.15                  # into the horizon's haze
    cl = cl + (skyl[int(horizon) - 1][None, :, :] - cl) * fog[..., None]

    # each row of a column shows the nearest sample whose top rises past it
    runmin = np.minimum.accumulate(ytop, axis=0)
    lab, covered = skyl.copy(), np.zeros((h, w), bool)
    rows = np.arange(h, dtype=np.float64)
    for x in range(w):
        k = np.searchsorted(-runmin[:, x], -rows - 0.5, side='left')
        ok = k < K
        lab[ok, x] = cl[k[ok], x]
        covered[ok, x] = True
    lab = np.where(covered[..., None], blur(lab, 0.6), lab)                       # clouds are soft
    soft = blur(covered.astype(np.float64), 0.7)
    return skyl + (lab - skyl) * np.where(covered, np.maximum(soft, 0.5), soft)[..., None]


def stars(lab, horizon, avoid, n=300, seed=23):
    """Stars where the sky is dark, above the cloud tops and outside `avoid` (x0, y0, x1, y1):
    a steep power law of brightness, so most are faint; the brightest get a faint halo."""
    h, w = lab.shape[:2]
    r = random.Random(seed)
    out, tries = [], 0
    while len(out) < n and tries < 60000:
        tries += 1
        x, y = r.uniform(4, w - 4), r.uniform(4, horizon - 30)
        if avoid[0] <= x <= avoid[2] and avoid[1] <= y <= avoid[3]:
            continue
        dark = min(1.0, max(0.0, (0.30 - lab[int(y), int(x), 0]) / 0.13))
        if r.random() > dark ** 1.6:
            continue
        m = r.random() ** 3.3
        out.append((x, y, 0.45 + 1.1 * m, (0.22 + 0.78 * m) * dark,
                    hexrgb(r.choice(['#ffffff', '#f1f5ff', '#e6eeff', '#fff3e4'])), m > 0.82))
    return out


def draw_stars(img, star_list):
    """Antialiased discs over an sRGB image (h x w x 3, 0..1), composited as a browser would."""
    h, w = img.shape[:2]
    for x, y, rad, op, col, halo in star_list:
        for rr, oo in ((rad, op),) + (((rad * 3.2, op * 0.12),) if halo else ()):
            x0, x1 = max(0, int(x - rr - 2)), min(w, int(x + rr + 3))
            y0, y1 = max(0, int(y - rr - 2)), min(h, int(y + rr + 3))
            yy, xx = np.mgrid[y0:y1, x0:x1] + 0.5
            cover = np.clip(rr + 0.5 - np.hypot(xx - x, yy - y), 0, 1) * oo
            img[y0:y1, x0:x1] += (col - img[y0:y1, x0:x1]) * cover[..., None]
    return img


# ---------------------------------------------------------------- the summit, cut out of its render
def land_alpha(rgb, sky_luma=7.6):
    """Alpha for the summit in a hero render (sRGB 0..1, h x w x 3): the render fades the terrain
    into its background along a stair-stepped line (the elevation grid), so take that fade as a
    soft mask (solid where the land is enclosed), blur it wider than the steps and cut it with a
    smoothstep, which gives a smooth curve through the middle of the fade. Bright pixels (the
    domes) stay solid, so silhouettes on the ridge are crisp."""
    luma = (rgb @ np.array([0.2126, 0.7152, 0.0722])) * 255
    lit = luma >= 12
    # the land: within the lit span of its column and of its row (the tile is a rounded blob, so
    # this matches filling the background in from the edges)
    def span(axis):
        n = lit.shape[axis]
        idx = np.arange(n).reshape([-1, 1] if axis == 0 else [1, -1])
        first = np.where(lit, idx, n).min(axis=axis, keepdims=True)
        last = np.where(lit, idx, -1).max(axis=axis, keepdims=True)
        return (idx >= first) & (idx <= last)
    land = span(0) & span(1)
    ramp_ = np.clip((luma - sky_luma - 1.0) / 14.0, 0.0, 1.0)
    soft = blur(np.where(box_min(land, 31), 1.0, ramp_), 9.0)
    t = np.clip((soft - 0.56) / 0.3, 0.0, 1.0)
    alpha = np.maximum(t * t * (3 - 2 * t), np.clip((luma - 110) / 40, 0.0, 1.0))
    return blur(alpha, 1.2)
