# Competitive Share Model — Decay Curve Fitting Brief

**Version:** Integrated (incorporates Issues 1–7 decision records)
**Date:** 1 May 2026 (execution status updated 2 July 2026)
**Audience:** Coding agent executing the analysis end-to-end.

**Deliverable:** A validated, per-segment decay curve configuration plus a cleaned registrations dataset, ready to plug into the Network Strategy Toolkit as the input to a new Competitive Share model.

> **STATUS — EXECUTED (2 July 2026).** The cleaned registrations, wealth composite, GraphHopper drive-time matrices, McLaren cycle index, competitive-share decay fit, validation, and stress test have now been built. Current pickup document: `START_HERE.md`. Main outputs: `config/decay_curves.yaml`, `config/decay_curves.json`, `_cache/sector_wealth_composite.parquet`, `_cache/dealer_drive_time_matrix.parquet`, `DECAY_FIT_REPORT.md`, and `DECAY_OUTPUT_STRESS_TEST.md`.

**Context.** The existing Network Strategy Toolkit uses a "territory share" model where every sector inside a dealer's drive-time catchment is projected at the same share. This produces known artefacts — removals looking positive in isolated regions, adds looking equivalent in very different competitive contexts, dealer type ignored, hard cliffs at band boundaries. We are replacing it with a model that uses a smooth distance-decay function per segment, combined with a competitor-accessibility term and a wealth-based market normalisation. This brief is **step 1** of that replacement: fitting the decay curves from real market data. Once the output of this brief is validated, a separate rebuild plan will integrate the curves into the tool.

**This version supersedes** the prior `DECAY_FITTING_BRIEF_OLDOLD.md`. All changes from Issues 1–7 decision records are integrated. The three decision records (`ISSUE_01_FIT_WINDOW_AND_COMPETITOR_LOCATIONS.md`, `ISSUE_02_WEALTH_NORMALISATION.md`, `ISSUES_03_TO_07_DRIVE_TIME_RUC_CYCLE_BOOTSTRAP_TOOLKIT.md`) remain as the audit trail explaining each change.

---

## 1. Objective

For every supercar / luxury segment in the competitive universe, produce a **distance-decay function** that describes how market share realises as drive time to the nearest relevant dealer increases.

The decay curve shape will be exponential:

```
realised_share(t) = A × exp(-t / k) + C
```

where:
- `t` is drive time in minutes from a population-weighted sector centroid to the nearest in-segment dealer
- `k` is the characteristic distance — the headline parameter being fitted
- `A` is the near-dealer peak share multiplier
- `C` is the asymptotic floor (the "determined buyer" tail)

A low `k` means share collapses quickly with distance (steep decay, typical of daily-driver products); a high `k` means share is robust to distance (flat decay, typical of destination purchases).

Output is a single YAML / JSON configuration file the toolkit can load at runtime.

**One curve (`k`, `A`, `C`) per segment.** No global curve. No brand-specific curve. The previous brief contemplated a separate urban/rural fit per segment — this has been removed (see §2 and §6.4).

---

## 2. Decisions already taken (do not re-open)

These were debated and settled. The agent should not re-derive them.

### 2.1 Original locked decisions

| Decision | Resolution |
|---|---|
| Curve family | Exponential decay (`A × exp(-t/k) + C`), not inverse, not step-bands |
| Who fits the curves | Per-segment fit from the **full competitive segment market**, not McLaren-only. McLaren data is validation-only |
| Scope of competitor network for SUV | **Use the competitor dealer file as-is.** SUV competitor dealer set = the brands listed in the SUV row of the segment lookup. Do **not** widen to include Porsche, Range Rover, BMW, Mercedes G-Class, etc. — user's explicit call |
| Model architecture | **Replace** the existing share model entirely — no parallel "territory vs competitive" dual-display. One number per sector |
| Tool applicability by segment | Hypercar is **excluded** from the decay model — volume too low (33 UK units in 2024–25) and purchase mechanism (allocation, not retail) doesn't fit the framework |
| Committee framing | Not a goal. The tool must work for the user as a network-strategy manager; committee usability is downstream |

### 2.2 Locked decisions added through Issues 1–7

| Issue / Decision | Resolution |
|---|---|
| **Issue 1A — Fit window** | Primary fit on **2022–2025**. 2020–2021 excluded as COVID-distorted; available for sensitivity testing only |
| **Issue 1B — Competitor location strategy** | Current 2025/2026 snapshot + sourced deltas file covering Jan 2022 onward for in-scope competitor brands |
| **Issue 1C — Segment composition narrowed** | Drop AMG, Ford, Maserati, all Porsche from segment lookup. See §6.3 for revised brand sets |
| **Issue 1D — Dealer-type weights** | Acquisition weights (1.0 / 0.9 / 0.0) are **fixed prior assumptions, not fitted**. Both non-reference weights are untestable from this dataset due to McLaren network geometry — see §5.4 |
| **Issue 2 — Normalisation** | Replace population normalisation with a wealth-based composite. See §6.2 Step 2 |
| **Issue 3 — Drive-time measurement** | Switch to population-weighted centroids (Decision K). Keep nearest-dealer aggregation (Decision L) |
| **Issue 4 — RUC11** | Drop RUC11 entirely. Wealth composite handles the function (Decision M) |
| **Issue 5 — Cycle effects** | Build a UK-wide McLaren cycle index. Apply to §7.2 validation and §7.5 sensitivity (Decisions N, O) |
| **Issue 6 — Bootstrap CIs** | Block bootstrap by ITL2 region, 5,000 replicates (Decisions Q, R) |
| **Issue 7 — Output spec** | Three-parameter config (`k`, `A`, `C`) plus CIs, fragility flag, wealth composite handoff, version string (Decisions T, V, W) |

---

## 3. Inputs

### 3.1 Files the agent should expect on disk

