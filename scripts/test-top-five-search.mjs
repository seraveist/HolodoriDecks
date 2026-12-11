import assert from "node:assert/strict";
import fs from "node:fs";
import { prepareScoreCards } from "../js/card-prepare.js";
import { runOptimization } from "../js/optimizer-core.js";

const read = path => JSON.parse(fs.readFileSync(new URL("../" + path, import.meta.url)));
const generated = name => read("data/generated/" + name + ".json");
const cards = generated("cards").filter(c => [4, 5].includes(c.rarity));
const characters = new Map(generated("characters").map(c => [c.id, c]));
const preparedCards = prepareScoreCards(cards, characters, {}, { masterRefs: generated("master_refs") });
const fixture = read("tests/fixtures/top-five-search.json");
const chart = generated("chart-index").charts["m9999:EASY"];
const song = { ...generated("music").find(s => s.id === "m9999"), _scoreRules: generated("live-score-rules") };
const exactMusic = { ...song, _chart: { ...chart, metadata: generated("charts/m9999-EASY") } };
const searchMusic = { ...song, _chart: { ...chart, metadata: null } };

for (const [type, { owned, top }] of Object.entries(fixture)) {
  // These historical scores exclude account-wide growth.
  const result = runOptimization({ preparedCards, ownedCardIds: owned, difficulty: "EASY",
    accountBonuses: { memberEnhancementPermyriad: 0 },
    ...(type === "song" ? { exactMusic, searchMusic } : {}) });
  assert.equal(result.searchComplete, true);
  assert.deepEqual(result.results.map(r => [r.rankingValue, r.members]), top.map(r => [r.score, r.slots.map(i => owned[i])]));
}
const progress = [];
const large = runOptimization({ preparedCards, ownedCardIds: cards.map(c => c.id) },
  { deadline: 0, onProgress: r => progress.push(r) });
assert.equal(large.searchComplete, false);
assert.ok(large.estimatedCases > 120_000);
assert.equal(large.results.length, 5);
assert.ok(progress.some(r => r.results.length === 5));
console.log("TOP 5: exhaustive unit/song rank and ordered cards, full collection interrupted with usable results");
