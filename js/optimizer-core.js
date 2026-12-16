import { combinationCountByCharacter, combinedBeamCandidates, deckSearchSpace, exactShortlistSize, forEachCombination,
  MAX_RESULT_COUNT, recommendationValue } from "./search-model.js?v=1.3.4";
import { compositionKey, dedupeRecommendationResults, optimizeRecommendationOrders } from "./order.js?v=1.3.4";
import { evaluateDeck, evaluateUnitScore, prepareScoringAccount } from "./score.js?v=1.3.4";
import { unitScoreOrders } from "./search-order-bounds.js";
import { exploreCore, leaderCores, leaderSeeds, prepareLeaderPools, remainingDecks, singleCardExchanges, visitNeighbors } from "./search-candidates.js?v=1.3.4";
import { recheckFinalists } from "./finalist-exchanges.js?v=1.3.4";
import { certifyRecommendations } from "./search-proof.js";

const UNIT_EXHAUSTIVE_LIMIT = 120_000;
const SONG_NOTE_BUDGET = 40_000_000;
const ORDER_BATCH = 12;

export function runOptimization(payload, { onProgress, deadline = Infinity, maxExactCases = Infinity,
  initialSearchMs = 30_000, verificationNodeLimit = Infinity } = {}) {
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
  const exhaustive = total <= Math.min(maxExactCases, exactMusic
    ? Math.min(1500, Math.floor(SONG_NOTE_BUDGET / (120 * Math.max(64, noteCount)))) : UNIT_EXHAUSTIVE_LIMIT);
  const accounts = new Map(legal.map(({leader}) => [leader.id, prepareScoringAccount(options.accountBonuses, leader, searchMusic)]));
  const orderAccounts = new Map(), displayAccounts = new Map(), displayed = new WeakMap();
  // Encode six request-local card indices exactly. Larger future catalogs use
  // delimited strings instead of exceeding JavaScript's safe integer range.
  const keyBase = space.owned.length;
  const numericKeys = keyBase ** 6 <= Number.MAX_SAFE_INTEGER;
  const cardIds = space.owned.map(card => card.id);
  const cardKeys = new Map(cardIds.map((id, i) => [id, i]));
  const seen = new Map(), verified = new Set(), pending = new Set();
  const leaderCandidates = new Map();
  let best = [], evaluations = 0, orderCount = 0, orderInfo, lastReport = 0, complete = false;
  let guaranteed = [], verifying = false, orderedCompositions = 0;
  let optimality = { certified: false, phase: "candidates", remainingUpperBound: Infinity };
  const cutoff = () => Math.max(guaranteed.length === limit ? guaranteed[limit - 1] : -Infinity,
    best.length === limit ? best[limit - 1].rankingValue : -Infinity);
  // Allocate an initial candidate phase, then spend the remaining caller budget
  // on verification. Production has no automatic total deadline.
  const initialDeadline = Math.min(deadline, performance.now() + Math.max(0, initialSearchMs));
  const reserveMs = Math.min(6000, exactMusic ? 1200 + 3 * noteCount : 1000,
    Math.max(0, initialDeadline - performance.now()) * 0.08);
  let stageDeadline = exhaustive ? deadline : initialDeadline - reserveMs;
  const done = () => performance.now() >= stageDeadline;
  function cacheKey(leaderId, ids) {
    const indices = [cardKeys.get(leaderId), ...ids.map(id => cardKeys.get(id))];
    return numericKeys ? indices.reduce((value, index) => value * keyBase + index, 0) : indices.join(".");
  }
  function cachedMembers(key) {
    const indices = numericKeys ? Array(6) : key.split(".").map(Number);
    if (numericKeys) for (let slot = 5; slot >= 0; slot--) {
      indices[slot] = key % keyBase;
      key = Math.floor(key / keyBase);
    }
    return indices.map(index => cardIds[index]);
  }
  function snapshot() {
    // Search rows carry scores only. Build UI details once for each published winner.
    const results = best.map(row => {
      if (!displayed.has(row)) {
        const leader = preparedCards.get(row.members[0]);
        if (!displayAccounts.has(leader.id)) displayAccounts.set(leader.id,
          prepareScoringAccount(options.accountBonuses, leader, exactMusic));
        const score = evaluateDeck({ ...options, leader, members: row.members.slice(1).map(id => preparedCards.get(id)),
          music: exactMusic, scoringAccount: displayAccounts.get(leader.id), includeDiagnostics: true });
        displayed.set(row, { ...row, score });
      }
      return displayed.get(row);
    });
    return { ok: true, results, members: results[0].members, score: results[0].score, simulationTarget,
      searchMode: complete ? "exact" : "hybrid", searchComplete: complete,
      optimality: { ...optimality, certified: complete, ...(complete ? { phase: "complete", remainingUpperBound: null } : {}) },
      fixedCount: space.locked.filter(Boolean).length, eligibleLeaderCount: legal.length, estimatedCases: total,
      evaluatedCount: evaluations, stageOneShortlistCount: verified.size,
      orderOptimization: { ...orderInfo, mode: best.every(row => verified.has(compositionKey(row))) ? "exact" : "partial",
        shortlistedCount: orderedCompositions, evaluatedCount: orderCount } };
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
        deadline: stageDeadline, includeDiagnostics: false, scoringAccounts: orderAccounts,
        recommendation: { ok: true, results: batch } });
      const { completed, ...info } = res.orderOptimization;
      orderedCompositions += completed.length;
      orderInfo = info;
      for (const key of completed) verified.add(key);
      for (const row of batch) if (verified.has(compositionKey(row))) {
        pending.delete(cacheKey(row.members[0], row.members.slice(1).sort()));
      }
      orderCount += orderInfo.evaluatedCount;
      best = dedupeRecommendationResults([...best, ...res.results]).slice(0, limit);
      if (verifying) {
        const finalists = new Set(best.map(compositionKey));
        for (const key of verified) if (!finalists.has(key)) verified.delete(key);
      }
      batch = [];
      publish();
    }
    for (const row of rows) {
      if (done()) break;
      const key = compositionKey(row);
      if (verified.has(key)) continue;
      batch.push(row);
      if (batch.length === ORDER_BATCH) flush();
    }
    flush();
  }
  function propose(leader, members) {
    const ids = members.map(c => c.id).sort();
    const row = { members: [leader.id, ...ids], rankingValue: 0 };
    const key = cacheKey(leader.id, ids);
    if (done()) return;
    if (seen.has(key)) return seen.get(key);
    const ordered = ids.map(id => preparedCards.get(id));
    const orders = exactMusic ? [ordered] : unitScoreOrders(ordered, leader);
    let high = -Infinity;
    for (const slots of orders) {
      if (done()) return;
      const scoringAccount = accounts.get(leader.id);
      let value;
      if (exactMusic) {
        const score = evaluateDeck({ leader, members: slots, music: searchMusic, evaluationTarget: simulationTarget,
          separateRole: options.separateRole, difficulty: options.difficulty, playMode: options.playMode, scoringAccount,
          includeTimelineDetails: false });
        value = recommendationValue(score, simulationTarget);
      } else {
        const potential = simulationTarget === "potential";
        const composition = evaluateUnitScore({ leader, members: slots, scoringAccount,
          separateRole: options.separateRole, includePotential: potential });
        value = potential ? composition.potentialUnitScore : composition.unitScore;
      }
      evaluations++;
      high = Math.max(high, value);
    }
    seen.set(key, high);
    row.rankingValue = high;
    // Preserve promising starting decks for every leader before the global
    // cutoff. A below-TOP5 deck may reach TOP5 after changing one member.
    const candidates = leaderCandidates.get(leader.id) ?? [];
    if (candidates.length < limit || high >= candidates.at(-1).rankingValue) {
      candidates.push(row);
      candidates.sort((a, b) => b.rankingValue - a.rankingValue || compositionKey(a).localeCompare(compositionKey(b)));
      candidates.length = Math.min(candidates.length, limit);
      leaderCandidates.set(leader.id, candidates);
    }
    if (!exactMusic) {
      if (high < cutoff()) return high;
      if (high > cutoff()) {
        guaranteed.push(high);
        guaranteed.sort((a, b) => b - a);
        guaranteed.length = Math.min(guaranteed.length, limit);
      }
      row.orderScoreUpperBound = high;
    }
    pending.add(key);
    return high;
  }
  function refine(count = Infinity) {
    // Keep the entire unverified queue as compact keys. Materialize only the
    // next batch; allocating full rows for every song candidate costs gigabytes.
    const selected = [];
    let scanned = 0;
    for (const key of pending) {
      if (++scanned % 1024 === 0 && done()) return;
      const value = seen.get(key);
      if (!exactMusic && value < cutoff()) { pending.delete(key); continue; }
      if (selected.length >= count && value <= selected.at(-1).value) continue;
      selected.push({ key, value });
      if (Number.isFinite(count)) {
        selected.sort((a, b) => b.value - a.value);
        if (selected.length > count) selected.pop();
      }
    }
    selected.sort((a, b) => b.value - a.value);
    function* rows() {
      for (const { key, value } of selected) yield { members: cachedMembers(key), rankingValue: value,
        ...(!exactMusic ? { orderScoreUpperBound: value } : {}) };
    }
    rank(rows());
    if (!exactMusic) for (const key of pending) if (seen.get(key) < cutoff()) pending.delete(key);
  }

  // A bounded bootstrap always publishes legal results, even if preparation used
  // the entire budget. These rows remain unverified until their orders are searched.
  for (const { leader, pool } of legal) {
    forEachCombination(pool, space.need, fill => {
      const members = space.fixedMembers.concat(fill);
      const score = evaluateDeck({ ...options, leader, members, music: exactMusic, includeTimelineDetails: false });
      evaluations++;
      best.push({ members: [leader.id, ...members.map(c => c.id)], score,
        rankingValue: recommendationValue(score, simulationTarget) });
      return best.length < limit;
    }, space.fixedMembers);
    if (best.length >= limit) break;
  }
  best = dedupeRecommendationResults(best);
  publish(true);

  if (exhaustive) {
    let batchCount = 0;
    for (const { leader, pool } of legal) {
      if (done()) break;
      const songs = [];
      forEachCombination(pool, space.need, fill => {
        if (done()) return false;
        const members = space.fixedMembers.concat(fill);
        if (exactMusic) {
          songs.push({ members: [leader.id, ...members.map(c => c.id)], rankingValue: 0 });
          if (songs.length === ORDER_BATCH) rank(songs.splice(0));
        } else {
          propose(leader, members);
          if (++batchCount % 128 === 0) refine();
        }
      }, space.fixedMembers);
      if (songs.length) rank(songs);
    }
    if (!exactMusic) refine();
    complete = exactMusic ? verified.size === total : seen.size === total && !pending.size;
    return snapshot();
  }

  if (performance.now() >= deadline) return snapshot();
  const states = prepareLeaderPools(space, options);
  const window = exactMusic ? Math.max(limit, exactShortlistSize(noteCount, space.owned.length)) : Infinity;
  for (const state of states) {
    if (done()) break;
    const members = leaderSeeds(state, space.fixedMembers, simulationTarget);
    for (const ms of members) propose(state.leader, ms);
  }
  refine(window);
  publish(true);

  if (!done()) visitNeighbors(best, states, space, options, propose, false, done);
  refine(window);
  publish(true);
  for (const state of states) {
    if (done()) break;
    for (const core of leaderCores(state, space.fixedMembers, simulationTarget)) {
      exploreCore(state, core, simulationTarget, propose, done);
    }
  }
  refine(window);
  // Reuse the broad candidate generator, not a second optimizer with separate
  // scoring, caches and refinements. Every collection follows this same pipeline.
  for (const state of states) {
    if (done()) break;
    for (const fill of combinedBeamCandidates(state.pool, space.need, state.leader,
      space.fixedMembers, simulationTarget, 0.25, done)) {
      if (done()) break;
      propose(state.leader, space.fixedMembers.concat(fill));
    }
  }
  refine(window);
  const exchanged = new Set();
  let improved = true;
  while (improved && !done()) {
    improved = false;
    for (const state of states) {
      if (done()) break;
      const seed = (leaderCandidates.get(state.leader.id) ?? []).find(row => !exchanged.has(compositionKey(row)));
      if (!seed) continue;
      improved = true;
      exchanged.add(compositionKey(seed));
      const members = seed.members.slice(1).map(id => preparedCards.get(id));
      for (const [leader, next] of singleCardExchanges(state, states, space, members, "member")) {
        if (done()) break;
        propose(leader, next);
      }
    }
    refine(window);
  }
  // First evaluate a cheap exchange pass across all leaders, then compare surviving
  // single exchanges on the real timeline, including alternatives below the old TOP 1.
  if (!done()) visitNeighbors(best, states, space, options, propose, false, done);
  refine(window);
  publish(true);

  if (!done()) {
    visitNeighbors(best, states, space, options, propose, true, done);
    refine(window);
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

  stageDeadline = initialDeadline;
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
          includeTimelineDetails: false,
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
  stageDeadline = deadline;
  complete = exactMusic ? verified.size === total : seen.size === total && !pending.size;
  if (complete) return snapshot();

  // Verification visits a canonical tree, so it needs no inventory-sized history.
  seen.clear();
  pending.clear();
  leaderCandidates.clear();
  verifying = true;
  const finalists = new Set(best.map(compositionKey));
  for (const key of verified) if (!finalists.has(key)) verified.delete(key);
  if (!done()) optimality = certifyRecommendations({
    states, fixed: space.fixedMembers, options, nodeLimit: verificationNodeLimit,
    cutoff: () => best.length === limit ? best.at(-1).rankingValue : -Infinity,
    expired: done,
    evaluate(leader, members) {
      if (!exactMusic) {
        let high = -Infinity;
        for (const order of unitScoreOrders(members, leader)) {
          if (done()) return;
          const score = evaluateUnitScore({ leader, members: order, scoringAccount: accounts.get(leader.id),
            separateRole: options.separateRole, includePotential: simulationTarget === "potential" });
          high = Math.max(high, simulationTarget === "potential" ? score.potentialUnitScore : score.unitScore);
          evaluations++;
        }
        if (best.length === limit && high < best.at(-1).rankingValue) return;
      }
      rank([{ members: [leader.id, ...members.map(card => card.id)], rankingValue: 0 }]);
    },
    progress(info) { optimality = info; publish(); },
  });
  complete = optimality.certified;
  return snapshot();
}
