# Decay Output Stress Test

Status: **PASS**

Checks passed: 110
Failures: 0
Warnings: 7

## Warnings

- suv: fit R2 is low; distance is a weak standalone predictor for this segment
- suv: holdout R2 is low; use wider uncertainty downstream
- upper_gt: fit R2 is low; distance is a weak standalone predictor for this segment
- upper_gt: holdout R2 is low; use wider uncertainty downstream
- upper_supercar: fit R2 is low; distance is a weak standalone predictor for this segment
- upper_supercar: holdout R2 is low; use wider uncertainty downstream
- Some GB drive-times exceed 24 hours; likely remote/island routing edge cases

## Passed Checks

- Required output exists and is non-empty: `config\decay_curves.json`
- Required output exists and is non-empty: `config\decay_curves.yaml`
- Required output exists and is non-empty: `DECAY_FIT_REPORT.md`
- Required output exists and is non-empty: `_cache\decay_fit_sector_dataset.parquet`
- Required output exists and is non-empty: `_cache\decay_fit_bins.csv`
- Required output exists and is non-empty: `_cache\dealer_drive_time_matrix.parquet`
- Required output exists and is non-empty: `_cache\competitor_drive_time_matrix.parquet`
- Required output exists and is non-empty: `_cache\mclaren_drive_time_matrix.parquet`
- Required output exists and is non-empty: `_cache\sector_wealth_composite.parquet`
- Curve config contains exactly the expected five normal-fit segments
- Hypercar is explicitly excluded from normal decay fitting
- core_supercar: fit_status is ok
- core_supercar: `A` is finite and positive
- core_supercar: `k` is finite and positive
- core_supercar: `C` is finite and positive
- core_supercar: fit R2 is within [0, 1]
- core_supercar: weighted MAE is within [0, 1]
- core_supercar: all 30 holdout repeats completed
- core_supercar: all 100 bootstrap repeats completed
- core_supercar: holdout MAE is within [0, 1]
- core_supercar: k bootstrap interval is ordered
- core_supercar: observed McLaren segment does not require a volume assumption
- core_supercar: observed McLaren segment is not marked fragile
- gt: fit_status is ok
- gt: `A` is finite and positive
- gt: `k` is finite and positive
- gt: `C` is finite and positive
- gt: fit R2 is within [0, 1]
- gt: weighted MAE is within [0, 1]
- gt: all 30 holdout repeats completed
- gt: all 100 bootstrap repeats completed
- gt: holdout MAE is within [0, 1]
- gt: k bootstrap interval is ordered
- gt: observed McLaren segment does not require a volume assumption
- gt: observed McLaren segment is not marked fragile
- suv: fit_status is ok
- suv: `A` is finite and positive
- suv: `k` is finite and positive
- suv: `C` is finite and positive
- suv: fit R2 is within [0, 1]
- suv: weighted MAE is within [0, 1]
- suv: all 30 holdout repeats completed
- suv: all 100 bootstrap repeats completed
- suv: holdout MAE is within [0, 1]
- suv: k bootstrap interval is ordered
- suv: competitor-derived segment requires a volume assumption
- suv: competitor-derived segment is marked fragile
- upper_gt: fit_status is ok
- upper_gt: `A` is finite and positive
- upper_gt: `k` is finite and positive
- upper_gt: `C` is finite and positive
- upper_gt: fit R2 is within [0, 1]
- upper_gt: weighted MAE is within [0, 1]
- upper_gt: all 30 holdout repeats completed
- upper_gt: all 100 bootstrap repeats completed
- upper_gt: holdout MAE is within [0, 1]
- upper_gt: k bootstrap interval is ordered
- upper_gt: competitor-derived segment requires a volume assumption
- upper_gt: competitor-derived segment is marked fragile
- upper_supercar: fit_status is ok
- upper_supercar: `A` is finite and positive
- upper_supercar: `k` is finite and positive
- upper_supercar: `C` is finite and positive
- upper_supercar: fit R2 is within [0, 1]
- upper_supercar: weighted MAE is within [0, 1]
- upper_supercar: all 30 holdout repeats completed
- upper_supercar: all 100 bootstrap repeats completed
- upper_supercar: holdout MAE is within [0, 1]
- upper_supercar: k bootstrap interval is ordered
- upper_supercar: competitor-derived segment requires a volume assumption
- upper_supercar: competitor-derived segment is marked fragile
- Fit dataset has all required prediction columns
- Fit dataset required columns contain no nulls
- All brand drive-times are non-negative
- All fit rows have positive segment sector volume
- All fit rows have non-negative brand volume
- Fit dataset has no duplicate segment-sector-brand rows
- Actual brand shares sum to 1.0 within each segment-sector
- National brand shares sum to 1.0 within each segment
- Fit bins cover every fitted segment
- Each segment has at least 10 drive-time bins
- Every drive-time bin has sector observations
- Drive-time matrix equals competitor + McLaren split matrices
- Drive-time matrix has no duplicate dealer-sector rows
- Drive-time null route rate is below 1% (0.065%)
- Drive-time matrix contains 71 routable dealers
- Drive-time matrix contains 10,847 GB-routable sectors
- All non-null drive-times are non-negative
- Wealth composite has sector and score columns
- Wealth composite score coverage is above 95% (98.31%)
- core_supercar: prediction shares are finite for sample sectors
- core_supercar: prediction shares are bounded in [0, 1]
- core_supercar: prediction shares sum to 1.0
- core_supercar: closer dealer improves or preserves predicted brand share
- gt: prediction shares are finite for sample sectors
- gt: prediction shares are bounded in [0, 1]
- gt: prediction shares sum to 1.0
- gt: closer dealer improves or preserves predicted brand share
- upper_gt: prediction shares are finite for sample sectors
- upper_gt: prediction shares are bounded in [0, 1]
- upper_gt: prediction shares sum to 1.0
- upper_gt: closer dealer improves or preserves predicted brand share
- upper_supercar: prediction shares are finite for sample sectors
- upper_supercar: prediction shares are bounded in [0, 1]
- upper_supercar: prediction shares sum to 1.0
- upper_supercar: closer dealer improves or preserves predicted brand share
- suv: prediction shares are finite for sample sectors
- suv: prediction shares are bounded in [0, 1]
- suv: prediction shares sum to 1.0
- suv: closer dealer improves or preserves predicted brand share
