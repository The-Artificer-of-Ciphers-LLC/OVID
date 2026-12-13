# OVID Kubernetes (Kustomize) Deployment Stack

This directory contains the cloud-ready Kubernetes deployment manifests for OVID, structured with Kustomize (`base/` + `overlays/`).

## Layout

- `base/` — Canonical deployment (`Namespace`, `ConfigMap`, `PostgreSQL` StatefulSet, `Redis` Deployment, `ovid-api` Deployment with `alembic upgrade head` initContainer + PDB + HPA, `ovid-web` Deployment + PDB + HPA, `Ingress`, `NetworkPolicy`, and maintenance `CronJob`s).
  - `base/secret.example.yaml` is a **template only** and is intentionally excluded from `base/kustomization.yaml`.
- `overlays/cloud-managed-db/` — Removes the in-cluster PostgreSQL `StatefulSet`, `Service`, and `NetworkPolicy` when using RDS, Cloud SQL, Neon, or DigitalOcean Managed PostgreSQL.
- `overlays/mirror/` — Configures `OVID_MODE=mirror` and adds the `ovid-sync` daemon (`scripts/sync.py --daemon`) to replicate from `https://api.oviddb.org`.
- `overlays/federated/` — Configures `OVID_MODE=federated` and adds `ovid-sync` with `SYNC_UPSTREAM_TOKEN` for bidirectional federated nodes.

## Quick Start

```bash
# 1. Create the namespace and secrets out-of-band
kubectl apply -f deploy/k8s/base/namespace.yaml
kubectl -n ovid create secret generic ovid-secrets \
  --from-literal=DATABASE_URL="postgresql://ovid:STRONG_PASS@ovid-db:5432/ovid" \
  --from-literal=POSTGRES_DB="ovid" \
  --from-literal=POSTGRES_USER="ovid" \
  --from-literal=POSTGRES_PASSWORD="STRONG_PASS" \
  --from-literal=OVID_SECRET_KEY="$(openssl rand -hex 32)"

# 2. Apply base (or an overlay)
kubectl apply -k deploy/k8s/base
```

For full instructions (EKS, GKE, AKS, DOKS, k3s, custom domains, `NEXT_PUBLIC_API_URL` build-arg caveat, TLS, and upgrades), see [docs/kubernetes-deployment.md](../../docs/kubernetes-deployment.md).
