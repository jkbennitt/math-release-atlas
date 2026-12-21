# Home and source overview

The home page is the table of every catalogue row. Source counts are the filter options and the catalogue list under the table.

## Sub-features

- Share bars in `section.share` (`#share-heading`). OpenAI Math, AlphaProof Nexus, AlphaEvolve, Formal Papers, and Anthropic each have one `.share-bar` and one `.share-pct`. The Independent row has neither. Its full caption and its short caption are both `2 claims · no mathematician read-through · atlas did not run Lean`.
- Filters: `#family-search`, `#area-filter`, `#lens-filter`, `#source-filter`, `#lean-filter`, and `#filter-reset`.
- Row count in `#shown-count`. The unfiltered text is `Showing 481 of 481`.
- Table `table[data-family-table]`. OpenAI rows are `tr[data-source="openai-math"]` with ids `f-001` and so on. AlphaProof rows are `tr[data-source="alphaproof-nexus"]`. AlphaEvolve rows are `tr[data-source="alphaevolve"]` with ids `ae-<anchor>`. The Formal Papers row is `tr#fp-formal-papers`. The Independent rows are `tr#ind-independent`, titled `Riemann Hypothesis, Lean archive`, and `tr#ind-aac`, titled `Alpöge–Anonymous–Claude, Lean archive`. Each Lean cell shows the badge `Lean-checked claim, independently rebuilt` and, beside it, `· not yet read through`. Anthropic rows are `tr[data-source="anthropic"]`.
- Catalogue sentences in `ul.catalogue`: `381 families and 756 manuscripts`, `71 Lean files`, `18 notebook constructions`, `24831 formalizations`, `Lean-checked claim, independently rebuilt`, `Schiller, arXiv 2611.37492, says the note is not a certification.`, `8 releases`.
- Footer affiliation line: `Unofficial. Not affiliated with OpenAI, Google DeepMind, or Anthropic.` It does not name Independent.
- Source index at `/math-release-atlas/source/`, then the OpenAI page at `/math-release-atlas/source/openai-math/`, the AlphaEvolve page at `/math-release-atlas/source/alphaevolve/`, the Anthropic page at `/math-release-atlas/source/anthropic/`, the Formal Papers page at `/math-release-atlas/source/formal-papers/`, and the Independent page at `/math-release-atlas/source/independent/`.

## How to get to it (user POV)

Open the site root. The header brand "Math Release Atlas" links to `/math-release-atlas/`. The primary nav link "Table" is the same page. "Sources" goes to the source index. That page links "OpenAI Math catalogue", "AlphaProof Nexus counts and scope notes", "AlphaEvolve notebook constructions", "Formal Papers formalizations", "Independent Lean-checked claim", and "Anthropic releases". Beside "Independent Lean-checked claim" the page shows `· not yet read through`. The link name stays "Independent Lean-checked claim".

## Driving it with Playwright

`node .cursor/skills/verify-atlas/scripts/drive-home.mjs` does this against the preview port:

1. Open `http://127.0.0.1:4321/math-release-atlas/` and wait until `#family-search` is visible. The title is `Math Release Atlas`.
2. Read `#source-filter option[value="openai-math"]`, `option[value="alphaproof-nexus"]`, `option[value="alphaevolve"]`, `option[value="formal-papers"]`, `option[value="independent"]`, and `option[value="anthropic"]`. The labels are `OpenAI Math (381)`, `AlphaProof Nexus (71)`, `AlphaEvolve (18)`, `Formal Papers (1)`, `Independent (2)`, and `Anthropic (8)`.
3. Read `ul.catalogue` for `381 families and 756 manuscripts`, `71 Lean files`, `18 notebook constructions`, `24831 formalizations`, `Lean-checked claim, independently rebuilt`, `Schiller, arXiv 2611.37492, says the note is not a certification.`, and `8 releases`.
4. Read `ol.share-rows`. Five rows have a `.share-bar` and a `.share-pct`. The Independent row has neither. Its caption is `2 claims · no mathematician read-through · atlas did not run Lean`.
5. Read the first footer paragraph. It is `Unofficial. Not affiliated with OpenAI, Google DeepMind, or Anthropic.`
6. Select `openai-math`. `#shown-count` becomes `Showing 381 of 481`, 381 OpenAI rows stay visible, and every other `tbody tr[data-source]` is hidden.
7. Select `alphaproof-nexus`. `#shown-count` becomes `Showing 71 of 481`.
8. Select `alphaevolve`. `#shown-count` becomes `Showing 18 of 481`.
9. Select `formal-papers`. `#shown-count` becomes `Showing 1 of 481`.
10. Select `independent`. `#shown-count` becomes `Showing 2 of 481`. The visible titles are `Riemann Hypothesis, Lean archive` and `Alpöge–Anonymous–Claude, Lean archive`. The badge text is `Lean-checked claim, independently rebuilt`. Each Lean cell also shows `· not yet read through` beside that badge.
11. Select `anthropic`. `#shown-count` becomes `Showing 8 of 481`.
12. Click `#filter-reset`. `#shown-count` returns to `Showing 481 of 481`.
13. Click the nav link named `Sources`, then the link named `OpenAI Math catalogue`. The URL ends in `/source/openai-math/`, `h1` is `Manuscript catalogue`, and `p.summary-lead` contains `381 result families and 756 manuscripts`.
14. Go back to Sources and open `AlphaEvolve notebook constructions`. `h1` is `AlphaEvolve`. `#alphaevolve-counts` contains `18 constructions.`, `15 maths problems.`, `19 notebooks.`, and `0 Lean files.` The badge text is `Checked by notebook`.
15. Go back to Sources and open `Anthropic releases`. `h1` is `Anthropic`. The page names FlashProve and its commit, and `#anthropic-counts` contains `flashprove: 7736 Lean files.`, `vp-vnp: 324 Lean files.`, `lattices: 4328 Lean files.`, `isp-hilbert-spaces: 16 Lean files.`, and `fermat-last-theorem: 29513 Paper-to-Lean files.`
16. Go back to Sources and open `Formal Papers formalizations`. `h1` is `Formal Papers`, and `p.summary-lead` contains `24831 paper directories`, `PaperLib.lean file. 5 further Lean files`, and `scripts/. Some results`.
17. Go back to Sources. The link named `Independent Lean-checked claim` has `· not yet read through` beside it. Open that link. `h1` is `Independent`. The badge text is `Lean-checked claim, independently rebuilt`. `p.summary-lead` contains `Schiller, arXiv 2611.37492, says the note is not a certification.` and `This atlas did not run Lean.`

Screenshots and HTML go to `/tmp/verify-atlas-evidence/`. `drive-result.txt` lists each filter and the shown-count it left.

## Gotchas

- The filter script is `src/scripts/table.ts`, loaded as a module. Without JavaScript the noscript note says the full table is still listed, and `#shown-count` stays on the server-rendered total. A run that only reads the first paint does not see a filter result. Wait for the module, then select.
- The unfiltered total is 481 because the table mixes 381 families, 71 Lean files, 18 notebook constructions, 1 Formal Papers row, 2 independent rows, and 8 releases. Filtering OpenAI does not show 381 of 381.
- Open the base path `/math-release-atlas/`, not `/`. Astro does not serve the table at the host root.
- The option labels, the 381 / 71 / 18 / 24831 / 2 / 8 sentences, and the Independent caveat are rendered from `data/families.json`. A catalogue change that moves those counts makes this journey fail until the expected text is updated from the data.
