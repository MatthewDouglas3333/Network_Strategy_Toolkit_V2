"""Fit segment-level decay curves for the Network Strategy rebuild."""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import least_squares


ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "_cache"
CONFIG = ROOT / "config"
DATA = ROOT / "data"
DISTORTION_FINAL = DATA / "De-Distortions Registrations Task" / "outputs_de_distortion_FINAL"

REGS = DISTORTION_FINAL / "registrations_cleaned_annual.csv"
WEALTH = CACHE / "sector_wealth_composite.parquet"
MATRIX = CACHE / "dealer_drive_time_matrix.parquet"
DEALERS = CACHE / "dealers_current.parquet"
CURVES_JSON = CONFIG / "decay_curves.json"
CURVES_YAML = CONFIG / "decay_curves.yaml"
FIT_DATA = CACHE / "decay_fit_sector_dataset.parquet"
FIT_BINS = CACHE / "decay_fit_bins.csv"
REPORT = ROOT / "DECAY_FIT_REPORT.md"


SEGMENT_BRANDS = {
    "Core Supercar": ["McLaren", "Ferrari", "Lamborghini"],
    "GT": ["McLaren", "Ferrari", "Aston Martin", "Bentley"],
    "Upper GT": ["Ferrari", "Rolls-Royce", "Aston Martin"],
    "Upper Supercar": ["Lamborghini", "Ferrari"],
    "SUV": ["Bentley", "Rolls-Royce", "Aston Martin", "Ferrari", "Lamborghini"],
}

SEGMENT_MODES = {
    "Core Supercar": "observed_mclaren",
    "GT": "observed_mclaren",
    "Upper GT": "competitor_derived",
    "Upper Supercar": "competitor_derived",
    "SUV": "competitor_derived",
}


def decay_func(t: np.ndarray, a: float, k: float, c: float) -> np.ndarray:
    return a * np.exp(-t / k) + c


