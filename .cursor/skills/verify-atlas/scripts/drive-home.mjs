import { existsSync } from "node:fs";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { chromium } from "playwright";

const stateDir = process.env.VERIFY_ATLAS_STATE || "/tmp/verify-atlas-run";
const evidence = process.env.VERIFY_ATLAS_EVIDENCE || "/tmp/verify-atlas-evidence";
const port = (await readFile(`${stateDir}/port`, "utf8")).trim();
const home = `http://127.0.0.1:${port}/math-release-atlas/`;
const chrome = process.env.GRAPH_CHROME || "/tmp/chrome157/chrome-linux64/chrome";
const total = 381 + 71 + 18 + 1 + 2 + 8;
const counts = [
  { value: "openai-math", label: "OpenAI Math (381)", visible: 381 },
  { value: "alphaproof-nexus", label: "AlphaProof Nexus (71)", visible: 71 },
  { value: "alphaevolve", label: "AlphaEvolve (18)", visible: 18 },
  { value: "formal-papers", label: "Formal Papers (1)", visible: 1 },
  { value: "independent", label: "Independent (2)", visible: 2 },
  { value: "anthropic", label: "Anthropic (8)", visible: 8 },
];

function fail(message) {
  const error = new Error(message);
  error.atlas = true;
  throw error;
}

async function textOf(locator) {
  return (await locator.innerText()).replace(/\s+/g, " ").trim();
}

