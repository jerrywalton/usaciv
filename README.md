# usaciv, finished: Alaska and Hawaii are on the map

**51 states · 3,144 counties · 530 cities · `pipeline check`: 51 pass, 0 fail · 176/176 unit tests**

This is [usaciv](https://karpathy.ai/usaciv) — Andrej Karpathy's United States drawn as a
Civilization-style strategy map from real public data (source archive linked from the app's
`?` panel; MIT license, Copyright 2026 Andrej Karpathy) — with the missing states added.
Karpathy published it as a visualizer, invited others to extend it, and named the gap
himself: *"Claude decided to skip a few states and territories."* The shipped map was the
lower 48 only. This fork finishes it.

## What was added

- **Alaska and Hawaii as insets** on the same canvas, appended below the CONUS map, each
  with its own Albers projection (AK at scale 0.5, HI at scale 1.0) routed behind the
  original `MapProjection` interface — every existing CONUS cell index is unchanged, and
  the web front end needed no structural work.
- **Hex terrain, counties, cities and yields for both states:** AK contributes 234 land
  hexes and 30 county-equivalents; HI contributes 9 land hexes and 5 counties.
- **Six new cities:** Anchorage, Fairbanks, Urban Honolulu, Hilo, Kahului, Kapa'a — each
  verified to sit on a map cell owned by its own state. (Juneau is correctly absent: it is
  below the ACS 1-year ~65k threshold the city data uses.)
- **Lenses working over the insets:** 16 of 19 lenses value all 243 inset cells; military
  data picks up the AK/HI installations automatically (708 installations nationwide,
  including JBER and Pearl Harbor–Hickam).

## The discipline

- **CONUS data is bit-identical to Karpathy's shipped version** — verified by an
  index-aware diff of the world, cities, states, counties and lens values against the
  shipped backup. The only shifts are whole-population statistics (rank permutations,
  percentile domains) that adding two states necessarily moves.
- **The check gate passes with no new failures:** `python3 -m pipeline check` reports
  **51 pass, 2 warn, 0 fail** (shipped baseline: 51 pass, 1 warn, 0 fail; the 2 warns are
  the trade-source gap and a soft file-size note, both documented below).
- **The population-conservation tolerance was not widened.** Scaled insets break the
  one-global-hex-area assumption, so the density lens and the conservation gate now use a
  per-region area factor (each cell weighted by `hex_area / scale²`); the ±0.5% tolerance
  is untouched.
- **Puerto Rican metros can never snap onto CONUS cells.** The old name-list filter in
  `cities.py` was replaced with a map-membership test — a metro is included only if its
  principal state's FIPS is on the map — plus a build-time assertion that every city
  banner cell is US land owned by one of the city's own states. Verified: 0 PR cities on
  the map. Territories are the named next gap; adding a PR inset later is a world-builder
  change, not a cities change.

## Run it

```bash
python3 -m pipeline serve     # serves web/ at http://127.0.0.1:8765
python3 -m pipeline check     # the PASS/NOTE/WARN/FAIL gate; any FAIL exits 1
python3 -m unittest discover tests   # 176 tests
```

Pure Python standard library for the pipeline; the site is plain ES modules and Canvas 2D
with no framework, no npm and no build step — as upstream built it. (Upstream uses
`uv run python -m pipeline …`; plain `python3` works too.)

Karpathy's original README — full feature tour, data-source credits and his ideas list —
is preserved at [`docs/UPSTREAM-README.md`](docs/UPSTREAM-README.md). The data contracts,
including the insets registry and the per-region area rule, are in
[`docs/DATA_CONTRACTS.md`](docs/DATA_CONTRACTS.md).

## Honest omissions

- **Land cover on AK/HI is null, by contract.** NLCD covers only the lower 48, so the
  forest / farmland / developed lenses are null on the insets and the terrain falls back
  to elevation colour. Real AK/HI land-cover products are a phase-2 item.
- **Trade data is still the shipped file.** The FAF5 source (faf.ornl.gov) refused
  connections from the build network across repeated attempts, so `trade.json` was not
  rebuilt. It is consistent — its zones reference CONUS city ids, all present, and AK/HI
  are off-map for trade by design — and its check lines pass. One fetch on a network
  ORNL answers closes this.
- **Hawaii is thin at this grid resolution:** 9 land hexes. Molokaʻi and Lānaʻi are
  smaller than a hex and capture none — the same physics as small CONUS islands. An
  inset-scale / majority-rule tuning lever exists if a denser Hawaii is wanted.
- **Images are not in this repository.** This snapshot carries text only; the upstream
  screenshots (`docs/images/*.jpg`, `web/og-image.png`) live in Karpathy's source archive.
- Honolulu's seat-of-government district badge likely does not fire (the capital-name
  match tests CBSA name parts and "Urban Honolulu" is a single part). Cosmetic; Juneau's
  fires cleanly.

## License

Code is MIT. The original code is Copyright 2026 Andrej Karpathy; the additions in this
fork are Copyright 2026 Jerry Walton / Symbolic Languages LLC, under the same MIT terms.
The upstream `LICENSE` file is kept as-is. The license covers code only, not data —
federal data is public domain; the faith-lens figures carry ASARB/ARDA credit terms (see
the upstream README and the in-app Almanac).
