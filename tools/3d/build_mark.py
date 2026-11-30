"""HawaiiDiff mark: one observatory dome, its slit open, lit sodium (A) from the left and twilight
(B) from the right, so its terminator splits it like the Wipe view; and the site's social card
(Blender 5.2, Cycles on the GPU).

Run from the repo root, with Blender 5.2 as blender (about 20 seconds; ffmpeg must be on PATH, as
for build_summit.py):
    blender --background --factory-startup --python tools/3d/build_mark.py
    ... --python tools/3d/build_mark.py -- --out DIR     writes everything under DIR instead
The card's fonts are static instances of the site's variable Overpass (static/fonts, SIL OFL),
which Blender cannot read, subset to printable ASCII, with their kerning beside them (Blender's
text ignores a font's kerning). Rebuild them, with a Python that has fonttools and brotli:
    python -I tools/3d/build_mark.py --fonts
which for each weight W of FONT_WEIGHTS runs the equivalent of
    fonttools varLib.instancer static/fonts/overpass-latin.woff2 wght=W --static --update-name-table -o TMP.ttf
    fonttools subset TMP.ttf --unicodes=U+0020-007E --layout-features=kern --no-hinting --output-file=tools/3d/inputs/overpass-W.ttf
and then writes the kerning of the card's letter pairs to tools/3d/inputs/overpass-kern.json
(so run it again after changing WORDMARK or TITLE; the build stops if a pair is missing).

Writes (sRGB, straight alpha)
    static/brand/mark.webp, mark@2x.webp, mark@3x.webp   the header mark, MARK_H px tall at 1x,
                                                      transparent, lossless (lossy WebP blotches
                                                      its colour at this size)
    static/brand/og.jpg                               the social card, 1200 x 630: the lockup
                                                      (dome and wordmark, as in the masthead) and
                                                      the home page's title over the afternoon
                                                      summit model (static/3d/hero-afternoon.webp)
    static/favicon/favicon-16x16.png, favicon-32x32.png, favicon.ico (16, 32, 48) and static/favicon.ico:
                                                      the dome on a rounded square of the page colour
    static/favicon/apple-touch-icon.png, android-chrome-192x192.png, android-chrome-512x512.png:
                                                      full-bleed page colour, the dome inside the
                                                      maskable safe circle (site.webmanifest)

The dome is a ball dome like Keck's, Gemini's and CFHT's in the hero (build_summit.py ball_dome):
a sphere continuing under its equator, a white base ring, a drum in Keck's cinder paint. It is
rendered large as linear premultiplied EXR (twice: the small favicons get a wider slit), then
area-averaged to every size here, so edges are true coverage at each size.
"""
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

FONT_SRC = 'static/fonts/overpass-latin.woff2'
FONT_WEIGHTS = (500, 800)          # main.css .wordmark-a, .wordmark-b; the card's title is 500
FONT_DIR = 'tools/3d/inputs'
WORDMARK = (('HAWAII', 500), ('DIFF', 800))      # as the masthead sets it (main.css .wordmark)
TITLE = ('Mauna Kea observatory cameras', 500)   # the home page's H1


