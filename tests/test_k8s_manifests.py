"""Validation tests for the OVID Kubernetes (Kustomize) deployment stack."""

from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
K8S_ROOT = REPO_ROOT / "deploy" / "k8s"
BASE_DIR = K8S_ROOT / "base"
OVERLAYS_DIR = K8S_ROOT / "overlays"


def _load_docs(path: Path) -> list[dict]:
    """Load all non-empty YAML documents from a file."""
    with path.open("r", encoding="utf-8") as f:
        return [doc for doc in yaml.safe_load_all(f) if doc is not None]


def _by_kind_name(docs: list[dict]) -> dict[tuple[str, str], dict]:
    """Index YAML manifests by (kind, metadata.name)."""
    return {(d["kind"], d["metadata"]["name"]): d for d in docs}


def test_all_yaml_files_parse_cleanly():
    yaml_files = sorted(K8S_ROOT.rglob("*.yaml"))
    assert yaml_files, "Expected YAML manifests under deploy/k8s/"
    for path in yaml_files:
        docs = _load_docs(path)
        assert docs, f"{path} produced no YAML documents"


def test_kustomization_paths_resolve_and_exclude_secret_example():
    kustomizations = sorted(K8S_ROOT.rglob("kustomization.yaml"))
    assert len(kustomizations) == 4

    for kpath in kustomizations:
        kdir = kpath.parent
        doc = _load_docs(kpath)[0]
        assert doc["apiVersion"] == "kustomize.config.k8s.io/v1beta1"
        assert doc["kind"] == "Kustomization"

        for res in doc.get("resources", []):
            resolved = (kdir / res).resolve()
            assert resolved.exists(), f"{kpath}: missing resource {res}"

        for patch in doc.get("patches", []):
            patch_path = patch["path"] if isinstance(patch, dict) else patch
            resolved = (kdir / patch_path).resolve()
            assert resolved.exists(), f"{kpath}: missing patch {patch_path}"

    base_k = _load_docs(BASE_DIR / "kustomization.yaml")[0]
    assert "secret.example.yaml" not in base_k.get("resources", [])


def test_secret_example_uses_placeholders_only():
    docs = _load_docs(BASE_DIR / "secret.example.yaml")
    secret = docs[0]
    assert secret["kind"] == "Secret"
    assert secret["metadata"]["name"] == "ovid-secrets"
    for key, val in secret["stringData"].items():
        assert "CHANGE_ME" in str(val), f"Secret placeholder {key} should use CHANGE_ME"


