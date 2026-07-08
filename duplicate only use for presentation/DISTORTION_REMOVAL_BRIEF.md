# Distortion Removal Brief

**Purpose:** Defines how the decay-based toolkit handles non-retail registration distortions in the input data — factory pre-registrations, dealer demos, leasing company registrations, and other concentrations that would otherwise pollute the fitted decay curve. Constrained to what's possible with aggregate registration counts by sector and brand (no record-level metadata).

**Date:** 2 May 2026
**Companion to:** `DECAY_FITTING_BRIEF.md` (§4 cleaning), `NETWORK_STRATEGY_METHODOLOGY.md`, `GUIDE.md`
**Status:** IMPLEMENTED & RUN — 26 June 2026. The "IMPLEMENTED STATE" section below is the source of truth and **supersedes the original plan** wherever they differ. The original plan (from "Why this brief exists" onward) is retained for rationale and history only.

---

## IMPLEMENTED STATE (26 June 2026) — READ THIS FIRST

The de-distortion pass has been built, run, and signed off. Future sessions should treat this section as the authoritative record of what was actually done.

### Where everything lives
- **Script:** `data/De-Distortions Registrations Task/run_de_distortion_pass.py` (self-contained; derives postcode area from the postcode itself, so it does not depend on any separate Area column and is safe to re-run).
- **Final deliverable folder:** `data/De-Distortions Registrations Task/outputs_de_distortion_FINAL/`
- **The file the decay fit consumes:** `registrations_cleaned_annual.csv` (or `.parquet`) — one row per **postcode sector × sub-model × year**, with both `original_registrations` and `cleaned_registrations`. **The fit must use `cleaned_registrations`.**
- Monthly equivalent: `registrations_cleaned_monthly.csv/.parquet`. Full audit trail and a `summary.md`/`summary.json` sit in the same folder.

### What was actually applied (this replaces the "two-treatment Delete / Cap" plan below)
Four treatments, decided per sector after human review:

