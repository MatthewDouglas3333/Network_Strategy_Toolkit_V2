"""Competitive decay-share model integration for the Network Strategy app.

This module is deliberately separate from the old territory/catchment engine.
It consumes the fitted outputs in the project root and returns payload shapes
that the existing Impact Analysis UI can render.
"""

from __future__ import annotations

import json
import math
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import lru_cache
from pathlib import Path
from typing import Dict, Iterable, List, Optional

import numpy as np
import pandas as pd
import requests


APP_SHARED = Path(__file__).resolve().parent
APP_ROOT = APP_SHARED.parent
PROJECT_ROOT = APP_ROOT.parent
CACHE = PROJECT_ROOT / "_cache"
CONFIG = PROJECT_ROOT / "config"
DISTORTION_FINAL = PROJECT_ROOT / "data" / "De-Distortions Registrations Task" / "outputs_de_distortion_FINAL"

CURVES_JSON = CONFIG / "decay_curves.json"
WEALTH = CACHE / "sector_wealth_composite.parquet"
DRIVE_MATRIX = CACHE / "dealer_drive_time_matrix.parquet"
DEALERS = CACHE / "dealers_current.parquet"
FIT_DATA = CACHE / "decay_fit_sector_dataset.parquet"
SECTOR_POINTS = CACHE / "sector_points.parquet"
REGISTRATIONS = DISTORTION_FINAL / "registrations_cleaned_annual.csv"

MCLAREN_BRAND = "McLaren"
NEW_SITE_PREFIX = "NEW-"
CLOSURE_RETENTION_CAP = 0.85
CLOSURE_RETENTION_FLOOR = 0.30
CLOSURE_DELTA_TIME_TAU_MIN = 45.0


def _norm_sector(value) -> str:
    return str(value or "").strip().upper()


def _safe_float(value, default=0.0) -> float:
    try:
        if pd.isna(value):
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _colour_for(site_code: str) -> str:
    palette = ["#4FC3F7", "#81C784", "#F06292", "#BA68C8", "#FFD54F", "#4DD0E1", "#AED581", "#FF8A65"]
    if not site_code:
        return "#808080"
    return palette[sum(ord(c) for c in str(site_code)) % len(palette)]


def available() -> bool:
    return all(path.exists() for path in [CURVES_JSON, WEALTH, DRIVE_MATRIX, DEALERS, FIT_DATA, SECTOR_POINTS])


@lru_cache(maxsize=1)
def curves() -> Dict:
    with CURVES_JSON.open("r", encoding="utf-8") as handle:
        return json.load(handle)


@lru_cache(maxsize=1)
def dealers() -> pd.DataFrame:
    df = pd.read_parquet(DEALERS).copy()
    df["site_code"] = df["site_code"].astype(str).str.strip()
    return df


@lru_cache(maxsize=1)
def drive_matrix() -> pd.DataFrame:
    df = pd.read_parquet(DRIVE_MATRIX).copy()
    df["sector"] = df["sector"].map(_norm_sector)
    df["site_code"] = df["site_code"].astype(str).str.strip()
    return df


@lru_cache(maxsize=1)
def wealth() -> pd.DataFrame:
    df = pd.read_parquet(WEALTH).copy()
    df["sector"] = df["sector"].map(_norm_sector)
    df = df[df["is_gb_routing"].fillna(False)].copy()
    df = df.dropna(subset=["wealth_composite_norm"])
    df = df.sort_values(["sector", "wealth_composite_norm"], ascending=[True, False]).drop_duplicates("sector")
    return df[["sector", "wealth_composite_norm"]]


@lru_cache(maxsize=1)
def sector_points() -> pd.DataFrame:
    df = pd.read_parquet(SECTOR_POINTS).copy()
    df["sector"] = df["sector"].map(_norm_sector)
    return df[["sector", "lat", "lon"]].drop_duplicates("sector")


@lru_cache(maxsize=1)
def fit_brand_shares() -> pd.DataFrame:
    df = pd.read_parquet(FIT_DATA).copy()
    return df[["segment", "brand", "national_brand_share"]].drop_duplicates()


@lru_cache(maxsize=1)
def cleaned_registrations() -> pd.DataFrame:
    df = pd.read_csv(REGISTRATIONS)
    df["cleaned_registrations"] = pd.to_numeric(df["cleaned_registrations"], errors="coerce").fillna(0.0)
    return df


