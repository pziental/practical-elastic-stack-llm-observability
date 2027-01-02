# Telemetry Collectors, GPU Exporters & LLM Engines — Design Comparison (ADR)

This document compares the supported component options in this repository so you can pick the combination that best fits your hardware, security model, and learning goals.

---

## 1. LLM Inference Engines

| Engine | Native `/metrics` (Prometheus) | Strengths | Best For |
|---|---|---|---|
| **`llama-server` (`llama.cpp`)** | Yes (`--metrics`, default `:8080/metrics`) | Lightweight, ideal for 8–16 GB VRAM consumer GPUs (GGUF Q4/Q5/Q6), explicit `--parallel` slots and KV cache telemetry | Single-GPU workstations, homelabs, predictable KV cache / CPU-offload demos |
| **`vLLM`** | Yes (default `:8000/metrics`) | Rich production metrics (TTFT, TPOT, running/waiting queue, KV cache usage, prefix cache hits) | High-concurrency serving, multi-GPU / Kubernetes production clusters |
| **`Ollama`** | Via proxy/exporter | Very fast local onboarding; logs easily collected by Filebeat / Elastic Agent | Quick developer workflows where log-centric monitoring is sufficient |

---

## 2. NVIDIA GPU Telemetry Exporters

| Exporter | Endpoint | Pros | Trade-offs |
|---|---|---|---|
| **NVIDIA `dcgm-exporter`** *(primary on datacenter GPUs)* | `:9400/metrics` | Industry standard (also used by NVIDIA GPU Operator on K8s); exposes XID errors, clock throttle reasons, SM/Mem clocks, power, thermals, VRAM | On consumer GeForce RTX GPUs, core `DCGM_FI_DEV_*` metrics generally work well, while profiling counters (`DCGM_FI_PROF_*`) may be restricted by driver policy — use our curated `rtx-counters.csv` |
| **`utkuozdemir/nvidia_gpu_exporter`** *(primary on GeForce RTX)* | `:9835/metrics` | Lightweight NVML / `nvidia-smi` wrapper; works reliably on virtually every GeForce RTX card | Fewer deep hardware diagnostic counters than full DCGM |

---

## 3. Telemetry Collection Layer (3 Options)

### Option 1: Elastic Agent + Elastic Fleet *(Kibana-First — Chapters 7 & 8)*
- **How it works:** Deploy Fleet Server alongside Elasticsearch/Kibana and configure integrations visually inside **Kibana → Management → Fleet**:
  - **Prometheus** integration (`collector` metricset with `use_types: true` and `rate_counters: true`),
  - **System** integration (host CPU/RAM/network),
  - **Custom Logs / Container Logs** (powered by Filebeat under Elastic Agent) for `llama-server`, `vLLM`, or `Ollama` logs — optionally linked to an Elasticsearch Ingest Pipeline or Logstash (Chapter 3).
- **Deployment modes:**
  - *Local Agent on GPU node:* full centralized management from Kibana.
  - *Central Remote-Pull Agent on Elastic host:* scrapes GPU node HTTP `/metrics` remotely and receives `syslog` TCP — **zero Elasticsearch credentials on the GPU node**.

### Option 2: Central OpenTelemetry Collector *(Cloud-Native & Zero-Credentials — Chapter 11)*
- **How it works:** A single `otelcol-contrib` container runs next to Elasticsearch 9:
  - **PULL metrics** via `prometheus` receiver (`llama-server`, `dcgm-exporter`, `node-exporter`),
  - **PUSH logs** via `syslog` TCP receiver (from Linux `rsyslog` or Docker `--log-driver=syslog`),
  - **EXPORT both** via the `elasticsearch` exporter in native `otel` mapping mode (Elastic 9 LogsDB & OTel metrics).
- **Why teams like it:** Minimal footprint on the GPU node (read-only HTTP exporters only), vendor-neutral OTel pipeline, seamless transition to Kubernetes.

