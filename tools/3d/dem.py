"""Elevation helpers shared by the 3D tools (Python stdlib only, so Blender's bundled
Python and a plain `python -I` can both import it).

Heightmaps are stored as 16-bit greyscale PNGs of decimetres above a base elevation,
with a JSON sidecar describing the Web-Mercator window they cover:
    {"zoom", "px0", "py0", "w", "h", "base_m", "scale_m", "source"}
px0/py0 are global Web-Mercator pixel coordinates (256 px tiles) of the top-left corner.
"""
import json
import math
import struct
import zlib

EARTH_R = 6378137.0


def mercator_px(lat, lon, zoom):
    """Global Web-Mercator pixel coordinates (256 px tiles) of a WGS84 point."""
    n = 2 ** zoom * 256
    x = (lon + 180.0) / 360.0 * n
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return x, y


def mercator_latlon(x, y, zoom):
    n = 2 ** zoom * 256
    lon = x / n * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
    return lat, lon


def metres_per_px(lat, zoom):
    return 2 * math.pi * EARTH_R * math.cos(math.radians(lat)) / (2 ** zoom * 256)


def read_png(path):
    """Decode a non-interlaced 8- or 16-bit greyscale/RGB/RGBA PNG.
    Returns (width, height, channels, bitdepth, bytearray of unfiltered rows)."""
    data = open(path, 'rb').read()
    if data[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError(f'{path}: not a PNG')
    pos, idat = 8, bytearray()
    while pos < len(data):
        length, = struct.unpack('>I', data[pos:pos + 4])
        kind = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b'IHDR':
            w, h, depth, ctype, _, _, interlace = struct.unpack('>IIBBBBB', body)
            if interlace or depth not in (8, 16) or ctype not in (0, 2, 6):
                raise ValueError(f'{path}: unsupported PNG (depth {depth}, type {ctype})')
            channels = {0: 1, 2: 3, 6: 4}[ctype]
        elif kind == b'IDAT':
            idat += body
        elif kind == b'IEND':
            break
    raw = zlib.decompress(bytes(idat))
    bpp = channels * depth // 8
    stride = w * bpp
    out = bytearray(h * stride)
    prev = bytearray(stride)
    i = 0
    for y in range(h):
        f = raw[i]
        line = bytearray(raw[i + 1:i + 1 + stride])
        i += 1 + stride
        if f == 1:
            for x in range(bpp, stride):
                line[x] = (line[x] + line[x - bpp]) & 255
        elif f == 2:
            for x in range(stride):
                line[x] = (line[x] + prev[x]) & 255
        elif f == 3:
            for x in range(stride):
                a = line[x - bpp] if x >= bpp else 0
                line[x] = (line[x] + ((a + prev[x]) >> 1)) & 255
        elif f == 4:
            for x in range(stride):
                a = line[x - bpp] if x >= bpp else 0
                b = prev[x]
                c = prev[x - bpp] if x >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        out[y * stride:(y + 1) * stride] = line
        prev = line
    return w, h, channels, depth, out


def _chunk(kind, body):
    return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body) & 0xffffffff)


def write_png(path, w, h, rows, channels=4, depth=8):
    """Write rows (bytes, w*channels*depth/8 per row, no filter bytes) as a PNG."""
    ctype = {1: 0, 3: 2, 4: 6}[channels]
    stride = w * channels * depth // 8
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        raw += rows[y * stride:(y + 1) * stride]
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n')
        f.write(_chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, depth, ctype, 0, 0, 0)))
        f.write(_chunk(b'IDAT', zlib.compress(bytes(raw), 9)))
        f.write(_chunk(b'IEND', b''))


def terrarium_tile(path):
    """Elevations (m) of a 256x256 AWS Terrarium tile, row-major floats."""
    w, h, ch, depth, px = read_png(path)
    return [px[k] * 256 + px[k + 1] + px[k + 2] / 256.0 - 32768
            for k in range(0, w * h * ch, ch)]


