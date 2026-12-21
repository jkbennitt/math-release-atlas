import claimsWatch from "../../data/claims-watch.json";
import { atlas } from "./atlas";
import type { Family } from "./atlas";
import type { LeanStatus } from "./lean";

export const SITE_NAME = "Math Release Atlas";
export const PREVIEW_IMAGE = "og.png";
export const PREVIEW_WIDTH = 1200;
export const PREVIEW_HEIGHT = 630;

// Keep this sentence identical to card_alt() in scripts/og_card.py.
// The dist check fails when the built alt text differs.
const SOCIAL_IMAGE_ALT_MAX = 420;
const FORMALIZATION_NOTE = "Fermat's Last Theorem: Formalization, not a new result";
// The painted card keeps the question. The alt is a plain description of the
// bars. Keep this identical to card_alt() in scripts/og_card.py.
const INDEPENDENT_ALT = "· no mathematician read-through";
const SHARE_LABEL = "Share with Lean files";
const LEAN_MAIN = "main-result-formalized";
const LEAN_CHALLENGE = "comparator-challenge-only";
const LEAN_NONE = "none";
const KIND_NEW = "new-result";
const KIND_FORMALIZATION = "formalization";
const KIND_PROTOCOL = "protocol-soundness";
// Whole words only, matching claim_word_hits in scripts/atlaslib.py.
// The repository name FlashProve is removed before the scan.
const CLAIM_WORD =
  /\b(?:verified|verify|proved|proven|proof|confirmed|certified|solved)\b/i;
const FLASHPROVE_NAME = /\bFlashProve\b/g;

interface ShareGap {
  id?: string;
  absent?: number;
}

interface ShareRelease {
  kind?: string;
  title?: string;
  counts?: { lean_files?: number };
}

interface ShareBlock {
  source?: { id?: string };
  catalogue_shape?: string;
  badge?: string;
  counts?: {
    papers?: number;
    papers_with_lean?: number;
    lean_files?: number;
    releases?: number;
    new_results?: number;
    formalizations?: number;
    protocol_soundness?: number;
    records?: number;
    notebooks?: number;
    claims?: number;
    lean_checked?: number;
    table_rows?: number;
  };
  gaps?: ShareGap[];
  releases?: ShareRelease[];
}

interface ShareRow {
  name: string;
  org: string;
  percent: string;
  alt: string;
}

type ReleaseKind = "new-result" | "formalization" | "protocol-soundness";

function joinSeries(items: string[], conjunction: string): string {
  if (items.length === 1) {
    return items[0];
  }
  if (items.length === 2) {
    return `${items[0]} ${conjunction} ${items[1]}`;
  }
  return `${items.slice(0, -1).join(", ")}, ${conjunction} ${items[items.length - 1]}`;
}

const AFFILIATION_SKIP = new Set(["Independent"]);

function affiliation(orgs: string[]): string {
  const unique: string[] = [];
  for (const org of orgs) {
    if (AFFILIATION_SKIP.has(org) || unique.includes(org)) continue;
    unique.push(org);
  }
  if (unique.length === 0) {
    throw new Error("preview affiliation has no organizations");
  }
  return `Unofficial, not affiliated with ${joinSeries(unique, "or")}.`;
}

function percent(part: number, total: number): number {
  if (total <= 0) {
    throw new Error("share bar has an empty catalogue");
  }
  const quotient = Math.floor((part * 100) / total);
  const remainder = part * 100 - quotient * total;
  if (remainder * 2 < total) {
    return quotient;
  }
  if (remainder * 2 > total) {
    return quotient + 1;
  }
  return quotient % 2 === 0 ? quotient : quotient + 1;
}

function plural(count: number, singular: string, pluralForm?: string): string {
  const word = count === 1 ? singular : (pluralForm ?? `${singular}s`);
  return `${count} ${word}`;
}

function rejectClaimWords(text: string, label: string): void {
  const hit = text.replace(FLASHPROVE_NAME, " ").match(CLAIM_WORD);
  if (hit) {
    throw new Error(`${label} uses a claim word: ${hit[0]}`);
  }
}