| Path | Role |
|---|---|
| `SHARED-CODE/DRAFT_DATA/extracted/network_strategy/registrations_2022_2025.csv` | Competitor & McLaren registrations by sector × sub-model × year. Covers Jan 2022 to current. **Note:** if your existing extract still uses the older file name, rename or re-extract |
| `McLaren_Registration_Segment.xlsx` | Sub-model → segment lookup. Note: agent applies Issue 1C exclusions (drop AMG, Ford, Maserati, Porsche) in code rather than editing this file |
| `Network_Database.xlsx` | McLaren dealer locations, types (Full Sales & Service / Sales Only / Service Only), lat/lon |
| `Competitor_Dealer_Database.xlsx` | Current snapshot of competitor dealer locations: brand, Dealer Format, lat/lon |
| `competitor_dealer_changes_2022_2025.csv` | Delta file of competitor dealer changes Jan 2022 onward, sourced per Issue 1 Decision B. **ON DISK:** `data/De-Distortions Registrations Task/Competitor_dealer_changes_2022_2026_Includes_McLaren_UPDATED...xlsx` — **includes McLaren changes** (17 change pairs read during de-distortion), so McLaren network changes need no separate supply. §7.2 pre/post sector volumes are sliced from the cleaned registrations file (monthly for tight ±12-month windows) — no separate file needed |
| `mclaren_uk_total_registrations.csv` | UK-total McLaren registrations by month, 2014–current, used to construct cycle index per Issue 5 Decision N. **ON DISK:** `data/McLaren Only monthly registrations file.csv`; cycle index built from 2017 onward as `_cache/mclaren_cycle_index.csv` |
| `_cache/drive_time_matrix.parquet` | McLaren dealer → sector drive-time matrix (existing; will be regenerated per Issue 3 Decision K) |
| `_cache/sector_points.parquet` | Sector centroids (geometric and population-weighted; population-weighted column added per Issue 3) |
| **VOA / VAS / ONSPD / Land Registry / ONS data** | Free public data, sourced and processed by the agent for the wealth composite (Issue 2). See §6.2 Step 2 for full data list |

### 3.2 Files the agent must build

| Path | Role |
|---|---|
| `_cache/competitor_drive_time_matrix.parquet` | Competitor dealer → sector drive-time matrix. **BUILT 2 Jul 2026** |
| `_cache/registrations_cleaned.parquet` | Cleaned, in-segment, de-distorted registrations dataset (§4). **ALREADY PRODUCED (26 Jun 2026):** `data/De-Distortions Registrations Task/outputs_de_distortion_FINAL/registrations_cleaned_annual.parquet` — use the `cleaned_registrations` column |
| `_cache/registrations_raw.parquet` | In-segment rows only (no HQ/outlier exclusions; for volume totals downstream) |
| `_cache/exclusions_audit.csv` | Every row removed from registrations during cleaning, with reason |
| `_cache/sector_band_h.parquet` | Band H proportion per sector, with within-nation normalised score (Issue 2). **BUILT 2 Jul 2026** |
| `_cache/sector_msoa_income.parquet` | ONS income per sector, UK-wide normalised score (Issue 2). **BUILT 2 Jul 2026** |
| `_cache/sector_land_reg_score.parquet` | Land Registry banded score per sector (10-year, indexed, weighted), with low-volume flag (Issue 2). **BUILT 2 Jul 2026** |
| `_cache/sector_wealth_composite.parquet` | Final composite score per sector — used both in fit and downstream toolkit (Issue 2 / Issue 7 Decision V). **BUILT 2 Jul 2026; cross-border duplicate sectors collapsed deterministically** |
| `_cache/wealth_fallback_audit.csv` | Sectors hitting the low-volume Land Registry fallback (Issue 2 Decision H) |
| `_cache/land_registry_indexation_log.csv` | Audit of indexation factors applied (Issue 2 Decision G) |
| `_cache/mclaren_cycle_index.csv` | McLaren cycle index, built from monthly data using 2017 onward (Issue 5 Decision N). **BUILT 2 Jul 2026** |
| `config/decay_curves.yaml` | Final fitted parameters per segment plus CIs and fragility flags. The deliverable. **BUILT 2 Jul 2026** |
| `config/hq_exclusions.yaml` | User-signed-off HQ postcode list |
| `DECAY_FIT_REPORT.md` | Final analysis report (§8.3). **BUILT 2 Jul 2026** |
| `DECAY_OUTPUT_STRESS_TEST.md` | Automated output stress-test report. **PASS: 110 checks, 0 failures, 7 warnings** |

---

## 4. Data cleaning — run before anything else

> **STATUS — DONE (26 June 2026).** The cleaning/de-distortion described in this section has already been executed for the 2022–2025 data. The fit should consume the produced file rather than re-deriving it:
> `data/De-Distortions Registrations Task/outputs_de_distortion_FINAL/registrations_cleaned_annual.csv` (use the `cleaned_registrations` column; `.parquet` version available; monthly version alongside).
> The methodology actually applied refines the plan below — see the **"IMPLEMENTED STATE"** section at the top of `DISTORTION_REMOVAL_BRIEF.md` (factory hold-to-local-average rather than delete; floored banded dealer-demo removal rather than cap-at-brand-average; finance excess redistributed UK-wide; two-way sector/district postcode matching; offshore islands excluded). The text below is retained for rationale and for any future re-clean.

The raw registrations file contains distortions that will wreck the decay fit if left in. Cleaning is a first-class step, not a preamble.

### 4.1 Filter to in-segment rows only

The raw file contains volume product (Porsche Macan, Cayenne, Taycan, 911 Carrera, 718 etc.) that is **not** in the segment lookup. These rows must be excluded.

**Updated for Issue 1C:** the segment lookup is *further narrowed* by the agent in code. After joining the registrations file to the segment lookup, the agent additionally filters out Mercedes-AMG, Ford, Maserati, and all Porsche rows from every segment. This is an explicit code-level exclusion preserving the source Excel file unchanged.

```python
df_segmented = df.merge(
    segment_lookup[['Sub Model', 'Segment']].drop_duplicates(),
    on='Sub Model',
    how='inner'   # inner join drops unmatched rows
)

# Issue 1C exclusions
EXCLUDED_BRANDS_FROM_SEGMENT_FIT = {'Mercedes-AMG', 'Mercedes-Benz AMG', 'Ford', 'Maserati', 'Porsche'}
df_segmented = df_segmented[~df_segmented['Brand'].isin(EXCLUDED_BRANDS_FROM_SEGMENT_FIT)]
```

**Sanity check the agent must run:** log pre-filter and post-filter unit totals at each stage:

1. Raw 2022–2025 totals
2. Post in-segment-lookup filter
3. Post Issue 1C brand exclusion

Expected reduction in stage 1→2 is around 80%; stage 2→3 will further reduce GT segment volume materially (by approximately 70% based on 2024–25 data, removing AMG/Ford/Maserati/Porsche-911-Turbo) and Core Supercar by a smaller amount (Maserati/Porsche-GT3 only). If the reductions look very different from this, halt and investigate — the segment lookup or registrations file may have changed shape.

### 4.2 Strip HQ / factory / head-office registrations