def make_fonts(root):
    """Static, subset TTFs of Overpass for Blender, and their kerning (plain Python + fonttools)."""
    from fontTools import subset
    from fontTools.ttLib import TTFont
    from fontTools.varLib import instancer
    kern = {}
    for w in FONT_WEIGHTS:
        font = instancer.instantiateVariableFont(TTFont(os.path.join(root, FONT_SRC)), {'wght': w},
                                                 static=True, updateFontNames=True)
        opts = subset.Options(layout_features=['kern'], hinting=False)
        sub = subset.Subsetter(opts)
        sub.populate(unicodes=range(0x20, 0x7F))
        sub.subset(font)
        font.flavor = None
        font.save(os.path.join(root, FONT_DIR, f'overpass-{w}.ttf'))
        # GPOS pair kerning (lookup type 2, maybe inside extensions), as the browser applies it,
        # for each pair of letters the card sets in this weight
        glyph = font.getBestCmap()
        pairs = {t[i:i + 2]: 0 for t, tw in WORDMARK + (TITLE,) if tw == w for i in range(len(t) - 1)}
        for lookup in font['GPOS'].table.LookupList.Lookup:
            tables = [st.ExtSubTable if lookup.LookupType == 9 else st for st in lookup.SubTable]
            for pair in pairs:
                a, b = glyph[ord(pair[0])], glyph[ord(pair[1])]
                for st in tables:
                    if getattr(st, 'LookupType', lookup.LookupType) != 2 or a not in st.Coverage.glyphs:
                        continue
                    if st.Format == 1:
                        rec = [r for r in st.PairSet[st.Coverage.glyphs.index(a)].PairValueRecord
                               if r.SecondGlyph == b]
                        if not rec:
                            continue
                        v = rec[0].Value1
                    else:
                        row = st.Class1Record[st.ClassDef1.classDefs.get(a, 0)]
                        v = row.Class2Record[st.ClassDef2.classDefs.get(b, 0)].Value1
                    pairs[pair] += getattr(v, 'XAdvance', 0) or 0
                    break
        kern[str(w)] = dict(sorted(pairs.items()))
    out = dict(source=FONT_SRC, units_per_em=font['head'].unitsPerEm, cap_height=font['OS/2'].sCapHeight, kern=kern)
    json.dump(out, open(os.path.join(root, FONT_DIR, 'overpass-kern.json'), 'w', encoding='utf-8'), separators=(',', ':'))


