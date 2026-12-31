# Kibana Lens Dashboards

This directory will store exported Kibana Saved Objects (`.ndjson`) and reference screenshots for importing directly via **Kibana → Stack Management → Saved Objects → Import**.

## Planned Dashboards
- `llm-gpu-observability-dashboard.ndjson` — Unified dark-mode Kibana Lens dashboard correlating:
  - LLM inference throughput (`predicted_tokens_seconds`, `prompt_tokens_seconds`),
  - KV cache utilization & slot queues (`kv_cache_usage_ratio`, `requests_processing`, `requests_deferred`),
  - NVIDIA GPU hardware metrics (utilization, VRAM, temperature, power, clock throttling, XID errors),
  - Host CPU/RAM metrics (VRAM-to-RAM offload visibility) and correlated LLM inference logs.
