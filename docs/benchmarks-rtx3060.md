# RTX 3060 12 GB Benchmark Report

- **Host:** `llm-node-01` (`192.0.2.20`) — NVIDIA GeForce RTX 3060 12 GB (170 W TDP, CUDA 13.5 / driver 620-open), 16 vCPU, 42 GiB RAM, 700 GB NVMe (`/opt/llm-models`), zero Docker on GPU node.
- **Monitoring Stack (`obs-host` (`192.0.2.10`)):** Elastic Stack 9.2.3 (Elasticsearch + Kibana + Logstash + Metricbeat + OTel Collector) + Prometheus + Grafana + Alertmanager.
- **Controlled Window (UTC):** `2026-12-31T22:03:01Z` → `2026-12-31T22:42:47Z` (50 runs in 7 phases). About 10 minutes of this window were inference; the rest was restarts and a 20-minute pause after the Phase 2B crash.

---

## 1. Master Comparison Table (All 7 Controlled Phases)

| Phase | Configuration / Tweak | n | Decode Median (tok/s) | Prefill Median (tok/s) | Avg GPU Util (%) | Avg Mem Ctrl (%) | Max VRAM (MiB) | Max Power (W) | Max Temp (°C) | SW Power Cap Hits | Max Host Load1 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **1. Thermal Soak (Optimized MoE)** | `Qwen4-35B-A3B`, `-c 65536`, `q8_0`, `-fa on`, `--moe-cache-fit` (41% GPU cache) | 12 | **71.07** | 121.84 | 91.4% | 72.5% | 10,877 | 143.6 W | 66.8°C | **0** | 1.52 |
| **2A. Context Scaling (2K→56K, Optimized)** | `q8_0` KV + `-fa on` (`-c 65536`) | 5 | **66.76** | **1,926.36** | 93.8% | 71.4% | 11,389 | 153.4 W | 67.9°C | 10 | 1.45 |
| **2B. Context Scaling (`f16` + `-fa off`)** | `f16` KV + `-fa off` (`-c 65536`) | 3+OOM | **50.67** (41.3 @ 16K) | 874.17 | — | — | **11,909 (OOM)** | — | — | — | — |
| **3. Naive Offload (`--cpu-moe`)** | All MoE experts forced to CPU RAM (no GPU MoE cache) | 4 | **12.86** | 51.06 | **12.2%** | **9.8%** | 3,525 | **49.7 W** | 56.3°C | 0 | **13.50** |
| **4. Concurrency (`--parallel 4`)** | 4 slots (`16K/slot`), `c=1 / c=4 / c=6` (2 queued) | 11 | **35.10/slot** (**129.5 agg**) | 61.46 | 86.1% | 59.8% | 10,967 | 148.8 W | 66.4°C | 0 | 9.24 |
| **5A. Context Allocation (`-c 16K`)** | `280 MiB` KV → **`6,005 MiB` GPU MoE cache (45%)** | 4 | **72.38** | 125.51 | 87.4% | 68.8% | 10,881 | 140.9 W | 62.9°C | 0 | 3.78 |
| **5B. Context Allocation (`-c 128K`)** | `1,768 MiB` KV → **`4,034 MiB` GPU MoE cache (35%)** | 4 | **69.70** | 107.99 | 88.9% | 68.8% | 10,783 | 137.2 W | 63.0°C | 0 | 2.08 |
| **6. Dense 7B (100% VRAM)** | `Qwen2.5-7B-Instruct-Q4_K_M` (`-c 32768`, `-ngl 99`) | 5 | **66.22** | 1,077.70 | 88.0% | **88.3%** | 5,391 | **170.2 W** | **68.6°C** | **11** | 1.43 |
| **7. Live Game Generation (`Elastic Stack Defender`)** | Restored optimal `Qwen4-35B-A3B 64K` (3,200 tok in 47.2s) | 1 | **69.18** | — | — | — | 10,859 | — | — | — | — |

---

## 2. Deep-Dive A/B Findings (Actionable Engineering Tweaks)

### Tweak 1: KV Cache Quantization (`-ctk q8_0 -ctv q8_0`) + Flash Attention (`-fa on`)
Equivalent synthetic prompts generated from the same template at comparable context lengths on our RTX 3060 12 GB (`Qwen4-35B-A3B`):

| Prompt Size (tokens) | `q8_0 + -fa on` Prefill | `q8_0 + -fa on` Decode | `q8_0 + -fa on` TTFT | `f16 + -fa off` Prefill | `f16 + -fa off` Decode | `f16 + -fa off` TTFT | Impact |
|---:|---:|---:|---:|---:|---:|---:|---|
| ~2K (`1,962` / `2,025`) | **1,295.0 tok/s** | **66.95 tok/s** | **1.55 s** | 778.9 tok/s | 60.63 tok/s | 2.62 s | +66% prefill, +10% decode |
| ~8K (`7,938` / `8,050`) | **2,014.2 tok/s** | **66.76 tok/s** | **3.99 s** | 913.2 tok/s | 50.67 tok/s | 8.91 s | **2.2× prefill, +32% decode** |
| ~16K (`16,153` / `16,376`) | **1,981.9 tok/s** | **66.77 tok/s** | **8.23 s** | 874.2 tok/s | 41.26 tok/s | 18.83 s | **2.3× prefill, +62% decode** |
| ~32K (`32,359`) | **1,926.4 tok/s** | **64.64 tok/s** | **16.99 s** | **CUDA OOM CRASH** | **CRASH** | none (client gave up after 300 s) | `f16 + -fa off` hit **11,909 MiB (96.9% VRAM)** and crashed in `server_context_impl::decode` |
| ~56K (`56,668`) | **1,860.7 tok/s** | **63.33 tok/s** | **30.66 s** | Unreachable | — | — | Only -5.4% decode degradation across a **28× context jump** |

