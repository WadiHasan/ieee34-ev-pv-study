"""Static charts for the README. One palette, fixed slot order, neutral grey
for the 'nothing added' reference and for planning limits."""
import re
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
import numpy as np

from . import profiles as pr

SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"]   # validated slots 1-4
REF = "#8c8c8c"            # reference case (no EVs / no solar)
LIMIT = "#555555"          # ANSI limit lines
TEXT, TEXT2, GRID = "#191919", "#666666", "#e6e6e6"
BLUES = LinearSegmentedColormap.from_list("blues", ["#0b3c7a", "#257de0", "#cfe3fa"])

FEEDER_DIR = Path(__file__).resolve().parent.parent / "feeder"

plt.rcParams.update({
    "font.size": 10, "axes.edgecolor": GRID, "axes.labelcolor": TEXT2,
    "xtick.color": TEXT2, "ytick.color": TEXT2, "axes.titlesize": 12,
    "axes.titleweight": "bold", "axes.titlecolor": TEXT, "axes.titlelocation": "left",
    "axes.spines.top": False, "axes.spines.right": False, "figure.dpi": 150,
    "legend.frameon": False, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
})


def _hours_axis(ax):
    ax.set_xlim(0, 24)
    ax.set_xticks(range(0, 25, 3))
    ax.set_xticklabels([f"{h:02d}:00" for h in range(0, 25, 3)])
    ax.set_xlabel("Time of day")


def _save(fig, path):
    fig.tight_layout()
    fig.savefig(path, facecolor="white")
    plt.close(fig)


def ev_profiles(path):
    fig, ax = plt.subplots(figsize=(8, 3.8))
    modes = [("uncontrolled", "Uncontrolled (plug in on arrival)"),
             ("tou_timer", "TOU timer (all start at 11 pm)"),
             ("managed", "Managed (staggered 11 pm-7 am)")]
    h = np.r_[pr.HOURS, 24.0]
    for (m, label), c in zip(modes, SERIES):
        y = pr.ev_profile_per_vehicle(m)
        ax.step(h, np.r_[y, y[0]], where="post", color=c, lw=2, label=label)
    ax.set_ylabel("Average kW per EV")
    ax.set_title("Same energy per EV (9 kWh), three charging behaviours")
    ax.legend(loc="upper left", fontsize=9)
    _hours_axis(ax)
    ax.set_ylim(0, 8)
    _save(fig, path)


def day_lines(path, results, key, ylabel, title, limit=None):
    fig, ax = plt.subplots(figsize=(8, 3.8))
    h = results[next(iter(results))].series["hours"]
    for i, (label, r) in enumerate(results.items()):
        color = REF if i == 0 else SERIES[i - 1]
        ax.plot(h, r.series[key], color=color, lw=2, label=label,
                ls="--" if i == 0 else "-")
    if limit is not None:
        ax.axhline(limit, color=LIMIT, lw=1, ls=":")
        ax.annotate(f"ANSI limit {limit:.2f} pu", (0.3, limit), xytext=(0, 4),
                    textcoords="offset points", color=TEXT2, fontsize=8.5)
    ax.set_ylabel(ylabel)
    ax.set_title(title)
    ax.legend(loc="best", fontsize=9)
    _hours_axis(ax)
    _save(fig, path)


def hosting_bars(path, rows, xlabel, title, customers):
    fig, ax = plt.subplots(figsize=(8, 0.75 * len(rows) + 1.3))
    names = [r["case"] for r in rows][::-1]
    vals = [r["hosting"] for r in rows][::-1]
    ax.barh(names, vals, color=SERIES[0], height=0.55)
    xmax = max(vals) * (1.55 if customers else 1.2) if max(vals) else 1
    ax.set_axisbelow(True)
    for y, v in enumerate(vals):
        txt = f"{v:,.0f}"
        if customers:
            txt += f"  ({100 * v / customers:.0f}% of customers)"
        ax.annotate(txt, (v, y), xytext=(5, 0), textcoords="offset points",
                    va="center", color=TEXT, fontsize=9)
    ax.set_xlim(0, xmax)
    ax.set_xlabel(xlabel)
    ax.set_title(title)
    ax.grid(axis="y", visible=False)
    _save(fig, path)


