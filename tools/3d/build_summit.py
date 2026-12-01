"""HawaiiDiff summit model: the full-bleed hero renders, their ground mask, the camera-page
locator and the map data behind them (Blender 5.2, Cycles on the GPU).

Run from the repo root, with Blender 5.2 as blender (or its full path):
    blender --background --factory-startup --python tools/3d/build_summit.py
Quick look at candidate views (renders in a temp folder, nothing written to the repo):
    ... --python tools/3d/build_summit.py -- --preview 340,19,55 --states morning dusk [--full] [--locator]
--full previews at the hero's size and supersampling, --locator adds the camera-page map; --ss,
--fill, --ink and --streaks override the supersampling, sky fill, contour ink and talus streaks,
--beyond D0 D1 how far behind the summit the land starts and finishes fading, --border x0,y0,x1,y1
renders only that part of each preview view (fractions from the top left), for a close look;
--out sets the preview folder; --orbit poses previews on the turning hero's orbit (only the
azimuth counts) and --orbit-report prints the orbit. A full build interrupted part way can pick
up where it stopped with --resume. A copy of this script run from elsewhere finds the repo through
the HAWAIIDIFF_ROOT environment variable.

Full rebuild order: fetch_dem.py and fetch_osm.py once (network), then skyline.py (skyline),
then this script. build_mark.py (the logo mark and favicons) stands alone. Inputs live in
tools/3d/inputs/, not data/: Hugo drops all of site.Data when data/ holds a PNG.

Inputs
    tools/3d/inputs/summit_1m.png/.json   terrain: USGS 3DEP 1 m lidar DEM (bare earth), 2 cm steps
    tools/3d/inputs/mountain_z14.png/.json the mountain around it, 17 km square at ~9 m (AWS Terrain
                                          Tiles), levelled to the lidar and blended in at its edge
    tools/3d/inputs/osm.json              roads, pads, building footprints and tags, telescope
                                          positions (© OpenStreetMap contributors, ODbL)
    data/cameras.json                     camera poses (lat, lon, elevation_m, bearing_deg, hfov_deg, ...)
    data/facilities.json                  facility names and positions
Outputs (WebP via ffmpeg, which must be on PATH)
    static/3d/hero-<state>.webp           2880x1280, and hero-<state>-1440.webp 1440x640, transparent
    static/3d/hero-mask.webp              ground-visibility mask for the SVG wedges, 1440x640
    static/3d/locator.webp                720x720 top-down map, north up
    data/summit-map.json                  hero pins, label anchors, wedges, locator mapping, states

Everything is at true scale, terrain included. The ground's colour and texture come from the
lidar (relief, roughness, slope), with 10 m contour lines. The hero shows the mountain across the
whole frame: the land behind the summit dissolves with distance, and the image's sides and foot fade
into the page. Buildings are modelled from OSM
footprints and published sizes; shutters are drawn closed. Nothing is labelled in the renders:
labels are HTML.
"""
import bmesh
import bpy
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time

import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix, Vector

T0 = time.perf_counter()
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get('HAWAIIDIFF_ROOT') or os.path.dirname(os.path.dirname(HERE))
TOOLS = os.path.join(ROOT, 'tools', '3d')
sys.path.insert(0, TOOLS)
import dem  # noqa: E402

ARGS = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []


def _opt(name):
    if name not in ARGS:
        return None
    vals = []
    for a in ARGS[ARGS.index(name) + 1:]:
        if a.startswith('--'):
            break
        vals.append(a)
    return vals


PREVIEW = [tuple(float(v) for v in a.split(',')) for a in _opt('--preview')] if _opt('--preview') is not None else None
PREVIEW_STATES = (_opt('--states') or ['afternoon'])
PREVIEW_FULL = '--full' in ARGS
BORDER = [float(v) for v in _opt('--border')[0].split(',')] if _opt('--border') else None   # x0,y0,x1,y1, from top left

# --out-dir DIR writes a full build's images and map there instead of the site (a dry run);
# --quick makes everything tiny and nearly noise, to check the pipeline end to end in minutes
OUT_DIR = (_opt('--out-dir') or [os.path.join(ROOT, 'static', '3d')])[0]
MAP_JSON = os.path.join(OUT_DIR, 'summit-map.json') if _opt('--out-dir') else os.path.join(ROOT, 'data', 'summit-map.json')
QUICK = '--quick' in ARGS
WORK = tempfile.mkdtemp(prefix='hawaiidiff-3d-')
os.makedirs(OUT_DIR, exist_ok=True)

# ---------------------------------------------------------------- scene constants
ORIGIN = (19.8238, -155.4722)   # local frame origin: x east, y north, metres
_phi = math.radians(ORIGIN[0])
MLAT = 111132.92 - 559.82 * math.cos(2 * _phi) + 1.175 * math.cos(4 * _phi)   # metres per degree (WGS84)
MLON = 111412.84 * math.cos(_phi) - 93.5 * math.cos(3 * _phi) + 0.118 * math.cos(5 * _phi)
Z0 = 4000.0                     # local z = elevation - Z0 (true scale)
CX, CY = -80.0, -15.0           # centre of the summit area (local metres)
R0, R1 = 720.0, 1000.0          # extent of on-map cameras (R0) and of the roads and lidar shading rasters (R1)
FADE_IN, FADE_OUT = 125.0, 170.0  # the summit area: opaque within FADE_IN of its hull, gone by FADE_OUT (frames the hero)
LOC_FADE = (-20.0, 240.0)       # the locator: the summit area eases out from just inside its hull to this far beyond
EASE = 1.6                      # fades ease in from transparent: the long faint tail is what reads as smooth
NEAR_IN, NEAR_OUT = 260.0, 520.0  # where the summit's own shading gives way to the far raster's, off the hull
LAND_IN, LAND_OUT = 3000.0, 3800.0  # the mountain: opaque within LAND_IN of the hull, gone by LAND_OUT (before the mesh ends)
BEYOND = [float(v) for v in (_opt('--beyond') or ['500', '2300'])]   # the hero: land this far behind the summit fades out (m)
# the terrain mesh: rings around the summit area's hull, each twice as coarse as the one inside it,
# (spacing m, reaching this far off the hull): the 1 m lidar's own spacing at the summit
RINGS = [(1, 150.0), (2, 500.0), (4, 1400.0), (8, 3000.0), (16, 4000.0)]
MESH_HALF = 4096                # the mesh stays inside this square around (CX, CY)
FAR_HALF = 7700.0               # half-width of the square the far rasters and the fade cover
SS = int((_opt('--ss') or ['2'])[0])   # supersampling: renders at SS x the output size, then averaged down
HERO_W, HERO_H = (360, 160) if QUICK else (2880, 1280)
MASK_W, MASK_H = (180, 80) if QUICK else (1440, 640)
LOC_SIZE, LOC_SPAN = 720, 1400.0
VIEW = dict(az=340.0, el=19.0, lens_mm=55.0)   # camera direction from the scene (from the north-northwest)
# The hero turns: 40 spin frames 9 degrees apart from VIEW's azimuth, every fifth (45 degrees) a
# full-quality station with its own labels. Each azimuth gets the distance at which the
# buildings span FIT_W of the width and FIT_H of the height, their tops at FIT_TOP (from the
# bottom), smoothed around the circle so a turn reads as one camera move.
ORBIT_N, ORBIT_EVERY = 40, 5
SPIN_W, SPIN_H, SPIN_SAMPLES = (180, 80, 2) if QUICK else (1440, 640, 64)
FIT_W, FIT_H, FIT_TOP = 0.70, 0.50, 0.72
RESUME = '--resume' in ARGS
SKY = 0.20                      # top fraction of the hero kept clear of terrain, for labels
SKY_FILL = float((_opt('--fill') or ['0.10'])[0])   # sky light under the sun; the views look south, into it
CONTOUR_INK = float((_opt('--ink') or ['0.30'])[0])  # how much a 50 m contour darkens the ground
STREAKS = float((_opt('--streaks') or ['0.26'])[0])  # strength of the talus streaks on steep slopes


def srgb(hexstr):
    c = [int(hexstr[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return tuple(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c)


# Cinder colours (linear), matched to daytime frames (Subaru catwalk southwest, CFHT Nana ao):
# rust-brown cinder, redder steep cone flanks, dark grey-brown blocky lava, grey graded pads and
# gravel, grey asphalt. AgX desaturates, so these sit a little richer than the frames look.
COL = dict(plateau=srgb('#6e5a4f'), plateau2=srgb('#615049'), flank=srgb('#83553f'), flank2=srgb('#704838'),
           pad=srgb('#9a8f86'), asphalt=srgb('#3f3e3d'), gravel=srgb('#958b83'), stone=srgb('#4a3e39'),
           ash=srgb('#85705f'), scoria=srgb('#4f3d36'), lava=srgb('#3b3431'), pad2=srgb('#8a8079'),
           asphalt2=srgb('#4b4947'))

STATES = {
    'dawn': dict(sun=(4.0, 110.0), exposure=0.95), 'morning': dict(sun=(32.0, 118.0)), 'midday': dict(sun=(48.0, 180.0)),
    'afternoon': dict(sun=(32.0, 242.0)), 'dusk': dict(sun=(4.0, 250.0)),
    'moonlit': dict(moon=(45.0, 140.0)), 'night': dict(),
}
STATE_RULE = ('sun >= 35: midday; 10 <= sun < 35: morning if sun_az < 180 else afternoon; '
              '-6 <= sun < 10: dawn if sun_az < 180 else dusk; sun < -6: moonlit if the Moon is more '
              'than 5 deg up and more than 25% lit, else night')

def ll2xy(lat, lon):
    return (lon - ORIGIN[1]) * MLON, (lat - ORIGIN[0]) * MLAT


def xy2ll(x, y):
    return ORIGIN[0] + y / MLAT, ORIGIN[1] + x / MLON


# ---------------------------------------------------------------- terrain data (1 m lidar)
_meta = json.load(open(os.path.join(TOOLS, 'inputs', 'summit_1m.json'), encoding='utf-8'))
_w, _h, _ch, _d, _px = dem.read_png(os.path.join(TOOLS, 'inputs', 'summit_1m.png'))
H = np.frombuffer(bytes(_px), '>u2').reshape(_h, _w).astype(np.float64) * _meta['scale_m'] + _meta['base_m']
del _px


def elev(xs, ys):
    xs, ys = np.asarray(xs, float), np.asarray(ys, float)
    lon = ORIGIN[1] + xs / MLON
    lat = ORIGIN[0] + ys / MLAT
    i = (lon - _meta['lon0']) / _meta['dlon'] - 0.5
    j = (_meta['lat0'] - lat) / _meta['dlat'] - 0.5
    i0 = np.clip(np.floor(i).astype(int), 0, _w - 2)
    j0 = np.clip(np.floor(j).astype(int), 0, _h - 2)
    fi, fj = np.clip(i - i0, 0, 1), np.clip(j - j0, 0, 1)
    return (H[j0, i0] * (1 - fi) * (1 - fj) + H[j0, i0 + 1] * fi * (1 - fj)
            + H[j0 + 1, i0] * (1 - fi) * fj + H[j0 + 1, i0 + 1] * fi * fj)


# ---------------------------------------------------------------- terrain data (the mountain, ~9 m)
_far = json.load(open(os.path.join(TOOLS, 'inputs', 'mountain_z14.json'), encoding='utf-8'))
_fw, _fh, _ch, _d, _px = dem.read_png(os.path.join(TOOLS, 'inputs', 'mountain_z14.png'))
HF = np.frombuffer(bytes(_px), '>u2').reshape(_fh, _fw).astype(np.float64) * _far['scale_m'] + _far['base_m']
del _px
# the lidar box in local metres, and how far in from its edge the lidar takes over from the tiles
LIDAR_X = ((_meta['lon0'] - ORIGIN[1]) * MLON, (_meta['lon0'] + _w * _meta['dlon'] - ORIGIN[1]) * MLON)
LIDAR_Y = ((_meta['lat0'] - _h * _meta['dlat'] - ORIGIN[0]) * MLAT, (_meta['lat0'] - ORIGIN[0]) * MLAT)
BLEND_M = (20.0, 220.0)


def elev_far(xs, ys):
    """The 9 m tiles (Web Mercator), bilinear."""
    xs, ys = np.asarray(xs, float), np.asarray(ys, float)
    lon = ORIGIN[1] + xs / MLON
    lat = np.radians(ORIGIN[0] + ys / MLAT)
    n = 2 ** _far['zoom'] * 256
    i = (lon + 180.0) / 360.0 * n - _far['px0'] - 0.5
    j = (1 - np.arcsinh(np.tan(lat)) / math.pi) / 2 * n - _far['py0'] - 0.5
    i0 = np.clip(np.floor(i).astype(int), 0, _fw - 2)
    j0 = np.clip(np.floor(j).astype(int), 0, _fh - 2)
    fi, fj = np.clip(i - i0, 0, 1), np.clip(j - j0, 0, 1)
    return (HF[j0, i0] * (1 - fi) * (1 - fj) + HF[j0, i0 + 1] * fi * (1 - fj)
            + HF[j0 + 1, i0] * (1 - fi) * fj + HF[j0 + 1, i0 + 1] * fi * fj)


def lidar_weight(xs, ys):
    xs, ys = np.asarray(xs, float), np.asarray(ys, float)
    d = np.minimum(np.minimum(xs - LIDAR_X[0], LIDAR_X[1] - xs), np.minimum(ys - LIDAR_Y[0], LIDAR_Y[1] - ys))
    t = np.clip((d - BLEND_M[0]) / (BLEND_M[1] - BLEND_M[0]), 0, 1)
    return t * t * (3 - 2 * t)


# the tiles sit a few metres off the lidar (datum and resampling): level them to it
_gx, _gy = np.meshgrid(np.linspace(LIDAR_X[0] + 300, LIDAR_X[1] - 300, 40), np.linspace(LIDAR_Y[0] + 300, LIDAR_Y[1] - 300, 40))
FAR_BIAS = float(np.median(elev(_gx, _gy) - elev_far(_gx, _gy)))


def elev_land(xs, ys):
    """The lidar where there is lidar, the tiles beyond, blended across BLEND_M from the lidar's edge."""
    w = lidar_weight(xs, ys)
    out = elev_far(xs, ys) + FAR_BIAS
    inside = w > 0
    if np.any(inside):
        xs, ys = np.broadcast_to(xs, w.shape), np.broadcast_to(ys, w.shape)
        out[inside] = w[inside] * elev(xs[inside], ys[inside]) + (1 - w[inside]) * out[inside]
    return out


def zloc(x, y):
    return float(elev([x], [y])[0] - Z0)


def ground_under(pts, low=False):
    """Terrain under a footprint: its mean, or its lowest point (so walls reach the ground)."""
    xs = np.array([p[0] for p in pts])
    ys = np.array([p[1] for p in pts])
    gx, gy = np.meshgrid(np.linspace(xs.min(), xs.max(), 9), np.linspace(ys.min(), ys.max(), 9))
    z = elev(np.concatenate([gx.ravel(), xs]), np.concatenate([gy.ravel(), ys])) - Z0
    return float(z.min() if low else np.median(z))


def ring_pts(x, y, r, n=24):
    return [(x + r * math.cos(a), y + r * math.sin(a)) for a in np.linspace(0, 2 * math.pi, n, endpoint=False)]


# ---------------------------------------------------------------- repo data
def load_json(path):
    try:
        return json.load(open(path, encoding='utf-8'))
    except (OSError, ValueError):
        return None


osm = json.load(open(os.path.join(TOOLS, 'inputs', 'osm.json'), encoding='utf-8'))
fac_rows = (load_json(os.path.join(ROOT, 'data', 'facilities.json')) or {}).get('facilities', [])
FAC = {r['id']: r for r in fac_rows if 'lat' in r and 'lon' in r}
cam_rows = (load_json(os.path.join(ROOT, 'data', 'cameras.json')) or {}).get('cameras', [])


def fac_xy(fid, fallback):
    r = FAC.get(fid)
    return ll2xy(r['lat'], r['lon']) if r else ll2xy(*fallback)


def osm_building(osm_id):
    for b in osm['buildings']:
        if b['id'] == osm_id:
            pts = [ll2xy(*p) for p in b['pts']]
            return pts[:-1] if pts[0] == pts[-1] else pts
    return None


def centroid(pts):
    a = cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
        c = x0 * y1 - x1 * y0
        a += c
        cx += (x0 + x1) * c
        cy += (y0 + y1) * c
    return cx / (3 * a), cy / (3 * a)


def circle_fit(pts, keep=0.75):
    """Least-squares circle through a footprint's round part: refits on the best-fitting three
    quarters of the vertices, three times, so the corners of an attached wing drop out."""
    P = np.array(pts, float)
    for _ in range(4):
        A = np.c_[2 * P, np.ones(len(P))]
        cx, cy, c = np.linalg.lstsq(A, (P ** 2).sum(1), rcond=None)[0]
        rr = math.sqrt(c + cx * cx + cy * cy)
        res = np.abs(np.hypot(P[:, 0] - cx, P[:, 1] - cy) - rr)
        if len(P) > 6:
            P = P[res <= np.quantile(res, keep)]
    return float(cx), float(cy), float(rr)


def eq_radius(pts):
    a = 0.5 * abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1])))
    return math.sqrt(a / math.pi)


