"""CLI entry point for ``ovid-arm``."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import click
import requests
from rich.console import Console
from rich.table import Table

from . import identify_ovid, installer, pending_queue, post_rip

_console = Console()


def _status_style(status: str) -> str:
    return {"pass": "green", "warn": "yellow", "fail": "red"}.get(status, "white")


@click.group()
def main() -> None:
    """OVID integration CLI for Automatic Ripping Machine (ARM)."""


@main.command()
@click.option("--api-url", default=None, help="OVID API base URL.")
@click.option("--token", default=None, help="OVID API bearer token.")
@click.option(
    "--arm-dir",
    default="/opt/arm/arm/ripper",
    show_default=True,
    help="Path to ARM's ripper directory.",
)
@click.option("--state-dir", default=None, help="Path to OVID ARM state directory.")
@click.option("--json", "as_json", is_flag=True, help="Output results as JSON.")
def doctor(
    api_url: str | None,
    token: str | None,
    arm_dir: str,
    state_dir: str | None,
    as_json: bool,
) -> None:
    """Run diagnostic checks for OVID ARM integration."""
    checks = installer.run_doctor(
        api_url=api_url,
        token=token,
        arm_ripper_dir=arm_dir,
        state_dir=state_dir,
    )
    if as_json:
        click.echo(json.dumps(checks, indent=2))
    else:
        table = Table(title="OVID ARM Doctor")
        table.add_column("Check", style="cyan")
        table.add_column("Status")
        table.add_column("Detail")
        for check in checks:
            status = check["status"]
            style = _status_style(status)
            table.add_row(check["name"], f"[{style}]{status.upper()}[/{style}]", check["detail"])
        _console.print(table)

    if any(check["status"] == "fail" for check in checks):
        sys.exit(1)


@main.command()
@click.option(
    "--mode",
    type=click.Choice(["docker", "bare-metal"]),
    default="docker",
    show_default=True,
    help="Installation mode.",
)
@click.option("--target", default=None, help="Target directory for installation.")
@click.option("--force", is_flag=True, help="Force overwrite of existing backup (bare-metal).")
def install(mode: str, target: str | None, force: bool) -> None:
    """Install OVID integration for Docker staging or bare-metal ARM."""
    if mode == "docker":
        dest = target or "/home/arm/ovid"
        result = installer.stage_docker_dir(dest)
        click.echo(
            f"Staged Docker OVID files into {result['target']} "
            f"(state: {result['state_dir']})"
        )
    else:
        dest = target or "/opt/arm/arm/ripper"
        result = installer.install_bare_metal(dest, force=force)
        click.echo(
            f"Installed OVID shim into {result['target']} "
            f"(backup_created={result['backup_created']})"
        )


@main.command()
@click.option(
    "--target",
    default="/opt/arm/arm/ripper",
    show_default=True,
    help="Target ARM ripper directory.",
)
def uninstall(target: str) -> None:
    """Restore ARM's original identify.py and remove OVID shim files."""
    result = installer.uninstall_bare_metal(target)
    click.echo(
        f"Uninstalled OVID shim from {result['target']} "
        f"(restored={result['restored']}, removed={len(result['removed_files'])})"
    )


@main.command()
@click.argument("disc_path")
@click.option("--api-url", default=None, help="OVID API base URL.")
@click.option("--json", "as_json", is_flag=True, help="Output result as JSON.")
def lookup(disc_path: str, api_url: str | None, as_json: bool) -> None:
    """Fingerprint a disc and look it up in OVID."""
    resolved_api = api_url or os.environ.get("OVID_API_URL", "https://api.oviddb.org")
    result = identify_ovid.lookup_ovid(disc_path, api_url=resolved_api)
    if result is None:
        if as_json:
            click.echo(json.dumps({"match": False}))
        else:
            click.echo(f"No OVID match found for {disc_path}", err=True)
        sys.exit(1)

    if as_json:
        click.echo(json.dumps(result, indent=2))
    else:
        table = Table(title="OVID Disc Lookup")
        table.add_column("Field", style="cyan")
        table.add_column("Value")
        for key in ("fingerprint", "title", "year", "video_type", "confidence", "imdb_id", "tmdb_id"):
            val = result.get(key)
            if val not in (None, ""):
                table.add_row(key, str(val))
        episodes = result.get("episodes") or []
        if episodes:
            table.add_row("episodes", str(len(episodes)))
        extras = result.get("extras") or []
        if extras:
            table.add_row("extras", str(len(extras)))
        _console.print(table)