Manufacturer self-registrations (press fleet, demo pool, employee cars, pre-delivery stock) concentrate at factory and UK head-office postcodes. Left in, they distort the decay curve at the zero-distance end and artificially steepen every fitted `k`.

**Observed in 2024–2025 data alone:**

- McLaren: 132 of 404 UK McLaren units (33%) sit in a single sector, GU21 4 (Woking HQ)
- Aston Martin: 112 units in CV35 0 (Gaydon HQ)
- Bentley: 259 units across CW1 postcodes (Crewe HQ and factory)
- Rolls-Royce: 53 units in PO18 0 (Goodwood HQ)
- Ferrari / Aston / Lambo / Bentley / Porsche: combined 187 units in the SL area (Slough)

(Note: with Issue 1C exclusions in §4.1, the Porsche component of the SL cluster will not appear in the cleaning candidates because Porsche has already been filtered out. Aston/Bentley/Lambo/Ferrari at SL will still appear.)

**Cleaning procedure:**

**(a) Hard exclusion list (provided by user + agent research, verified by user before use):**

User to provide from their knowledge:
- McLaren — GU21 4 (Woking)
- [user to complete for any others they know directly]

Agent to research from public sources (OEM UK websites, Companies House registered addresses, press materials) and present for user verification before applying:
- Aston Martin UK HQ / Gaydon factory postcodes
- Bentley Crewe factory and UK HQ postcodes
- Rolls-Royce Goodwood postcodes
- Ferrari UK head office (Slough area — specific postcode)
- Lamborghini UK (Pangbourne area — specific postcode)
- Any other manufacturer HQs visible in the data for the in-scope brands (Ferrari, Lamborghini, Aston Martin, Bentley, Rolls-Royce)

The agent presents a table of proposed exclusions (brand, postcode sector, rationale, source URL) and waits for user sign-off before applying them. Once signed off, the list lives in `config/hq_exclusions.yaml` and is version-controlled.

**(b) Statistical outlier detection:** for each in-scope brand, compute the distribution of units across sectors. Flag any sector holding more than **5% of a brand's total UK registrations in any single year** as a candidate for exclusion. Agent produces a list with brand, sector, units, % of brand total — user reviews each and marks keep / exclude / investigate.

**(c) Scope of the exclusion:** HQ sectors are excluded **only for the brand whose HQ it is**. Ferrari sales in CV35 0 (Gaydon) are retained; only Aston Martin sales there are stripped.

**(d) Apply per-year, not aggregate.** A sector that was a press-fleet hub in 2014 may not be in 2024. For each year of data, apply detection independently. HQ/factory exclusions are stable year to year; statistical-outlier exclusions are not.

**(e) Keep raw totals for volume forecasting.** The cleaned dataset is used for **share calibration and decay fitting only**. The raw dataset (with HQ sectors included) remains the source for market volume totals downstream. Two parquet outputs maintained: `registrations_raw.parquet` (in-segment + Issue 1C filter only) and `registrations_cleaned.parquet` (in-segment + Issue 1C filter + HQ/outlier exclusions).

### 4.3 Handle Northern Ireland explicitly

NI (BT postcodes) has competitor units across many sectors but zero McLaren, and the nearest McLaren dealer is on the GB mainland requiring a ferry or flight. "Drive time" is not a meaningful concept for NI → GB.

**Rule:** NI sectors are **excluded from the decay fitting step** for every segment. NI retains its own handling in the downstream model (effectively always white-space, served by the GB network opportunistically). Documented as an assumption in §10.

### 4.4 Time-period consistency

Confirm 2022, 2023, 2024 and 2025 are all complete-year. The 2024–2025 sample check from earlier work showed market down ~7% YoY (5,008 → 4,642 in-segment units, pre-Issue-1C narrowing). Proceed assuming all years are complete unless the agent finds evidence otherwise.

**2020–2021 explicitly excluded from primary fit** per Issue 1A (COVID-distorted). They remain available for the §7.3 sensitivity check.

### 4.5 Apply the cycle index correction (when relevant) — see §7.2 / §7.5

The cycle index built per §6.5 is applied at validation and sensitivity stages, not during cleaning. The cleaned registrations dataset is the unadjusted in-segment + HQ-filtered data. Cycle adjustment is applied at point-of-use (§7.2 dealer-change cases; §7.5 cycle-adjusted primary fit comparison) by dividing observed sector volumes by the index value at the relevant period.

---

## 5. Build the competitor drive-time matrix

### 5.1 Why this is needed

The existing `drive_time_matrix.parquet` covers McLaren dealers → sectors only. The competitive share model needs competitor accessibility — drive times from every in-scope competitor dealer to every sector.

Per Issue 1 Decision B, the competitor universe consists of:
- The current 2025/2026 snapshot from `Competitor_Dealer_Database.xlsx`, filtered to in-scope brands (Ferrari, Lamborghini, Aston Martin, Bentley, Rolls-Royce)
- Plus the deltas file `competitor_dealer_changes_2022_2025.csv` for time-varying accessibility on sectors near a competitor change

### 5.2 Method

Using the same Graphhopper instance that produces the McLaren matrix:

- ~50–60 in-scope competitor dealers (post Issue 1C narrowing) × ~9,500 UK sectors ≈ 500,000 queries
- One query per (dealer, sector population-weighted centroid) pair (Issue 3 Decision K)
- ~5 ms per query warm; well under 10 minutes multi-threaded
- Cache to `_cache/competitor_drive_time_matrix.parquet`

For sectors near a competitor dealer change (per the deltas file), the agent maintains separate drive-time entries keyed by date — so backtests in §7.2 use the right matrix for the relevant period.

### 5.3 Data structure

```
competitor_drive_time_matrix
├── dealer_id          (FK to competitor dealer table)
├── brand              (Ferrari / Lamborghini / Aston Martin / Bentley / Rolls-Royce)
├── dealer_format      (Sales & Service / Sales Only / Service Only)
├── sector             (postcode sector, e.g. "SW1A 1")
├── effective_from     (date — for time-varying accessibility per deltas file; null = current snapshot)
├── effective_to       (date — null if still active)
└── drive_time_min     (float, minutes; computed from population-weighted sector centroid)
```

### 5.4 Dealer-type weighting — fixed prior assumptions

Per Issue 1 Decision D, the acquisition weights are **fixed prior assumptions, not fitted parameters**. The data does not support fitting them.

