"""Download the elevation data the 3D tools need and store it as compact heightmaps.

Run once (needs network), from the repo root:
    python -I tools/3d/fetch_dem.py [--cache DIR]

Writes tools/3d/inputs/:
    summit_1m.png/.json    2.7 km square around the summit at 1 m: the USGS 3DEP 1 m lidar DEM
                           (NOAA 2017 Hawaiʻi Island survey, bare earth), exported by the 3DEP
                           ImageServer; used by build_summit.py
    summit_z15.png/.json   2.3 km square at ~4.5 m (AWS Terrain Tiles); used by skyline.py
    mountain_z14.png/.json 17 km square at ~9 m (AWS Terrain Tiles); the flanks around the 1 m
                           lidar in build_summit.py's hero
    region_z9.png/.json    Hawaiʻi Island to Molokaʻi at ~290 m per pixel (for the skyline)
Sources are public domain (USGS 3DEP; AWS Terrain Tiles derived from it).
The 1 m heightmap needs numpy; the others need only the standard library.
The binaries stay out of data/: Hugo drops all of site.Data when data/ holds a PNG.
"""
import math
import os
import struct
import sys
import tempfile
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dem  # noqa: E402

URL = 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png'
LIDAR_URL = 'https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer/exportImage'
LIDAR_BOX = dict(lon=(-155.4850, -155.4590), lat=(19.8115, 19.8355))   # the server squares the pixels
INPUTS = os.path.join(HERE, 'inputs')

SUMMIT_CENTER = (19.8238, -155.4722)   # between Subaru and CFHT, as used by build_summit.py
SUMMIT_HALF_M = 1150.0
MOUNTAIN_HALF_M = 8500.0
REGION = dict(lat=(18.85, 21.25), lon=(-157.35, -154.75))   # Hawaiʻi Island to Molokaʻi


def tile(z, x, y, cache):
    path = os.path.join(cache, f'{z}_{x}_{y}.png')
    if not os.path.exists(path):
        req = urllib.request.Request(URL.format(z=z, x=x, y=y), headers={'User-Agent': 'HawaiiDiff-3D/1.0'})
        with urllib.request.urlopen(req, timeout=60) as r:
            open(path, 'wb').write(r.read())
    return dem.terrarium_tile(path)


def window(z, px0, py0, w, h, cache):
    """Elevations of a pixel window at zoom z, stitched from tiles."""
    tiles = {}
    out = [0.0] * (w * h)
    for j in range(h):
        gy = py0 + j
        for i in range(w):
            gx = px0 + i
            key = (gx // 256, gy // 256)
            if key not in tiles:
                tiles[key] = tile(z, key[0], key[1], cache)
            out[j * w + i] = tiles[key][(gy % 256) * 256 + gx % 256]
    return out


def lidar(cache):
    """The 1 m DEM for LIDAR_BOX, stored as a 16-bit PNG of 2 cm steps above 3800 m.
    2 cm keeps slope noise under about 1 degree on the 1 m grid, so low sun shows no terracing."""
    import json
    import numpy as np
    import urllib.parse
    import zlib
    mlon = 111320.0 * math.cos(math.radians(sum(LIDAR_BOX['lat']) / 2))
    w = round((LIDAR_BOX['lon'][1] - LIDAR_BOX['lon'][0]) * mlon)
    h = round((LIDAR_BOX['lat'][1] - LIDAR_BOX['lat'][0]) * 110574.0)
    query = dict(bbox=f"{LIDAR_BOX['lon'][0]},{LIDAR_BOX['lat'][0]},{LIDAR_BOX['lon'][1]},{LIDAR_BOX['lat'][1]}",
                 bboxSR=4326, imageSR=4326, size=f'{w},{h}', format='tiff', pixelType='F32', noData=-9999,
                 interpolation='RSP_BilinearInterpolation', compression='None', f='json')
    tif = os.path.join(cache, 'summit_1m.tif')
    if not os.path.exists(tif):
        meta = json.load(urllib.request.urlopen(LIDAR_URL + '?' + urllib.parse.urlencode(query), timeout=300))
        urllib.request.urlretrieve(meta['href'], tif)
    w, h, data, tags = dem.read_tiff_f32(tif)
    z = np.frombuffer(data, '<f4').reshape(h, w).astype(np.float64)
    if (z < -1000).any():
        raise ValueError('no-data cells in the lidar export')
    base, scale = 3800.0, 0.02
    q = np.clip(np.round((z - base) / scale), 0, 65535).astype('>u2').view(np.uint8).reshape(h, w * 2)
    up = np.empty_like(q)   # PNG "Up" filter: smooth terrain compresses about 2x better
    up[0] = q[0]
    up[1:] = (q[1:].astype(np.int16) - q[:-1]).astype(np.uint8)
    raw = np.concatenate([np.full((h, 1), 2, np.uint8), up], axis=1).tobytes()
    with open(os.path.join(INPUTS, 'summit_1m.png'), 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n')
        f.write(dem._chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 16, 0, 0, 0, 0)))
        f.write(dem._chunk(b'IDAT', zlib.compress(raw, 9)))
        f.write(dem._chunk(b'IEND', b''))
    lon0, lat0 = tags[33922][3], tags[33922][4]
    step = tags[33550][0]
    json.dump(dict(kind='lonlat', lon0=lon0, lat0=lat0, dlon=step, dlat=step, w=w, h=h, base_m=base, scale_m=scale,
                   note='lon0/lat0 are the top-left corner; rows run south',
                   source='USGS 3DEP 1 m DEM, HI_Hawaii_Island_Lidar_NOAA_2017, via the 3DEPElevation ImageServer'),
              open(os.path.join(INPUTS, 'summit_1m.json'), 'w', encoding='utf-8'), indent=1)
    print('lidar', w, 'x', h, 'px,', round(float(z.min()), 1), '-', round(float(z.max()), 1), 'm')


