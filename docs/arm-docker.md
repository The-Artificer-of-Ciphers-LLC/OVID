# How to run OVID + ARM on Linux with Docker Compose

This guide shows you how to deploy the pre-baked `ovid-arm` container image (`ghcr.io/the-artificer-of-ciphers-llc/ovid-arm`) on Linux using Docker Compose.

For exhaustive CLI flags, environment variables, volume mappings, and image metadata, see the [`ovid-arm` Reference](ovid-arm-reference.md).

## Prerequisites

- A Linux host with Docker Engine and Docker Compose v2 (`docker compose`).
- An optical drive (SATA or USB) attached to the host.
- `lsscsi` installed on the host to map optical block devices to SCSI generic devices.
- An OVID API token if you want ARM to register or auto-submit unknown discs.

---

## 1. Locate `/dev/sr*` and `/dev/sg*` devices

Identify both the optical block device (`/dev/sr*`) and its paired SCSI generic device (`/dev/sg*`):

```bash
lsscsi -g
```

Look for your `cd/dvd` entry and note both device paths on that line (for example, `/dev/sr0` and `/dev/sg0`). Both devices must be passed into the container; `makemkvcon` requires the `/dev/sg*` node for direct SCSI access.

---

## 2. Deploy with `deploy/docker-arm/docker-compose.yml`

1. From a clone of the OVID repository, change into `deploy/docker-arm/` and copy the environment template:

    ```bash
    cd deploy/docker-arm
    cp .env.example .env
    ```

2. Edit `.env` to match your host:
    - Set `TZ` (for example, `America/New_York`).
    - Set `ARM_UID` and `ARM_GID` to the host user and group that own your media directories.
    - Set `ARM_OPTICAL_DEVICE` to your `/dev/sr*` path (default `/dev/sr0`).

3. In `docker-compose.yml`, uncomment the matching `/dev/sg*:/dev/sg*` line under `devices:` using the SCSI generic path from `lsscsi -g`.

4. Start the container using the pre-baked GHCR image (`ghcr.io/the-artificer-of-ciphers-llc/ovid-arm:latest`):

    ```bash
    docker compose up -d
    ```

5. **If you want to build the image locally from `arm/Dockerfile` instead of pulling from GHCR:**
    Uncomment the `build:` section in `deploy/docker-arm/docker-compose.yml` and run:

    ```bash
    docker compose up -d --build
    ```

The ARM web UI is exposed on port `8080` by default (`http://<host-ip>:8080`).

---

## 3. Enable automatic disc submission (`OVID_SUBMIT_MODE=auto`)

To submit full disc structures automatically when ARM identifies a disc that is not yet in OVID:

1. Set `OVID_SUBMIT_MODE` and `OVID_API_TOKEN` in `deploy/docker-arm/.env`:

    ```bash
    OVID_SUBMIT_MODE=auto
    OVID_API_TOKEN=<your-ovid-jwt-token>
    ```

2. Recreate the container to apply the environment change:

    ```bash
    docker compose up -d
    ```

When `OVID_SUBMIT_MODE=auto` cannot submit a disc (for example, incomplete metadata), ARM falls back to `POST /v1/disc/register` and queues the disc in `$OVID_STATE_DIR/pending.json`. See [How to handle unknown discs and submit them later](arm-integration.md#how-to-handle-unknown-discs-and-submit-them-later) to review and submit queued entries.

---

## 4. Configure multiple drives or GPU passthrough

- **If you have multiple optical drives:** Add each `/dev/srN:/dev/srN` and its paired `/dev/sgM:/dev/sgM` from `lsscsi -g` under `devices:` in `deploy/docker-arm/docker-compose.yml`, then recreate the container (`docker compose up -d`).
- **If you want hardware-accelerated transcoding:** Uncomment `/dev/dri:/dev/dri` under `devices:` in `deploy/docker-arm/docker-compose.yml` and ensure `ARM_GID` has access to your host `render`/`video` group, then run `docker compose up -d`.

---

## 5. Verify with `ovid-arm doctor`

Run `ovid-arm doctor` inside the running container:

```bash
docker compose exec ovid-arm ovid-arm doctor
```

Confirm that `ovid_client`, `libdvdread`, `api_health`, `api_token` (when `OVID_API_TOKEN` is set), `arm_hook`, and `state_dir` pass. See [`ovid-arm doctor`](ovid-arm-reference.md#ovid-arm-doctor) for check definitions and exit codes.

---

## 6. Upgrade the container

Because `ovid-arm` and `identify_original.py` are pre-baked into `ghcr.io/the-artificer-of-ciphers-llc/ovid-arm`, upgrading does not require re-extracting `identify_original.py`.

1. Confirm no rip or transcode is in progress:

    ```bash
    docker compose exec ovid-arm ps aux | grep -iE 'makemkv|handbrake|abcde'
    ```

2. Pull the new image and recreate the container:

    ```bash
    docker compose pull
    docker compose up -d
    ```
