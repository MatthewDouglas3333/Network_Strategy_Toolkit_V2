"""Build inputs for the decay-curve network strategy model.

This pipeline is intentionally separate from ``NETWORK STRATEGY BUILDER_Old``.
The old app can provide the local GraphHopper runtime and routing client pattern,
but none of the old territory-share or band-share logic is reused here.
"""

from __future__ import annotations

import argparse
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd
import requests


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CACHE = ROOT / "_cache"
CONFIG = ROOT / "config"
DISTORTION_DIR = DATA / "De-Distortions Registrations Task"

ONSPD = DATA / "ONSPD_NOV_2025_UK.csv"
MCLAREN_MONTHLY = DATA / "McLaren Only monthly registrations file.csv"
SEGMENT_LOOKUP = DISTORTION_DIR / "New Segment Verified - June 2026 - for analysis.xlsx"
MCLAREN_DEALERS = DISTORTION_DIR / "McLaren UK Database.xlsx"
COMPETITOR_DEALERS = DISTORTION_DIR / "Competitor_location_data_UPDATED_2026_v2 (1).xlsx"
VOA_BAND_H = DATA / "Number of properties by Council Tax band, local authority and lower and middle super output area as at 31 March 2024.csv"
SCOTLAND_DWELLINGS = DATA / "dwelling-est-by-2011-dz-05-24 - SCOTLAND.xlsx"
NI_CAPITAL_VALUE = DATA / "NI Capital Value Bands by SOA - April 2016.csv"
MSOA_INCOME = DATA / "MSOA INCOME.xlsx"
SCOTLAND_INCOME = DATA / "SIMD Income Indicators - Scotland Data Zones.csv"
NI_INCOME = DATA / "NIMDM17_SOAresults - NORTHERN IRELAND INCOME.xls"
PRICE_PAID = DATA / "pp-complete (1) - PRICE PAID -.csv"
UK_HPI = DATA / "UK-HPI-full-file-2026-02 - LA LEVEL.csv"

SECTOR_POINTS = CACHE / "sector_points.parquet"
SECTOR_BRIDGE = CACHE / "sector_geography_bridge.parquet"
SECTOR_POINTS_AUDIT = CACHE / "sector_points_audit.json"
MCLAREN_CYCLE_INDEX = CACHE / "mclaren_cycle_index.csv"
DEALERS_CURRENT = CACHE / "dealers_current.parquet"
DEALERS_AUDIT = CACHE / "dealers_current_audit.csv"
DRIVE_TIME_PARTS = CACHE / "drive_time_parts"
DRIVE_TIME_MATRIX = CACHE / "dealer_drive_time_matrix.parquet"
COMPETITOR_DRIVE_TIME_MATRIX = CACHE / "competitor_drive_time_matrix.parquet"
MCLAREN_DRIVE_TIME_MATRIX = CACHE / "mclaren_drive_time_matrix.parquet"
SECTOR_BAND_H = CACHE / "sector_band_h.parquet"
SECTOR_INCOME = CACHE / "sector_msoa_income.parquet"
SECTOR_LAND_REG = CACHE / "sector_land_reg_score.parquet"
SECTOR_WEALTH = CACHE / "sector_wealth_composite.parquet"
WEALTH_FALLBACK_AUDIT = CACHE / "wealth_fallback_audit.csv"
LAND_REG_INDEXATION_LOG = CACHE / "land_registry_indexation_log.csv"
WEALTH_COMPONENT_AUDIT = CACHE / "wealth_component_audit.json"
SEGMENT_MODES = CONFIG / "segment_modes.yaml"

GB_CTRY_CODES = {"E92000001", "S92000003", "W92000004"}
UK_CTRY_CODES = GB_CTRY_CODES | {"N92000002"}
NON_GB_POSTCODE_PREFIXES = ("BT", "JE", "GY", "IM")

SEGMENT_MODE_CONFIG = {
    "Core Supercar": {
        "fit_mode": "observed_mclaren",
        "usable_for_new_product_allocation": True,
        "requires_volume_assumption": False,
        "confidence_policy": "standard",
    },
    "GT": {
        "fit_mode": "observed_mclaren",
        "usable_for_new_product_allocation": True,
        "requires_volume_assumption": False,
        "confidence_policy": "standard",
    },
    "Upper GT": {
        "fit_mode": "competitor_derived",
        "usable_for_new_product_allocation": True,
        "requires_volume_assumption": True,
        "confidence_policy": "wide_new_or_low_mclaren_history",
    },
    "Upper Supercar": {
        "fit_mode": "competitor_derived",
        "usable_for_new_product_allocation": True,
        "requires_volume_assumption": True,
        "confidence_policy": "wide_new_or_low_mclaren_history",
    },
    "SUV": {
        "fit_mode": "competitor_derived",
        "usable_for_new_product_allocation": True,
        "requires_volume_assumption": True,
        "confidence_policy": "wide_new_segment_competitor_derived",
    },
    "Hypercar": {
        "fit_mode": "fragile_allocation_led",
        "usable_for_new_product_allocation": False,
        "requires_volume_assumption": True,
        "confidence_policy": "allocation_led_not_standard_decay",
    },
}


