"""OVID CLI — disc fingerprinting command-line interface.

Entry point: ``ovid fingerprint <path>``
"""

from __future__ import annotations

import json
import sys
from typing import Any, Union

import click

from ovid.disc_identity import DiscIdentitySet
from ovid.disc_structure import normalize_disc_structure, to_fingerprint_json
from ovid.disc import Disc
from ovid.submission import ContributorMetadata, build_submit_payload


@click.group()
def main() -> None:
    """OVID — Open Video Disc Identification Database client."""


@main.command()
@click.argument("path")
@click.option("--json", "-j", "output_json", is_flag=True, default=False,
              help="Output structured JSON with fingerprint and disc structure.")
def fingerprint(path: str, output_json: bool) -> None:
    """Compute and print the OVID fingerprint for a disc source.

    PATH may be a VIDEO_TS folder (DVD), BDMV folder (Blu-ray/UHD),
    an ISO image, or a block device.
    """
    try:
        result = _detect_and_fingerprint(path)
    except (FileNotFoundError, ValueError, OSError) as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)

    if output_json:
        click.echo(json.dumps(result, indent=2))
    else:
        click.echo(result["fingerprint"])


@main.command()
@click.argument("fingerprint")
@click.option("--api-url", default=None, help="OVID API base URL.")
@click.option("--token", default=None, help="Bearer token for API auth.")
def lookup(fingerprint: str, api_url: str | None, token: str | None) -> None:
    """Look up disc metadata by OVID fingerprint.

    Queries the OVID API and displays a Rich-formatted summary of the
    disc including release info, edition, and title/track details.
    """
    from ovid.client import OVIDClient

    client = OVIDClient(base_url=api_url, token=token)
    data = client.lookup(fingerprint)

    if data is None:
        click.echo(f"No disc found for fingerprint: {fingerprint}", err=True)
        sys.exit(1)

    _render_lookup(data)


@main.command()
@click.argument("path")
@click.option("--api-url", default=None, help="OVID API base URL.")
@click.option("--token", default=None, help="Bearer token for API auth.")
@click.option(
    "--region",
    type=click.Choice(["A", "B", "C"], case_sensitive=False),
    default=None,
    help="Disc region code; selects the bdmt language variant for Blu-rays (D-09).",
)
@click.option(
    "--label-titles",
    is_flag=True,
    default=False,
    help="Interactively label non-TMDB titles (extras, documentaries, etc.) in wizard mode.",
)
def submit(
    path: str,
    api_url: str | None,
    token: str | None,
    region: str | None,
    label_titles: bool,
) -> None:
    """Submit disc metadata to the OVID database via an interactive wizard.

    PATH may be a VIDEO_TS folder, an ISO image, or a block device.
    Steps: fingerprint → TMDB search → pick release → edition/disc# → submit.
    """
    from rich.console import Console

    from ovid.client import OVIDClient
    from ovid.scan import run_wizard

    console = Console()
    client = OVIDClient(base_url=api_url, token=token)

    try:
        disc: Union[Disc, "BDDisc"] = _open_disc(path)
    except (FileNotFoundError, ValueError, OSError) as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)

    try:
        result = run_wizard(
            disc, client, region=region, console=console, label_titles=label_titles
        )
        console.print(
            f"\n[green]✓[/green] Disc submitted — "
            f"status: {result.get('status', 'unknown')}"
        )
    except click.ClickException:
        raise
    except Exception as exc:
        click.echo(f"Error submitting disc: {exc}", err=True)
        sys.exit(1)


