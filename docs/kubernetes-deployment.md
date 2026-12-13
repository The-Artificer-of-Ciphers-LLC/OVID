# Deploy OVID on Kubernetes

This guide explains how to deploy OVID to a Kubernetes cluster using the Kustomize manifests in `deploy/k8s/`. It applies to managed cloud clusters (AWS EKS, Google GKE, Azure AKS, DigitalOcean DOKS) as well as single-node or homelab clusters (k3s, kubeadm).

> **Note:** Looking for Docker Compose instead? See [Deploy to Production](deployment.md) or [Run OVID Locally with Docker Compose](docker-quickstart.md).

---

## Prerequisites

- A Kubernetes cluster (`v1.26+`) with:
  - A default `StorageClass` supporting `ReadWriteOnce` PVCs (if using the in-cluster PostgreSQL `StatefulSet`).
  - An Ingress controller (`ingress-nginx` by default) and `cert-manager` (or equivalent TLS termination).
  - `metrics-server` installed if you want `HorizontalPodAutoscaler` (`ovid-api-hpa`, `ovid-web-hpa`) to autoscale on CPU.
- `kubectl` (`v1.26+`, which includes built-in Kustomize support via `kubectl apply -k`).
- DNS records pointing your Web and API hostnames to your Ingress load balancer.

---

## Architecture Overview

The `deploy/k8s/base/` stack deploys the following resources into the `ovid` namespace (`pod-security.kubernetes.io/enforce: baseline`):

| Component | Kind | Notes |
|---|---|---|
| `ovid-db` | `StatefulSet` + `Service` (`ClusterIP:5432`) | PostgreSQL 16 (`postgres:16-alpine`), `20Gi` PVC, `pg_isready` probes |
| `ovid-redis` | `Deployment` + `Service` (`ClusterIP:6379`) | Ephemeral Redis 7 (`--save "" --appendonly no`) for multi-worker rate limiting |
| `ovid-api` | `Deployment` (2+ replicas) + `Service` (`8000`) + `PDB` + `HPA` | Runs `alembic upgrade head` in an `initContainer`; Gunicorn + Uvicorn workers; `GET /health` probes |
| `ovid-web` | `Deployment` (2+ replicas) + `Service` (`3000`) + `PDB` + `HPA` | Next.js standalone server (`runAsUser: 1001`, non-root) |
| `ovid-ingress` | `Ingress` (`nginx`, `cert-manager`) | Routes `oviddb.example.com` → `ovid-web:3000` and `api.oviddb.example.com` → `ovid-api:8000` |
| `ovid-db-ingress`, `ovid-redis-ingress` | `NetworkPolicy` | Restricts Postgres (`5432`) to `ovid-api`/`ovid-sync`/`ovid-maintenance`, and Redis (`6379`) to `ovid-api` |
| `ovid-purge-ip-hashes`, `ovid-cc0-snapshot` | `CronJob` | Daily IP-hash purge (`0 3 * * *`) and optional weekly CC0 dump (`0 4 * * 0`, suspended by default) |

---

## 1. Create the Namespace and Secrets

`deploy/k8s/base/secret.example.yaml` is intentionally **excluded** from `base/kustomization.yaml` so placeholder credentials are never applied to your cluster. Create the `ovid` namespace and `ovid-secrets` `Secret` out-of-band before applying Kustomize:

```bash
kubectl apply -f deploy/k8s/base/namespace.yaml

kubectl -n ovid create secret generic ovid-secrets \
  --from-literal=DATABASE_URL="postgresql://ovid:STRONG_PASS@ovid-db:5432/ovid" \
  --from-literal=POSTGRES_DB="ovid" \
  --from-literal=POSTGRES_USER="ovid" \
  --from-literal=POSTGRES_PASSWORD="STRONG_PASS" \
  --from-literal=OVID_SECRET_KEY="$(openssl rand -hex 32)"
```

Optional keys in `ovid-secrets` (referenced with `optional: true` on `ovid-api`):

