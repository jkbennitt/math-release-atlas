# Changelog

## Unreleased

- OpenAI Math is re-pinned to `0364b3e06d1c3b91010358658966a9ae79491f15`. The pinned README and CONTENTS.md say 764 manuscripts in 382 families. Family 387 is the manuscripts' claim about the Birch and Swinnerton-Dyer conjecture for abelian varieties over number fields.
- Fixed caution now covers family 387. The caution says the manuscripts claim the named results. A Lean record is not peer review and is not mathematical acceptance.
- Formal Papers is re-pinned to hub `670b86ea99533d6d4b76c10eda151b2b3bb4d0ea` (2026-12-28, "ci: scope Lean CI to reverse cone and fail fast on cache miss"). Paper directories stay 24834. Period repositories stay 43. The pin guard and the empty skip list are unchanged.
- Independent now has a second Lean-checked claim, independently rebuilt: the Alpöge–Anonymous–Claude statements archive. The readable edition is pinned at `AndrewVSutherland/alpoge-anon-claude` `d4095ece07abc1a29b3b774a14932f72dc158b13` (2026-12-20) and the shorter rewrite at `lsernau/abc-lean` `6b1a33c1a32933e35fb9584b09ac00f74f4eea16` (2026-12-18). Sutherland's readable-edition page records 41 statements, 448 checks, five kernels, lake comparator, and whole-closure replays. Sutherland's abc-lean page records 287 theorems. The bridges page records that 36 of the 41 published statements are implied by those theorems, and that 5 published statements are only partly covered. Written arguments have not been released. Full human read-through, peer review, and mathematical acceptance have not occurred. The abc-lean README says agreement with the textbook definitions is not established in Lean. The 20 Nov 2026 Riemann Hypothesis archive stays a separate entry, including its not-yet-read-through caveat. Claims watch still names the 7 Dec archive at sha256 `8320c39d8c43ba74d4ba5d3b2e3bb87a6340764d1c2e5d923d3f99f848636796` and is not counted as a separate result. Guard re-reads four READMEs. The pin guard and the empty skip list are unchanged.
- FlashProve is re-pinned to `c0b901329435f3060a9b98720529ef1d5575ae69` (2026-12-18, "Update to FlashProve"). VERSION says 0.20.0. The repository removed `lean/THEOREM.md`. The parser now reads `lean-spec/CLAIMS.md` and `lean/Library/VerifiableInference/Statements.lean`. At this commit the tree has 7736 Lean files: 7586 first-party, and 150 vendored under ThirdParty folders or `third_party/` (126 ArkLib, 3 MathlibBackport, 21 other). `lean/CREDITS-FILES.tsv` lists 330 files. The toolchain pin is `leanprover/lean4:v4.33.1`. The row stays formalized cryptographic-protocol soundness, not a research-mathematics result. The repository says version 0.20.0 is released as research and isn't maintained, and names Llama 4 Maverick on eight H100s. The badge still says Protocol soundness.
- OpenAI Math is re-pinned to `25d68c071b4859f800ddbe07a3d51f37830104d2`. The pinned README and CONTENTS.md say 756 manuscripts in 381 families. Family 386 is the manuscripts' claim about the Birch and Swinnerton-Dyer rank conjecture and Tate–Shafarevich groups.
- Fixed cautions now cover families 382, 383, 384, 385, and 386. Each caution says the manuscripts claim the named results. A Lean record is not peer review and is not mathematical acceptance.
- Formal Papers is re-pinned to hub `7b664f60433b2251dcf2a08c1247a30110d89a99`. The hub now lists `formal-papers-2027`, which has no paper directories yet. Paper directories are 24831. Period repositories are 43. The pin guard and the empty skip list are unchanged.

## 0.6.4

- Claims watch sits on the Independent page and is linked from the home page. It records the 7 Dec 2026 statements archive at sha256 `8320c39d8c43ba74d4ba5d3b2e3bb87a6340764d1c2e5d923d3f99f848636796`: 41 Lean files, and each theorem ends in sorry. The status is pending. It is not counted as a result and it is not a share-bar segment. The 20 Nov 2026 Riemann Hypothesis archive stays a separate entry.
- The link-preview image is the poster. It asks "Math is SOLVED?" and then shows 41 statements and 41 sorrys, plus the headline names. The two labels are the pending label and "Riemann Hypothesis · Lean-checked, independently rebuilt · not yet read through". The home page keeps its share bars and the headline "AI math claims: on paper, or in Lean?". The image alt describes the poster and does not say SOLVED.
- Cookieless visit counts via Cloudflare Web Analytics. The beacon is on every page, and the footer says it sets no cookie.
- Package version 0.6.4.

