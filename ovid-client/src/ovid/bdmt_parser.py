"""Parse bdmt_*.xml files for Blu-ray disc title and title names.

The bdmt (Blu-ray Disc Meta) XML files live at BDMV/META/DL/bdmt_*.xml.
They use the namespace urn:BDA:bdmv;discinfo with prefix di:.
~20-40% of Blu-rays include these files.
"""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from pathlib import Path

logger = logging.getLogger(__name__)

_MAX_BDMT_BYTES = 1 * 1024 * 1024  # 1 MiB cap for bdmt_*.xml
_UNSAFE_XML_DECL_RE = re.compile(rb"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)

_BDMT_NS = {"di": "urn:BDA:bdmv;discinfo"}

# Clark-notation key for namespaced ``di:name`` XML *attributes* (track and
# file references carry the MPLS filename as an attribute, not child text).
_DI_NAME_ATTR = "{urn:BDA:bdmv;discinfo}name"

# ---------------------------------------------------------------------------
# Region code to bdmt language file mapping (D-09)
# ---------------------------------------------------------------------------

_REGION_LANG_MAP: dict[str, str] = {
    "A": "eng",
    "B": "eng",
    # Deliberately simple region→primary-language default. C differs from
    # A/B so the D-09 region branch selects something observably different
    # from the sorted-first fallback (IN-02). Unknown letters default to eng
    # via the .get() lookup below.
    "C": "spa",
}


# ---------------------------------------------------------------------------
# bdmt file discovery
# ---------------------------------------------------------------------------

def find_bdmt_file(meta_dir: Path, region_code: str | None = None) -> Path | None:
    """Find the best bdmt_*.xml file in the META/DL directory.

    Tries region-matched file first (D-09), falls back to first found.
    Returns None if no bdmt files exist.

    Args:
        meta_dir: Path to the BDMV/META/DL directory.
        region_code: Optional disc region code (A, B, C).

    Returns:
        Path to the best bdmt file, or None.
    """
    if not meta_dir.is_dir():
        return None

    bdmt_files = sorted(meta_dir.glob("bdmt_*.xml"))
    if not bdmt_files:
        return None

    if region_code:
        lang = _REGION_LANG_MAP.get(region_code, "eng")
        target = f"bdmt_{lang}.xml"
        for f in bdmt_files:
            if f.name == target:
                return f

    return bdmt_files[0]


# ---------------------------------------------------------------------------
# bdmt XML parsing
# ---------------------------------------------------------------------------

def parse_bdmt(path: str | Path) -> dict | None:
    """Parse a bdmt_*.xml file and return disc title and per-title names.

    Returns dict with 'disc_title' (str | None) and 'title_names'
    (lowercased MPLS filename → track name, {} when no trackInfo present),
    or None on parse failure. Silent skip on missing file or malformed XML
    (D-08). Single file, single language read (D-02).

    Args:
        path: Path to a bdmt_*.xml file.

    Returns:
        Dict with 'disc_title' and 'title_names' keys, or None on failure.
    """
    try:
        with open(path, "rb") as fh:
            raw = fh.read(_MAX_BDMT_BYTES + 1)
        if len(raw) > _MAX_BDMT_BYTES:
            logger.warning("bdmt XML file exceeds %d byte limit: %s", _MAX_BDMT_BYTES, path)
            return None
        if _UNSAFE_XML_DECL_RE.search(raw):
            logger.warning("Rejected bdmt XML with DOCTYPE/ENTITY declaration: %s", path)
            return None
        root = ET.fromstring(raw)

        # Scoped disc-title lookup (IN-03): the disc-printed title lives at
        # di:discinfo/di:title/di:name; album/track names must not shadow it.
        name_elem = root.find("di:discinfo/di:title/di:name", _BDMT_NS)
        if name_elem is None:
            # Fallback for non-standard files lacking the scoped path
            name_elem = root.find(".//di:name", _BDMT_NS)
        disc_title = (
            name_elem.text.strip()
            if name_elem is not None and name_elem.text
            else None
        )

        # Per-title (track) names keyed by lowercased MPLS filename (CHAP-10).
        # A track's name is its di:name attribute or di:name child text; its
        # playlist reference is the di:file child's di:name attribute.
        # Tracks missing either part are skipped silently.
        title_names: dict[str, str] = {}
        for track in root.findall(".//di:track", _BDMT_NS):
            name = track.get(_DI_NAME_ATTR)
            if not name:
                name_elem = track.find("di:name", _BDMT_NS)
                if name_elem is not None and name_elem.text:
                    name = name_elem.text
            file_elem = track.find("di:file", _BDMT_NS)
            if file_elem is None:
                continue
            mpls_name = file_elem.get(_DI_NAME_ATTR)
            if not name or not mpls_name:
                continue
            title_names[mpls_name.strip().lower()] = name.strip()

        return {"disc_title": disc_title, "title_names": title_names}
    except (ET.ParseError, OSError):
        return None


# ---------------------------------------------------------------------------
# BD chapter extraction from MPLS marks
# ---------------------------------------------------------------------------

def extract_bd_chapters(chapter_marks: list) -> list[dict]:
    """Extract chapter data from MPLS PlayListMark objects.

    Filters to mark_type==1 (entry marks only), converts 45kHz timestamps
    to integer seconds (D-03), uses 1-based chapter_index (D-05).

    Args:
        chapter_marks: List of ChapterMark objects from MPLS parser.

    Returns:
        List of chapter dicts with chapter_index, name, start_time_secs.
    """
    chapters = []
    chapter_idx = 1
    for mark in chapter_marks:
        if mark.mark_type != 1:
            continue
        chapters.append({
            "chapter_index": chapter_idx,
            "name": None,
            "start_time_secs": int(round(mark.timestamp / 45000)),
        })
        chapter_idx += 1
    return chapters
