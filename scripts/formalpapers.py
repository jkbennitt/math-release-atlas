#!/usr/bin/env python3
"""Build the Formal Papers snapshot from the pinned hub and period trees.

The hub holds PaperLib. Each period repository holds one directory per paper.
Paper counts and Lean-file counts come from ``git ls-tree`` at the commits
recorded in ``data/upstream.json``. A period commit that is not an ancestor of
that repository's default-branch HEAD fails the fetch.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from atlaslib import (
    ROOT,
    UPSTREAM_JSON,
    AtlasError,
    claim_word_hits,
    git,
    load_upstream_pins,
    materialize_upstream,
    read_json,
    run_git,
    write_json,
)

FORMALPAPERS_JSON = ROOT / "data" / "formalpapers.json"
FORMALPAPERS_URL = "https://github.com/google-deepmind/formal-papers.git"
FORMALPAPERS_WEB = "https://github.com/google-deepmind/formal-papers"
FORMALPAPERS_SOURCE_ID = "formal-papers"
FORMALPAPERS_ORG = "Google DeepMind"
CATALOGUE_SHAPE = "formalization-library"
PERIOD_REPO_RE = re.compile(r"https://github.com/google-deepmind/(formal-papers-[0-9a-z]+)")
PERIOD_NAME_RE = re.compile(r"formal-papers-[0-9a-z]+")
HUB_SPARSE_PATHS = [
    "/README.md",
    "/LICENSE",
    "/formalization.yaml",
    "/lean-toolchain",
    "/PaperLib.lean",
]
PERIOD_SPARSE_PATHS = ["/README.md", "/LICENSE"]
PRODUCT_NOTE = "The repository says this is not an officially supported Google product."
STATEMENT = (
    "AI formalizations of already-published papers, built on PaperLib. "
    "The hub repository holds PaperLib. Each period repository holds one directory per paper."
)
MEGATHEOREM_NOTE = (
    "Some results depend on tagged megatheorem axioms. "
    "A megatheorem is an assumption in PaperLib. "
    "Dependents can carry a megatheorem_corollary tag. "
    "This atlas did not run Lean."
)
CHECK_WORDING = (
    "Formalizations of already-published papers. "
    "This atlas did not run Lean. "
    + MEGATHEOREM_NOTE
)
BADGE = "Formalization"


def snapshot_body(payload: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if key not in {"generated_at", "snapshot_digest"}}


def snapshot_digest(payload: dict[str, Any]) -> str:
    encoded = json.dumps(snapshot_body(payload), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def _require_markers(text: str, markers: tuple[str, ...], label: str) -> None:
    missing = [marker for marker in markers if marker not in text]
    if missing:
        raise AtlasError(f"{label} is missing {missing[0]}")


def period_repo_names(readme: str) -> list[str]:
    """Repository names in the README's period list, in that list's order."""
    start = readme.find("All period repositories")
    if start < 0:
        raise AtlasError("Formal Papers README no longer lists the period repositories")
    end = readme.find("</details>", start)
    if end < 0:
        raise AtlasError("Formal Papers period list has no closing details tag")
    names = PERIOD_REPO_RE.findall(readme[start:end])
    if not names or len(names) != len(set(names)):
        raise AtlasError(f"Formal Papers period list is {names}")
    for name in names:
        if PERIOD_NAME_RE.fullmatch(name) is None:
            raise AtlasError(f"Formal Papers period repo is not a period repository name: {name}")
    return names


def remote_head(repo_name: str) -> str:
    url = f"https://github.com/google-deepmind/{repo_name}.git"
    line = run_git(["git", "ls-remote", url, "HEAD"], None, "could not read upstream HEAD").stdout
    parts = line.split()
    if not parts or not re.fullmatch(r"[0-9a-f]{40}", parts[0]):
        raise AtlasError(f"could not read upstream HEAD for {repo_name}")
    return parts[0]


def _count_period(paths: list[str]) -> dict[str, int]:
    paper_dirs = {path[: -len("lakefile.toml")] for path in paths if path.endswith("/lakefile.toml")}
    lean_files = 0
    with_lean: set[str] = set()
    for path in paths:
        if not path.endswith(".lean"):
            continue
        lean_files += 1
        prefix = ""
        for part in path.split("/")[:-1]:
            prefix = f"{prefix}{part}/"
            if prefix in paper_dirs:
                with_lean.add(prefix)
                break
    return {
        "papers": len(paper_dirs),
        "papers_with_lean": len(with_lean),
        "lean_files": lean_files,
    }


def _count_hub(paths: list[str]) -> dict[str, int]:
    paperlib = sum(1 for path in paths if path.startswith("PaperLib/") and path.endswith(".lean"))
    root = 1 if "PaperLib.lean" in paths else 0
    scripts = sum(1 for path in paths if path.startswith("scripts/") and path.endswith(".lean"))
    unexpected = [
        path
        for path in paths
        if path.endswith(".lean")
        and path != "PaperLib.lean"
        and not path.startswith("PaperLib/")
        and not path.startswith("scripts/")
    ]
    if unexpected:
        raise AtlasError(f"Formal Papers hub has unexpected Lean files: {unexpected[:5]}")
    if paperlib <= 0 or root != 1:
        raise AtlasError("Formal Papers hub is missing PaperLib")
    return {
        "paperlib_lean_files": paperlib,
        "paperlib_root_lean": root,
        "script_lean_files": scripts,
        "hub_lean_files": paperlib + root + scripts,
    }


def _fetch_period(name: str, commit: str) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise AtlasError(f"{name} commit must be a full sha")
    with tempfile.TemporaryDirectory(prefix=f"atlas-{name}-") as tmp:
        repo = Path(tmp) / "period"
        url = f"https://github.com/google-deepmind/{name}.git"
        materialize_upstream(url, commit, repo, PERIOD_SPARSE_PATHS)
        counted = _count_period(git(repo, "ls-tree", "-r", "--name-only", "HEAD").splitlines())
    if counted["papers"] <= 0 and counted["lean_files"] > 0:
        raise AtlasError(f"{name} has Lean files and no paper directories")
    return {"repo": name, "commit": commit, **counted}


def _commit_meta(repo: Path) -> tuple[str, str]:
    lines = git(repo, "log", "-1", "--format=%cI%n%s").splitlines()
    date = lines[0][:10] if lines and lines[0] else ""
    subject = lines[1] if len(lines) > 1 else ""
    return date, subject


def formalpapers_preview(payload: dict[str, Any]) -> dict[str, Any]:
    """Card facts for this source. Every number is taken from the snapshot counts."""
    counts = payload["counts"]
    papers = int(counts["papers"])
    periods = int(counts["period_repositories"])
    lean = int(counts["lean_files"])
    paperlib = int(counts["paperlib_lean_files"])
    paper_noun = "formalization" if papers == 1 else "formalizations"
    period_noun = "period repository" if periods == 1 else "period repositories"
    fragment = (
        f"{papers} {paper_noun} of already-published papers from Formal Papers "
        f"({periods} {period_noun}, {lean} Lean files). "
        f"{MEGATHEOREM_NOTE}"
    )
    return {
        "fragment": fragment,
        "tiles": [
            {"value": str(papers), "label": paper_noun},
            {"value": str(periods), "label": period_noun},
            {"value": str(lean), "label": "Lean files"},
            {"value": str(paperlib), "label": "PaperLib Lean files"},
        ],
        "detail": f"{MEGATHEOREM_NOTE} {PRODUCT_NOTE}",
        "bindings": [
            {"value": str(papers), "path": ["formalpapers", "counts", "papers"]},
            {"value": str(periods), "path": ["formalpapers", "counts", "period_repositories"]},
            {"value": str(lean), "path": ["formalpapers", "counts", "lean_files"]},
            {"value": str(paperlib), "path": ["formalpapers", "counts", "paperlib_lean_files"]},
        ],
    }


def assemble(
    hub_paths: list[str],
    files: dict[str, str],
    commit: str,
    commit_date: str,
    commit_subject: str,
    periods: list[dict[str, Any]],
) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise AtlasError("Formal Papers commit must be a full sha")
    readme = files["README.md"]
    names = period_repo_names(readme)
    if [item["repo"] for item in periods] != names:
        raise AtlasError("Formal Papers period commits are not the README list")
    _require_markers(
        readme,
        (
            "PaperLib",
            "megatheorem",
            "AI-generated formalizations",
            "not an officially supported Google product",
            "Apache License, Version 2.0",
            "All period repositories",
        ),
        "Formal Papers README",
    )
    if "Apache License" not in files["LICENSE"]:
        raise AtlasError("Formal Papers LICENSE is not the Apache License")
    hub = _count_hub(hub_paths)
    papers = sum(int(item["papers"]) for item in periods)
    papers_with_lean = sum(int(item["papers_with_lean"]) for item in periods)
    period_lean = sum(int(item["lean_files"]) for item in periods)
    if papers <= 0 or period_lean <= 0:
        raise AtlasError("Formal Papers period trees have no papers")
    payload: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "catalogue_shape": CATALOGUE_SHAPE,
        "source": {
            "id": FORMALPAPERS_SOURCE_ID,
            "name": "Formal Papers",
            "org": FORMALPAPERS_ORG,
            "repo": FORMALPAPERS_WEB,
            "commit": commit,
            "paper": None,
            "license": "Apache-2.0",
            "sync": "manual pin; daily sync opens a pull request when the hub or a period repository moves",
        },
        "commit_date": commit_date,
        "commit_subject": commit_subject,
        "statement": STATEMENT,
        "megatheorem_note": MEGATHEOREM_NOTE,
        "product_note": PRODUCT_NOTE,
        "check_wording": CHECK_WORDING,
        "badge": BADGE,
        "readme_url": f"{FORMALPAPERS_WEB}/blob/{commit}/README.md",
        "counts": {
            "papers": papers,
            "papers_with_lean": papers_with_lean,
            "period_repositories": len(periods),
            "period_lean_files": period_lean,
            "paperlib_lean_files": hub["paperlib_lean_files"],
            "paperlib_root_lean": hub["paperlib_root_lean"],
            "script_lean_files": hub["script_lean_files"],
            "hub_lean_files": hub["hub_lean_files"],
            "lean_files": hub["hub_lean_files"] + period_lean,
            "table_rows": 1,
        },
        "periods": periods,
    }
    payload["snapshot_digest"] = snapshot_digest(payload)
    assert_formalpapers(payload, enforce_pin=False)
    return payload


def assert_formalpapers(
    payload: dict[str, Any],
    pins: dict[str, Any] | None = None,
    *,
    enforce_pin: bool = True,
) -> None:
    source = payload.get("source")
    if not isinstance(source, dict) or source.get("id") != FORMALPAPERS_SOURCE_ID:
        raise AtlasError("formal-papers source is missing")
    if source.get("org") != FORMALPAPERS_ORG or source.get("name") != "Formal Papers":
        raise AtlasError("formal-papers name or organization drifted")
    if payload.get("catalogue_shape") != CATALOGUE_SHAPE:
        raise AtlasError("formal-papers catalogue shape drifted")
    if payload.get("statement") != STATEMENT or payload.get("megatheorem_note") != MEGATHEOREM_NOTE:
        raise AtlasError("formal-papers wording drifted")
    if payload.get("product_note") != PRODUCT_NOTE or payload.get("check_wording") != CHECK_WORDING:
        raise AtlasError("formal-papers wording drifted")
    if payload.get("badge") != BADGE:
        raise AtlasError("formal-papers badge drifted")
    counts = payload.get("counts")
    periods = payload.get("periods")
    if not isinstance(counts, dict) or not isinstance(periods, list) or not periods:
        raise AtlasError("formal-papers snapshot has no period repositories")
    papers = sum(int(item["papers"]) for item in periods)
    papers_with_lean = sum(int(item["papers_with_lean"]) for item in periods)
    period_lean = sum(int(item["lean_files"]) for item in periods)
    if counts.get("papers") != papers or counts.get("papers_with_lean") != papers_with_lean:
        raise AtlasError("formal-papers paper count does not match the period rows")
    if counts.get("period_lean_files") != period_lean or counts.get("period_repositories") != len(periods):
        raise AtlasError("formal-papers period count does not match the period rows")
    hub_lean = (
        int(counts["paperlib_lean_files"])
        + int(counts["paperlib_root_lean"])
        + int(counts["script_lean_files"])
    )
    if counts.get("hub_lean_files") != hub_lean:
        raise AtlasError("formal-papers hub Lean count does not add up")
    if counts.get("lean_files") != hub_lean + period_lean:
        raise AtlasError("formal-papers Lean total does not add up")
    if int(counts["paperlib_lean_files"]) <= 0 or int(counts["papers"]) <= 0:
        raise AtlasError("formal-papers snapshot is missing PaperLib or papers")
    if counts.get("table_rows") != 1:
        raise AtlasError("formal-papers home row count is not 1")
    seen: set[str] = set()
    for item in periods:
        repo = item.get("repo")
        commit = item.get("commit")
        if not isinstance(repo, str) or PERIOD_NAME_RE.fullmatch(repo) is None:
            raise AtlasError(f"formal-papers period repo is not a period repository name: {repo!r}")
        if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise AtlasError(f"formal-papers {repo} commit is not a sha")
        if repo in seen:
            raise AtlasError(f"formal-papers period list repeats {repo}")
        seen.add(repo)
        for key in ("papers", "papers_with_lean", "lean_files"):
            value = item.get(key)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise AtlasError(f"formal-papers {repo} {key} is {value}")
        if item["papers_with_lean"] > item["papers"]:
            raise AtlasError(f"formal-papers {repo} reports more papers with Lean files than papers")
    hits = claim_word_hits(
        "\n".join(
            [
                str(payload.get("statement") or ""),
                str(payload.get("megatheorem_note") or ""),
                str(payload.get("check_wording") or ""),
                str(payload.get("product_note") or ""),
            ]
        )
    )
    if hits:
        raise AtlasError(f"formal-papers wording uses a claim word: {hits[0]}")
    if payload.get("snapshot_digest") != snapshot_digest(payload):
        raise AtlasError("Formal Papers snapshot digest drifted")
    if not enforce_pin:
        return
    loaded = pins if pins is not None else load_upstream_pins()
    pin = loaded["formal-papers"]
    if source.get("commit") != pin["commit"]:
        raise AtlasError("formal-papers checks did not run for the pin in upstream.json")
    pin_periods = pin.get("periods")
    recorded = [{"repo": item["repo"], "commit": item["commit"]} for item in periods]
    if pin_periods != recorded:
        raise AtlasError("formal-papers period pins do not match the snapshot")
    digest = snapshot_digest(payload)
    if digest != pin["digest"]:
        raise AtlasError(f"pinned Formal Papers snapshot digest drifted: {digest}")


def build_formalpapers(repo: Path, period_commits: dict[str, str] | None = None) -> dict[str, Any]:
    commit = git(repo, "rev-parse", "HEAD").strip()
    commit_date, commit_subject = _commit_meta(repo)
    readme = (repo / "README.md").read_text(encoding="utf-8")
    names = period_repo_names(readme)
    if period_commits is None:
        chosen = {name: remote_head(name) for name in names}
    else:
        if set(period_commits) != set(names):
            raise AtlasError("formal-papers period commits do not match the README list")
        chosen = {name: period_commits[name] for name in names}
    with ThreadPoolExecutor(max_workers=6) as pool:
        fetched = list(pool.map(lambda name: _fetch_period(name, chosen[name]), names))
    by_name = {item["repo"]: item for item in fetched}
    periods = [by_name[name] for name in names]
    files = {
        "README.md": readme,
        "LICENSE": (repo / "LICENSE").read_text(encoding="utf-8"),
    }
    hub_paths = git(repo, "ls-tree", "-r", "--name-only", "HEAD").splitlines()
    return assemble(hub_paths, files, commit, commit_date, commit_subject, periods)


def fetch_formalpapers(commit: str, period_commits: dict[str, str] | None = None) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="atlas-formalpapers-") as tmp:
        repo = Path(tmp) / "formal-papers"
        materialize_upstream(FORMALPAPERS_URL, commit, repo, HUB_SPARSE_PATHS)
        return build_formalpapers(repo, period_commits)


def verify_recorded_formalpapers() -> None:
    """Rebuild data/formalpapers.json from the commits it names and fail on any difference."""
    recorded = read_json(FORMALPAPERS_JSON)
    commit = str(recorded.get("source", {}).get("commit", ""))
    periods = recorded.get("periods")
    if not re.fullmatch(r"[0-9a-f]{40}", commit) or not isinstance(periods, list):
        raise AtlasError("formalpapers.json has no commit sha")
    chosen = {str(item["repo"]): str(item["commit"]) for item in periods}
    rebuilt = fetch_formalpapers(commit, chosen)
    if snapshot_body(recorded) != snapshot_body(rebuilt):
        raise AtlasError(f"formalpapers.json differs from commit {commit}")


def pin_entry(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "commit": payload["source"]["commit"],
        "digest": payload["snapshot_digest"],
        "periods": [{"repo": item["repo"], "commit": item["commit"]} for item in payload["periods"]],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sha", required=True, help="formal-papers hub commit.")
    args = parser.parse_args()
    payload = fetch_formalpapers(args.sha)
    write_json(FORMALPAPERS_JSON, payload)
    upstream = read_json(UPSTREAM_JSON)
    pins = upstream.get("pins")
    if not isinstance(pins, dict):
        raise AtlasError("upstream.json is missing pins")
    pins["formal-papers"] = pin_entry(payload)
    write_json(UPSTREAM_JSON, upstream)
    counts = payload["counts"]
    print(f"wrote {FORMALPAPERS_JSON}")
    print(f"digest {payload['snapshot_digest']}")
    print(
        "counts "
        f"papers={counts['papers']} "
        f"with_lean={counts['papers_with_lean']} "
        f"periods={counts['period_repositories']} "
        f"period_lean={counts['period_lean_files']} "
        f"paperlib={counts['paperlib_lean_files']} "
        f"lean={counts['lean_files']}"
    )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AtlasError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
