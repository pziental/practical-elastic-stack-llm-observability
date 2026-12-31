---
name: elastic-llm-observability
description: >-
  Guides an AI agent through adding end-to-end Elastic Stack observability
  (Elasticsearch, Kibana, Fleet/Elastic Agent, OpenTelemetry Collector, Beats,
  Logstash, and GPU/LLM exporters) to any local or enterprise LLM inference host
  running llama-server, vLLM, or Ollama. Use when the user asks to monitor an
  LLM server, track GPU/VRAM/tokens-per-second metrics in Kibana, adapt this
  repository to their own hosts and hardware, or troubleshoot missing LLM/GPU
  telemetry.
---

# Elastic Stack LLM & GPU Observability Skill

Use this runbook to adapt this repository to a user's own hosts, GPU hardware,
and Elastic Stack environment without breaking existing services or leaking
secrets.

> **Companion know-how for:** *Practical Elastic Stack: Mastering Elasticsearch,
> Kibana, Beats, and Logstash* (BPB Publications). See
> [references/book-chapter-map.md](./references/book-chapter-map.md) for chapter
> cross-references and
> [references/metrics-catalog.md](./references/metrics-catalog.md) for exact
> Prometheus metric names.

---

## Non-Negotiable Safety Rules

1. **Audit before modifying:** Always inspect listening ports (`ss -tulpn`),
   running containers (`docker ps -a`), disk space (`df -h`), and existing HTTP
   services before deploying anything on a shared host. Never overwrite or stop
   existing stacks or reverse proxies.
2. **Respect host constraints:** If a GPU or target node should stay
   Docker-free, deploy exporters natively (e.g., `prometheus-node-exporter` via
   OS package manager / `systemd`) instead of installing Docker.
3. **Zero secrets in Git:** Parameterize all credentials, tokens, and real host
   IPs in local `.env` files copied from `.env.example`. Never commit `.env`
   files, API keys, Fleet tokens, or internal LAN IPs.

---

## Workflow

### Step 1: Discover Target Environment (Read-Only)

Gather the user's topology before choosing configs:

1. **Elastic Stack host (`es01` or existing enterprise cluster):**
   - Ask whether they want to spin up the lab Elastic Stack
     (`deploy/docker-compose/elastic-stack/`) or connect to an existing
     Elasticsearch/Kibana cluster (confirm version, auth, TLS).
   - Verify free ports (`9200`, `5601`, `8220`, `5044`, `54526`) and free disk
     space.
2. **LLM inference node(s) (`llm01` or GPU servers):**
   - Check OS, architecture, GPU model, VRAM, and driver status:
     ```bash
     uname -a && nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader
     ```
   - Check which LLM engine is running or desired:
     - **`llama-server` (`llama.cpp`)** — enable `--metrics` (`:8080/metrics`)
     - **`vLLM`** — native Prometheus `/metrics` on `:8000/metrics`
     - **`Ollama`** — log-based ingestion via Filebeat/Elastic Agent (or a
       metrics proxy if Prometheus metrics are needed)
   - Check whether Docker + NVIDIA Container Toolkit are installed or if native
     exporters are preferred.

---

### Step 2: Select GPU Exporter & Collector Pattern

Choose the simplest pattern that matches the user's hardware and security model
(details in `docs/collectors-comparison.md`):

#### GPU Telemetry Exporter
- **Primary (`dcgm-exporter`, `:9400/metrics`):** Start with
  `deploy/docker-compose/gpu-node/docker-compose.dcgm.yml` and curated
  `rtx-counters.csv`. On consumer GeForce RTX GPUs, verify which `DCGM_FI_DEV_*`
  fields are exposed; keep `DCGM_FI_PROF_*` commented unless supported.
- **Fallback (`nvidia_gpu_exporter`, `:9835/metrics`):** Use when DCGM is
  unavailable or restricted by driver/host policy.
