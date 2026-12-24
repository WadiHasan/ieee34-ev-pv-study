"""Build the IEEE 34-bus feeder in OpenDSS, add EVs and rooftop solar, run a
24-hour quasi-static time series and summarize what broke.

Only this file talks to OpenDSS. Everything it returns is plain Python/numpy.
"""
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import opendssdirect as dss

from . import profiles as pr

FEEDER = Path(__file__).resolve().parent.parent / "feeder" / "ieee34Mod1.dss"

# ANSI C84.1 Range A, used as the planning limit on every node
V_LOW, V_HIGH = 0.95, 1.05
V_TOL = 1e-3                    # ignore rounding at the 1.05 pu source

# Conductor ampacities for the IEEE 34-bus line configurations (ACSR, typical
# utility ratings). The test case ships without ratings, so we add them.
AMPACITY = {"300": 230.0, "301": 180.0, "302": 140.0, "303": 140.0, "304": 180.0}

REGULATORS = ["reg1a", "reg1b", "reg1c", "reg2a", "reg2b", "reg2c"]
TAP_STEP = 0.00625              # 5/8 % per step, 32-step regulator


@dataclass
class Case:
    """One scenario. Every field has a 'nothing added' default."""
    name: str = "base"
    load: str = "winter"        # "winter" (evening peak) or "light" (sunny-day study)
    ev_count: float = 0.0       # number of EVs on the feeder
    ev_mode: str = "uncontrolled"
    pv_kw: float = 0.0          # total rooftop PV, kW DC at 1000 W/m2
    pv_voltvar: bool = False    # IEEE 1547-2018 Category B volt-var on all inverters
    pv_pf: float = 1.0          # fixed power factor; negative = absorbing vars (e.g. -0.95)
    sky: str = "clear"
    xfm1_kva: float = 500.0     # 24.9/4.16 kV transformer feeding bus 888/890
    caps_switched: bool = False  # take the two fixed capacitors off on light-load days
    xfm1_tap: float = 1.0       # no-load tap on the 4.16 kV side (1.05 = +5 %)
    reg888: bool = False        # add a 4.16 kV step-voltage regulator at bus 888
    reg888_r: float = 6.0       # its line-drop compensation settings (volts)
    reg888_x: float = 3.0
    source_pu: float = 1.05     # substation bus voltage setpoint


@dataclass
class Result:
    case: Case
    metrics: dict
    series: dict = field(repr=False)
    profile: dict = field(repr=False)


# ---------------------------------------------------------------------------
def _cmd(s):
    dss.Text.Command(s)


def _loadshape(name, values):
    vals = " ".join(f"{v:.5f}" for v in values)
    _cmd(f"New Loadshape.{name} npts={len(values)} minterval=15 mult=({vals})")


def _base_loads():
    """Snapshot of the original loads: name, bus, phases, conn, kV, kW."""
    out = []
    i = dss.Loads.First()
    while i > 0:
        dss.Circuit.SetActiveElement("Load." + dss.Loads.Name())
        out.append(dict(name=dss.Loads.Name(), bus=dss.CktElement.BusNames()[0],
                        phases=dss.CktElement.NumPhases(),
                        conn="delta" if dss.Loads.IsDelta() else "wye",
                        kv=dss.Loads.kV(), kw=dss.Loads.kW()))
        i = dss.Loads.Next()
    return out


