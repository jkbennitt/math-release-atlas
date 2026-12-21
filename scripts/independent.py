#!/usr/bin/env python3
"""Curated independent source: two Lean-checked claims, pinned at four commits.

The first claim is the 20 Nov 2026 Riemann Hypothesis archive. The second is
the Alpöge–Anonymous–Claude statements archive, recorded from Sutherland's
readable edition and from Luke Sernau's abc-lean rewrite.

The line counts and checker results are cited from the pages named in the
receipts. Guard re-reads the four pinned READMEs and requires the markers
below. The daily sync keeps this pin. It does not advance it when a default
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
TABLE_ROWS = 2
CLAIMS = 2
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

AAC_REPO = "AndrewVSutherland/alpoge-anon-claude"
AAC_WEB = f"https://github.com/{AAC_REPO}"
AAC_COMMIT = "d4095ece07abc1a29b3b774a14932f72dc158b13"
AAC_DATE = "2026-12-20"
AAC_SUBJECT = "Update README with naming conventions and updates"
ABC_REPO = "lsernau/abc-lean"
ABC_WEB = f"https://github.com/{ABC_REPO}"
ABC_COMMIT = "6b1a33c1a32933e35fb9584b09ac00f74f4eea16"
ABC_DATE = "2026-12-18"
ABC_SUBJECT = "Initial release"
AAC_STATEMENTS_URL = "https://alpo.ge/statements_only.tar.gz"
AAC_STATEMENTS_SHA = "8320c39d8c43ba74d4ba5d3b2e3bb87a6340764d1c2e5d923d3f99f848636796"
AAC_SUTHERLAND_URL = "https://math.mit.edu/~drew/alpoge-anon-claude/"
ABC_SUTHERLAND_URL = "https://math.mit.edu/~drew/abc-lean/"
ABC_BRIDGES_URL = "https://math.mit.edu/~drew/abc-lean/bridges/"
AAC_UPDATE_URL = "https://x.com/__alpoge__/status/2134034224642773475"
AAC_STATEMENTS = 41
AAC_CHECKS = 448
AAC_KERNELS = 5
AAC_REPLAYS = 50
AAC_MODULES = 100_327
AAC_LINES = 14_579_190
AAC_THEOREMS = 59
AAC_PROOF_FILES = 56
AAC_PROJECTS = 15
ABC_THEOREMS = 287
ABC_MODULES = 2_513
ABC_LINES = 558_981
ABC_BRIDGED_PUBLISHED = 36
ABC_PARTIAL_PUBLISHED = 5
AAC_TITLE = "Alpöge–Anonymous–Claude, Lean archive"
AAC_LICENSE_NOTE = "The pinned repositories use Apache-2.0."
AAC_STATEMENT = (
    "Levent Alpöge announced 41 Lean statements on 7 Dec 2026. "
    "Andrew Sutherland at MIT records a readable edition of the later Lean files. "
    "That page records 448 checks passing across comparison checkers, five kernels, and lake comparator, "
    "and whole-closure replays by Lean's kernel and lean4lean. "
    "Luke Sernau posted a shorter rewrite. "
    "Sutherland's abc-lean page records 287 theorems using the three standard axioms. "
    "The bridges page records that 36 of the 41 published statements are implied by those theorems, "
    "and that 5 published statements are only partly covered. "
    "The abc-lean README says agreement with the textbook definitions is not established in Lean. "
    "Written arguments have not been released. "
    "Full human read-through, peer review, and mathematical acceptance have not occurred. "
    "This atlas did not run Lean."
)
AAC_MARKERS = (
    "41 published statements",
    "7 December 2026",
    "lsernau/abc-lean",
    "Apache License 2.0",
    "all checks pass",
    "readable edition",
)
ABC_MARKERS = (
    "agreement with the textbook definitions is not proved",
    "no person has read the proof in full",
    "propext",
    "Classical.choice",
    "Quot.sound",
    "Apache License 2.0",
    "Alpöge",
)
AAC_RECEIPTS: tuple[dict[str, str], ...] = (
    {
        "note": (
            "Levent Alpöge announced 41 Lean statements on 7 Dec 2026. "
            "The archive is statements_only.tar.gz. "
            "Each file in that archive ends with a sorry placeholder."
        ),
        "label": "alpo.ge/statements_only.tar.gz",
        "url": AAC_STATEMENTS_URL,
    },
    {
        "note": (
            "Andrew Sutherland at MIT records Lean checks of those 41 statements in the readable edition. "
            "That page records 100,327 modules and 14,579,190 lines. "
            "The 41 statements are recorded there by 59 theorems in 56 files across 15 projects. "
            "All 448 comparison checks pass. "
            "Five kernels and lake comparator accept the exports on that page. "
            "Whole-closure replays by Lean's kernel and lean4lean also pass, 50 of them. "
            "That page says whether the statements say what is intended is a separate question."
        ),
        "label": "math.mit.edu/~drew/alpoge-anon-claude/",
        "url": AAC_SUTHERLAND_URL,
    },
    {
        "note": (
            "The readable-edition README names the 41 published statements and the 7 December 2026 announcement. "
            "The README says lsernau/abc-lean supersedes this edition as a place to read the files. "
            "The pinned repository uses Apache-2.0."
        ),
        "label": "AndrewVSutherland/alpoge-anon-claude",
        "url": f"{AAC_WEB}/blob/{AAC_COMMIT}/README.md",
    },
    {
        "note": (
            "Luke Sernau posted a shorter rewrite. "
            "The rewrite README says the objects in src/Definitions are defined by hand, "
            "and that agreement with the textbook definitions is not established in Lean. "
            "The rewrite README says no person has read the rewrite in full. "
            "The pinned repository uses Apache-2.0."
        ),
        "label": "lsernau/abc-lean",
        "url": f"{ABC_WEB}/blob/{ABC_COMMIT}/README.md",
    },
    {
        "note": (
            "Sutherland's abc-lean page records 287 theorems using only propext, Quot.sound, and Classical.choice. "
            "That page records 2,513 modules and 558,981 lines. "
            "The page names commit 6b1a33c1a329. "
            "That page says whether the statements match the literature, and whether the definitions agree with the textbook ones, is a separate question."
        ),
        "label": "math.mit.edu/~drew/abc-lean/",
        "url": ABC_SUTHERLAND_URL,
    },
    {
        "note": (
            "The bridges page records that 36 of the 41 published statements are implied by abc-lean's theorems. "
            "That page records that 5 published statements are only partly covered. "
            "Those five names are BogomolovMiyaokaYau, BombieriLangHeights, EffectiveFaltingsCosets, LangSilvermanConjecture, and SharpMordellConjecture."
        ),
        "label": "math.mit.edu/~drew/abc-lean/bridges/",
        "url": ABC_BRIDGES_URL,
    },
    {
        "note": (
            "Levent Alpöge posted an update on 18 Dec 2026. "
            "That post says the written arguments were not released while cryptographic implications were investigated. "
            "Written arguments have not been released."
        ),
        "label": "Alpöge, 18 Dec 2026",
        "url": AAC_UPDATE_URL,
    },
)


def snapshot_body(payload: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if key not in {"generated_at", "snapshot_digest"}}


def snapshot_digest(payload: dict[str, Any]) -> str:
    encoded = json.dumps(snapshot_body(payload), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def readme_url() -> str:
    return f"{COMMUNITY_WEB}/blob/{COMMUNITY_COMMIT}/README.md"


def aac_readme_url() -> str:
    return f"{AAC_WEB}/blob/{AAC_COMMIT}/README.md"


def _require_markers(text: str, markers: tuple[str, ...], label: str) -> None:
    missing = [marker for marker in markers if marker not in text]
    if missing:
        raise AtlasError(f"{label} is missing {missing[0]}")


def aac_entry() -> dict[str, Any]:
    return {
        "id": "aac",
        "badge": BADGE,
        "title": AAC_TITLE,
        "statement": AAC_STATEMENT,
        "check_wording": CHECK_WORDING,
        "license_note": AAC_LICENSE_NOTE,
        "commit_date": AAC_DATE,
        "commit_subject": AAC_SUBJECT,
        "readme_url": aac_readme_url(),
        "source": {
            "repo": AAC_WEB,
            "commit": AAC_COMMIT,
            "license": "Apache-2.0",
            "also": [
                {
                    "label": "Shorter rewrite",
                    "repo": ABC_WEB,
                    "commit": ABC_COMMIT,
                }
            ],
        },
        "counts": {
            "statements": AAC_STATEMENTS,
            "checks": AAC_CHECKS,
            "kernels": AAC_KERNELS,
            "replays": AAC_REPLAYS,
            "modules": AAC_MODULES,
            "lines": AAC_LINES,
            "theorems": AAC_THEOREMS,
            "proof_files": AAC_PROOF_FILES,
            "projects": AAC_PROJECTS,
            "abc_theorems": ABC_THEOREMS,
            "abc_modules": ABC_MODULES,
            "abc_lines": ABC_LINES,
            "bridged_published": ABC_BRIDGED_PUBLISHED,
            "partial_published": ABC_PARTIAL_PUBLISHED,
        },
        "repos": [
            {"repo": AAC_REPO, "commit": AAC_COMMIT, "role": "readable-edition"},
            {"repo": ABC_REPO, "commit": ABC_COMMIT, "role": "shorter-rewrite"},
        ],
        "receipts": [dict(item) for item in AAC_RECEIPTS],
    }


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
            "sync": "pinned commits; Guard re-reads four READMEs; daily sync keeps this pin",
            "also": [
                {
                    "label": "Shorter rewrite",
                    "repo": LSERNAU_WEB,
                    "commit": LSERNAU_COMMIT,
                },
                {
                    "label": "Alpöge–Anonymous–Claude readable edition",
                    "repo": AAC_WEB,
                    "commit": AAC_COMMIT,
                },
                {
                    "label": "abc-lean rewrite",
                    "repo": ABC_WEB,
                    "commit": ABC_COMMIT,
                },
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
            {"repo": AAC_REPO, "commit": AAC_COMMIT, "role": "aac-readable-edition"},
            {"repo": ABC_REPO, "commit": ABC_COMMIT, "role": "abc-lean-rewrite"},
        ],
        "receipts": [dict(item) for item in RECEIPTS],
        "aac": aac_entry(),
    }
    payload["snapshot_digest"] = snapshot_digest(payload)
    assert_independent(payload, enforce_pin=False)
    return payload


def independent_preview(payload: dict[str, Any]) -> dict[str, Any]:
    counts = payload["counts"]
    claims = int(counts["claims"])
    modules = int(counts["modules"])
    lines = int(counts["archive_lines"])
    fragment = f"{claims} Independent Lean-checked claims, {modules} modules"
    return {
        "fragment": fragment,
        "tiles": [
            {"value": str(claims), "label": "Lean-checked claims"},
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
    aac = payload.get("aac")
    if isinstance(aac, dict):
        parts.extend(
            [
                str(aac.get("badge") or ""),
                str(aac.get("title") or ""),
                str(aac.get("statement") or ""),
                str(aac.get("check_wording") or ""),
                str(aac.get("license_note") or ""),
                str(aac.get("commit_subject") or ""),
            ]
        )
        for item in aac.get("receipts") or []:
            if isinstance(item, dict):
                parts.append(str(item.get("note") or ""))
                parts.append(str(item.get("label") or ""))
                parts.append(str(item.get("url") or ""))
    return "\n".join(parts)


def _assert_aac(payload: dict[str, Any]) -> None:
    aac = payload.get("aac")
    if not isinstance(aac, dict):
        raise AtlasError("independent snapshot is missing the Alpöge–Anonymous–Claude entry")
    if aac.get("id") != "aac":
        raise AtlasError("independent AAC id drifted")
    if aac.get("badge") != BADGE:
        raise AtlasError("independent AAC badge drifted")
    if aac.get("title") != AAC_TITLE:
        raise AtlasError("independent AAC title drifted")
    if aac.get("statement") != AAC_STATEMENT or aac.get("check_wording") != CHECK_WORDING:
        raise AtlasError("independent AAC wording drifted")
    if aac.get("license_note") != AAC_LICENSE_NOTE:
        raise AtlasError("independent AAC license note drifted")
    if aac.get("commit_date") != AAC_DATE or aac.get("commit_subject") != AAC_SUBJECT:
        raise AtlasError("independent AAC commit metadata drifted")
    if aac.get("readme_url") != aac_readme_url():
        raise AtlasError("independent AAC README link is not the pinned commit")
    source = aac.get("source")
    if not isinstance(source, dict) or source.get("repo") != AAC_WEB or source.get("commit") != AAC_COMMIT:
        raise AtlasError("independent AAC source commit drifted")
    also = source.get("also")
    if not isinstance(also, list) or len(also) != 1:
        raise AtlasError("independent AAC source is missing the abc-lean rewrite")
    shorter = also[0]
    if shorter.get("repo") != ABC_WEB or shorter.get("commit") != ABC_COMMIT:
        raise AtlasError("independent abc-lean commit drifted")
    counts = aac.get("counts")
    expected_counts = {
        "statements": AAC_STATEMENTS,
        "checks": AAC_CHECKS,
        "kernels": AAC_KERNELS,
        "replays": AAC_REPLAYS,
        "modules": AAC_MODULES,
        "lines": AAC_LINES,
        "theorems": AAC_THEOREMS,
        "proof_files": AAC_PROOF_FILES,
        "projects": AAC_PROJECTS,
        "abc_theorems": ABC_THEOREMS,
        "abc_modules": ABC_MODULES,
        "abc_lines": ABC_LINES,
        "bridged_published": ABC_BRIDGED_PUBLISHED,
        "partial_published": ABC_PARTIAL_PUBLISHED,
    }
    if counts != expected_counts:
        raise AtlasError("independent AAC counts drifted")
    repos = aac.get("repos")
    if not isinstance(repos, list) or len(repos) != 2:
        raise AtlasError("independent AAC snapshot does not name both repositories")
    if repos[0].get("repo") != AAC_REPO or repos[0].get("commit") != AAC_COMMIT:
        raise AtlasError("independent AAC readable-edition pin drifted")
    if repos[1].get("repo") != ABC_REPO or repos[1].get("commit") != ABC_COMMIT:
        raise AtlasError("independent abc-lean pin drifted")
    if aac.get("receipts") != [dict(item) for item in AAC_RECEIPTS]:
        raise AtlasError("independent AAC receipts drifted")
    statement = str(aac.get("statement") or "")
    for phrase in (
        "Written arguments have not been released.",
        "Full human read-through, peer review, and mathematical acceptance have not occurred.",
        "agreement with the textbook definitions is not established in Lean.",
        "This atlas did not run Lean.",
    ):
        if phrase not in statement:
            raise AtlasError(f"independent AAC statement dropped {phrase!r}")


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
    if not isinstance(also, list) or len(also) != 3:
        raise AtlasError("independent source is missing a pinned rewrite")
    shorter = also[0]
    if shorter.get("repo") != LSERNAU_WEB or shorter.get("commit") != LSERNAU_COMMIT:
        raise AtlasError("independent shorter-rewrite commit drifted")
    if also[1].get("repo") != AAC_WEB or also[1].get("commit") != AAC_COMMIT:
        raise AtlasError("independent AAC readable-edition commit drifted")
    if also[2].get("repo") != ABC_WEB or also[2].get("commit") != ABC_COMMIT:
        raise AtlasError("independent abc-lean commit drifted")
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
    if counts["claims"] != counts["table_rows"] or counts["table_rows"] != TABLE_ROWS:
        raise AtlasError("independent home row count is not 2")
    repos = payload.get("repos")
    if not isinstance(repos, list) or len(repos) != 4:
        raise AtlasError("independent snapshot does not name four repositories")
    expected_repos = (
        (COMMUNITY_REPO, COMMUNITY_COMMIT),
        (LSERNAU_REPO, LSERNAU_COMMIT),
        (AAC_REPO, AAC_COMMIT),
        (ABC_REPO, ABC_COMMIT),
    )
    for item, (repo, commit) in zip(repos, expected_repos):
        if item.get("repo") != repo or item.get("commit") != commit:
            raise AtlasError(f"independent repo pin drifted: {repo}")
    receipts = payload.get("receipts")
    if receipts != [dict(item) for item in RECEIPTS]:
        raise AtlasError("independent receipts drifted")
    if "not yet read through" in STATEMENT:
        raise AtlasError("independent RH statement absorbed the short caveat")
    if "no mathematician has read it through" not in STATEMENT:
        raise AtlasError("independent RH statement dropped the read-through caveat")
    _assert_aac(payload)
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
    """Re-read the four pinned READMEs and fail if a required marker is gone.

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
        aac = root / "aac"
        abc = root / "abc"
        materialize_upstream(f"{COMMUNITY_WEB}.git", COMMUNITY_COMMIT, community, ["/README.md"])
        materialize_upstream(f"{LSERNAU_WEB}.git", LSERNAU_COMMIT, shorter, ["/README.md"])
        materialize_upstream(f"{AAC_WEB}.git", AAC_COMMIT, aac, ["/README.md"])
        materialize_upstream(f"{ABC_WEB}.git", ABC_COMMIT, abc, ["/README.md"])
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
        _require_markers(
            (aac / "README.md").read_text(encoding="utf-8"),
            AAC_MARKERS,
            "independent AAC README",
        )
        _require_markers(
            (abc / "README.md").read_text(encoding="utf-8"),
            ABC_MARKERS,
            "independent abc-lean README",
        )
    for label, commit in (
        ("independent community commit", COMMUNITY_COMMIT),
        ("independent shorter-rewrite commit", LSERNAU_COMMIT),
        ("independent AAC commit", AAC_COMMIT),
        ("independent abc-lean commit", ABC_COMMIT),
    ):
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise AtlasError(f"{label} is not a sha")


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
