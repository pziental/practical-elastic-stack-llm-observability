# Logstash Pipeline for LLM Logs (Chapter 3)

Optional Logstash layer for parsing, normalizing, and enriching LLM server logs (`llama-server`, `vLLM`, `Ollama`) into Elastic Common Schema (ECS) fields before indexing into Elasticsearch.

## Quick Start
```bash
cp .env.example .env
# Edit .env with your Elasticsearch credentials
docker compose up -d
```

- Beats input listens on TCP `5044` (Filebeat / Elastic Agent output).
- Syslog/TCP JSON input listens on TCP `5000`.