def normalise_sector(postcode: object) -> str | None:
    """Return UK postcode sector from a full postcode-like string."""
    if pd.isna(postcode):
        return None
    s = re.sub(r"\s+", "", str(postcode).upper().strip())
    if len(s) < 5:
        return None
    outward = s[:-3]
    inward = s[-3:]
    if not outward or not inward[:1].isdigit():
        return None
    return f"{outward} {inward[0]}"


def ensure_dirs() -> None:
    CACHE.mkdir(exist_ok=True)
    CONFIG.mkdir(exist_ok=True)
    DRIVE_TIME_PARTS.mkdir(exist_ok=True)


def build_sector_points(force: bool = False) -> pd.DataFrame:
    """Build postcode-density centroids and geography lookup per sector.

    The project documents prefer population-weighted centroids. The files
    currently available here do not include separate LSOA population counts, so
    this uses live-unit-postcode density as the weighting proxy and records that
    choice in ``sector_points_audit.json``.
    """
    ensure_dirs()
    if SECTOR_POINTS.exists() and not force:
        return pd.read_parquet(SECTOR_POINTS)

    cols = [
        "pcds",
        "doterm",
        "ctry25cd",
        "lat",
        "long",
        "lsoa11cd",
        "msoa11cd",
        "itl25cd",
        "lad25cd",
        "wd25cd",
    ]
    chunks: list[pd.DataFrame] = []
    total_rows = 0
    kept_rows = 0
    for chunk in pd.read_csv(
        ONSPD,
        usecols=cols,
        dtype={c: "string" for c in cols if c not in {"lat", "long"}},
        chunksize=500_000,
        low_memory=False,
    ):
        total_rows += len(chunk)
        live = chunk["doterm"].isna() | (chunk["doterm"].str.strip() == "")
        chunk = chunk[live & chunk["ctry25cd"].isin(UK_CTRY_CODES)].copy()
        chunk = chunk.dropna(subset=["pcds", "lat", "long"])
        chunk = chunk[(chunk["lat"] > 49) & (chunk["lat"] < 62)]
        chunk = chunk[(chunk["long"] > -9) & (chunk["long"] < 3)]
        chunk["sector"] = chunk["pcds"].map(normalise_sector)
        chunk = chunk.dropna(subset=["sector"])
        kept_rows += len(chunk)
        chunks.append(chunk[["sector", "lat", "long", "ctry25cd", "lsoa11cd", "msoa11cd", "itl25cd", "lad25cd", "wd25cd"]])

    postcodes = pd.concat(chunks, ignore_index=True)
    grouped = postcodes.groupby("sector", sort=True)
    centroids = grouped.agg(
        lat=("lat", "mean"),
        lon=("long", "mean"),
        postcode_count=("sector", "size"),
        ctry25cd=("ctry25cd", lambda x: x.mode(dropna=True).iat[0] if not x.mode(dropna=True).empty else pd.NA),
        lsoa11cd=("lsoa11cd", lambda x: x.mode(dropna=True).iat[0] if not x.mode(dropna=True).empty else pd.NA),
        msoa11cd=("msoa11cd", lambda x: x.mode(dropna=True).iat[0] if not x.mode(dropna=True).empty else pd.NA),
        itl25cd=("itl25cd", lambda x: x.mode(dropna=True).iat[0] if not x.mode(dropna=True).empty else pd.NA),
        lad25cd=("lad25cd", lambda x: x.mode(dropna=True).iat[0] if not x.mode(dropna=True).empty else pd.NA),
        wd25cd=("wd25cd", lambda x: x.mode(dropna=True).iat[0] if not x.mode(dropna=True).empty else pd.NA),
    ).reset_index()
    centroids["is_gb_routing"] = centroids["ctry25cd"].isin(GB_CTRY_CODES)
    centroids["centroid_method"] = "live_postcode_density_weighted"
    centroids.to_parquet(SECTOR_POINTS, index=False)

    audit = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source": str(ONSPD.relative_to(ROOT)),
        "output": str(SECTOR_POINTS.relative_to(ROOT)),
        "total_onspd_rows_seen": int(total_rows),
        "live_uk_postcode_rows_used": int(kept_rows),
        "sector_count": int(centroids["sector"].nunique()),
        "gb_routable_sector_count": int(centroids["is_gb_routing"].sum()),
        "non_gb_sector_count": int((~centroids["is_gb_routing"]).sum()),
        "centroid_method": "live postcode density weighted centroid (proxy for population-weighted centroid)",
        "note": "No separate LSOA population file is present; live postcode density is used as the practical weighting proxy.",
    }
    SECTOR_POINTS_AUDIT.write_text(json.dumps(audit, indent=2), encoding="utf-8")
    return centroids


