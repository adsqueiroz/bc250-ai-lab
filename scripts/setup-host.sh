#!/usr/bin/env bash
# setup-host.sh — phased, idempotent host setup for a BC-250 AI/k8s node.
# Target: Fedora 43 Server (headless). Run from the repository root as root.
#
#   sudo ./scripts/setup-host.sh list                 # show phases
#   sudo ./scripts/setup-host.sh <phase> [<phase>...] # run selected phases
#   sudo ./scripts/setup-host.sh base                 # all safe phases in order
#   add --yes to skip confirmations
#
# Nothing here reboots the machine. Phases that need a reboot say so at the end.
# Every phase is safe to re-run.

set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ETC="$REPO/host/etc"
SRC=/opt/bc250-src
TTM_PAGES=4194304          # 16 GiB of 4 KiB pages (= GiB * 262144)
SWAP_SIZE_G=16
ASSUME_YES=0
NEEDS_REBOOT=0

c_info()  { printf '\033[36m[info]\033[0m %s\n' "$*"; }
c_ok()    { printf '\033[32m[ ok ]\033[0m %s\n' "$*"; }
c_warn()  { printf '\033[33m[warn]\033[0m %s\n' "$*"; }
c_err()   { printf '\033[31m[fail]\033[0m %s\n' "$*" >&2; }
confirm() {
  [[ $ASSUME_YES == 1 ]] && return 0
  read -r -p "$1 [y/N] " a; [[ "$a" =~ ^[Yy]$ ]]
}
need_root() { [[ $EUID -eq 0 ]] || { c_err "run as root (sudo)"; exit 1; }; }
clone_or_pull() { # url dir
  if [[ -d "$2/.git" ]]; then git -C "$2" pull --ff-only -q || true
  else git clone -q --depth 1 "$1" "$2"; fi
}

# ------------------------------------------------------------------------------
phase_preflight() {
  c_info "preflight checks"
  . /etc/os-release
  [[ "${ID:-}" == fedora ]] || c_warn "not Fedora (${ID:-?}); paths/commands assume Fedora 43"
  [[ "${VERSION_ID:-}" == 43 ]] || c_warn "Fedora ${VERSION_ID:-?} detected; this project targets 43"
  if lspci -n | grep -qi '1002:13fe'; then c_ok "BC-250 GPU (1002:13fe) present"
  else c_warn "PCI ID 1002:13fe not found — is this a BC-250?"; fi

  local k; k="$(uname -r | cut -d- -f1)"
  case "$k" in
    6.15.[0-6]|6.17.8|6.17.9|6.17.10) c_err "kernel $k is in a BROKEN range for BC-250"; exit 1 ;;
    *) c_ok "kernel $k not in known-broken ranges" ;;
  esac
  if grep -q 'amd_iommu=on' /proc/cmdline; then c_err "amd_iommu=on is set — IOMMU is broken on BC-250, remove it"; fi
  if grep -q 'nomodeset' /proc/cmdline; then c_warn "nomodeset is set — remove it after install (no GPU accel)"; fi
}

phase_packages() {
  c_info "installing base packages"
  dnf -y install git gcc gcc-c++ make cmake zstd cpio curl jq pciutils \
    kernel-devel-"$(uname -r)" dkms lm_sensors vulkan-tools mesa-vulkan-drivers \
    vulkan-headers vulkan-loader-devel glslc stress-ng python3-dnf-plugin-versionlock \
    radeontop btop
  local mesa; mesa="$(rpm -q --qf '%{VERSION}' mesa-vulkan-drivers)"
  if printf '25.1\n%s\n' "$mesa" | sort -V -C; then c_ok "mesa-vulkan-drivers $mesa (>= 25.1)"
  else c_err "mesa $mesa is older than 25.1 — gfx1013 unsupported"; fi
  vulkaninfo --summary 2>/dev/null | grep -E 'deviceName|driverName' || c_warn "vulkaninfo failed"
}