# ---------------------------------------------------------------- materials
def _use_nodes(idb):
    try:
        idb.use_nodes = True
    except Exception:
        pass


def sock(node, name, typ, out=False):
    return [s for s in (node.outputs if out else node.inputs) if s.name == name and s.type == typ][0]


class Graph:
    """Small helper for building shader node graphs."""

    def __init__(self, mat):
        self.nt = mat.node_tree
        self.nd, self.ln = self.nt.nodes, self.nt.links

    def node(self, kind, **inputs):
        n = self.nd.new(kind)
        for k, v in inputs.items():
            if isinstance(v, bpy.types.NodeSocket):
                self.ln.new(v, n.inputs[k])
            else:
                n.inputs[k].default_value = v
        return n

    def math(self, op, a=None, b=None, va=None, vb=None, clamp=False):
        n = self.nd.new('ShaderNodeMath')
        n.operation = op
        n.use_clamp = clamp
        for idx, s, v in ((0, a, va), (1, b, vb)):
            if s is not None:
                self.ln.new(s, n.inputs[idx])
            elif v is not None:
                n.inputs[idx].default_value = v
        return n.outputs[0]

    def mrange(self, value, fmin, fmax, tmin=0.0, tmax=1.0, smooth=False):
        n = self.nd.new('ShaderNodeMapRange')
        n.clamp = True
        if smooth:
            n.interpolation_type = 'SMOOTHSTEP'
        self.ln.new(value, n.inputs['Value'])
        n.inputs['From Min'].default_value, n.inputs['From Max'].default_value = fmin, fmax
        n.inputs['To Min'].default_value, n.inputs['To Max'].default_value = tmin, tmax
        return n.outputs['Result']

    def mix(self, fac, a, b):
        n = self.nd.new('ShaderNodeMix')
        n.data_type = 'RGBA'
        if isinstance(fac, (int, float)):
            sock(n, 'Factor', 'VALUE').default_value = fac
        else:
            self.ln.new(fac, sock(n, 'Factor', 'VALUE'))
        for name, v in (('A', a), ('B', b)):
            if isinstance(v, tuple):
                sock(n, name, 'RGBA').default_value = (*v, 1)
            else:
                self.ln.new(v, sock(n, name, 'RGBA'))
        return sock(n, 'Result', 'RGBA', True)

    def noise(self, vec, scale, detail=2.0, rough=0.5):
        n = self.nd.new('ShaderNodeTexNoise')
        self.ln.new(vec, n.inputs['Vector'])
        n.inputs['Scale'].default_value = scale
        n.inputs['Detail'].default_value = detail
        n.inputs['Roughness'].default_value = rough
        return n.outputs['Fac']


def principled(name, color, rough=0.6, metal=0.0, spec=0.4, coat=0.0):
    m = bpy.data.materials.new(name)
    _use_nodes(m)
    b = m.node_tree.nodes['Principled BSDF']
    b.inputs['Base Color'].default_value = (*color, 1)
    b.inputs['Roughness'].default_value = rough
    b.inputs['Metallic'].default_value = metal
    for key in ('Specular IOR Level', 'Specular'):
        if key in b.inputs:
            b.inputs[key].default_value = spec
    if coat and 'Coat Weight' in b.inputs:
        b.inputs['Coat Weight'].default_value = coat
        b.inputs['Coat Roughness'].default_value = 0.25
    m.diffuse_color = (*color, 1)
    return m


def panelled(name, color, rough, metal, rows_m=None, cols=None, depth=0.5):
    """Painted or clad surface with faint panel seams (horizontal every rows_m metres, and
    `cols` vertical seams around the object's own z axis), as bump only."""
    m = principled(name, color, rough, metal)
    g = Graph(m)
    bsdf = g.nd['Principled BSDF']
    geo = g.node('ShaderNodeTexCoord')
    sp = g.node('ShaderNodeSeparateXYZ')
    g.ln.new(geo.outputs['Object'], sp.inputs[0])
    seams = None
    if rows_m:
        f = g.math('FRACT', g.math('DIVIDE', sp.outputs['Z'], vb=rows_m))
        seams = g.mrange(g.math('MINIMUM', f, g.math('SUBTRACT', None, f, va=1.0)), 0.0, 0.02, 1.0, 0.0)
    if cols:
        ang = g.math('ARCTAN2', sp.outputs['Y'], sp.outputs['X'])
        f = g.math('FRACT', g.math('DIVIDE', ang, vb=2 * math.pi / cols))
        vs = g.mrange(g.math('MINIMUM', f, g.math('SUBTRACT', None, f, va=1.0)), 0.0, 0.03, 1.0, 0.0)
        seams = vs if seams is None else g.math('MAXIMUM', seams, vs)
    if seams is not None:
        bump = g.node('ShaderNodeBump', Strength=depth, Distance=0.05)
        g.ln.new(g.math('SUBTRACT', None, seams, va=1.0), bump.inputs['Height'])
        g.ln.new(bump.outputs['Normal'], bsdf.inputs['Normal'])
        tint = g.mix(g.math('MULTIPLY', seams, vb=0.25), color, tuple(c * 0.55 for c in color))
        g.ln.new(tint, bsdf.inputs['Base Color'])
    return m


FADE_IMG = bpy.data.images.new('fade', 4096, 4096, alpha=False)   # 3.8 m a pixel; 8 bits are plenty
FADE_IMG.colorspace_settings.name = 'Non-Color'
FADE_BOX = (CX - FAR_HALF, CY - FAR_HALF, 2 * FAR_HALF)   # x0, y0, size of the square the fade raster covers


def fade_value(g, x, y):
    """Terrain opacity at (x, y), sampled from FADE_IMG (see build_fade)."""
    u = g.math('DIVIDE', g.math('SUBTRACT', x, vb=FADE_BOX[0]), vb=FADE_BOX[2])
    v = g.math('DIVIDE', g.math('SUBTRACT', y, vb=FADE_BOX[1]), vb=FADE_BOX[2])
    comb = g.node('ShaderNodeCombineXYZ', X=u, Y=v)
    tex = g.nd.new('ShaderNodeTexImage')
    tex.image = FADE_IMG
    tex.extension = 'EXTEND'
    tex.interpolation = 'Linear'
    g.ln.new(comb.outputs[0], tex.inputs['Vector'])
    return tex.outputs['Color']


def hull(points):
    pts = sorted(set(points))
    if len(pts) < 3:
        return pts
    cross = lambda o, a, b: (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for q in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], q) <= 0:
            lower.pop()
        lower.append(q)
    for q in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], q) <= 0:
            upper.pop()
        upper.append(q)
    return lower[:-1] + upper[:-1]


