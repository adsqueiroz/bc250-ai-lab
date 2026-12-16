#!/usr/bin/env python3
"""
thermal_calc.py — first-order thermal math for the BC-250 cooling project (stdlib only).

  python3 tools/thermal_calc.py airflow                  # CFM needed per heat load / air temperature rise
  python3 tools/thermal_calc.py airflow --watts 150 --dt 12
  python3 tools/thermal_calc.py fanlaw --rpm 2000 --to 2600 --cfm 40
  python3 tools/thermal_calc.py analyze bench/results/<run>/telemetry.csv --ambient 24
  python3 tools/thermal_calc.py compare runA/telemetry.csv runB/telemetry.csv --ambient 24

'analyze' turns a bench.sh telemetry log into an EFFECTIVE THERMAL RESISTANCE
    theta = (T_edge_steady - T_ambient) / P_steady    [°C/W]
which is the number to compare cooling builds: it is independent of the workload's wattage,
so a test at 100 W and one at 150 W can be compared. Lower is better.
Power comes from the uncalibrated SMU sensor (amdgpu power1_average): compare like with like.
"""
import argparse
import csv
import math
import statistics as st

RHO, CP = 1.18, 1006.0          # air at ~25 °C: kg/m^3, J/(kg*K)
M3S_PER_CFM = 0.000471947


def cfm_needed(watts, dt):
    return watts / (RHO * CP * dt) / M3S_PER_CFM


def cmd_airflow(a):
    loads = [a.watts] if a.watts else [60, 100, 125, 150, 180, 230]
    dts = [a.dt] if a.dt else [5, 8, 10, 12, 15, 20]
    print("Airflow (CFM) that must pass THROUGH the heat source for a given air temperature rise")
    print("P [W]  " + "".join(f"ΔT={d:>3}K  " for d in dts))
    for w in loads:
        print(f"{w:>5}  " + "".join(f"{cfm_needed(w, d):>8.1f}  " for d in dts))
    print("\nNotes:\n"
          " - This is air actually crossing the fins. Leaks around a duct bypass the fins and do not count.\n"
          " - Fan datasheet CFM is at ZERO back-pressure; a 252 mm fin channel cuts it to a fraction.\n"
          "   That is why static pressure (mmH2O), push-pull and a sealed duct matter more than rated CFM.\n"
          " - Exhaust temperature ≈ inlet + ΔT. Keep the exhaust away from the other node's intake.")


def cmd_fanlaw(a):
    r = a.to / a.rpm
    print(f"Fan affinity laws, {a.rpm} → {a.to} rpm (×{r:.2f}):")
    if a.cfm:
        print(f"  airflow      {a.cfm:.1f} → {a.cfm * r:.1f} CFM   (∝ rpm)")
    print(f"  pressure     ×{r ** 2:.2f}                (∝ rpm²)")
    print(f"  fan power    ×{r ** 3:.2f}                (∝ rpm³)")
    print(f"  noise        {50 * math.log10(r):+.1f} dB(A) approx (≈ 50·log10 ratio)")


def load(path):
    rows = []
    with open(path) as f:
        for r in csv.DictReader(f):
            try:
                rows.append(dict(t=float(r["ts"]), edge=float(r["gpu_edge_c"] or 0), cpu=float(r["cpu_tctl_c"] or 0),
                                 p=float(r["power_w"] or 0), sclk=float(r["gpu_sclk_mhz"] or 0),
                                 rpm=float(r["fan_rpm"] or 0)))
            except (KeyError, ValueError):
                continue
    return rows


def analyze(path, ambient, pmin):
    rows = load(path)
    if not rows:
        raise SystemExit(f"no rows in {path}")
    loaded = [r for r in rows if r["p"] >= pmin]
    if len(loaded) < 10:
        raise SystemExit(f"{path}: fewer than 10 samples above {pmin} W — run a longer/heavier test")
    # steady state = last 40 % of the loaded samples
    tail = loaded[int(len(loaded) * 0.6):]
    p = st.mean(r["p"] for r in tail)
    e = st.mean(r["edge"] for r in tail)
    c = st.mean(r["cpu"] for r in tail)
    peak = max(r["edge"] for r in rows)
    theta = (e - ambient) / p if p > 0 else float("nan")
    # thermal time constant: time from first loaded sample to 63 % of the rise
    t0, e0 = loaded[0]["t"], loaded[0]["edge"]
    target = e0 + 0.63 * (e - e0)
    tau = next((r["t"] - t0 for r in loaded if r["edge"] >= target), float("nan"))
    throttle = sum(1 for r in tail if r["edge"] >= 85) / len(tail) * 100
    return dict(file=path, samples=len(rows), loaded=len(loaded), p_w=p, edge_c=e, cpu_c=c, peak_c=peak,
                theta=theta, tau_s=tau, sclk=st.mean(r["sclk"] for r in tail),
                rpm=st.mean(r["rpm"] for r in tail), pct_over_85=throttle,
                headroom_w=(85 - ambient) / theta - p if theta > 0 else float("nan"))


def show(r, ambient):
    print(f"\n{r['file']}")
    print(f"  samples {r['samples']} (loaded {r['loaded']}), ambient {ambient} °C")
    print(f"  steady power   {r['p_w']:.1f} W     GPU edge {r['edge_c']:.1f} °C (peak {r['peak_c']:.0f})   CPU {r['cpu_c']:.1f} °C")
    print(f"  mean sclk      {r['sclk']:.0f} MHz   fan {r['rpm']:.0f} rpm")
    print(f"  θ edge-ambient {r['theta']:.3f} °C/W   τ ≈ {r['tau_s']:.0f} s   time ≥85 °C: {r['pct_over_85']:.0f} %")
    print(f"  extra power before 85 °C edge at this ambient: {r['headroom_w']:+.0f} W")


def cmd_analyze(a):
    show(analyze(a.csv, a.ambient, a.pmin), a.ambient)


def cmd_compare(a):
    res = [analyze(p, a.ambient, a.pmin) for p in a.csv]
    for r in res:
        show(r, a.ambient)
    best = min(res, key=lambda r: r["theta"])
    print(f"\nbest θ: {best['file']} ({best['theta']:.3f} °C/W)")
    for r in res:
        if r is not best:
            print(f"  {r['file']}: {100 * (r['theta'] / best['theta'] - 1):+.0f} % worse θ")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("airflow"); p.add_argument("--watts", type=float); p.add_argument("--dt", type=float)
    p.set_defaults(f=cmd_airflow)
    p = sp.add_parser("fanlaw"); p.add_argument("--rpm", type=float, required=True); p.add_argument("--to", type=float, required=True)
    p.add_argument("--cfm", type=float); p.set_defaults(f=cmd_fanlaw)
    for name, fn, nargs in (("analyze", cmd_analyze, None), ("compare", cmd_compare, "+")):
        p = sp.add_parser(name)
        p.add_argument("csv", nargs=nargs) if nargs else p.add_argument("csv")
        p.add_argument("--ambient", type=float, default=24.0, help="room/intake temperature °C")
        p.add_argument("--pmin", type=float, default=60.0, help="samples below this W are idle (ignored)")
        p.set_defaults(f=fn)
    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
