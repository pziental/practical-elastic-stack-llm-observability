# End-to-End LLM & GPU Observability Architecture

This document describes the observability architecture used in the companion lab for [**Practical Elastic Stack: Mastering Elasticsearch, Kibana, Beats, and Logstash**](https://www.amazon.com/dp/B0HJG9TT9D).

---

## 1. Why `nvidia-smi` Alone Is Not Enough

When running local LLM inference (`llama-server`, `vLLM`, or `Ollama`), watching `nvidia-smi` in a terminal only gives a point-in-time snapshot of GPU utilization. It does **not** correlate:
- Sudden drops in generation throughput (`predicted_tokens_seconds`) caused by **KV cache saturation** or **request queuing** (`requests_deferred`),
- **Prefill vs. decode bottlenecks** during long-context prompts,
- **Silent VRAM-to-RAM spills** when model layers offload partially onto host CPU/RAM,
- **Thermal / power throttling** or GPU XID errors occurring at the exact timestamp a user experienced timeouts or HTTP 500s.

Unifying **LLM inference metrics**, **NVIDIA GPU hardware telemetry**, **host OS metrics**, and **structured inference logs** inside **Elasticsearch + Kibana** turns raw local AI experiments into an observable, diagnosable system.

---

## 2. Logical Topology (Multi-Environment Ready)

All examples in this repository use generic logical hostnames and RFC 5737 documentation IPs (`192.0.2.x`) — replace them via `.env` variables for your own VMs, bare-metal servers, or Kubernetes cluster.

| Logical Node | Example IP (RFC 5737) | Role | Key Services / Ports |
|---|---|---|---|
| `es01` | `192.0.2.10` | Elastic Stack & Observability Hub | Elasticsearch (`:9200`), Kibana (`:5601`), Fleet Server (`:8220`) or OTel Collector (`:54526`), Logstash (`:5044`) |
| `llm01` | `192.0.2.20` | Linux GPU Inference Node | `llama-server` (`:8080/metrics`) or `vLLM` (`:8000/metrics`), `dcgm-exporter` (`:9400/metrics`) or `nvidia_gpu_exporter` (`:9835/metrics`), `node-exporter` (`:9100/metrics`) |

### Telemetry Flow

```mermaid
flowchart LR
    subgraph GPU["LLM Inference Node (llm01)"]
        LLM["LLM Server\nllama-server :8080 / vLLM :8000"]
        DCGM["GPU Exporter\ndcgm-exporter :9400 / NVML :9835"]
        NODE["Host Exporter\nnode_exporter :9100"]
        LOGS["LLM Server Logs\nstdout / file / syslog"]
    end

    subgraph COL["Telemetry Collector Layer (choose 1)"]
        FLEET["Option 1: Elastic Agent + Fleet\n(Kibana UI Policies)"]
        OTEL["Option 2: Central OTel Collector\n(Pull Prometheus + Push Syslog)"]
        BEATS["Option 3: Metricbeat + Filebeat / Logstash"]
    end

    subgraph ES["Elastic Stack Hub (es01)"]
        ESDB["Elasticsearch 9.x\nMetrics + LogsDB"]
        KIB["Kibana 9.x\nLens Dashboards & Alerts"]
    end

    LLM --> COL
    DCGM --> COL
    NODE --> COL
    LOGS --> COL
    FLEET --> ESDB
    OTEL --> ESDB
    BEATS --> ESDB
    ESDB --> KIB
```

---

## 3. Mapping to *Practical Elastic Stack* Chapters

Every architectural building block corresponds directly to hands-on material in the book:

| Chapter | Book Topic | Role in This Repository |
|---|---|---|
| **Ch. 1** | Introduction to the Elastic Stack | End-to-end data pipeline design and component responsibilities |
| **Ch. 2** | Installation & Configuration | Docker Compose cluster setup (`deploy/docker-compose/elastic-stack/`), security, heap tuning, future K8s/ECK sizing |
| **Ch. 3** | Data Processing with Logstash | Parsing & enriching LLM server logs into ECS fields (`deploy/docker-compose/logstash/` or Ingest Pipelines) |
| **Ch. 4** | Data Visualization with Kibana | Multi-layer LLM + GPU + Host dashboard in Kibana Lens (`dashboards/kibana/`) |
| **Ch. 5** | Collecting Data with Beats | Metricbeat (`prometheus` + `system`) and Filebeat log collection (`deploy/docker-compose/gpu-node/`) |
| **Ch. 6** | Security Monitoring | Optional rate-spike / abuse detection on public LLM API endpoints |
| **Ch. 7** | Centralized Management with Elastic Fleet | Fleet Server + Elastic Agent policies configured visually in Kibana (`deploy/docker-compose/fleet-agent/`) |
| **Ch. 8** | Application Monitoring | Scraping Prometheus `/metrics` endpoints (`use_types: true`, `rate_counters: true`) |
| **Ch. 9** | Scaling & Optimizing Elastic Stack | ILM retention policies for high-frequency 5s telemetry, shard sizing |
| **Ch. 10** | Machine Learning in Elasticsearch | Anomaly detection on `tok/s` drops, KV cache pressure, and GPU thermal throttling |
| **Ch. 11** | Achieving Observability & Future of Elastic Stack | Three pillars correlation, ECS, and OpenTelemetry Collector native `otel` mapping (`deploy/docker-compose/otel-collector/`) |

---

## 4. Planned Kibana Dashboard Sections

1. **Executive KPIs (Top Row):** Live decode `tok/s`, prefill `tok/s`, total tokens generated, active vs. deferred requests, VRAM usage (%), GPU temperature (°C).
2. **LLM Inference Behavior:** `prompt_tokens_seconds` vs. `predicted_tokens_seconds`, `kv_cache_usage_ratio`, token throughput rate, slot saturation (`requests_processing` vs. `requests_deferred`).
3. **GPU & Hardware Correlation:** GPU compute vs. memory controller utilization, VRAM used/free, power draw (W) + temperature (°C) + fan speed (%), clock throttle reasons, host CPU/RAM spill detection.
4. **Logs & Root-Cause Timeline:** Correlated LLM inference logs (status codes, prompt/completion latency, OOM/context errors) aligned with metric spikes.

---

## 5. Multi-Environment Evolution (VMs -> Kubernetes)

- **Stage 1 (`deploy/docker-compose/`):** Fast, reproducible setup on 1–2 Linux VMs or a workstation + homelab server.
- **Stage 2 (`deploy/kubernetes/`):** Same metrics contract and Kibana dashboards running on Kubernetes using Elastic Cloud on Kubernetes (ECK), NVIDIA GPU Operator, and ServiceMonitors/PodMonitors.
