# Decay Fit Report

Generated: 2026-07-02T19:39:19.330556+00:00

## Summary

This fit uses the completed de-distorted registrations, sector wealth composite, and local GraphHopper road drive-time matrix. Segment modes are included so SUV / Upper GT / Upper Supercar can be used for new-product allocation with wider uncertainty.

## Segment Results

| Segment | Fit mode | Units | Active sectors | k (min) | k 5-95% | Fit R2 | Holdout R2 | Holdout MAE | Fragile |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| Core Supercar | observed_mclaren | 1154.0 | 673 | 19.2 | 1.0-75.6 | 0.21 | 0.20 | 0.322 | False |
| GT | observed_mclaren | 1978.0 | 1006 | 2.8 | 1.7-3.8 | 0.15 | 0.15 | 0.271 | False |
| Upper GT | competitor_derived | 666.5 | 417 | 5.7 | 1.6-12.1 | 0.08 | 0.06 | 0.373 | True |
| Upper Supercar | competitor_derived | 334.0 | 244 | 10.9 | 2.7-139.6 | 0.10 | 0.07 | 0.430 | True |
| SUV | competitor_derived | 3248.6 | 1313 | 6.8 | 3.1-12.3 | 0.07 | 0.07 | 0.247 | True |

## Validation

- Holdout validation uses repeated sector-level 80/20 splits, fitting on train sectors and scoring brand-share prediction on held-out sectors.
- Bootstrap intervals resample sectors with replacement and refit the curve parameters; the table shows the 5th-95th percentile interval for `k`.
- Low holdout R2 means dealer distance is only one part of brand share; wealth, product cycle, local brand preference, and sparse sector volumes still matter.

## Important Caveats

- New/low-history McLaren segments (`SUV`, `Upper GT`, `Upper Supercar`) are competitor-derived and require national volume assumptions for downstream allocation.
- `Hypercar` is excluded from normal decay fitting because it is allocation-led.
- NI sectors are excluded from GB road-routing fit; NI wealth inputs are present for future opportunity mapping but not direct GB drive-time fitting.

## Outputs

- `config\decay_curves.yaml`
- `config\decay_curves.json`
- `_cache\decay_fit_sector_dataset.parquet`
- `_cache\decay_fit_bins.csv`
