#!/usr/bin/env python3
"""Refresh the catalogue from each upstream and merge curated notes.

The OpenAI catalogue, the AlphaProof Nexus tree, and the Anthropic releases
are checked on every run. OpenAI lens and related links are stamped from
the single pinned commit. An overview.tex line is recomputed from the
family's resultentry. The openai-math pin records that file's line count.
A missing or duplicated entry, a line past the end
of the file that cannot be recomputed, or a renamed or missing path stops
the run. Exit 0 when every recorded commit is unchanged.
Exit 2 when data was rewritten and the OpenAI README counts match. Exit 3
when data was rewritten but those counts do not match. Exit 1 on a parse or
fetch error. One run writes one catalogue change; it does not open more than
the workflow's single pull request.
"""

from __future__ import annotations

import argparse
import copy
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from alphaproof import (
    ALPHAPROOF_JSON,
    ALPHAPROOF_SPARSE_PATHS,
    ALPHAPROOF_URL,
    SOURCES_JSON,
    build_alphaproof,
    catalogue_extras,
    count_golden_disagreements as alphaproof_golden_disagreements,
    snapshot_digest as alphaproof_snapshot_digest,
)
from anthropic import (
    ANTHROPIC_JSON,
    FLASHPROVE_SPARSE_PATHS,
    FLASHPROVE_URL,
    FLT_SPARSE_PATHS,
    FLT_URL,
    FORMAL_MATH_SPARSE_PATHS,
    FORMAL_MATH_URL,
    build_anthropic,
    count_golden_disagreements as anthropic_golden_disagreements,
    snapshot_digest as anthropic_snapshot_digest,
)
from alphaevolve import (
    ALPHAEVOLVE_JSON,
    ALPHAEVOLVE_SPARSE_PATHS,
    ALPHAEVOLVE_URL,
    build_alphaevolve,
    snapshot_digest as alphaevolve_snapshot_digest,
)
from formalpapers import (
    FORMALPAPERS_JSON,
    FORMALPAPERS_URL,
    HUB_SPARSE_PATHS as FORMALPAPERS_SPARSE_PATHS,
    build_formalpapers,
    pin_entry as formalpapers_pin,
    remote_head,
    snapshot_digest as formalpapers_snapshot_digest,
)
from independent import INDEPENDENT_JSON, pin_entry as independent_pin
from atlaslib import (
    CAUTIONS_JSON,
    CURATED_DIR,
    FAMILIES_JSON,
    UPSTREAM_JSON,
    UPSTREAM_URL,
    AtlasError,
    assert_curated_lens_paths,
    build_upstream,
    diff_summary,
    load_cautions,
    load_curated,
    materialize_upstream,
    merge_data,
    overview_line_count_in_repo,
    read_json,
    require_overview_line_count,
    require_upstream_ancestor,
    run_git,
    snapshot_digest,
    write_json,
)

ROOT = Path(__file__).resolve().parents[1]
SUMMARY_PATH = ROOT / ".sync-pr-body.md"


def set_output(name: str, value: str) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        if "\n" in value:
            handle.write(f"{name}<<ATLAS_EOF\n{value}\nATLAS_EOF\n")
        else:
            handle.write(f"{name}={value}\n")


def resolve_remote_sha(url: str, requested: str | None) -> str:
    line = run_git(["git", "ls-remote", url, "HEAD"], None, "could not read upstream HEAD").stdout
    parts = line.split()
    if not parts or not re.fullmatch(r"[0-9a-f]{40}", parts[0]):
        raise AtlasError(f"could not read upstream HEAD from {line!r}")
    head = parts[0]
    if requested is None:
        return head
    if re.fullmatch(r"[0-9a-f]{4,40}", requested) and head.startswith(requested):
        return head
    if re.fullmatch(r"[0-9a-f]{40}", requested):
        require_upstream_ancestor(url, requested)
        return requested
    raise AtlasError(f"{requested} is not upstream HEAD and is not a full commit sha")


def current_commit() -> str | None:
    if not UPSTREAM_JSON.is_file():
        return None
    commit = read_json(UPSTREAM_JSON).get("upstream", {}).get("commit")
    return commit if isinstance(commit, str) else None


