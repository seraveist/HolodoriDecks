import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { prepareScoreCards } from "../js/card-prepare.js";
import { runOptimization } from "../js/optimizer-core.js";
import { forEachCombination } from "../js/recommend.js";
import { evaluateDeck } from "../js/score.js";
import { optimizeRecommendationOrders } from "../js/order.js";

const read = name => JSON.parse(readFileSync(new URL(`../data/generated/${name}.json`, import.meta.url)));
const cards = read("cards").filter(c => c.rarity >= 4);
const preparedCards = prepareScoreCards(cards, new Map(read("characters").map(c => [c.id, c])), {},
  { masterRefs: read("master_refs") });
const song = { ...read("music").find(s => s.id === "m9999"), _scoreRules: read("live-score-rules"),
  _chart: { ...read("chart-index").charts["m9999:EASY"], metadata: read("charts/m9999-EASY") } };
const common = { preparedCards, ownedCardIds: cards.slice(0, 17).map(c => c.id),
  accountBonuses: { memberEnhancementPermyriad: 0 }, difficulty: "EASY" };

// A future catalog larger than the numeric encoding limit must not alias decks.
const locked = cards.slice(0, 6).map(c => c.id);
const small = { ...common, ownedCardIds: locked, currentMembers: locked, lockedSlots: Array(6).fill(true) };
const expanded = new Map(locked.map(id => [id, preparedCards.get(id)]));
for (let i = 0; i < 500; i++) {
  const card = { ...preparedCards.get(locked[0]), id: `future-${i}` };
  expanded.set(card.id, card);
}
const numeric = runOptimization(small);
const strings = runOptimization({ ...small, preparedCards: expanded, ownedCardIds: [...expanded.keys()] });
assert.equal(strings.searchComplete, true);
assert.deepEqual(strings.results.map(r => [r.rankingValue, r.members]), numeric.results.map(r => [r.rankingValue, r.members]));

let visited = 0;
assert.equal(forEachCombination([...preparedCards.values()].slice(0, 17), 5,
  () => ++visited < 3), 3, "Cancellation must stop recursive enumeration itself");

// A clock advanced by checks makes deadline tests independent of machine speed.
const originalNow = Object.getOwnPropertyDescriptor(performance, "now");
try {
  for (const exactMusic of [null, song]) {
    for (const maxExactCases of [0, Infinity]) {
      let ticks = 0;
      Object.defineProperty(performance, "now", { configurable: true, value: () => ticks++ });
      const progress = [];
      const result = runOptimization({ ...common, exactMusic, searchMusic: exactMusic },
        { deadline: 250, maxExactCases, onProgress: row => progress.push(row) });
      assert.equal(result.ok, true);
      assert.equal(result.results.length, 5);
      assert.equal(result.searchComplete, false);
      assert.ok(ticks < 350, `Deadline checks kept running after expiration: ${ticks}`);
      assert.ok(progress.length && progress[0].results.length === 5);
      for (const row of result.results) {
        assert.equal(new Set(row.members.map(id => preparedCards.get(id).characterId)).size, 6);
        const score = evaluateDeck({ leader: preparedCards.get(row.members[0]),
          members: row.members.slice(1).map(id => preparedCards.get(id)), music: exactMusic,
          accountBonuses: common.accountBonuses, difficulty: "EASY" });
        assert.equal(row.rankingValue, score.rankingScore);
        assert.equal(row.score.diagnostics.length, 5);
      }
    }
  }
  let ticks = 0;
  Object.defineProperty(performance, "now", { configurable: true, value: () => ticks++ });
  const result = optimizeRecommendationOrders({ preparedCards,
    recommendation: { ok: true, results: [{ members: cards.slice(0, 6).map(c => c.id), rankingValue: 0 }] },
    music: song, deadline: 12 });
  assert.ok(result.orderOptimization.evaluatedCount > 0 && result.orderOptimization.evaluatedCount < 120);
  assert.equal(result.orderOptimization.mode, "partial");
  assert.deepEqual(result.orderOptimization.completed, []);
} finally {
  if (originalNow) Object.defineProperty(performance, "now", originalNow);
  else delete performance.now;
}

const started = performance.now();
let first;
const short = runOptimization(common, { deadline: started + 100,
  onProgress: () => { first ??= performance.now() - started; } });
assert.ok(first < 1000, `Initial result took ${first} ms`);
assert.ok(performance.now() - started < 1500, "100 ms budget regressed to multi-second exhaustive work");
assert.equal(short.searchComplete, false);
console.log(`Search budget: recursive cancellation, partial orders, both search paths; 100 ms request returned in ${Math.round(performance.now() - started)} ms`);
