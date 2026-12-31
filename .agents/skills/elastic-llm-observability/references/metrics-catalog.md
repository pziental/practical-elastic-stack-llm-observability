# LLM, GPU & Host Metrics Reference Catalog

Use this reference when configuring Kibana Lens visualizations, Fleet Prometheus
inputs, OpenTelemetry Collector scrapes, or alert thresholds.

---

## 1. `llama-server` (`llama.cpp --metrics`, default `:8080/metrics`)

| Metric | Type | What It Diagnoses |
|---|---|---|
| `llamacpp:prompt_tokens_seconds` | gauge | Prefill speed (`tok/s`) — compute-bound, spikes during long prompts |
| `llamacpp:predicted_tokens_seconds` | gauge | Decode speed (`tok/s`) — memory-bandwidth-bound, drops on CPU offload or high concurrency |
| `llamacpp:kv_cache_usage_ratio` | gauge | KV cache saturation (`0.0–1.0`) — approaches `1.0` under long context or high `--parallel` |
| `llamacpp:requests_processing` | gauge | Currently active inference slots |
| `llamacpp:requests_deferred` | gauge | Queued requests waiting for a free slot (direct user-facing latency indicator) |
| `llamacpp:prompt_tokens_total` | counter | Cumulative prompt tokens (compute rate in Kibana or via `rate_counters: true`) |
| `llamacpp:tokens_predicted_total` | counter | Cumulative generated tokens |

*(Note: older `llama.cpp` builds omit the `llamacpp:` prefix; verify exact names with `curl -s http://<LLM_HOST>:8080/metrics`.)*

---

## 2. `vLLM` (default `:8000/metrics`)

| Metric | Type | What It Diagnoses |
|---|---|---|
| `vllm:num_requests_running` | gauge | Active batch size currently executing on GPU |
| `vllm:num_requests_waiting` | gauge | Queue backlog waiting for KV cache blocks |
| `vllm:gpu_cache_usage_perc` | gauge | PagedAttention KV cache utilization (`0.0–1.0`) |
| `vllm:time_to_first_token_seconds` | histogram | TTFT latency distribution (prefill responsiveness) |
| `vllm:time_per_output_token_seconds` | histogram | TPOT / inter-token latency (streaming smoothness) |
| `vllm:generation_tokens_total` | counter | Cumulative generated tokens |

---

## 3. NVIDIA GPU Exporters

### `dcgm-exporter` (`:9400/metrics`, curated via `rtx-counters.csv`)
- `DCGM_FI_DEV_GPU_UTIL` — GPU compute utilization (%)
- `DCGM_FI_DEV_MEM_COPY_UTIL` — GPU memory controller utilization (%)
- `DCGM_FI_DEV_FB_USED` / `DCGM_FI_DEV_FB_FREE` / `DCGM_FI_DEV_FB_TOTAL` — VRAM (MiB)
- `DCGM_FI_DEV_GPU_TEMP` / `DCGM_FI_DEV_POWER_USAGE` / `DCGM_FI_DEV_FAN_SPEED` — thermals & power (W)
- `DCGM_FI_DEV_SM_CLOCK` / `DCGM_FI_DEV_MEM_CLOCK` / `DCGM_FI_DEV_CLOCK_THROTTLE_REASONS` — throttling diagnosis
- `DCGM_FI_DEV_XID_ERRORS` — hardware/driver fault counter (non-zero requires immediate attention)

### `utkuozdemir/nvidia_gpu_exporter` (`:9835/metrics`, fallback)
- `nvidia_smi_utilization_gpu_ratio` / `nvidia_smi_utilization_memory_ratio`
- `nvidia_smi_memory_used_bytes` / `nvidia_smi_memory_total_bytes`
- `nvidia_smi_temperature_gpu` / `nvidia_smi_power_draw_watts` / `nvidia_smi_fan_speed_ratio`

---

## 4. Host OS Metrics (`node_exporter` `:9100/metrics` or Elastic `System`)

- CPU utilization (`node_cpu_seconds_total{mode="idle"}`) — sudden CPU spike during LLM decode is the classic fingerprint of partial CPU layer offload!
- Available RAM (`node_memory_MemAvailable_bytes`) — detects host RAM pressure when GGUF layers spill out of VRAM.
- Load average (`node_load1`, `node_load5`) and root disk free % (`node_filesystem_avail_bytes`).