- `OVID_ENCRYPTION_KEY` — symmetric key for encrypted columns/tokens.
- `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `APPLE_CLIENT_ID`, `APPLE_TEAM_ID`, `APPLE_KEY_ID`, `APPLE_PRIVATE_KEY` — OAuth sign-in providers (see [Configure OAuth & Auth](auth-setup.md)).
- `SYNC_UPSTREAM_TOKEN` — required when running the `federated` overlay.

---

## 2. Configure Your Domain (and the `NEXT_PUBLIC_API_URL` Build-Arg Caveat)

The base manifests use `oviddb.example.com` and `api.oviddb.example.com` in:

- `deploy/k8s/base/configmap.yaml` (`CORS_ORIGINS`, `OVID_API_URL`, `NEXT_PUBLIC_API_URL`)
- `deploy/k8s/base/ingress.yaml` (`tls.hosts`, `rules[].host`)

Create your own site overlay (recommended) or patch `ovid-config` and `ovid-ingress` with your real domain names.

> **Important (`NEXT_PUBLIC_API_URL` build-arg caveat):**
> Next.js bakes `NEXT_PUBLIC_*` environment variables into client-side JavaScript bundles at **image build time** (see `web/Dockerfile`). Setting `NEXT_PUBLIC_API_URL` in `ConfigMap` `ovid-config` updates server-side/runtime references, **not** the pre-built browser bundle inside `ghcr.io/the-artificer-of-ciphers-llc/ovid-web`.
>
> If you host OVID under a custom domain (anything other than the URL baked into the published image), build and push your own `ovid-web` image with:
> ```bash
> docker build --build-arg NEXT_PUBLIC_API_URL="https://api.your-domain.example" -t your-registry/ovid-web:v0.5.0 ./web
> ```
> and override the `ovid-web` image in your Kustomize overlay's `images:` section.

---

## 3. Deploy with `kubectl apply -k`

### Standard Canonical Deployment (In-Cluster PostgreSQL)

```bash
kubectl apply -k deploy/k8s/base
```

Verify rollouts:

```bash
kubectl -n ovid rollout status statefulset/ovid-db
kubectl -n ovid rollout status deployment/ovid-redis
kubectl -n ovid rollout status deployment/ovid-api
kubectl -n ovid rollout status deployment/ovid-web
```

### Cloud-Managed PostgreSQL Overlay (RDS, Cloud SQL, Azure, DOKS)

Use `deploy/k8s/overlays/cloud-managed-db/` when your database is hosted outside the cluster. This overlay deletes the in-cluster `ovid-db` `StatefulSet`, `Service`, and `NetworkPolicy`:

1. Set `DATABASE_URL` in `ovid-secrets` to your managed PostgreSQL connection string (for example, `postgresql://ovid:STRONG_PASS@my-rds.us-east-1.rds.amazonaws.com:5432/ovid?sslmode=require`).
2. Apply the overlay:
   ```bash
   kubectl apply -k deploy/k8s/overlays/cloud-managed-db
   ```

### Mirror Node Overlay

Use `deploy/k8s/overlays/mirror/` to run a read-only mirror (`OVID_MODE=mirror`) with the `ovid-sync` daemon (`python scripts/sync.py --daemon`) pulling from `https://api.oviddb.org`:

```bash
kubectl apply -k deploy/k8s/overlays/mirror
```

### Federated Node Overlay

Use `deploy/k8s/overlays/federated/` to run a federated node (`OVID_MODE=federated`). Ensure `SYNC_UPSTREAM_TOKEN` is set in `ovid-secrets`:

```bash
kubectl apply -k deploy/k8s/overlays/federated
```

---

## 4. Database Migrations

`ovid-api` runs `alembic upgrade head` inside an `initContainer` (`migrate`) before the `api` container starts. Every rolling update automatically applies pending Alembic migrations before new API pods pass their `/health` readiness probe.

To check migration logs if an `ovid-api` pod is stuck in `Init:CrashLoopBackOff`:

```bash
kubectl -n ovid logs deployment/ovid-api -c migrate
```

---

## 5. NetworkPolicies & Security Posture

- **Namespace Pod Security Admission:** `pod-security.kubernetes.io/enforce: baseline` is set on the `ovid` namespace.
- **Container hardening:** Containers set `allowPrivilegeEscalation: false` and drop Linux capabilities (`capabilities.drop: ["ALL"]` on `ovid-api`, `ovid-web`, and `ovid-sync`); `ovid-redis` and `ovid-web` run as non-root (`runAsUser: 999` and `1001`) and `ovid-redis` uses `readOnlyRootFilesystem: true`.
- **Network isolation:**
  - `ovid-db-ingress` restricts TCP `5432` to pods labeled `app` in `ovid-api`, `ovid-sync`, or `ovid-maintenance`.
  - `ovid-redis-ingress` restricts TCP `6379` to pods labeled `app: ovid-api`.
  - Ensure your cluster CNI (Calico, Cilium, AWS VPC CNI NetworkPolicy, etc.) enforces `NetworkPolicy` resources.

---

## 6. Cloud Provider Notes

- **AWS EKS / Google GKE / Azure AKS / DigitalOcean DOKS:** Works out of the box with `overlays/cloud-managed-db` or the default `base` `StatefulSet` (using the cluster's default `StorageClass`). For EKS/GKE/AKS, install `ingress-nginx` and `cert-manager` (or swap `ingress.yaml` annotations for your cloud's native ALB/GCE/Application Gateway ingress controller).
- **k3s:** k3s ships with Traefik by default instead of `ingress-nginx` and `local-path` for `StorageClass`. Either install `ingress-nginx` or patch `ingressClassName: traefik` in an overlay.