def segment_key(label: str) -> str:
    return str(label).lower().replace(" ", "_")


def segment_labels() -> List[str]:
    return [v["label"] for v in curves().get("segments", {}).values()]


def segment_meta() -> Dict[str, Dict]:
    return {v["label"]: v for v in curves().get("segments", {}).values()}


def _segment_brand_priors(segment: str) -> Dict[str, float]:
    rows = fit_brand_shares()
    priors = {
        str(r.brand): float(r.national_brand_share)
        for r in rows[rows["segment"] == segment].itertuples(index=False)
    }
    if MCLAREN_BRAND not in priors:
        # New-product / competitor-derived segments need a McLaren entrant
        # prior. The scenario is later calibrated to the user's UK target, so
        # this mostly affects spatial sensitivity rather than absolute volume.
        competitor_vals = [v for v in priors.values() if v > 0]
        priors[MCLAREN_BRAND] = float(np.median(competitor_vals)) if competitor_vals else 1.0
    return priors


def _normalise_added_dealers(added: Optional[Iterable[Dict]]) -> List[Dict]:
    out: List[Dict] = []
    for i, item in enumerate(added or []):
        try:
            lat = float(item.get("lat") if "lat" in item else item.get("Latitude"))
            lon = float(item.get("lon") if "lon" in item else item.get("Longitude"))
        except (TypeError, ValueError):
            continue
        if not (49 < lat < 62 and -9 < lon < 3):
            continue
        code = str(item.get("site_code") or item.get("Site_Code") or f"{NEW_SITE_PREFIX}{i + 1}").strip()
        out.append({
            "site_code": code,
            "dealer_source": "mclaren",
            "brand": MCLAREN_BRAND,
            "dealer_name": str(item.get("name") or item.get("Trading_Name") or f"New dealer {i + 1}"),
            "dealer_format": "Sales & Service",
            "acquisition_weight": 1.0,
            "latitude": lat,
            "longitude": lon,
            "city": str(item.get("city") or item.get("City") or ""),
            "is_added": True,
        })
    return out


def graphhopper_health() -> bool:
    try:
        return requests.get("http://127.0.0.1:8989/health", timeout=3).status_code == 200
    except requests.RequestException:
        return False


def _route_minutes(origin: tuple[float, float], dest: tuple[float, float], timeout=10.0) -> float:
    params = {
        "point": [f"{origin[0]},{origin[1]}", f"{dest[0]},{dest[1]}"],
        "profile": "car",
        "calc_points": "false",
        "instructions": "false",
        "points_encoded": "false",
    }
    try:
        r = requests.get("http://127.0.0.1:8989/route", params=params, timeout=timeout)
        if r.status_code != 200:
            return float("nan")
        paths = (r.json() or {}).get("paths") or []
        if not paths or paths[0].get("time") is None:
            return float("nan")
        return float(paths[0]["time"]) / 1000.0 / 60.0
    except (requests.RequestException, ValueError, KeyError):
        return float("nan")


def _matrix_for_added_dealer(added_dealer: Dict, max_workers: int = 24) -> pd.DataFrame:
    sectors = sector_points()
    origin = (float(added_dealer["latitude"]), float(added_dealer["longitude"]))
    rows = list(sectors[["sector", "lat", "lon"]].itertuples(index=False, name=None))
    out: list[dict] = []

    def one(row):
        sector, lat, lon = row
        return {
            "site_code": added_dealer["site_code"],
            "dealer_source": "mclaren",
            "brand": MCLAREN_BRAND,
            "dealer_name": added_dealer["dealer_name"],
            "dealer_format": added_dealer["dealer_format"],
            "acquisition_weight": 1.0,
            "sector": sector,
            "drive_time_min": _route_minutes(origin, (float(lat), float(lon))),
        }

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [pool.submit(one, row) for row in rows]
        for fut in as_completed(futures):
            out.append(fut.result())
    return pd.DataFrame(out)


def _scenario_matrix(excluded_sites: Iterable[str], added_dealers: List[Dict]) -> pd.DataFrame:
    excluded = {str(x).strip() for x in excluded_sites or []}
    m = drive_matrix()
    if excluded:
        m = m[~m["site_code"].isin(excluded)].copy()
    if added_dealers:
        added_parts = [_matrix_for_added_dealer(d) for d in added_dealers]
        m = pd.concat([m] + added_parts, ignore_index=True)
    return m


