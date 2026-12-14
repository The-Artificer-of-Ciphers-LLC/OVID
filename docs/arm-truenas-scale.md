# How to deploy OVID + ARM on TrueNAS SCALE

This guide shows you how to deploy `ovid-arm` (`ghcr.io/the-artificer-of-ciphers-llc/ovid-arm`) on TrueNAS SCALE 24.10+ (Electric Eel and Fangtooth).

For exhaustive environment variables, image tags, and CLI options, see the [`ovid-arm` Reference](ovid-arm-reference.md).

## Prerequisites

- TrueNAS SCALE `24.10.2.2` or newer (Docker-based Apps runtime).
- An optical drive (SATA or USB) attached to the TrueNAS host.
- An OVID API token if you want ARM to register or auto-submit unknown discs.

---

## 1. Check `/dev/sr*` and `/dev/sg*` in the TrueNAS shell

Open **System -> Shell** (or SSH into your TrueNAS host) and run:

```bash
lsscsi -g
```

Record both the optical block device (for example, `/dev/sr0`) and its paired SCSI generic device (for example, `/dev/sg0`) from the `cd/dvd` line. Both must be passed to the container.

---

## 2. Create ZFS datasets owned by `apps` (`568:568`)

Create five datasets under your pool (for example, `tank/arm/`) for persistent storage:

- `config` (mounted to `/etc/arm/config`)
- `logs` (mounted to `/home/arm/logs`)
- `media` (mounted to `/home/arm/media`)
- `music` (mounted to `/home/arm/music`)
- `ovid-state` (mounted to `/home/arm/ovid/state`)

Set ownership of all five datasets to the built-in `apps` user and group (`568:568`), either in the TrueNAS UI (**Datasets -> Edit Permissions**) or from the TrueNAS shell:

```bash
chown -R 568:568 /mnt/<pool>/arm/{config,logs,media,music,ovid-state}
```

---

## 3. Deploy `ovid-arm`

Choose either **Method 1** (immediate installation via Custom App YAML) or **Method 2** (Community App catalog package).

### Method 1: Install via Custom App YAML

Use [`deploy/truenas/custom-app.docker-compose.yaml`](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/blob/main/deploy/truenas/custom-app.docker-compose.yaml):

1. In the TrueNAS SCALE UI, open **Apps -> Discover Apps -> Custom App** (or **⋮ -> Install via YAML**).
2. Paste the contents of `deploy/truenas/custom-app.docker-compose.yaml`.
3. Replace `<pool>` in the five `volumes:` paths with your ZFS pool name.
4. Confirm `ARM_UID=568`, `ARM_GID=568`, and your `TZ` value.
5. Update the `devices:` entries (`/dev/sr0` and `/dev/sgX`) to match the output from `lsscsi -g`.
6. Click **Save** to deploy the app.

### Method 2: Using the hosted Community App catalog package

The TrueNAS SCALE `v24.10+` catalog package is hosted in [`deploy/truenas/ix-dev/community/ovid-arm/`](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/tree/main/deploy/truenas/ix-dev/community/ovid-arm) (structured for a custom catalog train or future `truenas/apps` submission):

1. Point your TrueNAS SCALE custom catalog train at a repository containing `ix-dev/community/ovid-arm/`, or install from the catalog once published.
2. Open **Apps -> Discover Apps**, select **OVID ARM (Automatic Ripping Machine)** (`ovid-arm`), and click **Install**.
3. Fill in the form sections:
   - **OVID & ARM Configuration:** Set `TZ`, `OVID_ENABLED`, `OVID_API_URL`, `OVID_SUBMIT_MODE`, `OVID_API_TOKEN`, and add both `/dev/sr*` and `/dev/sg*` under **Devices**.
   - **User and Group Configuration:** Keep the defaults (`568` / `568`).
   - **Network Configuration:** Keep `web_port` at `8080` (or assign an unused port).
   - **Storage Configuration:** Map `config`, `logs`, `media`, `music`, and `ovid_state` to the five ZFS datasets created above.
4. Click **Install**.

---

## 4. Configure `OVID_SUBMIT_MODE=auto` and `OVID_API_TOKEN`

To automatically submit full disc structures when ARM encounters an unknown disc:

- **If you used Method 1 (Custom App YAML):** Edit the app YAML, set `OVID_SUBMIT_MODE: "auto"` and `OVID_API_TOKEN: "<your-ovid-jwt-token>"`, and save to redeploy.
- **If you used Method 2 (Community App):** Edit the app configuration, set **OVID Submit Mode** to `auto` and **OVID API Token** to your JWT token under **OVID & ARM Configuration**, and save.

If automatic submission lacks required metadata, ARM falls back to `POST /v1/disc/register` and records the disc in `/home/arm/ovid/state/pending.json`. See [How to handle unknown discs and submit them later](arm-integration.md#how-to-handle-unknown-discs-and-submit-them-later) to submit queued discs later.

---

## 5. Verify via container shell (`ovid-arm doctor`)

1. Open the TrueNAS UI and navigate to **Apps -> ovid-arm -> Workloads -> Shell** (or run `docker exec -it <ovid-arm-container> /bin/bash` from the TrueNAS shell).
2. Run the diagnostic check:

    ```bash
    ovid-arm doctor
    ```

Confirm that `ovid_client`, `libdvdread`, `api_health`, `api_token` (if configured), `arm_hook`, and `state_dir` pass. See [`ovid-arm doctor`](ovid-arm-reference.md#ovid-arm-doctor) for exit codes and check details.

---

## 6. TrueNAS-specific troubleshooting

- **`makemkvcon` fails with exit code `1` or cannot open the drive:**
  The container is missing the paired `/dev/sg*` SCSI generic device. Run `lsscsi -g` on the TrueNAS host, add the matching `/dev/sg*` device alongside `/dev/sr*` in the app's device list, and redeploy.
- **USB optical drive stops working after a TrueNAS reboot:**
  USB optical drives can shift `/dev/sr*` or `/dev/sg*` indices across reboots or reconnects. Run `lsscsi -g` in the TrueNAS shell to check the current device paths and update the app's device mapping.
- **Permission errors writing to `config`, `logs`, `media`, or `ovid-state`:**
  Verify that all five ZFS datasets are owned by `568:568` (`apps:apps`), `ARM_UID=568` and `ARM_GID=568` are set, and no restrictive ZFS ACLs block UID/GID `568` from writing.
