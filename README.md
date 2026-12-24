# EV and rooftop solar hosting capacity on the IEEE 34-bus feeder

![study](https://github.com/WadiHasan/ieee34-ev-pv-study/actions/workflows/ci.yml/badge.svg)

How many electric vehicles and how much rooftop solar can a long rural 24.9 kV feeder take before customer voltages or equipment ratings are violated, and which fixes raise that limit the most? This study answers that with 24-hour time-series power flow in **OpenDSS**, driven from **Python**.

## Results at a glance

| | Result |
|---|---|
| Model check | Bus 890 voltages within **0.15 %** of the published IEEE test feeder results |
| Existing problem found | As built, bus 890 drops to **0.918 pu** at peak and its 500 kVA transformer runs at **104 %**. A 750 kVA unit with a +2.5 % tap fixes both (0.954 pu, 72 %) |
| EV hosting, uncontrolled charging | **50 EVs** (6 % of customers) |
| EV hosting, managed overnight charging | **750 EVs** (85 % of customers): **15×** more, with no new equipment |
| EV hosting, new 4.16 kV regulator | 200 EVs: managed charging beats the hardware fix by **3.75×** |
| Solar hosting, unity power factor | **300 kW** (17 % of feeder peak) |
| Solar hosting, substation at 1.03 pu | **700 kW**: **2.3×** higher; volt-var alone adds nothing on this feeder |
| Cases | 9 hosting-capacity searches and 17 scenarios, 96 steps each; 11 automated tests; CI on every push |

## Key findings

**1. The feeder already fails before any growth.** The 24.9/4.16 kV transformer XFM1 serves a 450 kW spot load through 3 km of 4.16 kV line. At the 6 pm peak the far end (bus 890) sits at 0.918 pu, below the ANSI C84.1 Range A limit of 0.95, and the transformer is overloaded. Upgrading to 750 kVA and raising its no-load tap 2.5 % is the cheapest fix that passes; a +5 % tap overshoots to 1.06 pu on light-load nights. Every later study uses this fixed baseline.

**2. How EVs charge matters far more than how many there are.** Every EV in the study draws the same 9 kWh a day from a 7.2 kW Level 2 charger. Only the timing changes:

| 300 EVs (34 % of customers) | Feeder peak | Lowest voltage | XFM1 loading | Regulator tap changes |
|---|---|---|---|---|
| No EVs | 2,057 kW | 0.954 pu | 72 % | 113 |
| Uncontrolled (plug in on arrival) | 2,955 kW (+44 %) | 0.873 pu | 96 % | 161 |
| TOU timer (all start at 11 pm) | 4,076 kW (+98 %) | **0.741 pu** | 119 % | 245 |
| Managed (staggered 11 pm-7 am) | **2,057 kW (+0 %)** | 0.954 pu | 72 % | 91 |

A price signal alone backfires: if every car's timer starts at 11 pm, when Ontario's [Ultra-Low Overnight](https://www.oeb.ca/node/118) price begins, the feeder sees a new peak almost twice the old one. Staggering start times through the night serves the same energy with no increase in peak at all, and even reduces regulator wear.

**3. On solar days the substation setpoint is the bottleneck, not the inverters.** The substation holds 1.05 pu, the top of the ANSI range, so any reverse power flow pushes nearby bus 808 over the limit. IEEE 1547 volt-var barely helps: inverters downstream of the regulators sit at 1.02-1.04 pu, inside or near the curve's dead band, so they absorb little. Lowering the substation setpoint to 1.03 pu raises solar hosting from 300 to 700 kW and still passes the winter peak (lowest voltage 0.952 pu). Beyond 700 kW the limit moves to bus 890, the same weak spot the EVs found.

## Charts

![EV hosting capacity](figures/ev_hosting_capacity.png)
![Feeder demand with 300 EVs](figures/ev_feeder_demand.png)
![Lowest customer voltage with 300 EVs](figures/ev_min_voltage.png)
![Feeder map](figures/feeder_map_ev300.png)
![Solar hosting capacity](figures/pv_hosting_capacity.png)
![Highest voltage with 1,000 kW of solar](figures/pv_max_voltage.png)
![Voltage profile](figures/voltage_profile.png)
![Charging profiles](figures/ev_charging_profiles.png)

## Method

- **Feeder:** IEEE 34-node test feeder (an actual 24.9 kV feeder in Arizona), from the OpenDSS reference model. It has two in-line step-voltage regulators with line-drop compensation, two fixed capacitor banks and a 4.16 kV branch.
- **Simulation:** quasi-static time series, 96 steps of 15 minutes, regulators free to move between steps.
- **Limits:** ANSI C84.1 Range A, 0.95-1.05 pu, checked at every bus that serves customers; conductor ampacity (ACSR ratings added, since the test case ships without them); transformer nameplate kVA.
- **Hosting capacity:** largest EV count or solar size with zero violations over the whole day, found by a coarse scan and then a fine one (10 EVs, 50 kW).
- **Loads:** IEEE loads treated as the 6 pm peak of an Ontario-style winter weekday shape. Solar studies use a sunny June day at 60 % of that load, the worst case for over-voltage.
- **EVs:** Monte Carlo of 20,000 charging sessions (seeded): arrival times about 6 pm ± 1.5 h, energy 9 ± 3 kWh, 7.2 kW chargers. EVs and solar are spread over the existing loads in proportion to their size.
- **Customers:** about 880, assuming 2 kW of diversified peak per customer, to express EV counts as a share.

## Run it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest            # 11 checks, about 2 s
python run_study.py   # all scenarios, CSVs in results/, charts in figures/
```

## Layout

```
feeder/          IEEE 34-bus OpenDSS model (BSD licence, EPRI / DSS-Extensions)
study/profiles.py  load, EV and solar profiles (plain numpy)
study/feeder.py    builds each case in OpenDSS, runs 24 h, returns metrics
study/plots.py     charts
run_study.py       every scenario, hosting-capacity search, outputs
tests/             model check against IEEE results, energy balance, behaviour checks
results/           scenarios.csv, hosting_capacity.csv, summary.json
```

## Limitations

- One representative day per season, not 8,760 hours; a utility study would also use measured load data.
- Customer secondaries (service transformers and drops) are not modelled, so voltages are at the primary.
- EV and solar locations follow existing load, not a probabilistic placement study.
- Regulator settings are kept as published, apart from the new 4.16 kV regulator in one case. Retuning their line-drop compensation could shift results.
