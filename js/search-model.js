import {
  leaderPotential,
  memberIntrinsicValue,
  memberPotentialValue,
} from "./score.js?v=1.3.3";
import { compareByPower } from "./card-sort.js?v=1.3.3";
export { cardPower, compareByPower } from "./card-sort.js?v=1.3.3";

const MEMBER_PRUNE_THRESHOLD = 36;
const FOUR_STAR_VALUE_LIMIT = 12;
const FOUR_STAR_SYNERGY_LIMIT = 18;
const BEAM_MEMBER_LIMIT = 52;
const BEAM_WIDTH = 360;
const BEAM_SECONDARY_WIDTH = 180;
export const MAX_RESULT_COUNT = 30;

const CONCEPT_STAT = Object.freeze({
  performance: "p",
  technique: "t",
  sense: "s",
});

export function rankOwnedCards(cards, ownedCardIds) {
  const owned = new Set(ownedCardIds);
  return cards.filter((card) => owned.has(card.id)).sort(compareByPower);
}

function memberCharacterKey(member) {
  const characterId = String(member?.characterId ?? "");
  return characterId || `card:${String(member?.id ?? "")}`;
}

export function hasDuplicateMemberCharacters(members) {
  const keys = (members ?? []).map(memberCharacterKey);
  return new Set(keys).size !== keys.length;
}

export function combinationCountByCharacter(rows, selected, cap = Number.MAX_SAFE_INTEGER) {
  if (selected < 0) return 0;
  if (selected === 0) return 1;
  const variantCounts = new Map();
  for (const row of rows) {
    const key = memberCharacterKey(row);
    variantCounts.set(key, (variantCounts.get(key) ?? 0) + 1);
  }
  if (variantCounts.size < selected) return 0;

  const ways = Array(selected + 1).fill(0);
  ways[0] = 1;
  for (const variants of variantCounts.values()) {
    for (let count = selected; count >= 1; count -= 1) {
      ways[count] = Math.min(cap, ways[count] + ways[count - 1] * variants);
    }
  }
  return Math.min(cap, Math.round(ways[selected]));
}

export function forEachCombination(rows, size, callback, fixedMembers = []) {
  if (size === 0) {
    callback([]);
    return 1;
  }
  if (size < 0 || rows.length < size) return 0;
  const selected = [];
  const usedCharacters = new Set(fixedMembers.map(memberCharacterKey));
  let count = 0;
  let stopped = false;
  function visit(start) {
    if (selected.length === size) {
      count += 1;
      stopped = callback([...selected]) === false;
      return;
    }
    const remaining = size - selected.length;
    for (let index = start; !stopped && index <= rows.length - remaining; index += 1) {
      const row = rows[index];
      const characterKey = memberCharacterKey(row);
      if (usedCharacters.has(characterKey)) continue;
      usedCharacters.add(characterKey);
      selected.push(row);
      visit(index + 1);
      selected.pop();
      usedCharacters.delete(characterKey);
    }
  }
  visit(0);
  return count;
}


function memberConditionProgress(condition, selected) {
  if (!condition || !["attribute", "group"].includes(condition.kind)) return 0;
  const matched = selected.filter((member) => condition.kind === "attribute"
    ? member.attribute === condition.value
    : member.groupings.has(condition.value)).length;
  return Math.min(matched, condition.count) / Math.max(1, condition.count);
}

export function conceptMemberValue(member, concept) {
  if (member._boardHeuristic?.[concept] != null) return member._boardHeuristic[concept];
  if (concept === "potential") return memberPotentialValue(member);
  const stat = CONCEPT_STAT[concept];
  return stat ? member.stats[stat] : memberIntrinsicValue(member);
}

function conceptLeaderPotential(leader, concept) {
  const stat = CONCEPT_STAT[concept];
  if (!stat) return leaderPotential(leader);
  return leader.leader.primaryEffects[stat] + leader.leader.additionalEffects[stat];
}

function sameStaticCondition(left, right) {
  return left?.kind === right?.kind && left?.value === right?.value && left?.count === right?.count;
}

function optimisticSpecialSupport(special) {
  return Math.max(Number(special?.support) || 0, Number(special?.conditionalSupport) || 0);
}

