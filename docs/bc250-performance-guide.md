# AMD BC-250 — Performance Guide (AI inference + Kubernetes lab)

> Compiled 2026-11-17 from the community sources listed in [§14](#14-sources).
> Everything on this board is community-reverse-engineered. Numbers are from
> individual boards; silicon, cooling and firmware vary. Verify on yours.

---

## Table of contents

1. [What the BC-250 is](#1-what-the-bc-250-is)
2. [Hardware specifications](#2-hardware-specifications)
3. [Hard limits you cannot tune away](#3-hard-limits-you-cannot-tune-away)
4. [Best Linux distro (performance-focused verdict)](#4-best-linux-distro)
5. [Kernel and Mesa requirements](#5-kernel-and-mesa-requirements)
6. [Physical setup: power and cooling](#6-physical-setup-power-and-cooling)
7. [Firmware / BIOS and the memory split](#7-firmware--bios-and-the-memory-split)
8. [Performance tuning, in priority order](#8-performance-tuning-in-priority-order)
9. [Unlocks: 40 CUs and 8 CPU cores](#9-unlocks-40-cus-and-8-cpu-cores)
10. [AI inference stack](#10-ai-inference-stack)
11. [Kubernetes (k3s) on the BC-250](#11-kubernetes-k3s-on-the-bc-250)
12. [Verification and monitoring cheat sheet](#12-verification-and-monitoring-cheat-sheet)
13. [Troubleshooting](#13-troubleshooting)
14. [Sources](#14-sources)

---

## 1. What the BC-250 is

The BC-250 is an **ASRock Rack crypto-mining blade** built around AMD's
**"Ariel" / Cyan Skillfish APU** — silicon from the same family as the PS5 SoC.
Blades shipped ~12 per 4U chassis; after mining collapsed they flooded the used
market cheaply.

What makes it interesting for a lab:

- **16 GB GDDR6 on a 256-bit bus, shared by CPU and GPU** → ~357 GB/s measured
  streaming bandwidth. LLM token generation is bandwidth-bound, so this board
  punches far above its price for local inference.
- Full Linux support since **Mesa 25.1** (upstream RADV).
- A very active community that has unlocked hidden CUs, CPU cores, clocks and
  async compute.

What it is *not*: a CUDA/ROCm training box, a video transcoder, or a Windows GPU.

---

## 2. Hardware specifications

| Component | Detail |
|---|---|
| **CPU** | Zen 2, **6C/12T** active (8 physical; 2 masked, unlockable — §9.2), ~3.5 GHz, 8 MB L3 (2× 4 MB CCX) |
| **CPU FPU** | Full ISA incl. AVX2, but the 256-bit FP datapath is **halved** (PS5-style). CPU inference is weak — use the GPU |
| **GPU** | `gfx1013` "Cyan Skillfish", community label "RDNA 1.5" (GFX10.1 ISA + RT). **24 CUs** active stock, **40 physical** (unlockable — §9.1) |
| **GPU clocks** | 1500 MHz fixed without a governor; 1000–2000 MHz with governor; 2150–2300 MHz possible with cooling |
| **Memory** | 16 GB GDDR6, 14 Gbps, 256-bit, ~448 GB/s theoretical, **~357 GB/s measured** |
| **Peak FP32 (measured)** | ~3.9 TFLOP/s (40 CU) — roofline ridge ≈ 10.9 FLOP/byte |
| **Storage** | 1× M.2 2280, **PCIe 2.0 x2 (~1 GB/s) or SATA III** |
| **Network** | 1× GbE (Realtek RTL8111H) |
| **Display** | 1× DisplayPort 1.4 (no HDMI) |
| **USB** | 2× USB 3.0, 2× USB 2.0 |
| **Power** | 12 V via 1× PCIe 8-pin (J1000) + 2× Micro-Fit (J2000/J2001). **220 W TDP**, 235 W+ measured peaks |
| **Super I/O** | Nuvoton NCT6686D (sensors via `nct6683`, PWM control via out-of-tree `nct6687`) |
| **BIOS flash** | Winbond 16 MiB SPI, programming header J4004 |
| **PCI ID** | `1002:13fe` |

GPU class equivalence: roughly **RX 6600** rasterization; for LLM decode it
behaves like a ~350 GB/s card with no matrix cores.

---

## 3. Hard limits you cannot tune away

| Limit | Impact on your lab |
|---|---|
| **IOMMU is broken — must stay disabled** | No PCI/GPU passthrough. KVM itself works, but no VFIO; KubeVirt GPU passthrough is impossible |
| **No VCN (video encode/decode)** — Sony withholds firmware | No hardware transcode (Frigate/Jellyfin fall back to CPU or the experimental Vulkan VA-API shim) |
| **16 GB total, shared** | Practical ceiling ≈ **13 GiB of model + KV cache** on a headless box |
| **1 GbE, PCIe 2.0 x2 NVMe** | Model load times and multi-node traffic are slow; RPC/tensor-split across boards is bottlenecked |
| **No Windows GPU driver** | Linux only |
| **No Secure Boot / no TPM populated** | Unsigned out-of-tree modules are fine, but no measured boot |
| **ROCm not officially supported** | Vulkan is the production compute path (§10.1) |
| **Memory clock is fixed** | No GDDR6 OC / dynamic MCLK; bandwidth is what it is |
| **CPU FCLK ~450 MHz** | CPU-side memory-bound work stays slow even after core unlock |

---

## 4. Best Linux distro

### 4.1 Verdict for an AI-inference + Kubernetes lab

| Rank | Distro | Why |
|---|---|---|
| 🥇 **Recommended** | **Fedora 43 Server (headless)** | Most-tested distro on this board. Mesa 25.3+ and current kernels in the official repos, governor in COPR, the 40-CU unlock script is verified on Fedora 43, the most rigorous published LLM benchmarks were run on it, and `k3s` installs cleanly with `k3s-selinux`. Kernel pinning via `dnf versionlock` |
| 🥈 Max raw performance | **CachyOS + MastaG `linux-cachyos-bc250` repo** | Prebuilt patched kernels and Mesa (async compute on, mesh shaders, nct6687 fan driver, optional 40-CU, `bc250-pytorch` ROCm). x86-64-v3 packages, BORE scheduler. Rolling release → more maintenance; better for a desktop/gaming box than a 24/7 k8s node |
| 🥉 Container-only nodes | **Fedora CoreOS** | ~640 MB RAM footprint, auto-updates via Zincati, ACPI fixes persist via dracut. Immutable: the 40-CU *kernel module* route won't work — use the runtime UMR route (§9.1) |
| Stable/low-power | **Debian 13 + trixie-backports** | Mesa 26.x from backports, reports of ~55 W idle with tuning. Older-kernel cadence |
| Gaming | Bazzite | Great Steam/Deck UX; immutable, poor fit for k8s and kernel-module work |

**Avoid:** Debian 12 / Mint (Mesa < 25.1), stock Ubuntu LTS without PPAs,
anything shipping kernel **6.15.0–6.15.6** or **6.17.8–6.17.10**, and Windows.

### 4.2 Why not CachyOS as the default for AI?

CachyOS optimizations (x86-64-v3 userland, BORE, async compute) mainly help
**CPU-bound and gaming** workloads. LLM decode on this board is **GPU
memory-bandwidth bound** — distro choice barely moves tok/s *(inferred from the
roofline data in the akandr benchmarks; not A/B-tested across distros)*. Stability,
reproducibility and k8s tooling matter more for a lab, which favors Fedora.

If you want max performance *and* stability: run Fedora 43 Server, then apply
the same individual tweaks CachyOS bundles (governor, ACPI fix, 40 CU, 8 core).

### 4.3 Fedora 43 Server install notes

1. Boot the installer with **"Install in Basic Graphics Mode"** (or add
   `nomodeset` once) to avoid a black screen; remove `nomodeset` afterwards.
2. Pick **minimal / Server** — no desktop saves ~1 GB of the shared pool.
3. Disable **IOMMU** in BIOS (default is usually off; never add `amd_iommu=on`).
4. Use **btrfs or xfs** on the NVMe; plan a swap file (§8.6).

---

## 5. Kernel and Mesa requirements

### Kernel

| Version | Status |
|---|---|
| 6.15.0 – 6.15.6 | ❌ GPU init fails / panics |
| 6.17.8 – 6.17.10 | ❌ amdgpu broken (fixed in 6.17.11) |
| 6.12.x LTS | ✅ conservative fallback |
| 6.18.x LTS | ✅ recommended (5–10 % faster than 6.17 per community) |
| 6.19.x / 7.0.x | ✅ working (40-CU script verified on 7.0.9-105.fc43) |
| < 6.10 | needs `amdgpu.sg_display=0` |

DP audio is buggy on kernels older than 6.12.78 / 6.18.20 / 6.19.10 (irrelevant
for a headless box).

Pin a known-good kernel on Fedora:

```bash
sudo dnf install python3-dnf-plugin-versionlock
sudo dnf versionlock add kernel kernel-core kernel-modules kernel-devel
```

### Mesa

- **Minimum 25.1** (upstream gfx1013 support). **25.3.x+ recommended.**
- Check: `vulkaninfo --summary` → `AMD BC-250 (RADV GFX1013)`, `driverName = radv`.
- If you see `llvmpipe`, Mesa is too old or amdgpu didn't load.

---

## 6. Physical setup: power and cooling

### Power

- Use a quality ATX PSU; feed **J1000 (PCIe 8-pin)** with 16 AWG or a
  dual-connector cable rated for ≥300 W. For 40-CU/overclocked use, also feed
  J2000/J2001 (Molex Micro-Fit, 12 V/GND pinout in the community docs).
- Jumper **AUTO_PWRON1 pins 1-2** = boots on power-up (handy for a headless
  rack node / smart-plug reboot).
- The board has **no 24-pin ATX connector**, so the PSU never receives a
  power-on signal. Either jumper the ATX 24-pin `PS_ON` (green) wire to ground,
  or use an ATX power-switch adapter. Combined with AUTO_PWRON1 = 1-2, the PSU's
  mains switch (or a smart plug) becomes the board's power button.
- Size: **≥300 W** recommended. FurMark-class loads can exceed **320 W**; LLM
  inference stays far below that (table below).

| State | Power |
|---|---|
| Idle, no governor | 85–105 W |
| Idle, governor + ACPI fix | 55–85 W |
| LLM inference (24 CU @ 1500 MHz) | ~95–101 W median |
| LLM inference (40 CU @ 1500 MHz) | ~116–125 W median |
| Sustained 40 CU @ ~2.1 GHz | 220–230 W, throttles on stock cooling |

### Cooling — the #1 performance factor

- The stock heatsink is **passive** (designed for screamer rack fans).
  Minimum: **2× 120 mm fans directly on the fin stack**.
- **GDDR6 is on the underside and runs very hot** — add airflow or heatsinks
  there. Repaste/replace pads on used boards.
- `CPU_FAN1` is a normal 4-pin PWM header. Other fans are on J4003 (PWM/tach
  only, no power).
- Thermal targets: GPU edge < 90 °C sustained. Governor throttles at 85 °C
  (SMU default), oberon at 95 °C GFX / 90 °C SoC.

Better cooling = higher sustained clocks = directly more tok/s on prefill and
measurable gains on decode, especially with 40 CUs.

### Bill of materials for a lab node

Sourced from NoCrash's *BC250 Essentials Shopping List* (Patreon, 2026-09-28),
filtered for a headless AI/k8s node. Gaming items (controllers, Bluetooth,
DP→HDMI) are left out.

| Item | Recommendation | Why it matters here |
|---|---|---|
| **PSU** | Any ATX/FlexATX with a PCIe 6+2 connector, ≥300 W. Examples: Metalfish BD350M 300 W (compact; handled >350 W bursts in the author's test), **Metalfish BD550M 500 W** (more headroom; preferred for 40-CU/OC) | Cheap PSUs → instability. Budget for 40-CU peaks |
| **PSU switch** | ATX 24-pin power-switch adapter, or a `PS_ON` jumper | The board can't turn the PSU on (see Power) |
| **Fans** | 120 mm high-static-pressure fan, e.g. **Arctic P12 Pro** (5-pack for a multi-node rack), on a 3D-printed front shroud pushing air through the fin stack | The stock heatsink is passive |
| **APU paste** | Arctic MX-6, Thermal Grizzly Duronaut, or Gelid GC-Extreme | Boards ran 24/7 in datacenters on factory paste. **Repaste every board**, even ones that look new |
| **VRAM pads** | **2 mm** pads, e.g. Thermal Grizzly Minus Pad 8 or Gelid GP-Extreme | GDDR6 on the back runs very hot, and LLM decode hammers memory |
| **SSD** | Any cheap/used **NVMe**, ≥512 GB. The slot is PCIe 2.0 x2, so Gen4 speed is wasted | Models are 2–13 GB each; plan room for several plus container images. M.2-SATA adapters have mixed compatibility |
| **Network** | Use the onboard **GbE** for k8s. If you need Wi-Fi, use a MediaTek (e.g. MT7612U) or Intel USB adapter; check [morrownr/USB-WIFI](https://github.com/morrownr/USB-WIFI) first | Wi-Fi is a poor fit for cluster traffic |
| **USB** | Powered USB 3.0 hub if needed | Only 2× USB 3.0 + 2× USB 2.0, no internal headers |
| **Display (setup only)** | DP cable/monitor, or a DP→HDMI adapter | DP 1.4 only; a headless node needs a display just for BIOS and install |

> The original post uses affiliate links. The product names above are enough
> to find the items anywhere.

---

## 7. Firmware / BIOS and the memory split

### 7.1 You probably don't need to flash anymore

The **VRAM split can be set from Linux** on stock P3.00/P5.00 BIOS with
[`fanoush/bc250_memcfg`](https://github.com/fanoush/bc250_memcfg). The value is
stored in CMOS (survives reflash and power cycles; lost on CMOS clear/battery pull).

```bash
git clone https://github.com/fanoush/bc250_memcfg && cd bc250_memcfg && make
sudo ./bc250memcfg UMA_SIZE 512     # 512 MB carve-out (best for LLM/compute)
sudo reboot
cat /sys/class/drm/card*/device/mem_info_vram_total   # verify
```

> **Don't use 2048** — Linux won't boot with a 2 GB split.

### 7.2 How the split actually works

All splits are dynamic: the UMA value is the **minimum** VRAM carve-out. The
GPU borrows the rest as **GTT**, capped by the kernel's TTM `pages_limit`
(default ≈ half of RAM). For compute/LLM workloads:

- **512 MB carve-out + raised TTM limit** = maximum flexibility; nearly all
  16 GB available to whichever side needs it. ✅ Recommended.
- A fixed 8/8 split wastes memory the OS could use.

### 7.3 If you do flash

| Image | Use |
|---|---|
| `BC250_3.00_CHIPSETMENU.ROM` (SHA256 `48fbe5d3…c940b5`) | Community standard; chipset menu + VRAM |
| P3.00 MeiMeiDXE-T-v2 | Adds permanent 8-core unlock; flashes boot block (highest risk) |
| P5.00_clv | "Unlock everything" incl. ReBAR; Discord-only, no public hash — easy to brick |

Rules: **back up first with a hardware programmer** (CH341A/CH347/Pi Pico on
header J4004), verify the hash, clear CMOS after flashing (then re-check the
memcfg split). Never use Smokeless_UMAF.

---

## 8. Performance tuning, in priority order

Apply in this order and benchmark (`llama-bench`, §10.5) after each step.

### 8.1 GPU governor (mandatory)

Without it the GPU is stuck at 1500 MHz and idles 20–30 W higher.
**Recommended: `cyan-skillfish-governor-smu`** (no kernel patch needed).

```bash
sudo dnf copr enable filippor/bazzite
sudo dnf install cyan-skillfish-governor-smu
sudo systemctl enable --now cyan-skillfish-governor-smu
```

Config: `/etc/cyan-skillfish-governor-smu/config.toml` (read only at service
start — `systemctl restart` after edits). Key knobs:

```toml
[frequency-range]
min = 1000
max = 1850          # shipped default; see profiles below

[load-target]
upper = 0.65
lower = 0.50

[temperature]
throttling = 85
throttling_recovery = 75

[[safe-points]]     # voltage curve; never below 700 mV
frequency = 1000
voltage = 800
# ... shipped points up to 2000 MHz @ 960 mV
```

**Profiles for an AI node:**

| Profile | max MHz | When |
|---|---|---|
| **Efficient 24/7** | 1500 | Decode is bandwidth-bound; 1500 MHz loses little tok/s and saves lots of heat. Best with 40 CUs |
| **Balanced** | 1850–2000 | Default; faster prefill |
| **Max** | 2150–2300 | Only with strong cooling; raise top safe-points +15–25 mV at a time, test 10+ min with `llama-bench` / `memtest_vulkan` |

Instability on this board = **hard system crash without artifacts first** —
step voltage/frequency slowly.

Legacy alternatives: `oberon-governor` (two-state 1000/2000 MHz, COPR
`@exotic-soc/oberon-governor`) and `cyan-skillfish-governor-tt` (needs a
kernel frequency-range patch). Run only one governor at a time.

### 8.2 Unlock the full shared memory for the GPU (mandatory for >8B models)

Without this, 14B models load and then fail mid-inference (HTTP 500 in Ollama).

```bash
# Persistent (16 GiB = 4194304 pages of 4 KiB)
echo "options ttm pages_limit=4194304 page_pool_size=4194304" | \
  sudo tee /etc/modprobe.d/ttm-gpu-memory.conf
sudo dracut -f
# Or as kernel args:
sudo grubby --update-kernel=ALL --args="ttm.pages_limit=4194304 ttm.page_pool_size=4194304"
# Remove the deprecated gttsize arg if present (it can *lower* GTT):
sudo grubby --update-kernel=ALL --remove-args="amdgpu.gttsize"
```

Formula: `pages = GiB × 262144`. The community docs' more conservative value
`3959290` ≈ 15.1 GiB is also fine.

⚠️ **Verify the live value after boot** — a stray `tmpfiles.d` entry runs last
and silently overrides it:

```bash
cat /sys/module/ttm/parameters/pages_limit          # must be 4194304
cat /sys/class/drm/card*/device/mem_info_gtt_total  # ~17179869184
grep -r pages_limit /etc/tmpfiles.d/ /usr/lib/tmpfiles.d/ 2>/dev/null
```

### 8.3 CPU idle/frequency states (ACPI fix)

Stock firmware exposes no C-states/P-states. The
[bc250-acpi-fix](https://github.com/bc250-collective/bc250-acpi-fix) SSDTs
enable C1–C3 and 800–3200 MHz scaling (use
[mendesrr/bc250-acpi-fix-updated-8c](https://github.com/mendesrr/bc250-acpi-fix-updated-8c)
if you unlocked 8 cores).

```bash
git clone https://github.com/bc250-collective/bc250-acpi-fix.git
sudo mkdir -p /etc/dracut.conf.d/acpi
sudo cp bc250-acpi-fix/*.aml /etc/dracut.conf.d/acpi/
sudo tee /etc/dracut.conf.d/99-acpi-override.conf <<'EOF'
acpi_override="yes"
acpi_table_dir="/etc/dracut.conf.d/acpi"
EOF
sudo dracut -f --regenerate-all && sudo reboot
sudo dmesg | grep SSDT        # both tables loaded
```

(The dracut method survives kernel updates on Fedora; it's also the method for
CoreOS/rpm-ostree with `rpm-ostree initramfs --enable`.)

### 8.4 CPU governor

- **`performance`** for a latency-sensitive inference server — stock
  `schedutil` caused LLM latency spikes in published testing.
- **`schedutil`** if idle power matters more.

```bash
echo 'w /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor - - - - performance' | \
  sudo tee /etc/tmpfiles.d/cpu-governor.conf
```

Optional CPU OC/undervolt via
[bc250_smu_oc](https://github.com/bc250-collective/bc250_smu_oc) (3.9 GHz
≈ +9 % 7-zip; or 3.5 GHz @ 1000 mV undervolt). **Stop the GPU governor while
tuning** — both use the same SMU mailbox.

### 8.5 CPU mitigations

`mitigations=off` gives a real CPU-side boost (+18 FPS in Cyberpunk in
community tests). **For a Kubernetes node running third-party containers, keep
mitigations ON** — that's exactly the isolation boundary they protect. Only
disable on a single-tenant, trusted, non-internet-facing box.

### 8.6 Memory hygiene on a 16 GB UMA box

```bash
# Headless: frees ~1 GB
sudo systemctl set-default multi-user.target

# NVMe swap as a safety net (btrfs: disable CoW first)
sudo truncate -s 0 /swapfile && sudo chattr +C /swapfile
sudo fallocate -l 16G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon -p 10 /swapfile
echo '/swapfile none swap sw,pri=10 0 0' | sudo tee -a /etc/fstab

# Shrink zram (it competes for the same physical RAM as the model)
sudo mkdir -p /etc/systemd/zram-generator.conf.d
printf '[zram0]\nzram-size = 2048\n' | sudo tee /etc/systemd/zram-generator.conf.d/small.conf
```

Steady-state swap use in 24/7 inference was only 0.4–0.85 GB (3 % NVMe wear
after months), so this is cheap insurance.

### 8.7 Sensors and fan control

```bash
# read-only sensors
echo "options nct6683 force=true" | sudo tee /etc/modprobe.d/sensors.conf
echo nct6683 | sudo tee /etc/modules-load.d/99-sensors.conf
# PWM fan control requires the out-of-tree nct6687 module (Fred78290/nct6687d)
```

Use CoolerControl or a simple fan-curve service to drive fans from the GPU temp.

---

## 9. Unlocks: 40 CUs and 8 CPU cores

### 9.1 40-CU unlock (biggest single AI speed-up)

16 CUs are masked by firmware, not damaged (on most boards). Re-enabling them
writes two GPU registers at driver init.

**Measured LLM gains (llama.cpp Vulkan, 4K ctx, 11 models, n=3):**

| Metric | Median gain |
|---|---|
| Generation (decode) | **1.32×** |
| Prefill | **1.50×** |
| `llama-bench pp512` @1500 MHz | **1.61×** (230 → 372 tok/s) |

Cost: ~+15–30 W, +4–5 °C. Graphics gains are small (+4 % glmark2); this is a
**compute** unlock.

Two routes:

| Route | Pros | Cons |
|---|---|---|
| **Kernel module patch** ([duggasco/bc250-40cu-unlock](https://github.com/duggasco/bc250-40cu-unlock), archived Sep 2026 but works) | Active from boot; `active_cu_number 40` | Rebuild after every kernel update; Secure Boot off |
| **Runtime UMR** ([WinnieLV/bc250-cu-live-manager](https://github.com/WinnieLV/bc250-cu-live-manager)) | No rebuild; works on CoreOS/Bazzite; per-WGP toggles | Extra systemd service; applied after driver load |

Fedora (kernel-module route):

```bash
sudo dnf install kernel-devel gcc make zstd curl
git clone https://github.com/duggasco/bc250-40cu-unlock.git && cd bc250-40cu-unlock
./scripts/cu_map.sh                                   # see harvest map
sudo ./scripts/bc250-enable-40cu-fedora.sh build
sudo ./scripts/bc250-enable-40cu-fedora.sh enable     # writes modprobe conf + reboots
# verify
sudo dmesg | grep active_cu_number                    # → 40
RADV_DEBUG=info vulkaninfo --summary 2>&1 | grep num_cu
```

**Before trusting it:** run the per-WGP health test from the repo — some boards
have genuinely bad CUs and need selective masking. Silent wrong results are
worse than slow results.
**Then** cap the governor at **1500 MHz** for sustained inference (§8.1) —
40 CU at 2 GHz on stock cooling hits 96–100 °C.

Revert: `sudo rm /etc/modprobe.d/bc250-40cu.conf && sudo dracut -f && sudo reboot`.

### 9.2 8-core CPU unlock

Cores 3 and 7 are masked via an SMU register (`0x77` → `0xFF`). Tested cores
were fully healthy; **+27 % multithreaded** (7-zip). Useful for k8s
(more schedulable CPU) and for CPU-side prefill/tokenization.

- **Linux method** ([GabriWar/bc250-core-cu-unlock](https://github.com/GabriWar/bc250-core-cu-unlock)):
  apply, then *warm* reboot. A cold boot reverts to 6 cores (built-in safety net).
- **BIOS method:** P3.00 MeiMeiDXE-T-v2 (permanent, flashes the boot block).
- ⚠️ The MastaG CachyOS repo now states that **8 cores require patched SMU
  firmware** and there is no supported fallback on stock SMU. The landscape is
  moving — read the current READMEs before applying.
- **Stop `cyan-skillfish-governor-smu` before any SMN read/write** — the
  governor shares the index/data register pair and can corrupt the access.
- After unlocking, use the 16-thread ACPI tables (§8.3).

---

## 10. AI inference stack

### 10.1 Compute backend status (Nov 2026)

| Backend | Status | Use |
|---|---|---|
| **Vulkan (RADV)** | ✅ Stable, fastest | **Production default** |
| ROCm / HIP | ⚠️ Experimental: works on patched kernel 7.1.5+ (TLB-flush fix, `sched_policy=2`), llama.cpp HIP gained `gfx1013` on 2026-11-16 | Experiments, PyTorch (`bc250-pytorch` in MastaG repo) |
| `HSA_OVERRIDE_GFX_VERSION=10.3.0` | ❌ Don't — gfx1013 is GFX10.1 ISA; masquerading as GFX10.3 risks **silent wrong results** | — |
| OpenCL (rusticl) | ❌ Not usable in tested configs | — |

Vulkan kept a **~10× prefill advantage** over the working ROCm path in the
published comparison.

### 10.2 Runtime: llama.cpp vs Ollama

| Model type | Ollama 0.20 | llama.cpp direct | Takeaway |
|---|---|---|---|
| Dense (qwen3.5:9b) | 23.1 tok/s | ~23 tok/s | Equal |
| MoE (Qwen3.5-35B-A3B IQ2_M) | 25.1 tok/s | **59.5 tok/s** | **2.4× faster on llama.cpp** |
| MXFP4 (gpt-oss-20b) | 45.9 tok/s | **66.1 tok/s** | ~44 % faster on llama.cpp |

**Recommendation:** serve with **`llama-server` (Vulkan build)** for
performance; use Ollama only if you need its model-management UX.

### 10.3 Best models for this board (24 CU, 1500 MHz, Q4_0 KV — single-board measurements)

| Model | Quant | Gen tok/s | Prefill tok/s | Notes |
|---|---|---|---|---|
| granite-4.0-h-tiny (hybrid Mamba) | Q4_K_M | **104** (129 @40CU) | 511 | Fastest; flat speed at long context |
| gpt-oss-20b | MXFP4 | **66** (87.5 @40CU) | 181 | Excellent quality/speed |
| Qwen3.5-35B-A3B (MoE) | IQ2_M | **59.5** (78.7 @40CU) | 172 | Best "big" model; runs to 64K filled |
| Qwen3-Coder-30B-A3B | IQ2_M | 57.7 (76.7 @40CU) | 178 | Coding |
| qwen3:8b | Q4_K_M | 31.6 | 161 | Solid all-rounder |
| qwen3.5:9b | Q4_K_M | 23.1 (31.1 @40CU) | 143 | Safest production default |
| qwen3:14b / deepseek-r1:14b | Q4_K_M | 20–22 | 83–86 | Upper end of dense |
| QwQ-32B | IQ2_M | 9.6 | 48 | Dense 32B — too slow |

**Rule of thumb:** on a bandwidth-bound GPU with no matrix cores, decode speed
tracks **active** parameters. **MoE models (≈3B active) are the sweet spot** —
30–35B total quality at 8B-class speed. Dense models > 14B are impractical.

Memory budget example (35B-A3B MoE IQ2_M, headless): weights 10.6 GiB + KV
0.4–1.8 GiB + graph 0.2 GiB + OS ~1–2 GiB ≈ **13–14.5 GiB**. A ~14 GiB model
(e.g. Mistral-Small Q4) won't fit.

### 10.4 Context and KV cache

- Enable **flash attention**.
- **KV cache `q8_0`** as the default. `q4_0` quarters KV memory with ≤1 % speed
  cost, **but collapses models with ≤4 KV heads** (e.g. Qwen2.5 small models —
  perplexity up 3–600×). Check `attention.head_count_kv` in the GGUF; use `q4_0`
  only for models with ≥8 KV heads.
- Interactive ceiling ≈ **32K–64K** filled context (64K TTFT = 5–12 min).
  Beware Ollama silently truncating to a model's native window
  (check `prompt_eval_count`).

### 10.5 Bare-metal reference setup (Fedora)

```bash
# Build llama.cpp with Vulkan
sudo dnf install -y git cmake gcc-c++ vulkan-headers vulkan-loader-devel glslc
git clone https://github.com/ggml-org/llama.cpp && cd llama.cpp
cmake -B build -DGGML_VULKAN=ON -DGGML_NATIVE=ON
cmake --build build -j"$(nproc)"

# Benchmark (run after every tuning step)
./build/bin/llama-bench -m model.gguf -ngl 99 -fa 1 -p 512 -n 128

# Serve
./build/bin/llama-server -m model.gguf -ngl 99 -fa on \
  -c 32768 --cache-type-k q8_0 --cache-type-v q8_0 \
  --host 0.0.0.0 --port 8080
```

Ollama alternative (systemd override):

```ini
# /etc/systemd/system/ollama.service.d/override.conf
[Service]
Environment=OLLAMA_VULKAN=1
Environment=OLLAMA_FLASH_ATTENTION=1
Environment=OLLAMA_KV_CACHE_TYPE=q8_0
Environment=OLLAMA_CONTEXT_LENGTH=32768
Environment=OLLAMA_MAX_LOADED_MODELS=1
Environment=OLLAMA_KEEP_ALIVE=30m
OOMScoreAdjust=-1000
```

Other workloads that work via Vulkan: `whisper.cpp` (speech-to-text),
`stable-diffusion.cpp` (FLUX.2-klein-9B at 512×512 in 4 steps).

---

## 11. Kubernetes (k3s) on the BC-250

### 11.1 Design choices

- **k3s single node** (or one control-plane BC-250 + more BC-250 agents).
  Full kubeadm Kubernetes wastes memory you need for models.
- **One inference pod per board.** GPU memory is the shared pool; there is no
  real GPU partitioning.
- **Don't use the AMD GPU device plugin** — it expects ROCm/KFD. Expose
  `/dev/dri/renderD128` with **[squat/generic-device-plugin](https://github.com/squat/generic-device-plugin)**
  and use Vulkan containers.
- ⚠️ GTT/TTM allocations are kernel memory and are likely **not charged to the
  pod's memory cgroup** *(inferred from how TTM allocations work; not verified on
  this board)*. Pod `limits.memory` won't stop a model from eating the shared
  pool — rely on kubelet reservations and one-model-per-node instead.

### 11.2 Install k3s on Fedora with memory reservations

```bash
sudo mkdir -p /etc/rancher/k3s
sudo tee /etc/rancher/k3s/config.yaml <<'EOF'
write-kubeconfig-mode: "0644"
disable:
  - traefik            # add back if you want ingress
kubelet-arg:
  - "system-reserved=cpu=500m,memory=1Gi"
  - "kube-reserved=cpu=250m,memory=512Mi"
  - "eviction-hard=memory.available<500Mi"
EOF
curl -sfL https://get.k3s.io | sh -     # installs k3s-selinux on Fedora
sudo systemctl disable --now firewalld  # or open 6443/10250/8472 etc.
kubectl get nodes
```

Expect k3s + system to use ~1–1.5 GB, leaving ~12–13 GiB for the model.

### 11.3 Expose the GPU

```yaml
# generic-device-plugin.yaml
apiVersion: apps/v1
kind: DaemonSet
metadata:
  name: generic-device-plugin
  namespace: kube-system
spec:
  selector:
    matchLabels: {app: generic-device-plugin}
  template:
    metadata:
      labels: {app: generic-device-plugin}
    spec:
      priorityClassName: system-node-critical
      tolerations:
        - operator: Exists
      containers:
        - name: generic-device-plugin
          image: squat/generic-device-plugin
          args:
            - --device
            - |
              name: gpu
              groups:
                - count: 1
                  paths:
                    - path: /dev/dri/renderD128
          securityContext:
            privileged: true
          volumeMounts:
            - {name: device-plugin, mountPath: /var/lib/kubelet/device-plugins}
            - {name: dev, mountPath: /dev}
      volumes:
        - {name: device-plugin, hostPath: {path: /var/lib/kubelet/device-plugins}}
        - {name: dev, hostPath: {path: /dev}}
```

The node then advertises `squat.ai/gpu: 1`.

### 11.4 llama-server (Vulkan) deployment

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: llama-server
spec:
  replicas: 1
  strategy: {type: Recreate}          # never two models on one board
  selector:
    matchLabels: {app: llama-server}
  template:
    metadata:
      labels: {app: llama-server}
    spec:
      containers:
        - name: llama
          image: ghcr.io/ggml-org/llama.cpp:server-vulkan   # Ubuntu 26.04 base → Mesa 25+
          args:
            - -m
            - /models/model.gguf
            - -ngl
            - "99"
            - -fa
            - "on"
            - -c
            - "32768"
            - --cache-type-k
            - q8_0
            - --cache-type-v
            - q8_0
            - --host
            - 0.0.0.0
            - --port
            - "8080"
          ports:
            - containerPort: 8080
          resources:
            requests: {cpu: "2", memory: 1Gi}
            limits: {squat.ai/gpu: 1}
          volumeMounts:
            - {name: models, mountPath: /models}
          readinessProbe:
            httpGet: {path: /health, port: 8080}
            periodSeconds: 10
            failureThreshold: 60   # big models load slowly from PCIe 2.0 NVMe
      volumes:
        - name: models
          hostPath: {path: /var/lib/models, type: Directory}
---
apiVersion: v1
kind: Service
metadata:
  name: llama-server
spec:
  selector: {app: llama-server}
  ports:
    - {port: 8080, targetPort: 8080}
```

Check the container sees the GPU (and that its Mesa is ≥ 25.1):

```bash
kubectl exec deploy/llama-server -- sh -c 'ls -l /dev/dri; ls /usr/share/vulkan/icd.d'
kubectl logs deploy/llama-server | grep -i -E 'vulkan|gfx1013|BC-250'
```

Front it with Open WebUI (or any OpenAI-compatible client) at
`http://llama-server:8080/v1`.

### 11.5 Multi-board cluster notes

- Label nodes by role: `kubectl label node bc250-1 role=inference`.
- GbE limits llama.cpp RPC tensor-splitting across boards — better to run
  **different models on different boards** and route by model name.
- Keep models on each node's local NVMe (hostPath / local-path-provisioner);
  NFS model loading over 1 GbE is slow.
- No KubeVirt GPU passthrough (IOMMU broken).

---

## 12. Verification and monitoring cheat sheet

```bash
uname -r                                                     # kernel not in broken ranges
vulkaninfo --summary | grep -E 'deviceName|driverName'       # RADV GFX1013
systemctl status cyan-skillfish-governor-smu                 # governor running
cat /sys/class/drm/card*/device/pp_dpm_sclk                  # current GPU clock (*)
cat /sys/module/ttm/parameters/pages_limit                   # 4194304
cat /sys/class/drm/card*/device/mem_info_vram_total          # carve-out size
cat /sys/class/drm/card*/device/mem_info_gtt_total           # ~16 GiB
sudo dmesg | grep active_cu_number                           # 24 or 40
nproc                                                        # 12 or 16 threads
sensors                                                      # temps (nct6683)
free -h; swapon --show
```

Notes:

- `gpu_busy_percent` is broken on this board (the "MangoHud 655 %" bug); the
  SMU governor's `fix-metrics = true` patches it. Use the clock level as a load proxy.
- Card may be `card0` or `card1` — check `ls /sys/class/drm/`.
- Telemetry dashboards: `onlinermm/BC250-Telemetry`,
  `movacx/bc250-control-center`.

---

## 13. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Black screen / `amdgpu_discovery_init failed` | Broken kernel range | Boot 6.18 LTS / 6.12 LTS; versionlock |
| `llvmpipe` renderer | Mesa < 25.1 or amdgpu not loaded | Update Mesa; remove `nomodeset` |
| GPU stuck at 1500 MHz | Governor not running | `systemctl enable --now cyan-skillfish-governor-smu` |
| 14B model loads, then HTTP 500 / OOM | TTM `pages_limit` too low | §8.2; verify live value; check `tmpfiles.d` |
| Big MoE "only works at short context" | Silent 12 GiB TTM cap | Same as above |
| Random hard freezes under load | Heat or too little voltage | Check temps first; then lower max freq; then +25 mV top point |
| Black screen after GPU crash, SSH works | Governor writing during GPU reset | Stable V/F settings; stop governor for crash-prone tests |
| Display crash with 512 MB split (desktop use) | Framebuffers must live in the carve-out | Use 1–4 GB split on desktops; headless is fine at 512 MB |
| Boot issues / random crashes | IOMMU enabled | Disable IOMMU in BIOS; never `amd_iommu=on` |
| Wrong/garbled LLM output after 40 CU | Defective unlocked CUs | Run per-WGP health test; mask bad WGPs or revert |
| Bootloop after core unlock | Auto-reboot scripts | Power off (cold boot reverts to 6 cores); never auto-reboot from the unlock |

---

## 14. Sources

- mothenjoyer69 — bc250-documentation (hardware, pinouts, original setup):
  <https://github.com/mothenjoyer69/bc250-documentation>
- elektricM — community docs (distros, kernel, governor, unlocks; Mar 2026+):
  <https://elektricm.github.io/amd-bc250-docs/>
- akandr — AI server guide and benchmarks (Fedora 43, Vulkan, 40 CU A/B, paper):
  <https://github.com/akandr/bc250> · ROCm work: <https://github.com/akandr/bc250-rocm>
- filippor — cyan-skillfish-governor (SMU/TT): <https://github.com/filippor/cyan-skillfish-governor>
- oberon-governor: <https://gitlab.com/mothenjoyer69/oberon-governor>
- TuxThePenguin0 — BIOS images: <https://gitlab.com/TuxThePenguin0/bc250-bios>
- fanoush — VRAM split from Linux: <https://github.com/fanoush/bc250_memcfg>
- duggasco — 40-CU unlock: <https://github.com/duggasco/bc250-40cu-unlock>
- WinnieLV — runtime CU manager: <https://github.com/WinnieLV/bc250-cu-live-manager>
- GabriWar — 8-core unlock: <https://github.com/GabriWar/bc250-core-cu-unlock>
- bc250-collective — ACPI fix, SMU OC: <https://github.com/bc250-collective>
- MastaG — CachyOS kernels/Mesa/ROCm for BC-250: <https://github.com/MastaG/linux-cachyos-bc250>
- DryhoppedIPA — GFX1013 async-compute fix: <https://github.com/DryhoppedIPA/bc250-gfx1013-fix>
- llama.cpp HIP gfx1013 PR (merged 2026-11-16): <https://github.com/ggml-org/llama.cpp/pull/32236>
- squat — generic-device-plugin: <https://github.com/squat/generic-device-plugin>
- NoCrash (Wojciech) — BC250 Essentials Shopping List (PSU, cooling, paste/pads,
  SSD, peripherals): <https://www.patreon.com/nocrash/posts/bc250-essentials-170549005>
- Community Discord: <https://discord.gg/8eZfFWhczz>
