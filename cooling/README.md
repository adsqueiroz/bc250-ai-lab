# Cooling subproject — BC-250 "LLM Tower"

Deep-dive on keeping an AMD BC-250 cool under **24/7 LLM inference** (with the 40-CU unlock),
and the case design that does it best. Part of [`bc250-ai-lab`](../README.md).

![Assembled concept](images/3d-hero.png)

> **Evidence levels used below.** *Measured* = numbers published by a named community source
> (linked). *Derived* = arithmetic on measured numbers (method shown). *Design target* = what this
> concept aims for; it has **not** been built or tested yet. Board geometry comes from a community
> CAD mockup and is approximate — measure your board before printing anything.

---

## 0. TL;DR — the recommendation

| Decision | Choice | Why |
|---|---|---|
| Architecture | **Sealed fin tunnel, push-pull, "Z-flow" exit** (no heatsink modification) | The stock heatsink is the bottleneck; sealing it and forcing air through all fins is the best *reversible* fix |
| Intake | 120 mm high-static-pressure fan + printed **120 → 119×26 mm transition duct** | Fin face is only 119×26 mm; an open fan wastes most of its air around it |
| Exhaust | Printed **rear hood** + 120 mm **pull fan out the side panel** | Keeps the rear I/O end free and halves the effective fin-path resistance at the outlet |
| GDDR6 | **120×120×20 mm Al heatsink on the backplate + 120×15 slim fan** | GDDR6 has no sensor, runs hot, and LLM decode hammers memory bandwidth |
| TIM | **PTM7950** on the APU; **1.5 mm** pads heatsink side, **2.0 mm** pads on the back (verify gap) | Phase-change material does not pump out under 24/7 thermal cycling |
| PSU | **FlexATX** (Metalfish BD550M) in an **isolated compartment** | No mains wiring (vs MeanWell LOP), PSU heat never mixes with board air |
| Orientation | **Vertical, connector edge UP** | Community finding that heat-pipe orientation matters on some boards (§2.4) |
| Clock policy | **1500 MHz cap** for 24/7 (raise only if θ data allows) | 40 CU @ 2 GHz throttles even with push-pull P12 Max (§3) |
| Multi-node | **Mirrored towers, hot-aisle / cold-aisle** | Prevents one node's 60 °C exhaust feeding the next node's intake |
| Fast alternative | Print **Minimalist V5 "Reverso"** (opened centre fins, sustains 150 W) or **Kacikor 2×140** (no mod) | Proven designs if you'd rather not prototype (§6) |

**Design target:** effective thermal resistance **θ ≤ 0.35 °C/W** (GPU edge over ambient,
per SMU watt) → ~77 °C edge at 150 W sustained in a 25 °C room. Measured community setups
land at **~0.37–0.53 °C/W** (§3).

---

## 1. Interactive 3D model and drawings

| Asset | What |
|---|---|
| [`viewer/bc250-cooling-3d.html`](viewer/bc250-cooling-3d.html) | **Open in any browser, offline.** Orbit, explode slider, airflow animation, section cut, 3-node lab |
| [`images/drawing-sheet.png`](images/drawing-sheet.png) ([SVG](images/drawing-sheet.svg)) | Dimensioned top / front / side views |
| [`cad/out/*.stl`](cad/out/) | Printable concept parts: `intake_duct`, `fin_roof_sleeve`, `exhaust_hood` |
| [`cad/out/bc250_tower.glb`](cad/out/bc250_tower.glb) | Full assembly (Blender, online glTF viewers, etc.) |
| [`cad/bc250_tower.py`](cad/bc250_tower.py) | Parametric source — edit constants, re-run |

| Exploded | Airflow (x-ray) |
|---|---|
| ![Exploded](images/3d-exploded.png) | ![Airflow](images/3d-airflow.png) |
| **Section cut (mid-plane)** | **Backplate / GDDR6 side** |
| ![Section](images/3d-section.png) | ![Backplate](images/3d-backplate.png) |
| **Intake duct close-up** | **3-node lab (hot/cold aisle)** |
| ![Duct](images/3d-duct.png) | ![Rack](images/3d-rack.png) |

![Drawing sheet](images/drawing-sheet.png)