class Heightmap:
    """A heightmap PNG + JSON sidecar with bilinear sampling by lat/lon."""

    def __init__(self, png_path, json_path):
        self.meta = json.load(open(json_path, encoding='utf-8'))
        w, h, ch, depth, px = read_png(png_path)
        if ch != 1 or depth != 16:
            raise ValueError(f'{png_path}: expected 16-bit greyscale')
        self.w, self.h = w, h
        base, scale = self.meta['base_m'], self.meta['scale_m']
        self.z = [base + ((px[k] << 8) | px[k + 1]) * scale for k in range(0, w * h * 2, 2)]

    def contains(self, lat, lon, margin=1):
        x, y = mercator_px(lat, lon, self.meta['zoom'])
        x -= self.meta['px0']
        y -= self.meta['py0']
        return margin <= x < self.w - 1 - margin and margin <= y < self.h - 1 - margin

    def at_px(self, x, y):
        """Bilinear elevation at window pixel coordinates (pixel centres at +0.5)."""
        x -= 0.5
        y -= 0.5
        x0 = min(max(int(math.floor(x)), 0), self.w - 2)
        y0 = min(max(int(math.floor(y)), 0), self.h - 2)
        fx = min(max(x - x0, 0.0), 1.0)
        fy = min(max(y - y0, 0.0), 1.0)
        z, w = self.z, self.w
        i = y0 * w + x0
        return (z[i] * (1 - fx) * (1 - fy) + z[i + 1] * fx * (1 - fy)
                + z[i + w] * (1 - fx) * fy + z[i + w + 1] * fx * fy)

    def at(self, lat, lon):
        x, y = mercator_px(lat, lon, self.meta['zoom'])
        return self.at_px(x - self.meta['px0'], y - self.meta['py0'])


def read_tiff_f32(path):
    """Decode an uncompressed, tiled or stripped, single-band float32 GeoTIFF (as written by
    the USGS 3DEP ImageServer with compression=None). Returns (w, h, data, tags) where data is
    row-major little-endian float32 bytes and tags maps TIFF tag ids to tuples or strings."""
    b = open(path, 'rb').read()
    bo = '<' if b[:2] == b'II' else '>'
    off = struct.unpack(bo + 'I', b[4:8])[0]
    sizes = {1: 1, 2: 1, 3: 2, 4: 4, 11: 4, 12: 8, 16: 8}
    codes = {1: 'B', 3: 'H', 4: 'I', 11: 'f', 12: 'd', 16: 'Q'}
    tags = {}
    for i in range(struct.unpack(bo + 'H', b[off:off + 2])[0]):
        entry = b[off + 2 + 12 * i: off + 14 + 12 * i]
        tag, typ, cnt = struct.unpack(bo + 'HHI', entry[:8])
        size = sizes.get(typ, 1) * cnt
        raw = entry[8:8 + size] if size <= 4 else b[struct.unpack(bo + 'I', entry[8:12])[0]:][:size]
        tags[tag] = raw.decode('latin1').strip('\0') if typ == 2 else struct.unpack(bo + codes.get(typ, 'B') * cnt, raw)
    w, h = tags[256][0], tags[257][0]
    if tags.get(259, (1,))[0] != 1 or tags.get(258, (32,))[0] != 32 or tags.get(339, (3,))[0] != 3:
        raise ValueError(f'{path}: expected uncompressed float32')
    out = bytearray(w * h * 4)
    if 322 in tags:   # tiled
        tw, th = tags[322][0], tags[323][0]
        across = (w + tw - 1) // tw
        for k, (start, _) in enumerate(zip(tags[324], tags[325])):
            tx, ty = k % across * tw, k // across * th
            for row in range(min(th, h - ty)):
                n = min(tw, w - tx) * 4
                src = start + row * tw * 4
                dst = ((ty + row) * w + tx) * 4
                out[dst:dst + n] = b[src:src + n]
    else:   # stripped
        pos = 0
        for start, count in zip(tags[273], tags[279]):
            out[pos:pos + count] = b[start:start + count]
            pos += count
    if bo == '>':
        import array
        a = array.array('f', bytes(out))
        a.byteswap()
        out = bytearray(a.tobytes())
    return w, h, bytes(out), tags


def write_heightmap(png_path, json_path, w, h, values, meta):
    """values: row-major metres. Stored as decimetres above meta['base_m'] (scale 0.1 m)."""
    base = meta['base_m']
    rows = bytearray()
    for v in values:
        rows += struct.pack('>H', min(max(int(round((v - base) * 10)), 0), 65535))
    write_png(png_path, w, h, rows, channels=1, depth=16)
    json.dump(dict(meta, w=w, h=h, scale_m=0.1), open(json_path, 'w', encoding='utf-8'), indent=1)