@main.command()
@click.argument("rip_dir")
@click.option("--manifest", required=True, help="Path to the OVID manifest JSON file.")
@click.option("--dry-run", is_flag=True, help="Preview planned renames without modifying files.")
@click.option("--json", "as_json", is_flag=True, help="Output rename plan as JSON.")
def rename(rip_dir: str, manifest: str, dry_run: bool, as_json: bool) -> None:
    """Rename ripped tracks in RIP_DIR using an OVID manifest."""
    manifest_data = json.loads(Path(manifest).read_text(encoding="utf-8"))
    plan = post_rip.rename_rip_dir(rip_dir, manifest_data, dry_run=dry_run)
    if as_json:
        payload = [
            {
                "title_index": action.title_index,
                "kind": action.kind,
                "source": str(action.source),
                "destination": str(action.destination),
            }
            for action in plan
        ]
        click.echo(json.dumps(payload, indent=2))
    else:
        table = Table(title="OVID Post-Rip Rename Plan" + (" (Dry Run)" if dry_run else ""))
        table.add_column("Title", justify="right")
        table.add_column("Kind")
        table.add_column("Source")
        table.add_column("Destination")
        for action in plan:
            table.add_row(
                str(action.title_index),
                action.kind,
                str(action.source),
                str(action.destination),
            )
        _console.print(table)


@main.group()
def pending() -> None:
    """Inspect and submit locally queued unknown discs."""


@pending.command("list")
@click.option("--state-dir", default=None, help="Path to OVID ARM state directory.")
@click.option("--json", "as_json", is_flag=True, help="Output pending discs as JSON.")
def pending_list(state_dir: str | None, as_json: bool) -> None:
    """List pending unknown discs."""
    entries = pending_queue.load_pending_discs(state_dir=state_dir)
    if as_json:
        click.echo(json.dumps(entries, indent=2))
        return

    if not entries:
        click.echo("No pending discs.")
        return

    table = Table(title="OVID Pending Discs")
    table.add_column("Fingerprint", style="cyan")
    table.add_column("Format")
    table.add_column("ARM Title")
    table.add_column("Year")
    table.add_column("Snapshot")
    for entry in entries:
        table.add_row(
            str(entry.get("fingerprint", "")),
            str(entry.get("disc_format", "")),
            str(entry.get("arm_title", "")),
            str(entry.get("arm_year", "")),
            "yes" if entry.get("fingerprint_json") else "no",
        )
    _console.print(table)


def _coerce_year(raw: str | int | None) -> int | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _build_submission_from_entry(
    entry: dict[str, Any],
    *,
    auto: bool,
) -> tuple[str, dict[str, Any]]:
    """Return ``(endpoint_path, payload)`` for a pending queue entry."""
    fp = entry["fingerprint"]
    fp_json = entry.get("fingerprint_json")
    arm_title = str(entry.get("arm_title") or "").strip()
    arm_year = str(entry.get("arm_year") or "").strip()
    arm_imdb = str(entry.get("arm_imdb_id") or "").strip()
    arm_vtype = str(entry.get("arm_video_type") or "").strip().lower()
    default_type = "tv" if arm_vtype in ("series", "tv") else "movie"

    if isinstance(fp_json, dict) and fp_json:
        if auto and arm_title:
            title = arm_title
            year = _coerce_year(arm_year)
            content_type = default_type
            imdb_id = arm_imdb
        else:
            title = click.prompt("Title", default=arm_title or fp)
            year_raw = click.prompt("Year", default=arm_year, show_default=bool(arm_year))
            year = _coerce_year(year_raw)
            content_type = click.prompt(
                "Content type",
                default=default_type,
                type=click.Choice(["movie", "tv"]),
            )
            imdb_id = click.prompt("IMDb ID", default=arm_imdb, show_default=bool(arm_imdb))

        payload = dict(fp_json)
        payload["fingerprint"] = fp
        aliases = entry.get("fingerprint_aliases")
        if aliases and "fingerprint_aliases" not in payload:
            payload["fingerprint_aliases"] = list(aliases)
        payload["title"] = title
        if year is not None:
            payload["year"] = year
        payload["content_type"] = content_type
        if imdb_id:
            payload["imdb_id"] = imdb_id
        return "/v1/disc", payload

    reg_payload: dict[str, Any] = {"fingerprint": fp}
    aliases = entry.get("fingerprint_aliases")
    if aliases:
        reg_payload["aliases"] = list(aliases)
    return "/v1/disc/register", reg_payload