def _scenario_dealers(excluded_sites: Iterable[str], added_dealers: List[Dict]) -> pd.DataFrame:
    excluded = {str(x).strip() for x in excluded_sites or []}
    d = dealers()[dealers()["dealer_source"].eq("mclaren")].copy()
    if excluded:
        d = d[~d["site_code"].isin(excluded)].copy()
    if added_dealers:
        d = pd.concat([d, pd.DataFrame(added_dealers)], ignore_index=True, sort=False)
    return d


def _brand_nearest_times(segment: str, matrix: pd.DataFrame) -> pd.DataFrame:
    meta = segment_meta()[segment]
    brands = set(meta["brands_in_fit"]) | {MCLAREN_BRAND}
    m = matrix[matrix["brand"].isin(brands)].copy()
    m = m.dropna(subset=["drive_time_min"])
    m = m[m["acquisition_weight"].fillna(0) > 0]
    m["effective_time"] = m["drive_time_min"] / m["acquisition_weight"]
    return (
        m.groupby(["sector", "brand"], as_index=False)["effective_time"].min()
        .rename(columns={"effective_time": "brand_drive_time_min"})
    )


def _mclaren_dealer_access(segment: str, matrix: pd.DataFrame) -> pd.DataFrame:
    m = matrix[matrix["brand"].eq(MCLAREN_BRAND)].copy()
    m = m.dropna(subset=["drive_time_min"])
    m = m[m["acquisition_weight"].fillna(0) > 0]
    m["effective_time"] = m["drive_time_min"] / m["acquisition_weight"]
    return m[["sector", "site_code", "effective_time"]]


def _segment_sector_projection(
    segment: str,
    target: float,
    matrix: pd.DataFrame,
    scale_factor: Optional[float] = None,
) -> tuple[pd.DataFrame, float]:
    if target <= 0:
        return pd.DataFrame(columns=["sector", "site_code", "units", "segment"]), 0.0

    meta = segment_meta()[segment]
    params = np.array([float(meta["A"]), float(meta["k"]), float(meta["C"])], dtype=float)
    priors = _segment_brand_priors(segment)
    brand_dist = _brand_nearest_times(segment, matrix)
    if brand_dist.empty:
        return pd.DataFrame(columns=["sector", "site_code", "units", "segment"]), 0.0

    brands = sorted(priors)
    wide = brand_dist.pivot(index="sector", columns="brand", values="brand_drive_time_min")
    for brand in brands:
        if brand not in wide.columns:
            wide[brand] = np.nan
    wide = wide[brands].dropna(subset=[MCLAREN_BRAND])
    if wide.empty:
        return pd.DataFrame(columns=["sector", "site_code", "units", "segment"]), 0.0

    # Missing competitor brand rows mean that brand has no routable dealer in
    # this scenario; give it effectively no local accessibility.
    distances = wide.fillna(10_000.0).to_numpy(float)
    base = np.array([priors[b] for b in brands], dtype=float)
    access = params[2] + params[0] * np.exp(-distances / params[1])
    attract = access * base.reshape(1, -1)
    share = attract / np.maximum(attract.sum(axis=1, keepdims=True), 1e-12)
    mclaren_share = share[:, brands.index(MCLAREN_BRAND)]

    sector_scores = pd.DataFrame({
        "sector": wide.index.astype(str),
        "mclaren_share_score": mclaren_share,
    }).merge(wealth(), on="sector", how="inner")
    sector_scores["opportunity_units"] = sector_scores["wealth_composite_norm"] * sector_scores["mclaren_share_score"]
    total_score = float(sector_scores["opportunity_units"].sum())
    if total_score <= 0:
        return pd.DataFrame(columns=["sector", "site_code", "units", "segment"]), 0.0
    if scale_factor is None:
        scale_factor = float(target) / total_score
    sector_scores["sector_units"] = sector_scores["opportunity_units"] * float(scale_factor)

    # Dealer attribution is not the same as brand share. The fitted `C` floor
    # represents determined McLaren buyers at brand level; it must not give
    # every far-away dealer a material slice of the same sector. Once a sector's
    # McLaren volume is estimated, attribute it to the nearest active McLaren
    # acquisition point for dealer impact reporting.
    nearest_dealer = (
        _mclaren_dealer_access(segment, matrix)
        .sort_values(["sector", "effective_time", "site_code"])
        .drop_duplicates("sector", keep="first")
    )
    attributed = sector_scores[["sector", "sector_units"]].merge(nearest_dealer, on="sector", how="inner")
    attributed["units"] = attributed["sector_units"]
    attributed["segment"] = segment
    return attributed[["sector", "site_code", "units", "segment"]], float(scale_factor)


