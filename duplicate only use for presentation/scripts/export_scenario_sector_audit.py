"""Export a sector-level audit workbook for an impact scenario."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
SHARED_CODE = ROOT / "NETWORK STRATEGY BUILDER_Old" / "SHARED-CODE"
sys.path.insert(0, str(SHARED_CODE))

import decay_model as dm  # noqa: E402
import network_strategy_api as api  # noqa: E402


MCLAREN_CODES = ["20442A", "20009A", "20989A", "20008A", "20982A", "20553A", "21022A"]


def _site_name_map() -> dict[str, str]:
    dealers = dm.dealers()[["site_code", "dealer_name"]].drop_duplicates("site_code")
    return dealers.set_index("site_code")["dealer_name"].to_dict()


def _lookup_drive_times(matrix: pd.DataFrame) -> pd.Series:
    times = matrix[
        matrix["brand"].eq("McLaren")
        & matrix["site_code"].isin(MCLAREN_CODES)
    ][["sector", "site_code", "drive_time_min"]].copy()
    return times.set_index(["sector", "site_code"])["drive_time_min"]


def _row_time(row: pd.Series, site_col: str, time_lookup: pd.Series) -> float:
    site = row.get(site_col)
    if pd.isna(site):
        return np.nan
    return float(time_lookup.get((row["sector"], site), np.nan))


def _join_projection_frames(
    base_proj: pd.DataFrame,
    raw_scenario_proj: pd.DataFrame,
    scenario_proj: pd.DataFrame,
) -> pd.DataFrame:
    base = base_proj.rename(columns={"site_code": "baseline_site_code", "units": "baseline_units"})
    raw = raw_scenario_proj.rename(columns={"site_code": "raw_scenario_site_code", "units": "raw_scenario_units"})
    scenario = scenario_proj.rename(columns={"site_code": "scenario_site_code", "units": "scenario_units"})

    detail = base.merge(
        raw[["sector", "segment", "raw_scenario_site_code", "raw_scenario_units"]],
        on=["sector", "segment"],
        how="outer",
    ).merge(
        scenario[["sector", "segment", "scenario_site_code", "scenario_units"]],
        on=["sector", "segment"],
        how="outer",
    )
    for col in ["baseline_units", "raw_scenario_units", "scenario_units"]:
        detail[col] = pd.to_numeric(detail[col], errors="coerce").fillna(0.0)
    return detail


def _add_names_and_times(detail: pd.DataFrame, base_matrix: pd.DataFrame) -> pd.DataFrame:
    names = _site_name_map()
    for code_col, name_col in [
        ("baseline_site_code", "baseline_dealer"),
        ("raw_scenario_site_code", "raw_scenario_dealer"),
        ("scenario_site_code", "scenario_dealer"),
    ]:
        detail[name_col] = detail[code_col].map(names).fillna(detail[code_col])

    time_lookup = _lookup_drive_times(base_matrix)
    detail["baseline_drive_time_min"] = detail.apply(lambda r: _row_time(r, "baseline_site_code", time_lookup), axis=1)
    detail["raw_scenario_drive_time_min"] = detail.apply(lambda r: _row_time(r, "raw_scenario_site_code", time_lookup), axis=1)
    detail["scenario_drive_time_min"] = detail.apply(lambda r: _row_time(r, "scenario_site_code", time_lookup), axis=1)
    detail["extra_drive_time_min"] = (detail["scenario_drive_time_min"] - detail["baseline_drive_time_min"]).clip(lower=0)
    return detail


def _add_impact_columns(detail: pd.DataFrame, removed: list[str]) -> pd.DataFrame:
    removed_set = set(removed)
    detail["volume_change_units"] = detail["scenario_units"] - detail["baseline_units"]
    detail["raw_recaptured_units_before_friction"] = detail["raw_scenario_units"]
    detail["closure_friction_loss_units"] = detail["raw_scenario_units"] - detail["scenario_units"]
    detail["retention_factor_after_friction"] = np.where(
        detail["raw_scenario_units"] > 0,
        detail["scenario_units"] / detail["raw_scenario_units"],
        np.nan,
    )

    def reason(row: pd.Series) -> str:
        base_site = str(row.get("baseline_site_code") or "")
        scenario_site = str(row.get("scenario_site_code") or "")
        if base_site in removed_set:
            return (
                f"Baseline nearest McLaren dealer was {row.get('baseline_dealer')}, which is removed. "
                f"Sector reassigns to {row.get('scenario_dealer')} because it is the nearest active McLaren dealer "
                f"by GraphHopper drive time. Extra travel time is {row.get('extra_drive_time_min'):.1f} minutes "
                f"and closure friction retains {row.get('retention_factor_after_friction'):.0%} of the raw recaptured volume."
            )
        if base_site == scenario_site:
            return "No reassignment: baseline nearest McLaren dealer remains active, so sector volume is unchanged apart from model rounding."
        return (
            f"Reassigned from {row.get('baseline_dealer')} to {row.get('scenario_dealer')} after the scenario recalculated "
            "nearest active McLaren dealer."
        )

    detail["reason"] = detail.apply(reason, axis=1)
    return detail


def _sector_totals(detail: pd.DataFrame, removed: list[str]) -> pd.DataFrame:
    names = _site_name_map()
    removed_set = set(removed)
    totals = detail.groupby("sector", as_index=False).agg(
        baseline_units=("baseline_units", "sum"),
        raw_scenario_units_before_friction=("raw_scenario_units", "sum"),
        scenario_units=("scenario_units", "sum"),
        closure_friction_loss_units=("closure_friction_loss_units", "sum"),
        baseline_site_code=("baseline_site_code", lambda s: ", ".join(sorted(set(s.dropna().astype(str))))),
        scenario_site_code=("scenario_site_code", lambda s: ", ".join(sorted(set(s.dropna().astype(str))))),
        baseline_drive_time_min=("baseline_drive_time_min", "mean"),
        scenario_drive_time_min=("scenario_drive_time_min", "mean"),
        extra_drive_time_min=("extra_drive_time_min", "mean"),
        retention_factor_after_friction=("retention_factor_after_friction", "mean"),
        lat=("lat", "first"),
        lon=("lon", "first"),
        wealth_composite_norm=("wealth_composite_norm", "first"),
    )
    totals["volume_change_units"] = totals["scenario_units"] - totals["baseline_units"]
    totals["baseline_dealer"] = totals["baseline_site_code"].map(names).fillna(totals["baseline_site_code"])
    totals["scenario_dealer"] = totals["scenario_site_code"].map(names).fillna(totals["scenario_site_code"])
    totals["reason"] = np.where(
        totals["baseline_site_code"].apply(lambda value: bool(removed_set & set(str(value).split(", ")))),
        "Removed dealer was the baseline nearest point; row shows raw recapture, closure-friction loss, and retained scenario volume.",
        "Sector was not assigned to a removed dealer at baseline; volume is unchanged in this scenario.",
    )
    return totals.sort_values(["closure_friction_loss_units", "baseline_units"], ascending=[False, False])


def _dealer_summary(
    base_proj: pd.DataFrame,
    raw_scenario_proj: pd.DataFrame,
    scenario_proj: pd.DataFrame,
) -> pd.DataFrame:
    names = _site_name_map()
    summary = pd.concat(
        [
            base_proj.groupby("site_code")["units"].sum().rename("baseline_units"),
            raw_scenario_proj.groupby("site_code")["units"].sum().rename("raw_scenario_units_before_friction"),
            scenario_proj.groupby("site_code")["units"].sum().rename("scenario_units"),
        ],
        axis=1,
    ).fillna(0.0).reset_index()
    summary["dealer"] = summary["site_code"].map(names).fillna(summary["site_code"])
    summary["volume_change_units"] = summary["scenario_units"] - summary["baseline_units"]
    summary["closure_friction_loss_units"] = summary["raw_scenario_units_before_friction"] - summary["scenario_units"]
    cols = [
        "site_code",
        "dealer",
        "baseline_units",
        "raw_scenario_units_before_friction",
        "scenario_units",
        "volume_change_units",
        "closure_friction_loss_units",
    ]
    return summary[cols].sort_values("volume_change_units")


def _destination_summary(detail: pd.DataFrame, removed: list[str]) -> pd.DataFrame:
    from_removed = detail[detail["baseline_site_code"].isin(removed)].copy()
    if from_removed.empty:
        return pd.DataFrame()
    return from_removed.groupby(["scenario_site_code", "scenario_dealer"], as_index=False).agg(
        sectors=("sector", "nunique"),
        baseline_units_from_removed_area=("baseline_units", "sum"),
        raw_recaptured_units_before_friction=("raw_scenario_units", "sum"),
        retained_scenario_units=("scenario_units", "sum"),
        closure_friction_loss_units=("closure_friction_loss_units", "sum"),
        avg_baseline_drive_time_min=("baseline_drive_time_min", "mean"),
        avg_scenario_drive_time_min=("scenario_drive_time_min", "mean"),
        avg_extra_drive_time_min=("extra_drive_time_min", "mean"),
        avg_retention_factor_after_friction=("retention_factor_after_friction", "mean"),
    ).sort_values("retained_scenario_units", ascending=False)


def export_workbook(removed: list[str], output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    plan = api._active_volume_plan(segments=dm.segment_labels())
    base_matrix = dm.drive_matrix()
    scenario_matrix = dm._scenario_matrix(removed, [])
    base_proj, scales = dm.project_units(plan["targets"], base_matrix, return_scales=True)
    raw_scenario_proj = dm.project_units(plan["targets"], scenario_matrix, segment_scales=scales)
    scenario_proj, closure_friction = dm._apply_closure_friction(
        base_proj,
        raw_scenario_proj,
        base_matrix,
        scenario_matrix,
        removed,
    )

    detail = _join_projection_frames(base_proj, raw_scenario_proj, scenario_proj)
    detail = _add_names_and_times(detail, base_matrix)
    detail = _add_impact_columns(detail, removed)
    detail = detail.merge(dm.sector_points(), on="sector", how="left").merge(dm.wealth(), on="sector", how="left")

    sector_totals = _sector_totals(detail, removed)
    dealer_summary = _dealer_summary(base_proj, raw_scenario_proj, scenario_proj)
    destination_summary = _destination_summary(detail, removed)

    names = _site_name_map()
    removed_names = ", ".join(f"{code} - {names.get(code, code)}" for code in removed)
    readme = pd.DataFrame({
        "item": [
            "Scenario",
            "Removed dealer(s)",
            "Volume plan total",
            "Baseline total units",
            "Scenario total units",
            "Net change units",
            "Closure friction units",
            "Retention cap",
            "Retention floor",
            "Tau minutes",
            "How to read sector rows",
        ],
        "value": [
            "Remove selected McLaren dealer(s)",
            removed_names,
            sum(plan["targets"].values()),
            round(base_proj["units"].sum(), 1),
            round(scenario_proj["units"].sum(), 1),
            round(scenario_proj["units"].sum() - base_proj["units"].sum(), 1),
            closure_friction.get("closure_friction_units"),
            closure_friction.get("retention_cap"),
            closure_friction.get("retention_floor"),
            closure_friction.get("delta_time_tau_min"),
            "Baseline units are before closure. Raw scenario units are before closure friction. Scenario units are after friction. Reason explains reassignment or no change.",
        ],
    })

    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        readme.to_excel(writer, sheet_name="README", index=False)
        dealer_summary.to_excel(writer, sheet_name="dealer_summary", index=False)
        destination_summary.to_excel(writer, sheet_name="removed_destinations", index=False)
        sector_totals.to_excel(writer, sheet_name="sector_totals", index=False)
        detail.sort_values(["closure_friction_loss_units", "baseline_units"], ascending=[False, False]).to_excel(
            writer,
            sheet_name="sector_segment_detail",
            index=False,
        )
        for sheet in writer.sheets.values():
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions

    print(output.resolve())
    print(f"rows_sector_totals={len(sector_totals)}")
    print(f"rows_sector_segment_detail={len(detail)}")
    print(f"baseline={base_proj['units'].sum():.1f}")
    print(f"scenario={scenario_proj['units'].sum():.1f}")
    print(f"net={scenario_proj['units'].sum() - base_proj['units'].sum():.1f}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--removed", nargs="+", required=True, help="Removed McLaren site code(s)")
    parser.add_argument("--output", required=True, help="Output .xlsx path")
    args = parser.parse_args()
    export_workbook(args.removed, ROOT / args.output)


if __name__ == "__main__":
    main()
