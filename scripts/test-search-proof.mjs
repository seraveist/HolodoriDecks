import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { prepareScoreCards } from "../js/card-prepare.js";
import { runOptimization } from "../js/optimizer-core.js";

const read = name => JSON.parse(readFileSync(new URL("../data/generated/" + name + ".json", import.meta.url)));
const cards = read("cards");
const preparedCards = prepareScoreCards(cards, new Map(read("characters").map(card => [card.id, card])), {},
  { levelMode: "max", masterRefs: read("master_refs") });
const owned = [...new Map(cards.filter(card => Number(card.rarity) === 5)
  .map(card => [card.character_id, card])).values()].slice(0, 8).map(card => card.id);
const song = { ...read("music").find(row => row.id === "m9999"), _scoreRules: read("live-score-rules"),
  _chart: { ...read("chart-index").charts["m9999:EASY"], metadata: read("charts/m9999-EASY") } };
const common = { preparedCards, ownedCardIds: owned, currentMembers: [owned[0], null, null, null, null, null],
  lockedSlots: [true, false, false, false, false, false], accountBonuses: { memberEnhancementPermyriad: 0 },
  difficulty: "EASY" };
const rows = result => result.results.map(row => [row.rankingValue, row.members]);
for (const exactMusic of [null, song]) for (const simulationTarget of ["score", "potential"]) {
  const payload = { ...common, exactMusic, searchMusic: exactMusic, simulationTarget };
  const expected = runOptimization(payload);
  const progress = [];
  const proof = runOptimization(payload, { maxExactCases: 0, initialSearchMs: 0, onProgress: row => progress.push(row) });
  assert.equal(proof.searchComplete, true);
  assert.equal(proof.optimality.certified, true);
  assert.equal(proof.optimality.remainingUpperBound, null);
  assert.ok(proof.optimality.nodes > 0);
  assert.deepEqual(rows(proof), rows(expected), "Whole-space verification must match exhaustive TOP5 and tie-breaks");
  assert.ok(progress.some(row => !row.searchComplete && !row.optimality.certified));
}
// Exercise multiple leaders and fixed member inclusion independently of warm starts.
const flexible = { ...common, currentMembers: [null, owned[1], null, null, null, null],
  lockedSlots: [false, true, false, false, false, false] };
assert.deepEqual(rows(runOptimization(flexible, { maxExactCases: 0, initialSearchMs: 0 })), rows(runOptimization(flexible)));
const interrupted = runOptimization(common, { maxExactCases: 0, initialSearchMs: 0, verificationNodeLimit: 1 });
assert.equal(interrupted.searchComplete, false);
assert.equal(interrupted.optimality.certified, false);
assert.equal(interrupted.results.length, 5);

const ordinary = runOptimization(common);
const withThreeStars = runOptimization({ ...common,
  ownedCardIds: [...owned, ...cards.filter(card => Number(card.rarity) === 3).map(card => card.id)] });
assert.equal(withThreeStars.estimatedCases, ordinary.estimatedCases);
assert.deepEqual(rows(withThreeStars), rows(ordinary));
const threeStar = cards.find(card => Number(card.rarity) === 3);
assert.ok(threeStar);
assert.equal(runOptimization({ ...common, ownedCardIds: [...owned, threeStar.id],
  currentMembers: [threeStar.id, null, null, null, null, null] }).ok, false);
console.log("Search proof: unit/song expected/potential exhaustive parity, fixed members, cancellation and 4/5-star scope: OK");