def build(case: Case):
    """Compile the feeder and apply everything the case asks for."""
    _cmd("clear")
    _cmd(f'compile "{FEEDER}"')

    # ratings
    i = dss.Lines.First()
    while i > 0:
        amps = AMPACITY.get(dss.Lines.LineCode())
        if amps:
            dss.Lines.NormAmps(amps)
            dss.Lines.EmergAmps(amps * 1.25)
        i = dss.Lines.Next()
    if case.xfm1_kva != 500.0:
        _cmd(f"Edit Transformer.XFM1 kvas=({case.xfm1_kva} {case.xfm1_kva})")
    if case.xfm1_tap != 1.0:
        _cmd(f"Transformer.XFM1.wdg=2 Tap={case.xfm1_tap}")
    if case.reg888:
        # Single-phase regulators between 888 and a new bus 888r; line L32 now
        # starts at 888r. Regulates the far end (bus 890) with line-drop
        # compensation, the same way regulators 1 and 2 are set up.
        _cmd("Edit Line.L32 bus1=888r.1.2.3")
        for ph, x in zip("abc", "123"):
            _cmd(f"New Transformer.reg3{ph} phases=1 windings=2 bank=reg3 "
                 f"buses=(888.{x} 888r.{x}) conns='wye wye' kvs='2.4018 2.4018' "
                 f"kvas='2000 2000' XHL=1")
            _cmd(f"New RegControl.creg3{ph} transformer=reg3{ph} winding=2 vreg=122 "
                 f"band=2 ptratio=20 ctprim=100 R={case.reg888_r} X={case.reg888_x}")
    if case.source_pu != 1.05:
        _cmd(f"Edit Vsource.source pu={case.source_pu}")
    if case.caps_switched:
        _cmd("Edit Capacitor.C844 enabled=no")
        _cmd("Edit Capacitor.C848 enabled=no")

    loads = _base_loads()
    total_kw = sum(l["kw"] for l in loads)

    base = pr.residential_load() if case.load == "winter" else pr.light_load()
    _loadshape("base", base)
    _cmd("batchedit Load..* daily=base")

    if case.ev_count > 0:
        per_ev = pr.ev_profile_per_vehicle(case.ev_mode)
        peak = per_ev.max()
        _loadshape("ev", per_ev / peak)
        for l in loads:
            n = case.ev_count * l["kw"] / total_kw            # EVs at this load point
            _cmd(f"New Load.ev_{l['name']} bus1={l['bus']} phases={l['phases']} "
                 f"conn={l['conn']} kV={l['kv']} kW={n * peak:.4f} pf=0.99 model=1 "
                 f"vminpu=0.85 daily=ev")

    if case.pv_kw > 0:
        _loadshape("irr", pr.pv_irradiance(case.sky))
        for l in loads:
            p = case.pv_kw * l["kw"] / total_kw
            kva = 1.1 * p
            bus, kv = l["bus"], l["kv"]
            if l["phases"] == 1 and l["conn"] == "delta":
                # Rooftop inverters sit behind a service transformer; connect the
                # single-phase ones line-to-neutral on the first phase of the pair.
                parts = bus.split(".")
                bus, kv = f"{parts[0]}.{parts[1]}", round(kv / np.sqrt(3), 3)
            _cmd(f"New PVSystem.pv_{l['name']} bus1={bus} phases={l['phases']} "
                 f"conn=wye kV={kv} Pmpp={p:.4f} kVA={kva:.4f} "
                 f"kvarMax={0.44 * kva:.4f} kvarMaxAbs={0.44 * kva:.4f} "
                 f"irradiance=1 daily=irr pf={case.pv_pf} %cutin=0.05 %cutout=0.05 wattpriority=no")
        if case.pv_voltvar:
            # IEEE 1547-2018 Category B default volt-var curve
            _cmd("New XYcurve.vv npts=4 Xarray=[0.92 0.98 1.02 1.08] Yarray=[0.44 0 0 -0.44]")
            _cmd("New InvControl.vv mode=VOLTVAR vvc_curve1=vv voltage_curvex_ref=rated "
                 "RefReactivePower=VARMAX")

    _cmd("CalcVoltageBases")             # picks up any new bus (e.g. 888r)
    _cmd("New EnergyMeter.head Line.L1 1")
    _cmd("set maxcontroliter=200 maxiterations=100")
    return loads


# ---------------------------------------------------------------------------
def _xfm1_kva():
    dss.Circuit.SetActiveElement("Transformer.XFM1")
    p = np.array(dss.CktElement.Powers()).reshape(-1, 2)[:3].sum(0)
    return float(np.hypot(*p))


def _line_loading_max():
    worst, name = 0.0, ""
    i = dss.Lines.First()
    while i > 0:
        dss.Circuit.SetActiveElement("Line." + dss.Lines.Name())
        n = dss.CktElement.NumPhases()
        amps = max(dss.CktElement.CurrentsMagAng()[0:2 * n:2])
        pct = 100 * amps / dss.Lines.NormAmps()
        if pct > worst:
            worst, name = pct, dss.Lines.Name()
        i = dss.Lines.Next()
    return worst, name


def _taps():
    out = []
    for r in REGULATORS:
        dss.Transformers.Name(r)
        out.append(round((dss.Transformers.Tap() - 1) / TAP_STEP))
    return np.array(out)


