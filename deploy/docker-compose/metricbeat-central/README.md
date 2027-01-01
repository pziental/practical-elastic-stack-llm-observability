# Central Metricbeat 9.2.3 (Default Reference Collector)

This is the **exact central remote-pull configuration** used in the RTX 3060 lab and described in the flagship article.

## Why Central Remote-Pull?
- **Zero Docker** and **zero Elasticsearch credentials** on your GPU inference host (`llm-node-01`).
- Scrapes all four HTTP `/metrics` endpoints (`llama-server :8080`, `nvidia_gpu_exporter :9835`, optional `dcgm-exporter :9400`, and `node_exporter :9100`) from the central `obs-host`.
- Populates **100% of all 18 panels** in `dashboards/kibana/llm-gpu-observability-dashboard.ndjson` (including the `prometheus.node_load1.value` and `prometheus.node_memory_MemAvailable_bytes.value` MoE offload panels) when paired with `deploy/docker-compose/logstash/`.

## Quick Start

```bash
cp .env.example .env
chmod 600 .env
# Edit .env with your Elasticsearch password and GPU host IP (LLM_HOST)
docker compose up -d
docker logs -f --tail 50 metricbeat-llm
```

*(If you are not running `dcgm-exporter` on `:9400`, simply comment out block #3 in `metricbeat.yml` — all primary GPU panels use `nvidia_gpu_exporter` on `:9835`.)*
