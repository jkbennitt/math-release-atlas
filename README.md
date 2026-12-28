# Math Release Atlas

Unofficial index of six pinned catalogues. One is the result families in the
manuscript collection at github.com/openai/math. Another is the Lean files
in github.com/google-deepmind/alphaproof-nexus-results, read with arXiv
2605.22763. Another is the notebook constructions in
github.com/google-deepmind/alphaevolve. Another is the AI formalizations of
already-published papers in github.com/google-deepmind/formal-papers, built
on PaperLib. Some of those results depend on tagged megatheorem axioms, which
are assumptions. The repository says this is not an officially supported
Google product. Another is two Lean-checked claims, independently rebuilt.
The first is recorded from the pinned community repository and the pinned
shorter rewrite. The headline type named on the cited page is Mathlib's
Riemann Hypothesis. The shorter-rewrite README says no mathematician has
read it through. The second is the Alpöge–Anonymous–Claude statements
archive, recorded from Sutherland's readable edition and from Luke Sernau's
abc-lean rewrite. Written arguments have not been released. Full human
read-through, peer review, and mathematical acceptance have not occurred.
The abc-lean README says agreement with the textbook definitions is not
established in Lean. This atlas did not run Lean. The Anthropic repositories are
github.com/anthropics/formal-math, github.com/anthropics/fermats-last-theorem,
and github.com/anthropics/FlashProve.
Not affiliated with OpenAI, Google DeepMind, or Anthropic.

The site is a table of every family at a pinned upstream commit: subject,
manuscripts, dates, and Lean status, with links back to the upstream PDFs.
Each row links to a family page. Lens pages group the families that have a
hand-written tag. A family with no curated note still shows community status
claimed. A Lean badge means the upstream catalogue lists a formalized main
result or only a Comparator challenge. Upstream marks that review status
unchecked. A Lean check is not peer review and not a laboratory result.

## Run locally

Local builds need Node.js 22.12 or newer and the Python packages in
`requirements.txt`.

```bash
python3 -m pip install -r requirements.txt
npm install
npm run dev
```

Open the URL Astro prints. Pages are served under `/math-release-atlas/`,
the path GitHub Pages uses for this repository.

`npm run build` merges curated notes, checks counts and wording, draws the
link-preview card, and writes `dist/`.

## Link previews

The shared layout emits the page title and description as Open Graph and
Twitter Card tags, plus a canonical URL. Every URL is absolute and includes
`/math-release-atlas/`. `npm run build` and the daily sync both run
`scripts/og_card.py`, which reads the catalogue in `data/families.json`
and writes `public/og.png` at 1200×630. Astro copies that file into `dist/`.
The preview image is a poster. It asks "Math is SOLVED?" and then shows the
claims-watch counts and the headline names. The two labels are the
Lean-checked unreleased-arguments label and "Riemann Hypothesis · Lean-checked, independently rebuilt · not yet read through". The image footer
is "Unofficial" and the site host. The image alt describes that poster, does
not say SOLVED, and stays within 420 characters. The home page still draws
the share bars under the headline "AI math claims: on paper, or in Lean?".
Each source has one percent bar for the share of that catalogue that has
Lean files. The percent is printed beside the bar. A family catalogue splits Lean status into a
main result, a comparator challenge, and paper only. A file catalogue counts
Lean files against the paper gap of results that have no file. A release list
counts releases that include Lean files. A protocol-soundness release stays on that list. It is not counted as a new result or as a formalization. A catalogue of notebook constructions, with no Lean files, is its own segment. The caption and the legend say "checked by notebook". The share-row alt names that count. An empty bar stops the build. A release whose notes say some claims are not formalized is its own segment: the caption and the legend say "partly in Lean", and the swatch is hatched. A family catalogue captions its middle segment "challenge only" and the legend calls that swatch "Lean challenge only". The two never share a label. The legend lists only the segments that appear. Each segment has a different lightness, so the bars stay distinct in grayscale. A formalization keeps that label,
including Fermat's Last Theorem. A source that matches none of those shapes,
or that no longer fits the share rows, stops the build. Adding a source that
does match, or a count changing on sync, updates the share rows. The poster
reads the claims watch. The home-page share section keeps the legend rules below. The alt text is the
same sentence as `card_alt()` in `scripts/og_card.py` and
`previewAltFromCatalogue` in `src/lib/social.ts`. Organization names are
pinned, so renaming one fails the check. Fermat's Last Theorem stays a
formalization on the source preview, with an ASCII apostrophe. The poster
says so when it mentions Fermat. Gap statuses stay on the source pages. The
check fails if the poster or the alt text disagrees with the claims watch,
if a share row omits a registered source, or if a source has no derivation. The built `og.png` must match a fresh render byte for
byte, so a blank or stale image of the right size fails. It also fails if
any built page is missing `og:image` or `twitter:card`, if `og:image` or
`twitter:image` is not an absolute https URL, if `twitter:image:alt` or
`og:image:alt` is over 420 characters, if `twitter:description` or
`og:description` is over 200 characters, or if `twitter:title` is over 70
characters.
Package version 0.6.4.

