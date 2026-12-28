#!/usr/bin/env python3
"""Fail the build on drifted counts, unsourced tags, or overclaims."""

from __future__ import annotations

import argparse
import ast
import contextlib
import copy
import html
import inspect
import io
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

import yaml

import alphaproof
import anthropic
import atlaslib
import merge
import og_card
import sync
from alphaproof import (
    ALPHAPROOF_JSON,
    SOURCES_JSON,
    assert_alphaproof,
    assert_cross_source,
    catalogue_extras,
    verify_recorded_alphaproof,
)
from alphaevolve import ALPHAEVOLVE_JSON, assert_alphaevolve, verify_recorded_alphaevolve
import formalpapers
from formalpapers import FORMALPAPERS_JSON, assert_formalpapers, verify_recorded_formalpapers
from independent import (
    AAC_COMMIT,
    ABC_COMMIT,
    INDEPENDENT_JSON,
    assert_independent,
    snapshot_digest as independent_snapshot_digest,
    verify_recorded_independent,
)
from anthropic import (
    ANTHROPIC_JSON,
    assert_anthropic,
    verify_recorded_anthropic,
)
from atlaslib import (
    CAUTIONS_JSON,
    COMMUNITY_STATUSES,
    COMMUNITY_STATUS_FILE,
    CURATED_DIR,
    FAMILIES_JSON,
    REQUIRED_CAUTIONS,
    ROOT,
    UPSTREAM_JSON,
    AtlasError,
    assert_counts,
    assert_curated_lens_paths,
    assert_families_openai_anchors,
    attach_citations,
    check_authored,
    check_dist,
    check_preview_source,
    check_social_preview,
    denylist_hit,
    bare_result_claims,
    exempt_upstream_text,
    assert_merged_catalogue,
    assert_pinned_overview_line_count,
    assert_sha_is_ancestor,
    assert_upstream_digest,
    ensure_ancestor_of_origin_head,
    approval_mismatches,
    exempt_index_rows,
    load_cautions,
    load_community_schema,
    check_math_lens_sources,
    load_curated,
    load_upstream_pins,
    load_status_approvals,
    parse_catalogue_lens,
    _href_is_pinned,
    materialize_upstream,
    merge_data,
    parse_contents,
    pin_openai_math_url,
    pinned_overview_line_count,
    parse_slug_date,
    plainify,
    png_dimensions,
    preview_alt,
    published_prefix,
    read_json,
    require_upstream_ancestor,
    run_git,
    scan_overclaims,
    snapshot_digest,
    strip_upstream_quotes,
    validate_curated_file,
    verify_recorded_upstream,
)
from sync import resolve_remote_sha


def report_check_counts(
    upstream: dict,
    alphaproof_payload: dict,
    anthropic_payload: dict,
    alphaevolve_payload: dict,
    families: dict,
    curated: dict,
) -> list[str]:
    """Print one count per source. A skipped source or an empty walk fails."""
    failures: list[str] = []
    family_n = len(upstream.get("families") or [])
    record_n = len(alphaproof_payload.get("records") or [])
    release_n = len(anthropic_payload.get("releases") or [])
    evolve_n = len(alphaevolve_payload.get("records") or [])
    cross = families.get("cross") or {}
    openai_n = len(cross.get("openai_numbers") or [])
    apn_n = len(cross.get("alphaproof_numbers") or [])
    identifiers = cross.get("anthropic_identifiers")
    if not isinstance(identifiers, dict):
        identifiers = {}
        failures.append("cross-source check skipped anthropic")
    an_n = sum(len(identifiers.get(key) or []) for key in ("erdos", "oeis", "stacks"))
    examined = sum(1 for item in curated.values() if isinstance(item, dict) and item.get("community"))
    try:
        approvals = load_status_approvals(atlaslib.STATUS_APPROVALS_FILE)
    except AtlasError as exc:
        approvals = []
        failures.append(str(exc))
    print(f"checked openai-math: {family_n}")
    print(f"checked alphaproof-nexus: {record_n}")
    print(f"checked anthropic: {release_n}")
    print(f"checked alphaevolve: {evolve_n}")
    print(
        f"checked cross-source: {openai_n} openai numbers, {apn_n} alphaproof numbers, {an_n} anthropic ids"
    )
    print(f"checked status-allowlist: {examined} rows, {len(approvals)} approvals")
    if family_n <= 0:
        failures.append("openai-math check saw no families")
    if record_n <= 0:
        failures.append("alphaproof-nexus check saw no records")
    if release_n <= 0:
        failures.append("anthropic check saw no releases")
    if evolve_n <= 0:
        failures.append("alphaevolve check saw no records")
    if openai_n <= 0 or apn_n <= 0:
        failures.append("cross-source check saw no rows")
    if examined <= 0:
        failures.append("status allowlist check saw no rows")
    needing = [
        family_id
        for family_id, item in curated.items()
        if isinstance(item, dict)
        and isinstance(item.get("community"), dict)
        and item["community"].get("status") in atlaslib.STATUSES_NEEDING_EVIDENCE
    ]
    if not approvals and needing:
        failures.append("empty status allowlist was used while a row needs approval")
    return failures


CLAIMS_WATCH_JSON = ROOT / "data" / "claims-watch.json"
CLAIMS_WATCH_SHA = "8320c39d8c43ba74d4ba5d3b2e3bb87a6340764d1c2e5d923d3f99f848636796"
CLAIMS_WATCH_LABEL = "Lean-checked independently · written arguments not released"
CLAIMS_WATCH_NAMES = (
    "abc",
    "Roth",
    "Mordell/Faltings",
    "Vojta",
    "Zilber–Pink",
    "ERH",
    "Artin",
    "Dedekind",
)


def claims_watch_failures(watch: dict, families: dict) -> list[str]:
    """The Dec 7 statements stay out of every share bar and are not double-counted."""
    failures: list[str] = []
    if watch.get("status") != "lean-checked":
        failures.append("claims watch is not listed as Lean-checked")
    if watch.get("counted_as_result") is not False:
        failures.append("claims watch is counted as a result")
    if watch.get("label") != CLAIMS_WATCH_LABEL:
        failures.append(f"claims watch label drifted: {watch.get('label')}")
    if watch.get("sha256") != CLAIMS_WATCH_SHA:
        failures.append("claims watch sha256 drifted")
    if watch.get("source_url") != "https://alpo.ge/statements_only.tar.gz":
        failures.append("claims watch source URL drifted")
    if watch.get("post_url") != "https://x.com/__alpoge__/status/2130080183470411888":
        failures.append("claims watch post URL drifted")
    files = watch.get("files")
    headline = watch.get("headline")
    if (
        watch.get("lean_files") != 41
        or watch.get("sorry_files") != 41
        or not isinstance(files, list)
        or len(files) != 41
        or len(set(files)) != 41
    ):
        failures.append("claims watch file count is not 41")
    if watch.get("theorem") != "statement" or watch.get("theorem_ending") != "sorry":
        failures.append("claims watch no longer records a sorry theorem")
    summary = str(watch.get("summary") or "")
    if "not counted as a separate result" not in summary or "20 Nov 2026" not in summary:
        failures.append("claims watch no longer says it is separate and not a result")
    if "independently checked" not in summary or "Written arguments have not been released" not in summary:
        failures.append("claims watch no longer records the Lean-checked entry and the unreleased arguments")
    if "Alpöge–Anonymous–Claude" not in summary:
        failures.append("claims watch no longer names the Independent AAC entry")
    if atlaslib.claim_word_hits(summary) or atlaslib.scan_overclaims(summary, "claims watch"):
        failures.append("claims watch summary overclaims")
    if atlaslib.claim_word_hits(CLAIMS_WATCH_LABEL):
        failures.append("claims watch label uses a claim word")
    names = []
    if isinstance(headline, list):
        for item in headline:
            if isinstance(item, dict) and isinstance(item.get("name"), str):
                names.append(item["name"])
            item_files = item.get("files") if isinstance(item, dict) else None
            if not isinstance(item_files, list) or not item_files:
                failures.append("claims watch headline is missing its Lean files")
                continue
            for file_name in item_files:
                if not isinstance(files, list) or file_name not in files:
                    failures.append(f"claims watch names a file that is not in the archive: {file_name}")
    if tuple(names) != CLAIMS_WATCH_NAMES:
        failures.append(f"claims watch headline drifted: {names}")
    if families.get("independent", {}).get("counts", {}).get("claims") != 2:
        failures.append("claims watch changed the independent claim count")
    if families.get("independent", {}).get("title") != "Riemann Hypothesis, Lean archive":
        failures.append("claims watch changed the independent title")
    if families.get("independent", {}).get("aac", {}).get("title") != "Alpöge–Anonymous–Claude, Lean archive":
        failures.append("claims watch changed the independent AAC title")
    catalogue = json.dumps(families)
    if CLAIMS_WATCH_SHA in catalogue or CLAIMS_WATCH_LABEL in catalogue:
        failures.append("claims watch was copied into the catalogue")
    source_ids = [item.get("id") for item in (families.get("sources") or {}).get("sources") or []]
    if "claims-watch" in source_ids:
        failures.append("claims watch was registered as a share source")
    for row in og_card.share_rows(families):
        if row.get("name") in CLAIMS_WATCH_NAMES or CLAIMS_WATCH_LABEL in json.dumps(row):
            failures.append(f"claims watch was drawn as a share row: {row.get('name')}")
        for count, _role in row.get("segments") or []:
            if count == 41:
                failures.append(f"a share bar counts the 41 pending statements: {row.get('name')}")
    return failures


ANALYTICS_BEACON = (
    '<script defer src="https://static.cloudflareinsights.com/beacon.min.js" '
    "data-cf-beacon='{\"token\": \"ad2a01a4746f468eada4dfe11a8cca60\"}'></script>"
)


def analytics_beacon_failures(dist: Path) -> list[str]:
    """The built home page includes the cookieless analytics beacon once."""
    home = dist / "index.html"
    if not home.is_file():
        return ["built site is missing the home page"]
    html = home.read_text(encoding="utf-8")
    count = html.count(ANALYTICS_BEACON)
    if count != 1:
        return [f"home page includes the analytics beacon {count} times"]
    if "Visit counts use Cloudflare Web Analytics." not in html:
        return ["home page dropped the analytics privacy note"]
    return []


def claims_watch_page_failures(dist: Path) -> list[str]:
    """The built Independent page lists the watch, and the home page links to it."""
    failures: list[str] = []
    home = dist / "index.html"
    page = dist / "source" / "independent" / "index.html"
    if not home.is_file() or not page.is_file():
        return ["built site is missing the home page or the independent page"]
    home_html = home.read_text(encoding="utf-8")
    page_html = page.read_text(encoding="utf-8")
    if "source/independent/#claims-watch" not in home_html:
        failures.append("home page does not link to the claims watch")
    if 'id="claims-watch"' not in page_html:
        failures.append("independent page is missing the claims watch")
    text = html.unescape(page_html)
    for piece in (
        CLAIMS_WATCH_LABEL,
        CLAIMS_WATCH_SHA,
        "https://alpo.ge/statements_only.tar.gz",
        "https://x.com/__alpoge__/status/2130080183470411888",
        "not counted as a separate result",
        "Written arguments have not been released",
        "theorem statement : Statement := sorry",
    ):
        if piece not in text:
            failures.append(f"claims watch page omitted {piece}")
    for name in CLAIMS_WATCH_NAMES:
        if name not in text:
            failures.append(f"claims watch page omitted {name}")
    failures.extend(aac_page_failures(page_html, home_html))
    return failures


AAC_PAGE_PHRASES = (
    AAC_COMMIT,
    ABC_COMMIT,
    "Written arguments have not been released.",
    "Full human read-through, peer review, and mathematical acceptance have not occurred.",
    "agreement with the textbook definitions is not established in Lean.",
    "This atlas did not run Lean.",
    "Alpöge–Anonymous–Claude, Lean archive",
    "36 of the 41 published statements",
    "5 published statements are only partly covered",
)


def aac_page_failures(page_html: str, home_html: str) -> list[str]:
    """The Independent page and the home table keep the AAC entry and its caveats."""
    failures: list[str] = []
    page_text = html.unescape(page_html)
    home_text = html.unescape(home_html)
    if 'id="aac"' not in page_html:
        failures.append("independent page is missing the Alpöge–Anonymous–Claude entry")
    if "not yet read throughMachine" in page_text or "not yet read throughMachine" in home_text:
        failures.append("independent status line joins the caveat to the next sentence")
    for phrase in AAC_PAGE_PHRASES:
        if phrase not in page_text:
            failures.append(f"independent page omitted {phrase}")
    if "Riemann Hypothesis archive receipts" not in page_text or "Mathlib's Riemann Hypothesis" not in page_text:
        failures.append("independent page dropped the Riemann Hypothesis archive")
    if "no mathematician has read it through" not in page_text:
        failures.append("independent page dropped the Riemann Hypothesis read-through caveat")
    if 'id="ind-aac"' not in home_html:
        failures.append("home page is missing the Alpöge–Anonymous–Claude row")
    if "Alpöge–Anonymous–Claude, Lean archive" not in home_text:
        failures.append("home page omitted the Alpöge–Anonymous–Claude title")
    if "Riemann Hypothesis, Lean archive" not in home_text:
        failures.append("home page dropped the Riemann Hypothesis archive")
    return failures


def aac_self_test() -> list[str]:
    """A drifted AAC pin, a dropped caveat, or an overclaim is rejected."""
    failures: list[str] = []
    payload = read_json(INDEPENDENT_JSON)
    try:
        assert_independent(payload)
    except atlaslib.AtlasError as exc:
        failures.append(f"the recorded independent snapshot was rejected: {exc}")
        return failures
    drifted = copy.deepcopy(payload)
    drifted["aac"]["source"]["commit"] = "a" * 40
    drifted["snapshot_digest"] = independent_snapshot_digest(drifted)
    try:
        assert_independent(drifted, enforce_pin=False)
    except atlaslib.AtlasError:
        pass
    else:
        failures.append("a drifted AAC commit was accepted")
    dropped = copy.deepcopy(payload)
    dropped["aac"]["statement"] = dropped["aac"]["statement"].replace(
        "Written arguments have not been released. ",
        "",
    )
    dropped["snapshot_digest"] = independent_snapshot_digest(dropped)
    try:
        assert_independent(dropped, enforce_pin=False)
    except atlaslib.AtlasError:
        pass
    else:
        failures.append("an AAC statement without the unreleased-arguments caveat was accepted")
    overclaim = copy.deepcopy(payload)
    overclaim["aac"]["statement"] = (
        overclaim["aac"]["statement"] + " The abc conjecture is proved."
    )
    overclaim["snapshot_digest"] = independent_snapshot_digest(overclaim)
    try:
        assert_independent(overclaim, enforce_pin=False)
    except atlaslib.AtlasError:
        pass
    else:
        failures.append("an AAC overclaim was accepted")
    rh = copy.deepcopy(payload)
    rh["statement"] = rh["statement"].replace(
        "The shorter-rewrite README says no mathematician has read it through. ",
        "",
    )
    rh["snapshot_digest"] = independent_snapshot_digest(rh)
    try:
        assert_independent(rh, enforce_pin=False)
    except atlaslib.AtlasError:
        pass
    else:
        failures.append("an RH statement without the read-through caveat was accepted")
    page = (
        '<section id="aac"></section>'
        "<p>Riemann Hypothesis archive receipts. Mathlib's Riemann Hypothesis. no mathematician has read it through.</p>"
        "<p>not yet read through Machine checks</p>"
    )
    home = '<tr id="ind-aac"></tr><p>Alpöge–Anonymous–Claude, Lean archive</p><p>Riemann Hypothesis, Lean archive</p>'
    missing = aac_page_failures("<p>no entry</p>", "<p>no row</p>")
    if not missing:
        failures.append("an independent page without the AAC entry was accepted")
    glued = aac_page_failures(page.replace("not yet read through Machine", "not yet read throughMachine"), home)
    if not any("joins the caveat" in item for item in glued):
        failures.append(f"a glued independent status line was accepted: {glued}")
    return failures


def check_source() -> list[str]:
    failures: list[str] = []
    if not UPSTREAM_JSON.is_file() or not FAMILIES_JSON.is_file():
        return ["generated data files are missing"]
    try:
        cautions = load_cautions(CAUTIONS_JSON)
        curated = load_curated(CURATED_DIR)
        upstream = read_json(UPSTREAM_JSON)
        families = read_json(FAMILIES_JSON)
        alphaproof_payload = read_json(ALPHAPROOF_JSON)
        anthropic_payload = read_json(ANTHROPIC_JSON)
        alphaevolve_payload = read_json(ALPHAEVOLVE_JSON)
        formalpapers_payload = read_json(FORMALPAPERS_JSON)
        independent_payload = read_json(INDEPENDENT_JSON)
        extras = catalogue_extras(
            upstream,
            alphaproof_payload,
            anthropic_payload,
            alphaevolve_payload,
            formalpapers_payload,
            independent_payload,
        )
        pins = load_upstream_pins()
        assert_counts(upstream, pins)
        assert_upstream_digest(upstream, pins)
        assert_counts(families, pins)
        assert_alphaproof(alphaproof_payload, pins)
        if alphaproof_payload["source"]["commit"] != pins["alphaproof-nexus"]["commit"]:
            raise AtlasError("alphaproof-nexus checks did not run for the pin in upstream.json")
        assert_anthropic(anthropic_payload, pins)
        anthropic_pin = pins["anthropic"]
        anthropic_source = anthropic_payload["source"]
        flt_commit = str((anthropic_source.get("also") or [{}])[0].get("commit", ""))
        if anthropic_source.get("commit") != anthropic_pin["commit"] or flt_commit != anthropic_pin["flt_commit"]:
            raise AtlasError("anthropic checks did not run for the pins in upstream.json")
        fp_commit = str((anthropic_source.get("also") or [{}, {}])[1].get("commit", ""))
        if fp_commit != anthropic_pin["flashprove_commit"]:
            raise AtlasError("anthropic checks did not run for the FlashProve pin in upstream.json")
        assert_alphaevolve(alphaevolve_payload, pins)
        if alphaevolve_payload["source"]["commit"] != pins["alphaevolve"]["commit"]:
            raise AtlasError("alphaevolve checks did not run for the pin in upstream.json")
        assert_formalpapers(formalpapers_payload, pins)
        if formalpapers_payload["source"]["commit"] != pins["formal-papers"]["commit"]:
            raise AtlasError("formal-papers checks did not run for the pin in upstream.json")
        assert_independent(independent_payload, pins)
        if independent_payload["source"]["commit"] != pins["independent"]["commit"]:
            raise AtlasError("independent checks did not run for the pin in upstream.json")
        pinned_repos = [(item["repo"], item["commit"]) for item in pins["independent"]["repos"]]
        recorded_repos = [(item["repo"], item["commit"]) for item in independent_payload["repos"]]
        if pinned_repos != recorded_repos:
            raise AtlasError("independent repo pins do not match the snapshot")
        if independent_payload.get("aac", {}).get("source", {}).get("commit") != AAC_COMMIT:
            raise AtlasError("independent AAC checks did not run for the pinned readable edition")
        if (independent_payload.get("aac", {}).get("source", {}).get("also") or [{}])[0].get("commit") != ABC_COMMIT:
            raise AtlasError("independent AAC checks did not run for the pinned abc-lean rewrite")
        assert_cross_source(
            upstream["upstream"]["commit"],
            alphaproof_payload["source"]["commit"],
            upstream["families"],
            alphaproof_payload["records"],
            families["cross"],
            pins,
        )
        if read_json(SOURCES_JSON) != extras["sources"]:
            raise AtlasError("sources.json does not match the source registry")
        assert_merged_catalogue(upstream, families, curated, cautions, extras)
        failures.extend(
            report_check_counts(
                upstream,
                alphaproof_payload,
                anthropic_payload,
                alphaevolve_payload,
                families,
                curated,
            )
        )
    except AtlasError as exc:
        failures.append(str(exc))
        failures.extend(check_authored())
        return failures
    for item in curated.values():
        for lens in item["lenses"]:
            if not lens["source"].strip():
                failures.append(f"{item['id']} lens {lens['tag']} is missing a source")
    failures.extend(check_math_lens_sources(families["families"]))
    failures.extend(check_status_vocabulary())
    failures.extend(check_status_approvals(curated))
    failures.extend(check_codeowners())
    failures.extend(check_sync_does_not_write_status())
    failures.extend(check_pages_runs_guard())
    failures.extend(check_chrome157_pin())
    failures.extend(check_upstream_text_is_shown())
    failures.extend(check_authored())
    failures.extend(check_preview_source())
    if CLAIMS_WATCH_JSON.is_file() and FAMILIES_JSON.is_file():
        failures.extend(claims_watch_failures(read_json(CLAIMS_WATCH_JSON), read_json(FAMILIES_JSON)))
    else:
        failures.append("claims watch data is missing")
    return failures


def check_upstream_text_is_shown() -> list[str]:
    """Upstream summaries and manuscript titles stay on the page."""
    failures: list[str] = []
    for relative in (
        "src/pages/f/[id].astro",
        "src/pages/index.astro",
        "src/lib/atlas.ts",
    ):
        text = (ROOT / relative).read_text(encoding="utf-8")
        if "withheld" in text or "not shown on this page" in text:
            failures.append(f"{relative} hides upstream text")
    if "withheld" in (ROOT / "scripts" / "atlaslib.py").read_text(encoding="utf-8"):
        failures.append("scripts/atlaslib.py hides upstream text")
    if "withheld" in FAMILIES_JSON.read_text(encoding="utf-8"):
        failures.append("families.json hides upstream text")
    return failures


def check_status_approvals(curated: dict) -> list[str]:
    try:
        approvals = load_status_approvals(atlaslib.STATUS_APPROVALS_FILE)
    except AtlasError as exc:
        return [str(exc)]
    return approval_mismatches(curated, approvals)


def check_codeowners() -> list[str]:
    path = ROOT / ".github" / "CODEOWNERS"
    if not path.is_file():
        return ["CODEOWNERS is missing"]
    text = path.read_text(encoding="utf-8")
    failures: list[str] = []
    if "data/curated/**" not in text or "@jkbennitt" not in text:
        failures.append("CODEOWNERS does not assign data/curated to @jkbennitt")
    return failures


def check_status_vocabulary() -> list[str]:
    failures: list[str] = []
    try:
        load_community_schema(COMMUNITY_STATUS_FILE)
    except AtlasError as exc:
        failures.append(str(exc))
    lenses = (ROOT / "src" / "lib" / "lenses.ts").read_text(encoding="utf-8")
    for status in sorted(COMMUNITY_STATUSES):
        if f'"{status}"' not in lenses:
            failures.append(f"lenses.ts is missing community status {status}")
    for retired in ("community-confirmed", "broken"):
        if f'"{retired}"' in lenses:
            failures.append(f"lenses.ts still names retired status {retired}")
    return failures


