# LLM, GPU & Host Metrics Reference Catalog

Use this verified catalog when configuring Kibana Lens visualizations, Logstash
Grok pipelines, Metricbeat Prometheus scrapes, OpenTelemetry Collectors, or
alert thresholds.

---

## 1. `llama-server` Telemetry (`llama.cpp`, `:8080/metrics` + `print_timing` Logs)

### A. Exact Per-Request & Streaming Fields (Parsed by Logstash Grok -> `logs-llm.logstash-*`)
> **Important (`llama.cpp b13876+`):** `llama-server` adds generated tokens to `/metrics` only when a request ends. Until then `llamacpp:tokens_predicted_total` doesn't move, and the gauge `llamacpp:predicted_tokens_seconds`, which averages requests finished since the last scrape, reads `0`. Every scrape resets that gauge, so with several collectors each finished request shows up in only one of them. For speeds while a request is running, parse `print_timing` logs with `deploy/docker-compose/logstash/pipeline/llm-logs.conf`:

| ECS / Logstash Field | Type | What It Diagnoses |
|---|---|---|
| `llm.stream_tg_3s_tps` | float | Live 3-second rolling decode speed (`tok/s`) emitted continuously during long generations |
| `llm.decode_tps` | float | Exact per-request decode speed (`tok/s`) at completion |
| `llm.prefill_tps` | float | Exact per-request prompt processing speed (`tok/s`) |
| `llm.prompt_tokens` / `llm.generated_tokens` | integer | Prompt vs. output token volume per task (`llm.task_id`) |
| `llm.total_time_ms` | float | End-to-end request latency in milliseconds |

### B. Prometheus Endpoint (`:8080/metrics` via Metricbeat / Prometheus)

| Metric | Type | What It Diagnoses |
|---|---|---|
| `llamacpp:tokens_predicted_total` | counter | Cumulative generated tokens, added when a request ends. Use it for volume: `rate()` over a short window shows `0` during a long answer and a spike after it |
| `llamacpp:prompt_tokens_total` | counter | Cumulative prompt tokens, added when a prompt has been processed. Use it for volume |
| `llamacpp:requests_processing` | gauge | Currently active inference slots |
| `llamacpp:requests_deferred` | gauge | Queued requests waiting for a free slot (**primary capacity-planning alert metric**) |
| `llamacpp:n_busy_slots_per_decode` | gauge | Average active batching depth during decode steps |

---

## 2. `vLLM` (default `:8000/metrics`)

| Metric | Type | What It Diagnoses |
|---|---|---|
| `vllm:num_requests_running` | gauge | Active batch size currently executing on GPU |
| `vllm:num_requests_waiting` | gauge | Queue backlog waiting for KV cache blocks |
| `vllm:kv_cache_usage_perc` | gauge | PagedAttention KV cache utilization (`0.0–1.0`) |
| `vllm:time_to_first_token_seconds` | histogram | TTFT latency distribution (prefill responsiveness) |
| `vllm:inter_token_latency_seconds` | histogram | Inter-token latency (streaming smoothness) |
| `vllm:request_time_per_output_token_seconds` | histogram | Mean time per output token, per request (TPOT) |
| `vllm:generation_tokens_total` | counter | Cumulative generated tokens |

---

## 3. NVIDIA GPU Exporters

### Primary for Consumer GeForce RTX: `utkuozdemir/nvidia_gpu_exporter` (`:9835/metrics`, ~25 MB RAM)
- `nvidia_smi_utilization_gpu_ratio` / `nvidia_smi_utilization_memory_ratio` — compute vs. memory controller saturation (0.0–1.0)
- `nvidia_smi_memory_used_bytes` / `nvidia_smi_memory_free_bytes` / `nvidia_smi_memory_total_bytes` — exact VRAM staircase & OOM headroom
- `nvidia_smi_power_draw_watts` / `nvidia_smi_enforced_power_limit_watts` — power draw vs. card TDP limit
- `nvidia_smi_temperature_gpu` / `nvidia_smi_fan_speed_ratio` — thermal soak curve & fan ramp
- `nvidia_smi_clocks_current_sm_clock_hz` / `nvidia_smi_clocks_current_memory_clock_hz` — boost clock stability
- `nvidia_smi_clocks_event_reasons_sw_power_cap` — **`1` when hitting TDP power cap** (e.g., Dense 7B @ 170 W on RTX 3060)
- `nvidia_smi_clocks_event_reasons_hw_thermal_slowdown` / `hw_power_brake_slowdown` — hardware thermal/power throttling flags

### Datacenter GPUs (A100/H100/L40S) or Optional A/B Comparison: `dcgm-exporter` (`:9400/metrics`, curated via `rtx-counters.csv`)
*(On consumer GeForce RTX GPUs, `DCGM_FI_PROF_*` profiling fields are disabled by NVIDIA. RAM use was ~575 MB. The default collection interval is 30 s, set with `--collect-interval` in ms.)*
- `DCGM_FI_DEV_GPU_UTIL` / `DCGM_FI_DEV_MEM_COPY_UTIL` — GPU compute & memory controller utilization (%)
- `DCGM_FI_DEV_FB_USED` / `DCGM_FI_DEV_FB_FREE` / `DCGM_FI_DEV_FB_TOTAL` — VRAM (MiB)
- `DCGM_FI_DEV_GPU_TEMP` / `DCGM_FI_DEV_POWER_USAGE` / `DCGM_FI_DEV_FAN_SPEED` — thermals & power (W)
- `DCGM_FI_DEV_SM_CLOCK` / `DCGM_FI_DEV_MEM_CLOCK` / `DCGM_EXP_CLOCK_EVENTS_COUNT` — clocks & clock throttle counter (DCGM 4.10+ uses `DCGM_EXP_CLOCK_EVENTS_COUNT` instead of legacy `DCGM_FI_DEV_CLOCK_THROTTLE_REASONS`)
- `DCGM_FI_DEV_XID_ERRORS` — hardware/driver fault counter (non-zero requires immediate attention)

---

## 4. Host OS Metrics (`prometheus-node-exporter` `:9100/metrics`)

- `node_load1` / `node_load5` & `node_cpu_seconds_total{mode="idle"}` — **CPU/PCIe offload bottleneck detector:** if `tok/s` drops while GPU util is `<25%`, power `<60 W`, and `node_load1` climbs toward the core count, your GPU is starving behind CPU offload (`--cpu-moe`) or silent CPU fallback!
- `node_memory_MemAvailable_bytes` — tracks pinned host RAM headroom for hybrid MoE models (`--moe-cache-fit`).
- `node_filesystem_avail_bytes` — root & model-storage disk headroom.