To regenerate the catalogue from a clone that is already at the commit you
want:

```bash
python3 scripts/sync.py --checkout /path/to/openai-math
```

Omit `--checkout` to sparse-fetch openai/math HEAD, the AlphaProof Nexus
tree, the AlphaEvolve tree, and the three Anthropic repositories. The OpenAI fetch does not download
the PDF tree. Fermat's Last Theorem and FlashProve are counted from `git ls-tree` and are not
checked out in full. If every commit already matches `data/upstream.json`,
`data/alphaproof.json`, `data/alphaevolve.json`, and `data/anthropic.json`, the script exits without
writing and prints `Upstream commit is unchanged.` It never edits
`data/curated/`.

## Daily sync

`.github/workflows/sync.yml` runs every day at 10:17 UTC, and it can be
started by hand with “Run workflow”. It uses a GitHub-hosted `ubuntu-latest`
runner. It reads each upstream HEAD. When every recorded commit matches the
catalogue, the job exits and does not open a pull request. When any commit
changed, a read-only job regenerates the data files and runs the
build and the wording checks. One pull request covers every catalogue. A second job does not run the install. It
commits that data. The pull-request filter and the branch plan in that job
run with the token removed from the environment. If one sync pull request from the
Actions app is already open on this repository, it updates that pull request
by number. A pull request from another repository is ignored. Two matching
pull requests stop the job. A human commit on the sync branch is left in
place, and the job opens a separate branch instead of replacing it. A commit
already on main does not count as an edit of the sync branch. A missing
comparison ref stops the job instead of updating the open pull request. It never
merges that pull request. The site updates only after the pull request is
merged and the Pages workflow runs.

The publish job pushes and opens the pull request with the default
`GITHUB_TOKEN`. GitHub creates Build and Guard runs for that pull request and
leaves them waiting for approval, so the pull request shows no status checks.
A push from that token does not start workflows at all. After the push, the
same job starts Build (`ci.yml`) and Guard (`guard.yml`) with
`workflow_dispatch` on the sync branch. That event runs the workflows and
attaches the checks to the commit. No personal access token is required.

If the parsed family and manuscript counts disagree with the count sentence
in the upstream README, the pull request is still opened and the check fails.
Any other sync failure stops the job before a pull request is opened.

## Curated tags

Add `data/curated/362.yaml`. The generator will not overwrite it.

```yaml
id: "362"
lenses:
  - tag: plasma-kinetic
    why: "Charged particles coupled to an electromagnetic field."
    source: "Upstream family summary for 362, commit adc7f1241b42"
related:
  - to: "363"
    kind: shared-topic
    why: "Both are kinetic equations."
    source: "Hand grouping; not an upstream citation"
```