def smoothstep(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def ease(s):
    """0 to 1 over s = 0 to 1, rising slowly out of 0: fades to the page with no visible edge."""
    return smoothstep(s) ** EASE


def build_fade(points):
    """Distance from the convex hull of the summit area, and opacities from it: the summit area's
    (1 within FADE_IN, 0 by FADE_OUT; frames the hero), the locator's (eased across LOC_FADE) and
    the mountain's (1 within LAND_IN, 0 by LAND_OUT; the hero). set_fade puts one in FADE_IMG."""
    n = FADE_IMG.size[0]
    x0, y0, size = FADE_BOX
    xs = x0 + (np.arange(n) + 0.5) / n * size
    gx, gy = np.meshgrid(xs, y0 + (np.arange(n) + 0.5) / n * size)
    poly = hull(points)
    d = np.full(gx.shape, np.inf)
    inside = np.ones(gx.shape, bool)
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        dx, dy = bx - ax, by - ay
        t = np.clip(((gx - ax) * dx + (gy - ay) * dy) / (dx * dx + dy * dy), 0, 1)
        d = np.minimum(d, np.hypot(gx - (ax + t * dx), gy - (ay + t * dy)))
        inside &= (dx * (gy - ay) - dy * (gx - ax)) >= 0
    locator = ease((LOC_FADE[1] - np.where(inside, -d, d)) / (LOC_FADE[1] - LOC_FADE[0]))
    d[inside] = 0.0
    summit = 1 - smoothstep((d - FADE_IN) / (FADE_OUT - FADE_IN))
    land = 1 - smoothstep((d - LAND_IN) / (LAND_OUT - LAND_IN))
    # the summit rasters (0.5 m lidar shading, roads, streaks) hand over to the far raster from
    # NEAR_IN to NEAR_OUT off the hull, and in any case before their own square ends
    edge = np.maximum(np.abs(gx - CX), np.abs(gy - CY))
    near = (1 - smoothstep((d - NEAR_IN) / (NEAR_OUT - NEAR_IN))) * (1 - smoothstep((edge - (R1 - 60)) / 50.0))
    global NEAR
    NEAR = near.astype(np.float32)
    return poly, summit.astype(np.float32), locator.astype(np.float32), land.astype(np.float32), d


def set_fade(f):
    """Put opacity f in FADE_IMG's red channel (the summit rasters' weight rides in green)."""
    FADE_IMG.pixels.foreach_set(np.stack([f, NEAR, f, np.ones_like(f)], axis=-1).ravel())
    FADE_IMG.update()


def terrain_material(ground_img, data_img, streak_img, img_x0, img_y0, img_size, far_img):
    m = bpy.data.materials.new('cinder')
    _use_nodes(m)
    g = Graph(m)
    bsdf = g.nd['Principled BSDF']
    bsdf.inputs['Roughness'].default_value = 0.96
    for key in ('Specular IOR Level', 'Specular'):
        if key in bsdf.inputs:
            bsdf.inputs[key].default_value = 0.15
    geo = g.node('ShaderNodeNewGeometry')
    sp = g.node('ShaderNodeSeparateXYZ')
    g.ln.new(geo.outputs['Position'], sp.inputs[0])
    sn = g.node('ShaderNodeSeparateXYZ')
    g.ln.new(geo.outputs['Normal'], sn.inputs[0])
    pos = geo.outputs['Position']

    u = g.math('DIVIDE', g.math('SUBTRACT', sp.outputs['X'], vb=img_x0), vb=img_size)
    v = g.math('DIVIDE', g.math('SUBTRACT', sp.outputs['Y'], vb=img_y0), vb=img_size)
    comb = g.node('ShaderNodeCombineXYZ', X=u, Y=v)

    def sample(img, interpolation):
        tex = g.nd.new('ShaderNodeTexImage')
        tex.image = img
        tex.extension = 'EXTEND'
        tex.interpolation = interpolation
        g.ln.new(comb.outputs[0], tex.inputs['Vector'])
        sep = g.node('ShaderNodeSeparateColor')
        g.ln.new(tex.outputs['Color'], sep.inputs[0])
        return sep, tex

    # fade raster: R the opacity, G where the summit rasters hold (see build_fade)
    fsep = g.node('ShaderNodeSeparateColor')
    g.ln.new(fade_value(g, sp.outputs['X'], sp.outputs['Y']), fsep.inputs[0])
    near = fsep.outputs['Green']
    data, dtex = sample(data_img, 'Cubic')
    # beyond the summit rasters, the same four channels from the mountain's 9 m tiles
    fu = g.math('DIVIDE', g.math('SUBTRACT', sp.outputs['X'], vb=FADE_BOX[0]), vb=FADE_BOX[2])
    fv = g.math('DIVIDE', g.math('SUBTRACT', sp.outputs['Y'], vb=FADE_BOX[1]), vb=FADE_BOX[2])
    ftex = g.nd.new('ShaderNodeTexImage')
    ftex.image = far_img
    ftex.extension = 'EXTEND'
    ftex.interpolation = 'Cubic'
    g.ln.new(g.node('ShaderNodeCombineXYZ', X=fu, Y=fv).outputs[0], ftex.inputs['Vector'])
    fdata = g.node('ShaderNodeSeparateColor')
    g.ln.new(ftex.outputs['Color'], fdata.inputs[0])

    def blend(a, b):
        return g.math('ADD', b, g.math('MULTIPLY', near, g.math('SUBTRACT', a, b)))

    rel = blend(data.outputs['Red'], fdata.outputs['Red'])
    rough = blend(data.outputs['Green'], fdata.outputs['Green'])
    zs = blend(data.outputs['Blue'], fdata.outputs['Blue'])
    slope = blend(dtex.outputs['Alpha'], ftex.outputs['Alpha'])
    ground, _ = sample(ground_img, 'Linear')
    streaks, _ = sample(streak_img, 'Cubic')
    asphalt, gravel, pads = (g.math('MULTIPLY', ground.outputs[k], near) for k in ('Red', 'Green', 'Blue'))

    # tone, all from the lidar except one broad wash: fine ash settles in hollows, coarse scoria
    # stays on crests, steep cone flanks are redder, and blocky lava and moraine (rough ground)
    # are darker grey rock
    broad = g.mrange(g.noise(pos, 0.004, 3.0, 0.55), 0.35, 0.68, 0.0, 1.0, smooth=True)
    base = g.mix(broad, COL['plateau'], COL['plateau2'])
    base = g.mix(g.mrange(rel, 0.47, 0.30, 0.0, 0.34, smooth=True), base, COL['ash'])
    base = g.mix(g.mrange(rel, 0.54, 0.72, 0.0, 0.30, smooth=True), base, COL['scoria'])
    steep = g.mrange(sn.outputs['Z'], 0.93, 0.78, 0.0, 1.0, smooth=True)
    flank = g.mix(g.mrange(g.noise(pos, 0.02, 2.0), 0.3, 0.7), COL['flank'], COL['flank2'])
    base = g.mix(g.math('MULTIPLY', steep, vb=0.6), base, flank)
    # rough ground (blocky lava, moraine) is a rock field rather than a stain: a grey-brown cast
    # here, and below, boulders strewn over it as thick as the lidar says the ground is rough
    rocky = g.mrange(rough, 0.08, 0.50, 0.0, 1.0, smooth=True)
    base = g.mix(g.math('MULTIPLY', rocky, vb=0.5), base, COL['stone'])
    # mottling at about 10 m and 2 m, and talus streaks down the steeper slopes
    tone = g.math('ADD', g.mrange(g.noise(pos, 0.10, 3.0, 0.55), 0.3, 0.7, -0.06, 0.06),
                  g.mrange(g.noise(pos, 0.5, 2.0, 0.5), 0.3, 0.7, -0.05, 0.05))
    # metre grain: what a 2x screen resolves (0.46 m per pixel at the hero's centre)
    tone = g.math('ADD', tone, g.mrange(g.noise(pos, 1.1, 2.0, 0.7), 0.3, 0.7, -0.07, 0.07))
    # streaks belong to open slopes: none in pits or on sharp crests, where fall lines converge or
    # split into a starburst; 'streak-k' turns them off for the top-down locator
    streak_k = g.node('ShaderNodeValue')
    streak_k.name = 'streak-k'
    streak_k.outputs[0].default_value = 1.0
    open_slope = g.math('MULTIPLY', g.math('MULTIPLY', streak_k.outputs[0], near), g.mrange(
        g.math('ABSOLUTE', g.math('SUBTRACT', streaks.outputs['Green'], vb=0.5)), 0.10, 0.25, 1.0, 0.0))
    patchy = g.math('MULTIPLY', g.mrange(g.noise(pos, 0.03, 2.0, 0.5), 0.35, 0.65, STREAKS * 0.35, STREAKS), open_slope)
    tone = g.math('ADD', tone, g.math('MULTIPLY', g.math('SUBTRACT', streaks.outputs['Red'], vb=0.5), patchy))
    toned = g.node('ShaderNodeVectorMath')
    toned.operation = 'SCALE'
    g.ln.new(base, toned.inputs[0])
    g.ln.new(g.math('ADD', tone, vb=1.0), toned.inputs['Scale'])
    base = toned.outputs[0]
    # scattered darker stones at metre scale
    vor = g.node('ShaderNodeTexVoronoi', Scale=0.9)
    g.ln.new(pos, vor.inputs['Vector'])
    stones = g.mrange(vor.outputs['Distance'], 0.10, 0.22, 1.0, 0.0)
    base = g.mix(g.math('MULTIPLY', stones, vb=0.35), base, COL['stone'])
    # blocks, 2 to 4 m (what the hero can resolve): one to a 4 m cell where it is rough enough,
    # each its own shade of dark lava (the bump below gives them a lit side and a shaded one)
    bvor = g.node('ShaderNodeTexVoronoi', Scale=0.25, Randomness=0.9)
    g.ln.new(pos, bvor.inputs['Vector'])
    bsep = g.node('ShaderNodeSeparateColor')
    g.ln.new(bvor.outputs['Color'], bsep.inputs[0])
    present = g.math('LESS_THAN', bsep.outputs['Red'], g.math('MULTIPLY', rocky, vb=0.95))
    radius = g.mrange(bsep.outputs['Green'], 0.0, 1.0, 0.25, 0.48)
    boulder = g.math('MULTIPLY', present, g.mrange(g.math('DIVIDE', bvor.outputs['Distance'], radius), 0.75, 1.0, 1.0, 0.0))
    rock = g.mix(bsep.outputs['Blue'], tuple(c * 0.7 for c in COL['lava']), COL['scoria'])
    base = g.mix(boulder, base, rock)
    # crests catch light, hollows hold shadow: the relief at 2 to 8 m that the mesh is too coarse for
    shade = g.mrange(rel, 0.30, 0.70, 0.72, 1.18)
    shaded = g.node('ShaderNodeVectorMath')
    shaded.operation = 'MULTIPLY'
    g.ln.new(base, shaded.inputs[0])
    g.ln.new(g.node('ShaderNodeCombineXYZ', X=shade, Y=shade, Z=shade).outputs[0], shaded.inputs[1])
    base = shaded.outputs[0]

    # contour lines, every 10 m with every 50 m heavier, at a constant width on screen
    cam = g.node('ShaderNodeCameraData')
    px_a, px_b = g.node('ShaderNodeValue'), g.node('ShaderNodeValue')
    px_a.name, px_b.name = 'px-a', 'px-b'
    px_m = g.math('ADD', px_a.outputs[0], g.math('MULTIPLY', px_b.outputs[0], cam.outputs['View Distance']))

    def contour(step, half_px):
        level = g.math('MULTIPLY', g.math('ROUND', g.math('DIVIDE', zs, vb=step)), vb=step)
        rise = g.math('ABSOLUTE', g.math('SUBTRACT', zs, level))
        run_px = g.math('DIVIDE', g.math('DIVIDE', rise, g.math('MAXIMUM', slope, vb=0.03)), px_m)
        return g.mrange(run_px, half_px - 0.5, half_px + 0.5, 1.0, 0.0)

    d0, d1 = g.node('ShaderNodeValue'), g.node('ShaderNodeValue')
    d0.name, d1.name = 'beyond-0', 'beyond-1'
    d0.outputs[0].default_value, d1.outputs[0].default_value = 1e6, 2e6
    t = g.math('DIVIDE', g.math('SUBTRACT', cam.outputs['View Distance'], d0.outputs[0]),
               g.math('SUBTRACT', d1.outputs[0], d0.outputs[0]))
    tens = g.math('MULTIPLY', contour(10.0, 0.45), g.mrange(t, 0.0, 1.0, 0.55, 0.0, smooth=True))
    lines = g.math('MAXIMUM', tens, contour(50.0, 0.75))
    built = g.math('MAXIMUM', asphalt, g.math('MAXIMUM', gravel, pads))
    lines = g.math('MULTIPLY', lines, g.math('SUBTRACT', None, built, va=1.0))
    ink = g.node('ShaderNodeVectorMath')
    ink.operation = 'SCALE'
    g.ln.new(base, ink.inputs[0])
    g.ln.new(g.math('SUBTRACT', None, g.math('MULTIPLY', lines, vb=CONTOUR_INK), va=1.0), ink.inputs['Scale'])
    base = ink.outputs[0]

    # roads and graded pads from OpenStreetMap, each with its own wear
    pad = g.mix(g.mrange(g.noise(pos, 0.15, 3.0, 0.6), 0.35, 0.65), COL['pad'], COL['pad2'])
    tar = g.mix(g.mrange(g.noise(pos, 0.07, 3.0, 0.55), 0.38, 0.66), COL['asphalt'], COL['asphalt2'])
    col = g.mix(pads, base, pad)
    col = g.mix(gravel, col, COL['gravel'])
    col = g.mix(asphalt, col, tar)

    # cavities darken a little (gullies, cut banks), the real way cinder collects shadow
    ao = g.node('ShaderNodeAmbientOcclusion', Distance=6.0)
    ao.samples = 8
    col = g.mix(g.mrange(ao.outputs['AO'], 0.4, 1.0, 0.35, 0.0), col, tuple(c * 0.55 for c in COL['plateau']))
    g.ln.new(col, bsdf.inputs['Base Color'])

    # micro-relief: the streaks are shallow gullies and levees, so they catch a low sun; then
    # cinder grain and clasts at about a metre, as bump (no new landforms), quieter on roads
    smooth = g.math('SUBTRACT', None, g.math('MAXIMUM', asphalt, g.math('MULTIPLY', pads, vb=0.6)), va=1.0)
    sb = g.node('ShaderNodeBump', Distance=0.4)
    g.ln.new(g.math('MULTIPLY', smooth, open_slope), sb.inputs['Strength'])
    g.ln.new(streaks.outputs['Red'], sb.inputs['Height'])
    fine = g.noise(pos, 0.9, 6.0, 0.62)
    clast = g.math('MULTIPLY', stones, vb=0.6)
    height = g.math('ADD', fine, clast)
    # each boulder a low dome, so a low sun lights one side and shades the other
    dome = g.math('MULTIPLY', present, g.mrange(g.math('DIVIDE', bvor.outputs['Distance'], radius), 0.0, 1.0, 6.0, 0.0, smooth=True))
    height = g.math('ADD', height, dome)
    bump = g.node('ShaderNodeBump', Distance=0.12)
    g.ln.new(g.math('MULTIPLY', smooth, vb=0.55), bump.inputs['Strength'])
    g.ln.new(height, bump.inputs['Height'])
    g.ln.new(sb.outputs['Normal'], bump.inputs['Normal'])
    g.ln.new(bump.outputs['Normal'], bsdf.inputs['Normal'])
    m.diffuse_color = (*COL['plateau'], 1)
    return m


def aux_material(is_ground):
    """Auxiliary pass, emission only: R = the terrain fade where the surface stands, G = 1 on ground."""
    m = bpy.data.materials.new('aux-ground' if is_ground else 'aux-building')
    _use_nodes(m)
    g = Graph(m)
    g.nd.remove(g.nd['Principled BSDF'])
    em = g.node('ShaderNodeEmission', Strength=1.0)
    geo = g.node('ShaderNodeNewGeometry')
    sp = g.node('ShaderNodeSeparateXYZ')
    g.ln.new(geo.outputs['Position'], sp.inputs[0])
    comb = g.node('ShaderNodeCombineColor', Green=1.0 if is_ground else 0.0)
    sep = g.node('ShaderNodeSeparateColor')
    g.ln.new(fade_value(g, sp.outputs['X'], sp.outputs['Y']), sep.inputs[0])
    # and by distance from the camera, so land behind the summit dissolves (see set_beyond)
    near_d, far_d = g.node('ShaderNodeValue'), g.node('ShaderNodeValue')
    near_d.name, far_d.name = 'beyond-0', 'beyond-1'
    near_d.outputs[0].default_value, far_d.outputs[0].default_value = 1e6, 2e6
    dist = g.node('ShaderNodeCameraData').outputs['View Distance']
    t = g.math('DIVIDE', g.math('SUBTRACT', dist, near_d.outputs[0]),
               g.math('SUBTRACT', far_d.outputs[0], near_d.outputs[0]))
    away = g.mrange(t, 0.0, 1.0, 1.0, 0.0, smooth=True)
    g.ln.new(g.math('MULTIPLY', sep.outputs['Red'], away), comb.inputs[0])
    g.ln.new(comb.outputs[0], em.inputs['Color'])
    g.ln.new(em.outputs[0], g.nd['Material Output'].inputs['Surface'])
    return m


WHITE = srgb('#e4e3df')
MAT = dict(
    white=panelled('white', WHITE, 0.42, 0.0, rows_m=None, cols=None),
    dome=panelled('dome', WHITE, 0.38, 0.0, rows_m=None, cols=36, depth=0.25),
    drum=panelled('drum', WHITE, 0.45, 0.0, rows_m=3.0, cols=48, depth=0.25),
    silver=panelled('silver', srgb('#c9cacb'), 0.32, 0.55, cols=40, depth=0.3),
    aluminium=panelled('aluminium', srgb('#c4c6c8'), 0.34, 0.6, rows_m=2.4, cols=72, depth=0.35),
    building=panelled('building', srgb('#cbc8c2'), 0.62, 0.0, rows_m=3.6),
    roof=principled('roof', srgb('#9d9993'), 0.78),
    concrete=principled('concrete', srgb('#9b968f'), 0.85),
    dark=principled('dark', srgb('#3a3a3c'), 0.55),
    gate=principled('gate', srgb('#5e5f61'), 0.4, 0.4),
    shutter=panelled('shutter', srgb('#dcdbd7'), 0.36, 0.0, rows_m=2.2, depth=0.4),
    # Subaru's rotating enclosure, lower ring: bare aluminium louvre panels, darker than painted white
    louvre=panelled('louvre', srgb('#959a9f'), 0.5, 0.6, rows_m=None, cols=96, depth=0.45),
    # Keck's summit building and the lower drums under its domes: painted to match the cinder
    cinderwall=principled('cinderwall', srgb('#6b5249'), 0.82),
    roofdark=principled('roofdark', srgb('#7b7671'), 0.8),
)

# ---------------------------------------------------------------- ground raster (roads, pads)
def ground_raster():
    """Roads and pads at 0.25 m per pixel (R asphalt, G gravel, B pads), anti-aliased by coverage."""
    n = 8192
    size = 2 * R1 + 40.0
    x0, y0 = CX - size / 2, CY - size / 2
    mpp = size / n
    img = np.zeros((n, n, 3), np.uint8)

    def to_px(lat, lon):
        x, y = ll2xy(lat, lon)
        return (x - x0) / mpp, (y - y0) / mpp

    def stroke(chan, pts, width_m, soft_m=0.0, peak=1.0):
        """Line of width_m; soft_m > 0 feathers its edges over that many metres."""
        hw = width_m / 2 / mpp
        soft = max(soft_m / mpp, 1.0)
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            i0, i1 = int(max(min(ax, bx) - hw - 2, 0)), int(min(max(ax, bx) + hw + 2, n - 1))
            j0, j1 = int(max(min(ay, by) - hw - 2, 0)), int(min(max(ay, by) + hw + 2, n - 1))
            if i1 <= i0 or j1 <= j0:
                continue
            ii, jj = np.meshgrid(np.arange(i0, i1) + 0.5, np.arange(j0, j1) + 0.5)
            dx, dy = bx - ax, by - ay
            t = np.clip(((ii - ax) * dx + (jj - ay) * dy) / max(dx * dx + dy * dy, 1e-9), 0, 1)
            d = np.hypot(ii - (ax + t * dx), jj - (ay + t * dy))
            cov = (np.clip((hw - d) / soft + 0.5, 0, 1) * peak * 255 + 0.5).astype(np.uint8)
            sub = img[j0:j1, i0:i1, chan]
            np.maximum(sub, cov, out=sub)

    def fill(chan, pts):
        xs, ys = np.array([p[0] for p in pts]), np.array([p[1] for p in pts])
        i0, i1 = int(max(xs.min() - 1, 0)), int(min(xs.max() + 2, n))
        j0, j1 = int(max(ys.min() - 1, 0)), int(min(ys.max() + 2, n))
        if i1 <= i0 or j1 <= j0:
            return
        ii, jj = np.meshgrid(np.arange(i0, i1) + 0.5, np.arange(j0, j1) + 0.5)
        inside = np.zeros(ii.shape, bool)
        for k in range(len(xs)):
            xa, ya, xb, yb = xs[k - 1], ys[k - 1], xs[k], ys[k]
            cross = (ya > jj) != (yb > jj)
            with np.errstate(divide='ignore', invalid='ignore'):
                xi = (xb - xa) * (jj - ya) / (yb - ya) + xa
            inside ^= cross & (ii < xi)
        sub = img[j0:j1, i0:i1, chan]
        np.maximum(sub, inside.astype(np.uint8) * 255, out=sub)

    for pad in osm['pads']:
        pts = [to_px(*p) for p in pad]
        fill(2, pts)
        stroke(2, pts + pts[:1], 1.5, soft_m=0.75)
    for road in osm['roads']:
        pts = [to_px(*p) for p in road['pts']]
        if road['kind'] == 'asphalt':
            stroke(1, pts, 10.5, soft_m=2.0, peak=0.6)   # graded shoulders either side of the paving
        chan, width = dict(asphalt=(0, 7.0), gravel=(1, 5.0), track=(1, 3.0))[road['kind']]
        stroke(chan, pts, width)
    # Blender reads images bottom row first: flip so row 0 is the southern edge
    path = os.path.join(WORK, 'ground.png')
    dem.write_png(path, n, n, np.ascontiguousarray(img[::-1]).tobytes(), channels=3)
    bimg = bpy.data.images.load(path)
    bimg.colorspace_settings.name = 'Non-Color'
    bimg.pack()
    return bimg, x0, y0, size


def box_mean(a, r):
    """Mean over a (2r + 1) square, edges extended."""
    k = 2 * r + 1
    p = np.pad(a, r, mode='edge').astype(np.float64)
    c = np.cumsum(np.cumsum(p, 0), 1)
    c = np.pad(c, ((1, 0), (1, 0)))
    return ((c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]) / (k * k)).astype(np.float32)