def build_sector_bridge(force: bool = False) -> pd.DataFrame:
    """Build postcode-count bridge from sector to small-area geographies."""
    ensure_dirs()
    if SECTOR_BRIDGE.exists() and not force:
        return pd.read_parquet(SECTOR_BRIDGE)

    cols = ["pcds", "doterm", "ctry25cd", "lsoa11cd", "msoa11cd", "lad25cd", "wd25cd", "itl25cd"]
    chunks: list[pd.DataFrame] = []
    for chunk in pd.read_csv(
        ONSPD,
        usecols=cols,
        dtype={c: "string" for c in cols},
        chunksize=500_000,
        low_memory=False,
    ):
        live = chunk["doterm"].isna() | (chunk["doterm"].str.strip() == "")
        chunk = chunk[live & chunk["ctry25cd"].isin(UK_CTRY_CODES)].copy()
        chunk["sector"] = chunk["pcds"].map(normalise_sector)
        chunk = chunk.dropna(subset=["sector"])
        chunks.append(chunk[["sector", "ctry25cd", "lsoa11cd", "msoa11cd", "lad25cd", "wd25cd", "itl25cd"]])

    pc = pd.concat(chunks, ignore_index=True)
    bridge = (
        pc.groupby(["sector", "ctry25cd", "lsoa11cd", "msoa11cd", "lad25cd", "wd25cd", "itl25cd"], dropna=False)
        .size()
        .reset_index(name="postcode_count")
    )
    sector_totals = bridge.groupby("sector", as_index=False)["postcode_count"].sum().rename(
        columns={"postcode_count": "sector_postcode_count"}
    )
    bridge = bridge.merge(sector_totals, on="sector", how="left")
    bridge["sector_weight"] = bridge["postcode_count"] / bridge["sector_postcode_count"]
    bridge.to_parquet(SECTOR_BRIDGE, index=False)
    return bridge


def _clean_numeric(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series.replace({"-": 0, "..": np.nan}), errors="coerce")


def _minmax(s: pd.Series) -> pd.Series:
    s = pd.to_numeric(s, errors="coerce")
    lo = s.min(skipna=True)
    hi = s.max(skipna=True)
    if pd.isna(lo) or pd.isna(hi) or hi == lo:
        return pd.Series(np.nan, index=s.index)
    return (s - lo) / (hi - lo)


def _weighted_sector_average(bridge: pd.DataFrame, values: pd.DataFrame, code_col: str, value_col: str) -> pd.DataFrame:
    m = bridge.merge(values[[code_col, value_col]], left_on=code_col, right_on=code_col, how="left")
    m = m.dropna(subset=[value_col])
    m["weighted_value"] = m[value_col] * m["sector_weight"]
    out = m.groupby("sector", as_index=False)["weighted_value"].sum().rename(columns={"weighted_value": value_col})
    return out


def build_band_h_component(force: bool = False) -> pd.DataFrame:
    """Build Band H / equivalent high-value property-stock component."""
    ensure_dirs()
    if SECTOR_BAND_H.exists() and not force:
        return pd.read_parquet(SECTOR_BAND_H)
    bridge = build_sector_bridge(force=False)

    # England & Wales VOA LSOA Band H.
    voa = pd.read_csv(VOA_BAND_H)
    voa = voa[voa["geography"].eq("LSOA")].copy()
    voa["band_h"] = _clean_numeric(voa["band_h"])
    voa["all_properties"] = _clean_numeric(voa["all_properties"])
    voa["band_h_prop_raw"] = voa["band_h"] / voa["all_properties"].replace(0, np.nan)
    ew_vals = voa.rename(columns={"ecode": "lsoa11cd"})[["lsoa11cd", "band_h_prop_raw"]]
    ew_bridge = bridge[bridge["ctry25cd"].isin({"E92000001", "W92000004"})]
    ew = _weighted_sector_average(ew_bridge, ew_vals, "lsoa11cd", "band_h_prop_raw")
    ew["nation"] = "EW"

    # Scotland Data Zone Band H.
    scot = pd.read_excel(SCOTLAND_DWELLINGS, sheet_name="2024", header=4, engine="openpyxl")
    scot = scot.rename(
        columns={
            "Data Zone code": "lsoa11cd",
            "Total number of dwellings": "all_properties",
            "Council Tax band:\nH": "band_h",
        }
    )
    scot["band_h"] = _clean_numeric(scot["band_h"])
    scot["all_properties"] = _clean_numeric(scot["all_properties"])
    scot["band_h_prop_raw"] = scot["band_h"] / scot["all_properties"].replace(0, np.nan)
    s_bridge = bridge[bridge["ctry25cd"].eq("S92000003")]
    sc = _weighted_sector_average(s_bridge, scot[["lsoa11cd", "band_h_prop_raw"]], "lsoa11cd", "band_h_prop_raw")
    sc["nation"] = "S"

    # Northern Ireland capital value top band as Band H equivalent.
    ni_raw = pd.read_csv(NI_CAPITAL_VALUE, encoding="cp1252")
    ni_raw["Number_of_Properties"] = _clean_numeric(ni_raw["Number_of_Properties"])
    ni_tot = ni_raw.groupby("SOA2001", as_index=False)["Number_of_Properties"].sum().rename(
        columns={"Number_of_Properties": "all_properties"}
    )
    ni_h = ni_raw[ni_raw["Capital Value"].astype(str).str.lower().str.contains("more than", na=False)]
    ni_h = ni_h.groupby("SOA2001", as_index=False)["Number_of_Properties"].sum().rename(
        columns={"Number_of_Properties": "band_h"}
    )
    ni = ni_tot.merge(ni_h, on="SOA2001", how="left").fillna({"band_h": 0})
    ni["band_h_prop_raw"] = ni["band_h"] / ni["all_properties"].replace(0, np.nan)
    ni = ni.rename(columns={"SOA2001": "lsoa11cd"})
    ni_bridge = bridge[bridge["ctry25cd"].eq("N92000002")]
    n = _weighted_sector_average(ni_bridge, ni[["lsoa11cd", "band_h_prop_raw"]], "lsoa11cd", "band_h_prop_raw")
    n["nation"] = "NI"

    out = pd.concat([ew, sc, n], ignore_index=True)
    out["band_h_norm"] = out.groupby("nation")["band_h_prop_raw"].transform(_minmax)
    out.to_parquet(SECTOR_BAND_H, index=False)
    return out


