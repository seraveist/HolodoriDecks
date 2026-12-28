import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { productionChanges } from "./production-changes.mjs";
import { decodeCards } from "../js/data-codec.js";
import { readFile } from "node:fs/promises";

const productionUrl = process.env.PRODUCTION_URL || "https://holosims.net/";
const deploymentSha = String(process.env.DEPLOYMENT_SHA || "").trim();
const base = new URL(productionUrl);
const canonicalOrigin = new URL(process.env.PRODUCTION_CANONICAL_URL || "https://holosims.net/").origin;
const portraitIds = new Set(["card-00010-5-uniq-0069-00"]);
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

if (!deploymentSha) throw new Error("DEPLOYMENT_SHA is required");

function withRevision(pathname, attempt = null) {
  const url = new URL(pathname, base);
  url.searchParams.set("v", deploymentSha);
  if (attempt !== null) url.searchParams.set("attempt", String(attempt));
  return url;
}

async function request(url) {
  return fetch(url, {
    cache: "no-store",
    redirect: "follow",
    headers: { "Cache-Control": "no-cache" },
  });
}

async function waitForDeployment() {
  let last = "no response";
  for (let attempt = 1; attempt <= 36; attempt += 1) {
    try {
      const response = await request(withRevision("/", attempt));
      const html = await response.text();
      const revisionMarker = `data-card-asset-revision="${deploymentSha}"`;
      const appMarker = `./js/app.js?v=${deploymentSha}`;
      if (response.ok && html.includes(revisionMarker) && html.includes(appMarker)) return html;
      last = `HTTP ${response.status}; revision=${html.includes(revisionMarker)}; app=${html.includes(appMarker)}`;
    } catch (error) {
      last = error.message;
    }
    console.log(`[production-smoke] waiting for deployment ${deploymentSha.slice(0, 12)} (${attempt}/36): ${last}`);
    await sleep(5_000);
  }
  throw new Error(`production did not expose deployment ${deploymentSha}: ${last}`);
}

const html = await waitForDeployment();
function verifyNavigation(page) {
  for (const id of ['deck-tab', 'owned-tab', 'board-tab', 'board-view']) {
    assert.equal((page.match(new RegExp(`id="${id}"`, 'g')) || []).length, 1, `static ${id} missing or duplicated`);
  }
}
verifyNavigation(html);
assert.ok(!html.includes('class="calculation-scope"'), "removed calculation scope disclosure unexpectedly present in production HTML");
for (const locale of ["ko", "en", "ja"]) {
  const response = await request(withRevision(`/${locale}/`));
  assert.equal(response.ok, true, `${locale} page request failed`);
  const page = await response.text();
  verifyNavigation(page);
  assert.ok(page.includes(`lang="${locale}"`));
  assert.ok(page.includes(`rel="canonical" href="${canonicalOrigin}/${locale}/"`));
  assert.ok(page.includes(`data-card-asset-revision="${deploymentSha}"`));
  assert.ok(page.includes('http-equiv="Content-Security-Policy"'));
}
for (const file of ["robots.txt", "sitemap.xml"]) {
  const response = await request(withRevision(`/${file}`));
  assert.equal(response.ok, true, `${file} request failed`);
}

const manifestResponse = await request(withRevision("/data/generated/manifest.json"));
assert.equal(manifestResponse.ok, true, `manifest request failed: ${manifestResponse.status}`);
const manifest = await manifestResponse.json();
const expectedMaster = JSON.parse(await readFile(new URL("../data/generated/manifest.json", import.meta.url), "utf8"));
assert.match(String(manifest.source_commit || ""), /^[0-9a-f]{40}$/);
assert.equal(manifest.source_commit, expectedMaster.source_commit, "production serves the wrong upstream Master commit");
assert.match(String(manifest.master_version || ""), /^[0-9a-f]{64}$/);
assert.equal(manifest.master_version, expectedMaster.master_version, "production serves the wrong Master version");
assert.ok(Number(manifest.card_count) >= 6, "manifest card count is invalid");
assert.ok(Number(manifest.music_count) > 0, "manifest music count is invalid");