def terrain_raster(x0, y0, size, n=4096):
    """What the lidar says about the ground at 0.5 m, as one float image (row 0 south):
    R local relief, crests light and hollows dark (height minus its 4 m and 16 m means);
    G roughness, high on blocky lava and moraine, low on smooth cinder;
    B height above Z0, generalised the way map contours are; A its slope (rise over run)."""
    xs = x0 + (np.arange(n) + 0.5) / n * size
    ys = y0 + (np.arange(n) + 0.5) / n * size
    z = np.empty((n, n), np.float32)
    for j in range(0, n, 512):
        gx, gy = np.meshgrid(xs, ys[j:j + 512])
        z[j:j + 512] = elev(gx, gy) - Z0
    mpp = size / n
    px = lambda metres: max(1, int(round(metres / mpp)))
    fine = z - box_mean(z, px(2.0))
    rel = np.clip(0.5 + fine * 0.9 + (z - box_mean(z, px(8.0))) * 0.12, 0, 1)
    rough = np.clip((np.sqrt(box_mean(fine * fine, px(3.0))) - 0.04) / 0.26, 0, 1)
    del fine
    zs = box_mean(box_mean(z, px(2.5)), px(2.5))
    del z
    # spurs and gullies at 20 to 50 m: height above the 24 m-radius mean, +-6 m -> 0..1
    ridge = np.clip(0.5 + (zs - box_mean(zs, px(24.0))) / 12.0, 0, 1)
    dy, dx = np.gradient(zs, mpp)
    slope = np.hypot(dx, dy).astype(np.float32)
    del dx, dy
    img = bpy.data.images.new('terrain-data', n, n, float_buffer=True, alpha=True)
    img.colorspace_settings.name = 'Non-Color'
    img.alpha_mode = 'CHANNEL_PACKED'
    img.pixels.foreach_set(np.stack([rel, rough, zs, slope], -1).ravel())
    return img, streak_raster(zs.reshape(n // 2, 2, n // 2, 2).mean((1, 3)), 2 * mpp,
                              ridge.reshape(n // 2, 2, n // 2, 2).mean((1, 3)))


def streak_raster(z, mpp, ridge, half_len_m=30.0):
    """Talus streaks down the cone flanks: white noise at 5 and 9 m (finer reads as pinstripes),
    averaged along the fall line (a line integral convolution), shown only on open steep ground (R,
    B): not where the fall lines fan out from a tight crest or gather into a pit. G carries the
    landform index (height above the 24 m-radius mean) for the streak mask and the terrain's edge."""
    m = z.shape[0]
    dy, dx = np.gradient(box_mean(z, max(1, int(round(3.0 / mpp)))), mpp)
    run = np.hypot(dx, dy)
    ux, uy = dx / (run + 1e-6), dy / (run + 1e-6)
    rng = np.random.default_rng(7)
    noise = box_mean(rng.random((m, m), dtype=np.float32), 2) + 1.5 * box_mean(rng.random((m, m), dtype=np.float32), 4)
    jj, ii = np.mgrid[0:m, 0:m].astype(np.float32)
    steps = int(half_len_m / mpp)
    acc = np.zeros((m, m), np.float32)
    for t in range(-steps, steps + 1):
        x = np.clip(ii + ux * t, 0, m - 1.001)
        y = np.clip(jj + uy * t, 0, m - 1.001)
        x0, y0 = x.astype(np.int32), y.astype(np.int32)
        fx, fy = x - x0, y - y0
        acc += ((noise[y0, x0] * (1 - fx) + noise[y0, x0 + 1] * fx) * (1 - fy)
                + (noise[y0 + 1, x0] * (1 - fx) + noise[y0 + 1, x0 + 1] * fx) * fy)
    acc /= 2 * steps + 1
    acc = (acc - acc.mean()) / (acc.std() + 1e-6)
    # fall lines diverging or converging within about 30 to 50 m (crests, pads, pits): no streaks
    div = np.gradient(ux, mpp, axis=1) + np.gradient(uy, mpp, axis=0)
    conv = np.clip((0.035 - np.abs(box_mean(div.astype(np.float32), 4))) / 0.015, 0, 1)
    steep = np.clip((run - 0.25) / 0.25, 0, 1) * conv
    streak = np.clip(0.5 + acc * 0.25 * steep * steep * (3 - 2 * steep), 0, 1).astype(np.float32)
    img = bpy.data.images.new('terrain-streaks', m, m, float_buffer=True, alpha=False)
    img.colorspace_settings.name = 'Non-Color'
    img.pixels.foreach_set(np.stack([streak, ridge.astype(np.float32), streak, np.ones_like(streak)], -1).ravel())
    return img


def far_raster(n=2048):
    """The terrain_raster channels for the whole mountain, from elev_land at 7.5 m (FADE_BOX):
    R relief at 15 to 40 m, G no roughness (the tiles are too coarse to show it), B the height,
    A the slope."""
    x0, y0, size = FADE_BOX
    xs = x0 + (np.arange(n) + 0.5) / n * size
    gx, gy = np.meshgrid(xs, y0 + (np.arange(n) + 0.5) / n * size)
    z = (elev_land(gx, gy) - Z0).astype(np.float32)
    mpp = size / n
    rel = np.clip(0.5 + (z - box_mean(z, 2)) * 0.06 + (z - box_mean(z, 6)) * 0.02, 0, 1)
    zs = box_mean(z, 1)
    dy, dx = np.gradient(zs, mpp)
    slope = np.hypot(dx, dy).astype(np.float32)
    img = bpy.data.images.new('terrain-far', n, n, float_buffer=True, alpha=True)
    img.colorspace_settings.name = 'Non-Color'
    img.alpha_mode = 'CHANNEL_PACKED'
    img.pixels.foreach_set(np.stack([rel, np.zeros_like(rel), zs, slope], -1).ravel())
    return img


# ---------------------------------------------------------------- scene
scene = bpy.context.scene
col = scene.collection
for ob in list(bpy.data.objects):
    bpy.data.objects.remove(ob)

t = time.perf_counter()
ground_img, gx0, gy0, gsize = ground_raster()
data_img, streak_img = terrain_raster(gx0, gy0, gsize)
far_img = far_raster()
MAT['cinder'] = terrain_material(ground_img, data_img, streak_img, gx0, gy0, gsize, far_img)
MAT['aux-ground'] = aux_material(True)
MAT['aux-building'] = aux_material(False)


def set_beyond(d0, d1):
    """Land d0 to d1 metres from the camera fades from opaque to gone (aux pass), and its 10 m
    contours thin out on the way (they would crowd at a constant width on screen)."""
    for key in ('aux-ground', 'aux-building'):
        nodes = MAT[key].node_tree.nodes
        nodes['beyond-0'].outputs[0].default_value, nodes['beyond-1'].outputs[0].default_value = d0, d1
    nodes = MAT['cinder'].node_tree.nodes
    nodes['beyond-0'].outputs[0].default_value, nodes['beyond-1'].outputs[0].default_value = d0 - 900.0, d0 + 300.0


def map_look(on):
    """Top-down locator: no streaks (at 1.9 m a pixel they alias into wood grain), and the
    summit area's fade instead of the mountain's."""
    MAT['cinder'].node_tree.nodes['streak-k'].outputs[0].default_value = 0.0 if on else 1.0
    set_fade(LOCATOR_FADE if on else LAND_FADE)
    if on:
        set_beyond(1e6, 2e6)
TIMES = dict(raster=time.perf_counter() - t)


def _up(a):
    return a.repeat(2, 0).repeat(2, 1)


def build_terrain(scale=1):
    """One mesh of rings around the summit area (RINGS), each twice as coarse as the one inside
    it. Ring k is a union of ring k+1's cells, so its outer edge runs along the coarser grid; there
    its in-between vertices are set on the coarser edge, and the rings meet without cracks.
    scale > 1 coarsens every ring (quick previews)."""
    m = HULL_D.shape[0]

    def hull_d(x, y):
        i = np.clip(((x - FADE_BOX[0]) / FADE_BOX[2] * m).astype(np.int32), 0, m - 1)
        j = np.clip(((y - FADE_BOX[1]) / FADE_BOX[2] * m).astype(np.int32), 0, m - 1)
        return HULL_D[j, i]

    # region[k]: what rings 0..k cover, as cells of ring k+1's spacing over the whole square
    region, prev = [], None
    for k, (spacing, reach) in enumerate(RINGS):
        c = 2 * spacing * scale
        centres = -MESH_HALF + c / 2 + c * np.arange(int(2 * MESH_HALF / c))
        r = hull_d(CX + centres[None, :], CY + centres[:, None]) < reach
        if prev is not None:   # always holds everything inside it
            n = prev.shape[0] // 2
            r |= prev.reshape(n, 2, n, 2).any((1, 3))
        region.append(r)
        prev = r
    keys, zs, quads, base = [], [], [], 0
    for k, (spacing, _) in enumerate(RINGS):
        st = spacing * scale
        cover = _up(region[k])                                  # rings 0..k, in this ring's cells
        cells = cover & ~region[k - 1] if k else cover          # this ring's own cells
        jj, ii = np.nonzero(cells.any(1))[0], np.nonzero(cells.any(0))[0]
        j0, j1, i0, i1 = jj[0], jj[-1] + 1, ii[0], ii[-1] + 1   # crop to them
        cells, cover = cells[j0:j1, i0:i1], np.pad(cover, 1)[j0:j1 + 2, i0:i1 + 2]
        nj, ni = cells.shape
        vi, vj = i0 + np.arange(ni + 1), j0 + np.arange(nj + 1)    # vertex indices in the full square
        gu, gv = np.meshgrid(-MESH_HALF + vi * st, -MESH_HALF + vj * st)
        z = elev_land(CX + gu, CY + gv) - Z0
        # vertices on the edge of what rings 0..k cover, between two of the coarser ring's: on the
        # straight line between them
        around = cover[:-1, :-1].astype(np.int8) + cover[1:, :-1] + cover[:-1, 1:] + cover[1:, 1:]
        edge = (around > 0) & (around < 4)
        oi, oj = (vi % 2 == 1)[None, :], (vj % 2 == 1)[:, None]
        snap_i, snap_j = edge & oi & ~oj, edge & oj & ~oi
        zp = np.pad(z, 1, mode='edge')
        z = np.where(snap_i, (zp[1:-1, :-2] + zp[1:-1, 2:]) / 2, z)
        z = np.where(snap_j, (zp[:-2, 1:-1] + zp[2:, 1:-1]) / 2, z)
        cj, ci = np.nonzero(cells)
        a_ = cj * (ni + 1) + ci
        quads.append(np.column_stack([a_, a_ + 1, a_ + ni + 2, a_ + ni + 1]) + base)
        keys.append(np.column_stack([gu.ravel(), gv.ravel()]))
        zs.append(z.ravel())
        base += (ni + 1) * (nj + 1)
    keys, zs, quads = np.concatenate(keys), np.concatenate(zs), np.concatenate(quads)
    # one vertex per position: rings share the corners where they meet, so shading runs on
    used = np.unique(quads)
    kk = np.round(keys[used]).astype(np.int64)
    _, first, inv = np.unique(kk[:, 0] * 1_000_003 + kk[:, 1], return_index=True, return_inverse=True)
    remap = -np.ones(len(keys), np.int64)
    remap[used] = inv.ravel()
    pos = used[first]
    verts = np.column_stack([CX + keys[pos, 0], CY + keys[pos, 1], zs[pos]])
    quads = remap[quads]
    me = bpy.data.meshes.new('terrain')
    me.vertices.add(len(verts))
    me.vertices.foreach_set('co', verts.astype(np.float32).ravel())
    me.loops.add(quads.size)
    me.loops.foreach_set('vertex_index', quads.astype(np.int32).ravel())
    me.polygons.add(len(quads))
    me.polygons.foreach_set('loop_start', np.arange(0, quads.size, 4, dtype=np.int32))
    me.polygons.foreach_set('loop_total', np.full(len(quads), 4, np.int32))
    me.update(calc_edges=True)
    me.polygons.foreach_set('use_smooth', np.ones(len(quads), bool))
    ob = bpy.data.objects.new('terrain', me)
    col.objects.link(ob)
    me.materials.append(MAT['cinder'])
    return ob, len(quads)


# ---------------------------------------------------------------- buildings
class Builder:
    """Geometry for one facility, merged into one object with a material slot per finish."""
    SLOTS = ['white', 'dome', 'drum', 'silver', 'aluminium', 'building', 'roof', 'concrete', 'dark', 'gate', 'shutter',
             'louvre', 'cinderwall', 'roofdark']

    def __init__(self, name, origin=(0.0, 0.0, 0.0)):
        self.name, self.bm, self.origin = name, bmesh.new(), Vector(origin)

    def _fin(self, verts, mat, smooth=True):
        verts = [v for v in verts if v.is_valid]
        for f in {f for v in verts for f in v.link_faces}:
            f.material_index = self.SLOTS.index(mat)
            f.smooth = smooth
        return verts

    def cyl(self, x, y, z0, r, h, mat, seg=96, r2=None, caps=True, smooth=True):
        ret = bmesh.ops.create_cone(self.bm, cap_ends=caps, cap_tris=False, segments=seg, radius1=r,
                                    radius2=r if r2 is None else r2, depth=h, matrix=Matrix.Translation((x, y, z0 + h / 2)))
        return self._fin(ret['verts'], mat, smooth)

    def ring(self, x, y, z0, r_in, r_out, h, mat, seg=96):
        """Flat annulus (catwalks, roof edges)."""
        geom = bmesh.ops.create_circle(self.bm, cap_ends=False, segments=seg, radius=r_out,
                                       matrix=Matrix.Translation((x, y, z0)))
        outer = geom['verts']
        geom2 = bmesh.ops.create_circle(self.bm, cap_ends=False, segments=seg, radius=r_in,
                                        matrix=Matrix.Translation((x, y, z0)))
        inner = geom2['verts']
        faces = []
        for k in range(seg):
            faces.append(self.bm.faces.new((outer[k], outer[(k + 1) % seg], inner[(k + 1) % seg], inner[k])))
        ext = bmesh.ops.extrude_face_region(self.bm, geom=faces)
        top = [e for e in ext['geom'] if isinstance(e, bmesh.types.BMVert)]
        bmesh.ops.translate(self.bm, verts=top, vec=(0, 0, h))
        return self._fin(outer + inner + top, mat, smooth=False)

    def sphere_cap(self, x, y, z0, r, mat, top_deg=90.0, seg=128, rings=48, squash=1.0, bottom_deg=0.0):
        """Spherical dome about the centre (x, y, z0), from elevation bottom_deg up to top_deg (90 =
        the pole). bottom_deg < 0 continues the sphere below its equator, as the Keck, CFHT and
        Gemini domes do: widest at the equator, tucked in where they meet the base."""
        bm = self.bm
        verts = []
        rows = []
        for i in range(rings + 1):
            el = math.radians(bottom_deg + (top_deg - bottom_deg) * i / rings)
            row = []
            if i == rings and top_deg >= 89.999:
                row = [bm.verts.new((x, y, z0 + r * squash))]
            else:
                for k in range(seg):
                    a = 2 * math.pi * k / seg
                    row.append(bm.verts.new((x + r * math.cos(el) * math.cos(a), y + r * math.cos(el) * math.sin(a),
                                             z0 + r * math.sin(el) * squash)))
            rows.append(row)
            verts += row
        for i in range(rings):
            a_row, b_row = rows[i], rows[i + 1]
            for k in range(seg):
                if len(b_row) == 1:
                    bm.faces.new((a_row[k], a_row[(k + 1) % seg], b_row[0]))
                else:
                    bm.faces.new((a_row[k], a_row[(k + 1) % seg], b_row[(k + 1) % seg], b_row[k]))
        return self._fin(verts, mat)

    def shutter(self, x, y, z0, r, az_deg, width, mat, over_deg=118.0, lift=0.35, n_arc=64, n_w=10, squash=1.0,
                from_deg=0.0, rail_to=None, rail_w=0.6, rail_lift=0.25):
        """Closed shutter: a raised band over the dome, from elevation from_deg on side az_deg up
        over the top to over_deg, with two rails along its edges that run on to rail_to (the
        arch girders the shutter rides on; 180 - from_deg reaches the base on the far side)."""
        bm = self.bm
        d = Vector((math.sin(math.radians(az_deg)), math.cos(math.radians(az_deg)), 0))
        lat = Vector((d.y, -d.x, 0))
        verts = []

        def band(r_out, w, mat_name, t0, t1, s0=0.0):
            grid = []
            for i in range(n_arc + 1):
                th = math.radians(t0 + (t1 - t0) * i / n_arc)
                c = d * math.cos(th) * r_out + Vector((0, 0, 1)) * math.sin(th) * r_out
                row = []
                for k in range(n_w + 1):
                    s = s0 - w / 2 + w * k / n_w
                    p = (c * math.sqrt(max(r_out * r_out - s * s, 0.0)) / r_out + lat * s).normalized() * r_out
                    row.append(bm.verts.new((x + p.x, y + p.y, z0 + p.z * squash)))
                grid.append(row)
            for i in range(n_arc):
                for k in range(n_w):
                    bm.faces.new((grid[i][k], grid[i][k + 1], grid[i + 1][k + 1], grid[i + 1][k]))
            vs = [v for row in grid for v in row]
            self._fin(vs, mat_name)
            return vs

        verts += band(r + lift, width, mat, from_deg, over_deg)
        for side in (-1, 1):   # rails: narrow raised strips along both edges, on the sphere
            verts += band(r + lift + rail_lift, rail_w, 'white', from_deg, over_deg if rail_to is None else rail_to,
                          s0=side * (width / 2 + rail_w / 2))
        return verts

    def box(self, x, y, z0, sx, sy, sz, mat, rot=0.0):
        mtx = Matrix.Translation((x, y, z0 + sz / 2)) @ Matrix.Rotation(rot, 4, 'Z') @ Matrix.Diagonal((sx, sy, sz, 1))
        return self._fin(bmesh.ops.create_cube(self.bm, size=1.0, matrix=mtx)['verts'], mat, smooth=False)

    def prism(self, pts, z0, z1, mat, roof_mat='roof', inset=0.0, parapet=False, rim_mat=None):
        """Extrude a footprint polygon from z0 to z1 with a flat roof (optionally scaled in by
        `inset`); parapet=True sinks the roof 0.7 m inside a 0.4 m wall."""
        bm = self.bm
        if inset:
            cx, cy = centroid(pts)
            pts = [(cx + (px - cx) * (1 - inset), cy + (py - cy) * (1 - inset)) for px, py in pts]
        bottom = [bm.verts.new((px, py, z0)) for px, py in pts]
        top = [bm.verts.new((px, py, z1)) for px, py in pts]
        n = len(pts)
        side_faces = []
        for k in range(n):
            side_faces.append(bm.faces.new((bottom[k], bottom[(k + 1) % n], top[(k + 1) % n], top[k])))
        roof = bm.faces.new(top)
        bmesh.ops.recalc_face_normals(bm, faces=side_faces + [roof])
        for f in side_faces:
            f.material_index = self.SLOTS.index(mat)
            f.smooth = False
        roof.material_index = self.SLOTS.index(roof_mat)
        if parapet:
            rim = bmesh.ops.inset_individual(bm, faces=[roof], thickness=0.4, depth=-0.7, use_even_offset=True)['faces']
            for f in rim:
                f.material_index = self.SLOTS.index(rim_mat or mat)
                f.smooth = False
        return bottom + top

    def dish(self, x, y, z0, diameter, depth, mat, elev_deg=90.0, az_deg=180.0, seg=48, rings=10):
        """Paraboloid reflector with a quadripod and subreflector, pointing at (elev, az)."""
        bm = self.bm
        r = diameter / 2
        f = r * r / (4 * depth)
        pts = []
        rows = []
        center = bm.verts.new((0, 0, 0))
        for i in range(1, rings + 1):
            rr = r * i / rings
            row = [bm.verts.new((rr * math.cos(2 * math.pi * k / seg), rr * math.sin(2 * math.pi * k / seg), rr * rr / (4 * f)))
                   for k in range(seg)]
            rows.append(row)
        for k in range(seg):
            bm.faces.new((center, rows[0][k], rows[0][(k + 1) % seg]))
        for i in range(rings - 1):
            for k in range(seg):
                bm.faces.new((rows[i][k], rows[i][(k + 1) % seg], rows[i + 1][(k + 1) % seg], rows[i + 1][k]))
        shell = [center] + [v for row in rows for v in row]
        geom = bmesh.ops.solidify(bm, geom=list({f for v in shell for f in v.link_faces}), thickness=0.12)
        allv = shell + [g for g in geom['geom'] if isinstance(g, bmesh.types.BMVert)]
        # subreflector and four legs
        sub = bmesh.ops.create_cone(bm, cap_ends=True, segments=16, radius1=0.3, radius2=0.3, depth=0.1,
                                    matrix=Matrix.Translation((0, 0, f)))['verts']
        allv += sub
        for k in range(4):
            a = 2 * math.pi * k / 4 + math.pi / 4
            p0 = Vector((r * 0.62 * math.cos(a), r * 0.62 * math.sin(a), (r * 0.62) ** 2 / (4 * f)))
            p1 = Vector((0.0, 0.0, f))
            mid, dvec = (p0 + p1) / 2, p1 - p0
            mtx = Matrix.Translation(mid) @ dvec.to_track_quat('Z', 'Y').to_matrix().to_4x4()
            allv += bmesh.ops.create_cone(bm, cap_ends=True, segments=6, radius1=0.04, radius2=0.04,
                                          depth=dvec.length, matrix=mtx)['verts']
        dirv = Vector((math.sin(math.radians(az_deg)) * math.cos(math.radians(elev_deg)),
                       math.cos(math.radians(az_deg)) * math.cos(math.radians(elev_deg)),
                       math.sin(math.radians(elev_deg))))
        rot = dirv.to_track_quat('Z', 'Y').to_matrix().to_4x4()
        bmesh.ops.transform(bm, matrix=Matrix.Translation((x, y, z0)) @ rot, verts=allv)
        return self._fin(allv, mat)

    def finish(self, tag='facility'):
        """The object's origin sits on its main enclosure's axis, so panel seams (object
        coordinates) run around each dome and drum."""
        for e in self.bm.edges:
            if e.is_manifold and e.calc_face_angle(0.0) > math.radians(40):
                e.smooth = False
        bmesh.ops.translate(self.bm, verts=self.bm.verts, vec=-self.origin)
        me = bpy.data.meshes.new(self.name)
        self.bm.normal_update()
        self.bm.to_mesh(me)
        self.bm.free()
        ob = bpy.data.objects.new(self.name, me)
        ob.location = self.origin
        col.objects.link(ob)
        for s in self.SLOTS:
            me.materials.append(MAT[s])
        ob[tag] = True
        return ob


SINK = 6.0


def inside(pts, x, y):
    hit = False
    for (xa, ya), (xb, yb) in zip(pts, pts[1:] + pts[:1]):
        if (ya > y) != (yb > y) and x < (xb - xa) * (y - ya) / (yb - ya) + xa:
            hit = not hit
    return hit


def rooftop_plant(b, pts, z, area):
    """Air handlers on a flat roof: one per 250 m2 (at most two), along the building's long
    axis, squared to its longest wall."""
    count = min(2, int(area // 250))
    if not count:
        return
    (xa, ya), (xb, yb) = max(zip(pts, pts[1:] + pts[:1]), key=lambda e: math.dist(*e))
    rot = math.atan2(yb - ya, xb - xa)
    cx, cy = centroid(pts)
    along = math.sqrt(area) * 0.3
    for k in range(count):
        t = (k - (count - 1) / 2) * along
        x, y = cx + math.cos(rot) * t, cy + math.sin(rot) * t
        if inside(pts, x, y):
            b.box(x, y, z, 2.4, 1.5, 1.1, 'concrete', rot=rot)
TOPS = {}     # facility id -> (x, y, z) of the highest point, for label anchors
BASES = {}    # facility id -> (x, y, z) of the ground at the building's base
MODELLED = set()   # OSM building ids drawn by a facility model rather than as a plain prism


def register(fid, x, y, base_z, top_z, b=None):
    BASES[fid] = (x, y, base_z)
    TOPS[fid] = (x, y, top_z)
    if b is not None and not b.origin.length:
        b.origin = Vector((x, y, base_z))


def dome_facility(b, fid, x, y, g, drum_r, drum_h, dome_r, drum_mat, dome_mat, shutter_az, shutter_w,
                  catwalk=False, seam=True):
    b.cyl(x, y, g - SINK, drum_r, drum_h + SINK, drum_mat)
    z = g + drum_h
    if seam:
        b.cyl(x, y, z - 0.25, drum_r + 0.08, 0.5, 'dark', smooth=False)
    if catwalk:
        b.ring(x, y, z - 0.3, drum_r - 0.1, drum_r + 1.5, 0.3, 'concrete')
        b.ring(x, y, z, drum_r + 1.38, drum_r + 1.5, 1.1, 'white')
    if dome_r < drum_r - 0.05:
        b.cyl(x, y, z, dome_r + 0.05, 0.6, drum_mat)
        z += 0.6
    b.sphere_cap(x, y, z, dome_r, dome_mat)
    b.shutter(x, y, z, dome_r, shutter_az, shutter_w, 'shutter')
    register(fid, x, y, g, z + dome_r + 0.6, b)


def ball_dome(b, x, y, z_base, R, below_deg, mat, shutter_az, shutter_w, shutter_mat, rails=True, over_deg=120.0):
    """A dome that continues below its equator (Keck, CFHT, Gemini): sphere of radius R whose
    lowest ring, below_deg under the equator, sits on z_base. The closed shutter runs from that
    ring over the top; with rails=True its two arch girders run on down to the base on the far
    side. Returns the sphere's centre height."""
    zc = z_base + R * math.sin(math.radians(below_deg))
    b.sphere_cap(x, y, zc, R, mat, bottom_deg=-below_deg)
    b.shutter(x, y, zc, R, shutter_az, shutter_w, shutter_mat, from_deg=-below_deg, over_deg=over_deg,
              rail_to=180.0 + below_deg if rails else None, rail_w=1.0 if rails else 0.6,
              rail_lift=0.7 if rails else 0.25)
    return zc


def build_facilities():
    """Telescope enclosures at real dimensions (OSM footprints, published sizes)."""
    # Keck I and II: 30 m tall (OSM), 34 m across: near-spherical white domes, continuing 23 deg
    # below the equator, on a white base ring over the cinder-coloured lower building; the closed
    # shutter (about 0.43 of the dome's width) rides on two arch girders that run base to base
    for fid, osm_id, fb in (('keck1', 413991276, (19.82601, -155.47471)), ('keck2', 991960833, (19.82663, -155.47423))):
        pts = osm_building(osm_id)
        x, y = centroid(pts)
        R = eq_radius(pts)
        below = 23.0
        rd = R * math.cos(math.radians(below)) + 0.3
        base_h = 30.0 - R * (1 + math.sin(math.radians(below)))
        g = ground_under(ring_pts(x, y, R * 0.9))
        b = Builder(fid)
        register(fid, x, y, g, g + 30.6, b)
        b.cyl(x, y, g - SINK, rd, base_h - 2.5 + SINK, 'cinderwall')
        b.cyl(x, y, g + base_h - 2.5, rd, 2.5, 'drum')
        ball_dome(b, x, y, g + base_h, R, below, 'dome', 200, 0.75 * R, 'shutter')
        b.finish()
        MODELLED.add(osm_id)

    # Subaru (subarutelescope.org: 43 m high, 40 m base diameter, aluminium outer wall): a white
    # fixed base 12.5 m high with the catwalk round its top, the rotating enclosure's darker
    # louvred lower ring, then the narrower faceted upper enclosure in bright aluminium, with the slit housing
    # standing proud up its front and on along the roof; the white lift tower on the north tab
    pts = osm_building(48029294)
    x, y = centroid(pts)
    r = 20.0
    g = ground_under(ring_pts(x, y, r * 0.9))
    b = Builder('subaru')
    register('subaru', x, y, g, g + 43.0, b)
    b.cyl(x, y, g - SINK, r, 12.5 + SINK, 'drum')                                 # fixed base
    b.ring(x, y, g + 12.2, r - 0.1, r + 1.8, 0.3, 'concrete')                    # catwalk
    b.ring(x, y, g + 12.5, r + 1.7, r + 1.8, 1.1, 'aluminium')                   # its railing
    b.cyl(x, y, g + 12.5, r + 0.2, 8.5, 'louvre')                                # rotating, lower ring
    b.cyl(x, y, g + 21.0, r + 0.2, 0.2, 'roof', smooth=False)
    door_az = 170.0
    a0 = math.radians(90.0 - door_az)
    up_r = 16.6                                                                  # 32 m across the flats
    up = [(x + up_r * math.cos(a0 + math.radians(15 + 30 * k)), y + up_r * math.sin(a0 + math.radians(15 + 30 * k)))
          for k in range(12)]
    b.prism(up, g + 21.0, g + 40.5, 'aluminium')                                 # upper enclosure
    d = Vector((math.cos(a0), math.sin(a0), 0))
    apo = up_r * math.cos(math.radians(15))
    rot = math.atan2(d.y, d.x)
    b.box(x + d.x * (apo + 0.5), y + d.y * (apo + 0.5), g + 21.0, 3.0, 10.0, 22.0, 'aluminium', rot=rot)   # slit housing
    b.box(x + d.x * (apo - 12.0), y + d.y * (apo - 12.0), g + 40.5, 28.0, 10.0, 2.5, 'aluminium', rot=rot)  # over the roof
    far = max(pts, key=lambda q: math.hypot(q[0] - x, q[1] - y))                  # the tab on the footprint
    ta = math.atan2(far[1] - y, far[0] - x)
    b.box(x + math.cos(ta) * (r + 2.2), y + math.sin(ta) * (r + 2.2), g - SINK, 5.0, 6.0, 22.0 + SINK, 'building', rot=ta)
    b.finish()
    MODELLED.add(48029294)

    # Gemini North: bare aluminium dome, continuing 23 deg below its equator, with two horizontal
    # joints round it and the arch girders of its closed shutter; on a white drum (vent gates
    # closed, flush) with a walkway at the dome's base; top 45 m above the ground
    pts = osm_building(1107353446)
    x, y = centroid(pts)
    R = eq_radius(pts)                      # the footprint traces the dome, wider than its drum
    below = 23.0
    rd = R * math.cos(math.radians(below)) + 0.2
    g = ground_under(ring_pts(x, y, R * 0.9))
    b = Builder('gemini-north')
    drum_h = 16.5
    register('gemini-north', x, y, g, g + drum_h + R * (1 + math.sin(math.radians(below))) + 0.8, b)
    b.cyl(x, y, g - SINK, rd, drum_h + SINK, 'drum')
    b.ring(x, y, g + drum_h - 0.3, rd - 0.1, rd + 1.4, 0.3, 'concrete')
    b.ring(x, y, g + drum_h, rd + 1.3, rd + 1.4, 1.1, 'white')
    zc = ball_dome(b, x, y, g + drum_h, R, below, 'silver', 160, 0.42 * R, 'silver')
    for el, h in ((4.0, 0.6), (20.0, 0.5)):
        b.cyl(x, y, zc + R * math.sin(math.radians(el)) - h / 2, R * math.cos(math.radians(el)) + 0.04, h, 'dark', smooth=False)
    b.finish()
    MODELLED.add(1107353446)

    # CFHT (fact sheet: dome 32 m across, building 38 m high): a white dome continuing 26 deg below
    # its equator on a short base ring, over a white ribbed drum with the catwalk 3.6 m below its top
    pts = osm_building(48029282)
    x, y = centroid(pts)
    R = 16.0
    below = 26.0
    rd = R * math.cos(math.radians(below)) + 0.2
    g = ground_under(ring_pts(x, y, R * 0.9))
    drum_h = 38.0 - 1.3 - R * (1 + math.sin(math.radians(below)))
    b = Builder('cfht')
    register('cfht', x, y, g, g + 38.6, b)
    b.cyl(x, y, g - SINK, rd, drum_h + SINK, 'drum')
    b.ring(x, y, g + drum_h - 3.9, rd - 0.1, rd + 1.7, 0.3, 'concrete')
    b.ring(x, y, g + drum_h - 3.6, rd + 1.6, rd + 1.7, 1.1, 'white')
    b.cyl(x, y, g + drum_h, rd + 0.15, 1.3, 'drum')
    ball_dome(b, x, y, g + drum_h + 1.3, R, below, 'dome', 150, 0.72 * R, 'shutter', rails=False, over_deg=118.0)
    b.finish()
    MODELLED.add(48029282)

    # UH 2.2 m: white dome on its round building (20 m overall)
    pts = osm_building(48029297)
    x, y = centroid(pts)
    r = eq_radius(pts)
    g = ground_under(ring_pts(x, y, r * 0.9))
    b = Builder('uh88')
    dome_facility(b, 'uh88', x, y, g, r, 10.0, r - 2.2, 'drum', 'dome', shutter_az=140, shutter_w=0.36 * (r - 2.2), catwalk=True)
    b.finish()
    MODELLED.add(48029297)

    # IRTF: a silver dome on a short silver drum, centred on the flat roof of its white building,
    # a 36 x 33 m chamfered square in OSM, 5 m high (dome about 17 m across, from photographs)
    pts = osm_building(48029285)
    x, y = centroid(pts)
    g_low = ground_under(pts, low=True)
    g = ground_under(pts)
    b = Builder('irtf')
    b.prism(pts, g_low - SINK, g + 5.0, 'building', parapet=True)
    dome_facility(b, 'irtf', x, y, g + 4.3, 8.4, 3.7, 8.4, 'silver', 'silver', shutter_az=190, shutter_w=0.38 * 8.4)
    BASES['irtf'] = (x, y, g)
    b.finish()
    MODELLED.add(48029285)

    # UKIRT: dome on the cylindrical tower at the round west end of its footprint (the rest of
    # the footprint is its low building)
    fx, fy, fr = circle_fit(osm_building(48029295))
    g = ground_under(ring_pts(fx, fy, 9.0))
    b = Builder('ukirt')
    dome_facility(b, 'ukirt', fx, fy, g, fr, 13.0, fr, 'drum', 'dome', shutter_az=210, shutter_w=0.36 * fr)
    b.finish()

    # UH 0.6 m: a small dome
    pts = osm_building(48029300)
    x, y = centroid(pts)
    r = eq_radius(pts)
    g = ground_under(ring_pts(x, y, r))
    b = Builder('uh06')
    dome_facility(b, 'uh06', x, y, g, r, 2.6, r, 'drum', 'dome', shutter_az=180, shutter_w=0.36 * r, seam=False)
    b.finish()
    MODELLED.add(48029300)

    # JCMT: the co-rotating carousel in the valley, six storeys, with its flat membrane front
    pts = osm_building(48029286)
    x, y = centroid(pts)
    g_low = ground_under(pts, low=True)
    g = ground_under(pts)
    b = Builder('jcmt')
    jx, jy, jr = circle_fit(pts)
    b.prism(pts, g_low - SINK, g + 3.5, 'building')                               # fixed plinth
    b.cyl(jx, jy, g + 3.5, jr - 1.2, 0.6, 'dark', smooth=False)                   # the joint it turns on
    b.cyl(jx, jy, g + 4.1, jr - 0.9, 19.9, 'white')                               # co-rotating carousel
    b.cyl(jx, jy, g + 24.0, jr - 0.5, 1.0, 'white', smooth=False)                 # cornice
    front = Vector((math.sin(math.radians(205)), math.cos(math.radians(205)), 0))
    r = jr - 0.9
    b.box(jx + front.x * (r - 0.4), jy + front.y * (r - 0.4), g + 5.0, 1.2, r * 1.1, 18.0, 'shutter',
          rot=math.atan2(front.y, front.x))
    register('jcmt', x, y, g, g + 25.0, b)
    b.finish()
    MODELLED.add(48029286)

    # SMA: eight 6 m dishes on their pads, stowed at the zenith, and the hangar
    b = Builder('sma')
    pads = [b2 for b2 in osm['buildings'] if b2.get('name') == 'Submillimeter Array' and b2.get('man_made') == 'telescope']
    pad_xy = []
    for p in pads:
        pts = [ll2xy(*q) for q in p['pts']][:-1]
        cx, cy = centroid(pts)
        pad_xy.append((cx, cy))
        g = ground_under(ring_pts(cx, cy, 3.2))
        b.cyl(cx, cy, g - 1.0, 3.3, 1.3, 'concrete', seg=32, smooth=False)
        b.cyl(cx, cy, g + 0.3, 1.5, 0.08, 'white', seg=32, smooth=False)        # white centre disc
        MODELLED.add(p['id'])
    ants = []
    for t in osm['telescopes']:
        if t.get('kind') == 'radio':
            ax, ay = ll2xy(t['lat'], t['lon'])
            near = min(pad_xy, key=lambda q: math.hypot(q[0] - ax, q[1] - ay))
            if math.hypot(near[0] - ax, near[1] - ay) < 8:
                ax, ay = near
            if all(math.hypot(ax - q[0], ay - q[1]) > 6 for q in ants):
                ants.append((ax, ay))
    hx, hy = centroid(osm_building(1342548898))
    ants = sorted(ants, key=lambda q: math.hypot(q[0] - hx, q[1] - hy))[:8]
    # parked facing north, low, the way every daytime frame of the Subaru catwalk SW camera shows
    # them: dish (f/D 0.4) in front of the receiver cabin that sits between its elevation bearings
    park_az, park_el = 20.0, 15.0
    pv = Vector((math.sin(math.radians(park_az)), math.cos(math.radians(park_az)), 0))
    for ax, ay in ants:
        g = ground_under(ring_pts(ax, ay, 2.5)) + 0.3
        b.cyl(ax, ay, g, 1.2, 1.6, 'gate', seg=24)                                         # pedestal
        b.box(ax, ay, g + 1.6, 3.0, 2.8, 3.0, 'white', rot=math.atan2(pv.y, pv.x))        # receiver cabin
        b.dish(ax + pv.x * 1.9, ay + pv.y * 1.9, g + 4.0, 6.0, 0.95, 'white', elev_deg=park_el, az_deg=park_az)
    sx, sy = centroid(pad_xy[:8]) if len(pad_xy) > 2 else (hx, hy)
    register('sma', hx, hy, ground_under(osm_building(1342548898)), ground_under(osm_building(1342548898)) + 15.0)
    b.finish()

    # every other building footprint: extruded to its tagged height
    b = Builder('buildings')
    for bd in osm['buildings']:
        if bd['id'] in MODELLED:
            continue
        pts = [ll2xy(*q) for q in bd['pts']]
        pts = pts[:-1] if pts[0] == pts[-1] else pts
        cx, cy = centroid(pts)
        if math.hypot(cx - CX, cy - CY) > R0:
            continue
        h = float(bd.get('height') or 0) or 3.6 * float(bd.get('building_levels') or 0) or 5.0
        if bd['id'] == 48029298:   # Keck's connecting building sits low between the domes
            h = 6.0
        g_low = ground_under(pts, low=True)
        g = ground_under(pts)
        area = 0.5 * abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1])))
        if bd['id'] == 48029298:   # Keck: walls painted to match the cinder, white fascia
            b.prism(pts, g_low - SINK, g + h, 'cinderwall', roof_mat='roofdark', parapet=True, rim_mat='white')
            continue
        b.prism(pts, g_low - SINK, g + h, 'building', parapet=area > 30)
        rooftop_plant(b, pts, g + h - 0.7, area)
    b.finish('building')


t = time.perf_counter()
build_facilities()
TIMES['facilities'] = time.perf_counter() - t
SUMMIT_XY = ll2xy(19.8207, -155.4681)   # the summit cone stays in the picture
HULL, SUMMIT_FADE, LOCATOR_FADE, LAND_FADE, HULL_D = build_fade([(v[0], v[1]) for v in BASES.values()] + [SUMMIT_XY])
set_fade(LAND_FADE)
t = time.perf_counter()
terrain, N_QUADS = build_terrain(2 if PREVIEW and not PREVIEW_FULL else 1)
TIMES['terrain'] = time.perf_counter() - t

# ---------------------------------------------------------------- cameras (poses)
FALLBACK_HEIGHT = {'subaru': 32, 'cfht': 22, 'gemini-north': 14, 'irtf': 6, 'keck1': 12, 'keck2': 14, 'ukirt': 14,
                   'uh88': 12, 'sma': 8, 'jcmt': 20}


def camera_pose(row):
    if 'lat' not in row or 'lon' not in row:
        return None
    x, y = ll2xy(float(row['lat']), float(row['lon']))
    kind = row.get('kind') or 'fixed'
    bearing = row.get('bearing_deg')
    if row.get('group') == 'sky' or row.get('direction') == 'Up':
        kind, bearing = 'allsky', None
    g = zloc(x, y)
    z = g + FALLBACK_HEIGHT.get(row.get('facility'), 8)
    if row.get('elevation_m') is not None and 0 <= float(row['elevation_m']) - Z0 - g <= 45:
        z = float(row['elevation_m']) - Z0
    return dict(id=row['id'], facility=row.get('facility'), kind=kind, group=row.get('group'),
                bearing=None if bearing is None else float(bearing), hfov=float(row.get('hfov_deg') or 60),
                x=x, y=y, z=z)


poses = [p for p in (camera_pose(r) for r in cam_rows) if p]

# ---------------------------------------------------------------- lights, world, cameras
sun_d = bpy.data.lights.new('key', 'SUN')
sun_d.angle = math.radians(0.53)   # the Sun's real disc: crisp penumbrae in thin air
sun = bpy.data.objects.new('key', sun_d)
col.objects.link(sun)
rim_d = bpy.data.lights.new('rim', 'SUN')
rim_d.angle = math.radians(10)
rim_d.use_shadow = False
rim = bpy.data.objects.new('rim', rim_d)
col.objects.link(rim)

world = bpy.data.worlds.new('sky')
scene.world = world
_use_nodes(world)
wg = Graph(world)
bg = wg.nd['Background']
sky = wg.nd.new('ShaderNodeTexSky')
sky.sky_type = 'MULTIPLE_SCATTERING'
for attr, val in (('sun_disc', False), ('altitude', 4200.0), ('air_density', 1.0), ('aerosol_density', 0.6), ('ozone_density', 1.0)):
    try:
        setattr(sky, attr, val)
    except Exception:
        pass
hsv = wg.nd.new('ShaderNodeHueSaturation')   # tame the sky's blue so white domes stay white
hsv.inputs['Saturation'].default_value = 0.45
wg.ln.new(sky.outputs['Color'], hsv.inputs['Color'])
night = wg.nd.new('ShaderNodeRGB')
mixw = wg.nd.new('ShaderNodeMix')
mixw.data_type = 'RGBA'
wg.ln.new(hsv.outputs['Color'], sock(mixw, 'A', 'RGBA'))
# night sky: 2.2x brighter at the horizon than overhead (airglow), 8% below it (the island at
# night), so slopes facing the sky and slopes facing away no longer get the same light
_dz = wg.node('ShaderNodeSeparateXYZ')
wg.ln.new(wg.node('ShaderNodeTexCoord').outputs['Generated'], _dz.inputs[0])
_sky_k = wg.math('MULTIPLY', wg.mrange(_dz.outputs['Z'], 0.0, 0.5, 2.2, 1.0, smooth=True),
                 wg.mrange(_dz.outputs['Z'], -0.08, 0.0, 0.08, 1.0, smooth=True))
_night = wg.node('ShaderNodeVectorMath')
_night.operation = 'SCALE'
wg.ln.new(night.outputs[0], _night.inputs[0])
wg.ln.new(_sky_k, _night.inputs['Scale'])
wg.ln.new(_night.outputs[0], sock(mixw, 'B', 'RGBA'))
wg.ln.new(sock(mixw, 'Result', 'RGBA', True), bg.inputs['Color'])


def aim(obj, alt, az):
    s = Vector((math.sin(math.radians(az)) * math.cos(math.radians(alt)),
                math.cos(math.radians(az)) * math.cos(math.radians(alt)), math.sin(math.radians(alt))))
    obj.rotation_mode = 'QUATERNION'
    obj.rotation_quaternion = s.to_track_quat('Z', 'Y')


def sun_colour(alt):
    warm = max(0.0, min(1.0, (20.0 - alt) / 18.0))
    return (1.0, 0.96 - 0.36 * warm, 0.92 - 0.62 * warm)


def light_state(name, view_az):
    st = STATES.get(name, {})
    aim(rim, 12.0, (view_az + 180) % 360)
    if 'sun' in st:
        alt, az = st['sun']
        aim(sun, alt, az)
        sun_d.color = sun_colour(alt)
        low = alt < 10
        sun_d.energy = 5.0 if low else 6.0
        sky.sun_elevation = math.radians(max(alt, 0.5))
        sky.sun_rotation = math.radians((90 - az) % 360)   # Blender's sky: rotation from +X counter-clockwise
        sock(mixw, 'Factor', 'VALUE').default_value = 0.0
        bg.inputs['Strength'].default_value = SKY_FILL   # no boost at low sun: white domes keep its warmth
        rim_d.color = (0.78, 0.84, 1.0)
        rim_d.energy = 0.45 if low else 0.3
        scene.view_settings.exposure = st.get('exposure', 0.45 if low else -0.15)
    elif 'moon' in st:
        alt, az = st['moon']
        aim(sun, alt, az)
        sun_d.color = (0.80, 0.86, 1.0)
        sun_d.energy = 0.32
        sock(mixw, 'Factor', 'VALUE').default_value = 1.0
        night.outputs[0].default_value = (0.020, 0.026, 0.045, 1)
        bg.inputs['Strength'].default_value = 1.0
        rim_d.color = (0.6, 0.7, 1.0)
        rim_d.energy = 0.06
        scene.view_settings.exposure = 2.1
    else:   # dark night: starlight and airglow only, no invented lights
        sun_d.energy = 0.0
        sock(mixw, 'Factor', 'VALUE').default_value = 1.0
        night.outputs[0].default_value = (0.012, 0.016, 0.028, 1)
        bg.inputs['Strength'].default_value = 1.0
        rim_d.color = (0.6, 0.7, 1.0)
        rim_d.energy = 0.035
        scene.view_settings.exposure = 3.4


def make_cam(name, lens=None, ortho=None):
    cd = bpy.data.cameras.new(name)
    cd.clip_start, cd.clip_end = 5, 40000
    cd.sensor_fit = 'HORIZONTAL'
    cd.sensor_width = 36.0
    if ortho:
        cd.type = 'ORTHO'
        cd.ortho_scale = ortho
    else:
        cd.lens = lens
    co = bpy.data.objects.new(name, cd)
    col.objects.link(co)
    return co


CENTER_Z = float(np.median(elev(CX + np.linspace(-300, 300, 25), CY + np.linspace(-300, 300, 25)) - Z0))
RING = None


def view_dir(az, el):
    return Vector((math.sin(math.radians(az)) * math.cos(math.radians(el)),
                   math.cos(math.radians(az)) * math.cos(math.radians(el)), math.sin(math.radians(el))))


def fade_contour(level, n_dir=180):
    """Points where the terrain's opacity falls to `level`, marching out from the hull centre."""
    cx, cy = centroid(HULL)
    x0, y0, size = FADE_BOX
    m = SUMMIT_FADE.shape[0]
    out = []
    for a in np.linspace(0, 2 * math.pi, n_dir, endpoint=False):
        dist = 0.0
        while dist < R1:
            x, y = cx + dist * math.cos(a), cy + dist * math.sin(a)
            i = min(max(int((x - x0) / size * m), 0), m - 1)
            j = min(max(int((y - y0) / size * m), 0), m - 1)
            if SUMMIT_FADE[j, i] < level:
                break
            dist += 4.0
        out.append(Vector((x, y, zloc(x, y))))
    return out


def frame_hero(cam, az, el, lens, w, h):
    """Fit the terrain's half-faded ring to the frame width, its near side to the bottom edge,
    so the left and right edges dissolve into the page and the sky above stays empty."""
    global RING
    vd = view_dir(az, el)
    cam.data.lens = lens
    cam.rotation_mode = 'QUATERNION'
    cam.rotation_quaternion = (-vd).to_track_quat('-Z', 'Y')
    RING = fade_contour(0.5)
    scene.render.resolution_x, scene.render.resolution_y = w, h
    target = Vector((CX, CY, CENTER_Z))
    dist = 2500.0
    right = cam.rotation_quaternion @ Vector((1, 0, 0))
    up = cam.rotation_quaternion @ Vector((0, 1, 0))
    for _ in range(40):
        cam.location = target + dist * vd
        bpy.context.view_layer.update()
        pts = [world_to_camera_view(scene, cam, q) for q in RING]
        x0, x1 = min(q.x for q in pts), max(q.x for q in pts)
        y0, y1 = min(q.y for q in pts), max(q.y for q in pts)
        width_m = dist * 36.0 / lens
        target += right * ((x0 + x1) / 2 - 0.5) * width_m + up * (y0 - 0.0) * width_m * h / w
        dist *= max((x1 - x0) / 1.04, (y1 - y0) / (1.0 - SKY))
    cam.location = target + dist * vd
    bpy.context.view_layer.update()
    pts = [world_to_camera_view(scene, cam, q) for q in RING]
    set_beyond(dist + BEYOND[0], dist + BEYOND[1])
    return target, dist, 1 - max(q.y for q in pts)


def orbit_pose(cam, az, el, lens, w, h, center, dist, shift_x, shift_y):
    """Camera on an orbit: dist metres from center, looking at it from azimuth az at elevation
    el, its frame moved right and up by shift_x and shift_y (fractions of the width, Blender's
    lens shift)."""
    vd = view_dir(az, el)
    cam.data.lens = lens
    cam.data.shift_x = shift_x
    cam.data.shift_y = shift_y
    cam.rotation_mode = 'QUATERNION'
    cam.rotation_quaternion = (-vd).to_track_quat('-Z', 'Y')
    cam.location = center + dist * vd
    scene.render.resolution_x, scene.render.resolution_y = w, h
    bpy.context.view_layer.update()
    set_beyond(dist + BEYOND[0], dist + BEYOND[1])


def ring_box(cam):
    """The summit area's half-faded ring in the frame: x0, x1, y0, y1 (0 to 1, y up)."""
    pts = [world_to_camera_view(scene, cam, q) for q in RING]
    return min(q.x for q in pts), max(q.x for q in pts), min(q.y for q in pts), max(q.y for q in pts)


hero = make_cam('hero', lens=VIEW['lens_mm'])
top = make_cam('top', ortho=LOC_SPAN)
top.location = (CX, CY, 3000.0)

r = scene.render
r.film_transparent = True
r.image_settings.file_format = 'PNG'
r.image_settings.color_mode = 'RGBA'
r.image_settings.color_depth = '16'
r.image_settings.compression = 15
r.dither_intensity = 0.0
scene.view_settings.view_transform = 'AgX'
scene.view_settings.look = 'AgX - Medium High Contrast'


def use_cycles(samples, denoise=True):
    r.engine = 'CYCLES'
    cy = scene.cycles
    prefs = bpy.context.preferences.addons['cycles'].preferences
    for backend in ('OPTIX', 'CUDA'):
        try:
            prefs.compute_device_type = backend
            prefs.get_devices()
            break
        except TypeError:
            continue
    for d in prefs.devices:
        d.use = d.type != 'CPU'
    cy.device = 'GPU'
    cy.samples = samples
    cy.use_adaptive_sampling = True
    cy.adaptive_threshold = 0.015
    cy.use_denoising = denoise
    try:
        cy.denoiser = 'OPTIX'
    except TypeError:
        cy.denoiser = 'OPENIMAGEDENOISE'
    cy.max_bounces, cy.diffuse_bounces, cy.glossy_bounces = 6, 3, 3
    cy.transmission_bounces, cy.transparent_max_bounces = 2, 4
    cy.caustics_reflective = cy.caustics_refractive = False
    cy.filter_width = 1.15
    cy.use_light_tree = True


def set_contour_width(cam, w):
    """Tell the terrain shader the size of an output pixel on the ground (see terrain_material)."""
    nodes = MAT['cinder'].node_tree.nodes
    if cam.data.type == 'ORTHO':
        nodes['px-a'].outputs[0].default_value, nodes['px-b'].outputs[0].default_value = cam.data.ortho_scale / w, 0.0
    else:
        nodes['px-a'].outputs[0].default_value = 0.0
        nodes['px-b'].outputs[0].default_value = cam.data.sensor_width / cam.data.lens / w


def render(cam, w, h, path, out_w=None):
    """Render at w x h; out_w is the width the image will be shown at (contour widths)."""
    set_contour_width(cam, out_w or w)
    scene.camera = cam
    r.resolution_x, r.resolution_y = w, h
    r.filepath = path
    t = time.perf_counter()
    bpy.ops.render.render(write_still=True)
    return time.perf_counter() - t


def aux_pass(cam, w, h, path, holdout_buildings=False):
    """Render the auxiliary fade pass (see aux_material), linear, few samples."""
    terrain.data.materials[0] = MAT['aux-ground']
    saved = {}
    for ob in col.objects:
        if ob.get('facility') or ob.get('building'):
            saved[ob.name] = list(ob.data.materials)
            for k in range(len(ob.data.materials)):
                ob.data.materials[k] = MAT['aux-building']
            ob.is_holdout = holdout_buildings
    vs = scene.view_settings
    vt, lk, ex = vs.view_transform, vs.look, vs.exposure
    vs.view_transform, vs.look, vs.exposure = 'Raw', 'None', 0.0
    cy = scene.cycles
    s, dn = cy.samples, cy.use_denoising
    cy.samples, cy.use_denoising = 16, False
    secs = render(cam, w, h, path)
    cy.samples, cy.use_denoising = s, dn
    vs.view_transform, vs.look, vs.exposure = vt, lk, ex
    terrain.data.materials[0] = MAT['cinder']
    for ob in col.objects:
        if ob.name in saved:
            for k, m in enumerate(saved[ob.name]):
                ob.data.materials[k] = m
            ob.is_holdout = False
    return secs


def read_rgba(path):
    probe = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height',
                            '-of', 'csv=p=0', path], capture_output=True, text=True, check=True).stdout
    w, h = (int(v) for v in probe.strip().split(','))
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', path, '-f', 'rawvideo', '-pix_fmt', 'rgba64le', '-'],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, '<u2').reshape(h, w, 4).astype(np.float32) / 65535.0


