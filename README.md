# BC-250 AI Lab — performance build for local LLMs + Kubernetes

A complete, opinionated build plan that turns one (or more) **AMD BC-250**
mining blades into a fast, cool, stable **local-LLM inference node running k3s**.

Every choice below optimizes for, in order: **sustained tokens/second →
thermal headroom → stability → simplicity**.

> Status of facts: specs and numbers come from the community sources linked in
> [docs/references.md](docs/references.md) (Nov 2026). Items marked
> *(verify)* are untested on your board — the validation steps in
> [§9](#9-validation-plan) exist to catch them.

---

## 1. The build at a glance

| Layer | Choice | Why it wins |
|---|---|---|
| **Cooling** | **[BC-250 LLM Tower](cooling/README.md)**: sealed fin tunnel, push-pull "Z-flow" (front intake → side exhaust), 120×120×20 backplate heatsink + slim fan, **PTM7950**, 1.5/2.0 mm pads, vertical connector-up | Heatsink is the limiter; sealed push-pull + backplate air is the best non-destructive setup |
| **Fan control** | All fans on a SATA-powered PWM hub fed by `CPU_FAN1`, driven by a **temperature-curve daemon** using the `nct6687` watchdog | Fans follow GPU/CPU load; firmware takes over if the daemon dies |
| **Power** | **500 W FlexATX/ATX** with PCIe 6+2, `PS_ON` switch adapter, `AUTO_PWRON1 = 1-2` | Headroom for 40 CU peaks (220–230 W) and FurMark-class spikes (>320 W) |
| **OS** | **Fedora 43 Server, headless**, kernel pinned with `versionlock` | Most-tested distro on this board; Mesa 25.3+; all tooling packaged |
| **GPU clocks** | `cyan-skillfish-governor-smu`, **capped at 1500 MHz** | Decode is bandwidth-bound; 1500 MHz keeps 40 CU at ~83 °C indefinitely |
| **Unlocks** | **40-CU unlock** (after health test); 8-core optional | Median **+32 % generation, +50 % prefill** |
| **Memory** | 512 MB carve-out + `ttm.pages_limit=4194304` (16 GiB GTT) | Lets ~13 GiB models + KV run; required for >8B models |
| **Inference** | **llama.cpp `llama-server` (Vulkan)**, flash-attention, KV `q8_0` | 2.4× faster than Ollama on MoE models |
| **Primary model** | **Qwen3.5-35B-A3B `UD-IQ2_M`** (10.6 GiB) | ~60 tok/s at 24 CU, ~79 tok/s at 40 CU |
| **Orchestration** | **k3s** single node (scales to N blades), `generic-device-plugin` exposing `/dev/dri/renderD128` | Lightweight; no ROCm dependency |
| **UI / API** | OpenAI-compatible API from `llama-server`; **Open WebUI** (prefers off-board) | Keeps the 16 GB pool for the model |
| **Observability** | `llama-server --metrics`, node-exporter hwmon (temps/fans), health script | Thermals are the KPI on this board |

### Expected performance (one board, Vulkan, 4K context)

| Model | 24 CU stock | 40 CU unlocked |
|---|---|---|
| Qwen3.5-35B-A3B IQ2_M (MoE) | ~59.5 tok/s gen | **~78.7 tok/s gen** |
| gpt-oss-20b MXFP4 | ~66 tok/s | **~87.5 tok/s** |
| Qwen3.5-9B Q4_K_M | ~23 tok/s | **~31 tok/s** |
| Prefill (pp512, llama-bench) | ~230 tok/s | **~372 tok/s** |

---

## 2. System architecture

```mermaid
flowchart LR
  subgraph Clients["Clients (LAN)"]
    U[Browser]:::ext
    API[Apps / agents<br/>OpenAI SDK]:::ext
  end

  subgraph Node["BC-250 node · Fedora 43 Server · k3s"]
    direction TB
    subgraph K8s["k3s cluster"]
      OW[Open WebUI<br/>ns: ai]:::fe
      SVC[(Service<br/>llama-server:8080)]:::bus
      LS[llama-server<br/>Vulkan · FA · KV q8_0]:::be
      DP[generic-device-plugin<br/>squat.ai/gpu]:::sec
      NE[node-exporter<br/>hwmon temps/fans]:::be
    end
    subgraph Host["Host services (systemd)"]
      GOV[cyan-skillfish-governor-smu<br/>1000-1500 MHz]:::sec
      FAN[bc250-fancurve<br/>nct6687 + watchdog]:::sec
    end
    subgraph HW["Hardware"]
      GPU[gfx1013 GPU<br/>40 CU]:::hw
      MEM[(16 GB GDDR6<br/>UMA · GTT 16 GiB)]:::hw
      NVME[(NVMe<br/>models + images)]:::hw
      FANS[Fans x3<br/>PWM hub]:::hw
    end
  end

  U -->|HTTP :8080| OW
  API -->|/v1/chat/completions| SVC
  OW -->|OpenAI API| SVC
  SVC --> LS
  DP -. mounts /dev/dri/renderD128 .-> LS
  LS -->|Vulkan RADV| GPU
  LS -->|weights + KV| MEM
  LS -->|load GGUF| NVME
  GOV -->|SMU clock/voltage| GPU
  FAN -->|PWM| FANS
  NE -->|reads| FAN

  classDef ext fill:#334155,color:#fff,stroke:#94a3b8
  classDef fe fill:#0e7490,color:#fff,stroke:#22d3ee
  classDef be fill:#047857,color:#fff,stroke:#34d399
  classDef bus fill:#7c3aed,color:#fff,stroke:#c4b5fd
  classDef sec fill:#be123c,color:#fff,stroke:#fda4af
  classDef hw fill:#92400e,color:#fff,stroke:#fbbf24
```

Interactive version: [`diagrams/system-architecture.html`](diagrams/system-architecture.html).

### Request path

```mermaid
sequenceDiagram
  autonumber
  participant C as Client (Open WebUI / SDK)
  participant S as k3s Service
  participant L as llama-server (pod)
  participant G as GPU gfx1013 (Vulkan)
  participant M as GDDR6 UMA pool
  C->>S: POST /v1/chat/completions (stream=true)
  S->>L: route to the single replica
  L->>G: prefill prompt (compute-bound, ~230-370 tok/s)
  G->>M: read weights + write KV cache
  loop each output token (bandwidth-bound)
    L->>G: decode step
    G->>M: stream active expert weights (~3B params)
    L-->>C: SSE token chunk
  end
  L-->>C: [DONE] + timings
```

---

## 3. Cooling design (the most important section)

> **Full subproject:** [`cooling/`](cooling/README.md) — deep research (community measurements,
> 146-case survey, physics), the **BC-250 LLM Tower** case concept with an interactive offline 3D
> viewer ([`cooling/viewer/bc250-cooling-3d.html`](cooling/viewer/bc250-cooling-3d.html)),
> dimensioned drawings, printable STLs and a θ (°C/W) analysis tool. It refines the summary below:
> the backplate gets a **120×120×20 heatsink + 120×15 slim fan**, and the exhaust leaves through a
> **rear hood + side pull fan** so the I/O end stays free.

![BC-250 LLM Tower](cooling/images/3d-hero.png)

### 3.1 Why cooling decides your tok/s

Measured on a BC-250 with stock heatsink + 2× P12 Max push-pull, 10-minute
sustained `llama-bench` at **40 CU / 2 GHz**: GPU edge **107 °C peak**, CPU at
TJmax, throughput falling ~10 % as it throttles. VRMs were only 57 °C — **the
heatsink is the bottleneck, not the fans or power delivery.**

At **1500 MHz** the same 40-CU board holds **~83 °C indefinitely** while
keeping ~1.5× compute scaling. Hence this project's rule:

> **Cool as well as possible, then cap the clock at 1500 MHz for 24/7 inference.**
> Raise the cap only if your logged temps (§9) stay below 85 °C.

### 3.2 Physical layout — side view

```
                         AIRFLOW  ───────────────────────────────►

        ┌──────────── 3D-printed sealed tunnel duct (PETG) ────────────┐
        │                                                              │
  ╔═════╧═════╗   ┌──────────────────────────────────────────┐   ╔═════╧═════╗
  ║ P12 Max   ║   │  STOCK FIN STACK  (fins run front→back)  │   ║ P12 Max   ║
  ║ INTAKE    ║══►│  ||||||||||||||||||||||||||||||||||||||  │══►║ EXHAUST   ║
  ║ (push)    ║   │  ||||||||  [APU + PTM7950]  ||||||||||||  │   ║ (pull)    ║
  ╚═══════════╝   └──────────────────────────────────────────┘   ╚═══════════╝
  ═══════════════════════════ PCB (BC-250) ═══════════════════════════════════
                  [GDDR6 x8]──2 mm pads──[ backplate / Al plate ]
                              ▲   ▲   ▲
                         ╔════╧═══╧═══╧════╗
                         ║ 80 mm fan       ║  blows UP onto the backplate
                         ║ (backplate)     ║  (always-on floor ≥ 50 %)
                         ╚═════════════════╝
        ─────────── standoffs ≥ 25 mm so the 80 mm fan can breathe ───────────
```

### 3.3 Top view and fan wiring

```
   FRONT (cool air in)                                         REAR (hot air out)
   ┌─────────────────────────────────────────────────────────────────────────┐
   │ [P12 Max #1] ─duct─ [ HEATSINK ███████████████ ] ─duct─ [P12 Max #2]   │
   │                                                                         │
   │  J1000 PCIe 8-pin ◄── PSU                CPU_FAN1 (4-pin PWM)           │
   │  AUTO_PWRON1 = 1-2                         │ PWM signal + tach          │
   │  M.2 NVMe (PCIe 2.0 x2)                    ▼                            │
   └────────────────────────────────────────┐  ┌──────────────────────┐      │
                                            └─►│ PWM fan hub          │◄─ SATA power (PSU)
                                               │ (e.g. Arctic Case    │
                                               │  Fan Hub)            │
                                               └──┬───────┬───────┬───┘
                                                  ▼       ▼       ▼
                                             P12 #1   P12 #2   80 mm backplate
```

- **One PWM channel controls all fans** → the fan-curve daemon writes one
  value. Fans draw power from the PSU via the hub, not from the board header.
- Only fan #1 (hub's primary port) reports RPM — that's fine.

### 3.4 Cooling bill of materials

| Part | Pick | Notes |
|---|---|---|
| Main fans | **2× Arctic P12 Max** (or P12 Pro) | 6.9 mmH₂O static pressure — best value for dense fins |
| Backplate fan | 80 mm PWM fan (e.g. Arctic P8 Max) | Blows onto GDDR6 side |
| APU interface | **PTM7950** phase-change pad (best for 24/7, no pump-out) — or Duronaut / MX-6 | Boards ran years on factory paste: always replace |
| GDDR6 pads | **2 mm** (Thermal Grizzly Minus Pad 8 / Gelid GP-Extreme) — measure your gap first | Non-conductive only |
| Duct | Printables / GitHub BC-250 shroud (PETG, 0.2 mm, 25 % infill) | Seal gaps with foam tape; leaks kill static pressure |
| Fan hub | SATA-powered PWM hub | Board headers lack power for 3 fans + J4003 has no power |
| Optional | Al plate on backplate side | Extra mass/area for GDDR6 |

### 3.5 Assembly checklist

1. Remove the 4 heatsink screws; clean APU with IPA.
2. **Straighten bent fins** (worth 5–10 °C on beaten boards). Do **not** cut fins.
3. Apply PTM7950 (or a pea of paste). Replace any heatsink pads with **the same
   thickness** — thicker pads lift the heatsink off the die → overheat shutdown.
4. Tighten in an **X pattern**, even pressure.
5. Underside: new 2 mm pads on GDDR6, re-seat plate/backplate.
6. Fit the duct; seal edges; mount intake + exhaust fans pointing the same direction.
7. Mount the 80 mm fan below on standoffs, blowing up.
8. Wire all fans into the hub, hub PWM lead → `CPU_FAN1`, hub SATA → PSU.
9. BIOS: set a **steep** fan curve as the firmware fallback (applies to all fans).

### 3.6 Thermal targets

| Sensor | Good (sustained inference) | Investigate | Act now |
|---|---|---|---|
| GPU edge | ≤ 80 °C | 80–85 °C | ≥ 85 °C (governor throttles) |
| CPU Tctl | ≤ 80 °C | 80–90 °C | ≥ 95 °C |
| GDDR6 | no sensor — feel the backplate; artifacts/crashes after 30–60 min = too hot | | |

---

## 4. Power design

| Item | Spec |
|---|---|
| PSU | **≥500 W** quality ATX/FlexATX (e.g. Metalfish BD550M), PCIe 6+2 lead |
| Cable | J1000 with 16 AWG or a dual-connector lead rated ≥300 W |
| Turn-on | `PS_ON` jumper or ATX switch adapter (board has no 24-pin) |
| Auto-boot | `AUTO_PWRON1` jumper on **1-2** → mains/smart plug acts as power button |
| Budget | idle 55–85 W · inference 100–125 W · 40 CU @ 2 GHz 220–230 W · stress >320 W |

---

## 5. Memory plan (16 GB unified)

```
 0 GiB                                                                       16 GiB
 ├──────────────────────────── GPU (GTT, dynamic) ─────────────────┬──── CPU ─────┤
 │█████████████████████████████████████████████▓▓▓▓░░░░            │▒▒▒▒▒▒▒▒▒▒▒▒▒▒│
 │ Qwen3.5-35B-A3B UD-IQ2_M weights  10.6 GiB   KV  graph  slack    │ OS+k3s+pods  │
 │                                              ~1  0.3   ~0.9      │   ~2.3 GiB   │
 └──────────────────────────────────────────────────────────────────┴──────────────┘
   512 MB carve-out (min VRAM) · ttm.pages_limit = 4194304 (16 GiB GTT ceiling)
   Practical ceiling: ~13 GiB model + KV on a headless node. NVMe swap = safety net.
```

| Consumer | Budget |
|---|---|
| Model weights (IQ2_M) | 10.6 GiB |
| KV cache q8_0 @ 32K ctx, 1 slot | ~0.5–1 GiB *(verify via llama-server log)* |
| Compute graph | ~0.3 GiB |
| Fedora headless + systemd | ~0.7 GiB |
| k3s server + CoreDNS + local-path + metrics-server | ~0.7 GiB |
| device plugin + node-exporter | ~0.1 GiB |
| Open WebUI (if on-board) | ~0.6–1 GiB → **prefer another machine** |
| **Total** | **~13.5–14.4 GiB** |

---

## 6. Software stack and host tuning

```mermaid
flowchart TB
  A[BIOS: IOMMU off · fan curve steep · AUTO_PWRON 1-2] --> B[bc250_memcfg UMA_SIZE 512]
  B --> C[Fedora 43 Server minimal]
  C --> D[kernel versionlock<br/>avoid 6.15.0-6.15.6 / 6.17.8-6.17.10]
  D --> E[cmdline: ttm.pages_limit=4194304<br/>ttm.page_pool_size=4194304]
  E --> F[ACPI SSDT override: C-states + P-states]
  F --> G[governor-smu: 1000-1500 MHz]
  G --> H[nct6687 + bc250-fancurve]
  H --> I[CPU governor: performance]
  I --> J[NVMe swap 16G · zram 2G · multi-user.target]
  J --> K[40-CU unlock + WGP health test]
  K --> L[k3s + device plugin + llama-server]
```

Everything above is automated (with confirmation prompts) by
[`scripts/setup-host.sh`](scripts/setup-host.sh), phase by phase. Config files
live under [`host/etc/`](host/etc/). Details: [docs/host-tuning.md](docs/host-tuning.md).

Deliberate **non-choices**:

- **No `mitigations=off`** — this is a Kubernetes node; mitigations are the container isolation boundary.
- **No ROCm / `HSA_OVERRIDE_GFX_VERSION`** — gfx1013 is GFX10.1; masquerading risks silent wrong results. Vulkan is faster anyway.
- **No IOMMU** — broken on this board (no GPU passthrough / KubeVirt).
- **No CPU OC** — the GPU and memory bandwidth bound inference, not the CPU.

---

## 7. Kubernetes design

```mermaid
flowchart LR
  subgraph cluster["k3s (embedded SQLite, traefik+servicelb disabled)"]
    subgraph ks["kube-system"]
      GDP[DaemonSet<br/>generic-device-plugin]
    end
    subgraph ai["namespace: ai"]
      INIT[initContainer<br/>model fetch → hostPath]
      LLM[Deployment llama-server<br/>replicas 1 · Recreate<br/>limits squat.ai/gpu: 1]
      WEB[Deployment open-webui<br/>prefers non-GPU node]
      SVC1[Service llama-server<br/>ClusterIP 8080]
      SVC2[Service open-webui<br/>NodePort 30080]
    end
    subgraph mon["namespace: monitoring"]
      NEX[DaemonSet node-exporter<br/>hwmon + thermal]
    end
  end
  GDP -->|advertises squat.ai/gpu=1| LLM
  INIT --> LLM
  LLM --- SVC1
  WEB -->|OPENAI_API_BASE_URL| SVC1
  WEB --- SVC2
```

Key rules:

- **One GPU pod per board** (`squat.ai/gpu: 1`, `strategy: Recreate`). There is no GPU partitioning; two models on one board = OOM.
- **kubelet reservations** (`system-reserved`, `kube-reserved`, `eviction-hard`) protect the OS.
- GTT memory is kernel-allocated and likely **not charged to the pod's cgroup** *(inferred, verify)* — rely on one-model-per-node, not pod memory limits.
- Models on **local NVMe hostPath** (`/var/lib/bc250/models`), never NFS over 1 GbE.
- Multi-board: label nodes, run **different models on different boards**; avoid RPC tensor-split over GbE.

Manifests: [`k8s/`](k8s/) (apply with `kubectl apply -k k8s/`). Details:
[docs/kubernetes.md](docs/kubernetes.md).

### Scaling to more blades

```
                ┌──────────────── LAN 1 GbE switch ────────────────┐
                │                       │                          │
     ┌──────────┴─────────┐  ┌──────────┴─────────┐   ┌────────────┴───────┐
     │ bc250-01 (server)  │  │ bc250-02 (agent)   │   │ bc250-03 (agent)   │
     │ k3s control plane  │  │ llama-server       │   │ llama-server       │
     │ llama-server       │  │ gpt-oss-20b        │   │ Qwen3.5-9B (fast)  │
     │ Qwen3.5-35B-A3B    │  │ role=inference     │   │ + whisper.cpp      │
     └────────────────────┘  └────────────────────┘   └────────────────────┘
          ▲  Open WebUI runs on a separate small box / laptop and lists all 3
```

---

## 8. Project phases

```mermaid
gantt
  title BC-250 AI lab build
  dateFormat  YYYY-MM-DD
  axisFormat  %d/%m
  section Hardware
  P0 Procure parts                 :p0, 2026-11-20, 7d
  P1 Repaste, pads, duct, fans     :p1, after p0, 1d
  section Host
  P2 Fedora install + baseline     :p2, after p1, 1d
  P3 Host tuning (setup-host.sh)   :p3, after p2, 1d
  P4 Baseline bench 24 CU          :p4, after p3, 1d
  P5 40-CU unlock + health test    :p5, after p4, 1d
  P6 8-core unlock (optional)      :p6, after p5, 1d
  section Platform
  P7 k3s + device plugin + LLM     :p7, after p5, 1d
  P8 Observability + 24 h soak     :p8, after p7, 2d
```

| Phase | Deliverable | Exit criteria |
|---|---|---|
| **P0** Procure | Parts per §3.4 / §4 | All parts on hand |
| **P1** Hardware | Repasted, padded, ducted board | Boots; idle GPU < 50 °C with fans at 40 % |
| **P2** OS | Fedora 43 Server, kernel pinned | `vulkaninfo` shows `RADV GFX1013`; kernel not in broken ranges |
| **P3** Tuning | `setup-host.sh` phases applied | `scripts/health-check.sh` all green |
| **P4** Baseline | `bench/` results at 24 CU | pp512 ≈ 230 tok/s; temps logged |
| **P5** 40 CU | Unlock + per-WGP health test | `active_cu_number 40`, no WGP errors, pp512 ≈ 370 tok/s, edge ≤ 85 °C |
| **P6** 8 core | Optional core unlock | `nproc` = 16, `stress-ng --verify` clean |
| **P7** Platform | k3s + manifests applied | `/v1/models` answers; 35B-A3B ≥ 70 tok/s gen at 40 CU |
| **P8** Soak | 24 h loop of bench + chat | No crash, no throttle events, edge ≤ 85 °C, swap use < 1 GiB |

Interactive version: [`diagrams/build-workflow.html`](diagrams/build-workflow.html).

---

## 9. Validation plan

- [`scripts/health-check.sh`](scripts/health-check.sh) — one command verifying
  kernel range, Mesa/RADV, governor, TTM limit, GTT size, CU count, threads,
  ACPI states, swap, sensors, fan daemon, k3s, GPU resource.
- [`scripts/bench.sh`](scripts/bench.sh) — runs `llama-bench` while logging
  GPU clock and temperatures to CSV, so every tuning step is measured, not guessed.
- Soak test: `scripts/bench.sh --soak 24h` (loops and logs).

---

## 10. Risks and mitigations

| Risk | Effect | Mitigation |
|---|---|---|
| Kernel auto-update into a broken range | GPU fails to init | `dnf versionlock`; test new kernels manually |
| 40-CU unlock exposes bad CUs | Silent wrong outputs | Per-WGP health test before use; mask bad WGPs |
| Kernel update reverts 40-CU module | Back to 24 CU | Versionlock; `health-check.sh` flags CU count; or use runtime UMR route |
| `tmpfiles.d` overrides TTM limit | Large models fail at long context | Single source of truth (kernel cmdline); health check reads live value |
| Fan daemon crashes | Fans stuck | `nct6687` watchdog returns fans to firmware curve; steep BIOS curve |
| GPU crash while governor writes | Black screen, needs reboot | Stable V/F (1500 MHz cap); `AUTO_PWRON` + smart plug for remote power-cycle |
| Two models scheduled on one board | OOM / hang | `squat.ai/gpu: 1` + `Recreate` strategy |
| Bad BIOS flash | Brick | Not required here (memcfg); if flashing: hardware programmer + verified backup |

---

## 11. Repository layout

```
bc250-ai-lab/
├── README.md                       ← this project plan
├── personal-project/               ← personal projects, Safari/Helium history, AI brain notes
│   ├── safari-history.md
│   └── helium-history.md
├── docs/
│   ├── host-tuning.md              ← OS, governor, memory, unlocks in depth
│   ├── kubernetes.md               ← k3s design, ops, multi-node
│   ├── bc250-performance-guide.md  ← full hardware/distro/performance reference
│   └── references.md               ← sources
├── host/etc/                       ← files copied to /etc by setup-host.sh
│   ├── cyan-skillfish-governor-smu/config.toml
│   ├── modprobe.d/bc250-sensors.conf
│   ├── rancher/k3s/config.yaml
│   ├── bc250-fancurve.conf
│   ├── systemd/system/bc250-fancurve.service
│   └── systemd/zram-generator.conf.d/bc250.conf
├── scripts/
│   ├── setup-host.sh               ← phased, idempotent host setup
│   ├── bc250-fancurve              ← temperature → PWM daemon (watchdog-backed)
│   ├── health-check.sh             ← verifies every tuning item
│   └── bench.sh                    ← llama-bench + thermal logging
├── k8s/                            ← kustomize: device plugin, llama-server, Open WebUI, node-exporter
├── cooling/                        ← cooling + case subproject (research, 3D viewer, CAD, STLs, tools)
├── bench/results/                  ← bench.sh output (git-ignored)
└── diagrams/                       ← interactive HTML diagrams (+ JSON sources, screenshots in _visual-check/)
```
