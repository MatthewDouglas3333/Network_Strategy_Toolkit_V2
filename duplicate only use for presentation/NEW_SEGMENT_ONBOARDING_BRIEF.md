# New-Segment Onboarding Brief

**Purpose:** Defines how the decay-based toolkit handles McLaren launching into a segment for which no McLaren registration history exists. Covers the full lifecycle from pre-launch indicative planning through to fitted McLaren-aware curves once real data accumulates.

**Date:** 2 May 2026
**Companion to:** `DECAY_FITTING_BRIEF.md`, `NETWORK_STRATEGY_METHODOLOGY.md`, `GUIDE.md`
**Status:** Phase 5+ extension — design now, action when first new segment is committed

---

## Why this brief exists

The Phase 3 decay fit produces `k`, `A`, `C` parameters per **existing** segment (Sports, Super, GT, Ultimate). Each per-segment curve is fitted from observed sector × dealer × registration data across the in-scope competitor set.

Future product launches will create segments where this approach breaks down on day one because:

- No McLaren registration history exists in the new segment → can't fit McLaren's share behaviour directly
- The competitor set may differ from existing segments → different brand mix, different `A` ceiling
- Buyer behaviour may differ → drive-time sensitivity (the `k` value) likely differs from existing McLaren segments

This brief defines a defensible workflow for projecting volume in new segments before McLaren-specific data exists, and a transition path to a fully fitted curve once it does.

The SUV is the most discussed near-term example, but the workflow applies equally to any new segment McLaren commits to — Grand Tourer evolutions, hybrid-only segments, fully-electric performance segments, or anything else not represented in the current fit.

---

## The three-stage lifecycle

Every new segment moves through the same three stages. Each stage has a defined input set, projection method, confidence treatment, and exit trigger to the next stage.

### Stage 0 — Pre-launch (borrowed-curve mode)

**Trigger:** McLaren commits to launching in a new segment, no registrations yet exist.