def write_rgba(path, a):
    """8-bit RGBA PNG, rounded here so nothing downstream dithers the alpha."""
    h, w = a.shape[:2]
    raw = (np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8).tobytes()
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgba', '-s', f'{w}x{h}', '-i', '-',
                    '-frames:v', '1', path], input=raw, check=True)


def edge_ramp(w, h, side=0.16, top=None, bottom=0.30):
    """Soft edges, so the image never ends in a line: the hero's land runs off the left and right
    and its foot dissolves into the page above the title. top = (row, width) also fades the top
    and bottom = (row, width) a band ending at that row (both as fractions of the height)."""
    x = (np.arange(w) + 0.5) / w
    y = (np.arange(h) + 0.5) / h
    sx = ease(np.minimum(x, 1 - x) / side)
    if isinstance(bottom, tuple):
        sy = ease((bottom[0] - y) / bottom[1])
    else:
        sy = ease((1 - y) / bottom)
    if top:
        sy = sy * ease((y - top[0]) / top[1])
    return sy[:, None] * sx[None, :]


LOC_EDGES = dict(side=0.08, top=(0.10, 0.08), bottom=(0.88, 0.08))   # the page shows rows 10 to 88 (locator.html)


PAGE = np.array([7, 8, 11], np.float32) / 255   # the site's background, #07080B


