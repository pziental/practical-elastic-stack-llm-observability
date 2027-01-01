# Docker Compose Deployment (VMs & Bare-Metal Hosts)

Modular Docker Compose stacks for running the LLM & GPU observability lab on Linux VMs or bare-metal servers (e.g., `es01` for Elastic Stack and `llm01` for the NVIDIA GPU node).

## Components

| Directory | Target Host | Purpose | Book Reference |
|---|---|---|---|
| `elastic-stack/` | `es01` | Elasticsearch 9.2.3 + Kibana 9.2.3 + automated `kibana_system` bootstrap | Ch. 1, 2, 4 |
| `fleet-agent/` | `es01` (or `llm01`) | Elastic Fleet Server + Elastic Agent (Prometheus, System, Custom Logs) | Ch. 7, 8 |
| `otel-collector/` | `es01` | Central OpenTelemetry Collector (pull Prometheus + push syslog -> ES 9) | Ch. 11 |
| `gpu-node/` | `llm01` | `llama-server` launcher, NVIDIA `dcgm-exporter` + `rtx-counters.csv`, `nvidia_gpu_exporter`, `node-exporter`, and Metricbeat | Ch. 5, 8 |
| `logstash/` | `es01` | Starter Logstash pipeline for LLM log parsing & ECS enrichment | Ch. 3 |

## Configuration Rules
1. Copy `.env.example` to `.env` inside each component you run.
2. Replace every `CHANGE_ME_...` secret and RFC 5737 example IP (`192.0.2.10` / `192.0.2.20`) with your own lab values.
3. Never commit `.env` files — they are excluded by `.gitignore`.