function integer(value: unknown): number | null {
  return typeof value === "number" && Number.isInteger(value) ? value : null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function catalogueBlocks(): ShareBlock[] {
  const blocks: ShareBlock[] = [];
  for (const value of Object.values(atlas)) {
    if (!isRecord(value) || !isRecord(value.source) || typeof value.source.id !== "string") {
      continue;
    }
    blocks.push(value as ShareBlock);
  }
  return blocks;
}

function blockFor(sourceId: string, name: string): ShareBlock | null {
  const matches = catalogueBlocks().filter((block) => block.source?.id === sourceId);
  if (matches.length > 1) {
    throw new Error(`${name} matches more than one catalogue`);
  }
  return matches[0] ?? null;
}

function familiesFor(sourceId: string): Family[] {
  return atlas.families.filter((family) => family.source === sourceId);
}

function leanBucket(status: LeanStatus): "main" | "challenge" | "paper" {
  switch (status) {
    case LEAN_MAIN:
      return "main";
    case LEAN_CHALLENGE:
      return "challenge";
    case LEAN_NONE:
      return "paper";
    default: {
      const exhaustive: never = status;
      throw new Error(`${String(exhaustive)} is a Lean status the share card cannot draw`);
    }
  }
}

function familyRow(name: string, org: string, families: Family[]): ShareRow {
  let main = 0;
  let challenge = 0;
  let paper = 0;
  for (const family of families) {
    const bucket = leanBucket(family.lean.status);
    switch (bucket) {
      case "main":
        main += 1;
        break;
      case "challenge":
        challenge += 1;
        break;
      case "paper":
        paper += 1;
        break;
      default: {
        const exhaustive: never = bucket;
        throw new Error(`${name} has a Lean status the share card cannot draw: ${String(exhaustive)}`);
      }
    }
  }
  const total = main + challenge + paper;
  if (total <= 0) {
    throw new Error(`${name} has no result families`);
  }
  return {
    name,
    org,
    percent: `${percent(main + challenge, total)}%`,
    alt: `${total}: ${main} Lean, ${challenge} challenge, ${paper} paper`,
  };
}

function gapSeries(gapId: string): string {
  const head = gapId.split("-")[0] ?? "";
  if (head.toLowerCase() === "oeis") {
    return head.toUpperCase();
  }
  throw new Error(`preview card cannot name the paper gap ${gapId}`);
}

function fileRow(name: string, org: string, block: ShareBlock): ShareRow {
  const files = integer(block.counts?.lean_files);
  if (files === null) {
    throw new Error(`${name} has no Lean-file count`);
  }
  const matched = (block.gaps ?? []).filter(
    (gap) =>
      typeof gap.id === "string" && gap.id.toLowerCase().startsWith("oeis") && integer(gap.absent) !== null,
  );
  if (matched.length !== 1) {
    throw new Error(`${name} needs one paper gap with an absent count`);
  }
  const absent = integer(matched[0]?.absent);
  const gapId = matched[0]?.id;
  if (absent === null || gapId === undefined) {
    throw new Error(`${name} needs one paper gap with an absent count`);
  }
  const total = files + absent;
  if (total <= 0) {
    throw new Error(`${name} has no files to share`);
  }
  if (gapSeries(gapId) === "") {
    throw new Error(`${name} needs one paper gap with an absent count`);
  }
  const fileNoun = files === 1 ? "file" : "files";
  return {
    name,
    org,
    percent: `${percent(files, total)}%`,
    alt: `(${files} ${fileNoun}, ${absent} paper only)`,
  };
}

function isReleaseKind(kind: string): kind is ReleaseKind {
  return kind === KIND_NEW || kind === KIND_FORMALIZATION || kind === KIND_PROTOCOL;
}

function releaseBucket(kind: ReleaseKind): "new" | "formalization" | "protocol" {
  switch (kind) {
    case KIND_NEW:
      return "new";
    case KIND_FORMALIZATION:
      return "formalization";
    case KIND_PROTOCOL:
      return "protocol";
    default: {
      const exhaustive: never = kind;
      throw new Error(`${String(exhaustive)} is a release kind the share card cannot draw`);
    }
  }
}

function releaseRow(name: string, org: string, block: ShareBlock): ShareRow {
  const releases = block.releases ?? [];
  if (releases.length === 0) {
    throw new Error(`${name} has no releases`);
  }
  const recorded = integer(block.counts?.releases);
  if (recorded !== null && recorded !== releases.length) {
    throw new Error(`${name} release count disagrees with its release list`);
  }
  let newResults = 0;
  let formalizations = 0;
  let protocols = 0;
  let withLean = 0;
  for (const release of releases) {
    const kind = release.kind ?? "";
    if (!isReleaseKind(kind)) {
      throw new Error(`${name} has a release kind the share card cannot draw`);
    }
    const bucket = releaseBucket(kind);
    switch (bucket) {
      case "new":
        newResults += 1;
        break;
      case "formalization":
        formalizations += 1;
        break;
      case "protocol":
        protocols += 1;
        break;
      default: {
        const exhaustive: never = bucket;
        throw new Error(`${name} has a release kind the share card cannot draw: ${String(exhaustive)}`);
      }
    }
    const leanFiles = integer(release.counts?.lean_files);
    if (leanFiles === null) {
      throw new Error(`${name} has a release without a Lean-file count`);
    }
    if (leanFiles > 0) {
      withLean += 1;
    }
  }
  const recordedNew = integer(block.counts?.new_results);
  const recordedFormal = integer(block.counts?.formalizations);
  if (recordedNew !== null && recordedNew !== newResults) {
    throw new Error(`${name} new-result count disagrees with its releases`);
  }
  if (recordedFormal !== null && recordedFormal !== formalizations) {
    throw new Error(`${name} formalization count disagrees with its releases`);
  }
  const recordedProtocol = integer(block.counts?.protocol_soundness);
  if (recordedProtocol !== null && recordedProtocol !== protocols) {
    throw new Error(`${name} protocol-soundness count disagrees with its releases`);
  }
  const total = releases.length;
  return {
    name,
    org,
    percent: `${percent(withLean, total)}%`,
    alt: `${withLean} of ${total}: ${plural(newResults, "new", "new")}, ${plural(formalizations, "formalization")}${protocols > 0 ? `, ${plural(protocols, "protocol")}` : ""}`,
  };
}

function claimRow(name: string, org: string, block: ShareBlock): ShareRow {
  const claims = integer(block.counts?.claims);
  if (claims !== 2) {
    throw new Error(`${name} does not have two Lean-checked claims`);
  }
  if (integer(block.counts?.lean_checked) !== claims || integer(block.counts?.table_rows) !== claims) {
    throw new Error(`${name} claim count does not match its home row`);
  }
  if (block.badge !== "Lean-checked claim, independently rebuilt") {
    throw new Error(`${name} badge drifted`);
  }
  return {
    name,
    org,
    percent: "",
    alt: INDEPENDENT_ALT,
  };
}

function libraryRow(name: string, org: string, block: ShareBlock): ShareRow {
  const papers = integer(block.counts?.papers);
  const withLean = integer(block.counts?.papers_with_lean);
  if (papers === null || papers <= 0 || withLean === null || withLean < 0 || withLean > papers) {
    throw new Error(`${name} has no formalization count`);
  }
  return {
    name,
    org,
    percent: `${percent(withLean, papers)}%`,
    alt: `(${papers})`,
  };
}

function notebookRow(name: string, org: string, block: ShareBlock): ShareRow {
  const records = integer(block.counts?.records);
  if (records === null || records <= 0) {
    throw new Error(`${name} has no notebook constructions`);
  }
  if (integer(block.counts?.lean_files) !== 0) {
    throw new Error(`${name} reports Lean files in a notebook catalogue`);
  }
  return {
    name,
    org,
    percent: `${percent(0, records)}%`,
    alt: `${records} constructions`,
  };
}

function rowFor(sourceId: string, name: string, org: string): ShareRow {
  const families = familiesFor(sourceId);
  const block = blockFor(sourceId, name);
  if (families.length > 0 && block !== null) {
    throw new Error(`${name} matches more than one share-card catalogue`);
  }
  if (families.length > 0) {
    return familyRow(name, org, families);
  }
  if (block === null) {
    throw new Error(`${name} has no catalogue the share card can draw`);
  }
  if (block.catalogue_shape === "formalization-library") {
    return libraryRow(name, org, block);
  }
  if (block.catalogue_shape === "independent-claim") {
    return claimRow(name, org, block);
  }
  if (Array.isArray(block.releases)) {
    return releaseRow(name, org, block);
  }
  const leanFiles = integer(block.counts?.lean_files);
  const records = integer(block.counts?.records);
  if (leanFiles === 0 && records !== null && records > 0) {
    return notebookRow(name, org, block);
  }
  return fileRow(name, org, block);
}

function shareRows(): ShareRow[] {
  const rows: ShareRow[] = [];
  for (const source of atlas.sources.sources) {
    rows.push(rowFor(source.id, source.name, source.org));
  }
  if (rows.length === 0) {
    throw new Error("preview card has no sources");
  }
  return rows;
}

function formalizationNote(): string {
  for (const source of atlas.sources.sources) {
    const blob = `${source.preview.fragment}\n${source.preview.detail}`;
    if (blob.includes(FORMALIZATION_NOTE)) {
      return FORMALIZATION_NOTE;
    }
  }
  return "";
}

function altClause(row: ShareRow): string {
  const alt = row.alt.trim();
  return alt ? `${row.name} ${alt}` : row.name;
}

export function previewAltFromCatalogue(): string {
  const watch = claimsWatch;
  if (watch.sorry_files !== watch.lean_files || watch.theorem_ending !== "sorry") {
    throw new Error("claims watch counts disagree");
  }
  const names = watch.headline.map((item) => item.name.replace(/\u2013/g, "-")).join(", ");
  const alt =
    `${watch.lean_files} Lean statements from the 7 Dec archive. ` +
    `Lean-checked independently rebuilt; written arguments not released: ${names}. ` +
    "Riemann Hypothesis, Lean-checked and independently rebuilt, not yet read through. " +
    "Unofficial.";
  rejectClaimWords(alt, "preview alt");
  if (alt.length > SOCIAL_IMAGE_ALT_MAX) {
    throw new Error(`preview alt is ${alt.length} characters, over ${SOCIAL_IMAGE_ALT_MAX}`);
  }
  return alt;
}

export function absoluteUrl(site: URL, path: string): string {
  return new URL(path, site).href;
}
