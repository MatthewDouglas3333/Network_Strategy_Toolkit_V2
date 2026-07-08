# Start Here — Current Project State

**Last updated:** 2 July 2026

This folder now contains the first working, stress-tested decay-curve build for the Network Strategy rebuild, plus a first integration into the old Flask app shell. Start here in a future session so you do not repeat the registration cleaning, wealth build, GraphHopper routing, curve fit, or first app integration.

---

## What was completed in this session

### 1. Decay input pipeline was built

New build script:

- `scripts/build_decay_inputs.py`

It now builds the main input caches used by the fit:

- `_cache/sector_points.parquet` — postcode-density weighted sector centroids from ONSPD.
- `_cache/sector_geography_bridge.parquet` — sector-to-small-area bridge for wealth aggregation.
- `_cache/dealers_current.parquet` — consolidated McLaren + competitor dealer file with routability and acquisition weights.
- `_cache/mclaren_cycle_index.csv` — McLaren cycle index from the monthly McLaren file, using 2017 onward.
- `_cache/sector_band_h.parquet` — Band H / capital-value wealth component.
- `_cache/sector_msoa_income.parquet` — income / deprivation wealth component.
- `_cache/sector_land_reg_score.parquet` — Land Registry high-value transaction component.
- `_cache/sector_wealth_composite.parquet` — final sector wealth composite.
- `_cache/dealer_drive_time_matrix.parquet` — full dealer-to-sector GraphHopper road drive-time matrix.
- `_cache/competitor_drive_time_matrix.parquet`
- `_cache/mclaren_drive_time_matrix.parquet`

The wealth builder was also patched to de-duplicate England/Scotland border sectors deterministically.

### 2. Old GraphHopper work was reused

The old app folder `NETWORK STRATEGY BUILDER_Old` was used only for its useful GraphHopper infrastructure and routing pattern.

The old territory-share / band-cliff logic was **not** reused.

GraphHopper result:

- `71` routable acquisition dealers.
- `10,847` GB-routable sectors.
- `770,137` dealer-sector rows.
- Route failure rate: `0.065%`.

### 3. Segment-mode strategy was implemented

New segment metadata supports segments with little/no McLaren history:

- `Core Supercar` — observed McLaren fit.
- `GT` — observed McLaren fit.
- `SUV` — competitor-derived fit, requires volume assumption.
- `Upper GT` — competitor-derived fit, requires volume assumption.
- `Upper Supercar` — competitor-derived fit, requires volume assumption.
- `Hypercar` — excluded from normal decay fitting because it is allocation-led.

Main config:

- `config/segment_modes.yaml`

### 4. Decay curves were fitted

New fitter:

- `scripts/fit_decay_curves.py`

Outputs:

- `config/decay_curves.yaml`
- `config/decay_curves.json`
- `DECAY_FIT_REPORT.md`
- `_cache/decay_fit_sector_dataset.parquet`
- `_cache/decay_fit_bins.csv`

The final implementation fits a **competitive brand-share** model, not just demand vs nearest dealer. Predicted shares are bounded between `0` and `1`, and sum to `1.0` within each segment-sector.

### 5. Validation and stress testing were added

Validation inside the fitter:

- `30` repeated sector-level 80/20 holdout validations per segment.
- `100` sector bootstrap refits per segment.
- Bootstrap confidence intervals for `A`, `k`, and `C`.

Separate stress-test script:

- `scripts/stress_test_decay_outputs.py`

Stress-test report:

- `DECAY_OUTPUT_STRESS_TEST.md`

Latest result:

- **PASS**
- `110` checks passed.
- `0` failures.
- `7` warnings.

The warnings are modelling caveats, not runtime/schema errors:

- `SUV`, `Upper GT`, and `Upper Supercar` have low R2 because they are competitor-derived / lower-history segments.
- Some Shetland `ZE` routes exceed 24 hours, which is a real remote-island routing edge case.

### 6. First app integration was completed

New app integration module:

- `NETWORK STRATEGY BUILDER_Old/SHARED-CODE/decay_model.py`

Updated app files:

- `NETWORK STRATEGY BUILDER_Old/SHARED-CODE/network_strategy_api.py`
- `NETWORK STRATEGY BUILDER_Old/FRONTEND/templates/impact_analysis.html`
- `NETWORK STRATEGY BUILDER_Old/FRONTEND/templates/volume_planning.html`
- `NETWORK STRATEGY BUILDER_Old/FRONTEND/static/network_strategy/impact.js`
- `NETWORK STRATEGY BUILDER_Old/FRONTEND/static/network_strategy/volume_planning.js`

What changed:

- Volume Planning now exposes the fitted decay segments and flags competitor-derived segments.
- Impact Analysis now uses the competitive decay model when the fitted outputs are available.
- The old 60/90 territory-share / open-point penalty calculation is bypassed for impact scenarios.
- Baseline is calibrated to the saved UK volume plan, while scenarios use the same calibration so network changes can genuinely increase or reduce projected volume.
- Add-dealer scenarios require live GraphHopper road routing.

App integration stress test:

- `scripts/stress_test_app_integration.py`
- `APP_INTEGRATION_STRESS_TEST.md`
- Latest result: **PASS**, `15` checks passed, `0` failures.

HTTP smoke test also passed for:

- `/network-strategy/volume-planning`
- `/network-strategy/impact-analysis`
- `/network-strategy/api/volume-plan`
- `/network-strategy/api/impact/baseline`
- `/network-strategy/api/impact/scenario`

---

## The files to trust now

Use these as the current source of truth:

- `START_HERE.md` — this page.
- `DECAY_OUTPUT_STRESS_TEST.md` — output QA result.
- `APP_INTEGRATION_STRESS_TEST.md` — app integration QA result.
- `DECAY_FIT_REPORT.md` — fitted curve summary and validation.
- `config/decay_curves.yaml` — main curve config for toolkit integration.
- `config/decay_curves.json` — JSON equivalent of the curve config.
- `_cache/sector_wealth_composite.parquet` — wealth composite consumed by the model.
- `_cache/dealer_drive_time_matrix.parquet` — full GraphHopper drive-time matrix.
- `data/De-Distortions Registrations Task/outputs_de_distortion_FINAL/registrations_cleaned_annual.csv` — cleaned annual registration input; use `cleaned_registrations`.
- `data/De-Distortions Registrations Task/outputs_de_distortion_FINAL/registrations_cleaned_monthly.csv` — cleaned monthly registration input for tighter backtests.

---

## Where to pick up next

The next work is **UI/commercial QA and final hardening**, not more data sourcing or first integration.

Recommended next session prompt:

> Read `START_HERE.md`, `DECAY_FIT_REPORT.md`, `DECAY_OUTPUT_STRESS_TEST.md`, and `APP_INTEGRATION_STRESS_TEST.md`. Do not rerun de-distortion, wealth building, GraphHopper routing, curve fitting, or first app integration unless there is a specific reason. The next task is to run UI/commercial QA on the integrated Flask app: inspect the app in browser, test baseline and scenario workflows, stress London/New Forest/remote-sector cases, verify outputs are commercially sensible, and then harden any UI or model edge cases found.

The likely next deliverables are:

- Browser-level QA notes/screenshots or issue list.
- London/Kensington/Chelsea/Mayfair sanity checks.
- New Forest removal sanity check.
- West London add-dealer sanity check.
- Remote-sector edge-case checks.
- UI hardening for model warnings, competitor-derived segments, and confidence/fragility messaging.

---

## Things not to forget

- `SUV`, `Upper GT`, and `Upper Supercar` are usable but must be labelled as competitor-derived and require a national volume assumption.
- `Hypercar` should not be treated as a normal network curve.
- NI wealth data exists, but NI is not included in the GB GraphHopper road-routing fit.
- Shetland / very remote island routes can be extremely long; this should not crash the model.
- The fitted R2 values are modest because dealer distance is only one part of brand share. This is expected and documented.
- The current output has passed schema, null, duplicate, range, share-sum, and prediction-behaviour stress checks.
- The old app shell now has a first competitive-decay integration, but it still needs browser-level commercial QA before being treated as production-ready.

