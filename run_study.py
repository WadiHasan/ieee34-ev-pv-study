"""Run the whole study: base-case check, EV and solar scenarios, hosting
capacity with and without mitigations. Writes CSVs to results/ and charts to
figures/. Takes about a minute.

    python run_study.py
"""
import csv
import json
from dataclasses import asdict, replace
from pathlib import Path

import numpy as np

from study import profiles as pr
from study.feeder import Case, run, snapshot_published
from study import plots

ROOT = Path(__file__).resolve().parent
RES, FIG = ROOT / "results", ROOT / "figures"
RES.mkdir(exist_ok=True)
FIG.mkdir(exist_ok=True)

TOTAL_PEAK_KW = 1769.0          # sum of IEEE 34-bus spot + distributed loads
KW_PER_CUSTOMER = 2.0           # assumed diversified peak per customer
CUSTOMERS = round(TOTAL_PEAK_KW / KW_PER_CUSTOMER)

# Fixed baseline: the 24.9/4.16 kV transformer (XFM1) is overloaded and bus 890
# is below 0.95 pu in the published feeder. Cheapest fix that passes:
# 750 kVA unit with its no-load tap at +2.5 %.
BASE = dict(xfm1_kva=750.0, xfm1_tap=1.025)

EV_CASES = {
    "Uncontrolled": Case("ev_uncontrolled", ev_mode="uncontrolled", **BASE),
    "TOU timer (11 pm)": Case("ev_tou", ev_mode="tou_timer", **BASE),
    "Managed (11 pm-7 am)": Case("ev_managed", ev_mode="managed", **BASE),
    "Uncontrolled + 4.16 kV regulator": Case("ev_reg", ev_mode="uncontrolled",
                                             xfm1_kva=750.0, reg888=True),
}
PV_CASES = {
    "Unity power factor": Case("pv_unity", load="light", **BASE),
    "Volt-var (IEEE 1547)": Case("pv_voltvar", load="light", pv_voltvar=True, **BASE),
    "Fixed PF 0.90 absorbing": Case("pv_pf090", load="light", pv_pf=-0.90, **BASE),
    "Capacitors switched off": Case("pv_caps", load="light", caps_switched=True, **BASE),
    "Substation at 1.03 pu": Case("pv_src103", load="light", source_pu=1.03, **BASE),
}


def hosting(case, field, coarse, fine):
    """Largest value of `field` with no violation: coarse scan, then refine."""
    ok, fail_m = 0.0, None
    for x in coarse:
        m = run(replace(case, **{field: x})).metrics
        if m["violation"]:
            fail_m = m
            break
        ok = x
    if fail_m is not None:
        for x in np.arange(ok + fine, ok + (coarse[1] - coarse[0]), fine):
            m = run(replace(case, **{field: float(x)})).metrics
            if m["violation"]:
                fail_m = m
                break
            ok = float(x)
    return ok, fail_m


def limit_reason(m):
    if m is None:
        return "no limit reached in range"
    if m["xfm1_over_hours"] > 0:
        return f"XFM1 overload ({m['xfm1_peak_pct']:.0f} %)"
    if m["uv_node_hours"] > 0:
        return f"under-voltage at {m['v_min_bus'].split('.')[0]} ({m['v_min']:.3f} pu, {m['v_min_time']})"
    if m["ov_node_hours"] > 0:
        return f"over-voltage at {m['v_max_bus'].split('.')[0]} ({m['v_max']:.3f} pu, {m['v_max_time']})"
    return f"line overload ({m['line_peak_name']})"