Lens tags are `condensed-matter`, `plasma-kinetic`, `fluids-continuum`,
`electronic-structure`, `quantum-information`, `gravity-qft`,
`computation-hardness`, `number-theory`, `combinatorics`,
`algebraic-geometry`, and `analysis`. Each lens and each related link needs a
non-empty `source`. A math-subject lens cites an https URL at the family's
pinned commit. AlphaProof and Anthropic lenses live in
`data/curated/alphaproof.yaml` and `data/curated/anthropic.yaml`.
AlphaEvolve lenses, when present, live in `data/curated/alphaevolve.yaml`.
That file is absent, so those rows have no lens tags. Community status ids are `claimed`, `community-checking`,
`independently-checked`, `disputed`, and `retracted`. Any status other than
`claimed` needs evidence: an http or https URL, a `YYYY-MM-DD` date, and a
short neutral note of at most 25 words. That status is recorded only when
`data/curated/status-approvals.yaml` has an entry with the same family id,
status, evidence URL, date, and note, and with approver `jkbennitt`. Editing
the note or the date after that entry is written fails Guard. The file starts
empty. `claimed` may omit evidence. The same three evidence fields are
required on a history entry whose status is not `claimed`, and that entry
needs its own allowlist match. The vocabulary file is
`data/curated/community-status.yaml`. Every status change must be approved by
Jason (repo policy). Branch protection is off. `.github/CODEOWNERS` names
@jkbennitt on `data/curated/`. The daily sync does not write community
status. See `CONTRIBUTING.md`. Curated text uses the same sentence check as
the rest of the site. A hostile note fails the build. A whole word and its
plurals and inflections are matched. A hyphenated compound fails when a part
is hostile or the parts join into a hostile word, and so does a split pair of
words. A stored hyphenated technical compound is left alone, as is a stored
two-word technical phrase. A stored whole token is left alone when the
inflection rule would split it into a hostile stem.

Citation edges are read from `OAI:` keys in upstream manuscript `.tex` and
`.bib` files and stored when the catalogue is built. The merge step turns
those edges into `cites` and `cited_by`. Each edge keeps the upstream file
URL as its receipt. Counts on the graph page come from that merged data.

When a shared-topic link is rendered, the label is “our grouping, not a
citation.”

The citation map stays visible at load. On a browser that can draw HTML
inside a canvas, a 3D view draws the same edges and keeps the family labels
as HTML in the scene. A pause control stops the turn, and the view starts
paused when the browser asks for reduced motion. The page can still scroll
past that view. It adds no edges. Choosing Flat map draws those same family
links in the canvas, and the earlier map leaves the tab order. Browsers
without that canvas keep the map, and the 3D control stays hidden. Three.js
is packaged with the site. The graph page does not load a script, stylesheet,
or font from another origin. The build checks the label links, rejects an
asset URL on another origin, and checks that the map exposes one link per
family.

## Checks

The build checks that derived counts match the upstream README sentence. For
commit `adc7f1241b42` it also requires 372 families, 722 manuscripts, and the
Lean split 127 formalized main results / 108 comparator-only / 137 with no
Lean formalization.

A sentence fails the build when a guarded problem itself is what a claim verb
addresses. The problems and the verbs are listed separately below, because
putting both in one sentence is what the check rejects. A negation anywhere
in the sentence does not exempt it. The only exemption is an exact caution
sentence from the fixed list (whitespace collapsed, trailing period
ignored). A longer sentence that merely contains a caution is not exempt.

The incompressible-flow name does not count when the next word is energy,
inequality, estimate, bound, computation, scheme, solver, or approximation,
and the sentence does not also say regularity, smoothness, smooth (unless
the next word is data), blow up, blow-up, blowup, existence, well-posed, or
well-posedness. When a claim verb is also present, the word smooth cancels
that exception even if the next word is data. A space, hyphen, or dash may
separate the words blow and up, and the words well and posed. A sentence
that only names an energy inequality for smooth data, and has no claim verb,
still passes.

Two patterns fail anywhere in a sentence that names a guarded problem, with
no distance limit. They are proof or disproof followed by of, for, or
complete, and solution or solutions followed by to or of. A comma-separated
aside between solution and to or of fails the same way. A match inside a
longer proof compound still counts.

