# Kubernetes Deployment Target (Roadmap)

This directory is reserved for the **Kubernetes** evolution of the LLM & GPU Observability stack — allowing the same monitoring concepts, dashboards, and book chapters to run on container orchestration clusters without restructuring the repository.

## Planned Layout

```text
deploy/kubernetes/
├── base/
│   ├── elastic-eck/          # Elastic Cloud on Kubernetes (ECK) Elasticsearch + Kibana CRDs
│   ├── fleet-agent/          # Elastic Agent DaemonSet / Fleet Server CRDs
│   ├── otel-collector/       # OpenTelemetry Collector Deployment + ServiceAccount
│   ├── gpu-telemetry/        # NVIDIA GPU Operator / DCGM Exporter ServiceMonitor / PodMonitor
│   └── llm-inference/        # vLLM / llama-server Deployment with nvidia.com/gpu resource limits
└── overlays/
    ├── homelab/              # Single-node / k3s / Talos / Proxmox K8s lab overlay (Kustomize)
    └── production/           # Multi-node HA cluster overlay (TLS, ILM, HPA, network policies)
```

## Planned Design Principles
- **Kustomize or Helm-friendly:** All environment-specific values (storage classes, hostnames, resource requests, GPU node selectors) isolated in overlays or `values.example.yaml`.
- **Shared Dashboards:** Kibana Lens dashboards under `dashboards/kibana/` remain compatible across both `deploy/docker-compose/` and `deploy/kubernetes/`.
- **Book Alignment:** Connects directly to *Practical Elastic Stack* Chapters 2 (cluster sizing & security), 7 (Fleet), 9 (scaling & ILM), and 11 (OpenTelemetry & cloud-native observability).
