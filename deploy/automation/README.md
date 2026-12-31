# Environment & Deployment Automation (Follow-Up Roadmap)

This directory is reserved for repeatable, multi-host provisioning and
configuration management automation once the core Docker Compose and Kibana
dashboard workflows are validated on live hardware.

## Planned Tracks

### 1. Ansible (`deploy/automation/ansible/`)
Target: Bare-metal GPU workstations, Proxmox VMs, and on-prem Linux servers.
- **`node_exporter` role:** Native OS installation without requiring Docker on target hosts.
- **`gpu_telemetry` role:** NVIDIA driver check + `dcgm-exporter` (with `rtx-counters.csv`) or `nvidia_gpu_exporter`.
- **`elastic_stack` role:** Automated deployment of Elasticsearch, Kibana, Fleet Server / OTel Collector, and firewall rules.
- **Inventory template:** `inventory.example.ini` and `group_vars/all.example.yml` (strictly parameterized — never commit real host secrets or Ansible Vault passwords).

### 2. Terraform / OpenTofu (`deploy/automation/terraform/`)
Target: Proxmox VMs, cloud GPU instances, or managed Elastic / Kubernetes clusters.
- Modular VM/cluster provisioning outputting inventory variables for Ansible or Helm/ECK.
- Remote state and variable templates (`terraform.tfvars.example`) only — zero `.tfstate` or real `.tfvars` committed.
