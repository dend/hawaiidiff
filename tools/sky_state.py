#!/usr/bin/env python3
"""Write data/sky.json: the Sun and Moon over the Mauna Kea summit at every collection run.

Scans the snapshot filenames under static/images/*/ and archive/*/ (YYYY_MM_DD_HH_MM.webp,
America/Los_Angeles wall-clock time, see collector/fetch-snapshots.sh) and records, for each
distinct timestamp, the Sun and Moon altitude/azimuth, the Moon's illuminated fraction and the
sky phase. Python 3 standard library only; the output is deterministic.

This mirrors assets/js/sky.js (same algorithms, same constants). Usage: python3 tools/sky_state.py
"""
import datetime as dt
import json
import math
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT = os.path.join(ROOT, 'data', 'sky.json')
SITE = {'lat': 19.8207, 'lon': -155.4681, 'elev': 4207}
STEM = re.compile(r'^(\d{4})_(\d{2})_(\d{2})_(\d{2})_(\d{2})\.webp$')

# Apparent horizon at the summit: refraction and semi-diameter (0.833 deg) plus 1.90 deg of dip
HORIZON = -2.73

D = math.pi / 180
R = 180 / math.pi


def norm(a):
    return a % 360.0


def julian(t):
    return t.timestamp() / 86400.0 + 2440587.5


def centuries(j):
    return (j - 2451545.0) / 36525


def gmst(j):
    return norm(280.46061837 + 360.98564736629 * (j - 2451545.0) + 0.000387933 * centuries(j) ** 2)


def obliquity(j):
    return 23.439291 - 0.0130042 * centuries(j)


def ecliptic_to_equatorial(lam, beta, eps):
    l, b, e = lam * D, beta * D, eps * D
    ra = math.atan2(math.sin(l) * math.cos(e) - math.tan(b) * math.sin(e), math.cos(l))
    dec = math.asin(math.sin(b) * math.cos(e) + math.cos(b) * math.sin(e) * math.sin(l))
    return norm(ra * R), dec * R


def horizontal(ra, dec, j):
    h = (gmst(j) + SITE['lon'] - ra) * D
    d, p = dec * D, SITE['lat'] * D
    alt = math.asin(math.sin(p) * math.sin(d) + math.cos(p) * math.cos(d) * math.cos(h))
    az = math.atan2(-math.sin(h) * math.cos(d), math.cos(p) * math.sin(d) - math.sin(p) * math.cos(d) * math.cos(h))
    return alt * R, norm(az * R)


def sun_equatorial(j):
    t = centuries(j)
    l0 = norm(280.46646 + 36000.76983 * t)
    m = norm(357.52911 + 35999.05029 * t) * D
    c = (1.914602 - 0.004817 * t) * math.sin(m) + 0.019993 * math.sin(2 * m) + 0.000289 * math.sin(3 * m)
    lam = l0 + c - 0.00569 - 0.00478 * math.sin((125.04 - 1934.136 * t) * D)
    au = 1.000001018 * (1 - 0.016708634 ** 2) / (1 + 0.016708634 * math.cos(m + c * D))
    ra, dec = ecliptic_to_equatorial(lam, 0, obliquity(j))
    return ra, dec, lam, au


# Leading terms of Meeus ch. 47: (D, M, M', F, longitude 1e-6 deg, distance m) and (D, M, M', F, latitude 1e-6 deg)
MOON_LR = [(0,0,1,0,6288774,-20905355),(2,0,-1,0,1274027,-3699111),(2,0,0,0,658314,-2955968),(0,0,2,0,213618,-569925),(0,1,0,0,-185116,48888),(0,0,0,2,-114332,-3149),(2,0,-2,0,58793,246158),(2,-1,-1,0,57066,-152138),(2,0,1,0,53322,-170733),(2,-1,0,0,45758,-204586),(0,1,-1,0,-40923,-129620),(1,0,0,0,-34720,108743),(0,1,1,0,-30383,104755),(2,0,0,-2,15327,10321),(0,0,1,2,-12528,0),(0,0,1,-2,10980,79661),(4,0,-1,0,10675,-34782),(0,0,3,0,10034,-23210),(4,0,-2,0,8548,-21636),(2,1,-1,0,-7888,24208),(2,1,0,0,-6766,30824),(1,0,-1,0,-5163,-8379),(1,1,0,0,4987,-16675),(2,-1,1,0,4036,-12831),(2,0,2,0,3994,-10445),(4,0,0,0,3861,-11650),(2,0,-3,0,3665,14403),(0,1,-2,0,-2689,-7003),(2,0,-1,2,-2602,0),(2,-1,-2,0,2390,10056)]
MOON_B = [(0,0,0,1,5128122),(0,0,1,1,280602),(0,0,1,-1,277693),(2,0,0,-1,173237),(2,0,-1,1,55413),(2,0,-1,-1,46271),(2,0,0,1,32573),(0,0,2,1,17198),(2,0,1,-1,9266),(0,0,2,-1,8822),(2,-1,0,-1,8216),(2,0,-2,-1,4324),(2,0,1,1,4200),(2,1,0,-1,-3359),(2,-1,-1,1,2463),(2,-1,0,1,2211),(2,-1,-1,-1,2065),(0,1,-1,-1,-1870),(4,0,-1,-1,1828),(0,1,0,1,-1794)]


