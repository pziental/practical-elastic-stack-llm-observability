## Summary
<!-- Briefly describe what this PR adds or changes and why -->

## Scope
- [ ] `deploy/docker-compose/` (VM / Docker Compose)
- [ ] `deploy/kubernetes/` (Kubernetes / ECK / Helm)
- [ ] `dashboards/kibana/` (Kibana Lens dashboards / saved objects)
- [ ] `scripts/` (Load testing / automation)
- [ ] `docs/` (Architecture, guides, README)

## Pre-Merge Checklist
- [ ] No secrets, tokens, or real `.env` files are included (only `.env.example` with placeholders)
- [ ] No private LAN IPs or internal credentials are hardcoded (uses env vars or RFC 5737 example IPs)
- [ ] Configuration syntax verified (Compose / YAML / JSON / Python)
- [ ] Relevant documentation (`README.md` or `docs/`) updated