def build_income_component(force: bool = False) -> pd.DataFrame:
    """Build income / inverted income-deprivation component."""
    ensure_dirs()
    if SECTOR_INCOME.exists() and not force:
        return pd.read_parquet(SECTOR_INCOME)
    bridge = build_sector_bridge(force=False)

    # England & Wales ONS disposable net annual income at MSOA level.
    ew = pd.read_excel(MSOA_INCOME, sheet_name="Net annual income", header=3, engine="openpyxl")
    ew = ew.rename(
        columns={
            "MSOA code": "msoa11cd",
            "Disposable (net) annual income (£)": "income_raw",
        }
    )
    ew["income_raw"] = _clean_numeric(ew["income_raw"])
    ew_bridge = bridge[bridge["ctry25cd"].isin({"E92000001", "W92000004"})]
    ew_sec = _weighted_sector_average(ew_bridge, ew[["msoa11cd", "income_raw"]], "msoa11cd", "income_raw")
    ew_sec["nation"] = "EW"

    # Scotland income deprivation ratio; lower deprivation = higher affluence.
    scot = pd.read_csv(SCOTLAND_INCOME)
    scot = scot[(scot["FeatureType"].eq("2011 Data Zone")) & (scot["Measurement"].eq("Ratio"))].copy()
    scot["income_raw"] = -_clean_numeric(scot["Value"])
    scot = scot.rename(columns={"FeatureCode": "lsoa11cd"})
    s_bridge = bridge[bridge["ctry25cd"].eq("S92000003")]
    sc_sec = _weighted_sector_average(s_bridge, scot[["lsoa11cd", "income_raw"]], "lsoa11cd", "income_raw")
    sc_sec["nation"] = "S"

    # NI income deprivation proportion; lower deprivation = higher affluence.
    ni = pd.read_excel(NI_INCOME, sheet_name="Income")
    prop_col = [c for c in ni.columns if "equivalised income is below" in str(c)][0]
    ni["income_raw"] = -_clean_numeric(ni[prop_col])
    ni = ni.rename(columns={"SOA2001": "lsoa11cd"})
    ni_bridge = bridge[bridge["ctry25cd"].eq("N92000002")]
    ni_sec = _weighted_sector_average(ni_bridge, ni[["lsoa11cd", "income_raw"]], "lsoa11cd", "income_raw")
    ni_sec["nation"] = "NI"

    out = pd.concat([ew_sec, sc_sec, ni_sec], ignore_index=True)
    # The Scotland/NI sources are deprivation proxies rather than GBP income, so
    # normalise within source/nation to avoid pretending the raw units align.
    out["income_norm"] = out.groupby("nation")["income_raw"].transform(_minmax)
    out.to_parquet(SECTOR_INCOME, index=False)
    return out


def _norm_name(value: object) -> str:
    if pd.isna(value):
        return ""
    return re.sub(r"[^a-z0-9]+", " ", str(value).lower()).strip()