@pending.command("submit")
@click.option("--fingerprint", default=None, help="Submit only the matching fingerprint.")
@click.option("--api-url", default=None, help="OVID API base URL.")
@click.option("--token", default=None, help="OVID API bearer token.")
@click.option("--state-dir", default=None, help="Path to OVID ARM state directory.")
@click.option(
    "--auto",
    is_flag=True,
    help="Submit automatically without prompting when ARM metadata and snapshot exist.",
)
def pending_submit(
    fingerprint: str | None,
    api_url: str | None,
    token: str | None,
    state_dir: str | None,
    auto: bool,
) -> None:
    """Submit pending unknown discs to OVID and remove succeeded entries."""
    resolved_token = installer.resolve_api_token(token)
    if not resolved_token:
        click.echo("Error: OVID_API_TOKEN or .ovid_token is required to submit.", err=True)
        sys.exit(1)

    resolved_api = (
        api_url or os.environ.get("OVID_API_URL") or "https://api.oviddb.org"
    ).rstrip("/")
    entries = pending_queue.load_pending_discs(state_dir=state_dir)
    if fingerprint:
        entries = [e for e in entries if e.get("fingerprint") == fingerprint]
        if not entries:
            click.echo(f"No pending disc found for fingerprint {fingerprint}", err=True)
            sys.exit(1)

    if not entries:
        click.echo("No pending discs to submit.")
        return

    headers = {"Authorization": f"Bearer {resolved_token}"}
    submitted = 0
    failed = 0

    for entry in entries:
        fp = entry.get("fingerprint", "")
        endpoint, payload = _build_submission_from_entry(entry, auto=auto)
        try:
            resp = requests.post(
                f"{resolved_api}{endpoint}",
                json=payload,
                headers=headers,
                timeout=10,
            )
            if resp.status_code in (200, 201, 409):
                pending_queue.remove_pending_disc(fp, state_dir=state_dir)
                submitted += 1
                click.echo(f"Submitted {fp} via {endpoint} (HTTP {resp.status_code})")
            else:
                failed += 1
                click.echo(
                    f"Failed {fp} via {endpoint}: HTTP {resp.status_code}",
                    err=True,
                )
        except Exception as exc:  # noqa: BLE001
            failed += 1
            click.echo(f"Failed {fp} via {endpoint}: {exc}", err=True)

    click.echo(f"Summary: {submitted} submitted, {failed} failed.")
    if failed:
        sys.exit(1)


@pending.command("clear")
@click.option("--fingerprint", default=None, help="Remove only the matching fingerprint.")
@click.option("--all", "clear_all", is_flag=True, help="Remove all pending entries.")
@click.option("--state-dir", default=None, help="Path to OVID ARM state directory.")
def pending_clear(
    fingerprint: str | None,
    clear_all: bool,
    state_dir: str | None,
) -> None:
    """Clear pending unknown disc entries."""
    if not fingerprint and not clear_all:
        raise click.UsageError("Specify --fingerprint <fp> or --all.")

    if fingerprint:
        removed = pending_queue.remove_pending_disc(fingerprint, state_dir=state_dir)
        if not removed:
            click.echo(f"No pending disc found for fingerprint {fingerprint}", err=True)
            sys.exit(1)
        click.echo(f"Removed {fingerprint} from pending queue.")
        return

    entries = pending_queue.load_pending_discs(state_dir=state_dir)
    count = 0
    for entry in entries:
        fp = entry.get("fingerprint")
        if fp and pending_queue.remove_pending_disc(fp, state_dir=state_dir):
            count += 1
    click.echo(f"Cleared {count} pending disc(s).")


if __name__ == "__main__":
    main()