def test_api_deployment_and_scaling_invariants():
    by_kn = _by_kind_name(_load_docs(BASE_DIR / "api.yaml"))
    deploy = by_kn[("Deployment", "ovid-api")]
    pod_spec = deploy["spec"]["template"]["spec"]

    init_containers = {c["name"]: c for c in pod_spec["initContainers"]}
    migrate = init_containers["migrate"]
    assert migrate["command"] == ["alembic", "upgrade", "head"]
    assert migrate["securityContext"]["runAsNonRoot"] is True
    assert migrate["securityContext"]["allowPrivilegeEscalation"] is False
    assert "ALL" in migrate["securityContext"]["capabilities"]["drop"]
    assert migrate["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"

    api = {c["name"]: c for c in pod_spec["containers"]}["api"]
    assert api["readinessProbe"]["httpGet"]["path"] == "/health"
    assert api["livenessProbe"]["httpGet"]["path"] == "/health"
    assert api["securityContext"]["runAsNonRoot"] is True
    assert api["securityContext"]["allowPrivilegeEscalation"] is False
    assert "ALL" in api["securityContext"]["capabilities"]["drop"]
    assert api["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"

    assert ("PodDisruptionBudget", "ovid-api-pdb") in by_kn
    hpa = by_kn[("HorizontalPodAutoscaler", "ovid-api-hpa")]
    assert hpa["apiVersion"] == "autoscaling/v2"
    assert hpa["spec"]["minReplicas"] == 2
    assert hpa["spec"]["maxReplicas"] == 10


def test_web_deployment_and_scaling_invariants():
    by_kn = _by_kind_name(_load_docs(BASE_DIR / "web.yaml"))
    deploy = by_kn[("Deployment", "ovid-web")]
    web = deploy["spec"]["template"]["spec"]["containers"][0]

    assert web["securityContext"]["runAsNonRoot"] is True
    assert web["securityContext"]["runAsUser"] == 1001
    assert web["securityContext"]["allowPrivilegeEscalation"] is False
    assert "ALL" in web["securityContext"]["capabilities"]["drop"]
    assert web["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
    assert web["readinessProbe"]["httpGet"]["path"] == "/"
    assert web["livenessProbe"]["httpGet"]["path"] == "/"

    assert ("PodDisruptionBudget", "ovid-web-pdb") in by_kn
    hpa = by_kn[("HorizontalPodAutoscaler", "ovid-web-hpa")]
    assert hpa["apiVersion"] == "autoscaling/v2"
    assert hpa["spec"]["minReplicas"] == 2
    assert hpa["spec"]["maxReplicas"] == 8


def test_postgres_redis_and_network_policies():
    pg = _by_kind_name(_load_docs(BASE_DIR / "postgres.yaml"))
    assert pg[("Service", "ovid-db")]["spec"]["type"] == "ClusterIP"
    pg_container = pg[("StatefulSet", "ovid-db")]["spec"]["template"]["spec"]["containers"][0]
    assert pg_container["securityContext"]["allowPrivilegeEscalation"] is False
    assert pg_container["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"

    rd = _by_kind_name(_load_docs(BASE_DIR / "redis.yaml"))
    assert rd[("Service", "ovid-redis")]["spec"]["type"] == "ClusterIP"
    rd_container = rd[("Deployment", "ovid-redis")]["spec"]["template"]["spec"]["containers"][0]
    assert rd_container["securityContext"]["runAsNonRoot"] is True
    assert rd_container["securityContext"]["runAsUser"] == 999
    assert rd_container["securityContext"]["readOnlyRootFilesystem"] is True
    assert rd_container["securityContext"]["allowPrivilegeEscalation"] is False

    nps = _by_kind_name(_load_docs(BASE_DIR / "networkpolicy.yaml"))
    db_np = nps[("NetworkPolicy", "ovid-db-ingress")]
    assert db_np["spec"]["podSelector"]["matchLabels"] == {"app": "ovid-db"}
    db_expr = db_np["spec"]["ingress"][0]["from"][0]["podSelector"]["matchExpressions"][0]
    assert set(db_expr["values"]) == {"ovid-api", "ovid-sync", "ovid-maintenance"}
    assert db_np["spec"]["ingress"][0]["ports"][0]["port"] == 5432

    redis_np = nps[("NetworkPolicy", "ovid-redis-ingress")]
    assert redis_np["spec"]["podSelector"]["matchLabels"] == {"app": "ovid-redis"}
    assert redis_np["spec"]["ingress"][0]["from"][0]["podSelector"]["matchLabels"] == {"app": "ovid-api"}
    assert redis_np["spec"]["ingress"][0]["ports"][0]["port"] == 6379

    api_np = nps[("NetworkPolicy", "ovid-api-ingress")]
    assert api_np["spec"]["podSelector"]["matchLabels"] == {"app": "ovid-api"}
    assert api_np["spec"]["policyTypes"] == ["Ingress"]
    assert api_np["spec"]["ingress"][0]["ports"][0]["port"] == 8000

    web_np = nps[("NetworkPolicy", "ovid-web-ingress")]
    assert web_np["spec"]["podSelector"]["matchLabels"] == {"app": "ovid-web"}
    assert web_np["spec"]["policyTypes"] == ["Ingress"]
    assert web_np["spec"]["ingress"][0]["ports"][0]["port"] == 3000


def test_configmap_and_cronjob_security_hardening():
    cm = _load_docs(BASE_DIR / "configmap.yaml")[0]
    assert cm["data"]["OVID_FORWARDED_ALLOW_IPS"] == "10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"

    cronjobs = _load_docs(BASE_DIR / "cronjobs.yaml")
    assert len(cronjobs) == 2
    for cj in cronjobs:
        container = cj["spec"]["jobTemplate"]["spec"]["template"]["spec"]["containers"][0]
        sc = container["securityContext"]
        assert sc["runAsNonRoot"] is True
        assert sc["allowPrivilegeEscalation"] is False
        assert "ALL" in sc["capabilities"]["drop"]
        assert sc["seccompProfile"]["type"] == "RuntimeDefault"


def test_cloud_managed_db_overlay_deletes_postgres():
    docs = _load_docs(OVERLAYS_DIR / "cloud-managed-db" / "delete-postgres.yaml")
    deleted = {(d["kind"], d["metadata"]["name"]): d.get("$patch") for d in docs}
    assert deleted == {
        ("StatefulSet", "ovid-db"): "delete",
        ("Service", "ovid-db"): "delete",
        ("NetworkPolicy", "ovid-db-ingress"): "delete",
    }


@pytest.mark.parametrize("mode", ["mirror", "federated"])
def test_sync_overlays(mode: str):
    overlay = OVERLAYS_DIR / mode
    cm = _load_docs(overlay / "configmap-patch.yaml")[0]
    assert cm["data"]["OVID_MODE"] == mode
    assert cm["data"]["SYNC_SOURCE_URL"] == "https://api.oviddb.org"

    sync = _load_docs(overlay / "sync-deployment.yaml")[0]
    assert sync["kind"] == "Deployment"
    assert sync["metadata"]["name"] == "ovid-sync"
    assert sync["spec"]["replicas"] == 1
    assert sync["spec"]["strategy"]["type"] == "Recreate"
    assert sync["spec"]["template"]["metadata"]["labels"]["app"] == "ovid-sync"

    container = sync["spec"]["template"]["spec"]["containers"][0]
    assert container["command"] == ["python", "scripts/sync.py", "--daemon"]
    assert container["securityContext"]["allowPrivilegeEscalation"] is False

    env_names = {e["name"] for e in container["env"]}
    assert "DATABASE_URL" in env_names
    if mode == "federated":
        assert "SYNC_UPSTREAM_TOKEN" in env_names
    else:
        assert "SYNC_UPSTREAM_TOKEN" not in env_names