### Tweak 2: Context Window Allocation (`-c 16K` vs `-c 64K` vs `-c 128K`) on 12 GB VRAM
With `--moe-cache-fit`, every MiB allocated to the KV cache buffer directly trades off against hot MoE experts cached in VRAM:

| Server Context (`-c`) | KV Context Buffer | Compute Buffer | GPU MoE Cache | Expert Weights That Fit | Median Decode |
|---:|---:|---:|---:|---:|---:|
| **`-c 16384` (16K)** | 280 MiB | 2,409 MiB | **6,005 MiB** | **45%** | **72.38 tok/s** |
| **`-c 65536` (64K)** | 918 MiB | 2,409 MiB | **5,367 MiB** | **41%** | **71.07 tok/s** (12 runs; 69.60 on the four prompts used in the other rows) |
| **`-c 131072` (128K)** | 1,768 MiB | 2,892 MiB | **4,034 MiB** | **35%** | **69.70 tok/s** |

### Tweak 3: Recognizing CPU/PCIe Offload Starvation (`--cpu-moe` vs `--moe-cache-fit`)
- Forcing MoE experts strictly to host RAM (`--cpu-moe`) collapsed decode from **71.07 → 12.86 tok/s (-5.5×)**.
- **Dashboard Diagnostic Signature:** GPU Compute dropped to **12.2%**, GPU Power dropped to **49.7 W**, VRAM fell to **3,525 MiB**, while Host `node_load1` exploded from **1.52 → 13.50**.
- **Bonus Real-World Incident — Silent GPU Fallback:** A missing `cudart` path in `LD_LIBRARY_PATH` caused `llama-server` to boot cleanly (`HTTP 200 /health`) while silently falling back to CPU-only (**3.56 tok/s**, `VRAM = 1 MiB`, `GPU Util = 0%`). HTTP healthchecks stayed green; only GPU + Elastic observability exposed the 20× collapse immediately.

### Tweak 4: Concurrency Scaling (`--parallel 4` — Subagents / Small Team)
- `c=1` single user on `--parallel 4`: **71.48 tok/s** decode (`63.69 tok/s` end-to-end wall-clock for 400 tokens in `6.28 s`, TTFT `0.67 s`).
- `c=4` simultaneous requests: **129.5 tok/s aggregate wall-clock throughput** (**+81% vs. single-slot decode, +103% vs. single-request end-to-end wall-clock**), `35.1 tok/s` per-slot median, `13.9 s` wall time.
- `c=6` burst (4 active + 2 deferred): **118.2 tok/s aggregate**, `requests_deferred = 2`, max TTFT spikes to **12.86 s** — proving why `requests_deferred` is the primary capacity-planning alert metric.

### Tweak 5: Dense 7B vs. 35B-A3B MoE on Short Prompts
- `Qwen2.5-7B` (Dense, 4.4 GiB, 100% VRAM): **66.22 tok/s**, `88.3%` avg memory controller saturation, hits **170.16 W** TDP with **`sw_power_cap=1` across 11 consecutive 3-second polling samples** (`68.6°C`).
- `Qwen4-35B-A3B` (MoE, 33.5 GiB, 3B active params, `--moe-cache-fit`): **71.07 tok/s** (+7.3%, or +4.8% on the same five prompts), **143.6 W max** (27 W less), **0 `sw_power_cap` samples** (`66.8°C`). On the 2K–56K prompts of Phase 2A the same model reached 153.4 W with 10 `sw_power_cap` samples.

---

## 3. Observer Effect — Monitoring Cost on the GPU Node (`llm-node-01` (`192.0.2.20`))

| Component | Port | Metrics / Role | Resident RAM (RSS) | CPU % | Binary / Package Footprint |
|---|---:|---|---:|---:|---|
| **`nvidia_gpu_exporter`** | `:9835` | GPU metrics incl. `sw_power_cap`, clocks, fan | **24.6 MB** | **0.2%** | **14 MB** static Go binary |
| **`rsyslogd`** | push TCP | Zero-credential shipping to Logstash + OTel | **5.8 MB** | **0.0%** | Built-in OS daemon |
| **`prometheus-node-exporter`** | `:9100` | Host CPU, RAM, load, PCIe/disk/network | **25.4 MB** | **1.4%** | Built-in apt package |
| **`dcgm-exporter` + `nv-hostengine`** | `:9400` | GPU metrics, no `PROF_*` on GeForce RTX, 30 s collection interval by default | **575.3 MB** (`535.4 + 39.9 MB`) | **1.4%** | **62 MB** binary + **~4.2 GB** DCGM/CUDA packages |

**Bottom line:** Running `nvidia_gpu_exporter` + `rsyslogd` + `node_exporter` natively on `llm-node-01` (`192.0.2.20`) uses **~56 MB RAM total** and zero Docker / zero Elasticsearch credentials on the GPU host, **10× lighter** than `dcgm-exporter` alone.