1. **Factory / HQ / production / engineering → HELD to local district average** (not deleted). The distorted value is replaced by an estimate of genuine local demand: mean of the other observed sectors in the same postcode **district**, falling back to postcode **area** then national median. Excess removed is **not** redistributed. *(Plan said "Delete"; we hold-to-local-average instead so the sector isn't falsely shown as zero.)*
2. **Dealer sectors → DEMO REMOVAL via a banded reduction** measured against the local postcode-area norm, floored at that norm so a dealer sector is never pushed below genuine local demand. Removed demo volume is **not** redistributed. Bands: `≤2× = 0%`, `2–4× = 20%`, `4–8× = 50%`, `>8× = 80%`. *(Plan said "Cap at brand average"; we use floored banded reduction against the local-area norm instead.)*
3. **Finance / leasing hotspots → HELD to local area baseline, EXCESS REDISTRIBUTED UK-wide** in proportion to that brand+sub-segment's clean distribution (volume conserved). *(Plan explicitly said "no redistribution"; this was overridden — finance volume is real demand registered at an admin address, so it is redistributed.)*
4. **`review_before_delete` non-finance (e.g. Aston Martin Works) → KEPT and flagged only.**

A statistical multi-brand finance/admin detector is produced as a **review list only** (`statistical_finance_candidates_REVIEW.csv`); it is never auto-applied.

### Two-way postcode matching (important)
The raw `Postcode Sector-Number` column is **mixed granularity**: ~57% are full sectors (e.g. `GU21 4`) and ~43% are only resolved to district (e.g. `CW1`, where the sector value equals the district). Matching therefore works both ways: full-sector rows match treatment sites at sector level; district-only rows match at district level. This is what catches the Bentley Crewe factory (577 regs recorded only as `CW1`). Dealer reductions remain floored at the local norm, so genuine wealth+dealer overlap areas (e.g. `SW7`, kept 38 vs a local norm of ~4) are protected.

### Manual review overrides baked into the run
- `LE7` added as Sytner Lamborghini/Bentley Leicester dealer (missing from competitor file).
- `BD1` treated as Bradford supercar hire/trade finance hotspot.
- `SW1P 2` treated as Westminster Lamborghini admin/finance cluster.
- Channel Islands + Isle of Man (`GY`, `IM`, `JE`) excluded from the GB drive-time fit (no road drive-time to a GB dealer).
- Aston Martin Works (`MK16 9`) kept in fit, flagged only.

### Headline results (primary fit volumes)
- Before cleaning: **15,063** → after cleaning: **13,054** (net −2,009).
- Factory/HQ excess removed: 1,141 (held to local avg: 42). Dealer demo removed: 868. Finance excess redistributed UK-wide: 123 (fully redistributed). Offshore islands excluded: 155 regs.
- Sector-years treated: 36 factory-hold, 315 dealer-reduced, 34 finance.

---

## Why this brief exists

The fit consumes registration counts by sector × brand × segment and learns the relationship between sector wealth, drive-time, and share. If the input registrations are distorted by non-retail events — cars registered to factories, dealers, or leasing companies rather than to genuine end buyers — the fit learns the distortion alongside the genuine pattern.

The two most damaging distortion classes:

- **Factory and HQ pre-registrations** concentrate large numbers of registrations at manufacturer postcodes (Woking for McLaren, Crewe for Bentley, Goodwood for Rolls-Royce, etc). These look like sectors with anomalously high share for one brand and zero relevance to wealth or drive-time.
- **Dealer demo and pre-registrations** concentrate registrations at dealer postcodes. The fit interprets these as "share at zero drive-time" → inflates the `A` parameter → over-predicts the impact of dealer additions in scenario runs.

Without explicit handling, McLaren's `A` parameter would be over-inflated by Woking volume, and the model would over-credit dealer additions in scenario runs. This brief defines the cleaning workflow that prevents that.

---

## The data constraint

This workflow is designed for the data actually available: **registration counts by postcode sector, by brand, by segment, by year**. No record-level metadata, no keeper names, no first-registration vs change-of-keeper distinction, no dates within the year.

This precludes several cleaner approaches that would be available with richer data:

- Cannot identify demos at the record level (no keeper name)
- Cannot link first registrations to subsequent retail sales (no keeper-change events)
- Cannot identify leasing company registrations directly (no business/private flag)
- Cannot redistribute distorted volume to estimated true buyer locations (no trail)

What remains possible is **sector-level smoothing** — identifying sectors that show distorted patterns and treating them as a whole. This is the approach commercial network analysis providers (S&P Global Mobility and similar) use, and it works defensibly with aggregate data.

The brief is honest about what this trade-off costs (see §7 below) but the limitation is structural — driven by the data available, not by the workflow.

---

## The two-treatment framework

Every distorted sector falls into one of two treatments, determined by whether the sector contains *any* genuine retail buyers.

### Treatment 1 — Delete

Used for sectors where essentially zero retail buyer registrations would be expected, so the entire sector total is presumed to be distortion.

**Applies to:**
- Manufacturer factory postcodes
- Manufacturer HQ postcodes
- Manufacturer regional offices and press fleet operator postcodes
- Major leasing company HQ postcodes

These sectors are removed from the fit data entirely. The genuine retail signal lost is negligible because supercar buyers don't typically live in industrial estates, manufacturer offices, or leasing company HQ postcodes.

### Treatment 2 — Cap at brand average

Used for sectors that contain a mix of distortion and genuine retail buyers. The most important case is dealer postcodes: some registrations at the dealer's postcode are demos/pre-regs (distortion), but some are genuine local buyers who happen to live near the dealer (signal).

**Applies to:**
- Authorised dealer postcodes (for the dealer's own brand only)
- Sectors flagged by statistical smoothing as anomalous but not on the deletion list

These sectors have their registration count for the affected brand reduced to the brand's average sector share. The "average" is computed across sectors of comparable wealth profile, so the cap reflects what a typical similarly-wealthy sector would generate — preserving genuine signal while removing the demo-related uplift.

| Distortion type | Real end buyer at registration? | Treatment |
|---|---|---|
| Factory / HQ captive | No | **Delete** |
| Manufacturer regional office / press fleet | No | **Delete** |
| Leasing company HQ | No (lessee registered to company address) | **Delete** |
| Dealer demo / pre-reg at dealer postcode | Mixed (demos + genuine local buyers) | **Cap at brand average** |
| Statistical anomaly, unknown source | Unknown | **Cap at brand average** |

Note: redistribution is *not* part of this framework. With aggregate count data there is no principled way to know where redistributed volume should go, and any plausible redistribution rule risks introducing more distortion than it removes. Volume removed by deletion or capping stays removed. The implications are addressed in §7.

---

## The three-step cleaning sequence

Distortion removal runs as three sequential steps before the existing §4 cleaning continues.

### Step 1 — Known-address treatment

Applied first, against a maintained reference list of known-distorted sectors.

**Reference list contents:**
- All authorised dealer postcodes for all in-scope brands (already maintained for the drive-time matrix — reuse directly)
- Manufacturer factory and HQ postcodes for all in-scope brands (~10–15 entries — see §6 worked list)
- Major UK leasing company HQ postcodes (~20–30 entries — see §6 worked list)
- Manufacturer regional offices and press fleet operator postcodes (research required — see §6 worked list)

**Treatment applied per sector:**
- Factory / HQ / leasing / press fleet → **Delete** the affected brand's registrations from this sector
- Dealer postcode → **Cap** the dealer's brand registrations at the brand's average sector share (computed in Step 2 ahead of capping)

This step handles the bulk of distortion volume. Most sectors that need treatment are knowable in advance.

### Step 2 — Statistical smoothing for unknown distortions

Applied second, to catch distortions not covered by the reference list (unknown leasing operations, unrecorded manufacturer-related sites, collector concentrations, unusual one-off patterns).

Two smoothing checks run per sector:

**Buy-Rate Smoothing** (cross-brand check):
- For each sector, compute total in-scope registrations relative to expected volume given population × wealth composite
- Flag any sector exceeding expected by ≥X (threshold to be tuned — see §5 Decision A)
- Investigate flagged sectors; assign to Delete or Cap as appropriate

This catches sectors with anomalously high *total* registrations, typically indicating an unknown leasing/fleet operation.

**Market-Share Smoothing** (per-brand check):
- For each brand × sector, compute share of brand's UK total
- Flag any sector exceeding the brand's average sector share by ≥Y (threshold tighter for higher-share brands — see §5 Decision B)
- Investigate flagged sectors; assign to Cap (default) or Delete (if investigation reveals factory/leasing relationship)

This catches single-brand concentrations missed by the reference list — for example, if a brand opens a new pre-registration operation at a sector not yet on the reference list.

For McLaren specifically, given low UK volumes, **every flagged sector should be investigated individually** before automatic treatment is applied. For higher-volume competitor brands automatic acceptance based on the threshold may be acceptable.

### Step 3 — Existing §4 cleaning continues

After Steps 1 and 2 complete, the existing cleaning sequence continues as already specified in `DECAY_FITTING_BRIEF.md`:

- Issue 1C brand exclusions (drop AMG, Ford, Maserati, all Porsche)
- Stop 1: HQ postcode confirmation table — now functions as a *check* that Steps 1–2 caught the obvious cases, rather than as the primary defence
- Stop 2: Statistical-outlier detection — same role, becomes a check on smoothing rather than primary identification

---

## Threshold tuning for low-volume brands

The S&P-style smoothing approach was developed for mass-market and premium brands with thousands of UK registrations per year. McLaren at ~600–800 units/year is structurally sparser, and the thresholds need to be set accordingly.

**Why thresholds need adjusting downward in absolute terms but upward in proportional terms for low-volume brands:**

- McLaren's average sector share is well under 1% of the brand's UK total
- A sector showing 3% share looks like 3× average — would trigger smoothing in a tight-threshold regime
- But for McLaren, 3% might be a single sector with one collector buying multiple cars — genuine signal, not distortion
- For VW, 3% share in one sector would be a clear leasing/fleet anomaly — definitely distortion

**Recommended tuning approach:**

1. Run smoothing twice during the Phase 3 fit — once with default thresholds (e.g. 5× average), once with relaxed thresholds (e.g. 8× average)
2. Compare fit quality (§7.1 holdout MAPE) under each
3. Select the threshold that gives best holdout performance
4. Document the chosen threshold per brand in the cleaning config

**Default starting positions:**

| Brand | Buy-Rate threshold | Market-Share threshold |
|---|---|---|
| McLaren | 5× expected | 8× brand average |
| Ferrari | 5× expected | 6× brand average |
| Lamborghini | 5× expected | 6× brand average |
| Aston Martin | 5× expected | 5× brand average |
| Bentley | 5× expected | 5× brand average |
| Rolls-Royce | 5× expected | 5× brand average |

Adjust based on §7.1 holdout performance during Phase 3 validation.

---

## Decisions required for the cleaning implementation

Each of the following needs to be set and recorded before Step 1 runs.

### Decision A — Buy-Rate threshold per brand

What multiple of expected registrations triggers Buy-Rate Smoothing flag?
**Default:** 5× expected (where expected = wealth composite × population-normalised baseline)
**Tune:** during Phase 3 §7.1 holdout

### Decision B — Market-Share threshold per brand

What multiple of brand average sector share triggers Market-Share Smoothing flag?
**Default:** see table above, tighter for higher-share brands
**Tune:** during Phase 3 §7.1 holdout

### Decision C — Cap calculation method

When capping, what is "brand average sector share" computed against?
**Options:**
1. Simple average across all in-scope sectors
2. Average across sectors of comparable wealth band
3. Predicted share for that sector based on initial uncleaned fit, then re-fit

**Recommended:** Option 2. Comparable-wealth-band averaging avoids capping a genuine high-wealth sector at a national average that includes low-wealth sectors. Option 3 is more elegant but introduces circularity.

### Decision D — Investigation policy for low-volume brands

For McLaren and other sub-1000-units/year brands, are flagged sectors investigated individually before treatment, or treated automatically based on threshold?
**Recommended:** individual investigation for McLaren; automatic for higher-volume competitors.
**Rationale:** at McLaren volumes, individual sectors swing the fit meaningfully. Worth the time at Stop 2 review to look at each flag.

### Decision E — Reference list maintenance cadence

Who maintains the known-address reference list and how often is it reviewed?
**Recommended:** annual review aligned with the standard re-fit cadence. Trigger ad-hoc updates when network changes (new dealer openings, manufacturer site changes) or when validation surfaces new anomalies.

---

## Reference list — worked starting positions

These lists are starting positions to be confirmed during Phase 3 session 1 cleaning. Postcodes given are sector-level (e.g. GU21 6) where known.

### Manufacturer factory / HQ postcodes (delete treatment)

- McLaren Automotive — Woking, GU21 (factory and HQ)
- Aston Martin — Gaydon, CV35 (HQ); St Athan, CF62 (factory)
- Bentley — Crewe, CW1 (factory and HQ)
- Rolls-Royce — Goodwood, PO18 (factory and HQ)
- Ferrari UK — Slough/Egham area (HQ); confirm specific postcode
- Lamborghini UK — Pangbourne area (HQ); confirm specific postcode
- McLaren Production Centre and McLaren Technology Centre — both within Woking GU21

### Major UK leasing company HQ postcodes (delete treatment)

Research required during Phase 3 session 1 to confirm specific sectors. Companies to check:

- Lex Autolease — Chester area
- Arval UK — Swindon area
- ALD Automotive — Bristol area
- Alphabet (BMW Group) — Farnborough area
- LeasePlan UK — Slough area
- Lombard Vehicle Solutions — Solihull area
- Hitachi Capital Vehicle Solutions — Trowbridge area
- Zenith — Leeds area
- BNP Paribas Personal Finance Vehicle Leasing — Solihull area

Confirm specific postcode sectors via Companies House / company website registered address.

### Manufacturer regional offices / press fleet operators

To be researched during Phase 3 session 1. Press fleet operations often run from postcodes that aren't the manufacturer's main HQ — e.g. driven by proximity to motoring journalism hubs (south-east England) or independent press fleet management companies.

### Authorised dealer postcodes (cap treatment)

Reuse the existing dealer location file maintained for the drive-time matrix. Already complete and current.

---

## Honest limitations of this approach

Worth being explicit about what this workflow can't do given the data constraint.

### 1. Genuine signal loss in dealer-postcode sectors

When a dealer-postcode sector is capped, some genuine local retail buyers are also "removed" alongside the demo distortion. The cap brings the sector down to a brand-average level — sectors that genuinely deserve above-average share due to high local wealth lose that legitimate uplift.

**Consequence:** the fit will slightly under-credit dealer-local sectors. The `A` parameter (share at zero drive-time) will be biased downward. This is a known-direction, well-understood bias.

**Mitigation:** comparable-wealth-band averaging (Decision C, Option 2) reduces this — high-wealth dealer-postcode sectors get capped at the high-wealth-band average rather than the national average. Bias remains but is smaller.

**Why this is acceptable:** for network change scenarios (the toolkit's primary use), conservative `A` is safer than inflated `A`. Over-crediting dealer additions in scenarios is a worse failure mode than under-crediting.

### 2. No redistribution means lost volume

Deleted sectors lose their registrations entirely from the fit data. UK total volume in the cleaned dataset is lower than UK total volume in the raw data.

**Consequence:** the cleaned UK total no longer matches the published industry total. Need to maintain both numbers — raw total for reporting, cleaned total for fit calibration.

**Mitigation:** the cleaned UK total *is* the right input to the fit. The fit is supposed to learn retail buyer geography; non-retail registrations shouldn't be part of that. The discrepancy is a feature, not a bug.

### 3. Threshold-driven smoothing has tuning risk

If thresholds are too tight, genuine high-share sectors (Mayfair, Knightsbridge, parts of Surrey) get flagged and capped — destroying genuine wealth signal.

If thresholds are too loose, real distortions slip through — biasing the fit.

**Mitigation:** the §5 tuning approach (run twice, compare holdout MAPE, select best). Better than fixed thresholds chosen a priori.

### 4. Reference list incompleteness

The cleaning quality is bounded by the reference list quality. An unknown leasing operation or unrecorded press fleet site won't be caught by Step 1 — it has to wait until Step 2 statistical smoothing finds it. If the smoothing thresholds are too loose, it slips through.

**Mitigation:** Decision E (annual review) and explicit investigation of every Step 2 flag for low-volume brands.

### 5. Can't recover the "redistributed buyer" signal

When a demo is deleted/capped, the eventual retail buyer (who buys the ex-demo car later) doesn't appear anywhere in your data because keeper-change events aren't captured. This signal is permanently lost.

**Mitigation:** none possible without richer data. Worth noting on a future-data wishlist — even just first-registration *date* per record (without full keeper trail) would help identify demo cars by their characteristic re-appearance pattern when sold on.

---

## Integration into the Phase 3 cleaning sequence

Updates required to `DECAY_FITTING_BRIEF.md` §4:

**Insert before existing Issue 1C exclusions:**

> §4.0 Distortion removal (per `DISTORTION_REMOVAL_BRIEF.md`):
> 1. Step 1 — Known-address treatment using maintained reference list
> 2. Step 2 — Statistical smoothing (Buy-Rate + Market-Share) for unknown distortions
>
> Outputs: cleaned registrations file with deleted-sector log and capped-sector log retained for audit.

**Update existing Stop 1 description:**

> Stop 1 now functions as confirmation that the distortion-removal reference list is complete. Present the HQ/factory/leasing reference table for sign-off; user confirms or amends; cleaning proceeds with the confirmed list.

**Update existing Stop 2 description:**

> Stop 2 now functions as a check on the statistical smoothing. Present sectors flagged by Buy-Rate or Market-Share smoothing alongside any residual outliers detected by the existing >5% rule. User marks each as keep / delete / cap / investigate.

---

## Validation

The cleaning is validated as part of the standard §7 process in `DECAY_FITTING_BRIEF.md`, with two specific additions:

- **Compare fit results with vs without distortion cleaning.** Run §7.1 holdout under both conditions. The cleaned fit should produce tighter holdout MAPE — if it doesn't, thresholds need re-tuning or the reference list needs review.
- **Compare `A` parameter values.** Cleaned-fit `A` should be lower than uncleaned-fit `A` for every segment. If not, distortion in dealer-postcode sectors hasn't been adequately controlled.

---

## Sign-off and re-fit cadence

- **Stop 1A (new):** Reference list reviewed and confirmed before Step 1 runs
- **Stop 2 (existing, repurposed):** Statistical smoothing flags reviewed and treatment confirmed before fit proceeds
- **Annual review:** Reference list refreshed alongside the standard fit cadence
- **Ad-hoc trigger:** Reference list updated whenever network changes (new dealer openings, manufacturer site changes) or whenever validation surfaces a new anomaly

---

## Summary

Given aggregate registration counts as the only available data:

1. Maintain a known-address reference list (factories, HQs, dealers, leasing company HQs, press fleet operators)
2. Apply two treatments: Delete (no-buyer sectors) or Cap at brand average (mixed-buyer sectors)
3. Run Buy-Rate and Market-Share statistical smoothing to catch unknown distortions
4. Tune thresholds during Phase 3 holdout validation; tighter for high-volume brands, looser for McLaren
5. Investigate every flagged sector individually for McLaren given low volumes
6. Accept the known limitations — slight downward bias on `A`, lost volume in deleted sectors, no recovery of redistributed buyer signal

The workflow is what's possible given the data. It's defensible, transparent, used by commercial network analysis providers, and runs as part of Phase 3 session 1 cleaning. It would be improved by record-level metadata if that ever becomes available, but doesn't depend on it.
