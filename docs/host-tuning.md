# Host tuning runbook (Fedora 43 Server)

Step-by-step companion to `scripts/setup-host.sh`. Each step lists **what**,
**why**, **how to verify**, and **how to undo**. Deeper background:
[bc250-performance-guide.md](bc250-performance-guide.md).

```mermaid
flowchart LR
  subgraph R1["Boot 1: install"]
    A[BIOS: IOMMU off<br/>steep fan curve<br/>AUTO_PWRON 1-2] --> B[Fedora 43 Server<br/>Basic Graphics Mode]
  end
  subgraph R2["Boot 2: base tuning"]
    C[preflight · packages<br/>kernel_pin] --> D[memsplit · cmdline · acpi]
    D --> E[governor · sensors · fancurve<br/>swap · cpugov · headless]
  end
  subgraph R3["Boot 3: verify + bench 24 CU"]
    F[health-check.sh] --> G[bench.sh --label 24cu]
  end
  subgraph R4["Boot 4: 40 CU"]
    H[cu40 phase] --> I[WGP health test] --> J[bench.sh --label 40cu]
  end
  subgraph R5["Platform"]
    K[k3s phase] --> L[kubectl apply -k k8s/] --> M[24 h soak]
  end
  B --> C
  E -->|reboot| F
  G --> H
  J --> K
```

---

## 0. BIOS (once)

| Setting | Value | Why |
|---|---|---|
| IOMMU | **Disabled** | Broken on BC-250 → crashes/black screens |
| Fan curve | Steep (≥60 % at 60 °C, 100 % at 75 °C) | Fallback if the fan daemon is not running |
| `AUTO_PWRON1` jumper | Pins **1-2** | Boots when power is applied (remote power-cycle via smart plug) |
| Secure Boot | Off (not supported) | Needed for DKMS / patched amdgpu modules |

No BIOS flash is needed: the memory split is set from Linux (`memsplit` phase).

## 1. Install Fedora 43 Server

- Boot the ISO → *Troubleshooting* → **Install in Basic Graphics Mode**.
- Minimal install, no desktop. XFS or Btrfs both fine (the swap phase handles both).
- After first boot make sure `nomodeset` is **not** on the kernel cmdline.
- Clone this repository to the node (e.g. `/opt/bc250-ai-lab`).

## 2. Base phases

```bash
sudo ./scripts/setup-host.sh base      # prompts before each risky step
sudo systemctl reboot
./scripts/health-check.sh
```

| Phase | What | Verify | Undo |
|---|---|---|---|
| `preflight` | Refuses broken kernels; warns on IOMMU/nomodeset | — | — |
| `packages` | Build tools, `vulkan-tools`, `dkms`, `stress-ng`, versionlock | `vulkaninfo --summary` → `RADV GFX1013` | `dnf remove …` |
| `kernel_pin` | `dnf versionlock` the running kernel | `dnf versionlock list` | `dnf versionlock delete 'kernel*'` |
| `memsplit` | UMA carve-out 512 MB (CMOS) | `cat /sys/class/drm/card*/device/mem_info_vram_total` | `bc250memcfg UMA_SIZE 8192` |
| `cmdline` | `ttm.pages_limit=4194304 ttm.page_pool_size=4194304` | `cat /sys/module/ttm/parameters/pages_limit` = 4194304 | `grubby --update-kernel=ALL --remove-args="ttm.pages_limit ttm.page_pool_size"` |
| `acpi` | C-state + P-state SSDTs in initramfs | `dmesg \| grep SSDT`; `ls /sys/devices/system/cpu/cpu0/cpuidle` | remove `/etc/dracut.conf.d/99-bc250-acpi-override.conf`, `dracut -f` |
| `governor` | `cyan-skillfish-governor-smu`, 1000–1500 MHz | `systemctl status cyan-skillfish-governor-smu` | `systemctl disable --now …` |
| `sensors` | `nct6687` DKMS, `nct6683` blocked | `sensors` shows fans | remove `/etc/modprobe.d/bc250-sensors.conf` |
| `fancurve` | Temperature → PWM daemon | `bc250-fancurve --status` | `systemctl disable --now bc250-fancurve` |
| `swap` | 16 G NVMe swap, zram 2 G, swappiness 10 | `swapon --show` | `swapoff`, remove fstab line |
| `cpugov` | `performance` governor | `cat …/scaling_governor` | remove `/etc/tmpfiles.d/bc250-cpu-governor.conf` |
| `headless` | `multi-user.target` | `systemctl get-default` | `systemctl set-default graphical.target` |

### Why the TTM value lives only on the kernel cmdline

