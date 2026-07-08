# Network Strategy Toolkit — Methodology (Future State)

> **⚠️ ASPIRATIONAL DOCUMENT.** This document describes the **future state** of the
> Network Strategy Toolkit *after* the decay-fitting work and a separate rebuild
> plan have completed. **It does not describe the toolkit as it currently runs.**
>
> For the current toolkit's methodology — the territory-share model that this
> document supersedes — see `NETWORK_STRATEGY_METHODOLOGY_OLDOLD.md` (the
> previous version of this file, archived).
>
> This document should be read alongside `DECAY_FITTING_BRIEF.md` (which
> produces the inputs the future toolkit will consume) and the three issue
> records that explain decision reasoning.

This document explains, in plain English, exactly how the future Network
Strategy Toolkit will compute dealer catchments, allocate postcode sectors,
and produce impact-analysis results. It is designed so that anyone —
commercial, IT, a network committee member — can understand the mechanics
without reading Python.

---

## 1. Scope

- **Geography:** United Kingdom (England, Wales, Scotland, Northern Ireland).
  Channel Islands and Isle of Man are explicitly excluded.
- **Mode of transport:** Private car, using the OpenStreetMap road network.
  No live traffic; free-flow times only.
- **Time bands:** Drive-time bands (60 min, 90 min) are retained for
  *visualisation* — catchment polygons drawn on the territory map. They no
  longer drive share calculations directly. Share is now a **continuous
  function of drive time**, fitted from real market data per segment, with
  no hard cliffs at band boundaries.
- **Northern Ireland:** sectors retain separate handling. Decay model does not
  apply (sectors served by the GB network opportunistically — ferry / flight /
  rare). NI is documented as a known limitation.

---

## 2. Data sources

| Source | What we use it for |
|---|---|
| ONS Postcode Directory (ONSPD) | Every live UK full postcode + its lat/lon, plus geography lookups (LSOA, MSOA, ITL2 region) |
| ONS Postcode Sector Boundaries (GeoJSON) | Drawing sector polygons on the map |
| Industry Registrations file (2022–2025) | Market volume by sector × sub-model × year |
| Segment lookup file | Mapping each sub-model to a market segment (with code-level Issue 1C exclusions for AMG, Ford, Maserati, Porsche) |
| OpenStreetMap Great Britain extract (`.pbf`) | The road graph used for drive times |
| Network Database (internal) | List of current McLaren retail sites |
| Competitor Dealer Database + deltas file | Current snapshot of in-scope competitor dealer sites + Jan 2022 onward changes |
| **VOA Council Tax stock by Band** | Council Tax Band H proportion per sector (wealth composite component) |
| **ONS MSOA net household income** | Income per sector (wealth composite component) |
| **HMLR Price Paid + LA-level UK HPI** | Land Registry banded property-value score (wealth composite component, indexed) |
| **McLaren UK-total registrations history (2014–current)** | UK-wide cycle index for de-trending |
| **`decay_curves.yaml`** (output of decay-fitting brief) | Fitted curve parameters per segment |
| **`sector_wealth_composite.parquet`** (output of decay-fitting brief) | Per-sector wealth composite for share normalisation |

---

## 3. Postcode sector = full postcode minus the last two characters

UK postcodes have two parts separated by a space:

- **Outward code** (2–4 chars): e.g. `SL6`, `M1`, `AB10`
- **Inward code** (3 chars): e.g. `8AB`, `1AA`

The **sector** is the outward code plus the first digit of the inward code —
the full postcode minus the last two letters.

```
SL6 8AB  →  SL6 8
M1 1AA   →  M1 1
AB10 1AB →  AB10 1
```

There are approximately 12,000 populated UK sectors.

---

## 4. From a sector (an area) to a single drive-time number

A sector is a polygon, not a point. A dealer's drive time to "the sector"
depends on which point you pick. The future toolkit uses
**population-weighted centroids** as the measurement point.

### 4.1 Population-weighted centroid (default)

For each sector, the centroid is computed by:

1. Looking up every unit postcode within the sector via ONSPD
2. Allocating LSOA-level population pro-rata to its constituent unit postcodes
3. Computing the population-weighted mean of unit-postcode lat/lons