def main():
    summary = {"customers_assumed": CUSTOMERS}

    # 1. Model check against the published IEEE answer -----------------------
    v = snapshot_published()
    summary["published_check_890"] = {n: round(v[n], 4) for n in ("890.1", "890.2", "890.3")}

    # 2. Base cases ------------------------------------------------------------
    rows = []
    scen = {
        "as_built": Case("as_built"),
        "fixed_baseline": Case("fixed_baseline", **BASE),
        "fixed_baseline_light_day": Case("fixed_baseline_light_day", load="light", **BASE),
        "substation_1.03_winter": Case("substation_1.03_winter", source_pu=1.03, **BASE),
    }
    for n in (100, 300):
        for label, c in EV_CASES.items():
            scen[f"{c.name}_{n}"] = replace(c, name=f"{c.name}_{n}", ev_count=n)
    for label, c in PV_CASES.items():
        scen[f"{c.name}_1000kW"] = replace(c, name=f"{c.name}_1000kW", pv_kw=1000)
    results = {k: run(c) for k, c in scen.items()}
    for k, r in results.items():
        assert r.metrics["converged"], k
        rows.append(r.metrics)
    _csv(RES / "scenarios.csv", rows)

    # 3. Hosting capacity ----------------------------------------------------
    hc_rows = []
    for label, c in EV_CASES.items():
        ok, m = hosting(c, "ev_count", list(range(0, 1201, 50)), 10)
        hc_rows.append(dict(study="EV", case=label, hosting=ok, unit="EVs",
                            pct_customers=round(100 * ok / CUSTOMERS, 1),
                            limited_by=limit_reason(m)))
        print(f"EV  {label:34s} {ok:6.0f} EVs  -> {limit_reason(m)}")
    for label, c in PV_CASES.items():
        ok, m = hosting(c, "pv_kw", list(range(0, 3001, 250)), 50)
        hc_rows.append(dict(study="PV", case=label, hosting=ok, unit="kW",
                            pct_customers=round(100 * ok / TOTAL_PEAK_KW, 1),
                            limited_by=limit_reason(m)))
        print(f"PV  {label:34s} {ok:6.0f} kW   -> {limit_reason(m)}")
    _csv(RES / "hosting_capacity.csv", hc_rows)
    summary["hosting"] = hc_rows
    (RES / "summary.json").write_text(json.dumps(summary, indent=2))

    # 4. Charts ----------------------------------------------------------------
    plots.ev_profiles(FIG / "ev_charging_profiles.png")
    plots.day_lines(
        FIG / "ev_feeder_demand.png",
        {"No EVs": results["fixed_baseline"],
         **{l: results[f"{c.name}_300"] for l, c in list(EV_CASES.items())[:3]}},
        key="head_kw", ylabel="Feeder demand (kW)",
        title="Feeder demand with 300 EVs, winter weekday")
    plots.day_lines(
        FIG / "ev_min_voltage.png",
        {"No EVs": results["fixed_baseline"],
         **{l: results[f"{c.name}_300"] for l, c in list(EV_CASES.items())[:3]}},
        key="v_min", ylabel="Lowest customer voltage (pu)", limit=0.95,
        title="Lowest customer voltage with 300 EVs")
    plots.day_lines(
        FIG / "pv_max_voltage.png",
        {"No solar": results["fixed_baseline_light_day"],
         **{l: results[f"{c.name}_1000kW"] for l, c in PV_CASES.items()
            if l in ("Unity power factor", "Volt-var (IEEE 1547)", "Substation at 1.03 pu")}},
        key="v_max", ylabel="Highest customer voltage (pu)", limit=1.05,
        title="Highest customer voltage with 1,000 kW of rooftop solar, sunny spring day")
    plots.hosting_bars(FIG / "ev_hosting_capacity.png",
                       [r for r in hc_rows if r["study"] == "EV"], "EVs before the first violation",
                       "EV hosting capacity by charging strategy", CUSTOMERS)
    plots.hosting_bars(FIG / "pv_hosting_capacity.png",
                       [r for r in hc_rows if r["study"] == "PV"], "Rooftop solar before the first violation (kW)",
                       "Solar hosting capacity by mitigation", None)
    plots.feeder_map(FIG / "feeder_map_ev300.png", results["ev_uncontrolled_300"],
                     "300 uncontrolled EVs")
    plots.voltage_profile(FIG / "voltage_profile.png",
                          {"As built (peak)": results["as_built"],
                           "Fixed baseline (peak)": results["fixed_baseline"],
                           "300 uncontrolled EVs": results["ev_uncontrolled_300"]})
    print("done:", RES, FIG)


def _csv(path, rows):
    keys = list(rows[0].keys())
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        for r in rows:
            w.writerow({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()})


if __name__ == "__main__":
    main()
