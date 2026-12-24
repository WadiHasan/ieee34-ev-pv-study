"""24-hour profiles at 15-minute resolution (96 steps).

Every profile is a plain numpy array so it can be plotted, tested and handed
to OpenDSS as a LoadShape. Random parts use a fixed seed so results repeat.
"""
import numpy as np

STEPS = 96                      # 15-minute steps in a day
DT_H = 24 / STEPS               # 0.25 h
HOURS = np.arange(STEPS) * DT_H

# Typical Ontario winter weekday, normalized to the evening peak (1.0 at 18:00).
# The IEEE 34-bus spot and distributed loads are treated as the peak-hour values.
_HOURLY_LOAD = [0.55, 0.50, 0.48, 0.47, 0.48, 0.55, 0.68, 0.80, 0.80, 0.75,
                0.72, 0.70, 0.70, 0.68, 0.68, 0.72, 0.82, 0.95, 1.00, 0.98,
                0.92, 0.82, 0.70, 0.60]

# Level 2 home charger (240 V, 30 A)
CHARGER_KW = 7.2
# Average daily driving energy per EV, kWh (about 45 km/day at 0.2 kWh/km)
EV_KWH_MEAN, EV_KWH_SD = 9.0, 3.0
# Overnight off-peak window used by the managed-charging cases (11 pm to 7 am)
OFFPEAK_START_H, OFFPEAK_END_H = 23.0, 7.0


def _hourly_to_steps(hourly):
    """Linear interpolation of 24 hourly points to 96 steps, wrapping at midnight."""
    x = np.arange(25)
    y = np.r_[hourly, hourly[0]]
    return np.interp(HOURS, x, y)


def residential_load():
    """Base load multiplier for every existing IEEE 34-bus load."""
    return _hourly_to_steps(_HOURLY_LOAD)


def light_load(scale=0.6):
    """Spring/summer weekday: same shape, lower level. Used for solar studies,
    because the worst case for over-voltage is high sun with little load."""
    return scale * residential_load()


def _sessions(n, mode, rng):
    """Draw n charging sessions; return (start_hour, duration_hour) arrays."""
    energy = np.clip(rng.normal(EV_KWH_MEAN, EV_KWH_SD, n), 2.0, 25.0)
    dur = energy / CHARGER_KW
    arrive = np.clip(rng.normal(18.0, 1.5, n), 14.0, 23.5)   # home from work
    if mode == "uncontrolled":
        start = arrive
    elif mode == "tou_timer":
        # Everyone sets the car to start when cheap power begins: 11 pm sharp.
        start = np.full(n, OFFPEAK_START_H)
    elif mode == "managed":
        # Utility or charger app staggers start times across the window so the
        # session still finishes by 7 am.
        window = (OFFPEAK_END_H + 24.0) - OFFPEAK_START_H
        latest = OFFPEAK_START_H + window - dur
        start = OFFPEAK_START_H + rng.uniform(0, 1, n) * (latest - OFFPEAK_START_H)
    else:
        raise ValueError(mode)
    return start, dur


def ev_profile_per_vehicle(mode, n=20000, seed=2026):
    """Average kW drawn per EV over the day (diversified), for a charging mode.

    Built by Monte Carlo: n random sessions are laid on a 15-minute grid,
    wrapping past midnight (each day is assumed to look like the last).
    """
    rng = np.random.default_rng(seed)
    start, dur = _sessions(n, mode, rng)
    kw = np.zeros(STEPS)
    for s, d in zip(start, dur):
        t0, t1 = s, s + d
        # energy in each 15-min bin = overlap(hours) * charger kW
        for k in range(int(np.floor(t0 / DT_H)), int(np.ceil(t1 / DT_H))):
            lo, hi = k * DT_H, (k + 1) * DT_H
            ov = max(0.0, min(hi, t1) - max(lo, t0))
            kw[k % STEPS] += ov * CHARGER_KW / DT_H
    return kw / n


def pv_irradiance(sky="clear", seed=7):
    """Per-unit irradiance (1.0 = 1000 W/m2) for a sunny day near the June
    solstice in southern Ontario: sunrise ~5:40, sunset ~21:00, noon ~13:20 EDT.
    'cloudy' adds passing-cloud dips, which make regulators work harder."""
    rise, sett = 5.7, 21.0
    x = np.clip((HOURS - rise) / (sett - rise), 0, 1)
    g = np.sin(np.pi * x) ** 1.3
    g[(HOURS < rise) | (HOURS > sett)] = 0.0
    if sky == "cloudy":
        rng = np.random.default_rng(seed)
        dips = rng.uniform(0, 1, STEPS) < 0.35
        g = g * np.where(dips, rng.uniform(0.25, 0.7, STEPS), 1.0)
    return g