Because Royal Mail issues more postcodes where more households exist, and
LSOA population data anchors the weighting in actual residency patterns,
this centroid naturally falls in the inhabited part of the sector.

This replaces the previous toolkit's geometric-or-Tier-2-sampled centroids
(per Issue 3 Decision K). The change matters most for sparse rural sectors
with off-centre populations (~50–100 sectors UK-wide), where the geometric
centroid can sit miles away from where any buyer actually lives. For most
sectors the new centroid is within a mile or two of the old one.

### 4.2 Sectors with no live full postcodes

These are **excluded**. In practice they cover industrial estates or
decommissioned areas with zero households and therefore zero sales potential.

---

## 5. The routing engine — Graphhopper, OpenStreetMap, no live traffic

Unchanged from the previous toolkit:

- **Engine:** Graphhopper (open-source), running as a local Java service.
- **Road graph:** Great Britain extract from OpenStreetMap (Geofabrik).
- **Profile:** Car, free-flow speeds. No traffic model.
- **Speed-up:** Contraction Hierarchies pre-computed once.

Free-flow is the conventional choice for strategic network planning — same
times for every dealer on every day, fair comparison.

---

## 6. Drive-time matrices — McLaren and competitors

Two matrices are now maintained:

- **McLaren matrix** — McLaren dealer × sector drive times (the existing one)
- **Competitor matrix** — competitor dealer × sector drive times (new for the
  decay model)

Both use population-weighted centroids per §4.1. The competitor matrix
includes a `dealer_format` column (Sales & Service / Sales Only / Service Only),
a `brand` column for filtering by segment, and `effective_from` / `effective_to`
date columns to support the time-varying accessibility needed for §7.2
dealer-change validation in the fitting brief.

**Dealer-type acquisition weights** are applied at the *effective distance*
stage:

| Dealer Format | Acquisition weight |
|---|---|
| Sales & Service | 1.0 |
| Sales Only | 0.9 |
| Service Only | 0.0 |

Effective distance = actual distance / weight. Service Only points (weight 0)
are effectively at infinite distance — they don't count toward "nearest dealer"
for share calculation purposes. This is a *prior assumption*, not a fitted
parameter, and the toolkit cannot meaningfully evaluate Service Only network
expansion scenarios. See §11 (Limitations).

---

## 7. The decay-curve share model

This is the substantive change versus the previous toolkit. Rather than
treating every sector inside a dealer's catchment as having the same share,
each sector gets a continuous share value as a function of drive time and
its position in the wealth distribution.

### 7.1 The per-segment curve

Each segment has a fitted curve of the form:

```
realised_share(t) = A × exp(-t / k) + C
```

where:
- `t` is the effective drive time from the population-weighted sector centroid
  to the nearest in-segment dealer (with acquisition weights folded in)
- `k` is the characteristic distance — the *headline* parameter (low `k` =
  steep decay; high `k` = flat decay)
- `A` is the near-dealer peak share multiplier
- `C` is the asymptotic floor (the "determined buyer" tail)

Curves are fitted per segment. The five fitted segments are:

- Core Supercar (McLaren, Ferrari, Lamborghini)
- GT (McLaren, Ferrari, Aston Martin, Bentley)
- Upper GT (Ferrari, Rolls-Royce, Aston Martin)
- Upper Supercar (Lamborghini, Ferrari)
- SUV (Bentley, Rolls-Royce, Aston Martin, Ferrari, Lamborghini)

Hypercar is excluded (allocation-driven, not drive-time-driven).

The fitted parameters live in `config/decay_curves.yaml`, produced by the
decay-fitting brief.

### 7.2 Wealth-based market normalisation

Sectors are not equal in their supercar buyer density. A central London or
wealthy Cheshire sector contains many more households capable of a £200k
purchase than a same-population sector in, say, Stoke. The toolkit normalises
expected market share by a **wealth composite**:

```
expected_units[s] = total_segment_units × (wealth_composite[s] / Σ wealth_composite)
realised_share[s] = actual_segment_units[s] / expected_units[s]
```

