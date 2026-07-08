"""
network_strategy_api.py
=======================

Thin data-access layer for the Network Strategy UI endpoints.

Design
------
- No Flask imports here. Functions return plain dicts / lists, so they
  are unit-testable and reusable for JSON APIs and CSV exports.
- Backed by `data_loader.py` (canonical I/O) and
  `network_strategy_service.py` (compute + cached artefacts).
- All functions are cheap: they read pre-built parquet / geojson caches.
  The heavy builds live in scripts/build_network_strategy_caches.py.
"""

from __future__ import annotations

import json
import math
import os
import time
from typing import Dict, Iterable, List, Optional

import numpy as np
import pandas as pd

import data_loader as dl
import decay_model as dm
import network_strategy_service as ns


def _safe_num(x, default=None):
    if x is None:
        return default
    try:
        if pd.isna(x):
            return default
    except (TypeError, ValueError):
        pass
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


# Per-dealer accent colours (dark-theme safe). Seeded by Site_Code for stability.
# Picked to be visually distinct from --mclaren-orange (#FF6B00), which is
# reserved for brand / selection highlights.
_DEALER_PALETTE = [
    "#4FC3F7",  # light blue
    "#81C784",  # green
    "#F06292",  # pink
    "#BA68C8",  # purple
    "#FFD54F",  # amber
    "#4DD0E1",  # cyan
    "#AED581",  # lime
    "#FF8A65",  # coral
    "#9575CD",  # deep purple
    "#A1887F",  # brown
]


def _colour_for(site_code: str) -> str:
    if not site_code:
        return "#808080"
    idx = (sum(ord(c) for c in site_code)) % len(_DEALER_PALETTE)
    return _DEALER_PALETTE[idx]


# =====================================================================
# Dealers
# =====================================================================
def get_dealers_payload() -> List[Dict]:
    """Return the list of UK Full Sales and Service dealers."""
    df = dl.get_network_strategy_dealers()
    rows: List[Dict] = []
    for r in df.itertuples(index=False):
        code = str(getattr(r, "Site_Code", "") or "").strip()
        rows.append({
            "Site_Code":    code,
            "Retailer_Code": str(getattr(r, "Retailer_Code", "") or "").strip(),
            "Trading_Name": str(getattr(r, "Trading_Name", "") or ""),
            "City":         str(getattr(r, "City", "") or ""),
            "Latitude":     _safe_num(getattr(r, "Latitude", None)),
            "Longitude":    _safe_num(getattr(r, "Longitude", None)),
            "Colour":       _colour_for(code),
        })
    return rows


# =====================================================================
# Catchments GeoJSON  (dissolved per dealer + band)
# =====================================================================
def get_catchments_payload(simplify_deg: float = 0.003) -> Dict:
    """
    Return the dealer-band catchments GeoJSON with:

      - a client-friendly simplification applied on-the-fly (~300 m), and
      - overlap resolution: no two features share area. The dissolve step
        in `network_strategy_service.dissolve_catchments` intentionally
        over-buffers sector polygons (~3 km seal buffer) to close small
        gaps before unioning — which can leave neighbouring dealers'
        catchments slightly overlapping. Methodology §8 states "never
        overlaps between dealers", so we clip each feature against the
        running union of everything drawn before it.

    Priority order (first-come keeps disputed pixels):
        60-min catchments > 90-min catchments > unassigned (white-space).

    This is deliberately done on the API layer rather than the cache so
    adjustments don't require rebuilding the (slow) dissolve pipeline.
    """
    fc = dl.get_network_strategy_catchments()
    if fc is None:
        return {"type": "FeatureCollection", "features": [], "_status": "no_cache"}

    from shapely.geometry import shape, mapping
    from shapely.ops import unary_union
    from shapely.validation import make_valid

    band_priority = ("60min", "90min", "unassigned")
    grouped: Dict[str, List[Dict]] = {b: [] for b in band_priority}
    for feat in fc.get("features", []):
        band = (feat.get("properties") or {}).get("Band", "unassigned")
        grouped.setdefault(band, []).append(feat)

    out_features: List[Dict] = []
    claimed = None  # running union of everything kept so far

    for band_key in band_priority:
        for feat in grouped.get(band_key, []):
            props = dict(feat.get("properties") or {})
            code = props.get("Assigned_Site_Code")
            band = props.get("Band", "unassigned")
            props["Colour"] = ("#555555"
                               if (code is None or band == "unassigned")
                               else _colour_for(str(code)))

            geom_in = feat.get("geometry")
            if not geom_in:
                continue

            try:
                g = make_valid(shape(geom_in))
                # Simplify FIRST so the `claimed` running union and each
                # emitted feature are both in simplified form. If we
                # simplified afterwards, Douglas-Peucker could nudge the
                # boundary outward by up to `simplify_deg` and reintroduce
                # overlap with the previous claim.
                if simplify_deg > 0:
                    g = make_valid(g.simplify(simplify_deg, preserve_topology=True))
                if g.is_empty:
                    continue
                if claimed is not None and not claimed.is_empty:
                    g = make_valid(g.difference(claimed))
                if g.is_empty:
                    # Entirely consumed by higher-priority neighbours.
                    continue
                claimed = unary_union([claimed, g]) if claimed is not None else g
                out_features.append({
                    "type": "Feature",
                    "properties": props,
                    "geometry": mapping(g),
                })
            except Exception:
                # On failure, fall back to the raw (possibly overlapping)
                # geometry so the dealer still renders.
                out_features.append({
                    "type": "Feature",
                    "properties": props,
                    "geometry": geom_in,
                })

    return {"type": "FeatureCollection", "features": out_features}


# =====================================================================
# Summary table for the sidebar
# =====================================================================
def get_summary_payload() -> Dict:
    dealers = dl.get_network_strategy_dealers()
    assigns = dl.get_network_strategy_assignment()
    points  = dl.get_network_strategy_sector_points()

    if assigns.empty:
        return {
            "dealers": [],
            "totals": {"sectors_60": 0, "sectors_90": 0,
                       "sectors_unassigned": 0, "sectors_total": 0},
        }

    centroids = points[points["Point_Index"] == 0][["Sector", "Postcode_Count"]]
    assigns_j = assigns.merge(centroids, on="Sector", how="left")

    rows = []
    for d in dealers.itertuples(index=False):
        code = str(getattr(d, "Site_Code", "")).strip()
        own = assigns_j[assigns_j["Assigned_Site_Code"] == code]
        b60 = own[own["Band"] == "60min"]
        b90 = own[own["Band"] == "90min"]
        rows.append({
            "Site_Code":     code,
            "Trading_Name":  str(getattr(d, "Trading_Name", "") or ""),
            "City":          str(getattr(d, "City", "") or ""),
            "Colour":        _colour_for(code),
            "Sectors_60":    int(len(b60)),
            "Sectors_90":    int(len(b90)),
            "Sectors_Total": int(len(b60) + len(b90)),
            "Postcode_Count_60":    int(b60["Postcode_Count"].fillna(0).sum()),
            "Postcode_Count_Total": int(own["Postcode_Count"].fillna(0).sum()),
            "Median_Minutes_Own":   _safe_num(
                own["Drive_Time_Min"].median() if len(own) else None
            ),
        })

    rows.sort(key=lambda r: r["Sectors_Total"], reverse=True)

    n_unassigned = int((assigns["Band"] == "unassigned").sum())
    n_60 = int((assigns["Band"] == "60min").sum())
    n_90 = int((assigns["Band"] == "90min").sum())

    return {
        "dealers": rows,
        "totals": {
            "sectors_60":         n_60,
            "sectors_90":         n_90,
            "sectors_unassigned": n_unassigned,
            "sectors_total":      int(len(assigns)),
        },
    }


# =====================================================================
# Registration markers (competitor + McLaren sales overlay)
# =====================================================================
def get_registrations_payload(
    year: Optional[int] = None,
    segment: Optional[str] = None,
    brand: Optional[str] = None,
    sub_model: Optional[str] = None,
    top_n: Optional[int] = None,
) -> Dict:
    regs = dl.get_network_strategy_registrations()
    if regs.empty:
        return {
            "filters":   {"year": year, "segment": segment,
                          "brand": brand, "sub_model": sub_model, "top_n": top_n},
            "segments":  [], "years": [], "brands": [], "sub_models": [],
            "points":    [], "total_units": 0,
        }

    available_segments = sorted(
        s for s in regs["Segment"].dropna().unique().tolist() if s
    )
    available_years = sorted(
        int(y) for y in regs["Year"].dropna().unique().tolist()
    )
    available_brands = sorted(
        b for b in regs["Brand"].dropna().unique().tolist() if b
    )
    available_sub_models = sorted(
        s for s in regs["Sub_Model"].dropna().unique().tolist() if s
    )

    f = regs
    if year is not None:
        f = f[f["Year"] == int(year)]
    if segment is not None:
        f = f[f["Segment"] == segment]
    if brand is not None:
        f = f[f["Brand"].astype(str).str.lower() == str(brand).lower()]
    if sub_model is not None:
        f = f[f["Sub_Model"].astype(str).str.lower() == str(sub_model).lower()]

    # Per-policy: rows without a mapped Segment are excluded from the map.
    f = f[f["Segment"].notna()]

    if f.empty:
        return {
            "filters":  {"year": year, "segment": segment,
                         "brand": brand, "sub_model": sub_model, "top_n": top_n},
            "segments": available_segments, "years": available_years,
            "brands":   available_brands, "sub_models": available_sub_models,
            "points":   [], "total_units": 0,
        }

    # Aggregate units per sector; capture dominant segment for colouring.
    sector_units = (
        f.groupby("Sector", dropna=True)
         .agg(units=("Units", "sum"),
              segment=("Segment", lambda x: x.mode().iloc[0] if not x.empty else ""))
         .reset_index()
    )
    sector_units["Sector"] = sector_units["Sector"].astype(str).str.strip().str.upper()

    points = dl.get_network_strategy_sector_points()
    if points.empty:
        centroids = pd.DataFrame(columns=["Sector", "Lat", "Lon"])
    else:
        centroids = points[points["Point_Index"] == 0][["Sector", "Lat", "Lon"]]
        centroids["Sector"] = centroids["Sector"].astype(str).str.strip().str.upper()

    merged = sector_units.merge(centroids, on="Sector", how="left")
    merged = merged.dropna(subset=["Lat", "Lon"])
    merged = merged[merged["units"] > 0]

    if top_n is not None and top_n > 0:
        merged = merged.sort_values("units", ascending=False).head(int(top_n))

    pts = [
        {
            "sector":  str(row.Sector),
            "lat":     float(row.Lat),
            "lon":     float(row.Lon),
            "units":   int(row.units),
            "segment": str(getattr(row, "segment", "")) or "",
        }
        for row in merged.itertuples(index=False)
    ]

    return {
        "filters":     {"year": year, "segment": segment, "brand": brand,
                        "sub_model": sub_model, "top_n": top_n},
        "segments":    available_segments,
        "years":       available_years,
        "brands":      available_brands,
        "sub_models":  available_sub_models,
        "points":      pts,
        "total_units": int(merged["units"].sum()),
    }


