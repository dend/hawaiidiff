"""The real 360 degree skyline seen from the summit of Mauna Kea.

Run from the repo root (stdlib only, ~1 minute):
    python -I tools/3d/skyline.py

Inputs: tools/3d/inputs/summit_z15 and region_z9 heightmaps (see fetch_dem.py).
Writes:
    data/skyline.json       apparent elevation of the horizon every 0.5 deg of azimuth
    static/3d/skyline.svg   the whole profile as one thin polyline

Method: from an eye 1.7 m above the published summit elevation (4,207 m) at Puʻu Wēkiu, march outward along each azimuth
to 300 km, sampling the summit DEM near the summit and the regional DEM beyond. The
apparent elevation of a point at distance d and height h is
    atan((h - h_eye - d^2 / (2 R_eff)) / d),  R_eff = R / (1 - k), k = 0.13,
which folds in earth curvature and standard refraction. The skyline is the maximum over d.
Over open ocean it is the sea horizon, about -1.94 deg; Mauna Loa, Haleakalā and the
islands beyond Maui rise above it. The first 60 m are skipped: they are the summit
cone's own top, which the 4.5 m DEM smooths.
"""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import dem  # noqa: E402

SUMMIT = (19.8207, -155.4681)
SUMMIT_M = 4207.0   # published summit elevation; the 4.5 m DEM smooths the cone top to ~4198 m
EYE_M = 1.7
K = 0.13
R_EFF = dem.EARTH_R / (1 - K)
STEP_DEG = 0.5
PEAKS = [   # geographic summits, for labels
    ('Mauna Loa', 19.4756, -155.6054),
    ('Hualālai', 19.6925, -155.8703),
    ('Kohala', 20.0856, -155.7175),
    ('Haleakalā', 20.7097, -156.2533),
]

def destination(lat, lon, az_deg, d):
    """Point d metres from (lat, lon) along azimuth az (spherical, fine at island scale)."""
    la, lo, az = math.radians(lat), math.radians(lon), math.radians(az_deg)
    a = d / dem.EARTH_R
    la2 = math.asin(math.sin(la) * math.cos(a) + math.cos(la) * math.sin(a) * math.cos(az))
    lo2 = lo + math.atan2(math.sin(az) * math.sin(a) * math.cos(la), math.cos(a) - math.sin(la) * math.sin(la2))
    return math.degrees(la2), math.degrees(lo2)


def bearing_distance(lat1, lon1, lat2, lon2):
    la1, la2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(dl)
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin(dl / 2) ** 2
    return math.degrees(math.atan2(y, x)) % 360, 2 * dem.EARTH_R * math.asin(math.sqrt(h))


def apparent(h, h_eye, d):
    return math.degrees(math.atan((h - h_eye - d * d / (2 * R_EFF)) / d))


def distances():
    d = 60.0
    while d < 300000:
        yield d
        d += 4.0 if d < 2500 else 40.0 if d < 25000 else 150.0


def compute():
    near = dem.Heightmap(os.path.join(HERE, 'inputs', 'summit_z15.png'), os.path.join(HERE, 'inputs', 'summit_z15.json'))
    far = dem.Heightmap(os.path.join(HERE, 'inputs', 'region_z9.png'), os.path.join(HERE, 'inputs', 'region_z9.json'))
    h_eye = max(near.at(*SUMMIT), SUMMIT_M) + EYE_M
    ds = list(distances())
    alts = []
    for i in range(int(360 / STEP_DEG)):
        az = i * STEP_DEG
        best = -90.0
        for d in ds:
            lat, lon = destination(*SUMMIT, az, d)
            if near.contains(lat, lon):
                h = near.at(lat, lon)
            elif far.contains(lat, lon):
                h = far.at(lat, lon)
            else:
                h = 0.0
            a = apparent(max(h, 0.0), h_eye, d)
            if a > best:
                best = a
        alts.append(round(best, 3))
    peaks = []
    for name, lat, lon in PEAKS:
        az, d = bearing_distance(*SUMMIT, lat, lon)
        h = far.at(lat, lon)
        alt = apparent(h, h_eye, d)
        on = alt >= alts[int(round(az / STEP_DEG)) % len(alts)] - 0.05
        peaks.append(dict(name=name, az=round(az, 1), alt=round(alt, 3), distance_km=round(d / 1000, 1),
                          elevation_m=round(h), on_skyline=on))
    return h_eye, alts, peaks


def main():
    h_eye, alts, peaks = compute()
    sea = round(min(alts), 3)
    out = dict(v=1, step=STEP_DEG, observer=dict(lat=SUMMIT[0], lon=SUMMIT[1], eye_m=round(h_eye, 1)),
               refraction_k=K, sea_horizon=sea, alt=alts, peaks=peaks,
               source='AWS Terrain Tiles (Terrarium), USGS 3DEP-derived; computed by tools/3d/skyline.py')
    json.dump(out, open(os.path.join(ROOT, 'data', 'skyline.json'), 'w', encoding='utf-8'), separators=(',', ':'),
              ensure_ascii=False)

    # SVG: x = azimuth * 10, y = (top - alt) * 10 * EXAG; viewBox 0 0 3600 H
    exag = 12
    top = max(alts) + 0.1
    hgt = round((top - sea + 0.1) * 10 * exag)
    pts = ' '.join(f'{round(i * STEP_DEG * 10, 1)},{round((top - a) * 10 * exag, 1)}' for i, a in enumerate(alts + alts[:1]))
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 3600 {hgt}" preserveAspectRatio="none">\n'
           f'<!-- Skyline from Puu Wekiu (summit of Mauna Kea), azimuth 0-360 deg left to right. '
           f'x = azimuth_deg * 10; y = ({top:.3f} - apparent_elevation_deg) * {10 * exag} '
           f'(vertical exaggeration {exag}x). Data: data/skyline.json -->\n'
           f'<polyline fill="none" stroke="currentColor" stroke-width="1" vector-effect="non-scaling-stroke" '
           f'points="{pts}"/>\n</svg>\n')
    os.makedirs(os.path.join(ROOT, 'static', '3d'), exist_ok=True)
    open(os.path.join(ROOT, 'static', '3d', 'skyline.svg'), 'w', encoding='utf-8').write(svg)

    print(f'eye {h_eye:.1f} m, sea horizon {sea} deg, max {max(alts)} deg at {alts.index(max(alts)) * STEP_DEG} deg')
    for p in peaks:
        print(p)


if __name__ == '__main__':
    main()