The composite per sector is:

```
wealth_composite[s] = 0.50 × land_reg_norm[s]
                    + 0.35 × band_h_norm[s]
                    + 0.15 × income_norm[s]
```

Where:

- **`land_reg_norm[s]`** — Land Registry banded score: count of property
  transactions in £1–2m, £2–4m, £4m+ bands (weighted 1/2/4) over the last
  10 years, indexed to today's value via LA-level UK HPI. Captures right-tail
  wealth concentration. UK-wide thresholds.
- **`band_h_norm[s]`** — Council Tax Band H proportion. Captures stock
  concentration of valuable homes. Within-nation normalised to handle the
  1991-valuation bias.
- **`income_norm[s]`** — ONS MSOA net household income. Captures earning
  flow. UK-wide normalised.

Component weights reflect that Land Registry is the most direct measure of
relevant wealth for supercar demand (current values, right-tail
discrimination); Band H provides broad stock coverage as supplementary
signal; income is a tertiary signal because supercar buyers are not
predominantly current-PAYE-driven.

Sectors with fewer than 20 Land Registry transactions in the 10-year window
fall back to a Band-H + income composite (weights renormalised to 0.70 /
0.30). The fallback is logged in `_cache/wealth_fallback_audit.csv`.

The composite is computed once and cached at
`_cache/sector_wealth_composite.parquet`. Both the fit and the toolkit read
from the same cache — single source of truth.

### 7.3 The cycle index

Product cycles (Artura ramp, 720S end-of-life, model gap years) move all
sector volumes broadly together. The toolkit holds a quarterly UK-wide
McLaren cycle index at `_cache/mclaren_cycle_index.csv`, normalised to a
base period. Where the toolkit displays projections that are time-specific
(e.g. "expected share in 2026"), it can adjust by the index for that
quarter; or it can present projections in cycle-mid terms ("expect X share
at 30 minutes in a cycle-mid year; adjust by the index for the year you're
projecting").

---

## 8. Sector → dealer assignment for catchment visualisation

For each sector, the *visual* assignment to a dealer (used by the
Territory Overview map) is the dealer with the **minimum effective drive
time**, provided the drive time is ≤90 min:

- `min ≤ 60 min` → 60-min band, dealer = argmin
- `60 < min ≤ 90` → 90-min band, dealer = argmin
- `min > 90 min` → unassigned (white space)

Assignment ties broken by the lower `Site_Code` alphabetically.

This drives the *colouring* on the map. It does **not** drive share
projections, which are now continuous functions of drive time (see §7.1).
The bands persist for cartographic clarity only.

---

## 9. Dealer catchments on the map

For each dealer × band, the sector polygons assigned at that band are
geometrically dissolved into one multi-polygon. Same as before — the change
is just where the assignment comes from (now driven by minimum effective
drive time using population-weighted centroids).

Catchments hug coastlines and islands naturally because the input polygons
are administrative boundaries.

---

## 10. Impact Analysis — the three scenario modes

Every mode starts from the same baseline state: current dealers, current
assignments, current registration distribution.

### 10.1 No change — volume forecast slider

User sets a target UK annual volume per segment (e.g. Core Supercar:
700 units, GT: 300, SUV: 400). For each sector, projected McLaren units are:

```
projected_units(sector, segment) =
    expected_units(sector, segment)
    × competitive_position(sector, segment)
```

Where:

```
expected_units(sector, segment) = target_volume(segment)
                                × wealth_composite[sector] / Σ wealth_composite

competitive_position(sector, segment) =
    accessibility_from_McLaren_network(sector, segment)
    / (accessibility_from_McLaren_network(sector, segment)
       + accessibility_from_competitor_network(sector, segment))

accessibility(sector, segment, network) =
    A × exp(-effective_distance(sector, nearest_dealer_in_network) / k) + C
```

Per-segment `A`, `k`, `C` come from `decay_curves.yaml`.

**Why this replaces the previous "sector share" approach:** the previous
toolkit assigned every sector inside a 60-min ring the same projected
share (a uniform value per dealer × band). The new model gives each sector
its own projected share, smoothly varying with drive time and modulated by
its competitive context. No hard cliffs at band boundaries.

### 10.2 Remove a dealer point

Dealer X is removed from the active list:

1. The McLaren matrix column for X is dropped
2. `competitive_position(sector, segment)` is recomputed for every sector
   using the same `A × exp(-t/k) + C` formula but with X excluded from the
   accessibility-from-McLaren-network term
3. Sectors that previously had X as their nearest dealer now compute
   distance to their *next-nearest* McLaren dealer
4. Projected units fall continuously with the new (longer) effective
   distance — no abrupt jumps, no separate "open-point revaluation" step

Result: every affected sector sees its projected units drop smoothly as a
function of how much further its new nearest dealer is. The whole
`competitive_position` term may compress (if competitors are now relatively
more accessible) or stay roughly flat (if competitors were already nearer),
giving a richer picture than the previous toolkit's binary
"reassigned vs open-point" framing.

The previous toolkit's separate open-point revaluation logic, the band-aware
open-point share computations, and the "cap at baseline" rule are **all
removed**. The decay curve handles everything continuously.

### 10.3 Add a dealer point

New dealer Y is added at a lat/lon:

1. A new row is added to the McLaren matrix — Graphhopper computes Y's
   drive time to all sector population-weighted centroids
2. **Graphhopper is mandatory.** No great-circle fallback for new dealers
3. `competitive_position(sector, segment)` is recomputed for every sector
   using Y in the McLaren network
4. Sectors near Y see their `accessibility_from_McLaren_network` term
   increase — pushing `competitive_position` upward — and their projected
   units rise smoothly
5. Sectors far from Y see no change (their nearest McLaren dealer is
   unchanged)

The previous toolkit's separate handling of "previously open-point" sectors
(applied a UK-network-average share) is **removed**. New dealers no longer
pull in white space at a magic average — they pull in projected units at
the smoothly-varying decay-curve value, like every other dealer.

### 10.4 Absolute vs Scenario rollup

The previous toolkit's distinction between **Absolute** (pure geographic
move) and **Scenario** (with share recalibration) is **less meaningful** in
the new model because all share recalibration happens automatically through
the continuous decay curve. The toolkit may still report the two columns
for transition / comparison purposes, but the gap between them shrinks
substantially because the curve does the recalibration smoothly rather than
through discrete band-aware revaluations.

