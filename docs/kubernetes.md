# Kubernetes on the BC-250 (k3s)

## 1. Install

```bash
sudo ./scripts/setup-host.sh k3s
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
kubectl apply -k k8s/
kubectl -n ai logs -f deploy/llama-server -c fetch-model   # first run downloads ~10.6 GiB
kubectl -n ai logs -f deploy/llama-server                  # look for "Vulkan" + "GFX1013"
```

Endpoints (replace `NODE` with the board's LAN IP):

| Service | URL |
|---|---|
| OpenAI-compatible API | `http://NODE:30808/v1` |
| llama-server web UI / metrics | `http://NODE:30808/` · `/metrics` |
| Open WebUI | `http://NODE:30080` |
| node-exporter | `http://NODE:9100/metrics` |

Smoke test:

```bash
curl -s http://NODE:30808/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"qwen3.5-35b-a3b","messages":[{"role":"user","content":"Say hi in 5 words"}]}' \
  | jq '.choices[0].message.content, .timings'
```

`timings.predicted_per_second` is your generation tok/s.

## 2. Design decisions

| Decision | Reason |
|---|---|
| k3s, embedded SQLite, `traefik` + `servicelb` disabled | Lowest memory footprint; NodePort is enough on a LAN |
| `generic-device-plugin` with `count: 1` on `/dev/dri/renderD128` | Vulkan needs only the render node; AMD's plugin needs ROCm/KFD |
| `llama-server` `replicas: 1`, `strategy: Recreate` | Two model processes would exhaust the shared 16 GB pool |
| No pod memory limit on llama-server | GTT is kernel memory, likely not charged to the cgroup *(verify)*; a limit adds OOM risk without protection |
| kubelet `system-reserved` / `kube-reserved` / `eviction-hard` | Keeps OS + k3s alive when the model is near the ceiling |
| Model on hostPath NVMe, fetched by an initContainer | 1 GbE + PCIe 2.0 x2: local disk is the fastest source; download once |
| Open WebUI prefers non-GPU nodes | Its ~0.6–1 GiB is better spent on KV cache |
| node-exporter with hwmon | Temperatures and fan RPM are the key health signals on this board |

## 3. Verifying GPU access inside the pod

```bash
kubectl describe node | grep -A3 -i 'allocatable' | grep squat     # squat.ai/gpu: 1
kubectl -n ai exec deploy/llama-server -- ls -l /dev/dri
kubectl -n ai logs deploy/llama-server | grep -iE 'vulkan|radv|gfx1013|offloaded'
```

The image is built on Ubuntu 26.04 (Mesa 25+, which supports gfx1013)
*(inferred from the upstream Dockerfile — confirm with the log line above)*. If
the log shows `llvmpipe` or no Vulkan device, the container's Mesa is too old:
build a custom image `FROM fedora:43` with `mesa-vulkan-drivers` and llama.cpp
built with `-DGGML_VULKAN=ON`.

## 4. Changing models

Edit `k8s/15-model-config.yaml`, then:

```bash
kubectl apply -k k8s/ && kubectl -n ai rollout restart deploy/llama-server
```

Memory rule of thumb: model file + KV + ~0.3 GiB graph must stay ≤ ~13 GiB on a
node that also runs k3s.

## 5. Operations

| Task | Command |
|---|---|
| Watch temps during load | `watch -n1 'sensors \| grep -E "edge\|Tctl\|fan"'` |
| Live GPU clock | `watch -n1 cat /sys/class/drm/card*/device/pp_dpm_sclk` |
| GPU memory in use | `cat /sys/class/drm/card*/device/mem_info_gtt_used` |
| Restart inference | `kubectl -n ai rollout restart deploy/llama-server` |
| Drain for maintenance | `kubectl drain bc250-01 --ignore-daemonsets` |
| Full health | `./scripts/health-check.sh` |

## 6. Adding more BC-250 blades

On each extra board: run the host phases (`base`, reboot, `cu40`), then join:

```bash
# on the server
sudo cat /var/lib/rancher/k3s/server/node-token
# on the new board
curl -sfL https://get.k3s.io | K3S_URL=https://bc250-01:6443 K3S_TOKEN=<token> \
  sh -s - agent --node-label bc250.io/gpu=gfx1013 --node-label bc250.io/role=inference \
  --kubelet-arg=system-reserved=cpu=500m,memory=1Gi --kubelet-arg=eviction-hard=memory.available<500Mi
```

Run **one model per board** (one Deployment + ConfigMap per model, each pinned
with a `nodeSelector` on `kubernetes.io/hostname`), and put a router (e.g.
LiteLLM, or Open WebUI with multiple OpenAI connections) in front. Avoid
llama.cpp RPC tensor-splitting across boards: 1 GbE is far slower than the
357 GB/s local memory.

## 7. Limits

- No KubeVirt / VFIO GPU passthrough (IOMMU broken).
- No hardware video encode/decode (no VCN firmware).
- No GPU sharing between pods; `count: 1` is deliberate.
