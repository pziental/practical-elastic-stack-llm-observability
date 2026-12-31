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
| **NVIDIA `dcgm-exporter`** *(primary)* | `:9400/metrics` | Industry standard (also used by NVIDIA GPU Operator on K8s); exposes XID errors, clock throttle reasons, SM/Mem clocks, power, thermals, VRAM | On consumer GeForce RTX GPUs, core `DCGM_FI_DEV_*` metrics generally work well, while profiling counters (`DCGM_FI_PROF_*`) may be restricted by driver policy — use our curated `rtx-counters.csv` |
| **`utkuozdemir/nvidia_gpu_exporter`** *(fallback)* | `:9835/metrics` | Lightweight NVML / `nvidia-smi` wrapper; works reliably on virtually every GeForce RTX card | Fewer deep hardware diagnostic counters than full DCGM |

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
