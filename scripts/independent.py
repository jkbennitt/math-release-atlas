#!/usr/bin/env python3
"""Curated independent source: one Lean-checked claim, pinned at two commits.

The line counts and checker results are cited from the pages named in the
receipts. Guard re-reads both pinned READMEs and requires the markers below.
The daily sync keeps this pin. It does not advance it when either default
branch moves, because the cited counts belong to these commits.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from atlaslib import (
    ROOT,
    UPSTREAM_JSON,
    AtlasError,
    claim_word_hits,
    load_upstream_pins,
    materialize_upstream,
    read_json,
    scan_overclaims,
    write_json,
)

INDEPENDENT_JSON = ROOT / "data" / "independent.json"
INDEPENDENT_SOURCE_ID = "independent"
INDEPENDENT_NAME = "Independent"
INDEPENDENT_ORG = "Independent"
CATALOGUE_SHAPE = "independent-claim"
BADGE = "Lean-checked claim, independently rebuilt"
COMMUNITY_REPO = "leanprover-community/riemann-hypothesis"
COMMUNITY_WEB = f"https://github.com/{COMMUNITY_REPO}"
COMMUNITY_COMMIT = "b3c3d1a99bfeed2c18c66dc77df73c8466af8b97"
COMMUNITY_DATE = "2026-12-08"
COMMUNITY_SUBJECT = "Merge pull request #17156 from leanprover-community/batch/m642-on-main"
LSERNAU_REPO = "lsernau/grh-lean"
LSERNAU_WEB = f"https://github.com/{LSERNAU_REPO}"
LSERNAU_COMMIT = "72fead102f663d5c7a407964a13dc0cf9d977207"
ANNOUNCEMENT_URL = "https://alpo.ge/remark.pdf"
SUTHERLAND_URL = "https://math.mit.edu/~drew/grh/"
SUTHERLAND_SHORT_URL = "https://math.mit.edu/~drew/shortgrh/"
COMPACT_URL = "https://mrubinst.github.io/grh-lean-compact-check/"
BLOG_URL = "https://leanprover-community.github.io/blog/posts/riemann-hypothesis/"
CLAY_URL = "https://www.claymath.org/news/millennium-prize-problems-update/"
ARXIV_URL = "https://arxiv.org/abs/2611.37492"
MODULES = 175_187
ARCHIVE_LINES = 17_374_215
READABLE_CODE_LINES = 299_902
COMPACT_CODE_LINES = 76_149
TABLE_ROWS = 1
CLAIMS = 1
COMMUNITY_MARKERS = (
    "RiemannHypothesis",
    LSERNAU_COMMIT,
    ANNOUNCEMENT_URL,
    "300,000 lines",
    "Apache",
)
LSERNAU_MARKERS = (
    "No mathematician has read it through",
    "about 300,000 lines",
    "about 76,000 lines",
    ANNOUNCEMENT_URL,
    "machine checks only",
    "propext",
    "Classical.choice",
    "Quot.sound",
    "Apache",
)
STATEMENT = (
    "Levent Alpöge announced a Lean archive on 20 Nov 2026. "
    "Andrew Sutherland at MIT records 175,187 modules and 17,374,215 lines. "
    "The headline type named there is Mathlib's Riemann Hypothesis. "
    "The shorter-rewrite README says no mathematician has read it through. "
    "The Clay Mathematics Institute posted an update on 4 Dec 2026. "
    "Schiller, arXiv 2611.37492, says the note is not a certification. "
    "This atlas did not run Lean."
)
CHECK_WORDING = "Machine checks are cited from the pages below. This atlas did not run Lean."
LICENSE_NOTE = (
    "The community README says the original archive was published without a license. "
    "The pinned repositories use Apache-2.0."
)
RECEIPTS: tuple[dict[str, str], ...] = (
    {
        "note": "Levent Alpöge announced a Lean archive on 20 Nov 2026. Andrew Sutherland names that file as the announcement.",
        "label": "alpo.ge/remark.pdf",
        "url": ANNOUNCEMENT_URL,
    },
    {
        "note": (
            "Andrew Sutherland at MIT records 175,187 modules and 17,374,215 lines in that archive. "
            "That page says all 175,187 modules compile. "
            "The axioms named there are only propext, Classical.choice, and Quot.sound. "
            "nanoda, con-leche, lean4lean, and the default and paranoid kernels accept the export on that page. "
            "Comparator on that page reports okay. "
            "The headline type named there is Mathlib's Riemann Hypothesis. "
            "Mathlib spells that type RiemannHypothesis. "
            "That page names four further statements about Dirichlet L-functions."
        ),
        "label": "math.mit.edu/~drew/grh/",
        "url": SUTHERLAND_URL,
    },
    {
        "note": "The Lean FRO and the Mathlib Initiative posted a joint statement on 21 Nov 2026.",
        "label": "Lean community blog",
        "url": BLOG_URL,
    },
    {
        "note": (
            "The community README says its main branch is based on the readable edition of the shorter rewrite. "
            "The community README says the original archive was published without a license. "
            "The pinned repositories use Apache-2.0."
        ),
        "label": "community README",
        "url": f"{COMMUNITY_WEB}/blob/{COMMUNITY_COMMIT}/README.md",
    },
    {
        "note": (
            "Luke Sernau and colleagues posted a shorter rewrite. "
            "The shorter-rewrite README names Levent Alpöge, with Claude, as the source of the archive. "
            "The shorter-rewrite README says the rewrite was made with colleagues at Anthropic, and Claude. "
            "Its README says the readable edition is about 300,000 lines and the compact edition is about 76,000 lines. "
            "The shorter-rewrite README says no mathematician has read it through, and that no paper comes with it."
        ),
        "label": "lsernau/grh-lean",
        "url": f"{LSERNAU_WEB}/blob/{LSERNAU_COMMIT}/README.md",
    },
    {
        "note": (
            "Sutherland's shorter-archive page records 299,902 code lines in the readable edition and 76,149 code lines in the compact edition. "
            "That page says both editions compile and names the same three axioms."
        ),
        "label": "math.mit.edu/~drew/shortgrh/",
        "url": SUTHERLAND_SHORT_URL,
    },
    {
        "note": (
            "A compact-edition page records a check of the shorter rewrite. "
            "That page says the comparator ran without the sandbox."
        ),
        "label": "grh-lean compact check",
        "url": COMPACT_URL,
    },
    {
        "note": (
            "The Clay Mathematics Institute posted an update on 4 Dec 2026. "
            "That update says the unhurried nature of the evaluation remains valuable."
        ),
        "label": "Clay Mathematics Institute, 4 Dec 2026",
        "url": CLAY_URL,
    },
    {
        "note": "Schiller, arXiv 2611.37492, answers a tautology critique and says the note is not a certification.",
        "label": "arXiv 2611.37492",
        "url": ARXIV_URL,
    },
)


def snapshot_body(payload: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if key not in {"generated_at", "snapshot_digest"}}


def snapshot_digest(payload: dict[str, Any]) -> str:
    encoded = json.dumps(snapshot_body(payload), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def readme_url() -> str:
    return f"{COMMUNITY_WEB}/blob/{COMMUNITY_COMMIT}/README.md"


def _require_markers(text: str, markers: tuple[str, ...], label: str) -> None:
    missing = [marker for marker in markers if marker not in text]
    if missing:
        raise AtlasError(f"{label} is missing {missing[0]}")


def build_independent() -> dict[str, Any]:
    payload: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "catalogue_shape": CATALOGUE_SHAPE,
        "source": {
            "id": INDEPENDENT_SOURCE_ID,
            "name": INDEPENDENT_NAME,
            "org": INDEPENDENT_ORG,
            "repo": COMMUNITY_WEB,
            "commit": COMMUNITY_COMMIT,
            "paper": None,
            "license": "Apache-2.0",
            "sync": "pinned commits; Guard re-reads both READMEs; daily sync keeps this pin",
            "also": [
                {
                    "label": "Shorter rewrite",
                    "repo": LSERNAU_WEB,
                    "commit": LSERNAU_COMMIT,
                }
            ],
        },
        "commit_date": COMMUNITY_DATE,
        "commit_subject": COMMUNITY_SUBJECT,
        "badge": BADGE,
        "title": "Riemann Hypothesis, Lean archive",
        "statement": STATEMENT,
        "check_wording": CHECK_WORDING,
        "license_note": LICENSE_NOTE,
        "readme_url": readme_url(),
        "counts": {
            "claims": CLAIMS,
            "lean_checked": CLAIMS,
            "modules": MODULES,
            "archive_lines": ARCHIVE_LINES,
            "readable_code_lines": READABLE_CODE_LINES,
            "compact_code_lines": COMPACT_CODE_LINES,
            "table_rows": TABLE_ROWS,
        },
        "repos": [
            {"repo": COMMUNITY_REPO, "commit": COMMUNITY_COMMIT, "role": "community"},
            {"repo": LSERNAU_REPO, "commit": LSERNAU_COMMIT, "role": "shorter-rewrite"},
        ],
        "receipts": [dict(item) for item in RECEIPTS],
    }
    payload["snapshot_digest"] = snapshot_digest(payload)
    assert_independent(payload, enforce_pin=False)
    return payload


def independent_preview(payload: dict[str, Any]) -> dict[str, Any]:
    counts = payload["counts"]
    claims = int(counts["claims"])
    modules = int(counts["modules"])
    lines = int(counts["archive_lines"])
    fragment = f"{claims} Independent Lean-checked claim, {modules} modules"
    return {
        "fragment": fragment,
        "tiles": [
            {"value": str(claims), "label": "Lean-checked claim"},
            {"value": str(modules), "label": "modules"},
            {"value": str(lines), "label": "archive lines"},
        ],
        "detail": f"{lines} archive lines",
        "bindings": [
            {"value": str(claims), "path": ["independent", "counts", "claims"]},
            {"value": str(modules), "path": ["independent", "counts", "modules"]},
            {"value": str(lines), "path": ["independent", "counts", "archive_lines"]},
        ],
    }


def _visible_text(payload: dict[str, Any]) -> str:
    parts = [
        str(payload.get("badge") or ""),
        str(payload.get("title") or ""),
        str(payload.get("statement") or ""),
        str(payload.get("check_wording") or ""),
        str(payload.get("license_note") or ""),
        str(payload.get("commit_subject") or ""),
    ]
    for item in payload.get("receipts") or []:
        if isinstance(item, dict):
            parts.append(str(item.get("note") or ""))
            parts.append(str(item.get("label") or ""))
            parts.append(str(item.get("url") or ""))
    return "\n".join(parts)


def assert_independent(
    payload: dict[str, Any],
    pins: dict[str, Any] | None = None,
    *,
    enforce_pin: bool = True,
) -> None:
    source = payload.get("source")
    if not isinstance(source, dict) or source.get("id") != INDEPENDENT_SOURCE_ID:
        raise AtlasError("independent source is missing")
    if source.get("name") != INDEPENDENT_NAME or source.get("org") != INDEPENDENT_ORG:
        raise AtlasError("independent name or organization drifted")
    if source.get("repo") != COMMUNITY_WEB or source.get("commit") != COMMUNITY_COMMIT:
        raise AtlasError("independent source commit drifted")
    if source.get("license") != "Apache-2.0":
        raise AtlasError("independent license drifted")
    also = source.get("also")
    if not isinstance(also, list) or len(also) != 1:
        raise AtlasError("independent source is missing the shorter rewrite")
    shorter = also[0]
    if shorter.get("repo") != LSERNAU_WEB or shorter.get("commit") != LSERNAU_COMMIT:
        raise AtlasError("independent shorter-rewrite commit drifted")
    if payload.get("catalogue_shape") != CATALOGUE_SHAPE:
        raise AtlasError("independent catalogue shape drifted")
    if payload.get("badge") != BADGE:
        raise AtlasError("independent badge drifted")
    if payload.get("statement") != STATEMENT or payload.get("check_wording") != CHECK_WORDING:
        raise AtlasError("independent wording drifted")
    if payload.get("license_note") != LICENSE_NOTE:
        raise AtlasError("independent license note drifted")
    if payload.get("title") != "Riemann Hypothesis, Lean archive":
        raise AtlasError("independent title drifted")
    if payload.get("commit_date") != COMMUNITY_DATE or payload.get("commit_subject") != COMMUNITY_SUBJECT:
        raise AtlasError("independent commit metadata drifted")
    if payload.get("readme_url") != readme_url():
        raise AtlasError("independent README link is not the pinned commit")
    counts = payload.get("counts")
    if not isinstance(counts, dict):
        raise AtlasError("independent snapshot has no counts")
    expected_counts = {
        "claims": CLAIMS,
        "lean_checked": CLAIMS,
        "modules": MODULES,
        "archive_lines": ARCHIVE_LINES,
        "readable_code_lines": READABLE_CODE_LINES,
        "compact_code_lines": COMPACT_CODE_LINES,
        "table_rows": TABLE_ROWS,
    }
    if counts != expected_counts:
        raise AtlasError("independent counts drifted")
    if counts["claims"] != counts["table_rows"] or counts["table_rows"] != 1:
        raise AtlasError("independent home row count is not 1")
    repos = payload.get("repos")
    if not isinstance(repos, list) or len(repos) != 2:
        raise AtlasError("independent snapshot does not name both repositories")
    if repos[0].get("repo") != COMMUNITY_REPO or repos[0].get("commit") != COMMUNITY_COMMIT:
        raise AtlasError("independent community repo pin drifted")
    if repos[1].get("repo") != LSERNAU_REPO or repos[1].get("commit") != LSERNAU_COMMIT:
        raise AtlasError("independent shorter-rewrite repo pin drifted")
    receipts = payload.get("receipts")
    if receipts != [dict(item) for item in RECEIPTS]:
        raise AtlasError("independent receipts drifted")
    hits = claim_word_hits(_visible_text(payload))
    if hits:
        raise AtlasError(f"independent wording uses a claim word: {hits[0]}")
    flagged = scan_overclaims(_visible_text(payload), "independent")
    if flagged:
        raise AtlasError(flagged[0])
    if payload.get("snapshot_digest") != snapshot_digest(payload):
        raise AtlasError("independent snapshot digest drifted")
    if not enforce_pin:
        return
    loaded = pins if pins is not None else load_upstream_pins()
    pin = loaded["independent"]
    if source.get("commit") != pin["commit"]:
        raise AtlasError("independent checks did not run for the pin in upstream.json")
    if snapshot_digest(payload) != pin["digest"]:
        raise AtlasError("pinned independent snapshot digest drifted")
    recorded = [(item["repo"], item["commit"]) for item in repos]
    pinned = [(item["repo"], item["commit"]) for item in pin["repos"]]
    if recorded != pinned:
        raise AtlasError("independent repo pins do not match the snapshot")


def pin_entry(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "commit": payload["source"]["commit"],
        "digest": payload["snapshot_digest"],
        "repos": [{"repo": item["repo"], "commit": item["commit"]} for item in payload["repos"]],
    }


def verify_recorded_independent() -> None:
    """Re-read both pinned READMEs and fail if a required marker is gone.

    The commits are immutable. The marker check fails when the pin moves to a
    commit whose README no longer says what this snapshot cites. The cited web
    pages are not in either git tree, so this check does not rebuild them.
    """
    recorded = read_json(INDEPENDENT_JSON)
    assert_independent(recorded)
    with tempfile.TemporaryDirectory(prefix="atlas-independent-") as tmp:
        root = Path(tmp)
        community = root / "community"
        shorter = root / "shorter"
        materialize_upstream(f"{COMMUNITY_WEB}.git", COMMUNITY_COMMIT, community, ["/README.md"])
        materialize_upstream(f"{LSERNAU_WEB}.git", LSERNAU_COMMIT, shorter, ["/README.md"])
        _require_markers(
            (community / "README.md").read_text(encoding="utf-8"),
            COMMUNITY_MARKERS,
            "independent community README",
        )
        _require_markers(
            (shorter / "README.md").read_text(encoding="utf-8"),
            LSERNAU_MARKERS,
            "independent shorter-rewrite README",
        )
    if not re.fullmatch(r"[0-9a-f]{40}", COMMUNITY_COMMIT):
        raise AtlasError("independent community commit is not a sha")
    if not re.fullmatch(r"[0-9a-f]{40}", LSERNAU_COMMIT):
        raise AtlasError("independent shorter-rewrite commit is not a sha")


def main() -> int:
    payload = build_independent()
    write_json(INDEPENDENT_JSON, payload)
    upstream = read_json(UPSTREAM_JSON)
    pins = upstream.get("pins")
    if not isinstance(pins, dict):
        raise AtlasError("upstream.json is missing pins")
    pins["independent"] = pin_entry(payload)
    write_json(UPSTREAM_JSON, upstream)
    print(f"wrote {INDEPENDENT_JSON}")
    print(f"digest {payload['snapshot_digest']}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AtlasError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