### 10.5 Confidence intervals on scenario projections

Because the fitted curves come with bootstrap CIs (block bootstrap by ITL2
region, 5,000 replicates), every scenario projection carries an uncertainty
band. The toolkit reports projections as central estimates plus CI ranges.

For segments flagged `fragile` in `decay_curves.yaml`, the CI ranges are
proportionally widened in the toolkit display, so users can see at a glance
which projections deserve more caution. Fragility flags are not refusals —
the toolkit always projects, but with appropriate caveats.

---

## 11. Live recalculation

Same as before — every scenario interaction triggers an in-memory recompute
against cached matrices. No routing API hit unless a brand-new dealer is
added (then a single row of sector centroids is fetched, ~0.5 s for all
sectors).

`dev_app.py` auto-starts Graphhopper on boot.

The wealth composite, decay curves, and cycle index are loaded once at
toolkit startup; no per-scenario recomputation.

---

## 12. Known limitations

This list combines previous-toolkit carry-overs with new limitations
introduced by the decay model.

### 12.1 Carry-over from the previous toolkit

- **Free-flow drive times only.** Morning rush-hour near London will be
  noticeably slower in reality
- **Car profile only.** No train / plane consideration for edge-case
  Scottish island sectors
- **Segment mapping depends on the segment lookup file** being kept up to
  date as new sub-models launch
- **The OSM extract is a snapshot.** GB motorway / A-road network changes
  little year-to-year, so this is fine for strategic planning. Refresh by
  replacing the `.pbf` and re-running the build script
- **Northern Irish postcodes (BT)** treated separately from the decay model;
  effectively always white-space served opportunistically by the GB network

### 12.2 Specific to the decay model

- **Dealer allocation constraints** on McLaren sales mean the fitted curve
  partially reflects supply patterns, not just demand
