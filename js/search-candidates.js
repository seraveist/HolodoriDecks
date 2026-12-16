import {
  conceptMemberValue, forEachCombination, memberMatchesStaticCondition, partialHeuristic,
} from "./search-model.js?v=1.3.2";
import { prepareScoringAccount, withBoardHeuristic } from "./score.js?v=1.3.2";

const stats = ["p", "t", "s"];
const styles = ["performance", "technique", "sense"];

function highest(cards, value, limit) {
  return cards.map(card => ({ card, value: value(card) }))
    .sort((a, b) => b.value - a.value || a.card.id.localeCompare(b.card.id))
    .slice(0, limit).map(row => row.card);
}

function available(pool, members) {
  const used = new Set(members.map(card => card.characterId));
  return pool.filter(card => !used.has(card.characterId));
}

function chartAffinity(card, music, goal) {
  const meta = music?._chart?.metadata;
  if (!meta?.notes?.length) return 0;
  const skill = card.active;
  const checks = meta.notes.reduce((sum, [, time]) =>
    sum + Number(time >= skill.interval && time % skill.interval < skill.duration), 0);
  return checks / meta.notes.length * (goal === "potential" ? 1 : skill.probability)
    * (skill.conditionalScoreUp || skill.baseScoreUp) + (card.special?.support || 0) * (meta.skills?.length || 0) / 25;
}

export function prepareLeaderPools(space, options) {
  const chartValues = new Map();
  if (options.exactMusic) {
    for (const member of space.owned) {
      chartValues.set(member.id, chartAffinity(member, options.exactMusic, options.simulationTarget));
    }
  }
  return space.leaders.flatMap(leader => {
    if (options.separateRole && space.fixedMembers.some(c => c.characterId === leader.characterId)) return [];
    const scoringAccount = prepareScoringAccount(options.accountBonuses, leader, options.exactMusic);
    const pool = space.memberPool(leader).map(card =>
      withBoardHeuristic(card, leader, options.accountBonuses, options.exactMusic, scoringAccount));
    if (new Set(pool.map(card => card.characterId)).size < space.need) return [];
    const effects = leader.leader;
    const rates = stats.map(k => effects.primaryEffects[k] + effects.additionalEffects[k]);
    const boosted = styles.filter((_, i) => rates[i] === Math.max(...rates));
    return [{ leader, pool, byId: new Map(pool.map(c => [c.id, c])), chartValues,
      boosted, conditions: effects.primaryCondition }];
  });
}

export function leaderSeeds(state, fixed, goal) {
  const { leader, pool, conditions } = state;
  const results = [];
  for (const style of [goal, ...styles]) {
    const members = [...fixed];
    while (members.length < 5) {
      let free = available(pool, members);
      // One seed fills a feasible primary requirement before choosing flex slots.
      if (style === goal) {
        for (const cond of conditions) {
          const missing = cond.count - members.filter(c => memberMatchesStaticCondition(c, cond)).length;
          const matching = free.filter(c => memberMatchesStaticCondition(c, cond));
          if (missing > 0 && missing <= 5 - members.length && new Set(matching.map(c => c.characterId)).size >= missing) free = matching;
        }
      }
      const [next] = highest(free, c => partialHeuristic(leader, [...members, c], style), 1);
      if (!next) break;
      members.push(next);
    }
    if (members.length === 5) results.push(members);
  }
  return results;
}

