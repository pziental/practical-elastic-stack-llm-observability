# Kibana 9 Lens Dashboards

This directory contains the exported, secret-free Kibana 9.2.3 Saved Object bundle ready to import directly via **Kibana -> Stack Management -> Saved Objects -> Import**.

## Included Dashboard

- [`llm-gpu-observability-dashboard.ndjson`](llm-gpu-observability-dashboard.ndjson) — **18-panel dual-DataView Kibana Lens dashboard** (includes both `dv-llm-gpu-metricbeat` for `metricbeat-*` and `dv-llm-logs` for `logs-llm*`):
  - **Top Row (6 Range-MAX KPIs):** `Max Decode (tok/s)` and `Max Prefill (tok/s)` driven directly from Logstash-parsed `llama-server` logs (`llm.decode_tps`, `llm.prefill_tps`), paired with `Max Active LLM Slots`, `Max GPU Util`, `Max VRAM Used`, and `Max GPU Power (W)` from Metricbeat (`service.name` + `exists` filtered).
  - **LLM Throughput, Volume & Queueing:** Real-time streaming speed (`llm.stream_tg_3s_tps`), per-request decode/prefill (`llm.decode_tps`, `llm.prefill_tps`), prompt vs. generated token sums, and slot queueing (`requests_processing`, `requests_deferred`, `n_busy_slots_per_decode`).
  - **Primary NVIDIA GPU Telemetry (`nvidia_gpu_exporter` `:9835`):** Compute vs. memory controller utilization, VRAM used/free staircase, power draw vs. enforced power limit & temperature, and SM vs. memory clocks.
  - **A/B Exporter Comparison Row:** `nvidia_gpu_exporter` vs. `dcgm-exporter` (`DCGM_FI_DEV_POWER_USAGE`, `DCGM_FI_DEV_GPU_TEMP`, `DCGM_FI_DEV_GPU_UTIL`).
  - **Host Offload Bottleneck Detector (`node_exporter` `:9100`):** `node_load1` / `node_load5` and `node_memory_MemAvailable_bytes` to spot `--cpu-moe` / PCIe offload starvation immediately.
