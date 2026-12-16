import { prepareScoringAccount, UNIT_SCORE_K, UNIT_CONTEXT } from "./score.js?v=1.3.3";
import { buildSongContext, songKernel } from "./chart-score.js?v=1.3.3";
import { UNIT_DISPLAY_CONTEXT, UNIT_SPECIAL_PERIOD } from "./unit-score.js?v=1.3.3";

const STATS = ["p", "t", "s"];
const nonnegative = value => Math.max(0, Number(value) || 0);
const ceil10 = value => Math.ceil(value * 10) / 10;
const matches = (card, condition) => condition.kind === "attribute"
  ? card.attribute === condition.value : card.groupings.has(condition.value);
const targets = (card, owner, target) => !target || target.kind === "all"
  || (target.kind === "self" ? card.id === owner.id : matches(card, target));
const topSum = (rows, key, count) => rows.map(row => row[key]).sort((a, b) => b - a)
  .slice(0, count).reduce((sum, value) => sum + value, 0);

// Every relaxation is upwards: independent maxima, optimistic conditions and
// target selection, and all-success song activations. Unknown mechanics disable
// pruning rather than borrowing a heuristic score.
export function createSearchUpperBound(leader, pool, fixed, options) {
  const all = [...fixed, ...pool];
  const indices = new Map(all.map((card, index) => [card.id, index]));
  const account = prepareScoringAccount(options.accountBonuses, leader, options.exactMusic);
  const bonuses = options.exactMusic ? account.song : account.unit;
  const maximize = options.simulationTarget === "potential";
  const leaderGroups = [leader.leader.primaryEffects, leader.leader.additionalEffects];
  let supported = all.every(card => STATS.every(stat => Number.isFinite(card.stats[stat]) && card.stats[stat] >= 0)
    && ["interval", "duration", "probability"].every(key => Number.isFinite(Number(card.active[key]))));
  const effectsByCard = new Map(all.map(card => [card.id, [
    [card.passive?.effect, card.passive?.condition],
    [card.passive?.additionalEffect, card.passive?.additionalCondition],
  ].filter(([effect]) => effect)]));
  const knownTarget = target => !target || (["self", "all", "attribute", "group"].includes(target.kind)
    && (target.count == null || Number.isInteger(target.count) && target.count >= 0));
  for (const effects of effectsByCard.values()) for (const [effect] of effects) {
    if (!["all", "selfAll", "stat", "support", "activationRate"].includes(effect.kind)
      || effect.kind === "stat" && !STATS.includes(effect.stat) || !knownTarget(effect.target)) supported = false;
  }
  for (const group of leaderGroups) for (const effect of group.targeted ?? []) {
    if (!effect.target || !knownTarget(effect.target)) supported = false;
  }

  function possible(condition, chosen, free, need) {
    if (!condition) return true;
    if (condition.kind === "leaderGroup") return leader.groupings?.has(condition.value) ?? false;
    if (!["attribute", "group"].includes(condition.kind)) return true;
    const have = chosen.filter(card => matches(card, condition)).length;
    if (have >= condition.count) return true;
    const available = new Set(free.filter(card => matches(card, condition)).map(card => card.characterId)).size;
    return have + Math.min(need, available) >= condition.count;
  }

  function contribution(owner, recipient, allow = () => true) {
    const rates = [0, 0, 0, 0, 0];
    for (const [effect, condition] of effectsByCard.get(owner.id)) {
      if (!allow(condition) || effect.target?.count === 0 || !targets(recipient, owner, effect.target)) continue;
      const value = nonnegative(effect.value);
      if (effect.kind === "support") rates[3] += value;
      else if (effect.kind === "activationRate") rates[4] += value;
      else STATS.forEach((stat, index) => {
        if (effect.kind !== "stat" || effect.stat === stat) rates[index] += value;
      });
    }
    return rates;
  }

  // At most five future owners can contribute. Suffix tables avoid sorting all
  // remaining owner/recipient pairs at every node. Character duplicates are an
  // intentional relaxation here, never allowed by the actual tree.
  const suffix = all.map(recipient => {
    const table = new Float64Array((pool.length + 1) * 5 * 6);
    const best = Array.from({ length: 5 }, () => []);
    for (let start = pool.length - 1; start >= 0; start--) {
      const rates = contribution(pool[start], recipient);
      for (let stat = 0; stat < 5; stat++) {
        best[stat].push(rates[stat]);
        best[stat].sort((a, b) => b - a);
        best[stat].length = Math.min(5, best[stat].length);
        let sum = 0;
        for (let count = 1; count <= 5; count++) {
          sum += best[stat][count - 1] ?? 0;
          table[(start * 5 + stat) * 6 + count] = sum;
        }
      }
    }
    return table;
  });
  const music = options.exactMusic
    ? buildSongContext(options.exactMusic, options.difficulty, options.exactMusic._chart) : null;
  const ratio = music ? songKernel(music, options.playMode, options.exactMusic._scoreRules)
    / songKernel(UNIT_CONTEXT, "auto", options.exactMusic._scoreRules) : 1;
  const uptimeCache = new Map();
  function uptime(rawInterval, rawDuration) {
    const interval = Math.max(0.001, nonnegative(rawInterval)), duration = nonnegative(rawDuration);
    const key = interval + "/" + duration;
    if (!uptimeCache.has(key)) {
      let enabled = 0;
      for (let time = 1; time <= UNIT_DISPLAY_CONTEXT.duration; time++) {
        if (time >= interval && time - Math.floor((time + 1e-9) / interval) * interval < duration - 1e-9) enabled++;
      }
      uptimeCache.set(key, enabled / UNIT_DISPLAY_CONTEXT.duration);
    }
    return uptimeCache.get(key);
  }
  const timingByCard = new Map(all.map(card => {
    const frequency = bonuses.memberBoards[card.characterId]?.activationFrequencyPct ?? 0;
    return [card.id, { base: uptime(card.active.interval, card.active.duration),
      adjusted: uptime(card.active.interval / (1 + frequency / 100), card.active.duration) }];
  }));

  // Also bound total stat gain per effect, respecting its recipient count.
  // This is much tighter than giving every recipient every capped buff.
  const definitions = new Map(), effectDefinitions = new WeakMap();
  function define(effect) {
    const key = JSON.stringify([effect.kind, effect.stat, effect.value, effect.target]);
    if (!definitions.has(key)) {
      const gains = Float64Array.from(all, card => {
        if (effect.target?.kind !== "self" && !targets(card, leader, effect.target)) return 0;
        return STATS.reduce((sum, stat) => sum + (effect.kind === "stat" && effect.stat !== stat ? 0
          : Math.ceil(card.stats[stat] * nonnegative(effect.value) / 100)), 0);
      });
      definitions.set(key, { gains, count: effect.target?.count ?? 5, self: effect.target?.kind === "self" });
    }
    effectDefinitions.set(effect, definitions.get(key));
  }
  for (const effects of effectsByCard.values()) for (const [effect] of effects) define(effect);
  for (const group of leaderGroups) for (const effect of group.targeted ?? []) define(effect);

  return function upperBound(chosen, start, details) {
    if (!supported) return Infinity;
    const need = 5 - chosen.length;
    const used = new Set(chosen.map(card => card.characterId));
    const free = pool.slice(start).filter(card => !used.has(card.characterId));
    if (new Set(free.map(card => card.characterId)).size < need) return -Infinity;
    const conditions = new Map();
    const allow = condition => {
      if (!conditions.has(condition)) conditions.set(condition, possible(condition, chosen, free, need));
      return conditions.get(condition);
    };
    const primary = leader.leader.primaryCondition.every(allow);
    const additional = primary && leader.leader.additionalCondition.every(allow);
    const groups = [primary && leaderGroups[0], additional && leaderGroups[1]].filter(Boolean);
    const leaderRates = STATS.map(stat => groups.reduce((sum, group) => sum + nonnegative(group[stat]), 0));
    const leaderSupport = groups.reduce((sum, group) => sum + nonnegative(group.support), 0);
    const effectCache = new Map();
    function effectPower(effect, owner) {
      if (["support", "activationRate"].includes(effect.kind) || effect.target?.count === 0) return 0;
      const definition = effectDefinitions.get(effect);
      if (definition.self) return definition.count > 0 ? definition.gains[indices.get(owner.id)] ?? 0 : 0;
      if (!effectCache.has(definition)) {
        const candidates = free.map(card => definition.gains[indices.get(card.id)]).sort((a, b) => b - a).slice(0, need);
        const selected = chosen.map(card => definition.gains[indices.get(card.id)]);
        effectCache.set(definition, [...selected, ...candidates].sort((a, b) => b - a)
          .slice(0, definition.count).reduce((sum, value) => sum + value, 0));
      }
      return effectCache.get(definition);
    }
    const ownerPower = owner => effectsByCard.get(owner.id).reduce((sum, [effect, condition]) =>
      sum + (allow(condition) ? effectPower(effect, owner) : 0), 0);
    const rows = [...chosen, ...free].map(card => {
      const rates = [0, 0, 0, 0, 0];
      for (const owner of chosen) contribution(owner, card, allow).forEach((value, stat) => { rates[stat] += value; });
      rates.forEach((_, stat) => { rates[stat] += suffix[indices.get(card.id)][(start * 5 + stat) * 6 + need]; });
      const targeted = groups.flatMap(group => group.targeted ?? []).reduce((sum, effect) =>
        sum + (effect.target.count !== 0 && targets(card, leader, effect.target) ? nonnegative(effect.value) : 0), 0);
      const board = bonuses.memberBoards[card.characterId];
      let power = 0, basePower = 0, memory = 0;
      STATS.forEach((stat, index) => {
        const base = card.stats[stat];
        const boardGain = Math.ceil(nonnegative(board?.flat?.[stat]) + base * nonnegative(board?.percent?.[stat]) / 100);
        power += base + Math.ceil(base * (leaderRates[index] + targeted) / 100)
          + Math.ceil(base * rates[index] / 100) + boardGain;
        basePower += base + Math.ceil(base * leaderRates[index] / 100) + boardGain;
        memory += Math.ceil(base * bonuses.memoryPct / 100);
      });
      power += Math.ceil(power * bonuses.memberEnhancementPermyriad / 10000) + memory;
      const value = Math.max(nonnegative(card.active.baseScoreUp), allow(card.active.condition)
        ? nonnegative(card.active.conditionalScoreUp) : 0);
      const rawProbability = allow(card.active.activationCondition) ? Math.min(1, nonnegative(card.active.probability)) : 0;
      const probability = maximize ? Number(rawProbability > 0) : Math.ceil(rawProbability * 100) / 100;
      const adjusted = maximize ? probability
        : Math.ceil(Math.min(1, rawProbability * (1 + (nonnegative(board?.activationRatePct) + rates[4]) / 100)) * 100) / 100;
      const supportedValue = ceil10(value * (1 + (leaderSupport + bonuses.leaderBoardSupportPct + rates[3]) / 100));
      const activeSupport = allow(card.active.condition) ? nonnegative(card.active.conditionalActiveSupport) : 0;
      const spSupport = Math.max(nonnegative(card.special.support),
        allow(card.special.condition) ? nonnegative(card.special.conditionalSupport) : 0);
      const spDuration = nonnegative(card.special.duration);
      // Potential Unit score is max(expected, all-success), so retain the
      // expected model's SP-rate contribution even when maximizing.
      const spRate = allow(card.special.condition) ? nonnegative(card.special.activationRateUp) : 0;
      const exposure = timingByCard.get(card.id);
      return { power, basePower, memory, passivePower: ownerPower(card), value: ceil10(value), supportedValue,
        activeSupport, spSupport, spDuration,
        spUnit: Math.ceil(spSupport * spDuration / UNIT_SPECIAL_PERIOD * 100) / 100 + spRate / 20,
        base: ceil10(value) * probability * exposure.base,
        adjusted: supportedValue * adjusted * exposure.adjusted,
        adjustedRaw: ceil10(value) * adjusted * exposure.adjusted };
    });
    const selected = rows.slice(0, chosen.length), candidates = rows.slice(chosen.length);
    const sum = key => selected.reduce((total, row) => total + row[key], 0) + topSum(candidates, key, need);
    const maximum = key => Math.max(0, ...rows.map(row => row[key]));
    const targetedPower = groups.flatMap(group => group.targeted ?? [])
      .reduce((total, effect) => total + effectPower(effect, leader), 0);
    const preMemoryPower = sum("basePower") + sum("passivePower") + targetedPower;
    const aggregatePower = preMemoryPower + sum("memory")
      + Math.ceil(preMemoryPower * bonuses.memberEnhancementPermyriad / 10000)
      + (bonuses.memberEnhancementPermyriad > 0 ? 5 : 0);
    const power = Math.min(sum("power"), aggregatePower);
    const activeSupport = sum("activeSupport");
    let factor;
    if (music) {
      let special = sum("spSupport");
      if (music.noteTimeline.length) {
        const duration = maximum("spDuration");
        const starts = music.skillTimeline.map(skill => Math.max(0, Number(skill.time) || 0));
        const overlap = Math.max(0, ...starts.map(time => starts.filter(start =>
          start <= time + 1e-9 && time < start + duration).length));
        special = overlap * maximum("spSupport");
      }
      const skill = maximum("supportedValue") + maximum("value") * (special + activeSupport) / 100;
      factor = 1 + (skill + bonuses.directScorePct + bonuses.boardScoreBonusPct) / 100;
    } else {
      const active = Math.min(sum("base"), maximum("value")) * (1 + activeSupport / 100);
      const boosted = Math.min(sum("adjusted"), maximum("supportedValue"))
        + Math.min(sum("adjustedRaw"), maximum("value")) * activeSupport / 100;
      // Ceil(BP) and the three category ceilings add <0.4pp; SP and the
      // displayed total add <0.2pp. Never round these margins down.
      const bonus = Math.max(active, boosted) + 0.4 + ceil10(active) * sum("spUnit") / 100 + 0.2;
      factor = 1 + (bonus + bonuses.boardScoreBonusPct) / 100;
    }
    if (details) Object.assign(details, { power, factor, ratio, aggregatePower, activeSupport });
    const bound = Math.ceil(power * factor * UNIT_SCORE_K * ratio) + 1;
    return Number.isFinite(bound) ? bound : Infinity;
  };
}
