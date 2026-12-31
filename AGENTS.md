# AGENTS.md — Practical Elastic Stack LLM Observability

Instructions for AI coding and operations agents (Antigravity `agy`, Codex,
Cursor, Claude Code, etc.) working with this repository.

## 1. Primary Skill
Load and follow the workspace skill whenever helping a user monitor an LLM /
GPU host or adapt these configs to their infrastructure:
- `.agents/skills/elastic-llm-observability/SKILL.md`

## 2. Repository Layout
- `deploy/docker-compose/` — Parameterized VM / bare-metal Docker Compose stacks (`elastic-stack`, `fleet-agent`, `otel-collector`, `gpu-node`, `logstash`)
- `deploy/kubernetes/` — Future Kubernetes / ECK / NVIDIA GPU Operator target
- `deploy/automation/` — Future Infrastructure-as-Code & configuration management follow-up (Ansible / Terraform)
- `dashboards/kibana/` — Exported Kibana Lens `.ndjson` dashboards
- `scripts/load-test/` — Zero-dependency Python LLM load generator
- `docs/` — Architecture overview and collector comparison ADRs

## 3. Git & Security Guardrails
- **Branching:** Always work on short-lived feature branches from `main` using `<type>/ELK-<NNNN>-<kebab-description>` (`feat/`, `docs/`, `fix/`, `chore/`) and open a Pull Request into `main`.
- **Commits:** Use clear, atomic Conventional Commits explaining what changed and why.
- **No Secrets / No Private Infra:** Never commit `.env` files, real passwords, Fleet tokens, SSH keys, or internal production IPs. Only commit `.env.example` (`CHANGE_ME_...`) and RFC 5737 documentation IPs (`192.0.2.x`).