@main.command()
@click.argument("path", required=False, default=None)
@click.option("--api-url", default=None, help="OVID API base URL.")
@click.option("--token", default=None, help="Bearer token for API auth.")
@click.option("--json", "-j", "output_json", is_flag=True, default=False, help="Output structured JSON.")
@click.option("--dry-run", is_flag=True, default=False, help="Fingerprint and lookup without submitting.")
@click.option("--wizard", is_flag=True, default=False, help="Run interactive TMDB/set wizard on miss.")
@click.option("--batch", is_flag=True, default=False, help="Scan all ISOs/disc folders under PATH.")
@click.option("--no-recursive", is_flag=True, default=False, help="Only scan top-level entries in --batch mode.")
@click.option("--wait", is_flag=True, default=False, help="Wait for an optical disc to be inserted.")
@click.option("--drive", default=None, help="Explicit optical drive device path.")
@click.option("--eject", is_flag=True, default=False, help="Eject the optical drive after a successful scan.")
@click.option("--no-eject", is_flag=True, default=False, help="Do not eject the optical drive after scanning (overrides wizard auto-eject).")
@click.option(
    "--region",
    type=click.Choice(["A", "B", "C"], case_sensitive=False),
    default=None,
    help="Disc region code; selects the bdmt language variant for Blu-rays.",
)
@click.option(
    "--tv-layout",
    default=None,
    help="Comma-separated TV layout rules (e.g. 'same-episode-alternates,combined-dup').",
)
@click.option(
    "--label-titles",
    is_flag=True,
    default=False,
    help="Interactively label non-TMDB titles (extras, documentaries, etc.) in wizard mode.",
)
def scan(
    path: str | None,
    api_url: str | None,
    token: str | None,
    output_json: bool,
    dry_run: bool,
    wizard: bool,
    batch: bool,
    no_recursive: bool,
    wait: bool,
    drive: str | None,
    eject: bool,
    no_eject: bool,
    region: str | None,
    tv_layout: str | None,
    label_titles: bool,
) -> None:
    """Scan a disc, ISO, or folder, check OVID, and submit if unknown."""
    from rich.console import Console
    from rich.panel import Panel

    from ovid.client import OVIDClient
    from ovid.config import expiry_warning
    from ovid.errors import ScanError, error_envelope
    from ovid.scan import run_batch, run_scan
    from ovid.tmdb import parse_tv_layout_option

    parsed_tv_layout = None
    if tv_layout is not None:
        try:
            parsed_tv_layout = parse_tv_layout_option(tv_layout)
        except ValueError as exc:
            raise click.BadParameter(str(exc), param_hint="'--tv-layout'") from exc

    console = Console()
    client = OVIDClient(base_url=api_url, token=token)
    if client.token and not output_json:
        warn = expiry_warning(client.token)
        if warn:
            console.print(f"[yellow]Warning:[/yellow] {warn}")

    if batch:
        if not path:
            click.echo("Error: --batch requires a directory PATH.", err=True)
            sys.exit(2)
        summary = run_batch(
            path,
            client,
            recursive=not no_recursive,
            dry_run=dry_run,
            region=region,
        )
        if output_json:
            click.echo(json.dumps({
                "ok": summary.failed == 0,
                "status": "batch_complete",
                "total": summary.total,
                "known": summary.known,
                "submitted": summary.submitted,
                "pending_login": summary.pending_login,
                "dry_run": summary.dry_run,
                "deduped": summary.deduped,
                "failed": summary.failed,
                "results": summary.results,
            }, indent=2))
        else:
            console.print(
                f"Batch complete: total={summary.total} known={summary.known} "
                f"submitted={summary.submitted} deduped={summary.deduped} failed={summary.failed}"
            )
        sys.exit(summary.exit_code)

    try:
        outcome = run_scan(
            path,
            client,
            dry_run=dry_run,
            region=region,
            wait=wait,
            drive=drive,
            eject=eject,
            no_eject=no_eject,
            wizard=wizard,
            progress_cb=(None if output_json else (lambda msg: click.echo(msg, err=True))),
            tv_layout=parsed_tv_layout,
            label_titles=label_titles,
        )
    except ScanError as exc:
        if output_json:
            click.echo(json.dumps(error_envelope(exc.error_class, exc.message, exc.fix), indent=2))
        else:
            body = exc.message + (f"\nFix: {exc.fix}" if exc.fix else "")
            console.print(Panel(body, title=f"Scan Error ({exc.error_class})", border_style="red"))
        sys.exit(exc.exit_code)

    if output_json:
        click.echo(json.dumps(outcome.to_dict(), indent=2))
        return

    if outcome.status == "known" and outcome.disc is not None:
        _render_lookup(outcome.disc)
        if outcome.url:
            console.print(f"Entry: {outcome.url}")
    elif outcome.status == "miss_submitted":
        if outcome.set_outcomes is None:
            console.print(f"[green]✓[/green] Submitted {outcome.fingerprint} ({outcome.format})")
            if outcome.url:
                console.print(f"Entry: {outcome.url}")
    elif outcome.status == "pending_login":
        console.print(f"[yellow]Not logged in.[/yellow] Run `ovid login` to submit {outcome.fingerprint}.")
        console.print(json.dumps(outcome.payload, indent=2))
    elif outcome.status == "dry_run":
        console.print(f"[cyan]Dry run:[/cyan] {outcome.fingerprint} ({outcome.format})")
        console.print(json.dumps(outcome.payload, indent=2))