### Option 3: Classic Beats + Logstash *(Chapters 3, 5 & 8)*
- **How it works:** `Metricbeat` (`module: prometheus` + `module: system`) for metrics, paired with `Filebeat` and/or `Logstash` for log transformation.
- **Why teams like it:** Fastest standalone test without running Fleet Server; great hands-on reference for classic Elastic Stack pipelines.

---

## Summary Comparison Matrix

| Criterion | Option 1: Elastic Agent + Fleet | Option 2: Central OTel Collector | Option 3: Metricbeat + Logstash |
|---|---|---|---|
| **Book Chapters** | Ch. 7, 8, 4 (plus Ch. 3 Ingest Pipeline) | Ch. 11, 4 | Ch. 5, 8, 3, 4 |
| **Visual UI Config in Kibana** | Yes (Agent Policies & Integrations) | No (YAML config) | No (YAML / Logstash conf) |
| **Zero ES Credentials on GPU Node** | Yes (in remote-pull mode) | Yes (native design) | Possible with remote Metricbeat |
| **Metrics + Logs in One Collector** | Yes | Yes | Separate Beats / Logstash |
| **Kubernetes Portability** | High (ECK Agent CRD) | Very High (OTel Operator / Helm) | High (DaemonSet / Helm) |

---

## Live Lab Field Notes (Validated on NVIDIA GeForce RTX 3060 12 GB)

Real-world validation on a consumer RTX 3060 12 GB (`llama.cpp` + Ubuntu Linux, native exporters with zero Docker on the GPU node) surfaced four high-signal lessons:

1. **`nvidia_gpu_exporter` vs. `dcgm-exporter` on Consumer GeForce RTX:**
   - NVIDIA disables hardware profiling counters (`DCGM_FI_PROF_*`) on GeForce RTX GPUs. `dcgm-exporter` 4.10 also collects every 30 s by default and used 575 MB RAM plus ~4.2 GB of DCGM/CUDA packages.
   - `utkuozdemir/nvidia_gpu_exporter` (`:9835/metrics`, 24.6 MB RAM, single static Go binary) caught **99% GPU compute / 100% memory controller utilization, 170 W TDP power cap throttling (`sw_power_cap=1`), and 1942 MHz SM boost clocks**.
   - **Rule of thumb:** Use `nvidia_gpu_exporter` as primary on GeForce RTX workstations/homelabs (keep `dcgm-exporter` for A/B comparison); use `dcgm-exporter` as primary on datacenter GPUs (L4, L40S, A100, H100) and Kubernetes with NVIDIA GPU Operator.
2. **Dense 7B vs. 35B-A3B MoE (`--moe-cache-fit`):**
   - On short prompts, a 33.5 GiB 35B-A3B MoE model (`Q4_K_M`) with `llama-server --moe-cache-fit` (room for about 41% of the expert weights in VRAM, the rest pinned in 42 GB host RAM) ran at **71.1 tok/s** with a **143.6 W** peak. A 4.4 GiB dense 7B model ran at **66.2 tok/s** and hit the **170 W** limit (`sw_power_cap=1`).
3. **`llama.cpp` Throughput Metrics & Native Claude Code `/v1/messages`:**
   - `llama-server` adds generated tokens to `/metrics` only when a request ends, so `predicted_tokens_seconds` and `rate(llamacpp:tokens_predicted_total[30s])` read `0` during a long answer and spike after it. For live speed, use `llm.stream_tg_3s_tps` from the parsed logs.
   - Recent `llama-server` builds also expose Anthropic's native `/v1/messages` endpoint out of the box (pair with `-c 65536 --parallel 1 -ctk q8_0 -ctv q8_0 -fa on --jinja` for agentic coding CLIs like Claude Code).
4. **Elastic Stack 9.2.3 & Syslog Hygiene:**
   - Metricbeat 9.2.3 requires `--strict.perms=false` (double dash) and boolean `setup.ilm.enabled: true` (not `"auto"`).
   - Forwarding `systemd` LLM logs via `rsyslog` needs `ForwardToSyslog=yes` in `journald`; Ubuntu 24.04 and 26.04 ship it that way. The OTel Collector `syslog` receiver splits TCP on newlines by default, and `rsyslog` ends messages with newlines by default, so no framing option is needed.