---

## 2. The hardware, from a cooling point of view

### 2.1 Geometry (measured from the community mockup)

![BC-250 mockup by onemorecap](references/onemorecap-bc250-body-mockup.jpg)
*BC-250 mockup by onemorecap, CC BY-NC-SA 4.0 — see [references/ATTRIBUTION.md](references/ATTRIBUTION.md).*

| Part | Size (mm) | Notes |
|---|---|---|
| PCB | 310 × 121 × 1.6 (+ connector tab) | PCIe 8-pin on a tab on one long edge |
| Fin stack | **252 × 119 × 26** | Fins run **along the length**, open on top; air must travel 252 mm end to end |
| Backplate | 288 × 119 × 4.3 | Covers the **8 GDDR6 packages** on the underside |
| Free PCB past the fins | ~12 mm (front) / ~46 mm (rear, I/O end) | Rear I/O: DP, 2× USB 3, 2× USB 2, RJ45, power/reset |
| Heatsink variants | 8-row and 9-row fins | QR code next to the 8-pin = 9-row variant; the thicker-fin variant may cool slightly better |

Measured with `build123d` from `files/bc-250-body.step` in
[onemorecap/bc-250-sleeve-adapter](https://github.com/onemorecap/bc-250-sleeve-adapter).
Another case author's CAD ([jardon/bc250-case](https://github.com/jardon/bc250-case)) uses a
122.5 × 31.5 mm blade cross-section, consistent with 119 mm fins + PCB + backplate.

### 2.2 Heat sources

| Source | Load during LLM inference | Evidence |
|---|---|---|
| APU (CPU + GPU) | mean ~50 W, prefill peaks ~110–120 W (24 CU, 1500 MHz) | *Measured* — akandr §B11 (SMU `power1_average`, uncalibrated) |
| APU with 40 CU | median ~116 W per active cell, peaks to ~125 W at 1500 MHz | *Measured* — akandr §B9.3, duggasco A/B |
| APU 40 CU @ ~2.1 GHz | 136 W average, 220–230 W peaks, throttles | *Measured* — elektricM cooling page |
| GDDR6 (8 chips, 14 Gbps) | ~15–20 W total | *Estimate* from typical GDDR6 per-chip power; no sensor on this board |
| VRMs | VRM MOSFETs only 57 °C at 136 W — **not** a bottleneck | *Measured* |
| PSU losses | ~10–15 % of DC load | *Estimate* (80 Plus efficiency at this load) |

**Key insight:** LLM decode is memory-bandwidth-bound, so mean power stays modest; the heat
problem is (1) **prefill bursts**, (2) **40-CU sustained compute**, and (3) **GDDR6** working
non-stop with no telemetry.

### 2.3 Thermal limits and sensors

| Sensor (Linux) | Where | Act at |
|---|---|---|
| `amdgpu` `temp1_input` (edge) | GPU | governor throttles at **85 °C**; instability above 90 °C |
| `k10temp` Tctl / `AMD TSI Addr 98h` | CPU / APU | TJmax 100 °C |
| none | **GDDR6** | symptom only: crashes or artifacts after 30–60 min = memory too hot |
| `nct6687` `fan2` / `pwm2` | "Pump Fan" header = the usual main fan header | fan RPM / PWM |

The board shuts itself off when it overheats. If that happens **seconds** after power-on and right
after heatsink work, the heatsink is not seated: a pad is too thick, the paste made no contact, or
the screws are uneven.

### 2.4 Heat-pipe orientation (new, board-dependent)

The stock heatsink uses **heat pipes** under the fins. In October 2026 the author of the
*Minimalist* case revised it ("Reverso") so the board can stand **with the PSU and connector edge
UP**, citing "recent findings about heatpipes orientation", while noting some boards behave the same
either way. This tower defaults to connector-edge-up. If you can, A/B both orientations with
`tools/thermal_calc.py compare` (§9).

---

## 3. Evidence: what real builds achieve

θ is derived as (temperature − 25 °C assumed ambient) ÷ SMU power. It's a rough
normalisation, because the sensors, ambients and workloads differ. Use it for ranking, not as
absolute numbers.

| Build | Load | Result | θ (derived) | Source |
|---|---|---|---|---|
| Stock heatsink, **2× P12 Max push-pull**, 40 CU, ~2.1 GHz, 10 min `llama-bench` | 136 W avg | edge **89.6 °C avg / 107 °C peak**, CPU at TJmax, −10 % throughput | ~0.47 | [elektricM cooling](https://elektricm.github.io/amd-bc250-docs/hardware/cooling/) |
| Same, governor capped **1500 MHz** | ~125 W | ~**83 °C**, sustainable indefinitely | ~0.46 | elektricM / [duggasco](https://github.com/duggasco/bc250-40cu-unlock) |
| Shell case, **1 fan**, Arctic P12 @ 2650 rpm | 124 W PPT | APU (TSI) **77 °C** | ~0.42 | [onemorecap fan test](https://github.com/onemorecap/bc-250-shell-case/tree/main/fan-test) |
| Shell case, **1 fan**, Arctic **S12038-4K** (38 mm thick) | 115 W PPT | APU (TSI) **67 °C** | **~0.37** | onemorecap fan test |
| Shell case, 1 fan, Phanteks T30 @ 2000 rpm | 126 W PPT | APU (TSI) **92 °C** | ~0.53 | onemorecap fan test |
| Sleeve adapter, 1 fan @ 2200 rpm | 150 W PPT | **68–70 °C** | ~0.30* | [onemorecap sleeve README](https://github.com/onemorecap/bc-250-sleeve-adapter) |
| **Minimalist V5** (opened centre fins, side-firing 120×25 + 120×15 backplate fan) | **150 W sustained**, 40 CU @ 2000 MHz, 8 cores @ 3.7–4.0 GHz | holds clocks to the end of Superposition | n/a | [Printables 1581724](https://www.printables.com/model/1581724) |
| ATX case + front fan duct, P12 Pro, OC 2000 MHz @ 950 mV | gaming | ~**80 °C** | n/a | [ZMASLO, Printables 1616167](https://www.printables.com/model/1616167) |
| AIO radiator lying on the heatsink, 3 fans (24/7 LLM) | 50 W mean / 119 W peak | edge 57 °C mean, **73–76 °C peak** | n/a (bursty) | [akandr/bc250](https://github.com/akandr/bc250) |
| 240 mm AIO on a printed mount (heatsink removed) | — | "highest Superposition score for the BC-250" | n/a | [NexGen3D AIO mount](https://www.printables.com/model/1554003) |

\*Probably a short run or a different sensor; treat it as an optimistic outlier.

**What the evidence says:**

1. **Fan pressure beats fan airflow.** In the same case, a thick 38 mm high-pressure fan ran
   **~10 °C cooler** than a P12, and ~25 °C cooler than a low-pressure fan.
2. **Sealing matters.** Every good result forces air *through* the fins: sleeves, shells or ducts.
3. **The heatsink is the ceiling.** VRMs stay cool, and the fins can't shed 200 W+ even with push-pull.
   So for 24/7 work, **cap the clock** rather than chase GHz.
4. **The backplate is the forgotten hot spot.** Strong builds (Kacikor, MrLarva, Minimalist,
   MTSquar3D) all add backplate airflow or a backplate heatsink.

---

## 4. The physics in five numbers

```mermaid
flowchart LR
  APU([APU die<br/>~50–150 W]) -->|PTM7950<br/>θ_jc+TIM| HP[Heat pipes]
  HP --> FINS[Fin stack<br/>252×119×26]
  FINS -->|θ_fins→air depends on<br/>airflow THROUGH fins| AIR1((Tunnel air))
  MEM([GDDR6 ×8<br/>~15–20 W]) -->|2 mm pads| BP[Backplate]
  BP -->|thermal pad| BPH[120×120×20 heatsink]
  BPH --> AIR2((Slim-fan air))
  AIR1 --> OUT1[Side exhaust]
  AIR2 --> OUT2[Rear-bottom slots]
```

1. **Required airflow** through the fins: Q = P / (ρ·cp·ΔT). At 150 W and an air temperature
   rise of 12 K, that's **~22 CFM through the fins** (`tools/thermal_calc.py airflow` prints the full table).
2. **Rated CFM is free-air CFM.** A 252 mm channel of ~60 fins is a high-impedance load. Fans
   with a steep pressure curve (P12 Max: 6.9 mmH₂O; 38 mm industrial fans) keep their airflow there,
   while quiet low-pressure fans collapse.
3. **Push-pull adds pressure, not airflow.** It roughly doubles the available static pressure,
   which is what a long fin channel needs.
4. **Leaks kill.** Any gap around the fin face is a low-resistance bypass, and air takes it. That's
   why the duct has a sleeve that slides over the fin stack and a roof over the open-top fins.
5. **Fan laws.** Airflow ∝ rpm, pressure ∝ rpm², and noise rises ≈ 50·log₁₀(rpm ratio) dB. Going
   from 2000 to 3000 rpm gives +50 % airflow for about +9 dB.

---

## 5. Cooling architectures compared

| | A. **Sealed tunnel, push-pull, Z-flow** (this design) | B. Opened-fin side-firing (Minimalist) | C. 240 mm AIO (NexGen3D mount) | D. AM4 tower cooler conversion | E. Single fan sleeve/shell |
|---|---|---|---|---|---|
| Heatsink modification | **None** | Remove centre fins (**irreversible**) | Heatsink removed | Heatsink removed | None |
| Expected θ | target ≤ 0.35 | best air result reported | best overall reported | very good | 0.37–0.53 |
| 24/7 reliability | 3 fans, no pump | 2 fans | **Pump wear + leak risk** | very good | 1 fan = single point of failure |
| GDDR6 / VRM cooling | Backplate heatsink + slim fan | Backplate fan | Must add VRM/aux cooling (stock heatsink also touched other parts) | Must add | Usually none |
| Noise | Medium (3 fans on one curve) | Medium | Low | Low | High at speed |
| Effort | Print 3 parts + case | Print + fin surgery (debris risk) | Mount + AIO + case | Custom bracket | Easiest |
| Fit for a k8s lab node | **Best balance** | Great if you accept the mod | Good, less ideal unattended | Good, bulky | Fine for 24 CU |

```mermaid
flowchart TD
  Q1{Willing to modify the<br/>stock heatsink?} -->|No| Q2{Need sustained<br/>40 CU above 1500 MHz?}
  Q1 -->|Yes, remove centre fins| B[B: Minimalist V5 Reverso<br/>side-firing, opened fins]
  Q1 -->|Yes, replace it| Q3{Unattended 24/7?}
  Q3 -->|Yes| D[D: AM4 tower cooler<br/>no pump to fail]
  Q3 -->|No, want silence| C[C: 240 mm AIO<br/>+ VRM heatsinks]
  Q2 -->|No — LLM at 1500 MHz cap| A[A: Sealed tunnel Z-flow<br/>THIS DESIGN]
  Q2 -->|Yes| A2[A + 120×38 intake fan<br/>+ better ambient, then measure θ]
```

---

## 6. Case survey: 146 community designs

The community catalogue ([elektricM cases](https://elektricm.github.io/amd-bc250-docs/community/cases/))
lists **146 designs**: 60 FlexATX, 16 MeanWell LOP, 15 full ATX, 8 LRS/UHP, 9 server-PSU, 3 liquid,
and more. **57 are free/public.** Shortlist for an always-on LLM node:

| Design | Cooling | PSU | Why it's on the list | Caveat |
|---|---|---|---|---|
| [Minimalist V5 "Reverso"](https://www.printables.com/model/1581724) — SebastienGau | Side-firing 120×25 on opened centre fins + 120×15 backplate fan; 5 L | FlexATX (Metalfish/FSP) or HP server | **Best documented sustained performance** (150 W, 40 CU @ 2 GHz); connector-up option for the heat pipes | Fin removal; PETG-CF/GF recommended |
| [BC-250 case 2×140 mm](https://www.printables.com/model/1599644) — Kacikor | **Push-pull 2×140 through intact fins**, airflow over the backplate, optional 120×120×20 backplate heatsink | MeanWell LOP-400-12 internal | Closest to this design's philosophy, fully enclosed; author used PTM7950 + UTP putty | **Mains wiring** inside (C14 inlet, soldering) |
| [ATX case + fan duct](https://www.printables.com/model/1616167) — ZMASLO | Duct on the fin face, no damage; side pull fan suggested | Full ATX | Simple, no fin damage, STEP included | Large |
| [Steamboat](https://makerworld.com/en/models/2431616) — yannichaboyer | Push-pull 2×120, stock or opened fins | LOP-300-12 | Push-pull without modification | Mains wiring |
| [NexGen3D Pro](https://www.printables.com/model/1614131) + [AIO mount](https://www.printables.com/model/1554003) | 240 mm AIO | FlexATX / LOP | Quietest, highest scores | Pump, VRM cooling, ABS mount (not PETG) |
| [MK-Ultra Duo](https://makerworld.com/en/models/2916696) — morph91 | Dual fan | **Metalfish** FlexATX | Matches the PSU in this project's BOM | Less thermal data |
| [Shell case](https://github.com/onemorecap/bc-250-shell-case) / [sleeve](https://github.com/onemorecap/bc-250-sleeve-adapter) — onemorecap | One 120 mm fan in a sleeve | LOP-300-12 / external | Minimal, good fan-test data | Single fan |
| [Metalfish ITX open frame](https://elektricm.github.io/amd-bc250-docs/community/cases/) | Open 2020-extrusion frame, vertical | FlexATX | Off-the-shelf; can host **two boards** | Must add your own ducts |

**Why design a new one?** None of the shortlisted cases combines all four of the following, and
this lab needs all four:
- no heatsink modification
- no mains wiring
- rear I/O kept free with a sealed outlet
- a mirrored layout so several nodes can sit side by side

---

## 7. The design: BC-250 LLM Tower

### 7.1 Airflow paths

| # | Path | Parts | Purpose |
|---|---|---|---|
| 1 | Front intake → **transition duct** → **sealed fin tunnel** → **rear hood** → **pull fan out the fin-side panel** | intake fan, `intake_duct`, `fin_roof_sleeve`, `exhaust_hood`, exhaust fan | APU (CPU + GPU) |
| 2 | Side **slim fan** → **backplate heatsink** → rear-bottom slots | 120×15 fan, 120×120×20 Al heatsink, thermal pad | GDDR6 |
| 3 | Top vent → **PSU** → rear | FlexATX PSU, divider | PSU kept out of the board air |

**"Z-flow":** air enters along the blade axis and leaves sideways through the last ~90 mm of fins.
This keeps the I/O end of the board accessible and gives the outlet a large, low-resistance
exit window.

### 7.2 Key dimensions (from [`cad/out/model.json`](cad/out/model.json))

| Item | Value |
|---|---|
| Case envelope | **384 × 258 × 113 mm (~11.2 L)** |
| Fin face / length | 119 × 26 mm / 252 mm (~60 fins, approx.) |
| Roofed (sealed) fin length | 161 mm |
| Exhaust window over the fins | 89 mm |
| Intake duct | 63 × 124 × 120 mm, 77.5 cm³ (wall 2 mm, 34 mm transition, sleeve overlaps the fins by 14 mm) |
| Roof sleeve | 161 × 124 × 25.6 mm, 55.2 cm³ |
| Exhaust hood | 122 × 124 × 32.6 mm, 56.0 cm³ |

Change any constant at the top of `cad/bc250_tower.py`, then regenerate the model (§10). Set
`INTAKE_FAN_T = 38` for a 120×38 fan.

### 7.3 Bill of materials (cooling)

| Part | Pick | Qty | Notes |
|---|---|---|---|
| Intake fan | **Arctic P12 Max** (120×25) — or a 120×38 high-pressure fan such as **Arctic S12038-4K** | 1 | The 38 mm fan showed ~10 °C better in a single-fan test (§3); louder |
| Exhaust fan | Arctic P12 Max | 1 | Pull |
| Backplate fan | Arctic P12 Slim PWM / Thermalright TL-C12015 (120×15) | 1 | Minimum 40 % duty, always on |
| Backplate heatsink | 120×120×20 mm aluminium | 1 | Thermal adhesive pad 0.5–1 mm, non-conductive |
| APU TIM | **PTM7950** pad (or Duronaut / MX-6 paste) | 1 | Heat the board once to let PTM7950 phase-change |
| Heatsink-side pads | **1.5 mm** (match what you remove) | set | Too thick = no die contact = shutdown |
| GDDR6 pads | **2.0 mm** (measure the gap) | set | Non-conductive |
| Putty (optional) | UTP-8 / similar | — | Where the original had putty |
| Fan hub | SATA-powered PWM hub (e.g. Arctic Case Fan Hub) | 1 | PWM input from the `CPU_FAN1`/"Pump Fan" header |
| Dust filters | 120 mm magnetic mesh | 2 | Intake + backplate fan; clean monthly |
| Sealing | 3 mm closed-cell foam tape | 1 m | Fin face, sleeve joints, roof edges |
| Filament | **PETG-CF/GF or ASA** | ~600 g | **No PLA** near the exhaust (≥60 °C air) |

### 7.4 Print settings (concept parts)

0.4 mm nozzle, 0.2 mm layers, **4 walls**, 25 % gyroid infill, PETG-CF/ASA. Print the intake duct
flange-down with supports only under the sleeve roof. Print the roof sleeve upside-down (roof on the
bed), and the hood plate-down. Use M3 heat-set inserts for the fan screws and 105 mm hole spacing.

### 7.5 Assembly

1. **Before anything:** photograph and measure every original pad and the putty locations.
2. Remove the heatsink (4 screws). Clean with IPA. Straighten bent fins; do **not** cut them.
3. Apply PTM7950 to the APU. Replace pads with the **same thickness** (≈1.5 mm on the heatsink side).
4. Refit the heatsink, tightening in an **X pattern** with even torque. Do a paste-imprint check if using paste.
5. Underside: put 2.0 mm pads on the GDDR6, refit the backplate, then add the thermal adhesive pad and the 120×120×20 heatsink.
6. Slide the **intake duct** sleeve over the front of the fin stack, then fit the **roof sleeve**,
   then the **exhaust hood**. Seal the joints with foam tape. There should be **no light gaps**
   around the fin face.
7. Mount the fans (intake pushes in, exhaust pulls out, slim fan blows onto the backplate heatsink).
   Wire all three to the PWM hub, and the hub to the "Pump Fan" header (`pwm2`).
8. Install the board **vertical, connector edge up**. Fit the PSU in the top compartment and
   route the 8-pin through the divider notch.
9. Run the first-boot checks in §9 before closing the case.

---

## 8. Fan control for an inference node

All fans share one PWM channel through the hub, driven by
[`scripts/bc250-fancurve`](../scripts/bc250-fancurve). The daemon has a watchdog that hands the
fans back to firmware control if it dies. Suggested curve for this build in
`/etc/bc250-fancurve.conf`:

```sh
PWM_CHANNELS="2"                                   # "Pump Fan" header on most boards — confirm with --identify
CURVE="40:40 55:50 65:65 72:80 78:95 82:100"       # LLM prefill bursts are short: ramp early
MIN_PWM_PERCENT=40                                 # keeps the GDDR6 fan moving (no sensor there)
HYSTERESIS_C=4
```

Why a high floor: GDDR6 heat tracks **memory traffic**, not APU temperature, and decode is
memory-bound. An idle-looking APU can still have hot memory.

---

## 9. Validation protocol

| Step | Test | Pass criteria |
|---|---|---|
| 1 | Power on with the case open, watch `sensors` for 2 min | No auto-shutoff; edge rises smoothly |
| 2 | Idle 10 min, case closed | Edge ≤ 50 °C (fans at the 40 % floor) |
| 3 | `scripts/bench.sh --label cool-A` (pp512 + tg128) | No throttle; log saved |
| 4 | 30 min sustained: `scripts/bench.sh --soak 30m --label soak-A` | Edge ≤ 85 °C, mean sclk = cap |
| 5 | GDDR6 stress: `memtest_vulkan` 20 min | 0 errors |
| 6 | **θ:** `python3 tools/thermal_calc.py analyze bench/results/<soak>/telemetry.csv --ambient <room °C>` | **θ ≤ 0.35 °C/W** (design target) |
| 7 | A/B any change (fan, orientation, pads): `thermal_calc.py compare runA.csv runB.csv` | Keep the lower θ |
| 8 | 24 h LLM soak (main project, phase P8) | No crash, no edge excursions ≥ 85 °C |

Only then raise the governor `max` from 1500 to 1850 MHz and repeat steps 4–6.

---

## 10. Regenerating the model and images

```bash
cd cooling
# 1) CAD -> GLB + STLs + model.json (uv fetches deps into its cache; nothing installed globally)
uv run --with trimesh --with manifold3d --with numpy --with scipy python cad/bc250_tower.py
# 2) drawing sheet
cd cad && uv run --with trimesh --with manifold3d --with numpy --with scipy --with matplotlib python drawings.py && cd ..
# 3) offline 3D viewer (single HTML) + PNG renders
cd viewer && npm install && node build.mjs
CHROME="/path/to/chrome" node render.mjs       # writes ../images/3d-*.png
```

---

## 11. Multi-node lab (3 boards)

![3-node lab](images/3d-rack.png)

- **Mirror every other tower.** Intake sides then face each other (**cold aisle**), and exhaust
  sides face each other (**hot aisle**).
- Keep **≥ 70 mm** between towers. Leave the hot aisle open at the top and rear so the exhaust can
  rise and escape. Never point an exhaust at another node's intake.
- At ~120 W per node, three nodes put **~400 W** of heat into the room. A small room warms up by
  several °C, and every 1 °C of ambient adds 1 °C at the chip. Ventilate the room.

---

## 12. Maintenance and risks

| Item | Interval / risk | Mitigation |
|---|---|---|
| Dust filters | monthly (24/7) | Magnetic filters on both intakes |
| PTM7950 | no pump-out; years | Re-check θ every 6 months; repaste if θ rises > 10 % |
| Fans (24/7) | bearings wear | Fluid-dynamic-bearing fans; RPM alarm via node-exporter |
| PLA parts | soften at ~55–60 °C | PETG-CF/GF or ASA only |
| Pad thickness | too thick → no die contact → shutdown | Match the original pads; imprint check |
| Fin damage / debris | shorts | Don't cut fins; inspect for aluminium fragments |
| MeanWell LOP builds | mains wiring hazard | This design uses FlexATX: no mains work |
| AIO | pump failure, leaks | Prefer air or a tower cooler for unattended nodes |
| Concept fit | the mockup is approximate | **Measure your board**; print the duct in PLA first as a fit test only |

---

## 13. Sources

- elektricM community docs — cooling, cases catalogue (146 designs), stability:
  <https://elektricm.github.io/amd-bc250-docs/> · cases data `docs/community/cases-data.json`
- onemorecap — sleeve adapter (CAD mockup, CC BY-NC-SA 4.0) and shell case (fan tests):
  <https://github.com/onemorecap/bc-250-sleeve-adapter> · <https://github.com/onemorecap/bc-250-shell-case>
- akandr — 24/7 LLM telemetry on a BC-250: <https://github.com/akandr/bc250>
- duggasco — 40-CU unlock A/B with power/temperature: <https://github.com/duggasco/bc250-40cu-unlock>
- SebastienGau — Minimalist V5 "Reverso" (heat-pipe orientation note, 150 W sustained):
  <https://www.printables.com/model/1581724>
- Kacikor — enclosed 2×140 mm push-pull + backplate heatsink: <https://www.printables.com/model/1599644>
- ZMASLO — ATX case + fan duct: <https://www.printables.com/model/1616167>
- NexGen3D — Pro liquid-cooled case + AIO mount: <https://www.printables.com/model/1614131> ·
  <https://www.printables.com/model/1554003> · <https://github.com/NexGen-3D-Printing/SteamMachine>
- jardon — OpenSCAD case with blower ducts: <https://github.com/jardon/bc250-case>
- NoCrash — essentials list (PSU, fans, paste, 2 mm pads): <https://www.patreon.com/nocrash/posts/bc250-essentials-170549005>
- elektricM issue #34 — pad thickness (1.5 mm front / 2.0 mm back):
  <https://github.com/elektricM/amd-bc250-docs/issues/34>
