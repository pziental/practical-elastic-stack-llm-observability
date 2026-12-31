# Option 1: Elastic Agent + Fleet Setup Guide (Chapters 7 & 8)

This deployment option manages telemetry visually through **Kibana → Management → Fleet**, matching Chapters 7 (Elastic Fleet) and 8 (Application & Prometheus Monitoring) of *Practical Elastic Stack*.

---

## Step 1: Generate a Fleet Server Service Token

On the Elastic host (`es01`) where `elastic-stack` is already running:

```bash
docker exec -it es01 /usr/share/elasticsearch/bin/elasticsearch-service-tokens create elastic/fleet-server llm-lab-token
```

Copy the generated token into `.env` as `FLEET_SERVER_SERVICE_TOKEN` and start Fleet Server:

```bash
cp .env.example .env
# Fill in FLEET_SERVER_SERVICE_TOKEN
docker compose -f docker-compose.fleet.yml up -d fleet-server
```

In Kibana (**Management → Fleet → Settings**), verify:
- **Fleet Server hosts:** `http://<ES_HOST>:8220`
- **Elasticsearch hosts:** `http://elasticsearch:9200` (or `http://<ES_HOST>:9200` for external agents)

---

## Step 2: Create an Agent Policy (`llm-gpu-observability-policy`)

1. Open **Management → Fleet → Agent policies → Create agent policy**.
2. Add the **Prometheus** integration (`collector` metricset):
   - **Hosts:**
     - `http://<LLM_NODE_IP>:8080` (`llama-server --metrics`, or `:8000` for `vLLM`)
     - `http://<LLM_NODE_IP>:9400` (`dcgm-exporter`, or `:9835` for `nvidia_gpu_exporter`)
     - `http://<LLM_NODE_IP>:9100` (`node-exporter`, optional when pulling remotely)
   - **Metrics Path:** `/metrics`
   - **Period:** `5s`
   - **Use types:** `true`
   - **Rate counters:** `true`
3. Add **System** integration (if running Elastic Agent directly on the GPU node).
4. Add **Custom Logs** / **Container Logs** (Filebeat under Elastic Agent) for local LLM logs, or **Custom TCP Logs** on port `54526` for remote syslog ingestion.

---

## Step 3: Enroll Elastic Agent

Copy `FLEET_ENROLLMENT_TOKEN` from **Fleet → Agents → Add agent** into `.env` and start the agent:

```bash
docker compose -f docker-compose.fleet.yml --profile agent up -d elastic-agent
```
