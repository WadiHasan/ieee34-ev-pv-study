"""Checks that the model is right before trusting any result from it."""
import numpy as np
import pytest

from study import profiles as pr
from study.feeder import Case, run, snapshot_published

BASE = dict(xfm1_kva=750.0, xfm1_tap=1.025)

# IEEE 34-node test feeder report, bus 890 voltages (pu) with the published
# regulator taps.
PUBLISHED_890 = {"890.1": 0.9167, "890.2": 0.9235, "890.3": 0.9177}


def test_matches_published_ieee_result():
    v = snapshot_published()
    for node, ref in PUBLISHED_890.items():
        assert v[node] == pytest.approx(ref, rel=0.003), node


@pytest.mark.parametrize("mode", ["uncontrolled", "tou_timer", "managed"])
def test_every_charging_mode_delivers_the_same_energy(mode):
    kwh = pr.ev_profile_per_vehicle(mode).sum() * pr.DT_H
    assert kwh == pytest.approx(pr.EV_KWH_MEAN, rel=0.03)


def test_managed_charging_stays_in_the_overnight_window():
    p = pr.ev_profile_per_vehicle("managed")
    daytime = (pr.HOURS >= pr.OFFPEAK_END_H) & (pr.HOURS < pr.OFFPEAK_START_H)
    assert p[daytime].max() == pytest.approx(0.0, abs=1e-9)


def test_solar_is_zero_at_night():
    g = pr.pv_irradiance()
    assert g[pr.HOURS < 5].max() == 0 and g[pr.HOURS > 21.5].max() == 0
    assert 0.95 <= g.max() <= 1.0


def test_as_built_feeder_fails_and_fixed_baseline_passes():
    assert run(Case()).metrics["violation"]
    m = run(Case(**BASE)).metrics
    assert m["converged"] and not m["violation"]


def test_ev_energy_shows_up_at_the_substation():
    """Energy balance: 100 EVs x 9 kWh must appear in feeder import (plus losses)."""
    base = run(Case(**BASE)).metrics["energy_import_kwh"]
    ev = run(Case(ev_count=100, ev_mode="managed", **BASE)).metrics["energy_import_kwh"]
    added = 100 * pr.EV_KWH_MEAN
    assert added <= ev - base <= added * 1.2


def test_solar_reduces_import_and_can_reverse_flow():
    m = run(Case(load="light", pv_kw=1500, **BASE)).metrics
    assert m["feeder_min_kw"] < 0          # feeder exports at noon


def test_managed_charging_beats_uncontrolled():
    unc = run(Case(ev_count=300, ev_mode="uncontrolled", **BASE)).metrics
    man = run(Case(ev_count=300, ev_mode="managed", **BASE)).metrics
    assert unc["violation"] and not man["violation"]
    assert man["feeder_peak_kw"] < unc["feeder_peak_kw"]


def test_lower_substation_setpoint_reduces_solar_overvoltage():
    hi = run(Case(load="light", pv_kw=700, **BASE)).metrics
    lo = run(Case(load="light", pv_kw=700, source_pu=1.03, **BASE)).metrics
    assert hi["violation"] and not lo["violation"]
