import { combinationCountByCharacter, deckSearchSpace, exactShortlistSize, forEachCombination,
  MAX_RESULT_COUNT, optimizeOwnedDeck, recommendationValue } from "./recommend.js?v=1.3.1";
import { compositionKey, dedupeRecommendationResults, optimizeRecommendationOrders } from "./order.js?v=1.3.1";
import { evaluateDeck, prepareDeckComposition, prepareScoringAccount } from "./score.js?v=1.3.1";
import { unitScoreOrders } from "./search-order-bounds.js";
import { exploreCore, leaderCores, leaderSeeds, prepareLeaderPools, remainingDecks, visitNeighbors } from "./search-candidates.js?v=1.3.1";
import { recheckFinalists } from "./finalist-exchanges.js?v=1.3.1";

const UNIT_EXHAUSTIVE_LIMIT = 120_000;
const SONG_NOTE_BUDGET = 40_000_000;
const ORDER_BATCH = 12;

export function runOptimization(payload, { onProgress, deadline = Infinity } = {}) {
  const options = { accountBonuses: null, currentMembers: Array(6).fill(null), lockedSlots: Array(6).fill(false),
    searchMusic: null, exactMusic: null, difficulty: "EXPERT", playMode: "auto", simulationTarget: "score",
    separateRole: true, ...payload };
  const space = deckSearchSpace(options);
  if (!space.ok) return space;
  // Growth rows contain cumulative per-card values. Count the whole distinct
  // inventory once, including unselected cards. Explicit account rates win.
  if (options.accountBonuses?.memberEnhancementPermyriad == null && options.accountBonuses?.memberEnhancementPct == null) {
    const rate = space.owned.reduce((sum, card) => sum + (card.enhancementPermyriad ?? 0), 0);
    if (rate > 0) options.accountBonuses = { ...options.accountBonuses, memberEnhancementPermyriad: rate };
  }
  const { preparedCards, simulationTarget, exactMusic, searchMusic } = options;
  const limit = Math.max(1, Math.min(MAX_RESULT_COUNT, Math.round(Number(options.resultCount) || 5)));
  const noteCount = exactMusic?._chart?.metadata?.notes?.length || exactMusic?._chart?.fullComboNoteCount || 800;
  const legal = space.leaders.filter(l => !options.separateRole || !space.fixedMembers.some(c => c.characterId === l.characterId))
    .map(leader => ({ leader, pool: space.memberPool(leader) }))
    .map(s => ({ ...s, count: combinationCountByCharacter(s.pool, space.need) })).filter(s => s.count);
  const total = legal.reduce((n, state) => n + state.count, 0);
  if (!total) return { ok: false, reason: "고정 프리셋을 만족하는 유효한 편성을 찾지 못했습니다." };
  const exhaustive = total <= (exactMusic
    ? Math.min(1500, Math.floor(SONG_NOTE_BUDGET / (120 * Math.max(64, noteCount)))) : UNIT_EXHAUSTIVE_LIMIT);
  const accounts = new Map(legal.map(({leader}) => [leader.id, prepareScoringAccount(options.accountBonuses, leader, searchMusic)]));
  const seen = new Map(), verified = new Set(), pending = new Map();
  let best = [], evaluations = 0, orderCount = 0, orderInfo, lastReport = 0, complete = false;
  let guaranteed = [];
  const cutoff = () => guaranteed.length === limit ? guaranteed[limit - 1] : -Infinity;
  // Leave a small part of a finite hybrid search for the actual finalists.
  // The worker and the client still share the original request's hard deadline.
  const reserveMs = Math.min(6000, exactMusic ? 1200 + 3 * noteCount : 1000,
    Math.max(0, deadline - performance.now()) * 0.08);
  let stageDeadline = exhaustive ? deadline : deadline - reserveMs;
  const done = () => best.length >= Math.min(limit, total) && performance.now() >= stageDeadline;
  function snapshot() {
    return { ok: true, results: best, members: best[0].members, score: best[0].score, simulationTarget,
      searchMode: complete ? "exact" : "hybrid", searchComplete: complete,
      fixedCount: space.locked.filter(Boolean).length, eligibleLeaderCount: legal.length, estimatedCases: total,
      evaluatedCount: evaluations, stageOneShortlistCount: verified.size,
      orderOptimization: { ...orderInfo, shortlistedCount: verified.size, evaluatedCount: orderCount } };
  }
  function publish(force = false) {
    if (onProgress && best.length && (force || performance.now() - lastReport >= 1200)) {
      lastReport = performance.now();
      onProgress(snapshot());
    }
  }
  function rank(rows) {
    let batch = [];
    function flush() {
      if (!batch.length) return;
      const res = optimizeRecommendationOrders({ ...options, music: exactMusic, resultCount: limit,
        recommendation: { ok: true, results: batch } });
      orderInfo = res.orderOptimization;
      orderCount += orderInfo.evaluatedCount;
      best = dedupeRecommendationResults([...best, ...res.results]).slice(0, limit);
      batch = [];
      publish();
    }
    for (const row of rows) {
      if (done()) break;
      const key = compositionKey(row);
      if (verified.has(key)) continue;
      verified.add(key);
      pending.delete(key);
      batch.push(row);
      if (batch.length === ORDER_BATCH) flush();
    }
    flush();
  }
  function propose(leader, members) {
    const ids = members.map(c => c.id).sort();
    const row = { members: [leader.id, ...ids], rankingValue: 0 };
    const key = compositionKey(row);
    if (done()) return;
    if (seen.has(key)) return seen.get(key);
    const ordered = ids.map(id => preparedCards.get(id));
    const orders = exactMusic ? [ordered] : unitScoreOrders(ordered, leader);
    let low = Infinity, high = -Infinity;
    for (const slots of orders) {
      const scoringAccount = accounts.get(leader.id);
      let value;
      if (exactMusic) {
        const score = evaluateDeck({ leader, members: slots, music: searchMusic, evaluationTarget: simulationTarget,
          separateRole: options.separateRole, difficulty: options.difficulty, playMode: options.playMode, scoringAccount });
        value = recommendationValue(score, simulationTarget);
      } else {
        const potential = simulationTarget === "potential";
        const composition = prepareDeckComposition({ leader, members: slots, scoringAccount,
          separateRole: options.separateRole, includePotential: potential });
        value = potential ? composition.potentialUnitScore : composition.unitScore;
      }
      evaluations++;
      low = Math.min(low, value);
      high = Math.max(high, value);
    }
    seen.set(key, high);
    if (!exactMusic) {
      if (high < cutoff()) return high;
      if (low > cutoff()) {
        guaranteed.push(low);
        guaranteed.sort((a, b) => b - a);
        guaranteed.length = Math.min(guaranteed.length, limit);
      }
    }
    row.rankingValue = high;
    pending.set(key, row);
    return high;
  }
  function refine(count = Infinity) {
    const rows = [...pending.values()].filter(r => exactMusic || r.rankingValue >= cutoff())
      .sort((a, b) => b.rankingValue - a.rankingValue);
    rank(rows.filter(r => !verified.has(compositionKey(r))).slice(0, count));
    for (const [key, row] of pending) if (verified.has(key) || (!exactMusic && row.rankingValue < cutoff())) pending.delete(key);
  }
  function direct(leader, members, target) {
    const row = { members: [leader.id, ...members.map(c => c.id).sort()], rankingValue: 0 };
    const key = compositionKey(row);
    if (!verified.has(key)) target.set(key, row);
  }

  if (exhaustive) {
    // The cutoff is a lower bound from K distinct decks. Preserve equal scores for tie-breaking.
    for (const { leader, pool } of legal) {
      const songs = [];
      forEachCombination(pool, space.need, fill => {
        if (done()) return;
        const members = space.fixedMembers.concat(fill);
        if (exactMusic) {
          songs.push({ members: [leader.id, ...members.map(c => c.id)], rankingValue: 0 });
          if (songs.length === ORDER_BATCH) rank(songs.splice(0));
        } else propose(leader, members);
      });
      if (songs.length) rank(songs);
    }
    if (!exactMusic) refine();
    complete = exactMusic ? verified.size === total : seen.size === total && !pending.size;
    return snapshot();
  }

  const states = prepareLeaderPools(space, options);
  const window = exactMusic ? Math.max(limit, exactShortlistSize(noteCount, space.owned.length)) : Infinity;
  for (const state of states) {
    const members = leaderSeeds(state, space.fixedMembers, simulationTarget);
    for (const ms of members) propose(state.leader, ms);
  }
  refine(window);
  publish(true);

  // Keep the existing wide beam and cross-leader candidates on medium collections.
  // They provide additional starting decks, never an upper bound on unseen decks.
  if (space.owned.length <= 80 && !done()) {
    const baseline = optimizeOwnedDeck({ ...options, music: searchMusic, resultCount: exactMusic ? MAX_RESULT_COUNT : limit,
      exactTotalCaseLimit: UNIT_EXHAUSTIVE_LIMIT, retainOrderBounds: !exactMusic, deadline: stageDeadline - 250 });
    if (baseline.ok) {
      evaluations += baseline.evaluatedCount;
      rank(baseline.results);
    }
  }

  if (!done()) visitNeighbors(best, states, space, options, propose);
  refine(window);
  publish(true);
  for (const state of states) {
    if (done()) break;
    for (const core of leaderCores(state, space.fixedMembers, simulationTarget)) {
      exploreCore(state, core, simulationTarget, propose);
    }
  }
  refine(window);
  // First evaluate a cheap exchange pass across all leaders, then compare surviving
  // single exchanges on the real timeline, including alternatives below the old TOP 1.
  if (!done()) visitNeighbors(best, states, space, options, propose);
  refine(window);
  publish(true);

  if (!done()) {
    visitNeighbors(best, states, space, options, propose, true, done);
    refine(window);
  }

  const orderBudget = Math.max(180, Math.min(5200, Math.floor(480000 / Math.max(80, noteCount))));
  for (let round = 0; round < 2 && !done(); round++) {
    const before = best.map(compositionKey).join("/");
    if (exactMusic) {
      const neighbors = new Map();
      visitNeighbors(best, states, space, options, (leader, ms) => direct(leader, ms, neighbors));
      // Test exchanges of each finalist in turn, so a dense chart's budget is not consumed by one leader.
      const rows = [...neighbors.values()];
      const width = Math.min(rows.length, orderBudget);
      rank(Array.from({ length: width }, (_, i) => rows[Math.floor(i * rows.length / width)]));
    } else {
      visitNeighbors(best, states, space, options, propose);
      refine();
    }
    if (best.map(compositionKey).join("/") === before) break;
  }
  // Keep candidates outside heuristic windows reachable. Without a valid song
  // upper bound, even a low proxy score cannot certify exclusion.
  const extra = [];
  let budget = exactMusic ? Math.min(120, Math.max(8, Math.floor(20000 / noteCount))) : 12000;
  for (const [leader, members] of remainingDecks(states, space.fixedMembers)) {
    if (!budget || done()) break;
    if (exactMusic) {
      const row = { members: [leader.id, ...members.map(c => c.id)], rankingValue: 0 };
      if (verified.has(compositionKey(row))) continue;
      extra.push(row);
      budget--;
    } else {
      const before = seen.size;
      propose(leader, members);
      if (seen.size > before) budget--;
    }
  }
  if (extra.length) rank(extra);
  if (!exactMusic && !done()) refine();
  if (exactMusic && !done()) refine(window * 2);

  stageDeadline = deadline;
  publish(true);
  if (!done()) {
    const songAccounts = new Map();
    recheckFinalists({ states, space, preparedCards, verified, getBest: () => best, expired: done,
      tryAlternateOrders: Boolean(exactMusic),
      scoreOrder(leader, members) {
        if (!exactMusic) return propose(leader, members);
        if (!songAccounts.has(leader.id)) {
          songAccounts.set(leader.id, prepareScoringAccount(options.accountBonuses, leader, exactMusic));
        }
        const score = evaluateDeck({ leader, members, music: exactMusic, evaluationTarget: simulationTarget,
          separateRole: options.separateRole, playMode: options.playMode, difficulty: options.difficulty,
          scoringAccount: songAccounts.get(leader.id) });
        evaluations++;
        return recommendationValue(score, simulationTarget);
      },
      confirm(row) {
        const previous = best;
        rank([row]);
        // Preserve each improvement even if the client watchdog fires during the next deck.
        if (best.some((result, index) => result !== previous[index])) publish(true);
      },
    });
  }
  // Only an exhausted space earns exact status.
  complete = exactMusic ? verified.size === total : seen.size === total && !pending.size;
  return snapshot();
}
