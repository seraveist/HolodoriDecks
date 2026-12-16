// Compatibility search retained for historical regressions. The browser optimizer
// imports search-model directly and never loads or executes this engine.
export * from "./search-model.js?v=1.3.4";
import { MAX_RESULT_COUNT, hasDuplicateMemberCharacters, combinationCountByCharacter,
  forEachCombination, memberRarity, memberCandidatePool, combinedBeamCandidates,
  recommendationValue, deckSearchSpace } from "./search-model.js?v=1.3.4";
import { evaluateDeck, withBoardHeuristic } from "./score.js?v=1.3.4";
import { unitScoreOrders } from "./search-order-bounds.js";

const EXACT_CASE_LIMIT = 60_000;
const REFINE_LEADER_LIMIT = 8;
const REFINE_FOUR_STAR_ANCHORS = 6;
const REFINE_LOCAL_ANCHORS = 20;
const REFINE_LOCAL_ROUNDS = 2;
const EXPLORE_LOCAL_ANCHORS = 8;
const REFINE_BEAM_SCALE = 4;
const DEFAULT_RESULT_COUNT = 5;

function composeMemberIds(requiredMemberIds, fill) {
  return [...requiredMemberIds, ...fill.map((card) => card.id)];
}

function compareResults(left, right) {
  return right.rankingValue - left.rankingValue
    || right.score.rankingScore - left.score.rankingScore
    || right.score.unitScore - left.score.unitScore;
}

function resultCompositionKey(candidate) {
  const leaderId = candidate.leader?.id ?? candidate.members?.[0] ?? "";
  const memberIds = candidate.memberSlotIds ?? candidate.members?.slice?.(1) ?? [];
  return `${leaderId}::${[...memberIds].sort().join("|")}`;
}

function memberSetKey(memberIds) {
  return [...memberIds].sort().join("|");
}

function keepTopResults(results, candidate, limit) {
  const key = resultCompositionKey(candidate);
  const duplicateIndex = results.findIndex((row) => resultCompositionKey(row) === key);
  if (duplicateIndex >= 0) {
    if (compareResults(candidate, results[duplicateIndex]) >= 0) return;
    results[duplicateIndex] = candidate;
    results.sort(compareResults);
    return;
  }
  if (results.length < limit) {
    results.push(candidate);
    results.sort(compareResults);
    return;
  }
  if (compareResults(candidate, results.at(-1)) >= 0) return;
  results[results.length - 1] = candidate;
  results.sort(compareResults);
}