phase_kernel_pin() {
  c_info "pinning current kernel with dnf versionlock"
  dnf versionlock add kernel kernel-core kernel-modules kernel-modules-core kernel-devel >/dev/null
  dnf versionlock list | grep -i kernel || true
  c_ok "kernel pinned. Unpin to test a new one: dnf versionlock delete 'kernel*'"
}

phase_memsplit() {
  c_info "VRAM carve-out via bc250_memcfg (stored in CMOS, no BIOS flash)"
  local cur; cur="$(cat /sys/class/drm/card*/device/mem_info_vram_total 2>/dev/null | head -n1 || echo 0)"
  c_info "current carve-out: $(( cur / 1024 / 1024 )) MiB"
  if (( cur > 0 && cur <= 536870912 )); then c_ok "already ≤ 512 MiB"; return; fi
  confirm "Set UMA carve-out to 512 MB (takes effect after reboot)?" || return 0
  clone_or_pull https://github.com/fanoush/bc250_memcfg "$SRC/bc250_memcfg"
  make -C "$SRC/bc250_memcfg" >/dev/null
  "$SRC/bc250_memcfg/bc250memcfg" UMA_SIZE 512
  NEEDS_REBOOT=1
  c_ok "carve-out set to 512 MB (lost on CMOS clear — re-run this phase then)"
}

phase_cmdline() {
  c_info "kernel cmdline: TTM/GTT limit = $TTM_PAGES pages"
  grubby --update-kernel=ALL --remove-args="amdgpu.gttsize ttm.pages_limit ttm.page_pool_size" || true
  grubby --update-kernel=ALL --args="ttm.pages_limit=$TTM_PAGES ttm.page_pool_size=$TTM_PAGES"
  # single source of truth: make sure no tmpfiles/modprobe rule overrides it
  if grep -rqs 'pages_limit' /etc/tmpfiles.d /etc/modprobe.d; then
    c_warn "found other pages_limit settings (they can silently override the cmdline):"
    grep -rs 'pages_limit' /etc/tmpfiles.d /etc/modprobe.d || true
  fi
  NEEDS_REBOOT=1
  c_ok "cmdline updated: $(grubby --info=DEFAULT | grep ^args)"
}