if '--fonts' in sys.argv:
    make_fonts(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    sys.exit()

import bmesh  # noqa: E402  (Blender from here on)
import bpy  # noqa: E402
import numpy as np  # noqa: E402
from mathutils import Vector  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ARGS = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
ROOT = ARGS[ARGS.index('--out') + 1] if '--out' in ARGS else os.path.dirname(os.path.dirname(HERE))

MARK_H = 30                     # header mark height at 1x, CSS px (main.css .wordmark .mark)
SS = 24                         # the render is SS x the 1x size: 8x the 3x mark
EL = 18.0                       # camera elevation, deg; orthographic, from the south
FACE = 24.0                     # the slit faces this many degrees left of the camera
SLIT = 0.32                     # slit width / dome radius
SLIT_SMALL = 0.46               # wider for the 16 to 48 px favicons, where 0.32 is a grey hairline
SLIT_LO, SLIT_HI = -4.0, 108.0  # the slit runs from just under the equator over the top, deg
BELOW = 20.0                    # the sphere continues this far under its equator
DRUM_H, RING_H = 0.42, 0.08     # drum and base ring heights / dome radius
NIGHT = '#07080b'               # --night, the page


def srgb(hexstr):
    c = [int(hexstr[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return tuple(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c)


SODIUM = srgb('#f2b544')        # --sodium, A
TWILIGHT = srgb('#819fae')      # --twilight, B

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
col = scene.collection


# ---------------------------------------------------------------- materials
def material(name, color, rough, spec=0.5):
    m = bpy.data.materials.new(name)
    if not m.node_tree:   # Blender 5 gives every new material its node tree
        m.use_nodes = True
    b = m.node_tree.nodes['Principled BSDF']
    b.inputs['Base Color'].default_value = (*color, 1)
    b.inputs['Roughness'].default_value = rough
    b.inputs['Specular IOR Level'].default_value = spec
    return m


WHITE = material('white', srgb('#e9e7e3'), 0.42)
INSIDE = material('inside', srgb('#0b0c0e'), 0.9, spec=0.1)      # the dark of the open slit
CINDERWALL = material('cinderwall', srgb('#6b5249'), 0.6)        # build_summit.py 'cinderwall'


# ---------------------------------------------------------------- the dome
def mesh_object(bm, name, mats, smooth=True):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for m in mats:
        me.materials.append(m)
    for p in me.polygons:
        p.use_smooth = smooth
    o = bpy.data.objects.new(name, me)
    col.objects.link(o)
    return o


def sphere(bm, r, el0, seg=256, rings=128):
    """Sphere of radius r about the origin from elevation el0 (deg) up to the pole, open below."""
    rows = []
    for i in range(rings + 1):
        el = math.radians(el0 + (90 - el0) * i / rings)
        if i == rings:
            rows.append([bm.verts.new((0, 0, r))])
            continue
        rows.append([bm.verts.new((r * math.cos(el) * math.cos(2 * math.pi * k / seg),
                                   r * math.cos(el) * math.sin(2 * math.pi * k / seg), r * math.sin(el)))
                     for k in range(seg)])
    for i in range(rings):
        a, b = rows[i], rows[i + 1]
        for k in range(seg):
            bm.faces.new((a[k], a[(k + 1) % seg], b[0]) if len(b) == 1 else
                         (a[k], a[(k + 1) % seg], b[(k + 1) % seg], b[k]))


def strip(bm, r, d, w, t0, t1, s0, n_arc=96, n_w=6):
    """A strip of width w on the sphere of radius r, centred s0 to the side of the great circle
    through direction d and the zenith, from t0 to t1 deg along it (as build_summit.py's shutter)."""
    lat = Vector((d.y, -d.x, 0))
    grid = []
    for i in range(n_arc + 1):
        th = math.radians(t0 + (t1 - t0) * i / n_arc)
        c = d * math.cos(th) + Vector((0, 0, 1)) * math.sin(th)
        grid.append([bm.verts.new((c * math.sqrt(max(r * r - s * s, 0.0)) + lat * s).normalized() * r)
                     for s in (s0 - w / 2 + w * k / n_w for k in range(n_w + 1))])
    for i in range(n_arc):
        for k in range(n_w):
            bm.faces.new((grid[i][k], grid[i][k + 1], grid[i + 1][k + 1], grid[i + 1][k]))


def cylinder(name, r, z0, h, mat):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=192, radius1=r, radius2=r, depth=h)
    bmesh.ops.translate(bm, verts=bm.verts, vec=(0, 0, z0 + h / 2))
    o = mesh_object(bm, name, [mat])
    for p in o.data.polygons:
        p.use_smooth = abs(p.normal.z) < 0.5
    return o


def build_dome(slit, R=1.0):
    """Ball dome of radius R on its drum, standing on z = 0, its slit `slit` x R wide. Returns its
    objects."""
    d = Vector((-math.sin(math.radians(FACE)), -math.cos(math.radians(FACE)), 0))   # the slit's side
    lat = Vector((d.y, -d.x, 0))
    zc = (DRUM_H + math.sin(math.radians(BELOW))) * R
    bm = bmesh.new()
    sphere(bm, R, -BELOW)
    dome = mesh_object(bm, 'dome', [WHITE, INSIDE])
    dome.location = (0, 0, zc)
    shell = dome.modifiers.new('shell', 'SOLIDIFY')
    shell.thickness = 0.03 * R
    shell.offset = -1
    shell.material_offset = 1    # the inside of the shell is dark
    # the slit: cut by a convex prism, the fan from the centre between SLIT_LO and SLIT_HI in the
    # plane of d and the zenith, extruded sideways by the slit width
    bm = bmesh.new()
    fan = [Vector((0, 0, 0))] + [(d * math.cos(math.radians(t)) + Vector((0, 0, 1)) * math.sin(math.radians(t))) * 3 * R
                                 for t in (SLIT_LO, (SLIT_LO + SLIT_HI) / 2, SLIT_HI)]
    vs = [bm.verts.new(p + lat * s) for s in (-slit * R / 2, slit * R / 2) for p in fan]
    bm.faces.new(vs[:4][::-1])
    bm.faces.new(vs[4:])
    for k in range(4):
        bm.faces.new((vs[k], vs[(k + 1) % 4], vs[4 + (k + 1) % 4], vs[4 + k]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    cutter = mesh_object(bm, 'slit', [WHITE], smooth=False)
    cutter.location = dome.location
    cutter.hide_render = True
    cut = dome.modifiers.new('slit', 'BOOLEAN')
    cut.operation = 'DIFFERENCE'
    cut.solver = 'EXACT'
    cut.object = cutter
    # the shutter's two arch girders, raised along the slit and on down the far side
    bm = bmesh.new()
    rw = 0.07 * R
    for side in (-1, 1):
        strip(bm, R * 1.012, d, rw, SLIT_LO, 180 + BELOW, side * (slit * R / 2 + rw / 2))
    rails = mesh_object(bm, 'rails', [WHITE])
    rails.location = dome.location
    rb = R * math.cos(math.radians(BELOW))
    drum = cylinder('drum', rb * 1.05, 0.0, DRUM_H * R, CINDERWALL)
    ring = cylinder('ring', rb * 1.08, (DRUM_H - RING_H) * R, RING_H * R, WHITE)
    return [dome, rails, drum, ring]


MARK = build_dome(SLIT)
SMALL = build_dome(SLIT_SMALL)


# ---------------------------------------------------------------- light and camera
def sun(name, color, energy, az, alt, angle=4.0):
    ld = bpy.data.lights.new(name, 'SUN')
    ld.color, ld.energy, ld.angle = color, energy, math.radians(angle)
    lo = bpy.data.objects.new(name, ld)
    col.objects.link(lo)
    s = Vector((math.sin(math.radians(az)) * math.cos(math.radians(alt)),
                math.cos(math.radians(az)) * math.cos(math.radians(alt)), math.sin(math.radians(alt))))
    lo.rotation_mode = 'QUATERNION'
    lo.rotation_quaternion = s.to_track_quat('Z', 'Y')


# camera from the south: sodium from the west-southwest (left, a little in front), twilight from
# the east-southeast, each with a rim from behind on its own side, a faint cool light overhead
sun('A', SODIUM, 3.6, 252, 24)
sun('B', TWILIGHT, 2.1, 108, 24)
sun('A-rim', SODIUM, 1.5, 300, 12)
sun('B-rim', TWILIGHT, 1.5, 60, 12)
sun('top', (0.8, 0.86, 1.0), 0.32, 180, 75)
world = bpy.data.worlds.new('night')
if not world.node_tree:
    world.use_nodes = True
world.node_tree.nodes['Background'].inputs['Color'].default_value = (0.010, 0.012, 0.018, 1)
scene.world = world

view = Vector((0, -math.cos(math.radians(EL)), math.sin(math.radians(EL))))
cam = bpy.data.objects.new('cam', bpy.data.cameras.new('cam'))
col.objects.link(cam)
cam.data.type = 'ORTHO'
cam.data.sensor_fit = 'VERTICAL'
cam.rotation_mode = 'QUATERNION'
cam.rotation_quaternion = (-view).to_track_quat('-Z', 'Y')
scene.camera = cam

# frame the dome exactly: its projected extent from the evaluated meshes, the height onto MARK_H
dg = bpy.context.evaluated_depsgraph_get()
right, up = cam.rotation_quaternion @ Vector((1, 0, 0)), cam.rotation_quaternion @ Vector((0, 1, 0))
xs, ys = [], []
for o in MARK:
    ev = o.evaluated_get(dg)
    me = ev.to_mesh()
    for v in me.vertices:
        p = o.matrix_world @ v.co
        xs.append(p.dot(right))
        ys.append(p.dot(up))
    ev.to_mesh_clear()
x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
H_PX = MARK_H * SS
W1 = math.ceil((x1 - x0) / (y1 - y0) * MARK_H)          # whole px at 1x
cam.data.ortho_scale = y1 - y0
cam.location = right * (x0 + x1) / 2 + up * (y0 + y1) / 2 + view * 50

# ---------------------------------------------------------------- render
r = scene.render
r.engine = 'CYCLES'
r.film_transparent = True
r.resolution_x, r.resolution_y = W1 * SS, H_PX
r.image_settings.file_format = 'OPEN_EXR'
r.image_settings.color_depth = '32'
r.image_settings.color_mode = 'RGBA'
cy = scene.cycles
prefs = bpy.context.preferences.addons['cycles'].preferences
for backend in ('OPTIX', 'CUDA'):
    try:
        prefs.compute_device_type = backend
        prefs.get_devices()
        break
    except TypeError:
        continue
for dev in prefs.devices:
    dev.use = dev.type != 'CPU'
cy.device = 'GPU'
cy.samples = 256
cy.use_denoising = True
cy.filter_width = 1.0
WORK = tempfile.mkdtemp(prefix='hawaiidiff-mark-')


def render(parts, name):
    """Render with only `parts` of the domes visible; linear premultiplied RGBA, top row first."""
    for o in MARK + SMALL:
        o.hide_render = o not in parts
    r.filepath = os.path.join(WORK, name + '.exr')
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(r.filepath)
    img.alpha_mode = 'PREMUL'
    px = np.empty(img.size[0] * img.size[1] * 4, np.float32)
    img.pixels.foreach_get(px)
    return px.reshape(img.size[1], img.size[0], 4)[::-1].astype(np.float64)


BIG = render(MARK, 'mark')
BIG_SMALL = render(SMALL, 'small')


# ---------------------------------------------------------------- resampling and files
def area_average(a, n_out, axis):
    """Average a along axis over each output pixel's exact footprint, through its running sum."""
    n_in = a.shape[axis]
    c = np.cumsum(np.insert(a, 0, 0.0, axis=axis), axis=axis)          # the integral at 0 .. n_in
    edge = np.arange(n_out + 1) * n_in / n_out
    i = np.minimum(edge.astype(int), n_in - 1)
    shape = [1] * a.ndim
    shape[axis] = n_out + 1
    f = (edge - i).reshape(shape)
    at = np.take(c, i, axis=axis) * (1 - f) + np.take(c, i + 1, axis=axis) * f
    return np.diff(at, axis=axis) * n_out / n_in


def resize(pm, w, h):
    """Linear premultiplied RGBA to w x h by area averaging."""
    return area_average(area_average(pm, h, 0), w, 1)


def to_png(pm):
    """Linear premultiplied RGBA to 8-bit straight sRGB RGBA."""
    a = np.clip(pm[..., 3:4], 0, 1)
    c = np.clip(np.divide(pm[..., :3], a, out=np.zeros_like(pm[..., :3]), where=a > 1e-6), 0, 1)
    c = np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)
    out = np.round(np.concatenate([c, a], axis=2) * 255).astype(np.uint8)
    out[out[..., 3] == 0] = 0
    return out


def png_bytes(rgba):
    """PNG (RGBA, 8 bit) with each row's filter chosen by the smallest sum of residuals."""
    h, w, _ = rgba.shape
    x = rgba.reshape(h, w * 4).astype(np.int16)
    up = np.vstack([np.zeros((1, w * 4), np.int16), x[:-1]])
    left = np.hstack([np.zeros((h, 4), np.int16), x[:, :-4]])
    ul = np.hstack([np.zeros((h, 4), np.int16), up[:, :-4]])
    p = left + up - ul
    pa, pb, pc = abs(p - left), abs(p - up), abs(p - ul)
    paeth = np.where((pa <= pb) & (pa <= pc), left, np.where(pb <= pc, up, ul))
    cands = [x, x - left, x - up, x - (left + up) // 2, x - paeth]
    cands = [(c % 256).astype(np.uint8) for c in cands]
    cost = np.stack([np.minimum(c, 256 - c.astype(np.int16)).sum(axis=1) for c in cands])
    best = cost.argmin(axis=0)
    raw = b''.join(bytes([f]) + cands[f][i].tobytes() for i, f in enumerate(best))
    chunk = lambda k, b: struct.pack('>I', len(b)) + k + b + struct.pack('>I', zlib.crc32(k + b) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw, 9)) + chunk(b'IEND', b''))


def write(rel, data):
    path = os.path.join(ROOT, *rel.split('/'))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, 'wb').write(data)
    print(f'{rel}: {len(data)} bytes')
    return path


def write_ico(rel, pngs):
    """ICO holding PNG images (every current browser reads these)."""
    head = struct.pack('<HHH', 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entries, blobs = b'', b''
    for size, blob in pngs:
        entries += struct.pack('<BBBBHHII', size % 256, size % 256, 0, 0, 1, 32, len(blob), offset)
        offset += len(blob)
        blobs += blob
    write(rel, head + entries + blobs)


# the header mark at 1x, 2x and 3x, through a PNG in WORK for ffmpeg
for k, suffix in ((1, ''), (2, '@2x'), (3, '@3x')):
    png = os.path.join(WORK, f'mark{suffix}.png')
    open(png, 'wb').write(png_bytes(to_png(resize(BIG, W1 * k, MARK_H * k))))
    webp = os.path.join(ROOT, 'static', 'brand', f'mark{suffix}.webp')
    os.makedirs(os.path.dirname(webp), exist_ok=True)
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', png, '-c:v', 'libwebp', '-lossless', '1',
                    '-compression_level', '6', webp], check=True)
    print(f'static/brand/mark{suffix}.webp: {os.path.getsize(webp)} bytes')


def icon(src, size, frac, radius):
    """The dome render src, frac of the icon tall, centred (half a pixel low when they differ) on
    the page colour: a rounded square of corner `radius` (fraction of the size), or full-bleed."""
    h = max(1, round(size * frac))
    w = round(h * src.shape[1] / src.shape[0])
    w += (size - w) % 2                                   # centred on whole pixels
    dome = resize(src, w, h)
    ss = 8                                                # the rounded square by supersampled coverage
    t = (np.arange(size * ss) + 0.5) / ss
    if radius:
        rr = radius * size
        dx = np.maximum(np.maximum(rr - t, t - (size - rr)), 0)
        inside = (dx[None, :] ** 2 + dx[:, None] ** 2 <= rr * rr).astype(np.float64)
        cover = inside.reshape(size, ss, size, ss).mean(axis=(1, 3))
    else:
        cover = np.ones((size, size))
    canvas = np.zeros((size, size, 4))
    canvas[..., :3] = np.array(srgb(NIGHT)) * cover[..., None]
    canvas[..., 3] = cover
    x, y = (size - w) // 2, (size - h + 1) // 2
    patch = canvas[y:y + h, x:x + w]
    canvas[y:y + h, x:x + w] = dome + patch * (1 - dome[..., 3:4])
    return png_bytes(to_png(canvas))


small = {s: icon(BIG_SMALL, s, 0.88, 0.22) for s in (16, 32, 48)}
write('static/favicon/favicon-16x16.png', small[16])
write('static/favicon/favicon-32x32.png', small[32])
write_ico('static/favicon/favicon.ico', sorted(small.items()))
write_ico('static/favicon.ico', sorted(small.items()))   # the path browsers ask for unprompted
write('static/favicon/apple-touch-icon.png', icon(BIG, 180, 0.64, 0))   # iOS rounds its own corners
write('static/favicon/android-chrome-192x192.png', icon(BIG, 192, 0.54, 0))
write('static/favicon/android-chrome-512x512.png', icon(BIG, 512, 0.54, 0))
print(f'mark {W1} x {MARK_H} px at 1x')


# ---------------------------------------------------------------- the social card
# 1200 x 630 (Open Graph). X shows it at 2:1, cropping 15 px top and bottom, and some apps show
# it 300 px wide, so the lockup and the title stay in the middle and large: the wordmark's
# capitals are 39 px tall here, 10 px at 300 wide, and both lines fit a centred square crop. The lockup is the masthead's (main.css
# .wordmark): the dome 30/16 of the type size tall and 10/16 before the text, its foot 9/16
# under the baseline.
REPO = os.path.dirname(os.path.dirname(HERE))
OG_W, OG_H, OG_SS = 1200, 630, 2
OG_TYPE, OG_TITLE = 56.0, 38.0          # type sizes, px
OG_TOP = 60.0                           # top of the dome, px
OG_GAP = 54.0                           # the dome's foot to the title's baseline, px
OG_HERO_W, OG_HERO_DROP = 1200, 60      # the model's width, px, and how far its soft foot runs off the card
TRACK = 0.14                            # letter-spacing of the wordmark, em
INK, TITLE_INK = srgb('#e3e6eb'), srgb('#a0a7b2')
METRICS = json.load(open(os.path.join(REPO, FONT_DIR, 'overpass-kern.json'), encoding='utf-8'))
FONTS = {w: bpy.data.fonts.load(os.path.join(REPO, FONT_DIR, f'overpass-{w}.ttf')) for w in FONT_WEIGHTS}


def emission(name, color):
    m = bpy.data.materials.new(name)
    if not m.node_tree:
        m.use_nodes = True
    nd, ln = m.node_tree.nodes, m.node_tree.links
    nd.remove(nd['Principled BSDF'])
    e = nd.new('ShaderNodeEmission')
    e.inputs['Color'].default_value = (*color, 1)
    ln.new(e.outputs[0], nd['Material Output'].inputs['Surface'])
    return m


def text(body, weight, mat=None, size=1.0, kerning=()):
    """A flat text object in the camera's plane, its origin on the pen start and the baseline."""
    cu = bpy.data.curves.new('text', 'FONT')
    cu.font, cu.body, cu.size = FONTS[weight], body, size
    for i, k in enumerate(kerning):
        cu.body_format[i].kerning = k
    o = bpy.data.objects.new('text', cu)
    if mat:
        o.data.materials.append(mat)
    o.visible_shadow = False
    col.objects.link(o)
    o.rotation_mode = 'QUATERNION'
    o.rotation_quaternion = cam.rotation_quaternion
    return o


def extent(o):
    """x min, x max, y min, y max of an object's evaluated geometry, in its own axes."""
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    xs, ys = [v.co.x for v in me.vertices], [v.co.y for v in me.vertices]
    ev.to_mesh_clear()
    return min(xs), max(xs), min(ys), max(ys)


# Blender sizes type by the font's bounding box rather than its em, ignores the font's kerning,
# and adds body_format kerning after a letter in proportion to that letter's width. Measure the
# em, and that unit for each letter the card sets, at size 1.
EM, KERN_UNIT = {}, {}
for w in FONT_WEIGHTS:
    h = text('H', w)
    EM[w] = extent(h)[3] * METRICS['units_per_em'] / METRICS['cap_height']
    bpy.data.objects.remove(h)
    KERN_UNIT[w] = {}
    for c in {c for t, tw in WORDMARK + (TITLE,) if tw == w for c in t}:
        a, b = text(c + 'H', w), text(c + 'H', w, kerning=(10,))
        KERN_UNIT[w][c] = (extent(b)[1] - extent(a)[1]) / 10
        bpy.data.objects.remove(a)
        bpy.data.objects.remove(b)


def setting(body, weight, mat, px, track_em, upp):
    """`body` at px size with letter-spacing track_em and the font's kerning, as a browser sets it
    (upp: world units per px). Returns the object and its pen advance in px."""
    kern = METRICS['kern'][str(weight)]
    missing = [body[i:i + 2] for i in range(len(body) - 1) if body[i:i + 2] not in kern]
    assert not missing, f'no kerning for {missing}: run build_mark.py --fonts'
    em = px * upp
    size = em / EM[weight]
    pairs = [kern[body[i:i + 2]] / METRICS['units_per_em'] * em for i in range(len(body) - 1)] + [0.0]
    ks = [(track_em * em + k) / (KERN_UNIT[weight][c] * size) for c, k in zip(body, pairs)]
    o = text(body, weight, mat, size, ks)
    # the pen advance: set a trailing H, and take its own ink back off
    probe, h = text(body + 'H', weight, None, size, ks), text('H', weight, None, size)
    adv = (extent(probe)[1] - extent(h)[1]) / upp
    bpy.data.objects.remove(probe)
    bpy.data.objects.remove(h)
    return o, adv


# lay the card out in px, y down; the card camera is the mark's, scaled to the dome's size
dome_h = OG_TYPE * MARK_H / 16
upp = (y1 - y0) / dome_h
dome_w = (x1 - x0) / upp
gap = OG_TYPE * 10 / 16
ink, title_ink = emission('ink', INK), emission('title', TITLE_INK)
words = [setting(t, w, ink, OG_TYPE, TRACK, upp) for t, w in WORDMARK]
title, _ = setting(TITLE[0], TITLE[1], title_ink, OG_TITLE, 0.0, upp)
text_w = sum(adv for _, adv in words[:-1]) + extent(words[-1][0])[1] / upp   # to the last letter's ink
lx = (OG_W - (dome_w + gap + text_w)) / 2                                     # the dome's left edge
foot = OG_TOP + dome_h
base = foot - OG_TYPE * 9 / 16                                                # the wordmark's baseline
t0, t1 = extent(title)[0] / upp, extent(title)[1] / upp

card = bpy.data.objects.new('card', bpy.data.cameras.new('card'))
col.objects.link(card)
card.data.type = 'ORTHO'
card.data.sensor_fit = 'VERTICAL'
card.data.ortho_scale = OG_H * upp
card.rotation_mode = 'QUATERNION'
card.rotation_quaternion = cam.rotation_quaternion
ox = x0 - (lx - OG_W / 2) * upp                 # the card's centre, in the camera's axes
oy = y1 - (OG_H / 2 - OG_TOP) * upp
card.location = right * ox + up * oy + view * 50


def at(x, y):
    """The point at card pixel (x, y) on a plane just in front of the dome."""
    return right * (ox + (x - OG_W / 2) * upp) + up * (oy + (OG_H / 2 - y) * upp) + view * 5


pen = lx + dome_w + gap
for o, adv in words:
    o.location = at(pen, base)
    pen += adv
title.location = at((OG_W - (t1 - t0)) / 2 - t0, foot + OG_GAP)

scene.camera = card
r.resolution_x, r.resolution_y = OG_W * OG_SS, OG_H * OG_SS
r.use_border, r.use_crop_to_border = True, False        # render only round the type
r.border_min_x, r.border_max_x = min(lx, (OG_W - (t1 - t0)) / 2) / OG_W - 0.01, 1 - min(lx, (OG_W - (t1 - t0)) / 2) / OG_W + 0.01
r.border_min_y, r.border_max_y = 1 - (foot + OG_GAP + 0.3 * OG_TITLE) / OG_H - 0.01, 1 - OG_TOP / OG_H + 0.01
cy.use_denoising = False                                # the type's edges as rendered
LOCKUP = render(MARK, 'card')

# the model as the hero shows it, afternoon, over the page colour; then the lockup over it
img = bpy.data.images.load(os.path.join(REPO, 'static', '3d', 'hero-afternoon.webp'))
px = np.empty(img.size[0] * img.size[1] * 4, np.float32)
img.pixels.foreach_get(px)                             # sRGB, straight alpha, bottom row first
hero = px.reshape(img.size[1], img.size[0], 4)[::-1].astype(np.float64)
hero[..., :3] = np.where(hero[..., :3] <= 0.04045, hero[..., :3] / 12.92, ((hero[..., :3] + 0.055) / 1.055) ** 2.4)
hero[..., :3] *= hero[..., 3:4]
hh = round(OG_HERO_W * hero.shape[0] / hero.shape[1])
hero = resize(hero, OG_HERO_W, hh)
canvas = np.ones((OG_H, OG_W, 4))
canvas[..., :3] = srgb(NIGHT)
hx, hy = (OG_W - OG_HERO_W) // 2, OG_H + OG_HERO_DROP - hh
src = hero[max(0, -hy):OG_H - hy, max(0, -hx):OG_W - hx]
dst = canvas[max(0, hy):max(0, hy) + src.shape[0], max(0, hx):max(0, hx) + src.shape[1]]
dst[...] = src + dst * (1 - src[..., 3:4])
lock = resize(LOCKUP, OG_W, OG_H)
canvas = lock + canvas * (1 - lock[..., 3:4])
og = bpy.data.images.new('og', OG_W, OG_H, alpha=False, float_buffer=False)
og.pixels.foreach_set((to_png(canvas)[::-1].astype(np.float32) / 255).ravel())
og.file_format = 'JPEG'
path = os.path.join(ROOT, 'static', 'brand', 'og.jpg')
og.save(filepath=path, quality=82)
print(f'static/brand/og.jpg: {os.path.getsize(path)} bytes')

# the EXR renders and intermediate PNGs (about 10 MB) are not kept
shutil.rmtree(WORK, ignore_errors=True)