- **Dealer-relationship loyalty** (existing customers returning regardless
  of distance) is invisible in the data and adds noise
- **The toolkit cannot evaluate Service Only network expansion scenarios.**
  SO weight is fixed at 0.0 by data limitation (only 3 SO sites across all
  in-scope brands), not by evidence. Adding an SO point produces no change
  in projected share by construction. This is a model limitation, not a
  finding — users must not interpret it as evidence that SO points add
  nothing
- **The Sales Only weight (0.9) is a prior assumption** that cannot be
  validated from this dataset because nearly all McLaren UK Sales Only sites
  are co-located with Sales & Service sites. Strategic SO vs S&S trade-off
  decisions should not rely solely on this model
- **Competitor location history pre-2022 not sourced.** The competitor
  matrix uses the current snapshot plus deltas back to Jan 2022. Historical
  scenarios before 2022 are not supported
- **Segment composition is narrowed** to direct-cross-shop brands only.
  AMG, Ford, Maserati, all Porsche removed. GT segment is the most data-thin
  after Upper Supercar and most likely to carry a `fragile` flag
- **Wealth proxy assumes geographic distribution of supercar buyers tracks
  current wealth concentration.** Does not capture rapid temporal shifts —
  rapidly gentrifying sectors will be misjudged for some years
- **ONS MSOA income is a modelled estimate, not direct measurement.** The
  income component of the wealth composite carries wider confidence than
  the other two
- **Land Registry banded score's 1/2/4 weights and £1m/£2m/£4m thresholds**
  are judgement-based priors. Sensitivity-tested but not derived from data
- **Land Registry indexation uses LA-level UK HPI.** Specialist
  prime-property indices (Knight Frank, Savills) would be more accurate at
  the very top of the market but are paid products
- **Accessibility uses the single nearest dealer.** Sectors near multiple
  dealers may experience small additional accessibility benefits not captured.
  The wealth composite absorbs most of the cross-sectional variation an
  agglomeration measure would capture; residual unmeasured agglomeration
  effects accepted rather than corrected
- **RUC11 urban/rural classification considered and dropped.** The wealth
  composite handles the relevant function more directly. Settlement form
  per se does not have sufficiently independent effect on supercar buying
  after wealth control
- **Cycle index is UK-wide McLaren-specific.** Sectors with unusual model
  mixes may experience residual cycle effects not captured by the
  lightweight index. Per-model decomposition deferred
- **Bootstrap CIs are conditional on the curve form** being right (exponential
  decay). If the true relationship is logistic, double-exponential, or
  threshold-shaped, the CIs are confidently wrong rather than honestly wide.
  Functional-form testing is out of scope
- **2020–2021 excluded from primary fit** (COVID-distorted). Pre-2022 is
  available only via §7.3 sensitivity testing in the fit, not in toolkit
  scenarios

---

## 13. How to regenerate everything from scratch

If data files change, re-run in this order:

1. Update raw file(s) in `SHARED-CODE/DRAFT_DATA/extracted/network_strategy/`
2. Re-run the decay-fitting pipeline (per `DECAY_FITTING_BRIEF.md`):
   - Rebuild wealth-composite caches from VOA / ONS / Land Registry data
   - Rebuild McLaren cycle index
   - Re-fit `decay_curves.yaml` with block bootstrap CIs
3. Run `scripts/recompute_drive_times.ps1`. This rebuilds:
   - `_cache/sector_points.parquet` (with population-weighted centroids)
   - `_cache/drive_time_matrix.parquet` (McLaren) and
     `_cache/competitor_drive_time_matrix.parquet`
   - `_cache/sector_assignment.parquet` (visualisation only)
4. Restart the Flask app. The Territory Overview map and Impact Analysis
   reflect the new data and curves.

The toolkit reads `decay_curves.yaml` and `sector_wealth_composite.parquet`
on startup. If either is missing or has a stale version string, the toolkit
flags it and refuses to project until the caches are rebuilt.

---

## 14. Glossary

