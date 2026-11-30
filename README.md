# HawaiiDiff

A static website that displays real-time snapshots from telescope cameras on Mauna Kea, Hawaii. Built with Hugo and automated snapshot collection via GitHub Actions.

## Features

- 🌋 **34 Camera Feeds** - Snapshots from the observatories on Mauna Kea, grouped by what each camera sees
- 🌗 **Sky State** - The Sun and Moon at every frame, used to light the summit model and to pair snapshots for comparison
- 🔀 **Diff** - Compare two snapshots by wipe, blink or pixel difference, paired automatically by sun altitude. Comparisons are shareable links
- 🗺️ **Summit Model** - A Blender-rendered model of the summit shows where each camera stands and what it looks at
- 🧊 **Honest Freshness** - Cameras that stopped sending images, or keep sending the same one, are detected at build time
- 🔴 **Red Light** - A red interface for reading at night without losing dark adaptation
- 🔎 **Discoverable** - Canonical URLs, descriptions, Open Graph and X cards (each camera page shares its newest snapshot), a sitemap and robots.txt

## Prerequisites

- [Hugo](https://gohugo.io/installation/) extended edition, v0.158.0 or later (the deploy workflow uses v0.168.0). The extended edition makes the WebP thumbnails, and `js.Build` bundles the JavaScript without Node.
- Python 3 (standard library only) for `tools/sky_state.py`
- Blender 5.2 (optional, only to re-render the summit model with `tools/3d/build_summit.py` or the mark, favicons and social card with `tools/3d/build_mark.py`)
- Bash shell (for snapshot collection script)
- `jq` (JSON processor)
- `cwebp` (for WebP image conversion)
- `curl` (for downloading images)

## Quick Start

### Local Development

1. Clone the repository:
   ```bash
   git clone https://github.com/dend/hawaiidiff.git
   cd hawaiidiff
   ```

2. Run the development server:
   ```bash
   hugo server -D
   ```

3. Open your browser to `http://localhost:1313`

### Building for Production

Build the static site:

```bash
hugo --minify
```

Output will be in the `public/` directory, ready for deployment to any static hosting service.

### Deployment

`.github/workflows/deploy.yml` builds the site with Hugo and deploys it to the `hawaiidiff` Cloudflare Pages project with Wrangler:

- Production: on every push to `main`, and after every successful snapshot run (the snapshot bot's merges start no workflows by themselves)
- Previews: for pull requests from branches in this repository, except the snapshot bot's, which change only images and `data/sky.json`

It needs two repository secrets: `CLOUDFLARE_API_TOKEN`, an API token with the Account > Cloudflare Pages > Edit permission, and `CLOUDFLARE_ACCOUNT_ID`. Without them the workflow still builds the site as a check and skips the deploy. Turn off the Pages project's own automatic Git deployments, so each change deploys once, from the workflow.

## Camera Configuration

Cameras are configured in `data/cameras.json`. Each camera requires:

```json
{
  "id": "camera-slug",
  "name": "Display Name",
  "uri": "https://example.com/snapshot.jpg",
  "direction": "N"
}
```

**Fields:**
- `id`: Unique identifier (used in URLs and file paths)
- `name`: Display name shown in the UI
- `uri`: Source URL for snapshot images
- `direction` (optional): Compass direction (N, NE, E, SE, S, SW, W, NW, Up, or location like "Hilo")

Optional fields used by the site's layout (see `collector/contracts/cameras-schema.json`):
- `facility`: Facility the camera is mounted on (an id in `data/facilities.json`)
- `group`: `observatories`, `landscape` or `sky`, what the picture shows and so the band the camera appears in
- `mirror`: The camera's id on the Maunakea Weather Center's camera page, whose copy of the image the collector uses when `uri` fails
- `kind`: `fixed`, `ptz` or `allsky`. Diff is disabled for `ptz` cameras because their framing moves
- `bearing_deg`, `hfov_deg`: Direction and approximate field of view
- `lat`, `lon`, `elevation_m`: Camera position, used by the summit model
- `looks_toward`: Short phrase naming what is in view
- `keepout`: Normalized rectangles over burned-in text, masked in Diff mode

Each camera's field note lives in `content/cameras/<id>.md`.

## Snapshot Collection

The `collector/fetch-snapshots.sh` script downloads and converts camera snapshots to WebP format. It:

- Downloads images from camera URIs
- Falls back to the Maunakea Weather Center's copy of the image (the camera's `mirror` id) when a URI fails or returns something that is not an image, if that copy is less than an hour old
- Converts to WebP format (80% quality)
- Saves with timestamp: `YYYY_MM_DD_HH_MM.webp`
- Keeps the 11 most recent snapshots per camera
- Runs from GitHub Actions on a 20-minute schedule (GitHub starts scheduled runs late, so in practice every few hours)

After each collection, `tools/sky_state.py` computes the Sun and Moon state for every snapshot time and writes `data/sky.json`. Filenames are America/Los_Angeles wall-clock times.

### Manual Execution

```bash
./collector/fetch-snapshots.sh
```

### Install Dependencies (macOS)

```bash
brew install jq webp
```

## Project Structure

```
hawaiidiff/
├── .github/
│   ├── scripts/          # Signed commits for the snapshot bot
│   └── workflows/        # Snapshot collection and deployment
├── assets/
│   ├── css/             # Stylesheets (main.css)
│   └── js/              # JavaScript modules, bundled by Hugo's js.Build
├── collector/
│   ├── fetch-snapshots.sh   # Snapshot collection script
│   └── contracts/           # JSON schema for cameras
├── content/
│   ├── about.md         # About page content
│   └── cameras/         # A field note for each camera
├── data/
│   ├── cameras.json     # Camera configuration
│   ├── facilities.json  # Observatories and distant landmarks
│   ├── sky.json         # Sun and Moon state per snapshot time (generated)
│   ├── skyline.json     # The real 360° horizon from the summit (generated)
│   └── summit-map.json  # Pins and view wedges for the summit renders (generated)
├── archive/             # Source of truth - ALL camera snapshots (archived)
│   ├── cfht-c3/
│   ├── cfht-c4/
│   └── ...
├── layouts/
│   ├── index.html       # Homepage template
│   ├── cameras/
│   │   └── single.html  # Camera detail page
│   ├── page/
│   │   └── single.html  # Generic page template
│   └── partials/        # Reusable components
├── static/
│   ├── 3d/              # Pre-rendered summit model (Blender)
│   ├── brand/           # The logo's mark at 1x, 2x and 3x, and the social card og.jpg (generated)
│   ├── favicon/         # Site favicons, from the same render (generated)
│   ├── fonts/           # Overpass (SIL OFL 1.1)
│   └── images/          # Hugo build - LAST 11 snapshots only (per camera)
├── tools/
│   ├── sky_state.py     # Writes data/sky.json
│   └── 3d/              # Blender pipeline for the summit model, the mark and the social card (inputs in tools/3d/inputs/)
├── hugo.toml            # Hugo configuration
└── README.md
```

Keep images out of `data/`: a single PNG there makes Hugo drop all of `site.Data`, so the summit model's inputs live in `tools/3d/inputs/`.

## How It Works

1. **Snapshot Collection**: GitHub Actions runs `fetch-snapshots.sh` on a 20-minute schedule
2. **Image Processing**: Downloaded images are converted to WebP format
3. **Storage Strategy**: 
   - All images saved to `archive/{camera-id}/` (source of truth, full archive)
   - Last 11 images copied to `static/images/{camera-id}/` (for Hugo build only)
   - This prevents Cloudflare Pages build limits by keeping the build directory small
4. **Site Generation**: Hugo parses snapshot times, makes thumbnails, detects frozen and silent feeds, and renders every page with absolute HST times in North American format ("November 28, 2026, 5:45 PM HST")
5. **JavaScript Enhancement**: Optional. Adds relative ages, the summit clock, the observatory panels on the summit model, the comparator and search. Every page reads correctly without it

## Camera Pages

Each camera has:
- **Stage**: The latest snapshot at its native aspect ratio, with View, Wipe, Blink and Diff modes
- **Timeline**: Recent snapshots on a strip shaded by the Sun's altitude, so gaps and nights are visible
- **Locator**: Where the camera stands on the summit and what is in view
- **Navigation**: Previous and next camera in the home page's order, with the arrow keys
- **Timestamp Display**: HST in North American format ("November 28, 2026, 5:45 PM HST"), plus how long ago
- **GitHub Integration**: Links to view full snapshot history

## Credits

- Images: the observatories' cameras, via the [Maunakea Weather Center](http://mkwc.ifa.hawaii.edu/current/cams/index.cgi?mode=multi), University of Hawaiʻi at Hilo
- Terrain: the USGS 3DEP 1 m lidar elevation model (public domain) and AWS Terrain Tiles
- Facility and road positions: © OpenStreetMap contributors, under the ODbL 1.0, credited in the site's footer
- Type: [Overpass](https://overpassfont.org/), under the SIL Open Font License 1.1 (`static/fonts/OFL.txt`), vendored in `static/fonts/` with static instances for the social card in `tools/3d/inputs/`

The site loads nothing from other servers. Blender, fontTools and Python are only needed to regenerate the committed renders, fonts and data.

## License

See [LICENSE](LICENSE) file for details.
