"""Punctuation-normalized, multi-token, and fuzzy partial search helpers."""

from __future__ import annotations

import difflib
import re

_PUNCT_RE = re.compile(r"[:\-–—'’`·.,!?/_()\[\]]+")


def normalize_search_text(text: str) -> str:
    """Normalize *text* for punctuation-insensitive partial matching."""
    cleaned = text.lower().replace("&", " and ").replace("♥", " heart ")
    cleaned = _PUNCT_RE.sub(" ", cleaned)
    return " ".join(cleaned.split())


def tokenize_query(q: str) -> list[str]:
    """Return unique non-empty normalized tokens preserving query order."""
    return list(dict.fromkeys(normalize_search_text(q).split()))


def escape_like(token: str) -> str:
    """Escape SQL LIKE wildcards (\\, %, _) for safe ILIKE matching."""
    return token.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _fuzzy_similarity(
    query_norm: str,
    query_tokens: list[str],
    candidate_norm: str,
) -> float:
    if not query_norm or not candidate_norm:
        return 0.0

    best = difflib.SequenceMatcher(None, query_norm, candidate_norm).ratio()

    q_compact = query_norm.replace(" ", "")
    c_compact = candidate_norm.replace(" ", "")
    if q_compact and c_compact:
        best = max(best, difflib.SequenceMatcher(None, q_compact, c_compact).ratio())

    cand_tokens = candidate_norm.split()
    n = len(query_tokens)
    if n > 0 and len(cand_tokens) >= n:
        for i in range(len(cand_tokens) - n + 1):
            window = " ".join(cand_tokens[i : i + n])
            best = max(best, difflib.SequenceMatcher(None, query_norm, window).ratio())
            best = max(
                best,
                difflib.SequenceMatcher(None, q_compact, window.replace(" ", "")).ratio(),
            )

    # Token-level fuzzy match (catches single-word typos like "Minie" -> "Minnie")
    long_q = [t for t in query_tokens if len(t) >= 3]
    if long_q and cand_tokens:
        token_sims = [
            max(difflib.SequenceMatcher(None, qt, ct).ratio() for ct in cand_tokens)
            for qt in long_q
        ]
        if min(token_sims) >= 0.80:
            best = max(best, sum(token_sims) / len(token_sims))

    return best


def score_match(
    query_norm: str,
    query_tokens: list[str],
    title: str,
    extra_texts: list[str] | None = None,
) -> float:
    """Score how well *title* (and *extra_texts*) match a normalized query.

    Returns 0.0 when there is no match, or a positive relevance score up to 100.0.
    """
    if not query_norm or not query_tokens:
        return 0.0

    title_norm = normalize_search_text(title)
    if title_norm == query_norm:
        return 100.0
    if title_norm.startswith(query_norm):
        return 90.0
    if query_norm in title_norm:
        return 80.0

    title_tokens = title_norm.split()
    if all(any(qt in tt for tt in title_tokens) for qt in query_tokens):
        return 70.0

    extras = [normalize_search_text(t) for t in (extra_texts or []) if t and t.strip()]
    combined_norm = " ".join([title_norm, *extras]).strip()
    combined_tokens = combined_norm.split()
    if all(any(qt in ct for ct in combined_tokens) for qt in query_tokens):
        return 60.0

    best_sim = _fuzzy_similarity(query_norm, query_tokens, title_norm)
    for ex in extras:
        best_sim = max(best_sim, _fuzzy_similarity(query_norm, query_tokens, ex))

    if best_sim >= 0.72:
        return 40.0 + 15.0 * best_sim
    return 0.0