def downsample(c, k):
    """Average k x k blocks of straight-alpha RGBA, weighting colour by alpha."""
    if k == 1:
        return c
    h, w = c.shape[0] // k, c.shape[1] // k
    pm = np.concatenate([c[:h * k, :w * k, :3] * c[:h * k, :w * k, 3:], c[:h * k, :w * k, 3:]], -1)
    pm = pm.reshape(h, k, w, k, 4).mean((1, 3))
    a = pm[..., 3:]
    pm[..., :3] = np.where(a > 1e-6, pm[..., :3] / np.maximum(a, 1e-6), 0.0)
    return pm


def with_fade(color_png, aux_png, out_png, edges=True, down=1, **ramp):
    """alpha = render alpha x the terrain fade (aux red) x soft image edges, averaged down by
    `down` (supersampling).
    Alpha is quantized to 64 steps (1.6% opacity each, invisible over the dark page): a
    smooth gradient whose contours follow the terrain costs WebP's lossless alpha dearly.
    Colour under nearly transparent pixels is flattened to the page colour for the same reason."""
    c = read_rgba(color_png)
    c[..., 3] *= read_rgba(aux_png)[..., 0]
    if edges:
        c[..., 3] *= edge_ramp(c.shape[1], c.shape[0], **ramp)
    c = downsample(c, down)
    c[..., 3] = np.round(c[..., 3] * 64) / 64
    w = np.clip(c[..., 3:] / 0.04, 0, 1)
    c[..., :3] = c[..., :3] * w + PAGE * (1 - w)
    write_rgba(out_png, c)