const notes = [];
await mkdir(evidence, { recursive: true });
const launch = { headless: true, args: ["--no-sandbox", "--disable-dev-shm-usage"] };
if (existsSync(chrome)) {
  launch.executablePath = chrome;
  notes.push(`browser ${chrome}`);
} else {
  notes.push("browser playwright-chromium");
}
const browser = await chromium.launch(launch);
try {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const response = await page.goto(home, { waitUntil: "networkidle", timeout: 60000 });
  if (!response || response.status() !== 200) {
    fail(`home status ${response ? response.status() : "none"}`);
  }
  await page.locator("#family-search").waitFor();
  const title = await page.title();
  if (title !== "Math Release Atlas") fail(`title ${title}`);
  for (const count of counts) {
    const option = page.locator(`#source-filter option[value="${count.value}"]`);
    const label = await textOf(option);
    if (label !== count.label) fail(`option ${count.value} is ${JSON.stringify(label)}`);
  }
  const catalogue = await textOf(page.locator("ul.catalogue"));
  if (!catalogue.includes("381 families and 756 manuscripts")) {
    fail(`catalogue missed the OpenAI count: ${catalogue}`);
  }
  if (!catalogue.includes("24831 formalizations")) {
    fail(`catalogue missed the Formal Papers count: ${catalogue}`);
  }
  if (!catalogue.includes("71 Lean files")) fail(`catalogue missed the AlphaProof count: ${catalogue}`);
  if (!catalogue.includes("18 notebook constructions")) {
    fail(`catalogue missed the AlphaEvolve count: ${catalogue}`);
  }
  if (!catalogue.includes("8 releases")) fail(`catalogue missed the Anthropic count: ${catalogue}`);
  if (!catalogue.includes("Lean-checked claim, independently rebuilt")) {
    fail(`catalogue missed the independent label: ${catalogue}`);
  }
  if (!catalogue.includes("Schiller, arXiv 2611.37492, says the note is not a certification.")) {
    fail(`catalogue missed the Schiller sentence: ${catalogue}`);
  }
  const caveat = "2 claims · no mathematician read-through · atlas did not run Lean";
  const shareItems = page.locator("ol.share-rows > li");
  if ((await shareItems.count()) !== counts.length) {
    fail(`share rows ${await shareItems.count()}`);
  }
  for (const count of counts) {
    const name = count.label.replace(/ \(\d+\)$/, "");
    const row = shareItems.filter({ has: page.locator(".share-name", { hasText: name }) });
    if ((await row.count()) !== 1) fail(`share row for ${name} is ${await row.count()}`);
    const bars = await row.locator(".share-bar").count();
    const pcts = await row.locator(".share-pct").count();
    if (count.value === "independent") {
      if (bars !== 0 || pcts !== 0) fail(`independent share row has bars ${bars} pcts ${pcts}`);
      const full = await textOf(row.locator(".share-caption-full"));
      const short = ((await row.locator(".share-caption-short").evaluate((el) => el.textContent)) || "")
        .replace(/\s+/g, " ")
        .trim();
      if (full !== caveat || short !== caveat) {
        fail(`independent caveat ${JSON.stringify(full)} / ${JSON.stringify(short)}`);
      }
    } else if (bars !== 1 || pcts !== 1) {
      fail(`${name} share row has bars ${bars} pcts ${pcts}`);
    }
  }
  const affiliation = await textOf(page.locator("footer.site-footer p").first());
  if (affiliation !== "Unofficial. Not affiliated with OpenAI, Google DeepMind, or Anthropic.") {
    fail(`affiliation is ${JSON.stringify(affiliation)}`);
  }
  notes.push("independent share row has no percent bar");
  const openaiCommitHref = await page.locator('a[href*="github.com/openai/math/commit/"]').first().getAttribute("href");
  const openaiCommit = openaiCommitHref ? openaiCommitHref.split("/commit/")[1] : "";
  if (!/^[0-9a-f]{40}$/.test(openaiCommit)) fail(`openai commit ${openaiCommitHref}`);
  await writeFile(`${evidence}/home.html`, await page.content());
  await page.screenshot({ path: `${evidence}/home.png` });
  notes.push("opened home");

  for (const count of counts) {
    await page.locator("#source-filter").selectOption(count.value);
    const shown = await textOf(page.locator("#shown-count"));
    const expected = `Showing ${count.visible} of ${total}`;
    if (shown !== expected) fail(`${count.value} shown-count is ${JSON.stringify(shown)}`);
    const visible = await page.locator(`tr[data-source="${count.value}"]:not([hidden])`).count();
    if (visible !== count.visible) fail(`${count.value} left ${visible} rows visible`);
    const others = await page.locator(`tbody tr[data-source]:not([data-source="${count.value}"]):not([hidden])`).count();
    if (others !== 0) fail(`${count.value} left ${others} other rows visible`);
    if (count.value === "independent") {
      const badges = page.locator('tr[data-source="independent"]:not([hidden]) .badge');
      if ((await badges.count()) !== 2) fail(`independent badges ${await badges.count()}`);
      const badge = await textOf(badges.first());
      if (badge !== "Lean-checked claim, independently rebuilt") {
        fail(`independent badge is ${JSON.stringify(badge)}`);
      }
      const lean = await textOf(page.locator('tr#ind-independent td[data-label="Lean"]'));
      if (!lean.includes("Lean-checked claim, independently rebuilt · not yet read through")) {
        fail(`independent lean cell is ${JSON.stringify(lean)}`);
      }
      const rowTitle = await textOf(page.locator("tr#ind-independent .title"));
      if (rowTitle !== "Riemann Hypothesis, Lean archive") {
        fail(`independent title is ${JSON.stringify(rowTitle)}`);
      }
      const aacLean = await textOf(page.locator('tr#ind-aac td[data-label="Lean"]'));
      if (!aacLean.includes("Lean-checked claim, independently rebuilt · not yet read through")) {
        fail(`aac lean cell is ${JSON.stringify(aacLean)}`);
      }
      const aacTitle = await textOf(page.locator("tr#ind-aac .title"));
      if (aacTitle !== "Alpöge–Anonymous–Claude, Lean archive") {
        fail(`aac title is ${JSON.stringify(aacTitle)}`);
      }
    }
    await page.screenshot({ path: `${evidence}/home-${count.value}.png` });
    notes.push(`${count.value} filter -> ${shown}`);
  }

  await page.locator("#filter-reset").click();
  const reset = await textOf(page.locator("#shown-count"));
  if (reset !== `Showing ${total} of ${total}`) fail(`reset shown-count is ${JSON.stringify(reset)}`);
  notes.push(`reset -> ${reset}`);

  await page.getByRole("link", { name: "Sources", exact: true }).click();
  await page.waitForURL(/\/math-release-atlas\/source\/$/);
  await page.getByRole("link", { name: "OpenAI Math catalogue" }).click();
  await page.waitForURL(/\/math-release-atlas\/source\/openai-math\/$/);
  const heading = await textOf(page.locator("h1"));
  if (heading !== "Manuscript catalogue") fail(`source heading ${JSON.stringify(heading)}`);
  const lead = await textOf(page.locator("p.summary-lead"));
  if (!lead.includes("381 result families and 756 manuscripts")) {
    fail(`source lead is ${JSON.stringify(lead)}`);
  }
  await writeFile(`${evidence}/source-openai.html`, await page.content());
  await page.screenshot({ path: `${evidence}/source-openai.png` });
  notes.push(`source page -> ${lead}`);

  await page.goto(`${home}source/`, { waitUntil: "networkidle", timeout: 60000 });
  await page.getByRole("link", { name: "AlphaEvolve notebook constructions" }).click();
  await page.waitForURL(/\/math-release-atlas\/source\/alphaevolve\/$/);
  const evolveHeading = await textOf(page.locator("h1"));
  if (evolveHeading !== "AlphaEvolve") fail(`alphaevolve heading ${JSON.stringify(evolveHeading)}`);
  const evolveCounts = await textOf(page.locator("#alphaevolve-counts"));
  for (const phrase of ["18 constructions.", "15 maths problems.", "19 notebooks.", "0 Lean files."]) {
    if (!evolveCounts.includes(phrase)) fail(`alphaevolve counts missed ${JSON.stringify(phrase)}: ${evolveCounts}`);
  }
  const evolveStatus = await textOf(page.locator("p.status-line").first());
  if (!evolveStatus.includes("Checked by notebook")) {
    fail(`alphaevolve status is ${JSON.stringify(evolveStatus)}`);
  }
  if (!evolveStatus.includes("This tree has no Lean files.")) {
    fail(`alphaevolve status dropped the Lean note: ${JSON.stringify(evolveStatus)}`);
  }
  await writeFile(`${evidence}/source-alphaevolve.html`, await page.content());
  await page.screenshot({ path: `${evidence}/source-alphaevolve.png` });
  notes.push(`alphaevolve -> ${evolveCounts}`);

  await page.goto(`${home}source/`, { waitUntil: "networkidle", timeout: 60000 });
  await page.getByRole("link", { name: "Anthropic releases" }).click();
  await page.waitForURL(/\/math-release-atlas\/source\/anthropic\/$/);
  const anthropicHeading = await textOf(page.locator("h1"));
  if (anthropicHeading !== "Anthropic") fail(`anthropic heading ${JSON.stringify(anthropicHeading)}`);
  const anthropicBody = await textOf(page.locator("article"));
  if (!anthropicBody.includes("FlashProve")) fail("anthropic page did not name FlashProve");
  if (!anthropicBody.includes("c0b901329435")) fail("anthropic page did not show the FlashProve commit");
  const anthropicCounts = await textOf(page.locator("#anthropic-counts"));
  if (!anthropicCounts.includes("flashprove: 7736 Lean files.")) {
    fail(`anthropic counts missed FlashProve: ${anthropicCounts}`);
  }
  for (const phrase of [
    "vp-vnp: 324 Lean files.",
    "lattices: 4328 Lean files.",
    "isp-hilbert-spaces: 16 Lean files.",
    "fermat-last-theorem: 29513 Paper-to-Lean files.",
  ]) {
    if (!anthropicCounts.includes(phrase)) fail(`anthropic counts missed ${JSON.stringify(phrase)}: ${anthropicCounts}`);
  }
  await writeFile(`${evidence}/source-anthropic.html`, await page.content());
  await page.screenshot({ path: `${evidence}/source-anthropic.png` });
  notes.push("anthropic page names FlashProve");

  await page.goto(`${home}source/`, { waitUntil: "networkidle", timeout: 60000 });
  await page.getByRole("link", { name: "Formal Papers formalizations" }).click();
  await page.waitForURL(/\/math-release-atlas\/source\/formal-papers\/$/);
  const formalHeading = await textOf(page.locator("h1"));
  if (formalHeading !== "Formal Papers") fail(`formal papers heading ${JSON.stringify(formalHeading)}`);
  const formalLead = await textOf(page.locator("p.summary-lead"));
  if (!formalLead.includes("24831 paper directories")) {
    fail(`formal papers lead is ${JSON.stringify(formalLead)}`);
  }
  if (!formalLead.includes("PaperLib.lean file. 5 further Lean files sit under scripts/. Some results")) {
    fail(`formal papers lead runs a sentence together: ${formalLead}`);
  }
  await writeFile(`${evidence}/source-formal-papers.html`, await page.content());
  await page.screenshot({ path: `${evidence}/source-formal-papers.png` });
  notes.push(`formal papers -> ${formalLead}`);

  await page.goto(`${home}source/`, { waitUntil: "networkidle", timeout: 60000 });
  const independentLink = page.getByRole("link", { name: "Independent Lean-checked claim" });
  if ((await textOf(independentLink)) !== "Independent Lean-checked claim") {
    fail(`independent link name is ${JSON.stringify(await textOf(independentLink))}`);
  }
  const independentIndex = await textOf(independentLink.locator("xpath=ancestor::p[1]"));
  if (!independentIndex.includes("Independent Lean-checked claim · not yet read through")) {
    fail(`source index caveat is ${JSON.stringify(independentIndex)}`);
  }
  await independentLink.click();
  await page.waitForURL(/\/math-release-atlas\/source\/independent\/$/);
  const independentHeading = await textOf(page.locator("h1"));
  if (independentHeading !== "Independent") fail(`independent heading ${JSON.stringify(independentHeading)}`);
  const independentStatus = await textOf(page.locator("p.status-line").first());
  if (!independentStatus.includes("Lean-checked claim, independently rebuilt")) {
    fail(`independent status is ${JSON.stringify(independentStatus)}`);
  }
  const independentLead = await textOf(page.locator("p.summary-lead").first());
  if (!independentLead.includes("Schiller, arXiv 2611.37492, says the note is not a certification.")) {
    fail(`independent lead missed Schiller: ${independentLead}`);
  }
  if (!independentLead.includes("This atlas did not run Lean.")) {
    fail(`independent lead is ${JSON.stringify(independentLead)}`);
  }
  const aacLead = await textOf(page.locator("#aac p.summary-lead"));
  if (!aacLead.includes("Written arguments have not been released.")) {
    fail(`aac lead is ${JSON.stringify(aacLead)}`);
  }
  if (!aacLead.includes("agreement with the textbook definitions is not established in Lean.")) {
    fail(`aac lead missed the textbook-definition caveat: ${aacLead}`);
  }
  const independentBody = await textOf(page.locator("article"));
  if (!independentBody.includes("Alpöge–Anonymous–Claude, Lean archive")) {
    fail("independent page missed the AAC title");
  }
  if (!independentBody.includes("Written arguments have not been released.")) {
    fail("independent page missed the unreleased-arguments caveat");
  }
  if (independentBody.includes("not yet read throughMachine")) {
    fail("independent status line joined the caveat to the next sentence");
  }
  await writeFile(`${evidence}/source-independent.html`, await page.content());
  await page.screenshot({ path: `${evidence}/source-independent.png` });
  notes.push("independent source page names the Schiller caveat");

  await page.goto(`${home}graph/`, { waitUntil: "networkidle", timeout: 60000 });
  await page.locator("h1").waitFor();
  const graphSvg = page.locator("svg.graph-map");
  await graphSvg.waitFor({ state: "attached" });
  const graphHeading = await textOf(page.locator("h1"));
  if (graphHeading !== "Citation graph") fail(`graph heading ${JSON.stringify(graphHeading)}`);
  const graphBody = await textOf(page.locator("article"));
  if (!graphBody.includes("143 directed links among 133 families in this catalogue.")) {
    fail(`graph sentence drifted: ${graphBody}`);
  }
  if (!graphBody.includes("AlphaProof Nexus, AlphaEvolve, Formal Papers, Independent, and Anthropic records have no citation data in this atlas.")) {
    fail(`graph page did not name every source without citation data: ${graphBody}`);
  }
  const edges = await page.locator("ul.edge-list > li").count();
  if (edges !== 143) fail(`graph listed ${edges} edges`);
  const svgHidden = await graphSvg.getAttribute("hidden");
  notes.push(svgHidden !== null ? "graph map hidden after the canvas labels draw" : "graph map stayed visible");
  const graph3d = page.locator("#graph-3d");
  if (existsSync(chrome)) {
    await graph3d.waitFor({ state: "visible", timeout: 15000 });
    const before = await textOf(graph3d);
    if (before !== "3D view") fail(`graph 3d button is ${JSON.stringify(before)}`);
    await graph3d.click();
    await page.locator("#graph-3d", { hasText: "Flat map" }).waitFor({ timeout: 15000 });
    const after = await textOf(graph3d);
    if (after !== "Flat map") fail(`graph 3d button after click is ${JSON.stringify(after)}`);
    const spin = await textOf(page.locator("#graph-spin"));
    if (spin !== "Pause rotation" && spin !== "Resume rotation") {
      fail(`graph spin control is ${JSON.stringify(spin)}`);
    }
    const webglHidden = await page.locator("canvas.graph-webgl").getAttribute("hidden");
    if (webglHidden !== null) fail("graph webgl canvas stayed hidden after 3D view");
    const mapInSpace = await page.locator("#graph-map").getAttribute("hidden");
    if (mapInSpace !== null) fail("citation map control is hidden in the 3D view");
    await graph3d.click();
    await page.locator("#graph-3d", { hasText: "3D view" }).waitFor({ timeout: 15000 });
    const flatHidden = await graphSvg.getAttribute("hidden");
    if (flatHidden === null) fail("flat canvas left the citation map visible");
    const mapOnFlat = await page.locator("#graph-map").getAttribute("hidden");
    if (mapOnFlat !== null) fail("citation map control is hidden on the flat canvas");
    await page.locator("#graph-map").click();
    await page.waitForFunction(() => {
      const svg = document.querySelector("svg.graph-map");
      const map = document.querySelector("#graph-map");
      return !!svg && !svg.hasAttribute("hidden") && !!map && map.hasAttribute("hidden");
    });
    const restored = await textOf(graph3d);
    if (restored !== "3D view") fail(`graph 3d button after citation map is ${JSON.stringify(restored)}`);
    notes.push(`graph 3d -> ${after}; spin ${spin}; citation map restored ${restored}`);
  } else if ((await graph3d.getAttribute("hidden")) === null) {
    fail("graph 3d button was visible without the pinned Chrome binary");
  } else {
    notes.push("graph 3d stayed hidden");
  }
  await writeFile(`${evidence}/graph.html`, await page.content());
  await page.screenshot({ path: `${evidence}/graph.png` });
  notes.push(`graph -> ${edges} edges`);

  await page.goto(home, { waitUntil: "networkidle", timeout: 60000 });
  const familyLink = page.locator('tr#f-001 a[data-upstream="title"]');
  const familyTitle = await textOf(familyLink);
  await familyLink.click();
  await page.waitForURL(/\/math-release-atlas\/f\/001\/$/);
  const familyHeading = await textOf(page.locator('article.family h1[data-upstream="title"]'));
  if (!familyHeading || familyHeading !== familyTitle) {
    fail(`family heading ${JSON.stringify(familyHeading)} != ${JSON.stringify(familyTitle)}`);
  }
  const familyMeta = await textOf(page.locator("article.family"));
  if (!familyMeta.includes("Family 001")) fail("family page missed Family 001");
  const manuscript = page.locator("a.direct-upstream").first();
  const manuscriptHref = await manuscript.getAttribute("href");
  if (!manuscriptHref || !manuscriptHref.includes("github.com/openai/math/blob/") || !manuscriptHref.includes(openaiCommit)) {
    fail(`family manuscript href ${manuscriptHref}`);
  }
  await writeFile(`${evidence}/family-001.html`, await page.content());
  await page.screenshot({ path: `${evidence}/family-001.png` });
  notes.push(`family 001 -> ${familyHeading}`);

  const result = [
    `date ${new Date().toISOString()}`,
    `url ${home}`,
    ...notes,
    "home source overview passed",
  ].join("\n");
  await writeFile(`${evidence}/drive-result.txt`, `${result}\n`);
  console.log(result);
} catch (error) {
  const message = error instanceof Error ? error.stack || error.message : String(error);
  await writeFile(`${evidence}/drive-result.txt`, `FAILED\n${message}\n`);
  throw error;
} finally {
  await browser.close();
}
