# Read First — What Happens After Data Sourcing

**Purpose:** A plain-English walkthrough of what happens once both you and Claude finish the data work. Read this before opening the more detailed action plan.

**Date:** 1 May 2026 (status section updated 7 July 2026 — first app integration complete; browser/commercial QA next)
**Companion to:** `START_HERE.md` (current state and next pickup point), `ACTION_PLAN_PHASES.md` (the full phased plan), `DECAY_FITTING_BRIEF.md` (the executable spec), `DISTORTION_REMOVAL_BRIEF.md` (de-distortion — IMPLEMENTED)

---

## The state when sourcing finishes

Both data tracks complete:

**Your side has supplied:**
- McLaren network changes since 2022 (the 3–4 cases)
- Monthly UK-total McLaren registrations 2014–current
- Sector-level pre/post volumes for each backtest case
- Service Only point locations (2 McLaren, 1 Ferrari)
- Any internal copies of public datasets you discovered McLaren already holds (ONSPD, ONS data, etc)

**Claude's side has produced:**
- VOA Council Tax Band H data (England + Wales + Scotland)
- ONS MSOA net household income
- Land Registry Price Paid file (last 10 years)
- LA-level UK HPI for indexation
- ONSPD geographic lookups
- The competitor deltas file (Jan 2022 onward dealer changes for Ferrari, Lamborghini, Aston Martin, Bentley, Rolls-Royce)

All of these land in the data environment Claude can access. The brief's §3.1 inputs table is now actually populated with real files rather than placeholders.

---

## What happens next — Phase 3 starts

Phase 3 is execution. Concretely it splits across three working sessions, each with a defined output and a sign-off Stop point.

### Session 1 — Cleaning and competitor matrix

Claude opens an agentic session, reads the integrated brief, and runs §4 (data cleaning) end-to-end:

1. Load the registrations file, apply the in-segment filter, apply the Issue 1C brand exclusions (drop AMG, Ford, Maserati, all Porsche), log volume totals at each stage for sanity
2. **Halt at Stop 1** — present the researched HQ postcode table for your sign-off. You review, confirm or amend, the cleaning proceeds
3. Run statistical-outlier detection for each in-scope brand (any sector holding >5% of a brand's UK total in any year)
4. **Halt at Stop 2** — present flagged sectors. You mark keep / exclude / investigate per row. Cleaning completes
5. Build the competitor drive-time matrix (~50–60 in-scope dealers × ~9,500 sectors using population-weighted centroids; ~10 minutes on Graphhopper warm)
6. Apply the deltas file for time-varying entries on affected sectors

**End of session 1:** cleaned registrations cache + competitor drive-time matrix on disk. You have everything needed to compute share and accessibility.

### Session 2 — Wealth composite construction

Probably the longest single session because of the data plumbing:

1. Process VOA / Scottish Assessors Band H data, join LSOA → sector via ONSPD weighted by household count, produce `sector_band_h.parquet` (with within-nation normalisation per Issue 2 Decision I)
2. Process ONS MSOA income, join MSOA → sector, produce `sector_msoa_income.parquet` (UK-wide normalisation)
3. Process Land Registry transactions:
   - Filter to last 10 years
   - Index each transaction's price using LA-level UK HPI to today's value
   - Assign to band (£1–2m / £2–4m / £4m+)
   - Aggregate per sector with weights 1/2/4
   - Apply the 20-transaction low-volume fallback
   - Produce `sector_land_reg_score.parquet`
4. Combine into composite per Decision F (0.50 LR / 0.35 Band H / 0.15 income). Produce `sector_wealth_composite.parquet`
5. **Halt at Stop 3** — present the composite distribution:
   - Per-sector heatmap of the composite
   - Component contributions (which sectors are dominated by which signal)
   - Low-volume fallback geography (which sectors hit it — should mostly be rural Scotland and parts of rural Wales)
   - Within-nation Band H sanity check (Scottish sectors ranking sensibly within Scotland)
   - You spot-check for anomalies before composite locks

**End of session 2:** wealth composite locked, ready to feed the fit.

### Session 3 — Cycle index, primary fit, validation

The actual analysis. This is where the fitted decay curves emerge:

1. Build cycle index from monthly UK-total registrations, smoothed (4-month centred rolling mean) and normalised to a base period
2. Run the primary fit per segment with block bootstrap by ITL2 region (5,000 replicates) — produces `k`, `A`, `C` per segment with 95% CIs
3. Run §7.1 holdout: predict McLaren sector volumes using the fit, compare across:
   - Composite normalisation (primary)
   - Land-Registry-alone (validation)
   - Band-H-alone (validation)
4. Run §7.2 historical dealer-change validation: cycle-adjust pre/post volumes for each backtest case, predict vs observed
5. Run §7.3 sensitivity checks:
   - Include 2020–2021 data (COVID test)
   - Include HQ/factory sectors (cleaning matters check)
   - Include Issue 1C-excluded brands (segment narrowing matters check)
   - Composite weight bracket
   - Land Registry band weight bracket
6. Run §7.4 regional sanity check (London, Cheshire, Edinburgh, Highlands, Cornwall)
7. Run §7.5 cycle-adjusted primary fit comparison
8. Run §7.6 observational dealer-type check — filter JATO file for SO sites, identify qualifying sectors, plot residuals if any
9. Compile `DECAY_FIT_REPORT.md` covering all of the above
10. **Halt at Stop 4** — present the full report. You accept, reject, or request re-fit with different parameters

**End of session 3:** if you accept, `decay_curves.yaml` and `sector_wealth_composite.parquet` are written to the toolkit's config directory. The decay-fitting work is **complete**.

At this point you have a validated decay model. What you don't yet have is a toolkit that uses it.

---

## Then Phase 4 — Toolkit integration

Separate sessions, more engineering than analysis. This is where the new model becomes usable in the live tool.

### Session 4 — Claude produces integration code

- New `decay_model.py` module that loads the curves config and wealth composite, exposes `competitive_position(sector, segment)` and related functions, handles fragility-flag CI widening
- Diff / patch for `network_strategy_api.py` replacing the existing share calculation with calls to the new module. Removes the old open-point revaluation logic, band-aware shares, and cap-at-baseline rules — all redundant under the smooth decay curve
- Diff / patch for `network_strategy_service.py` for cache loading at toolkit startup and fragility-flag surfacing in scenario outputs
- Test plan with specific scenarios to run after deployment:
  - Known-good baseline projections (sense-check)
  - Removal of an isolated dealer (should produce Net Network Change ≤ 0 cleanly, without cap-at-baseline gymnastics)
  - Addition of a dealer in genuine white space
  - Fragile-segment scenario showing wider CIs

### Sessions 5+ — Your side deploys

- Apply the patches to the live `network_strategy_api.py` and `network_strategy_service.py`
- Run the test plan, confirm projections are sensible
- Decommission the old territory-share code paths once the new model passes tests
- Brief stakeholders on the changes (using talking points in the future-state guide)

---

## Then Phase 5 — Sign-off and handover

Final loose ends, mostly administrative:

- Reconcile the future-state methodology and guide documents against actual deployed behaviour
- Archive `_OLDOLD` versions
- Set re-fit cadence (recommend annual, or on meaningful network change)
- Old documents binned

---

## Realistic time shape

Rough feel for the rhythm — not commitments, just orientation:

| Phase | What it takes | Notes |
|---|---|---|
| **Phase 1 (your confirmations)** | A few hours | If you have the records accessible |
| **Phase 2 (sourcing)** | One focused session for me + one for the deltas file. Variable for you depending on extract effort | Can run partly in parallel with Phase 1 |
| **Phase 3** (three execution sessions, four Stop sign-offs) | Three Claude sessions + four review pauses on your side | Sign-off pauses are the slowest part — don't rush them. Each Stop needs you to actually look at the output and decide |
| **Phase 4** (integration code + deployment) | One Claude session for the code; your team's working week for deployment | Engineering work, not analytical |
| **Phase 5** | Administrative; ongoing | Reconciliation and archive |

---

## The honest critical path

Three things determine how fast this goes once data is in:

1. **How quickly you can do the four Stop sign-offs in Phase 3.** These are the natural pinch points
2. **How long deployment takes on your end in Phase 4.** Depends on your team's bandwidth and your release cadence
3. **Whether validation in Stop 4 requires any re-fit.** Sometimes Stop 4 surfaces "let's adjust X and re-run" — common, not a failure

There's no part of this that's open-ended any more. Every session has a defined output. Every pause has a defined decision. The brief tells the agent exactly what to run. The work has shifted from "design what to do" to "execute what's already designed."

---

## Quick orientation: how the documents fit together

When you sit down to start the next phase, here's what each document is for:

| Document | What it's for | When to read |
|---|---|---|
| **`READ_FIRST.md`** (this file) | Plain-English orientation to what happens after sourcing | First, before anything else |
| **`ACTION_PLAN_PHASES.md`** | The detailed phased plan with owners, data requirements, open items | When planning what to do this week |
| **`DECAY_FITTING_BRIEF.md`** | The executable specification for the analysis | At Phase 3 start; reference throughout execution |
| **`NETWORK_STRATEGY_METHODOLOGY.md`** | Future-state technical methodology (post-rebuild) | Reference; shows what you're heading toward |
| **`GUIDE.md`** | Future-state plain-English walkthrough (post-rebuild) | Reference; for stakeholder briefings |
| **`STARTING_ACTION.md`** | Independent fix to the existing toolkit (open-point cap-at-baseline) | Action whenever convenient — separate from the decay work |
| **`ISSUE_01_...md`** through **`ISSUES_03_TO_07_...md`** | Decision records — the *why* behind every choice | Reference if anyone questions a specific decision |

---

## Where you are right now (updated 7 July 2026)

The analytical build has now moved beyond the earlier sourcing/cleaning state. Read `START_HERE.md` first in any future session.

### Completed and usable

- **Registration de-distortion is complete and signed off.**
  - Script: `data/De-Distortions Registrations Task/run_de_distortion_pass.py`
  - Final annual file: `data/De-Distortions Registrations Task/outputs_de_distortion_FINAL/registrations_cleaned_annual.csv` (use `cleaned_registrations`).
  - Final monthly file: `data/De-Distortions Registrations Task/outputs_de_distortion_FINAL/registrations_cleaned_monthly.csv`.
- **All public wealth inputs are downloaded and processed.**
  - Final composite: `_cache/sector_wealth_composite.parquet`.
  - Cross-border duplicate sectors are now collapsed deterministically in `scripts/build_decay_inputs.py`.
- **GraphHopper drive-times are built using the old app's routing infrastructure, not its old share logic.**
  - Full matrix: `_cache/dealer_drive_time_matrix.parquet`.
  - Competitor split: `_cache/competitor_drive_time_matrix.parquet`.
  - McLaren split: `_cache/mclaren_drive_time_matrix.parquet`.
- **McLaren cycle index is built from the supplied monthly file, using 2017 onward.**
  - Output: `_cache/mclaren_cycle_index.csv`.
- **Segment-mode decay curves are fitted and validated.**
  - Main config: `config/decay_curves.yaml`.
  - JSON equivalent: `config/decay_curves.json`.
  - Report: `DECAY_FIT_REPORT.md`.
- **Output stress testing passes.**
  - Stress script: `scripts/stress_test_decay_outputs.py`.
  - Stress report: `DECAY_OUTPUT_STRESS_TEST.md`.
  - Latest result: 110 checks passed, 0 failures, 7 modelling/geography warnings.
- **First app integration is implemented in the old Flask app shell.**
  - New module: `NETWORK STRATEGY BUILDER_Old/SHARED-CODE/decay_model.py`.
  - Patched API: `NETWORK STRATEGY BUILDER_Old/SHARED-CODE/network_strategy_api.py`.
  - Patched UI wording: Volume Planning and Impact Analysis templates / JS.
  - App integration stress test: `APP_INTEGRATION_STRESS_TEST.md` — 15 checks passed, 0 failures.
  - HTTP smoke test passed for Volume Planning, Impact Analysis, baseline API, and scenario API.

### What the warnings mean

- `SUV`, `Upper GT`, and `Upper Supercar` are competitor-derived / lower-history segments, so they are usable but should carry wider uncertainty and require a national volume assumption.
- Some Shetland `ZE` routes exceed 24 hours. This is a remote-island routing edge case, not a runtime or schema error.

### Next pickup point

The next phase is **browser-level commercial QA and hardening**. Do not rerun de-distortion, wealth building, GraphHopper routing, curve fitting, or first app integration unless a specific issue is found.

Start from `START_HERE.md`, then run the integrated Flask app and test:

- Baseline Volume Planning and Impact Analysis load.
- New Forest removal.
- West London add-dealer scenario.
- London/Kensington/Chelsea/Mayfair sanity checks.
- Remote-sector edge cases.
- SUV / Upper GT / Upper Supercar warning and volume-assumption behaviour.
