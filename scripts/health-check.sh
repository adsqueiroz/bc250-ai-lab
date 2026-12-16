#!/usr/bin/env bash
# health-check.sh — verify every BC-250 tuning item. Read-only. Exit code = number of FAILs.
#   ./scripts/health-check.sh            (some checks need sudo for dmesg)
set -uo pipefail

EXPECT_TTM=4194304
EXPECT_GOV_MAX=1500
fails=0; warns=0
ok()   { printf '  \033[32m✓\033[0m %-28s %s\n' "$1" "$2"; }
warn() { printf '  \033[33m!\033[0m %-28s %s\n' "$1" "$2"; warns=$((warns+1)); }
fail() { printf '  \033[31m✗\033[0m %-28s %s\n' "$1" "$2"; fails=$((fails+1)); }
section() { printf '\n\033[1m%s\033[0m\n' "$1"; }
card() { for d in /sys/class/drm/card*/device; do [[ -e "$d/mem_info_gtt_total" ]] && { echo "$d"; return; }; done; }
DEV="$(card)"
dmesg_cmd() { dmesg 2>/dev/null || sudo -n dmesg 2>/dev/null || journalctl -k -b 0 --no-pager 2>/dev/null; }

section "Platform"
k="$(uname -r)"; kv="${k%%-*}"
case "$kv" in 6.15.[0-6]|6.17.8|6.17.9|6.17.10) fail "kernel" "$k (BROKEN range)";; *) ok "kernel" "$k";; esac
grep -q amd_iommu=on /proc/cmdline && fail "IOMMU" "amd_iommu=on set (broken on BC-250)" || ok "IOMMU" "not forced on"
if command -v dnf >/dev/null && dnf versionlock list 2>/dev/null | grep -q kernel; then ok "kernel pinned" "versionlock active"; else warn "kernel pinned" "no versionlock (auto-update risk)"; fi
systemctl get-default | grep -q multi-user && ok "headless" "multi-user.target" || warn "headless" "$(systemctl get-default)"

section "GPU / Mesa"
if v="$(vulkaninfo --summary 2>/dev/null)"; then
  echo "$v" | grep -q GFX1013 && ok "Vulkan device" "$(echo "$v" | grep -m1 deviceName | sed 's/.*= //')" || fail "Vulkan device" "GFX1013 not found (llvmpipe?)"
  echo "$v" | grep -m1 driverInfo | sed 's/.*= /mesa /' | { read -r m; ok "Mesa" "$m"; }
else fail "Vulkan" "vulkaninfo missing or failed"; fi
cu="$(dmesg_cmd | grep -o 'active_cu_number [0-9]*' | tail -n1 | awk '{print $2}')"
case "$cu" in 40) ok "compute units" "40 (unlocked)";; 24) warn "compute units" "24 (stock)";; "") warn "compute units" "unknown (need sudo for dmesg)";; *) warn "compute units" "$cu (partial mask)";; esac

section "Memory"
tl="$(cat /sys/module/ttm/parameters/pages_limit 2>/dev/null || echo 0)"
[[ "$tl" == "$EXPECT_TTM" ]] && ok "ttm.pages_limit" "$tl (16 GiB)" || fail "ttm.pages_limit" "$tl (expected $EXPECT_TTM) — check tmpfiles.d overrides"
if [[ -n "$DEV" ]]; then
  g=$(( $(cat "$DEV/mem_info_gtt_total") / 1024 / 1024 ))
  (( g >= 15000 )) && ok "GTT total" "${g} MiB" || fail "GTT total" "${g} MiB (expected ~16384)"
  vr=$(( $(cat "$DEV/mem_info_vram_total") / 1024 / 1024 ))
  (( vr <= 1024 )) && ok "VRAM carve-out" "${vr} MiB" || warn "VRAM carve-out" "${vr} MiB (512 recommended for compute)"
  gu=$(( $(cat "$DEV/mem_info_gtt_used") / 1024 / 1024 )); ok "GTT used now" "${gu} MiB"
fi
grep -q 'amdgpu.gttsize' /proc/cmdline && warn "amdgpu.gttsize" "deprecated arg present; remove it" || ok "amdgpu.gttsize" "absent"
s="$(swapon --show=NAME,SIZE --noheadings | tr '\n' ' ')"; [[ -n "$s" ]] && ok "swap" "$s" || warn "swap" "none"

section "Clocks / power"
systemctl is-active -q cyan-skillfish-governor-smu && ok "GPU governor" "cyan-skillfish-governor-smu active" || fail "GPU governor" "not active (GPU stuck at 1500 MHz, higher idle W)"
gm="$(busctl --system get-property com.cyanskillfish.Governor /com/cyanskillfish/Governor/Range/Current com.cyanskillfish.Governor.Range Max 2>/dev/null | awk '{print $2}')"
[[ -n "$gm" ]] && { [[ "$gm" == "$EXPECT_GOV_MAX" ]] && ok "governor max" "${gm} MHz" || warn "governor max" "${gm} MHz (profile expects $EXPECT_GOV_MAX)"; }
[[ -n "$DEV" && -r "$DEV/pp_dpm_sclk" ]] && ok "GPU clock now" "$(grep '\*' "$DEV/pp_dpm_sclk" | tr -s ' ')"
if [[ -r /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor ]]; then
  ok "CPU cpufreq" "$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor) (ACPI P-states present)"
else warn "CPU cpufreq" "absent — ACPI fix not loaded"; fi
ls /sys/devices/system/cpu/cpu0/cpuidle/state2 >/dev/null 2>&1 && ok "CPU C-states" "C2+ available" || warn "CPU C-states" "missing — ACPI fix not loaded"
ok "CPU threads" "$(nproc)"

section "Thermals / fans"
for h in /sys/class/hwmon/hwmon*; do
  n="$(cat "$h/name")"
  case "$n" in
    amdgpu)  t=$(( $(cat "$h/temp1_input" 2>/dev/null || echo 0) / 1000 )); (( t < 85 )) && ok "GPU edge" "${t} °C" || warn "GPU edge" "${t} °C (≥85 throttles)";;
    k10temp) t=$(( $(cat "$h/temp1_input" 2>/dev/null || echo 0) / 1000 )); (( t < 90 )) && ok "CPU Tctl" "${t} °C" || warn "CPU Tctl" "${t} °C";;
  esac
done
lsmod | grep -q '^nct6687' && ok "nct6687 driver" "loaded" || warn "nct6687 driver" "not loaded (no PWM control)"
systemctl is-active -q bc250-fancurve && ok "fan daemon" "bc250-fancurve active" || warn "fan daemon" "inactive (firmware curve only)"

section "Kubernetes"
if command -v k3s >/dev/null; then
  systemctl is-active -q k3s && ok "k3s" "active" || fail "k3s" "inactive"
  gpu="$(k3s kubectl get nodes -o jsonpath='{.items[0].status.allocatable.squat\.ai/gpu}' 2>/dev/null)"
  [[ "$gpu" == 1 ]] && ok "GPU resource" "squat.ai/gpu=1" || warn "GPU resource" "not advertised (device plugin?)"
  if k3s kubectl -n ai get deploy llama-server >/dev/null 2>&1; then
    r="$(k3s kubectl -n ai get deploy llama-server -o jsonpath='{.status.readyReplicas}')"
    [[ "$r" == 1 ]] && ok "llama-server" "ready" || warn "llama-server" "not ready"
  fi
else warn "k3s" "not installed"; fi

printf '\nResult: %d fail(s), %d warning(s)\n' "$fails" "$warns"
exit "$fails"