def mask_from_aux(aux_png, out_png, w, h):
    graph = ('[0:v]format=rgba,split=3[a][b][c];[a]extractplanes=r[r];[b]extractplanes=g[g];[c]alphaextract[al];'
             '[r][g]blend=all_mode=multiply[rg];[rg][al]blend=all_mode=multiply[m];'
             f'color=white:s={w}x{h},format=rgba[wh];[wh][m]alphamerge,format=rgba')
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', aux_png, '-filter_complex', graph, '-frames:v', '1', out_png],
                   check=True)


def webp(src, dst, quality=80, scale=None, lossless=False):
    cmd = ['ffmpeg', '-y', '-v', 'error', '-i', src]
    if scale:   # downscaled copies get a light unsharp mask back
        cmd += ['-vf', f'scale={scale[0]}:{scale[1]}:flags=lanczos,unsharp=5:5:0.45:5:5:0']
    if lossless:
        cmd += ['-c:v', 'libwebp', '-lossless', '1', '-pix_fmt', 'bgra', '-compression_level', '6']
    else:
        cmd += ['-c:v', 'libwebp', '-pix_fmt', 'yuva420p', '-q:v', str(quality), '-compression_level', '6',
                '-preset', 'photo']
    subprocess.run(cmd + [dst], check=True)
    return os.path.getsize(dst)


def webp_budget(src, dst, budget, scale=None, q0=82):
    """Highest quality (in steps of 4) that keeps the file under budget bytes."""
    q = q0
    size = webp(src, dst, q, scale)
    while size > budget and q > 44:
        q -= 4
        size = webp(src, dst, q, scale)
    return size, q


# ---------------------------------------------------------------- previews
def _smooth(values, peak=False):
    """Circular 1-4-6-4-1 smoothing; with peak, of each value's larger neighbour first, so a
    distance rarely falls under what its azimuth needs."""
    n = len(values)
    peak = [max(values[(i + k) % n] for k in (-1, 0, 1)) for i in range(n)] if peak else list(values)
    return [sum(w * peak[(i + k) % n] for k, w in zip(range(-2, 3), (1, 4, 6, 4, 1))) / 16 for i in range(n)]


def orbit_table():
    """The orbit's centre (the buildings' centroid) and, for each of the ORBIT_N azimuths, the
    camera distance and lens shift that frame the buildings (see ORBIT_N)."""
    pts = [Vector(v) for v in BASES.values()] + [Vector(v) for v in TOPS.values()]
    center = Vector((sum(p.x for p in pts) / len(pts), sum(p.y for p in pts) / len(pts), CENTER_Z))
    azs = [(VIEW['az'] + i * 360.0 / ORBIT_N) % 360 for i in range(ORBIT_N)]

    def box():
        q = [world_to_camera_view(scene, hero, p) for p in pts]
        return min(v.x for v in q), max(v.x for v in q), min(v.y for v in q), max(v.y for v in q)

    def fit(az, test):
        lo, hi = 300.0, 8000.0
        for _ in range(30):
            mid = (lo + hi) / 2
            orbit_pose(hero, az, VIEW['el'], VIEW['lens_mm'], HERO_W, HERO_H, center, mid, 0.0, 0.0)
            lo, hi = (lo, mid) if test(*box()) else (mid, hi)
        return hi

    dist = _smooth([max(fit(az, lambda x0, x1, y0, y1: x1 - x0 <= FIT_W),
                        fit(az, lambda x0, x1, y0, y1: y1 - y0 <= FIT_H)) for az in azs], peak=True)
    sx, sy = [], []
    for az, d in zip(azs, dist):
        orbit_pose(hero, az, VIEW['el'], VIEW['lens_mm'], HERO_W, HERO_H, center, d, 0.0, 0.0)
        x0, x1, y0, y1 = box()
        sx.append((x0 + x1) / 2 - 0.5)
        sy.append((y1 - FIT_TOP) * HERO_H / HERO_W)
    sx, sy = _smooth(sx), _smooth(sy)
    return center, [dict(az=az, dist=d, sx=a, sy=b) for az, d, a, b in zip(azs, dist, sx, sy)]