| Dealer Format | Acquisition weight | Status |
|---|---|---|
| Sales & Service | 1.0 | Reference. By definition |
| Sales Only | 0.9 | **Prior assumption.** Untestable from this dataset because almost all McLaren UK Sales Only sites are co-located with or near a Sales & Service site — for nearly every sector, S&S is the "nearest dealer" regardless of how the SO weight is set |
| Service Only | 0.0 | **Prior assumption.** Untestable because only 3 SO points exist across all in-scope brands (2 McLaren, 1 Ferrari) |

These weights are applied when computing the *effective distance* used as the input to the curve fit:

```
effective_distance(sector, dealer) = actual_drive_time / weight
```

A Sales Only dealer at 15 minutes effective is treated as 15/0.9 ≈ 16.7 minutes. Service Only points are weight 0.0, so divide-by-zero → infinite → ignored for nearest-dealer calculations.

The decay-curve fit uses **acquisition weights only** (modelling purchase share). Ownership weights (in the original brief) are not in scope for this brief.

**Why these weights are not testable (full reasoning in Issue 1 record §1D):**

- Sales Only: McLaren UK SO sites are co-located with full S&S sites. For nearly every sector, S&S wins the "nearest dealer" calculation regardless of weight. Varying the weight produces no meaningful change in calculated distances. Running a sensitivity check would produce a misleading "robust" finding
- Service Only: only 3 sites in the in-scope universe. The number of sectors where SO is the nearest point is too small for the weight value to materially affect calculated accessibility

The brief's previous §7.3 dealer-weight perturbation is **removed**. See §7.6 for the observational alternative.

**Strategic implication for the toolkit:** the model **cannot evaluate Service Only network expansion scenarios**. Adding an SO point produces no change in projected share by construction (weight 0.0 means SO points are invisible to the accessibility calculation). This must be flagged in the toolkit and the report. See §10.

### 5.5 Drive-time measurement: population-weighted centroids

Per Issue 3 Decision K, drive times are measured from each sector's **population-weighted centroid**, not the geometric centroid. For each unit postcode in a sector, allocate LSOA population pro-rata, then weight unit postcodes by the resulting count, then aggregate to a sector-level centroid.

The existing `_cache/sector_points.parquet` adds a column for population-weighted centroids alongside the existing geometric centroids; downstream drive-time computations use the new column.

For most sectors the geometric and population-weighted centroids are within a mile or two — drive-time differences are 0–3 minutes. The fix matters most for sparse rural sectors with off-centre populations (~50–100 sectors UK-wide), where the difference can be 10–15 minutes.

---

## 6. The fit — segment by segment

### 6.1 Segment scope

Volume estimates updated to reflect Issue 1A (4-year window) and Issue 1C (brand narrowing). Estimates are approximate pending the actual data extract.

| Segment | 2022–25 market units (post Issue 1C) | Fitting approach | McLaren status |
|---|---|---|---|
| Core Supercar | ~4,500 | Fit from full segment | McLaren competes |
| GT | ~1,800 | Fit from full segment | McLaren competes |
| Upper GT | ~1,200 | Fit from full segment | McLaren does not yet compete |
| Upper Supercar | ~660 | Fit from full segment | McLaren does not yet compete |
| SUV | ~6,400 | Fit from full segment | McLaren does not yet compete |
| Hypercar | (excluded — allocation-driven) | — | — |

GT segment volumes drop substantially from the original brief's 3,147 (2024–25) because of Issue 1C. Expected to be the most data-thin segment after Upper Supercar and most likely to be flagged fragile.

### 6.2 The fitting procedure per segment

For each segment independently:

**Step 1 — Build the per-sector share series.**

```
For each sector s:
    segment_market_units[s]    = sum of in-segment competitor + McLaren units in sector s
    nearest_dealer_distance[s] = min effective_distance from s to any dealer in the
                                 segment's dealer set (see §6.3, using acquisition weights §5.4)
```

The dealer set is the union of in-scope competitor dealers and McLaren dealers whose brand sells in that segment. Effective distance applies the acquisition weights upstream (Sales Only at 0.9, Service Only at 0.0 = ignored).

**Step 2 — Normalise for market size using a wealth composite (Issue 2).**

The previous brief used population. Per Issue 2, this is replaced with a wealth-based composite that better reflects where supercar buyers actually are.

```
expected_units[s]    = total_segment_units × (wealth_composite[s] / Σ wealth_composite[all sectors])
realised_share[s]    = actual_segment_units[s] / expected_units[s]
```

A `realised_share` of 1.0 means the sector bought its wealth-proportionate share of the segment. Above 1.0 = over-indexed; below = under-indexed. The decay fit then attributes the residual variation in `realised_share` to drive-time accessibility.

**Wealth composite construction** (built once, cached, used by both the fit and the downstream toolkit per Issue 7 Decision V):

```
wealth_composite[s] = 0.50 × land_reg_norm[s]
                    + 0.35 × band_h_norm[s]
                    + 0.15 × income_norm[s]
```

Each component is normalised to a 0–1 scale across UK sectors before combination. For sectors hitting the Land Registry low-volume fallback (<20 transactions in 10-year window), the LR component is dropped and weights renormalise to (0.70 Band H, 0.30 income).

**Component data sources:**

| Component | Source | Native granularity | Notes |
|---|---|---|---|
| Council Tax Band H proportion (35% weight) | VOA "Council Tax: stock of properties" (England + Wales); Scottish Assessors Association (Scotland) | LSOA → sector via ONSPD, weighted by household count. **Within-nation normalised** to handle 1991-valuation bias |
| ONS MSOA net household income (15% weight) | ONS Open Geography Portal | MSOA → sector via ONSPD. **UK-wide normalised** (consistent methodology across nations) |
| Land Registry banded score (50% weight) | HMLR Price Paid file + LA-level UK HPI for indexation | Full unit postcode → sector directly (no intermediate join). 10-year window indexed to today's value. **UK-wide thresholds** (£1m / £2m / £4m bands, weights 1/2/4) |

**Land Registry banded score construction** (per Issue 2 Decision G):

1. Filter HMLR Price Paid to last 10 years
2. Index each transaction's sold-price using LA-level UK HPI to produce today-equivalent value
3. Assign indexed transaction to band: £1–2m / £2–4m / £4m+
4. Per sector, count transactions in each band
5. Compute weighted-sum score: `score = 1 × n(£1–2m) + 2 × n(£2–4m) + 4 × n(£4m+)`
6. If total transactions in sector < 20, mark score as missing (low-volume fallback per Issue 2 Decision H)

The 1/2/4 weights embed the right-tail concentration hypothesis (a £4m+ home contributes 4× the expected supercar demand of a £1–2m home). Tested via §7.3 sensitivity.

**Required public data files** (sourced and processed by the agent — no input needed from the user):