export function partialHeuristic(leader, selected, concept) {
  let value = selected.reduce((sum, member) => sum + conceptMemberValue(member, concept), 0);
  for (const condition of leader.leader.primaryCondition) {
    value += memberConditionProgress(condition, selected) * 24_000;
  }
  for (const member of selected) {
    const passive = member.passive;
    const passiveProgress = passive?.condition?.kind === "leaderGroup"
      ? Number(leader.groupings?.has(passive.condition.value)) : memberConditionProgress(passive?.condition, selected);
    value += passiveProgress * 2_400;
    value += (member.active?.conditionalActiveSupport ?? 0) * memberConditionProgress(member.active?.condition, selected) * 80;
    if (passive?.additionalEffect && !sameStaticCondition(passive.condition, passive.additionalCondition)) {
      value += memberConditionProgress(passive.additionalCondition, selected) * 2_400;
    }
    const special = member.special;
    const supportGain = optimisticSpecialSupport(special) - (Number(special?.support) || 0);
    const condition = special?.condition;
    if (supportGain > 0) {
      const progress = condition?.kind === "life" ? Number(condition.threshold) <= 1000
        : memberConditionProgress(condition, selected);
      value += supportGain * progress * 80;
    }
  }
  for (const effects of [leader.leader.primaryEffects, leader.leader.additionalEffects]) {
    for (const item of effects.targeted ?? []) {
      value += memberConditionProgress(item.target, selected) * item.value * 120;
    }
  }
  return value + conceptLeaderPotential(leader, concept) * 250;
}

function relevantToLeader(member, leader) {
  return [...leader.leader.primaryCondition, ...leader.leader.additionalCondition].some((condition) => (
    condition.kind === "attribute"
      ? member.attribute === condition.value
      : condition.kind === "group" && member.groupings.has(condition.value)
  ));
}

export function memberRarity(member) {
  const rarity = Number(member?.raw?.rarity);
  return Number.isFinite(rarity) && rarity > 0 ? rarity : 5;
}

export function memberMatchesStaticCondition(member, condition) {
  if (condition?.kind === "attribute") return member.attribute === condition.value;
  if (condition?.kind === "group") return member.groupings.has(condition.value);
  return false;
}

function targetMatchesMember(target, member) {
  if (!target || target.kind === "all") return true;
  if (target.kind === "attribute") return member.attribute === target.value;
  if (target.kind === "group") return member.groupings.has(target.value);
  return false;
}

function fourStarSynergyValue(member, leader, coreMembers) {
  let value = 0;
  if (relevantToLeader(member, leader)) value += 100_000;

  for (const core of coreMembers) {
    const passive = core.passive;
    if (memberMatchesStaticCondition(member, passive?.condition)
      || (passive?.additionalEffect && memberMatchesStaticCondition(member, passive.additionalCondition))) value += 8_000;
  }

  const passive = member.passive;
  if (passive?.effect) {
    const targetCount = coreMembers.filter((core) => targetMatchesMember(passive.effect.target, core)).length;
    value += Number(passive.effect.value || 0) * Math.max(1, targetCount) * 120;
    if (!passive.condition) value += 2_000;
    else {
      const currentMatches = coreMembers.filter((core) => memberMatchesStaticCondition(core, passive.condition)).length;
      value += Math.min(currentMatches, Number(passive.condition.count) || 1) * 1_200;
    }
  }

  const secondary = passive?.additionalEffect;
  if (secondary) {
    const targetCount = coreMembers.filter(core => targetMatchesMember(secondary.target, core)).length;
    if (targetCount || secondary.target?.kind === "self") {
      value += Number(secondary.value || 0) * Math.max(1, Math.min(targetCount, secondary.target?.count ?? 5)) * 120;
      if (passive.additionalCondition && !sameStaticCondition(passive.condition, passive.additionalCondition)) {
        const currentMatches = coreMembers.filter(core => memberMatchesStaticCondition(core, passive.additionalCondition)).length;
        value += Math.min(currentMatches, Number(passive.additionalCondition.count) || 1) * 1_200;
      }
    }
  }

  value += optimisticSpecialSupport(member.special) * 80;
  value += Number(member.special?.activationRateUp || 0) * 40;
  return value;
}

function bestVariantsByCharacter(pool, concept) {
  const best = new Map();
  for (const member of pool) {
    const key = memberCharacterKey(member);
    const current = best.get(key);
    if (!current || conceptMemberValue(member, concept) > conceptMemberValue(current, concept)) {
      best.set(key, member);
    }
  }
  return [...best.values()];
}