def moon_equatorial(j):
    t = centuries(j)
    lp = norm(218.3164477 + 481267.88123421 * t)
    dm = norm(297.8501921 + 445267.1114034 * t)
    m = norm(357.5291092 + 35999.0502909 * t)
    mp = norm(134.9633964 + 477198.8675055 * t)
    f = norm(93.272095 + 483202.0175233 * t)
    e = 1 - 0.002516 * t
    sl = sr = sb = 0.0
    for cd, cm, cmp, cf, cl, cr in MOON_LR:
        arg = (cd * dm + cm * m + cmp * mp + cf * f) * D
        ee = e ** abs(cm)
        sl += cl * ee * math.sin(arg)
        sr += cr * ee * math.cos(arg)
    for cd, cm, cmp, cf, cb in MOON_B:
        sb += cb * e ** abs(cm) * math.sin((cd * dm + cm * m + cmp * mp + cf * f) * D)
    a1, a2, a3 = norm(119.75 + 131.849 * t), norm(53.09 + 479264.29 * t), norm(313.45 + 481266.484 * t)
    sl += 3958 * math.sin(a1 * D) + 1962 * math.sin((lp - f) * D) + 318 * math.sin(a2 * D)
    sb += (-2235 * math.sin(lp * D) + 382 * math.sin(a3 * D) + 175 * math.sin((a1 - f) * D)
           + 175 * math.sin((a1 + f) * D) + 127 * math.sin((lp - mp) * D) - 115 * math.sin((lp + mp) * D))
    lam, beta, km = norm(lp + sl / 1e6), sb / 1e6, 385000.56 + sr / 1000
    ra, dec = ecliptic_to_equatorial(lam, beta, obliquity(j))
    return ra, dec, lam, beta, km


def topocentric(ra, dec, km, j):
    """Parallax for an observer on the summit (Meeus ch. 40)."""
    p = SITE['lat'] * D
    u = math.atan(0.99664719 * math.tan(p))
    rs = 0.99664719 * math.sin(u) + SITE['elev'] / 6378140 * math.sin(p)
    rc = math.cos(u) + SITE['elev'] / 6378140 * math.cos(p)
    sp = 6378.14 / km
    h, d = (gmst(j) + SITE['lon'] - ra) * D, dec * D
    dra = math.atan2(-rc * sp * math.sin(h), math.cos(d) - rc * sp * math.cos(h))
    dec2 = math.atan2((math.sin(d) - rs * sp) * math.cos(dra), math.cos(d) - rc * sp * math.cos(h))
    return norm(ra + dra * R), dec2 * R


def sky_phase(sun_alt):
    if sun_alt >= HORIZON:
        return 'day'
    if sun_alt >= -6:
        return 'civil'
    if sun_alt >= -12:
        return 'nautical'
    if sun_alt >= -18:
        return 'astronomical'
    return 'night'


def sky_state(t):
    """Sun and topocentric Moon (no refraction, as Subaru reports it) at an aware datetime."""
    j = julian(t)
    sra, sdec, slam, au = sun_equatorial(j)
    sun_alt, sun_az = horizontal(sra, sdec, j)
    mra, mdec, mlam, mbeta, km = moon_equatorial(j)
    moon_alt, moon_az = horizontal(*topocentric(mra, mdec, km, j), j)
    psi = math.acos(math.cos(mbeta * D) * math.cos((mlam - slam) * D))
    sun_km = au * 149597870.7
    phase_angle = math.atan2(sun_km * math.sin(psi), km - sun_km * math.cos(psi))
    return {
        'sun': [round(sun_alt, 1), round(sun_az, 1)],
        'moon': [round(moon_alt, 1), round(moon_az, 1)],
        'illum': round((1 + math.cos(phase_angle)) / 2, 2),
        'waxing': norm(mlam - slam) < 180,
        'phase': sky_phase(sun_alt),
    }


def pacific_offset_hours(local):
    """US Pacific UTC offset for a naive wall-clock time (-7 in daylight time, -8 otherwise).

    Daylight time runs from the second Sunday in March, 02:00, to the first Sunday in
    November, 02:00 (Energy Policy Act of 2005). The repeated hour in November resolves to
    standard time.
    """
    def nth_sunday(month, n):
        first = dt.datetime(local.year, month, 1)
        return first + dt.timedelta(days=(6 - first.weekday()) % 7 + 7 * (n - 1))
    start = nth_sunday(3, 2).replace(hour=2)
    end = nth_sunday(11, 1).replace(hour=1)
    return -7 if start <= local < end else -8


def to_utc(local):
    try:
        from zoneinfo import ZoneInfo
        return local.replace(tzinfo=ZoneInfo('America/Los_Angeles')).astimezone(dt.timezone.utc)
    except Exception:  # no tz database (e.g. Windows without tzdata)
        return (local - dt.timedelta(hours=pacific_offset_hours(local))).replace(tzinfo=dt.timezone.utc)


def stems():
    found = set()
    for top in ('static/images', 'archive'):
        base = os.path.join(ROOT, top)
        if not os.path.isdir(base):
            continue
        for camera in os.listdir(base):
            folder = os.path.join(base, camera)
            if os.path.isdir(folder):
                found.update(name[:-5] for name in os.listdir(folder) if STEM.match(name))
    return sorted(found)


def main():
    runs = {}
    for stem in stems():
        local = dt.datetime(*map(int, stem.split('_')))
        runs[stem] = sky_state(to_utc(local))
    with open(OUTPUT, 'w', encoding='utf-8', newline='\n') as out:
        json.dump({'v': 1, 'site': SITE, 'runs': runs}, out, sort_keys=True, separators=(',', ':'))
        out.write('\n')
    print(f'{len(runs)} runs -> {os.path.relpath(OUTPUT, ROOT)}')


if __name__ == '__main__':
    main()