# =====================================================================
# Registrations aggregated per dealer (drives the Dealer Coverage table
# when the user changes the year / segment / brand filters).
# =====================================================================
def get_registrations_by_dealer_payload(
    year: Optional[int] = None,
    segment: Optional[str] = None,
    brand: Optional[str] = None,
    sub_model: Optional[str] = None,
) -> Dict:
    """
    Join filtered registrations to the sector-dealer assignment and return
    a per-dealer rollup plus the white-space ("Open Points") total.

    Response shape:
        {
          "filters":   {"year":..., "segment":..., "brand":...},
          "by_dealer": {
              "<site_code>": {
                  "units_60":  int,
                  "units_90":  int,
                  "units_total": int,
                  "sectors_with_regs": int,
              }, ...
          },
          "open_points": {
              "sectors_total":        int,
              "sectors_with_regs":    int,
              "units":                int,
              "postcode_count_total": int,
          },
          "total_units":            int,
          "total_units_in_network": int,
        }
    """
    regs    = dl.get_network_strategy_registrations()
    assigns = dl.get_network_strategy_assignment()
    points  = dl.get_network_strategy_sector_points()

    empty = {
        "filters":    {"year": year, "segment": segment, "brand": brand},
        "by_dealer":  {},
        "open_points": {"sectors_total": 0, "sectors_with_regs": 0,
                        "units": 0, "postcode_count_total": 0},
        "total_units":            0,
        "total_units_in_network": 0,
    }
    if regs.empty or assigns.empty:
        return empty

    f = regs
    if year is not None:
        f = f[f["Year"] == int(year)]
    if segment is not None:
        f = f[f["Segment"] == segment]
    if brand is not None:
        f = f[f["Brand"].astype(str).str.lower() == str(brand).lower()]

    f = f[f["Segment"].notna()]

    sector_units = (
        f.groupby("Sector", dropna=True)["Units"]
         .sum()
         .reset_index()
         .rename(columns={"Units": "units"})
    )
    sector_units["Sector"] = sector_units["Sector"].astype(str).str.strip().str.upper()

    assigns = assigns.copy()
    assigns["Sector"] = assigns["Sector"].astype(str).str.strip().str.upper()
    joined = assigns.merge(sector_units, on="Sector", how="left")
    joined["units"] = joined["units"].fillna(0).astype(int)

    by_dealer = {}
    network = joined[joined["Assigned_Site_Code"].notna()]
    for code, grp in network.groupby("Assigned_Site_Code"):
        code = str(code).strip()
        u60 = int(grp[grp["Band"] == "60min"]["units"].sum())
        u90 = int(grp[grp["Band"] == "90min"]["units"].sum())
        by_dealer[code] = {
            "units_60":          u60,
            "units_90":          u90,
            "units_total":       u60 + u90,
            "sectors_with_regs": int((grp["units"] > 0).sum()),
        }

    open_points_df = joined[joined["Assigned_Site_Code"].isna() |
                            (joined["Band"] == "unassigned")]
    open_units = int(open_points_df["units"].sum())
    open_with_regs = int((open_points_df["units"] > 0).sum())

    postcode_count_total = 0
    if not points.empty:
        centroids = points[points["Point_Index"] == 0][["Sector", "Postcode_Count"]].copy()
        centroids["Sector"] = centroids["Sector"].astype(str).str.strip().str.upper()
        op_sectors = open_points_df["Sector"].astype(str).str.strip().str.upper().unique()
        postcode_count_total = int(
            centroids[centroids["Sector"].isin(op_sectors)]["Postcode_Count"]
            .fillna(0).sum()
        )

    total_network = int(sum(d["units_total"] for d in by_dealer.values()))

    return {
        "filters":    {"year": year, "segment": segment, "brand": brand},
        "by_dealer":  by_dealer,
        "open_points": {
            "sectors_total":        int(len(open_points_df)),
            "sectors_with_regs":    open_with_regs,
            "units":                open_units,
            "postcode_count_total": postcode_count_total,
        },
        "total_units":            total_network + open_units,
        "total_units_in_network": total_network,
    }


# =====================================================================
# Sector-level detail (hover / click)
# =====================================================================
def get_sectors_sample_payload(sectors: Iterable[str]) -> Dict:
    codes = [str(s).strip().upper() for s in sectors if s]
    if not codes:
        return {"sectors": []}

    assigns = dl.get_network_strategy_assignment()
    matrix  = dl.get_network_strategy_matrix()
    points  = dl.get_network_strategy_sector_points()

    a = assigns[assigns["Sector"].isin(codes)] if not assigns.empty else pd.DataFrame()
    m = matrix[matrix["Sector"].isin(codes)]   if not matrix.empty  else pd.DataFrame()
    c = (points[(points["Point_Index"] == 0) & (points["Sector"].isin(codes))]
         [["Sector", "Lat", "Lon", "Postcode_Count"]]
         if not points.empty else pd.DataFrame())

    out = []
    for s in codes:
        arow = a[a["Sector"] == s]
        centr = c[c["Sector"] == s]
        drives = m[m["Sector"] == s].sort_values("Drive_Time_Min")
        out.append({
            "sector": s,
            "assigned_site_code": (
                arow["Assigned_Site_Code"].iloc[0]
                if len(arow) and pd.notna(arow["Assigned_Site_Code"].iloc[0]) else None
            ),
            "band":  arow["Band"].iloc[0] if len(arow) else "unknown",
            "lat":   _safe_num(centr["Lat"].iloc[0])  if len(centr) else None,
            "lon":   _safe_num(centr["Lon"].iloc[0])  if len(centr) else None,
            "postcode_count": int(centr["Postcode_Count"].iloc[0]) if len(centr) else 0,
            "drives": [
                {"site_code": str(row.Site_Code),
                 "minutes":   _safe_num(row.Drive_Time_Min)}
                for row in drives.itertuples(index=False)
            ],
        })
    return {"sectors": out}


# =====================================================================
# Volume Planning & Impact Analysis
# =====================================================================
#
# The Volume Planning page owns every "what units do we want to sell"
# decision: per-segment UK annual targets, and a CAGR-style market-growth
# multiplier. Its output is persisted as volume_plan.json under the
# same _cache folder as the other artefacts — the file is the single
# source of truth for the plan and is read back by Impact Analysis.
#
# Impact Analysis owns every "what does the network look like" decision:
# remove existing dealers and add new ones. Both pages share the
# scenario recompute pipeline below.
#
# Methodology reference: NETWORK_STRATEGY_METHODOLOGY.md §10.
#
# Baseline projection
# -------------------
# For each segment s the user sets a UK annual target T[s] and a market
# growth multiplier g. Effective target = T[s] (the CAGR is informational
# on the volume planning page — it shows what % share T[s] implies of a
# grown market; the target itself is the McLaren ambition).
# For every sector i:
#
#   if McLaren has any sales in segment s:
#       share_i_s = mclaren_units(i, s) / mclaren_units_total(s)
#   else:  # e.g. SUV today — fall back to market distribution
#       share_i_s = market_units(i, s)  / market_units_total(s)
#
# Sector projected units = sum over s of share_i_s * T[s].
# Rolled up per assigned dealer; unassigned sectors become Open Points.
#
# Scenario recompute (Impact Analysis)
# ------------------------------------
# 1. Remove dealers: drop Site_Code rows from the drive-time matrix, rerun
#    ns.assign_sectors(exclude_dealers=...). No Graphhopper calls.
# 2. Add dealers: compute one matrix row for each new location. We try
#    Graphhopper first (accurate, ~0.5 s) and fall back to a
#    distance-calibrated great-circle estimate if Graphhopper is not
#    running. Fallback rows are tagged `estimated=True` in the payload
#    so the UI can warn.
# 3. For every sector whose scenario band is 'unassigned' but was
#    previously covered, apply the **open-point penalty** — a segment-
#    weighted ratio of McLaren's share in today's unassigned sectors vs
#    today's covered sectors. That's the "loss of units based on them
#    returning to an open point market share" from methodology §10.2.

# UK annual volume defaults (rough plan numbers — user tweaks on the page).
_DEFAULT_SEGMENT_TARGETS = {
    "Core Supercar":   700,
    "GT":              300,
    "Upper Supercar":  150,
    "Upper GT":        150,
    "Hypercar":         80,
    "SUV":             400,
}

_MCLAREN_BRAND = "mclaren"

# Persistence — volume plan sits alongside the other ns caches so it
# rebuilds cleanly when the cache folder is wiped.
_VOLUME_PLAN_PATH = os.path.join(
    os.path.dirname(ns.NS_CACHE_ASSIGNMENT), "volume_plan.json"
)

# Seed for add-dealer Site_Codes so they never collide with real ones.
_SCENARIO_SITE_CODE_PREFIX = "NEW-"


def _mclaren_segments(regs: pd.DataFrame) -> List[str]:
    """Segments with at least one McLaren-branded row of real units."""
    if regs.empty:
        return []
    m = regs[
        (regs["Brand"].astype(str).str.lower() == _MCLAREN_BRAND) &
        (regs["Units"].fillna(0) > 0) &
        (regs["Segment"].notna())
    ]
    return sorted(m["Segment"].dropna().unique().tolist())