def project_units(
    targets: Dict[str, float],
    matrix: pd.DataFrame,
    segment_scales: Optional[Dict[str, float]] = None,
    return_scales: bool = False,
):
    parts = []
    scales: Dict[str, float] = {}
    for segment in segment_labels():
        target = _safe_float((targets or {}).get(segment), 0.0)
        part, scale = _segment_sector_projection(
            segment,
            target,
            matrix,
            scale_factor=(segment_scales or {}).get(segment),
        )
        scales[segment] = scale
        if not part.empty:
            parts.append(part)
    out = (
        pd.concat(parts, ignore_index=True)
        if parts else pd.DataFrame(columns=["sector", "site_code", "units", "segment"])
    )
    if return_scales:
        return out, scales
    return out


def _rollup_projection(proj: pd.DataFrame) -> Dict:
    if proj.empty:
        return {"by_dealer": {}, "open_points": {"units": 0.0, "sectors": 0}, "total_units": 0.0, "total_units_in_network": 0.0}
    by_dealer: Dict[str, Dict] = {}
    for code, grp in proj.groupby("site_code"):
        total = float(grp["units"].sum())
        by_dealer[str(code)] = {
            "units_60": round(total, 1),
            "units_90": 0.0,
            "units_total": round(total, 1),
            "sectors_60": int(grp["sector"].nunique()),
            "sectors_90": 0,
        }
    total_network = float(sum(row["units_total"] for row in by_dealer.values()))
    return {
        "by_dealer": by_dealer,
        "open_points": {"units": 0.0, "sectors": 0},
        "total_units": round(total_network, 1),
        "total_units_in_network": round(total_network, 1),
        "penalty_units": 0.0,
    }


def _delta_payload(baseline: Dict, scenario: Dict, excluded_sites: Iterable[str], added_dealers: List[Dict]) -> Dict:
    codes = set((baseline.get("by_dealer") or {}).keys()) | set((scenario.get("by_dealer") or {}).keys())
    excluded = {str(x).strip() for x in excluded_sites or []}
    added_codes = {d["site_code"] for d in added_dealers}
    by_dealer = {}
    for code in sorted(codes):
        b = (baseline.get("by_dealer") or {}).get(code, {}).get("units_total", 0.0)
        s = (scenario.get("by_dealer") or {}).get(code, {}).get("units_total", 0.0)
        status = "added" if code in added_codes else "removed" if code in excluded else "active"
        by_dealer[code] = {"status": status, "delta_units": round(float(s) - float(b), 1)}
    return {
        "by_dealer": by_dealer,
        "open_points": {"delta_units": 0.0, "delta_sectors": 0},
    }


def _mclaren_effective_times(matrix: pd.DataFrame) -> pd.DataFrame:
    m = matrix[matrix["brand"].eq(MCLAREN_BRAND)].copy()
    m = m.dropna(subset=["drive_time_min"])
    m = m[m["acquisition_weight"].fillna(0) > 0]
    m["effective_time"] = m["drive_time_min"] / m["acquisition_weight"]
    return m[["sector", "site_code", "effective_time"]]


