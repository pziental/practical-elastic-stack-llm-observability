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

## Optional: Forwarding `llama-server` Logs via `rsyslog` (Zero Credentials on GPU Node)

1. Check that `journald` forwards to syslog. Ubuntu 24.04 and 26.04 ship a drop-in that turns it on:
   ```bash
   systemd-analyze cat-config systemd/journald.conf | grep '^ForwardToSyslog'
   ```
   If that doesn't print `ForwardToSyslog=yes`, enable it:
   ```bash
   sudo mkdir -p /etc/systemd/journald.conf.d
   printf "[Journal]\nForwardToSyslog=yes\n" | sudo tee /etc/systemd/journald.conf.d/10-forward-syslog.conf
   sudo systemctl restart systemd-journald
   ```
2. Copy [`50-llm-logs.conf`](../gpu-node/50-llm-logs.conf) to `/etc/rsyslog.d/` on the GPU node and replace `192.0.2.10` with your observability host. For this Collector, comment out the Logstash action and uncomment the one for port `54526`.

   Leave the framing at its default. If you do set `TCP_Framing="octet-counted"` in `rsyslog`, also set `enable_octet_counting: true` in the `syslog` receiver and `preserve_trailing_whitespaces: true` under its `tcp:` block. Otherwise every line is indexed as raw text.
3. Validate and restart `rsyslog`:
   ```bash
   sudo rsyslogd -N1 && sudo systemctl restart rsyslog
   ```
