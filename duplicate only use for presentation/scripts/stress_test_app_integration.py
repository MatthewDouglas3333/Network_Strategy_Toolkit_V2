"""Stress-test the Flask app integration for the competitive decay model."""

from __future__ import annotations

import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SHARED_CODE = ROOT / "NETWORK STRATEGY BUILDER_Old" / "SHARED-CODE"
REPORT = ROOT / "APP_INTEGRATION_STRESS_TEST.md"
sys.path.insert(0, str(SHARED_CODE))

import decay_model as dm  # noqa: E402
import network_strategy_api as api  # noqa: E402


class Checks:
    def __init__(self):
        self.passes: list[str] = []
        self.failures: list[str] = []
        self.warnings: list[str] = []

    def require(self, condition: bool, message: str):
        (self.passes if condition else self.failures).append(message)

    def warn(self, condition: bool, message: str):
        if condition:
            self.warnings.append(message)


def _jsonable(checks: Checks, payload, name: str):
    try:
        json.dumps(payload)
        checks.passes.append(f"{name} is JSON serialisable")
    except TypeError as exc:
        checks.failures.append(f"{name} is not JSON serialisable: {exc}")


def main() -> None:
    checks = Checks()
    checks.require(dm.available(), "Decay model fitted outputs are available")

    volume = api.get_volume_plan_payload()
    _jsonable(checks, volume, "volume plan payload")
    segments = [row["segment"] for row in volume.get("segments", [])]
    checks.require(set(segments) == set(dm.segment_labels()), "Volume Planning exposes every fitted segment")
    checks.require(any(row.get("requires_volume_assumption") for row in volume.get("segments", [])), "Volume Planning flags competitor-derived segments")

    baseline = api.get_impact_baseline_payload()
    _jsonable(checks, baseline, "impact baseline payload")
    checks.require(baseline.get("model") == "competitive_decay", "Impact baseline uses competitive decay model")
    checks.require(baseline.get("baseline", {}).get("total_units", 0) > 0, "Impact baseline has positive projected units")
    checks.require(len(baseline.get("dealers", [])) >= 7, "Impact baseline exposes McLaren dealers")

    remove_new_forest = api.get_impact_scenario_payload(excluded_sites=["21022A"])
    _jsonable(checks, remove_new_forest, "remove New Forest scenario")
    checks.require(remove_new_forest.get("model") == "competitive_decay", "Removal scenario uses competitive decay model")
    nf_delta = remove_new_forest.get("delta", {}).get("by_dealer", {}).get("21022A", {}).get("delta_units", 0)
    checks.require(nf_delta < 0, "Removing McLaren New Forest gives that dealer a negative delta")
    total_delta = remove_new_forest.get("scenario", {}).get("total_units", 0) - remove_new_forest.get("baseline", {}).get("total_units", 0)
    checks.require(total_delta <= 0, "Removing a dealer does not increase total projected volume")
    checks.require(
        remove_new_forest.get("closure_friction", {}).get("closure_friction_units", 0) > 0,
        "Removing a dealer applies closure-friction recapture loss",
    )

    major_closure = api.get_impact_scenario_payload(excluded_sites=["20982A", "20009A", "20989A"])
    _jsonable(checks, major_closure, "remove Hatfield Manchester Leeds scenario")
    major_delta = major_closure.get("scenario", {}).get("total_units", 0) - major_closure.get("baseline", {}).get("total_units", 0)
    checks.require(major_delta < -100, "Removing Hatfield, Manchester and Leeds creates a material network loss")
    checks.require(
        major_closure.get("closure_friction", {}).get("closure_friction_units", 0) > 50,
        "Major closure scenario applies material closure friction",
    )

    unknown_remove = api.get_impact_scenario_payload(excluded_sites=["UNKNOWN-SITE"])
    unknown_delta = unknown_remove.get("scenario", {}).get("total_units", 0) - unknown_remove.get("baseline", {}).get("total_units", 0)
    checks.require(abs(unknown_delta) < 1e-9, "Unknown removed dealer code does not change scenario volume")

    all_codes = list((baseline.get("baseline", {}).get("by_dealer") or {}).keys())
    all_removed = api.get_impact_scenario_payload(excluded_sites=all_codes)
    checks.require(all_removed.get("scenario", {}).get("total_units", -1) == 0, "Removing every McLaren dealer leaves zero projected network volume")

    if dm.graphhopper_health():
        add_west_london = api.get_impact_scenario_payload(
            added_dealers=[{"site_code": "NEW-WL", "name": "McLaren West London", "lat": 51.501, "lon": -0.192}]
        )
        _jsonable(checks, add_west_london, "add West London scenario")
        added_delta = add_west_london.get("delta", {}).get("by_dealer", {}).get("NEW-WL", {}).get("delta_units", 0)
        checks.require(added_delta > 0, "Adding West London captures positive projected volume")
        add_total_delta = add_west_london.get("scenario", {}).get("total_units", 0) - add_west_london.get("baseline", {}).get("total_units", 0)
        checks.require(add_total_delta >= 0, "Adding a dealer does not reduce total projected volume")
    else:
        offline = api.get_impact_scenario_payload(
            added_dealers=[{"site_code": "NEW-WL", "name": "McLaren West London", "lat": 51.501, "lon": -0.192}]
        )
        checks.require(offline.get("gh_offline") is True, "Add-dealer scenario fails clearly when GraphHopper is offline")
        checks.warn(True, "GraphHopper was offline, so live add-dealer routing was not stress-tested")

    checks.warn(bool(baseline.get("model_warnings")), "Model warnings are present and should be shown in UI")

    status = "PASS" if not checks.failures else "FAIL"
    lines = [
        "# App Integration Stress Test",
        "",
        f"Status: **{status}**",
        "",
        f"Checks passed: {len(checks.passes)}",
        f"Failures: {len(checks.failures)}",
        f"Warnings: {len(checks.warnings)}",
        "",
    ]
    if checks.failures:
        lines.extend(["## Failures", ""])
        lines.extend(f"- {item}" for item in checks.failures)
        lines.append("")
    if checks.warnings:
        lines.extend(["## Warnings", ""])
        lines.extend(f"- {item}" for item in checks.warnings)
        lines.append("")
    lines.extend(["## Passed Checks", ""])
    lines.extend(f"- {item}" for item in checks.passes)
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"app_integration_status={status}")
    print(f"passes={len(checks.passes)} warnings={len(checks.warnings)} failures={len(checks.failures)}")
    print(f"wrote {REPORT}")
    if checks.failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
