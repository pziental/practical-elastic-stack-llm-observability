# Reproducible LLM Observability Benchmarks (`benchmarks/`)

This directory contains the exact harness and sanitized raw measurements behind our RTX 3060 12 GB study (50 runs in 7 phases) ([`docs/benchmarks-rtx3060.md`](../docs/benchmarks-rtx3060.md) and [the full article on ziental.com](https://ziental.com/blog/llm-observability-elastic-stack.html)).

## Reference Hardware & Software Provenance

| Component | Exact Value Tested |
|---|---|
| **GPU** | ZOTAC NVIDIA GeForce RTX 3060 12 GB (12,288 MiB GDDR6, 170 W TDP) |
| **Driver / CUDA** | `nvidia-headless-620-open` + `nvidia-utils-620` (CUDA 13.5 driver, bundled CUDA 12.8 runtime) |
| **Host VM** | Ubuntu 26.04.1 LTS, 16 vCPU, 42 GiB RAM, 700 GB NVMe (`/opt/llm-models`), zero Docker |
| **Inference Engine** | `llama.cpp` prebuilt `b13876` (`llama-server`, CUDA 12.8 x64 binary) |
| **MoE Model** | `OpenUncensored/Qwen4-35B-A3B-Uncensored-GGUF` — `Qwen4-35B-A3B-Uncensored-Q4_K_M.gguf` (`33.53 GiB`) |
| **Dense Model** | `Qwen2.5-7B-Instruct-Q4_K_M.gguf` (`4.4 GiB`) |
| **Exporters on GPU Host** | `nvidia_gpu_exporter` `v2.2.0` (`:9835`), `dcgm-exporter` `4.10.0` + `datacenter-gpu-manager-4-cuda13` `4.8.0` (`:9400`), `prometheus-node-exporter` (`:9100`), `rsyslogd` |
| **Observability Stack** | Elastic Stack `9.2.3` (Elasticsearch, Kibana, Logstash, Metricbeat) + Prometheus & Grafana cross-check |

## Methodology Notes & Transparency

- **Cache hygiene between phases:** Every phase that alters model flags or context allocation performs a full `systemd` restart of `llama-server` (`TimeoutStopSec=10`), clearing VRAM, KV cache, and MoE expert cache cleanly before measurement begins.
- **Post-start CUDA assertion:** After `/health` returns `200 OK`, the harness checks `nvidia-smi` (`memory.used > 1500 MiB`) so silent CPU fallbacks cannot silently poison benchmark numbers.
- **Phase 2A vs. 2B two-variable note:** Phase 2 compared our optimized long-context profile (`-ctk q8_0 -ctv q8_0 -fa on`) against an `f16` KV cache with Flash Attention disabled (`-ctk f16 -ctv f16 -fa off`) to measure end-to-end impact on a 12 GB GPU. That isn't the out-of-the-box setup: in `b13876`, `-fa` defaults to `auto`. Isolating `f16 + -fa on` as a separate 4-cell ablation is an easy follow-up with `run_benchmarks.py`.
- **`sw_power_cap` sampling definition:** The `11` hits reported in Phase 6 (Dense 7B) represent **11 consecutive 3-second NVML telemetry polling samples** where `nvidia_smi_clocks_event_reasons_sw_power_cap == 1` across the 5 sequential runs (not 11 separate `0 -> 1` transitions).
- **Runs outside the CSV:** Between Phase 1 and Phase 2A we also sent three longer prompts (7,938, 31,914 and 64,771 tokens) to check larger contexts, after a Claude Code session had run short of context. They aren't in `rtx3060-runs.csv`. The server then processed all five Phase 2A prompts in full, so prompt caching didn't speed those results up. It wasn't restarted between the two phases, so Phase 2A started with a warm expert cache.

## Included Raw Data (Archived Reference Run)

- [`results/rtx3060-runs.csv`](results/rtx3060-runs.csv) — Per-request measurements (`phase`, `run_index`, `target_ctx`, `prompt_tokens`, `generated_tokens`, `ttft_s`, `total_s`, `decode_tps`, `prefill_tps`, `note`) across all 7 phases (50 rows: 49 completed runs + 1 recorded 32K CUDA OOM; the 3 partial Phase 2B rows before OOM leave `total_s` blank because only TTFT/prefill/decode were recovered from runner logs).
- [`results/rtx3060-summary.json`](results/rtx3060-summary.json) — Archived phase summaries (Phases 1–6 + Phase 7 live game generation + Observer Effect RSS/CPU telemetry from the original RTX 3060 run). Note: `run_benchmarks.py` generates a newer `summary.json` schema that splits Phase 4 into separate `phase4_c1`, `phase4_c4`, and `phase4_c6_burst` wall-clock groups.

## Running on Your Own GPU

### Option A — Client-Only Mode (No SSH / Works Against Any OpenAI-Compatible Endpoint)
Run Thermal Soak + Context Sweep + Concurrency Burst against whatever `llama-server` or `vLLM` instance you already have running:

```bash
python3 benchmarks/run_benchmarks.py \
  --client-only \
  --url http://192.0.2.20:8080 \
  --model local-llm \
  --out-dir ./my-gpu-results
```

### Option B — Full Automated 7-Phase Suite (50 Runs, SSH + `systemd` Control on a Linux GPU Node)
Reproduces all 7 phases (1 through 7, including Phase 2B `f16 -fa off` OOM test and Phase 7 live 3,200-token game generation).

> **Safety notice:** Full SSH mode temporarily manages `--service-name` (default `llama-server.service`) on `--port` (default `8080`) while continuously polling GPU/host telemetry every `--poll-interval` seconds (`3s` default) into `summary.json`. Before making any change, `run_benchmarks.py` records whether the unit existed and was active: existing units are backed up and restored to their original state in `try/finally`; newly created temporary units (e.g. `--service-name llama-benchmark.service --port 8081 --url http://192.0.2.20:8081`) are stopped and deleted on exit. If cleanup fails, the script exits with a non-zero exit code (`1`). Every run is flushed immediately to `runs.csv`.

```bash
python3 benchmarks/run_benchmarks.py \
  --url http://192.0.2.20:8080 \
  --ssh-host llm-node-01 \
  --llama-bin /opt/llama.cpp/llama-b13876/llama-server \
  --cuda-lib-dir /opt/llama.cpp/llama-b13876:/opt/llama.cpp/cudart-llama-b13876-bin-ubuntu-cuda-12.8-x64 \
  --model-moe /opt/llm-models/Qwen4-35B-A3B-Uncensored-Q4_K_M.gguf \
  --model-dense /opt/llm-models/Qwen2.5-7B-Instruct-Q4_K_M.gguf \
  --out-dir ./my-gpu-results
```