@main.command()
@click.option("--drive", default=None, help="Explicit optical drive device path.")
def eject(drive: str | None) -> None:
    """Eject the optical disc from the drive."""
    from ovid.mount import eject_device

    if eject_device(drive):
        click.echo("Ejected optical drive.")
    else:
        click.echo("Error: Could not eject optical drive.", err=True)
        sys.exit(1)


@main.command()
@click.option("--api-url", default=None, help="OVID API base URL.")
@click.option(
    "--provider",
    type=click.Choice(["github", "google", "apple", "mastodon"], case_sensitive=False),
    default="github",
    help="OAuth provider to authenticate with.",
)
@click.option("--domain", default=None, help="Mastodon instance domain (required for mastodon).")
@click.option("--no-browser", is_flag=True, default=False, help="Print URL without opening browser.")
def login(api_url: str | None, provider: str, domain: str | None, no_browser: bool) -> None:
    """Authenticate with an OVID server via browser OAuth and store the token."""
    from ovid.login import run_login

    try:
        res = run_login(
            api_url=api_url,
            provider=provider.lower(),
            domain=domain,
            open_browser=not no_browser,
            echo_fn=click.echo,
        )
    except Exception as exc:
        click.echo(f"Login failed: {exc}", err=True)
        sys.exit(1)

    username = (res.get("user") or {}).get("username") or "user"
    click.echo(f"Logged in as {username} on {res['server']} (saved to {res['config_path']})")


@main.command()
@click.option("--api-url", default=None, help="OVID API base URL.")
def logout(api_url: str | None) -> None:
    """Remove stored credentials for an OVID server from local config."""
    from ovid.config import clear_server_token, resolve_server_url

    server = resolve_server_url(api_url)
    if clear_server_token(server):
        click.echo(f"Logged out from {server}.")
    else:
        click.echo(f"No stored credentials for {server}.")


@main.command()
@click.option("--api-url", default=None, help="OVID API base URL.")
@click.option("--token", default=None, help="Bearer token for API auth.")
def whoami(api_url: str | None, token: str | None) -> None:
    """Show the currently authenticated OVID user."""
    from ovid.client import OVIDClient
    from ovid.config import expiry_warning

    client = OVIDClient(base_url=api_url, token=token)
    if not client.token:
        click.echo("Not logged in. Run `ovid login`.", err=True)
        sys.exit(1)
    warn = expiry_warning(client.token)
    if warn:
        click.echo(f"Warning: {warn}", err=True)
    user = client.me()
    click.echo(f"{user.get('username', 'unknown')} ({client.base_url})")


@main.command()
@click.argument("fingerprint")
@click.argument(
    "vote",
    type=click.Choice(["approve", "reject", "abstain"], case_sensitive=False),
)
@click.option("--rationale", default=None, help="Optional rationale for your vote.")
@click.option("--api-url", default=None, help="OVID API base URL.")
@click.option("--token", default=None, help="Bearer token for API auth.")
@click.option("--json", "-j", "output_json", is_flag=True, default=False, help="Output structured JSON.")
def vote(
    fingerprint: str,
    vote: str,
    rationale: str | None,
    api_url: str | None,
    token: str | None,
    output_json: bool,
) -> None:
    """Cast a community vote (approve, reject, or abstain) on a disc."""
    from ovid.client import OVIDClient

    client = OVIDClient(base_url=api_url, token=token)
    if not client.token:
        click.echo("Not logged in. Run `ovid login`.", err=True)
        sys.exit(1)

    normalized_vote = vote.lower()
    summary = client.vote_disc(fingerprint, normalized_vote, rationale=rationale)

    if output_json:
        click.echo(json.dumps(summary, indent=2))
        return

    _render_vote_summary(summary, normalized_vote)


# ------------------------------------------------------------------
# Auto-detection helpers
# ------------------------------------------------------------------