The solution pattern is waived only when the whole sentence matches one closed
template, ignoring case and trailing punctuation. The template is an optional
article, then one of scheme, operator, numerical, weak, Leray, mild, strong,
assistant, lemma, estimate, estimates, or approximate, then solution or
solutions, then of or to, then an optional “the”, then the incompressible-flow
name, then an optional equations or system. No further words are allowed.
Proof compounds are never waived. One pattern that is not waived still fails
the sentence, including a match inside a longer proof compound. The waived
positions have to be exactly the matches of those two patterns.

A second closed template waives only the four-token check. It never waives
the two patterns above. The template is an optional article, then the
incompressible-flow name, then solution or solutions, then scheme, schemes,
operator, operators, method, or methods, then an optional “is bounded” or
“are bounded”. No further words are allowed.

Before either template is applied, a space, no separator, or any hyphen or
dash between the two parts of that name is folded to one spelling. The dash
forms include the non-breaking hyphen, the em dash, and the fullwidth hyphen.

A claim noun within four tokens of a guarded problem name also fails, in
either order. Punctuation and possessives are ignored when the tokens are
counted. The nouns are proof, proofs, disproof, disproofs, solution,
solutions, resolution, and resolved. That nearer check waives solution or
solutions only when the whole sentence matches one of the two templates
above, and only for the incompressible-flow name. The pair “proof assistant”
is not a claim noun.

Guarded problems: RH, the dotted form R.H., the spaced form R H, the Riemann Hypothesis,
Riemann's hypothesis, Riemann-Hypothesis (hyphen or dash), Navier–Stokes
(hyphen, dash, space, or no separator), the Clay problem, the Clay prize, the Millennium
problem, Millennium-problem, and the Millennium prize.

Claim verbs: prove, proves, proved, proving, proven, disprove, disproves,
disproved, disproving, disproven, proof of, proof for, proof complete,
disproof of, solution to, solution of, confirm, confirms, confirmed, confirming,
establish, establishes, established, establishing, resolve,
resolves, resolved, resolving, settle, settles, settled, settling, solve,
solves, solved, solving, crack, cracks, cracked, cracking, finish, finishes,
finished, and finishing. Further claim
words are true, holds, follows, verify, verifies, verified, verifying, show,
shows, showed, shown, showing, demonstrate, demonstrates, demonstrated,
demonstrating, win, wins, won, winning, award, awards, awarded, awarding,
correct, obtain, obtains, obtained, obtaining, done, and the phrase “a theorem”.

The sentence check applies to authored pages, curated notes, fixed cautions,
and built HTML, including text inside an element marked as an upstream
quotation. That text is left out of the check only when it exactly equals
that family's upstream title, id, summary, or manuscript title, or when it
exactly equals a stored AlphaProof or Anthropic quotation. Only the text
nodes are left out. Attributes on that element and on elements inside it are
still checked. HTML comments inside that element are still checked. The page still shows it. Text that does not match fails the
check. A further check fails a sentence that places solved, solves, proves,
proved, resolves, or resolved within 48 characters of a result name, in either
order. Those names are Erdős, Erdos, OEIS, and Stacks. An exact quotation in
a `data-upstream` element is left out of that check. A longer sentence that
only contains the quotation is not left out. alt, title, meta content,
aria-label, aria-description, placeholder, and data-* attributes are included,
quoted or unquoted. In built HTML, a data-* value is left out only when it
exactly equals one of those same strings. The citation graph has no such
exemption. Curated
evidence URLs must be http or https, with no spaces, quotes, or angle brackets.
Before either check, text is NFKC-normalized and soft hyphens and zero-width
characters are removed.

The digest check covers the whole repository and the built HTML with those
quotations left in place. It matches plurals, adjective forms, and hyphenated
compounds, plus short compounds stored only as full-string digests, including
the abbreviated temperature form. A length-6 stem is ignored when the next
word is a stored math neighbor, or when a preceding neighbor is the entire
rest of the phrase. A further word after that preceding neighbor still
matches. The stems are not written in this repository.