`systemd-tmpfiles` runs *after* boot and silently overrides `modprobe.d` and
cmdline values — a stray `tmpfiles.d` entry once capped a board at 12 GiB and
made a 35B MoE look "short-context only". This project keeps **one** source of
truth (the cmdline) and `health-check.sh` reads the live value.

### Fan mapping (do this before enabling the daemon)

```bash
sudo bc250-fancurve --identify     # each PWM channel drops to 30 % for 8 s
sudoedit /etc/bc250-fancurve.conf  # set PWM_CHANNELS to the channel(s) that slowed your hub
sudo bc250-fancurve --dry-run      # see temp -> PWM mapping without writing
sudo systemctl enable --now bc250-fancurve
```

Safety model:

```mermaid
stateDiagram-v2
  [*] --> Firmware: boot (BIOS steep curve)
  Firmware --> Daemon: bc250-fancurve starts<br/>pwm_enable=1, watchdog lease 15 s
  Daemon --> Daemon: every 2 s: read max(GPU,CPU) temp<br/>write PWM, refresh lease
  Daemon --> Failsafe: no temperature readable
  Failsafe --> Daemon: sensor returns
  Daemon --> Firmware: SIGTERM/stop<br/>(pwm_enable=2)
  Daemon --> Firmware: daemon hangs/crashes<br/>(lease expires -> driver restores)
```

## 3. Baseline benchmark (24 CU)

Build llama.cpp on the host for benchmarks (pods use the container image):

```bash
sudo dnf install -y git cmake gcc-c++ vulkan-headers vulkan-loader-devel glslc
git clone https://github.com/ggml-org/llama.cpp /opt/llama.cpp
cmake -S /opt/llama.cpp -B /opt/llama.cpp/build -DGGML_VULKAN=ON -DGGML_NATIVE=ON
cmake --build /opt/llama.cpp/build -j"$(nproc)"
export LLAMA_BENCH=/opt/llama.cpp/build/bin/llama-bench

curl -L -o /var/lib/bc250/models/Qwen3.5-35B-A3B-UD-IQ2_M.gguf \
  https://huggingface.co/unsloth/Qwen3.5-35B-A3B-GGUF/resolve/main/Qwen3.5-35B-A3B-UD-IQ2_M.gguf
./scripts/bench.sh -m /var/lib/bc250/models/Qwen3.5-35B-A3B-UD-IQ2_M.gguf --label 24cu-1500
```

Expected: tg128 ≈ 55–60 tok/s, peak GPU edge < 80 °C.

## 4. 40-CU unlock

```bash
sudo ./scripts/setup-host.sh cu40      # builds patched amdgpu; upstream 'enable' reboots
sudo dmesg | grep active_cu_number      # → 40
```

Then **run the per-WGP health test** shipped in
`/opt/bc250-src/bc250-40cu-unlock` (see its README). Any WGP with errors →
mask it (runtime route: `WinnieLV/bc250-cu-live-manager`) or revert:

```bash
sudo rm /etc/modprobe.d/bc250-40cu.conf && sudo dracut -f && sudo systemctl reboot
```

Re-bench: `./scripts/bench.sh -m … --label 40cu-1500`. Expected tg128 ≈ 75–79
tok/s, pp512 ≈ +50–60 %, GPU edge ≤ 85 °C. If edge stays < 80 °C during a
1-hour soak, try `max = 1850` in the governor config and re-bench.

> Kernel updates replace `amdgpu.ko` and silently revert to 24 CU. Keep the
> kernel versionlocked; `health-check.sh` reports the CU count.

## 5. Optional: 8-core unlock

+27 % multithreaded CPU (more k8s CPU headroom). The method is in flux (some
sources now require patched SMU firmware) — read
[GabriWar/bc250-core-cu-unlock](https://github.com/GabriWar/bc250-core-cu-unlock)
first. Rules: stop the GPU governor before any SMN access; never let a script
auto-reboot; a cold boot reverts to 6 cores. Afterwards re-run the `acpi`
phase (it switches to the 16-thread tables automatically).

## 6. Tuning knobs and their effect on LLM performance

| Knob | Effect on decode (tok/s) | Effect on prefill | Heat |
|---|---|---|---|
| 40-CU unlock | **+32 %** median | **+50 %** | +15–30 W |
| GPU max 1500 → 2000 MHz | small (bandwidth-bound) | moderate | large; throttles at 40 CU |
| llama.cpp vs Ollama (MoE) | **2.4×** | — | — |
| KV q8_0 → q4_0 | ≤1 % faster, more context | — | — |
| Flash attention | needed for long context | — | — |
| CPU governor `performance` | removes latency spikes | small | +few W |
| `mitigations=off` | negligible for GPU decode | — | — (not used: k8s node) |
