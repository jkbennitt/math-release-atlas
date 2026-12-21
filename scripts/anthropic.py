#!/usr/bin/env python3
"""Build the Anthropic snapshot from pinned upstream trees.

Counts come from ``git ls-tree`` at the commits named in the snapshot.
Fermat's Last Theorem is not checked out in full: only its statement files
are fetched, and the Lean-file totals come from the tree listing. Statement
files are linked, not copied. A directory that is not one of the named
releases is recorded as skipped and is not given a section.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from atlaslib import (
    FLT_PREVIEW_NOTE,
    ROOT,
    AtlasError,
    claim_word_hits,
    git,
    load_upstream_pins,
    materialize_upstream,
    read_json,
    run_git,
    write_json,
)

ANTHROPIC_JSON = ROOT / "data" / "anthropic.json"
FORMAL_MATH_URL = "https://github.com/anthropics/formal-math.git"
FORMAL_MATH_WEB = "https://github.com/anthropics/formal-math"
FLT_URL = "https://github.com/anthropics/fermats-last-theorem.git"
FLT_WEB = "https://github.com/anthropics/fermats-last-theorem"
FLASHPROVE_URL = "https://github.com/anthropics/FlashProve.git"
FLASHPROVE_WEB = "https://github.com/anthropics/FlashProve"
ANTHROPIC_SOURCE_ID = "anthropic"

RELEASE_IDS = (
    "zeta23",
    "3sum-apsp",
    "eth",
    "vp-vnp",
    "lattices",
    "isp-hilbert-spaces",
    "fermat-last-theorem",
    "flashprove",
)
FORMAL_MATH_PROJECTS = ("zeta23", "3sum-apsp", "eth", "vp-vnp", "lattices", "isp-hilbert-spaces")
IGNORED_TOP_LEVEL = {".github"}
ETH_HEADLINE = ["MainResults.ethIsFalse", "MainResults.mainTheorem"]
ETH_AXIOMS = ["propext", "Quot.sound", "Classical.choice"]
ETH_TOOLCHAIN = "leanprover/lean4:v4.33.1"
VP_HEADLINE = [
    "Solution.mainTheorem",
    "Solution.mainTheoremApprox",
    "Solution.separation",
    "Solution.separationClosure",
    "Solution.permanent_over_real",
]
VP_TOOLCHAIN = "leanprover/lean4:v4.33.1"
LATTICES_TOOLCHAIN = "leanprover/lean4:v4.34.1"
ISP_HEADLINE = [
    "Solution.onL2",
    "Solution.not_ISP",
    "Solution.hilbert_space_form",
]
ISP_TOOLCHAIN = "leanprover/lean4:v4.34.1"
FLASHPROVE_HEADLINES = (
    "flashProveBindsAndIsSound",
    "flashProveIsComplete",
    "flashProveHides",
    "batchProversAreComplete",
    "batchProversHideOthers",
    "KL.Final.Top.isPreprocessingArgument",
)
FLASHPROVE_TOOLCHAIN = "leanprover/lean4:v4.33.1"
FLASHPROVE_STATEMENT_PATH = "lean/Library/VerifiableInference/Statements.lean"
FLASHPROVE_CLAIMS_PATH = "lean-spec/CLAIMS.md"
PINNED_TOOLCHAINS = {
    "zeta23": "leanprover/lean4:v4.33.0-rc2",
    "3sum-apsp": "leanprover/lean4:v4.33.1",
    "eth": ETH_TOOLCHAIN,
    "vp-vnp": VP_TOOLCHAIN,
    "lattices": LATTICES_TOOLCHAIN,
    "isp-hilbert-spaces": ISP_TOOLCHAIN,
    "fermat-last-theorem": "leanprover/lean4:v4.33.1",
    "flashprove": FLASHPROVE_TOOLCHAIN,
}
ETH_STATEMENT = (
    "Lean formalization in the upstream repo of a deterministic 2^{o(n)}-time algorithm "
    "for 3-SAT on n variables. eth/README.md says this refutes the Exponential Time Hypothesis "
    "and says the result is purely asymptotic. MainResults.lean states the claim for Mathlib "
    "multi-stack Turing machines."
)
ETH_GAP_LABEL = (
    "MainResults.lean says a random-access simulation and formula rewriting "
    "are not part of the Lean statements. The statements use Mathlib multi-stack Turing machines."
)
VP_STATEMENT = (
    "Lean files deposited upstream for circuit-size claims about the Hamiltonian cycle polynomial "
    "and the permanent. The folder README says those claims separate VP from VNP and do not settle "
    "P versus NP."
)
VP_GAP_LABEL = "The folder README says this does not settle P versus NP."
LATTICES_STATEMENT = (
    "Lean files deposited upstream for claims in four papers on lattice problems and "
    "lattice-based cryptography. The folder README says the algorithms are programs of a quantum word RAM."
)
LATTICES_GAP_LABEL = (
    "The folder README says some running-time bounds differ from the printed ones by logarithmic factors, "
    "two remarks are not formalized, and Remark 7.17 of paper 4 is conditional on an open question. "
    "docs/departures.md lists the differences."
)
ISP_STATEMENT = (
    "Lean files deposited upstream for a claimed counterexample on ℓ²: a bounded operator whose only "
    "closed invariant subspaces are {0} and ℓ². The folder README says this is a negative answer to "
    "the invariant subspace problem on separable complex Hilbert space."
)
ISP_GAP_LABEL = "DEVIATIONS.md lists places where the Lean route or a statement differs from the paper."

FORMAL_MATH_SPARSE_PATHS = [
    "/LICENSE",
    "/README.md",
    "/zeta23/**",
    "/3sum-apsp/**",
    "/eth/**",
    "/vp-vnp/**",
    "/lattices/**",
    "/isp-hilbert-spaces/**",
    "/.github/pins/lattices.env",
    "/.github/pins/isp-hilbert-spaces.env",
]
FLT_SPARSE_PATHS = [
    "/LICENSE",
    "/README.md",
    "/NOTICE",
    "/lean-toolchain",
    "/formalization.yaml",
    "/FinalCheck.lean",
]
FLASHPROVE_SPARSE_PATHS = [
    "/README.md",
    "/VERSION",
    "/LICENSE",
    "/lean/lean-toolchain",
    "/lean/CREDITS.md",
    "/lean/CREDITS-FILES.tsv",
    "/lean/README.md",
    "/lean/CLAIMS.md",
    "/lean/Library/VerifiableInference/Statements.lean",
    "/lean-spec/CLAIMS.md",
]

CHECK_WORDING = "Lean files deposited upstream. This atlas did not run Lean."
IDENTIFIER_METHOD = (
    "explicit erdos_<digits>, oeis_<digits>, an OEIS A-number, or a Stacks project URL "
    "in pinned paths and in the statement files fetched for each release"
)
ANTHROPIC_EMPTY_TEXT = (
    "no shared Erdős, OEIS, or Stacks ids with OpenAI Math or AlphaProof Nexus"
)
NOT_FORMALIZED_LABEL = "real-number inputs and some running-time claims are not formalized"
PAIR_CEILING_LABEL = "bandwidth-one ceiling is a separate topic and is not a comparator configuration"

# Verbatim sentences. The atlas quotes them and does not adopt them as its own wording.
ZETA_ARXIV_COMMENT = (
    "Proof discovered autonomously by Claude (Anthropic); verified and communicated "
    "by the listed authors."
)
THREESUM_DISCOVERY = (
    "Claude, an AI model developed by Anthropic, discovered the algorithm that refutes "
    "the 3SUM, APSP, and Exact Triangle hypotheses."
)
THREESUM_RESPONSIBILITY = "The authors take full responsibility for this paper."
ZETA_QUOTE_SOURCE = "zeta arXiv comment"
THREESUM_QUOTE_SOURCE = "3SUM paper"
ETH_ASYMPTOTIC = (
    "The result is purely asymptotic and says nothing about solving formulas in practice."
)
ETH_DISCOVERY = "The result was discovered by an internal research Claude model."
ETH_QUOTE_SOURCE = "eth README"
QUOTATIONS = (
    {"text": ZETA_ARXIV_COMMENT, "source": ZETA_QUOTE_SOURCE},
    {"text": THREESUM_DISCOVERY, "source": THREESUM_QUOTE_SOURCE},
    {"text": THREESUM_RESPONSIBILITY, "source": THREESUM_QUOTE_SOURCE},
    {"text": ETH_DISCOVERY, "source": ETH_QUOTE_SOURCE},
)

ERDOS_RE = re.compile(
    r"erdos[_-]?(?P<num>\d+)|erdosproblems\.com/(?:problem/)?(?P<url>\d+)",
    re.IGNORECASE,
)
OEIS_RE = re.compile(r"\boeis[_-]?(?P<num>\d+)\b|\bA(?P<a>\d{6})\b", re.IGNORECASE)
STACKS_RE = re.compile(
    r"stacksproject|stacks-project|stacks\.math\.columbia",
    re.IGNORECASE,
)
README_MODULES_RE = re.compile(r"All ([\d,]+) modules of this repository built")
CHALLENGE_NOT_PACKAGE_RE = re.compile(r"Challenge\.lean`?[^.]*is not part of the package")
# FinalCheck.lean sits outside Theorems, P2M, and Definitions and is still a package module.
PACKAGE_ROOT_FILES = ("FinalCheck.lean",)
APACHE_MARKERS = ("Apache License", "Version 2.0")
ZETA_SUBJECT = (
    "a lower bound on the proportion of zeta zeros that are simple and on the critical line "
    "(more than two thirds)"
)
NOT_RH = "It is not the Riemann Hypothesis."


def anthropic_preview(payload: dict[str, Any]) -> dict[str, Any]:
    """Card facts for this source. Every number is taken from the snapshot counts."""
    counts = payload["counts"]
    name = payload["source"]["name"]
    lean = int(counts["lean_files"])
    releases = int(counts["releases"])
    new_results = int(counts["new_results"])
    formalizations = int(counts["formalizations"])
    protocol = int(counts.get("protocol_soundness", 0))
    release_noun = "release" if releases == 1 else "releases"
    result_noun = "new result" if new_results == 1 else "new results"
    formalization_noun = "formalization" if formalizations == 1 else "formalizations"
    protocol_noun = "protocol-soundness release" if protocol == 1 else "protocol-soundness releases"
    protocol_clause = f", {protocol} {protocol_noun}" if protocol else ""
    fragment = (
        f"{lean} Lean files from {name} "
        f"({releases} {release_noun}, {new_results} {result_noun}, "
        f"{formalizations} {formalization_noun}{protocol_clause}). "
        f"{FLT_PREVIEW_NOTE}"
    )
    return {
        "fragment": fragment,
        "tiles": [
            {"value": str(lean), "label": "Lean files"},
            {"value": str(releases), "label": release_noun},
            {"value": str(new_results), "label": result_noun},
            {"value": str(formalizations), "label": formalization_noun},
        ],
        "detail": f"{FLT_PREVIEW_NOTE}.",
        "bindings": [
            {"value": str(lean), "path": ["anthropic", "counts", "lean_files"]},
            {"value": str(releases), "path": ["anthropic", "counts", "releases"]},
            {"value": str(new_results), "path": ["anthropic", "counts", "new_results"]},
            {"value": str(formalizations), "path": ["anthropic", "counts", "formalizations"]},
        ],
    }


def snapshot_body(payload: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if key not in {"generated_at", "snapshot_digest"}}


def snapshot_digest(payload: dict[str, Any]) -> str:
    encoded = json.dumps(snapshot_body(payload), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def file_sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def blob_url(web: str, commit: str, path: str) -> str:
    return f"{web}/blob/{commit}/{path}"


def tree_url(web: str, commit: str, path: str) -> str:
    return f"{web}/tree/{commit}/{path}"


def list_paths(repo: Path) -> list[str]:
    output = git(repo, "ls-tree", "-r", "--name-only", "HEAD")
    return [line for line in output.splitlines() if line]


def find_identifiers(*texts: str) -> dict[str, list[str]]:
    """Explicit catalogue ids. A camel-case fragment such as pseudoEisenstein is not an id."""
    erdos: set[int] = set()
    oeis: set[str] = set()
    stacks: set[str] = set()
    for text in texts:
        for match in ERDOS_RE.finditer(text):
            raw = match.group("url") or match.group("num")
            erdos.add(int(raw))
        for match in OEIS_RE.finditer(text):
            oeis.add(match.group("num") or match.group("a"))
        for match in STACKS_RE.finditer(text):
            stacks.add(match.group(0))
    return {
        "erdos": [str(number) for number in sorted(erdos)],
        "oeis": sorted(oeis),
        "stacks": sorted(set(stacks)),
    }


def classify_flt(paths: list[str]) -> dict[str, Any]:
    lean = [path for path in paths if path.endswith(".lean")]
    other = sorted(
        path
        for path in lean
        if not path.startswith(("Theorems/", "P2M/", "Definitions/"))
    )
    return {
        "lean_files": len(lean),
        "theorem_files": sum(1 for path in lean if path.startswith("Theorems/")),
        "proof_files": sum(1 for path in lean if path.startswith("P2M/")),
        "definition_files": sum(1 for path in lean if path.startswith("Definitions/")),
        "other_lean_files": other,
    }


def count_lines(payload: dict[str, Any]) -> list[str]:
    """Visible count rows. Each figure is taken from the snapshot counts."""
    by_id = {release["id"]: release for release in payload["releases"]}
    zeta = by_id["zeta23"]["counts"]
    three = by_id["3sum-apsp"]["counts"]
    eth = by_id["eth"]["counts"]
    flt = by_id["fermat-last-theorem"]["counts"]
    totals = payload["counts"]
    return [
        f"zeta23: {zeta['lean_files']} Lean files.",
        f"zeta23: {zeta['headline_theorems']} headline theorems in the comparator configuration.",
        f"zeta23: {zeta['xi_prime_statements']} statements in the xi-prime comparator configuration.",
        f"3sum-apsp: {three['lean_files']} Lean files.",
        f"3sum-apsp: {three['headline_theorems']} headline theorems in EndStatement.",
        f"3sum-apsp: {three['paper_statement_theorems']} theorem names in the paper-statements comparator.",
        f"eth: {eth['lean_files']} Lean files.",
        f"eth: {eth['headline_theorems']} headline theorems in the comparator configuration.",
        f"vp-vnp: {by_id['vp-vnp']['counts']['lean_files']} Lean files.",
        f"vp-vnp: {by_id['vp-vnp']['counts']['headline_theorems']} comparator theorem names.",
        f"lattices: {by_id['lattices']['counts']['lean_files']} Lean files.",
        f"lattices: {by_id['lattices']['counts']['headline_theorems']} comparator theorem names.",
        f"isp-hilbert-spaces: {by_id['isp-hilbert-spaces']['counts']['lean_files']} Lean files.",
        f"isp-hilbert-spaces: {by_id['isp-hilbert-spaces']['counts']['headline_theorems']} comparator theorem names.",
        f"fermat-last-theorem: {flt['lean_files']} Lean files.",
        f"fermat-last-theorem: {flt['theorem_files']} theorem files.",
        f"fermat-last-theorem: {flt['proof_files']} Paper-to-Lean files.",
        f"fermat-last-theorem: {flt['definition_files']} definition files.",
        f"flashprove: {by_id['flashprove']['counts']['lean_files']} Lean files.",
        f"flashprove: {by_id['flashprove']['counts']['first_party_lean_files']} first-party Lean files.",
        f"flashprove: {by_id['flashprove']['counts']['vendored_lean_files']} vendored Lean files under ThirdParty folders or third_party/.",
        f"All releases: {totals['lean_files']} Lean files.",
        f"All releases: {totals['new_results']} new results.",
        f"All releases: {totals['formalizations']} formalization.",
        f"All releases: {totals['protocol_soundness']} protocol soundness.",
    ]


def _oxford(paths: list[str]) -> str:
    if not paths:
        return "none"
    if len(paths) == 1:
        return paths[0]
    if len(paths) == 2:
        return f"{paths[0]} and {paths[1]}"
    return ", ".join(paths[:-1]) + ", and " + paths[-1]


def module_count_label(readme_modules: int, classified: dict[str, Any], readme_text: str) -> str:
    """Explain the README module count from the tree.

    The README count is the files under Theorems, P2M, and Definitions plus
    FinalCheck.lean. Remaining .lean files, including lakefile.lean and the
    comparator files, are not package modules. The Challenge.lean sentence is
    copied only when the README states it.
    """
    package_dirs = (
        classified["theorem_files"] + classified["proof_files"] + classified["definition_files"]
    )
    other = list(classified["other_lean_files"])
    package_other = [path for path in other if path in PACKAGE_ROOT_FILES]
    non_package = [path for path in other if path not in PACKAGE_ROOT_FILES]
    package_total = package_dirs + len(package_other)
    included = _oxford(package_other)
    extra_names = _oxford(non_package)
    challenge_note = ""
    if any(path.endswith("Challenge.lean") for path in non_package) and CHALLENGE_NOT_PACKAGE_RE.search(
        readme_text
    ):
        challenge_note = " The README says Challenge.lean is not part of the package."
    if package_total == readme_modules:
        return (
            f"README says {readme_modules} modules, which is the {package_dirs} files under "
            f"Theorems, Paper-to-Lean (P2M), and Definitions plus {included}. "
            f"The tree has {classified['lean_files']} .lean files. "
            f"The {len(non_package)} extra .lean files are {extra_names}. "
            f"They are not package modules.{challenge_note}"
        )
    return (
        f"README says {readme_modules} modules. "
        f"Files under Theorems, Paper-to-Lean (P2M), and Definitions: {package_dirs}. "
        f"Other .lean files treated as package modules: {included}. "
        f"Those total {package_total}, which does not equal the README count. "
        f"The tree has {classified['lean_files']} .lean files. "
        f"The {len(non_package)} .lean files outside that package count are {extra_names}. "
        f"They are not package modules.{challenge_note}"
    )


def _require_apache(text: str, label: str) -> None:
    head = text[:800]
    missing = [marker for marker in APACHE_MARKERS if marker not in head]
    if missing:
        raise AtlasError(f"{label} is missing an Apache-2.0 header")


def _license_record(web: str, commit: str, path: str, text: str) -> dict[str, str]:
    _require_apache(text, path)
    return {
        "path": path,
        "url": blob_url(web, commit, path),
        "sha256": file_sha256(text),
    }


def _load_json(text: str, label: str) -> dict[str, Any]:
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AtlasError(f"{label} is not JSON") from exc
    if not isinstance(parsed, dict):
        raise AtlasError(f"{label} is not a JSON object")
    return parsed


def _theorem_names(config: dict[str, Any], label: str) -> list[str]:
    names = config.get("theorem_names")
    if not isinstance(names, list) or not names or not all(isinstance(item, str) for item in names):
        raise AtlasError(f"{label} has no theorem names")
    return list(names)


def _commit_meta(repo: Path) -> tuple[str, str]:
    lines = git(repo, "log", "-1", "--format=%cI%n%s").splitlines()
    date = lines[0][:10] if lines and lines[0] else ""
    subject = lines[1] if len(lines) > 1 else ""
    return date, subject


def _top_level_dirs(paths: list[str]) -> list[str]:
    found = {path.split("/", 1)[0] for path in paths if "/" in path}
    return sorted(found)


def resolve_tag(url: str, name: str) -> dict[str, str]:
    """Return the annotated tag object and the commit it peels to."""
    result = run_git(
        ["git", "ls-remote", url, f"refs/tags/{name}*"],
        None,
        "could not read the upstream tag",
    )
    tag_object = ""
    peeled = ""
    for line in result.stdout.splitlines():
        sha, ref = line.split()
        if ref == f"refs/tags/{name}^{{}}":
            peeled = sha
        elif ref == f"refs/tags/{name}":
            tag_object = sha
    if not re.fullmatch(r"[0-9a-f]{40}", tag_object):
        raise AtlasError(f"tag {name} was not found")
    if not peeled:
        peeled = tag_object
    if not re.fullmatch(r"[0-9a-f]{40}", peeled):
        raise AtlasError(f"tag {name} did not peel to a commit")
    return {"name": name, "tag_object": tag_object, "commit": peeled}


def anthropic_join(
    anthropic: dict[str, Any],
    openai_erdos: set[int],
    apn_erdos: set[int],
    other_text: str,
) -> dict[str, Any]:
    """Intersect Anthropic ids with ids already explicit in the other two catalogues."""
    ours = anthropic["identifiers"]
    our_erdos = {int(item) for item in ours["erdos"]}
    other = find_identifiers(other_text)
    shared: list[dict[str, str]] = []
    for number in sorted(our_erdos & (openai_erdos | apn_erdos)):
        shared.append({"kind": "erdos", "id": str(number)})
    for item in sorted(set(ours["oeis"]) & set(other["oeis"])):
        shared.append({"kind": "oeis", "id": item})
    for item in sorted(set(ours["stacks"]) & set(other["stacks"])):
        shared.append({"kind": "stacks", "id": item})
    return {
        "anthropic_identifiers": {
            "erdos": list(ours["erdos"]),
            "oeis": list(ours["oeis"]),
            "stacks": list(ours["stacks"]),
            "method": ours["method"],
        },
        "shared_with_anthropic": shared,
        "anthropic_empty_text": "" if shared else ANTHROPIC_EMPTY_TEXT,
    }


def _zeta_notes(yaml_text: str, tag: dict[str, str], commit: str) -> list[str]:
    for marker in ("Claude", "Ralph Furman", "Levent Alpöge"):
        if marker not in yaml_text:
            raise AtlasError(f"zeta23 formalization.yaml is missing {marker}")
    return [
        f"Subject: {ZETA_SUBJECT}. {NOT_RH}",
        (
            "formalization.yaml says Claude wrote the Lean code. It names Ralph Furman as a reviewer "
            "of the challenge module and Levent Alpöge as an author of the paper."
        ),
        (
            f"Annotated tag {tag['name']} peels to {tag['commit']}. "
            f"File counts here are from {commit}, not from that tag."
        ),
    ]


def _three_notes() -> list[str]:
    return [
        NOT_FORMALIZED_LABEL[0].upper() + NOT_FORMALIZED_LABEL[1:] + ".",
        "No announcement on anthropic.com is recorded for this release.",
    ]


def _eth_notes() -> list[str]:
    return [
        (
            "Upstream file eth/README.md: a deterministic algorithm for 3-SAT on n variables in time "
            "2^{o(n)}. That file says this refutes the Exponential Time Hypothesis. It says the result "
            "is purely asymptotic and says nothing about formulas in practice, and it states a #3-SAT "
            "counting bound of 2^{O(n log log n / √log n)}."
        ),
        (
            "MainResults.lean defines ETH as s₃ > 0 and ETHIsFalse as its negation. It defines "
            "MainTheorem as one finite-alphabet Mathlib multi-stack Turing machine and one constant, "
            "both chosen before k and the formula, that count satisfying assignments of the k-CNF "
            "formulas the file names, inside the step bound the file states. The file says a "
            "random-access simulation and formula rewriting are not part of the Lean statements."
        ),
        (
            "comparator.json names MainResults.ethIsFalse and MainResults.mainTheorem. "
            "Challenge.lean states those two entries with sorry. eth/README.md names the axioms "
            "propext, Classical.choice, and Quot.sound, and pins Lean v4.33.1 with the matching Mathlib. "
            + CHECK_WORDING
        ),
    ]


def _require_markers(text: str, markers: tuple[str, ...], label: str) -> None:
    missing = [marker for marker in markers if marker not in text]
    if missing:
        raise AtlasError(f"{label} is missing {missing[0]}")


def require_eth_lean(payload: dict[str, Any]) -> None:
    """Reject an eth release with no Lean files, or a snapshot that dropped eth."""
    releases = payload.get("releases")
    if not isinstance(releases, list):
        raise AtlasError("Anthropic snapshot is missing eth")
    eth = next((item for item in releases if isinstance(item, dict) and item.get("id") == "eth"), None)
    if not isinstance(eth, dict):
        raise AtlasError("Anthropic snapshot is missing eth")
    counts = eth.get("counts")
    lean = counts.get("lean_files") if isinstance(counts, dict) else None
    files = eth.get("statement_files")
    has_lean = isinstance(files, list) and any(
        isinstance(item, dict) and str(item.get("path", "")).endswith(".lean") for item in files
    )
    if isinstance(lean, bool) or not isinstance(lean, int) or lean <= 0 or not has_lean:
        raise AtlasError("eth release is missing Lean files")


def _reject_eth_claim_words(release: dict[str, Any]) -> None:
    parts = [str(release.get("title") or ""), str(release.get("statement") or "")]
    notes = release.get("scope_notes") or []
    if isinstance(notes, list):
        parts.extend(str(note) for note in notes)
    gaps = release.get("gaps") or []
    if isinstance(gaps, list):
        for gap in gaps:
            if isinstance(gap, dict):
                parts.append(str(gap.get("label") or ""))
    hits = claim_word_hits("\n".join(parts))
    if hits:
        raise AtlasError(f"{release.get('id')} release uses a claim word: {hits[0]}")


def _flashprove_vendored(path: str) -> bool:
    """Vendored Lean sits under third_party/ or a directory named ThirdParty."""
    return path.startswith("third_party/") or "ThirdParty" in path.split("/")


def classify_flashprove(paths: list[str]) -> dict[str, int]:
    """Split Lean files by ThirdParty folders and the third_party/ tree."""
    lean = [path for path in paths if path.endswith(".lean")]
    arklib_prefix = "lean/Library/ThirdParty/ArkLib/"
    backport_prefix = "lean/Library/ThirdParty/MathlibBackport/"
    vendored = [path for path in lean if _flashprove_vendored(path)]
    arklib = [path for path in vendored if path.startswith(arklib_prefix)]
    backport = [path for path in vendored if path.startswith(backport_prefix)]
    other = [
        path
        for path in vendored
        if not path.startswith(arklib_prefix) and not path.startswith(backport_prefix)
    ]
    return {
        "lean_files": len(lean),
        "first_party_lean_files": len(lean) - len(vendored),
        "vendored_lean_files": len(vendored),
        "arklib_lean_files": len(arklib),
        "mathlib_backport_lean_files": len(backport),
        "other_vendored_lean_files": len(other),
    }


def _credits_listed(text: str) -> int:
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines or not (lines[0].startswith("file") or lines[0].startswith("Lean file")):
        raise AtlasError("FlashProve CREDITS-FILES.tsv has no header")
    return len(lines) - 1


def _named_count(text: str, pattern: str, label: str) -> int:
    match = re.search(pattern, text)
    if match is None:
        raise AtlasError(f"FlashProve CREDITS.md does not name the {label} file count")
    raw = match.group(1)
    if raw == "three":
        return 3
    return int(raw)


def _headline_named(text: str, name: str) -> bool:
    return re.search(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])", text) is not None


def flashprove_statement(version: str) -> str:
    return (
        "Formalized cryptographic-protocol soundness in Lean 4 for a research prototype "
        "of a zero-knowledge argument of AI inference (Llama 4 Maverick on eight H100s). "
        "This is not a research-mathematics result. "
        f"The repository says version {version} is released as research and isn't maintained."
    )


def flashprove_gap_label(version: str) -> str:
    return (
        "Formalized cryptographic-protocol soundness. Not a research-mathematics result. "
        f"The repository says version {version} is released as research and isn't maintained."
    )


def assemble(
    fm_paths: list[str],
    flt_paths: list[str],
    fp_paths: list[str],
    files: dict[str, str],
    fm_commit: str,
    flt_commit: str,
    fp_commit: str,
    tag: dict[str, str],
    fm_date: str,
    fm_subject: str,
    flt_date: str,
    flt_subject: str,
    fp_date: str,
    fp_subject: str,
) -> dict[str, Any]:
    """Build the snapshot from path lists and the statement files already fetched."""
    if (
        not re.fullmatch(r"[0-9a-f]{40}", fm_commit)
        or not re.fullmatch(r"[0-9a-f]{40}", flt_commit)
        or not re.fullmatch(r"[0-9a-f]{40}", fp_commit)
    ):
        raise AtlasError("Anthropic commits must be full shas")
    for key in (
        "fm:LICENSE",
        "fm:zeta23/LICENSE",
        "fm:zeta23/lean-toolchain",
        "fm:zeta23/comparator.json",
        "fm:zeta23/comparator-xiprime.json",
        "fm:zeta23/formalization.yaml",
        "fm:3sum-apsp/LICENSE",
        "fm:3sum-apsp/lean-toolchain",
        "fm:3sum-apsp/README.md",
        "fm:3sum-apsp/comparator-endstatement.json",
        "fm:3sum-apsp/comparator-paperstatements.json",
        "fm:eth/LICENSE",
        "fm:eth/README.md",
        "fm:eth/lean-toolchain",
        "fm:eth/comparator.json",
        "fm:eth/MainResults.lean",
        "fm:eth/Challenge.lean",
        "fm:README.md",
        "fm:.github/pins/lattices.env",
        "fm:.github/pins/isp-hilbert-spaces.env",
        "fm:vp-vnp/LICENSE",
        "fm:vp-vnp/README.md",
        "fm:vp-vnp/lean-toolchain",
        "fm:vp-vnp/comparator.json",
        "fm:lattices/LICENSE",
        "fm:lattices/README.md",
        "fm:lattices/lean-toolchain",
        "fm:lattices/comparator-machine.json",
        "fm:lattices/comparator-paper1.json",
        "fm:lattices/comparator-papers2to4.json",
        "fm:isp-hilbert-spaces/LICENSE",
        "fm:isp-hilbert-spaces/README.md",
        "fm:isp-hilbert-spaces/lean-toolchain",
        "fm:isp-hilbert-spaces/comparator.json",
        "flt:LICENSE",
        "flt:README.md",
        "flt:lean-toolchain",
        "flt:formalization.yaml",
        "fp:README.md",
        "fp:VERSION",
        "fp:LICENSE",
        "fp:lean/lean-toolchain",
        "fp:lean/CREDITS.md",
        "fp:lean/CREDITS-FILES.tsv",
        "fp:lean/README.md",
        "fp:lean/CLAIMS.md",
        "fp:lean-spec/CLAIMS.md",
        f"fp:{FLASHPROVE_STATEMENT_PATH}",
    ):
        if key not in files:
            raise AtlasError(f"Anthropic snapshot is missing {key}")

    skipped = [
        name
        for name in _top_level_dirs(fm_paths)
        if name not in FORMAL_MATH_PROJECTS and name not in IGNORED_TOP_LEVEL
    ]
    if any(path == "percolation" or path.startswith("percolation/") for path in fm_paths):
        if "percolation" not in skipped:
            skipped.append("percolation")
            skipped.sort()

    zeta_paths = [path for path in fm_paths if path.startswith("zeta23/")]
    three_paths = [path for path in fm_paths if path.startswith("3sum-apsp/")]
    eth_paths = [path for path in fm_paths if path.startswith("eth/")]
    zeta_lean = [path for path in zeta_paths if path.endswith(".lean")]
    three_lean = [path for path in three_paths if path.endswith(".lean")]
    eth_lean = [path for path in eth_paths if path.endswith(".lean")]
    if not zeta_lean or not three_lean or not eth_lean:
        raise AtlasError("formal-math is missing Lean files for a pinned project")

    headline = _theorem_names(_load_json(files["fm:zeta23/comparator.json"], "comparator.json"), "comparator.json")
    xi_prime = _theorem_names(
        _load_json(files["fm:zeta23/comparator-xiprime.json"], "comparator-xiprime.json"),
        "comparator-xiprime.json",
    )
    end_names = _theorem_names(
        _load_json(files["fm:3sum-apsp/comparator-endstatement.json"], "comparator-endstatement.json"),
        "comparator-endstatement.json",
    )
    paper_names = _theorem_names(
        _load_json(files["fm:3sum-apsp/comparator-paperstatements.json"], "comparator-paperstatements.json"),
        "comparator-paperstatements.json",
    )
    eth_config = _load_json(files["fm:eth/comparator.json"], "eth comparator.json")
    eth_names = _theorem_names(eth_config, "eth comparator.json")
    if eth_names != list(ETH_HEADLINE):
        raise AtlasError(f"eth comparator theorems are {eth_names}")
    eth_axioms = eth_config.get("permitted_axioms")
    if eth_axioms != list(ETH_AXIOMS):
        raise AtlasError(f"eth comparator axioms are {eth_axioms}")
    for required in (
        "eth/README.md",
        "eth/MainResults.lean",
        "eth/Challenge.lean",
        "eth/Solution.lean",
        "eth/comparator.json",
        "eth/LICENSE",
        "eth/lean-toolchain",
        "eth/paper.pdf",
    ):
        if required not in fm_paths:
            raise AtlasError(f"formal-math is missing {required}")
    _require_markers(
        files["fm:eth/README.md"],
        (
            "Exponential Time Hypothesis (ETH)",
            "refutes the Exponential Time Hypothesis",
            "purely asymptotic",
            "MainResults.lean",
            "ETHIsFalse",
            "MainTheorem",
            ETH_ASYMPTOTIC,
            ETH_DISCOVERY,
        ),
        "eth README",
    )
    _require_markers(
        files["fm:eth/MainResults.lean"],
        ("def ETH : Prop", "def ETHIsFalse", "def MainTheorem", "not part of the Lean statements"),
        "eth MainResults.lean",
    )
    _require_markers(
        files["fm:eth/Challenge.lean"],
        ("theorem MainResults.ethIsFalse", "theorem MainResults.mainTheorem", "sorry"),
        "eth Challenge.lean",
    )
    vp_paths = [path for path in fm_paths if path.startswith("vp-vnp/")]
    lattices_paths = [path for path in fm_paths if path.startswith("lattices/")]
    isp_paths = [path for path in fm_paths if path.startswith("isp-hilbert-spaces/")]
    vp_lean = [path for path in vp_paths if path.endswith(".lean")]
    lattices_lean = [path for path in lattices_paths if path.endswith(".lean")]
    isp_lean = [path for path in isp_paths if path.endswith(".lean")]
    if not vp_lean or not lattices_lean or not isp_lean:
        raise AtlasError("formal-math is missing Lean files for a pinned project")
    for project in ("vp-vnp", "lattices", "isp-hilbert-spaces"):
        if f"{project}/formalization.yaml" in fm_paths:
            raise AtlasError(
                f"{project} has formalization.yaml; the missing-file note has to be rewritten before this pin can move"
            )
    vp_config = _load_json(files["fm:vp-vnp/comparator.json"], "vp-vnp comparator.json")
    vp_names = _theorem_names(vp_config, "vp-vnp comparator.json")
    if vp_names != list(VP_HEADLINE):
        raise AtlasError(f"vp-vnp comparator theorems are {vp_names}")
    if vp_config.get("permitted_axioms") != list(ETH_AXIOMS):
        raise AtlasError(f"vp-vnp comparator axioms are {vp_config.get('permitted_axioms')}")
    lattices_machine = _theorem_names(
        _load_json(files["fm:lattices/comparator-machine.json"], "lattices comparator-machine.json"),
        "lattices comparator-machine.json",
    )
    lattices_paper1 = _theorem_names(
        _load_json(files["fm:lattices/comparator-paper1.json"], "lattices comparator-paper1.json"),
        "lattices comparator-paper1.json",
    )
    lattices_rest = _theorem_names(
        _load_json(files["fm:lattices/comparator-papers2to4.json"], "lattices comparator-papers2to4.json"),
        "lattices comparator-papers2to4.json",
    )
    lattices_names = [*lattices_machine, *lattices_paper1, *lattices_rest]
    for label, config_text in (
        ("lattices comparator-machine.json", files["fm:lattices/comparator-machine.json"]),
        ("lattices comparator-paper1.json", files["fm:lattices/comparator-paper1.json"]),
        ("lattices comparator-papers2to4.json", files["fm:lattices/comparator-papers2to4.json"]),
    ):
        if _load_json(config_text, label).get("permitted_axioms") != list(ETH_AXIOMS):
            raise AtlasError(f"{label} axioms drifted")
    isp_config = _load_json(files["fm:isp-hilbert-spaces/comparator.json"], "isp comparator.json")
    isp_names = _theorem_names(isp_config, "isp comparator.json")
    if isp_names != list(ISP_HEADLINE):
        raise AtlasError(f"isp-hilbert-spaces comparator theorems are {isp_names}")
    if isp_config.get("permitted_axioms") != list(ETH_AXIOMS):
        raise AtlasError(f"isp comparator axioms are {isp_config.get('permitted_axioms')}")
    vp_toolchain = files["fm:vp-vnp/lean-toolchain"].strip()
    lattices_toolchain = files["fm:lattices/lean-toolchain"].strip()
    isp_toolchain = files["fm:isp-hilbert-spaces/lean-toolchain"].strip()
    if vp_toolchain != VP_TOOLCHAIN or lattices_toolchain != LATTICES_TOOLCHAIN or isp_toolchain != ISP_TOOLCHAIN:
        raise AtlasError(
            f"pinned project toolchains are {vp_toolchain}, {lattices_toolchain}, {isp_toolchain}"
        )
    _require_markers(
        files["fm:vp-vnp/README.md"],
        ("Hamiltonian cycle polynomial", "This does not settle P vs NP", "no human mathematician has checked"),
        "vp-vnp README",
    )
    _require_markers(
        files["fm:README.md"],
        ("has no `formalization.yaml`", "workflow_dispatch", "`lattices/` is not submitted to Palomar"),
        "formal-math README",
    )
    _require_markers(
        files["fm:.github/pins/lattices.env"],
        ("MANUAL_ONLY=1", "pull requests and pushes do not run it."),
        "lattices.env",
    )
    _require_markers(
        files["fm:lattices/README.md"],
        ("four papers", "quantum word RAM", "docs/departures.md", "Remark 7.17"),
        "lattices README",
    )
    _require_markers(
        files["fm:isp-hilbert-spaces/README.md"],
        ("invariant subspace", "only closed invariant subspaces", "DEVIATIONS.md"),
        "isp-hilbert-spaces README",
    )
    for required in (
        "vp-vnp/README.md",
        "vp-vnp/Statement.lean",
        "vp-vnp/Challenge.lean",
        "vp-vnp/Solution.lean",
        "vp-vnp/comparator.json",
        "vp-vnp/LICENSE",
        "vp-vnp/lean-toolchain",
        "vp-vnp/paper.pdf",
        "lattices/README.md",
        "lattices/PaperDefs/P01.lean",
        "lattices/comparator-machine.json",
        "lattices/comparator-paper1.json",
        "lattices/comparator-papers2to4.json",
        "lattices/LICENSE",
        "lattices/lean-toolchain",
        "lattices/docs/departures.md",
        "isp-hilbert-spaces/README.md",
        "isp-hilbert-spaces/Statement.lean",
        "isp-hilbert-spaces/Challenge.lean",
        "isp-hilbert-spaces/Solution.lean",
        "isp-hilbert-spaces/comparator.json",
        "isp-hilbert-spaces/DEVIATIONS.md",
        "isp-hilbert-spaces/LICENSE",
        "isp-hilbert-spaces/lean-toolchain",
        "isp-hilbert-spaces/paper.pdf",
    ):
        if required not in fm_paths:
            raise AtlasError(f"formal-math is missing {required}")
    vp_license = _license_record(FORMAL_MATH_WEB, fm_commit, "vp-vnp/LICENSE", files["fm:vp-vnp/LICENSE"])
    lattices_license = _license_record(FORMAL_MATH_WEB, fm_commit, "lattices/LICENSE", files["fm:lattices/LICENSE"])
    isp_license = _license_record(
        FORMAL_MATH_WEB, fm_commit, "isp-hilbert-spaces/LICENSE", files["fm:isp-hilbert-spaces/LICENSE"]
    )
    isp_manual = "MANUAL_ONLY=1" in files["fm:.github/pins/isp-hilbert-spaces.env"]
    lattices_notes = [
        (
            "The root README says lattices is not submitted to Palomar for now and has no formalization.yaml. "
            ".github/pins/lattices.env sets MANUAL_ONLY=1, and its comment says pull requests and pushes "
            "do not run this folder. "
            + CHECK_WORDING
        ),
        (
            f"comparator-machine.json names {len(lattices_machine)} theorems, "
            f"comparator-paper1.json names {len(lattices_paper1)}, and "
            f"comparator-papers2to4.json names {len(lattices_rest)}. "
            "Each configuration permits propext, Classical.choice, and Quot.sound."
        ),
    ]
    vp_notes = [
        (
            "The folder README says an internal research model wrote the paper and the Lean files, "
            "and that no human mathematician has checked the argument. "
            "This folder has no formalization.yaml. "
            + CHECK_WORDING
        )
    ]
    isp_notes = [
        (
            "The folder README says an internal research model wrote the paper and the Lean files. "
            "DEVIATIONS.md lists differences from the paper. This folder has no formalization.yaml. "
            + ("The pin file sets MANUAL_ONLY=1. " if isp_manual else "The pin file does not set MANUAL_ONLY. ")
            + CHECK_WORDING
        )
    ]
    flt_counts = classify_flt(flt_paths)
    if "Theorems/Thm_fermat_last_theorem.lean" not in flt_paths:
        raise AtlasError("Fermat tree is missing Theorems/Thm_fermat_last_theorem.lean")
    modules_match = README_MODULES_RE.search(files["flt:README.md"])
    if modules_match is None:
        raise AtlasError("Fermat README does not state a module count")
    readme_modules = int(modules_match.group(1).replace(",", ""))
    readme_text = files["fm:3sum-apsp/README.md"]
    if "Real inputs" not in readme_text or "Not proved for any machine" not in readme_text:
        raise AtlasError("3sum-apsp README no longer marks real inputs as not proved")
    pair_ceiling = any(path.startswith("zeta23/Zeta23/PairCeiling/") for path in zeta_paths)
    if not pair_ceiling:
        raise AtlasError("zeta23 PairCeiling topic is missing from the tree")

    identifier_text = "\n".join([*fm_paths, *flt_paths, *fp_paths, *files.values()])
    identifiers = find_identifiers(identifier_text)
    identifiers["method"] = IDENTIFIER_METHOD

    zeta_toolchain = files["fm:zeta23/lean-toolchain"].strip()
    three_toolchain = files["fm:3sum-apsp/lean-toolchain"].strip()
    eth_toolchain = files["fm:eth/lean-toolchain"].strip()
    flt_toolchain = files["flt:lean-toolchain"].strip()
    flt_yaml = files["flt:formalization.yaml"]
    axiom_match = re.findall(r"propext|Classical\.choice|Quot\.sound", flt_yaml)
    axioms = []
    for name in ("propext", "Classical.choice", "Quot.sound"):
        if name in flt_yaml and name not in axioms:
            axioms.append(name)
    if axioms != ["propext", "Classical.choice", "Quot.sound"]:
        raise AtlasError(f"Fermat formalization.yaml axioms are {axioms or axiom_match}")
    names_comparator = "comparator" in files["flt:README.md"].lower()
    names_nanoda = "nanoda" in files["flt:README.md"].lower()
    if not names_comparator or not names_nanoda:
        raise AtlasError("Fermat README does not name comparator and nanoda")

    zeta_notes = _zeta_notes(files["fm:zeta23/formalization.yaml"], tag, fm_commit)
    root_license = _license_record(FORMAL_MATH_WEB, fm_commit, "LICENSE", files["fm:LICENSE"])
    zeta_license = _license_record(FORMAL_MATH_WEB, fm_commit, "zeta23/LICENSE", files["fm:zeta23/LICENSE"])
    three_license = _license_record(FORMAL_MATH_WEB, fm_commit, "3sum-apsp/LICENSE", files["fm:3sum-apsp/LICENSE"])
    eth_license = _license_record(FORMAL_MATH_WEB, fm_commit, "eth/LICENSE", files["fm:eth/LICENSE"])
    flt_license = _license_record(FLT_WEB, flt_commit, "LICENSE", files["flt:LICENSE"])
    fp_counts = classify_flashprove(fp_paths)
    fp_version = files["fp:VERSION"].strip()
    if not fp_version or fp_version not in files["fp:README.md"]:
        raise AtlasError("FlashProve VERSION is missing from the README")
    if "isn't maintained" not in files["fp:README.md"]:
        raise AtlasError("FlashProve README no longer says it isn't maintained")
    if "Llama 4 Maverick" not in files["fp:README.md"] or "eight H100s" not in files["fp:README.md"]:
        raise AtlasError("FlashProve README no longer names Llama 4 Maverick on eight H100s")
    if "lean-spec/CLAIMS.md" not in files["fp:lean/CLAIMS.md"]:
        raise AtlasError("FlashProve lean/CLAIMS.md no longer points at lean-spec/CLAIMS.md")
    if "FlashProve 0.16.0's six statements" not in files["fp:lean/README.md"]:
        raise AtlasError("FlashProve lean/README.md no longer distinguishes the 0.16.0 statements")
    fp_toolchain = files["fp:lean/lean-toolchain"].strip()
    if fp_toolchain != FLASHPROVE_TOOLCHAIN:
        raise AtlasError(f"FlashProve toolchain is {fp_toolchain}")
    claims = files["fp:lean-spec/CLAIMS.md"]
    fp_headlines = [name for name in FLASHPROVE_HEADLINES if _headline_named(claims, name)]
    if fp_headlines != list(FLASHPROVE_HEADLINES):
        raise AtlasError(f"FlashProve theorem names are {fp_headlines}")
    statement_path = FLASHPROVE_STATEMENT_PATH
    for required in (
        statement_path,
        FLASHPROVE_CLAIMS_PATH,
        "lean/CLAIMS.md",
        "lean/README.md",
        "README.md",
        "VERSION",
        "LICENSE",
        "lean/CREDITS.md",
        "lean/CREDITS-FILES.tsv",
        "lean/lean-toolchain",
    ):
        if required not in fp_paths:
            raise AtlasError(f"FlashProve tree is missing {required}")
    credits_ark = _named_count(
        files["fp:lean/CREDITS.md"],
        r"The (\d+) files under Library/ThirdParty/ArkLib",
        "ArkLib",
    )
    credits_backport = _named_count(
        files["fp:lean/CREDITS.md"],
        r"The (three|\d+) files under Library/ThirdParty/MathlibBackport",
        "MathlibBackport",
    )
    if fp_counts["arklib_lean_files"] != credits_ark:
        raise AtlasError(
            f"FlashProve ArkLib tree count {fp_counts['arklib_lean_files']} disagrees with CREDITS.md {credits_ark}"
        )
    if fp_counts["mathlib_backport_lean_files"] != credits_backport:
        raise AtlasError(
            "FlashProve MathlibBackport tree count "
            f"{fp_counts['mathlib_backport_lean_files']} disagrees with CREDITS.md {credits_backport}"
        )
    credits_listed = _credits_listed(files["fp:lean/CREDITS-FILES.tsv"])
    fp_license = _license_record(FLASHPROVE_WEB, fp_commit, "LICENSE", files["fp:LICENSE"])
    fp_scope = (
        f"Lean files at this commit: {fp_counts['lean_files']}. "
        f"First-party, outside ThirdParty folders and third_party/: {fp_counts['first_party_lean_files']}. "
        f"Vendored under ThirdParty folders or third_party/: {fp_counts['vendored_lean_files']}, "
        f"of which {fp_counts['arklib_lean_files']} are under lean/Library/ThirdParty/ArkLib/ "
        f"and {fp_counts['mathlib_backport_lean_files']} are under lean/Library/ThirdParty/MathlibBackport/. "
        "lean/CREDITS.md names those two directory counts. "
        f"lean/CREDITS-FILES.tsv lists {credits_listed} files that name third-party material, "
        "a wider set than the vendored Lean tree. "
        f"VERSION says {fp_version}. The commit subject says {fp_subject}. "
        f"Toolchain {fp_toolchain}. "
        + CHECK_WORDING
    )

    releases = [
        {
            "id": "zeta23",
            "kind": "new-result",
            "kind_label": "New result",
            "title": "More than two thirds of the zeta zeros are simple and on the critical line",
            "statement": (
                f"Lean files deposited upstream for {ZETA_SUBJECT}. {NOT_RH}"
            ),
            "repo": FORMAL_MATH_WEB,
            "commit": fm_commit,
            "commit_date": fm_date,
            "commit_subject": fm_subject,
            "path": "zeta23",
            "tree_url": tree_url(FORMAL_MATH_WEB, fm_commit, "zeta23"),
            "license": "Apache-2.0",
            "license_files": [root_license, zeta_license],
            "lean_toolchain": zeta_toolchain,
            "paper": {
                "id": "2608.13637",
                "title": "More than two thirds of the zeta zeros are simple and on the critical line",
                "url": "https://arxiv.org/abs/2608.13637v1",
                "v1_submitted": "2026-08-13",
                "v2_submitted": "2026-08-19",
            },
            "announcement": "https://www.anthropic.com/research/riemann-zeta",
            "announcement_date": None,
            "tag": tag,
            "counts": {
                "lean_files": len(zeta_lean),
                "headline_theorems": len(headline),
                "xi_prime_statements": len(xi_prime),
            },
            "headline_theorems": headline,
            "xi_prime_theorems": xi_prime,
            "statement_files": [
                {
                    "path": "zeta23/Challenge.lean",
                    "url": blob_url(FORMAL_MATH_WEB, fm_commit, "zeta23/Challenge.lean"),
                    "role": "headline statements",
                },
                {
                    "path": "zeta23/Challenge/XiPrime.lean",
                    "url": blob_url(FORMAL_MATH_WEB, fm_commit, "zeta23/Challenge/XiPrime.lean"),
                    "role": "xi-prime statements",
                },
            ],
            "scope_notes": zeta_notes,
            "gaps": [
                {
                    "id": "zeta23-pair-ceiling",
                    "status": "NOT IN COMPARATOR",
                    "label": PAIR_CEILING_LABEL,
                }
            ],
        },
        {
            "id": "3sum-apsp",
            "kind": "new-result",
            "kind_label": "New result",
            "title": "Truly subquadratic 3SUM and subcubic APSP",
            "statement": (
                "Lean files deposited upstream for headline claims about word-RAM programs. "
                "Real-number inputs and some running-time claims are not formalized."
            ),
            "repo": FORMAL_MATH_WEB,
            "commit": fm_commit,
            "commit_date": fm_date,
            "commit_subject": fm_subject,
            "path": "3sum-apsp",
            "tree_url": tree_url(FORMAL_MATH_WEB, fm_commit, "3sum-apsp"),
            "license": "Apache-2.0",
            "license_files": [root_license, three_license],
            "lean_toolchain": three_toolchain,
            "paper": {
                "id": "2610.06783",
                "title": (
                    "Truly Subquadratic 3SUM and Truly Subcubic APSP via Triangles "
                    "in Sparse Lopsided Graphs"
                ),
                "url": "https://arxiv.org/abs/2610.06783v1",
                "v1_submitted": "2026-10-05",
                "v2_submitted": None,
            },
            "announcement": None,
            "announcement_date": None,
            "tag": None,
            "counts": {
                "lean_files": len(three_lean),
                "headline_theorems": len(end_names),
                "paper_statement_theorems": len(paper_names),
            },
            "headline_theorems": end_names,
            "xi_prime_theorems": [],
            "statement_files": [
                {
                    "path": "3sum-apsp/EndStatement.lean",
                    "url": blob_url(FORMAL_MATH_WEB, fm_commit, "3sum-apsp/EndStatement.lean"),
                    "role": "headline statements",
                },
                {
                    "path": "3sum-apsp/comparator-endstatement.json",
                    "url": blob_url(FORMAL_MATH_WEB, fm_commit, "3sum-apsp/comparator-endstatement.json"),
                    "role": "headline comparator configuration",
                },
            ],
            "scope_notes": _three_notes(),
            "gaps": [
                {
                    "id": "3sum-not-formalized",
                    "status": "NOT FORMALIZED",
                    "label": NOT_FORMALIZED_LABEL,
                }
            ],
        },
        {
            "id": "eth",
            "kind": "new-result",
            "kind_label": "New result",
            "title": "A 2^{o(n)} Time Algorithm for 3-SAT",
            "statement": ETH_STATEMENT,
            "repo": FORMAL_MATH_WEB,
            "commit": fm_commit,
            "commit_date": fm_date,
            "commit_subject": fm_subject,
            "path": "eth",
            "tree_url": tree_url(FORMAL_MATH_WEB, fm_commit, "eth"),
            "license": "Apache-2.0",
            "license_files": [root_license, eth_license],
            "lean_toolchain": eth_toolchain,
            "paper": None,
            "announcement": None,
            "announcement_date": None,
            "tag": None,
            "counts": {
                "lean_files": len(eth_lean),
                "headline_theorems": len(eth_names),
            },
            "headline_theorems": eth_names,
            "xi_prime_theorems": [],
            "statement_files": [
                {
                    "path": "eth/MainResults.lean",
                    "url": blob_url(FORMAL_MATH_WEB, fm_commit, "eth/MainResults.lean"),
                    "role": "headline statements",
                },
                {
                    "path": "eth/README.md",
                    "url": blob_url(FORMAL_MATH_WEB, fm_commit, "eth/README.md"),
                    "role": "project readme",
                },
                {
                    "path": "eth/Challenge.lean",
                    "url": blob_url(FORMAL_MATH_WEB, fm_commit, "eth/Challenge.lean"),
                    "role": "comparator statements",
                },
                {
                    "path": "eth/Solution.lean",
                    "url": blob_url(FORMAL_MATH_WEB, fm_commit, "eth/Solution.lean"),
                    "role": "comparator solution module",
                },
                {
                    "path": "eth/comparator.json",
                    "url": blob_url(FORMAL_MATH_WEB, fm_commit, "eth/comparator.json"),
                    "role": "headline comparator configuration",
                },
                {
                    "path": "eth/paper.pdf",
                    "url": blob_url(FORMAL_MATH_WEB, fm_commit, "eth/paper.pdf"),
                    "role": "paper",
                },
            ],
            "axioms": list(eth_axioms),
            "scope_notes": _eth_notes(),
            "gaps": [
                {
                    "id": "eth-usual-machine",
                    "status": "NOTED",
                    "label": ETH_GAP_LABEL,
                }
            ],
        },
        {
            "id": "vp-vnp",
            "kind": "new-result",
            "kind_label": "New result",
            "title": "VP and VNP over every field",
            "statement": VP_STATEMENT,
            "repo": FORMAL_MATH_WEB,
            "commit": fm_commit,
            "commit_date": fm_date,
            "commit_subject": fm_subject,
            "path": "vp-vnp",
            "tree_url": tree_url(FORMAL_MATH_WEB, fm_commit, "vp-vnp"),
            "license": "Apache-2.0",
            "license_files": [root_license, vp_license],
            "lean_toolchain": vp_toolchain,
            "paper": None,
            "announcement": None,
            "announcement_date": None,
            "tag": None,
            "counts": {
                "lean_files": len(vp_lean),
                "headline_theorems": len(vp_names),
            },
            "headline_theorems": vp_names,
            "xi_prime_theorems": [],
            "statement_files": [
                {
                    "path": "vp-vnp/Statement.lean",
                    "url": blob_url(FORMAL_MATH_WEB, fm_commit, "vp-vnp/Statement.lean"),
                    "role": "headline statements",
                },
                {
                    "path": "vp-vnp/README.md",
                    "url": blob_url(FORMAL_MATH_WEB, fm_commit, "vp-vnp/README.md"),
                    "role": "project readme",
                },
            ],
            "axioms": list(ETH_AXIOMS),
            "scope_notes": vp_notes,
            "gaps": [{"id": "vp-vnp-p-np", "status": "NOTED", "label": VP_GAP_LABEL}],
        },
        {
            "id": "lattices",
            "kind": "new-result",
            "kind_label": "New result",
            "title": "Four papers on lattices",
            "statement": LATTICES_STATEMENT,
            "repo": FORMAL_MATH_WEB,
            "commit": fm_commit,
            "commit_date": fm_date,
            "commit_subject": fm_subject,
            "path": "lattices",
            "tree_url": tree_url(FORMAL_MATH_WEB, fm_commit, "lattices"),
            "license": "Apache-2.0",
            "license_files": [root_license, lattices_license],
            "lean_toolchain": lattices_toolchain,
            "paper": None,
            "announcement": None,
            "announcement_date": None,
            "tag": None,
            "counts": {
                "lean_files": len(lattices_lean),
                "headline_theorems": len(lattices_names),
            },
            "headline_theorems": lattices_names,
            "xi_prime_theorems": [],
            "statement_files": [
                {
                    "path": "lattices/PaperDefs/P01.lean",
                    "url": blob_url(FORMAL_MATH_WEB, fm_commit, "lattices/PaperDefs/P01.lean"),
                    "role": "headline statements",
                },
                {
                    "path": "lattices/README.md",
                    "url": blob_url(FORMAL_MATH_WEB, fm_commit, "lattices/README.md"),
                    "role": "project readme",
                },
            ],
            "axioms": list(ETH_AXIOMS),
            "scope_notes": lattices_notes,
            "gaps": [{"id": "lattices-departures", "status": "NOT FORMALIZED", "label": LATTICES_GAP_LABEL}],
        },
        {
            "id": "isp-hilbert-spaces",
            "kind": "new-result",
            "kind_label": "New result",
            "title": "A bounded operator on ℓ² and the invariant subspace problem",
            "statement": ISP_STATEMENT,
            "repo": FORMAL_MATH_WEB,
            "commit": fm_commit,
            "commit_date": fm_date,
            "commit_subject": fm_subject,
            "path": "isp-hilbert-spaces",
            "tree_url": tree_url(FORMAL_MATH_WEB, fm_commit, "isp-hilbert-spaces"),
            "license": "Apache-2.0",
            "license_files": [root_license, isp_license],
            "lean_toolchain": isp_toolchain,
            "paper": None,
            "announcement": None,
            "announcement_date": None,
            "tag": None,
            "counts": {
                "lean_files": len(isp_lean),
                "headline_theorems": len(isp_names),
            },
            "headline_theorems": isp_names,
            "xi_prime_theorems": [],
            "statement_files": [
                {
                    "path": "isp-hilbert-spaces/Statement.lean",
                    "url": blob_url(FORMAL_MATH_WEB, fm_commit, "isp-hilbert-spaces/Statement.lean"),
                    "role": "headline statements",
                },
                {
                    "path": "isp-hilbert-spaces/README.md",
                    "url": blob_url(FORMAL_MATH_WEB, fm_commit, "isp-hilbert-spaces/README.md"),
                    "role": "project readme",
                },
            ],
            "axioms": list(ETH_AXIOMS),
            "scope_notes": isp_notes,
            "gaps": [{"id": "isp-deviations", "status": "NOTED", "label": ISP_GAP_LABEL}],
        },
        {
            "id": "fermat-last-theorem",
            "kind": "formalization",
            "kind_label": "Formalization",
            "title": "Fermat's Last Theorem",
            "statement": (
                "Lean files deposited upstream for Fermat's Last Theorem. "
                "This is a formalization of a known theorem, not a new result."
            ),
            "repo": FLT_WEB,
            "commit": flt_commit,
            "commit_date": flt_date,
            "commit_subject": flt_subject,
            "path": "",
            "tree_url": f"{FLT_WEB}/tree/{flt_commit}",
            "license": "Apache-2.0",
            "license_files": [flt_license],
            "lean_toolchain": flt_toolchain,
            "paper": None,
            "announcement": "https://www.anthropic.com/research/formalizing-fermats-last-theorem",
            "announcement_date": "2026-09-04",
            "tag": None,
            "counts": {
                **flt_counts,
                "readme_modules": readme_modules,
            },
            "headline_theorems": ["fermat_last_theorem"],
            "xi_prime_theorems": [],
            "statement_files": [
                {
                    "path": "Theorems/Thm_fermat_last_theorem.lean",
                    "url": blob_url(FLT_WEB, flt_commit, "Theorems/Thm_fermat_last_theorem.lean"),
                    "role": "theorem statement",
                },
                {
                    "path": "FinalCheck.lean",
                    "url": blob_url(FLT_WEB, flt_commit, "FinalCheck.lean"),
                    "role": "axiom guard",
                },
            ],
            "axioms": axioms,
            "scope_notes": [
                "Formalization of a known theorem, not a new result.",
                (
                    "The README names comparator and nanoda. "
                    "formalization.yaml lists the axioms propext, Classical.choice, and Quot.sound. "
                    + CHECK_WORDING
                ),
            ],
            "gaps": [
                {
                    "id": "flt-module-count",
                    "status": "NOTED",
                    "label": module_count_label(
                        readme_modules,
                        flt_counts,
                        files["flt:README.md"],
                    ),
                }
            ],
        },
        {
            "id": "flashprove",
            "kind": "protocol-soundness",
            "kind_label": "Protocol soundness",
            "title": "FlashProve",
            "statement": flashprove_statement(fp_version),
            "repo": FLASHPROVE_WEB,
            "commit": fp_commit,
            "commit_date": fp_date,
            "commit_subject": fp_subject,
            "path": "",
            "tree_url": f"{FLASHPROVE_WEB}/tree/{fp_commit}",
            "license": "Apache-2.0",
            "license_files": [fp_license],
            "lean_toolchain": fp_toolchain,
            "paper": None,
            "announcement": None,
            "announcement_date": None,
            "tag": None,
            "counts": {
                **fp_counts,
                "credits_listed_files": credits_listed,
                "headline_theorems": len(fp_headlines),
            },
            "headline_theorems": fp_headlines,
            "xi_prime_theorems": [],
            "statement_files": [
                {
                    "path": statement_path,
                    "url": blob_url(FLASHPROVE_WEB, fp_commit, statement_path),
                    "role": "soundness statements",
                },
                {
                    "path": FLASHPROVE_CLAIMS_PATH,
                    "url": blob_url(FLASHPROVE_WEB, fp_commit, FLASHPROVE_CLAIMS_PATH),
                    "role": "theorem names",
                },
                {
                    "path": "lean/README.md",
                    "url": blob_url(FLASHPROVE_WEB, fp_commit, "lean/README.md"),
                    "role": "lean readme",
                },
                {
                    "path": "README.md",
                    "url": blob_url(FLASHPROVE_WEB, fp_commit, "README.md"),
                    "role": "repository readme",
                },
            ],
            "scope_notes": [fp_scope],
            "gaps": [
                {
                    "id": "flashprove-not-research-math",
                    "status": "NOTED",
                    "label": flashprove_gap_label(fp_version),
                }
            ],
        },
    ]
    lean_files = sum(release["counts"]["lean_files"] for release in releases)
    new_results = sum(1 for release in releases if release["kind"] == "new-result")
    formalizations = sum(1 for release in releases if release["kind"] == "formalization")
    protocol_soundness = sum(1 for release in releases if release["kind"] == "protocol-soundness")
    source = {
        "id": ANTHROPIC_SOURCE_ID,
        "name": "Anthropic",
        "org": "Anthropic",
        "repo": FORMAL_MATH_WEB,
        "paper": None,
        "license": "Apache-2.0",
        "sync": "tree-snapshot",
        "commit": fm_commit,
        "also": [
            {
                "label": "Fermat's Last Theorem",
                "repo": FLT_WEB,
                "commit": flt_commit,
            },
            {
                "label": "FlashProve",
                "repo": FLASHPROVE_WEB,
                "commit": fp_commit,
            },
        ],
    }
    payload: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "source": source,
        "check_wording": CHECK_WORDING,
        "quotations": list(QUOTATIONS),
        "counts": {
            "releases": len(releases),
            "new_results": new_results,
            "formalizations": formalizations,
            "protocol_soundness": protocol_soundness,
            "lean_files": lean_files,
        },
        "identifiers": identifiers,
        "skipped_directories": skipped,
        "releases": releases,
    }
    payload["count_lines"] = count_lines(payload)
    payload["snapshot_digest"] = snapshot_digest(payload)
    assert_anthropic(payload, enforce_pin=False)
    return payload


def _release_counts_follow_rows(release: dict[str, Any]) -> None:
    """Headline and xi-prime totals are the lengths of the named lists.

    Lean-file totals are not a second copy of a constant. The snapshot digest
    pins those integers. Fermat's classed files plus the other Lean files have
    to add up to its Lean total.
    """
    counts = release.get("counts")
    release_id = release.get("id")
    if not isinstance(counts, dict):
        raise AtlasError(f"{release_id} counts are missing")
    lean = counts.get("lean_files")
    if isinstance(lean, bool) or not isinstance(lean, int) or lean <= 0:
        raise AtlasError(f"{release_id} Lean file count is {lean}")
    headlines = release.get("headline_theorems") or []
    if "headline_theorems" in counts and counts["headline_theorems"] != len(headlines):
        raise AtlasError(f"{release_id} headline count does not match the named theorems")
    xi_prime = release.get("xi_prime_theorems") or []
    if "xi_prime_statements" in counts and counts["xi_prime_statements"] != len(xi_prime):
        raise AtlasError(f"{release_id} xi-prime count does not match the named statements")
    if release_id == "flashprove":
        needed = (
            "first_party_lean_files",
            "vendored_lean_files",
            "arklib_lean_files",
            "mathlib_backport_lean_files",
            "other_vendored_lean_files",
            "credits_listed_files",
        )
        if any(key not in counts for key in needed):
            raise AtlasError(f"pinned FlashProve counts are {counts}")
        for key in needed:
            value = counts[key]
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise AtlasError(f"pinned FlashProve counts are {counts}")
        if counts["first_party_lean_files"] + counts["vendored_lean_files"] != lean:
            raise AtlasError(f"pinned FlashProve counts are {counts}")
        vendored_parts = (
            counts["arklib_lean_files"]
            + counts["mathlib_backport_lean_files"]
            + counts["other_vendored_lean_files"]
        )
        if vendored_parts != counts["vendored_lean_files"]:
            raise AtlasError(f"pinned FlashProve counts are {counts}")
        if counts["credits_listed_files"] < counts["vendored_lean_files"]:
            raise AtlasError(f"pinned FlashProve credits list is smaller than the vendored tree: {counts}")
        return
    if release_id != "fermat-last-theorem":
        return
    others = counts.get("other_lean_files")
    needed = ("theorem_files", "proof_files", "definition_files")
    if not isinstance(others, list) or any(key not in counts for key in needed):
        raise AtlasError(f"pinned Fermat counts are {counts}")
    for key in needed:
        value = counts[key]
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise AtlasError(f"pinned Fermat counts are {counts}")
    classed = counts["theorem_files"] + counts["proof_files"] + counts["definition_files"]
    if classed + len(others) != lean:
        raise AtlasError(f"pinned Fermat counts are {counts}")


def assert_anthropic(
    payload: dict[str, Any],
    pins: dict[str, Any] | None = None,
    *,
    enforce_pin: bool = True,
) -> None:
    source = payload.get("source")
    also = source.get("also") if isinstance(source, dict) else None
    flt_source = also[0] if isinstance(also, list) and also and isinstance(also[0], dict) else None
    fp_source = also[1] if isinstance(also, list) and len(also) > 1 and isinstance(also[1], dict) else None
    if (
        not isinstance(source, dict)
        or not isinstance(source.get("commit"), str)
        or not source["commit"]
        or not isinstance(flt_source, dict)
        or flt_source.get("label") != "Fermat's Last Theorem"
        or not isinstance(flt_source.get("commit"), str)
        or not flt_source["commit"]
        or not isinstance(fp_source, dict)
        or fp_source.get("label") != "FlashProve"
        or not isinstance(fp_source.get("commit"), str)
        or not fp_source["commit"]
    ):
        raise AtlasError("anthropic source is missing")
    releases = payload.get("releases")
    if not isinstance(releases, list) or not releases:
        raise AtlasError("anthropic check saw no releases")
    require_eth_lean(payload)
    releases = payload["releases"]
    ids = [release["id"] for release in releases]
    if ids != list(RELEASE_IDS):
        raise AtlasError(f"Anthropic releases are {ids}")
    kinds = [release["kind"] for release in releases]
    if kinds != [
        "new-result",
        "new-result",
        "new-result",
        "new-result",
        "new-result",
        "new-result",
        "formalization",
        "protocol-soundness",
    ]:
        raise AtlasError(f"Anthropic kinds are {kinds}")
    if payload["counts"]["releases"] != 8:
        raise AtlasError("Anthropic release count drifted")
    if (
        payload["counts"]["new_results"] != 6
        or payload["counts"]["formalizations"] != 1
        or payload["counts"]["protocol_soundness"] != 1
    ):
        raise AtlasError("Anthropic kind counts drifted")
    lean_files = sum(release["counts"]["lean_files"] for release in releases)
    if payload["counts"]["lean_files"] != lean_files:
        raise AtlasError("Anthropic Lean file total does not match the releases")
    if payload["count_lines"] != count_lines(payload):
        raise AtlasError("Anthropic count lines drifted")
    if payload["check_wording"] != CHECK_WORDING:
        raise AtlasError("Anthropic check wording drifted")
    if payload["quotations"] != [dict(item) for item in QUOTATIONS]:
        raise AtlasError("Anthropic quotation list drifted")
    for quotation in payload["quotations"]:
        if not quotation.get("text") or not quotation.get("source"):
            raise AtlasError("Anthropic quotation is missing text or a source")
    identifiers = payload["identifiers"]
    if identifiers["method"] != IDENTIFIER_METHOD:
        raise AtlasError("Anthropic identifier method drifted")
    for release in releases:
        if release["license"] != "Apache-2.0" or not release["license_files"]:
            raise AtlasError(f"{release['id']} is missing an Apache-2.0 license link")
        if release["kind"] == "formalization" and release["kind_label"] != "Formalization":
            raise AtlasError("formalization badge label drifted")
        if release["kind"] == "new-result" and release["kind_label"] != "New result":
            raise AtlasError("new-result badge label drifted")
        if release["kind"] == "protocol-soundness" and release["kind_label"] != "Protocol soundness":
            raise AtlasError("protocol-soundness badge label drifted")
        for gap in release["gaps"]:
            if not gap.get("id") or not gap.get("status") or not gap.get("label"):
                raise AtlasError(f"{release['id']} gap is incomplete")
        _release_counts_follow_rows(release)
    by_id = {release["id"]: release for release in releases}
    _reject_eth_claim_words(by_id["eth"])
    _reject_eth_claim_words(by_id["vp-vnp"])
    _reject_eth_claim_words(by_id["lattices"])
    _reject_eth_claim_words(by_id["isp-hilbert-spaces"])
    _reject_eth_claim_words(by_id["flashprove"])
    if by_id["flashprove"]["kind"] != "protocol-soundness":
        raise AtlasError("FlashProve release is not marked as protocol soundness")
    if by_id["flashprove"]["paper"] is not None:
        raise AtlasError("FlashProve paper link is not recorded")
    if "not a research-mathematics result" not in by_id["flashprove"]["statement"].lower():
        raise AtlasError("FlashProve statement dropped the research-mathematics wording")
    if by_id["flashprove"]["statement_files"][0]["path"] != FLASHPROVE_STATEMENT_PATH:
        raise AtlasError("FlashProve source chip is not the soundness statements file")
    statement_paths = [item["path"] for item in by_id["flashprove"]["statement_files"]]
    if FLASHPROVE_CLAIMS_PATH not in statement_paths:
        raise AtlasError("FlashProve statement files dropped the claims list")
    if "lean/THEOREM.md" in statement_paths:
        raise AtlasError("FlashProve statement files still name lean/THEOREM.md")
    if by_id["eth"]["kind"] != "new-result":
        raise AtlasError("eth release is not marked as a new result")
    if by_id["eth"]["statement"] != ETH_STATEMENT or by_id["eth"]["gaps"][0]["label"] != ETH_GAP_LABEL:
        raise AtlasError("eth wording drifted")
    if "Lean formalization in the upstream repo" not in by_id["eth"]["statement"]:
        raise AtlasError("eth statement dropped the formalization wording")
    three_gap = by_id["3sum-apsp"]["gaps"][0]
    if three_gap["status"] != "NOT FORMALIZED" or three_gap["label"] != NOT_FORMALIZED_LABEL:
        raise AtlasError("3sum gap wording drifted")
    if by_id["fermat-last-theorem"]["kind"] != "formalization":
        raise AtlasError("Fermat release is not marked as a formalization")
    fm_commit = source["commit"]
    flt_commit = flt_source["commit"]
    fp_commit = fp_source["commit"]
    loaded = pins if pins is not None else load_upstream_pins()
    anthropic_pin = loaded["anthropic"]
    if (
        fm_commit != anthropic_pin["commit"]
        or flt_commit != anthropic_pin["flt_commit"]
        or fp_commit != anthropic_pin["flashprove_commit"]
    ):
        if enforce_pin:
            raise AtlasError("anthropic checks did not run for the pins in upstream.json")
        return
    tripwires = anthropic_tripwires(payload, loaded)
    if tripwires["skipped_moved"]:
        raise AtlasError(f"pinned formal-math tree has extra directories: {tripwires['skipped']}")
    if tripwires["identifiers_moved"]:
        raise AtlasError(f"pinned Anthropic identifiers are not empty: {tripwires['identifiers']}")
    if tripwires["headline_moved"]:
        raise AtlasError(f"pinned eth theorems are {tripwires['headlines']}")
    if tripwires["axioms_moved"]:
        raise AtlasError(f"pinned eth axioms are {tripwires['axioms']}")
    eth_statement_paths = [item["path"] for item in by_id["eth"]["statement_files"]]
    if "eth/MainResults.lean" not in eth_statement_paths or "eth/README.md" not in eth_statement_paths:
        raise AtlasError(f"pinned eth statement files are {eth_statement_paths}")
    if tripwires["zeta_name_moved"]:
        raise AtlasError(
            f"zeta tag {tripwires['zeta_name']!r} does not match pins.anthropic.zeta_tag {tripwires['pinned_zeta_tag']!r}"
        )
    if tripwires["zeta_commit_moved"]:
        raise AtlasError("pinned v1.0 tag peel drifted")
    if tripwires["toolchain_moved"]:
        raise AtlasError(f"pinned {tripwires['toolchain_moved'][0][0]} toolchain drifted")
    if tripwires["label_mixes"]:
        raise AtlasError(
            f"pinned Fermat module label still mixes the extra files: {tripwires['module_label']}"
        )
    if tripwires["label_drifted"]:
        raise AtlasError(f"pinned Fermat module label drifted: {tripwires['module_label']}")
    if tripwires["zero_density"]:
        raise AtlasError("pinned zeta wording still says zero-density")
    digest = snapshot_digest(payload)
    if not anthropic_pin["digest"]:
        raise AtlasError(f"fill the pinned Anthropic digest: {digest}")
    if digest != anthropic_pin["digest"]:
        raise AtlasError(f"pinned Anthropic snapshot digest drifted: {digest}")


def anthropic_tripwires(
    payload: dict[str, Any],
    pins: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Facts shared by ``assert_anthropic`` and ``count_golden_disagreements``.

    Statement-file paths and the snapshot digest stay in the guard. They are
    not sync notes. A missing pin name is a mismatch, not a skipped check.
    """
    by_id = {release["id"]: release for release in payload["releases"]}
    skipped = payload["skipped_directories"]
    identifiers = payload["identifiers"]
    headlines = by_id["eth"]["headline_theorems"]
    axioms = by_id["eth"]["axioms"]
    toolchain_moved = [
        (release_id, by_id[release_id]["lean_toolchain"], expected)
        for release_id, expected in PINNED_TOOLCHAINS.items()
        if by_id[release_id]["lean_toolchain"] != expected
    ]
    module_label = by_id["fermat-last-theorem"]["gaps"][0]["label"]
    zeta = by_id["zeta23"]
    zeta_tag = zeta.get("tag")
    zeta_name = zeta_tag.get("name") if isinstance(zeta_tag, dict) else None
    zeta_commit = zeta_tag.get("commit") if isinstance(zeta_tag, dict) else None
    loaded = pins if pins is not None else load_upstream_pins()
    pinned_name = loaded["anthropic"]["zeta_tag"]
    pinned_commit = loaded["anthropic"]["zeta_tag_commit"]
    scope_notes = zeta["scope_notes"]
    zeta_text = f"{zeta['statement']} {' '.join(scope_notes)}"
    return {
        "skipped": skipped,
        "skipped_moved": skipped != [],
        "identifiers": identifiers,
        "identifiers_moved": any(identifiers[key] for key in ("erdos", "oeis", "stacks")),
        "headlines": headlines,
        "headline_moved": headlines != list(ETH_HEADLINE),
        "axioms": axioms,
        "axioms_moved": axioms != list(ETH_AXIOMS),
        "toolchain_moved": toolchain_moved,
        "module_label": module_label,
        "label_mixes": "(3 more)" in module_label or "Paths outside" in module_label,
        "label_drifted": "not package modules" not in module_label or "FinalCheck.lean" not in module_label,
        "zero_density": "zero-density" in zeta_text,
        "zeta_name": zeta_name,
        "pinned_zeta_tag": pinned_name,
        "zeta_name_moved": zeta_name != pinned_name,
        "zeta_commit_moved": not isinstance(zeta_tag, dict) or zeta_commit != pinned_commit,
    }