def _apply_closure_friction(
    base_proj: pd.DataFrame,
    scen_proj: pd.DataFrame,
    base_matrix: pd.DataFrame,
    scen_matrix: pd.DataFrame,
    excluded_sites: Iterable[str],
) -> tuple[pd.DataFrame, Dict]:
    """Reduce recaptured volume where closing a dealer materially worsens access."""
    excluded = {str(x).strip() for x in excluded_sites or []}
    if not excluded or base_proj.empty or scen_proj.empty:
        return scen_proj, {"closure_friction_units": 0.0, "affected_sector_segments": 0}

    base_removed = base_proj[base_proj["site_code"].isin(excluded)].copy()
    if base_removed.empty:
        return scen_proj, {"closure_friction_units": 0.0, "affected_sector_segments": 0}

    base_times = _mclaren_effective_times(base_matrix).rename(
        columns={"site_code": "base_site_code", "effective_time": "base_effective_time"}
    )
    scen_times = _mclaren_effective_times(scen_matrix).rename(
        columns={"site_code": "scen_site_code", "effective_time": "scen_effective_time"}
    )

    affected = base_removed[["sector", "segment", "site_code"]].rename(columns={"site_code": "base_site_code"})
    affected = affected.merge(base_times, on=["sector", "base_site_code"], how="left")
    scen_nearest = (
        scen_times.sort_values(["sector", "scen_effective_time", "scen_site_code"])
        .drop_duplicates("sector", keep="first")
    )
    affected = affected.merge(scen_nearest, on="sector", how="left")
    affected = affected.dropna(subset=["base_effective_time", "scen_effective_time"])
    if affected.empty:
        return scen_proj, {"closure_friction_units": 0.0, "affected_sector_segments": 0}

    affected["delta_time_min"] = (affected["scen_effective_time"] - affected["base_effective_time"]).clip(lower=0)
    distance_retention = (
        CLOSURE_RETENTION_FLOOR
        + (1.0 - CLOSURE_RETENTION_FLOOR)
        * np.exp(-affected["delta_time_min"] / CLOSURE_DELTA_TIME_TAU_MIN)
    )
    affected["retention_factor"] = np.minimum(CLOSURE_RETENTION_CAP, distance_retention)

    out = scen_proj.copy()
    keys = affected.set_index(["sector", "segment"])["retention_factor"]
    idx = pd.MultiIndex.from_frame(out[["sector", "segment"]])
    factors = pd.Series(idx.map(keys), index=out.index, dtype="float64")
    mask = factors.notna()
    before = float(out.loc[mask, "units"].sum()) if mask.any() else 0.0
    out.loc[mask, "units"] = out.loc[mask, "units"] * factors.loc[mask].to_numpy()
    after = float(out.loc[mask, "units"].sum()) if mask.any() else 0.0
    return out, {
        "closure_friction_units": round(before - after, 1),
        "affected_sector_segments": int(mask.sum()),
        "retention_cap": CLOSURE_RETENTION_CAP,
        "retention_floor": CLOSURE_RETENTION_FLOOR,
        "delta_time_tau_min": CLOSURE_DELTA_TIME_TAU_MIN,
    }


def _dealer_rows() -> List[Dict]:
    rows = []
    for r in dealers()[dealers()["dealer_source"].eq("mclaren")].itertuples(index=False):
        code = str(r.site_code).strip()
        rows.append({
            "Site_Code": code,
            "Trading_Name": str(r.dealer_name),
            "City": str(getattr(r, "city", "") or str(r.dealer_name).replace("McLaren", "").strip()),
            "Latitude": _safe_float(r.latitude, None),
            "Longitude": _safe_float(r.longitude, None),
            "Colour": _colour_for(code),
        })
    return rows


def current_segment_performance() -> pd.DataFrame:
    regs = cleaned_registrations()
    year = int(pd.to_numeric(regs["year"], errors="coerce").max())
    r = regs[pd.to_numeric(regs["year"], errors="coerce") == year].copy()
    market = r.groupby("sub_segment")["cleaned_registrations"].sum()
    mcl = r[r["brand"].eq(MCLAREN_BRAND)].groupby("sub_segment")["cleaned_registrations"].sum()
    out = pd.concat([mcl.rename("mclaren_units"), market.rename("market_units")], axis=1).fillna(0.0)
    out["mclaren_share"] = out["mclaren_units"] / out["market_units"].where(out["market_units"] > 0, 1.0)
    out = out.reset_index().rename(columns={"sub_segment": "Segment"})
    out["year"] = year
    return out


def volume_plan_payload(saved_plan: Optional[Dict], defaults: Dict[str, float]) -> Dict:
    perf = current_segment_performance()
    meta = segment_meta()
    saved_targets = (saved_plan or {}).get("targets") or {}
    rows = []
    for segment in segment_labels():
        p = perf[perf["Segment"] == segment]
        mcl_u = float(p["mclaren_units"].iloc[0]) if not p.empty else 0.0
        mkt_u = float(p["market_units"].iloc[0]) if not p.empty else 0.0
        share = float(p["mclaren_share"].iloc[0]) if not p.empty else 0.0
        target = float(saved_targets.get(segment, defaults.get(segment, 0)))
        rows.append({
            "segment": segment,
            "is_mclaren": bool(not meta[segment].get("requires_volume_assumption", False)),
            "fit_mode": meta[segment]["fit_mode"],
            "fragile": bool(meta[segment].get("fragile", False)),
            "requires_volume_assumption": bool(meta[segment].get("requires_volume_assumption", False)),
            "current_mclaren_units": round(mcl_u, 1),
            "current_market_units": round(mkt_u, 1),
            "current_mclaren_share": round(share, 6),
            "target_units": target,
        })
    return {
        "year": int(perf["year"].max()) if not perf.empty else None,
        "segments": rows,
        "cagr_pct": float((saved_plan or {}).get("cagr_pct") or 0.0),
        "years": float((saved_plan or {}).get("years") or 0.0),
        "mclaren_segments": [s for s in segment_labels() if not meta[s].get("requires_volume_assumption", False)],
        "saved": bool(saved_plan),
        "model": "competitive_decay",
    }