def build_land_registry_component(force: bool = False, chunk_size: int = 750_000) -> pd.DataFrame:
    """Build E/W high-value transaction score from HMLR Price Paid + UK HPI."""
    ensure_dirs()
    if SECTOR_LAND_REG.exists() and not force:
        return pd.read_parquet(SECTOR_LAND_REG)

    hpi = pd.read_csv(UK_HPI, usecols=["Date", "RegionName", "Index"])
    hpi["month"] = pd.to_datetime(hpi["Date"], dayfirst=True, errors="coerce").dt.to_period("M").astype(str)
    hpi["region_key"] = hpi["RegionName"].map(_norm_name)
    hpi["Index"] = pd.to_numeric(hpi["Index"], errors="coerce")
    latest_month = hpi["month"].max()
    latest = (
        hpi[hpi["month"].eq(latest_month)][["region_key", "Index"]]
        .rename(columns={"Index": "latest_index"})
        .dropna()
    )
    hpi = hpi.merge(latest, on="region_key", how="left")
    hpi["index_factor"] = hpi["latest_index"] / hpi["Index"]
    hpi_map = hpi[["region_key", "month", "index_factor"]].dropna()
    hpi_map.to_csv(LAND_REG_INDEXATION_LOG, index=False)

    cutoff = pd.Period(latest_month, freq="M") - 120
    rows = []
    seen = 0
    kept = 0
    unmatched_hpi = 0
    # HMLR Price Paid columns: transaction_id, price, date, postcode, property_type,
    # new_build, duration, paon, saon, street, locality, town, district, county, ppd, status.
    for chunk in pd.read_csv(
        PRICE_PAID,
        header=None,
        usecols=[1, 2, 3, 12],
        names=["price", "date", "postcode", "district"],
        chunksize=chunk_size,
        low_memory=False,
    ):
        seen += len(chunk)
        chunk["price"] = pd.to_numeric(chunk["price"], errors="coerce")
        # Pre-filter below final threshold to avoid unnecessary joins while still
        # allowing older sub-£1m transactions to index above £1m.
        chunk = chunk[chunk["price"] >= 500_000].copy()
        chunk["date"] = pd.to_datetime(chunk["date"], errors="coerce")
        chunk = chunk.dropna(subset=["date", "postcode", "district", "price"])
        chunk["month"] = chunk["date"].dt.to_period("M").astype(str)
        chunk = chunk[chunk["month"] >= str(cutoff)]
        if chunk.empty:
            continue
        chunk["region_key"] = chunk["district"].map(_norm_name)
        chunk = chunk.merge(hpi_map, on=["region_key", "month"], how="left")
        unmatched_hpi += int(chunk["index_factor"].isna().sum())
        chunk = chunk.dropna(subset=["index_factor"])
        chunk["indexed_price"] = chunk["price"] * chunk["index_factor"]
        chunk = chunk[chunk["indexed_price"] >= 1_000_000].copy()
        if chunk.empty:
            continue
        chunk["sector"] = chunk["postcode"].map(normalise_sector)
        chunk = chunk.dropna(subset=["sector"])
        chunk["band_1_2m"] = ((chunk["indexed_price"] >= 1_000_000) & (chunk["indexed_price"] < 2_000_000)).astype(int)
        chunk["band_2_4m"] = ((chunk["indexed_price"] >= 2_000_000) & (chunk["indexed_price"] < 4_000_000)).astype(int)
        chunk["band_4m_plus"] = (chunk["indexed_price"] >= 4_000_000).astype(int)
        kept += len(chunk)
        rows.append(chunk[["sector", "band_1_2m", "band_2_4m", "band_4m_plus"]])

    if rows:
        tx = pd.concat(rows, ignore_index=True)
        out = tx.groupby("sector", as_index=False).agg(
            n_1_2m=("band_1_2m", "sum"),
            n_2_4m=("band_2_4m", "sum"),
            n_4m_plus=("band_4m_plus", "sum"),
            high_value_transactions=("sector", "size"),
        )
    else:
        out = pd.DataFrame(columns=["sector", "n_1_2m", "n_2_4m", "n_4m_plus", "high_value_transactions"])
    out["land_reg_score_raw"] = out["n_1_2m"] + 2 * out["n_2_4m"] + 4 * out["n_4m_plus"]
    out["land_reg_low_volume"] = out["high_value_transactions"] < 20
    out["land_reg_norm"] = _minmax(out["land_reg_score_raw"].where(~out["land_reg_low_volume"]))
    out.to_parquet(SECTOR_LAND_REG, index=False)

    audit = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source": str(PRICE_PAID.relative_to(ROOT)),
        "hpi_source": str(UK_HPI.relative_to(ROOT)),
        "latest_hpi_month": latest_month,
        "cutoff_month": str(cutoff),
        "price_paid_rows_seen": int(seen),
        "indexed_high_value_rows_kept": int(kept),
        "hpi_unmatched_rows_after_prefilter": int(unmatched_hpi),
        "sector_count_with_high_value_transactions": int(out["sector"].nunique()) if not out.empty else 0,
        "low_volume_sector_count": int(out["land_reg_low_volume"].sum()) if not out.empty else 0,
    }
    WEALTH_COMPONENT_AUDIT.write_text(json.dumps({"land_registry": audit}, indent=2), encoding="utf-8")
    return out


def build_wealth_composite(force: bool = False) -> pd.DataFrame:
    """Combine LR, Band H, and income into the final sector wealth composite."""
    ensure_dirs()
    if SECTOR_WEALTH.exists() and not force:
        return pd.read_parquet(SECTOR_WEALTH)

    sectors = build_sector_points(force=False)[["sector", "ctry25cd", "is_gb_routing"]].copy()
    band = build_band_h_component(force=False)
    inc = build_income_component(force=False)
    lr = build_land_registry_component(force=False)

    out = sectors.merge(band[["sector", "nation", "band_h_norm", "band_h_prop_raw"]], on="sector", how="left")
    out = out.merge(inc[["sector", "income_norm", "income_raw"]], on="sector", how="left")
    out = out.merge(lr[["sector", "land_reg_norm", "land_reg_score_raw", "high_value_transactions", "land_reg_low_volume"]], on="sector", how="left")
    out["land_reg_low_volume"] = out["land_reg_low_volume"].apply(lambda value: True if pd.isna(value) else bool(value))

    use_lr = out["land_reg_norm"].notna() & ~out["land_reg_low_volume"]
    out["wealth_composite"] = np.where(
        use_lr,
        0.50 * out["land_reg_norm"] + 0.35 * out["band_h_norm"] + 0.15 * out["income_norm"],
        0.70 * out["band_h_norm"] + 0.30 * out["income_norm"],
    )
    out["wealth_weights_used"] = np.where(use_lr, "lr_0.50_bandh_0.35_income_0.15", "fallback_bandh_0.70_income_0.30")
    out["sector_expected_nation"] = np.select(
        [
            out["ctry25cd"].astype(str).str.startswith(("E", "W")),
            out["ctry25cd"].astype(str).str.startswith("S"),
            out["ctry25cd"].astype(str).str.startswith("N"),
        ],
        ["EW", "S", "NI"],
        default="",
    )
    out["_nation_match"] = out["nation"].fillna("").eq(out["sector_expected_nation"])
    out = (
        out.sort_values(["sector", "_nation_match", "wealth_composite"], ascending=[True, False, False])
        .drop_duplicates("sector", keep="first")
        .drop(columns=["_nation_match"])
        .reset_index(drop=True)
    )
    out["wealth_composite_norm"] = _minmax(out["wealth_composite"])
    out.to_parquet(SECTOR_WEALTH, index=False)

    fallback = out[out["wealth_weights_used"].str.startswith("fallback")][
        ["sector", "ctry25cd", "band_h_norm", "income_norm", "land_reg_norm", "land_reg_low_volume", "wealth_weights_used"]
    ]
    fallback.to_csv(WEALTH_FALLBACK_AUDIT, index=False)
    return out


