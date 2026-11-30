<p align="center">
  <a href="https://hawaiidiff.com"><img src=".github/banner.jpg" alt="HawaiiDiff: Mauna Kea observatory cameras. The summit of Mauna Kea and its observatories at dusk, above a sea of clouds." width="100%"></a>
</p>

<p align="center">
  <a href="https://github.com/dend/hawaiidiff/actions/workflows/deploy.yml"><img src="https://github.com/dend/hawaiidiff/actions/workflows/deploy.yml/badge.svg" alt="Deploy to Cloudflare Pages"></a>
  <a href="https://github.com/dend/hawaiidiff/actions/workflows/fetch-snapshots.yml"><img src="https://github.com/dend/hawaiidiff/actions/workflows/fetch-snapshots.yml/badge.svg" alt="Fetch Camera Snapshots"></a>
  <a href="https://hawaiidiff.com"><img src="https://img.shields.io/website?url=https%3A%2F%2Fhawaiidiff.com&label=hawaiidiff.com" alt="hawaiidiff.com"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/dend/hawaiidiff" alt="MIT License"></a>
</p>

[HawaiiDiff](https://hawaiidiff.com) collects snapshots from the observatory cameras on the summit of Mauna Kea, Hawaiʻi, and keeps every one of them.

- The home page shows the summit as a 3D model, lit for the time of the newest snapshot. Each observatory's cameras open from its label.
- Each camera has a page where any two snapshots can be compared by wipe, by blinking between them, or as a pixel difference. A comparison is a shareable link.
- Cameras that stop updating, or keep sending the same image, are detected at build time and moved to their own section.
- A red light mode keeps the page usable at night without spoiling dark adaptation.

## Run it locally

| Tool | Version | Needed for |
|---|---|---|
| [Hugo](https://gohugo.io/installation/), extended edition | 0.158 or later | Building the site |
| Bash, curl, jq, cwebp | | Collecting snapshots |
| Python 3 | | The sky state, the skyline and the 3D inputs (standard library only) |
| Blender, ffmpeg | Blender 5.2 | Re-rendering the summit model, the mark and the social images (optional) |
| fontTools, brotli | | Rebuilding the social card's fonts (optional) |

```bash
hugo server       # http://localhost:1313
hugo --minify     # builds the site into public/
```

## How it works

| Step | Where | What happens |
|---|---|---|
| Collect | `collector/fetch-snapshots.sh`, run by `.github/workflows/fetch-snapshots.yml` | Downloads each camera's image and converts it to WebP. When a camera's own address fails, it uses the Maunakea Weather Center's copy, if that is less than an hour old. |
| Sky state | `tools/sky_state.py` | Computes the Sun and Moon at every snapshot time into `data/sky.json` |
| Store | `archive/`, `static/images/` | Every snapshot stays in `archive/`. The latest 11 of each camera are copied to `static/images/` for the build. |
| Build | Hugo | Reads the snapshot times, makes thumbnails, flags cameras that stopped or froze, and renders every page |
| Deploy | `.github/workflows/deploy.yml` | Builds the site and uploads it to Cloudflare Pages |

Snapshots are named by their time in America/Los_Angeles, as `YYYY_MM_DD_HH_MM.webp`. The site shows times in HST. Collection is scheduled every 20 minutes, but GitHub starts scheduled runs late, so new snapshots arrive every few hours.

## Cameras

Cameras are defined in `data/cameras.json`, against the schema in `collector/contracts/cameras-schema.json`. Each camera's description lives in `content/cameras/<id>.md`.

| Field | Required | Meaning |
|---|---|---|
| `id` | Yes | Used in URLs and folder names |
| `name` | Yes | Display name |
| `uri` | Yes | The camera's image URL |
| `mirror` | | The camera's id on the Maunakea Weather Center's camera page, used when `uri` fails |
| `facility` | | The facility it is mounted on, an id in `data/facilities.json` |
| `group` | | `observatories`, `landscape` or `sky`: the home page section it appears in |
| `kind` | | `fixed`, `ptz` or `allsky`. Difference mode is off for `ptz` cameras, whose framing moves. |
| `direction` | | Compass direction, or `Up` |
| `bearing_deg`, `hfov_deg` | | The centre of the view in degrees from true north, and its approximate width |
| `lat`, `lon`, `elevation_m` | | Position, for the summit model |
| `looks_toward` | | A short phrase naming what is in view |
| `keepout` | | Rectangles over burned-in text, masked in difference mode |

## Deployment

The deploy workflow publishes the site on every push to `main` and after every successful snapshot run, and a preview for each pull request from this repository. It needs two repository secrets. Without them it builds the site and skips the upload.

| Secret | Value |
|---|---|
| `CLOUDFLARE_API_TOKEN` | An API token with the Account > Cloudflare Pages > Edit permission |
| `CLOUDFLARE_ACCOUNT_ID` | The Cloudflare account ID |

## Regenerating the renders and data

The renders, fonts and data these scripts produce are committed, so none of them is needed to build the site.

| Script | Writes | Run with |
|---|---|---|
| `tools/3d/fetch_dem.py`, `tools/3d/fetch_osm.py` | Terrain and map inputs in `tools/3d/inputs/` (needs network) | `python -I` |
| `tools/3d/skyline.py` | `data/skyline.json`, the horizon seen from the summit | `python -I` |
| `tools/3d/build_summit.py` | The summit renders in `static/3d/` and `data/summit-map.json` | Blender |
| `tools/3d/build_mark.py` | The mark, the favicons, the social card and this banner | Blender |
| `tools/3d/build_mark.py --fonts` | The social card's Overpass instances in `tools/3d/inputs/` | `python -I`, with fontTools |
| `tools/sky_state.py` | `data/sky.json` (the snapshot workflow runs it) | `python3` |

Run the Blender scripts from the repository root as `blender --background --factory-startup --python <script>`. Keep image files out of `data/`: a single one there stops Hugo from reading the folder, which is why the 3D inputs live in `tools/3d/inputs/`.

## Repository layout

| Path | Contents |
|---|---|
| `archive/` | Every snapshot, by camera |
| `assets/` | CSS and JavaScript, bundled by Hugo |
| `collector/` | The snapshot collector and the camera schema |
| `content/` | The About page and each camera's description |
| `data/` | Cameras, facilities, sky state, the skyline and the summit map |
| `layouts/` | Hugo templates |
| `static/` | Summit renders, brand images, favicons, fonts and the latest snapshots |
| `tools/` | The sky state script and the 3D pipeline |
| `.github/` | Workflows, the snapshot bot's commit script and this banner |

## Credits

- Images: the observatories' cameras, via the [Maunakea Weather Center](http://mkwc.ifa.hawaii.edu/current/cams/index.cgi?mode=multi), University of Hawaiʻi at Hilo
- Terrain: the USGS 3DEP 1 m lidar elevation model (public domain) and AWS Terrain Tiles
- Facility and road positions: © OpenStreetMap contributors, under the ODbL 1.0, credited in the site's footer
- Type: [Overpass](https://overpassfont.org/), under the SIL Open Font License 1.1 (`static/fonts/OFL.txt`)

The site loads nothing from other servers.

## License

[MIT](LICENSE)
