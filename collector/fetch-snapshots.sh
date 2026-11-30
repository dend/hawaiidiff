#!/bin/bash
#
# fetch-snapshots.sh - Download and convert camera snapshots to WebP
#
# This script reads data/cameras.json, downloads images from each camera's URI,
# and converts them to WebP format. All snapshots are preserved indefinitely.
#
# When a camera's URI fails or returns something that is not an image, and the camera
# has a "mirror" id, the Maunakea Weather Center's copy is used instead: its camera page
# links the newest copy of each image as images/<mirror>/YYYYMMDD_HHMM.jpg (HST). The
# copy is used only when it is less than MIRROR_MAX_AGE seconds old. Needs GNU date.
#

set -e

# Configuration
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
CAMERAS_JSON="$ROOT_DIR/data/cameras.json"
ARCHIVE_DIR="$ROOT_DIR/archive"              # Source of truth - all images
STATIC_IMAGES_DIR="$ROOT_DIR/static/images"  # Hugo build - only last 11 images
WEBP_QUALITY=80
MAX_SNAPSHOTS=11
MIRROR_SITE="http://mkwc.ifa.hawaii.edu"
MIRROR_PAGE_URL="$MIRROR_SITE/current/cams/index.cgi?mode=multi"
MIRROR_MAX_AGE=3600

# Check dependencies
command -v jq >/dev/null 2>&1 || { echo "Error: jq is required but not installed." >&2; exit 1; }
command -v cwebp >/dev/null 2>&1 || { echo "Error: cwebp is required but not installed." >&2; exit 1; }
command -v curl >/dev/null 2>&1 || { echo "Error: curl is required but not installed." >&2; exit 1; }

# Validate cameras.json exists
if [ ! -f "$CAMERAS_JSON" ]; then
    echo "Error: cameras.json not found at $CAMERAS_JSON" >&2
    exit 1
fi

# Create directories if they don't exist
mkdir -p "$ARCHIVE_DIR"
mkdir -p "$STATIC_IMAGES_DIR"

# Get current timestamp for filename (always in Pacific Time)
TIMESTAMP=$(TZ="America/Los_Angeles" date +"%Y_%m_%d_%H_%M")

echo "Starting snapshot collection at $(date)"
echo "Timestamp: $TIMESTAMP"

# The weather center's camera page, fetched once for the mirror fallback (empty if it fails)
MIRROR_PAGE=$(mktemp)
trap 'rm -f "$MIRROR_PAGE"' EXIT
curl -sSL -f --max-time 30 -o "$MIRROR_PAGE" "$MIRROR_PAGE_URL" || : > "$MIRROR_PAGE"

# Download $1 into $TMP_FILE and convert it to $WEBP_FILE; fails on an error, an empty
# response or a file cwebp cannot read
fetch_webp() {
    curl -sSL -f --max-time 30 -o "$TMP_FILE" "$1" &&
        [ -s "$TMP_FILE" ] &&
        cwebp -q $WEBP_QUALITY "$TMP_FILE" -o "$WEBP_FILE" >/dev/null 2>&1
}

# Print the URL of the weather center's newest copy of mirror camera $1, if it is fresh
mirror_url() {
    local path stamp taken
    path=$(grep -oE "/current/cams/images/$1/[0-9]{8}_[0-9]{4}\.jpg" "$MIRROR_PAGE" | head -n 1)
    [ -n "$path" ] || return 1
    stamp=$(basename "$path" .jpg)
    taken=$(TZ="Pacific/Honolulu" date -d "${stamp:0:8} ${stamp:9:2}:${stamp:11:2}" +%s) || return 1
    [ $(( $(date +%s) - taken )) -le $MIRROR_MAX_AGE ] || return 1
    echo "$MIRROR_SITE$path"
}

# Read cameras from JSON and process each one
jq -c '.cameras[]' "$CAMERAS_JSON" | while read -r camera; do
    CAMERA_ID=$(echo "$camera" | jq -r '.id')
    CAMERA_NAME=$(echo "$camera" | jq -r '.name')
    CAMERA_URI=$(echo "$camera" | jq -r '.uri')
    CAMERA_MIRROR=$(echo "$camera" | jq -r '.mirror // empty')

    # Skip if URI is empty
    if [ -z "$CAMERA_URI" ] || [ "$CAMERA_URI" = "null" ] || [ "$CAMERA_URI" = "" ]; then
        echo "  Skipping $CAMERA_ID: No URI configured"
        continue
    fi
    
    echo "Processing: $CAMERA_NAME ($CAMERA_ID)"
    
    # Create camera directories in both locations
    ARCHIVE_CAMERA_DIR="$ARCHIVE_DIR/$CAMERA_ID"
    STATIC_CAMERA_DIR="$STATIC_IMAGES_DIR/$CAMERA_ID"
    mkdir -p "$ARCHIVE_CAMERA_DIR"
    mkdir -p "$STATIC_CAMERA_DIR"
    
    # Temporary file for download
    TMP_FILE="$ARCHIVE_CAMERA_DIR/tmp_download"
    WEBP_FILE="$ARCHIVE_CAMERA_DIR/${TIMESTAMP}.webp"
    
    # Download image, falling back to the weather center's copy
    echo "  Downloading from $CAMERA_URI"
    SAVED=""
    if fetch_webp "$CAMERA_URI"; then
        SAVED="yes"
    else
        echo "  ✗ Download or WebP conversion failed"
        rm -f "$WEBP_FILE"
        if [ -n "$CAMERA_MIRROR" ]; then
            if MIRROR_URL=$(mirror_url "$CAMERA_MIRROR"); then
                echo "  Downloading the weather center's copy from $MIRROR_URL"
                if fetch_webp "$MIRROR_URL"; then
                    SAVED="yes"
                else
                    echo "  ✗ Copy failed too"
                    rm -f "$WEBP_FILE"
                fi
            else
                echo "  ✗ No fresh copy at the weather center"
            fi
        fi
    fi
    rm -f "$TMP_FILE"

    if [ -n "$SAVED" ]; then
        FILE_SIZE=$(du -h "$WEBP_FILE" | cut -f1)
        echo "  ✓ Saved to archive: ${TIMESTAMP}.webp ($FILE_SIZE)"

        # Sync last 11 images to static/images for Hugo build
        echo "  Syncing last $MAX_SNAPSHOTS images to static/images..."

        # Clear static/images directory for this camera
        rm -f "$STATIC_CAMERA_DIR"/*.webp 2>/dev/null || true

        # Copy exactly the last 11 images from archive (sorted by filename/date, newest first)
        ls -1 "$ARCHIVE_CAMERA_DIR"/*.webp 2>/dev/null | sort -r | head -n $MAX_SNAPSHOTS | while read -r img; do
            cp "$img" "$STATIC_CAMERA_DIR/"
        done

        echo "  ✓ Updated static/images with last $MAX_SNAPSHOTS snapshots"
    fi
    
    echo ""
done

echo "Snapshot collection completed at $(date)"