def write_segment_modes() -> None:
    """Write segment-mode metadata for fitter and downstream volume allocation."""
    ensure_dirs()
    lines = [
        "# Segment-mode metadata for decay-curve fitting and new product allocation",
        "# Generated by scripts/build_decay_inputs.py",
        "segments:",
    ]
    for segment, cfg in SEGMENT_MODE_CONFIG.items():
        key = segment.lower().replace(" ", "_")
        lines.append(f"  {key}:")
        lines.append(f"    label: \"{segment}\"")
        for k, v in cfg.items():
            if isinstance(v, bool):
                lines.append(f"    {k}: {str(v).lower()}")
            else:
                lines.append(f"    {k}: \"{v}\"")
    SEGMENT_MODES.write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_cycle_index(force: bool = False) -> pd.DataFrame:
    """Build 2017-current monthly/quarterly McLaren cycle index by segment."""
    ensure_dirs()
    if MCLAREN_CYCLE_INDEX.exists() and not force:
        return pd.read_csv(MCLAREN_CYCLE_INDEX)

    monthly = pd.read_csv(MCLAREN_MONTHLY)
    lookup = pd.read_excel(SEGMENT_LOOKUP, engine="openpyxl")
    lookup = lookup[["Sub Model", "Segment"]].drop_duplicates()
    df = monthly.merge(lookup, on="Sub Model", how="left")
    if df["Segment"].isna().any():
        missing = sorted(df.loc[df["Segment"].isna(), "Sub Model"].dropna().unique())
        raise ValueError(f"McLaren monthly sub-models missing from segment lookup: {missing}")

    month_cols = [c for c in df.columns if re.match(r"^20\d{2}/\d{2}$", str(c))]
    month_cols = [c for c in month_cols if c >= "2017/01"]
    long = df.melt(
        id_vars=["Segment", "Sub Model"],
        value_vars=month_cols,
        var_name="month",
        value_name="registrations",
    )
    long["registrations"] = pd.to_numeric(long["registrations"], errors="coerce").fillna(0.0)
    long["period"] = pd.PeriodIndex(long["month"].str.replace("/", "-"), freq="M")
    long["quarter"] = long["period"].dt.to_timestamp().dt.to_period("Q").astype(str)

    monthly_seg = (
        long.groupby(["Segment", "period"], as_index=False)["registrations"].sum()
        .sort_values(["Segment", "period"])
    )
    monthly_total = (
        long.groupby(["period"], as_index=False)["registrations"].sum()
        .assign(Segment="ALL")
        .sort_values(["Segment", "period"])
    )
    monthly_seg = pd.concat([monthly_seg, monthly_total], ignore_index=True)

    quarterly = (
        monthly_seg.assign(quarter=monthly_seg["period"].dt.to_timestamp().dt.to_period("Q").astype(str))
        .groupby(["Segment", "quarter"], as_index=False)["registrations"].sum()
        .sort_values(["Segment", "quarter"])
    )

    rows = []
    for segment, g in quarterly.groupby("Segment", sort=False):
        g = g.copy()
        g["smoothed_registrations"] = (
            g["registrations"].rolling(window=4, center=True, min_periods=2).mean()
        )
        base = g.loc[g["quarter"] == "2019Q1", "smoothed_registrations"]
        if base.empty or float(base.iloc[0]) <= 0:
            base_value = float(g.loc[g["smoothed_registrations"] > 0, "smoothed_registrations"].median())
            base_period = "median_positive"
        else:
            base_value = float(base.iloc[0])
            base_period = "2019Q1"
        g["index_value"] = np.where(base_value > 0, g["smoothed_registrations"] / base_value, np.nan)
        g["base_period"] = base_period
        rows.append(g)

    out = pd.concat(rows, ignore_index=True)
    out = out[["Segment", "quarter", "registrations", "smoothed_registrations", "index_value", "base_period"]]
    out.to_csv(MCLAREN_CYCLE_INDEX, index=False)
    return out


def _postcode_area(postcode: object) -> str:
    if pd.isna(postcode):
        return ""
    s = str(postcode).upper().strip()
    m = re.match(r"^([A-Z]+)", s)
    return m.group(1) if m else ""


