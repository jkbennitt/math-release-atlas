# Citation graph

`/math-release-atlas/graph/` lists citation edges from OpenAI Math manuscripts and draws the same edges.

## Sub-features

- Intro and the sentence `124 directed links among 128 families in this catalogue.`
- SVG map `svg.graph-map` with `<title id="citation-map-title">`.
- Canvas map `canvas.graph-canvas` and `canvas.graph-webgl`. Family labels inside the canvas are `a.graph-label`.
- `#graph-3d` and `#graph-spin`. Both are `hidden` in the HTML until the browser can draw HTML inside a canvas.
- `#graph-map`, labeled `Citation map`. It is hidden on the SVG view and visible in 3D view and on the flat canvas. Clicking it returns to the SVG.
- Edge list `ul.edge-list`. Each item links `f/<id>/` for the two families.
- Link to the cross-source page, `a[href$="/source/cross/"]`.

## How to get to it (user POV)

From any page, use the primary nav link "Graph". The home page also links "Citation graph" in the provenance line under the table.

## Driving it with Playwright

`node .cursor/skills/verify-atlas/scripts/drive-home.mjs` opens this page after the source pages.

1. Open `http://127.0.0.1:4321/math-release-atlas/graph/` and wait for `h1`. `svg.graph-map` is in the HTML and stays visible at load, including on Chrome for Testing 157.
2. Read `h1`. It is `Citation graph`.
3. Read the paragraph that contains `directed links among`. At this catalogue it is `124 directed links among 128 families in this catalogue.`
4. Read the intro. It says `AlphaProof Nexus, AlphaEvolve, Formal Papers, Independent, and Anthropic records have no citation data in this atlas.`
5. Count `ul.edge-list > li`. The count is the same 124.
6. Save `graph.html` and `graph.png` under `/tmp/verify-atlas-evidence/`.
7. Count `svg.graph-map a`. Those links are the family ids on the map. The page script leaves this SVG visible.
8. If the browser can draw HTML in a canvas (Chrome for Testing 157, the binary from `scripts/install_chrome157.sh`), `svg.graph-map` stays visible, `#graph-3d` is visible, `#graph-map` stays hidden, and `#graph-spin` stays hidden. Click `#graph-3d`. Its text becomes `Flat map`, `#graph-map` becomes visible, and `#graph-spin` reads `Pause rotation` (or `Resume rotation` when the browser asks for reduced motion). Click `Flat map` to draw the family links in the canvas; the SVG then hides and `#graph-map` stays visible. Click `#graph-map`. The SVG returns, `#graph-3d` reads `3D view`, and `#graph-map` hides.
9. If the browser cannot, `svg.graph-map` stays visible, `#graph-3d` stays hidden, and the edge list is still the 124 links. Record that mode. Do not treat a hidden 3D button on that browser as a broken page.

## Gotchas

- `scripts/graph_a11y_check.mjs` logs `graph a11y: drawable` or `graph a11y: fallback` during `npm run build`. CI installs Chrome for Testing `157.0.8103.15` first and fails if the mode is not drawable. A local build without that binary logs fallback, or `graph a11y: skipped: no browser` when nothing launches. In drawable mode the same check holds the 3D chunk, clicks Citation map while that import is still in flight, and fails the build if the SVG does not stay selected or if a WebGL canvas appears after the selection has moved on.
- Playwright's bundled Chromium does not set `canvas.content` to `drawable`. The 3D control stays hidden there. Use `/tmp/chrome157/chrome-linux64/chrome` to drive the drawable path.
- The page says citation edges come from OpenAI Math manuscripts only. AlphaProof, AlphaEvolve, Formal Papers, Independent, and Anthropic rows are not nodes. AlphaEvolve rows are notebook constructions, not Lean files.
- The map sits in `.graph-scroll`. On a narrow viewport the frame scrolls sideways. The hint text is `Scroll or pinch to zoom.`
