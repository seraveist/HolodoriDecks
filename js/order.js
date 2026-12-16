import { orderIndependentTargets } from "./search-order-bounds.js";
import { evaluateDeck, prepareDeckComposition, prepareScoringAccount } from "./score.js?v=1.3.3";
import { ORDER_REFERENCE, ORDER_REFERENCE_MUSIC } from "./order-reference.js?v=1.3.3";

const finite = (value, fallback = 0) => Number.isFinite(Number(value)) ? Number(value) : fallback;

function rankingValue(score, simulationTarget) {
  return simulationTarget === "potential"
    ? finite(score?.potentialRankingScore)
    : finite(score?.rankingScore);
}

function compareResults(left, right) {
  return right.rankingValue - left.rankingValue
    || finite(right.score?.rankingScore) - finite(left.score?.rankingScore)
    || finite(right.score?.unitScore) - finite(left.score?.unitScore)
    || left.members.join("|").localeCompare(right.members.join("|"));
}

function compareOrders(left, right, generic) {
  // A capped passive can change targets when members tie on base power.
  // Never trade unit score for a better placement on the reference chart.
  return right.rankingValue - left.rankingValue
    || (generic ? finite(right._orderPotential ?? right.orderEvaluation?.potentialScore)
      - finite(left._orderPotential ?? left.orderEvaluation?.potentialScore) : 0)
    || compareResults(left, right);
}

export function compositionKey(result) {
  const leaderId = result?.members?.[0] ?? "";
  const memberIds = result?.members?.slice?.(1, 6) ?? [];
  return `${leaderId}::${[...memberIds].sort().join("|")}`;
}

export function dedupeRecommendationResults(results = []) {
  const bestByComposition = new Map();
  for (const result of results) {
    const key = compositionKey(result);
    const previous = bestByComposition.get(key);
    if (!previous || compareOrders(result, previous,
      result.orderEvaluation?.basis === "reference" || previous.orderEvaluation?.basis === "reference") < 0) {
      bestByComposition.set(key, result);
    }
  }
  return [...bestByComposition.values()].sort(compareResults);
}

function permutations(values) {
  if (values.length <= 1) return [values];
  const result = [];
  const used = Array(values.length).fill(false);
  const current = [];
  function visit() {
    if (current.length === values.length) {
      result.push([...current]);
      return;
    }
    for (let index = 0; index < values.length; index += 1) {
      if (used[index]) continue;
      used[index] = true;
      current.push(values[index]);
      visit();
      current.pop();
      used[index] = false;
    }
  }
  visit();
  return result;
}

function orderableMemberIds(result) {
  return result.members.slice(1, 6);
}

const SLOT_ORDERS = permutations([0, 1, 2, 3, 4]);

