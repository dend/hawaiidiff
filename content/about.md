---
title: "About HawaiiDiff"
type: "page"
---

HawaiiDiff collects snapshots from the observatory cameras on Mauna Kea, Hawaii, so you can see the summit's conditions and compare them over time.

## The cameras

The cameras belong to the observatories and facilities on the mountain, including:

- Canada-France-Hawaii Telescope (CFHT)
- Gemini Observatory
- NASA Infrared Telescope Facility (IRTF)
- James Clerk Maxwell Telescope (JCMT)
- W. M. Keck Observatory
- Subaru Telescope
- United Kingdom Infrared Telescope (UKIRT)
- Very Long Baseline Array (VLBA)

## Image sources

The cameras are listed by the [Maunakea Weather Center](http://mkwc.ifa.hawaii.edu/current/cams/index.cgi?mode=multi) of the Center for Maunakea Stewardship, University of Hawaiʻi at Hilo. When a camera's own address does not answer, HawaiiDiff uses the Weather Center's copy of its image.

## How it works

A GitHub Actions job collects new snapshots through the day and converts them to WebP. The site shows the latest 11 snapshots of each camera, and the full archive is in the [GitHub repository](https://github.com/dend/hawaiidiff).

The site is built with [Hugo](https://gohugo.io/). The summit model is rendered in Blender from USGS elevation data and © OpenStreetMap contributors.

HawaiiDiff was made by [Den](https://den.dev).