// Read every content-addressed payload, even when the current sample deck never opens a board.
const publicFiles = manifest.public_assets?.files ?? {};
for (const key of ["characters.json", "chart-index.json", "exact-runtime-index.json", "live-score-rules.json",
  "master_refs.json", "music-search.json", "boards.json", "memory-bonuses.json",
  ...["ko", "ja", "en"].flatMap(lang => [`i18n/${lang}.json`, `i18n/boards/${lang}.json`])]) {
  assert.ok(publicFiles[key], `Missing hash path: ${key}`);
}
for (const [logical, file] of Object.entries(publicFiles)) {
  if (["cards.json", "music.json"].includes(logical)) continue;
  assert.match(file, /^runtime\/[\w-]+\.[0-9a-f]{64}\.json$/);
  const response = await request(withRevision(`/data/generated/${file}`));
  assert.ok(response.ok, `Missing public resource: ${logical}`);
  const bytes = Buffer.from(await response.arrayBuffer());
  assert.equal(createHash("sha256").update(bytes).digest("hex"), file.split(".").at(-2), logical);
  JSON.parse(bytes);
}
console.log(`[production-smoke] Checking all ${Object.keys(publicFiles).length} hashed resources`);
// Exercise the same content-addressed resources the live app reads.
for (const name of ["cards", "music"]) {
  const file = manifest.public_assets?.files?.[`${name}.json`];
  assert.match(file || "", /^runtime\/[\w-]+\.[0-9a-f]{64}\.json$/);
  const response = await request(withRevision(`/data/generated/${file}`));
  assert.ok(response.ok, `Missing public resource: ${file}`);
  const bytes = Buffer.from(await response.arrayBuffer());
  assert.equal(createHash("sha256").update(bytes).digest("hex"), file.split(".").at(-2));
  const payload = JSON.parse(bytes);
  const rows = name === "cards" ? decodeCards(payload) : payload;
  const expected = JSON.parse(await readFile(new URL(`../data/generated/${name}.json`, import.meta.url), "utf8"));
  assert.deepEqual(rows.map(row => row.id), expected.map(row => row.id));
  if (name === "cards") {
    const latest = expected.filter(card => Number(card.rarity) >= 4)
      .sort((a, b) => b.order - a.order).slice(0, 4);
    for (const card of latest) portraitIds.add(card.id);
  }
}

const dataResponse = await request(withRevision("/js/data.js"));
assert.equal(dataResponse.ok, true, `data.js request failed: ${dataResponse.status}`);
const dataJs = await dataResponse.text();
for (const path of ["manifest.json", "cards.json", "characters.json", "music.json", "music-search.json", "master_refs.json"]) {
  assert.ok(dataJs.includes(path), `production data.js lost ${path}`);
}
assert.ok(!dataJs.includes("manifest.js?v="), "production data.js contains corrupted manifest.js URL");
assert.ok(!dataJs.includes("cards.js?v="), "production data.js contains corrupted cards.js URL");

const musicSearchResponse = await request(withRevision("/data/generated/music-search.json"));
assert.equal(musicSearchResponse.ok, true, `music-search request failed: ${musicSearchResponse.status}`);
const musicSearch = await musicSearchResponse.json();
assert.equal(Number(musicSearch.music_count), Number(manifest.music_count), "music-search count does not match manifest");
assert.equal(Object.keys(musicSearch.items ?? {}).length, Number(musicSearch.music_count), "music-search item count is invalid");

const cardsResponse = await request(withRevision("/js/ui/cards.js"));
assert.equal(cardsResponse.ok, true, `cards.js request failed: ${cardsResponse.status}`);
const cardsJs = await cardsResponse.text();
assert.ok(cardsJs.includes("dataset.cardAssetRevision"), "card portrait revision hook missing in production");

const changed = new Set(productionChanges().portraits);
const sample = [...portraitIds].map(id => `assets/cards/${id}.webp`);
for (const path of new Set([...changed, ...sample])) {
  const id = path.split("/").at(-1).slice(0, -5);
  let expected;
  try {
    expected = await readFile(new URL(`../${path}`, import.meta.url));
  } catch (error) {
    if (changed.has(path) || error.code !== "ENOENT" || id === "card-00010-5-uniq-0069-00") throw error;
    console.log(`[production-art] pending portrait sync: ${id}`);
    continue;
  }
  const response = await request(withRevision(`/${path}`));
  assert.ok(response.ok, `portrait request failed: ${id} HTTP ${response.status}`);
  const portrait = Buffer.from(await response.arrayBuffer());
  assert.ok(portrait.length > 12);
  assert.equal(portrait.subarray(0, 4).toString("ascii"), "RIFF");
  assert.equal(portrait.subarray(8, 12).toString("ascii"), "WEBP");
  assert.ok(portrait.equals(expected), `production portrait differs from checkout: ${id}`);
  console.log(`[production-art] ${id} · ${portrait.length} bytes verified`);
}

console.log(`[production-smoke] OK ${base.origin} · ${deploymentSha.slice(0, 12)} · cards=${manifest.card_count} songs=${manifest.music_count}`);
