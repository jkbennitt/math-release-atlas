#!/usr/bin/env python3
"""Draw the link-preview card, and the home-page share rows.

The image is the poster: one headline, the 7 Dec statements, and the
Riemann Hypothesis archive. The home page still draws one share bar per
registered source. A source that matches none of those shapes stops the
build. The alt text is card_alt().
"""

from __future__ import annotations

import io
import json
import re
from dataclasses import dataclass
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from atlaslib import (
    FAMILIES_JSON,
    PREVIEW_HEIGHT,
    PREVIEW_IMAGE_NAME,
    PREVIEW_WIDTH,
    ROOT,
    SOCIAL_IMAGE_ALT_MAX,
    preview_entries,
    published_prefix,
    claim_word_failures,
    scan_overclaims,
)

FONT_DIR = ROOT / "scripts" / "fonts"
SERIF_BOLD = "AtlasCardSerif-Bold.ttf"
SANS = "AtlasCardSans-Regular.ttf"

BG = (243, 239, 230)
PAPER = (250, 247, 241)
INK = (29, 26, 22)
MUTED = (78, 72, 63)
LINE = (221, 212, 198)
ACCENT = (31, 77, 74)
# Lightness steps, each at least 3:1 on #f3efe6. #2c6f6f is 5.07:1, #b37a4c is 3.15:1.
# #93866e is 3.11:1. The partly-in-Lean segment is hatched so it stays apart from the tan.
CHALLENGE = (44, 111, 111)
PARTIAL = (179, 122, 76)
PAPER_ONLY = (147, 134, 110)
NOTEBOOK = (12, 36, 92)
MARK_INK = (244, 240, 230)
GOLD = (228, 196, 138)
HATCH_STEP = 4
# Rendered bar swatches stay at least this far apart on a 0–255 gray ramp.
GRAY_GAP = 12

BRAND = "Math Release Atlas"
HEADLINE = "AI math claims: on paper, or in Lean?"
# The home page keeps this question. The preview image uses the poster below.
CARD_KICKER = "Math is"
CARD_JOKE = "SOLVED?"
WATCH_LABEL = "Lean-checked independently \u00b7 written arguments not released"
RH_LABEL = "Riemann Hypothesis \u00b7 Lean-checked, independently rebuilt \u00b7 not yet read through"
INDEPENDENT_CAPTION = "2 claims · no mathematician read-through · atlas did not run Lean"
INDEPENDENT_ALT = "· no mathematician read-through"
PANEL_TITLE = "SHARE OF EACH CATALOGUE WITH LEAN FILES"
UNAFFILIATED = "Unofficial · not affiliated with any lab"
SENTENCE_TAIL = ", each at a pinned commit."
CAPTION_GAP = "  \u00b7  "
LEAN_MAIN = "main-result-formalized"
LEAN_CHALLENGE = "comparator-challenge-only"
LEAN_NONE = "none"
KIND_NEW = "new-result"
KIND_FORMALIZATION = "formalization"
KIND_PROTOCOL = "protocol-soundness"
LIBRARY_SHAPE = "formalization-library"
CLAIM_SHAPE = "independent-claim"
ROW_BAR_OFFSET = 18
ROW_BAR_HEIGHT = 20
ROW_AFTER_BAR = 14
_INITIALS = re.compile(r"[A-Za-z]+(?:['\u2019][A-Za-z]+)?")
_NOT_FORMALIZED = "NOT FORMALIZED"

LX = 56
LW = 520
RX = 624
RW = 520
PANEL_TOP = 40
PANEL_BOTTOM = 548
# Room to the right of every bar for the percent, in dark ink.
PERCENT_GUTTER = 72
SHARE_LABEL = "Share with Lean files"
LEGEND_SWATCH = 18
LEGEND_GAP = 22
LEGEND_LINE = 22


@dataclass(frozen=True)
class SegmentStyle:
    role: str
    label: str
    fill: tuple[int, int, int]
    hatch: bool


# Order is the legend order. A role is listed only when some bar has a positive count.
STYLES: tuple[SegmentStyle, ...] = (
    SegmentStyle("lean", "result in Lean", ACCENT, False),
    SegmentStyle("challenge", "Lean challenge only", CHALLENGE, False),
    SegmentStyle("partial", "partly in Lean", PARTIAL, True),
    SegmentStyle("paper", "paper only", PAPER_ONLY, False),
    SegmentStyle("notebook", "checked by notebook", NOTEBOOK, False),
)
_STYLE_BY_ROLE = {style.role: style for style in STYLES}


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    path = FONT_DIR / name
    if not path.is_file():
        raise SystemExit(f"missing preview font {path}")
    return ImageFont.truetype(path, size)


