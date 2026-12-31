# Practical Elastic Stack: End-to-End LLM & GPU Observability

> Companion repository for [**Practical Elastic Stack: Mastering Elasticsearch, Kibana, Beats, and Logstash**](https://www.amazon.com/dp/B0HJG9TT9D) (BPB Publications) by **Piotr Ziental** ([ziental.com](https://www.ziental.com)).

This repository provides a reproducible, modular observability lab for monitoring **local LLM inference** (`llama-server`, `vLLM`, or `Ollama`) and **NVIDIA GPU hardware** on the **Elastic Stack** (Elasticsearch, Kibana, Logstash, Elastic Agent/Fleet, Metricbeat/Filebeat, and OpenTelemetry).

It is structured to evolve across deployment targets — starting with **Docker Compose on Linux VMs / bare-metal hosts** and expanding cleanly toward **Kubernetes (ECK, Helm, and NVIDIA GPU Operator)**.

---

## Architecture Overview

```text
+------------------------------------------+          +------------------------------------------------+
|  LLM Inference Node (e.g. llm01)         |          |  Elastic Stack Host (e.g. es01)                |
|                                          |          |                                                |
|  - llama-server / vLLM (:8080 /metrics)  |  scrape  |  - Elasticsearch 9.x (:9200)                   |
|  - dcgm-exporter / NVML (:9400 /metrics) | -------> |  - Kibana 9.x (:5601) + Lens Dashboards        |
|  - node-exporter (:9100 /metrics)        |  + logs  |  - Collector (choose one):                     |
|  - LLM server logs (file / syslog)       |          |      * Option 1: Elastic Fleet + Elastic Agent |
+------------------------------------------+          |      * Option 2: OpenTelemetry Collector       |
                                                      |      * Option 3: Metricbeat / Filebeat /       |
+------------------------------------------+          |                  Logstash                      |
|  Load Generator (scripts/load-test)      |          +------------------------------------------------+
|  Baseline -> Burst -> Long Context       |
+------------------------------------------+
```

### What You Can Observe in Kibana
- **LLM Inference Telemetry:** Decode speed (`predicted_tokens_seconds`), prefill throughput (`prompt_tokens_seconds`), KV cache saturation (`kv_cache_usage_ratio`), active vs. queued requests (`requests_processing`, `requests_deferred`).
- **NVIDIA GPU Hardware Telemetry:** GPU compute utilization, memory controller utilization, VRAM used/free/total, temperature, power draw, clock throttling reasons, XID errors.
- **Host & Offload Diagnostics:** CPU, RAM, load average, and network I/O to immediately spot VRAM-to-RAM spills and CPU offload bottlenecks.
- **LLM Logs:** Request latency, HTTP errors, context overflows, and OOM diagnostics correlated on the same timeline as metrics.

---

## Repository Structure

Designed for clean separation between **deployment environments**, **documentation**, **dashboards**, and **test tooling**:

```text
.
├── docs/
│   ├── architecture.md               # End-to-end architecture & book chapter mapping
│   └── collectors-comparison.md      # Fleet vs. OpenTelemetry vs. Beats ADR
├── deploy/
│   ├── docker-compose/               # Target 1: VMs / bare-metal Docker hosts
│   │   ├── elastic-stack/            # Elasticsearch + Kibana
│   │   ├── fleet-agent/              # Elastic Fleet Server + Elastic Agent
│   │   ├── otel-collector/           # Central OpenTelemetry Collector (zero-creds on GPU node)
│   │   ├── gpu-node/                 # llama-server, DCGM exporter, nvidia_gpu_exporter, Metricbeat
│   │   └── logstash/                 # Logstash pipeline for LLM log enrichment
│   └── kubernetes/                   # Target 2 (Roadmap): ECK, Helm, NVIDIA GPU Operator
├── dashboards/
│   └── kibana/                       # Exported Kibana Lens dashboards (.ndjson)
├── scripts/
│   └── load-test/                    # Zero-dependency Python load generator
├── CONTRIBUTING.md                   # Branching, PR/MR workflow, and security rules
└── LICENSE
```

---

## Quick Start (Docker Compose)

> **Security note:** All configurations are parameterized through `.env.example` files. Never commit `.env` files, real credentials, API tokens, or private infrastructure IPs.

1. **Start Elasticsearch and Kibana** on your Elastic host (e.g., `es01`):
   ```bash
   cd deploy/docker-compose/elastic-stack
   cp .env.example .env
   # Edit .env and replace placeholder passwords
   docker compose up -d
   ```
2. **Start GPU telemetry and LLM inference** on your Linux GPU node (e.g., `llm01`):
   - See `deploy/docker-compose/gpu-node/` for `dcgm-exporter`, `nvidia_gpu_exporter`, and `start-llama-server.sh`.
3. **Connect a telemetry collector** (pick one):
   - **Elastic Agent + Fleet** (`deploy/docker-compose/fleet-agent/`) — visual policy management in Kibana UI (Chapters 7 & 8)
   - **OpenTelemetry Collector** (`deploy/docker-compose/otel-collector/`) — pull metrics + push syslog with zero Elastic credentials on the GPU node (Chapter 11)
   - **Metricbeat + Logstash** (`deploy/docker-compose/gpu-node/` & `deploy/docker-compose/logstash/`) — classic Beats & Logstash pipeline (Chapters 3, 5 & 8)
4. **Generate realistic LLM traffic** to populate Kibana charts:
   ```bash
   python3 scripts/load-test/load_test.py --url http://<LLM_NODE_HOST>:8080 --phase all
   ```

---

## Roadmap

- [x] **Phase 1 — Foundation:** Multi-environment repo layout, architecture docs, and parameterized Docker Compose stacks (`elastic-stack`, `gpu-node`, `fleet-agent`, `otel-collector`, `logstash`, `load-test`)
- [ ] **Phase 2 — Live Lab Validation:** Real-world validation on NVIDIA RTX GPU hardware (`dcgm-exporter` counter matrix + `llama-server` / `vLLM` telemetry)
- [ ] **Phase 3 — Kibana Dashboards & Alerting:** Exported Kibana Lens `.ndjson` dashboards and alerting / anomaly detection rules
- [ ] **Phase 4 — Kubernetes & Cloud-Native:** ECK (Elastic Cloud on Kubernetes), Helm values, and NVIDIA GPU Operator manifests under `deploy/kubernetes/`

---

## Book Reference

Every layer of this repository maps directly to chapters in [**Practical Elastic Stack**](https://www.amazon.com/dp/B0HJG9TT9D):
- **Ch. 1–2:** Elastic Stack architecture, cluster installation, and security
- **Ch. 3:** Data processing and enrichment with Logstash & Ingest Pipelines
- **Ch. 4:** Interactive dashboards and analysis in Kibana Lens
- **Ch. 5 & 8:** Metricbeat / Filebeat and Prometheus endpoint monitoring
- **Ch. 7:** Centralized agent management with Elastic Fleet
- **Ch. 9–11:** Scaling/ILM, Machine Learning anomaly detection, and OpenTelemetry observability

---

## License

MIT License — see [LICENSE](LICENSE).