# --------------------------------------------------------------------- #
#  Volume plan persistence                                              #
# --------------------------------------------------------------------- #
def _read_volume_plan_file() -> Optional[Dict]:
    if not os.path.exists(_VOLUME_PLAN_PATH):
        return None
    try:
        with open(_VOLUME_PLAN_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def _write_volume_plan_file(plan: Dict) -> None:
    os.makedirs(os.path.dirname(_VOLUME_PLAN_PATH), exist_ok=True)
    with open(_VOLUME_PLAN_PATH, "w", encoding="utf-8") as f:
        json.dump(plan, f, indent=2)


def _coerce_targets(targets: Optional[Dict]) -> Dict[str, float]:
    """Turn a user-supplied targets dict into a clean {segment: float}."""
    out: Dict[str, float] = {}
    if not targets:
        return {}
    for k, v in targets.items():
        if k is None:
            continue
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if f < 0:
            f = 0.0
        out[str(k)] = f
    return out


def _active_volume_plan(
    segments: Optional[List[str]] = None,
    override_targets: Optional[Dict[str, float]] = None,
    override_cagr_pct: Optional[float] = None,
    override_years: Optional[float] = None,
) -> Dict:
    """
    Resolve the "live" volume plan to use for a computation.

    Precedence (highest wins):
      1. explicit override args (e.g. a POSTed scenario body)
      2. saved volume_plan.json on disk
      3. _DEFAULT_SEGMENT_TARGETS / cagr=0 / years=0
    """
    saved = _read_volume_plan_file() or {}
    saved_targets = _coerce_targets(saved.get("targets"))

    targets: Dict[str, float] = {}
    if segments:
        for s in segments:
            if override_targets and s in override_targets:
                targets[s] = float(override_targets[s])
            elif s in saved_targets:
                targets[s] = saved_targets[s]
            else:
                targets[s] = float(_DEFAULT_SEGMENT_TARGETS.get(s, 0))
    else:
        # no segment list supplied — merge whatever we know
        base = dict(_DEFAULT_SEGMENT_TARGETS)
        base.update(saved_targets)
        if override_targets:
            base.update({k: float(v) for k, v in _coerce_targets(override_targets).items()})
        targets = base

    if override_cagr_pct is not None:
        cagr = float(override_cagr_pct)
    else:
        cagr = float(saved.get("cagr_pct") or 0.0)

    if override_years is not None:
        years = float(override_years)
    else:
        years = float(saved.get("years") or 0.0)

    return {"targets": targets, "cagr_pct": cagr, "years": years}


# --------------------------------------------------------------------- #
#  Segment performance  (current McLaren units + market units + shares) #
# --------------------------------------------------------------------- #
def _latest_year(regs: pd.DataFrame) -> Optional[int]:
    if regs.empty or "Year" not in regs.columns:
        return None
    years = pd.to_numeric(regs["Year"], errors="coerce").dropna().astype(int)
    return int(years.max()) if not years.empty else None


def _segment_performance_frame(regs: pd.DataFrame) -> pd.DataFrame:
    """
    Per-segment current McLaren units, market units, McLaren share.

    Uses the most recent year in the registrations file so the Volume
    Planning page always quotes "current performance" against the
    freshest data — typical output columns:

        Segment, mclaren_units, market_units, mclaren_share, year
    """
    if regs.empty:
        return pd.DataFrame(columns=["Segment", "mclaren_units", "market_units",
                                     "mclaren_share", "year"])

    year = _latest_year(regs)
    df = regs.copy()
    df["Units"] = pd.to_numeric(df["Units"], errors="coerce").fillna(0)
    if year is not None and "Year" in df.columns:
        df = df[pd.to_numeric(df["Year"], errors="coerce") == year]
    df = df[df["Segment"].notna()]

    brand_lc = df["Brand"].astype(str).str.lower()
    market = df.groupby("Segment")["Units"].sum()
    mclaren = df[brand_lc == _MCLAREN_BRAND].groupby("Segment")["Units"].sum()

    out = pd.concat([mclaren.rename("mclaren_units"),
                     market.rename("market_units")], axis=1).fillna(0.0)
    out["mclaren_share"] = (out["mclaren_units"] /
                            out["market_units"].where(out["market_units"] > 0, 1.0))
    out.loc[out["market_units"] <= 0, "mclaren_share"] = 0.0
    out = out.reset_index().rename(columns={"index": "Segment"})
    out["year"] = year
    return out


# --------------------------------------------------------------------- #
#  Open-point penalty                                                   #
#                                                                       #
#  McLaren's share of the market is much lower in sectors where there   #
#  is no dealer within 90 min — the "white-space baseline" from         #
#  methodology §10.2. We express that as a per-segment multiplier we    #
#  apply to a sector's projected units if it drops out of coverage in a #
#  scenario. Values are <= 1.                                           #
# --------------------------------------------------------------------- #
def _openpoint_penalty_by_segment(
    regs: pd.DataFrame,
    assigns: pd.DataFrame,
) -> Dict[str, float]:
    if regs.empty or assigns.empty:
        return {}

    a = assigns[["Sector", "Band"]].copy()
    a["Sector"] = a["Sector"].astype(str).str.strip().str.upper()
    a["covered"] = a["Band"].isin(["60min", "90min"])
    covered_map = dict(zip(a["Sector"], a["covered"]))

    r = regs.copy()
    r["Sector"] = r["Sector"].astype(str).str.strip().str.upper()
    r["Units"] = pd.to_numeric(r["Units"], errors="coerce").fillna(0)
    r = r[r["Segment"].notna()]
    # Use .map(...) then fill with False — coerce to bool explicitly so
    # pandas doesn't emit the downcast FutureWarning (v2+).
    r["covered"] = r["Sector"].map(covered_map).astype("object").where(
        r["Sector"].map(covered_map).notna(), False
    ).astype(bool)

    brand_lc = r["Brand"].astype(str).str.lower()
    mcl = r[brand_lc == _MCLAREN_BRAND]

    out: Dict[str, float] = {}
    for seg, grp in mcl.groupby("Segment"):
        mkt = r[r["Segment"] == seg]
        mkt_cov = float(mkt[mkt["covered"]]["Units"].sum())
        mkt_op  = float(mkt[~mkt["covered"]]["Units"].sum())
        mcl_cov = float(grp[grp["covered"]]["Units"].sum())
        mcl_op  = float(grp[~grp["covered"]]["Units"].sum())

        share_cov = mcl_cov / mkt_cov if mkt_cov > 0 else 0.0
        share_op  = mcl_op  / mkt_op  if mkt_op  > 0 else 0.0
        if share_cov <= 0:
            out[seg] = 1.0
        else:
            ratio = share_op / share_cov
            # Clamp: if the sample is tiny we can see ratios above 1 which
            # would imply a gain from dropping coverage — which is never
            # the intended direction. Cap at 1.0.
            out[seg] = float(min(max(ratio, 0.0), 1.0))
    return out


# --------------------------------------------------------------------- #
#  Dealer average market share by band                                  #
#                                                                       #
#  When a sector is reassigned from a removed dealer to a neighbour,   #
#  we project its units using the receiving dealer's average McLaren    #
#  market share across their current 60-min (or 90-min) catchment.     #
# --------------------------------------------------------------------- #
def _dealer_avg_share_by_band(
    regs: pd.DataFrame,
    base_assigns: pd.DataFrame,
) -> Dict[tuple, float]:
    """
    For each (site_code, band) in the baseline, compute McLaren's average
    market share (total McLaren units / total market units) across all
    assigned sectors in that band.

    Returns: {(site_code, '60min'): share, (site_code, '90min'): share, ...}
    """
    if regs.empty or base_assigns.empty:
        return {}

    r = regs.copy()
    r["Sector"] = r["Sector"].astype(str).str.strip().str.upper()
    r["Units"] = pd.to_numeric(r["Units"], errors="coerce").fillna(0)
    r = r[r["Segment"].notna()]

    sector_market  = r.groupby("Sector")["Units"].sum()
    sector_mclaren = (
        r[r["Brand"].astype(str).str.lower() == _MCLAREN_BRAND]
        .groupby("Sector")["Units"].sum()
    )

    a = base_assigns[base_assigns["Band"].isin(["60min", "90min"])].copy()
    a["Sector"] = a["Sector"].astype(str).str.strip().str.upper()
    a = a[a["Assigned_Site_Code"].notna()]

    out: Dict[tuple, float] = {}
    for (code, band), grp in a.groupby(["Assigned_Site_Code", "Band"]):
        code = str(code)
        if not code:
            continue
        sectors = grp["Sector"].tolist()
        mkt = float(sector_market.reindex(sectors).fillna(0).sum())
        mcl = float(sector_mclaren.reindex(sectors).fillna(0).sum())
        out[(code, band)] = mcl / mkt if mkt > 0 else 0.0
    return out


def _network_avg_share_by_band(
    regs: pd.DataFrame,
    base_assigns: pd.DataFrame,
) -> Dict[str, float]:
    """
    UK-wide average McLaren market share across all currently-covered sectors,
    computed separately for the 60-min and 90-min bands.

    Used to project volume for sectors absorbed by a newly-added dealer that
    has no history of its own.

    Returns: {'60min': share, '90min': share}
    """
    if regs.empty or base_assigns.empty:
        return {}

    r = regs.copy()
    r["Sector"] = r["Sector"].astype(str).str.strip().str.upper()
    r["Units"] = pd.to_numeric(r["Units"], errors="coerce").fillna(0)
    r = r[r["Segment"].notna()]

    sector_market  = r.groupby("Sector")["Units"].sum()
    sector_mclaren = (
        r[r["Brand"].astype(str).str.lower() == _MCLAREN_BRAND]
        .groupby("Sector")["Units"].sum()
    )

    a = base_assigns[base_assigns["Band"].isin(["60min", "90min"])].copy()
    a["Sector"] = a["Sector"].astype(str).str.strip().str.upper()

    out: Dict[str, float] = {}
    for band in ("60min", "90min"):
        sectors = a[a["Band"] == band]["Sector"].tolist()
        mkt = float(sector_market.reindex(sectors).fillna(0).sum())
        mcl = float(sector_mclaren.reindex(sectors).fillna(0).sum())
        out[band] = mcl / mkt if mkt > 0 else 0.0
    return out


# --------------------------------------------------------------------- #
#  Per-segment average shares (target-scaled replacement)               #
#                                                                       #
#  These compute McLaren's market share for each SEGMENT independently, #
#  so we can keep scenario projections in the same target-scaled units  #
#  as the baseline rather than mixing raw and scaled numbers.           #
# --------------------------------------------------------------------- #
def _segment_market_per_sector(regs: pd.DataFrame) -> Dict[str, pd.Series]:
    """Returns {segment: Series(index=Sector, market_units)}."""
    if regs.empty:
        return {}
    r = regs.copy()
    r["Sector"] = r["Sector"].astype(str).str.strip().str.upper()
    r["Units"] = pd.to_numeric(r["Units"], errors="coerce").fillna(0)
    r = r[r["Segment"].notna()]
    return {seg: g.groupby("Sector")["Units"].sum()
            for seg, g in r.groupby("Segment")}


def _segment_mclaren_total(regs: pd.DataFrame) -> Dict[str, float]:
    """Returns {segment: total_mclaren_units} across the whole UK."""
    if regs.empty:
        return {}
    r = regs.copy()
    r["Units"] = pd.to_numeric(r["Units"], errors="coerce").fillna(0)
    r = r[r["Segment"].notna() &
          (r["Brand"].astype(str).str.lower() == _MCLAREN_BRAND)]
    return r.groupby("Segment")["Units"].sum().to_dict()


def _network_avg_share_by_band_segment(
    regs: pd.DataFrame,
    base_assigns: pd.DataFrame,
) -> Dict[tuple, float]:
    """
    Returns {(segment, band): share} — McLaren's UK average market share in
    each (segment, band) pair across currently-covered sectors.
    """
    if regs.empty or base_assigns.empty:
        return {}
    r = regs.copy()
    r["Sector"] = r["Sector"].astype(str).str.strip().str.upper()
    r["Units"] = pd.to_numeric(r["Units"], errors="coerce").fillna(0)
    r = r[r["Segment"].notna()]

    a = base_assigns[base_assigns["Band"].isin(["60min", "90min"])].copy()
    a["Sector"] = a["Sector"].astype(str).str.strip().str.upper()
    sectors_by_band = {b: set(a[a["Band"] == b]["Sector"].tolist())
                       for b in ("60min", "90min")}

    out: Dict[tuple, float] = {}
    for seg, g in r.groupby("Segment"):
        is_mcl = g["Brand"].astype(str).str.lower() == _MCLAREN_BRAND
        for band, sec_set in sectors_by_band.items():
            in_band = g[g["Sector"].isin(sec_set)]
            mkt = float(in_band["Units"].sum())
            mcl = float(in_band[is_mcl.loc[in_band.index]]["Units"].sum())
            out[(seg, band)] = mcl / mkt if mkt > 0 else 0.0
    return out


def _openpoint_avg_share_by_band_segment(
    regs: pd.DataFrame,
    base_assigns: pd.DataFrame,
) -> Dict[tuple, float]:
    """
    Returns {(band, segment): share} — McLaren's UK-average market share
    in open-point-like sectors, computed per segment for two different
    populations:

      • ('60min', seg)
          Sectors that are currently outside every dealer's 60-min ring
          (so they sit in some dealer's 90-min outer band, or are true
          white space). Used when a dropped sector's previous band was
          60min — it loses its 60-min premium and regresses to the
          "beyond-60" empirical conversion rate.

      • ('90min', seg)
          Sectors that are currently outside every dealer's 90-min ring
          (strict white space). Used when a dropped sector's previous
          band was 90min — it loses the last of its coverage and
          regresses to the true white-space conversion rate.

    Having two separate averages reflects the empirical reality that
    sectors in a 60-min catchment tend to convert much better than
    sectors already relegated to 90-min bands, and both do much better
    than strict white-space sectors.
    """
    if regs.empty or base_assigns.empty:
        return {}

    a = base_assigns[["Sector", "Band"]].copy()
    a["Sector"] = a["Sector"].astype(str).str.strip().str.upper()

    covered_60 = set(a[a["Band"] == "60min"]["Sector"].tolist())
    covered_90 = set(a[a["Band"].isin(["60min", "90min"])]["Sector"].tolist())

    r = regs.copy()
    r["Sector"] = r["Sector"].astype(str).str.strip().str.upper()
    r["Units"] = pd.to_numeric(r["Units"], errors="coerce").fillna(0)
    r = r[r["Segment"].notna()]
    is_mcl = r["Brand"].astype(str).str.lower() == _MCLAREN_BRAND

    out: Dict[tuple, float] = {}
    populations = {
        "60min": r[~r["Sector"].isin(covered_60)],
        "90min": r[~r["Sector"].isin(covered_90)],
    }
    for band, pop in populations.items():
        if pop.empty:
            continue
        for seg, g in pop.groupby("Segment"):
            mkt = float(g["Units"].sum())
            mcl = float(g[is_mcl.loc[g.index]]["Units"].sum())
            out[(band, seg)] = mcl / mkt if mkt > 0 else 0.0
    return out


def _dealer_avg_share_by_band_segment(
    regs: pd.DataFrame,
    base_assigns: pd.DataFrame,
) -> Dict[tuple, float]:
    """
    Returns {(site_code, segment, band): share} — the receiving dealer's own
    McLaren market share in each (segment, band) pair across their current
    catchment.
    """
    if regs.empty or base_assigns.empty:
        return {}
    r = regs.copy()
    r["Sector"] = r["Sector"].astype(str).str.strip().str.upper()
    r["Units"] = pd.to_numeric(r["Units"], errors="coerce").fillna(0)
    r = r[r["Segment"].notna()]
    is_mcl_all = r["Brand"].astype(str).str.lower() == _MCLAREN_BRAND

    a = base_assigns[base_assigns["Band"].isin(["60min", "90min"])].copy()
    a["Sector"] = a["Sector"].astype(str).str.strip().str.upper()
    a = a[a["Assigned_Site_Code"].notna()]

    out: Dict[tuple, float] = {}
    for (code, band), grp in a.groupby(["Assigned_Site_Code", "Band"]):
        code = str(code)
        if not code:
            continue
        sectors = set(grp["Sector"].tolist())
        in_dealer = r[r["Sector"].isin(sectors)]
        if in_dealer.empty:
            continue
        for seg, g in in_dealer.groupby("Segment"):
            mkt = float(g["Units"].sum())
            mcl = float(g[is_mcl_all.loc[g.index]]["Units"].sum())
            out[(code, seg, band)] = mcl / mkt if mkt > 0 else 0.0
    return out


# --------------------------------------------------------------------- #
#  Per-sector projection  (by segment, so we can apply the penalty      #
#  to newly-unassigned sectors for each segment independently).         #
# --------------------------------------------------------------------- #
def _per_sector_segment_projection(
    regs: pd.DataFrame,
    targets: Dict[str, float],
) -> pd.DataFrame:
    """
    Returns a wide frame:  columns = ['Sector', '<seg1>', '<seg2>', ...]
    with the projected McLaren units that each sector contributes to
    each segment under the user's target. Sums across columns give the
    total projected units per sector.
    """
    if regs.empty or not targets:
        return pd.DataFrame(columns=["Sector"])

    ml_segments = set(_mclaren_segments(regs))

    reg = regs.copy()
    reg["Sector"] = reg["Sector"].astype(str).str.strip().str.upper()
    reg["Units"] = pd.to_numeric(reg["Units"], errors="coerce").fillna(0)
    reg = reg[reg["Segment"].notna()]

    cols: Dict[str, pd.Series] = {}
    for seg, target in targets.items():
        t = float(target or 0)
        if t <= 0:
            continue
        if seg in ml_segments:
            pool = reg[(reg["Segment"] == seg) &
                       (reg["Brand"].astype(str).str.lower() == _MCLAREN_BRAND)]
        else:
            pool = reg[reg["Segment"] == seg]
        if pool.empty:
            continue
        sector_units = pool.groupby("Sector")["Units"].sum()
        total = float(sector_units.sum())
        if total <= 0:
            continue
        cols[seg] = sector_units * (t / total)

    if not cols:
        return pd.DataFrame(columns=["Sector"])

    wide = pd.concat(cols, axis=1).fillna(0.0)
    wide = wide.reset_index().rename(columns={"index": "Sector"})
    return wide


def _per_sector_projected_units(
    regs: pd.DataFrame,
    targets: Dict[str, float],
) -> pd.DataFrame:
    """
    Legacy helper — same shape as before (Sector, projected_units).
    Derived from the segment-wise projection for consistency.
    """
    wide = _per_sector_segment_projection(regs, targets)
    if wide.empty:
        return pd.DataFrame(columns=["Sector", "projected_units"])
    segs = [c for c in wide.columns if c != "Sector"]
    out = pd.DataFrame({
        "Sector": wide["Sector"],
        "projected_units": wide[segs].sum(axis=1) if segs else 0.0,
    })
    return out


def _rollup_projected_by_dealer(
    projected: pd.DataFrame,
    assigns: pd.DataFrame,
    penalty_units: float = 0.0,
) -> Dict:
    """
    Join sector-level projected units to an assignment frame and roll up
    per dealer + open points bucket. `penalty_units` (non-negative) is
    subtracted from the projected open-points total and added to the
    top-line "penalty" bucket — it represents units that existed in the
    baseline projection but wouldn't be captured in the scenario because
    the sector has dropped out of 90-min coverage.
    """
    if projected.empty or assigns.empty:
        return {"by_dealer": {}, "open_points": {"units": 0.0, "sectors": 0},
                "total_units": 0.0, "total_units_in_network": 0.0,
                "penalty_units": 0.0}

    a = assigns.copy()
    a["Sector"] = a["Sector"].astype(str).str.strip().str.upper()
    proj = projected.copy()
    proj["Sector"] = proj["Sector"].astype(str).str.strip().str.upper()

    joined = a.merge(proj, on="Sector", how="left")
    joined["projected_units"] = joined["projected_units"].fillna(0.0)

    by_dealer: Dict[str, Dict] = {}
    network_mask = joined["Assigned_Site_Code"].notna() & (joined["Band"] != "unassigned")
    for code, grp in joined[network_mask].groupby("Assigned_Site_Code"):
        code = str(code).strip()
        u60 = float(grp[grp["Band"] == "60min"]["projected_units"].sum())
        u90 = float(grp[grp["Band"] == "90min"]["projected_units"].sum())
        by_dealer[code] = {
            "units_60":    round(u60, 1),
            "units_90":    round(u90, 1),
            "units_total": round(u60 + u90, 1),
            "sectors_60":  int((grp["Band"] == "60min").sum()),
            "sectors_90":  int((grp["Band"] == "90min").sum()),
        }

    op = joined[~network_mask]
    op_units = float(op["projected_units"].sum())
    total_network = float(sum(d["units_total"] for d in by_dealer.values()))

    return {
        "by_dealer":   by_dealer,
        "open_points": {
            "units":   round(op_units, 1),
            "sectors": int(len(op)),
        },
        "total_units":            round(total_network + op_units, 1),
        "total_units_in_network": round(total_network, 1),
        "penalty_units":          round(float(penalty_units or 0.0), 1),
    }


# --------------------------------------------------------------------- #
#  Volume Planning payload                                              #
# --------------------------------------------------------------------- #
def get_volume_plan_payload() -> Dict:
    """
    Bootstrap the Volume Planning page. For every segment we return
    the current McLaren units, current market units, current McLaren
    share, and the saved (or default) target + CAGR.
    """
    if dm.available():
        return dm.volume_plan_payload(_read_volume_plan_file(), _DEFAULT_SEGMENT_TARGETS)

    regs = dl.get_network_strategy_registrations()
    perf = _segment_performance_frame(regs)

    segments = sorted([s for s in perf["Segment"].tolist() if s]) if not perf.empty else []
    ml_segments = _mclaren_segments(regs)
    year = _latest_year(regs)

    saved = _read_volume_plan_file() or {}
    saved_targets = _coerce_targets(saved.get("targets"))
    cagr_pct = float(saved.get("cagr_pct") or 0.0)
    years    = float(saved.get("years") or 0.0)

    rows = []
    perf_by_seg = perf.set_index("Segment") if not perf.empty else pd.DataFrame()
    for s in segments:
        mcl_u = float(perf_by_seg.at[s, "mclaren_units"]) if s in perf_by_seg.index else 0.0
        mkt_u = float(perf_by_seg.at[s, "market_units"])  if s in perf_by_seg.index else 0.0
        share = float(perf_by_seg.at[s, "mclaren_share"]) if s in perf_by_seg.index else 0.0
        if s in saved_targets:
            target = float(saved_targets[s])
        else:
            target = float(_DEFAULT_SEGMENT_TARGETS.get(s, 0))
        rows.append({
            "segment":        s,
            "is_mclaren":     s in ml_segments,
            "current_mclaren_units":  round(mcl_u, 1),
            "current_market_units":   round(mkt_u, 1),
            "current_mclaren_share":  round(share, 6),
            "target_units":   target,
        })

    return {
        "year":      year,
        "segments":  rows,
        "cagr_pct":  cagr_pct,
        "years":     years,
        "mclaren_segments": ml_segments,
        "saved":     bool(saved),
    }


def save_volume_plan_payload(body: Dict) -> Dict:
    """
    Persist a volume plan from the Volume Planning page.
    Body shape:
        { "targets": {seg: units, ...}, "cagr_pct": float, "years": float }
    Returns the resolved payload (same as get_volume_plan_payload()).
    """
    targets  = _coerce_targets((body or {}).get("targets"))
    cagr_pct = (body or {}).get("cagr_pct", 0)
    try:
        cagr_pct = float(cagr_pct)
    except (TypeError, ValueError):
        cagr_pct = 0.0
    years = (body or {}).get("years", 0)
    try:
        years = float(years)
    except (TypeError, ValueError):
        years = 0.0

    plan = {
        "targets":  targets,
        "cagr_pct": cagr_pct,
        "years":    years,
        "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    _write_volume_plan_file(plan)
    return get_volume_plan_payload()


# --------------------------------------------------------------------- #
#  Impact Analysis baseline                                             #
# --------------------------------------------------------------------- #
def get_impact_baseline_payload() -> Dict:
    """
    Baseline bootstrap for the Impact Analysis page.

    The *volume plan* (segment targets + CAGR) is read from the saved
    volume_plan.json — Impact Analysis no longer owns those dials, it
    just consumes them. See get_volume_plan_payload for editing.
    """
    if dm.available():
        plan = _active_volume_plan(segments=dm.segment_labels())
        return dm.baseline_payload(plan)

    regs    = dl.get_network_strategy_registrations()
    dealers = dl.get_network_strategy_dealers()
    assigns = dl.get_network_strategy_assignment()

    all_segments = sorted(
        s for s in (regs["Segment"].dropna().unique().tolist() if not regs.empty else [])
        if s
    )
    ml_segments = _mclaren_segments(regs)

    plan = _active_volume_plan(segments=all_segments)
    targets = plan["targets"]

    projected = _per_sector_projected_units(regs, targets)
    rollup = _rollup_projected_by_dealer(projected, assigns)

    dealer_rows = []
    for r in dealers.itertuples(index=False):
        code = str(getattr(r, "Site_Code", "") or "").strip()
        dealer_rows.append({
            "Site_Code":    code,
            "Trading_Name": str(getattr(r, "Trading_Name", "") or ""),
            "City":         str(getattr(r, "City", "") or ""),
            "Latitude":     _safe_num(getattr(r, "Latitude", None)),
            "Longitude":    _safe_num(getattr(r, "Longitude", None)),
            "Colour":       _colour_for(code),
        })

    totals = {
        "sectors_60":         int((assigns["Band"] == "60min").sum()) if not assigns.empty else 0,
        "sectors_90":         int((assigns["Band"] == "90min").sum()) if not assigns.empty else 0,
        "sectors_unassigned": int((assigns["Band"] == "unassigned").sum()) if not assigns.empty else 0,
    }

    return {
        "dealers":          dealer_rows,
        "segments":         all_segments,
        "mclaren_segments": ml_segments,
        "plan":             plan,
        "baseline":         rollup,
        "totals":           totals,
    }


# --------------------------------------------------------------------- #
#  Add-dealer row build (Graphhopper live OR great-circle fallback)     #
# --------------------------------------------------------------------- #
_GH_CLIENT: Optional["ns.GraphhopperClient"] = None
_CALIBRATED_KM_PER_MIN: Optional[float] = None


def _get_gh_client():
    global _GH_CLIENT
    if _GH_CLIENT is None:
        _GH_CLIENT = ns.GraphhopperClient(timeout=10.0, max_workers=32)
    return _GH_CLIENT


def _graphhopper_is_up() -> bool:
    try:
        return bool(_get_gh_client().health().ok)
    except Exception:
        return False


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlam / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _calibrate_km_per_min(
    matrix: pd.DataFrame,
    sector_points: pd.DataFrame,
    dealers: pd.DataFrame,
) -> float:
    """
    Empirical median km-per-minute learned from the existing drive-time
    matrix. We use it as the fallback conversion when Graphhopper is
    unreachable. UK-typical value is ~0.85 km/min (~51 km/h) — slower
    than "motorway average" because most trips include urban miles.
    """
    global _CALIBRATED_KM_PER_MIN
    if _CALIBRATED_KM_PER_MIN is not None:
        return _CALIBRATED_KM_PER_MIN

    if matrix.empty or sector_points.empty or dealers.empty:
        _CALIBRATED_KM_PER_MIN = 0.85
        return _CALIBRATED_KM_PER_MIN

    centroids = sector_points[sector_points.get("Point_Type", "centroid") == "centroid"]
    if centroids.empty:
        centroids = sector_points.drop_duplicates(subset=["Sector"])
    sec_map = {str(r.Sector).strip().upper(): (float(r.Lat), float(r.Lon))
               for r in centroids.itertuples(index=False)}
    deal_map = {str(r.Site_Code).strip(): (float(r.Latitude), float(r.Longitude))
                for r in dealers.itertuples(index=False)
                if pd.notna(getattr(r, "Latitude", None)) and
                   pd.notna(getattr(r, "Longitude", None))}

    m = matrix.copy()
    m = m[m["Drive_Time_Min"].between(5, 60)]
    if m.empty:
        _CALIBRATED_KM_PER_MIN = 0.85
        return _CALIBRATED_KM_PER_MIN

    sample = m.sample(n=min(len(m), 4000), random_state=42)
    ratios: List[float] = []
    for r in sample.itertuples(index=False):
        sec = str(r.Sector).strip().upper()
        site = str(r.Site_Code).strip()
        if sec not in sec_map or site not in deal_map:
            continue
        slat, slon = sec_map[sec]
        dlat, dlon = deal_map[site]
        km = _haversine_km(dlat, dlon, slat, slon)
        mins = float(r.Drive_Time_Min)
        if mins > 0 and km > 0:
            ratios.append(km / mins)

    if ratios:
        _CALIBRATED_KM_PER_MIN = float(np.median(ratios))
    else:
        _CALIBRATED_KM_PER_MIN = 0.85
    return _CALIBRATED_KM_PER_MIN


def _great_circle_row(
    new_dealer: Dict,
    sector_points: pd.DataFrame,
    km_per_min: float,
) -> pd.DataFrame:
    """Drive-time row for one new dealer using great-circle / km_per_min."""
    lat = float(new_dealer["Latitude"])
    lon = float(new_dealer["Longitude"])
    code = str(new_dealer["Site_Code"]).strip()

    pts = sector_points.copy()
    if "Point_Type" in pts.columns:
        pts = pts[pts["Point_Type"] == "centroid"]
    pts = pts.drop_duplicates(subset=["Sector"])

    slat = pts["Lat"].astype(float).to_numpy()
    slon = pts["Lon"].astype(float).to_numpy()
    phi1 = math.radians(lat)
    phi2 = np.radians(slat)
    dphi = np.radians(slat - lat)
    dlam = np.radians(slon - lon)
    a = np.sin(dphi / 2) ** 2 + math.cos(phi1) * np.cos(phi2) * np.sin(dlam / 2) ** 2
    km = 2 * 6371.0 * np.arcsin(np.sqrt(a))
    mins = km / max(km_per_min, 0.001)

    return pd.DataFrame({
        "Site_Code": code,
        "Sector": pts["Sector"].astype(str).str.strip().str.upper().to_numpy(),
        "Drive_Time_Min": mins,
    })


def _build_matrix_row_for_new_dealer(
    new_dealer: Dict,
    matrix: pd.DataFrame,
    sector_points: pd.DataFrame,
    dealers: pd.DataFrame,
) -> Dict:
    """
    Returns {"rows": DataFrame, "estimated": bool, "gh_status": str}.
    Tries Graphhopper first; falls back to a calibrated great-circle
    estimate if the routing engine isn't reachable.
    """
    if _graphhopper_is_up():
        try:
            client = _get_gh_client()
            # Use centroids only (Point_Index == 0) for scenario speed —
            # ~12k queries vs ~60k for full Tier-2, reducing response time
            # from ~45s to ~8s with negligible accuracy loss for a scenario.
            centroids_only = sector_points[sector_points["Point_Index"] == 0] \
                if "Point_Index" in sector_points.columns else sector_points
            new_matrix = ns.add_single_dealer_to_matrix(
                new_dealer=new_dealer,
                existing_matrix=matrix.iloc[0:0],
                sector_points=centroids_only,
                client=client,
            )
            new_matrix["Sector"] = (new_matrix["Sector"].astype(str)
                                    .str.strip().str.upper())
            # add_single_dealer_to_matrix can produce NaN drive times for
            # sectors the router couldn't reach — fill with the great-circle
            # fallback so the assignment step isn't tripped up.
            if new_matrix["Drive_Time_Min"].isna().any():
                km_per_min = _calibrate_km_per_min(matrix, sector_points, dealers)
                gc = _great_circle_row(new_dealer, sector_points, km_per_min)
                gc = gc.set_index("Sector")["Drive_Time_Min"]
                fill = new_matrix["Sector"].map(gc)
                new_matrix["Drive_Time_Min"] = new_matrix["Drive_Time_Min"].fillna(fill)
            return {"rows": new_matrix, "estimated": False, "gh_status": "live"}
        except Exception as e:
            gh_status = f"live_failed: {e.__class__.__name__}"
    else:
        gh_status = "offline"

    km_per_min = _calibrate_km_per_min(matrix, sector_points, dealers)
    rows = _great_circle_row(new_dealer, sector_points, km_per_min)
    return {"rows": rows, "estimated": True, "gh_status": gh_status}


def _normalise_added_dealers(added: Optional[Iterable[Dict]]) -> List[Dict]:
    out: List[Dict] = []
    for i, d in enumerate(added or []):
        try:
            lat = float(d.get("lat") if "lat" in d else d.get("Latitude"))
            lon = float(d.get("lon") if "lon" in d else d.get("Longitude"))
        except (TypeError, ValueError):
            continue
        if not (49 < lat < 62 and -9 < lon < 3):
            continue
        code = str(d.get("site_code") or d.get("Site_Code") or f"{_SCENARIO_SITE_CODE_PREFIX}{i+1}")
        name = str(d.get("name") or d.get("Trading_Name") or f"New dealer {i+1}")
        out.append({
            "Site_Code":    code,
            "Trading_Name": name,
            "City":         str(d.get("city") or d.get("City") or ""),
            "Latitude":     lat,
            "Longitude":    lon,
        })
    return out


# --------------------------------------------------------------------- #
#  Scenario catchment hulls (fast polygon viz for added dealers)        #
# --------------------------------------------------------------------- #
def _hull_geojson_for_sectors(
    sectors: Iterable[str],
    sector_points: pd.DataFrame,
    dealer_latlon: Optional[tuple] = None,
    buffer_deg: float = 0.04,
) -> Optional[Dict]:
    """
    Build a GeoJSON Polygon approximating a catchment for the given sector
    codes. We take the population-weighted centroids (Point_Index == 0) of
    each assigned sector, compute a convex hull, then buffer by ~4 km to
    produce a rounded, readable shape.

    If only one or two sectors fall under the dealer we fall back to a
    simple buffer around the dealer location so the user still sees a
    zone. Returns None when there's nothing to draw.
    """
    codes = [str(s).strip().upper() for s in (sectors or []) if s]
    if not codes and dealer_latlon is None:
        return None

    try:
        from shapely.geometry import MultiPoint, Point, mapping
        from shapely.validation import make_valid
    except Exception:
        return None

    if sector_points is None or sector_points.empty:
        pts = []
    else:
        c = sector_points[sector_points["Point_Index"] == 0]
        c = c[c["Sector"].astype(str).str.strip().str.upper().isin(codes)]
        pts = [(float(lon), float(lat))
               for lon, lat in zip(c["Lon"].astype(float), c["Lat"].astype(float))
               if math.isfinite(lon) and math.isfinite(lat)]

    if len(pts) >= 3:
        try:
            hull = MultiPoint(pts).convex_hull.buffer(buffer_deg)
        except Exception:
            return None
    elif len(pts) > 0 or dealer_latlon is not None:
        try:
            seed = pts or [(dealer_latlon[1], dealer_latlon[0])]
            hull = MultiPoint([Point(x, y) for x, y in seed]).buffer(buffer_deg * 1.5)
        except Exception:
            return None
    else:
        return None

    try:
        hull = make_valid(hull)
        if hull.is_empty:
            return None
        return mapping(hull)
    except Exception:
        return None


def _added_dealer_hulls(
    site_code: str,
    scen_assigns: pd.DataFrame,
    sector_points: pd.DataFrame,
    dealer_latlon: tuple,
) -> Dict[str, Optional[Dict]]:
    """Return {'hull_60': geojson|None, 'hull_90': geojson|None}."""
    own = scen_assigns[scen_assigns["Assigned_Site_Code"].astype(str) == str(site_code)]
    s60 = own[own["Band"] == "60min"]["Sector"].tolist()
    s90 = own[own["Band"] == "90min"]["Sector"].tolist()
    return {
        "hull_60": _hull_geojson_for_sectors(
            s60, sector_points, dealer_latlon=dealer_latlon, buffer_deg=0.04,
        ),
        "hull_90": _hull_geojson_for_sectors(
            list(s60) + list(s90), sector_points,
            dealer_latlon=dealer_latlon, buffer_deg=0.05,
        ),
    }


# --------------------------------------------------------------------- #
#  Impact Analysis scenario                                             #
# --------------------------------------------------------------------- #
def get_impact_scenario_payload(
    excluded_sites: Optional[Iterable[str]] = None,
    added_dealers:  Optional[Iterable[Dict]] = None,
    targets: Optional[Dict[str, float]] = None,
    cagr_pct: Optional[float] = None,
    years: Optional[float] = None,
) -> Dict:
    """
    Compute a scenario and return:

      - projected-volume rollups for baseline + scenario
      - a per-dealer delta (including newly-added dealers)
      - a three-way reassignment breakdown per removed dealer:
          * reassigned_within_60   (neighbour absorbs, still 60-min)
          * reassigned_within_90   (neighbour absorbs, only 90-min)
          * dropped_out            (no dealer within 90 min — units drop
                                    to open-point share)
      - the total volume "lost to open points" (methodology §10.2)
    """
    if dm.available():
        plan = _active_volume_plan(
            segments=dm.segment_labels(),
            override_targets=targets,
            override_cagr_pct=cagr_pct,
            override_years=years,
        )
        return dm.scenario_payload(
            plan=plan,
            excluded_sites=excluded_sites,
            added_dealers=added_dealers,
        )

    excluded = [str(s).strip() for s in (excluded_sites or []) if s]
    added    = _normalise_added_dealers(added_dealers)

    regs          = dl.get_network_strategy_registrations()
    matrix        = dl.get_network_strategy_matrix()
    base_assigns  = dl.get_network_strategy_assignment()
    dealers       = dl.get_network_strategy_dealers()
    sector_points = dl.get_network_strategy_sector_points()

    all_segments = sorted(
        s for s in (regs["Segment"].dropna().unique().tolist() if not regs.empty else [])
        if s
    )
    plan = _active_volume_plan(
        segments=all_segments,
        override_targets=targets,
        override_cagr_pct=cagr_pct,
        override_years=years,
    )
    tgt = plan["targets"]

    wide = _per_sector_segment_projection(regs, tgt)
    projected = _per_sector_projected_units(regs, tgt)
    baseline  = _rollup_projected_by_dealer(projected, base_assigns)

    if matrix.empty:
        return {
            "excluded":       excluded,
            "added":          added,
            "plan":           plan,
            "baseline":       baseline,
            "scenario":       baseline,
            "delta":          {"by_dealer": {},
                               "open_points": {"delta_units": 0.0, "delta_sectors": 0}},
            "reassignments":  {"sector_count_changed": 0, "sectors_unassigned": 0,
                               "gainers": {}, "by_removed": {}},
            "added_meta":     [],
            "loss_to_open_points_units": 0.0,
        }

    # --- Graphhopper is mandatory when adding dealers. Great-circle fallback
    # is intentionally disabled — drive times must be road-accurate for any
    # scenario that moves volume numbers. Return an error payload if the
    # routing service is not reachable.
    if added and not _graphhopper_is_up():
        return {
            "error": (
                "Graphhopper routing is required to compute drive times for new "
                "dealers but is not currently running. Start the routing service "
                "with scripts/start_graphhopper.ps1 and try again."
            ),
            "gh_offline": True,
        }

    # --- Build scenario matrix: drop excluded rows, append new dealer rows.
    scen_matrix = matrix[~matrix["Site_Code"].isin(excluded)].copy() if excluded else matrix.copy()
    added_meta: List[Dict] = []
    for nd in added:
        info = _build_matrix_row_for_new_dealer(nd, matrix, sector_points, dealers)
        scen_matrix = pd.concat([scen_matrix, info["rows"]], ignore_index=True)
        added_meta.append({
            "Site_Code":    nd["Site_Code"],
            "Trading_Name": nd["Trading_Name"],
            "City":         nd["City"],
            "Latitude":     nd["Latitude"],
            "Longitude":    nd["Longitude"],
            "Colour":       _colour_for(nd["Site_Code"]),
            "estimated":    info["estimated"],
            "gh_status":    info["gh_status"],
        })

    scen_assigns = ns.assign_sectors(scen_matrix, output_parquet=None)

    # Attach scenario catchment hulls for each added dealer. Cheap: uses
    # sector centroids + a convex-hull + ~4 km buffer in lon/lat space.
    for meta in added_meta:
        meta.update(
            _added_dealer_hulls(
                meta["Site_Code"],
                scen_assigns,
                sector_points,
                dealer_latlon=(meta["Latitude"], meta["Longitude"]),
            )
        )

    # --- Apply open-point penalty: for sectors that drop out of 90-min
    # coverage in the scenario, projected units are scaled down per segment.
    penalty_by_seg = _openpoint_penalty_by_segment(regs, base_assigns)

    ba = base_assigns[["Sector", "Assigned_Site_Code", "Band"]].rename(
        columns={"Assigned_Site_Code": "base_code", "Band": "base_band"}
    ).copy()
    sa = scen_assigns[["Sector", "Assigned_Site_Code", "Band"]].rename(
        columns={"Assigned_Site_Code": "scen_code", "Band": "scen_band"}
    ).copy()
    for df_ in (ba, sa):
        df_["Sector"] = df_["Sector"].astype(str).str.strip().str.upper()
    ba["base_code"] = ba["base_code"].fillna("").astype(str)
    ba["base_band"] = ba["base_band"].fillna("").astype(str)
    sa["scen_code"] = sa["scen_code"].fillna("").astype(str)
    sa["scen_band"] = sa["scen_band"].fillna("").astype(str)
    diff = ba.merge(sa, on="Sector", how="outer").fillna({
        "base_code": "", "base_band": "", "scen_code": "", "scen_band": "",
    })

    dropped_mask = ((diff["base_band"].isin(["60min", "90min"])) &
                    (diff["scen_band"] == "unassigned"))
    dropped = diff[dropped_mask]

    # Dropped sectors — no dealer within 90 min after the scenario change.
    # Re-value them at the UK-average OPEN-POINT market share per segment
    # (i.e. McLaren's conversion rate in existing white-space sectors).
    # Those units then flow into the Open Points bucket via the roll-up
    # because their scenario band is 'unassigned'. Volume is conserved in
    # the sense that the full delta is accounted for (no silent penalty):
    # dropped sectors contribute less than before because they lose their
    # in-network share premium, but nothing is destroyed — the reduction
    # is visible as a lower Open Points gain than the dealer's lost total.
    adjusted_projected = projected.copy()
    adjusted_projected["Sector"] = adjusted_projected["Sector"].astype(str).str.strip().str.upper()
    penalty_units = 0.0
    if not wide.empty:
        wide = wide.copy()
        wide["Sector"] = wide["Sector"].astype(str).str.strip().str.upper()

    # --- Pre-compute per-segment data used by both reassignment adjustments.
    # Everything below stays in the SAME target-scaled unit system as the
    # baseline projection, so scenario deltas are directly comparable.
    need_share_adj = bool(excluded or added)
    seg_market_per_sector: Dict[str, pd.Series] = {}
    seg_mcl_total: Dict[str, float] = {}
    targets_map: Dict[str, float] = {}
    ml_segments_set: set = set()
    if need_share_adj and not wide.empty:
        seg_market_per_sector = _segment_market_per_sector(regs)
        seg_mcl_total = _segment_mclaren_total(regs)
        targets_map = {k: float(v or 0) for k, v in (targets or {}).items()}
        ml_segments_set = set(_mclaren_segments(regs))

    def _target_scale_factor(seg: str) -> float:
        """
        Returns the scaling factor that converts raw 'expected units'
        (market × share) into the same target-scaled unit system the
        baseline uses for this segment.

        For McLaren segments the baseline is:
            P_i_s = (mcl_i_s / total_mcl_s) × target_s
        so sum over all McLaren-covered sectors = target_s, i.e. the
        scaling from raw McLaren units to target-scaled units is
        target_s / total_mcl_s.

        For non-McLaren segments the baseline uses market distribution:
            P_i_s = (market_i_s / total_market_s) × target_s
        Here 'share' has no meaningful interpretation, so for absorbed
        sectors we simply keep the market-distribution projection (no
        adjustment returned → caller leaves the wide value untouched).
        """
        t = targets_map.get(seg, 0.0)
        if t <= 0 or seg not in ml_segments_set:
            return 0.0
        tot_mcl = seg_mcl_total.get(seg, 0.0)
        return (t / tot_mcl) if tot_mcl > 0 else 0.0

    def _apply_share_override(
        sector_band_rows,
        share_lookup,
        cap_at_baseline: bool = False,
    ) -> None:
        """
        In-place override of `wide[seg]` for the given (sector, band)
        pairs using share_lookup(seg, band, sector) -> share.

        Computation per McLaren segment:
            new_value_i_s = market_i_s × share(seg, band) × (target_s / total_mcl_s)
        which keeps total units target-scaled and band-share-weighted.

        If `cap_at_baseline` is True, the new value is clipped to be at
        most the original (pre-rewrite) wide value. That prevents a
        spurious "net gain" when the receiving dealer's average share
        happens to exceed a sector's own historical share — removing a
        dealer must never manufacture extra volume in a sector that is
        now further from any dealer.

        Non-McLaren segments are left unchanged (baseline already uses
        market distribution and has no share concept).
        """
        if wide.empty or not sector_band_rows:
            return
        seg_cols = [c for c in wide.columns if c != "Sector"]
        sb: Dict[str, str] = {}
        for sec, band in sector_band_rows:
            sb[sec] = band
        mask = wide["Sector"].isin(sb.keys())
        if not mask.any():
            return
        for seg in seg_cols:
            scale = _target_scale_factor(seg)
            if scale <= 0:
                continue
            mkt_series = seg_market_per_sector.get(seg)
            if mkt_series is None:
                continue
            def _val(sec: str) -> Optional[float]:
                band = sb.get(sec)
                if not band:
                    return None
                share = share_lookup(seg, band, sec)
                if share is None:
                    return None
                mkt = float(mkt_series.get(sec, 0.0))
                return mkt * float(share) * scale
            new_vals = wide.loc[mask, "Sector"].map(_val)
            keep = new_vals.notna()
            if not keep.any():
                continue
            idx = wide.loc[mask].index[keep.values]
            new_series = new_vals[keep].astype(float).values
            if cap_at_baseline:
                baseline_series = wide.loc[idx, seg].astype(float).values
                new_series = np.minimum(new_series, baseline_series)
            wide.loc[idx, seg] = new_series

    # --- Reassigned sectors (removed dealer → neighbour dealer).
    # Use the RECEIVING dealer's own per-segment share in the relevant band.
    if excluded and need_share_adj and not wide.empty:
        dealer_shares = _dealer_avg_share_by_band_segment(regs, base_assigns)
        if dealer_shares:
            reassigned_mask = (
                diff["base_code"].isin(set(excluded)) &
                diff["scen_band"].isin(["60min", "90min"]) &
                (diff["scen_code"].str.len() > 0)
            )
            reassigned_df = diff[reassigned_mask]
            # Need a sector -> receiving code lookup so we can key the share.
            sec_to_new: Dict[str, str] = dict(zip(
                reassigned_df["Sector"].tolist(),
                reassigned_df["scen_code"].astype(str).tolist(),
            ))
            sector_band_rows = list(zip(
                reassigned_df["Sector"].tolist(),
                reassigned_df["scen_band"].tolist(),
            ))
            def _lookup_dealer(seg: str, band: str, sector: str):
                code = sec_to_new.get(sector)
                if not code:
                    return None
                return dealer_shares.get((code, seg, band))
            # Cap at baseline: a reassigned sector is now further from any
            # dealer than it was under its old home, so it can never
            # contribute more than it did before.
            _apply_share_override(sector_band_rows, _lookup_dealer,
                                  cap_at_baseline=True)

    # --- Sectors absorbed by newly-added dealers.
    # Re-share ONLY sectors that were previously open points (true
    # white space) — those genuinely benefit from new coverage and
    # revalue from open-point share to in-network share. Sectors that
    # were already covered by another dealer simply get re-labelled to
    # the new dealer at their baseline value; net contribution is
    # unchanged, preventing an inflated "net network change" when adding
    # a dealer near existing catchments.
    if added and need_share_adj and not wide.empty:
        network_shares = _network_avg_share_by_band_segment(regs, base_assigns)
        if network_shares:
            added_codes = {d["Site_Code"] for d in added}
            baseline_covered_sectors = set(
                base_assigns[base_assigns["Band"].isin(["60min", "90min"])]
                ["Sector"].astype(str).str.strip().str.upper().tolist()
            )
            added_scen = scen_assigns[
                scen_assigns["Assigned_Site_Code"].isin(added_codes) &
                scen_assigns["Band"].isin(["60min", "90min"])
            ][["Sector", "Band"]].copy()
            added_scen["Sector"] = added_scen["Sector"].astype(str).str.strip().str.upper()
            added_scen = added_scen[
                ~added_scen["Sector"].isin(baseline_covered_sectors)
            ]
            sector_band_rows = list(zip(
                added_scen["Sector"].tolist(),
                added_scen["Band"].tolist(),
            ))
            def _lookup_network(seg: str, band: str, sector: str):
                return network_shares.get((seg, band))
            _apply_share_override(sector_band_rows, _lookup_network)

    # --- Sectors that dropped out of coverage entirely.
    # Re-value each dropped sector at the UK open-point share derived
    # from its PREVIOUS band — a sector that was in a 60-min catchment
    # loses its 60-min premium and regresses to the "beyond-60"
    # empirical share; a sector that was only in a 90-min band regresses
    # to the strict white-space share (a larger drop). This mirrors the
    # band-split already used for added/reassigned sectors.
    need_drop_adj = (excluded and not dropped.empty and not wide.empty)
    if need_drop_adj:
        op_shares = _openpoint_avg_share_by_band_segment(regs, base_assigns)
        if not seg_market_per_sector:
            seg_market_per_sector = _segment_market_per_sector(regs)
        if not seg_mcl_total:
            seg_mcl_total = _segment_mclaren_total(regs)
        if not targets_map:
            targets_map = {k: float(v or 0) for k, v in (targets or {}).items()}
        if not ml_segments_set:
            ml_segments_set = set(_mclaren_segments(regs))
        if op_shares:
            # Map each dropped sector to the band it held in baseline so we
            # know whether to apply the 60-min or 90-min open-point share.
            dropped_prev_band: Dict[str, str] = dict(zip(
                dropped["Sector"].astype(str).str.strip().str.upper().tolist(),
                dropped["base_band"].astype(str).tolist(),
            ))
            sector_band_rows = [
                (s, b) for s, b in dropped_prev_band.items()
                if b in ("60min", "90min")
            ]
            def _lookup_openpoint(seg: str, band: str, sector: str):
                return op_shares.get((band, seg))
            _apply_share_override(sector_band_rows, _lookup_openpoint)

    # Recompute adjusted_projected from the (possibly-rewritten) wide frame
    # so the per-dealer roll-up and reassignment buckets all use the same
    # target-scaled, band-share-weighted unit numbers.
    if (need_share_adj or need_drop_adj) and not wide.empty:
        seg_cols = [c for c in wide.columns if c != "Sector"]
        if seg_cols:
            rebuilt = wide[["Sector"]].copy()
            rebuilt["projected_units"] = wide[seg_cols].sum(axis=1).astype(float)
            rebuilt["Sector"] = rebuilt["Sector"].astype(str).str.strip().str.upper()
            # Preserve any open-point penalty adjustments that were applied
            # above (dropped sectors): those rows were already written into
            # `adjusted_projected` with the retained fraction, so only
            # overwrite sectors that were NOT in the dropped set.
            keep_adj = adjusted_projected["Sector"].isin(rebuilt["Sector"])
            merged = adjusted_projected.merge(
                rebuilt.rename(columns={"projected_units": "_rebuilt"}),
                on="Sector", how="left",
            )
            replace_mask = merged["_rebuilt"].notna()
            merged.loc[replace_mask, "projected_units"] = merged.loc[replace_mask, "_rebuilt"]
            adjusted_projected = merged.drop(columns=["_rebuilt"])

    scenario = _rollup_projected_by_dealer(
        adjusted_projected, scen_assigns, penalty_units=penalty_units
    )

    # Absolute (pre-share-adjustment) roll-up: runs the ORIGINAL baseline
    # sector-level projection against the SCENARIO assignments. Shows
    # "what each dealer would capture if sectors just moved across at
    # their existing volume, before any share recalibration or open-
    # point revaluation." Useful to isolate the share effect from the
    # pure reassignment effect in the UI.
    absolute = _rollup_projected_by_dealer(projected, scen_assigns, penalty_units=0.0)

    # --- per-dealer delta
    all_codes = (set(baseline["by_dealer"].keys()) |
                 set(scenario["by_dealer"].keys()) |
                 set(excluded) |
                 {d["Site_Code"] for d in added})
    delta_by_dealer: Dict[str, Dict] = {}
    for code in all_codes:
        b = baseline["by_dealer"].get(code, {"units_total": 0.0, "sectors_60": 0, "sectors_90": 0})
        s = scenario["by_dealer"].get(code, {"units_total": 0.0, "sectors_60": 0, "sectors_90": 0})
        if code in excluded:
            status = "removed"
        elif any(d["Site_Code"] == code for d in added):
            status = "added"
        else:
            status = "active"
        delta_by_dealer[code] = {
            "status":         status,
            "baseline_units": b.get("units_total", 0.0),
            "scenario_units": s.get("units_total", 0.0),
            "delta_units":    round(s.get("units_total", 0.0) - b.get("units_total", 0.0), 1),
            "baseline_sectors": int(b.get("sectors_60", 0) + b.get("sectors_90", 0)),
            "scenario_sectors": int(s.get("sectors_60", 0) + s.get("sectors_90", 0)),
        }

    # --- reassignment buckets per removed dealer
    changed = diff[diff["base_code"] != diff["scen_code"]]

    gainers: Dict[str, int] = {}
    for code, grp in changed.groupby("scen_code"):
        if not code or code in excluded:
            continue
        gainers[str(code)] = int(len(grp))

    # units lookup per sector for the reassignment-bucket totals.
    # Use adjusted_projected so the 60/90-min buckets reflect the
    # receiving-dealer average share applied above.
    unit_by_sector = dict(zip(adjusted_projected["Sector"].astype(str).str.strip().str.upper(),
                              adjusted_projected["projected_units"].astype(float)))
    # Baseline (pre-scenario) lookup — used to report how much volume
    # a dropped sector held BEFORE it fell out of coverage so the UI
    # can show the raw → open-point revaluation.
    baseline_units_by_sector = dict(zip(
        projected["Sector"].astype(str).str.strip().str.upper(),
        projected["projected_units"].astype(float),
    ))

    by_removed: Dict[str, Dict] = {}
    for code in excluded:
        rows_for = diff[diff["base_code"] == code]
        b60 = {"sectors": 0, "units": 0.0}
        b90 = {"sectors": 0, "units": 0.0}
        bop = {"sectors": 0, "units": 0.0, "units_retained": 0.0}
        for r in rows_for.itertuples(index=False):
            sector_units = unit_by_sector.get(r.Sector, 0.0)
            if r.scen_band == "60min":
                b60["sectors"] += 1; b60["units"] += sector_units
            elif r.scen_band == "90min":
                b90["sectors"] += 1; b90["units"] += sector_units
            else:  # unassigned — sectors fall into Open Points, re-valued
                   # at the UK-average open-point share per segment.
                bop["sectors"] += 1
                bop["units"]   += baseline_units_by_sector.get(r.Sector, 0.0)
                bop["units_retained"] += sector_units
        by_removed[code] = {
            "reassigned_within_60": {
                "sectors": b60["sectors"], "units": round(b60["units"], 1),
            },
            "reassigned_within_90": {
                "sectors": b90["sectors"], "units": round(b90["units"], 1),
            },
            "dropped_out": {
                "sectors": bop["sectors"],
                "units_before": round(bop["units"], 1),
                "units_after":  round(bop["units_retained"], 1),
                "units_lost":   round(bop["units"] - bop["units_retained"], 1),
            },
        }

    sectors_unassigned_total = int(
        ((changed["scen_code"] == "") | (changed["scen_band"] == "unassigned")).sum()
    )

    open_points_delta = {
        "delta_units":   round(scenario["open_points"]["units"] -
                               baseline["open_points"]["units"], 1),
        "delta_sectors": int(scenario["open_points"]["sectors"] -
                             baseline["open_points"]["sectors"]),
    }

    # --- attach per-added-dealer units and build an impact summary
    for meta in added_meta:
        code = meta["Site_Code"]
        sc   = scenario["by_dealer"].get(code, {})
        meta["units_60"]    = float(sc.get("units_60", 0.0))
        meta["units_90"]    = float(sc.get("units_90", 0.0))
        meta["units_total"] = float(sc.get("units_total", 0.0))
        meta["sectors_60"]  = int(sc.get("sectors_60", 0))
        meta["sectors_90"]  = int(sc.get("sectors_90", 0))

    added_codes_set = {d["Site_Code"] for d in added}

    gained_by_added = float(sum(
        delta_by_dealer[c]["scenario_units"]
        for c in added_codes_set if c in delta_by_dealer
    ))

    losers: List[Dict] = []
    gainers_existing: List[Dict] = []
    for code, d in delta_by_dealer.items():
        if code in added_codes_set or code in excluded:
            continue
        if d["delta_units"] < -0.5:
            losers.append({
                "Site_Code":   code,
                "Trading_Name": (next(
                    (r["Trading_Name"] for r in dealers.to_dict("records")
                     if str(r.get("Site_Code", "")).strip() == code),
                    code,
                )),
                "delta_units":  d["delta_units"],
                "baseline_units": d["baseline_units"],
                "scenario_units": d["scenario_units"],
            })
        elif d["delta_units"] > 0.5:
            gainers_existing.append({
                "Site_Code":   code,
                "Trading_Name": (next(
                    (r["Trading_Name"] for r in dealers.to_dict("records")
                     if str(r.get("Site_Code", "")).strip() == code),
                    code,
                )),
                "delta_units":  d["delta_units"],
            })

    losers.sort(key=lambda r: r["delta_units"])          # most negative first
    gainers_existing.sort(key=lambda r: -r["delta_units"])

    lost_from_existing = float(sum(abs(r["delta_units"]) for r in losers))
    net_network_change = float(
        scenario.get("total_units_in_network", 0.0)
        - baseline.get("total_units_in_network", 0.0)
    )

    impact_summary = {
        "added_count":         len(added),
        "removed_count":       len(excluded),
        "gained_by_added":     round(gained_by_added, 1),
        "lost_from_existing":  round(lost_from_existing, 1),
        "net_network_change":  round(net_network_change, 1),
        "losers":              [
            {"Site_Code": r["Site_Code"], "Trading_Name": r["Trading_Name"],
             "delta_units": round(r["delta_units"], 1)}
            for r in losers[:5]
        ],
        "gainers":             [
            {"Site_Code": r["Site_Code"], "Trading_Name": r["Trading_Name"],
             "delta_units": round(r["delta_units"], 1)}
            for r in gainers_existing[:5]
        ],
    }

    return {
        "excluded":        excluded,
        "added":           added,
        "added_meta":      added_meta,
        "plan":            plan,
        "baseline":        baseline,
        "absolute":        absolute,
        "scenario":        scenario,
        "delta":           {"by_dealer": delta_by_dealer,
                            "open_points": open_points_delta},
        "reassignments":   {
            "sector_count_changed": int(len(changed)),
            "sectors_unassigned":   sectors_unassigned_total,
            "gainers":              gainers,
            "by_removed":           by_removed,
        },
        "impact_summary":            impact_summary,
        "loss_to_open_points_units": round(float(penalty_units), 1),
    }


# =====================================================================
# Status / cache health
# =====================================================================
def get_status_payload() -> Dict:
    files = [
        ("sector_points",     ns.NS_CACHE_SECTOR_POINTS),
        ("sector_boundaries", ns.NS_SECTORS_GEOJSON),
        ("drive_time_matrix", ns.NS_CACHE_MATRIX),
        ("sector_assignment", ns.NS_CACHE_ASSIGNMENT),
        ("catchments",        ns.NS_CACHE_CATCHMENTS),
    ]
    out = {}
    for key, path in files:
        if os.path.exists(path):
            st = os.stat(path)
            out[key] = {
                "ok": True,
                "size_mb": round(st.st_size / 1024 / 1024, 2),
                "mtime":   time.strftime("%Y-%m-%d %H:%M:%S",
                                         time.localtime(st.st_mtime)),
            }
        else:
            out[key] = {"ok": False, "size_mb": 0, "mtime": None}
    return out