| Term | Meaning |
|---|---|
| Sector | First 5–6 chars of a UK postcode, e.g. `SL6 8`. ~12,000 in UK |
| Outward code | First half of a postcode, e.g. `SL6` |
| Inward code | Second half of a postcode, e.g. `8AB` |
| ONSPD | ONS Postcode Directory — master list of UK postcodes + geography lookups |
| LSOA | Lower-layer Super Output Area — ~35,000 in England + Wales, ~1,500 people each. Used for VOA Band H counts and population estimates |
| MSOA | Middle-layer Super Output Area — ~7,200 in England + Wales, ~7,500 people each. Used for ONS income |
| ITL2 | International Territorial Level 2 region — ~40 UK regions. Used as bootstrap blocks for the curve fit |
| Population-weighted centroid | Sector centroid weighted by where people actually live, computed from LSOA population × ONSPD postcodes |
| Wealth composite | Per-sector score combining Land Registry banded count (50%), Band H proportion (35%), ONS income (15%) |
| Cycle index | Quarterly UK-wide McLaren registrations index, smoothed and normalised, used for de-trending |
| Decay curve | Per-segment fitted function `share(t) = A × exp(-t / k) + C` |
| `k` | Characteristic distance — the headline curve parameter |
| `A` | Near-dealer peak share multiplier |
| `C` | Asymptotic share floor |
| Block bootstrap | Confidence interval method that draws whole regions (ITL2) at a time, not individual sectors. Honest CIs for geographically structured data |
| Fragile | Segment flag set when CI width / central estimate ratio exceeds threshold |
| Acquisition weight | Multiplier on dealer accessibility by dealer format (1.0 / 0.9 / 0.0) |
| Competitive position | `acc_McLaren / (acc_McLaren + acc_competitor)` — share ratio used in projections |
| Effective distance | Actual drive time / acquisition weight. Service Only points get effective distance ∞ |
| Cannibalisation | When a new dealer takes sales from an existing one nearby |
| White space | UK area with very low projected share due to long drive times to any dealer (no longer a hard binary in the new model — share decays continuously) |

---

## Appendix A — Mapping from previous toolkit to future toolkit

Key changes summarised for anyone familiar with the previous methodology:

| Previous toolkit | Future toolkit |
|---|---|
| Geometric / Tier-2-sampled centroids | Population-weighted centroids |
| Population-based market normalisation | Wealth composite (Land Registry / Band H / income) |
| Single drive-time matrix (McLaren only) | Two matrices (McLaren + competitor) |
| Sector share = uniform within band | Sector share = continuous decay curve |
| Hard 60 / 90 min cliffs | Smooth function of drive time |
| Open-point revaluation logic + band-aware shares + cap-at-baseline | Removed — all handled by continuous curve |
| RUC11 urban/rural sub-fits | Removed — wealth composite handles this |
| Sector-level standard bootstrap | Block bootstrap by ITL2 region |
| 1,000 bootstrap replicates | 5,000 bootstrap replicates |
| Acquisition weights as theory inputs | Same weights, but now explicitly documented as fixed prior assumptions, not fitted |
| No fragility flag | `fragile` flag per segment, surfaced in toolkit outputs |
| No cycle awareness | UK-wide McLaren cycle index, applied at validation; optional cycle-relative output |
| Brief deltas-style competitor changes | Time-varying competitor matrix supports historical scenarios |
| Versioning implicit | Explicit `<YYYYMMDD>-<hash>` version string per fit; toolkit logs which version is in use |

---

## Appendix B — Document provenance

The decisions feeding this future-state methodology are recorded in:

- `DECAY_FITTING_BRIEF.md` — the work that produces the inputs (curves,
  wealth composite, cycle index)
- `ISSUE_01_FIT_WINDOW_AND_COMPETITOR_LOCATIONS.md` — Decisions A through D
- `ISSUE_02_WEALTH_NORMALISATION.md` — Decisions E through J
- `ISSUES_03_TO_07_DRIVE_TIME_RUC_CYCLE_BOOTSTRAP_TOOLKIT.md` — Decisions K
  through W

This methodology document will be reviewed and updated when the actual
rebuild plan executes — at which point any deviations between the
aspirational design here and the implemented behaviour will be reconciled.