- **Host OS metrics (`node_exporter`, `:9100/metrics`):** Always include host
  CPU/RAM metrics so Kibana reveals VRAM-to-RAM spills and CPU offload.

#### Collector Layer (Pick One)
1. **Option 1 — Elastic Agent + Fleet (Kibana UI-driven, Ch. 7 & 8):**
   - Config: `deploy/docker-compose/fleet-agent/`
   - Best when the user wants visual policy management in Kibana (`Prometheus`,
     `System`, `Custom Logs` / `Custom TCP Logs`).
   - Supports **remote-pull mode** (agent on `es01` scrapes `llm01` over HTTP)
     to keep Elasticsearch credentials off the GPU node.
2. **Option 2 — Central OpenTelemetry Collector (Zero-credentials GPU node, Ch. 11):**
   - Config: `deploy/docker-compose/otel-collector/`
   - Pulls Prometheus `/metrics` from `llm01` and receives `syslog` TCP logs on
     `:54526`, exporting both to Elasticsearch 9 in native `otel` mapping mode.
3. **Option 3 — Classic Beats + Logstash (Ch. 3, 5 & 8):**
   - Config: `deploy/docker-compose/gpu-node/metricbeat.yml` +
     `deploy/docker-compose/logstash/`
   - Best for quick standalone scraping without Fleet Server or custom grok/ECS
     log pipelines in Logstash.

---

### Step 3: Parameterize & Deploy

1. Copy `.env.example` → `.env` for each selected component and set `chmod 600 .env`.
2. Replace `CHANGE_ME_...` passwords/tokens and RFC 5737 placeholders
   (`192.0.2.10`, `192.0.2.20`) with the user's real hostnames/IPs.
3. Start services in order:
   1. Elastic Stack (`elasticsearch` healthy → `es-init` → `kibana` healthy)
   2. GPU + Host + LLM exporters on `llm01`
   3. Chosen collector (`fleet-agent` OR `otel-collector` OR `metricbeat`/`logstash`)

---

### Step 4: Verify End-to-End Ingestion

Do not declare success until all four checks pass:

1. **Exporters reachable from the collector host:**
   ```bash
   curl -sf http://<LLM_HOST>:8080/metrics | head -n 10   # LLM engine
   curl -sf http://<LLM_HOST>:9400/metrics | head -n 10   # GPU exporter
   curl -sf http://<LLM_HOST>:9100/metrics | head -n 10   # node_exporter
   ```
2. **Elasticsearch cluster healthy & receiving documents:**
   ```bash
   curl -sf -u elastic:<PASSWORD> http://<ES_HOST>:9200/_cluster/health?pretty
   curl -sf -u elastic:<PASSWORD> "http://<ES_HOST>:9200/_cat/data_streams?v"
   ```
3. **Run synthetic traffic to validate Kibana transitions:**
   ```bash
   python3 scripts/load-test/load_test.py --url http://<LLM_HOST>:8080 --phase all
   ```
   Confirm visible phase transitions (Baseline → Concurrency Burst → Long
   Context) in decode `tok/s`, `kv_cache_usage_ratio`, `requests_deferred`, GPU
   utilization, VRAM, and temperature.
4. **Confirm pre-existing services are untouched:** Re-verify `docker ps` and
   existing HTTP endpoints on shared hosts.

---

### Step 5: Follow-Up Automation Scope (Do Not Over-Engineer Yet)

Keep current deployments simple and transparent via Docker Compose (and native
`systemd` packages where Docker is unwanted). Multi-host provisioning and
orchestration automation are tracked as dedicated follow-ups:
- **Infrastructure & Config Automation (`deploy/automation/`):** Ansible
  playbooks (native exporter rollouts, GPU node prep) and Terraform modules.
- **Container Orchestration (`deploy/kubernetes/`):** Elastic Cloud on
  Kubernetes (ECK), Helm charts, and NVIDIA GPU Operator.