phase_acpi() {
  c_info "ACPI SSDT override (C-states + P-states)"
  local repo=https://github.com/bc250-collective/bc250-acpi-fix
  if (( $(nproc) > 12 )); then
    repo=https://github.com/mendesrr/bc250-acpi-fix-updated-8c
    c_info "16 threads detected → using 8-core tables"
  fi
  clone_or_pull "$repo" "$SRC/acpi-fix"
  install -d /etc/dracut.conf.d/acpi
  rm -f /etc/dracut.conf.d/acpi/*.aml
  find "$SRC/acpi-fix" -maxdepth 2 -name 'SSDT-*.aml' -exec cp {} /etc/dracut.conf.d/acpi/ \;
  ls /etc/dracut.conf.d/acpi/
  cat > /etc/dracut.conf.d/99-bc250-acpi-override.conf <<'EOF'
acpi_override="yes"
acpi_table_dir="/etc/dracut.conf.d/acpi"
EOF
  dracut -f --regenerate-all
  NEEDS_REBOOT=1
  c_ok "ACPI tables staged in initramfs (verify after reboot: dmesg | grep SSDT)"
}

phase_governor() {
  c_info "GPU governor: cyan-skillfish-governor-smu (1000-1500 MHz profile)"
  for svc in oberon-governor cyan-skillfish-governor-tt; do
    systemctl disable --now "$svc" 2>/dev/null && c_warn "disabled conflicting $svc" || true
  done
  dnf -y copr enable filippor/bazzite
  dnf -y install cyan-skillfish-governor-smu
  install -D -m 0644 "$ETC/cyan-skillfish-governor-smu/config.toml" \
    /etc/cyan-skillfish-governor-smu/config.toml
  systemctl enable --now cyan-skillfish-governor-smu
  systemctl restart cyan-skillfish-governor-smu
  sleep 2
  systemctl --no-pager --lines=5 status cyan-skillfish-governor-smu || true
  c_ok "governor running; edit max in /etc/cyan-skillfish-governor-smu/config.toml"
}

phase_sensors() {
  c_info "Super I/O driver nct6687 (DKMS) for sensors + PWM control"
  clone_or_pull https://github.com/Fred78290/nct6687d "$SRC/nct6687d"
  make -C "$SRC/nct6687d" dkms/install
  install -D -m 0644 "$ETC/modprobe.d/bc250-sensors.conf" /etc/modprobe.d/bc250-sensors.conf
  echo nct6687 > /etc/modules-load.d/bc250-sensors.conf
  rmmod nct6683 2>/dev/null || true
  modprobe nct6687 force=true || c_warn "modprobe nct6687 failed — see host/etc/modprobe.d/bc250-sensors.conf (softdep i2c_i801)"
  sensors 2>/dev/null | head -n 40 || true
}

phase_fancurve() {
  c_info "installing bc250-fancurve daemon"
  install -m 0755 "$REPO/scripts/bc250-fancurve" /usr/local/bin/bc250-fancurve
  [[ -f /etc/bc250-fancurve.conf ]] || install -m 0644 "$ETC/bc250-fancurve.conf" /etc/bc250-fancurve.conf
  install -m 0644 "$ETC/systemd/system/bc250-fancurve.service" /etc/systemd/system/bc250-fancurve.service
  systemctl daemon-reload
  /usr/local/bin/bc250-fancurve --status || true
  c_warn "Map your fan header first:  sudo bc250-fancurve --identify"
  c_warn "then set PWM_CHANNELS in /etc/bc250-fancurve.conf"
  if confirm "PWM_CHANNELS already correct — enable the fan daemon now?"; then
    systemctl enable --now bc250-fancurve
    c_ok "bc250-fancurve enabled"
  fi
}

phase_swap() {
  c_info "NVMe swapfile ${SWAP_SIZE_G}G + small zram"
  local sf=/var/swap/swapfile
  if swapon --show=NAME --noheadings | grep -qx "$sf"; then c_ok "swapfile already active"
  else
    install -d -m 0700 /var/swap
    if [[ "$(stat -f -c %T /var/swap)" == btrfs ]]; then
      btrfs filesystem mkswapfile --size "${SWAP_SIZE_G}g" "$sf"
    else
      fallocate -l "${SWAP_SIZE_G}G" "$sf"; chmod 600 "$sf"; mkswap "$sf" >/dev/null
    fi
    grep -q "^$sf " /etc/fstab || echo "$sf none swap defaults,pri=10 0 0" >> /etc/fstab
    swapon -p 10 "$sf"
  fi
  install -D -m 0644 "$ETC/systemd/zram-generator.conf.d/bc250.conf" \
    /etc/systemd/zram-generator.conf.d/bc250.conf
  echo 'vm.swappiness = 10' > /etc/sysctl.d/90-bc250.conf
  sysctl -q --system
  swapon --show
}

phase_cpugov() {
  c_info "CPU frequency governor: performance (avoids LLM latency spikes)"
  echo 'w /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor - - - - performance' \
    > /etc/tmpfiles.d/bc250-cpu-governor.conf
  if ls /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor >/dev/null 2>&1; then
    systemd-tmpfiles --create /etc/tmpfiles.d/bc250-cpu-governor.conf
    c_ok "governor: $(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor)"
  else
    c_warn "no cpufreq yet — run the 'acpi' phase and reboot"
  fi
}

phase_headless() {
  c_info "headless: default to multi-user.target (frees ~1 GB)"
  systemctl set-default multi-user.target
}

phase_cu40() {
  c_warn "40-CU unlock rebuilds amdgpu out-of-tree; kernel updates revert it."
  c_warn "Afterwards run the per-WGP health test from the repo BEFORE trusting results."
  c_warn "The upstream 'enable' step writes modprobe config and REBOOTS the machine."
  confirm "Build and enable the 40-CU unlock now?" || return 0
  dnf -y install kernel-devel-"$(uname -r)" gcc make zstd curl
  clone_or_pull https://github.com/duggasco/bc250-40cu-unlock "$SRC/bc250-40cu-unlock"
  (cd "$SRC/bc250-40cu-unlock" && ./scripts/cu_map.sh || true)
  (cd "$SRC/bc250-40cu-unlock" && ./scripts/bc250-enable-40cu-fedora.sh build)
  (cd "$SRC/bc250-40cu-unlock" && ./scripts/bc250-enable-40cu-fedora.sh enable)
}

phase_k3s() {
  c_info "k3s single-node server"
  install -D -m 0644 "$ETC/rancher/k3s/config.yaml" /etc/rancher/k3s/config.yaml
  if systemctl is-active -q firewalld; then
    firewall-cmd -q --permanent --zone=trusted --add-source=10.42.0.0/16
    firewall-cmd -q --permanent --zone=trusted --add-source=10.43.0.0/16
    firewall-cmd -q --permanent --add-port=6443/tcp --add-port=10250/tcp \
      --add-port=8472/udp --add-port=30080/tcp --add-port=30808/tcp
    firewall-cmd -q --reload
    c_ok "firewalld rules added (pods, services, API, kubelet, flannel, NodePorts)"
  fi
  if ! command -v k3s >/dev/null; then
    curl -sfL https://get.k3s.io | sh -
  else
    c_ok "k3s already installed: $(k3s --version | head -n1)"
  fi
  install -d -m 0755 /var/lib/bc250/models
  k3s kubectl get nodes -o wide
  c_ok "kubeconfig: /etc/rancher/k3s/k3s.yaml — next: kubectl apply -k k8s/"
}

PHASES_BASE=(preflight packages kernel_pin memsplit cmdline acpi governor sensors fancurve swap cpugov headless)
PHASES_ALL=("${PHASES_BASE[@]}" cu40 k3s)

list() {
  cat <<EOF
Phases (run in this order):
  preflight   checks distro, PCI ID, kernel range, IOMMU/nomodeset
  packages    build tools, Vulkan tools, dkms, stress-ng, versionlock
  kernel_pin  dnf versionlock the running kernel
  memsplit    512 MB UMA carve-out via bc250_memcfg          (reboot)
  cmdline     ttm.pages_limit=$TTM_PAGES (16 GiB GTT)           (reboot)
  acpi        C-state/P-state SSDT override in initramfs      (reboot)
  governor    cyan-skillfish-governor-smu, 1000-1500 MHz
  sensors     nct6687 DKMS driver, block nct6683
  fancurve    bc250-fancurve daemon (run --identify first)
  swap        ${SWAP_SIZE_G}G NVMe swapfile, zram 2G, swappiness 10
  cpugov      CPU scaling_governor=performance
  headless    systemctl set-default multi-user.target
  cu40        40-CU unlock (kernel module; upstream script REBOOTS)
  k3s         k3s server + firewalld rules
Shortcuts: base = ${PHASES_BASE[*]}
EOF
}

main() {
  local args=()
  for a in "$@"; do
    case "$a" in --yes|-y) ASSUME_YES=1 ;; *) args+=("$a") ;; esac
  done
  [[ ${#args[@]} -eq 0 || "${args[0]}" == list ]] && { list; exit 0; }
  need_root
  mkdir -p "$SRC"
  local run=()
  for a in "${args[@]}"; do
    case "$a" in
      base) run+=("${PHASES_BASE[@]}") ;;
      all)  run+=("${PHASES_ALL[@]}") ;;
      *)    declare -F "phase_$a" >/dev/null || { c_err "unknown phase: $a"; list; exit 2; }
            run+=("$a") ;;
    esac
  done
  for p in "${run[@]}"; do
    printf '\n\033[1m=== %s ===\033[0m\n' "$p"
    "phase_$p"
  done
  echo
  if [[ $NEEDS_REBOOT == 1 ]]; then c_warn "Reboot required to apply boot-time changes: sudo systemctl reboot"; fi
  c_info "Verify with: ./scripts/health-check.sh"
}

main "$@"