def run(case: Case) -> Result:
    """24-hour quasi-static time series, 96 steps of 15 minutes."""
    loads = build(case)
    # ANSI C84.1 limits apply where customers are served, so only buses that
    # carry load (and therefore rooftop PV and EV chargers) are checked.
    served = {l["bus"].split(".")[0].lower() for l in loads}
    all_nodes = dss.Circuit.AllNodeNames()
    keep = [i for i, n in enumerate(all_nodes) if n.split(".")[0] in served]
    nodes = [all_nodes[i] for i in keep]

    _cmd("set mode=daily stepsize=15m number=1")
    _cmd("set hour=0 sec=0")

    V = np.zeros((pr.STEPS, len(nodes)))
    head_kw = np.zeros(pr.STEPS)
    loss_kw = np.zeros(pr.STEPS)
    xfm = np.zeros(pr.STEPS)
    line_pct = np.zeros(pr.STEPS)
    taps = np.zeros((pr.STEPS, len(REGULATORS)), dtype=int)
    worst_line = ""
    converged = True

    for k in range(pr.STEPS):
        dss.Solution.Solve()
        converged &= bool(dss.Solution.Converged())
        V[k] = np.array(dss.Circuit.AllBusMagPu())[keep]
        head_kw[k] = -dss.Circuit.TotalPower()[0]
        loss_kw[k] = dss.Circuit.Losses()[0] / 1000
        xfm[k] = 100 * _xfm1_kva() / case.xfm1_kva
        line_pct[k], ln = _line_loading_max()
        if line_pct[k] >= line_pct.max():
            worst_line = ln
        taps[k] = _taps()

    under = V < V_LOW
    over = V > V_HIGH + V_TOL
    bus_of = np.array([n.split(".")[0] for n in nodes])
    kmin, kmax = np.unravel_index(V.argmin(), V.shape), np.unravel_index(V.argmax(), V.shape)

    metrics = dict(
        case=case.name,
        converged=converged,
        v_min=float(V.min()), v_min_bus=nodes[kmin[1]], v_min_time=_hhmm(kmin[0]),
        v_max=float(V.max()), v_max_bus=nodes[kmax[1]], v_max_time=_hhmm(kmax[0]),
        uv_node_hours=float(under.sum() * pr.DT_H),
        ov_node_hours=float(over.sum() * pr.DT_H),
        uv_buses=int(len(set(bus_of[under.any(0)]))),
        ov_buses=int(len(set(bus_of[over.any(0)]))),
        xfm1_peak_pct=float(xfm.max()),
        xfm1_over_hours=float((xfm > 100).sum() * pr.DT_H),
        line_peak_pct=float(line_pct.max()), line_peak_name=worst_line,
        feeder_peak_kw=float(head_kw.max()),
        feeder_min_kw=float(head_kw.min()),
        energy_import_kwh=float(head_kw.sum() * pr.DT_H),
        losses_kwh=float(loss_kw.sum() * pr.DT_H),
        tap_changes=int(np.abs(np.diff(taps, axis=0)).sum()),
    )
    metrics["violation"] = bool(metrics["uv_node_hours"] > 0 or metrics["ov_node_hours"] > 0
                                or metrics["xfm1_over_hours"] > 0
                                or metrics["line_peak_pct"] > 100)

    series = dict(hours=pr.HOURS, head_kw=head_kw, v_min=V.min(1), v_max=V.max(1),
                  xfm1_pct=xfm, losses_kw=loss_kw, taps=taps,
                  nodes=nodes, node_vmin=V.min(0), node_vmax=V.max(0))
    profile = _profile_at(V, nodes, int(V.min(1).argmin()) if case.pv_kw == 0
                          else int(V.max(1).argmax()))
    return Result(case, metrics, series, profile)


def _profile_at(V, nodes, k):
    """Voltage vs distance from the substation at time step k (for plots).
    Distances come from the energy meter; the circuit is left at the final
    step, so this uses the voltages recorded at step k."""
    dist = dict(zip(dss.Circuit.AllBusNames(), dss.Circuit.AllBusDistances()))
    d = np.array([dist.get(n.split(".")[0], np.nan) for n in nodes])
    ph = np.array([int(n.split(".")[1]) for n in nodes])
    return dict(step=k, time=_hhmm(k), dist_km=d, phase=ph, v=V[k], nodes=nodes)


def _hhmm(k):
    m = int(k * 15)
    return f"{m // 60:02d}:{m % 60:02d}"


def snapshot_published():
    """Peak-load snapshot with regulator taps forced to the values in the IEEE
    test feeder report. Used only to check that the model matches the
    published answer."""
    _cmd("clear")
    _cmd(f'compile "{FEEDER}"')
    for r, t in zip(REGULATORS, [12, 5, 5, 13, 11, 12]):
        _cmd(f"Transformer.{r}.wdg=2 Tap={1 + TAP_STEP * t}")
    _cmd("set controlmode=off")
    _cmd("solve")
    return dict(zip(dss.Circuit.AllNodeNames(), dss.Circuit.AllBusMagPu()))
