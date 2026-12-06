import assert from "node:assert/strict";
import fs from "node:fs";
import { expectedSupportedMaximum } from "../js/chart-score.js";
import { prepareScoreCards } from "../js/card-prepare.js";
import { evaluateDeck, prepareDeckComposition } from "../js/score.js";

const events = [
  { cardId: "provider", scoreUpPct: 95, probability: 0.5, activeSupportPct: 10 },
  { cardId: "other", scoreUpPct: 120, probability: 0.5 },
];
// Equally likely outcomes: neither, provider alone, other alone, both.
assert.equal(expectedSupportedMaximum(events), (0 + 104.5 + 120 + 132) / 4);
assert.equal(expectedSupportedMaximum(events.map(row => ({ ...row, probability: 1 }))), 132);
assert.equal(expectedSupportedMaximum([{ ...events[0], probability: 0 }, events[1]]), 60);

const read = name => JSON.parse(fs.readFileSync(new URL(`../data/generated/${name}.json`, import.meta.url)));
const ids = ["card-00030-5-uniq-0125-00", "card-00037-5-uniq-0124-00"];
const cards = read("cards").filter(card => ids.includes(card.id));
if (cards.length) {
  assert.equal(cards.length, 2, "partial SnowZnow cohort");
  const chars = new Map(read("characters").map(ch => [ch.id, ch]));
  const masterRefs = read("master_refs");
  const chart = { id: "test", playing_seconds: 60, _chart: { fullComboNoteCount: 3 } };
  const timed = { ...chart, _chart: { ...chart._chart, metadata: { notes: [["tap",28], ["tap",30], ["tap",37]],
    skills: Array.from({length:5}, (_,i) => ({slot:i+1,time:i+1,combo:0})), fever:null } } };
  for (const potential of [0, 5]) {
    const settings = Object.fromEntries(ids.map(id => [id, { level: 1, potential }]));
    const prepared = prepareScoreCards(cards, chars, settings, { masterRefs });
    const [lamy, koyori] = ids.map(id => prepared.get(id));
    const lv2 = potential === 5;
    assert.equal(koyori.active.baseScoreUp, lv2 ? 110 : 95);
    assert.equal(koyori.active.conditionalScoreUp, koyori.active.baseScoreUp);
    assert.equal(koyori.active.conditionalActiveSupport, lv2 ? 15 : 10);
    assert.equal(lamy.active.conditionalScoreUp, lv2 ? 125 : 105);
    const neutral = Array.from({length:5}, (_,i) => ({
      ...koyori, id: "m"+i, characterId: "m"+i, attribute: 3,
      groupings: new Set([i < 2 ? "grp-gen_5" : "other"]), passive: null,
      stats: {p:1000,t:1000,s:1000}, active:{...koyori.active, probability:0, conditionalActiveSupport:0},
      special:{support:0,activationRateUp:0,duration:0},
    }));
    assert.equal(prepareDeckComposition({leader:lamy,members:neutral}).leaderPower, 3000);
    const moreEligible = neutral.map((m,i) => i === 2 ? {...m, groupings:new Set(["grp-gen_5"]), stats:{p:3000,t:1000,s:1000}} : m);
    assert.equal(prepareDeckComposition({leader:lamy,members:moreEligible}).leaderPower, 4000);
    const belowFour = neutral.map((m,i) => i < 2 ? {...m,attribute:1} : m);
    assert.equal(prepareDeckComposition({leader:lamy,members:belowFour}).leaderPower, 0);
    const plainLeader = { ...lamy, id:"L", characterId:"L", groupings:new Set(),
      leader:{primaryCondition:[],additionalCondition:[],primaryEffects:{},additionalEffects:{}} };
    for (const member of [lamy,koyori]) {
      const members = [member,...neutral.slice(1)];
      for (const expected of [false,true]) {
        const leader = {...plainLeader, groupings: expected ? member.groupings : new Set(["unrelated"])};
        const result = prepareDeckComposition({leader,members});
        assert.equal(result.passive.activeStates.find(x=>x.cardId===member.id).active, expected);
      }
    }
    const team = [koyori,...neutral.slice(1)];
    const enabled = team.map((m,i)=>i === 1 ? {...m,groupings:new Set(["grp-holox"])} : m);
    for (const music of [null, chart, timed]) {
      const calc = members => evaluateDeck({leader:plainLeader,members,music});
      const before = calc(team), after = calc(enabled);
      assert.ok(after.unitScore > before.unitScore);
      if (music) {
        assert.ok(after.songProjection.averageScore > before.songProjection.averageScore);
        assert.ok(after.songProjection.maxScore > before.songProjection.maxScore);
      }
    }
  }
}
console.log("SnowZnow scoring: correlated support rolls and current Master cohort checked");