def check_sync_does_not_write_status() -> list[str]:
    """The daily sync may refresh the catalogue. It must not author a community status."""
    sync = (ROOT / "scripts" / "sync.py").read_text(encoding="utf-8")
    workflow = (ROOT / ".github" / "workflows" / "sync.yml").read_text(encoding="utf-8")
    failures: list[str] = []
    if "data/curated" in workflow:
        failures.append("sync workflow touches data/curated")
    if "git add data/upstream.json data/families.json" not in workflow:
        failures.append("sync workflow no longer limits the commit to generated catalogue files")
    if 'cron: "17 10 * * *"' not in workflow:
        failures.append("sync schedule is not daily at 10:17 UTC")
    if "0 13 * * 1" in workflow or 'cron: "0 ' in workflow:
        failures.append("sync cron is not the daily off-peak schedule")
    if "scripts/sync_pr_select.jq" not in workflow:
        failures.append("sync workflow does not use the pull request filter")
    if "pr list --head" in workflow:
        failures.append("sync workflow selects a pull request by branch name")
    if 'gh pr edit "$number"' not in workflow:
        failures.append("sync workflow does not edit a pull request by number")
    if "human commit" not in workflow or "upstream-sync-${NEW:0:12}" not in workflow:
        failures.append("sync workflow overwrites a human commit")
    if "--force-with-lease" not in workflow:
        failures.append("sync workflow lost its lease check for a bot branch")
    failures.extend(check_sync_pr_selection())
    advanced = check_sync_reuses_bot_pr_when_main_advances()
    if advanced:
        failures.append(advanced)
    missing_ref = check_sync_plan_fails_when_ref_missing()
    if missing_ref:
        failures.append(missing_ref)
    if "env -u GH_TOKEN -u GITHUB_TOKEN jq -e -f scripts/sync_pr_select.jq" not in workflow:
        failures.append("sync filter runs with the publish token set")
    if "env -u GH_TOKEN -u GITHUB_TOKEN bash scripts/sync_push_plan.sh" not in workflow:
        failures.append("sync push plan runs with the publish token set")
    if "pr merge" in workflow or "auto-merge" in workflow:
        failures.append("sync workflow merges a pull request")
    if "needs.prepare.outputs.code == '2' || needs.prepare.outputs.code == '3'" not in workflow:
        failures.append("sync publishes when the upstream commit is unchanged")
    if "\n  prepare:" not in workflow or "\n  publish:" not in workflow:
        failures.append("sync workflow lost the two-job split")
    if workflow.count("runs-on: ubuntu-latest") != 2 or "runs-on: self-hosted" in workflow:
        failures.append("sync workflow does not stay on two GitHub-hosted runners")
    for pin in (
        "actions/checkout@11d5960a326750d5838078e36cf38b85af677262",
        "actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065",
        "actions/setup-node@49933ea5288caeca8642d1e84afbd3f7d6820020",
        "actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02",
        "actions/download-artifact@d3f86a106a0bac45b974a628896c90dbdf5c8093",
    ):
        if pin not in workflow:
            failures.append(f"sync workflow lost pin {pin}")
    if workflow.count("contents: read") != 2 or workflow.count("contents: write") != 1:
        failures.append("sync workflow changed contents permissions")
    if workflow.count("pull-requests: write") != 1:
        failures.append("sync workflow changed pull request permissions")
    if "actions: write" not in workflow:
        failures.append("sync workflow cannot start other workflows")
    if 'gh workflow run ci.yml --repo "$GITHUB_REPOSITORY" --ref "$BRANCH"' not in workflow:
        failures.append("sync workflow does not start Build on the sync branch")
    if 'gh workflow run guard.yml --repo "$GITHUB_REPOSITORY" --ref "$BRANCH"' not in workflow:
        failures.append("sync workflow does not start Guard on the sync branch")
    for name in ("ci.yml", "guard.yml"):
        text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
        if "workflow_dispatch:" not in text:
            failures.append(f"{name} is missing workflow_dispatch")
    if 'status == "unchanged"' not in sync and "Upstream commit is unchanged." not in sync:
        failures.append("sync.py does not exit cleanly when the commit is unchanged")
    if "return 0" not in sync:
        failures.append("sync.py does not exit cleanly when the commit is unchanged")
    for source, label in ((sync, "sync.py"), (workflow, "sync.yml")):
        if "community" in source:
            failures.append(f"{label} names community status")
        for status in sorted(COMMUNITY_STATUSES):
            if status in source:
                failures.append(f"{label} names community status {status}")
    return failures