def _is_bd_path(path: str) -> bool:
    """Check whether *path* contains a BDMV subdirectory (case-insensitive)."""
    import os

    if not os.path.isdir(path):
        return False
    basename = os.path.basename(os.path.normpath(path))
    if basename.upper() == "BDMV":
        return True
    try:
        for entry in os.listdir(path):
            if entry.upper() == "BDMV" and os.path.isdir(os.path.join(path, entry)):
                return True
    except OSError:
        pass
    return False


def _open_disc(path: str) -> Union[Disc, Any]:
    """Open a disc from *path*, auto-detecting BD vs DVD.

    Returns a :class:`BDDisc` or :class:`Disc` instance.
    """
    if _is_bd_path(path):
        from ovid.bd_disc import BDDisc
        return BDDisc.from_path(path)
    return Disc.from_path(path)


def _detect_and_fingerprint(path: str) -> dict:
    """Auto-detect BD vs DVD, parse, and return a structured result dict.

    Returns a dict with keys:
    - ``fingerprint``: the OVID fingerprint string
    - ``format``: ``'DVD'``, ``'Blu-ray'``, or ``'UHD'``
    - ``source_type``: reader class name
    - ``structure``: format-specific disc structure

    For Blu-ray/UHD, ``tier`` is also included (1 or 2).
    """
    disc = _open_disc(path)
    return to_fingerprint_json(
        normalize_disc_structure(disc),
        _disc_identity_set(disc),
    )


def _disc_identity_set(disc: Any) -> DiscIdentitySet | None:
    identity_set = getattr(disc, "_identity_set", None)
    if isinstance(identity_set, DiscIdentitySet):
        return identity_set
    return None


# ------------------------------------------------------------------
# Submit helpers
# ------------------------------------------------------------------

def _tmdb_search_flow(
    console: "rich.console.Console",  # noqa: F821
    search_fn,
    *,
    default_query: str | None = None,
) -> dict | None:
    """Run the TMDB search → pick loop.

    Returns the chosen ``{id, title, year, overview}`` dict, or ``None``
    if the user should fall back to manual entry (no API key, empty results,
    or user opts out).
    """
    import os

    import requests
    from rich.prompt import IntPrompt, Prompt
    from rich.table import Table

    from ovid.tmdb import TMDBAuthError, has_tmdb_credentials

    if not has_tmdb_credentials():
        console.print(
            "\n[yellow]TMDB_ACCESS_TOKEN / TMDB_API_KEY not set — entering title manually.[/yellow]"
        )
        return None

    first_attempt = True
    while True:
        if first_attempt and default_query:
            query = Prompt.ask(
                "\nSearch TMDB for title (or movie:ID / tv:ID / URL)",
                default=default_query,
            )
        else:
            query = Prompt.ask("\nSearch TMDB for title (or movie:ID / tv:ID / URL)")
        first_attempt = False
        try:
            results = search_fn(query)
        except TMDBAuthError as exc:
            console.print(f"[red]{exc}[/red]")
            console.print("[yellow]Falling back to manual title entry.[/yellow]")
            return None
        except requests.RequestException as exc:
            console.print(f"[yellow]TMDB search failed: {exc}[/yellow]")
            retry = Prompt.ask(
                "Try another search? (y/n)", choices=["y", "n"], default="y"
            )
            if retry == "n":
                return None
            continue

        if not results:
            console.print("[yellow]No results found.[/yellow]")
            retry = Prompt.ask(
                "Try another search? (y/n)", choices=["y", "n"], default="y"
            )
            if retry == "n":
                return None
            continue

        table = Table(title="TMDB Results")
        table.add_column("#", style="dim", width=4, justify="right")
        table.add_column("Type", width=6)
        table.add_column("Title", min_width=20)
        table.add_column("Year", width=6)
        table.add_column("Overview", max_width=50)

        for i, r in enumerate(results[:10], start=1):
            overview = (r.get("overview") or "")[:80]
            if len(r.get("overview", "")) > 80:
                overview += "…"
            kind_label = "TV" if r.get("media_type") == "tv" else "Movie"
            table.add_row(
                str(i),
                kind_label,
                r["title"],
                r.get("year", ""),
                overview,
            )

        console.print(table)
        console.print("[dim]Enter 0 to search again, or -1 for manual entry.[/dim]")

        pick = IntPrompt.ask("Pick a result", default=1)
        if pick == -1:
            return None
        if pick == 0:
            continue
        if 1 <= pick <= len(results[:10]):
            return results[pick - 1]

        console.print("[red]Invalid selection.[/red]")