def draw_mark(draw: ImageDraw.ImageDraw, x: int, y: int, size: int) -> None:
    """Same grid mark as public/favicon.svg, scaled up."""
    scale = size / 32
    draw.rounded_rectangle(
        [x, y, x + size, y + size],
        radius=round(6 * scale),
        fill=ACCENT,
    )

    def px(value: float) -> int:
        return round(x + value * scale)

    def py(value: float) -> int:
        return round(y + value * scale)

    stroke = max(2, round(1.6 * scale))
    for y_line in (10, 16, 22):
        draw.line([(px(8), py(y_line)), (px(24), py(y_line))], fill=MARK_INK, width=stroke)
    for x_line in (12, 20):
        draw.line([(px(x_line), py(8)), (px(x_line), py(24))], fill=MARK_INK, width=stroke)
    dot = 2.2 * scale
    cx, cy = px(16), py(16)
    draw.ellipse([cx - dot, cy - dot, cx + dot, cy + dot], fill=GOLD)


def ink_top(face: ImageFont.FreeTypeFont, text: str, y: int) -> int:
    """Place the top of the ink at y. FreeType's origin is the baseline."""
    top = face.getbbox(text)[1]
    return y - top


def text_width(face: ImageFont.FreeTypeFont, text: str) -> int:
    box = face.getbbox(text)
    return box[2] - box[0]


def require_glyphs(face: ImageFont.FreeTypeFont, text: str) -> None:
    """The card subset has empty boxes for ő, the dagger, and the en dash."""
    missing = []
    for char in set(text):
        if char.isspace():
            continue
        box = face.getbbox(char)
        if box[2] <= box[0] or box[3] <= box[1]:
            missing.append(char)
    if missing:
        shown = ", ".join(repr(char) for char in missing)
        raise SystemExit(f"preview font is missing glyphs: {shown}")


def wrap_text(face: ImageFont.FreeTypeFont, text: str, max_width: int) -> list[str]:
    if not text:
        return []
    lines: list[str] = []
    current = ""
    for word in text.split():
        trial = word if not current else f"{current} {word}"
        if text_width(face, trial) <= max_width:
            current = trial
            continue
        if current:
            lines.append(current)
        current = word
    if current:
        lines.append(current)
    return lines


def card_host() -> str:
    prefix = published_prefix()
    if not prefix:
        raise SystemExit("preview card cannot read the published host")
    host = prefix
    for scheme in ("https://", "http://"):
        if host.startswith(scheme):
            host = host[len(scheme) :]
            break
    return host.rstrip("/")


def percent(part: int, total: int) -> int:
    """Half-even percentage, so the card and the alt text round the same way."""
    if total <= 0:
        raise SystemExit("share bar has an empty catalogue")
    quotient, remainder = divmod(part * 100, total)
    if remainder * 2 < total:
        return quotient
    if remainder * 2 > total:
        return quotient + 1
    if quotient % 2 == 0:
        return quotient
    return quotient + 1


def _plural(count: int, singular: str, plural_form: str | None = None) -> str:
    word = singular if count == 1 else (plural_form or f"{singular}s")
    return f"{count} {word}"


def _channel(value: float) -> float:
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def _luminance(color: tuple[int, int, int]) -> float:
    red, green, blue = (_channel(part / 255) for part in color)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _contrast(left: tuple[int, int, int], right: tuple[int, int, int]) -> float:
    lighter = max(_luminance(left), _luminance(right))
    darker = min(_luminance(left), _luminance(right))
    return (lighter + 0.05) / (darker + 0.05)


def style_for(role: str) -> SegmentStyle:
    style = _STYLE_BY_ROLE.get(role)
    if style is None:
        raise SystemExit(f"share card has no swatch for {role}")
    return style


def legend_for(rows: list[dict[str, Any]]) -> list[SegmentStyle]:
    """Legend entries for roles that actually appear, in swatch order."""
    present: set[str] = set()
    for row in rows:
        for count, role in row["segments"]:
            if role not in _STYLE_BY_ROLE:
                raise SystemExit(f"share card has no swatch for {role}")
            if count > 0:
                present.add(role)
    return [style for style in STYLES if style.role in present]


def _legend_lines(
    styles: list[SegmentStyle],
    face: ImageFont.FreeTypeFont,
    width: int,
) -> list[list[SegmentStyle]]:
    lines: list[list[SegmentStyle]] = []
    current: list[SegmentStyle] = []
    cursor = 0
    for style in styles:
        item = 26 + text_width(face, style.label)
        if item > width:
            raise SystemExit(f"legend does not fit: {style.label}")
        extra = LEGEND_GAP if current else 0
        if current and cursor + extra + item > width:
            lines.append(current)
            current = [style]
            cursor = item
            continue
        cursor += extra + item
        current.append(style)
    if current:
        lines.append(current)
    return lines


def _legend_height(line_count: int) -> int:
    if line_count <= 0:
        return 0
    return LEGEND_SWATCH + (line_count - 1) * LEGEND_LINE