def build_dealers(force: bool = False) -> pd.DataFrame:
    """Build current dealer table for routing and segment filtering."""
    ensure_dirs()
    if DEALERS_CURRENT.exists() and not force:
        return pd.read_parquet(DEALERS_CURRENT)

    comp = pd.read_excel(COMPETITOR_DEALERS, sheet_name="Dealers", engine="openpyxl")
    comp = comp.rename(
        columns={
            "OEM/Brand": "brand",
            "Dealer Name": "dealer_name",
            "PostCode": "postcode",
            "Dealer Format": "dealer_format",
            "Latitude": "latitude",
            "Longitude": "longitude",
        }
    )
    comp["dealer_source"] = "competitor"
    comp["site_code"] = [
        f"CMP-{i:03d}-{re.sub(r'[^A-Z0-9]+', '', str(b).upper())[:8]}"
        for i, b in enumerate(comp["brand"], start=1)
    ]
    comp = comp[["site_code", "dealer_source", "brand", "dealer_name", "dealer_format", "postcode", "latitude", "longitude"]]

    mcl = pd.read_excel(MCLAREN_DEALERS, engine="openpyxl")
    mcl = mcl.rename(
        columns={
            "Retailer_Code": "site_code",
            "Trading_Name": "dealer_name",
            "Retailer_Type": "dealer_format",
            "Postcode": "postcode",
            "Latitude": "latitude",
            "Longitude": "longitude",
        }
    )
    mcl["dealer_source"] = "mclaren"
    mcl["brand"] = "McLaren"
    mcl = mcl[["site_code", "dealer_source", "brand", "dealer_name", "dealer_format", "postcode", "latitude", "longitude"]]

    dealers = pd.concat([comp, mcl], ignore_index=True)
    dealers["postcode_area"] = dealers["postcode"].map(_postcode_area)
    dealers["latitude"] = pd.to_numeric(dealers["latitude"], errors="coerce")
    dealers["longitude"] = pd.to_numeric(dealers["longitude"], errors="coerce")
    dealers["is_gb_routing"] = (
        dealers["latitude"].notna()
        & dealers["longitude"].notna()
        & ~dealers["postcode_area"].isin(NON_GB_POSTCODE_PREFIXES)
    )
    dealers["dealer_format_normalised"] = dealers["dealer_format"].astype(str).str.strip().str.lower()
    dealers["acquisition_weight"] = np.select(
        [
            dealers["dealer_format_normalised"].str.contains("service only", na=False),
            dealers["dealer_format_normalised"].str.contains("sales only", na=False),
        ],
        [0.0, 0.9],
        default=1.0,
    )
    dealers.to_parquet(DEALERS_CURRENT, index=False)
    dealers.assign(exclusion_reason=np.where(dealers["is_gb_routing"], "", "not routable on GB GraphHopper graph")).to_csv(
        DEALERS_AUDIT, index=False
    )
    return dealers


class GraphhopperClient:
    """Small local GraphHopper /route client for proper road drive times."""

    def __init__(self, base_url: str = "http://127.0.0.1:8989", timeout: float = 10.0, max_workers: int = 16):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_workers = max_workers
        self.session = requests.Session()

    def health(self) -> bool:
        try:
            r = self.session.get(f"{self.base_url}/health", timeout=3)
            return r.status_code == 200
        except requests.RequestException:
            return False

    def route_minutes(self, origin: tuple[float, float], dest: tuple[float, float]) -> float:
        params = {
            "point": [f"{origin[0]},{origin[1]}", f"{dest[0]},{dest[1]}"],
            "profile": "car",
            "calc_points": "false",
            "instructions": "false",
            "points_encoded": "false",
        }
        try:
            r = self.session.get(f"{self.base_url}/route", params=params, timeout=self.timeout)
            if r.status_code != 200:
                return float("nan")
            data = r.json()
            paths = data.get("paths") or []
            if not paths or paths[0].get("time") is None:
                return float("nan")
            return float(paths[0]["time"]) / 1000.0 / 60.0
        except (requests.RequestException, ValueError, KeyError):
            return float("nan")


def _route_dealer_to_sectors(
    client: GraphhopperClient,
    dealer: pd.Series,
    sectors: pd.DataFrame,
    max_workers: int,
) -> pd.DataFrame:
    origin = (float(dealer["latitude"]), float(dealer["longitude"]))
    sector_rows = list(sectors[["sector", "lat", "lon"]].itertuples(index=False, name=None))
    out: list[dict] = []
    t0 = time.time()

    def one(row: tuple[str, float, float]) -> dict:
        sector, lat, lon = row
        return {
            "site_code": dealer["site_code"],
            "dealer_source": dealer["dealer_source"],
            "brand": dealer["brand"],
            "dealer_name": dealer["dealer_name"],
            "dealer_format": dealer["dealer_format"],
            "acquisition_weight": dealer["acquisition_weight"],
            "sector": sector,
            "drive_time_min": client.route_minutes(origin, (float(lat), float(lon))),
        }

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [pool.submit(one, row) for row in sector_rows]
        for i, fut in enumerate(as_completed(futures), start=1):
            out.append(fut.result())
            if i % 2500 == 0:
                elapsed = max(time.time() - t0, 0.001)
                print(f"    {dealer['site_code']}: {i:,}/{len(sector_rows):,} ({i / elapsed:.0f} routes/s)")
    return pd.DataFrame(out)