def _yaml_scalar(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "null"
    if isinstance(value, (int, np.integer)):
        return str(int(value))
    if isinstance(value, (float, np.floating)):
        return f"{float(value):.8g}"
    if isinstance(value, list):
        return "[" + ", ".join(_yaml_scalar(v) for v in value) + "]"
    return json.dumps(str(value))


def write_simple_yaml(data: dict, path: Path) -> None:
    lines: list[str] = []

    def emit(obj, indent=0):
        pad = "  " * indent
        if isinstance(obj, dict):
            for k, v in obj.items():
                if isinstance(v, dict):
                    lines.append(f"{pad}{k}:")
                    emit(v, indent + 1)
                else:
                    lines.append(f"{pad}{k}: {_yaml_scalar(v)}")
        else:
            lines.append(f"{pad}{_yaml_scalar(obj)}")

    emit(data)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def load_inputs():
    regs = pd.read_csv(REGS)
    wealth = pd.read_parquet(WEALTH)
    matrix = pd.read_parquet(MATRIX)
    dealers = pd.read_parquet(DEALERS)
    return regs, wealth, matrix, dealers


def build_effective_distances(matrix: pd.DataFrame) -> pd.DataFrame:
    m = matrix.copy()
    m = m.dropna(subset=["drive_time_min"])
    m = m[m["acquisition_weight"] > 0]
    m["effective_drive_time_min"] = m["drive_time_min"] / m["acquisition_weight"]
    return m


def segment_fit_dataset(segment: str, regs: pd.DataFrame, wealth: pd.DataFrame, eff_matrix: pd.DataFrame) -> pd.DataFrame:
    """Build sector x brand observations for competitive share fitting."""
    brands = SEGMENT_BRANDS[segment]
    seg_regs = regs[(regs["sub_segment"].eq(segment)) & (regs["brand"].isin(brands))].copy()
    if seg_regs.empty:
        return pd.DataFrame()
    brand_units = (
        seg_regs.groupby(["sector", "brand"], as_index=False)["cleaned_registrations"].sum()
        .rename(columns={"cleaned_registrations": "actual_brand_units"})
    )
    sector_totals = (
        brand_units.groupby("sector", as_index=False)["actual_brand_units"].sum()
        .rename(columns={"actual_brand_units": "actual_segment_units"})
    )
    brand_totals = (
        brand_units.groupby("brand", as_index=False)["actual_brand_units"].sum()
        .rename(columns={"actual_brand_units": "national_brand_units"})
    )
    brand_totals["national_brand_share"] = brand_totals["national_brand_units"] / brand_totals["national_brand_units"].sum()
    brand_dist = (
        eff_matrix[eff_matrix["brand"].isin(brands)]
        .groupby(["sector", "brand"], as_index=False)["effective_drive_time_min"].min()
        .rename(columns={"effective_drive_time_min": "brand_drive_time_min"})
    )
    w = wealth[["sector", "wealth_composite_norm", "wealth_weights_used", "is_gb_routing"]].copy()
    w = w.sort_values(["sector", "wealth_composite_norm"], ascending=[True, False]).drop_duplicates("sector")
    sectors = w.merge(sector_totals, on="sector", how="inner")
    sectors = sectors[(sectors["is_gb_routing"]) & sectors["wealth_composite_norm"].notna()]
    grid = sectors[["sector", "actual_segment_units", "wealth_composite_norm", "wealth_weights_used"]].merge(
        pd.DataFrame({"brand": brands}), how="cross"
    )
    ds = grid.merge(brand_units, on=["sector", "brand"], how="left")
    ds["actual_brand_units"] = ds["actual_brand_units"].fillna(0.0)
    ds = ds.merge(brand_totals[["brand", "national_brand_share"]], on="brand", how="left")
    ds = ds.merge(brand_dist, on=["sector", "brand"], how="left")
    ds = ds.dropna(subset=["brand_drive_time_min", "national_brand_share"])
    ds["actual_brand_share"] = ds["actual_brand_units"] / ds["actual_segment_units"]
    ds["segment"] = segment
    ds["fit_mode"] = SEGMENT_MODES[segment]
    return ds


def prepare_share_arrays(segment: str, ds: pd.DataFrame, sectors: np.ndarray | None = None):
    brands = SEGMENT_BRANDS[segment]
    ds_work = ds if sectors is None else ds[ds["sector"].isin(sectors)]
    sector_order = ds_work[["sector", "actual_segment_units"]].drop_duplicates().reset_index(drop=True)
    distance = (
        ds_work.pivot(index="sector", columns="brand", values="brand_drive_time_min")
        .reindex(sector_order["sector"])[brands]
        .to_numpy(float)
    )
    actual_share = (
        ds_work.pivot(index="sector", columns="brand", values="actual_brand_share")
        .reindex(sector_order["sector"])[brands]
        .fillna(0.0)
        .to_numpy(float)
    )
    base_share = (
        ds[["brand", "national_brand_share"]].drop_duplicates()
        .set_index("brand")
        .reindex(brands)["national_brand_share"]
        .to_numpy(float)
    )
    weights = np.sqrt(sector_order["actual_segment_units"].to_numpy(float))
    valid_rows = np.isfinite(distance).all(axis=1) & np.isfinite(actual_share).all(axis=1) & (weights > 0)
    return brands, distance[valid_rows], actual_share[valid_rows], base_share, weights[valid_rows]


def predict_share(distance: np.ndarray, base_share: np.ndarray, params: np.ndarray) -> np.ndarray:
    a, k, c = params
    access = c + a * np.exp(-distance / k)
    attract = access * base_share.reshape(1, -1)
    denom = attract.sum(axis=1, keepdims=True)
    return attract / np.maximum(denom, 1e-12)


def weighted_share_metrics(actual_share: np.ndarray, pred_share: np.ndarray, weights: np.ndarray) -> dict:
    y = actual_share.ravel()
    yhat = pred_share.ravel()
    repeated_weights = np.repeat(weights, actual_share.shape[1])
    ybar = np.average(y, weights=repeated_weights)
    mae = float(np.average(np.abs(y - yhat), weights=repeated_weights))
    rmse = float(np.sqrt(np.average((y - yhat) ** 2, weights=repeated_weights)))
    ss_res = float(np.sum(repeated_weights * (y - yhat) ** 2))
    ss_tot = float(np.sum(repeated_weights * (y - ybar) ** 2))
    return {
        "mae": mae,
        "rmse": rmse,
        "r_squared": 1 - ss_res / ss_tot if ss_tot > 0 else None,
    }


def fit_competitive_params(segment: str, ds: pd.DataFrame, sectors: np.ndarray | None = None) -> tuple[str, np.ndarray, dict]:
    _brands, distance, actual_share, base_share, weights = prepare_share_arrays(segment, ds, sectors)
    if len(distance) < 20:
        return "insufficient_sectors", np.array([np.nan, np.nan, np.nan]), {"mae": None, "rmse": None, "r_squared": None}

    def residuals(params: np.ndarray) -> np.ndarray:
        return ((predict_share(distance, base_share, params) - actual_share) * weights.reshape(-1, 1)).ravel()

    opt = least_squares(
        residuals,
        x0=np.array([2.0, 45.0, 0.25]),
        bounds=(np.array([0.0, 1.0, 0.001]), np.array([50.0, 500.0, 10.0])),
        max_nfev=50_000,
    )
    params = opt.x
    metrics = weighted_share_metrics(actual_share, predict_share(distance, base_share, params), weights)
    return ("ok" if opt.success else "failed"), params, metrics


def validate_segment_curve(segment: str, ds: pd.DataFrame, n_holdouts: int = 30, n_bootstrap: int = 100) -> dict:
    rng = np.random.default_rng(42)
    sectors = ds["sector"].drop_duplicates().to_numpy()
    holdout_metrics = []
    params_boot = []

    if len(sectors) >= 50:
        for _ in range(n_holdouts):
            shuffled = rng.permutation(sectors)
            split = max(20, int(len(shuffled) * 0.8))
            train_sectors = shuffled[:split]
            test_sectors = shuffled[split:]
            status, params, _train_metrics = fit_competitive_params(segment, ds, train_sectors)
            if status != "ok" or len(test_sectors) == 0:
                continue
            _brands, distance, actual_share, base_share, weights = prepare_share_arrays(segment, ds, test_sectors)
            if len(distance) == 0:
                continue
            holdout_metrics.append(weighted_share_metrics(actual_share, predict_share(distance, base_share, params), weights))

        for _ in range(n_bootstrap):
            sample_sectors = rng.choice(sectors, size=len(sectors), replace=True)
            status, params, _metrics = fit_competitive_params(segment, ds, sample_sectors)
            if status == "ok" and np.isfinite(params).all():
                params_boot.append(params)

    def summarise_metric(name: str):
        vals = [m[name] for m in holdout_metrics if m[name] is not None and np.isfinite(m[name])]
        if not vals:
            return None
        return float(np.mean(vals))

    bootstrap_ci = {}
    if params_boot:
        arr = np.asarray(params_boot)
        for i, key in enumerate(["A", "k", "C"]):
            bootstrap_ci[key] = {
                "p05": float(np.percentile(arr[:, i], 5)),
                "p50": float(np.percentile(arr[:, i], 50)),
                "p95": float(np.percentile(arr[:, i], 95)),
            }

    return {
        "holdout_repeats": len(holdout_metrics),
        "holdout_mean_mae": summarise_metric("mae"),
        "holdout_mean_rmse": summarise_metric("rmse"),
        "holdout_mean_r_squared": summarise_metric("r_squared"),
        "bootstrap_repeats": len(params_boot),
        "bootstrap_ci": bootstrap_ci,
    }


def fit_segment_curve(segment: str, ds: pd.DataFrame) -> tuple[dict, pd.DataFrame]:
    ds = ds.copy()
    if ds.empty:
        return {
            "fit_status": "no_data",
            "k": None,
            "A": None,
            "C": None,
            "r_squared": None,
            "fit_mode": SEGMENT_MODES[segment],
            "brands_in_fit": SEGMENT_BRANDS[segment],
            "n_units_fitted": 0.0,
            "n_sectors_fitted": 0,
            "n_total_sectors_in_fit_frame": 0,
            "n_observations": 0,
            "n_bins": 0,
            "validation": {},
            "fragile": True,
            "fragile_reasons": ["no usable sector-brand data"],
            "requires_volume_assumption": SEGMENT_MODES[segment] != "observed_mclaren",
        }, pd.DataFrame()

    fit_status, params, fit_metrics = fit_competitive_params(segment, ds)
    validation = validate_segment_curve(segment, ds)

    ds["drive_bin"] = np.where(
        ds["brand_drive_time_min"] >= 90,
        "90+",
        (np.floor(ds["brand_drive_time_min"] / 5) * 5).astype(int).astype(str) + "-" +
        ((np.floor(ds["brand_drive_time_min"] / 5) * 5 + 5).astype(int)).astype(str),
    )
    ds["bin_mid"] = np.where(
        ds["brand_drive_time_min"] >= 90,
        95.0,
        np.floor(ds["brand_drive_time_min"] / 5) * 5 + 2.5,
    )
    ds["brand_share_index"] = ds["actual_brand_share"] / ds["national_brand_share"]
    bins = (
        ds.groupby(["segment", "drive_bin", "bin_mid"], as_index=False)
        .apply(lambda g: pd.Series({
            "sector_count": len(g),
            "actual_brand_units": g["actual_brand_units"].sum(),
            "actual_segment_units": g["actual_segment_units"].sum(),
            "mean_brand_share_index": np.average(g["brand_share_index"], weights=g["actual_segment_units"]),
        }), include_groups=False)
        .reset_index(drop=True)
        .sort_values("bin_mid")
    )

    result = {
        "fit_status": fit_status,
        "A": None if not np.isfinite(params[0]) else float(params[0]),
        "k": None if not np.isfinite(params[1]) else float(params[1]),
        "C": None if not np.isfinite(params[2]) else float(params[2]),
        "r_squared": fit_metrics["r_squared"],
        "weighted_mae": fit_metrics["mae"],
        "weighted_rmse": fit_metrics["rmse"],
        "validation": validation,
    }
    result.update({
        "fit_mode": SEGMENT_MODES[segment],
        "brands_in_fit": SEGMENT_BRANDS[segment],
        "fit_basis": "competitive_brand_share",
        "n_units_fitted": float(ds[["sector", "actual_segment_units"]].drop_duplicates()["actual_segment_units"].sum()),
        "n_sectors_fitted": int(ds["sector"].nunique()),
        "n_total_sectors_in_fit_frame": int(ds["sector"].nunique()),
        "n_observations": int(len(ds)),
        "n_bins": int(len(bins)),
        "fragile": SEGMENT_MODES[segment] != "observed_mclaren" or result.get("fit_status") != "ok",
        "fragile_reasons": [] if SEGMENT_MODES[segment] == "observed_mclaren" and result.get("fit_status") == "ok" else [
            "competitor-derived or limited-history segment; wider uncertainty required"
        ],
        "requires_volume_assumption": SEGMENT_MODES[segment] != "observed_mclaren",
    })
    return result, bins


def main() -> None:
    CONFIG.mkdir(exist_ok=True)
    CACHE.mkdir(exist_ok=True)
    regs, wealth, matrix, _dealers = load_inputs()
    eff_matrix = build_effective_distances(matrix)

    all_sector_rows = []
    all_bins = []
    outputs = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_registrations": str(REGS.relative_to(ROOT)),
        "source_wealth": str(WEALTH.relative_to(ROOT)),
        "source_drive_time_matrix": str(MATRIX.relative_to(ROOT)),
        "routing": {
            "engine": "GraphHopper 11.0 local",
            "profile": "car",
            "drive_time_type": "free-flow road drive time",
        },
        "segments": {},
        "hypercar": {
            "excluded": True,
            "fit_mode": "fragile_allocation_led",
            "reason": "Allocation-led limited-run segment; not treated as a normal network demand curve.",
        },
    }

    for segment in SEGMENT_BRANDS:
        ds = segment_fit_dataset(segment, regs, wealth, eff_matrix)
        all_sector_rows.append(ds)
        result, bins = fit_segment_curve(segment, ds)
        all_bins.append(bins)
        key = segment.lower().replace(" ", "_")
        outputs["segments"][key] = {"label": segment, **result}
        print(segment, result)

    sector_ds = pd.concat(all_sector_rows, ignore_index=True)
    bins = pd.concat(all_bins, ignore_index=True)
    sector_ds.to_parquet(FIT_DATA, index=False)
    bins.to_csv(FIT_BINS, index=False)

    CURVES_JSON.write_text(json.dumps(outputs, indent=2), encoding="utf-8")
    write_simple_yaml(outputs, CURVES_YAML)

    lines = [
        "# Decay Fit Report",
        "",
        f"Generated: {outputs['generated_at']}",
        "",
        "## Summary",
        "",
        "This fit uses the completed de-distorted registrations, sector wealth composite, and local GraphHopper road drive-time matrix. Segment modes are included so SUV / Upper GT / Upper Supercar can be used for new-product allocation with wider uncertainty.",
        "",
        "## Segment Results",
        "",
        "| Segment | Fit mode | Units | Active sectors | k (min) | k 5-95% | Fit R2 | Holdout R2 | Holdout MAE | Fragile |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for seg_key, r in outputs["segments"].items():
        k = "" if r["k"] is None else f"{r['k']:.1f}"
        r2 = "" if r["r_squared"] is None else f"{r['r_squared']:.2f}"
        val = r.get("validation", {})
        holdout_r2 = "" if val.get("holdout_mean_r_squared") is None else f"{val['holdout_mean_r_squared']:.2f}"
        holdout_mae = "" if val.get("holdout_mean_mae") is None else f"{val['holdout_mean_mae']:.3f}"
        k_ci = val.get("bootstrap_ci", {}).get("k", {})
        k_ci_text = "" if not k_ci else f"{k_ci['p05']:.1f}-{k_ci['p95']:.1f}"
        lines.append(
            f"| {r['label']} | {r['fit_mode']} | {r['n_units_fitted']:.1f} | {r['n_sectors_fitted']} | "
            f"{k} | {k_ci_text} | {r2} | {holdout_r2} | {holdout_mae} | {r['fragile']} |"
        )
    lines.extend([
        "",
        "## Validation",
        "",
        "- Holdout validation uses repeated sector-level 80/20 splits, fitting on train sectors and scoring brand-share prediction on held-out sectors.",
        "- Bootstrap intervals resample sectors with replacement and refit the curve parameters; the table shows the 5th-95th percentile interval for `k`.",
        "- Low holdout R2 means dealer distance is only one part of brand share; wealth, product cycle, local brand preference, and sparse sector volumes still matter.",
        "",
        "## Important Caveats",
        "",
        "- New/low-history McLaren segments (`SUV`, `Upper GT`, `Upper Supercar`) are competitor-derived and require national volume assumptions for downstream allocation.",
        "- `Hypercar` is excluded from normal decay fitting because it is allocation-led.",
        "- NI sectors are excluded from GB road-routing fit; NI wealth inputs are present for future opportunity mapping but not direct GB drive-time fitting.",
        "",
        "## Outputs",
        "",
        f"- `{CURVES_YAML.relative_to(ROOT)}`",
        f"- `{CURVES_JSON.relative_to(ROOT)}`",
        f"- `{FIT_DATA.relative_to(ROOT)}`",
        f"- `{FIT_BINS.relative_to(ROOT)}`",
    ])
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {CURVES_YAML}")
    print(f"wrote {REPORT}")


if __name__ == "__main__":
    main()
