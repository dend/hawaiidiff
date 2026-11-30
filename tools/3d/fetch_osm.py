"""Download the OpenStreetMap features the summit model drapes onto the terrain.

Run once (needs network), from the repo root:
    python -I tools/3d/fetch_osm.py [--from overpass.json]

Writes tools/3d/inputs/osm.json: roads (asphalt, gravel, track), graded pads (parking
areas and building footprints), telescope positions with their diameters, and building
footprints with the tags the models use (name, height, levels, roof shape). Footpaths and
trails are left out.
Data © OpenStreetMap contributors, ODbL 1.0 (https://www.openstreetmap.org/copyright).
"""
import json
import os
import sys
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BBOX = '19.808,-155.490,19.840,-155.452'
QUERY = f"""[out:json][timeout:60];
(way["highway"~"^(unclassified|service|track)$"]({BBOX});
 way["amenity"="parking"]({BBOX});
 way["building"]({BBOX});
 nwr["man_made"="telescope"]({BBOX});
 way["man_made"="observatory"]({BBOX}););
out geom;"""


def main():
    if '--from' in sys.argv:
        raw = json.load(open(sys.argv[sys.argv.index('--from') + 1], encoding='utf-8'))
    else:
        req = urllib.request.Request('https://overpass-api.de/api/interpreter',
                                     data=urllib.parse.urlencode({'data': QUERY}).encode(),
                                     headers={'User-Agent': 'HawaiiDiff-3D/1.0 (github.com/dend/hawaiidiff)'})
        raw = json.load(urllib.request.urlopen(req, timeout=120))

    roads, pads, telescopes, buildings = [], [], [], []
    for e in raw['elements']:
        tags = e.get('tags', {})
        pts = [[round(p['lat'], 6), round(p['lon'], 6)] for p in e.get('geometry', [])]
        hw = tags.get('highway')
        if hw in ('unclassified', 'service', 'track') and len(pts) > 1:
            surface = tags.get('surface', '')
            kind = 'asphalt' if surface in ('asphalt', 'paved') or hw == 'unclassified' else \
                'track' if hw == 'track' else 'gravel'
            roads.append(dict(kind=kind, pts=pts))
        elif (tags.get('amenity') == 'parking' or 'building' in tags) and len(pts) > 2:
            pads.append(pts)
        if 'building' in tags and len(pts) > 2:
            keep = ('name', 'building', 'height', 'building:levels', 'roof:shape', 'man_made', 'building:part')
            buildings.append(dict(id=e['id'], pts=pts, **{k.replace(':', '_'): tags[k] for k in keep if k in tags}))
        if tags.get('man_made') == 'telescope' and e['type'] == 'node':
            lat = e.get('lat') or (e.get('center') or {}).get('lat')
            lon = e.get('lon') or (e.get('center') or {}).get('lon')
            if lat is None and pts:
                lat = sum(p[0] for p in pts) / len(pts)
                lon = sum(p[1] for p in pts) / len(pts)
            if lat is not None:
                telescopes.append(dict(name=tags.get('name', ''), lat=round(lat, 6), lon=round(lon, 6),
                                       diameter=float(tags.get('telescope:diameter', 0) or 0),
                                       kind=tags.get('telescope:type', '')))

    out = dict(source='© OpenStreetMap contributors, ODbL 1.0', bbox=BBOX, roads=roads, pads=pads, telescopes=telescopes,
               buildings=buildings)
    os.makedirs(os.path.join(HERE, 'inputs'), exist_ok=True)
    json.dump(out, open(os.path.join(HERE, 'inputs', 'osm.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, separators=(',', ':'))
    print(len(roads), 'roads,', len(pads), 'pads,', len(telescopes), 'telescopes,', len(buildings), 'buildings')


if __name__ == '__main__':
    main()