function expandSelectedCharacterVariants(pool, selectedMembers) {
  const selectedCharacters = new Set([...selectedMembers].map(memberCharacterKey));
  return pool.filter((member) => selectedCharacters.has(memberCharacterKey(member)));
}

export function memberCandidatePool(pool, leader, fixedMembers = [], concept = "score") {
  if (pool.length <= MEMBER_PRUNE_THRESHOLD) return [...pool];

  const highRarity = pool.filter((member) => memberRarity(member) >= 5);
  const fourStars = pool.filter((member) => memberRarity(member) === 4);
  if (!fourStars.length) return [...pool];

  const selected = new Map(highRarity.map((member) => [member.id, member]));
  const coreMembers = [...fixedMembers, ...bestVariantsByCharacter(highRarity, concept)];
  const byValue = [...fourStars].sort((left, right) => (
    conceptMemberValue(right, concept) - conceptMemberValue(left, concept)
  ));
  byValue.slice(0, FOUR_STAR_VALUE_LIMIT).forEach((member) => selected.set(member.id, member));

  const bySynergy = [...fourStars].sort((left, right) => (
    fourStarSynergyValue(right, leader, coreMembers) - fourStarSynergyValue(left, leader, coreMembers)
      || conceptMemberValue(right, concept) - conceptMemberValue(left, concept)
  ));
  bySynergy.slice(0, FOUR_STAR_SYNERGY_LIMIT).forEach((member) => selected.set(member.id, member));

  fourStars.filter((member) => relevantToLeader(member, leader))
    .forEach((member) => selected.set(member.id, member));

  return expandSelectedCharacterVariants(pool, selected.values());
}

export function memberBeamPool(pool, leader, concept) {
  const grouped = new Map();
  for (const member of pool) {
    const key = memberCharacterKey(member);
    if (!grouped.has(key)) grouped.set(key, []);
    grouped.get(key).push(member);
  }

  const characters = [...grouped.entries()].map(([key, variants]) => ({
    key,
    variants,
    bestValue: Math.max(...variants.map((member) => conceptMemberValue(member, concept))),
    relevant: variants.some((member) => relevantToLeader(member, leader)),
  })).sort((left, right) => right.bestValue - left.bestValue || left.key.localeCompare(right.key));

  const selectedCharacters = new Set(
    characters.slice(0, BEAM_MEMBER_LIMIT).map((entry) => entry.key),
  );
  characters.filter((entry) => entry.relevant)
    .slice(0, 18)
    .forEach((entry) => selectedCharacters.add(entry.key));

  return pool.filter((member) => selectedCharacters.has(memberCharacterKey(member)));
}

function beamCombinations(pool, size, leader, fixedMembers, concept, width = BEAM_WIDTH, expired = () => false) {
  if (size === 0) return [[]];
  let beams = [{ selected: [], start: 0, score: partialHeuristic(leader, fixedMembers, concept) }];
  for (let depth = 0; depth < size; depth += 1) {
    const expanded = [];
    for (const beam of beams) {
      if (expired()) return [];
      const remaining = size - depth;
      for (let index = beam.start; index <= pool.length - remaining; index += 1) {
        const selected = [...beam.selected, pool[index]];
        if (hasDuplicateMemberCharacters([...fixedMembers, ...selected])) continue;
        expanded.push({
          selected,
          start: index + 1,
          score: partialHeuristic(leader, [...fixedMembers, ...selected], concept),
        });
      }
    }
    expanded.sort((left, right) => right.score - left.score);
    beams = expanded.slice(0, width);
  }
  return beams.map((beam) => beam.selected);
}

export function combinedBeamCandidates(memberPool, size, leader, fixedMembers, concept, widthScale = 1, expired = () => false) {
  const heuristics = concept === "potential"
    ? ["potential", "score", "performance", "technique", "sense"]
    : ["score", "performance", "technique", "sense"];
  const candidates = new Map();
  const addCandidates = (pool, scale = 1) => {
    if (pool.length < size) return;
    heuristics.forEach((heuristic, index) => {
      if (expired()) return;
      const baseWidth = index === 0 ? BEAM_WIDTH : BEAM_SECONDARY_WIDTH;
      const width = Math.max(1, Math.round(baseWidth * scale));
      beamCombinations(
        memberBeamPool(pool, leader, heuristic),
        size,
        leader,
        fixedMembers,
        heuristic,
        width,
        expired,
      ).forEach((cards) => candidates.set(cards.map((card) => card.id).sort().join("|"), cards));
    });
  };

  addCandidates(memberPool, widthScale);
  const highRarityPool = memberPool.filter((member) => memberRarity(member) >= 5);
  if (highRarityPool.length >= size && highRarityPool.length < memberPool.length) {
    addCandidates(highRarityPool, 0.75 * widthScale);
  }
  return [...candidates.values()];
}