## 0.6.3

- Formal Papers is re-pinned to hub `2ec1cade71acac44eb9225b9cf351815f18eb60f` (2026-12-08, "Clarify paper-wide and per-declaration axiom evidence (#10)"). Paper directories stay 25022, and none were added or removed. PaperLib Lean files go from 40928 to 40949. `formal-papers-2021` moves to `16770482645c3814650c1301413608f9ae120c46` and its Lean files go from 24077 to 24083, inside existing papers. `formal-papers-2023` moves to `9cd268e857679b5cb9950438f2a23d9132dee7a9` with the same paper count and the same Lean file count. Period Lean files go from 214278 to 214284. Lean files in the pinned trees go from 255212 to 255239. The OpenAI, AlphaProof, AlphaEvolve, Anthropic, and Independent pins are unchanged. The pin guard and the empty skip list are unchanged.
- The Independent source page shows `· not yet read through` beside the status-line badge.
- Every source-page summary lead is checked for a sentence joined to the next capital or digit. The Independent source page fails when its badge appears without that caveat.
- The share-card alt text starts with "Share with Lean files" and does not open with "AI math claims:". The painted headline is unchanged.
- Package version 0.6.3.

## 0.6.2

- Build runs for pull requests that change `.cursor/**`, so a skill-only pull request still reports the required `build` check.
- The Formal Papers summary lead keeps a space after "PaperLib.lean file." and after "scripts/."
- The Independent home-table badge and the Sources link "Independent Lean-checked claim" show "· not yet read through" beside them. The built site fails if either appears without that caveat, and if either source lead joins a sentence to the next capital or digit.

## 0.6.1

- Independent is a new source. The row is one Lean-checked claim, independently rebuilt. The community repository is pinned at `b3c3d1a99bfeed2c18c66dc77df73c8466af8b97` (2026-12-08) and the shorter rewrite at `72fead102f663d5c7a407964a13dc0cf9d977207` (2026-11-25). Guard re-reads both READMEs at those commits and requires the markers in `scripts/independent.py`. The daily sync keeps this pin and does not advance it when either default branch moves. Andrew Sutherland at MIT records 175,187 modules and 17,374,215 lines. The headline type named there is Mathlib's Riemann Hypothesis. The shorter-rewrite README says no mathematician has read it through. The Clay Mathematics Institute posted an update on 4 Dec 2026. Schiller, arXiv 2611.37492, says the note is not a certification. This atlas did not run Lean. The OpenAI, AlphaProof, AlphaEvolve, Formal Papers, and Anthropic pins are unchanged.
- The Formal Papers filter count and the home total read `counts.table_rows`. The independent row reads its own `counts.table_rows`. The Formalization filter adds the Formal Papers row count to the Anthropic formalization count.
- A citation-map click while the 3D chunk is still importing stays selected when that import finishes. The graph accessibility check holds that chunk, clicks Citation map, and requires the citation map to remain. A rejected 3D mount replaces its canvas when the selection is already stale, and does not create a WebGL context after that selection has moved on.
- The Independent share row has no percent bar. Its caption is “1 claim · no mathematician read-through · atlas did not run Lean”. The home statement includes the Schiller sentence. The affiliation line names the laboratories and does not name Independent.

## 0.6.0

- OpenAI Math is re-pinned to `231fff3d84657fd4e36282e32c099d048bbe6b68` (2026-12-04, "Merge pull request #7 from openai/codex/update-12-04"). The pinned README and CONTENTS.md say 736 manuscripts in 376 families. Family 381 is the manuscripts' claim about exotic four-spheres and the smooth four-dimensional Poincaré conjecture. The fixed caution says that claim is the manuscripts' claim. The overview line count is the line count of overview.tex at this commit.
- Anthropic formal-math is re-pinned to `6bb031d7ecd6f25331359cd20e5d4333f389da9b` (2026-12-02, "Merge pull request #72 from anthropics/isp-hilbert-spaces"). The owner approved three new releases: vp-vnp, lattices, and isp-hilbert-spaces. Each is a new result, described from the folder README. lattices has no formalization.yaml, and `.github/pins/lattices.env` sets `MANUAL_ONLY=1` (pull requests and pushes do not run that folder). The empty skip list stays a tripwire: a top-level directory outside the named projects still fails the guard. The Fermat and FlashProve pins are unchanged. zeta23, 3sum-apsp, and eth lenses now cite files at the new formal-math commit. The Fermat count line says "Paper-to-Lean files" for the files under `P2M/`, and the guard rejects both "P2M files" and "Lean files (P2M)".
- Google DeepMind Formal Papers is a new source next to AlphaEvolve, pinned at the hub commit recorded in `data/upstream.json`, with each period repository commit recorded beside it. The owner approved the pin on 2026-12-08. The rows are formalizations of already-published papers built on PaperLib. Some results depend on tagged megatheorem axioms, which are assumptions. The repository says this is not an officially supported Google product. The license is Apache-2.0. Counts come from the pinned trees. The daily sync tracks the hub commit and each period commit.
- Citation map can be selected again after 3D view or Flat map. The 3D view and Flat map controls are unchanged.