def current_alphaproof_commit() -> str | None:
    if not ALPHAPROOF_JSON.is_file():
        return None
    commit = read_json(ALPHAPROOF_JSON).get("source", {}).get("commit")
    return commit if isinstance(commit, str) else None


def current_flashprove_commit() -> str:
    if not ANTHROPIC_JSON.is_file():
        return ""
    also = read_json(ANTHROPIC_JSON).get("source", {}).get("also") or []
    if len(also) > 1 and isinstance(also[1], dict) and isinstance(also[1].get("commit"), str):
        return also[1]["commit"]
    return ""


def current_alphaevolve_commit() -> str:
    if not ALPHAEVOLVE_JSON.is_file():
        return ""
    commit = read_json(ALPHAEVOLVE_JSON).get("source", {}).get("commit")
    return commit if isinstance(commit, str) else ""


def current_formalpapers() -> tuple[str, list[tuple[str, str]]]:
    if not FORMALPAPERS_JSON.is_file():
        return "", []
    payload = read_json(FORMALPAPERS_JSON)
    commit = payload.get("source", {}).get("commit")
    periods = payload.get("periods")
    recorded: list[tuple[str, str]] = []
    if isinstance(periods, list):
        for item in periods:
            if isinstance(item, dict) and isinstance(item.get("repo"), str) and isinstance(item.get("commit"), str):
                recorded.append((item["repo"], item["commit"]))
    return (commit if isinstance(commit, str) else ""), recorded


def formalpapers_summary(old_commit: str, payload: dict[str, Any], old_periods: list[tuple[str, str]]) -> str:
    counts = payload["counts"]
    lines = [
        f"Formal Papers `{old_commit[:12]}` → `{payload['source']['commit'][:12]}`.",
        "",
        f"- Papers: {counts['papers']} ({counts['papers_with_lean']} directories contain a Lean file)",
        f"- Period repositories: {counts['period_repositories']}",
        f"- Period Lean files: {counts['period_lean_files']}",
        f"- PaperLib Lean files: {counts['paperlib_lean_files']}",
        f"- Lean files in the pinned trees: {counts['lean_files']}",
        "",
        payload["megatheorem_note"],
        payload["product_note"],
    ]
    old = dict(old_periods)
    for item in payload["periods"]:
        previous = old.get(item["repo"], "")
        if previous != item["commit"]:
            lines.append(f"- {item['repo']} `{previous[:12] or 'missing'}` → `{item['commit'][:12]}`")
    return "\n".join(lines)


def current_anthropic_commits() -> tuple[str, str]:
    if not ANTHROPIC_JSON.is_file():
        return "", ""
    source = read_json(ANTHROPIC_JSON).get("source", {})
    fm_commit = source.get("commit") if isinstance(source.get("commit"), str) else ""
    also = source.get("also") or []
    flt_commit = ""
    if also and isinstance(also[0], dict) and isinstance(also[0].get("commit"), str):
        flt_commit = also[0]["commit"]
    return fm_commit, flt_commit


def _recorded_zeta_pin(payload: dict[str, Any] | None) -> tuple[str, str]:
    """zeta_tag and zeta_tag_commit already stored on the Anthropic pin."""
    if not isinstance(payload, dict):
        return "", ""
    pins = payload.get("pins")
    if not isinstance(pins, dict):
        return "", ""
    anthropic_pins = pins.get("anthropic")
    if not isinstance(anthropic_pins, dict):
        return "", ""
    tag = anthropic_pins.get("zeta_tag")
    commit = anthropic_pins.get("zeta_tag_commit")
    return (
        tag if isinstance(tag, str) else "",
        commit if isinstance(commit, str) else "",
    )


def _shown_pin(value: str) -> str:
    """Sync-note text for a zeta tag. An empty value is marked missing."""
    return value if value else "(missing)"


def _shown_sha(value: str) -> str:
    """Sync-note text for a zeta tag commit. An empty value is marked missing."""
    return value[:12] if value else "(missing)"