def count_golden_disagreements(
    payload: dict[str, Any],
    pins: dict[str, Any] | None = None,
) -> list[str]:
    """Tripwires this snapshot moves. Empty when Guard's count goldens still match.

    Per-release file totals follow the snapshot rows and the digest. They are
    not listed here.
    """
    notes: list[str] = []
    tripwires = anthropic_tripwires(payload, pins)
    if tripwires["skipped_moved"]:
        notes.append(
            "assert_anthropic rejects a non-empty skipped-directory list at the pinned commits. "
            f"This snapshot skipped {tripwires['skipped']}. "
            "A new formal-math directory needs a release entry, or Guard keeps failing."
        )
    if tripwires["identifiers_moved"]:
        found = {key: tripwires["identifiers"].get(key) for key in ("erdos", "oeis", "stacks")}
        notes.append(
            "The pinned Anthropic identifier lists are empty. "
            f"This snapshot found {found}. "
            "Update the identifier tripwire if a shared id is real."
        )
    if tripwires["headline_moved"]:
        notes.append(
            "ETH_HEADLINE in scripts/anthropic.py is "
            f"{list(ETH_HEADLINE)}. This snapshot names {tripwires['headlines']}. "
            "Update the list. It is the eth theorem-name tripwire, not a file total."
        )
    if tripwires["axioms_moved"]:
        notes.append(
            "ETH_AXIOMS in scripts/anthropic.py is "
            f"{list(ETH_AXIOMS)}. This snapshot names {tripwires['axioms']}. Update the list."
        )
    for release_id, found, expected in tripwires["toolchain_moved"]:
        notes.append(
            f"PINNED_TOOLCHAINS[{release_id!r}] in scripts/anthropic.py is {expected}. "
            f"This snapshot has {found}. Update that string."
        )
    if tripwires["label_mixes"] or tripwires["label_drifted"]:
        notes.append(
            "The Fermat module-count label is a wording tripwire in scripts/anthropic.py. "
            f"This snapshot's label is {tripwires['module_label']}. "
            "Update the wording checks if the README explanation changed."
        )
    if tripwires["zero_density"]:
        notes.append(
            "The zeta wording tripwire rejects the phrase zero-density. "
            "This snapshot still uses it. Update the wording or the tripwire."
        )
    if tripwires["zeta_name_moved"]:
        notes.append(
            "pins.anthropic.zeta_tag is "
            f"{tripwires['pinned_zeta_tag']!r}. data/anthropic.json records {tripwires['zeta_name']!r}. "
            "Guard compares those names and fails on a mismatch."
        )
    return notes


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def build_anthropic(
    fm_repo: Path,
    flt_repo: Path,
    fp_repo: Path,
    tag: dict[str, str] | None = None,
) -> dict[str, Any]:
    fm_commit = git(fm_repo, "rev-parse", "HEAD").strip()
    flt_commit = git(flt_repo, "rev-parse", "HEAD").strip()
    fp_commit = git(fp_repo, "rev-parse", "HEAD").strip()
    if tag is None:
        tag = resolve_tag(FORMAL_MATH_URL, str(load_upstream_pins()["anthropic"]["zeta_tag"]))
    fm_date, fm_subject = _commit_meta(fm_repo)
    flt_date, flt_subject = _commit_meta(flt_repo)
    fp_date, fp_subject = _commit_meta(fp_repo)
    files = {
        "fm:LICENSE": _read(fm_repo / "LICENSE"),
        "fm:zeta23/LICENSE": _read(fm_repo / "zeta23" / "LICENSE"),
        "fm:zeta23/lean-toolchain": _read(fm_repo / "zeta23" / "lean-toolchain"),
        "fm:zeta23/comparator.json": _read(fm_repo / "zeta23" / "comparator.json"),
        "fm:zeta23/comparator-xiprime.json": _read(fm_repo / "zeta23" / "comparator-xiprime.json"),
        "fm:zeta23/formalization.yaml": _read(fm_repo / "zeta23" / "formalization.yaml"),
        "fm:3sum-apsp/LICENSE": _read(fm_repo / "3sum-apsp" / "LICENSE"),
        "fm:3sum-apsp/lean-toolchain": _read(fm_repo / "3sum-apsp" / "lean-toolchain"),
        "fm:3sum-apsp/README.md": _read(fm_repo / "3sum-apsp" / "README.md"),
        "fm:3sum-apsp/comparator-endstatement.json": _read(fm_repo / "3sum-apsp" / "comparator-endstatement.json"),
        "fm:3sum-apsp/comparator-paperstatements.json": _read(
            fm_repo / "3sum-apsp" / "comparator-paperstatements.json"
        ),
        "fm:eth/LICENSE": _read(fm_repo / "eth" / "LICENSE"),
        "fm:eth/README.md": _read(fm_repo / "eth" / "README.md"),
        "fm:eth/lean-toolchain": _read(fm_repo / "eth" / "lean-toolchain"),
        "fm:eth/comparator.json": _read(fm_repo / "eth" / "comparator.json"),
        "fm:eth/MainResults.lean": _read(fm_repo / "eth" / "MainResults.lean"),
        "fm:eth/Challenge.lean": _read(fm_repo / "eth" / "Challenge.lean"),
        "fm:README.md": _read(fm_repo / "README.md"),
        "fm:.github/pins/lattices.env": _read(fm_repo / ".github" / "pins" / "lattices.env"),
        "fm:.github/pins/isp-hilbert-spaces.env": _read(fm_repo / ".github" / "pins" / "isp-hilbert-spaces.env"),
        "fm:vp-vnp/LICENSE": _read(fm_repo / "vp-vnp" / "LICENSE"),
        "fm:vp-vnp/README.md": _read(fm_repo / "vp-vnp" / "README.md"),
        "fm:vp-vnp/lean-toolchain": _read(fm_repo / "vp-vnp" / "lean-toolchain"),
        "fm:vp-vnp/comparator.json": _read(fm_repo / "vp-vnp" / "comparator.json"),
        "fm:lattices/LICENSE": _read(fm_repo / "lattices" / "LICENSE"),
        "fm:lattices/README.md": _read(fm_repo / "lattices" / "README.md"),
        "fm:lattices/lean-toolchain": _read(fm_repo / "lattices" / "lean-toolchain"),
        "fm:lattices/comparator-machine.json": _read(fm_repo / "lattices" / "comparator-machine.json"),
        "fm:lattices/comparator-paper1.json": _read(fm_repo / "lattices" / "comparator-paper1.json"),
        "fm:lattices/comparator-papers2to4.json": _read(fm_repo / "lattices" / "comparator-papers2to4.json"),
        "fm:isp-hilbert-spaces/LICENSE": _read(fm_repo / "isp-hilbert-spaces" / "LICENSE"),
        "fm:isp-hilbert-spaces/README.md": _read(fm_repo / "isp-hilbert-spaces" / "README.md"),
        "fm:isp-hilbert-spaces/lean-toolchain": _read(fm_repo / "isp-hilbert-spaces" / "lean-toolchain"),
        "fm:isp-hilbert-spaces/comparator.json": _read(fm_repo / "isp-hilbert-spaces" / "comparator.json"),
        "flt:LICENSE": _read(flt_repo / "LICENSE"),
        "flt:README.md": _read(flt_repo / "README.md"),
        "flt:lean-toolchain": _read(flt_repo / "lean-toolchain"),
        "flt:formalization.yaml": _read(flt_repo / "formalization.yaml"),
        "fp:README.md": _read(fp_repo / "README.md"),
        "fp:VERSION": _read(fp_repo / "VERSION"),
        "fp:LICENSE": _read(fp_repo / "LICENSE"),
        "fp:lean/lean-toolchain": _read(fp_repo / "lean" / "lean-toolchain"),
        "fp:lean/CREDITS.md": _read(fp_repo / "lean" / "CREDITS.md"),
        "fp:lean/CREDITS-FILES.tsv": _read(fp_repo / "lean" / "CREDITS-FILES.tsv"),
        "fp:lean/README.md": _read(fp_repo / "lean" / "README.md"),
        "fp:lean/CLAIMS.md": _read(fp_repo / "lean" / "CLAIMS.md"),
        "fp:lean-spec/CLAIMS.md": _read(fp_repo / "lean-spec" / "CLAIMS.md"),
        f"fp:{FLASHPROVE_STATEMENT_PATH}": _read(
            fp_repo / "lean" / "Library" / "VerifiableInference" / "Statements.lean"
        ),
    }
    fm_paths = list_paths(fm_repo)
    flt_paths = list_paths(flt_repo)
    fp_paths = list_paths(fp_repo)
    for prefix in ("zeta23/", "3sum-apsp/", "eth/", "vp-vnp/", "lattices/", "isp-hilbert-spaces/"):
        listed = [path for path in fm_paths if path.startswith(prefix) and path.endswith(".lean")]
        on_disk = sorted(
            path.relative_to(fm_repo).as_posix()
            for path in (fm_repo / prefix[:-1]).rglob("*.lean")
            if path.is_file()
        )
        if on_disk != listed:
            raise AtlasError(f"{prefix} checkout does not match the commit tree")
    return assemble(
        fm_paths,
        flt_paths,
        fp_paths,
        files,
        fm_commit,
        flt_commit,
        fp_commit,
        tag,
        fm_date,
        fm_subject,
        flt_date,
        flt_subject,
        fp_date,
        fp_subject,
    )