def check_pages_runs_guard() -> list[str]:
    """Pages runs Guard's check before deploy, and keeps its pins and permissions."""
    workflow = (ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
    failures: list[str] = []
    command = "python3 scripts/check.py --self-test --source --verify-upstream"
    deploy_at = workflow.find("actions/deploy-pages@")
    check_at = workflow.find(command)
    if check_at < 0 or deploy_at < 0 or check_at > deploy_at:
        failures.append("Pages workflow does not run Guard before the deploy step")
    for pin in (
        "actions/checkout@11d5960a326750d5838078e36cf38b85af677262",
        "actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065",
        "actions/setup-node@49933ea5288caeca8642d1e84afbd3f7d6820020",
        "actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02",
        "actions/download-artifact@d3f86a106a0bac45b974a628896c90dbdf5c8093",
        "actions/upload-pages-artifact@56afc609e74202658d3ffba0e8f6dda462b719fa",
        "actions/deploy-pages@d6db90164ac5ed86f2b6aed7e0febac5b3c0c03e",
    ):
        if pin not in workflow:
            failures.append(f"Pages workflow lost pin {pin}")
    for step in ("pip install -r requirements.txt", "npm ci", "npm run build", "test -s dist/og.png"):
        if step not in workflow:
            failures.append(f"Pages workflow lost step {step}")
    if workflow.count("contents: read") != 2:
        failures.append("Pages workflow changed contents permissions")
    if workflow.count("pages: write") != 1 or workflow.count("id-token: write") != 1:
        failures.append("Pages workflow changed deploy permissions")
    return failures


def check_chrome157_pin() -> list[str]:
    """CI installs Chrome for Testing 157 before the build so the graph check draws."""
    failures: list[str] = []
    script_path = ROOT / "scripts" / "install_chrome157.sh"
    if not script_path.is_file():
        return ["Chrome for Testing install script is missing"]
    if not os.access(script_path, os.X_OK):
        failures.append("Chrome for Testing install script is not executable")
    script = script_path.read_text(encoding="utf-8")
    version = "157.0.8103.15"
    url = "https://storage.googleapis.com/chrome-for-testing-public/157.0.8103.15/linux64/chrome-linux64.zip"
    digest = "ab9dd0ba103be79cc602962d8b21e285f26731a5115c1a759a0814da1346b54d"
    if version not in script or url not in script or digest not in script:
        failures.append("Chrome for Testing 157.0.8103.15 is not pinned")
    if "chrome_crashpad_handler" not in script or "chmod a+x" not in script:
        failures.append(
            "Chrome for Testing install leaves chrome_crashpad_handler non-executable"
        )
    mjs = (ROOT / "scripts" / "graph_a11y_check.mjs").read_text(encoding="utf-8")
    if "graph a11y: ${mode}" not in mjs:
        failures.append("graph accessibility check does not log its mode")
    if "Chrome for Testing 157 is required in CI" not in mjs:
        failures.append("graph accessibility check can skip Chrome for Testing 157 in CI")
    if 'fail("CI ran the fallback map instead of the drawable path")' not in mjs:
        failures.append("graph accessibility check accepts fallback mode in CI")
    for name in ("ci.yml", "pages.yml", "sync.yml"):
        text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
        install_at = text.find("bash scripts/install_chrome157.sh")
        deps_at = text.find("npx playwright install-deps chromium")
        build_at = text.find("npm run build")
        if min(install_at, deps_at, build_at) < 0 or install_at > build_at or deps_at > build_at:
            failures.append(f"{name} does not install Chrome for Testing 157 before the build")
    return failures


def check_sync_pr_selection() -> list[str]:
    """The sync pull request filter ignores forks and human branches."""
    jq_path = ROOT / "scripts" / "sync_pr_select.jq"
    fixture_path = ROOT / "scripts" / "testdata" / "sync-prs.json"
    if not jq_path.is_file() or not fixture_path.is_file():
        return ["sync pull request filter is missing"]
    jq_text = jq_path.read_text(encoding="utf-8")
    failures: list[str] = []
    for required in ("isCrossRepository", "app/github-actions", "github-actions[bot]", "upstream-sync"):
        if required not in jq_text:
            failures.append(f"sync pull request filter is missing {required}")
    if "error(" not in jq_text:
        failures.append("sync pull request filter does not fail when more than one match exists")
    selected = subprocess.run(
        ["jq", "-e", "-f", str(jq_path), str(fixture_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if selected.returncode != 0:
        failures.append("sync pull request filter rejected the bot pull request")
        return failures
    try:
        chosen = json.loads(selected.stdout)
    except json.JSONDecodeError:
        failures.append("sync pull request filter did not return JSON")
        return failures
    if chosen != [{"number": 42, "headRefName": "upstream-sync"}]:
        failures.append("sync pull request filter kept a fork or a human branch")
    app_only = [
        {
            "number": 7,
            "isCrossRepository": False,
            "author": {"login": "app/github-actions", "is_bot": True},
            "headRefName": "upstream-sync-0123456789ab",
        }
    ]
    app_run = subprocess.run(
        ["jq", "-e", "-f", str(jq_path)],
        input=json.dumps(app_only),
        capture_output=True,
        text=True,
        check=False,
    )
    if app_run.returncode != 0 or json.loads(app_run.stdout) != [
        {"number": 7, "headRefName": "upstream-sync-0123456789ab"}
    ]:
        failures.append("sync pull request filter rejected the Actions app")
    doubled = json.loads(fixture_path.read_text(encoding="utf-8"))
    doubled.append(
        {
            "number": 43,
            "isCrossRepository": False,
            "author": {"login": "github-actions[bot]", "is_bot": True},
            "headRefName": "upstream-sync-abcdefabcdef",
        }
    )
    crowded = subprocess.run(
        ["jq", "-e", "-f", str(jq_path)],
        input=json.dumps(doubled),
        capture_output=True,
        text=True,
        check=False,
    )
    if crowded.returncode == 0:
        failures.append("sync pull request filter allowed more than one match")
    return failures


def check_sync_reuses_bot_pr_when_main_advances() -> str | None:
    """Main moving forward must not look like a human edit of the open bot pull request."""
    bot = "github-actions[bot]"
    bot_email = "41898282+github-actions[bot]@users.noreply.github.com"
    script = ROOT / "scripts" / "sync_push_plan.sh"
    if not script.is_file():
        return "sync push plan is missing"
    plan_text = script.read_text(encoding="utf-8")
    if "origin/main..sync-existing" not in plan_text:
        return "sync push plan does not compare against origin/main"
    workflow = (ROOT / ".github" / "workflows" / "sync.yml").read_text(encoding="utf-8")
    if "fetch-depth: 0" not in workflow or "scripts/sync_push_plan.sh" not in workflow:
        return "sync publish checkout does not fetch full history"
    if "refs/heads/main:refs/remotes/origin/main" not in workflow:
        return "sync publish job does not fetch origin/main"

    def commit(repo: Path, name: str, email: str, message: str, body: str) -> None:
        env = {
            **os.environ,
            "GIT_AUTHOR_NAME": name,
            "GIT_AUTHOR_EMAIL": email,
            "GIT_COMMITTER_NAME": name,
            "GIT_COMMITTER_EMAIL": email,
            "GIT_TERMINAL_PROMPT": "0",
        }
        (repo / "f").write_text(body, encoding="utf-8")
        subprocess.run(["git", "add", "f"], cwd=repo, env=env, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", message], cwd=repo, env=env, check=True, capture_output=True)

    with tempfile.TemporaryDirectory() as tmp:
        origin = Path(tmp) / "origin"
        shallow = Path(tmp) / "shallow"
        origin.mkdir()
        subprocess.run(["git", "init", "-b", "main", str(origin)], check=True, capture_output=True)
        commit(origin, "Ada", "ada@example.com", "main A", "a\n")
        subprocess.run(["git", "branch", "upstream-sync"], cwd=origin, check=True, capture_output=True)
        subprocess.run(["git", "checkout", "upstream-sync"], cwd=origin, check=True, capture_output=True)
        commit(origin, bot, bot_email, "bot B", "b\n")
        subprocess.run(["git", "checkout", "main"], cwd=origin, check=True, capture_output=True)
        commit(origin, "Ada", "ada@example.com", "main C", "c\n")
        subprocess.run(
            ["git", "clone", "--no-local", "--depth", "1", "--branch", "main", str(origin), str(shallow)],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "fetch", "--no-tags", "origin", "upstream-sync:sync-existing"],
            cwd=shallow,
            check=True,
            capture_output=True,
        )
        shallow_log = subprocess.run(
            ["git", "log", "--format=%s", "HEAD..sync-existing"],
            cwd=shallow,
            check=True,
            capture_output=True,
            text=True,
        )
        if "main A" not in shallow_log.stdout.splitlines():
            return "shallow history did not reproduce the false human commit"
        subprocess.run(["git", "fetch", "--unshallow", "origin"], cwd=shallow, check=True, capture_output=True)
        reuse = subprocess.run(
            [
                "bash",
                str(script),
                "upstream-sync",
                "42",
                "abcdefabcdefabcdefabcdefabcdefabcdefabcd",
            ],
            cwd=shallow,
            check=True,
            capture_output=True,
            text=True,
        )
        if reuse.stdout != "mode=reuse\nbranch=upstream-sync\nnumber=42\n":
            return f"sync plan did not reuse the bot pull request: {reuse.stdout!r}"
        subprocess.run(["git", "checkout", "upstream-sync"], cwd=origin, check=True, capture_output=True)
        commit(origin, "Ada", "ada@example.com", "human D", "d\n")
        subprocess.run(
            ["git", "fetch", "--no-tags", "origin", "+upstream-sync:sync-existing"],
            cwd=shallow,
            check=True,
            capture_output=True,
        )
        fresh = subprocess.run(
            [
                "bash",
                str(script),
                "upstream-sync",
                "42",
                "0123456789abcdef0123456789abcdef01234567",
            ],
            cwd=shallow,
            check=True,
            capture_output=True,
            text=True,
        )
        if fresh.stdout != "mode=fresh\nbranch=upstream-sync-0123456789ab\nnumber=\n":
            return f"sync plan reused a branch with a human commit: {fresh.stdout!r}"
    return None


def check_sync_plan_fails_when_ref_missing() -> str | None:
    """A missing origin/main or sync-existing ref must not fall through to reuse."""
    script = ROOT / "scripts" / "sync_push_plan.sh"
    plan_text = script.read_text(encoding="utf-8")
    if plan_text.count("git rev-parse --verify") < 2:
        return "sync push plan does not verify origin/main and sync-existing"
    if "< <(git log" in plan_text:
        return "sync push plan still ignores a failed git log"
    sha = "abcdefabcdefabcdefabcdefabcdefabcdefabcd"

    def run(repo: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(script), "upstream-sync", "42", sha],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )

    def commit_file(repo: Path) -> None:
        env = {
            **os.environ,
            "GIT_AUTHOR_NAME": "Ada",
            "GIT_AUTHOR_EMAIL": "ada@example.com",
            "GIT_COMMITTER_NAME": "Ada",
            "GIT_COMMITTER_EMAIL": "ada@example.com",
            "GIT_TERMINAL_PROMPT": "0",
        }
        (repo / "f").write_text("a\n", encoding="utf-8")
        subprocess.run(["git", "add", "f"], cwd=repo, env=env, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "seed"], cwd=repo, env=env, check=True, capture_output=True)

    with tempfile.TemporaryDirectory() as tmp:
        empty = Path(tmp) / "empty"
        empty.mkdir()
        subprocess.run(["git", "init", "-b", "main", str(empty)], check=True, capture_output=True)
        missing_both = run(empty)
        if missing_both.returncode == 0 or "mode=reuse" in missing_both.stdout:
            return "sync push plan reused a branch with no origin/main"

        only_main = Path(tmp) / "only-main"
        only_main.mkdir()
        subprocess.run(["git", "init", "-b", "main", str(only_main)], check=True, capture_output=True)
        commit_file(only_main)
        subprocess.run(
            ["git", "update-ref", "refs/remotes/origin/main", "HEAD"],
            cwd=only_main,
            check=True,
            capture_output=True,
        )
        missing_sync = run(only_main)
        if missing_sync.returncode == 0 or "mode=reuse" in missing_sync.stdout:
            return "sync push plan reused a branch when sync-existing was missing"

        only_sync = Path(tmp) / "only-sync"
        only_sync.mkdir()
        subprocess.run(["git", "init", "-b", "main", str(only_sync)], check=True, capture_output=True)
        commit_file(only_sync)
        subprocess.run(
            ["git", "branch", "sync-existing"],
            cwd=only_sync,
            check=True,
            capture_output=True,
        )
        missing_main = run(only_sync)
        if missing_main.returncode == 0 or "mode=reuse" in missing_main.stdout:
            return "sync push plan reused a branch when origin/main was missing"
    return None


def _calls_named(func, name: str) -> bool:
    tree = ast.parse(inspect.getsource(func))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        called = node.func
        ident = called.id if isinstance(called, ast.Name) else called.attr if isinstance(called, ast.Attribute) else ""
        if ident == name:
            return True
    return False


def _git(repo: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "atlas",
        "GIT_AUTHOR_EMAIL": "atlas@example.com",
        "GIT_COMMITTER_NAME": "atlas",
        "GIT_COMMITTER_EMAIL": "atlas@example.com",
        "GIT_TERMINAL_PROMPT": "0",
    }
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def alphaproof_self_test() -> list[str]:
    """The AlphaProof parser counts files it can see and does not invent the rest."""
    failures: list[str] = []
    deposited = alphaproof.erdos_statement(741, "i", None)
    if bare_result_claims(deposited):
        failures.append("a deposited-file sentence was flagged")
    if not bare_result_claims("The agent solved Erdős #12."):
        failures.append("a bare solved claim was accepted")
    if not bare_result_claims("This proves the OEIS conjecture."):
        failures.append("a bare proves claim was accepted")
    quoted = f'<blockquote data-upstream="abstract">{alphaproof.ABSTRACT_CLAIM}</blockquote>'
    exempted = exempt_upstream_text(quoted, {alphaproof.ABSTRACT_CLAIM})
    if bare_result_claims(exempted):
        failures.append("an exact upstream quotation was flagged")
    if not bare_result_claims(quoted):
        failures.append("the same quotation was exempt outside the element")
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        (repo / "APNOutputs" / "ErdosProblems").mkdir(parents=True)
        (repo / "APNOutputs" / "OEIS").mkdir(parents=True)
        (repo / "APNOutputs" / "AICollaborator" / "AlgebraicGeometry").mkdir(parents=True)
        (repo / "NaturalLanguageProofs" / "ErdosProblems").mkdir(parents=True)
        (repo / "NaturalLanguageProofs" / "AICollaborator").mkdir(parents=True)
        (repo / ".github" / "workflows").mkdir(parents=True)
        (repo / "APNOutputs" / "ErdosProblems" / "erdos_741.parts.i.lean").write_text("theorem\n", encoding="utf-8")
        (repo / "APNOutputs" / "ErdosProblems" / "erdos_26.variants.tenenbaum.lean").write_text("theorem\n", encoding="utf-8")
        (repo / "APNOutputs" / "OEIS" / "oeis_51293_conjecture_0.lean").write_text("theorem\n", encoding="utf-8")
        (repo / "APNOutputs" / "AICollaborator" / "AlgebraicGeometry" / "hilbert_functions_1.lean").write_text(
            "theorem\n", encoding="utf-8"
        )
        (repo / "NaturalLanguageProofs" / "ErdosProblems" / "erdos741i.pdf").write_bytes(b"%PDF")
        (repo / "NaturalLanguageProofs" / "ErdosProblems" / "erdos26.pdf").write_bytes(b"%PDF")
        (repo / "NaturalLanguageProofs" / "AICollaborator" / "hilbert.pdf").write_bytes(b"%PDF")
        (repo / "erdos_problems_attempted.txt").write_text("erdos_1\nerd os_2\n", encoding="utf-8")
        (repo / "lean-toolchain").write_text("leanprover/lean4:v4.27.0\n", encoding="utf-8")
        (repo / ".github" / "workflows" / "lean_action_ci.yml").write_text(
            "uses: leanprover/lean-action@v1\n", encoding="utf-8"
        )
        payload = alphaproof.build_alphaproof(repo, "b" * 40)
        counts = payload["counts"]
        if (counts["erdos"], counts["oeis_files"], counts["stacks"], counts["ai_collaborator"]) != (2, 1, 0, 1):
            failures.append(f"fixture counts were {counts}")
        if len(payload["records"]) != 4:
            failures.append("fixture invented or dropped a Lean file")
        by_anchor = {record["anchor"]: record for record in payload["records"]}
        row = by_anchor["erdos-741-part-i"]
        if not row["natural_language_proofs"] or "upper density" not in row["scope_notes"][0]:
            failures.append("741(i) lost its PDF or its scope note")
        if "solved" in row["statement"] or "proves" in row["statement"]:
            failures.append("741(i) statement overclaims")
        if by_anchor["erdos-26-variant-tenenbaum"]["scope_notes"][0].count("†") != 1:
            failures.append("26 lost the dagger scope note")
        if payload["gaps"][0]["label"] != "not in repo / unexplained" or payload["gaps"][0]["status"] != "PARTIAL":
            failures.append("OEIS gap label changed")
        if payload["gaps"][0]["absent"] != 43 or "missing_entries" in payload["gaps"][0]:
            failures.append("OEIS gap invented the absent files")
        attempted = payload["gaps"][1]
        if attempted["status"] != "PARTIAL" or attempted["label"] != "2 listed, 353 in paper":
            failures.append(f"attempted-count gap was not derived from the entries: {attempted}")
        matched = alphaproof.attempted_count_gap(353, 352)
        if matched["status"] != "MATCH" or matched["label"] != "353 listed, matching the paper":
            failures.append(f"a matching attempted list stayed partial: {matched}")
        oeis_labels = {
            38: "not in repo / unexplained",
            44: "44 files, matching the paper",
            45: "repo has 1 more file than paper",
            50: "repo has 6 more files than paper",
        }
        oeis_statuses = {38: "PARTIAL", 44: "MATCH", 45: "MORE THAN PAPER", 50: "MORE THAN PAPER"}
        for repo_files, status in oeis_statuses.items():
            gap = alphaproof.oeis_count_gap(repo_files)
            if gap["status"] != status or gap["absent"] != 44 - repo_files or gap["label"] != oeis_labels[repo_files]:
                failures.append(f"OEIS gap for {repo_files} files was {gap}")
            if status != "PARTIAL" and gap["label"] == "not in repo / unexplained":
                failures.append(f"OEIS label stayed on the absent wording for {status}")
            phrase = atlaslib.oeis_preview_phrase(repo_files, gap["paper_count"], gap["status"])
            if phrase != f"OEIS {repo_files} of 44 in paper ({status})":
                failures.append(f"preview phrase for {status} was {phrase}")
            preview = alphaproof.alphaproof_preview(
                {
                    "source": {"name": "AlphaProof Nexus", "org": "Google DeepMind"},
                    "counts": {
                        "lean_files": 71,
                        "oeis_files": repo_files,
                        "erdos": 9,
                        "stacks": 11,
                        "ai_collaborator": 13,
                    },
                    "gaps": [
                        gap,
                        {"id": "erdos-attempted", "status": "MATCH"},
                        {"id": "per-row-provenance", "status": "MISSING"},
                    ],
                }
            )
            entries = [
                {
                    "name": "OpenAI Math",
                    "org": "OpenAI",
                    "fragment": "372 result families and 719 manuscripts from the OpenAI Math catalogue",
                    "tiles": [
                        {"value": "372", "label": "result families"},
                        {"value": "719", "label": "manuscripts"},
                    ],
                    "detail": "",
                },
                {
                    "name": "AlphaProof Nexus",
                    "org": "Google DeepMind",
                    "fragment": preview["fragment"],
                    "tiles": preview["tiles"],
                    "detail": preview["detail"],
                },
            ]
            alt_text = preview_alt(entries)
            if phrase not in preview["fragment"] or status not in preview["fragment"]:
                failures.append(f"AlphaProof preview dropped {status}")
            if status in alt_text or "per-row provenance" in alt_text:
                failures.append(f"alt text includes the {status} gap status")
            if "AlphaProof Nexus" not in alt_text or "OpenAI Math" not in alt_text:
                failures.append("alt text dropped a source name")
            if "MATCH" not in preview["fragment"] or "MISSING" not in preview["fragment"]:
                failures.append(f"AlphaProof preview dropped a status label: {preview['fragment']}")
        attempted_cases = (
            (2, 2, "PARTIAL", "2 listed, 353 in paper"),
            (353, 352, "MATCH", "353 listed, matching the paper"),
            (354, 354, "MORE THAN PAPER", "repo has 1 more entry than paper"),
            (360, 360, "MORE THAN PAPER", "repo has 7 more entries than paper"),
        )
        provenance_gap = {"id": "per-row-provenance", "status": "MISSING", "label": "per-row provenance"}
        for entries, newlines, status, label in attempted_cases:
            gap = alphaproof.attempted_count_gap(entries, newlines)
            if gap["status"] != status or gap["label"] != label or gap["repo_entries"] != entries:
                failures.append(f"attempted gap for {entries} entries was {gap}")
        pinned_oeis = alphaproof.oeis_count_gap(38)
        pinned_attempted = alphaproof.attempted_count_gap(353, 352)
        if pinned_oeis["label"] != "not in repo / unexplained" or pinned_oeis["absent"] != 6:
            failures.append(f"pinned OEIS gap moved: {pinned_oeis}")
        if pinned_attempted["label"] != "353 listed, matching the paper" or pinned_attempted["status"] != "MATCH":
            failures.append(f"pinned attempted gap moved: {pinned_attempted}")

        pinned_gaps = [pinned_oeis, pinned_attempted, provenance_gap]

        def rendered_gaps(oeis: dict, attempted: dict, provenance: dict) -> str:
            return atlaslib.render_alphaproof_gap_rows(
                {"oeis": oeis, "attempted": attempted, "provenance": provenance}
            )

        aligned = rendered_gaps(pinned_oeis, pinned_attempted, provenance_gap)
        if "The repository has no per-file agent record." not in aligned:
            failures.append("gap rows were not rendered from the AlphaProof page template")
        if "Newline count in erdos_problems_attempted.txt: 352." not in aligned:
            failures.append("gap rows dropped the newline-count note")
        if atlaslib.check_gap_elements(aligned, pinned_gaps):
            failures.append(f"aligned gap rows failed: {atlaslib.check_gap_elements(aligned, pinned_gaps)}")
        dropped_sentence = aligned.replace(
            "The repository has no per-file agent record.",
            "A note was removed.",
            1,
        )
        if not atlaslib.check_gap_elements(dropped_sentence, pinned_gaps):
            failures.append("a gap row without the plain-English provenance sentence passed")
        leaked_token = aligned.replace(
            "The repository has no per-file agent record.",
            "The repository has no per-file agent record. MISSING",
            1,
        )
        if "MISSING" not in leaked_token or not atlaslib.check_gap_elements(leaked_token, pinned_gaps):
            failures.append("a raw MISSING token in a gap row passed")
        template_cases = (
            (alphaproof.oeis_count_gap(44), pinned_attempted, provenance_gap),
            (alphaproof.oeis_count_gap(50), pinned_attempted, provenance_gap),
            (pinned_oeis, alphaproof.attempted_count_gap(354, 354), provenance_gap),
        )
        for oeis_gap, attempted_gap, provenance in template_cases:
            page = rendered_gaps(oeis_gap, attempted_gap, provenance)
            gaps = [oeis_gap, attempted_gap, provenance]
            problems = atlaslib.check_gap_elements(page, gaps)
            if problems:
                failures.append(f"template row for {oeis_gap['status']} / {attempted_gap['status']} failed: {problems}")
            for gap in (oeis_gap, attempted_gap):
                row = atlaslib._element_inner(page, f"gap-{gap['id']}")
                if row is None:
                    failures.append(f"template is missing gap-{gap['id']}")
                    continue
                if gap["status"] != "PARTIAL" and "Absent" in atlaslib._visible_text(row):
                    failures.append(f"the page template rendered Absent for {gap['status']}")
            visible_page = atlaslib._visible_text(page)
            for gap in (oeis_gap, attempted_gap, provenance):
                if gap["status"] in visible_page:
                    failures.append(f"template rendered status token {gap['status']}")
        match_gap = alphaproof.oeis_count_gap(44)
        match_page = rendered_gaps(match_gap, pinned_attempted, provenance_gap)
        leaked = match_page.replace(
            f"Label: {match_gap['label']}.",
            f"Absent 0. Label: {match_gap['label']}.",
            1,
        )
        if "Absent 0." not in leaked or not atlaslib.check_gap_elements(
            leaked, [match_gap, pinned_attempted, provenance_gap]
        ):
            failures.append("Absent leak passed for a MATCH row rendered from the page template")
        social = (ROOT / "src" / "lib" / "social.ts").read_text(encoding="utf-8")
        if "source.preview.fragment" not in social or "family.lean.status" not in social or "lean_files" not in social:
            failures.append("social alt text does not read each catalogue")
        badge_page = (ROOT / "src" / "pages" / "source" / "alphaproof-nexus.astro").read_text(encoding="utf-8")
        if "display: none" in badge_page or "gap-code" in badge_page or "aria-hidden" in badge_page:
            failures.append("AlphaProof page hides a status token")
        for needle in ("{oeis?.status}", "{attempted?.status}", "{provenance?.status}"):
            if needle in badge_page:
                failures.append(f"AlphaProof page still prints {needle}")
        for phrase in (
            "{oeis?.repo_files}",
            "{oeis?.paper_count}",
            "{attempted?.repo_entries}",
            "{attempted?.paper_attempted}",
            "The repository has no per-file agent record.",
            "oeis.absent > 0",
            "id={`gap-${oeis?.id}`}",
        ):
            if phrase not in badge_page:
                failures.append(f"AlphaProof page dropped {phrase}")
        page_check = inspect.getsource(atlaslib.check_alphaproof_pages)
        if '"PARTIAL"' in page_check:
            failures.append("AlphaProof page check still requires the literal PARTIAL")
        if "check_gap_elements" not in page_check:
            failures.append("AlphaProof page check does not scope statuses to gap rows")
        if any(record["provenance"] != "MISSING" for record in payload["records"]):
            failures.append("fixture assigned per-row provenance")
        families = [
            {"id": "021", "lean": {"comparators": [{"declarations": ["erdos_970_quadratic"]}]}},
            {"id": "100", "title": "The geometric case of the Erdős similarity conjecture"},
        ]
        joined = alphaproof.cross_source(families, payload["records"])
        if joined["shared"]:
            failures.append(f"titles or an unmatched number joined: {joined['shared']}")
        overlap = [
            {"id": "050", "lean": {"comparators": [{"declarations": ["erdos_741_main"]}]}},
        ]
        shared = alphaproof.cross_source(overlap, payload["records"])["shared"]
        if len(shared) != 1 or shared[0]["number"] != 741 or shared[0]["openai_families"] != ["050"]:
            failures.append(f"an explicit shared number was not joined: {shared}")
        rendered = """
        <ul id="shared-problems">
          <li>Erdős #741. OpenAI Math families 050. AlphaProof Nexus records APNOutputs/ErdosProblems/erdos_741.parts.i.lean.</li>
        </ul>
        <ul id="openai-numbers"><li>970: <a href="/f/021/">021</a></li><li>741: <a href="/f/050/">050</a></li></ul>
        <ul id="alphaproof-numbers"><li>741: 1 Lean file</li><li>26: 1 Lean file</li></ul>
        """
        page_join = {
            "shared": shared,
            "openai_numbers": [
                {"number": 970, "families": ["021"]},
                {"number": 741, "families": ["050"]},
            ],
            "alphaproof_numbers": [
                {"number": 741, "records": ["APNOutputs/ErdosProblems/erdos_741.parts.i.lean"]},
                {"number": 26, "records": ["APNOutputs/ErdosProblems/erdos_26.variants.tenenbaum.lean"]},
            ],
        }
        if atlaslib.check_cross_source_page(rendered, page_join):
            failures.append(f"a rendered non-empty join was rejected: {atlaslib.check_cross_source_page(rendered, page_join)}")
        hidden = rendered.replace(
            '<ul id="shared-problems">',
            '<p id="shared-problems">no shared problem ids at these commits</p><ul id="shared-problems">',
        )
        if not any("hides a non-empty join" in item for item in atlaslib.check_cross_source_page(hidden, page_join)):
            failures.append("a non-empty join labeled empty was accepted")
        elsewhere = rendered.replace(
            "Erdős #741. OpenAI Math families 050. AlphaProof Nexus records APNOutputs/ErdosProblems/erdos_741.parts.i.lean.",
            "Erdős #999. OpenAI Math families 050. AlphaProof Nexus records APNOutputs/ErdosProblems/erdos_741.parts.i.lean.",
        )
        if not any("does not render shared number 741" in item for item in atlaslib.check_cross_source_page(elsewhere, page_join)):
            failures.append("a shared number that appears only outside its list was accepted")
        wrong_count = rendered.replace("<li>741: 1 Lean file</li>", "<li>741: 9 Lean files</li>")
        if not any("741: 1 Lean file" in item for item in atlaslib.check_cross_source_page(wrong_count, page_join)):
            failures.append("a file count outside the alphaproof list satisfied the check")
        empty_page = """
        <p id="shared-problems">no shared problem ids at these commits</p>
        <ul id="openai-numbers"><li>970: <a href="/f/021/">021</a></li></ul>
        <ul id="alphaproof-numbers"><li>12: 1 Lean file</li></ul>
        """
        empty_join = {
            "shared": [],
            "openai_numbers": [{"number": 970, "families": ["021"]}],
            "alphaproof_numbers": [{"number": 12, "records": ["APNOutputs/ErdosProblems/erdos_12.lean"]}],
        }
        if atlaslib.check_cross_source_page(empty_page, empty_join):
            failures.append("an empty join with the empty sentence was rejected")
    recorded = read_json(ALPHAPROOF_JSON)
    derived_counts = {
        "erdos": sum(1 for record in recorded["records"] if record["category"] == "ErdosProblems"),
        "oeis_files": sum(1 for record in recorded["records"] if record["category"] == "OEIS"),
        "stacks": sum(1 for record in recorded["records"] if record["category"] == "StacksProject"),
        "ai_collaborator": sum(1 for record in recorded["records"] if record["category"] == "AICollaborator"),
    }
    for key, value in derived_counts.items():
        if recorded["counts"][key] != value:
            failures.append(f"recorded AlphaProof {key} is not the row total {value}")
    if recorded["counts"]["oeis_files"] != alphaproof.PINNED_OEIS_FILE_COUNT:
        failures.append("recorded OEIS count left the shortfall tripwire")
    families = read_json(UPSTREAM_JSON)["families"]
    if alphaproof.count_golden_disagreements(recorded, families):
        failures.append(
            f"recorded AlphaProof snapshot was reported as moving a tripwire: "
            f"{alphaproof.count_golden_disagreements(recorded, families)}"
        )
    toolchain_moved = copy.deepcopy(recorded)
    toolchain_moved["lean_toolchain"] = "leanprover/lean4:v4.99.0"
    toolchain_message = _atlas_error(lambda: assert_alphaproof(toolchain_moved))
    if toolchain_message is None or "toolchain" not in toolchain_message:
        failures.append(f"a moved toolchain was accepted: {toolchain_message}")
    toolchain_notes = alphaproof.count_golden_disagreements(toolchain_moved, families)
    if not any("PINNED_TOOLCHAIN" in note for note in toolchain_notes):
        failures.append(f"sync notes omitted the toolchain tripwire: {toolchain_notes}")
    grown = copy.deepcopy(recorded)
    extra = copy.deepcopy(grown["records"][-1])
    extra["id"] = f"{extra['id']}.extra"
    extra["anchor"] = f"{extra['anchor']}-extra"
    extra["path"] = f"{extra['path']}.extra"
    extra["filename"] = f"{extra['filename']}.extra"
    extra["problem_id"] = f"{extra['problem_id']}_extra"
    extra["category"] = "StacksProject"
    extra["subcategory"] = None
    extra["erdos_number"] = None
    extra["statement"] = "Lean file deposited upstream for an added Stacks file."
    grown["records"].append(extra)
    grown["counts"]["stacks"] += 1
    grown["counts"]["lean_files"] += 1
    grown_pins = copy.deepcopy(load_upstream_pins())
    grown_pins["alphaproof-nexus"]["digest"] = alphaproof.snapshot_digest(grown)
    grown_message = _atlas_error(lambda: assert_alphaproof(grown, grown_pins))
    if grown_message is not None:
        failures.append(f"a derived Stacks total was rejected: {grown_message}")
    missing_source = copy.deepcopy(recorded)
    del missing_source["source"]
    missing_message = _atlas_error(lambda: assert_alphaproof(missing_source))
    if missing_message is None or "source is missing" not in missing_message:
        failures.append(f"AlphaProof with no source was accepted: {missing_message}")
    empty_walk = copy.deepcopy(recorded)
    empty_walk["records"] = []
    empty_message = _atlas_error(lambda: assert_alphaproof(empty_walk))
    if empty_message is None or "saw no records" not in empty_message:
        failures.append(f"an empty AlphaProof walk was accepted: {empty_message}")
    wrong_commit = copy.deepcopy(recorded)
    wrong_commit["source"]["commit"] = "c" * 40
    wrong_message = _atlas_error(lambda: assert_alphaproof(wrong_commit))
    if wrong_message is None or "did not run" not in wrong_message:
        failures.append(f"AlphaProof at another commit skipped the pin checks: {wrong_message}")
    if not _calls_named(assert_alphaproof, "alphaproof_tripwires"):
        failures.append("assert_alphaproof does not use the shared tripwire helper")
    if not _calls_named(alphaproof.count_golden_disagreements, "alphaproof_tripwires"):
        failures.append("count_golden_disagreements does not use the shared tripwire helper")
    if not _calls_named(alphaproof.alphaproof_tripwires, "recorded_apn_erdos_numbers"):
        failures.append("the tripwire helper does not use the shared Erdős filter")
    if not _calls_named(assert_alphaproof, "recorded_apn_erdos_numbers"):
        failures.append("assert_alphaproof does not use the shared Erdős filter")
    if not _calls_named(alphaproof.cross_source, "recorded_apn_erdos_numbers"):
        failures.append("cross_source does not use the shared Erdős filter")
    if not _calls_named(alphaproof.catalogue_extras, "recorded_apn_erdos_numbers"):
        failures.append("catalogue_extras does not use the shared Erdős filter")
    if {12.0} != {12} or {True} != {1}:
        failures.append("a float or a bool no longer compares equal to an int")

    def reject_malformed_erdos(value: object) -> None:
        payload = copy.deepcopy(recorded)
        row = next(record for record in payload["records"] if record["erdos_number"] == 12)
        row["erdos_number"] = value
        if value == 12:
            collapsed = {
                record["erdos_number"]
                for record in payload["records"]
                if record["erdos_number"] is not None
            }
            if collapsed != alphaproof.PINNED_APN_ERDOS:
                failures.append(f"{value!r} did not compare equal to the pinned Erdős ints")
        helper_message = _atlas_error(lambda: alphaproof.recorded_apn_erdos_numbers(payload["records"]))
        if helper_message is None or "not an int" not in helper_message:
            failures.append(f"shared Erdős helper accepted {value!r}: {helper_message}")
        join_message = _atlas_error(lambda: alphaproof.cross_source(families[:1], payload["records"]))
        if join_message is None or "not an int" not in join_message:
            failures.append(f"cross_source accepted Erdős number {value!r}: {join_message}")
        note_message = _atlas_error(lambda: alphaproof.count_golden_disagreements(payload, families))
        if note_message is None or "not an int" not in note_message:
            failures.append(f"sync notes accepted Erdős number {value!r}: {note_message}")
        guard_message = _atlas_error(lambda: assert_alphaproof(payload))
        if guard_message is None or "not an int" not in guard_message:
            failures.append(f"assert_alphaproof accepted Erdős number {value!r}: {guard_message}")

    reject_malformed_erdos(12.0)
    reject_malformed_erdos(True)
    renumbered = copy.deepcopy(recorded)
    renumbered_row = next(record for record in renumbered["records"] if record["erdos_number"] == 12)
    renumbered_row["erdos_number"] = 999
    renumber_notes = alphaproof.count_golden_disagreements(renumbered, families)
    if not any("PINNED_APN_ERDOS" in note for note in renumber_notes):
        failures.append(f"a new Erdős int did not move the tripwire: {renumber_notes}")
    return failures


def git_fetch_retry_self_test() -> list[str]:
    """A fetch or clone is tried three times. A local git command is not retried."""
    failures: list[str] = []
    if atlaslib.GIT_FETCH_ATTEMPTS != 3 or atlaslib.GIT_FETCH_BACKOFF_SECONDS != (1, 2):
        failures.append(
            f"git fetch retry bound moved: {atlaslib.GIT_FETCH_ATTEMPTS} {atlaslib.GIT_FETCH_BACKOFF_SECONDS}"
        )
    if not _calls_named(atlaslib._ensure_commit, "run_git_retry"):
        failures.append("commit fetch does not retry")
    if not _calls_named(ensure_ancestor_of_origin_head, "run_git_retry"):
        failures.append("origin HEAD fetch does not retry")
    if not _calls_named(materialize_upstream, "run_git_retry"):
        failures.append("upstream checkout does not retry its fetch")
    if not _calls_named(require_upstream_ancestor, "run_git_retry"):
        failures.append("ancestry clone does not retry")

    calls: list[list[str]] = []
    sleeps: list[int] = []

    def install(fake_run) -> None:
        atlaslib.subprocess.run = fake_run
        atlaslib.time.sleep = lambda seconds: sleeps.append(seconds)

    original_run = atlaslib.subprocess.run
    original_sleep = atlaslib.time.sleep

    class Result:
        def __init__(self, code: int, stderr: str = "") -> None:
            self.returncode = code
            self.stderr = stderr
            self.stdout = ""

    try:
        def succeed_on_third(args, cwd=None, env=None, capture_output=False, text=False):
            calls.append(list(args))
            if len(calls) < 3:
                return Result(1, "fatal: unable to access 'https://example.invalid/': temporary failure")
            return Result(0)

        install(succeed_on_third)
        completed = atlaslib.run_git_retry(
            ["git", "fetch", "--filter=blob:none", "origin", "HEAD"],
            None,
            "could not fetch upstream HEAD",
        )
        if completed.returncode != 0 or len(calls) != 3 or sleeps != [1, 2]:
            failures.append(f"git fetch did not retry twice then succeed: calls={len(calls)} sleeps={sleeps}")

        calls.clear()
        sleeps.clear()

        def always_fail(args, cwd=None, env=None, capture_output=False, text=False):
            calls.append(list(args))
            return Result(1, "fatal: repository not found")

        install(always_fail)
        try:
            atlaslib.run_git_retry(["git", "clone", "--no-checkout", "https://example.invalid/repo.git", "dest"], None, "could not fetch upstream")
        except AtlasError as exc:
            message = str(exc)
            if len(calls) != 3 or sleeps != [1, 2]:
                failures.append(f"a failed clone was not bounded at 3 tries: calls={len(calls)} sleeps={sleeps}")
            if "\n" in message or "Traceback" in message:
                failures.append(f"retry failure was not one line: {message!r}")
        else:
            failures.append("a failed clone was accepted")

        calls.clear()
        sleeps.clear()

        def succeed(args, cwd=None, env=None, capture_output=False, text=False):
            calls.append(list(args))
            return Result(0)

        install(succeed)
        atlaslib.run_git_retry(["git", "fetch", "origin", "HEAD"], None, "could not fetch upstream HEAD")
        if len(calls) != 1 or sleeps:
            failures.append(f"a successful fetch was retried: calls={len(calls)} sleeps={sleeps}")

        calls.clear()
        try:
            atlaslib.run_git_retry(["git", "checkout", "HEAD"], None, "could not fetch upstream")
        except AtlasError as exc:
            if calls:
                failures.append("a local git command was retried")
            if "fetch" not in str(exc) and "clone" not in str(exc):
                failures.append(f"local git command error was {exc}")
        else:
            failures.append("run_git_retry accepted a checkout")
    finally:
        atlaslib.subprocess.run = original_run
        atlaslib.time.sleep = original_sleep
    return failures


def ancestry_self_test() -> list[str]:
    """A commit that is not on origin HEAD fails the same check CI runs.

    The fixture is a local origin, so the negative case does not use the network.
    Guard still calls ensure_ancestor_of_origin_head, which fetches origin HEAD
    and runs git merge-base --is-ancestor.
    """
    failures: list[str] = []
    if not _calls_named(verify_recorded_upstream, "materialize_upstream"):
        failures.append("upstream verifier does not call materialize_upstream")
    if not _calls_named(materialize_upstream, "ensure_ancestor_of_origin_head"):
        failures.append("upstream verifier does not call the ancestry check")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        seed = root / "seed"
        seed.mkdir()
        _git(seed, "init", "-b", "main")
        (seed / "note").write_text("ancestor\n", encoding="utf-8")
        _git(seed, "add", "note")
        _git(seed, "commit", "-m", "ancestor")
        ancestor = _git(seed, "rev-parse", "HEAD")
        (seed / "note").write_text("head\n", encoding="utf-8")
        _git(seed, "add", "note")
        _git(seed, "commit", "-m", "head")
        head = _git(seed, "rev-parse", "HEAD")
        origin = root / "origin.git"
        _git(root, "clone", "--bare", str(seed), str(origin))
        other = root / "other"
        other.mkdir()
        _git(other, "init", "-b", "main")
        (other / "note").write_text("fork\n", encoding="utf-8")
        _git(other, "add", "note")
        _git(other, "commit", "-m", "fork")
        outsider = _git(other, "rev-parse", "HEAD")
        client = root / "client"
        _git(root, "clone", "--no-checkout", str(origin), str(client))
        _git(client, "remote", "add", "other", str(other))
        _git(client, "fetch", "other")
        try:
            ensure_ancestor_of_origin_head(client, outsider)
        except AtlasError as exc:
            if "not an ancestor" not in str(exc):
                failures.append(f"non-ancestor error was {exc}")
        else:
            failures.append("a non-ancestor commit was accepted")
        try:
            ensure_ancestor_of_origin_head(client, ancestor)
            ensure_ancestor_of_origin_head(client, head)
        except AtlasError as exc:
            failures.append(f"an ancestor of origin HEAD was rejected: {exc}")
        try:
            assert_sha_is_ancestor(client, outsider, "FETCH_HEAD")
        except AtlasError:
            pass
        else:
            failures.append("assert_sha_is_ancestor accepted a non-ancestor")
        try:
            require_upstream_ancestor(str(origin), outsider)
        except AtlasError as exc:
            if "not an ancestor" not in str(exc):
                failures.append(f"sync ancestry error was {exc}")
        else:
            failures.append("require_upstream_ancestor accepted a non-ancestor")
        try:
            require_upstream_ancestor(str(origin), ancestor)
        except AtlasError as exc:
            failures.append(f"require_upstream_ancestor rejected an ancestor: {exc}")
        missing = root / "missing.git"
        try:
            run_git(
                ["git", "clone", "--no-checkout", str(missing), str(root / "dest")],
                None,
                "could not fetch upstream",
            )
        except AtlasError as exc:
            message = str(exc)
            if "\n" in message or "Traceback" in message:
                failures.append(f"fetch failure was not one line: {message!r}")
        else:
            failures.append("a missing remote did not fail")
        try:
            resolve_remote_sha(str(root / "no-such.git"), None)
        except AtlasError as exc:
            message = str(exc)
            if "\n" in message or "Traceback" in message:
                failures.append(f"ls-remote failure was not one line: {message!r}")
        else:
            failures.append("ls-remote against a missing remote did not fail")
        called: list[str] = []
        original = atlaslib.ensure_ancestor_of_origin_head

        def spy(repo: Path, sha: str) -> None:
            called.append(sha)
            raise AtlasError("ancestry-check-called")

        atlaslib.ensure_ancestor_of_origin_head = spy
        try:
            try:
                materialize_upstream(str(origin), ancestor, root / "fresh")
            except AtlasError as exc:
                if "ancestry-check-called" not in str(exc):
                    failures.append(f"ancestry spy raised {exc}")
            else:
                failures.append("materialize_upstream returned without the ancestry check")
            if not called:
                failures.append("upstream verifier did not call the ancestry check")
        finally:
            atlaslib.ensure_ancestor_of_origin_head = original
    return failures


def _atlas_error(func) -> str | None:
    try:
        func()
    except AtlasError as exc:
        return str(exc)
    return None


def anthropic_self_test() -> list[str]:
    """Identifier matching ignores camel-case fragments, and the formalization badge stays separate."""
    failures: list[str] = []
    missed = anthropic.find_identifiers("pseudoEisenstein")
    if any(missed[key] for key in ("erdos", "oeis", "stacks")):
        failures.append(f"pseudoEisenstein was treated as an identifier: {missed}")
    found = anthropic.find_identifiers(
        "pseudoEisenstein",
        "oeis_12",
        "A000042",
        "erdos_7",
        "https://stacks.math.columbia.edu/tag/00A1",
    )
    if found["oeis"] != ["000042", "12"] or found["erdos"] != ["7"]:
        failures.append(f"identifier scan dropped an explicit id: {found}")
    if "stacks.math.columbia" not in found["stacks"]:
        failures.append(f"identifier scan dropped a Stacks URL: {found}")
    empty = {
        "identifiers": {"erdos": [], "oeis": [], "stacks": [], "method": anthropic.IDENTIFIER_METHOD},
    }
    joined = anthropic.anthropic_join(empty, {741}, set(), "pseudoEisenstein erdos_741 oeis_12")
    if joined["shared_with_anthropic"] or joined["anthropic_empty_text"] != anthropic.ANTHROPIC_EMPTY_TEXT:
        failures.append(f"an empty Anthropic scan still joined: {joined}")
    overlap = {
        "identifiers": {"erdos": ["741"], "oeis": ["12"], "stacks": [], "method": anthropic.IDENTIFIER_METHOD},
    }
    shared = {
        (item["kind"], item["id"])
        for item in anthropic.anthropic_join(overlap, {741}, set(), "oeis_12")["shared_with_anthropic"]
    }
    if shared != {("erdos", "741"), ("oeis", "12")}:
        failures.append(f"Anthropic join missed an explicit id: {shared}")
    classified = anthropic.classify_flt(
        [
            "Theorems/Thm_a.lean",
            "P2M/Sol/a.lean",
            "P2M/Util.lean",
            "Definitions/d.lean",
            "FinalCheck.lean",
            "README.md",
        ]
    )
    if (classified["theorem_files"], classified["proof_files"], classified["definition_files"]) != (1, 2, 1):
        failures.append(f"Fermat path classes were {classified}")
    if classified["other_lean_files"] != ["FinalCheck.lean"] or classified["lean_files"] != 5:
        failures.append(f"Fermat other files were {classified}")
    flashprove_paths = [
        "lean/Library/VerifiableInference/Statements.lean",
        "lean/Library/ThirdParty/ArkLib/A.lean",
        "lean/Library/ThirdParty/MathlibBackport/B.lean",
        "lean/Library/ThirdParty/BLAKE2/C.lean",
        "lean-spec/Statements/ThirdParty/Mathlib/InOrder.lean",
        "proved/FV/ThirdParty/Half.lean",
        "third_party/blake2/Blake2b.lean",
        "readable/Spec.lean",
        "client/Main.lean",
        "README.md",
    ]
    flashprove_counts = anthropic.classify_flashprove(flashprove_paths)
    expected_flashprove = {
        "lean_files": 9,
        "first_party_lean_files": 3,
        "vendored_lean_files": 6,
        "arklib_lean_files": 1,
        "mathlib_backport_lean_files": 1,
        "other_vendored_lean_files": 4,
    }
    if flashprove_counts != expected_flashprove:
        failures.append(f"FlashProve path classes were {flashprove_counts}")
    old_layout = anthropic.classify_flashprove(
        ["lean/ThirdParty/ArkLib/A.lean", "lean/VerifiableInference/Statements.lean"]
    )
    if old_layout["vendored_lean_files"] != 1 or old_layout["arklib_lean_files"] != 0:
        failures.append(f"FlashProve still classified the 0.16.0 ThirdParty prefix: {old_layout}")
    if "/lean/THEOREM.md" in anthropic.FLASHPROVE_SPARSE_PATHS:
        failures.append("FlashProve sparse paths still fetch lean/THEOREM.md")
    if anthropic.FLASHPROVE_CLAIMS_PATH != "lean-spec/CLAIMS.md":
        failures.append("FlashProve claims path is not lean-spec/CLAIMS.md")
    if anthropic.FLASHPROVE_STATEMENT_PATH != "lean/Library/VerifiableInference/Statements.lean":
        failures.append("FlashProve statement path drifted")
    credits_header = "file\twhat of it\nLibrary/Prob/Count.lean\tshared\n"
    if anthropic._credits_listed(credits_header) != 1:
        failures.append("FlashProve CREDITS-FILES.tsv header was rejected")
    credits_text = (
        "The 126 files under Library/ThirdParty/ArkLib are adapted from ArkLib. "
        "The three files under Library/ThirdParty/MathlibBackport are adapted from v4.34.0."
    )
    if anthropic._named_count(credits_text, r"The (\d+) files under Library/ThirdParty/ArkLib", "ArkLib") != 126:
        failures.append("FlashProve CREDITS.md ArkLib count was not read")
    if (
        anthropic._named_count(
            credits_text,
            r"The (three|\d+) files under Library/ThirdParty/MathlibBackport",
            "MathlibBackport",
        )
        != 3
    ):
        failures.append("FlashProve CREDITS.md MathlibBackport count was not read")
    claims = "flashProveBindsAndIsSound flashProveIsComplete flashProveHides"
    if not anthropic._headline_named(claims, "flashProveBindsAndIsSound"):
        failures.append("FlashProve claims scan missed a headline name")
    if anthropic._headline_named(claims, "sound"):
        failures.append("FlashProve claims scan treated a 0.16.0 name as present")
    statement = anthropic.flashprove_statement("0.20.0")
    for phrase in (
        "eight H100s",
        "isn't maintained",
        "not a research-mathematics result",
        "0.20.0",
    ):
        if phrase not in statement:
            failures.append(f"FlashProve statement dropped {phrase!r}")
    if "one H100" in statement or "lean/THEOREM.md" in statement:
        failures.append("FlashProve statement still describes the 0.16.0 tree")
    if atlaslib.claim_word_hits(statement) or atlaslib.claim_word_hits(anthropic.flashprove_gap_label("0.20.0")):
        failures.append("FlashProve wording uses a claim word")
    extended = anthropic.classify_flt(
        [
            "Theorems/Thm_a.lean",
            "P2M/Sol/a.lean",
            "P2M/Util.lean",
            "Definitions/d.lean",
            "FinalCheck.lean",
            "lakefile.lean",
            "verification/comparator/Challenge.lean",
            "verification/comparator/Solution.lean",
            "README.md",
        ]
    )
    readme = (
        "All 5 modules of this repository built. "
        "(`Challenge.lean` uses `sorry` by design and is not part of the package)."
    )
    label = anthropic.module_count_label(5, extended, readme)
    expected_bits = (
        "README says 5 modules, which is the 4 files under Theorems, Paper-to-Lean (P2M), and Definitions plus FinalCheck.lean.",
        "The tree has 8 .lean files.",
        "The 3 extra .lean files are lakefile.lean, verification/comparator/Challenge.lean, and verification/comparator/Solution.lean.",
        "They are not package modules.",
        "The README says Challenge.lean is not part of the package.",
    )
    for bit in expected_bits:
        if bit not in label:
            failures.append(f"module-count label hid {bit!r}: {label}")
    if "(3 more)" in label or "Paths outside" in label:
        failures.append(f"module-count label still treats FinalCheck as an extra: {label}")
    if anthropic.module_count_label(5, extended, "All 5 modules of this repository built.").endswith(
        "not part of the package."
    ):
        failures.append("module-count label invented a Challenge.lean sentence the README does not say")
    page = (ROOT / "src" / "pages" / "source" / "anthropic.astro").read_text(encoding="utf-8")
    for status in ("NOT IN COMPARATOR", "NOT FORMALIZED", "NOTED"):
        if f'case "{status}":' not in page:
            failures.append(f"Anthropic source page badge does not handle {status}")
    rows_source = (ROOT / "src" / "lib" / "rows.ts").read_text(encoding="utf-8")
    for phrase in ("Not in the comparator", "Not formalized", "Noted"):
        if phrase not in rows_source:
            failures.append(f"gap labels are missing {phrase!r}")
    if "unknown gap status" not in rows_source or "toLowerCase()" in rows_source:
        failures.append("gapPlainStatus sentence-cases an unknown status instead of failing the build")
    openai_page = (ROOT / "src" / "pages" / "source" / "openai-math.astro").read_text(encoding="utf-8")
    if "Unchecked" in openai_page or "review_status" not in openai_page:
        failures.append("OpenAI source page hard-codes the review badge")
    if "{gap.status}" in page:
        failures.append("Anthropic source page still prints the raw gap status")
    if 'id={`gap-${gap.id}`}' not in page or 'id={`kind-${release.id}`}' not in page:
        failures.append("Anthropic source page does not key gap rows or kind badges")
    if "{gap.label}." in page:
        failures.append("Anthropic source page appends a period to every gap label")
    if "quotation.source" not in page or "quotation.text" not in page:
        failures.append("Anthropic source page does not label the source of each quotation")
    if "percolation" in page.lower():
        failures.append("Anthropic source page names percolation")
    recorded = read_json(ANTHROPIC_JSON)
    try:
        assert_anthropic(recorded)
    except AtlasError as exc:
        failures.append(f"recorded Anthropic snapshot was rejected: {exc}")
    else:
        if recorded["skipped_directories"] != []:
            failures.append(f"recorded skip list is not empty: {recorded['skipped_directories']}")
        eth_release = next(item for item in recorded["releases"] if item["id"] == "eth")
        if eth_release["counts"]["lean_files"] <= 0:
            failures.append("recorded eth release is missing Lean files")
        if any("P2M files" in line for line in recorded["count_lines"]):
            failures.append("Anthropic count line still says P2M files")
        if any("Lean files (P2M)" in line for line in recorded["count_lines"]):
            failures.append("Anthropic count line still says Lean files (P2M)")
        if not any(line.endswith("Paper-to-Lean files.") for line in recorded["count_lines"]):
            failures.append("Anthropic count line dropped the Paper-to-Lean files label")
        vendored_lines = [
            line for line in recorded["count_lines"] if "vendored Lean files" in line
        ]
        if len(vendored_lines) != 1:
            failures.append(f"Anthropic vendored count lines were {vendored_lines}")
        elif "ThirdParty" not in vendored_lines[0] or "third_party/" not in vendored_lines[0]:
            failures.append(
                "Anthropic vendored count line does not name ThirdParty folders or third_party/"
            )
        recorded_ids = [item["id"] for item in recorded["releases"]]
        for release_id in ("vp-vnp", "lattices", "isp-hilbert-spaces"):
            if release_id not in recorded_ids:
                failures.append(f"recorded Anthropic snapshot is missing {release_id}")
        for line in recorded["count_lines"]:
            if atlaslib.claim_word_hits(line):
                failures.append(f"Anthropic count line uses a claim word: {line}")
        flt_release = next(item for item in recorded["releases"] if item["id"] == "fermat-last-theorem")
        if flt_release["kind_label"] != "Formalization":
            failures.append("Fermat is no longer labeled as a formalization")
        if anthropic.count_golden_disagreements(recorded):
            failures.append(
                f"recorded Anthropic snapshot was reported as moving a tripwire: "
                f"{anthropic.count_golden_disagreements(recorded)}"
            )
        if not _calls_named(assert_anthropic, "anthropic_tripwires"):
            failures.append("assert_anthropic does not use the shared tripwire helper")
        if not _calls_named(anthropic.count_golden_disagreements, "anthropic_tripwires"):
            failures.append("Anthropic count_golden_disagreements does not use the shared tripwire helper")
        grown = copy.deepcopy(recorded)
        grown_zeta = next(item for item in grown["releases"] if item["id"] == "zeta23")
        grown_zeta["counts"]["lean_files"] += 1
        grown["counts"]["lean_files"] += 1
        grown["count_lines"] = anthropic.count_lines(grown)
        grown_pins = copy.deepcopy(load_upstream_pins())
        grown_pins["anthropic"]["digest"] = anthropic.snapshot_digest(grown)
        grown_message = _atlas_error(lambda: assert_anthropic(grown, grown_pins))
        if grown_message is not None:
            failures.append(f"a derived zeta Lean total was rejected: {grown_message}")
        renamed_tag = copy.deepcopy(recorded)
        renamed_zeta = next(item for item in renamed_tag["releases"] if item["id"] == "zeta23")
        renamed_zeta["tag"]["name"] = "v9.9"
        renamed_message = _atlas_error(lambda: assert_anthropic(renamed_tag))
        if renamed_message is None or "zeta_tag" not in renamed_message:
            failures.append(f"a zeta tag name mismatch was accepted: {renamed_message}")
        tag_notes = anthropic.count_golden_disagreements(renamed_tag)
        if not any("zeta_tag" in note for note in tag_notes):
            failures.append(f"sync notes omitted the zeta tag mismatch: {tag_notes}")
        moved_zeta_pin = copy.deepcopy(recorded)
        zeta_release = next(item for item in moved_zeta_pin["releases"] if item["id"] == "zeta23")
        previous_tag = zeta_release["tag"]["name"]
        previous_commit = zeta_release["tag"]["commit"]
        zeta_release["tag"] = {"name": "v9.9", "commit": "a" * 40}
        summary = sync.anthropic_summary("b" * 40, "c" * 40, moved_zeta_pin, previous_tag, previous_commit)
        expected_tag = f"Anthropic zeta tag `{previous_tag}` → `v9.9`."
        expected_commit = f"Anthropic zeta tag commit `{previous_commit[:12]}` → `{'a' * 12}`."
        if expected_tag not in summary or expected_commit not in summary:
            failures.append(f"sync notes omitted a zeta pin move: {summary}")
        if "Anthropic formal-math `" not in summary or "Anthropic Fermat `" not in summary:
            failures.append("sync notes dropped an existing Anthropic pin move")
        blank = copy.deepcopy(recorded)
        blank_zeta = next(item for item in blank["releases"] if item["id"] == "zeta23")
        blank_zeta["tag"] = {"name": "", "commit": ""}
        blank_summary = sync.anthropic_summary("b" * 40, "c" * 40, blank, "", "")
        if "Anthropic zeta tag `(missing)` → `(missing)`." not in blank_summary:
            failures.append(f"an empty zeta tag was not marked missing: {blank_summary}")
        if "Anthropic zeta tag commit `(missing)` → `(missing)`." not in blank_summary:
            failures.append(f"an empty zeta tag commit was not marked missing: {blank_summary}")
        half_summary = sync.anthropic_summary("b" * 40, "c" * 40, moved_zeta_pin, "", "")
        if "Anthropic zeta tag `(missing)` → `v9.9`." not in half_summary:
            failures.append(f"an empty old zeta tag was not marked missing: {half_summary}")
        if f"Anthropic zeta tag commit `(missing)` → `{'a' * 12}`." not in half_summary:
            failures.append(f"an empty old zeta commit was not marked missing: {half_summary}")
        absent = copy.deepcopy(recorded)
        absent_zeta = next(item for item in absent["releases"] if item["id"] == "zeta23")
        absent_zeta["tag"] = None
        absent_summary = sync.anthropic_summary("b" * 40, "c" * 40, absent, previous_tag, previous_commit)
        if f"Anthropic zeta tag `{previous_tag}` → `(missing)`." not in absent_summary:
            failures.append(f"a missing zeta tag was not marked missing: {absent_summary}")
        if f"Anthropic zeta tag commit `{previous_commit[:12]}` → `(missing)`." not in absent_summary:
            failures.append(f"a missing zeta commit was not marked missing: {absent_summary}")
        main_source = inspect.getsource(sync.main)
        if "old_zeta_tag" not in main_source or "old_zeta_commit" not in main_source:
            failures.append("sync.py does not pass zeta pins into the sync notes")
        missing_source = copy.deepcopy(recorded)
        del missing_source["source"]
        missing_message = _atlas_error(lambda: assert_anthropic(missing_source))
        if missing_message is None or "source is missing" not in missing_message:
            failures.append(f"Anthropic with no source was accepted: {missing_message}")
        empty_walk = copy.deepcopy(recorded)
        empty_walk["releases"] = []
        empty_message = _atlas_error(lambda: assert_anthropic(empty_walk))
        if empty_message is None or "saw no releases" not in empty_message:
            failures.append(f"an empty Anthropic walk was accepted: {empty_message}")
        wrong_commit = copy.deepcopy(recorded)
        wrong_commit["source"]["commit"] = "c" * 40
        wrong_message = _atlas_error(lambda: assert_anthropic(wrong_commit))
        if wrong_message is None or "did not run" not in wrong_message:
            failures.append(f"Anthropic at another commit skipped the pin checks: {wrong_message}")
        missing_count = copy.deepcopy(recorded)
        missing_eth = next(item for item in missing_count["releases"] if item["id"] == "eth")
        missing_eth["counts"]["lean_files"] = 0
        missing_message = _atlas_error(lambda: assert_anthropic(missing_count))
        if missing_message is None or "missing Lean files" not in missing_message:
            failures.append(f"eth release with no Lean-file count was accepted: {missing_message}")
        missing_paths = copy.deepcopy(recorded)
        stripped = next(item for item in missing_paths["releases"] if item["id"] == "eth")
        stripped["statement_files"] = [
            item for item in stripped["statement_files"] if not str(item["path"]).endswith(".lean")
        ]
        path_message = _atlas_error(lambda: assert_anthropic(missing_paths))
        if path_message is None or "missing Lean files" not in path_message:
            failures.append(f"eth release with no Lean statement file was accepted: {path_message}")
        for skipped in (["notes"], ["eth"]):
            extra = copy.deepcopy(recorded)
            extra["skipped_directories"] = skipped
            extra_message = _atlas_error(lambda skipped_payload=extra: assert_anthropic(skipped_payload))
            if extra_message is None or "extra directories" not in extra_message:
                failures.append(f"eth payload with skipped {skipped} was accepted: {extra_message}")
    commit = load_upstream_pins()["anthropic"]["commit"]
    lean_href = f"https://github.com/anthropics/formal-math/blob/{commit}/eth/MainResults.lean"
    tree_href = f"https://github.com/anthropics/formal-math/tree/{commit}/eth"
    chip_row = (
        '<td data-label="Source">'
        f'<a class="chip direct-upstream" href="{lean_href}">Anthropic</a>'
        "</td>"
    )
    if atlaslib.source_chip_href(chip_row) != lean_href or not atlaslib.pinned_blob_file(lean_href, commit):
        failures.append("Anthropic source chip did not keep the Lean file")
    if atlaslib.pinned_blob_file(tree_href, commit):
        failures.append("a tree URL was accepted as a Lean file or README")
    readme_href = f"https://github.com/anthropics/formal-math/blob/{commit}/eth/README.md"
    if not atlaslib.pinned_blob_file(readme_href, commit):
        failures.append("a README blob was rejected as a source link")
    social = (ROOT / "src" / "lib" / "social.ts").read_text(encoding="utf-8")
    if (
        "source.preview.fragment" not in social
        or "source.org" not in social
        or "family.lean.status" not in social
        or "lean_files" not in social
    ):
        failures.append("social alt text does not read each catalogue")
    anthropic_preview = anthropic.anthropic_preview(
        {
            "source": {"name": "Anthropic", "org": "Anthropic"},
            "counts": {"lean_files": 61238, "releases": 3, "new_results": 2, "formalizations": 1},
        }
    )
    if "61238 Lean files from Anthropic (3 releases, 2 new results, 1 formalization)" not in anthropic_preview["fragment"]:
        failures.append(f"Anthropic preview fragment was {anthropic_preview['fragment']}")
    if atlaslib.FLT_PREVIEW_NOTE not in anthropic_preview["fragment"] or atlaslib.FLT_PREVIEW_NOTE not in anthropic_preview["detail"]:
        failures.append(f"Anthropic preview omitted the formalization note: {anthropic_preview}")
    if "\u2019" in anthropic_preview["fragment"] or "\u2019" in anthropic_preview["detail"]:
        failures.append("Anthropic preview uses a curly apostrophe")
    omitted = atlaslib.formalization_note_failures(
        "61238 Lean files from Anthropic (3 releases, 2 new results, 1 formalization)",
        "",
        "Math Release Atlas: 61238 Lean files from Anthropic.",
        "",
    )
    if not any("omits the formalization note" in item for item in omitted):
        failures.append("a preview without the formalization note was accepted")
    curly = atlaslib.FLT_PREVIEW_NOTE.replace("'", "\u2019")
    curly_note = atlaslib.formalization_note_failures(curly, curly, f"alt {curly}", curly)
    if not any("curly apostrophe" in item for item in curly_note):
        failures.append("a curly apostrophe in the formalization note was accepted")
    outside = (
        "<p>It is not the Riemann Hypothesis.</p>"
        '<section id="zeta23"><p>A lower bound on zeta zeros.</p></section>'
    )
    if not atlaslib.check_riemann_sentence(outside):
        failures.append("the Riemann Hypothesis sentence outside the zeta section was accepted")
    deleted = '<section id="zeta23"><p>It is the Riemann Hypothesis.</p></section>'
    if not atlaslib.check_riemann_sentence(deleted):
        failures.append("deleting the Riemann Hypothesis sentence was accepted")
    kept = f'<section id="zeta23"><p>{atlaslib.RIEMANN_SENTENCE}</p></section>'
    if atlaslib.check_riemann_sentence(kept):
        failures.append(f"the Riemann Hypothesis sentence was rejected: {atlaslib.check_riemann_sentence(kept)}")
    entries = [
        {
            "name": "OpenAI Math",
            "org": "OpenAI",
            "fragment": "372 result families and 719 manuscripts from the OpenAI Math catalogue",
            "tiles": [
                {"value": "372", "label": "result families"},
                {"value": "719", "label": "manuscripts"},
            ],
            "detail": "",
        },
        {
            "name": "AlphaProof Nexus",
            "org": "Google DeepMind",
            "fragment": "71 Lean files from AlphaProof Nexus, OEIS 38 of 44 in paper (PARTIAL), attempted list MATCH, per-row provenance MISSING",
            "tiles": [
                {"value": "71", "label": "Lean files"},
                {"value": "PARTIAL", "label": "OEIS 38 of 44"},
                {"value": "MATCH", "label": "attempted list"},
                {"value": "MISSING", "label": "provenance"},
            ],
            "detail": "Erdos 9, Stacks 11, AI collaborator 13",
        },
        {
            "name": "Anthropic",
            "org": "Anthropic",
            "fragment": anthropic_preview["fragment"],
            "tiles": anthropic_preview["tiles"],
            "detail": anthropic_preview["detail"],
        },
    ]
    alt = preview_alt(entries)
    if "not affiliated with OpenAI, Google DeepMind, or Anthropic." not in alt:
        failures.append(f"preview alt dropped an organization: {alt}")
    if scan_overclaims(alt, "preview"):
        failures.append("Anthropic preview alt was flagged")
    catalog = read_json(FAMILIES_JSON)
    try:
        image = og_card.render(catalog)
    except SystemExit as exc:
        failures.append(f"preview card rejected a registered source: {exc}")
    else:
        if image.size != (atlaslib.PREVIEW_WIDTH, atlaslib.PREVIEW_HEIGHT):
            failures.append(f"preview card is {image.size}")
        drawn = "\n".join(og_card.planned_text(catalog))
        if og_card.CARD_JOKE not in drawn or "statements." not in drawn:
            failures.append(f"preview card omitted its poster: {drawn}")
        share_blob = " ".join(
            f"{row['name']} {row['caption']}" for row in og_card.share_document(catalog)["rows"]
        )
        if "Anthropic" not in share_blob or "formalization" not in share_blob:
            failures.append(f"share rows omitted a source: {share_blob}")
        for banned in ("PARTIAL", "MATCH", "MISSING"):
            if banned in drawn:
                failures.append(f"preview card still shows {banned}")
    unknown = copy.deepcopy(catalog)
    unknown["sources"]["sources"].append(
        {
            "id": "example",
            "name": "Example Source",
            "org": "Example Org",
            "preview": {
                "fragment": "4 notes from Example Source",
                "tiles": [{"value": "4", "label": "notes"}],
                "detail": "",
                "bindings": [{"value": "4", "path": ["example", "notes"]}],
            },
        }
    )
    try:
        og_card.render(unknown)
    except SystemExit:
        pass
    else:
        failures.append("a source with no share model was drawn")
    return failures


def expect_error(label: str, func) -> str | None:
    try:
        func()
    except AtlasError:
        return None
    return f"self-test did not fail: {label}"


def self_test() -> list[str]:
    failures: list[str] = []
    sample = plainify(
        "Dirichlet <i>L</i>-function $`\\zeta(s)`$ in $`\\Re s\\gt 7/8`$, "
        "and SL<sub><i>n</i></sub>."
    )
    if sample != "Dirichlet L-function ζ(s) in Re s > 7/8, and SLₙ.":
        failures.append(f"plainify returned {sample!r}")
    title = plainify(r"$`\mathsf L=\mathsf{RL}=\mathsf{BPL}`$").rstrip(".")
    if title != "L=RL=BPL":
        failures.append(f"math title returned {title!r}")
    if parse_slug_date("Example-September-23-2026") != "2026-09-23":
        failures.append("month date parse failed")
    if parse_slug_date("Tangent-flow-uniqueness-2026-09-24") != "2026-09-24":
        failures.append("iso date parse failed")
    contents = """
**010. Parentheses.** A filling bound.

</td>
</tr>
<td>

&emsp;[Sharp integral fillings in CAT(0) spaces](preprints/Sharp-integral-fillings-in-CAT(0)-spaces-September-23-2026/paper.pdf)

Abstract with ABSTRACT-MARKER that must stay out of the summary.
"""
    parsed = parse_contents(contents)
    if len(parsed) != 1 or parsed[0]["manuscripts"][0]["slug"].endswith("2026") is False:
        failures.append("CAT(0) manuscript link was not parsed")
    slug = parsed[0]["manuscripts"][0]["slug"]
    if "CAT(0)" not in slug:
        failures.append(f"slug lost parentheses: {slug}")
    if "ABSTRACT-MARKER" in parsed[0]["upstream_summary"]:
        failures.append("summary included the manuscript abstract")
    for text in REQUIRED_CAUTIONS.values():
        if scan_overclaims(text, "caution"):
            failures.append(f"caution was flagged: {text}")
    for family_id in ("003", "376", "384"):
        extended = REQUIRED_CAUTIONS[family_id].rstrip(".") + " and it is solved."
        if not scan_overclaims(extended, "caution"):
            failures.append(f"extended caution was not flagged: {extended}")
    for family_id in ("382", "383", "384", "385", "386", "387"):
        if family_id not in REQUIRED_CAUTIONS:
            failures.append(f"required caution {family_id} is missing")
        elif not REQUIRED_CAUTIONS[family_id].startswith("Manuscripts claim "):
            failures.append(f"required caution {family_id} does not use the manuscripts-claim framing")
    # Phrases the sentence check rejected on main at 32c16fa2. Nothing here may pass.
    main_flagged = (
        "The Riemann Hypothesis is solved.",
        "The Riemann Hypothesis is not solved.",
        "This is not a proof of the Riemann Hypothesis.",
        "Never mind the skeptics; Navier-Stokes is cracked.",
        "RH proved.",
        "We resolved the Clay problem.",
        "The Millennium problem is settled.",
        "Navier–Stokes has been solved.",
        "proving the quasi-Riemann hypothesis.",
        "It is not a small result: the Riemann Hypothesis is solved.",
        "SOLVED the riemann hypothesis.",
        "Navier Stokes cracked.",
        "The Riemann\nHypothesis is solved.",
        "The Riemann Hypothesis is proven.",
        "There is a proof for the Riemann Hypothesis.",
        "We disprove Navier-Stokes.",
        "This disproves the Clay problem.",
        "The Millennium problem was disproved.",
        "RH is established.",
        "This establishes the Riemann Hypothesis.",
        "A solution to the Riemann Hypothesis.",
        "A solution of Navier-Stokes.",
        "R.H. is solved.",
        "The R.H. is proven.",
        "This is not a solution of the Riemann Hypothesis.",
        "Riemann's hypothesis is confirmed.",
        "Riemann's hypothesis is disproven.",
        "The Riemann Hypothesis was disproven.",
        "RH: proof complete.",
        "RH: proof complete",
        "We solved the Navier-Stokes equations.",
        "Navier-Stokes smoothness is proven.",
        "Global regularity of the Navier-Stokes equations is proven.",
        "Navier-Stokes blow-up is settled.",
        "The scheme proves a Navier-Stokes regularity estimate.",
        "RH is true.",
        "RH holds.",
        "The Riemann Hypothesis is now a theorem.",
        "We verify RH.",
        "RH follows.",
        "Our Navier–Stokes solver proves global regularity.",
        "We prove Navier–Stokes energy inequality implies global regularity.",
        "Navier–Stokes bounds settle the regularity question.",
        "The Riemann-Hypothesis is solved.",
        "Millennium-problem solved.",
        "We won the Clay prize.",
        "We show RH.",
        "We demonstrate the Riemann Hypothesis.",
        "RH is a theorem.",
        "RH is correct.",
        "RH has been shown.",
        "Navier–Stokes estimates prove blow up",
        "Navier–Stokes estimates prove blow–up",
        "We obtain RH",
        "We obtained the Riemann Hypothesis.",
        "We are obtaining RH.",
        "Riemann hypothesis: done",
        "Global smooth solutions of Navier-Stokes are proven.",
        "We solved Navier–Stokes flows.",
        "Navier–Stokes flows are solved.",
        "This settles Navier–Stokes flows.",
        "We prove Navier–Stokes flows exist globally.",
        "We crack Navier–Stokes flows.",
        "Navier–Stokes flows: proof complete.",
        "Navier–Stokes energy bounds for smooth data are proven and solve the problem.",
        "Navier–Stokes flows show turbulence",
        "We prove a Navier-Stokes energy inequality for smooth data.",
    )
    flagged = [
        *main_flagged,
        "A resolution of RH.",
        "Navier–Stokes: the proof.",
        "Navier–Stokes solution.",
        "We finish the Millennium problem.",
        "complete proof of RH",
        "RH: a complete proof.",
        "Navier–Stokes: a complete proof.",
        "A complete proof of the Millennium problem.",
        "A complete proof of the Clay problem.",
        "Navier–Stokes estimates: complete proof.",
        "Navier–Stokes solution: complete",
        "a full solution to RH",
        "the RH proof is complete",
        "RH proof.",
        "Proof: RH.",
        "Solution to RH.",
        "Solutions to RH.",
        "RH's proof.",
        "Our solution to RH.",
        "Complete solution of Navier–Stokes.",
        "Navier–Stokes solution is complete.",
        "Navier–Stokes global regularity: solution.",
        "A proof of the long-open conjecture known as the Riemann Hypothesis.",
        "A numerical proof of RH.",
        "Weak solution of the Riemann hypothesis.",
        "A disproof of RH.",
        "The lemma proof of RH.",
        "An approximate solution of the Clay problem.",
        "Strong solution of the Millennium problem.",
        "A solution to NavierStokes.",
        "RH disproof.",
        "RH disproofs.",
        "RH: proof scheme.",
        "proof of the R H",
        "A solution, long sought by many, to Navier–Stokes.",
        "NavierStokes solution",
        "A numerical proof of Navier–Stokes global regularity.",
        "Weak solutions of Navier–Stokes exist globally and are smooth.",
        "Weak solutions of Navier–Stokes: global regularity and smoothness.",
        "A numerical solution of Navier–Stokes gives a counterproof of blow-up.",
        "Numerical solution of the Navier–Stokes existence and smoothness problem.",
        "A weak solution of Navier–Stokes well-posedness.",
        "A numerical disproof of Navier–Stokes.",
        "Navier–Stokes numerical proof of the conjecture.",
        "Numerical solution of the Navier–Stokes problem.",
        "Numerical solution of Navier–Stokes is foolproof of the calculation.",
    ]
    review_ns = "Navier\u2013Stokes"
    review_flagged = [
        f"Weak solutions of {review_ns} are globally regular.",
        f"A weak solution of {review_ns} exists for all time.",
        f"Weak solutions of {review_ns} never develop singularities.",
        f"A weak solution of the {review_ns} question.",
        f"A Leray solution of {review_ns} exists globally.",
        f"Weak solutions of {review_ns} stay regular forever.",
        f"Weak solutions of {review_ns} have no singularities.",
        f"Weak solutions of {review_ns} are singularity-free.",
        f"Weak solutions of {review_ns} do not break down.",
        f"Weak solutions of {review_ns} are analytic for all time.",
        f"Weak solutions of {review_ns} persist for all time.",
        f"A weak solution of the {review_ns} challenge.",
        f"A weak solution of the {review_ns} prize.",
        f"A weak solution of the {review_ns} puzzle.",
        f"A weak solution of the {review_ns} riddle.",
        f"A weak solution of the {review_ns} open question.",
    ]
    review_flagged.extend(
        phrase.replace("\u2013", separator)
        for phrase in list(review_flagged)
        for separator in ("\u2011", "\u2014", "", "\uff0d")
    )
    flagged.extend(review_flagged)
    for text in main_flagged:
        if not scan_overclaims(text, "main"):
            failures.append(f"main phrase was not flagged: {text}")
    for text in flagged:
        if not scan_overclaims(text, "sample"):
            failures.append(f"overclaim was not flagged: {text}")
    allowed_sentence = "The Riemann Hypothesis is solved."
    if scan_overclaims(allowed_sentence, "sample", extra_allowed={allowed_sentence}):
        failures.append("exact allowlisted sentence was flagged")
    if not scan_overclaims(allowed_sentence.rstrip(".") + " today.", "sample", extra_allowed={allowed_sentence}):
        failures.append("near-copy of an allowlisted sentence was not flagged")
    allowed = [
        "This is not the Riemann Hypothesis.",
        "The Riemann Hypothesis remains open.",
        "The Riemann Hypothesis is unsolved.",
        "The Riemann Hypothesis is unproven.",
        "R.H. remains open.",
        "A linear system was solved.",
        "The lemma is proven.",
        "We prove a Navier-Stokes energy inequality.",
        "We prove a Navier–Stokes energy inequality.",
        "Navier–Stokes energy inequality.",
        "The scheme proves a Navier-Stokes approximation.",
        "Our Navier–Stokes solver proves an energy inequality.",
        "The lemma is a theorem.",
        "We show a bound.",
        "Navier–Stokes energy inequality for smooth data.",
        "Navier–Stokes energy inequality",
        "A complete proof of the lemma.",
        "A resolution of the linear system.",
        "A Navier–Stokes solution scheme",
        "numerical solution of Navier–Stokes",
        "The Navier–Stokes solution operator is bounded",
        "Weak solutions of Navier–Stokes",
        "Leray solutions of the Navier–Stokes equations",
        "A proof assistant checked the RH-type estimate.",
        "Proof of the lemma uses the Navier–Stokes energy inequality.",
        "mild solutions of Navier–Stokes",
        "strong solution of the Navier-Stokes equations",
        "approximate solution of Navier–Stokes",
    ]
    for text in allowed:
        if scan_overclaims(text, "sample"):
            failures.append(f"allowed sentence was flagged: {text}")
    if len(main_flagged) != 67:
        failures.append(f"main phrase list has {len(main_flagged)} entries")
    if len(allowed) != 28:
        failures.append(f"must-pass phrase list has {len(allowed)} entries")

    def why_overclaim(text: str) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "362.yaml"
            path.write_text(
                yaml.safe_dump(
                    {
                        "id": "362",
                        "lenses": [
                            {
                                "tag": "plasma-kinetic",
                                "why": text,
                                "source": "A neutral source string for the regression.",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            validate_curated_file(path, yaml.safe_load(path.read_text(encoding="utf-8")))

    for text in flagged:
        message = expect_error(f"why overclaim {text}", lambda text=text: why_overclaim(text))
        if message:
            failures.append(message)
    hidden = "".join(chr(code) for code in (102, 117, 115, 105, 111, 110))
    device = "".join(chr(code) for code in (115, 117, 112, 101, 114, 99, 111, 110, 100, 117, 99, 116, 111, 114))
    generated = (
        hidden,
        hidden + "s",
        device,
        device + "s",
        device[:-2] + "ing",
        device + "2223",
        f"{device}-2223",
        f"tc-{device}-2223",
        device[:5] + "-" + device[5:],
    )
    for sample in generated:
        if not denylist_hit(sample):
            failures.append("denylist token was not flagged")
    if denylist_hit("advection-diffusion equation"):
        failures.append("a neighboring token matched the denylist")
    stem = "".join(chr(code) for code in (102, 117, 115, 105, 111, 110))
    after_many = "".join(chr(code) for code in (99, 97, 116, 101, 103, 111, 114, 105, 101, 115))
    after_one = "".join(chr(code) for code in (99, 97, 116, 101, 103, 111, 114, 121))
    before = "".join(chr(code) for code in (99, 111, 110, 110, 101, 115))
    warm = "".join(chr(code) for code in (114, 111, 111, 109))
    degree = "".join(
        chr(code)
        for code in (116, 101, 109, 112, 101, 114, 97, 116, 117, 114, 101)
    )
    short = "".join(chr(code) for code in (116, 101, 109, 112))
    compact = "".join(chr(code) for code in (108, 107))
    power = "".join(chr(code) for code in (112, 111, 119, 101, 114))
    allowed_phrases = (
        f"{stem} {after_many}",
        f"{stem} {after_one}",
        f"{before} {stem}",
        f"{stem}-{after_many}",
        f"{before}-{stem}",
        f"{stem}{after_many}",
    )
    for phrase in allowed_phrases:
        if denylist_hit(phrase):
            failures.append("a math compound containing the stem was flagged")
    denied_phrases = (
        f"{warm}-{degree}",
        f"{warm} {degree}",
        f"{warm}{degree}",
        f"{warm}-{short}",
        f"{warm} {short}",
        f"{warm}{short}",
        f"{compact}-99",
        f"{compact}99",
        f"{before} {stem} {power}",
        stem,
    )
    for phrase in denied_phrases:
        if not denylist_hit(phrase):
            failures.append("a denylist compound was not flagged")
    upstream_sentence = (
        "Proves that every Dirichlet L-function is zero-free in Re s > 7/8, "
        "resolving the quasi-Riemann hypothesis."
    )
    if not scan_overclaims(upstream_sentence, "upstream"):
        failures.append("an upstream-style claim sentence was not flagged")
    quoted = (
        f'<blockquote data-upstream="summary">{upstream_sentence}</blockquote>'
        "<p>The lemma is proven.</p>"
    )
    if not scan_overclaims(quoted, "page"):
        failures.append("an upstream quotation that is not a title was not flagged")
    # Rendered result of a template expression {"RH is " + "pro" + "ven."}.
    rendered_claim = '<p data-upstream="summary">RH is proven.</p>'
    if not scan_overclaims(rendered_claim, "template"):
        failures.append("a template-built claim inside an upstream element was not flagged")
    if not scan_overclaims(exempt_upstream_text(rendered_claim, {"The Riemann Hypothesis", "001"}), "template"):
        failures.append("a template-built claim was treated as an upstream title")
    exact_title = '<h1 data-upstream="title">RH is proven.</h1>'
    if scan_overclaims(exempt_upstream_text(exact_title, {"RH is proven.", "001"}), "template"):
        failures.append("an exact upstream title was flagged")
    exact_summary = (
        "Proves that every Dirichlet L-function is zero-free in Re s > 7/8, "
        "resolving the quasi-Riemann hypothesis."
    )
    summary_html = f'<blockquote data-upstream="summary">{exact_summary}</blockquote>'
    if scan_overclaims(exempt_upstream_text(summary_html, {exact_summary, "003"}), "template"):
        failures.append("an exact upstream summary was flagged")
    wrapped_img = (
        f'<blockquote data-upstream="summary"><img alt="RH is proven.">{exact_summary}</blockquote>'
    )
    exempted_img = exempt_upstream_text(wrapped_img, {exact_summary, "003"})
    if 'alt="RH is proven."' not in exempted_img or "Dirichlet" in exempted_img:
        failures.append("exemption blanked an image alt or left summary text")
    if not scan_overclaims(exempted_img, "template"):
        failures.append("an image alt inside an exempt summary was not flagged")
    wrapped_span = (
        '<blockquote data-upstream="summary">'
        f'<span title="RH is proven.">{exact_summary}</span></blockquote>'
    )
    exempted_span = exempt_upstream_text(wrapped_span, {exact_summary, "003"})
    if 'title="RH is proven."' not in exempted_span or "Dirichlet" in exempted_span:
        failures.append("exemption blanked a descendant title or left summary text")
    if not scan_overclaims(exempted_span, "template"):
        failures.append("a title attribute inside an exempt summary was not flagged")
    titled_summary = (
        f'<blockquote data-upstream="summary" title="RH is proven.">{exact_summary}</blockquote>'
    )
    exempted_title = exempt_upstream_text(titled_summary, {exact_summary, "003"})
    if 'title="RH is proven."' not in exempted_title or "Dirichlet" in exempted_title:
        failures.append("exemption blanked a title on the summary element or left summary text")
    if not scan_overclaims(exempted_title, "template"):
        failures.append("a title on an exempt summary element was not flagged")
    commented_summary = (
        f'<blockquote data-upstream="summary">{exact_summary}<!-- RH is proven. --></blockquote>'
    )
    exempted_comment = exempt_upstream_text(commented_summary, {exact_summary, "003"})
    if "<!-- RH is proven. -->" not in exempted_comment or "Dirichlet" in exempted_comment:
        failures.append("exemption dropped an HTML comment or left summary text")
    if not scan_overclaims(exempted_comment, "template"):
        failures.append("an HTML comment inside an exempt summary was not flagged")
    manuscript_title = "The Quasi-Riemann Hypothesis (alternate 11/12 proof)"
    manuscript_html = f'<a data-upstream="manuscript">{manuscript_title}</a>'
    if scan_overclaims(exempt_upstream_text(manuscript_html, {manuscript_title, "003"}), "template"):
        failures.append("an exact manuscript title was flagged")
    authored_claim = "<p>RH: proof complete.</p>"
    if not scan_overclaims(strip_upstream_quotes(authored_claim), "page"):
        failures.append("an authored claim in HTML was not flagged")
    marked = f'<h1 data-upstream="title">{stem}</h1><p>Hello.</p>'
    if not denylist_hit(marked):
        failures.append("a denylist token inside an upstream quotation was ignored")
    if not denylist_hit(strip_upstream_quotes(f"<p>{warm}-{degree}</p>")):
        failures.append("an authored denylist compound in HTML was not flagged")
    for attribute in (
        '<img alt="RH is solved">',
        '<a title="The Riemann Hypothesis is solved">x</a>',
        '<meta name="description" content="RH: proof complete">',
        '<span aria-label="We show RH">x</span>',
        "<input placeholder='RH is correct'>",
        "<img alt=RH-is-solved>",
        '<p aria-description="We obtain RH">x</p>',
        '<span data-note="Riemann hypothesis: done">x</span>',
    ):
        if not scan_overclaims(attribute, "attribute"):
            failures.append(f"a claim in an HTML attribute was not flagged: {attribute}")
    catalogue_attr = '<tr data-title="The Riemann Hypothesis is solved."><td>The lemma is proven.</td></tr>'
    if not scan_overclaims(catalogue_attr, "attribute"):
        failures.append("a claim in a data-title attribute was not flagged")
    graph_attr = '<svg data-title="The Riemann Hypothesis is proven."></svg>'
    if not scan_overclaims(graph_attr, "graph"):
        failures.append("a graph data-title claim was not flagged")
    exact_title = "The Riemann Hypothesis is proven."
    own_row = f'<tr id="f-001" data-title="{exact_title}"><td>The lemma is proven.</td></tr>'
    if scan_overclaims(exempt_index_rows(own_row, [{"id": "001", "title": exact_title}]), "row"):
        failures.append("an exact upstream title on its own row was flagged")
    forged_row = f'<tr id="f-002" data-title="{exact_title}"><td>The lemma is proven.</td></tr>'
    if not scan_overclaims(exempt_index_rows(forged_row, [{"id": "002", "title": "A different title"}]), "row"):
        failures.append("a forged data-title on another row was not flagged")
    sort_attr = '<th data-sort="title">Result</th>'
    if scan_overclaims(sort_attr, "attribute"):
        failures.append("a data-sort value was flagged")
    soft = chr(0x00AD)
    hidden_char = chr(0x200B)
    if not scan_overclaims(f"R{hidden_char}H is solved.", "normalized"):
        failures.append("a zero-width character hid a claim")
    if not scan_overclaims(f"Riem{soft}ann Hypothesis is solved.", "normalized"):
        failures.append("a soft hyphen hid a claim")
    fullwidth = f"{chr(0xFF32)}{chr(0xFF28)} is solved."
    if not scan_overclaims(fullwidth, "normalized"):
        failures.append("a compatibility character hid a claim")
    if not denylist_hit(stem[:3] + hidden_char + stem[3:]):
        failures.append("a zero-width character hid a denylist token")
    if not denylist_hit(stem[:3] + soft + stem[3:]):
        failures.append("a soft hyphen hid a denylist token")
    failures.extend(alphaproof_self_test())
    empty_period = formalpapers._count_period(["README.md", "LICENSE"])
    if empty_period != {"papers": 0, "papers_with_lean": 0, "lean_files": 0}:
        failures.append(f"an empty Formal Papers period counted as {empty_period}")
    lean_without_paper = formalpapers._count_period(["README.md", "Scratch.lean"])
    if lean_without_paper["papers"] != 0 or lean_without_paper["lean_files"] != 1:
        failures.append(f"a Formal Papers tree with Lean and no papers counted as {lean_without_paper}")
    failures.extend(anthropic_self_test())
    failures.extend(git_fetch_retry_self_test())
    failures.extend(ancestry_self_test())

    def missing_source() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "362.yaml"
            path.write_text(
                yaml.safe_dump(
                    {
                        "id": "362",
                        "lenses": [{"tag": "plasma-kinetic", "why": "A kinetic model."}],
                    }
                ),
                encoding="utf-8",
            )
            validate_curated_file(path, yaml.safe_load(path.read_text(encoding="utf-8")))

    def solved_curated() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "003.yaml"
            path.write_text(
                yaml.safe_dump(
                    {
                        "id": "003",
                        "lenses": [
                            {
                                "tag": "computation-hardness",
                                "why": "The Riemann Hypothesis is solved.",
                                "source": "no",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            validate_curated_file(path, yaml.safe_load(path.read_text(encoding="utf-8")))

    def negated_curated() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "003.yaml"
            path.write_text(
                yaml.safe_dump(
                    {
                        "id": "003",
                        "lenses": [
                            {
                                "tag": "computation-hardness",
                                "why": "This is not a proof of the Riemann Hypothesis.",
                                "source": "no",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            validate_curated_file(path, yaml.safe_load(path.read_text(encoding="utf-8")))

    def bad_evidence_url() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "362.yaml"
            path.write_text(
                yaml.safe_dump(
                    {
                        "id": "362",
                        "lenses": [
                            {
                                "tag": "plasma-kinetic",
                                "why": "A kinetic model.",
                                "source": "Upstream family summary for 362.",
                            }
                        ],
                        "community": {
                            "status": "claimed",
                            "evidence": [
                                {
                                    "url": "notes/local.md",
                                    "date": "2026-10-08",
                                    "note": "A short note.",
                                }
                            ],
                        },
                    }
                ),
                encoding="utf-8",
            )
            validate_curated_file(path, yaml.safe_load(path.read_text(encoding="utf-8")))

    def ordinary_solved() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "362.yaml"
            path.write_text(
                yaml.safe_dump(
                    {
                        "id": "362",
                        "lenses": [
                            {
                                "tag": "plasma-kinetic",
                                "why": "A linear system was solved.",
                                "source": "Upstream family summary for 362.",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            validate_curated_file(path, yaml.safe_load(path.read_text(encoding="utf-8")))

    message = expect_error("missing source", missing_source)
    if message:
        failures.append(message)

    pinned = "a" * 40

    def catalogue_lens_missing_why() -> None:
        parse_catalogue_lens(
            {
                "tag": "number-theory",
                "why": " ",
                "source": f"https://example.com/{pinned}",
            },
            "catalogue lens",
            pinned,
        )

    def catalogue_lens_missing_source() -> None:
        parse_catalogue_lens(
            {
                "tag": "number-theory",
                "why": "The deposited file names a number.",
                "source": " ",
            },
            "catalogue lens",
            pinned,
        )

    def catalogue_lens_unpinned_source() -> None:
        parse_catalogue_lens(
            {
                "tag": "number-theory",
                "why": "The deposited file names a number.",
                "source": "https://example.com/file",
            },
            "catalogue lens",
            pinned,
        )

    for label, func in (
        ("catalogue lens missing why", catalogue_lens_missing_why),
        ("catalogue lens missing source", catalogue_lens_missing_source),
        ("catalogue lens unpinned source", catalogue_lens_unpinned_source),
    ):
        message = expect_error(label, func)
        if message:
            failures.append(message)

    record_url = f"https://example.com/{pinned}/file.lean"

    def catalogue_lens_record_url_mismatch() -> None:
        parse_catalogue_lens(
            {
                "tag": "algebraic-geometry",
                "why": "The deposited file states a prime spectrum.",
                "source": f"https://example.com/{pinned}/other.lean",
            },
            "catalogue lens",
            pinned,
            record_url=record_url,
        )

    message = expect_error("catalogue lens record url", catalogue_lens_record_url_mismatch)
    if message:
        failures.append(message)
    try:
        matched = parse_catalogue_lens(
            {
                "tag": "algebraic-geometry",
                "why": "The deposited file states a prime spectrum.",
                "source": record_url,
            },
            "catalogue lens",
            pinned,
            record_url=record_url,
        )
    except AtlasError as exc:
        failures.append(f"catalogue lens record url match rejected: {exc}")
        matched = None
    if matched is not None and matched["source"] != record_url:
        failures.append("catalogue lens record url match changed the source")

    own = "a" * 40
    foreign = "b" * 40
    pinned_href = f"https://github.com/openai/math/blob/{own}/overview.tex#L12"
    if _href_is_pinned(pinned_href, foreign):
        failures.append("a foreign commit counts as a pin")
    if not _href_is_pinned(pinned_href, own):
        failures.append("the source commit does not count as a pin")
    if _href_is_pinned("https://arxiv.org/abs/2608.13637", own):
        failures.append("an unversioned arXiv link counts as pinned")
    if not _href_is_pinned("https://arxiv.org/abs/2608.13637v1", own):
        failures.append("an arXiv v1 link does not count as pinned")
    if _href_is_pinned("Upstream family 090 summary", own):
        failures.append("prose counts as a pinned link")
    message = expect_error("curated solved", solved_curated)
    if message:
        failures.append(message)
    message = expect_error("curated negated proof", negated_curated)
    if message:
        failures.append(message)
    def status_without_evidence() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "362.yaml"
            path.write_text(
                yaml.safe_dump(
                    {
                        "id": "362",
                        "community": {"status": "independently-checked", "evidence": []},
                    }
                ),
                encoding="utf-8",
            )
            validate_curated_file(path, yaml.safe_load(path.read_text(encoding="utf-8")))

    def status_with_evidence() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "362.yaml"
            path.write_text(
                yaml.safe_dump(
                    {
                        "id": "362",
                        "community": {
                            "status": "disputed",
                            "evidence": [
                                {
                                    "url": "https://example.com/note",
                                    "date": "2026-10-08",
                                    "note": "A short neutral note about the family.",
                                }
                            ],
                            "history": [
                                {
                                    "status": "community-checking",
                                    "date": "2026-10-01",
                                    "note": "An earlier short note.",
                                    "url": "https://example.com/earlier",
                                }
                            ],
                        },
                    }
                ),
                encoding="utf-8",
            )
            validate_curated_file(path, yaml.safe_load(path.read_text(encoding="utf-8")))

    def history_without_url() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "362.yaml"
            path.write_text(
                yaml.safe_dump(
                    {
                        "id": "362",
                        "community": {
                            "status": "claimed",
                            "history": [
                                {
                                    "status": "retracted",
                                    "date": "2026-10-08",
                                    "note": "A short neutral note.",
                                }
                            ],
                        },
                    }
                ),
                encoding="utf-8",
            )
            validate_curated_file(path, yaml.safe_load(path.read_text(encoding="utf-8")))

    message = expect_error("evidence url", bad_evidence_url)
    if message:
        failures.append(message)
    message = expect_error("status without evidence", status_without_evidence)
    if message:
        failures.append(message)
    def hostile_note() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "362.yaml"
            path.write_text(
                yaml.safe_dump(
                    {
                        "id": "362",
                        "community": {
                            "status": "claimed",
                            "evidence": [
                                {
                                    "url": "https://example.com/note",
                                    "date": "2026-10-08",
                                    "note": "This paper is garbage and the authors are frauds.",
                                }
                            ],
                        },
                    }
                ),
                encoding="utf-8",
            )
            validate_curated_file(path, yaml.safe_load(path.read_text(encoding="utf-8")))

    def quoted_evidence_url() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "362.yaml"
            path.write_text(
                yaml.safe_dump(
                    {
                        "id": "362",
                        "community": {
                            "status": "claimed",
                            "evidence": [
                                {
                                    "url": 'https://example.com/a"b',
                                    "date": "2026-10-08",
                                    "note": "A short note.",
                                }
                            ],
                        },
                    }
                ),
                encoding="utf-8",
            )
            validate_curated_file(path, yaml.safe_load(path.read_text(encoding="utf-8")))

    message = expect_error("history without url", history_without_url)
    if message:
        failures.append(message)
    def curated_note(note: str) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "362.yaml"
            path.write_text(
                yaml.safe_dump(
                    {
                        "id": "362",
                        "community": {
                            "status": "claimed",
                            "evidence": [
                                {
                                    "url": "https://example.com/note",
                                    "date": "2026-10-08",
                                    "note": note,
                                }
                            ],
                        },
                    }
                ),
                encoding="utf-8",
            )
            validate_curated_file(path, yaml.safe_load(path.read_text(encoding="utf-8")))

    hostile_notes = (
        "The authors are liars.",
        "The argument is bogus.",
        "This is a crackpot note.",
        "The text was plagiarized.",
        "The note alleges plagiarism.",
        "The draft is junk.",
        "The speaker is a quack.",
        "The speaker is a charlatan.",
        "The authors cheat.",
        "The authors cheated.",
        "The note is dishonest.",
        "The claim is a sham.",
        "The note calls it junk-science.",
        "The note calls it sham-proof.",
        "The note calls it garbage-tier.",
        "The note calls it crack-pot.",
        "The note says crack pot.",
        "The author is a fraudster.",
        "The argument is fraudulent.",
        "The note shows dishonesty.",
        "The author is plagiarizing.",
        "The draft is junky.",
    )
    for sample in hostile_notes:
        message = expect_error(f"hostile note {sample}", lambda sample=sample: curated_note(sample))
        if message:
            failures.append(message)
    for sample in (
        "garbage collection",
        "fraud-detection",
        "fake-free",
        "scheme",
        "shampoo",
        "junction",
        "cheatsheet",
        "quackery",
        "cheat-sheet",
        "plagiarism-check",
        "junkers",
        "fraud detection",
        "sham pooled",
    ):
        try:
            curated_note(f"The method uses {sample}.")
        except AtlasError as exc:
            failures.append(f"a technical compound was rejected: {sample}: {exc}")
    message = expect_error("hostile note", hostile_note)
    if message:
        failures.append(message)
    message = expect_error("quoted evidence url", quoted_evidence_url)
    if message:
        failures.append(message)
    approval_error = approval_self_test()
    if approval_error:
        failures.append(approval_error)
    try:
        ordinary_solved()
        status_with_evidence()
    except AtlasError as exc:
        failures.append(f"a valid curated note was rejected: {exc}")
    cite_error = citation_self_test()
    if cite_error:
        failures.append(cite_error)
    failures.extend(atlaslib.graph_canvas_self_test())
    merge_error = merge_status_self_test()
    if merge_error:
        failures.append(merge_error)
    race_error = citation_map_race_self_test()
    if race_error:
        failures.append(race_error)
    lens_pin_error = lens_pin_self_test()
    if lens_pin_error:
        failures.append(lens_pin_error)
    pin_error = pin_derivation_self_test()
    if pin_error:
        failures.append(pin_error)
    if not CURATED_DIR.is_dir():
        failures.append("curated directory is missing")
    failures.extend(preview_self_test())
    failures.extend(spacing_self_test())
    failures.extend(lead_and_badge_self_test())
    failures.extend(og_card.poster_self_test())
    failures.extend(aac_self_test())
    watch = read_json(CLAIMS_WATCH_JSON)
    families = read_json(FAMILIES_JSON)
    failures.extend(claims_watch_failures(watch, families))
    counted = copy.deepcopy(watch)
    counted["counted_as_result"] = True
    if not claims_watch_failures(counted, families):
        failures.append("a claims-watch entry counted as a result was accepted")
    settled = copy.deepcopy(watch)
    settled["status"] = "result"
    if not claims_watch_failures(settled, families):
        failures.append("a claims-watch entry with a result status was accepted")
    return failures


def spacing_self_test() -> list[str]:
    """A run-together snapshot intro fails. The spaced sentence passes."""
    failures: list[str] = []
    phrase = (
        "Formalization scope: Partial progress. Generated 2026-10-09 from fd4aeeb2ee4f. "
        "Overview PDF · Manuscript map · Citation graph"
    )
    bad = (
        '<p class="provenance">Formalization scope: Partial progress.Generated 2026-10-09 from'
        '<a href="https://example.test/commit"><code>fd4aeeb2ee4f</code></a>.'
        '<a href="https://example.test/overview">Overview PDF</a>·'
        '<a href="https://example.test/contents">Manuscript map</a>·'
        '<a href="https://example.test/graph">Citation graph</a></p>'
    )
    good = (
        '<p class="provenance">Formalization scope: Partial progress. Generated 2026-10-09 from '
        '<a href="https://example.test/commit"><code>fd4aeeb2ee4f</code></a>. '
        '<a href="https://example.test/overview">Overview PDF</a> · '
        '<a href="https://example.test/contents">Manuscript map</a> · '
        '<a href="https://example.test/graph">Citation graph</a></p>'
    )
    if not atlaslib.missing_spaced_phrases(bad, [phrase]):
        failures.append("run-together snapshot intro was accepted")
    if atlaslib.missing_spaced_phrases(good, [phrase]):
        failures.append("spaced snapshot intro was rejected")
    glued_links = (
        "<p><a>AlphaProof Nexus counts and scope notes</a>·"
        "<a>Anthropic releases</a>·<a>Cross-source problem ids</a></p>"
    )
    spaced_links = (
        "<p><a>AlphaProof Nexus counts and scope notes</a> · "
        "<a>Anthropic releases</a> · <a>Cross-source problem ids</a></p>"
    )
    link_phrase = "AlphaProof Nexus counts and scope notes · Anthropic releases · Cross-source problem ids"
    if not atlaslib.missing_spaced_phrases(glued_links, [link_phrase]):
        failures.append("run-together source links were accepted")
    if atlaslib.missing_spaced_phrases(spaced_links, [link_phrase]):
        failures.append("spaced source links were rejected")
    return failures


def lead_and_badge_self_test() -> list[str]:
    """A glued source lead fails. A decimal inside a lead does not. A bare badge fails."""
    failures: list[str] = []
    glued = (
        '<p class="summary-lead">root PaperLib.lean file.5 further Lean files '
        "sit under scripts/.Some results depend on tagged axioms.</p>"
    )
    spaced = (
        '<p class="summary-lead">root PaperLib.lean file. 5 further Lean files '
        "sit under scripts/. Some results depend on tagged axioms. "
        "Schiller, arXiv 2611.37492, says the note is not a certification.</p>"
    )
    other_glued = '<p class="summary-lead">The repository moved.18 constructions remain.</p>'
    other_spaced = '<p class="summary-lead">The repository moved. 18 constructions remain.</p>'
    reported = atlaslib.source_lead_spacing_failures(
        [
            ("formal-papers", glued),
            ("independent", spaced),
            ("openai-math", other_glued),
            ("alphaevolve", other_spaced),
        ]
    )
    if not any(item.startswith("formal-papers source lead") for item in reported):
        failures.append(f"a glued formal-papers lead was accepted: {reported}")
    if not any(item.startswith("openai-math source lead") for item in reported):
        failures.append(f"a glued source lead was accepted: {reported}")
    if any(item.startswith("independent source lead") or item.startswith("alphaevolve source lead") for item in reported):
        failures.append(f"a spaced source lead was rejected: {reported}")
    missing = atlaslib.source_lead_spacing_failures(
        [
            ("formal-papers", "<p>no lead</p>"),
            ("independent", "<p>no lead</p>"),
            ("anthropic", "<p>no lead</p>"),
        ]
    )
    if sum("missing its summary lead" in item for item in missing) != 3:
        failures.append(f"a missing summary lead was accepted: {missing}")
    if atlaslib.source_lead_spacing_failures([]) == []:
        failures.append("an empty source-lead check was accepted")
    badge = atlaslib.INDEPENDENT_BADGE_TEXT
    caveat = atlaslib.INDEPENDENT_SHORT_CAVEAT
    home_bare = f'<td data-label="Lean"><span class="badge lean-checked">{badge}</span></td>'
    home_noted = (
        f'<td data-label="Lean"><span class="badge lean-checked">{badge}</span>'
        f'<span class="meta"> {caveat}</span></td>'
    )
    source_bare = '<p><a href="/source/independent/">Independent Lean-checked claim</a></p>'
    source_noted = (
        '<p><a href="/source/independent/">Independent Lean-checked claim</a>'
        f'<span class="meta"> {caveat}</span></p>'
    )
    rejected = atlaslib.independent_badge_caveat_failures(home_bare, source_bare)
    if not any("home" in item and "without the caveat" in item for item in rejected):
        failures.append(f"a bare independent badge was accepted: {rejected}")
    if not any("source index Independent link is missing" in item for item in rejected):
        failures.append(f"a bare source link was accepted: {rejected}")
    accepted = atlaslib.independent_badge_caveat_failures(home_noted, source_noted)
    if accepted:
        failures.append(f"a caveated badge was rejected: {accepted}")
    prose = (
        f"<p><strong>Independent.</strong> {badge}. A statement with no short caveat.</p>"
        + home_noted
    )
    prose_ok = atlaslib.independent_badge_caveat_failures(prose, source_noted)
    if prose_ok:
        failures.append(f"catalogue prose was treated as the badge: {prose_ok}")
    page_bare = (
        f'<p class="status-line"><span class="badge lean-checked">{badge}</span>'
        "<span>Machine checks are cited.</span></p>"
    )
    page_noted = (
        f'<p class="status-line"><span class="badge lean-checked">{badge}</span>'
        f'<span class="meta"> {caveat}</span><span>Machine checks are cited.</span></p>'
    )
    page_rejected = atlaslib.independent_badge_caveat_failures(home_noted, source_noted, page_bare)
    if not any("independent source" in item and "without the caveat" in item for item in page_rejected):
        failures.append(f"a bare independent source badge was accepted: {page_rejected}")
    page_ok = atlaslib.independent_badge_caveat_failures(home_noted, source_noted, page_noted)
    if page_ok:
        failures.append(f"a caveated independent source badge was rejected: {page_ok}")
    return failures


def _home_share_fixture(document: dict) -> str:
    """The share markup the dist check compares with the catalogue."""
    items = []
    for row in document["rows"]:
        segments = "".join(
            f'<span class="seg seg-{segment["role"]}" style="flex-grow: {segment["count"]}"></span>'
            for segment in row["segments"]
        )
        if row["segments"]:
            aria = f"{row['name']} {row['percent']}. {row['caption']}"
            bar = (
                f"<span class=\"share-pct\">{row['percent']}</span>"
                f"<div class=\"share-bar\" role=\"img\" aria-label=\"{aria}\"></div>"
                f"{segments}"
            )
        else:
            bar = ""
        items.append(
            "<li>"
            f"<span>{row['name']}</span>"
            f"<span class=\"share-unit\">{row['unit']}</span>"
            f"{bar}"
            f"<p class=\"share-caption share-caption-full\">{row['caption']}</p>"
            f"<p class=\"share-caption share-caption-short\">{row['shortCaption']}</p>"
            "</li>"
        )
    legend = "".join(
        f"<li><span class=\"swatch seg-{item['role']}\"></span>{item['label']}</li>"
        for item in document["legend"]
    )
    return (
        '<section class="share">'
        f"<ol class=\"share-rows\">{''.join(items)}</ol>"
        f"<ul class=\"share-legend\">{legend}</ul>"
        "</section>"
    )


def independent_share_failures(catalog: dict) -> list[str]:
    """The independent share row has no percent bar, and its caption is the caveat."""
    failures: list[str] = []
    caveat = og_card.INDEPENDENT_CAPTION
    phrases = ("no mathematician read-through", "atlas did not run Lean")
    try:
        document = og_card.share_document(catalog)
        alt = og_card.card_alt(catalog)
        drawn = "\n".join(og_card.planned_text(catalog))
    except SystemExit as exc:
        return [f"independent share card did not render: {exc}"]
    rows = [row for row in document["rows"] if row["name"] == "Independent"]
    if len(rows) != 1:
        return ["independent share row is missing"]
    row = rows[0]
    if row["percent"] or row["segments"]:
        failures.append(
            f"independent share shows a percent bar: {row['percent']!r} {row['segments']!r}"
        )
    if row["caption"] != caveat or row["shortCaption"] != caveat:
        failures.append(
            f"independent share caption dropped the caveat: {row['caption']!r} / {row['shortCaption']!r}"
        )
    for phrase in phrases:
        if phrase not in str(row["caption"]) or phrase not in str(row["shortCaption"]):
            failures.append(f"independent share caption lacks {phrase!r}")
    if "not yet read through" not in drawn or "not yet read through" not in og_card.RH_LABEL:
        failures.append("independent share card lacks the read-through caveat")
    if "%" in og_card.RH_LABEL:
        failures.append(f"independent share card shows a percent: {og_card.RH_LABEL}")
    if "not yet read through" not in alt:
        failures.append("independent share alt lacks the read-through caveat")
    if "100%" in alt:
        failures.append("independent share alt shows 100%")
    for other in document["rows"]:
        if other["name"] == "Independent":
            continue
        if not str(other["percent"]).endswith("%") or not other["segments"]:
            failures.append(f"{other['name']} lost its share bar")
    return failures


def preview_self_test() -> list[str]:
    """A built page fails without og:image, without twitter:card, or with a relative image."""
    failures: list[str] = []
    if published_prefix() != "https://jkbennitt.github.io/math-release-atlas/":
        failures.append(f"published prefix is {published_prefix()!r}")
    prefix = "https://jkbennitt.github.io/math-release-atlas/"
    image = f"{prefix}og.png"
    title = "Math Release Atlas"
    description = "Unofficial table of result families."
    openai_only = [
        {
            "name": "OpenAI Math",
            "org": "OpenAI",
            "fragment": "372 result families and 722 manuscripts from the OpenAI Math catalogue",
        }
    ]
    alt = preview_alt(openai_only)
    if scan_overclaims(alt, "preview"):
        failures.append("preview alt was flagged")
    good = f"""
    <title>{title}</title>
    <meta name="description" content="{description}" />
    <link rel="canonical" href="{prefix}" />
    <meta property="og:title" content="{title}" />
    <meta property="og:description" content="{description}" />
    <meta property="og:url" content="{prefix}" />
    <meta property="og:type" content="website" />
    <meta property="og:site_name" content="Math Release Atlas" />
    <meta property="og:image" content="{image}" />
    <meta property="og:image:width" content="1200" />
    <meta property="og:image:height" content="630" />
    <meta property="og:image:alt" content="{alt}" />
    <meta name="twitter:card" content="summary_large_image" />
    <meta name="twitter:title" content="{title}" />
    <meta name="twitter:description" content="{description}" />
    <meta name="twitter:image" content="{image}" />
    <meta name="twitter:image:alt" content="{alt}" />
    """
    if check_social_preview(good, "fixture", prefix, openai_only):
        failures.append("a complete preview head was rejected")
    missing_image = good.replace(f'<meta property="og:image" content="{image}" />', "")
    if not any("missing og:image" in item for item in check_social_preview(missing_image, "fixture", prefix, openai_only)):
        failures.append("a page missing og:image was accepted")
    relative = good.replace(image, "/math-release-atlas/og.png")
    if not any("og:image is not absolute" in item for item in check_social_preview(relative, "fixture", prefix, openai_only)):
        failures.append("a relative og:image was accepted")
    missing_card = good.replace('<meta name="twitter:card" content="summary_large_image" />', "")
    if not any("missing twitter:card" in item for item in check_social_preview(missing_card, "fixture", prefix, openai_only)):
        failures.append("a page missing twitter:card was accepted")
    missing_twitter_alt = good.replace(f'<meta name="twitter:image:alt" content="{alt}" />', "")
    if not any(
        "missing twitter:image:alt" in item
        for item in check_social_preview(missing_twitter_alt, "fixture", prefix, openai_only)
    ):
        failures.append("a page missing twitter:image:alt was accepted")
    long_alt = "x" * (atlaslib.SOCIAL_IMAGE_ALT_MAX + 1)
    long_alt_page = good.replace(alt, long_alt)
    long_alt_failures = check_social_preview(long_alt_page, "fixture", prefix)
    if not any(f"og:image:alt is {len(long_alt)} characters, over {atlaslib.SOCIAL_IMAGE_ALT_MAX}" in item for item in long_alt_failures):
        failures.append(f"an over-long og:image:alt was accepted: {long_alt_failures}")
    if not any(f"twitter:image:alt is {len(long_alt)} characters, over {atlaslib.SOCIAL_IMAGE_ALT_MAX}" in item for item in long_alt_failures):
        failures.append(f"an over-long twitter:image:alt was accepted: {long_alt_failures}")
    long_description = "d" * (atlaslib.SOCIAL_DESCRIPTION_MAX + 1)
    long_description_page = good.replace(description, long_description)
    long_description_failures = check_social_preview(long_description_page, "fixture", prefix)
    if not any(
        f"og:description is {len(long_description)} characters, over {atlaslib.SOCIAL_DESCRIPTION_MAX}" in item
        for item in long_description_failures
    ):
        failures.append(f"an over-long og:description was accepted: {long_description_failures}")
    if not any(
        f"twitter:description is {len(long_description)} characters, over {atlaslib.SOCIAL_DESCRIPTION_MAX}" in item
        for item in long_description_failures
    ):
        failures.append(f"an over-long twitter:description was accepted: {long_description_failures}")
    long_title = "T" * (atlaslib.TWITTER_TITLE_MAX + 1)
    long_title_page = good.replace(
        f'<meta name="twitter:title" content="{title}" />',
        f'<meta name="twitter:title" content="{long_title}" />',
    )
    long_title_failures = check_social_preview(long_title_page, "fixture", prefix)
    if not any(
        f"twitter:title is {len(long_title)} characters, over {atlaslib.TWITTER_TITLE_MAX}" in item
        for item in long_title_failures
    ):
        failures.append(f"an over-long twitter:title was accepted: {long_title_failures}")
    http_image = "http://jkbennitt.github.io/math-release-atlas/og.png"
    http_og = good.replace(
        f'<meta property="og:image" content="{image}" />',
        f'<meta property="og:image" content="{http_image}" />',
    )
    if not any("og:image is not absolute" in item for item in check_social_preview(http_og, "fixture", prefix, openai_only)):
        failures.append("an http og:image was accepted")
    http_twitter = good.replace(
        f'<meta name="twitter:image" content="{image}" />',
        f'<meta name="twitter:image" content="{http_image}" />',
    )
    if not any("twitter:image is not absolute" in item for item in check_social_preview(http_twitter, "fixture", prefix, openai_only)):
        failures.append("an http twitter:image was accepted")
    header = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", 1200, 630)
    if png_dimensions(header + b"\x08\x02\x00\x00\x00") != (1200, 630):
        failures.append("png header parse failed")
    if png_dimensions(b"not a png") is not None:
        failures.append("a non-png had dimensions")
    rich_entries = [
        {
            "name": "OpenAI Math",
            "org": "OpenAI",
            "fragment": "372 result families and 719 manuscripts from the OpenAI Math catalogue",
        },
        {
            "name": "AlphaProof Nexus",
            "org": "Google DeepMind",
            "fragment": "71 Lean files from AlphaProof Nexus, OEIS 38 of 44 in paper (PARTIAL), attempted list MATCH, per-row provenance MISSING",
        },
    ]
    rich_alt = preview_alt(rich_entries)
    if (
        "OEIS 38 of 44 in paper (PARTIAL)" in rich_alt
        or "per-row provenance" in rich_alt
        or "MISSING" in rich_alt
    ):
        failures.append(f"preview alt kept an AlphaProof gap status: {rich_alt}")
    if "AlphaProof Nexus" not in rich_alt or "OpenAI Math" not in rich_alt:
        failures.append(f"preview alt dropped a source: {rich_alt}")
    rich_page = good.replace(alt, rich_alt)
    if check_social_preview(rich_page, "fixture", prefix, rich_entries):
        failures.append("preview alt without the gap statuses was rejected")
    if not any("og:image:alt" in item for item in check_social_preview(good, "fixture", prefix, rich_entries)):
        failures.append("a preview alt without the catalogue sentence was accepted")
    anthropic_entries = [
        *rich_entries,
        {
            "name": "Anthropic",
            "org": "Anthropic",
            "fragment": "61238 Lean files from Anthropic (3 releases, 2 new results, 1 formalization)",
        },
    ]
    anthropic_alt = preview_alt(anthropic_entries)
    if "61238 Lean files from Anthropic (3 releases, 2 new results, 1 formalization)" not in anthropic_alt:
        failures.append("preview alt dropped the Anthropic counts")
    if not anthropic_alt.endswith("Unofficial, not affiliated with OpenAI, Google DeepMind, or Anthropic."):
        failures.append("preview alt dropped the Anthropic affiliation")
    if scan_overclaims(anthropic_alt, "preview"):
        failures.append("Anthropic preview alt was flagged")
    anthropic_page = good.replace(alt, anthropic_alt)
    if check_social_preview(anthropic_page, "fixture", prefix, anthropic_entries):
        failures.append("preview alt with the Anthropic counts was rejected")
    if not any("og:image:alt" in item for item in check_social_preview(rich_page, "fixture", prefix, anthropic_entries)):
        failures.append("a preview alt without the Anthropic counts was accepted")
    if "Anthropic" in preview_alt(openai_only):
        failures.append("preview alt named Anthropic without a registered source")
    catalog = read_json(FAMILIES_JSON)
    entries = atlaslib.preview_entries(catalog["sources"]["sources"])
    catalogue_alt = og_card.card_alt(catalog)
    if len(catalogue_alt) > 400:
        failures.append(
            f"catalogue alt is {len(catalogue_alt)} characters, leaving no room under 420"
        )
    if len(catalogue_alt) > atlaslib.SOCIAL_IMAGE_ALT_MAX:
        failures.append(f"catalogue alt is {len(catalogue_alt)} characters")
    if "per-row provenance" in catalogue_alt or "OEIS" in catalogue_alt:
        failures.append(f"catalogue alt includes a gap status: {catalogue_alt}")
    if "PARTIAL" in catalogue_alt or "MATCH" in catalogue_alt or "MISSING" in catalogue_alt:
        failures.append(f"catalogue alt includes a status word: {catalogue_alt}")
    if "AI math claims:" in catalogue_alt or "SOLVED" in catalogue_alt:
        failures.append(f"catalogue alt keeps the painted headline: {catalogue_alt}")
    watch = read_json(CLAIMS_WATCH_JSON)
    poster_names = ", ".join(str(item["name"]).replace("\u2013", "-") for item in watch["headline"])
    expected_alt = (
        f"{watch['lean_files']} Lean statements from the 7 Dec archive. "
        f"Lean-checked independently rebuilt; written arguments not released: {poster_names}. "
        "Riemann Hypothesis, Lean-checked and independently rebuilt, not yet read through. "
        "Unofficial."
    )
    if catalogue_alt != expected_alt:
        failures.append(f"catalogue alt does not describe the poster: {catalogue_alt}")
    for source_name in (
        "OpenAI Math",
        "AlphaProof Nexus",
        "AlphaEvolve",
        "Formal Papers",
        "Independent",
        "Anthropic",
    ):
        if source_name in catalogue_alt:
            failures.append(f"catalogue alt lists {source_name}: {catalogue_alt}")
    affiliation = atlaslib.affiliation_sentence([str(source["org"]) for source in catalog["sources"]["sources"]])
    if affiliation != "Unofficial, not affiliated with OpenAI, Google DeepMind, or Anthropic.":
        failures.append(f"catalogue affiliation drifted: {affiliation}")
    if "affiliated with OpenAI, Google DeepMind, Independent" in catalogue_alt:
        failures.append(f"catalogue affiliation lists Independent as an organization: {catalogue_alt}")
    share_page = good.replace(alt, catalogue_alt)
    share_failures = check_social_preview(share_page, "fixture", prefix, entries, catalog)
    if share_failures:
        failures.append(f"the share-card alt was rejected: {share_failures}")
    if not any(
        "og:image:alt" in item
        for item in check_social_preview(good, "fixture", prefix, entries, catalog)
    ):
        failures.append("a preview alt that does not describe the share card was accepted")
    families = [family for family in catalog["families"] if family.get("source") == "openai-math"]
    main = sum(1 for family in families if family["lean"]["status"] == "main-result-formalized")
    challenge = sum(1 for family in families if family["lean"]["status"] == "comparator-challenge-only")
    paper = sum(1 for family in families if family["lean"]["status"] == "none")
    family_total = len(families)
    family_caption = f"{main} result in Lean  ·  {challenge} challenge only  ·  {paper} paper only"
    family_percent = f"{round(100 * (main + challenge) / family_total)}%"
    files = catalog["alphaproof"]["counts"]["lean_files"]
    absent = next(gap["absent"] for gap in catalog["alphaproof"]["gaps"] if gap["id"] == "oeis-count")
    file_caption = f"{files} Lean files  ·  {absent} OEIS results in paper, no file"
    file_percent = f"{round(100 * files / (files + absent))}%"
    releases = catalog["anthropic"]["releases"]
    with_lean = sum(1 for release in releases if release["counts"]["lean_files"] > 0)
    new_results = catalog["anthropic"]["counts"]["new_results"]
    formalizations = catalog["anthropic"]["counts"]["formalizations"]
    formal_title = next(release["title"] for release in releases if release["kind"] == "formalization")
    formal_letters = "".join(
        word[0].upper() for word in re.findall(r"[A-Za-z]+(?:['\u2019][A-Za-z]+)?", formal_title)
    )
    full = sum(
        1
        for release in releases
        if release["counts"]["lean_files"] > 0
        and not any(gap["status"] == "NOT FORMALIZED" for gap in release["gaps"])
    )
    partial = sum(
        1
        for release in releases
        if release["counts"]["lean_files"] > 0
        and any(gap["status"] == "NOT FORMALIZED" for gap in release["gaps"])
    )
    protocols = sum(1 for release in releases if release["kind"] == "protocol-soundness")
    if protocols and partial:
        release_caption = (
            f"{full} in Lean  ·  {partial} partly in Lean  ·  "
            f"{formalizations} formalization, {protocols} protocol"
        )
        release_short = (
            f"{full} in Lean  ·  {partial} partly in Lean  ·  {protocols} protocol"
        )
    elif partial:
        release_caption = (
            f"{full} in Lean  ·  {partial} partly in Lean  ·  {new_results} new, "
            f"{formalizations} formalization ({formal_letters})"
        )
        release_short = (
            f"{full} in Lean  ·  {partial} partly in Lean  ·  "
            f"{formalizations} formalization ({formal_letters})"
        )
    else:
        release_caption = (
            f"{with_lean} of {len(releases)} with Lean  ·  {new_results} new results, "
            f"{formalizations} formalization ({formal_letters})"
        )
        release_short = f"{with_lean} of {len(releases)} with Lean"
    release_percent = f"{round(100 * with_lean / len(releases))}%"
    family_alt = f"{family_total}: {main} Lean, {challenge} challenge, {paper} paper"
    file_alt = f"({files} files, {absent} paper only)"
    def counted(count: int, singular: str, plural: str | None = None) -> str:
        word = singular if count == 1 else (plural if plural is not None else f"{singular}s")
        return f"{count} {word}"

    release_alt = (
        f"{with_lean} of {len(releases)}: {counted(new_results, 'new', 'new')}, "
        f"{counted(formalizations, 'formalization')}"
        + (f", {counted(protocols, 'protocol')}" if protocols else "")
    )
    drawn = "\n".join(og_card.planned_text(catalog))
    poster_pieces = (
        og_card.CARD_KICKER,
        og_card.CARD_JOKE,
        f"{watch['lean_files']} statements. Lean-checked.",
        og_card.WATCH_LABEL,
        og_card.RH_LABEL,
        "Unofficial",
        og_card.card_host(),
    )
    for piece in poster_pieces:
        if piece not in drawn:
            failures.append(f"preview card omitted {piece!r}")
    if drawn.count(og_card.CARD_JOKE) != 1:
        failures.append("preview card repeats the headline joke")
    if "GRH" in drawn or "Generalized Riemann" in drawn:
        failures.append(f"preview card names GRH: {drawn}")
    if absent > 0 and file_percent == "100%":
        failures.append("paper gap was left out of the file-catalogue share")
    share_doc = og_card.share_document(catalog)
    share_rows = og_card.share_rows(catalog)
    share_blob = "\n".join(
        f"{row['name']} {row['alt']} {row['caption']} {row['percent']}" for row in share_rows
    )
    for piece in (
        family_alt,
        file_alt,
        release_alt,
        family_caption,
        family_percent,
        file_caption,
        file_percent,
        release_caption,
        release_percent,
        "AI math claims:",
    ):
        if piece not in share_blob and piece not in share_doc["headline"]:
            failures.append(f"share rows omitted {piece!r}")
    matched_rows = [row for row in share_doc["rows"] if row["caption"] == release_caption]
    if len(matched_rows) != 1 or matched_rows[0]["shortCaption"] != release_short:
        failures.append(f"narrow share caption dropped the formalization: {share_doc['rows']}")
    notebook_rows = [row for row in share_doc["rows"] if row["name"] == "AlphaEvolve"]
    notebook_alts = [row for row in share_rows if row["name"] == "AlphaEvolve"]
    if len(notebook_rows) != 1 or "checked by notebook" not in notebook_rows[0]["caption"]:
        failures.append(f"AlphaEvolve share caption dropped the notebook label: {share_doc['rows']}")
    evolve_records = (catalog.get("alphaevolve") or {}).get("counts") or {}
    evolve_count = evolve_records.get("records") if isinstance(evolve_records, dict) else None
    evolve_alt = f"{evolve_count} constructions"
    if not isinstance(evolve_count, int) or len(notebook_alts) != 1 or notebook_alts[0]["alt"] != evolve_alt:
        failures.append(f"AlphaEvolve share alt is not the construction count: {notebook_alts}")
    legend_labels = [item["label"] for item in share_doc["legend"]]
    expected_legend = [style.label for style in og_card.legend_for(og_card.share_rows(catalog))]
    if legend_labels != expected_legend:
        failures.append(f"share legend drifted: {legend_labels}")
    if "partly in Lean" in family_caption:
        failures.append("OpenAI caption calls the challenge segment partly in Lean")
    openai_row = next(row for row in share_doc["rows"] if row["name"] == "OpenAI Math")
    challenge_segments = [segment for segment in openai_row["segments"] if segment["count"] == challenge]
    if len(challenge_segments) != 1:
        failures.append(f"OpenAI middle segment could not be read from the data: {openai_row['segments']}")
    else:
        middle_role = challenge_segments[0]["role"]
        middle_label = next(item["label"] for item in share_doc["legend"] if item["role"] == middle_role)
        if middle_label == "partly in Lean":
            failures.append("OpenAI's middle segment is labeled 'partly in Lean'")
        if middle_label != "Lean challenge only":
            failures.append(f"OpenAI's middle segment is labeled {middle_label!r}")
        if middle_role == "partial":
            failures.append("OpenAI's middle segment uses the partly-in-Lean swatch")
    partial_labels = [item["label"] for item in share_doc["legend"] if item["role"] == "partial"]
    if partial_labels != ["partly in Lean"]:
        failures.append(f"partly-in-Lean legend drifted: {partial_labels}")
    challenge_style = og_card.style_for("challenge")
    partial_style = og_card.style_for("partial")
    if challenge_style.label == partial_style.label or challenge_style.fill == partial_style.fill:
        failures.append("challenge and partial share a legend swatch")
    if not partial_style.hatch or challenge_style.hatch:
        failures.append("the partly-in-Lean swatch is not the hatched one")
    neighbor_ratios = (
        ("lean", "challenge", 1.63),
        ("challenge", "paper", 1.63),
        ("lean", "partial", 2.62),
        ("lean", "paper", 2.65),
    )
    for left_role, right_role, expected in neighbor_ratios:
        ratio = og_card._contrast(
            og_card.style_for(left_role).fill,
            og_card.style_for(right_role).fill,
        )
        if ratio < 1.5:
            failures.append(f"{left_role} and {right_role} are {ratio:.2f}:1 apart")
        elif abs(ratio - expected) > 0.02:
            failures.append(
                f"{left_role} and {right_role} are {ratio:.2f}:1, expected about {expected:.2f}:1"
            )
    expected_grays = (("lean", 61.7), ("challenge", 88.7), ("partial", 104.1), ("paper", 131.1))
    swatch_grays = dict(og_card._swatch_grays(1))
    for role, expected_gray in expected_grays:
        gray = swatch_grays[role]
        if abs(gray - expected_gray) > 0.2:
            failures.append(f"{role} gray is {gray:.1f}, expected about {expected_gray:.1f}")
    hidden = og_card.legend_for(
        [{"segments": [(2, "lean"), (0, "challenge"), (0, "partial"), (1, "paper")]}]
    )
    hidden_labels = [style.label for style in hidden]
    if hidden_labels != ["result in Lean", "paper only"]:
        failures.append(f"legend listed a segment that does not appear: {hidden_labels}")
    if "partly in Lean" in hidden_labels or "Lean challenge only" in hidden_labels:
        failures.append("an absent middle segment stayed in the legend")
    release_only = [style.label for style in og_card.legend_for([{"segments": [(2, "lean"), (1, "partial")]}])]
    if release_only != ["result in Lean", "partly in Lean"]:
        failures.append(f"release legend drifted: {release_only}")
    if "Lean challenge only" not in [item["label"] for item in share_doc["legend"]]:
        failures.append("share legend omitted Lean challenge only")
    claim_phrases = (
        "71 Lean files proved",
        "3 of 3 releases verified",
        "Anthropic proved Fermat's Last Theorem.",
        "OpenAI Math 65% proven",
    )
    for phrase in claim_phrases:
        if not atlaslib.claim_word_hits(phrase):
            failures.append(f"claim word was allowed: {phrase!r}")
    if atlaslib.claim_word_hits("The commit was approved.") or atlaslib.claim_word_hits("AlphaProof Nexus"):
        failures.append("a whole-word ban matched inside another word")
    if atlaslib.claim_word_hits("FlashProve"):
        failures.append("the name FlashProve was treated as a claim word")
    if not atlaslib.claim_word_hits("FlashProve proof"):
        failures.append("a claim word beside FlashProve was allowed")
    social_source = (ROOT / "src" / "lib" / "social.ts").read_text(encoding="utf-8")
    if r"\b(?:verified|verify|proved|proven|proof|confirmed|certified|solved)\b" not in social_source:
        failures.append("social alt text dropped the claim-word ban")
    css = (ROOT / "src" / "styles" / "global.css").read_text(encoding="utf-8")

    def segment_hex(role: str) -> str:
        red, green, blue = og_card.style_for(role).fill
        return f"#{red:02x}{green:02x}{blue:02x}"

    challenge_hex = segment_hex("challenge")
    partial_hex = segment_hex("partial")
    paper_hex = segment_hex("paper")
    if f".seg-challenge {{ background: {challenge_hex}; }}" not in css:
        failures.append("share bar challenge color drifted from the card")
    if f".seg-paper {{ background: {paper_hex}; }}" not in css:
        failures.append("share bar paper color drifted from the card")
    partial_rule = (
        f".seg-partial {{ background-color: {partial_hex}; "
        f"background-image: repeating-linear-gradient(45deg, {partial_hex} 0 3px, #1d1a16 3px 4px); }}"
    )
    if partial_rule not in css:
        failures.append("share bar partial swatch drifted from the card")
    if challenge_hex == partial_hex:
        failures.append("challenge and partial use the same fill")
    if "box-shadow: inset 0 0 0 1px var(--ink)" not in css:
        failures.append("share bars dropped the segment outline")
    if ".share-bar { height: 10px; }" not in css or ".share-bar .seg { box-shadow: none; }" not in css:
        failures.append("narrow share bars stayed short or kept the outline")
    graph_source = (ROOT / "src" / "pages" / "graph" / "index.astro").read_text(encoding="utf-8")
    if "diagram is hidden" in graph_source or "diagram is hidden" in css:
        failures.append("citation map is still hidden on a narrow screen")
    if "Scroll or pinch to zoom." not in graph_source:
        failures.append("citation map dropped the scroll hint")
    if "min-width: 900px" not in css:
        failures.append("citation map dropped the 900px frame")
    if re.search(r"\.graph-map\s*\{[^}]*display:\s*none", css):
        failures.append("citation map is display:none")

    def hex_color(value: str) -> tuple[int, int, int]:
        return (int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16))

    for ink, paper, name in (
        ("#1f4d4a", "#faf7f1", "cite line on the light map"),
        ("#4e483f", "#faf7f1", "topic line on the light map"),
        ("#1d1a16", "#faf7f1", "label on the light map"),
    ):
        if ink not in css or paper not in css:
            failures.append(f"map color {ink} left the stylesheet")
            continue
        ratio = og_card._contrast(hex_color(ink), hex_color(paper))
        if ratio < 3:
            failures.append(f"{name} is {ratio:.2f}:1")
    share_html = _home_share_fixture(share_doc)
    share_problems = atlaslib.check_home_share(share_html, catalog)
    if share_problems:
        failures.append(f"home share fixture was rejected: {share_problems}")
    shown_percent = openai_row["percent"]
    mutated = share_html.replace(f">{shown_percent}<", ">75%<", 1)
    mutated_problems = atlaslib.check_home_share(mutated, catalog)
    if mutated == share_html or not any(shown_percent in item and "75%" in item for item in mutated_problems):
        failures.append(
            f"a share percent mutated from {shown_percent} to 75% was accepted: {mutated_problems}"
        )
    proved_share = share_html.replace("paper only", "paper only proved", 1)
    if not any("claim word" in item for item in atlaslib.check_home_share(proved_share, catalog)):
        failures.append("a claim word in the home share section was accepted")
    openai_aria = f"{openai_row['name']} {openai_row['percent']}. {openai_row['caption']}"
    relabeled_aria = openai_aria.replace("challenge only", "partly in Lean")
    relabeled_share = share_html.replace(f'aria-label="{openai_aria}"', f'aria-label="{relabeled_aria}"', 1)
    if relabeled_share == share_html:
        failures.append("OpenAI screen-reader label was not in the share fixture")
    relabeled_problems = atlaslib.check_home_share(relabeled_share, catalog)
    if not any("screen-reader label" in item and "partly in Lean" in item for item in relabeled_problems):
        failures.append(f"an OpenAI screen-reader label of 'partly in Lean' was accepted: {relabeled_problems}")
    missing_aria = share_html.replace(f' aria-label="{openai_aria}"', "", 1)
    if not any("screen-reader label" in item for item in atlaslib.check_home_share(missing_aria, catalog)):
        failures.append("a share bar without a screen-reader label was accepted")
    failures.extend(independent_share_failures(catalog))
    barred = share_html.replace(
        ">Independent</span>",
        ">Independent</span><span class=\"share-pct\">100%</span><div class=\"share-bar\"></div>",
        1,
    )
    if barred == share_html or not any(
        "percent bar" in item for item in atlaslib.check_home_share(barred, catalog)
    ):
        failures.append("an independent percent bar was accepted")
    image = og_card.render(catalog)
    blob = og_card.png_bytes(image)
    if og_card.png_bytes(og_card.render(catalog)) != blob:
        failures.append("preview card png is not deterministic")
    with tempfile.TemporaryDirectory() as tmp:
        dist = Path(tmp)
        (dist / "og.png").write_bytes(blob)
        matched = atlaslib.check_preview_image(dist, catalog)
        if matched:
            failures.append(f"the rendered card was rejected: {matched}")
        blank = Image.new("RGB", (atlaslib.PREVIEW_WIDTH, atlaslib.PREVIEW_HEIGHT), (255, 255, 255))
        (dist / "og.png").write_bytes(og_card.png_bytes(blank))
        blank_failures = atlaslib.check_preview_image(dist, catalog)
        if not any("does not match" in item for item in blank_failures):
            failures.append(f"a blank og.png was accepted: {blank_failures}")
        stale = image.copy()
        stale.putpixel((8, 8), (1, 2, 3))
        (dist / "og.png").write_bytes(og_card.png_bytes(stale))
        if not atlaslib.check_preview_image(dist, catalog):
            failures.append("a stale og.png was accepted")
    unchecked = copy.deepcopy(catalog)
    unchecked["sources"]["sources"].append(
        {
            "id": "unchecked",
            "name": "Unchecked",
            "org": "Unchecked Org",
            "preview": {
                "fragment": "99999 notes from Unchecked",
                "tiles": [{"value": "99999", "label": "notes"}],
                "detail": "",
                "bindings": [{"value": "99999", "path": ["unchecked", "notes"]}],
            },
        }
    )
    unchecked["unchecked"] = {"notes": 99999}
    unchecked_failures = atlaslib.preview_disagreements(unchecked)
    if not any("no preview derivation" in item for item in unchecked_failures):
        failures.append(f"a source counted as 99999 with no derivation was accepted: {unchecked_failures}")
    renamed = copy.deepcopy(catalog)
    for source in renamed["sources"]["sources"]:
        if source["id"] == "openai-math":
            source["org"] = "OpenAI Inc"
    renamed_failures = atlaslib.preview_disagreements(renamed)
    if not any("expected 'OpenAI'" in item for item in renamed_failures):
        failures.append(f"renaming OpenAI in the affiliation line was accepted: {renamed_failures}")
    return failures


def citation_self_test() -> str | None:
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        alpha = repo / "preprints" / "alpha-paper" / "build"
        beta = repo / "preprints" / "beta-paper" / "build"
        alpha.mkdir(parents=True)
        beta.mkdir(parents=True)
        (alpha / "b.tex").write_text("See OAI:beta-paper and OAI:alpha-paper.\n", encoding="utf-8")
        (alpha / "a.bib").write_text("OAI:beta-paper\n", encoding="utf-8")
        families = [
            {"id": "001", "manuscripts": [{"slug": "alpha-paper"}]},
            {"id": "002", "manuscripts": [{"slug": "beta-paper"}]},
        ]
        attach_citations(repo, "a" * 40, families)
        edges = families[0]["citations"]
        if len(edges) != 1 or edges[0]["to"] != "002":
            return f"citation edge was {edges}"
        if edges[0]["source"] != "preprints/alpha-paper/build/a.bib":
            return f"citation receipt was {edges[0]['source']}"
        if not edges[0]["url"].endswith("/preprints/alpha-paper/build/a.bib"):
            return f"citation url was {edges[0]['url']}"
        if families[1]["citations"] != []:
            return "a self-citation or reverse edge was kept"
    return None


def approval_self_test() -> str | None:
    note = "A short neutral note about the family."
    day = "2026-10-08"
    evidence = {"url": "https://example.com/note", "date": day, "note": note}
    community = {"status": "disputed", "evidence": [evidence], "history": []}
    curated = {"362": {"id": "362", "community": community}}
    if not approval_mismatches(curated, []):
        return "a disputed status without an allowlist entry was accepted"
    entry = {
        "id": "362",
        "status": "disputed",
        "url": "https://example.com/note",
        "date": day,
        "note": note,
        "approver": "jkbennitt",
    }
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "status-approvals.yaml"
        path.write_text(yaml.safe_dump({"approvals": [entry]}), encoding="utf-8")
        approvals = load_status_approvals(path)
    mismatches = approval_mismatches(curated, approvals)
    if mismatches:
        return f"a matching status approval was rejected: {mismatches[0]}"
    edited_note = {
        "362": {
            "id": "362",
            "community": {
                "status": "disputed",
                "evidence": [{**evidence, "note": "A short neutral note about the family, revised."}],
                "history": [],
            },
        }
    }
    if not approval_mismatches(edited_note, approvals):
        return "an edited note still matched the allowlist"
    edited_date = {
        "362": {
            "id": "362",
            "community": {
                "status": "disputed",
                "evidence": [{**evidence, "date": "2026-10-09"}],
                "history": [],
            },
        }
    }
    if not approval_mismatches(edited_date, approvals):
        return "an edited date still matched the allowlist"
    return None


def _init_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "atlas@example.com")
    _git(repo, "config", "user.name", "Atlas")


def _commit_file(repo: Path, name: str, text: str) -> str:
    (repo / name).write_text(text, encoding="utf-8")
    _git(repo, "add", name)
    _git(repo, "-c", "commit.gpgsign=false", "commit", "-m", name)
    return _git(repo, "rev-parse", "HEAD")


def citation_map_race_self_test() -> str | None:
    """A citation-map click during the 3D import must stay the latest selection."""
    text = (ROOT / "src" / "scripts" / "graph-canvas.ts").read_text(encoding="utf-8")
    show = text.split("async function showSpace", 1)[-1].split("function showCitationMap", 1)[0]
    if "takeSelection()" not in show:
        return "showSpace does not take a selection token"
    if show.find("showMapButton(true)") > show.find("await import("):
        return "showSpace hides the citation map control until the 3D chunk has loaded"
    if show.find("selectionIsCurrent") < show.find("await import("):
        return "showSpace applies the 3D view before checking the selection token"
    citation = text.split("function showCitationMap", 1)[-1].split("function ", 1)[0]
    if "takeSelection()" not in citation:
        return "showCitationMap does not take a selection token"
    if "active:" not in show:
        return "showSpace does not tell mountGraph3d when the selection is stale"
    catch = show.split("} catch {", 1)[-1]
    replace_at = catch.find("replaceWebglCanvas(space)")
    stale_return = catch.find("if (!current) return")
    if replace_at < 0 or stale_return < 0 or replace_at > stale_return:
        return "a stale rejected 3D mount returns before replacing the canvas"
    if catch.find("flat.appendChild(label)") > replace_at:
        return "a rejected 3D mount drops labels with the canvas"
    mount = (ROOT / "src" / "scripts" / "graph-3d.ts").read_text(encoding="utf-8")
    active_at = mount.find("if (options.active")
    renderer_at = mount.find("new WebGLRenderer")
    if active_at < 0 or renderer_at < 0 or active_at > renderer_at:
        return "mountGraph3d creates a WebGL context before checking the selection"
    return None


def lens_pin_self_test() -> str | None:
    """Lens links follow the catalogue commit, and a missing path stops the move."""
    if not _calls_named(merge.main, "pinned_overview_line_count"):
        return "merge.py does not pass the recorded overview line count"
    if not _calls_named(verify_recorded_upstream, "assert_pinned_overview_line_count"):
        return "verify-upstream does not check the recorded overview line count"
    if not _calls_named(sync.stamp_catalogue_pins, "require_overview_line_count"):
        return "sync.py does not record the overview line count on the pin"
    if not _calls_named(sync.main, "overview_line_count_in_repo"):
        return "sync.py does not read overview.tex when it re-pins"
    try:
        assert_pinned_overview_line_count(2, "a\nb\n")
    except AtlasError as exc:
        return f"a matching overview line count was rejected: {exc}"
    try:
        assert_pinned_overview_line_count(1, "a\nb\n")
    except AtlasError as exc:
        if "overview line count" not in str(exc) or "2" not in str(exc):
            return f"a short overview line count reported {exc}"
    else:
        return "a short overview line count was accepted"
    old = "a" * 40
    new = "b" * 40
    source = f"https://github.com/openai/math/blob/{old}/overview.tex#L12"
    foreign = "https://example.com/note"
    if pin_openai_math_url(source, new) != f"https://github.com/openai/math/blob/{new}/overview.tex#L12":
        return "openai lens link did not take the catalogue commit"
    if pin_openai_math_url(foreign, new) != foreign:
        return "a non-openai link was rewritten"
    if pin_openai_math_url(source, "abc") != source:
        return "a short commit replaced a lens link"
    upstream = {
        "generated_at": "2026-01-01T00:00:00+00:00",
        "upstream": {},
        "counts": {},
        "areas": [],
        "families": [{"id": "001", "upstream_sha": new, "citations": []}],
    }
    curated = {
        "001": {
            "id": "001",
            "lenses": [{"tag": "analysis", "why": "The section names it.", "source": source}],
            "related": [{"to": "001", "kind": "shared-topic", "why": "Same file.", "source": source}],
            "community": None,
            "caution": None,
        }
    }
    merged = merge_data(upstream, curated, {})
    lens_source = merged["families"][0]["lenses"][0]["source"]
    related_source = merged["families"][0]["related"][0]["source"]
    expected = f"https://github.com/openai/math/blob/{new}/overview.tex#L12"
    if lens_source != expected or related_source != expected:
        return f"merge left a hard-coded commit in {lens_source}"
    upstream["families"][0]["overview_line"] = 40
    shifted_merge = merge_data(upstream, curated, {})
    shifted_lens = shifted_merge["families"][0]["lenses"][0]["source"]
    shifted_related = shifted_merge["families"][0]["related"][0]["source"]
    expected_line = f"https://github.com/openai/math/blob/{new}/overview.tex#L40"
    if shifted_lens != expected_line or shifted_related != expected_line:
        return f"merge did not recompute the overview line: {shifted_lens}"
    two = {
        "generated_at": "2026-01-01T00:00:00+00:00",
        "upstream": {},
        "counts": {},
        "areas": [],
        "families": [
            {"id": "001", "upstream_sha": new, "overview_line": 40, "citations": []},
            {"id": "002", "upstream_sha": new, "overview_line": 88, "citations": []},
        ],
    }
    pointed = {
        "001": {
            "id": "001",
            "lenses": [{"tag": "analysis", "why": "The section names it.", "source": source}],
            "related": [{"to": "002", "kind": "shared-topic", "why": "Same file.", "source": source}],
            "community": None,
            "caution": None,
        }
    }
    pointed_merge = merge_data(two, pointed, {})
    pointed_lens = pointed_merge["families"][0]["lenses"][0]["source"]
    pointed_related = pointed_merge["families"][0]["related"][0]["source"]
    if not pointed_lens.endswith("#L40"):
        return f"a lens did not keep its own overview line: {pointed_lens}"
    if not pointed_related.endswith("#L88"):
        return f"a related item did not use the target overview line: {pointed_related}"
    range_source = f"https://github.com/openai/math/blob/{old}/overview.tex#L10-L12"
    ranged = {
        "001": {
            "id": "001",
            "lenses": [{"tag": "analysis", "why": "The section names it.", "source": range_source}],
            "related": [],
            "community": None,
            "caution": None,
        }
    }
    ranged_merge = merge_data(two, ranged, {}, overview_line_count=50)
    ranged_lens = ranged_merge["families"][0]["lenses"][0]["source"]
    if not ranged_lens.endswith("#L40-L42"):
        return f"a line range did not shift both ends: {ranged_lens}"
    recorded_count = pinned_overview_line_count({"openai-math": {"overview_line_count": 50}})
    from_pin = merge_data(two, ranged, {}, overview_line_count=recorded_count)
    if not from_pin["families"][0]["lenses"][0]["source"].endswith("#L40-L42"):
        return "a curated range did not resolve from the recorded line count"
    try:
        merge_data(
            two,
            ranged,
            {},
            overview_line_count=pinned_overview_line_count({"openai-math": {"overview_line_count": 41}}),
        )
    except AtlasError as exc:
        if "past the end" not in str(exc):
            return f"a curated range past the recorded line count reported {exc}"
    else:
        return "a curated range past the recorded line count was accepted"
    past_eof = f"https://github.com/openai/math/blob/{old}/overview.tex#L10-L12"
    try:
        pin_openai_math_url(past_eof, new, 40, 41)
    except AtlasError as exc:
        if "past the end" not in str(exc):
            return f"a shifted range past EOF reported {exc}"
    else:
        return "a shifted range past EOF was accepted"
    reversed_range = f"https://github.com/openai/math/blob/{old}/overview.tex#L12-L10"
    try:
        pin_openai_math_url(reversed_range, new, 4, 20)
    except AtlasError as exc:
        if "not a usable range" not in str(exc):
            return f"a reversed range reported {exc}"
    else:
        return "a reversed range was accepted"
    try:
        pin_openai_math_url(past_eof, new, 40)
    except AtlasError as exc:
        if "past the end" not in str(exc):
            return f"a range without a file length reported {exc}"
    else:
        return "a range without a file length was accepted"
    missing_target = copy.deepcopy(pointed)
    missing_target["001"]["related"][0]["to"] = "009"
    try:
        merge_data(two, missing_target, {})
    except AtlasError as exc:
        if "009" not in str(exc):
            return f"a missing related target reported {exc}"
    else:
        return "a related item with no target family was accepted"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        same = root / "same"
        _init_repo(same)
        cited = _commit_file(same, "overview.tex", "\\resultentry{001}{title}\n")
        _commit_file(same, "other.tex", "note\n")
        note = {
            "001": {
                "lenses": [
                    {
                        "tag": "analysis",
                        "source": f"https://github.com/openai/math/blob/{cited}/overview.tex#L1",
                    }
                ]
            }
        }
        try:
            kept = assert_curated_lens_paths(same, _git(same, "rev-parse", "HEAD"), note)
        except AtlasError as exc:
            return f"an unchanged lens file was rejected: {exc}"
        if not kept["001"]["lenses"][0]["source"].endswith("#L1"):
            return "an unchanged resultentry line was rewritten"
        edited = root / "edited"
        _init_repo(edited)
        cited = _commit_file(edited, "overview.tex", "\\resultentry{164}{title}\n")
        (edited / "overview.tex").write_text(
            "% added\n\\resultentry{164}{title}\n",
            encoding="utf-8",
        )
        _git(edited, "add", "overview.tex")
        _git(edited, "-c", "commit.gpgsign=false", "commit", "-m", "edit")
        drifted = f"https://github.com/openai/math/blob/{cited}/overview.tex#L1"
        note = {
            "164": {
                "lenses": [{"tag": "combinatorics", "source": drifted}],
            }
        }
        try:
            shifted = assert_curated_lens_paths(edited, _git(edited, "rev-parse", "HEAD"), note)
        except AtlasError as exc:
            return f"a drifted resultentry line was rejected: {exc}"
        lens_source = shifted["164"]["lenses"][0]["source"]
        if not lens_source.endswith("#L2"):
            return f"a drifted resultentry line was not recomputed: {lens_source}"
        wrong_family = {
            "164": {
                "related": [{"to": "001", "kind": "shared-topic", "why": "Same file.", "source": drifted}],
            }
        }
        try:
            assert_curated_lens_paths(edited, _git(edited, "rev-parse", "HEAD"), wrong_family)
        except AtlasError as exc:
            if "001" not in str(exc):
                return f"a related item used the wrong resultentry: {exc}"
        else:
            return "a related item was anchored to its own family"
        both = root / "both"
        _init_repo(both)
        both_cited = _commit_file(both, "overview.tex", "\\resultentry{164}{title}\n")
        (both / "overview.tex").write_text(
            "% added\n\\resultentry{164}{title}\n\n\\resultentry{001}{title}\n",
            encoding="utf-8",
        )
        _git(both, "add", "overview.tex")
        _git(both, "-c", "commit.gpgsign=false", "commit", "-m", "edit")
        both_drifted = f"https://github.com/openai/math/blob/{both_cited}/overview.tex#L1"
        both_note = {
            "164": {
                "lenses": [{"tag": "combinatorics", "source": both_drifted}],
                "related": [{"to": "001", "kind": "shared-topic", "why": "Same file.", "source": both_drifted}],
            }
        }
        try:
            both_shifted = assert_curated_lens_paths(both, _git(both, "rev-parse", "HEAD"), both_note)
        except AtlasError as exc:
            return f"a related target resultentry was rejected: {exc}"
        if not both_shifted["164"]["lenses"][0]["source"].endswith("#L2"):
            return "a lens did not stay on its own resultentry"
        if not both_shifted["164"]["related"][0]["source"].endswith("#L4"):
            return "a related item did not move to the target resultentry"
        ranged = root / "ranged"
        _init_repo(ranged)
        range_cited = _commit_file(ranged, "overview.tex", "\\resultentry{164}{title}\nnext\n")
        (ranged / "overview.tex").write_text(
            "% added\n\\resultentry{164}{title}\nnext\n",
            encoding="utf-8",
        )
        _git(ranged, "add", "overview.tex")
        _git(ranged, "-c", "commit.gpgsign=false", "commit", "-m", "edit")
        range_url = f"https://github.com/openai/math/blob/{range_cited}/overview.tex#L1-L2"
        range_note = {
            "164": {
                "lenses": [{"tag": "combinatorics", "source": range_url}],
            }
        }
        try:
            range_shifted = assert_curated_lens_paths(ranged, _git(ranged, "rev-parse", "HEAD"), range_note)
        except AtlasError as exc:
            return f"a line range was rejected: {exc}"
        if not range_shifted["164"]["lenses"][0]["source"].endswith("#L2-L3"):
            return f"a line range did not shift both ends: {range_shifted['164']['lenses'][0]['source']}"
        reversed_url = f"https://github.com/openai/math/blob/{range_cited}/overview.tex#L2-L1"
        try:
            assert_curated_lens_paths(
                ranged,
                _git(ranged, "rev-parse", "HEAD"),
                {"164": {"lenses": [{"tag": "combinatorics", "source": reversed_url}]}},
            )
        except AtlasError as exc:
            if "not a usable range" not in str(exc):
                return f"a reversed line range reported {exc}"
        else:
            return "a reversed line range was accepted"
        wide_url = f"https://github.com/openai/math/blob/{range_cited}/overview.tex#L1-L2"
        wide_repo = root / "wide"
        _init_repo(wide_repo)
        wide_cited = _commit_file(wide_repo, "overview.tex", "\\resultentry{164}{title}\n")
        try:
            assert_curated_lens_paths(
                wide_repo,
                wide_cited,
                {"164": {"lenses": [{"tag": "combinatorics", "source": wide_url.replace(range_cited, wide_cited)}]}},
            )
        except AtlasError as exc:
            if "past the end" not in str(exc):
                return f"a range past the end reported {exc}"
        else:
            return "a range past the end was accepted"
        head = _git(edited, "rev-parse", "HEAD")
        stale = {
            "families": [
                {
                    "id": "164",
                    "lenses": [
                        {
                            "tag": "combinatorics",
                            "source": f"https://github.com/openai/math/blob/{head}/overview.tex#L1",
                        }
                    ],
                    "related": [],
                }
            ]
        }
        try:
            assert_families_openai_anchors(edited, head, stale)
        except AtlasError as exc:
            if "resultentry line 2" not in str(exc):
                return f"a stale committed line reported {exc}"
        else:
            return "a stale committed line was accepted"
        over = root / "over"
        _init_repo(over)
        cited = _commit_file(over, "overview.tex", "short\n")
        note = {
            "164": {
                "lenses": [
                    {
                        "tag": "combinatorics",
                        "source": f"https://github.com/openai/math/blob/{cited}/overview.tex#L40",
                    }
                ]
            }
        }
        try:
            assert_curated_lens_paths(over, cited, note)
        except AtlasError as exc:
            if "past the end" not in str(exc):
                return f"a line past the end reported {exc}"
        else:
            return "a line past the end was accepted"
        removed = root / "removed"
        _init_repo(removed)
        cited = _commit_file(removed, "overview.tex", "gone\n")
        _git(removed, "rm", "overview.tex")
        _git(removed, "-c", "commit.gpgsign=false", "commit", "-m", "remove")
        head = _git(removed, "rev-parse", "HEAD")
        note = {
            "322": {
                "lenses": [
                    {
                        "tag": "analysis",
                        "source": f"https://github.com/openai/math/blob/{cited}/overview.tex#L1",
                    }
                ]
            }
        }
        try:
            assert_curated_lens_paths(removed, head, note)
        except AtlasError as exc:
            if "overview.tex" not in str(exc) or "gone" not in str(exc):
                return f"a removed lens path reported {exc}"
        else:
            return "a removed lens path was accepted"
        renamed = root / "renamed"
        _init_repo(renamed)
        _commit_file(renamed, "overview.tex", "moved\n")
        cited = _git(renamed, "rev-parse", "HEAD")
        _git(renamed, "mv", "overview.tex", "other.tex")
        _git(renamed, "-c", "commit.gpgsign=false", "commit", "-m", "rename")
        head = _git(renamed, "rev-parse", "HEAD")
        note = {
            "164": {
                "lenses": [
                    {
                        "tag": "combinatorics",
                        "source": f"https://github.com/openai/math/blob/{cited}/overview.tex#L1",
                    }
                ]
            }
        }
        try:
            assert_curated_lens_paths(renamed, head, note)
        except AtlasError as exc:
            if "changed to other.tex" not in str(exc):
                return f"a renamed lens path reported {exc}"
        else:
            return "a renamed lens path was accepted"
    return None


def pin_derivation_self_test() -> str | None:
    """A pin edited in a temp copy of upstream.json is the value the checks read."""
    recorded = read_json(UPSTREAM_JSON)
    original = load_upstream_pins()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "upstream.json"
        edited = copy.deepcopy(recorded)
        edited_commit = "c" * 40
        edited["pins"]["alphaproof-nexus"]["commit"] = edited_commit
        edited["pins"]["anthropic"]["digest"] = "d" * 64
        path.write_text(json.dumps(edited), encoding="utf-8")
        derived = load_upstream_pins(path)
        if derived["alphaproof-nexus"]["commit"] != edited_commit:
            return "derived AlphaProof pin did not follow upstream.json"
        if derived["anthropic"]["digest"] != "d" * 64:
            return "derived Anthropic digest did not follow upstream.json"
        if derived["openai-math"]["commit"] != original["openai-math"]["commit"]:
            return "an unedited OpenAI pin changed"
        moved = copy.deepcopy(recorded)
        moved["upstream"]["commit"] = edited_commit
        moved["pins"]["openai-math"]["commit"] = edited_commit
        moved_path = Path(tmp) / "moved.json"
        moved_path.write_text(json.dumps(moved), encoding="utf-8")
        if load_upstream_pins(moved_path)["openai-math"]["commit"] != edited_commit:
            return "derived OpenAI pin did not follow upstream.json"
        changed = copy.deepcopy(recorded)
        changed["families"][0]["title"] = str(changed["families"][0]["title"]) + " "
        computed = snapshot_digest(changed)
        if computed == snapshot_digest(recorded):
            return "computed digest ignored an edit to upstream.json"
        if computed == recorded["pins"]["openai-math"]["digest"]:
            return "computed digest stayed on the pin after the catalogue changed"
        try:
            assert_upstream_digest(changed, load_upstream_pins())
        except AtlasError as exc:
            if "digest drifted" not in str(exc):
                return f"an edited catalogue reported {exc}"
        else:
            return "an edited catalogue still matched the pin digest"
        try:
            assert_cross_source(
                recorded["upstream"]["commit"],
                recorded["pins"]["alphaproof-nexus"]["commit"],
                recorded["families"],
                [],
                {"shared": [], "openai_numbers": [{"number": 970, "families": ["021"]}]},
                derived,
            )
        except AtlasError as exc:
            if "did not run" not in str(exc):
                return f"an edited pin did not steer the cross-source check: {exc}"
        else:
            return "an edited pin was ignored by the cross-source check"
        dropped = copy.deepcopy(recorded)
        del dropped["pins"]["alphaproof-nexus"]
        dropped_path = Path(tmp) / "dropped.json"
        dropped_path.write_text(json.dumps(dropped), encoding="utf-8")
        try:
            load_upstream_pins(dropped_path)
        except AtlasError as exc:
            if "alphaproof-nexus is missing from upstream.json" not in str(exc):
                return f"a missing pin source reported {exc}"
        else:
            return "a source missing from upstream.json was accepted"
        uncounted = copy.deepcopy(recorded)
        del uncounted["pins"]["openai-math"]["overview_line_count"]
        uncounted_path = Path(tmp) / "uncounted.json"
        uncounted_path.write_text(json.dumps(uncounted), encoding="utf-8")
        try:
            load_upstream_pins(uncounted_path)
        except AtlasError as exc:
            if "overview_line_count" not in str(exc):
                return f"a pin without an overview line count reported {exc}"
        else:
            return "a pin without an overview line count was accepted"
        bogus = copy.deepcopy(recorded)
        bogus["pins"]["openai-math"]["overview_line_count"] = True
        bogus_path = Path(tmp) / "bogus.json"
        bogus_path.write_text(json.dumps(bogus), encoding="utf-8")
        try:
            load_upstream_pins(bogus_path)
        except AtlasError as exc:
            if "positive integer" not in str(exc):
                return f"a boolean overview line count reported {exc}"
        else:
            return "a boolean overview line count was accepted"
    with contextlib.redirect_stdout(io.StringIO()):
        empty_counts = report_check_counts(
            {"families": []},
            {"records": []},
            {"releases": []},
            {"records": []},
            {"cross": {"openai_numbers": [], "alphaproof_numbers": [], "anthropic_identifiers": {}}},
            {},
        )
    if "openai-math check saw no families" not in empty_counts:
        return "an empty OpenAI walk was accepted"
    if "cross-source check saw no rows" not in empty_counts:
        return "an empty cross-source walk was accepted"
    if "status allowlist check saw no rows" not in empty_counts:
        return "an empty status walk was accepted"
    with contextlib.redirect_stdout(io.StringIO()):
        needing = report_check_counts(
            {"families": [{"id": "001"}]},
            {"records": [{"id": "1"}]},
            {"releases": [{"id": "zeta23"}]},
            {"records": [{"id": "omega"}]},
            {
                "cross": {
                    "openai_numbers": [{"number": 970}],
                    "alphaproof_numbers": [{"number": 12}],
                    "anthropic_identifiers": {"erdos": [], "oeis": [], "stacks": []},
                }
            },
            {"001": {"community": {"status": "disputed"}}},
        )
    if "empty status allowlist was used while a row needs approval" not in needing:
        return "an empty status allowlist was accepted while a row needs approval"
    return None


def merge_status_self_test() -> str | None:
    evidence = {
        "url": "https://example.com/note",
        "date": "2026-10-08",
        "note": "A short neutral note about the family.",
    }
    community = {"status": "independently-checked", "evidence": [evidence], "history": []}
    upstream = {
        "generated_at": "2026-01-01T00:00:00+00:00",
        "upstream": {},
        "counts": {},
        "areas": [],
        "families": [
            {
                "id": "001",
                "citations": [
                    {
                        "to": "002",
                        "via": "OAI:beta-paper",
                        "source": "preprints/alpha-paper/build/a.bib",
                        "url": "https://example.com/a.bib",
                    }
                ],
            },
            {"id": "002"},
        ],
    }
    curated = {
        "001": {
            "id": "001",
            "lenses": [],
            "related": [{"to": "002", "kind": "shared-topic", "why": "Same topic.", "source": "Hand grouping"}],
            "community": community,
            "caution": None,
        }
    }
    merged = merge_data(upstream, curated, {})
    first, second = merged["families"]
    if first["community"] != community:
        return "merge did not keep the curated community status"
    if second["community"] is not None:
        return "merge invented a community status"
    if "citations" in first or first["cites"][0]["to"] != "002":
        return "merge did not project cites"
    if second["cited_by"][0]["from"] != "001" or second["cited_by"][0]["url"] != "https://example.com/a.bib":
        return "merge did not project cited_by"
    if first["cited_by"] != [] or second["cites"] != []:
        return "merge added an extra citation edge"
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", action="store_true", help="Check generated data and authored text.")
    parser.add_argument("--dist", type=Path, help="Check built HTML.")
    parser.add_argument("--self-test", action="store_true", help="Run guard fixtures.")
    parser.add_argument(
        "--verify-upstream",
        action="store_true",
        help="Sparse-fetch the commit named in upstream.json and fail if the snapshot differs.",
    )
    args = parser.parse_args()
    if not (args.source or args.dist or args.self_test or args.verify_upstream):
        args.source = True
        args.self_test = True
    failures: list[str] = []
    if args.self_test:
        failures.extend(self_test())
    if args.source:
        failures.extend(check_source())
    if args.verify_upstream:
        try:
            verify_recorded_upstream()
            verify_recorded_alphaproof()
            verify_recorded_anthropic()
            verify_recorded_alphaevolve()
            verify_recorded_formalpapers()
            verify_recorded_independent()
        except AtlasError as exc:
            failures.append(str(exc))
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or exc.stdout or "").strip().splitlines()
            failures.append(detail[-1] if detail else "could not fetch upstream")
    if args.dist:
        failures.extend(check_dist(args.dist))
        failures.extend(claims_watch_page_failures(args.dist))
        failures.extend(analytics_beacon_failures(args.dist))
    if failures:
        for failure in failures:
            print(f"error: {failure}", file=sys.stderr)
        return 1
    print("checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