def anthropic_summary(
    old_fm: str,
    old_flt: str,
    payload: dict,
    old_zeta_tag: str,
    old_zeta_commit: str,
) -> str:
    counts = payload["counts"]
    zeta_rows = [item for item in payload["releases"] if item.get("id") == "zeta23"]
    tag = zeta_rows[0].get("tag") if len(zeta_rows) == 1 else {}
    if not isinstance(tag, dict):
        tag = {}
    new_zeta_tag = tag.get("name") if isinstance(tag.get("name"), str) else ""
    new_zeta_commit = tag.get("commit") if isinstance(tag.get("commit"), str) else ""
    lines = [
        f"Anthropic formal-math `{old_fm[:12]}` → `{payload['source']['commit'][:12]}`.",
        f"Anthropic Fermat `{old_flt[:12]}` → `{payload['source']['also'][0]['commit'][:12]}`.",
        f"Anthropic zeta tag `{_shown_pin(old_zeta_tag)}` → `{_shown_pin(new_zeta_tag)}`.",
        f"Anthropic zeta tag commit `{_shown_sha(old_zeta_commit)}` → `{_shown_sha(new_zeta_commit)}`.",
        "",
        f"- Releases: {counts['releases']}",
        f"- Lean files: {counts['lean_files']}",
        f"- New results: {counts['new_results']}",
        f"- Formalizations: {counts['formalizations']}",
        "",
    ]
    for release in payload["releases"]:
        gap = release["gaps"][0]
        lines.append(f"- {release['id']}: {release['kind_label']}. {gap['status']}: {gap['label']}")
    lines.extend(["", payload["check_wording"]])
    return "\n".join(lines)


def write_outputs(
    status: str,
    old: str,
    new: str,
    body: str,
    apn_old: str,
    apn_new: str,
    fm_old: str,
    fm_new: str,
    flt_old: str,
    flt_new: str,
    fp_old: str,
    fp_new: str,
    ae_old: str,
    ae_new: str,
    fml_old: str,
    fml_new: str,
) -> None:
    SUMMARY_PATH.write_text(body + "\n", encoding="utf-8")
    set_output("status", status)
    set_output("old", old)
    set_output("new", new)
    set_output("apn_old", apn_old)
    set_output("apn_new", apn_new)
    set_output("fm_old", fm_old)
    set_output("fm_new", fm_new)
    set_output("flt_old", flt_old)
    set_output("flt_new", flt_new)
    set_output("fp_old", fp_old)
    set_output("fp_new", fp_new)
    set_output("ae_old", ae_old)
    set_output("ae_new", ae_new)
    set_output("fml_old", fml_old)
    set_output("fml_new", fml_new)
    print(body)
    print(f"status={status}")


def stamp_catalogue_pins(
    upstream: dict[str, Any],
    alphaproof_payload: dict[str, Any],
    anthropic_payload: dict[str, Any],
    alphaevolve_payload: dict[str, Any],
    formalpapers_payload: dict[str, Any],
    independent_payload: dict[str, Any],
    previous: dict[str, Any] | None = None,
    overview_line_count: int | None = None,
) -> dict[str, Any]:
    """Write every live pin from the snapshots. The baseline pin stays as recorded.

    ``overview_line_count`` is the line count of overview.tex at the OpenAI
    commit. A re-pin passes the count it just read. A run that does not
    check out OpenAI passes the count already recorded on the pin.
    """
    existing = upstream.get("pins")
    if not isinstance(existing, dict) or "openai-math-baseline" not in existing:
        existing = previous.get("pins") if isinstance(previous, dict) else None
    if not isinstance(existing, dict) or "openai-math-baseline" not in existing:
        raise AtlasError("upstream.json is missing pins")
    baseline = existing["openai-math-baseline"]
    zeta_rows = [item for item in anthropic_payload["releases"] if item.get("id") == "zeta23"]
    if len(zeta_rows) != 1:
        raise AtlasError("anthropic zeta tag pin cannot be read from the snapshot")
    tag = zeta_rows[0].get("tag") or {}
    if not isinstance(tag, dict) or not tag.get("name") or not tag.get("commit"):
        raise AtlasError("anthropic zeta tag pin cannot be read from the snapshot")
    stamped = copy.deepcopy(upstream)
    also = anthropic_payload["source"]["also"]
    if also[0].get("label") != "Fermat's Last Theorem" or also[1].get("label") != "FlashProve":
        raise AtlasError("anthropic also list is not Fermat then FlashProve")
    stamped["pins"] = {
        "openai-math": {
            "commit": upstream["upstream"]["commit"],
            "digest": snapshot_digest(upstream),
            "overview_line_count": require_overview_line_count(overview_line_count),
        },
        "openai-math-baseline": {
            "commit": baseline["commit"],
            "digest": baseline["digest"],
        },
        "alphaproof-nexus": {
            "commit": alphaproof_payload["source"]["commit"],
            "digest": alphaproof_snapshot_digest(alphaproof_payload),
        },
        "alphaevolve": {
            "commit": alphaevolve_payload["source"]["commit"],
            "digest": alphaevolve_snapshot_digest(alphaevolve_payload),
        },
        "anthropic": {
            "commit": anthropic_payload["source"]["commit"],
            "flt_commit": also[0]["commit"],
            "flashprove_commit": also[1]["commit"],
            "zeta_tag": tag["name"],
            "zeta_tag_commit": tag["commit"],
            "digest": anthropic_snapshot_digest(anthropic_payload),
        },
        "formal-papers": formalpapers_pin(formalpapers_payload),
        "independent": independent_pin(independent_payload),
    }
    if formalpapers_snapshot_digest(formalpapers_payload) != formalpapers_payload["snapshot_digest"]:
        raise AtlasError("formal-papers snapshot digest drifted before the pin was stamped")
    return stamped


