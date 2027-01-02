---
name: elastic-llm-observability
description: >-
  Guides an AI agent through adding end-to-end Elastic Stack 9.x observability
  (Elasticsearch, Kibana, Logstash Grok, Metricbeat, Elastic Agent/Fleet,
  OpenTelemetry Collector, and GPU/LLM exporters) to any local or enterprise
  LLM inference host running llama-server, vLLM, or Ollama. Use when the user
  asks to monitor an LLM server, track GPU/VRAM/tokens-per-second metrics in
  Kibana, adapt this repository to their own hosts and hardware, or
  troubleshoot missing LLM/GPU telemetry.
---

# Elastic Stack LLM & GPU Observability Skill

Use this runbook to adapt this repository to a user's own hosts, GPU hardware,
and Elastic Stack environment without breaking existing services or leaking
secrets.

> **Companion know-how for:** *Practical Elastic Stack: Mastering Elasticsearch,
> Kibana, Beats, and Logstash* (BPB Publications, ISBN `978-93-7854-795-9`). See
> [references/book-chapter-map.md](./references/book-chapter-map.md) for chapter
> cross-references,
> [references/metrics-catalog.md](./references/metrics-catalog.md) for verified
> Prometheus & Logstash fields, and `docs/benchmarks-rtx3060.md` for live field
> benchmarks.

---

## Non-Negotiable Safety Rules

1. **Audit before modifying:** Always inspect listening ports (`ss -tulpn`),
   running containers (`docker ps -a`), disk space (`df -h`), and existing HTTP
   services before deploying anything on a shared host. Never overwrite or stop
   existing stacks or reverse proxies.
2. **Respect host constraints:** Keep GPU nodes Docker-free if requested —
   deploy `nvidia_gpu_exporter`, `prometheus-node-exporter`, and `llama-server`
   natively via `systemd`, and keep **zero Elasticsearch credentials** on the
   GPU host (pull metrics centrally + push logs over TCP).
3. **Zero secrets in Git:** Parameterize all credentials, tokens, and real host
   IPs in local `.env` files copied from `.env.example`. Never commit `.env`
   files, API keys, Fleet tokens, or internal LAN IPs.

---

## Workflow

### Step 1: Discover Target Environment (Read-Only)

Gather the user's topology before choosing configs:

1. **Observability host (`obs-host` / `es01` or existing enterprise cluster):**
   - Ask whether to spin up the lab Elastic Stack 9.2.3
     (`deploy/docker-compose/elastic-stack/`) or connect to an existing cluster.
   - Verify free ports (`9200`, `5601`, `5000`, `5044`, `54526`, `8220`) and
     free disk space (set byte disk watermarks on single-node labs if needed).
2. **LLM inference node(s) (`llm-node-01` or GPU servers):**
   - Check OS, architecture, GPU SKU, VRAM, RAM, and driver status:
     ```bash
     uname -a && free -h && nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader
     ```
   - Check which LLM engine is running or desired:
     - **`llama-server` (`llama.cpp`)** — enable `--metrics` (`:8080/metrics`),
       `-ctk q8_0 -ctv q8_0 -fa on --jinja`, and `--moe-cache-fit` for MoE models
       larger than VRAM. Set `TimeoutStopSec=10` in `systemd` and verify
       `LD_LIBRARY_PATH` includes `cudart` so `llama-server` never falls back
       silently to CPU-only!
     - **`vLLM`** — native Prometheus `/metrics` on `:8000/metrics`.
     - **`Ollama`** — log-based ingestion via `rsyslog`/Logstash or Filebeat.

---

### Step 2: Select GPU Exporter & Collector Pattern

Choose the right exporter for the actual GPU SKU (verified in
`docs/benchmarks-rtx3060.md` and `docs/collectors-comparison.md`):

#### GPU Telemetry Exporter
- **Consumer GeForce RTX GPUs (RTX 3060 / 3090 / 4090 / 5090) -> PRIMARY: `nvidia_gpu_exporter` (`:9835/metrics`):**
  - Exposes explicit throttling flags
    (`nvidia_smi_clocks_event_reasons_sw_power_cap`, `hw_thermal_slowdown`),
    SM/memory clocks, fan %, and memory controller utilization.
  - Ultra-light footprint: **~25 MB RAM**, 0.2% CPU, 14 MB static Go binary.
- **Datacenter GPUs (A100 / H100 / L40S) or Optional A/B Comparison -> `dcgm-exporter` (`:9400/metrics`):**
  - On consumer GeForce cards NVIDIA disables `DCGM_FI_PROF_*`. It uses ~575 MB RAM
    and collects every 30 s by default (`--collect-interval`, in ms).
  - If deploying DCGM 4.10+, use the curated
    `deploy/docker-compose/gpu-node/rtx-counters.csv` (uses
    `DCGM_EXP_CLOCK_EVENTS_COUNT`, not deprecated `DCGM_FI_DEV_CLOCK_THROTTLE_REASONS`,
    and quotes commas in help text).