def baseline_payload(plan: Dict) -> Dict:
    targets = plan.get("targets") or {}
    proj = project_units(targets, drive_matrix())
    rollup = _rollup_projection(proj)
    return {
        "dealers": _dealer_rows(),
        "segments": segment_labels(),
        "mclaren_segments": [s for s in segment_labels() if not segment_meta()[s].get("requires_volume_assumption", False)],
        "plan": plan,
        "baseline": rollup,
        "totals": {"sectors_60": int(proj["sector"].nunique()) if not proj.empty else 0, "sectors_90": 0, "sectors_unassigned": 0},
        "model": "competitive_decay",
        "model_warnings": model_warnings(),
    }


def scenario_payload(
    plan: Dict,
    excluded_sites: Optional[Iterable[str]] = None,
    added_dealers: Optional[Iterable[Dict]] = None,
) -> Dict:
    added = _normalise_added_dealers(added_dealers)
    if added and not graphhopper_health():
        return {
            "error": "Graphhopper routing is required to compute drive times for new dealers but is not currently running.",
            "gh_offline": True,
        }
    base_proj, scales = project_units(plan.get("targets") or {}, drive_matrix(), return_scales=True)
    baseline = _rollup_projection(base_proj)
    scen_matrix = _scenario_matrix(excluded_sites or [], added)
    scen_proj = project_units(plan.get("targets") or {}, scen_matrix, segment_scales=scales)
    scen_proj, closure_friction = _apply_closure_friction(
        base_proj,
        scen_proj,
        drive_matrix(),
        scen_matrix,
        excluded_sites or [],
    )
    scenario = _rollup_projection(scen_proj)
    added_meta = [
        {
            "Site_Code": d["site_code"],
            "Trading_Name": d["dealer_name"],
            "City": d.get("city", ""),
            "Latitude": d["latitude"],
            "Longitude": d["longitude"],
            "Colour": _colour_for(d["site_code"]),
            "estimated": False,
            "gh_status": "live",
            "hull_60": None,
            "hull_90": None,
        }
        for d in added
    ]
    changed = _changed_sector_count(base_proj, scen_proj)
    return {
        "excluded": list(excluded_sites or []),
        "added": added,
        "plan": plan,
        "baseline": baseline,
        "absolute": scenario,
        "scenario": scenario,
        "delta": _delta_payload(baseline, scenario, excluded_sites or [], added),
        "reassignments": {
            "sector_count_changed": changed,
            "sectors_unassigned": 0,
            "gainers": {
                code: row for code, row in _delta_payload(baseline, scenario, excluded_sites or [], added)["by_dealer"].items()
                if row["delta_units"] > 0.05
            },
            "by_removed": {},
        },
        "added_meta": added_meta,
        "loss_to_open_points_units": 0.0,
        "closure_friction": closure_friction,
        "model": "competitive_decay",
        "model_warnings": model_warnings(),
    }


def _changed_sector_count(base_proj: pd.DataFrame, scen_proj: pd.DataFrame) -> int:
    if base_proj.empty or scen_proj.empty:
        return 0
    b = base_proj.groupby("sector")["units"].sum()
    s = scen_proj.groupby("sector")["units"].sum()
    diff = pd.concat([b.rename("base"), s.rename("scenario")], axis=1).fillna(0.0)
    return int((diff["scenario"].sub(diff["base"]).abs() > 0.05).sum())


def model_warnings() -> List[str]:
    return [
        "SUV, Upper GT and Upper Supercar are competitor-derived and require volume assumptions.",
        "Dealer closure scenarios include a recapture haircut based on extra travel time plus relationship disruption.",
        "NI is not included in GB GraphHopper road-routing fit.",
        "Very remote island routes can be extremely long; this is expected for sectors such as Shetland.",
    ]