export function exactShortlistSize(noteCount = 0, ownedCount = 0) {
  const notes = Math.max(0, Number(noteCount) || 0);
  const owned = Math.max(0, Number(ownedCount) || 0);
  if (owned > 0 && owned <= 18) return MAX_RESULT_COUNT;
  if (notes >= 1_600) return 12;
  if (notes >= 1_200) return 16;
  if (notes >= 800) return 20;
  return 24;
}

export function recommendationValue(score, simulationTarget = "score") {
  return simulationTarget === "potential"
    ? Number(score.potentialRankingScore) || 0
    : Number(score.rankingScore) || 0;
}

export function deckSearchSpace({ preparedCards, ownedCardIds, currentMembers, lockedSlots, separateRole = true }) {
  // Selection/import order is not a search signal. Use the catalog's stable
  // order and set semantics so toggling ownership cannot change the beam path.
  const ownedIds = new Set(ownedCardIds.filter(id => {
    const card = preparedCards.get(id);
    return card && [4, 5].includes(memberRarity(card));
  }));
  const owned = [...preparedCards.values()].filter((card) => ownedIds.has(card.id));
  const locked = Array.from({ length: 6 }, (_, index) => Boolean(lockedSlots?.[index] && currentMembers?.[index]));
  const fixedMemberIdList = currentMembers.slice(1, 6).filter((id, index) => locked[index + 1] && id);
  const fixedMemberIds = new Set(fixedMemberIdList);
  const fixedMembers = fixedMemberIdList.map((id) => preparedCards.get(id)).filter(Boolean);
  const fixedMemberCharacters = new Set(fixedMembers.map(memberCharacterKey));
  const fixedLeader = locked[0] ? preparedCards.get(currentMembers[0]) : null;

  if (owned.length < 6) {
    return { ok: false, reason: "리더 1장과 멤버 5장을 구성하려면 보유 카드가 최소 6장 필요합니다." };
  }

  if (fixedMembers.length !== fixedMemberIdList.length || fixedMemberIdList.some(id => !ownedIds.has(id))
    || (locked[0] && (!fixedLeader || !ownedIds.has(fixedLeader.id) || fixedMemberIds.has(fixedLeader.id)))) {
    return { ok: false, reason: "고정 프리셋을 만족하는 유효한 편성을 찾지 못했습니다." };
  }
  if (fixedMemberIds.size !== fixedMemberIdList.length) {
    return { ok: false, reason: "같은 카드를 멤버 슬롯에 두 번 고정할 수 없습니다." };
  }
  if (hasDuplicateMemberCharacters(fixedMembers)) {
    return { ok: false, reason: "같은 홀로멤의 다른 카드를 멤버 슬롯에 동시에 고정할 수 없습니다." };
  }
  if (separateRole && fixedLeader && fixedMembers.some((card) => card.characterId === fixedLeader.characterId)) {
    return { ok: false, reason: "리더/멤버 분리 조건 때문에 고정 리더와 같은 홀로멤을 멤버로 사용할 수 없습니다." };
  }

  const leaders = fixedLeader
    ? [fixedLeader]
    : owned.filter((card) => !fixedMemberIds.has(card.id));
  if (!leaders.length) {
    return { ok: false, reason: "리더로 사용할 수 있는 보유 카드가 없습니다." };
  }
  const need = 5 - fixedMembers.length;
  if (need < 0) return { ok: false, reason: "고정 멤버가 5장을 초과했습니다." };
  function memberPool(leader) {
    if (separateRole && fixedMembers.some(member => member.characterId === leader.characterId)) return [];
    return owned.filter(card => card.id !== leader.id && !fixedMemberIds.has(card.id)
      && !fixedMemberCharacters.has(memberCharacterKey(card))
      && (!separateRole || card.characterId !== leader.characterId));
  }
  return { ok: true, owned, locked, leaders, fixedMembers, fixedMemberIdList, fixedMemberIds, fixedLeader, need, memberPool };
}