- VOA Council Tax stock by Band, latest annual release
- Scottish Council Tax stock per local authority
- ONS MSOA net household income, latest release
- HMLR Price Paid full UK transactions, last 10 years
- LA-level UK HPI, monthly, last 10 years
- ONS Postcode Directory (ONSPD), current quarterly release

All free, all public, all stable formats.

**Step 3 — Bin by drive time, fit the curve.**

Group sectors into 5-minute drive-time bins: [0–5), [5–10), ..., [85–90), [90+).

For each bin, compute the mean `realised_share` weighted by `expected_units[s]` (so bins aren't dominated by one low-volume sector). This gives an empirical decay curve: average share at each drive-time distance.

Fit `realised_share(t) = A × exp(-t / k) + C` by non-linear least squares, where:
- `k` is the characteristic distance (the headline parameter)
- `A` is the near-dealer peak share multiplier (sanity check: should be > 1)
- `C` is the asymptotic floor (sanity check: should be ≥ 0, typically 0.05–0.15)

Report `k`, `A`, `C`, R², residuals plot, and 95% bootstrap CIs (per §6.4) for each segment.

### 6.3 Segment-specific dealer sets — narrowed per Issue 1C

| Segment | Brands kept | Brands removed (Issue 1C) |
|---|---|---|
| **Core Supercar** | McLaren, Ferrari, Lamborghini | Maserati, Porsche (911 GT cars) |
| **GT** | McLaren, Ferrari, Aston Martin, Bentley | Mercedes-AMG, Ford, Maserati, Porsche (911 Turbo) |
| **Upper GT** | Ferrari, Rolls-Royce, Aston Martin | (no change) |
| **Upper Supercar** | Lamborghini, Ferrari | (no change) |
| **SUV** | Bentley, Rolls-Royce, Aston Martin, Ferrari, Lamborghini | (no change — locked by previous user decision) |
| **Hypercar** | (excluded) | — |

Removed brands are excluded for **all three uses** — volumes, accessibility (locations), and share calibration. The fit becomes internally consistent: one segment, one buyer type, one set of relevant dealers.

This narrows the segment composition versus the previous brief. Reasoning: the previous brief's inclusion of AMG, Ford, Maserati, and Porsche in their respective segments mixed in buyer geographies that don't follow supercar dealer accessibility — inflating fitted `k` toward meaninglessness for affected segments. See Issue 1 record §1C for full mechanism.

The previous brief's special-case Porsche caveat (sales counted but dealers excluded) is **removed**. Porsche is fully out of scope for this brief.

The SUV segment caveat from the previous brief stands: competitor dealer set intentionally narrow, calibration to be revisited post-launch as McLaren's own SUV registrations accumulate.

### 6.4 Urban / rural split — REMOVED

Per Issue 4 Decision M, the per-segment urban/rural sub-fit using ONS RUC11 has been **removed entirely**. The wealth composite (§6.2 Step 2) handles the function more directly — distinguishing wealthy commuter-belt sectors from poor rural sectors, where RUC11 can only distinguish settlement form.

Settlement form does not appear to have a sufficiently independent effect on supercar buying (after wealth is controlled) to justify the 8 categorical degrees of freedom RUC11 would consume — particularly damaging for small segments (Upper GT, Upper Supercar).

**One curve (`k`, `A`, `C`) per segment.** No urban/rural sub-fits.

### 6.5 Build the McLaren cycle index (Issue 5 Decision N)

Independent of the curve fit, build a UK-wide cycle index from `mclaren_uk_total_registrations.csv`:

1. Aggregate to quarterly UK totals across all McLaren models
2. Apply 4-quarter centred rolling mean smoothing to remove single-quarter noise
3. Normalise to a base period (recommend 2019 Q1 = 1.00 — pre-COVID, mid-cycle)
4. Output: `_cache/mclaren_cycle_index.csv` with columns `quarter`, `index_value`

Window: 2014–current preferred (captures two full UK product cycles); 2017–current acceptable; pre-2017 only adjusts smoothing strategy.

**Note on data availability:** open item — user to confirm whether McLaren UK-total registrations 2014–current are extractable. If data starts later than 2014, supply what's available and the agent will adjust.

The cycle index is applied at:
- §7.2 dealer-change validation (de-trend before/after volumes)
- §7.5 cycle-adjusted primary fit comparison

It is **not** applied during the primary fit itself or during cleaning.

### 6.6 Bootstrap for confidence intervals (Issue 6 Decisions Q, R)

**Block bootstrap by ITL2 region.** For each bootstrap replicate:

1. Identify all UK ITL2 regions (~40 regions; assign each sector to its ITL2 via ONSPD)
2. Draw 40 ITL2 blocks with replacement from the 40 blocks
3. Each drawn block contributes all its sectors
4. Re-fit the curve on the resulting dataset
5. Repeat 5,000 times per segment
6. Take the 2.5th and 97.5th percentiles of the resulting parameter distributions as 95% CIs

**Why block bootstrap rather than sector-level:** UK supercar buying has geographic structure (local culture, social networks among wealthy buyers, regional driving conditions, finance/sport/entertainment wealth concentrations) that no model input fully captures. Errors from the curve fit cluster regionally. Standard sector-level bootstrap silently inflates apparent precision by treating each sector as independent — which it isn't, because they share regional unmeasured factors. Block bootstrap correctly recognises that the data contains fewer truly independent stories than sector count suggests.

CIs from block bootstrap will be wider than sector-level — that's the honest answer, not a problem. Some segments may be flagged fragile that wouldn't have been under sector-level. That flag is correct.

**Why 5,000 replicates rather than 1,000:** more replicates produce smoother CI estimates with negligible compute cost. Particularly helpful for Upper GT and Upper Supercar where small samples make CI estimation slightly noisier.

**Fragility flag:** a segment is flagged `fragile` if its `k` confidence interval is wider than ±30% of the central estimate (consistent with the original brief's fragility criterion, but now derived from an honest CI rather than an under-stated one).

---

## 7. Validation

The fitted curves must survive these checks before being written to the config file.

### 7.1 Hold out McLaren data — three-way comparison across normalisations (Issue 2 Decision J)

McLaren registrations were excluded from the fit. Use the fitted Core Supercar and GT curves to predict McLaren's sector-level volumes, and compare to actuals — across **three** normalisation choices to validate the composite.

For each McLaren-active sector:
```
predicted_McLaren_share[s] = national_McLaren_share 
                           × accessibility_from_McLaren_network[s]
                           / (accessibility_from_McLaren_network[s] 
                              + accessibility_from_competitor_network[s])
```

…where `accessibility` uses the curve's exponential form and the relevant normalisation.

Run three predictions:

1. **Composite normalisation (primary):** wealth_composite[s] per §6.2 Step 2
2. **Land Registry banded score alone:** as an alternative where the right-tail concentration measure does all the work
3. **Band H alone:** as an alternative where the broad-coverage measure does all the work

Report mean absolute error and Pearson correlation at sector level (for sectors with ≥2 McLaren units — singletons too noisy).

**Target:** correlation > 0.5 for the primary composite. If the composite wins (or ties) the comparison, the composite is validated. If a single-measure normalisation beats the composite by a meaningful margin, the composite design needs revisiting before sign-off.

### 7.2 Historical dealer-change validation — with cycle adjustment (Issue 5 Decision O)

**Data needed from user:** for each McLaren UK retailer change between 1 January 2022 and current, supply:

- Dealer name and location (postcode + lat/lon)
- Type of change (open / close / relocate / change-of-operator)
- Effective date
- Sector-level registrations for affected sectors, 12 months before and 12 months after
- Any context explaining anomalies

**Open item — user records check pending.** Expected count: 3–4 cases (subject to confirmation).

**Backtest procedure:**

For each case:

1. Identify "affected sectors" — those whose nearest McLaren dealer changed because of the network change
2. Compute the effective distance to nearest McLaren dealer in the *before* and *after* states (using the time-varying competitor matrix from §5.3)
3. Predict pre/post share using the fitted curve
4. **De-trend observed sector volumes by the cycle index** (Issue 5 Decision O) — divide observed before-period volumes by the index value at the relevant before-period; same for after-period
5. Compare predicted vs cycle-adjusted observed change

Why de-trend: McLaren product cycles (Artura ramp, 720S end-of-life) affect volumes UK-wide and confound the network-change signal. De-trending isolates the network effect.

If 2 or more clean cases with usable data validate within reasonable error, §7.2 confirms the model. If 0 or 1 cases (or messy data), §7.2 is documented as a gap rather than a blocker.

### 7.3 Sensitivity checks

Re-fit each segment with these perturbations and report how `k` changes:

- **Include 2020–2021** (tests COVID distortion vs primary fit; reframed from previous brief which had COVID years included by default)
- **Include HQ/factory sectors** (confirms the cleaning matters)
- **Include Issue 1C-excluded brands** (confirms segment narrowing matters; `k` should shift dramatically — if it doesn't, something is wrong)
- **Composite weight bracket** — re-fit with weights (0.50, 0.35, 0.15) [primary], (0.60, 0.30, 0.10) [stronger LR lead], (0.40, 0.40, 0.20) [LR and Band H tied]
- **Land Registry band weight bracket** — re-fit with band weights (1/2/4) [primary], (1/3/9) [steeper], (1/1.5/2) [flatter], (1/1/1) [no right-tail effect]

The previous brief's "halve the dealer weights" perturbation is **removed** — both non-reference dealer weights are structurally untestable from this data (Issue 1 Decision D). Running it would produce a misleading "robust" finding.

**Fragility threshold:** any segment whose fitted `k` changes by more than 30% under any of these perturbations is flagged `fragile`. The config file records the fragility flag so the toolkit can surface it (Issue 7 Decision U).

### 7.4 Regional sanity check

Predict share for five very different regions using the fitted curves and eyeball:

- Central London (SW1, SW3, W1)
- Cheshire (WA16, SK9)
- Edinburgh (EH10, EH12)
- Highlands (IV2, PH1)
- Cornwall (TR1, PL1)

Pre-Issue-2 expectations:
- Central London at very high share (close-to-dealer + ultra-wealthy)
- Cheshire high (wealthy + dealer-near)
- Edinburgh moderate (wealthy-for-Scotland + dealer-near via Edinburgh Ferrari/Aston, or moderate distance)
- Highlands very low (poor access, modest wealth)
- Cornwall low (poor access, modest wealth)

If the Highlands or Cornwall come back projecting meaningful McLaren share despite being 90+ minutes from any dealer, something is wrong with the floor term `C`. If Central London comes back below network average, something is wrong with the near-dealer peak `A`.

### 7.5 Cycle-adjusted primary fit comparison (Issue 5 Decision O)

Re-run the primary fit on cycle-adjusted registrations for the 2022–2025 window. For each sector × year × segment, divide observed units by the cycle index value for that period before computing `realised_share[s]`.

Compare fitted `k` to the unadjusted primary fit:

- **If `k` shifts by <10%:** cycle index does not materially affect the fit. Document as a robustness finding; primary fit stands as published
- **If `k` shifts by 10–25%:** material but moderate cycle effect. Document both fits in the report; the cycle-adjusted version may be recommended as primary depending on reviewer judgement
- **If `k` shifts by >25%:** cycle effects are large enough to bite the primary fit. Cycle-adjusted version becomes the recommended primary; flag for stakeholder discussion

### 7.6 Observational dealer-type check (Issue 1 Decision D)

Per Issue 1, the prescribed dealer-type weight perturbation in §7.3 has been removed because both non-reference weights are structurally untestable. This subsection replaces it with an *observational* alternative.

For sectors where a Sales Only or Service Only point is the **primary nearest McLaren or Ferrari presence** (i.e. materially closer than any S&S point), plot realised share vs curve prediction.

Likely outcomes:

- **Service Only sectors (very few — ~3 sites total UK):** a visible scatter of 3–10 sectors. Even a small sample is informative
- **Sales Only sectors:** per the user's note that nearly all McLaren UK SO sites are co-located with full S&S, the criterion may produce **zero qualifying sectors**. Recording that as a structural finding ("the network geometry does not contain Sales-Only-primary sectors, so the SO weight is structurally untestable from this data") is itself useful documentation

This is observational only — not enough data to fit on, but visible in the report so the limitation isn't hidden.

**Open item — user to provide:**
- Postcode and lat/lon of 2 McLaren UK Service Only points and the 1 Ferrari Service Only point
- Effective dates of SO designation
- List of McLaren UK Sales Only points with their nearest-S&S distances

---

## 8. Output — what the agent delivers

### 8.1 `config/decay_curves.yaml`

Single source of truth for the downstream tool, per Issue 7 Decision T:

```yaml
# Generated by decay fitting pipeline
# Source: registrations_2022_2025.csv (cleaned, post Issue 1C)
# Fit date: <date>
# Version: <YYYYMMDD>-<8-char-hash>     # per Issue 7 Decision W
# McLaren holdout correlation (composite): <value>
# McLaren holdout correlation (LR alone): <value>
# McLaren holdout correlation (Band H alone): <value>
# Cycle index applied: yes/no, base period <yyyy-Qn>

segments:
  core_supercar:
    k: <float>                   # minutes
    k_ci_low: <float>            # 2.5th percentile, block bootstrap by ITL2
    k_ci_high: <float>           # 97.5th percentile
    A: <float>                   # near-dealer peak multiplier
    A_ci_low: <float>
    A_ci_high: <float>
    C: <float>                   # asymptotic share floor
    C_ci_low: <float>
    C_ci_high: <float>
    r_squared: <float>
    fragile: <bool>
    fragile_reasons: [<list of reasons if true>]
    brands_in_fit: [McLaren, Ferrari, Lamborghini]
    n_units_fitted: <int>
    n_sectors_fitted: <int>
    n_itl2_blocks: 40
    bootstrap_replicates: 5000

  gt:
    # ... same structure ...
    brands_in_fit: [McLaren, Ferrari, Aston Martin, Bentley]

  upper_gt:
    # ... same structure ...
    brands_in_fit: [Ferrari, Rolls-Royce, Aston Martin]
    mclaren_status: not_yet_selling

  upper_supercar:
    # ... same structure ...
    brands_in_fit: [Lamborghini, Ferrari]
    mclaren_status: not_yet_selling

  suv:
    # ... same structure ...
    brands_in_fit: [Bentley, Rolls-Royce, Aston Martin, Ferrari, Lamborghini]
    mclaren_status: not_yet_selling
    calibration_notes: |
      Competitor dealer set limited to 5 brands.
      Does not include Porsche, Range Rover, BMW, Mercedes G-Class.
      Known under-estimate of true SUV competitive density.

  hypercar:
    excluded: true
    reason: "Allocation-driven purchase. <n> UK units in 2024-25 insufficient to fit."

dealer_type_weights:
  acquisition:
    full_sales_and_service: 1.0
    sales_only: 0.9              # PRIOR ASSUMPTION — see §5.4 / Issue 1 record
    service_only: 0.0            # PRIOR ASSUMPTION — see §5.4 / Issue 1 record
  notes: |
    Both non-reference weights are fixed prior assumptions, not fitted parameters.
    Network geometry does not permit fitting them from this dataset.
    See §5.4 of brief and Issue 1 Decision D for full reasoning.
    Toolkit cannot evaluate Service Only network expansion scenarios.

wealth_composite:
  source_cache: _cache/sector_wealth_composite.parquet
  components:
    land_registry_banded_score: 0.50
    band_h_proportion: 0.35
    ons_msoa_income: 0.15
  band_h_normalisation: within_nation
  income_normalisation: uk_wide
  land_registry_thresholds_gbp: [1_000_000, 2_000_000, 4_000_000]
  land_registry_band_weights: [1, 2, 4]
  land_registry_window_years: 10
  land_registry_indexation: "LA-level UK HPI"
  low_volume_fallback_threshold: 20

cycle_index:
  source_cache: _cache/mclaren_cycle_index.csv
  base_period: <yyyy-Qn>
  smoothing: "4-quarter centred rolling mean"
  applied_to: ["§7.2 validation", "§7.5 sensitivity"]
  applied_to_primary_fit: <yes/no per §7.5 outcome>

provenance:
  fit_window: "2022-01-01 to 2025-12-31"
  excluded_periods: ["2020-01-01 to 2021-12-31 (COVID-distorted)"]
  competitor_brands_dropped: [Mercedes-AMG, Ford, Maserati, Porsche]
  bootstrap_method: "Block bootstrap by ITL2 region, 5000 replicates"
  centroid_method: "population-weighted from LSOA population × ONSPD postcodes"
```

### 8.2 Supporting files

- `_cache/registrations_cleaned.parquet` — in-segment + Issue 1C + HQ/outlier exclusions
- `_cache/registrations_raw.parquet` — in-segment + Issue 1C only (for volume totals downstream)
- `_cache/exclusions_audit.csv` — every row removed, with brand, sector, year, units, reason
- `_cache/competitor_drive_time_matrix.parquet` — new drive-time matrix
- `_cache/sector_wealth_composite.parquet` — final composite per sector (also consumed by toolkit per Issue 7 Decision V)
- `_cache/sector_band_h.parquet`, `_cache/sector_msoa_income.parquet`, `_cache/sector_land_reg_score.parquet` — composite component caches
- `_cache/wealth_fallback_audit.csv` — sectors hitting low-volume Land Registry fallback
- `_cache/land_registry_indexation_log.csv` — audit of LA-level indexation factors
- `_cache/mclaren_cycle_index.csv` — quarterly UK cycle index
- `config/hq_exclusions.yaml` — user-signed-off HQ postcode list

### 8.3 Analysis report

A single markdown report `DECAY_FIT_REPORT.md` containing:

1. Data volumes pre/post cleaning at each stage (in-segment filter, Issue 1C narrowing, HQ exclusions)
2. HQ exclusion list as applied, with user sign-off date
3. Fitted `k`, `A`, `C` per segment with block-bootstrap CIs and fragility flags
4. The decay curves plotted (one chart per segment, all segments on one chart for comparison)
5. Wealth composite distribution: per-sector composite plots, component contribution analysis, low-volume fallback geography
6. McLaren §7.1 holdout — three-way comparison across composite / Land Registry alone / Band H alone
7. §7.2 historical dealer-change backtests (cycle-adjusted), if cases supplied
8. §7.3 sensitivity checks table — all perturbations with `k` deltas
9. §7.4 regional sanity check
10. §7.5 cycle-adjusted primary fit comparison — verdict per the 10%/25% thresholds
11. §7.6 observational dealer-type check (Service Only / Sales Only sectors)
12. Fragility flags and recommended next steps

---

## 9. Sequencing and stop-points

The agent does **not** execute end-to-end without user checkpoints. Mandatory stops:

**Stop 1 — After §4.2(a) HQ list research.** Agent presents the researched HQ postcode table for sign-off before applying exclusions.

**Stop 2 — After §4.2(b) statistical-outlier detection.** Agent presents flagged sectors; user marks keep / exclude / investigate per row.

**Stop 3 — After §6.2 Step 2 wealth composite construction.** Agent presents the per-sector composite distribution and component contributions; user reviews any obvious anomalies before the composite is locked into the fit. Particular attention to: low-volume fallback geography (sanity check that the right sectors hit the threshold); within-nation Band H normalisation (Scotland sectors should rank reasonably within Scotland).

**Stop 4 — After §7 validation, before writing `decay_curves.yaml`.** Agent presents the full report. User accepts, rejects, or requests re-fit.

---

## 10. Known limitations (document in the final report)

### 10.1 Data and methodology limitations

- **Dealer allocation constraints** on McLaren sales mean the fitted curve partially reflects supply patterns, not just demand
- **Dealer-relationship loyalty** (existing customers returning to the same dealer group regardless of distance) is invisible in the data and adds noise
- **Northern Ireland** excluded from fit; retained as separate downstream handling
- **SUV competitor dealer set** limited by user decision — calibration to be revisited post-launch
- **Hypercar segment** not modelled (allocation-driven, low volume)
- **Free-flow drive times only** (same as existing toolkit). No traffic, no time-of-day

### 10.2 Limitations introduced by Issues 1–7 decisions

- **Competitor location history pre-2022 not sourced** (Issue 1B). The deltas file covers Jan 2022 onward only
- **Segment composition narrowed** to direct-cross-shop brands only (Issue 1C). AMG, Ford, Maserati, all Porsche removed. GT segment expected to be most data-thin after Upper Supercar
- **Model cannot evaluate Service Only network expansion scenarios** (Issue 1D). SO weight fixed at 0.0 by data limitation, not by evidence. Output for SO scenarios shows no change in projected share by construction. Users must not interpret this as a finding
- **Sales Only weight (0.9) is a prior assumption** that cannot be validated from this dataset (Issue 1D) because nearly all McLaren UK Sales Only sites are co-located with Sales & Service sites. Strategic SO vs S&S trade-off decisions should not rely solely on this model
- **Wealth proxy assumes geographic distribution of supercar buyers tracks current wealth concentration** (Issue 2). Does not capture rapid temporal shifts (e.g. gentrifying sectors will be misjudged for some years)
- **ONS MSOA income is a modelled estimate, not a direct measurement** (Issue 2). The income component carries wider confidence than the other two
- **Land Registry banded score's 1/2/4 weights and £1m/£2m/£4m thresholds** are judgement-based priors about right-tail concentration (Issue 2). Sensitivity-tested but not derived from data
- **Land Registry indexation uses LA-level UK HPI** (Issue 2). Specialist prime-property indices (Knight Frank, Savills) would be more accurate at the very top of the market but are paid products
- **Accessibility uses the single nearest dealer** (Issue 3 Decision L). Sectors near multiple dealers may experience small additional accessibility benefits not captured. Wealth composite absorbs most of the cross-sectional variation an agglomeration measure would capture; residual unmeasured agglomeration accepted rather than corrected
- **RUC11 considered and dropped** (Issue 4). Wealth composite handles its function more directly. Settlement form per se does not have sufficiently independent effect on supercar buying after wealth control
- **Cycle index is UK-wide McLaren-specific** (Issue 5). Sectors with unusual model mixes may experience residual cycle effects not captured by the lightweight index. Per-model decomposition deferred
- **Bootstrap CIs are conditional on the curve form** (Issue 6 Decision S). If the true relationship has a different shape (logistic, double-exponential, threshold), CIs are confidently wrong rather than honestly wide. Functional-form testing out of scope
- **2020–2021 excluded from primary fit** (Issue 1A) — COVID-distorted. Available in §7.3 sensitivity. Pre-2022 competitor location history not sourced

---

## 11. What happens next (out of scope for this brief)

Once `decay_curves.yaml` is validated and signed off:

1. **Toolkit-side update.** A separate piece of engineering work integrates the curves into `network_strategy_api.py`, replacing the existing share calculation. Includes consuming the wealth composite cache (Issue 7 Decision V) and surfacing fragility-flag-widened CIs in toolkit outputs (Issue 7 Decision U)
2. **Cycle-relative output formatting** (Issue 5 Decision P). Optional but recommended: present share projections as cycle-position-relative ("in a cycle-mid year, expect 5% share at 30 minutes; adjust by the cycle index for any specific year")
3. **Model architecture.** The new model computes `competitive_position(sector, segment)` per sector per scenario, using:
   - The fitted curve's `A × exp(-t/k) + C` for accessibility
   - The wealth composite for market normalisation
   - Acquisition weights (1.0 / 0.9 / 0.0) for dealer-type accessibility
   - Time-varying competitor matrix for historical scenarios
4. **Add-dealer and remove-dealer scenarios** both use the same function — no asymmetry, no cap-at-baseline, no band artefacts
5. **The volume planner** gains a per-segment toggle: when McLaren switches into SUV / Upper GT / Upper Supercar, the toolkit picks up the already-fitted curve automatically

That rebuild is written separately once this brief's output is in hand.

---

## Appendix A — Open items requiring user confirmation

These items are flagged throughout the brief and consolidated here for tracking:

| Open item | Required for | Section |
|---|---|---|
| McLaren UK network changes 2022–present (count + sector-level pre/post volume data) | §7.2 dealer-change validation | §7.2 |
| Confirmation that registrations extract covers Jan 2022 onward (or re-extract) | Primary fit | §3.1 |
| McLaren UK-total registrations 2014–current, quarterly or finer | Cycle index construction | §3.1, §6.5 |
| 2 McLaren Service Only point locations + effective dates; Ferrari SO point | §7.6 observational check | §7.6 |
| McLaren UK Sales Only site list with nearest-S&S distances | §7.6 observational check | §7.6 |
| Confirmation of segment lookup exclusion handling (code-level, default) | §4.1 cleaning | §4.1 |
| HQ postcode confirmations for in-scope competitor brands (Stop 1) | §4.2(a) cleaning | §4.2 |
| Toolkit-side coordination on wealth composite handoff (Decision V) | §11 rebuild | §8.1, §11 |

None block the start of work — agent can begin sourcing data and building pipelines in parallel.

---

## Appendix B — Decision provenance

For full reasoning behind each decision, see:

- `ISSUE_01_FIT_WINDOW_AND_COMPETITOR_LOCATIONS.md` — Decisions A through D (fit window, competitor locations, segment composition, dealer-type weights)
- `ISSUE_02_WEALTH_NORMALISATION.md` — Decisions E through J (wealth composite, Land Registry construction, low-volume fallback, normalisation choices, McLaren holdout structure)
- `ISSUES_03_TO_07_DRIVE_TIME_RUC_CYCLE_BOOTSTRAP_TOOLKIT.md` — Decisions K through W (drive-time measurement, agglomeration, RUC11, cycle index, bootstrap, output spec, versioning)
