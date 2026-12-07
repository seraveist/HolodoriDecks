import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { prepareScoreCards } from "../js/card-prepare.js";
import { recheckFinalists } from "../js/finalist-exchanges.js";
import { compositionKey, dedupeRecommendationResults, optimizeRecommendationOrders } from "../js/order.js";
import { deckSearchSpace } from "../js/recommend.js";
import { evaluateDeck } from "../js/score.js";
import { prepareLeaderPools } from "../js/search-candidates.js";

const read = name => JSON.parse(readFileSync(new URL("../data/generated/" + name + ".json", import.meta.url)));
const leaders = [
  "card-00014-5-uniq-0075-00", "card-00039-5-uniq-0032-00", "card-03003-5-uniq-0035-00",
  "card-03007-5-uniq-0100-00", "card-06003-5-uniq-0091-00",
];
const high = ["card-00027-5-uniq-0092-00", "card-00018-5-uniq-0004-00", "card-03008-5-uniq-0040-00",
  "card-04013-5-uniq-0123-00", "card-04015-5-uniq-0054-00"];
const low = ["card-00030-5-uniq-0089-00", "card-00031-5-uniq-0105-00", high[1], high[3], high[4]];
const ownedCardIds = [...new Set([...leaders, ...high, ...low])];
const preparedCards = prepareScoreCards(read("cards").filter(c => ownedCardIds.includes(c.id)),
  new Map(read("characters").map(c => [c.id, c])), {}, { masterRefs: read("master_refs") });
const exactMusic = { ...read("music").find(s => s.id === "m9999"), _scoreRules: read("live-score-rules"),
  _chart: { ...read("chart-index").charts["m9999:EASY"], metadata: read("charts/m9999-EASY") } };
const options = { preparedCards, ownedCardIds, exactMusic, difficulty: "EASY", playMode: "auto", simulationTarget: "score",
  separateRole: true, currentMembers: Array(6).fill(null), lockedSlots: Array(6).fill(false) };

function check(seed, config, expired = () => false) {
  const space = deckSearchSpace(config);
  const exact = members => optimizeRecommendationOrders({ ...config, music: exactMusic,
    recommendation: { ok: true, results: [{ members, rankingValue: 0 }] } }).results[0];
  let best = dedupeRecommendationResults(seed.map(exact));
  const verified = new Set(best.map(compositionKey));
  recheckFinalists({ states: prepareLeaderPools(space, config), space, preparedCards, verified, getBest: () => best,
    expired, tryAlternateOrders: true,
    scoreOrder: (leader, members) => evaluateDeck({ ...config, leader, members, music: exactMusic,
      evaluationTarget: "score" }).rankingScore,
    confirm(row) {
      verified.add(compositionKey(row));
      best = dedupeRecommendationResults([...best, exact(row.members)]).slice(0, seed.length);
    },
  });
  return best.map(row => [row.rankingValue, row.members]);
}

// These are the five exact finalists before the missing leader exchanges.
const seed = [[leaders[0], ...high], [leaders[2], ...high],
  ...[leaders[0], leaders[2], leaders[3]].map(l => [l, ...low])];
assert.deepEqual(check(seed, options), leaders.map(l => [36788, [l, ...high]]));
assert.deepEqual(check(seed, options, () => true).map(([score]) => score), [36788, 36788, 36763, 36763, 36763]);

// With five preset cards, only the single open member may change. Force
// a weaker starting member so that a leader-only pass cannot solve the case.
const locked = [leaders[0], ...high.slice(0, 4), null];
const memberCase = { ...options, ownedCardIds: [leaders[0], ...high, low[0]],
  currentMembers: locked, lockedSlots: locked.map(Boolean) };
assert.deepEqual(check([[...locked.slice(0, 5), low[0]]], memberCase), [[36788, [leaders[0], ...high]]]);
console.log("Final TOP 5: three missing leaders, fixed members, one-slot improvement and deadline fallback passed");