- **Host OS metrics (`prometheus-node-exporter`, `:9100/metrics`):** Always
  include host CPU, RAM, and load average so Kibana detects `--cpu-moe` / PCIe
  offload starvation immediately.

#### Collector Layer (Pick One)
1. **Option 1 — Verified Reference Path: Remote Metricbeat 9.2.3 + Logstash Grok (Ch. 3 & 5):**
   - Config: `deploy/docker-compose/metricbeat-central/` +
     `deploy/docker-compose/logstash/pipeline/llm-logs.conf`
   - Zero Elastic credentials on the GPU host: Metricbeat pulls HTTP `/metrics`
     every 5s, while `journald` (`ForwardToSyslog=yes`) + `rsyslog` pushes
     `llama-server` logs over TCP JSON to Logstash `:5000`, where Grok extracts
     exact `llm.decode_tps`, `llm.prefill_tps`, `llm.stream_tg_3s_tps`,
     `llm.prompt_tokens`, and `llm.generated_tokens`.
   - **Elastic 9.2.3 gotchas:** Metricbeat requires `--strict.perms=false`
     (double dash) and boolean `setup.ilm.enabled: true` (not `"auto"`).
2. **Option 2 — Central OpenTelemetry Collector (Zero-credentials GPU node, Ch. 11):**
   - Config: `deploy/docker-compose/otel-collector/`
   - Pulls Prometheus `/metrics` and receives RFC 5424 syslog TCP on `:54526`
     (newline framing, the default on both sides).
3. **Option 3 — Elastic Agent + Fleet (Kibana UI-driven, Ch. 7 & 8):**
   - Config: `deploy/docker-compose/fleet-agent/`
   - Best for managing larger multi-GPU fleets centrally from Kibana UI.

---

### Step 3: Parameterize & Deploy

1. Copy `.env.example` -> `.env` for each selected component and set `chmod 600 .env`.
2. Replace `CHANGE_ME_...` passwords/tokens and RFC 5737 placeholders
   (`192.0.2.10`, `192.0.2.20`) with the user's real hostnames/IPs.
3. To ship `llama-server` logs, copy `deploy/docker-compose/gpu-node/50-llm-logs.conf`
   to `/etc/rsyslog.d/` on the GPU host and restart `rsyslog`. `journald` must have
   `ForwardToSyslog=yes`: Ubuntu 24.04 and 26.04 ship it, elsewhere check
   `systemd-analyze cat-config systemd/journald.conf`.
4. Start services in order:
   1. Elastic Stack 9.2.3 (`elasticsearch` healthy -> `es-init` -> `kibana` healthy)
   2. GPU + Host + LLM exporters on `llm-node-01`
   3. Chosen collector (`metricbeat` + `logstash`, OR `otel-collector`, OR `fleet-agent`)
5. Import `dashboards/kibana/llm-gpu-observability-dashboard.ndjson` (18-panel
   dual-DataView Lens dashboard with Range-MAX KPIs).

---

### Step 4: Verify End-to-End Ingestion

Do not declare success until all five checks pass:

1. **Confirm GPU is actually loaded (no silent CPU fallback):**
   ```bash
   nvidia-smi --query-gpu=memory.used,utilization.gpu,power.draw --format=csv
   ```
   Verify `memory.used > 1500 MiB` after `llama-server` reports `/health` OK.
2. **Exporters reachable from the observability host:**
   ```bash
   curl -sf http://<LLM_HOST>:8080/metrics | head -n 10   # llama-server
   curl -sf http://<LLM_HOST>:9835/metrics | head -n 10   # nvidia_gpu_exporter
   curl -sf http://<LLM_HOST>:9100/metrics | head -n 10   # node_exporter
   ```
3. **Elasticsearch receiving both metrics and Logstash-parsed LLM logs:**
   ```bash
   curl -sf -u elastic:<PASSWORD> http://<ES_HOST>:9200/_cluster/health?pretty
   curl -sf -u elastic:<PASSWORD> "http://<ES_HOST>:9200/metricbeat-*/_count"
   curl -sf -u elastic:<PASSWORD> "http://<ES_HOST>:9200/logs-llm.logstash-default/_count"
   ```
4. **Run synthetic traffic to validate Kibana transitions:**
   ```bash
   python3 scripts/load-test/load_test.py --url http://<LLM_HOST>:8080 --phase all
   ```
   Confirm Range-MAX KPIs populate (`llm.decode_tps`, `llm.prefill_tps`, active
   vs. deferred slots, GPU util, VRAM, power).
5. **Confirm pre-existing services are untouched:** Re-verify `docker ps` and
   existing HTTP endpoints on shared hosts.

---

### Step 5: Follow-Up Automation Scope

Keep current deployments simple and transparent via Docker Compose (and native
`systemd` packages on GPU hosts). Multi-host provisioning and Kubernetes
orchestration are tracked as dedicated follow-ups:
- **Container Orchestration (`deploy/kubernetes/`):** Elastic Cloud on
  Kubernetes (ECK), Helm charts, and NVIDIA GPU Operator.
- **Infrastructure & Config Automation (`deploy/automation/`):** Ansible
  playbooks and Terraform modules.