def fetch_anthropic(fm_commit: str, flt_commit: str, fp_commit: str) -> dict[str, Any]:
    tag = resolve_tag(FORMAL_MATH_URL, str(load_upstream_pins()["anthropic"]["zeta_tag"]))
    with tempfile.TemporaryDirectory(prefix="atlas-anthropic-") as tmp:
        root = Path(tmp)
        fm_repo = root / "formal-math"
        flt_repo = root / "flt"
        fp_repo = root / "flashprove"
        materialize_upstream(FORMAL_MATH_URL, fm_commit, fm_repo, FORMAL_MATH_SPARSE_PATHS)
        materialize_upstream(FLT_URL, flt_commit, flt_repo, FLT_SPARSE_PATHS)
        materialize_upstream(FLASHPROVE_URL, fp_commit, fp_repo, FLASHPROVE_SPARSE_PATHS)
        return build_anthropic(fm_repo, flt_repo, fp_repo, tag)


def verify_recorded_anthropic() -> None:
    """Rebuild data/anthropic.json from the commits it names and fail on any difference.

    Each commit must be that repository's HEAD or an ancestor of it. generated_at
    and the snapshot digest field are ignored. A fetch or network failure is an AtlasError.
    """
    recorded = read_json(ANTHROPIC_JSON)
    source = recorded.get("source", {})
    fm_commit = str(source.get("commit", ""))
    also = source.get("also") or []
    flt_commit = str(also[0].get("commit", "")) if also else ""
    fp_commit = str(also[1].get("commit", "")) if len(also) > 1 else ""
    if (
        not re.fullmatch(r"[0-9a-f]{40}", fm_commit)
        or not re.fullmatch(r"[0-9a-f]{40}", flt_commit)
        or not re.fullmatch(r"[0-9a-f]{40}", fp_commit)
    ):
        raise AtlasError("anthropic.json has no commit sha")
    rebuilt = fetch_anthropic(fm_commit, flt_commit, fp_commit)
    if snapshot_body(recorded) != snapshot_body(rebuilt):
        raise AtlasError(f"anthropic.json differs from commits {fm_commit}, {flt_commit}, and {fp_commit}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    pins = load_upstream_pins()
    parser.add_argument("--formal-math-sha", default=pins["anthropic"]["commit"])
    parser.add_argument("--flt-sha", default=pins["anthropic"]["flt_commit"])
    parser.add_argument("--flashprove-sha", default=pins["anthropic"]["flashprove_commit"])
    args = parser.parse_args()
    payload = fetch_anthropic(args.formal_math_sha, args.flt_sha, args.flashprove_sha)
    write_json(ANTHROPIC_JSON, payload)
    counts = payload["counts"]
    print(f"wrote {ANTHROPIC_JSON}")
    print(f"digest {payload['snapshot_digest']}")
    print(
        "counts "
        f"releases={counts['releases']} "
        f"lean={counts['lean_files']} "
        f"new={counts['new_results']} "
        f"formalizations={counts['formalizations']} "
        f"protocol={counts['protocol_soundness']}"
    )
    return 0



if __name__ == "__main__":
    try:
        sys.exit(main())
    except AtlasError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