**What's available:**
- Competitor registrations for the segment (e.g. for SUV: Urus, DBX, Bentayga, Purosangue, Cullinan)
- Competitor dealer drive-times (already in the toolkit's drive-time matrix)
- Wealth composite per sector (segment-agnostic, already built)
- A planning-team estimate of total UK volume for the new McLaren product

**What's missing:**
- McLaren registrations in the new segment (none exist)
- McLaren-specific `A` ceiling (brand-specific share-at-zero-distance behaviour)

**Method:**
1. Define the in-segment competitor set for the new segment (decision required — see §3 below)
2. Fit `k`, `A`, `C` from competitor data only, using the same procedure as the primary §6 fit in `DECAY_FITTING_BRIEF.md`
3. Apply the fitted curve to McLaren's planned dealer network for the new product
4. Wealth composite stays as-is — it's a sector property, not segment-specific
5. Total UK segment volume is the user-supplied planning input
6. Distribute UK volume across sectors using wealth composite × McLaren competitive position

**Confidence treatment:**
- All Stage 0 projections carry a **borrowed-curve flag** in scenario outputs
- CIs are widened by a fixed factor (recommend +50% on the §6 bootstrap CIs as starting position; tune per segment based on competitor-set fit quality)
- A volume-input flag is also surfaced — every projection is conditional on the supplied UK total
- A standard sensitivity table accompanies every Stage 0 projection: ±10%, ±20%, ±30% on the UK volume input, showing how sector-level projections move

**Exit trigger:** McLaren launches and accumulates registrations in the new segment. Move to Stage 1.

---

### Stage 1 — Early data (borrowed-curve held, monitored)

**Trigger:** McLaren has launched in the new segment and ≥6 months of registrations exist, but data is too thin for a McLaren-specific fit.

**What changes from Stage 0:**
- Real McLaren registration data exists, but is too sparse for reliable per-sector fitting
- Data is used for **monitoring**, not refitting
- Borrowed curve from Stage 0 remains the active model

**Method:**
1. Continue using the Stage 0 borrowed curve for projections
2. Each month, compare predicted vs observed McLaren registrations at the regional level (ITL2 or aggregate national)
3. Compute and track a "borrowed-curve fit quality" metric — e.g. mean absolute percentage error at regional aggregate
4. If the metric exceeds a tolerance threshold (recommend ±25% regional MAPE), trigger an early advisory in scenario outputs: *"Borrowed curve is materially mis-predicting observed data — interpret outputs with caution"*

**Confidence treatment:**
- Borrowed-curve flag remains active
- If monitoring metric breaches tolerance: add a **monitoring-breach flag** alongside the borrowed-curve flag

**Exit trigger:** Either (a) ≥12 months of McLaren data accumulated AND ≥N sector-observations meeting the §6 minimum-density threshold, or (b) monitoring metric is consistently in tolerance for 6 consecutive months — whichever comes first. Move to Stage 2.

---

### Stage 2 — Fitted curve (McLaren-aware)

**Trigger:** Sufficient McLaren registration data accumulated to fit a McLaren-aware curve directly.

**Method:**
1. Re-run the §6 fit including McLaren registrations alongside competitor registrations for the new segment
2. Validate per §7 — holdout, regional sanity, sensitivity bracket
3. If validation passes, replace the borrowed curve with the fitted curve in `decay_curves.yaml`
4. Drop borrowed-curve flag, drop volume-input flag (UK total is now derived from observed McLaren data + cycle index, not user-supplied)

**Confidence treatment:**
- Standard treatment as for existing segments — no special flags
- Fragility flags from §7 still apply if the new segment has thin data in specific regions

**Maintenance:** The new segment is now part of the standard re-fit cadence (annual, or on meaningful network change).

---

## Decision points required for each new segment

When a new segment is committed, the following decisions must be made and recorded in the segment's onboarding record before Stage 0 fitting can begin.

### Decision A — Competitor set definition

The choice of competitor set materially affects the fitted curve. For each new segment, document:
- Which brands and which models are in-segment
- Which are excluded and why (consistency with the §1C exclusion logic in `DECAY_FITTING_BRIEF.md`)
- Whether non-luxury competitors should be included if they overlap on price (e.g. for SUV, do you include performance-trim mainstream SUVs?)

**Default rule:** include only direct luxury/supercar competitors at comparable price points. Document any deviations.

### Decision B — Wealth composite re-weighting

The existing wealth composite (0.50 Land Registry / 0.35 Band H / 0.15 income) was tuned for current segments. For new segments where buyer demographics may differ, consider whether the weighting should be revisited.

**Worked examples:**
- **SUV** — buyer base may extend beyond ultra-HNW into higher-volume HNW. Land Registry weight may want softening, income weight raising. Test per §7-style sensitivity.
- **Fully electric performance** — geography of EV adoption may matter alongside wealth. Consider auxiliary signal (charging infrastructure density, EV registrations per sector).

**Default rule:** start with the existing composite. Run the Stage 0 fit twice — once with default weights, once with a candidate alternative — and pick whichever produces tighter CIs and better holdout performance against competitor data.

### Decision C — UK volume input source

For Stage 0, who supplies the UK total and what's it based on?

**Options:**
1. Commercial team forecast (planning input)
2. Implied from competitor segment volume × planned McLaren market share assumption
3. Bottom-up from confirmed orders / reservations if available pre-launch

**Default rule:** record the source explicitly in scenario outputs. The Stage 0 sensitivity table around ±20% covers reasonable uncertainty regardless of source.

### Decision D — Borrowed-curve CI inflation factor

The +50% CI widening recommended above is a starting position. For segments where the competitor set is small or geographically clustered, more inflation may be needed.

**Default rule:** start at +50%. If competitor data fails the §7.1 holdout (predicting held-out competitor sectors), inflate further until holdout MAPE is recovered.

### Decision E — Stage 1 → Stage 2 trigger thresholds

Define explicitly for each segment:
- Minimum months of McLaren data
- Minimum sector-observation density required (sectors with ≥1 registration)
- Tolerance threshold on monitoring metric

**Default rule:** 12 months, ≥X sectors with ≥1 registration (X to be set per segment based on expected volume), ±25% regional MAPE tolerance.

---

## Worked example: SUV

Provided as a concrete reference. Numbers illustrative.

**Decision A — competitor set:** Lamborghini Urus, Aston Martin DBX, Bentley Bentayga, Ferrari Purosangue, Rolls-Royce Cullinan. Exclude Porsche Cayenne (out of segment per existing §1C exclusion). Exclude AMG SUVs (out of segment per existing §1C exclusion).

**Decision B — wealth composite:** Start with default (0.50 / 0.35 / 0.15). Test sensitivity given SUV buyers may skew slightly less ultra-HNW.

**Decision C — UK volume:** Commercial team forecast at launch (e.g. illustrative ~500 units/year UK), with sensitivity at ±20%.

**Decision D — CI inflation:** +50% on bootstrap CIs from competitor-only fit.

**Decision E — Stage 1 → Stage 2 trigger:** 12 months post-launch, ≥150 sectors with ≥1 McLaren SUV registration, regional MAPE within ±25%.

**Stage 0 expected behaviour:**
- `k` likely higher (faster decay) than McLaren Sports/Super — SUV buyers are more drive-time-sensitive than supercar buyers
- `A` ceiling fitted from Urus/DBX/Bentayga data — implicit assumption that McLaren SUV will pull comparable share at zero drive-time
- Geographic distribution will favour SUV-receptive sectors — typically slightly broader than current McLaren concentration (more affluent suburban, less central-urban)

**Stage 0 outputs flagged with:**
- `Borrowed curve from competitor SUV data — McLaren-specific fit not yet possible`
- `UK volume input: [commercial forecast, 500 units/year, ±20% sensitivity attached]`
- `Recommended use: indicative network planning only. Re-fit on real data after 12 months.`

---

## Toolkit integration

The new-segment workflow requires the following additions to the post-rebuild toolkit. None of these are critical-path for the Phase 3 / Phase 4 work — they're a Phase 5+ extension.

### Code changes

**`decay_model.py`** — extend to support per-segment metadata:
- `segment_status` field: `fitted` | `borrowed` | `monitoring`
- `ci_inflation_factor` field: applied at scenario-output time
- `volume_input_source` field: surfaces in outputs as a flag

**`network_strategy_service.py`** — extend output formatting:
- Surface borrowed-curve flag, monitoring-breach flag, volume-input flag in scenario summaries
- Attach sensitivity table to any Stage 0 projection automatically

**New module `segment_onboarding.py`:**
- `add_new_segment(segment_id, competitor_set, decisions)` — runs Stage 0 fit, writes to `decay_curves.yaml` with appropriate flags
- `monitor_segment(segment_id, observed_data)` — Stage 1 monitoring metric calculation
- `promote_segment(segment_id)` — Stage 1 → Stage 2 transition, refit, validation, replace curve

### Config additions

**`decay_curves.yaml`** — add per-segment metadata block:
```yaml
segments:
  suv:
    status: borrowed     # fitted | borrowed | monitoring
    k: <fitted_value>
    A: <fitted_value>
    C: <fitted_value>
    ci_inflation: 0.50
    competitor_set: [urus, dbx, bentayga, purosangue, cullinan]
    volume_input_source: commercial_forecast
    fitted_from: competitor_only
    last_fit_date: 2026-MM-DD
    promotion_criteria:
      months_data: 12
      min_sectors: 150
      mape_tolerance: 0.25
```

### Documentation additions

**`NETWORK_STRATEGY_METHODOLOGY.md`** — add §11 covering the lifecycle.
**`GUIDE.md`** — add stakeholder-facing section explaining why new-segment confidence is lower and how it tightens over time.

---

## Sign-off and re-fit cadence

Each new segment goes through the same sign-off pattern as the original Phase 3 fit:

- **Stop A** — competitor set and decisions A–E reviewed and signed off before Stage 0 fitting begins
- **Stop B** — Stage 0 fit and validation report reviewed before borrowed curve goes live
- **Stop C** — Stage 1 → Stage 2 promotion reviewed before fitted curve replaces borrowed curve

Stage 1 monitoring metric is reviewed at the standard re-fit cadence (annual), or sooner if the monitoring-breach flag activates.

---

## Honest limits of the approach

Worth being explicit about what this workflow can and can't do.

**It can:**
- Give you defensible, documented projections for new segments before any McLaren data exists
- Surface uncertainty transparently rather than hiding it behind a single point estimate
- Transition cleanly to a McLaren-aware fit once data accumulates
- Handle multiple new segments concurrently using the same lifecycle

**It can't:**
- Predict McLaren's brand pull at zero drive-time in a segment where McLaren has never operated. The `A` ceiling is the most fragile parameter and is borrowed from competitors. Real-world reception may differ — better or worse — by amounts the model can't anticipate.
- Tell you the right total UK volume for a new segment. That remains a commercial planning input.
- Substitute for direct buyer research. The model assumes geographic decay behaviour transfers from competitor SUV buyers (or whatever segment) to McLaren SUV buyers. If McLaren's product attracts a meaningfully different buyer profile, the curve will be wrong until Stage 2 data corrects it.
- Operate without the Stage 0 decisions A–E. Skipping these produces apparent precision without genuine grounding.

The model gives confidence-flagged answers. It does not give certainty.

---

## Summary

For each new McLaren segment:

1. Make decisions A–E and record them
2. Stage 0 — fit borrowed curve from competitor data, surface with flags and sensitivity table, use for indicative planning only
3. Stage 1 — hold borrowed curve, monitor predicted vs observed monthly, watch for breach
4. Stage 2 — refit on McLaren data once thresholds are met, validate, replace borrowed curve, drop flags

The workflow is deliberately conservative: defensible numbers with honest uncertainty in the early stages, full integration into the standard model once data justifies it. No over-claiming, no hidden assumptions, no point estimates without sensitivity ranges.

This is a Phase 5+ extension — design now, action when the first new segment is committed.
