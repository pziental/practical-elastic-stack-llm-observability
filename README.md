# Practical Elastic Stack: End-to-End LLM & GPU Observability

> Companion repository for [**Practical Elastic Stack: Mastering Elasticsearch, Kibana, Beats, and Logstash**](https://www.amazon.com/dp/9378547958) (BPB Publications, ISBN `978-93-7854-795-9`) by **Piotr Ziental** ([ziental.com](https://ziental.com/?lang=en)).
>
> **Full Engineering Deep Dive & 7 Controlled Benchmarks:** [Observing Local LLM Inference with the Elastic Stack on an RTX 3060 12 GB](https://ziental.com/blog/llm-observability-elastic-stack.html) · **Interactive Demo Games:** [Local LLM Arcade](https://ziental.com/arcade/)

This repository provides a reproducible, modular observability stack for monitoring **local LLM inference** (`llama-server`, `vLLM`, or `Ollama`) and **NVIDIA GPU hardware** on **Elastic Stack 9.2.3** (Elasticsearch, Kibana, Logstash, Metricbeat, Elastic Agent/Fleet, and OpenTelemetry Collector).

It is structured to evolve cleanly across deployment targets: starting with **Docker Compose on Linux VMs / bare-metal hosts** (with **zero Docker and zero Elastic credentials on the GPU node**) and expanding toward **Kubernetes (ECK, Helm, and NVIDIA GPU Operator)** and **Ansible/Terraform** automation.

![18-Panel Kibana 9 Lens LLM and NVIDIA RTX 3060 Observability Dashboard](docs/images/kibana-llm-gpu-dashboard.png)

---

## Architecture Overview

```text
+---------------------------------------------------+          +---------------------------------------------------+
|  LLM Inference Node (e.g. llm-node-01, Native)    |          |  Observability Host (e.g. obs-host, Docker)       |
|  Zero Docker · Zero Elasticsearch credentials     |          |                                                   |
|                                                   |  HTTP    |  - Elasticsearch 9.2.3 (:9200)                    |
|  - llama-server / vLLM (:8080 /metrics)           |  PULL    |  - Kibana 9.2.3 (:5601) — 18-Panel Lens Dashboard |
|  - nvidia_gpu_exporter (:9835 /metrics) [PRIMARY] | <------- |  - Metricbeat 9.2.3 (5s Prometheus scrape)        |
|      NVML metrics, throttle flags · 24.6 MB RAM   |          |  - Logstash 9.2.3 (:5000 TCP JSON + Grok parser)  |
|  - dcgm-exporter (:9400 /metrics) [A/B / A100+]   |          |      parses print_timing -> llm.decode_tps        |
|      no PROF_* on GeForce RTX · 575 MB RAM        |          |  - OpenTelemetry Collector (:54526 RFC5424 TCP)   |
|  - node_exporter (:9100 /metrics)                 |  TCP     |  - Optional Option B: Elastic Fleet + Agent       |
|  - journald -> rsyslogd (5.8 MB RAM)              | -------> |  - Optional cross-check: Prometheus + Grafana     |
+---------------------------------------------------+  PUSH    +---------------------------------------------------+
                                                                 ^
+---------------------------------------------------+            |
|  Load Generator (scripts/load-test/load_test.py)  | -----------+
|  Baseline -> Burst -> Long Context                |
+---------------------------------------------------+
```

### Why `nvidia_gpu_exporter` Is Primary on Consumer GeForce RTX Cards
Live A/B validation on an **NVIDIA GeForce RTX 3060 12 GB** (full data in [`docs/benchmarks-rtx3060.md`](docs/benchmarks-rtx3060.md)) showed that NVIDIA disables `DCGM_FI_PROF_*` profiling counters on consumer GeForce GPUs:
- **`nvidia_gpu_exporter` (`:9835`, NVML):** explicit `sw_power_cap` and `hw_thermal_slowdown` throttling flags, SM/memory clocks, fan %, memory controller util, **24.6 MB RAM**, **0.2% CPU**, 14 MB static Go binary.
- **`dcgm-exporter` + `nv-hostengine` (`:9400`):** no `DCGM_FI_PROF_*` counters on GeForce RTX, **575.3 MB RAM**, and ~4.2 GB of DCGM/CUDA packages. It collects every 30 s by default (`--collect-interval`, in ms). Keep `dcgm-exporter` for datacenter A100/H100/L40S clusters; use `nvidia_gpu_exporter` on consumer RTX GPUs.

### What You Can Observe in Kibana (18-Panel Dual-DataView Dashboard)
- **Exact Per-Request & Streaming LLM Speed (Logstash Grok -> `logs-llm*`, Ch. 3):** `llm.decode_tps`, `llm.prefill_tps`, real-time 3s `llm.stream_tg_3s_tps`, `llm.prompt_tokens`, `llm.generated_tokens`, and `llm.total_time_ms` parsed directly from `llama-server` `print_timing` logs.
- **LLM Concurrency & Capacity Queueing (Metricbeat -> `metricbeat-*`, Ch. 5):** `llamacpp:requests_processing`, `llamacpp:requests_deferred` (queue alert signal), and `llamacpp:n_busy_slots_per_decode`.
- **NVIDIA GPU Hardware & Throttling (`nvidia_gpu_exporter` + optional `dcgm-exporter` A/B):** GPU compute vs. memory controller utilization, VRAM used/free staircase, power draw vs. enforced power limit, temperature, SM/memory clocks, and `sw_power_cap` / `hw_thermal_slowdown`.
- **Host & MoE Offload Diagnostics (`node_exporter`):** `node_load1` / `node_load5`, CPU %, and available RAM to spot CPU/PCIe offload starvation (`--cpu-moe`) in seconds.

---

## Verified RTX 3060 12 GB Benchmark Highlights

50 runs in 7 phases, about 10 minutes of inference. Full report in [`docs/benchmarks-rtx3060.md`](docs/benchmarks-rtx3060.md):

| Finding / Tweak | Measured Impact on RTX 3060 12 GB (`Qwen4-35B-A3B` MoE vs. `Qwen2.5-7B`) |
|---|---|
| **KV `q8_0` + Flash Attention (`-fa on`) vs. `f16 -fa off`** | **2.3x faster prefill** (`1,982` vs. `874 tok/s`), **+62% decode** at 16K; avoids **32K CUDA OOM crash (`11,909 MiB`)** and scales cleanly to **56K @ 63.3 tok/s** |
| **Context Allocation (`-c 16K` vs. `64K` vs. `128K`)** | A larger `-c` leaves less VRAM for the expert cache: room for `45%` vs. `41%` vs. `35%` of expert weights. On the same four short prompts: `72.4` vs. `69.6` vs. `69.7 tok/s` |
| **Naive `--cpu-moe` Offload Signature** | Speed drops **5.5x** (`71.1 -> 12.9 tok/s`), GPU util falls to **12.2%** (`49.7 W`), while Host `load1` spikes to **13.50** (CPU `98.1%`) |
| **Concurrency (`--parallel 4`)** | End-to-end wall-clock throughput scales **+103% (`63.69 -> 129.5 tok/s`)** from 1 to 4 concurrent requests; 6-request burst triggers `requests_deferred = 2` |
| **Dense 7B vs. 35B-A3B MoE** | On short prompts the dense 7B hits the **170 W power limit** (`sw_power_cap=1` in 11 samples, `66.2 tok/s`), while the MoE runs at **`71.1 tok/s`** and peaks **27 W lower** (`143.6 W`, no power-cap samples). On 2K–56K prompts the MoE hits the limit too (10 samples) |
| **Observer Effect (GPU Node Overhead)** | `nvidia_gpu_exporter` (`24.6 MB`) + `node_exporter` (`25.4 MB`) + `rsyslogd` (`5.8 MB`) = **~56 MB RAM total** (10x lighter than DCGM alone) |

---

## Repository Structure

```text
.
├── .agents/skills/elastic-llm-observability/   # Portable AI Agent Skill (Antigravity / Claude Code / Codex)
├── .claude/skills/elastic-llm-observability    # Symlink for Claude Code auto-discovery
├── docs/
│   ├── architecture.md                         # End-to-end architecture & book chapter mapping
│   ├── benchmarks-rtx3060.md                   # 7-phase controlled RTX 3060 tuning & observer-effect report
│   └── collectors-comparison.md                # Fleet vs. OpenTelemetry vs. Beats + NVML vs. DCGM field notes
├── benchmarks/
│   ├── README.md                               # Methodology, hardware/model provenance & how to reproduce
│   ├── run_benchmarks.py                       # Parameterized multi-phase LLM tuning harness
│   └── results/                                # Sanitized raw RTX 3060 run CSV & summary JSON
├── deploy/
│   ├── docker-compose/                         # Target 1: VMs / bare-metal Docker hosts (Elastic Stack 9.2.3)
│   │   ├── elastic-stack/                      # Elasticsearch 9.2.3 + Kibana 9.2.3
│   │   ├── metricbeat-central/                 # DEFAULT: Remote Prometheus pull (:8080/:9835/:9400/:9100), zero creds on GPU host
│   │   ├── logstash/                           # DEFAULT: Logstash Grok pipeline for llama-server print_timing logs (Ch. 3)
│   │   ├── otel-collector/                     # Alternative: Central OpenTelemetry Collector (RFC5424 syslog, Ch. 11)
│   │   ├── fleet-agent/                        # Alternative: Elastic Fleet Server + Elastic Agent (Ch. 7)
│   │   └── gpu-node/                           # llama-server baseline script, DCGM 4.10 CSV, optional local Metricbeat
│   ├── kubernetes/                             # Target 2 (Roadmap): ECK, Helm, NVIDIA GPU Operator (Ch. 9)
│   └── automation/                             # Target 3 (Roadmap): Ansible & Terraform provisioning
├── dashboards/
│   └── kibana/
│       └── llm-gpu-observability-dashboard.ndjson  # Ready-to-import 18-panel Kibana 9 Lens dashboard (Range-MAX KPIs)
├── scripts/
│   └── load-test/load_test.py                  # Zero-dependency Python load generator
├── AGENTS.md / CLAUDE.md                       # AI coding agent instructions
├── CONTRIBUTING.md                             # Branching, PR workflow, and secret-hygiene rules
└── LICENSE
```

---

## Quick Start (Docker Compose)

> **Security note:** All configurations are parameterized through `.env.example` files with RFC 5737 example IPs (`192.0.2.x`). Never commit `.env` files, real credentials, API tokens, or private LAN IPs.

1. **Start Elasticsearch 9.2.3 and Kibana 9.2.3** on your observability host (`obs-host`):
   ```bash
   cd deploy/docker-compose/elastic-stack
   cp .env.example .env
   # Edit .env and replace placeholder passwords
   docker compose up -d
   ```
2. **Start GPU telemetry and LLM inference** natively on your Linux GPU node (`llm-node-01`):
   - Primary GPU exporter for GeForce RTX: [`nvidia_gpu_exporter`](https://github.com/utkuozdemir/nvidia_gpu_exporter) on `:9835/metrics` (see `deploy/docker-compose/gpu-node/` for `start-llama-server.sh` and `rtx-counters.csv` for optional DCGM 4.10 A/B comparison).
   - Log forwarding: copy [`50-llm-logs.conf`](deploy/docker-compose/gpu-node/50-llm-logs.conf) to `/etc/rsyslog.d/` on the GPU node, replace `192.0.2.10` with your observability host and run `sudo rsyslogd -N1 && sudo systemctl restart rsyslog`. It sends JSON to Logstash; the action for the OpenTelemetry Collector is in the same file, commented out.
3. **Connect metric & log collection** (pick your path):
   - **Central Metricbeat 9.2.3 + Logstash Grok (Default Verified Reference Path — Chapters 3 & 5):** `deploy/docker-compose/metricbeat-central/` (pulls `:8080`, `:9835`, `:9400`, `:9100` remotely — feeds all 18 dashboard panels with zero Elastic credentials on the GPU node) + `deploy/docker-compose/logstash/`.
   - **OpenTelemetry Collector (Chapter 11):** `deploy/docker-compose/otel-collector/` (Prometheus pull + RFC 5424 syslog push).
   - **Elastic Agent + Fleet (Chapter 7):** `deploy/docker-compose/fleet-agent/` (UI-managed policies for larger GPU fleets).
4. **Import the 18-panel Kibana dashboard** (`dashboards/kibana/llm-gpu-observability-dashboard.ndjson`) via **Stack Management -> Saved Objects -> Import**.
5. **Run the load generator** to populate all panels:
   ```bash
   python3 scripts/load-test/load_test.py --url http://<LLM_NODE_HOST>:8080 --phase all
   ```

### Using the Included AI Agent Skill
Clone the repo and ask **Antigravity (`agy`)**, **Claude Code**, or **Codex** to follow `.agents/skills/elastic-llm-observability/SKILL.md` — it encodes the hardware discovery flow, `nvidia_gpu_exporter` vs. DCGM decision tree, Metricbeat 9.2.3 flags, and Logstash Grok patterns so your agent adapts the stack to your exact GPU and hosts.

---

## Roadmap

- [x] **Phase 1 — Foundation:** Multi-environment repo layout, architecture ADRs, and parameterized Docker Compose stacks (`elastic-stack`, `gpu-node`, `fleet-agent`, `otel-collector`, `logstash`, `load-test`)
- [x] **Phase 2 — Live RTX 3060 Lab & 7-Phase Benchmarks:** A/B validation of `nvidia_gpu_exporter` vs. `dcgm-exporter`, `llama-server` Logstash Grok parser, 7-phase controlled tuning report (`docs/benchmarks-rtx3060.md`), and live Claude Code session telemetry
- [x] **Phase 3 — Kibana 9 Dashboard & Flagship Article:** Exported 18-panel dual-dataview Kibana Lens `.ndjson` with Range-MAX KPIs, portable AI Agent Skill, and full published article on [ziental.com](https://ziental.com/blog/llm-observability-elastic-stack.html)
- [ ] **Phase 4 — Kubernetes & Cloud-Native:** ECK (Elastic Cloud on Kubernetes), Helm values, and NVIDIA GPU Operator manifests under `deploy/kubernetes/`
- [ ] **Phase 5 — Provisioning Automation:** Zero-touch Ansible playbooks and Terraform modules under `deploy/automation/`

---

## Book Reference

Every layer of this repository maps directly to chapters in [**Practical Elastic Stack: Mastering Elasticsearch, Kibana, Beats, and Logstash**](https://www.amazon.com/dp/9378547958):
- **Chapters 1 & 2:** Introduction to the Elastic Stack; Installation and Configuration of Elastic Stack Components
- **Chapter 3:** Data Processing and Transformation with Logstash (`grok`, `mutate` for `llama-server` `print_timing` logs)
- **Chapter 4:** Data Visualization and Analysis with Kibana (18-panel Lens dashboard combining metrics and logs)
- **Chapter 5:** Collecting Data from Diverse Sources with Beats (remote Prometheus scraping with Metricbeat 9.2.3)
- **Chapter 7:** Centralized Agent Management with Elastic Fleet
- **Chapter 9:** Scaling and Optimizing the Elastic Stack (Docker, ILM, and upcoming Kubernetes/ECK)
- **Chapter 11:** Achieving Observability and Future of Elastic Stack (correlating GPU metrics with inference logs for RCA)

---

## License

MIT License — see [LICENSE](LICENSE).