def pose_orbit(o, w=HERO_W, h=HERO_H):
    orbit_pose(hero, o['az'], VIEW['el'], VIEW['lens_mm'], w, h, ORBIT_CENTER, o['dist'], o['sx'], o['sy'])


def orbit_at(az):
    """The orbit's pose at any azimuth, between its two nearest entries."""
    f = ((az - VIEW['az']) % 360) / (360.0 / ORBIT_N)
    i = int(f) % ORBIT_N
    j, t = (i + 1) % ORBIT_N, f - int(f)
    a, b = ORBIT[i], ORBIT[j]
    return dict(az=az % 360, **{k: a[k] + (b[k] - a[k]) * t for k in ('dist', 'sx', 'sy')})


if '--orbit-report' in ARGS or (PREVIEW and '--orbit' in ARGS) or not PREVIEW:
    RING = fade_contour(0.5)
    ORBIT_CENTER, ORBIT = orbit_table()
    if '--orbit-report' in ARGS:
        for o in ORBIT:
            print('ORBIT', round(o['az']), round(o['dist']), round(o['sx'], 3), round(o['sy'], 3))
        sys.exit(0)

if PREVIEW:
    use_cycles(64 if PREVIEW_FULL else 24)
    look_dir = (_opt('--out') or [os.path.join(tempfile.gettempdir(), 'hawaiidiff-3d-preview')])[0]
    os.makedirs(look_dir, exist_ok=True)
    pw, ph = (HERO_W, HERO_H) if PREVIEW_FULL else (1440, 640)
    ss = SS if PREVIEW_FULL else 1
    if BORDER:
        r.use_border, r.use_crop_to_border = True, True
        r.border_min_x, r.border_max_x = BORDER[0], BORDER[2]
        r.border_min_y, r.border_max_y = 1 - BORDER[3], 1 - BORDER[1]
    for az, el, lens in PREVIEW:
        if '--orbit' in ARGS:
            pose_orbit(orbit_at(az), pw, ph)
        else:
            frame_hero(hero, az, el, lens, pw, ph)
        aux = os.path.join(WORK, 'aux.png')
        aux_pass(hero, pw * ss, ph * ss, aux)
        for state in PREVIEW_STATES:
            light_state(state, az)
            name = f'view-{int(az)}-{int(el)}-{int(lens)}-{state}'
            raw = os.path.join(WORK, name + '-raw.png')
            secs = render(hero, pw * ss, ph * ss, raw, out_w=pw)
            out = os.path.join(look_dir, name + '.png')
            with_fade(raw, aux, out, edges=not BORDER, down=ss)
            print('PREVIEW', out, round(secs, 1), 's')
    r.use_border = False
    if '--locator' in ARGS:
        map_look(True)
        light_state('afternoon', 0.0)
        aim(sun, 40.0, 315.0)
        scene.view_settings.exposure = -0.1
        raw, aux = os.path.join(WORK, 'loc-raw.png'), os.path.join(WORK, 'loc-aux.png')
        render(top, LOC_SIZE * SS, LOC_SIZE * SS, raw, out_w=LOC_SIZE)
        aux_pass(top, LOC_SIZE * SS, LOC_SIZE * SS, aux)
        with_fade(raw, aux, os.path.join(look_dir, 'locator.png'), down=SS, **LOC_EDGES)
        print('PREVIEW', os.path.join(look_dir, 'locator.png'))
    print('TIMES', {k: round(v, 2) for k, v in TIMES.items()}, 'quads', N_QUADS)
    shutil.rmtree(WORK, ignore_errors=True)
    sys.exit(0)

# ---------------------------------------------------------------- full renders
def pct_hero(p):
    r.resolution_x, r.resolution_y = HERO_W, HERO_H
    c = world_to_camera_view(scene, hero, Vector(p))
    return [round(c.x * 100, 2), round((1 - c.y) * 100, 2)]


def pct_top(x, y):
    return [round(50 + (x - CX) / LOC_SPAN * 100, 2), round(50 - (y - CY) / LOC_SPAN * 100, 2)]


def ray_limit(ox, oy, az):
    dx, dy = math.sin(math.radians(az)), math.cos(math.radians(az))
    px, py = ox - CX, oy - CY
    bq = px * dx + py * dy
    disc = bq * bq - (px * px + py * py - R0 * R0)
    return max(0.0, -bq + math.sqrt(disc)) if disc > 0 else 0.0


def wedge_points(p, rng=300.0, n_ray=8, n_arc=15):
    """Ground-draped outline of a camera's view: two rays and the far arc (local coords)."""
    ox, oy = p['x'], p['y']
    a0, a1 = p['bearing'] - p['hfov'] / 2, p['bearing'] + p['hfov'] / 2
    lim = lambda az: min(rng, ray_limit(ox, oy, az))
    pts = [(ox, oy)]
    pts += [(ox + lim(a0) * k / n_ray * math.sin(math.radians(a0)), oy + lim(a0) * k / n_ray * math.cos(math.radians(a0)))
            for k in range(1, n_ray + 1)]
    for k in range(1, n_arc):
        az = a0 + (a1 - a0) * k / n_arc
        pts.append((ox + lim(az) * math.sin(math.radians(az)), oy + lim(az) * math.cos(math.radians(az))))
    pts += [(ox + lim(a1) * k / n_ray * math.sin(math.radians(a1)), oy + lim(a1) * k / n_ray * math.cos(math.radians(a1)))
            for k in range(n_ray, 0, -1)]
    return pts


def on_disc(x, y):
    return math.hypot(x - CX, y - CY) <= R0


names = {fid: FAC[fid].get('short') or FAC[fid].get('name') for fid in FAC}


def view_data():
    """Label anchors and camera pins and wedges in the hero as it is posed now."""
    facs = []
    for fid in BASES:
        bx, by, bz = BASES[fid]
        tx, ty, tz = TOPS[fid]
        facs.append(dict(id=fid, name=names.get(fid, fid), at=pct_hero((bx, by, bz)), top=pct_hero((tx, ty, tz)),
                         locator=pct_top(bx, by)))
    cams = []
    for p in poses:
        if not on_disc(p['x'], p['y']):
            continue
        entry = dict(id=p['id'], facility=p['facility'], kind=p['kind'], pin=pct_hero((p['x'], p['y'], p['z'])),
                     locator=pct_top(p['x'], p['y']))
        if p['bearing'] is not None:
            entry['bearing_deg'] = p['bearing']
            entry['hfov_deg'] = p['hfov']
            entry['wedge'] = [pct_hero((x, y, zloc(x, y) + 0.5)) for x, y in wedge_points(p)]
        cams.append(entry)
    return facs, cams


# Progress, so a run cut short can go on where it stopped (--resume): the finished items, for
# this orbit
PROGRESS = os.path.join(OUT_DIR, '.build-progress.json')
ORBIT_KEY = [[round(o['az'], 2), round(o['dist'], 1), round(o['sx'], 4), round(o['sy'], 4)] for o in ORBIT]
done = {}
if RESUME and os.path.exists(PROGRESS):
    saved = load_json(PROGRESS) or {}
    if saved.get('orbit') == ORBIT_KEY:
        done = saved.get('done', {})


def mark(key, value):
    done[key] = value
    json.dump(dict(orbit=ORBIT_KEY, done=done), open(PROGRESS, 'w'))


SPIN_DIR = os.path.join(OUT_DIR, 'spin')
os.makedirs(SPIN_DIR, exist_ok=True)
FULL_SAMPLES = 4 if QUICK else 256
use_cycles(FULL_SAMPLES)
timings = {}
views_json = []
for k in range(ORBIT_N // ORBIT_EVERY):
    i = k * ORBIT_EVERY
    o = ORBIT[i]
    tag = '' if k == 0 else f'-v{k}'
    pose_orbit(o)
    aux = os.path.join(WORK, f'aux-v{k}.png')
    aux_ready = False
    states_json = {}
    for name in STATES:
        key = f'v{k}:{name}'
        if key not in done:
            if not aux_ready:
                pose_orbit(o)
                aux_pass(hero, HERO_W * SS, HERO_H * SS, aux)
                aux_ready = True
            light_state(name, o['az'])
            raw = os.path.join(WORK, f'hero-{name}{tag}-raw.png')
            png = os.path.join(WORK, f'hero-{name}{tag}.png')
            secs = render(hero, HERO_W * SS, HERO_H * SS, raw, out_w=HERO_W)
            with_fade(raw, aux, png, down=SS)
            size, q = webp_budget(png, os.path.join(OUT_DIR, f'hero-{name}{tag}.webp'), 460_000, q0=92)
            size_s, q_s = webp_budget(png, os.path.join(OUT_DIR, f'hero-{name}{tag}-1440.webp'), 170_000,
                                      scale=(HERO_W // 2, HERO_H // 2), q0=90)
            webp_budget(png, os.path.join(SPIN_DIR, f'{name}-{i}.webp'), 60_000, scale=(SPIN_W, SPIN_H), q0=80)
            mark(key, [size, size_s])
            timings[key] = secs
            print('VIEW', k, name, round(secs, 1), 's', size, q, size_s, q_s, flush=True)
        size, size_s = done[key]
        st = STATES[name]
        states_json[name] = dict(src=f'/3d/hero-{name}{tag}.webp', src1440=f'/3d/hero-{name}{tag}-1440.webp',
                                 bytes=size, bytes1440=size_s)
        for body in ('sun', 'moon'):
            if body in st:
                states_json[name][body] = list(st[body])
    # mask: white where ground is visible (with the same edge as the hero); buildings held out
    pose_orbit(o)
    if f'v{k}:mask' not in done:
        aux_mask = os.path.join(WORK, f'aux-mask-v{k}.png')
        png = os.path.join(WORK, f'hero-mask{tag}.png')
        aux_pass(hero, MASK_W, MASK_H, aux_mask, holdout_buildings=True)
        mask_from_aux(aux_mask, png, MASK_W, MASK_H)
        mark(f'v{k}:mask', webp(png, os.path.join(OUT_DIR, f'hero-mask{tag}.webp'), lossless=True))
    pose_orbit(o)
    facs, cams = view_data()
    views_json.append(dict(az=round(o['az'], 1), spin=i, distance_m=round(o['dist']),
                           shift=[round(o['sx'], 4), round(o['sy'], 4)], states=states_json,
                           mask=f'/3d/hero-mask{tag}.webp', facilities=facs, cameras=cams))

# spin frames between the stations: the same scene, smaller and with fewer samples, shown
# only while the hero turns
for i in range(ORBIT_N):
    if i % ORBIT_EVERY == 0:
        continue
    o = ORBIT[i]
    aux_ready = False
    for name in STATES:
        key = f's{i}:{name}'
        if key in done:
            continue
        pose_orbit(o, SPIN_W, SPIN_H)
        if not aux_ready:
            aux = os.path.join(WORK, f'aux-s{i}.png')
            aux_pass(hero, SPIN_W, SPIN_H, aux)
            aux_ready = True
        light_state(name, o['az'])
        scene.cycles.samples = SPIN_SAMPLES
        raw = os.path.join(WORK, f'spin-{name}-{i}-raw.png')
        png = os.path.join(WORK, f'spin-{name}-{i}.png')
        secs = render(hero, SPIN_W, SPIN_H, raw)
        scene.cycles.samples = FULL_SAMPLES
        with_fade(raw, aux, png)
        size, q = webp_budget(png, os.path.join(SPIN_DIR, f'{name}-{i}.webp'), 60_000, q0=80)
        mark(key, size)
        print('SPIN', i, name, round(secs, 1), 's', size, q, flush=True)

# locator: top-down, lit from the northwest like a shaded-relief map
if 'locator' not in done:
    STATES['locator'] = dict(sun=(40.0, 315.0))
    map_look(True)
    light_state('locator', 0.0)
    scene.view_settings.exposure = -0.1
    raw = os.path.join(WORK, 'locator-raw.png')
    aux_top = os.path.join(WORK, 'aux-top.png')
    png = os.path.join(WORK, 'locator.png')
    timings['locator'] = render(top, LOC_SIZE * SS, LOC_SIZE * SS, raw, out_w=LOC_SIZE)
    aux_pass(top, LOC_SIZE * SS, LOC_SIZE * SS, aux_top)
    with_fade(raw, aux_top, png, down=SS, **LOC_EDGES)
    mark('locator', webp(png, os.path.join(OUT_DIR, 'locator.webp'), 88))
    del STATES['locator']

# ---------------------------------------------------------------- map data
loc_wedges = {p['id']: [pct_top(x, y) for x, y in wedge_points(p, rng=260.0, n_ray=2, n_arc=12)]
              for p in poses if on_disc(p['x'], p['y']) and p['bearing'] is not None}
off_map = sum(1 for p in poses if not on_disc(p['x'], p['y']))
v0 = views_json[0]
clat, clon = xy2ll(CX, CY)
olat, olon = xy2ll(ORBIT_CENTER.x, ORBIT_CENTER.y)
summit_map = dict(
    v=3,
    hero=dict(w=HERO_W, h=HERO_H, states=v0['states'], mask=v0['mask'], facilities=v0['facilities'],
              cameras=v0['cameras'],
              view=dict(az=VIEW['az'], el=VIEW['el'], lens_mm=VIEW['lens_mm'], distance_m=v0['distance_m'],
                        center=[round(olat, 6), round(olon, 6), round(ORBIT_CENTER.z + Z0)]),
              sky_top_pct=round((1 - FIT_TOP) * 100, 1),
              views=views_json,
              spin=dict(count=ORBIT_N, step_deg=360.0 / ORBIT_N, every=ORBIT_EVERY, w=SPIN_W, h=SPIN_H,
                        src='/3d/spin/{state}-{i}.webp'),
              note='Coordinates are percent of the hero image (x from left, y from top). at = ground at the '
                   "building's base, top = its highest point. views: the turning hero's stations, view 0 "
                   'first; spin: the frames between them. Terrain and buildings at true scale.'),
    scale=dict(terrain=1.0, buildings=1.0),
    state_rule=STATE_RULE,
    locator=dict(src='/3d/locator.webp', size=LOC_SIZE, center=[round(clat, 6), round(clon, 6)], span_m=LOC_SPAN,
                 fade_m=[R0, R1], light=dict(alt=40, az=315), wedges=loc_wedges),
    sources=dict(attribution=['Terrain: USGS 3DEP 1 m lidar DEM (NOAA 2017 Hawaii Island survey)',
                              'Surrounding terrain: AWS Terrain Tiles (USGS 3DEP-derived)',
                              'Footprints and positions: © OpenStreetMap contributors, ODbL 1.0']),
)
json.dump(summit_map, open(MAP_JSON, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
os.remove(PROGRESS)

print('RENDER SECONDS', {k: round(v, 1) for k, v in timings.items()})
print('CAMERAS on disc', len(v0['cameras']), 'off map', off_map)
print('TIMES', {k: round(v, 2) for k, v in TIMES.items()}, 'quads', N_QUADS, 'total %.1f' % (time.perf_counter() - T0))
# the intermediate renders are not kept
shutil.rmtree(WORK, ignore_errors=True)