def count_golden_section(
    upstream: dict[str, Any],
    alphaproof_payload: dict[str, Any],
    anthropic_payload: dict[str, Any],
) -> str:
    """Say which count goldens Guard will still reject, and why.

    File totals that are counted from the snapshot are not in this list.
    """
    families = upstream.get("families") if isinstance(upstream.get("families"), list) else []
    moved = alphaproof_golden_disagreements(alphaproof_payload, families)
    pin_block = upstream.get("pins") if isinstance(upstream.get("pins"), dict) else None
    moved.extend(anthropic_golden_disagreements(anthropic_payload, pin_block))
    standing = "\n".join(
        [
            "Count goldens",
            "",
            "File totals other than the tripwires below are derived from the pinned snapshot: "
            "AlphaProof category rows other than the OEIS shortfall, subcategory rows, and the "
            "attempted-list newline count; Anthropic headline and xi-prime name lists; Fermat's "
            "classed files plus its other Lean files; FlashProve first-party and vendored Lean files; "
            "AlphaEvolve notebook rows. Those totals move with the snapshot and do "
            "not need a code edit. The snapshot digest still pins the exact bytes.",
            "",
            "Tripwires that stay in code, and why a move needs an edit:",
            "- PINNED_OEIS_FILE_COUNT: the OEIS tree is still short of the paper count, and the gap stays unexplained.",
            "- PAPER_ERDOS_ATTEMPTED and the MATCH status: the attempted list still matches the paper.",
            "- PINNED_APN_ERDOS and PINNED_OPENAI_ERDOS: which Erdős numbers each catalogue names.",
            "- ETH_HEADLINE, ETH_AXIOMS, FLASHPROVE_HEADLINES, toolchain strings, the empty skip list, and the empty identifier lists: names and absences this atlas does not infer from a file total.",
            "- MATHS_TITLES: the AlphaEvolve maths directory names. A directory the map does not name stops the build.",
            "- pins.anthropic.zeta_tag must equal the tag name recorded in data/anthropic.json.",
        ]
    )
    if not moved:
        status = "This snapshot does not move those tripwires. No count-golden code edit is expected."
    else:
        status = "This snapshot moves tripwires. Guard will fail until these are updated:\n" + "\n".join(
            f"- {note}" for note in moved
        )
    return standing + "\n\n" + status


