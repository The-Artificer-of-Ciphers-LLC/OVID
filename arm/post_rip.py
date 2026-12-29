"""Post-rip Plex/Jellyfin/Emby track renamer for OVID-identified discs.

Matches MakeMKV/ARM output files (``*_t00.mkv``, ``title_t01.mkv``,
``B1_t02.mkv``, or an explicit ``title_map``) against an OVID manifest's
``episodes`` and ``extras`` lists and organizes them into Plex/Jellyfin
directory conventions.

Usage (CLI)::

    python -m arm.post_rip /path/to/rip_dir --manifest ovid_manifest_123.json --dry-run
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

_TRACK_INDEX_RE = re.compile(r"_t(\d+)\.[^.]+$", re.IGNORECASE)
_UNSAFE_CHARS_RE = re.compile(r'[/\\:*?"<>|]')
_WHITESPACE_RE = re.compile(r"\s+")

_EXTRAS_SUBFOLDERS: dict[str, str] = {
    "behind_the_scenes": "Behind The Scenes",
    "deleted_scenes": "Deleted Scenes",
    "featurette": "Featurettes",
    "documentary": "Featurettes",
    "interview": "Interviews",
    "trailer": "Trailers",
}


@dataclass(frozen=True)
class RenameAction:
    """A single planned or executed file rename."""

    title_index: int
    source: Path
    destination: Path
    kind: str  # "episode" or "extra"


RenamePlan = list[RenameAction]


def sanitize_filename(name: str) -> str:
    """Strip filesystem-unsafe characters and collapse whitespace."""
    cleaned = _UNSAFE_CHARS_RE.sub("", name or "")
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    return cleaned.strip(".")


def _format_episode_code(
    season_number: int,
    episode_number: int,
    episode_end_number: int | None = None,
) -> str:
    base = f"S{season_number:02d}E{episode_number:02d}"
    if episode_end_number is not None and episode_end_number > episode_number:
        return f"{base}-E{episode_end_number:02d}"
    return base


def _extract_title_index(
    file_path: Path,
    title_map: Mapping[str | Path, int] | None = None,
) -> int | None:
    if title_map is not None:
        if file_path in title_map:
            return title_map[file_path]
        if file_path.name in title_map:
            return title_map[file_path.name]
        if str(file_path) in title_map:
            return title_map[str(file_path)]
    match = _TRACK_INDEX_RE.search(file_path.name)
    if match:
        return int(match.group(1))
    return None


def _resolve_collision(
    candidate: Path,
    source: Path,
    reserved: set[Path],
) -> Path:
    """Return a non-colliding destination path, appending `` (2)``, `` (3)``, etc."""
    if candidate == source and candidate not in reserved:
        return candidate

    stem = candidate.stem
    suffix = candidate.suffix
    parent = candidate.parent
    attempt = candidate
    counter = 2
    while attempt in reserved or (attempt != source and attempt.exists()):
        attempt = parent / f"{stem} ({counter}){suffix}"
        counter += 1
    return attempt


def plan_renames(
    rip_dir: str | Path,
    manifest: Mapping[str, Any],
    *,
    title_map: Mapping[str | Path, int] | None = None,
) -> RenamePlan:
    """Build a :data:`RenamePlan` for *rip_dir* using *manifest*.

    Tracks whose ``title_index`` is not present in ``manifest["episodes"]``
    or ``manifest["extras"]`` are skipped.
    """
    base_dir = Path(rip_dir)
    if base_dir.is_symlink() or not base_dir.is_dir():
        return []
    resolved_base = base_dir.resolve()

    show_title = sanitize_filename(str(manifest.get("title") or "")) or "Unknown"

    episodes_by_idx: dict[int, Mapping[str, Any]] = {}
    for ep in manifest.get("episodes") or []:
        idx = ep.get("title_index")
        if idx is not None:
            episodes_by_idx[int(idx)] = ep

    extras_by_idx: dict[int, Mapping[str, Any]] = {}
    for extra in manifest.get("extras") or []:
        idx = extra.get("title_index")
        if idx is not None:
            extras_by_idx[int(idx)] = extra

    files = sorted(
        (
            p
            for p in base_dir.iterdir()
            if not p.is_symlink() and p.is_file() and not p.name.startswith(".")
        ),
        key=lambda p: p.name,
    )

    plan: RenamePlan = []
    reserved: set[Path] = set()

    for src in files:
        title_index = _extract_title_index(src, title_map=title_map)
        if title_index is None:
            continue

        ext = src.suffix
        if title_index in episodes_by_idx:
            ep = episodes_by_idx[title_index]
            raw_season = ep["season_number"]
            if isinstance(raw_season, str) and (
                ".." in raw_season or "/" in raw_season or "\\" in raw_season
            ):
                raise ValueError(f"Unsafe season_number: {raw_season!r}")
            season = int(raw_season)
            ep_num = int(ep["episode_number"])
            ep_end = ep.get("episode_end_number")
            raw_ep_code = ep.get("episode_code")
            if raw_ep_code is not None:
                raw_ep_code_str = str(raw_ep_code)
                if ".." in raw_ep_code_str or "/" in raw_ep_code_str or "\\" in raw_ep_code_str:
                    raise ValueError(f"Unsafe episode_code: {raw_ep_code!r}")
                ep_code = sanitize_filename(raw_ep_code_str) or _format_episode_code(
                    season, ep_num, ep_end
                )
            else:
                ep_code = _format_episode_code(season, ep_num, ep_end)
            ep_name = sanitize_filename(str(ep.get("episode_name") or ""))
            if ep_name:
                filename = f"{show_title} - {ep_code} - {ep_name}{ext}"
            else:
                filename = f"{show_title} - {ep_code}{ext}"
            raw_dest = base_dir / f"Season {season:02d}" / filename
            dest = _resolve_collision(raw_dest, src, reserved)
            if not dest.resolve().is_relative_to(resolved_base):
                raise ValueError(f"Destination escapes rip_dir: {dest}")
            reserved.add(dest)
            plan.append(
                RenameAction(
                    title_index=title_index,
                    source=src,
                    destination=dest,
                    kind="episode",
                )
            )
        elif title_index in extras_by_idx:
            extra = extras_by_idx[title_index]
            title_type = str(extra.get("title_type") or "").strip().lower()
            subfolder = _EXTRAS_SUBFOLDERS.get(title_type, "Other")
            display_name = (
                sanitize_filename(str(extra.get("display_name") or ""))
                or f"Extra {title_index:02d}"
            )
            raw_dest = base_dir / subfolder / f"{display_name}{ext}"
            dest = _resolve_collision(raw_dest, src, reserved)
            if not dest.resolve().is_relative_to(resolved_base):
                raise ValueError(f"Destination escapes rip_dir: {dest}")
            reserved.add(dest)
            plan.append(
                RenameAction(
                    title_index=title_index,
                    source=src,
                    destination=dest,
                    kind="extra",
                )
            )

    return plan


def rename_rip_dir(
    rip_dir: str | Path,
    manifest: Mapping[str, Any],
    *,
    dry_run: bool = False,
    title_map: Mapping[str | Path, int] | None = None,
) -> RenamePlan:
    """Plan and optionally execute post-rip track renames in *rip_dir*."""
    base_dir = Path(rip_dir)
    if base_dir.is_symlink():
        return []
    resolved_base = base_dir.resolve()
    plan = plan_renames(rip_dir, manifest, title_map=title_map)
    if dry_run:
        return plan

    for action in plan:
        if action.source == action.destination:
            continue
        if action.source.is_symlink():
            continue
        if not action.destination.resolve().is_relative_to(resolved_base):
            raise ValueError(f"Destination escapes rip_dir: {action.destination}")
        action.destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(action.source), str(action.destination))
    return plan


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m arm.post_rip",
        description="Rename MakeMKV/ARM ripped tracks using an OVID manifest.",
    )
    parser.add_argument("rip_dir", help="Directory containing ripped track files.")
    parser.add_argument(
        "--manifest",
        required=True,
        help="Path to the OVID manifest JSON file.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned renames without modifying files.",
    )
    args = parser.parse_args(argv)

    rip_path = Path(args.rip_dir)
    if not rip_path.is_dir():
        print(f"Error: rip_dir does not exist: {rip_path}", file=sys.stderr)
        return 1

    manifest_path = Path(args.manifest)
    try:
        with open(manifest_path, encoding="utf-8") as f:
            manifest = json.load(f)
    except OSError as exc:
        print(f"Error reading manifest {manifest_path}: {exc}", file=sys.stderr)
        return 1
    except json.JSONDecodeError as exc:
        print(f"Error parsing manifest {manifest_path}: {exc}", file=sys.stderr)
        return 1

    plan = rename_rip_dir(rip_path, manifest, dry_run=args.dry_run)
    prefix = "[DRY RUN] " if args.dry_run else ""
    for action in plan:
        rel_dest = action.destination.relative_to(rip_path)
        print(f"{prefix}{action.source.name} -> {rel_dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