def _feeder_geometry():
    xy = {}
    for line in (FEEDER_DIR / "IEEE34_BusXY.csv").read_text().splitlines():
        b, x, y = line.split(",")[:3]
        xy[b.strip().lower()] = (float(x), float(y))
    text = (FEEDER_DIR / "ieee34Mod1.dss").read_text().lower()
    edges = re.findall(r"bus1=(\w+)[.\d]*\s+bus2=(\w+)", text)
    edges += [("832", "888")]                               # XFM1
    edges += re.findall(r"buses=\((\w+)\.\d\s+(\w+)\.\d\)", text)
    clean = lambda b: b.rstrip("r")
    return xy, [(clean(a), clean(b)) for a, b in edges]


def feeder_map(path, result, title):
    xy, edges = _feeder_geometry()
    s = result.series
    bus_min = {}
    for n, v in zip(s["nodes"], s["node_vmin"]):
        b = n.split(".")[0]
        bus_min[b] = min(v, bus_min.get(b, 9))
    fig, ax = plt.subplots(figsize=(9, 5))
    for a, b in edges:
        if a in xy and b in xy:
            ax.plot(*zip(xy[a], xy[b]), color="#c8c8c8", lw=1.5, zorder=1)
    bs = [b for b in bus_min if b in xy]
    v = np.array([bus_min[b] for b in bs])
    sc = ax.scatter([xy[b][0] for b in bs], [xy[b][1] for b in bs], c=v, cmap=BLUES,
                    vmin=0.85, vmax=1.05, s=70, edgecolors="white", linewidths=2, zorder=3)
    ax.scatter(*xy["800"], marker="s", s=90, color=TEXT, zorder=3)
    ax.annotate("Substation 800", xy["800"], xytext=(6, 8), textcoords="offset points",
                fontsize=8.5, color=TEXT)
    worst = bs[int(v.argmin())]
    ax.annotate(f"Worst: bus {worst}, {v.min():.3f} pu", xy[worst], xytext=(8, -14),
                textcoords="offset points", fontsize=9, color=TEXT)
    low = int((v < 0.95).sum())
    title = f"{title}: {low} of {len(bs)} customer buses drop below 0.95 pu"
    cb = fig.colorbar(sc, ax=ax, shrink=0.8)
    cb.set_label("Lowest voltage over the day (pu)", color=TEXT2)
    cb.outline.set_visible(False)
    ax.set_title(title)
    ax.set_xticks([]); ax.set_yticks([]); ax.grid(False)
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.set_aspect("equal", adjustable="datalim")
    _save(fig, path)


def voltage_profile(path, results):
    fig, ax = plt.subplots(figsize=(8, 4))
    for i, (label, r) in enumerate(results.items()):
        p = r.profile
        color = REF if i == 0 else SERIES[i - 1]
        order = np.argsort(p["dist_km"])
        ax.scatter(p["dist_km"][order], p["v"][order], s=24, color=color,
                   label=f"{label}, {p['time']}", edgecolors="white", linewidths=0.6, zorder=2 + i)
    ax.axhline(0.95, color=LIMIT, lw=1, ls=":")
    ax.axhline(1.05, color=LIMIT, lw=1, ls=":")
    ax.annotate("ANSI Range A (0.95-1.05 pu)", (0.5, 1.05), xytext=(0, 4),
                textcoords="offset points", color=TEXT2, fontsize=8.5)
    ax.set_xlabel("Distance from substation (km)")
    ax.set_ylabel("Voltage at customer buses (pu)")
    ax.set_title("Voltage along the feeder at the worst time of day")
    ax.legend(loc="lower left", fontsize=9)
    _save(fig, path)
