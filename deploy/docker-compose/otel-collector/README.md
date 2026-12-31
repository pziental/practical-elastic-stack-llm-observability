# Option 2: Central OpenTelemetry Collector (Zero-Credentials GPU Node — Chapter 11)

This pattern keeps the Linux GPU node (`llm01`) completely free of Elasticsearch passwords or API tokens:
- **Metrics (PULL):** OTel Collector scrapes HTTP `/metrics` endpoints (`llama-server`/`vLLM`, `dcgm-exporter`, `node-exporter`).
- **Logs (PUSH):** The GPU node forwards LLM logs via system `rsyslog` or Docker `--log-driver=syslog` over TCP `54526`.
- **Native Elastic 9 Export:** Writes both metrics and logs into Elasticsearch 9 using `mapping.mode: otel`.

## Quick Start

```bash
cp .env.example .env
# Edit .env: set GPU_NODE_IP and ELASTICSEARCH_PASSWORD
docker compose -f docker-compose.otel.yml up -d
curl -sf http://localhost:13133/
```

## Optional: Forwarding LLM Logs via `rsyslog`

On the GPU node, create `/etc/rsyslog.d/50-llm-otel.conf` (replace `192.0.2.10` with your Elastic host IP):

```text
if ($programname == 'llama-server' or $programname == 'vllm') then {
    action(type="omfwd" target="192.0.2.10" port="54526" protocol="tcp" template="RSYSLOG_SyslogProtocol23Format")
}
```
