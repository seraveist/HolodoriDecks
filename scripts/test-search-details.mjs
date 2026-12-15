import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { prepareScoreCards } from "../js/card-prepare.js";
import { evaluateDeck } from "../js/score.js";

const read = name => JSON.parse(readFileSync(new URL(`../data/generated/${name}.json`, import.meta.url)));
const cards = read("cards");
const prepared = prepareScoreCards(cards, new Map(read("characters").map(c => [c.id, c])), {},
  { masterRefs: read("master_refs") });
const chosen = ["00031-0105", "00030-0089", "00018-0004", "03008-0040", "04013-0123", "04015-0054"]
  .map(id => prepared.get(`card-${id.replace("-", "-5-uniq-")}-00`));
const permutations = xs => xs.length < 2 ? [xs] : xs.flatMap((x, i) =>
  permutations(xs.filter((_, j) => i !== j)).map(tail => [x, ...tail]));
const metrics = score => [score.rankingScore, score.potentialRankingScore, score.unitScore,
  score.potentialUnitScore, score.overallPower, score.songProjection.skillRatio, score.songProjection.maxSkillRatio];
let count = 0;
for (const [id, difficulty] of [["m9999", "EASY"], ["m0350", "EXPERT"]]) {
  const music = { ...read("music").find(s => s.id === id), _scoreRules: read("live-score-rules"),
    _chart: { ...read("chart-index").charts[`${id}:${difficulty}`], metadata: read(`charts/${id}-${difficulty}`) } };
  for (const playMode of ["auto", "manual"]) for (const evaluationTarget of ["score", "potential"]) {
    for (const members of permutations(chosen.slice(1))) {
      const payload = { leader: chosen[0], members, music, difficulty, playMode, evaluationTarget };
      const full = evaluateDeck(payload);
      const fast = evaluateDeck({ ...payload, includeTimelineDetails: false });
      assert.deepEqual(metrics(fast), metrics(full));
      const field = evaluationTarget === "score" ? "expected" : "maximum";
      assert.equal(full.songProjection[field].details.length, 5);
      assert.deepEqual(fast.songProjection[field].details, []);
      count++;
    }
  }
}
console.log(`Search scoring: ${count} orders preserve scores without timeline details`);
