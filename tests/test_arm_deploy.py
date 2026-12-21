"""Validation tests for OVID ARM Docker image, Compose, TrueNAS app, and release CI."""

from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
ARM_DOCKERFILE = REPO_ROOT / "arm" / "Dockerfile"
RELEASE_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "release.yml"
DOCKER_ARM_DIR = REPO_ROOT / "deploy" / "docker-arm"
TRUENAS_DIR = REPO_ROOT / "deploy" / "truenas"
TRUENAS_APP_DIR = TRUENAS_DIR / "ix-dev" / "community" / "ovid-arm"


def _load_yaml(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    assert isinstance(data, dict), f"{path} did not parse to a YAML mapping"
    return data


def test_arm_dockerfile_directives():
    content = ARM_DOCKERFILE.read_text(encoding="utf-8")

    assert "ARG ARM_BASE_IMAGE=automaticrippingmachine/automatic-ripping-machine:latest" in content
    assert "FROM ${ARM_BASE_IMAGE}" in content

    for label in (
        "org.opencontainers.image.title",
        "org.opencontainers.image.description",
        "org.opencontainers.image.source",
        "org.opencontainers.image.url",
        "org.opencontainers.image.licenses",
    ):
        assert label in content, f"Missing OCI label {label}"

    assert "COPY ovid-client/ /tmp/ovid-src/ovid-client/" in content
    assert "COPY arm/ /tmp/ovid-src/arm/" in content
    assert "pip3 install" in content
    assert "ovid-arm install" in content
    assert "/opt/arm/arm/ripper" in content
    assert "/home/arm/ovid/state" in content
    assert "rm -rf /tmp/ovid-src" in content

    # Build-time verification
    assert "ovid-arm --help" in content
    assert "import ovid, ovid_arm" in content
    assert "/opt/arm/arm/ripper/identify_original.py" in content
    assert "identify_dvd" in content

    # Default runtime ENV
    assert "OVID_ENABLED=true" in content
    assert "OVID_API_URL=https://api.oviddb.org" in content
    assert "OVID_SUBMIT_MODE=register" in content
    assert "OVID_STATE_DIR=/home/arm/ovid/state" in content

    # Preserve upstream ENTRYPOINT and CMD
    active_lines = [
        line.strip()
        for line in content.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert not any(line.startswith("ENTRYPOINT") for line in active_lines)
    assert not any(line.startswith("CMD") for line in active_lines)


def test_release_workflow_docker_arm_job():
    wf = _load_yaml(RELEASE_WORKFLOW)
    jobs = wf["jobs"]

    assert "docker-arm" in jobs
    job = jobs["docker-arm"]
    assert job["needs"] == "test"
    assert job["if"] == "startsWith(github.ref, 'refs/tags/v')"

    build_steps = [
        s for s in job["steps"] if str(s.get("uses", "")).startswith("docker/build-push-action")
    ]
    assert len(build_steps) == 1
    with_cfg = build_steps[0]["with"]
    assert with_cfg["context"] == "."
    assert with_cfg["file"] == "./arm/Dockerfile"
    assert with_cfg["platforms"] == "linux/amd64,linux/arm64"
    assert with_cfg["push"] is True

    image_steps = [s for s in job["steps"] if s.get("id") == "image"]
    assert len(image_steps) == 1
    assert "ovid-arm" in image_steps[0]["run"]

    release_needs = jobs["release"]["needs"]
    assert "docker-arm" in release_needs


def test_linux_docker_compose_and_env_example():
    compose = _load_yaml(DOCKER_ARM_DIR / "docker-compose.yml")
    svc = compose["services"]["ovid-arm"]

    assert svc["image"] == "ghcr.io/the-artificer-of-ciphers-llc/ovid-arm:latest"
    assert any(":8080" in str(p) for p in svc["ports"])
    assert any("/dev/sr0" in str(d) for d in svc["devices"])

    env = svc["environment"]
    for key in (
        "ARM_UID",
        "ARM_GID",
        "TZ",
        "OVID_ENABLED",
        "OVID_API_URL",
        "OVID_SUBMIT_MODE",
        "OVID_API_TOKEN",
        "OVID_STATE_DIR",
    ):
        assert key in env, f"Missing env {key} in docker-compose.yml"

    vols = [str(v) for v in svc["volumes"]]
    for target in (
        ":/etc/arm/config",
        ":/home/arm/logs",
        ":/home/arm/media",
        ":/home/arm/music",
        ":/home/arm/ovid/state",
    ):
        assert any(v.endswith(target) for v in vols), f"Missing volume mount {target}"

    assert "healthcheck" in svc
    assert "test" in svc["healthcheck"]

    env_text = (DOCKER_ARM_DIR / ".env.example").read_text(encoding="utf-8")
    for key in (
        "ARM_UID=",
        "ARM_GID=",
        "TZ=",
        "ARM_WEB_PORT=",
        "OPTICAL_DEVICE=",
        "OVID_ENABLED=",
        "OVID_API_URL=",
        "OVID_SUBMIT_MODE=",
        "OVID_API_TOKEN=",
        "OVID_STATE_DIR=",
    ):
        assert key in env_text, f"Missing {key} in .env.example"


def test_truenas_custom_app_compose():
    compose = _load_yaml(TRUENAS_DIR / "custom-app.docker-compose.yaml")
    svc = compose["services"]["ovid-arm"]

    assert svc["image"] == "ghcr.io/the-artificer-of-ciphers-llc/ovid-arm:latest"
    assert svc["environment"]["ARM_UID"] == "568"
    assert svc["environment"]["ARM_GID"] == "568"
    assert svc["environment"]["OVID_ENABLED"] == "true"
    assert svc["environment"]["OVID_API_URL"] == "https://api.oviddb.org"
    assert svc["environment"]["OVID_SUBMIT_MODE"] == "register"
    assert svc["environment"]["OVID_STATE_DIR"] == "/home/arm/ovid/state"

    vols = [str(v) for v in svc["volumes"]]
    assert all(v.startswith("/mnt/<pool>/") for v in vols)
    assert any("/dev/sr0" in str(d) for d in svc["devices"])
    assert "SYS_ADMIN" in svc["cap_add"]


def test_truenas_community_app_metadata_and_schema():
    item = _load_yaml(TRUENAS_APP_DIR / "item.yaml")
    assert "media" in item["categories"]
    for tag in ("media", "video", "ripping", "ovid", "arm"):
        assert tag in item["tags"]
    assert item["icon_url"]

    app = _load_yaml(TRUENAS_APP_DIR / "app.yaml")
    assert app["annotations"]["min_scale_version"] == "24.10.2.2"
    assert app["app_version"] == "0.5.1"
    assert app["version"] == "1.0.1"
    assert app["name"] == "ovid-arm"
    assert app["train"] == "community"
    assert app["home"] == "https://oviddb.org"
    assert app["changelog_url"]
    assert app["description"]
    assert app["keywords"]
    assert app["maintainers"]
    assert app["sources"]
    assert app["run_as_context"]
    assert app["risks"]

    cap_names = {c["name"] for c in app["capabilities"]}
    assert cap_names == {
        "CHOWN",
        "DAC_OVERRIDE",
        "FOWNER",
        "KILL",
        "NET_BIND_SERVICE",
        "SETGID",
        "SETUID",
        "SYS_ADMIN",
    }

    ix_values = _load_yaml(TRUENAS_APP_DIR / "ix_values.yaml")
    assert ix_values["images"]["image"]["repository"] == "ghcr.io/the-artificer-of-ciphers-llc/ovid-arm"
    assert ix_values["images"]["image"]["tag"] == "0.5.1"
    assert ix_values["consts"]["ovid_arm_container_name"] == "ovid-arm"
    assert ix_values["consts"]["ovid_state_path"] == "/home/arm/ovid/state"

    questions = _load_yaml(TRUENAS_APP_DIR / "questions.yaml")
    group_names = [g["name"] for g in questions["groups"]]
    assert group_names == [
        "OVID & ARM Configuration",
        "User and Group Configuration",
        "Network Configuration",
        "Storage Configuration",
        "Labels Configuration",
        "Resources Configuration",
    ]

    q_by_var = {q["variable"]: q for q in questions["questions"]}
    assert {"ovid_arm", "run_as", "network", "storage", "labels", "resources"} <= set(q_by_var)

    ovid_attrs = {a["variable"]: a for a in q_by_var["ovid_arm"]["schema"]["attrs"]}
    submit_enum = [e["value"] for e in ovid_attrs["ovid_submit_mode"]["schema"]["enum"]]
    assert submit_enum == ["register", "auto", "off"]
    assert ovid_attrs["ovid_api_token"]["schema"]["private"] is True

    run_as_attrs = {a["variable"]: a for a in q_by_var["run_as"]["schema"]["attrs"]}
    assert run_as_attrs["user"]["schema"]["default"] == 568
    assert run_as_attrs["group"]["schema"]["default"] == 568

    net_attrs = {a["variable"]: a for a in q_by_var["network"]["schema"]["attrs"]}
    assert net_attrs["web_port"]["schema"]["default"]["port_number"] == 8080

    test_values = _load_yaml(TRUENAS_APP_DIR / "templates" / "test_values" / "basic-values.yaml")
    assert test_values["run_as"]["user"] == 568
    assert test_values["run_as"]["group"] == 568
    assert test_values["network"]["web_port"]["port_number"] == 8080
    assert test_values["ovid_arm"]["ovid_submit_mode"] == "register"

    readme = (TRUENAS_APP_DIR / "README.md").read_text(encoding="utf-8")
    assert "OVID ARM" in readme


def test_truenas_template_jinja2_compiles():
    jinja2 = pytest.importorskip("jinja2")
    template_path = TRUENAS_APP_DIR / "templates" / "docker-compose.yaml"
    source = template_path.read_text(encoding="utf-8")
    env = jinja2.Environment(extensions=["jinja2.ext.do"])
    ast = env.parse(source)
    assert ast is not None
    assert "ix_lib.base.render.Render(values)" in source