function synergy(leader, members) {
  function progress(condition) {
    if (!condition) return 1;
    if (condition.kind === "leaderGroup") return Number(leader.groupings.has(condition.value));
    if (!["attribute", "group"].includes(condition.kind)) return 1;
    return Math.min(1, members.filter(c => memberMatchesStaticCondition(c, condition)).length / condition.count);
  }
  let value = leader.leader.primaryCondition.reduce((n, cond) => n + 24000 * progress(cond), 0);
  for (const fx of [leader.leader.primaryEffects, leader.leader.additionalEffects]) {
    for (const item of fx.targeted ?? []) value += item.value * 110 * progress(item.target);
  }
  for (const member of members) {
    const passive = member.passive;
    for (const [effect, condition] of [[passive?.effect, passive?.condition], [passive?.additionalEffect, passive?.additionalCondition]]) {
      if (!effect) continue;
      const target = effect.target;
      const eligible = !target || target.kind === "all" ? members.length : target.kind === "self" ? 1
        : members.filter(c => memberMatchesStaticCondition(c, target)).length;
      value += progress(condition) * Math.min(target?.count ?? 5, eligible) * effect.value * 85;
    }
    const special = member.special;
    value += Math.max(0, (special?.conditionalSupport || 0) - (special?.support || 0)) * progress(special?.condition) * 28;
  }
  return value;
}

export function leaderCores(state, fixed, goal) {
  const { leader, pool, conditions } = state;
  const effects = leader.leader;
  const cores = new Map();
  for (const style of ["strength", "leader", "synergy", "stats"]) {
    const core = [...fixed];
    while (core.length < 3) {
      let free = available(pool, core);
      if (style === "leader") {
        for (const cond of conditions) {
          const missing = cond.count - core.filter(c => memberMatchesStaticCondition(c, cond)).length;
          const matching = free.filter(c => memberMatchesStaticCondition(c, cond));
          if (missing > 0 && missing <= 5 - core.length && new Set(matching.map(c => c.characterId)).size >= missing) free = matching;
        }
      }
      const [next] = highest(free, c => {
        const selected = [...core, c];
        const conditionProgress = conditions.reduce((n, cond) =>
          n + Math.min(1, selected.filter(m => memberMatchesStaticCondition(m, cond)).length / cond.count), 0);
        const solo = conceptMemberValue(c, goal);
        if (style === "strength") return solo + conditionProgress * 2500;
        const affinity = synergy(leader, selected);
        if (style === "leader") return solo + conditionProgress * 30000 + affinity * 0.5;
        if (style === "synergy") return solo * 0.45 + affinity * 1.75;
        return stats.reduce((n, k, i) => n + conceptMemberValue(c, styles[i])
          * (1 + (effects.primaryEffects[k] + effects.additionalEffects[k]) / 100), 0) + affinity * 0.35;
      }, 1);
      core.push(next);
    }
    cores.set(core.map(c => c.id).sort().join("|"), core);
  }
  return cores.values();
}

function partners(state, core, goal) {
  const { leader, pool, boosted, chartValues, conditions } = state;
  const free = available(pool, core);
  const solo = highest(free, c => conceptMemberValue(c, goal), free.length);
  const shortlist = new Set([
    ...solo.slice(0, 8),
    ...highest(free, c => boosted.reduce((v, stat) => v + conceptMemberValue(c, stat), 0), 8),
    ...highest(free, c => synergy(leader, [...core, c]), 6),
  ]);
  for (const cond of conditions) {
    if (core.filter(c => memberMatchesStaticCondition(c, cond)).length < cond.count) {
      solo.filter(c => memberMatchesStaticCondition(c, cond)).slice(0, 4).forEach(c => shortlist.add(c));
    }
  }
  if (chartValues.size) highest(free, c => chartValues.get(c.id), 4).forEach(c => shortlist.add(c));
  return { solo, shortlist: [...shortlist] };
}

export function fillCore(state, core, goal, visit, expired = () => false) {
  const { solo, shortlist } = partners(state, core, goal);
  forEachCombination(shortlist, 5 - core.length, fill => {
    if (expired()) return false;
    visit([...core, ...fill]);
  });
  if (core.length !== 3) return;
  // Two weak individual cards may jointly complete a strong member's skill.
  for (const card of solo) {
    if (expired()) return;
    const partial = [...core, card];
    const gates = [card.passive?.condition, card.passive?.additionalCondition, card.active?.condition, card.special?.condition];
    for (const gate of gates) {
      if (!gate || !["attribute", "group"].includes(gate.kind)) continue;
      if (partial.filter(c => memberMatchesStaticCondition(c, gate)).length + 1 !== gate.count) continue;
      const matches = solo.filter(c => c.characterId !== card.characterId && memberMatchesStaticCondition(c, gate));
      for (const other of matches.slice(0, 2)) visit([...partial, other]);
    }
  }
}

