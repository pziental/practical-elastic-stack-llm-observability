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

1. On modern Ubuntu/Debian systems where `systemd-journald` does not forward to syslog by default, enable journal forwarding:
   ```bash
   sudo mkdir -p /etc/systemd/journald.conf.d
   printf "[Journal]\nForwardToSyslog=yes\n" | sudo tee /etc/systemd/journald.conf.d/10-forward-syslog.conf
   sudo systemctl restart systemd-journald
   ```
2. Create `/etc/rsyslog.d/50-llm-logs.conf` (replace `192.0.2.10` with your Elastic host IP). Note that OTel Collector's RFC5424 TCP syslog receiver requires `TCP_Framing="octet-counted"`, and you can also forward clean JSON lines directly to Logstash TCP `:5000`:
   ```text
   template(name="llmJsonFmt" type="list" option.jsonf="on") {
     property(outname="@timestamp" name="timereported" dateFormat="rfc3339" format="jsonf")
     property(outname="host.name" name="hostname" format="jsonf")
     property(outname="service.name" name="programname" format="jsonf")
     property(outname="log.level" name="syslogseverity-text" format="jsonf")
     property(outname="message" name="msg" format="jsonf")
   }

   if ($programname == "llama-server" or $programname == "vllm") then {
       # Option A: JSON TCP -> Logstash (:5000 -> logs-llm.logstash-default)
       action(type="omfwd" target="192.0.2.10" port="5000" protocol="tcp" template="llmJsonFmt" queue.type="LinkedList" action.resumeRetryCount="-1")
       # Option B: RFC5424 octet-counted TCP -> OTel Collector (:54526 -> logs-llm.otel-default)
       action(type="omfwd" target="192.0.2.10" port="54526" protocol="tcp" TCP_Framing="octet-counted" template="RSYSLOG_SyslogProtocol23Format" queue.type="LinkedList" action.resumeRetryCount="-1")
   }
   ```
3. Validate and restart `rsyslog`:
   ```bash
   sudo rsyslogd -N1 && sudo systemctl restart rsyslog
   ```