def _fill_segment(
    image: Image.Image,
    box: list[int],
    fill: tuple[int, int, int],
    hatch: bool,
) -> None:
    """A 1px ink outline so neighboring segments stay separate. One role is hatched."""
    x0, y0, x1, y1 = (int(value) for value in box)
    width, height = x1 - x0, y1 - y0
    if width <= 0 or height <= 0:
        return
    if hatch:
        tile = Image.new("RGB", (width, height), fill)
        tile_draw = ImageDraw.Draw(tile)
        for offset in range(-height, width + height, HATCH_STEP):
            tile_draw.line([(offset, 0), (offset + height, height)], fill=INK, width=1)
        image.paste(tile, (x0, y0))
        ImageDraw.Draw(image).rectangle([x0, y0, x1, y1], outline=INK, width=1)
        return
    ImageDraw.Draw(image).rectangle([x0, y0, x1, y1], fill=fill, outline=INK, width=1)


def _mean_gray(image: Image.Image) -> float:
    pixels = list(image.convert("L").getdata())
    return sum(pixels) / len(pixels)


def _swatch_grays(scale: int) -> list[tuple[str, float]]:
    """Gray means of the bar swatches. scale=3 is a 400px-wide card."""
    grays: list[tuple[str, float]] = []
    width, height = 120 * scale, 36 * scale
    for style in STYLES:
        image = Image.new("RGB", (width, height), BG)
        _fill_segment(image, [0, 0, width, height], style.fill, style.hatch)
        if scale != 1:
            image = image.resize((width // scale, height // scale), Image.Resampling.LANCZOS)
        grays.append((style.role, _mean_gray(image)))
    return grays


def _require_gray_gap(grays: list[tuple[str, float]], label: str) -> None:
    for index, (left_role, left) in enumerate(grays):
        for right_role, right in grays[index + 1 :]:
            gap = abs(left - right)
            if gap < GRAY_GAP:
                raise SystemExit(
                    f"{left_role} and {right_role} are {gap:.1f} gray apart {label}"
                )


def _require_segment_contrast() -> None:
    """Each fill reads on the page and on the card. Swatches stay apart in grayscale."""
    for style in STYLES:
        for ground_name, ground in (("background", BG), ("paper", PAPER)):
            ratio = _contrast(style.fill, ground)
            if ratio < 3:
                raise SystemExit(f"{style.role} segment is {ratio:.2f}:1 on the {ground_name}")
    for style in STYLES:
        if style.role not in {"partial", "paper"}:
            continue
        ratio = _contrast(INK, style.fill)
        if ratio < 3:
            raise SystemExit(f"segment outline is {ratio:.2f}:1 on {style.role}")
    for left_role, right_role in (
        ("lean", "challenge"),
        ("challenge", "paper"),
        ("lean", "partial"),
        ("lean", "paper"),
    ):
        ratio = _contrast(style_for(left_role).fill, style_for(right_role).fill)
        if ratio < 1.5:
            raise SystemExit(f"{left_role} and {right_role} are {ratio:.2f}:1 apart")
    _require_gray_gap(_swatch_grays(1), "at full size")
    _require_gray_gap(_swatch_grays(3), "at a 400px-wide downscale")


def _reject_overclaim(text: str) -> None:
    failures = scan_overclaims(text, "preview card")
    failures.extend(claim_word_failures(text, "preview card"))
    if failures:
        raise SystemExit(failures[0])


def _initials(title: str) -> str:
    words = _INITIALS.findall(title)
    if not words:
        raise SystemExit(f"preview card cannot initial a release title {title!r}")
    return "".join(word[0].upper() for word in words)


def _families_for(catalog: dict[str, Any], source_id: str) -> list[dict[str, Any]]:
    families = catalog.get("families")
    if not isinstance(families, list):
        return []
    matched: list[dict[str, Any]] = []
    for family in families:
        if isinstance(family, dict) and family.get("source") == source_id:
            matched.append(family)
    return matched


def _catalogue_blocks(catalog: dict[str, Any]) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for value in catalog.values():
        if not isinstance(value, dict):
            continue
        source = value.get("source")
        if isinstance(source, dict) and isinstance(source.get("id"), str):
            blocks.append(value)
    return blocks


def _block_for(catalog: dict[str, Any], source_id: str, name: str) -> dict[str, Any] | None:
    matches = [block for block in _catalogue_blocks(catalog) if block["source"]["id"] == source_id]
    if len(matches) > 1:
        raise SystemExit(f"{name} matches more than one catalogue")
    return matches[0] if matches else None


def _family_row(name: str, org: str, families: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {LEAN_MAIN: 0, LEAN_CHALLENGE: 0, LEAN_NONE: 0}
    for family in families:
        lean = family.get("lean")
        status = lean.get("status") if isinstance(lean, dict) else None
        if status not in counts:
            raise SystemExit(f"{name} has a Lean status the share card cannot draw")
        counts[status] += 1
    total = sum(counts.values())
    if total <= 0:
        raise SystemExit(f"{name} has no result families")
    main = counts[LEAN_MAIN]
    challenge = counts[LEAN_CHALLENGE]
    paper = counts[LEAN_NONE]
    lean = main + challenge
    family_noun = "result family" if total == 1 else "result families"
    clause = f"{total} {org} {family_noun}"
    caption = (
        f"{main} result in Lean{CAPTION_GAP}{challenge} challenge only{CAPTION_GAP}{paper} paper only"
    )
    alt = f"{total}: {main} Lean, {challenge} challenge, {paper} paper"
    return {
        "name": name,
        "org": org,
        "unit": f"{total} {family_noun}",
        "percent": f"{percent(lean, total)}%",
        "caption": caption,
        "short_caption": (
            f"{main} in Lean{CAPTION_GAP}{challenge} challenge{CAPTION_GAP}{paper} paper"
        ),
        "clause": clause,
        "alt": alt,
        "segments": [(main, "lean"), (challenge, "challenge"), (paper, "paper")],
    }


def _gap_series(gap_id: str) -> str:
    head = gap_id.split("-", 1)[0]
    if head.lower() == "oeis":
        return head.upper()
    raise SystemExit(f"preview card cannot name the paper gap {gap_id}")


def _file_row(name: str, org: str, block: dict[str, Any]) -> dict[str, Any]:
    counts = block.get("counts")
    files = counts.get("lean_files") if isinstance(counts, dict) else None
    if not isinstance(files, int):
        raise SystemExit(f"{name} has no Lean-file count")
    gaps = block.get("gaps")
    if not isinstance(gaps, list):
        raise SystemExit(f"{name} has no paper gap")
    matched = [
        gap
        for gap in gaps
        if isinstance(gap, dict)
        and str(gap.get("id", "")).lower().startswith("oeis")
        and isinstance(gap.get("absent"), int)
    ]
    if len(matched) != 1:
        raise SystemExit(f"{name} needs one paper gap with an absent count")
    absent = int(matched[0]["absent"])
    total = files + absent
    if total <= 0:
        raise SystemExit(f"{name} has no files to share")
    series = _gap_series(str(matched[0]["id"]))
    file_noun = "file" if files == 1 else "files"
    lean_noun = "Lean file" if files == 1 else "Lean files"
    who = name if name == org else f"{org} {name}"
    return {
        "name": name,
        "org": org,
        "unit": f"{files} {file_noun} + {absent} named in paper",
        "percent": f"{percent(files, total)}%",
        "caption": f"{files} {lean_noun}{CAPTION_GAP}{absent} {series} results in paper, no file",
        "short_caption": f"{files} Lean{CAPTION_GAP}{absent} no file",
        "clause": f"{files} {who} {lean_noun}",
        "alt": f"({files} {file_noun}, {absent} paper only)",
        "segments": [(files, "lean"), (absent, "paper")],
    }


def _release_row(name: str, org: str, block: dict[str, Any]) -> dict[str, Any]:
    releases = block.get("releases")
    if not isinstance(releases, list) or not releases:
        raise SystemExit(f"{name} has no releases")
    counts = block.get("counts") if isinstance(block.get("counts"), dict) else {}
    recorded = counts.get("releases")
    if isinstance(recorded, int) and recorded != len(releases):
        raise SystemExit(f"{name} release count disagrees with its release list")
    new_results: list[dict[str, Any]] = []
    formalizations: list[dict[str, Any]] = []
    full = 0
    partial = 0
    paper = 0
    for release in releases:
        if not isinstance(release, dict):
            raise SystemExit(f"{name} has a release the share card cannot draw")
        kind = release.get("kind")
        if kind == KIND_NEW:
            new_results.append(release)
        elif kind == KIND_FORMALIZATION:
            formalizations.append(release)
        elif kind == KIND_PROTOCOL:
            pass
        else:
            raise SystemExit(f"{name} has a release kind the share card cannot draw")
        release_counts = release.get("counts")
        lean_files = release_counts.get("lean_files") if isinstance(release_counts, dict) else None
        if not isinstance(lean_files, int):
            raise SystemExit(f"{name} has a release without a Lean-file count")
        gaps = release.get("gaps")
        not_formalized = isinstance(gaps, list) and any(
            isinstance(gap, dict) and gap.get("status") == _NOT_FORMALIZED for gap in gaps
        )
        if lean_files <= 0:
            paper += 1
        elif not_formalized:
            partial += 1
        else:
            full += 1
    total = len(releases)
    with_lean = full + partial
    recorded_new = counts.get("new_results")
    recorded_formal = counts.get("formalizations")
    if isinstance(recorded_new, int) and recorded_new != len(new_results):
        raise SystemExit(f"{name} new-result count disagrees with its releases")
    if isinstance(recorded_formal, int) and recorded_formal != len(formalizations):
        raise SystemExit(f"{name} formalization count disagrees with its releases")
    protocols = sum(1 for release in releases if isinstance(release, dict) and release.get("kind") == KIND_PROTOCOL)
    recorded_protocol = counts.get("protocol_soundness")
    if isinstance(recorded_protocol, int) and recorded_protocol != protocols:
        raise SystemExit(f"{name} protocol-soundness count disagrees with its releases")
    tags = [_initials(str(release.get("title") or "")) for release in formalizations]
    formal_phrase = _plural(len(formalizations), "formalization")
    if tags:
        formal_phrase += f" ({', '.join(tags)})"
    protocol_phrase = ""
    protocol_alt = ""
    if protocols:
        protocol_phrase = f", {protocols} protocol"
        protocol_alt = f", {_plural(protocols, 'protocol')}"
    new_phrase = _plural(len(new_results), "new result")
    release_noun = "release" if total == 1 else "releases"
    who = name if name == org else f"{org} {name}"
    if partial and protocols:
        caption = (
            f"{full} in Lean{CAPTION_GAP}{partial} partly in Lean{CAPTION_GAP}"
            f"{_plural(len(formalizations), 'formalization')}, {protocols} protocol"
        )
        short_caption = (
            f"{full} in Lean{CAPTION_GAP}{partial} partly in Lean{CAPTION_GAP}{protocols} protocol"
        )
    elif partial:
        caption = (
            f"{full} in Lean{CAPTION_GAP}{partial} partly in Lean{CAPTION_GAP}"
            f"{len(new_results)} new, {formal_phrase}{protocol_phrase}"
        )
        short_caption = (
            f"{full} in Lean{CAPTION_GAP}{partial} partly in Lean{CAPTION_GAP}{formal_phrase}{protocol_phrase}"
        )
    else:
        caption = f"{with_lean} of {total} with Lean{CAPTION_GAP}{new_phrase}, {formal_phrase}{protocol_phrase}"
        short_caption = f"{with_lean} of {total} with Lean"
    return {
        "name": name,
        "org": org,
        "unit": f"{total} {release_noun}",
        "percent": f"{percent(with_lean, total)}%",
        "caption": caption,
        "short_caption": short_caption,
        "clause": f"{total} {who} {release_noun}",
        "alt": (
            f"{with_lean} of {total}: {_plural(len(new_results), 'new', 'new')}, "
            f"{_plural(len(formalizations), 'formalization')}{protocol_alt}"
        ),
        "segments": [(full, "lean"), (partial, "partial"), (paper, "paper")],
    }


def _notebook_row(name: str, org: str, block: dict[str, Any]) -> dict[str, Any]:
    records = block.get("records")
    counts = block.get("counts") if isinstance(block.get("counts"), dict) else {}
    if not isinstance(records, list) or not records:
        raise SystemExit(f"{name} has no notebook constructions")
    if counts.get("lean_files") != 0:
        raise SystemExit(f"{name} reports Lean files in a notebook catalogue")
    recorded = counts.get("records")
    if isinstance(recorded, int) and recorded != len(records):
        raise SystemExit(f"{name} construction count disagrees with its rows")
    total = len(records)
    notebooks = counts.get("notebooks")
    notebook_count = notebooks if isinstance(notebooks, int) else total
    return {
        "name": name,
        "org": org,
        "unit": f"{total} constructions",
        "percent": f"{percent(0, total)}%",
        "caption": f"0 in Lean{CAPTION_GAP}{total} checked by notebook",
        "short_caption": f"0 in Lean{CAPTION_GAP}{notebook_count} notebooks",
        "clause": f"{total} {name} notebook constructions",
        "alt": f"{total} constructions",
        "segments": [(total, "notebook")],
    }


def _library_row(name: str, org: str, block: dict[str, Any]) -> dict[str, Any]:
    counts = block.get("counts") if isinstance(block.get("counts"), dict) else {}
    papers = counts.get("papers")
    with_lean = counts.get("papers_with_lean")
    if not isinstance(papers, int) or papers <= 0 or not isinstance(with_lean, int):
        raise SystemExit(f"{name} has no formalization count")
    if with_lean < 0 or with_lean > papers:
        raise SystemExit(f"{name} formalization count does not fit its papers")
    paper_only = papers - with_lean
    noun = "formalization" if papers == 1 else "formalizations"
    caption = f"{papers} {noun}" if paper_only == 0 else f"{with_lean} with Lean files{CAPTION_GAP}{paper_only} without"
    return {
        "name": name,
        "org": org,
        "unit": f"{papers} {noun}",
        "percent": f"{percent(with_lean, papers)}%",
        "caption": caption,
        "short_caption": caption,
        "clause": f"{papers} {name}",
        "alt": f"({papers})",
        "segments": [(with_lean, "lean"), (paper_only, "paper")],
    }


def _claim_row(name: str, org: str, block: dict[str, Any]) -> dict[str, Any]:
    counts = block.get("counts") if isinstance(block.get("counts"), dict) else {}
    claims = counts.get("claims")
    if not isinstance(claims, int) or claims != 2:
        raise SystemExit(f"{name} does not have two Lean-checked claims")
    if counts.get("lean_checked") != claims or counts.get("table_rows") != claims:
        raise SystemExit(f"{name} claim count does not match its home row")
    badge = str(block.get("badge") or "")
    if badge != "Lean-checked claim, independently rebuilt":
        raise SystemExit(f"{name} badge drifted")
    # No percent and no bar. A 100% Lean bar would read as the claim itself.
    return {
        "name": name,
        "org": org,
        "unit": "2 claims",
        "percent": "",
        "caption": INDEPENDENT_CAPTION,
        "short_caption": INDEPENDENT_CAPTION,
        "clause": f"2 {name} claims",
        "alt": INDEPENDENT_ALT,
        "segments": [],
    }


def row_for(catalog: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    source_id = str(entry["id"])
    name = str(entry["name"])
    org = str(entry["org"])
    families = _families_for(catalog, source_id)
    block = _block_for(catalog, source_id, name)
    if families and block is not None:
        raise SystemExit(f"{name} matches more than one share-card catalogue")
    if families:
        return _family_row(name, org, families)
    if block is None:
        raise SystemExit(f"{name} has no catalogue the share card can draw")
    if block.get("catalogue_shape") == LIBRARY_SHAPE:
        return _library_row(name, org, block)
    if block.get("catalogue_shape") == CLAIM_SHAPE:
        return _claim_row(name, org, block)
    if isinstance(block.get("releases"), list):
        return _release_row(name, org, block)
    counts = block.get("counts") if isinstance(block.get("counts"), dict) else {}
    if isinstance(block.get("records"), list) and counts.get("lean_files") == 0:
        return _notebook_row(name, org, block)
    return _file_row(name, org, block)


def share_rows(catalog: dict[str, Any]) -> list[dict[str, Any]]:
    entries = preview_entries(catalog["sources"]["sources"])
    rows = []
    for entry in entries:
        row = row_for(catalog, entry)
        _reject_overclaim(str(row["caption"]))
        _reject_overclaim(str(row["short_caption"]))
        rows.append(row)
    if not rows:
        raise SystemExit("preview card has no sources")
    return rows


def share_sentence(rows: list[dict[str, Any]]) -> str:
    clauses = [str(row["clause"]) for row in rows]
    if len(clauses) == 1:
        joined = clauses[0]
    elif len(clauses) == 2:
        joined = f"{clauses[0]} and {clauses[1]}"
    else:
        joined = ", ".join(clauses[:-1]) + " and " + clauses[-1]
    return f"{joined}{SENTENCE_TAIL}"


def claims_watch() -> dict[str, Any]:
    path = FAMILIES_JSON.parent / "claims-watch.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("sorry_files") != payload.get("lean_files"):
        raise SystemExit("claims watch sorry count disagrees with its Lean files")
    if payload.get("theorem_ending") != "sorry":
        raise SystemExit("claims watch theorem ending drifted")
    return payload


def poster_names(watch: dict[str, Any]) -> list[str]:
    """Headline names the card font can draw. It has no en dash."""
    names = []
    for item in watch["headline"]:
        name = str(item["name"]).replace("\u2013", "-")
        if not name:
            raise SystemExit("claims watch headline is missing a name")
        names.append(name)
    if len(names) < 2:
        raise SystemExit("claims watch headline is too short for the poster")
    return names


def card_alt(catalog: dict[str, Any]) -> str:
    """Image alt for the poster. It describes the card and skips the headline joke."""
    del catalog
    watch = claims_watch()
    count = int(watch["lean_files"])
    names = ", ".join(poster_names(watch))
    alt = (
        f"{count} Lean statements from the 7 Dec archive. "
        f"Lean-checked independently rebuilt; written arguments not released: {names}. "
        "Riemann Hypothesis, Lean-checked and independently rebuilt, not yet read through. "
        "Unofficial."
    )
    _reject_overclaim(alt)
    if "SOLVED" in alt:
        raise SystemExit("preview alt repeats the headline joke")
    if len(alt) > SOCIAL_IMAGE_ALT_MAX:
        raise SystemExit(f"preview alt is {len(alt)} characters, over {SOCIAL_IMAGE_ALT_MAX}")
    return alt


POSTER_BG = (0, 0, 0)
POSTER_WHITE = (255, 255, 255)
POSTER_YELLOW = (255, 226, 64)
POSTER_AMBER = (255, 186, 64)
POSTER_AMBER_INK = (28, 16, 0)
POSTER_MINT = (128, 232, 176)
POSTER_MINT_INK = (6, 36, 24)
POSTER_MUTED = (168, 168, 168)
POSTER_GAP = 8


@dataclass(frozen=True)
class Box:
    kind: str
    label: str
    x0: int
    y0: int
    x1: int
    y1: int
    group: str = ""


def _hit(left: Box, right: Box, gap: int) -> bool:
    return (
        left.x0 - gap < right.x1
        and right.x0 - gap < left.x1
        and left.y0 - gap < right.y1
        and right.y0 - gap < left.y1
    )


def _inside(inner: Box, outer: Box) -> bool:
    return (
        inner.x0 >= outer.x0
        and inner.y0 >= outer.y0
        and inner.x1 <= outer.x1
        and inner.y1 <= outer.y1
    )


def overlap_failures(boxes: list[Box] | tuple[Box, ...], gap: int = POSTER_GAP) -> list[str]:
    """Text stays off other text. A label may sit inside its own pill."""
    failures: list[str] = []
    items = list(boxes)
    for index, left in enumerate(items):
        if left.x1 <= left.x0 or left.y1 <= left.y0:
            failures.append(f"{left.label!r} has an empty box")
            continue
        for right in items[index + 1 :]:
            if left.kind == "text" and right.kind == "pill" and left.group and left.group == right.group and _inside(left, right):
                continue
            if right.kind == "text" and left.kind == "pill" and right.group and right.group == left.group and _inside(right, left):
                continue
            if _hit(left, right, gap):
                failures.append(f"{left.label!r} overlaps {right.label!r}")
    return failures


class _Poster:
    def __init__(self) -> None:
        self.image = Image.new("RGB", (PREVIEW_WIDTH, PREVIEW_HEIGHT), POSTER_BG)
        self.draw = ImageDraw.Draw(self.image)
        self.boxes: list[Box] = []
        self.lines: list[str] = []

    def text(
        self,
        face: ImageFont.FreeTypeFont,
        text: str,
        x: int,
        y: int,
        fill: tuple[int, int, int],
        group: str = "",
    ) -> Box:
        require_glyphs(face, text)
        if text != CARD_JOKE:
            _reject_overclaim(text)
        bbox = face.getbbox(text)
        baseline = y - bbox[1]
        self.draw.text((x, baseline), text, font=face, fill=fill)
        box = Box("text", text, x + bbox[0], baseline + bbox[1], x + bbox[2], baseline + bbox[3], group)
        self.boxes.append(box)
        self.lines.append(text)
        return box

    def pill(
        self,
        text: str,
        y: int,
        fill: tuple[int, int, int],
        ink: tuple[int, int, int],
        group: str,
        size: int = 32,
    ) -> None:
        face = font(SANS, size)
        width = text_width(face, text) + 56
        width = max(width, 980)
        if width > PREVIEW_WIDTH - 48:
            raise SystemExit(f"poster pill does not fit: {text}")
        left = (PREVIEW_WIDTH - width) // 2
        height = 64
        self.draw.rounded_rectangle([left, y, left + width, y + height], radius=32, fill=fill)
        self.boxes.append(Box("pill", text, left, y, left + width, y + height, group))
        box = face.getbbox(text)
        text_height = box[3] - box[1]
        text_x = left + (width - text_width(face, text)) // 2
        text_y = y + (height - text_height) // 2
        self.text(face, text, text_x, text_y, ink, group)


def _name_rows(names: list[str]) -> tuple[ImageFont.FreeTypeFont, list[list[tuple[str, int]]]]:
    left, right = 48, PREVIEW_WIDTH - 48
    per_row = (len(names) + 1) // 2
    rows = [names[:per_row], names[per_row:]]
    for size in range(84, 47, -2):
        face = font(SERIF_BOLD, size)
        placed: list[list[tuple[str, int]]] = []
        fits = True
        for row in rows:
            widths = [text_width(face, name) for name in row]
            spare = (right - left) - sum(widths)
            if spare < 20 * (len(row) - 1):
                fits = False
                break
            gap = spare / (len(row) - 1)
            cursor = left
            spots: list[tuple[str, int]] = []
            for name, width in zip(row, widths):
                spots.append((name, int(cursor)))
                cursor += width + gap
            placed.append(spots)
        if fits:
            return face, placed
    raise SystemExit("poster names do not fit")


def _draw_poster(catalog: dict[str, Any]) -> _Poster:
    """Paint the chosen poster. share_rows still rejects a source with no model."""
    share_rows(catalog)
    watch = claims_watch()
    names = poster_names(watch)
    count = int(watch["lean_files"])
    card = _Poster()
    card.text(font(SANS, 34), CARD_KICKER, 56, 24, POSTER_WHITE)
    joke = font(SERIF_BOLD, 118)
    card.text(joke, CARD_JOKE, 56, 68, POSTER_YELLOW)
    tagline = f"{count} statements. Lean-checked."
    card.text(font(SERIF_BOLD, 42), tagline, 56, 168, POSTER_WHITE)
    face, rows = _name_rows(names)
    name_y = 220
    for row_index, row in enumerate(rows):
        for name_index, (name, x) in enumerate(row):
            ink = POSTER_YELLOW if (row_index + name_index) % 2 == 0 else POSTER_WHITE
            card.text(face, name, x, name_y, ink)
        name_y += face.size + 18
    card.pill(WATCH_LABEL, name_y + 8, POSTER_AMBER, POSTER_AMBER_INK, "pending")
    card.pill(RH_LABEL, name_y + 84, POSTER_MINT, POSTER_MINT_INK, "archive", size=30)
    footer = font(SANS, 18)
    host = card_host()
    card.text(footer, "Unofficial", 56, 596, POSTER_MUTED)
    card.text(footer, host, PREVIEW_WIDTH - 56 - text_width(footer, host), 596, POSTER_MUTED)
    return card


def planned_text(catalog: dict[str, Any]) -> list[str]:
    return list(_draw_poster(catalog).lines)


def render(catalog: dict[str, Any]) -> Image.Image:
    card = _draw_poster(catalog)
    hits = overlap_failures(card.boxes)
    if hits:
        raise SystemExit(f"preview card overlaps: {hits[0]}")
    for box in card.boxes:
        if box.x0 < 16 or box.y0 < 8 or box.x1 > PREVIEW_WIDTH - 16 or box.y1 > PREVIEW_HEIGHT - 8:
            raise SystemExit(f"preview card text leaves the image: {box.label}")
    if card.lines != planned_text(catalog):
        raise SystemExit("preview card omitted a poster line")
    return card.image


def poster_self_test() -> list[str]:
    """The poster text does not collide, and a known overlap is rejected."""
    failures: list[str] = []
    if not overlap_failures(
        [Box("text", "left", 0, 0, 20, 20), Box("text", "right", 16, 8, 40, 28)]
    ):
        failures.append("overlapping poster text was accepted")
    if overlap_failures(
        [Box("text", "left", 0, 0, 20, 20), Box("text", "right", 36, 0, 56, 20)]
    ):
        failures.append("separated poster text was rejected")
    label = Box("text", "label", 12, 12, 40, 28, "tag")
    pill = Box("pill", "label", 4, 4, 80, 40, "tag")
    if overlap_failures([label, pill]):
        failures.append("a label inside its pill was rejected")
    if not overlap_failures([Box("text", "name", 0, 0, 30, 20), pill]):
        failures.append("a name on top of a pill was accepted")
    return failures


def png_bytes(image: Image.Image) -> bytes:
    """The bytes public/og.png and dist/og.png must share. optimize=True is part of the pin."""
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


SHARE_HEADING = "Share of each catalogue with Lean files"


def share_document(catalog: dict[str, Any]) -> dict[str, Any]:
    """The bars, percents, and legend the home page draws."""
    if SHARE_HEADING.upper() != PANEL_TITLE:
        raise SystemExit("share heading drifted from the card panel title")
    rows = share_rows(catalog)
    painted = []
    for row in rows:
        segments = []
        for count, role in row["segments"]:
            if count <= 0:
                continue
            style_for(role)
            segments.append({"count": count, "role": role})
        if not segments:
            if str(row["percent"]).strip() or row["segments"]:
                raise SystemExit(f"{row['name']} has a percent without a bar")
        elif not str(row["percent"]).endswith("%"):
            raise SystemExit(f"{row['name']} share percent is missing")
        painted.append(
            {
                "name": row["name"],
                "unit": row["unit"],
                "percent": row["percent"],
                "caption": row["caption"],
                "shortCaption": row["short_caption"],
                "segments": segments,
            }
        )
    return {
        "headline": HEADLINE,
        "shareHeading": SHARE_HEADING,
        "sentence": share_sentence(rows),
        "legend": [{"role": style.role, "label": style.label} for style in legend_for(rows)],
        "rows": painted,
    }


def write_share_document(catalog: dict[str, Any]) -> None:
    dest = ROOT / "src" / "generated" / "share.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(share_document(catalog), indent=2) + "\n", encoding="utf-8")


def main() -> int:
    payload = json.loads(FAMILIES_JSON.read_text(encoding="utf-8"))
    sources = payload["sources"]["sources"]
    if not sources:
        raise SystemExit("preview card has no sources")
    image = render(payload)
    dest = ROOT / "public" / PREVIEW_IMAGE_NAME
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(png_bytes(image))
    write_share_document(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