export function optimizeRecommendationOrders({
  recommendation,
  accountBonuses = null,
  preparedCards,
  currentMembers,
  lockedSlots,
  music,
  difficulty = "EXPERT",
  playMode = "auto",
  simulationTarget = "score",
  separateRole = true,
  resultCount = 5,
  deadline = Infinity,
  includeDiagnostics = true,
  scoringAccounts = new Map(),
}) {
  // Member presets are inclusion constraints, not positional locks. Compare all
  // 5! orders per composition, using a shared reference when no song is chosen.
  void currentMembers;
  void lockedSlots;

  if (!recommendation?.ok) return recommendation;

  const generic = !music;
  const orderMusic = music ?? ORDER_REFERENCE_MUSIC;
  const metadata = music?._chart?.metadata;
  const chartMode = generic ? "reference" : metadata?.notes?.length && Array.isArray(metadata.skills) ? "exact" : "estimated";
  let evaluatedCount = 0;
  const orderedCandidates = [];
  const completed = [];
  const compositions = dedupeRecommendationResults(recommendation.results);

  for (const result of compositions) {
    if (performance.now() >= deadline) break;
    // Generic search provides a true maximum over all unit-score-relevant
    // orders. Once that bound cannot improve TOP K, no further SP permutations
    // can promote this composition. Song shortlists have no such bound.
    if (generic && Number.isFinite(result.orderScoreUpperBound)
      && orderedCandidates.length >= resultCount) {
      const cutoff = [...orderedCandidates].sort(compareResults)[resultCount - 1];
      if (result.orderScoreUpperBound < cutoff.rankingValue) {
        completed.push(compositionKey(result));
        continue;
      }
    }
    const leader = preparedCards.get(result.members[0]);
    if (!leader) continue;
    const selectedMemberIds = orderableMemberIds(result);
    if (selectedMemberIds.length !== 5 || new Set(selectedMemberIds).size !== 5) continue;
    const selectedMembers = selectedMemberIds.map(id => preparedCards.get(id));
    if (selectedMembers.some(member => !member)) continue;
    // Only share stat and passive calculations when changing slot order cannot
    // change a capped target. The song projection always receives the actual order.
    if (!scoringAccounts.has(leader.id)) {
      scoringAccounts.set(leader.id, prepareScoringAccount(accountBonuses, leader, orderMusic));
    }
    const scoringAccount = scoringAccounts.get(leader.id);
    const sharedComposition = orderIndependentTargets(selectedMembers, leader)
      ? prepareDeckComposition({ leader, members: selectedMembers, separateRole, accountBonuses, scoringAccount }) : null;
    let best = null;
    let finished = true;

    for (const slots of SLOT_ORDERS) {
      if (performance.now() >= deadline) { finished = false; break; }
      const memberIds = slots.map(slot => selectedMemberIds[slot]);
      const members = memberIds.map((id) => preparedCards.get(id));
      if (members.some((member) => !member)) continue;

      const preparedComposition = sharedComposition ?? prepareDeckComposition({ leader, members, separateRole, accountBonuses, scoringAccount });
      if (!preparedComposition) continue;

      const score = evaluateDeck({
        leader,
        accountBonuses,
        members,
        music: orderMusic,
        difficulty: generic ? "EXPERT" : difficulty,
        playMode,
        separateRole,
        evaluationTarget: generic ? "potential" : simulationTarget,
        preparedComposition, scoringAccount,
        includeTimelineDetails: false,
      });
      evaluatedCount += 1;
      if (!score) continue;

      const candidate = {
        members: [leader.id, ...memberIds],
        score,
        rankingValue: generic
          ? finite(simulationTarget === "potential" ? score.potentialUnitScore : score.unitScore)
          : rankingValue(score, simulationTarget),
        _orderPotential: generic ? score.potentialRankingScore : null,
        ...(generic ? { orderEvaluation: {
          basis: "reference",
          referenceId: ORDER_REFERENCE.id,
          target: "potential",
          potentialScore: score.potentialRankingScore,
          duration: ORDER_REFERENCE.duration,
          noteCount: ORDER_REFERENCE.noteCount,
          playMode,
          specialWindows: score.songProjection.specialWindows,
        } } : {}),
      };
      if (!best || compareOrders(candidate, best, generic) < 0) best = candidate;
    }
    if (finished) completed.push(compositionKey(result));
    if (best) orderedCandidates.push(best);
  }

  const dedupedCandidates = dedupeRecommendationResults(orderedCandidates);
  const finalResults = dedupedCandidates.slice(0, Math.max(1, resultCount)).map((result) => {
    const leader = preparedCards.get(result.members[0]);
    const members = result.members.slice(1).map((id) => preparedCards.get(id));
    const score = evaluateDeck({
      leader,
      accountBonuses,
      members,
      music,
      difficulty,
      playMode,
      separateRole,
      includeDiagnostics,
      includeTimelineDetails: includeDiagnostics,
      evaluationTarget: "both",
    });
    const { _orderPotential, ...publicResult } = result;
    return {
      ...publicResult,
      score,
      rankingValue: rankingValue(score, simulationTarget),
    };
  }).sort(compareResults).slice(0, Math.max(1, resultCount));

  return {
    ...recommendation,
    results: finalResults,
    members: finalResults[0]?.members,
    score: finalResults[0]?.score,
    orderOptimization: {
      mode: completed.length === compositions.length ? "exact" : "partial",
      completed,
      chartMode,
      target: simulationTarget,
      ...(generic ? { tieBreaker: "referencePotential" } : {}),
      evaluatedCount,
      shortlistedCount: compositions.length,
    },
  };
}
