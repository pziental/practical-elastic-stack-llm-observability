# Contributing & Git Workflow

This repository follows a clean **trunk-based feature-branch workflow** where `main` stays deployable and every change arrives via a Pull Request.

## Branch Naming Convention

Use short-lived branches created from `main`:

```text
<type>/ELK-<NNNN>-<short-kebab-description>
```

Allowed `<type>` prefixes:
- `feat/` — New configurations, exporters, pipelines, dashboards, or scripts (e.g., `feat/ELK-0003-docker-compose-lab-stack`)
- `docs/` — Architecture notes, README updates, guides (e.g., `docs/ELK-0002-architecture-and-collectors`)
- `fix/` — Bug fixes in manifests, scripts, or queries (e.g., `fix/ELK-0010-dcgm-counter-csv`)
- `refactor/` — Restructuring without changing behavior
- `chore/` — CI, templates, maintenance

## Commit Messages (Conventional Commits)

Keep commits atomic and focused on one logical change:

```text
<type>(<scope>): <imperative summary>

Optional body explaining why the change was made.
```

Examples:
- `feat(docker-compose): add Fleet Server and Elastic Agent stack`
- `docs(architecture): document chapter mapping to Practical Elastic Stack`
- `feat(k8s): add ECK Elasticsearch and Kibana base manifests`

## Security & Public Hygiene Rules

Before opening a Pull Request, verify:
1. **No secrets or tokens:** Never commit `.env` files, real passwords, API keys, Fleet service tokens, or private keys. Always provide `.env.example` with `CHANGE_ME_...` placeholders.
2. **No private infrastructure details:** Do not hardcode internal production IPs, private DNS domains, or SSH keys. Use RFC 5737 documentation IPs (`192.0.2.x`, `198.51.100.x`, `203.0.113.x`) or logical example hostnames (`es01.example.local`, `llm01.example.local`).
3. **Environment predictability:** Place Docker Compose/VM manifests under `deploy/docker-compose/` and Kubernetes/ECK manifests under `deploy/kubernetes/`.