export function optimizeOwnedDeck({
  preparedCards,
  accountBonuses = null,
  ownedCardIds,
  currentMembers,
  lockedSlots,
  music = null,
  difficulty = "EXPERT",
  playMode = "auto",
  simulationTarget = "score",
  separateRole = true,
  resultCount = DEFAULT_RESULT_COUNT,
  exactCaseLimit = EXACT_CASE_LIMIT,
  exactTotalCaseLimit = Infinity,
  retainOrderBounds = false,
  deadline = Infinity,
}) {
  const normalizedResultCount = Math.max(1, Math.min(MAX_RESULT_COUNT, Number(resultCount) || DEFAULT_RESULT_COUNT));
  retainOrderBounds = retainOrderBounds && !music;
  const normalizedSimulationTarget = ["score", "potential"].includes(simulationTarget)
    ? simulationTarget
    : "score";
  let normalizedExactCaseLimit = Math.max(1, Math.round(Number(exactCaseLimit) || EXACT_CASE_LIMIT));
  const space = deckSearchSpace({ preparedCards, ownedCardIds, currentMembers, lockedSlots, separateRole });
  if (!space.ok) return space;
  const { locked, leaders, fixedMembers, fixedMemberIdList, need } = space;
  // Bound the cost of the entire request, not just each individual leader.
  normalizedExactCaseLimit = Math.min(normalizedExactCaseLimit,
    Math.max(1, Math.floor(exactTotalCaseLimit / leaders.length)));

  let estimatedCases = 0;
  let exactLeaderCount = 0;
  let beamLeaderCount = 0;
  let prunedLeaderCount = 0;
  let processedLeaderCount = 0;
  let prunedMemberCount = 0;
  let rawMemberCount = 0;
  let evaluatedCount = 0;
  let refinementEvaluatedCount = 0;
  const topResults = [];
  const leaderBestValues = new Map();
  const leaderSearchState = new Map();
  const leaderCandidateResults = new Map();
  const seenByLeader = new Map();
  const orderCandidates = new Map();
  const constantOrderCandidates = [];
  const guaranteedValues = [];
  let orderCutoff = -Infinity;
  let lastPrunedCutoff = -Infinity;

  const expired = () => Number.isFinite(deadline) && performance.now() >= deadline;
  const evaluateFill = (leader, fill, refinement = false) => {
    if (expired()) return;
    const memberSlotIds = composeMemberIds(fixedMemberIdList, fill);
    const members = memberSlotIds.map((id) => preparedCards.get(id)).filter(Boolean);
    if (members.length !== 5 || hasDuplicateMemberCharacters(members)) return;
    const key = memberSetKey(memberSlotIds);
    const seen = seenByLeader.get(leader.id) ?? new Set();
    // In the generic bounded search all score-relevant orders are evaluated.
    // Song search retains ordered keys because its first-stage timing differs.
    const evaluationKey = retainOrderBounds ? key : memberSlotIds.join("|");
    if (seen.has(evaluationKey)) return;
    seen.add(evaluationKey);
    seenByLeader.set(leader.id, seen);
    const evaluate = (orderedMembers) => evaluateDeck({
      leader,
      accountBonuses,
      members: orderedMembers,
      music,
      difficulty,
      playMode,
      separateRole,
      evaluationTarget: normalizedSimulationTarget,
    });
    let score = null;
    let bestMembers = members;
    let lowerBound = Infinity;
    let unitLowerBound = Infinity;
    let unitUpperBound = -Infinity;
    for (const order of retainOrderBounds ? unitScoreOrders(members, leader) : [members]) {
      const next = evaluate(order);
      evaluatedCount += 1;
      if (refinement) refinementEvaluatedCount += 1;
      if (!next) continue;
      const value = recommendationValue(next, normalizedSimulationTarget);
      lowerBound = Math.min(lowerBound, value);
      unitLowerBound = Math.min(unitLowerBound, next.unitScore);
      unitUpperBound = Math.max(unitUpperBound, next.unitScore);
      if (!score || value > recommendationValue(score, normalizedSimulationTarget)) {
        score = next;
        bestMembers = order;
      }
    }
    if (!score) return;
    const candidate = {
      leader,
      fill,
      memberSlotIds: bestMembers.map((member) => member.id),
      members: bestMembers,
      score,
      orderUnitUpperBound: unitUpperBound,
      rankingValue: recommendationValue(score, normalizedSimulationTarget),
    };
    const previous = leaderBestValues.get(leader.id);
    if (previous == null || candidate.rankingValue > previous) {
      leaderBestValues.set(leader.id, candidate.rankingValue);
    }
    const leaderResults = leaderCandidateResults.get(leader.id) ?? [];
    keepTopResults(leaderResults, candidate, Math.max(normalizedResultCount, REFINE_LOCAL_ANCHORS));
    leaderCandidateResults.set(leader.id, leaderResults);
    keepTopResults(topResults, candidate, normalizedResultCount);
    if (retainOrderBounds) {
      // Every representative is at least this composition's minimum score.
      // Discard only when even its maximum cannot reach the current TOP K.
      if (guaranteedValues.length < normalizedResultCount || lowerBound > guaranteedValues.at(-1)) {
        guaranteedValues.push(lowerBound);
        guaranteedValues.sort((a, b) => b - a);
        guaranteedValues.length = Math.min(guaranteedValues.length, normalizedResultCount);
        if (guaranteedValues.length === normalizedResultCount) orderCutoff = guaranteedValues.at(-1);
      }
      if (lowerBound === candidate.rankingValue && unitLowerBound === unitUpperBound) {
        // Their final rank is known, even though the SP order is not.
        keepTopResults(constantOrderCandidates, candidate, normalizedResultCount);
      } else if (candidate.rankingValue >= orderCutoff) {
        orderCandidates.set(`${leader.id}::${key}`, candidate);
      }
      if (orderCandidates.size > 1000 && orderCutoff > lastPrunedCutoff) {
        lastPrunedCutoff = orderCutoff;
        for (const [candidateKey, row] of orderCandidates) {
          if (row.rankingValue < orderCutoff) orderCandidates.delete(candidateKey);
        }
      }
    }
  };

  for (const leader of leaders) {
    if (expired()) break;
    if (separateRole && fixedMembers.some((member) => member.characterId === leader.characterId)) continue;
    const rawMemberPool = space.memberPool(leader)
      .map(card => withBoardHeuristic(card, leader, accountBonuses, music));
    if (rawMemberPool.length < need) continue;

    const rawLeaderCases = combinationCountByCharacter(rawMemberPool, need, normalizedExactCaseLimit + 1);
    const shouldPrune = rawLeaderCases > normalizedExactCaseLimit;
    const memberPool = shouldPrune
      ? memberCandidatePool(rawMemberPool, leader, fixedMembers, normalizedSimulationTarget)
      : rawMemberPool;
    const leaderCases = combinationCountByCharacter(memberPool, need, normalizedExactCaseLimit + 1);
    const leaderExact = leaderCases <= normalizedExactCaseLimit;
    processedLeaderCount += 1;
    if (shouldPrune && memberPool.length < rawMemberPool.length) prunedLeaderCount += 1;
    rawMemberCount += rawMemberPool.length;
    prunedMemberCount += memberPool.length;
    estimatedCases += leaderCases;
    if (leaderExact) exactLeaderCount += 1;
    else beamLeaderCount += 1;
    leaderSearchState.set(leader.id, { leader, rawMemberPool, memberPool, leaderExact, shouldPrune });

    if (leaderExact) {
      forEachCombination(memberPool, need, (fill) => evaluateFill(leader, fill), fixedMembers);
    } else {
      combinedBeamCandidates(
        memberPool,
        need,
        leader,
        fixedMembers,
        normalizedSimulationTarget,
      ).forEach((fill) => evaluateFill(leader, fill));
    }
  }

  const exploreReplacements = (state, anchorCount) => {
    const { leader, rawMemberPool } = state;
    for (let round = 0; round < REFINE_LOCAL_ROUNDS && !expired(); round += 1) {
      const anchors = [...(leaderCandidateResults.get(leader.id) ?? [])].slice(0, anchorCount);
      const before = evaluatedCount;
      for (const anchor of anchors) {
        for (let index = 0; index < anchor.fill.length; index += 1) {
          for (const replacement of rawMemberPool) {
            if (anchor.memberSlotIds.includes(replacement.id)) continue;
            const swapped = [...anchor.fill];
            swapped[index] = replacement;
            evaluateFill(leader, swapped, true);
          }
        }
      }
      if (evaluatedCount === before) break;
    }
  };

  // Initial beam rank is not a bound on a leader's best deck. Give every
  // non-exhaustive leader a real-score neighborhood search before selecting
  // which leaders receive the wider, more expensive beam pass.
  let exploredLeaderCount = 0;
  for (const state of leaderSearchState.values()) {
    if (expired()) break;
    if (state.leaderExact && !state.shouldPrune) continue;
    exploredLeaderCount += 1;
    exploreReplacements(state, EXPLORE_LOCAL_ANCHORS);
  }

  const refineLeaderIds = [...leaderBestValues.entries()]
    .sort((left, right) => right[1] - left[1])
    .slice(0, REFINE_LEADER_LIMIT)
    .map(([leaderId]) => leaderId);
  let refinedLeaderCount = 0;

  for (const leaderId of refineLeaderIds) {
    if (expired()) break;
    const state = leaderSearchState.get(leaderId);
    if (!state || (state.leaderExact && !state.shouldPrune)) continue;
    const { leader, rawMemberPool, memberPool } = state;
    const highRarityPool = rawMemberPool.filter((member) => memberRarity(member) >= 5);
    const highRarityCases = combinationCountByCharacter(highRarityPool, need, normalizedExactCaseLimit + 1);

    refinedLeaderCount += 1;
    combinedBeamCandidates(
      rawMemberPool,
      need,
      leader,
      fixedMembers,
      normalizedSimulationTarget,
      REFINE_BEAM_SCALE,
    ).forEach((fill) => evaluateFill(leader, fill, true));

    if (highRarityPool.length >= need && highRarityCases <= normalizedExactCaseLimit) {
      forEachCombination(highRarityPool, need, (fill) => evaluateFill(leader, fill, true), fixedMembers);
    }

    if (need <= 0) continue;
    exploreReplacements(state, REFINE_LOCAL_ANCHORS);

    const fourStars = memberPool.filter((member) => memberRarity(member) === 4);
    if (!fourStars.length) continue;
    const fourStarAnchors = [...(leaderCandidateResults.get(leader.id) ?? [])]
      .slice(0, REFINE_FOUR_STAR_ANCHORS);
    const seenFourStarSwaps = new Set();
    for (const anchor of fourStarAnchors) {
      for (let replaceIndex = 0; replaceIndex < anchor.fill.length; replaceIndex += 1) {
        for (const fourStar of fourStars) {
          if (anchor.memberSlotIds.includes(fourStar.id)) continue;
          const swapped = [...anchor.fill];
          swapped[replaceIndex] = fourStar;
          const ids = composeMemberIds(fixedMemberIdList, swapped);
          if (new Set(ids).size !== ids.length) continue;
          if (hasDuplicateMemberCharacters([...fixedMembers, ...swapped])) continue;
          const key = memberSetKey(ids);
          if (seenFourStarSwaps.has(key)) continue;
          seenFourStarSwaps.add(key);
          evaluateFill(leader, swapped, true);
        }
      }
    }
  }

  // Strong member sets discovered under one leader must also get a chance
  // under the other eligible leaders, including leaders whose own beam followed
  // a different synergy path. Presets and character exclusions still apply.
  const sharedFills = new Map();
  for (const rows of leaderCandidateResults.values()) {
    for (const row of rows.slice(0, REFINE_LOCAL_ANCHORS)) {
      sharedFills.set(memberSetKey(row.fill.map((member) => member.id)), row.fill);
    }
  }
  for (const state of leaderSearchState.values()) {
    if (expired()) break;
    if (state.leaderExact && !state.shouldPrune) continue;
    const eligible = new Set(state.rawMemberPool.map((member) => member.id));
    for (const fill of sharedFills.values()) {
      if (fill.every((member) => eligible.has(member.id))) evaluateFill(state.leader, fill, true);
    }
  }

  if (!topResults.length) {
    return {
      ok: false,
      reason: "고정 프리셋을 만족하는 유효한 편성을 찾지 못했습니다.",
      evaluatedCount,
    };
  }

  const finalists = retainOrderBounds
    ? [...orderCandidates.values(), ...constantOrderCandidates]
      .filter((row) => row.rankingValue >= orderCutoff).sort(compareResults)
    : topResults;
  const results = finalists.map((result) => {
    const score = evaluateDeck({
      leader: result.leader,
      accountBonuses,
      members: result.members,
      music,
      difficulty,
      playMode,
      separateRole,
      includeDiagnostics: true,
    });
    return {
      members: [result.leader.id, ...result.memberSlotIds],
      score,
      rankingValue: recommendationValue(score, normalizedSimulationTarget),
      ...(retainOrderBounds ? { orderScoreUpperBound: result.rankingValue,
        orderUnitUpperBound: result.orderUnitUpperBound } : {}),
    };
  }).sort(compareResults);
  return {
    ok: true,
    results,
    members: results[0].members,
    score: results[0].score,
    simulationTarget: normalizedSimulationTarget,
    evaluatedCount,
    searchMode: expired() ? "hybrid" : beamLeaderCount === 0 && prunedLeaderCount === 0
      ? "exact"
      : exactLeaderCount === 0 ? "beam" : "hybrid",
    fixedCount: locked.filter(Boolean).length,
    eligibleLeaderCount: leaders.length,
    exactLeaderCount,
    beamLeaderCount,
    prunedLeaderCount,
    refinedLeaderCount,
    exploredLeaderCount,
    refinementEvaluatedCount,
    estimatedCases,
    averageRawMemberPool: processedLeaderCount ? rawMemberCount / processedLeaderCount : 0,
    averagePrunedMemberPool: processedLeaderCount ? prunedMemberCount / processedLeaderCount : 0,
  };
}