## 0.5.1

- AlphaEvolve is re-pinned to `c42694909d50f92cb01c2d50916f022b1c7e74d1` (2026-11-11, "Edited README."). That commit changes only README.md. It replaces the paper TODO with a link to *AlphaEvolve: A coding agent for scientific and algorithmic discovery* (https://arxiv.org/abs/2506.13131) and replaces the citation TODO with the BibTeX entry `novikov2025alphaevolve` (arXiv 2506.13131). The daily sync guard now requires that link, that citation, and the existing product and license sentences, and it still fails when the README shape changes. The catalogue stays 18 constructions, 15 maths problems, 19 notebooks, and 0 Lean files. The OpenAI, AlphaProof, formal-math, Fermat, and FlashProve pins are unchanged.
- The share-card alt for a release list includes the protocol-soundness count.
- The Fermat count line says "Lean files (P2M)" for the files under `P2M/`.
- The Chrome for Testing zip check also refuses symlink members and paths that contain a backslash.
- The citation map stays visible at load, including where the browser draws HTML inside a canvas. The 3D view and its pause control still open from that map. Flat map draws the family links in the canvas.

## 0.5.0

- Anthropic FlashProve is the fifth Anthropic release, pinned at `9e2bdd8ff5bf9c62f18263d7dac189b0400b260c` (2026-10-30). Jason approved the pin on 2026-11-09. The commit subject is "Initial public release (FlashProve 0.16.0-rc.26)". VERSION says 0.16.0. The license is Apache-2.0. The repository says that version is not maintained. The row is formalized cryptographic-protocol soundness in Lean 4 for a research prototype of a zero-knowledge argument of AI inference (Llama 4 Maverick on one H100). It is not a research-mathematics result. At this commit the tree has 29566 Lean files: 29425 first-party, and 141 under `lean/ThirdParty/` (126 ArkLib, 13 MathlibBackport, 2 other). `lean/CREDITS-FILES.tsv` lists 401 Lean files, a wider set than `lean/ThirdParty/`. The badge says Protocol soundness. The existing OpenAI, AlphaProof, formal-math, and Fermat pins are unchanged.
- Google DeepMind AlphaEvolve is a new source next to AlphaProof Nexus, pinned at `aafb1e2684f1404c676ad213e4c55ebfceab4908` (2026-11-04). Jason approved the pin on 2026-11-09. The tree has no Lean files. The atlas lists 18 constructions checked by notebook: 15 maths problems (circle packing, Erdös minimum overlap, three autocorrelation inequalities, two Heilbronn problems, hexagon packing, kissing numbers, max to min ratio, sums and differences, uncertainty principles, extremal girth 5, Shannon capacity of cycle graphs, and cap sets), one claimed bound on the matrix multiplication exponent, and two matrix-multiplication tensor decompositions, across 19 notebooks. The README paper link is still TODO. The repository says this is not an official Google product. Code is Apache-2.0. Other materials are CC-BY 4.0. The badge says Checked by notebook. The share card uses a separate notebook segment. The caption says "checked by notebook".
- The daily sync tracks the FlashProve commit and the AlphaEvolve commit.
- `scripts/install_chrome157.sh` checks zip member paths before extracting.

## 0.4.9

- Where the browser can draw HTML inside a canvas, the citation map labels are those HTML links. They stay in the page HTML, and each label still opens its family page. The earlier map is removed from the tab order there.
- A 3D view draws the same edges with those labels in the scene. A pause control stops the turn, and the view starts paused when the browser asks for reduced motion. The page can still scroll past that view. The list underneath is the same list as before.
- Browsers that cannot draw HTML inside a canvas keep the previous map. The 3D control stays hidden there.
- Three.js is bundled with the site. The graph page does not load a script, stylesheet, or font from another origin. The build checks that each map label is present in the HTML and that those asset URLs stay on this site.

## 0.4.8

- Anthropic's eth release is in the catalogue: a Lean formalization in the upstream repo of a deterministic 2^{o(n)}-time algorithm for 3-SAT, from eth/README.md and eth/MainResults.lean at formal-math 16a5ce41304f. The upstream README says this refutes the Exponential Time Hypothesis. MainResults.lean states that claim for Mathlib multi-stack Turing machines and says a random-access simulation and formula rewriting are not part of the Lean statements. The release is tagged computation-hardness from that file. At this commit the formal-math skip list is empty. Each Anthropic row's Source link goes to its Lean file at the pinned commit.

## 0.4.7

- OpenAI's comparator-challenge families are a Lean challenge statement. That segment's legend entry is "Lean challenge only". A release whose notes say some claims are not formalized stays "partly in Lean", including on a narrow screen. The two use different swatches, and the legend lists only the segments that appear. OpenAI's caption stays "135 result in Lean · 107 challenge only · 130 paper only".
- Share colors step in lightness, and the partly-in-Lean segment is hatched, so every segment stays distinct in grayscale. Each fill is at least 3:1 on #f3efe6. Neighboring fills stay at least 1.5:1 apart. The card and the home bars use the same swatches.
- On a narrow screen the share bars are 10px tall and the outline is removed, so the outline no longer covers the fill.
- Each home bar's screen-reader label is checked against the catalogue, the same way the percent and the caption are.
- The citation map stays visible on a narrow screen. It sits in a sideways-scrolling frame at least 900px wide, with the hint "Scroll or pinch to zoom." Cite lines, topic lines, and labels stay at least 3:1 on the light paper.

## 0.4.6

- The home page leads with the share bars and a one-line table. Dates stay on one line. At a narrow width the bars and captions shrink, using a shorter caption taken from the same counts.
- Anthropic gap badges read "Not in the comparator", "Not formalized", and "Noted". AlphaProof gap rows state the paper counts in plain English. The checks read those sentences and the data fields.
- Family pages and the source pages lead with a badge, a plain-English status, and one summary. Manuscripts, Lean files, the comparator, and pinned commits sit in grouped receipts. The source index links an OpenAI Math page.
- A release whose notes say some claims are not formalized is drawn in the middle color. Its caption says "partly in Lean", including on a narrow screen, and the legend uses the same words. A family catalogue still captions that color "challenge only". The alt says "135 main result".
- The card, the alt, and the home share section go through the overclaim scan and a whole-word ban on verified, verify, proved, proven, proof, confirmed, certified, and solved.
- The share bars use darker teal and tan, each at least 3:1 on the page, with a 1px ink outline. The built bars, percents, and captions are checked against the catalogue.
- Local builds need Node.js 22.12 or newer and `pip install -r requirements.txt`.

## 0.4.5

- The share card shows the portion of each catalogue that has Lean files: one percent bar per registered source, a headline, and a sentence built from the catalogue counts. The percent is printed beside the bar. Family catalogues split Lean status into a main result, a comparator challenge, and paper only. A file catalogue keeps the paper gap in the denominator. A release list counts releases that include Lean files and labels a formalization as a formalization, including Fermat's Last Theorem.
- The image alt says that percent is the share with Lean files.
- The generated image alt describes that card. It names every registered source, states that Fermat's Last Theorem is a formalization, and states that the atlas is unofficial and not affiliated with the registered organizations. It stays within 420 characters. Gap statuses such as per-row provenance stay on the source pages.
- The build fails when an image alt is over 420 characters, a description is over 200, a Twitter title is over 70, or an image URL is not absolute https.

## 0.4.4

- Lens tags cover AlphaProof Nexus and Anthropic records as well as OpenAI Math families. Four math-subject lenses — number theory, combinatorics, algebraic geometry, and analysis — are applied only where the pinned upstream text supports them. Each tag has a why and a source URL.
- The citation graph states that its edges come from OpenAI Math manuscripts only. AlphaProof Nexus and Anthropic records have no citation data in this atlas. No cross-source edge was added.
- Home, family, and lens rows link to the upstream file or paper at the pinned commit. A short Notes link still reaches the atlas source page. Each OpenAI family links to its overview.tex entry, and every manuscript PDF is listed beside that entry. Anthropic paper links name arXiv v1.
- Fermat's Last Theorem stays labelled a formalization.
