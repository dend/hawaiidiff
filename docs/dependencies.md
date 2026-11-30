# Dependencies

The project constitution asks for every new dependency to be justified in writing. Everything
here is vendored into the repository. The site has no runtime dependency on any external
service, and the build needs only Hugo.

| Dependency | Where | Why | License |
|---|---|---|---|
| Overpass (variable, latin and latin-ext WOFF2) | `static/fonts/` | The site's single typeface. System fonts render the ʻokina and kahakō in place names inconsistently, and its tabular figures keep times aligned. About 85 KB. The latin-ext file loads only on pages that use it. | SIL Open Font License 1.1 (`static/fonts/OFL.txt`) |
| Elevation data | `tools/3d/inputs/` | Terrain for the summit model (USGS 3DEP 1 m lidar, NOAA 2017 Hawaiʻi Island survey) and the skyline (AWS Terrain Tiles) | USGS / NOAA, public domain |
| Facility and road positions | `data/facilities.json`, `tools/3d/inputs/osm.json` | Pins, labels and roads on the summit model | © OpenStreetMap contributors, ODbL 1.0, credited in the site footer |
| Overpass at weights 500, 600 and 800 (static TTF, subset) and their kerning | `tools/3d/inputs/overpass-500.ttf`, `overpass-600.ttf`, `overpass-800.ttf`, `overpass-kern.json` | The wordmark and the line under it on the social card, which Blender renders. Blender cannot read the variable WOFF2 and ignores kerning, so `python -I tools/3d/build_mark.py --fonts` (fontTools) makes these from `static/fonts/overpass-latin.woff2` and the build applies the kerning itself. The card uses the site's own font. Not served. | SIL Open Font License 1.1 (`static/fonts/OFL.txt`) |

Design-time tools, not needed to build the site: Blender 5.2 (`tools/3d/build_summit.py`,
`tools/3d/build_mark.py`), fontTools (once, for the font files above) and
the Python 3 standard library (`tools/sky_state.py`, also run by the collector workflow). Their
outputs are committed.

Deployment, in `.github/workflows/deploy.yml`: the Hugo extended release binary (pinned to
0.168.0), `actions/checkout`, `actions/cache` (keeps processed images between builds) and
`cloudflare/wrangler-action`, Cloudflare's own action, which uploads `public/` to the Pages
project. Nothing from these reaches the site.