def alphaproof_summary(old_commit: str, payload: dict) -> str:
    counts = payload["counts"]
    gaps = {gap["id"]: gap for gap in payload["gaps"]}
    oeis = gaps["oeis-count"]
    attempted = gaps["erdos-attempted"]
    return "\n".join(
        [
            f"AlphaProof Nexus `{old_commit[:12]}` → `{payload['source']['commit'][:12]}`.",
            "",
            f"- Erdős Lean files: {counts['erdos']}",
            f"- OEIS Lean files: {counts['oeis_files']} (paper {oeis['paper_count']}/{oeis['paper_attempted']}; gap label: {oeis['label']}; status {oeis['status']})",
            f"- Stacks Lean files: {counts['stacks']}",
            f"- AI collaborator Lean files: {counts['ai_collaborator']}",
            f"- Attempted newline count {attempted['repo_newlines']}, non-empty lines {attempted['repo_entries']}, paper attempted {attempted['paper_attempted']} ({attempted['label']}; status {attempted['status']})",
            f"- Per-row provenance: {gaps['per-row-provenance']['status']}",
            "",
            payload["check_wording"],
        ]
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sha", help="OpenAI upstream commit. Defaults to origin HEAD.")
    parser.add_argument("--checkout", type=Path, help="Existing OpenAI clone already at the commit.")
    parser.add_argument("--alphaproof-sha", help="AlphaProof commit. Defaults to origin HEAD.")
    parser.add_argument("--alphaproof-checkout", type=Path, help="Existing AlphaProof clone already at the commit.")
    parser.add_argument("--formal-math-sha", help="anthropics/formal-math commit. Defaults to origin HEAD.")
    parser.add_argument("--flt-sha", help="fermats-last-theorem commit. Defaults to origin HEAD.")
    parser.add_argument("--flashprove-sha", help="FlashProve commit. Defaults to origin HEAD.")
    parser.add_argument("--alphaevolve-sha", help="AlphaEvolve commit. Defaults to origin HEAD.")
    parser.add_argument("--formal-papers-sha", help="formal-papers hub commit. Defaults to origin HEAD.")
    parser.add_argument("--repo-url", default=UPSTREAM_URL)
    parser.add_argument("--force", action="store_true", help="Rewrite data even if every commit matches.")
    args = parser.parse_args()
    old_commit = current_commit() or ""
    old_apn = current_alphaproof_commit() or ""
    old_fm, old_flt = current_anthropic_commits()
    old_fp = current_flashprove_commit()
    old_ae = current_alphaevolve_commit()
    old_fml, old_periods = current_formalpapers()
    owned: list[tempfile.TemporaryDirectory[str]] = []
    openai_repo: Path | None = None
    try:
        if args.checkout:
            repo = args.checkout
            openai_repo = repo
            full = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
            if args.sha and not full.startswith(args.sha):
                raise AtlasError(f"{repo} is at {full}, not {args.sha}")
        else:
            full = resolve_remote_sha(args.repo_url, args.sha)
        if args.alphaproof_checkout:
            apn_repo = args.alphaproof_checkout
            apn_full = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=apn_repo, text=True).strip()
            if args.alphaproof_sha and not apn_full.startswith(args.alphaproof_sha):
                raise AtlasError(f"{apn_repo} is at {apn_full}, not {args.alphaproof_sha}")
        else:
            apn_full = resolve_remote_sha(ALPHAPROOF_URL, args.alphaproof_sha)
        fm_full = resolve_remote_sha(FORMAL_MATH_URL, args.formal_math_sha)
        flt_full = resolve_remote_sha(FLT_URL, args.flt_sha)
        fp_full = resolve_remote_sha(FLASHPROVE_URL, args.flashprove_sha)
        ae_full = resolve_remote_sha(ALPHAEVOLVE_URL, args.alphaevolve_sha)
        fml_full = resolve_remote_sha(FORMALPAPERS_URL, args.formal_papers_sha)
        period_heads = [(name, remote_head(name)) for name, _commit in old_periods] if old_periods else []
        openai_changed = full != old_commit
        apn_changed = apn_full != old_apn
        fm_changed = fm_full != old_fm
        flt_changed = flt_full != old_flt
        fp_changed = fp_full != old_fp
        ae_changed = ae_full != old_ae
        fml_changed = fml_full != old_fml or period_heads != old_periods or not old_periods
        if (
            not openai_changed
            and not apn_changed
            and not fm_changed
            and not flt_changed
            and not fp_changed
            and not ae_changed
            and not fml_changed
            and not args.force
        ):
            # Every recorded commit still matches HEAD. Upstream commit is unchanged.
            write_outputs(
                "unchanged",
                old_commit,
                full,
                "Upstream commit is unchanged.",
                old_apn,
                apn_full,
                old_fm,
                fm_full,
                old_flt,
                flt_full,
                old_fp,
                fp_full,
                old_ae,
                ae_full,
                old_fml,
                fml_full,
            )
            return 0
        if args.checkout:
            upstream, counts_ok = build_upstream(repo)
        elif openai_changed or args.force:
            scratch = tempfile.TemporaryDirectory(prefix="math-atlas-upstream-")
            owned.append(scratch)
            repo = Path(scratch.name) / "math"
            openai_repo = repo
            materialize_upstream(args.repo_url, full, repo)
            upstream, counts_ok = build_upstream(repo)
        else:
            upstream = read_json(UPSTREAM_JSON)
            counts_ok = bool(upstream["upstream"]["counts_match_readme"])
        if upstream["upstream"]["commit"] != full:
            raise AtlasError("built catalogue commit does not match the requested sha")
        if args.alphaproof_checkout:
            alphaproof_payload = build_alphaproof(apn_repo)
        elif apn_changed or args.force or not ALPHAPROOF_JSON.is_file():
            scratch = tempfile.TemporaryDirectory(prefix="math-atlas-alphaproof-")
            owned.append(scratch)
            apn_repo = Path(scratch.name) / "alphaproof"
            materialize_upstream(ALPHAPROOF_URL, apn_full, apn_repo, ALPHAPROOF_SPARSE_PATHS)
            alphaproof_payload = build_alphaproof(apn_repo)
        else:
            alphaproof_payload = read_json(ALPHAPROOF_JSON)
        if alphaproof_payload["source"]["commit"] != apn_full:
            raise AtlasError("built AlphaProof commit does not match the requested sha")
        anthropic_changed = fm_changed or flt_changed or fp_changed
        if anthropic_changed or args.force or not ANTHROPIC_JSON.is_file():
            scratch = tempfile.TemporaryDirectory(prefix="math-atlas-anthropic-")
            owned.append(scratch)
            fm_repo = Path(scratch.name) / "formal-math"
            flt_repo = Path(scratch.name) / "flt"
            fp_repo = Path(scratch.name) / "flashprove"
            materialize_upstream(FORMAL_MATH_URL, fm_full, fm_repo, FORMAL_MATH_SPARSE_PATHS)
            materialize_upstream(FLT_URL, flt_full, flt_repo, FLT_SPARSE_PATHS)
            materialize_upstream(FLASHPROVE_URL, fp_full, fp_repo, FLASHPROVE_SPARSE_PATHS)
            anthropic_payload = build_anthropic(fm_repo, flt_repo, fp_repo)
        else:
            anthropic_payload = read_json(ANTHROPIC_JSON)
        if anthropic_payload["source"]["commit"] != fm_full:
            raise AtlasError("built formal-math commit does not match the requested sha")
        if anthropic_payload["source"]["also"][0]["commit"] != flt_full:
            raise AtlasError("built Fermat commit does not match the requested sha")
        if anthropic_payload["source"]["also"][1]["commit"] != fp_full:
            raise AtlasError("built FlashProve commit does not match the requested sha")
        if ae_changed or args.force or not ALPHAEVOLVE_JSON.is_file():
            scratch = tempfile.TemporaryDirectory(prefix="math-atlas-alphaevolve-")
            owned.append(scratch)
            ae_repo = Path(scratch.name) / "alphaevolve"
            materialize_upstream(ALPHAEVOLVE_URL, ae_full, ae_repo, ALPHAEVOLVE_SPARSE_PATHS)
            alphaevolve_payload = build_alphaevolve(ae_repo)
        else:
            alphaevolve_payload = read_json(ALPHAEVOLVE_JSON)
        if alphaevolve_payload["source"]["commit"] != ae_full:
            raise AtlasError("built AlphaEvolve commit does not match the requested sha")
        if fml_changed or args.force or not FORMALPAPERS_JSON.is_file():
            scratch = tempfile.TemporaryDirectory(prefix="math-atlas-formalpapers-")
            owned.append(scratch)
            fml_repo = Path(scratch.name) / "formal-papers"
            materialize_upstream(FORMALPAPERS_URL, fml_full, fml_repo, FORMALPAPERS_SPARSE_PATHS)
            formalpapers_payload = build_formalpapers(fml_repo)
        else:
            formalpapers_payload = read_json(FORMALPAPERS_JSON)
        if formalpapers_payload["source"]["commit"] != fml_full:
            raise AtlasError("built Formal Papers commit does not match the requested sha")
        if period_heads and [(item["repo"], item["commit"]) for item in formalpapers_payload["periods"]] != period_heads:
            if not (fml_changed or args.force):
                raise AtlasError("Formal Papers period commits do not match upstream HEAD")
        old_payload = read_json(UPSTREAM_JSON) if UPSTREAM_JSON.is_file() else None
        curated = load_curated(CURATED_DIR)
        if openai_repo is not None and (openai_changed or args.force):
            curated = assert_curated_lens_paths(openai_repo, full, curated)
            overview_line_count = overview_line_count_in_repo(openai_repo)
        else:
            previous_pins = old_payload.get("pins") if isinstance(old_payload, dict) else None
            previous_openai = previous_pins.get("openai-math") if isinstance(previous_pins, dict) else None
            overview_line_count = (
                previous_openai.get("overview_line_count") if isinstance(previous_openai, dict) else None
            )
        cautions = load_cautions(CAUTIONS_JSON)
        independent_payload = read_json(INDEPENDENT_JSON)
        upstream = stamp_catalogue_pins(
            upstream,
            alphaproof_payload,
            anthropic_payload,
            alphaevolve_payload,
            formalpapers_payload,
            independent_payload,
            old_payload,
            overview_line_count,
        )
        extras = catalogue_extras(
            upstream,
            alphaproof_payload,
            anthropic_payload,
            alphaevolve_payload,
            formalpapers_payload,
            independent_payload,
        )
        merged = merge_data(
            upstream,
            curated,
            cautions,
            extras,
            overview_line_count=upstream["pins"]["openai-math"]["overview_line_count"],
        )
        pins_changed = old_payload is None or old_payload.get("pins") != upstream["pins"]
        if openai_changed or args.force or old_payload is None or pins_changed:
            write_json(UPSTREAM_JSON, upstream)
        if apn_changed or args.force or not ALPHAPROOF_JSON.is_file():
            write_json(ALPHAPROOF_JSON, alphaproof_payload)
        if anthropic_changed or args.force or not ANTHROPIC_JSON.is_file():
            write_json(ANTHROPIC_JSON, anthropic_payload)
        if ae_changed or args.force or not ALPHAEVOLVE_JSON.is_file():
            write_json(ALPHAEVOLVE_JSON, alphaevolve_payload)
        if fml_changed or args.force or not FORMALPAPERS_JSON.is_file():
            write_json(FORMALPAPERS_JSON, formalpapers_payload)
        write_json(FAMILIES_JSON, merged)
        write_json(SOURCES_JSON, extras["sources"])
        openai_body = diff_summary(old_payload, upstream, set(curated))
        old_zeta_tag, old_zeta_commit = _recorded_zeta_pin(old_payload)
        body = (
            openai_body
            + "\n\n"
            + alphaproof_summary(old_apn, alphaproof_payload)
            + "\n\n"
            + anthropic_summary(
                old_fm,
                old_flt,
                anthropic_payload,
                old_zeta_tag,
                old_zeta_commit,
            )
            + "\n\n"
            + formalpapers_summary(old_fml, formalpapers_payload, old_periods)
            + "\n\n"
            + count_golden_section(upstream, alphaproof_payload, anthropic_payload)
        )
        status = "changed" if counts_ok else "counts-mismatch"
        write_outputs(
            status,
            old_commit,
            full,
            body,
            old_apn,
            apn_full,
            old_fm,
            fm_full,
            old_flt,
            flt_full,
            old_fp,
            fp_full,
            old_ae,
            ae_full,
            old_fml,
            fml_full,
        )
        return 2 if counts_ok else 3
    finally:
        for scratch in owned:
            scratch.cleanup()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AtlasError as exc:
        print(f"error: {exc}", file=sys.stderr)
        set_output("status", "error")
        sys.exit(1)