def build_drive_time_matrix(force: bool = False, limit_dealers: int | None = None, max_workers: int = 16) -> pd.DataFrame:
    """Build checkpointed dealer x GB-sector road drive-time matrix."""
    ensure_dirs()
    dealers = build_dealers(force=False)
    sectors = build_sector_points(force=False)
    sectors = sectors[sectors["is_gb_routing"]].copy()
    dealers = dealers[(dealers["is_gb_routing"]) & (dealers["acquisition_weight"] > 0)].copy()
    dealers = dealers.sort_values(["dealer_source", "brand", "dealer_name", "site_code"]).reset_index(drop=True)
    if limit_dealers is not None:
        dealers = dealers.head(limit_dealers)

    client = GraphhopperClient(max_workers=max_workers)
    if not client.health():
        raise RuntimeError("GraphHopper is not reachable at http://127.0.0.1:8989/health")

    part_paths = []
    for _, dealer in dealers.iterrows():
        part_path = DRIVE_TIME_PARTS / f"{dealer['site_code']}.parquet"
        part_paths.append(part_path)
        if part_path.exists() and not force:
            print(f"skip existing {part_path.name}")
            continue
        print(f"routing {dealer['site_code']} {dealer['brand']} - {dealer['dealer_name']}")
        part = _route_dealer_to_sectors(client, dealer, sectors, max_workers=max_workers)
        part.to_parquet(part_path, index=False)

    existing_parts = [p for p in part_paths if p.exists()]
    matrix = pd.concat([pd.read_parquet(p) for p in existing_parts], ignore_index=True)
    matrix.to_parquet(DRIVE_TIME_MATRIX, index=False)
    matrix[matrix["dealer_source"] == "competitor"].to_parquet(COMPETITOR_DRIVE_TIME_MATRIX, index=False)
    matrix[matrix["dealer_source"] == "mclaren"].to_parquet(MCLAREN_DRIVE_TIME_MATRIX, index=False)
    return matrix


def main() -> None:
    parser = argparse.ArgumentParser(description="Build decay-model inputs.")
    parser.add_argument(
        "target",
        choices=[
            "sector-points",
            "sector-bridge",
            "cycle-index",
            "segment-modes",
            "dealers",
            "band-h",
            "income",
            "land-reg",
            "wealth-composite",
            "drive-times",
            "all",
        ],
    )
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--limit-dealers", type=int, default=None)
    parser.add_argument("--max-workers", type=int, default=16)
    args = parser.parse_args()

    if args.target in {"sector-points", "all"}:
        sp = build_sector_points(force=args.force)
        print(f"sector_points: {len(sp):,} rows, {sp['sector'].nunique():,} sectors -> {SECTOR_POINTS}")
    if args.target in {"sector-bridge", "all"}:
        bridge = build_sector_bridge(force=args.force)
        print(f"sector_geography_bridge: {len(bridge):,} rows, {bridge['sector'].nunique():,} sectors -> {SECTOR_BRIDGE}")
    if args.target in {"segment-modes", "all"}:
        write_segment_modes()
        print(f"segment_modes -> {SEGMENT_MODES}")
    if args.target in {"cycle-index", "all"}:
        ci = build_cycle_index(force=args.force)
        print(f"mclaren_cycle_index: {len(ci):,} rows -> {MCLAREN_CYCLE_INDEX}")
    if args.target in {"dealers", "all"}:
        dealers = build_dealers(force=args.force)
        print(f"dealers_current: {len(dealers):,} rows -> {DEALERS_CURRENT}")
        print(dealers.groupby(["dealer_source", "is_gb_routing"])["site_code"].count())
    if args.target in {"band-h", "all"}:
        band_h = build_band_h_component(force=args.force)
        print(f"sector_band_h: {len(band_h):,} rows -> {SECTOR_BAND_H}")
        print(band_h.groupby("nation")["sector"].count())
    if args.target in {"income", "all"}:
        income = build_income_component(force=args.force)
        print(f"sector_msoa_income: {len(income):,} rows -> {SECTOR_INCOME}")
        print(income.groupby("nation")["sector"].count())
    if args.target in {"land-reg", "all"}:
        land_reg = build_land_registry_component(force=args.force)
        print(f"sector_land_reg_score: {len(land_reg):,} rows -> {SECTOR_LAND_REG}")
        print(land_reg[["high_value_transactions", "land_reg_score_raw", "land_reg_norm"]].describe().to_string())
    if args.target in {"wealth-composite", "all"}:
        wealth = build_wealth_composite(force=args.force)
        print(f"sector_wealth_composite: {len(wealth):,} rows -> {SECTOR_WEALTH}")
        print(wealth["wealth_weights_used"].value_counts().to_string())
    if args.target in {"drive-times", "all"}:
        matrix = build_drive_time_matrix(
            force=args.force,
            limit_dealers=args.limit_dealers,
            max_workers=args.max_workers,
        )
        print(f"drive_time_matrix: {len(matrix):,} rows -> {DRIVE_TIME_MATRIX}")


if __name__ == "__main__":
    main()
