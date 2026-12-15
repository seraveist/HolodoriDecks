import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { prepareScoreCards } from "../js/card-prepare.js";
import { evaluateDeck, evaluateUnitScore } from "../js/score.js";
import { createSearchUpperBound } from "../js/search-upper-bound.js";

const read = name => JSON.parse(readFileSync(new URL("../data/generated/" + name + ".json", import.meta.url)));
const cards = read("cards").filter(card => [4, 5].includes(Number(card.rarity)));
const characters = new Map(read("characters").map(card => [card.id, card]));
const masterRefs = read("master_refs");
const song = { ...read("music").find(row => row.id === "m9999"), _scoreRules: read("live-score-rules"),
  _chart: { ...read("chart-index").charts["m9999:EASY"], metadata: read("charts/m9999-EASY") } };
function* permutations(values) {
  if (values.length < 2) { yield values; return; }
  for (let i = 0; i < values.length; i++) {
    for (const rest of permutations([...values.slice(0, i), ...values.slice(i + 1)])) yield [values[i], ...rest];
  }
}
let seed = 20261215;
const random = size => ((seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) % size);
let checked = 0, orders = 0;
for (let sample = 0; sample < 48; sample++) {
  const selected = [], used = new Set();
  while (selected.length < 9) {
    const card = cards[random(cards.length)];
    if (used.has(card.character_id)) continue;
    used.add(card.character_id);
    selected.push(card);
  }
  const settings = Object.fromEntries(selected.map(card => [card.id,
    { level: [20, 40, 60, 80][random(4)], potential: random(6) }]));
  const prepared = prepareScoreCards(selected, characters, settings, { levelMode: "current", masterRefs });
  const [leader, ...pool] = selected.map(card => prepared.get(card.id));
  const members = pool.slice(0, 5), fixed = sample % 2 ? members.slice(0, 2) : [];
  const free = pool.filter(card => !fixed.includes(card));
  const accountBonuses = { memberEnhancementPermyriad: sample % 3 * 450, memoryPct: sample % 4 * 3,
    leaderBoardSupportPct: sample % 5 * 5, boardScoreBonusPct: sample % 4, directScorePct: sample % 3,
    memberBoards: Object.fromEntries(pool.map(card => [card.characterId, {
      activationRatePct: sample % 4 * 20, activationFrequencyPct: sample % 3 * 10,
      flat: { p: sample * 3, t: sample * 7, s: sample },
      percent: { p: sample % 5, t: sample % 3, s: sample % 7 },
    }])) };
  const exactMusic = sample < 32 ? null : sample % 2 ? song : { ...song, _chart: { ...song._chart, metadata: null } };
  const options = { accountBonuses, exactMusic, difficulty: "EASY", playMode: sample % 2 ? "manual" : "auto" };
  const maxima = { score: -Infinity, potential: -Infinity };
  for (const order of permutations(members)) {
    const score = evaluateDeck({ leader, members: order, music: exactMusic, ...options, includeTimelineDetails: false });
    const numeric = evaluateUnitScore({ leader, members: order, accountBonuses });
    assert.equal(numeric.unitScore, score.unitScore);
    assert.equal(numeric.potentialUnitScore, score.potentialUnitScore);
    maxima.score = Math.max(maxima.score, score.rankingScore);
    maxima.potential = Math.max(maxima.potential, score.potentialRankingScore);
    orders++;
  }
  for (const simulationTarget of ["score", "potential"]) {
    const bound = createSearchUpperBound(leader, free, fixed, { ...options, simulationTarget });
    for (let size = 0; size <= 5 - fixed.length; size++) {
      const upper = bound([...fixed, ...free.slice(0, size)], size);
      assert.ok(upper >= maxima[simulationTarget],
        "Unsafe upper bound sample=" + sample + " target=" + simulationTarget + " depth=" + size
          + " upper=" + upper + " exact=" + maxima[simulationTarget]);
      checked++;
    }
  }
}

const prepared = prepareScoreCards(cards, characters, {}, { levelMode: "max", masterRefs });
const unique = [...new Map([...prepared.values()].map(card => [card.characterId, card])).values()].slice(0, 6);
const leader = { ...unique[0], leader: { primaryCondition: [], additionalCondition: [],
  primaryEffects: { p: 0, t: 0, s: 0, support: 0 }, additionalEffects: { p: 0, t: 0, s: 0, support: 0 } } };
const members = unique.slice(1).map(card => ({ ...card, stats: { p: 1000, t: 1000, s: 1000 }, passive: null,
  active: { ...card.active, interval: 20, duration: 19, probability: 0.2, baseScoreUp: 40, conditionalScoreUp: 40,
    conditionalActiveSupport: 0, condition: null, activationCondition: null },
  special: { ...card.special, support: 0, conditionalSupport: 0, duration: 0, activationRateUp: 1000, condition: null } }));
const actual = evaluateDeck({ leader, members });
assert.equal(actual.potentialUnitScore, actual.unitScore, "Potential retains the expected-score floor");
const options = { simulationTarget: "potential" };
assert.ok(createSearchUpperBound(leader, members, [], options)([], 0) >= actual.potentialUnitScore);
const future = [{ ...members[0], passive: { effect: { kind: "future-effect", value: 100, target: { kind: "all", count: 5 } } } }, ...members.slice(1)];
assert.equal(createSearchUpperBound(leader, future, [], options)([], 0), Infinity);
const tied = members.map((card, index) => ({ ...card,
  stats: { p: 1000 + index * 200, t: 1800 - index * 200, s: 1000 },
  special: { ...card.special, activationRateUp: 0 } }));
tied[0] = { ...tied[0], passive: { effect: { kind: "stat", stat: "p", value: 75, target: { kind: "all", count: 2 } } } };
const upper = createSearchUpperBound(leader, tied, [], { simulationTarget: "score" })([], 0);
for (const order of permutations(tied)) assert.ok(upper >= evaluateDeck({ leader, members: order }).unitScore);
console.log("Search upper bounds: " + checked + " partial bounds / " + orders
  + " exact orders; numeric parity, potential floor, unknown effect and capped-target ties: OK");
