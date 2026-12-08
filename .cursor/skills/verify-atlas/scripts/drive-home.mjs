import { existsSync } from "node:fs";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { chromium } from "playwright";

const stateDir = process.env.VERIFY_ATLAS_STATE || "/tmp/verify-atlas-run";
const evidence = process.env.VERIFY_ATLAS_EVIDENCE || "/tmp/verify-atlas-evidence";
const port = (await readFile(`${stateDir}/port`, "utf8")).trim();
const home = `http://127.0.0.1:${port}/math-release-atlas/`;
const chrome = process.env.GRAPH_CHROME || "/tmp/chrome157/chrome-linux64/chrome";
const total = 376 + 71 + 18 + 1 + 1 + 8;
const counts = [
  { value: "openai-math", label: "OpenAI Math (376)", visible: 376 },
  { value: "alphaproof-nexus", label: "AlphaProof Nexus (71)", visible: 71 },
  { value: "alphaevolve", label: "AlphaEvolve (18)", visible: 18 },
  { value: "formal-papers", label: "Formal Papers (1)", visible: 1 },
  { value: "independent", label: "Independent (1)", visible: 1 },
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
  if (!catalogue.includes("376 families and 736 manuscripts")) {
    fail(`catalogue missed the OpenAI count: ${catalogue}`);
  }
  if (!catalogue.includes("25022 formalizations")) {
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
  if (!lead.includes("376 result families and 736 manuscripts")) {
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
  if (!anthropicBody.includes("9e2bdd8ff5bf")) fail("anthropic page did not show the FlashProve commit");
  const anthropicCounts = await textOf(page.locator("#anthropic-counts"));
  if (!anthropicCounts.includes("flashprove: 29566 Lean files.")) {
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

  await page.goto(`${home}graph/`, { waitUntil: "networkidle", timeout: 60000 });
  await page.locator("h1").waitFor();
  const graphSvg = page.locator("svg.graph-map");
  await graphSvg.waitFor({ state: "attached" });
  const graphHeading = await textOf(page.locator("h1"));
  if (graphHeading !== "Citation graph") fail(`graph heading ${JSON.stringify(graphHeading)}`);
  const graphBody = await textOf(page.locator("article"));
  if (!graphBody.includes("124 directed links among 128 families in this catalogue.")) {
    fail(`graph sentence drifted: ${graphBody}`);
  }
  if (!graphBody.includes("Formal Papers")) {
    fail("graph page did not name Formal Papers");
  }
  if (!graphBody.includes("Independent") || !graphBody.includes("have no citation data")) {
    fail("graph page did not say Independent has no citation data");
  }
  if (!graphBody.includes("AlphaEvolve") || !graphBody.includes("have no citation data")) {
    fail("graph page did not say AlphaEvolve has no citation data");
  }
  const edges = await page.locator("ul.edge-list > li").count();
  if (edges !== 124) fail(`graph listed ${edges} edges`);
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