`data/upstream.json` names a commit. Guard, Build, and the daily sync
require that commit to be the default-branch HEAD of openai/math or an
ancestor of it (`git fetch --filter=blob:none origin HEAD`, then
`git merge-base --is-ancestor`), then sparse-fetch that commit and fail if
the snapshot differs. `generated_at` is ignored. A SHA that the host will
serve for the repository URL, but that is not on this history, fails the
ancestry check. While the recorded commit is the pinned one, the build also
requires a SHA-256 of the snapshot. `data/alphaproof.json` names its own
commit. The same ancestry check runs against
google-deepmind/alphaproof-nexus-results HEAD, then the recorded tree is
fetched and compared. `generated_at` and the snapshot digest field are
ignored in that comparison. While that commit is the pinned one, the build
requires 9 Erdős Lean files, 38 OEIS Lean files, 11 Stacks Lean files, and
13 AI collaborator Lean files. `data/anthropic.json` names the formal-math
commit and, under `source.also`, the Fermat commit and the FlashProve commit.
The same ancestry check runs against each of those repositories, then the recorded trees are fetched
and compared. While those commits are the pinned ones, the build requires
326 zeta23 Lean files, 434 3sum-apsp Lean files, 1052 eth Lean files, 60478 Fermat Lean files,
and 7736 FlashProve Lean files. Of the FlashProve files, 7586 are first-party
(outside ThirdParty folders and `third_party/`) and 150 are vendored under
ThirdParty folders or `third_party/`.
`lean/CREDITS.md` names 126 of those under `lean/Library/ThirdParty/ArkLib/` and 3 under
`lean/Library/ThirdParty/MathlibBackport/`. The other 21 vendored files sit in other
ThirdParty folders or under `third_party/`.
`lean/CREDITS-FILES.tsv` lists 330 files, a wider set than the vendored Lean tree.
The FlashProve toolchain pin is `leanprover/lean4:v4.33.1`. The six names in `lean-spec/CLAIMS.md`
are a tripwire. `data/alphaevolve.json` names its own commit. The same ancestry check runs against
google-deepmind/alphaevolve HEAD, then the recorded tree is fetched and compared.
While that commit is the pinned one, the build requires the `maths/` directory set to match
the title map, a notebook named in the README for each of those directories, the omega notebook,
and the two notebooks under `matmul_tensor_decompositions/`. A `.lean` file in that tree fails the build.
At this pin the snapshot has 18 records, 15 maths problems, 19 notebooks, and 0 Lean files.
`data/independent.json` names the community commit, the shorter-rewrite commit,
the Alpöge–Anonymous–Claude readable-edition commit, and the abc-lean commit.
Guard re-reads four READMEs at those commits and requires the markers in
`scripts/independent.py`. The daily sync keeps this pin. It does not advance
it when a default branch moves. The home row count is 2.
`families.json` must be the merge of the OpenAI snapshot, the curated notes,
the AlphaProof snapshot, the AlphaEvolve snapshot, the Formal Papers snapshot,
the independent snapshot, and the Anthropic snapshot.
Fixed cautions for families 002, 003,
032, 102, 103, 107, 376, 381, 382, 383, 384, 385, 386, and 387 always render.

The AlphaProof page shows the paper OEIS count beside the repository file
count. While files are absent the label stays `not in repo / unexplained`
and the status is PARTIAL. MATCH means the counts agree. MORE THAN PAPER
means the repository is ahead of the paper, and that label counts the extra
files, for example `repo has 6 more files than paper`. The attempted list
uses the same three statuses: 353 entries match the paper, and 354 entries
are MORE THAN PAPER. Each gap row is checked on its own, and a zero or
negative shortfall is not rendered as Absent.
`erdos_problems_attempted.txt` lists 353 entries, matching the paper.
`wc -l` reports 352 because that file has no trailing newline. The
cross-source page lists a problem only when the same Erdős problem number
is named by more than one catalogue. At these pinned commits that list is
empty. Per-row provenance is
`MISSING`.

