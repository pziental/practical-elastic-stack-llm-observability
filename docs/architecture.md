# End-to-End LLM & GPU Observability Architecture

This document describes the verified observability architecture built and benchmarked in the companion lab for [**Practical Elastic Stack: Mastering Elasticsearch, Kibana, Beats, and Logstash**](https://www.amazon.com/dp/9378547958) (ISBN `978-93-7854-795-9`).

Full 7-phase RTX 3060 benchmark results: [`docs/benchmarks-rtx3060.md`](benchmarks-rtx3060.md) · Live engineering write-up: [ziental.com/blog/llm-observability-elastic-stack.html](https://ziental.com/blog/llm-observability-elastic-stack.html).

---

## 1. Why `nvidia-smi` and `/health` Checks Are Not Enough

When running local LLM inference (`llama-server`, `vLLM`, or `Ollama`), checking `/health` or glancing at `nvidia-smi` only gives a point-in-time snapshot. It misses:
- **Silent GPU fallbacks:** A missing `cudart` directory in `LD_LIBRARY_PATH` lets `llama-server` return `HTTP 200 {"status":"ok"}` while silently running on CPU-only (`3.56 tok/s`, `VRAM = 1 MiB`, `GPU = 0%`).
- **KV cache OOMs & long-context cliffs:** An `f16` KV cache with Flash Attention disabled (`-fa off`) drops decode speed by 38% at 16K (`66.77 -> 41.26 tok/s`) and crashes with CUDA OOM at 32K (`11,909 / 12,288 MiB`), whereas `q8_0 + -fa on` scales cleanly to 56K+ tokens.
- **CPU/PCIe offload starvation (`--cpu-moe`):** GPU compute drops to `12.2%` (`49.7 W`) while host `node_load1` spikes to `13.50` and decode collapses 5.5x (`71.1 -> 12.9 tok/s`).
- **Power-cap throttling (`sw_power_cap=1`):** On short prompts a dense 7B hits the `170 W` power limit at `66.2 tok/s`, while a `35B-A3B` MoE runs at `71.1 tok/s` and peaks at `143.6 W`. On long prompts the MoE hits the limit too.
- **Long agentic loops:** When a single turn generates 24,000+ tokens over 6 minutes, Prometheus metrics only show `99% GPU` — you need Logstash-parsed `print_timing` logs (`llm.stream_tg_3s_tps`, `llm.decode_tps`, `llm.prefill_tps`) correlated on the same timeline.

---

## 2. Logical Topology (Zero Docker & Zero Elastic Credentials on GPU Host)

All examples in this repository use generic logical hostnames and RFC 5737 documentation IPs (`192.0.2.x`) — replace them via `.env` variables for your own VMs, bare-metal servers, or Kubernetes cluster.

| Logical Node | Example IP (RFC 5737) | Role | Key Services / Ports |
|---|---|---|---|
| `obs-host` (`es01`) | `192.0.2.10` | Elastic Stack 9.2.3 & Observability Hub (Docker Compose) | Elasticsearch (`:9200`), Kibana (`:5601`), Metricbeat (`5s` HTTP pull), Logstash (`:5000` TCP JSON Grok + `:5044`), OTel Collector (`:54526` RFC5424 TCP), optional Fleet Server (`:8220`) |
| `llm-node-01` (`llm01`) | `192.0.2.20` | Native Linux GPU Inference Node (Zero Docker, Zero Elastic Creds) | `llama-server` (`:8080/metrics`), **`nvidia_gpu_exporter` (`:9835/metrics`, PRIMARY on GeForce RTX)**, optional `dcgm-exporter` (`:9400/metrics`, A/B or datacenter A100/H100), `node_exporter` (`:9100/metrics`), `journald -> rsyslogd` |

### Telemetry Flow

```mermaid
flowchart LR
    subgraph GPU["GPU Inference Node (llm-node-01 — Native Linux, Zero Docker, Zero Elastic Creds)"]
        LLM["llama-server (:8080)\n/v1/messages + /metrics"]
        NVML["nvidia_gpu_exporter (:9835) [PRIMARY]\nNVML metrics and throttle flags (24.6 MB RAM)"]
        DCGM["dcgm-exporter (:9400) [Optional A/B / A100+]\nno profiling counters on GeForce RTX"]
        NODE["node_exporter (:9100)\nHost CPU, RAM, Load"]
        RSYSLOG["journald -> rsyslogd (5.8 MB RAM)\nTCP JSON or RFC 5424"]
    end

    subgraph OBS["Observability Host (obs-host — Elastic Stack 9.2.3 Docker Compose)"]
        MB["Metricbeat 9.2.3\n5s Prometheus HTTP pull"]
        LOG["Logstash 9.2.3 (:5000)\nGrok print_timing parser"]
        OTEL["OTel Collector (:54526)\nRFC5424 syslog receiver"]
        ESDB["Elasticsearch 9.2.3 (:9200)\nmetricbeat-* + logs-llm*"]
        KIB["Kibana 9.2.3 (:5601)\n18-Panel Lens Dashboard + Discover"]
    end

    MB -->|HTTP PULL| LLM
    MB -->|HTTP PULL| NVML
    MB -->|HTTP PULL| DCGM
    MB -->|HTTP PULL| NODE
    RSYSLOG -->|TCP JSON PUSH| LOG
    RSYSLOG -->|RFC5424 PUSH| OTEL
    MB --> ESDB
    LOG --> ESDB
    OTEL --> ESDB
    ESDB --> KIB
```

*(For larger multi-GPU fleets preferring Kibana UI policy management, `deploy/docker-compose/fleet-agent/` provides the Elastic Agent + Fleet alternative covered in Chapter 7.)*

---

## 3. Mapping to *Practical Elastic Stack* Chapters

| Chapter | Book Topic | Verified Role in This Repository |
|---|---|---|
| **Ch. 1 & 2** | Introduction & Installation of Elastic Stack Components | Docker Compose cluster setup (`deploy/docker-compose/elastic-stack/`), security, heap & disk watermark tuning |
| **Ch. 3** | Data Processing and Transformation with Logstash | Grok pipeline (`deploy/docker-compose/logstash/pipeline/llm-logs.conf`) turning `llama-server` `print_timing` logs into typed `llm.decode_tps`, `llm.prefill_tps`, `llm.stream_tg_3s_tps`, and token counts |
| **Ch. 4** | Data Visualization and Analysis with Kibana | 18-panel dual-dataview Lens dashboard (`dashboards/kibana/llm-gpu-observability-dashboard.ndjson`) with 6 Range-MAX KPIs |
| **Ch. 5** | Collecting Data from Diverse Sources with Beats | Remote Prometheus scraping via central Metricbeat 9.2.3 (`deploy/docker-compose/metricbeat-central/metricbeat.yml`, `--strict.perms=false`, `setup.ilm.enabled: true`) |
| **Ch. 6** | Security Monitoring with Elastic Stack | Optional abuse / rate-spike detection on exposed inference endpoints |
| **Ch. 7** | Centralized Agent Management with Elastic Fleet | Optional Fleet Server + Elastic Agent policies (`deploy/docker-compose/fleet-agent/`) |
| **Ch. 8** | Application Monitoring with Elastic Stack | Structured application telemetry, Prometheus scraping, and error tracking |
| **Ch. 9** | Scaling and Optimizing the Elastic Stack | ILM retention for 5s telemetry, Docker operations, and upcoming Kubernetes/ECK (`deploy/kubernetes/`) |
| **Ch. 10** | Machine Learning in Elasticsearch | Optional anomaly detection on `llm.decode_tps` regressions or GPU thermal drift |
| **Ch. 11** | Achieving Observability and Future of Elastic Stack | Correlating GPU hardware metrics with Logstash/OTel inference logs for fast root-cause analysis (`deploy/docker-compose/otel-collector/`) |

---

## 4. Implemented 18-Panel Kibana Dashboard Structure

Exported directly from live Kibana 9.2.3 in [`dashboards/kibana/llm-gpu-observability-dashboard.ndjson`](../dashboards/kibana/llm-gpu-observability-dashboard.ndjson):

1. **Row 1 — 6 Range-MAX KPI Tiles:** `Max Decode (tok/s)` (`llm.decode_tps` via Logstash), `Max Prefill (tok/s)` (`llm.prefill_tps` via Logstash), `Max Active LLM Slots`, `Max RTX 3060 GPU Util`, `Max VRAM Used`, `Max GPU Power (W)` — all using explicit `service.name` + `exists` filters.
2. **Rows 2–3 — LLM Speed, Volume & Concurrency:** Real-time streaming `llm.stream_tg_3s_tps` vs. per-request `llm.decode_tps`, per-request `llm.prefill_tps`, prompt vs. generated token volume (`logs-llm*`), and active vs. queued slots (`requests_processing`, `requests_deferred`, `n_busy_slots_per_decode` from `metricbeat-*`).
3. **Rows 4–5 — Primary GPU Telemetry (`nvidia_gpu_exporter`):** Compute vs. memory controller utilization, VRAM used/free staircase, power draw vs. enforced power limit & temp, SM vs. memory clocks.
4. **Row 6 — A/B Exporter Comparison (`nvidia_gpu_exporter` vs. `dcgm-exporter`):** Side-by-side power draw, temperature, and GPU utilization. `dcgm-exporter` ran with its default 30 s collection interval, so its lines move in steps.
5. **Row 7 — Host Offload Bottleneck Detector (`node_exporter`):** `node_load1` / `node_load5` and available host RAM (`MemAvailable_bytes`) to expose CPU/PCIe offload starvation instantly.

---

## 5. Multi-Environment Evolution (VMs -> Kubernetes & Automation)

- **Stage 1 (`deploy/docker-compose/`):** Verified 2-host setup (native Linux GPU host + Dockerized Elastic Stack 9.2.3 host).
- **Stage 2 (`deploy/kubernetes/` — Roadmap):** Same metrics contract and Kibana `.ndjson` dashboard on Kubernetes via Elastic Cloud on Kubernetes (ECK) and NVIDIA GPU Operator.
- **Stage 3 (`deploy/automation/` — Roadmap):** Zero-touch provisioning via Ansible playbooks and Terraform modules.