def _render_lookup(data: dict) -> None:
    """Render disc lookup response as Rich-formatted output."""
    from rich.console import Console
    from rich.table import Table

    console = Console()

    release = data.get("release") or {}
    title = release.get("title", "Unknown")
    year = release.get("year")
    edition = data.get("edition_name") or "—"
    confidence = data.get("confidence", "unknown")
    disc_num = data.get("disc_number", 1)
    total_discs = data.get("total_discs", 1)
    disc_format = data.get("format", "unknown")

    # Header section
    year_str = f" ({year})" if year else ""
    console.print(f"\n[bold]{title}{year_str}[/bold]")
    console.print(
        f"  Edition: {edition}  ·  "
        f"Disc {disc_num}/{total_discs}  ·  "
        f"Format: {disc_format}  ·  "
        f"Confidence: {confidence}"
    )
    console.print(f"  Fingerprint: {data.get('fingerprint', '?')}\n")

    # Titles table
    titles = data.get("titles", [])
    if not titles:
        console.print("[dim]No title information available.[/dim]")
        return

    table = Table(title="Titles", show_lines=False)
    table.add_column("#", style="dim", width=4, justify="right")
    table.add_column("Name", min_width=12)
    table.add_column("Duration", justify="right")
    table.add_column("Ch.", justify="right", width=4)
    table.add_column("Audio", min_width=10)
    table.add_column("Subtitles", min_width=10)

    for t in titles:
        idx = str(t.get("title_index", "?"))
        name = t.get("display_name") or t.get("title_type") or "—"
        if t.get("is_main_feature"):
            name = f"[bold]{name}[/bold] ★"

        dur_secs = t.get("duration_secs")
        if dur_secs is not None:
            m, s = divmod(dur_secs, 60)
            h, m = divmod(m, 60)
            duration = f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
        else:
            duration = "—"

        chapters = str(t.get("chapter_count", "—"))

        audio_langs = [
            tr.get("language", "?")
            for tr in t.get("audio_tracks", [])
        ]
        sub_langs = [
            tr.get("language", "?")
            for tr in t.get("subtitle_tracks", [])
        ]

        table.add_row(
            idx,
            name,
            duration,
            chapters,
            ", ".join(audio_langs) or "—",
            ", ".join(sub_langs) or "—",
        )

    console.print(table)


def _render_vote_summary(summary: dict[str, Any], vote: str) -> None:
    """Render community vote tally and consensus status."""
    from rich.console import Console

    console = Console()
    fp = summary.get("fingerprint", "?")
    status = summary.get("status", "unknown")
    approve_count = summary.get("approve_count", 0)
    reject_count = summary.get("reject_count", 0)
    abstain_count = summary.get("abstain_count", 0)
    approve_weight = summary.get("approve_weight", 0.0)
    reject_weight = summary.get("reject_weight", 0.0)
    total_voters = summary.get("total_voters", 0)
    quorum_required = summary.get("quorum_required", 0)
    weight_threshold = summary.get("weight_threshold", 0.0)
    auto_resolved = bool(summary.get("auto_resolved", False))
    resolved_action = summary.get("resolved_action")

    console.print(f"\n[green]✓[/green] Vote recorded: [bold]{vote}[/bold] on {fp}")
    console.print(f"  Disc status: {status}")
    console.print(
        f"  Tally: approve={approve_count} (weight {approve_weight}), "
        f"reject={reject_count} (weight {reject_weight}), "
        f"abstain={abstain_count}"
    )
    console.print(
        f"  Quorum: {total_voters}/{quorum_required} voters "
        f"(weight threshold: {weight_threshold})"
    )
    if auto_resolved:
        action_str = f" — action: {resolved_action}" if resolved_action else ""
        console.print(f"  [bold green]Consensus reached: auto-resolved{action_str}[/bold green]")
    else:
        console.print("  [dim]Consensus pending (not yet auto-resolved)[/dim]")


if __name__ == "__main__":
    main()