The Anthropic page is eight releases, not one row per Lean file. zeta23,
3sum-apsp, eth, vp-vnp, lattices, and isp-hilbert-spaces are new results.
vp-vnp deposits circuit-size claims about the Hamiltonian cycle polynomial and the permanent.
The folder README says those claims separate VP from VNP and do not settle P versus NP.
lattices deposits claims from four papers on lattice problems. It has no formalization.yaml.
`.github/pins/lattices.env` sets MANUAL_ONLY=1, so pull requests and pushes do not run that folder.
isp-hilbert-spaces deposits a claimed counterexample on ℓ² for the invariant subspace problem.
The Fermat count line says Paper-to-Lean files for the files under the upstream P2M directory.
Fermat's Last Theorem is a formalization of a
known theorem, and its badge says Formalization. FlashProve is formalized
cryptographic-protocol soundness in Lean 4 for a research prototype of a
zero-knowledge argument of AI inference (Llama 4 Maverick on eight H100s).
It is not a research-mathematics result. The repository says version 0.20.0
is released as research and isn't maintained. Its badge says Protocol soundness. The source chip links
`lean/Library/VerifiableInference/Statements.lean` at the pinned commit. The zeta release is a
lower bound on the proportion of zeta zeros that are simple and on the
critical line (more than two thirds). It is not the Riemann Hypothesis.
Real-number inputs and
some running-time claims in the 3SUM and APSP paper are not formalized.
eth is a Lean formalization in the upstream repo of a deterministic 2^{o(n)}-time
algorithm for 3-SAT, from eth/README.md and eth/MainResults.lean at the pinned
formal-math commit. That README says this refutes the Exponential Time Hypothesis.
MainResults.lean states the claim for Mathlib multi-stack Turing machines and says
a random-access simulation and formula rewriting are not part of the Lean statements.
The README says the result is purely asymptotic. Each Anthropic row's Source link
goes to its Lean file at that commit. File counts come from the pinned trees. The Fermat README's module count and
the `.lean` file count are both shown when they differ. The identifier scan
reads pinned paths and the statement files fetched for each release. It does
not read every Lean file in the Fermat repository. At these commits that scan
finds no Erdős, OEIS, or Stacks ids, and the cross-source page says none are
shared with OpenAI Math or AlphaProof Nexus. A directory that is not one of
the eight releases is recorded as skipped. At the recorded formal-math commit
that list is empty.

The AlphaEvolve page lists one row per construction. The 15 maths rows are
circle packing, Erdös minimum overlap, the first, second, and third
autocorrelation inequalities, the Heilbronn problem for convex regions, the
Heilbronn problem for triangles, hexagon packing, kissing numbers, max to min
ratio, sums and differences, uncertainty principles, extremal girth 5, the
Shannon capacity of cycle graphs, and cap sets. Uncertainty principles has two
notebooks. The omega row is a claimed bound on the matrix multiplication
exponent, checked in exact rational arithmetic by a notebook. Two further rows
are the matrix-multiplication tensor rank and the tensor support rank. The
badge says Checked by notebook. The README links the paper
[AlphaEvolve: A coding agent for scientific and algorithmic discovery](https://arxiv.org/abs/2506.13131)
(arXiv 2506.13131). This
atlas did not run the notebooks. The repository says this is not an official
Google product.

## License

Apache-2.0. See `NOTICE` and `UPSTREAM_LICENSE`. AlphaProof Nexus code is
Apache-2.0. Its other materials are CC-BY 4.0. OEIS-derived material is
CC BY-SA 4.0. The repository copyright notice names Google LLC. The
organization label on this atlas is Google DeepMind. That repository says
this is not an official Google product. AlphaEvolve code is Apache-2.0. Its
other materials are CC-BY 4.0. That repository also says this is not an
official Google product. anthropics/formal-math,
anthropics/fermats-last-theorem, and anthropics/FlashProve are Apache-2.0.
This atlas links to those license files and does not copy the Lean sources.