def main():
    cache = sys.argv[sys.argv.index('--cache') + 1] if '--cache' in sys.argv else os.path.join(tempfile.gettempdir(), 'hawaiidiff-tiles')
    os.makedirs(cache, exist_ok=True)
    os.makedirs(INPUTS, exist_ok=True)
    lidar(cache)

    z = 15
    cx, cy = dem.mercator_px(*SUMMIT_CENTER, z)
    half = int(round(SUMMIT_HALF_M / dem.metres_per_px(SUMMIT_CENTER[0], z)))
    px0, py0 = int(cx) - half, int(cy) - half
    vals = window(z, px0, py0, 2 * half, 2 * half, cache)
    dem.write_heightmap(os.path.join(INPUTS, 'summit_z15.png'), os.path.join(INPUTS, 'summit_z15.json'),
                        2 * half, 2 * half, vals,
                        dict(zoom=z, px0=px0, py0=py0, base_m=3800.0,
                             source='AWS Terrain Tiles (Terrarium), USGS 3DEP-derived'))
    print('summit', 2 * half, 'px', round(min(vals), 1), '-', round(max(vals), 1), 'm')

    z = 14
    cx, cy = dem.mercator_px(*SUMMIT_CENTER, z)
    half = int(round(MOUNTAIN_HALF_M / dem.metres_per_px(SUMMIT_CENTER[0], z)))
    px0, py0 = int(cx) - half, int(cy) - half
    vals = window(z, px0, py0, 2 * half, 2 * half, cache)
    dem.write_heightmap(os.path.join(INPUTS, 'mountain_z14.png'), os.path.join(INPUTS, 'mountain_z14.json'),
                        2 * half, 2 * half, vals,
                        dict(zoom=z, px0=px0, py0=py0, base_m=0.0,
                             source='AWS Terrain Tiles (Terrarium), USGS 3DEP-derived'))
    print('mountain', 2 * half, 'px', round(min(vals), 1), '-', round(max(vals), 1), 'm')

    z = 9
    x0, y0 = dem.mercator_px(REGION['lat'][1], REGION['lon'][0], z)
    x1, y1 = dem.mercator_px(REGION['lat'][0], REGION['lon'][1], z)
    px0, py0, w, h = int(x0), int(y0), int(x1) - int(x0) + 1, int(y1) - int(y0) + 1
    vals = [max(v, 0.0) for v in window(z, px0, py0, w, h, cache)]   # sea level for the ocean
    dem.write_heightmap(os.path.join(INPUTS, 'region_z9.png'), os.path.join(INPUTS, 'region_z9.json'),
                        w, h, vals,
                        dict(zoom=z, px0=px0, py0=py0, base_m=0.0,
                             source='AWS Terrain Tiles (Terrarium), USGS 3DEP-derived'))
    print('region', w, 'x', h, 'px, max', round(max(vals), 1), 'm')


if __name__ == '__main__':
    main()
