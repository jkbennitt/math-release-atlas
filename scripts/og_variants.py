#!/usr/bin/env python3
"""Four share-card previews. These are not public/og.png.

The live card stays as it is until one of these is chosen. Each preview drops
the per-source bar panel, so a seventh source cannot collide with a caption.
Variant D's headline is the one allowed joke. Its claim labels stay literal.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

import og_card
from atlaslib import FAMILIES_JSON, claim_word_hits
from og_card import SANS, SERIF_BOLD, font, text_width

WIDTH = 1200
HEIGHT = 630
GAP = 6
_BANNED_RE = re.compile(
    r"\b(?:breakthrough|first ever|solved|proved|proven|proof)\b",
    re.IGNORECASE,
)
DEC7_NAMES = (
    "abc",
    "Roth",
    "Mordell/Faltings",
    "Vojta",
    "Zilber-Pink",
    "ERH",
    "Artin",
    "Dedekind",
)
DEC7_LABEL = "claimed \u00b7 Lean statements public, proofs pending"
RH_LABEL = "Riemann Hypothesis \u00b7 Lean-checked, independently rebuilt"
D_HEADLINE = "Math is SOLVED?"


@dataclass(frozen=True)
class Box:
    kind: str
    label: str
    x0: int
    y0: int
    x1: int
    y1: int
    group: str = ""


@dataclass(frozen=True)
class Figures:
    openai_families: int
    openai_lean: int
    openai_challenge: int
    openai_paper: int
    formalizations: int
    claim: int
    constructions: int
    releases: int


@dataclass(frozen=True)
class Variant:
    key: str
    image: Image.Image
    headline: str
    sub: str
    figures: tuple[tuple[int, str], ...]
    boxes: tuple[Box, ...]
    painted: tuple[str, ...]


def _inflated_hit(left: Box, right: Box, gap: int) -> bool:
    return (
        left.x0 - gap < right.x1
        and right.x0 - gap < left.x1
        and left.y0 - gap < right.y1
        and right.y0 - gap < left.y1
    )


def overlap_failures(boxes: list[Box] | tuple[Box, ...], gap: int = GAP) -> list[str]:
    """Text may not meet text, and text may not meet a bar. Bars in one group may touch."""
    failures: list[str] = []
    items = list(boxes)
    for index, left in enumerate(items):
        if left.x1 <= left.x0 or left.y1 <= left.y0:
            failures.append(f"{left.label!r} has an empty box")
            continue
        for right in items[index + 1 :]:
            if (
                left.kind == "bar"
                and right.kind == "bar"
                and left.group
                and left.group == right.group
            ):
                continue
            if _inflated_hit(left, right, gap):
                failures.append(f"{left.label!r} overlaps {right.label!r}")
    return failures


def figures_from(catalog: dict[str, Any]) -> Figures:
    """Counts the previews are allowed to paint, taken from the catalogue rows."""
    rows = {str(row["name"]): row for row in og_card.share_rows(catalog)}
    needed = (
        "OpenAI Math",
        "AlphaProof Nexus",
        "AlphaEvolve",
        "Formal Papers",
        "Independent",
        "Anthropic",
    )
    missing = [name for name in needed if name not in rows]
    if missing or len(rows) < 6:
        raise SystemExit(f"share previews expected the six catalogues, missing {missing}")

    def segment(name: str, role: str) -> int:
        found = [count for count, item in rows[name]["segments"] if item == role]
        if len(found) != 1 or not isinstance(found[0], int):
            raise SystemExit(f"{name} has no {role} count")
        return found[0]

    openai_lean = segment("OpenAI Math", "lean")
    openai_challenge = segment("OpenAI Math", "challenge")
    openai_paper = segment("OpenAI Math", "paper")
    formalizations = segment("Formal Papers", "lean") + segment("Formal Papers", "paper")
    papers = catalog["formalpapers"]["counts"]["papers"]
    if papers != formalizations:
        raise SystemExit("Formal Papers paper count disagrees with the share row")
    claim = catalog["independent"]["counts"]["claims"]
    if not isinstance(claim, int) or not str(rows["Independent"]["unit"]).startswith(f"{claim} "):
        raise SystemExit("Independent claim count disagrees with the share row")
    constructions = catalog["alphaevolve"]["counts"]["records"]
    if not isinstance(constructions, int) or not str(rows["AlphaEvolve"]["unit"]).startswith(
        f"{constructions} "
    ):
        raise SystemExit("AlphaEvolve construction count disagrees with the share row")
    releases = catalog["anthropic"]["counts"]["releases"]
    if not isinstance(releases, int) or not str(rows["Anthropic"]["unit"]).startswith(f"{releases} "):
        raise SystemExit("Anthropic release count disagrees with the share row")
    families = openai_lean + openai_challenge + openai_paper
    if not str(rows["OpenAI Math"]["unit"]).startswith(f"{families} "):
        raise SystemExit("OpenAI family count disagrees with its segments")
    return Figures(
        openai_families=families,
        openai_lean=openai_lean,
        openai_challenge=openai_challenge,
        openai_paper=openai_paper,
        formalizations=formalizations,
        claim=claim,
        constructions=constructions,
        releases=releases,
    )


class _Card:
    def __init__(self, background: tuple[int, int, int]) -> None:
        self.image = Image.new("RGB", (WIDTH, HEIGHT), background)
        self.draw = ImageDraw.Draw(self.image)
        self.boxes: list[Box] = []
        self.painted: list[str] = []

    def text(
        self,
        face: ImageFont.FreeTypeFont,
        text: str,
        x: int,
        y: int,
        fill: tuple[int, int, int],
    ) -> Box:
        """Paint text with the top of the ink at y. Returns the ink box."""
        og_card.require_glyphs(face, text)
        bbox = face.getbbox(text)
        baseline = y - bbox[1]
        self.draw.text((x, baseline), text, font=face, fill=fill)
        box = Box("text", text, x + bbox[0], baseline + bbox[1], x + bbox[2], baseline + bbox[3])
        self.boxes.append(box)
        self.painted.append(text)
        return box

    def centered(
        self,
        face: ImageFont.FreeTypeFont,
        text: str,
        left: int,
        width: int,
        y: int,
        fill: tuple[int, int, int],
    ) -> Box:
        if text_width(face, text) > width:
            raise SystemExit(f"preview text is wider than its column: {text}")
        x = left + (width - text_width(face, text)) // 2
        return self.text(face, text, x, y, fill)

    def rule(self, x0: int, x1: int, y: int, fill: tuple[int, int, int]) -> None:
        self.draw.line([(x0, y), (x1, y)], fill=fill, width=2)


def _fit(name: str, text: str, start: int, max_width: int, floor: int) -> ImageFont.FreeTypeFont:
    size = start
    while size >= floor:
        face = font(name, size)
        if text_width(face, text) <= max_width:
            return face
        size -= 2
    raise SystemExit(f"preview text does not fit: {text}")


def _footer(card: _Card, ink: tuple[int, int, int]) -> None:
    face = font(SANS, 22)
    card.text(face, "Unofficial", 64, 582, ink)
    host = og_card.card_host()
    card.text(face, host, WIDTH - 64 - text_width(face, host), 582, ink)


def _columns(
    card: _Card,
    columns: list[tuple[int, tuple[str, ...]]],
    y: int,
    number_fill: tuple[int, int, int],
    label_fill: tuple[int, int, int],
) -> None:
    count = len(columns)
    gutter = 28
    width = (WIDTH - 128 - gutter * (count - 1)) // count
    number_face = font(SERIF_BOLD, 92)
    label_face = font(SANS, 26)
    for index, (value, lines) in enumerate(columns):
        left = 64 + index * (width + gutter)
        display = f"{value:,}"
        face = number_face if text_width(number_face, display) <= width else _fit(
            SERIF_BOLD, display, 92, width, 64
        )
        card.centered(face, display, left, width, y, number_fill)
        label_y = y + 112
        for line in lines:
            card.centered(label_face, line, left, width, label_y, label_fill)
            label_y += 34


def _paint_a(figures: Figures) -> Variant:
    ink = (245, 240, 230)
    gold = (242, 196, 92)
    muted = (186, 176, 160)
    card = _Card((14, 13, 12))
    card.text(font(SANS, 22), "MATH RELEASE ATLAS", 64, 44, muted)
    head = _fit(SERIF_BOLD, "The Riemann Hypothesis,", 72, 1040, 56)
    card.text(head, "The Riemann Hypothesis,", 64, 96, ink)
    card.text(font(SERIF_BOLD, head.size), "Lean-checked.", 64, 96 + head.size + 8, gold)
    card.text(font(SANS, 32), "Independently rebuilt.", 64, 268, muted)
    card.rule(64, 280, 328, gold)
    _columns(
        card,
        [
            (figures.claim, ("Lean-checked", "claim")),
            (figures.openai_lean, ("OpenAI, result", "in Lean")),
            (figures.formalizations, ("formalizations of", "published papers")),
        ],
        368,
        gold,
        muted,
    )
    _footer(card, muted)
    return Variant(
        "a",
        card.image,
        "The Riemann Hypothesis, Lean-checked.",
        "Independently rebuilt.",
        (
            (figures.claim, "Lean-checked claim"),
            (figures.openai_lean, "OpenAI, result in Lean"),
            (figures.formalizations, "formalizations of published papers"),
        ),
        tuple(card.boxes),
        tuple(card.painted),
    )


def _paint_b(figures: Figures) -> Variant:
    ink = (255, 244, 236)
    coral = (255, 122, 84)
    muted = (222, 186, 176)
    card = _Card((32, 14, 16))
    card.text(font(SANS, 22), "MATH RELEASE ATLAS", 64, 40, muted)
    card.text(font(SERIF_BOLD, 64), "Every AI math claim.", 64, 88, ink)
    card.text(font(SERIF_BOLD, 64), "In Lean, or not.", 64, 164, coral)
    card.text(
        font(SANS, 28),
        "OpenAI Math. The Riemann Hypothesis is Lean-checked, independently rebuilt.",
        64,
        252,
        muted,
    )
    _columns(
        card,
        [
            (figures.openai_lean, ("result in Lean",)),
            (figures.openai_challenge, ("Lean challenge only",)),
            (figures.openai_paper, ("paper only",)),
        ],
        340,
        coral,
        ink,
    )
    _footer(card, muted)
    return Variant(
        "b",
        card.image,
        "Every AI math claim. In Lean, or not.",
        "OpenAI Math. The Riemann Hypothesis is Lean-checked, independently rebuilt.",
        (
            (figures.openai_lean, "result in Lean"),
            (figures.openai_challenge, "Lean challenge only"),
            (figures.openai_paper, "paper only"),
        ),
        tuple(card.boxes),
        tuple(card.painted),
    )


def _paint_c(figures: Figures) -> Variant:
    ink = (236, 244, 248)
    white = (255, 255, 255)
    muted = (168, 190, 204)
    card = _Card((8, 16, 26))
    card.text(font(SANS, 22), "MATH RELEASE ATLAS", 64, 40, muted)
    card.text(font(SERIF_BOLD, 58), "Already published.", 64, 88, ink)
    card.text(font(SERIF_BOLD, 58), "Then formalized.", 64, 158, white)
    display = f"{figures.formalizations:,}"
    number = _fit(SERIF_BOLD, display, 148, 1070, 96)
    card.text(number, display, 64, 250, white)
    card.text(font(SANS, 30), "formalizations of published papers", 64, 250 + number.size + 16, muted)
    claim = f"{figures.claim:,}"
    claim_face = font(SERIF_BOLD, 56)
    card.text(claim_face, claim, 64, 468, white)
    card.text(font(SANS, 28), "Lean-checked claim", 64 + text_width(claim_face, claim) + 20, 484, ink)
    card.text(font(SANS, 26), RH_LABEL, 64, 540, muted)
    host_face = font(SANS, 22)
    host = og_card.card_host()
    card.text(host_face, "Unofficial", WIDTH - 64 - text_width(host_face, "Unofficial") - text_width(host_face, host) - 28, 582, muted)
    card.text(host_face, host, WIDTH - 64 - text_width(host_face, host), 582, muted)
    return Variant(
        "c",
        card.image,
        "Already published. Then formalized.",
        RH_LABEL,
        (
            (figures.formalizations, "formalizations of published papers"),
            (figures.claim, "Lean-checked claim"),
        ),
        tuple(card.boxes),
        tuple(card.painted),
    )


def load_claims_watch() -> dict[str, Any]:
    path = FAMILIES_JSON.parent / "claims-watch.json"
    watch = json.loads(path.read_text(encoding="utf-8"))
    if watch.get("sorry_files") != watch.get("lean_files"):
        raise SystemExit("claims watch sorry count disagrees with its Lean files")
    if watch.get("theorem_ending") != "sorry":
        raise SystemExit("claims watch theorem ending drifted")
    return watch


def _paint_d(watch: dict[str, Any]) -> Variant:
    """The headline joke is allowed here only. The claim labels are not jokes."""
    white = (255, 255, 255)
    yellow = (255, 226, 64)
    claimed = (255, 196, 170)
    checked = (186, 236, 198)
    muted = (190, 190, 190)
    card = _Card((0, 0, 0))
    statements = int(watch["lean_files"])
    card.text(font(SANS, 32), "Math is", 64, 28, white)
    solved = _fit(SERIF_BOLD, "SOLVED?", 108, 1070, 88)
    card.text(solved, "SOLVED?", 64, 68, yellow)
    tagline = f"{statements} statements. {statements} sorrys."
    card.text(font(SERIF_BOLD, 40), tagline, 64, 210, white)
    name_face = font(SERIF_BOLD, 32)
    columns = 4
    column_width = 250
    for index, name in enumerate(DEC7_NAMES):
        row, col = divmod(index, columns)
        card.text(name_face, name, 64 + col * 272, 292 + row * 58, white)
        if text_width(name_face, name) > column_width:
            raise SystemExit(f"claims-watch name does not fit: {name}")
    card.text(font(SANS, 24), DEC7_LABEL, 64, 430, claimed)
    card.text(font(SANS, 26), RH_LABEL, 64, 488, checked)
    _footer(card, muted)
    return Variant(
        "d",
        card.image,
        D_HEADLINE,
        f"{tagline} {DEC7_LABEL} | {RH_LABEL}",
        (
            (statements, "statements"),
            (statements, "sorrys"),
        ),
        tuple(card.boxes),
        tuple(card.painted),
    )


def render_variants(catalog: dict[str, Any]) -> list[Variant]:
    figures = figures_from(catalog)
    watch = load_claims_watch()
    return [_paint_a(figures), _paint_b(figures), _paint_c(figures), _paint_d(watch)]


def share_variant_failures(catalog: dict[str, Any]) -> list[str]:
    """The four previews fit the canvas, and their text does not collide."""
    failures: list[str] = []
    overlapping = [
        Box("text", "left", 0, 0, 20, 20),
        Box("text", "right", 16, 8, 40, 28),
    ]
    if not overlap_failures(overlapping):
        failures.append("overlapping preview text was accepted")
    separated = [
        Box("text", "left", 0, 0, 20, 20),
        Box("text", "right", 26, 0, 46, 20),
    ]
    if overlap_failures(separated):
        failures.append(f"separated preview text was rejected: {overlap_failures(separated)}")
    bar_hit = [
        Box("bar", "share", 0, 30, 80, 50, "row"),
        Box("text", "caption", 10, 40, 70, 60),
    ]
    if not overlap_failures(bar_hit):
        failures.append("text on a share bar was accepted")
    bar_clear = [
        Box("bar", "share", 0, 30, 80, 50, "row"),
        Box("text", "caption", 0, 56, 70, 76),
    ]
    if overlap_failures(bar_clear):
        failures.append("text clear of a share bar was rejected")
    touching_bars = [
        Box("bar", "lean", 0, 0, 40, 16, "same"),
        Box("bar", "paper", 40, 0, 80, 16, "same"),
    ]
    if overlap_failures(touching_bars):
        failures.append("segments of one bar were rejected for touching")
    variants = render_variants(catalog)
    if [item.key for item in variants] != ["a", "b", "c", "d"]:
        failures.append("the four share previews were not all drawn")
    blob = json.dumps(catalog)
    watch = load_claims_watch()
    entry = f"{catalog['independent']['title']}\n{catalog['independent']['statement']}"
    entry_names_grh = "GRH" in entry or "Generalized Riemann" in entry
    for variant in variants:
        if variant.image.size != (WIDTH, HEIGHT):
            failures.append(f"og_{variant.key} is {variant.image.size}")
        if any(box.kind == "bar" for box in variant.boxes):
            failures.append(f"og_{variant.key} still draws a per-source bar")
        hits = overlap_failures(variant.boxes)
        if hits:
            failures.append(f"og_{variant.key} overlaps: {hits[0]}")
        for box in variant.boxes:
            if box.x0 < 24 or box.y0 < 16 or box.x1 > WIDTH - 24 or box.y1 > HEIGHT - 12:
                failures.append(f"og_{variant.key} text leaves the card: {box.label!r}")
                break
        painted = " ".join(variant.painted)
        if "Unofficial" not in painted or og_card.card_host() not in painted:
            failures.append(f"og_{variant.key} dropped Unofficial or the URL")
        folded = painted.casefold()
        if "riemann hypothesis" in folded and (
            "lean-checked" not in folded or "independently rebuilt" not in folded
        ):
            failures.append(f"og_{variant.key} names the Riemann Hypothesis without the independent entry's wording")
        if not entry_names_grh and ("GRH" in painted or "Generalized Riemann" in painted):
            failures.append(f"og_{variant.key} adds GRH, which the independent entry does not name")
        if variant.key == "d":
            if variant.headline != D_HEADLINE or "SOLVED?" not in painted:
                failures.append("the meme headline is missing its question mark")
            if DEC7_LABEL not in painted or RH_LABEL not in painted:
                failures.append("the meme card dropped a claim label")
            tagline = f"{watch['lean_files']} statements. {watch['sorry_files']} sorrys."
            if tagline not in painted:
                failures.append("the meme card dropped the statements tagline")
            for name in DEC7_NAMES:
                if name not in variant.painted:
                    failures.append(f"the meme card dropped {name}")
            if variant.figures != ((watch["lean_files"], "statements"), (watch["sorry_files"], "sorrys")):
                failures.append(f"the meme card numbers drifted from the claims watch: {variant.figures}")
            body = painted.replace("SOLVED?", "")
            word_hits = claim_word_hits(body)
            if word_hits or _BANNED_RE.search(body):
                failures.append(f"the meme card's labels overclaim: {word_hits}")
            continue
        word_hits = claim_word_hits(painted)
        banned = _BANNED_RE.search(painted)
        if word_hits or banned:
            failures.append(f"og_{variant.key} overclaims: {word_hits or banned.group(0)}")
        for value, _label in variant.figures:
            if str(value) not in blob:
                failures.append(f"og_{variant.key} paints {value}, which is not in the catalogue")
        if variant.figures and variant.key == "b":
            lean, challenge, paper = (item[0] for item in variant.figures)
            if lean + challenge + paper != figures_from(catalog).openai_families:
                failures.append("OpenAI preview counts do not add up to its families")
    return failures


def main() -> int:
    dest = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/opt/cursor/artifacts")
    dest.mkdir(parents=True, exist_ok=True)
    catalog = json.loads(FAMILIES_JSON.read_text(encoding="utf-8"))
    for variant in render_variants(catalog):
        path = dest / f"og_{variant.key}.png"
        path.write_bytes(og_card.png_bytes(variant.image))
        figures = ", ".join(f"{value:,} {label}" for value, label in variant.figures) or "none"
        print(f"{path}\n  headline: {variant.headline}\n  sub: {variant.sub}\n  numbers: {figures}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
