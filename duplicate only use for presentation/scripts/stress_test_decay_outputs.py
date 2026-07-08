"""Stress-test decay-model outputs for schema, consistency, and prediction behavior."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "_cache"
CONFIG = ROOT / "config"

CURVES_JSON = CONFIG / "decay_curves.json"
CURVES_YAML = CONFIG / "decay_curves.yaml"
REPORT = ROOT / "DECAY_FIT_REPORT.md"
FIT_DATA = CACHE / "decay_fit_sector_dataset.parquet"
FIT_BINS = CACHE / "decay_fit_bins.csv"
DRIVE_MATRIX = CACHE / "dealer_drive_time_matrix.parquet"
COMPETITOR_MATRIX = CACHE / "competitor_drive_time_matrix.parquet"
MCLAREN_MATRIX = CACHE / "mclaren_drive_time_matrix.parquet"
WEALTH = CACHE / "sector_wealth_composite.parquet"
STRESS_REPORT = ROOT / "DECAY_OUTPUT_STRESS_TEST.md"

EXPECTED_SEGMENTS = {"core_supercar", "gt", "upper_gt", "upper_supercar", "suv"}
OBSERVED_SEGMENTS = {"core_supercar", "gt"}
COMPETITOR_DERIVED_SEGMENTS = {"upper_gt", "upper_supercar", "suv"}


class CheckLog:
    def __init__(self) -> None:
        self.failures: list[str] = []
        self.warnings: list[str] = []
        self.passes: list[str] = []

    def require(self, condition: bool, message: str) -> None:
        if condition:
            self.passes.append(message)
        else:
            self.failures.append(message)

    def warn_if(self, condition: bool, message: str) -> None:
        if condition:
            self.warnings.append(message)


def is_finite_positive(value) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(float(value)) and float(value) > 0


def predict_share(distance: np.ndarray, base_share: np.ndarray, params: np.ndarray) -> np.ndarray:
    access = params[2] + params[0] * np.exp(-distance / params[1])
    attract = access * base_share.reshape(1, -1)
    return attract / np.maximum(attract.sum(axis=1, keepdims=True), 1e-12)


def validate_files(log: CheckLog) -> dict:
    required = [CURVES_JSON, CURVES_YAML, REPORT, FIT_DATA, FIT_BINS, DRIVE_MATRIX, COMPETITOR_MATRIX, MCLAREN_MATRIX, WEALTH]
    for path in required:
        log.require(path.exists() and path.stat().st_size > 0, f"Required output exists and is non-empty: `{path.relative_to(ROOT)}`")
    if not CURVES_JSON.exists():
        return {}
    with CURVES_JSON.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def validate_curves(log: CheckLog, curves: dict) -> None:
    segments = curves.get("segments", {})
    log.require(set(segments) == EXPECTED_SEGMENTS, "Curve config contains exactly the expected five normal-fit segments")
    log.require(curves.get("hypercar", {}).get("excluded") is True, "Hypercar is explicitly excluded from normal decay fitting")

    for key in sorted(EXPECTED_SEGMENTS):
        seg = segments.get(key, {})
        log.require(seg.get("fit_status") == "ok", f"{key}: fit_status is ok")
        for param in ["A", "k", "C"]:
            log.require(is_finite_positive(seg.get(param)), f"{key}: `{param}` is finite and positive")
        log.require(0 <= float(seg.get("r_squared", -1)) <= 1, f"{key}: fit R2 is within [0, 1]")
        log.require(0 <= float(seg.get("weighted_mae", -1)) <= 1, f"{key}: weighted MAE is within [0, 1]")
        validation = seg.get("validation", {})
        log.require(validation.get("holdout_repeats") == 30, f"{key}: all 30 holdout repeats completed")
        log.require(validation.get("bootstrap_repeats") == 100, f"{key}: all 100 bootstrap repeats completed")
        log.require(0 <= float(validation.get("holdout_mean_mae", -1)) <= 1, f"{key}: holdout MAE is within [0, 1]")
        ci = validation.get("bootstrap_ci", {}).get("k", {})
        log.require(ci.get("p05", 0) <= ci.get("p50", -1) <= ci.get("p95", -2), f"{key}: k bootstrap interval is ordered")
        if key in OBSERVED_SEGMENTS:
            log.require(seg.get("requires_volume_assumption") is False, f"{key}: observed McLaren segment does not require a volume assumption")
            log.require(seg.get("fragile") is False, f"{key}: observed McLaren segment is not marked fragile")
        if key in COMPETITOR_DERIVED_SEGMENTS:
            log.require(seg.get("requires_volume_assumption") is True, f"{key}: competitor-derived segment requires a volume assumption")
            log.require(seg.get("fragile") is True, f"{key}: competitor-derived segment is marked fragile")
        log.warn_if(float(seg.get("r_squared", 1)) < 0.15, f"{key}: fit R2 is low; distance is a weak standalone predictor for this segment")
        log.warn_if(float(validation.get("holdout_mean_r_squared", 1)) < 0.15, f"{key}: holdout R2 is low; use wider uncertainty downstream")


def validate_fit_dataset(log: CheckLog) -> pd.DataFrame:
    ds = pd.read_parquet(FIT_DATA)
    required_cols = {
        "sector", "segment", "brand", "actual_segment_units", "actual_brand_units",
        "national_brand_share", "brand_drive_time_min", "actual_brand_share", "fit_mode",
    }
    log.require(required_cols.issubset(ds.columns), "Fit dataset has all required prediction columns")
    log.require(not ds[list(required_cols)].isna().any().any(), "Fit dataset required columns contain no nulls")
    log.require((ds["brand_drive_time_min"] >= 0).all(), "All brand drive-times are non-negative")
    log.require((ds["actual_segment_units"] > 0).all(), "All fit rows have positive segment sector volume")
    log.require((ds["actual_brand_units"] >= 0).all(), "All fit rows have non-negative brand volume")
    log.require(ds.duplicated(["segment", "sector", "brand"]).sum() == 0, "Fit dataset has no duplicate segment-sector-brand rows")

    share_sums = ds.groupby(["segment", "sector"])["actual_brand_share"].sum()
    log.require(np.allclose(share_sums.to_numpy(), 1.0, atol=1e-9), "Actual brand shares sum to 1.0 within each segment-sector")
    base_sums = ds[["segment", "brand", "national_brand_share"]].drop_duplicates().groupby("segment")["national_brand_share"].sum()
    log.require(np.allclose(base_sums.to_numpy(), 1.0, atol=1e-9), "National brand shares sum to 1.0 within each segment")
    return ds


def validate_bins(log: CheckLog) -> None:
    bins = pd.read_csv(FIT_BINS)
    log.require(set(bins["segment"].unique()) == {"Core Supercar", "GT", "Upper GT", "Upper Supercar", "SUV"}, "Fit bins cover every fitted segment")
    log.require((bins.groupby("segment").size() >= 10).all(), "Each segment has at least 10 drive-time bins")
    log.require((bins["sector_count"] > 0).all(), "Every drive-time bin has sector observations")


def validate_drive_matrix(log: CheckLog) -> None:
    matrix = pd.read_parquet(DRIVE_MATRIX)
    competitor = pd.read_parquet(COMPETITOR_MATRIX)
    mclaren = pd.read_parquet(MCLAREN_MATRIX)
    log.require(len(matrix) == len(competitor) + len(mclaren), "Drive-time matrix equals competitor + McLaren split matrices")
    log.require(matrix.duplicated(["site_code", "sector"]).sum() == 0, "Drive-time matrix has no duplicate dealer-sector rows")
    null_rate = matrix["drive_time_min"].isna().mean()
    log.require(null_rate < 0.01, f"Drive-time null route rate is below 1% ({null_rate:.3%})")
    log.require(matrix["site_code"].nunique() == 71, "Drive-time matrix contains 71 routable dealers")
    log.require(matrix["sector"].nunique() == 10847, "Drive-time matrix contains 10,847 GB-routable sectors")
    log.require((matrix["drive_time_min"].dropna() >= 0).all(), "All non-null drive-times are non-negative")
    log.warn_if(matrix["drive_time_min"].max() > 24 * 60, "Some GB drive-times exceed 24 hours; likely remote/island routing edge cases")


def validate_wealth(log: CheckLog) -> None:
    wealth = pd.read_parquet(WEALTH)
    log.require("sector" in wealth.columns and "wealth_composite_norm" in wealth.columns, "Wealth composite has sector and score columns")
    usable = wealth["wealth_composite_norm"].notna().mean()
    log.require(usable > 0.95, f"Wealth composite score coverage is above 95% ({usable:.2%})")
    duplicates = int(wealth.duplicated("sector").sum())
    log.warn_if(duplicates > 0, f"Wealth composite contains {duplicates} duplicate sector rows; fitter de-duplicates before use")


def validate_prediction_behavior(log: CheckLog, curves: dict, ds: pd.DataFrame) -> None:
    for key, seg in curves.get("segments", {}).items():
        label = seg["label"]
        sample = ds[ds["segment"] == label].head(500)
        brands = sample[["brand", "national_brand_share"]].drop_duplicates().sort_values("brand")
        distances = sample.pivot(index="sector", columns="brand", values="brand_drive_time_min")[brands["brand"]].head(100).to_numpy(float)
        base_share = brands["national_brand_share"].to_numpy(float)
        params = np.array([seg["A"], seg["k"], seg["C"]], dtype=float)
        pred = predict_share(distances, base_share, params)
        log.require(np.isfinite(pred).all(), f"{key}: prediction shares are finite for sample sectors")
        log.require((pred >= 0).all() and (pred <= 1).all(), f"{key}: prediction shares are bounded in [0, 1]")
        log.require(np.allclose(pred.sum(axis=1), 1.0, atol=1e-9), f"{key}: prediction shares sum to 1.0")

        near = np.array([[10.0] + [60.0] * (len(base_share) - 1)])
        far = np.array([[90.0] + [60.0] * (len(base_share) - 1)])
        near_share = predict_share(near, base_share, params)[0, 0]
        far_share = predict_share(far, base_share, params)[0, 0]
        log.require(near_share >= far_share, f"{key}: closer dealer improves or preserves predicted brand share")


def write_report(log: CheckLog) -> None:
    status = "PASS" if not log.failures else "FAIL"
    lines = [
        "# Decay Output Stress Test",
        "",
        f"Status: **{status}**",
        "",
        f"Checks passed: {len(log.passes)}",
        f"Failures: {len(log.failures)}",
        f"Warnings: {len(log.warnings)}",
        "",
    ]
    if log.failures:
        lines.extend(["## Failures", ""])
        lines.extend(f"- {item}" for item in log.failures)
        lines.append("")
    if log.warnings:
        lines.extend(["## Warnings", ""])
        lines.extend(f"- {item}" for item in log.warnings)
        lines.append("")
    lines.extend(["## Passed Checks", ""])
    lines.extend(f"- {item}" for item in log.passes)
    STRESS_REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    log = CheckLog()
    curves = validate_files(log)
    if curves:
        validate_curves(log, curves)
        ds = validate_fit_dataset(log)
        validate_bins(log)
        validate_drive_matrix(log)
        validate_wealth(log)
        validate_prediction_behavior(log, curves, ds)
    write_report(log)
    print(f"stress_status={'PASS' if not log.failures else 'FAIL'}")
    print(f"passes={len(log.passes)} warnings={len(log.warnings)} failures={len(log.failures)}")
    if log.failures:
        for failure in log.failures:
            print(f"FAIL: {failure}")
        raise SystemExit(1)
    for warning in log.warnings:
        print(f"WARN: {warning}")
    print(f"wrote {STRESS_REPORT}")


if __name__ == "__main__":
    main()
