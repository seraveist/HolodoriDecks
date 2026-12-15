// Independent traversal: no candidate pools, order bounds, or reference-chart comparator.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { prepareScoreCards } from "../js/card-prepare.js";
import { evaluateDeck, prepareScoringAccount } from "../js/score.js";
import { runOptimization } from "../js/optimizer-core.js";

const read = name => JSON.parse(readFileSync(new URL(`../data/generated/${name}.json`, import.meta.url)));
const cards = read("cards").filter(c => c.rarity >= 4);
const characters = new Map(read("characters").map(c => [c.id, c]));
const masterRefs = read("master_refs");
const witness = ["00001-0000", "00002-0001", "00013-0002", "00018-0004", "00004-0005", "00005-0006", "00007-0008"]
  .map(id => `card-${id.replace("-", "-5-uniq-")}-00`);
const chart = { ...read("music").find(m => m.id === "m9999"), _scoreRules: read("live-score-rules"),
  _chart: { ...read("chart-index").charts["m9999:EASY"], metadata: read("charts/m9999-EASY") } };
const key = ids => [ids[0], ...ids.slice(1).sort()].join("/");
const permutations = xs => xs.length < 2 ? [xs] : xs.flatMap((x, i) =>
  permutations(xs.filter((_, j) => i !== j)).map(tail => [x, ...tail]));
const orders = permutations([0, 1, 2, 3, 4]);
let count = 0, evaluated = 0;

function check(ids, { simulationTarget = "score", playMode = "auto", song = false,
  profiles = {}, levelMode = "current", accountBonuses = null } = {}) {
  const preparedCards = prepareScoreCards(cards, characters, profiles, { masterRefs, levelMode });
  const owned = ids.map(id => preparedCards.get(id));
  const music = song ? chart : null;
  const payload = { preparedCards, ownedCardIds: [...ids, ids[0]], accountBonuses,
    simulationTarget, exactMusic: music, searchMusic: music, difficulty: "EASY", playMode,
    currentMembers: [ids[0], null, null, null, null, null], lockedSlots: [song, false, false, false, false, false] };
  const result = runOptimization(payload);
  assert.ok(result.searchComplete);
  // Use raw Master rows instead of the prepared-card fields or the worker's sum.
  const rate = owned.reduce((sum, c) => sum + Number(c.raw.growth.levels.find(
    row => Number(row.level) === c.profile.level).liveDeckPowerPermyriadUp ?? 0), 0);
  const bonuses = { memberEnhancementPermyriad: rate, ...accountBonuses };
  const best = new Map();
  for (const leader of song ? owned.slice(0, 1) : owned) {
    const pool = owned.filter(c => c !== leader);
    const scoringAccount = prepareScoringAccount(bonuses, leader, music);
    // Seven distinct characters, one leader, one exclusion, five ordered members.
    for (const excluded of pool) {
      const body = pool.filter(c => c !== excluded);
      const id = key([leader.id, ...body.map(c => c.id)]);
      for (const order of orders) {
        const score = evaluateDeck({ leader, members: order.map(i => body[i]), scoringAccount,
          music, difficulty: "EASY", playMode, evaluationTarget: simulationTarget });
        const value = simulationTarget === "score" ? score.rankingScore : score.potentialRankingScore;
        best.set(id, Math.max(best.get(id) ?? 0, value));
        evaluated++;
      }
    }
  }
  const expected = [...best.values()].sort((a, b) => b - a).slice(0, 5);
  assert.equal(best.size, result.estimatedCases);
  assert.equal(new Set(result.results.map(r => key(r.members))).size, 5);
  assert.deepEqual(result.results.map(r => r.rankingValue), expected, `case ${count + 1}`);
  for (const row of result.results) assert.equal(row.rankingValue, best.get(key(row.members)));
  // Exercise the candidate pipeline as well as the small exhaustive branch.
  const hybrid = runOptimization(payload, { maxExactCases: 0 });
  assert.deepEqual(hybrid.results.map(r => r.rankingValue), expected, `hybrid case ${count + 1}`);
  for (const row of hybrid.results) assert.equal(row.rankingValue, best.get(key(row.members)));
  count++;
  return result.results;
}

const missing = check(witness, { accountBonuses: { memberEnhancementPermyriad: 0 } });
assert.deepEqual(missing.map(r => r.rankingValue), [874767, 852407, 850346, 847133, 831931]);
assert.equal(key(missing[4].members), key(witness.slice(0, 6)));
const enhanced = check(witness);
assert.ok(enhanced.every(r => r.score.detail.power.enhancement > 0));
if (process.argv.includes("--full")) {
  let state = 20261212;
  const next = n => { state = (Math.imul(1664525, state) + 1013904223) >>> 0; return Math.floor(state * n / 2 ** 32); };
  const pool = cards.slice().sort((a, b) => a.id.localeCompare(b.id));
  for (let i = 0; i < 47; i++) {
    const selected = new Map();
    while (selected.size < 7) {
      const card = pool[next(pool.length)];
      selected.set(card.character_id, card.id);
    }
    const ids = [...selected.values()];
    const profiles = Object.fromEntries(ids.map(id => [id, {
      level: [19, 20, 40, 55, 70, 80][next(6)], potential: next(6),
    }]));
    check(ids, { profiles, levelMode: i % 3 ? "current" : "max", simulationTarget: i % 2 ? "score" : "potential",
      song: i >= 31, playMode: i % 4 < 2 ? "auto" : "manual", accountBonuses: { memoryPct: i % 5 } });
  }
}
console.log(`TOP 5: ${count} inventories through both search paths, ${evaluated} exhaustive orders including the missing fifth composition`);
