#!/usr/bin/env bash
# bench.sh — llama-bench with thermal/clock logging, so every tuning step is measured.
#
#   ./scripts/bench.sh -m /var/lib/bc250/models/model.gguf             # one run
#   ./scripts/bench.sh -m model.gguf --label 40cu-1500mhz              # tag results
#   ./scripts/bench.sh -m model.gguf --soak 24h                         # loop until time is up
#
# Needs llama-bench (build: see docs/host-tuning.md §LLM) on PATH or LLAMA_BENCH=/path.
# Output: bench/results/<timestamp>-<label>/{bench.jsonl,telemetry.csv,summary.txt}
set -euo pipefail

MODEL=""; LABEL="run"; SOAK=""
LLAMA_BENCH="${LLAMA_BENCH:-llama-bench}"
while [[ $# -gt 0 ]]; do
  case "$1" in
    -m|--model) MODEL="$2"; shift 2 ;;
    --label)    LABEL="$2"; shift 2 ;;
    --soak)     SOAK="$2"; shift 2 ;;
    *) echo "unknown arg $1" >&2; exit 2 ;;
  esac
done
[[ -f "$MODEL" ]] || { echo "model not found: $MODEL" >&2; exit 2; }
command -v "$LLAMA_BENCH" >/dev/null || { echo "llama-bench not found (set LLAMA_BENCH=)" >&2; exit 2; }

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="$ROOT/bench/results/$(date +%Y%m%d-%H%M%S)-$LABEL"
mkdir -p "$OUT"

DEV=""; for d in /sys/class/drm/card*/device; do [[ -e "$d/pp_dpm_sclk" ]] && DEV="$d" && break; done
hw() { for h in /sys/class/hwmon/hwmon*; do [[ "$(cat "$h/name")" == "$1" ]] && { echo "$h"; return; }; done; }
GPU_H="$(hw amdgpu)"; CPU_H="$(hw k10temp)"; NCT_H="$(hw nct6687)"

# --- telemetry logger (1 Hz) ---
echo "ts,gpu_edge_c,cpu_tctl_c,gpu_sclk_mhz,gtt_used_mib,power_w,fan_rpm" > "$OUT/telemetry.csv"
(
  while true; do
    ge=$(( $(cat "$GPU_H/temp1_input" 2>/dev/null || echo 0) / 1000 ))
    ct=$(( $(cat "$CPU_H/temp1_input" 2>/dev/null || echo 0) / 1000 ))
    sc="$(grep '\*' "$DEV/pp_dpm_sclk" 2>/dev/null | grep -o '[0-9]*[Mm]hz' | tr -dc 0-9)"
    gu=$(( $(cat "$DEV/mem_info_gtt_used" 2>/dev/null || echo 0) / 1048576 ))
    pw="$(awk '{printf "%.1f", $1/1000000}' "$GPU_H/power1_average" 2>/dev/null || echo)"
    fr="$(cat "$NCT_H"/fan*_input 2>/dev/null | sort -n | tail -n1)"
    echo "$(date +%s),$ge,$ct,${sc:-},$gu,${pw:-},${fr:-}" >> "$OUT/telemetry.csv"
    sleep 1
  done
) &
LOGGER=$!
trap 'kill $LOGGER 2>/dev/null || true' EXIT

run_once() {
  "$LLAMA_BENCH" -m "$MODEL" -ngl 99 -fa 1 -p 512 -n 128 -r 3 -o jsonl >> "$OUT/bench.jsonl"
}

to_seconds() { case "$1" in *h) echo $(( ${1%h} * 3600 ));; *m) echo $(( ${1%m} * 60 ));; *) echo "$1";; esac; }

{ echo "label=$LABEL model=$(basename "$MODEL") kernel=$(uname -r) threads=$(nproc)"
  echo "governor_max=$(busctl --system get-property com.cyanskillfish.Governor /com/cyanskillfish/Governor/Range/Current com.cyanskillfish.Governor.Range Max 2>/dev/null | awk '{print $2}')"
} > "$OUT/summary.txt"

if [[ -n "$SOAK" ]]; then
  end=$(( $(date +%s) + $(to_seconds "$SOAK") )); i=0
  while (( $(date +%s) < end )); do i=$((i+1)); echo "soak iteration $i"; run_once; done
else
  run_once
fi

# --- summary ---
if command -v jq >/dev/null; then
  jq -r '"\(if .n_gen>0 then "tg"+(.n_gen|tostring) else "pp"+(.n_prompt|tostring) end)\t\(.avg_ts|.*100|round/100) tok/s"' \
    "$OUT/bench.jsonl" | sort | awk -F'\t' '{a[$1]=a[$1]" "$2} END{for(k in a) print k":"a[k]}' >> "$OUT/summary.txt"
fi
awk -F, 'NR>1{ if($2>g)g=$2; if($3>c)c=$3; s+=$4; n++ } END{printf "peak_gpu_edge=%s°C peak_cpu=%s°C mean_sclk=%.0fMHz samples=%d\n",g,c,(n?s/n:0),n}' \
  "$OUT/telemetry.csv" >> "$OUT/summary.txt"
cat "$OUT/summary.txt"
echo "results: $OUT"