export function exploreCore(state, core, goal, propose, expired = () => false) {
  const bestPairs = [];
  fillCore(state, core, goal, members => {
    const score = propose(state.leader, members);
    if (core.length !== 3 || !Number.isFinite(score)) return;
    const pair = members.slice(3);
    const key = pair.map(c => c.id).sort().join("|");
    if (bestPairs.some(row => row.key === key)) return;
    bestPairs.push({ key, pair, score });
    bestPairs.sort((a, b) => b.score - a.score || a.key.localeCompare(b.key));
    bestPairs.length = Math.min(2, bestPairs.length);
  }, expired);
  const anchors = new Set(bestPairs.flatMap(row => row.pair));
  for (const anchor of anchors) {
    const four = [...core, anchor];
    for (const card of available(state.pool, four)) {
      if (expired()) return;
      propose(state.leader, [...four, card]);
    }
  }
}

function eligibleFor(state, members, space) {
  return members.every(card => space.fixedMemberIds.has(card.id) || state.byId.has(card.id));
}

export function* singleCardExchanges(state, states, space, members, role) {
  if (role === "leader") {
    for (const other of states) {
      if (eligibleFor(other, members, space)) yield [other.leader, members];
    }
    return;
  }
  for (const [slot, old] of members.entries()) {
    if (space.fixedMemberIds.has(old.id)) continue;
    const core = members.filter((_, index) => index !== slot);
    for (const replacement of available(state.pool, core)) {
      const next = members.slice();
      next[slot] = replacement;
      yield [state.leader, next];
    }
  }
}

export function visitNeighbors(results, states, space, options, visit, pairs = false, expired = () => false) {
  const stateById = new Map(states.map(state => [state.leader.id, state]));
  for (const result of results) {
    if (expired()) return;
    const [leaderId, ...ids] = result.members;
    const state = stateById.get(leaderId);
    const members = ids.map(id => options.preparedCards.get(id));
    const flexible = members.filter(c => !space.fixedMemberIds.has(c.id));
    if (!pairs) {
      for (const role of ["leader", "member"]) {
        for (const [leader, next] of singleCardExchanges(state, states, space, members, role)) {
          if (expired()) return;
          visit(leader, next);
        }
      }
      continue;
    }
    forEachCombination(flexible, 2, removed => {
      if (expired()) return false;
      const core = members.filter(c => !removed.includes(c));
      fillCore(state, core, options.simulationTarget, ms => visit(state.leader, ms), expired);
    });
    // A new leader and a new member can improve together even if neither single move does.
    for (const old of flexible) {
      const core = members.filter(c => c !== old);
      for (const other of states) {
        if (expired()) return;
        if (other === state || !eligibleFor(other, core, space)) continue;
        const { shortlist } = partners(other, core, options.simulationTarget);
        for (const c of shortlist) visit(other.leader, [...core, c]);
      }
    }
  }
}

// Enumerate beyond the selected cores in catalog order. Interleave leaders so
// a work budget cannot reserve the entire remaining search for the first one.
export function* remainingDecks(states, fixed) {
  function* fills(pool, chosen, start) {
    if (chosen.length === 5) {
      yield chosen;
      return;
    }
    for (let i = start; i <= pool.length - (5 - chosen.length); i++) {
      const card = pool[i];
      if (!chosen.some(c => c.characterId === card.characterId)) {
        yield* fills(pool, [...chosen, card], i + 1);
      }
    }
  }
  let active = states.map(state => ({ state, iterator: fills(state.pool, fixed, 0) }));
  while (active.length) {
    const next = [];
    for (const entry of active) {
      const row = entry.iterator.next();
      if (!row.done) {
        yield [entry.state.leader, row.value];
        next.push(entry);
      }
    }
    active = next;
  }
}
