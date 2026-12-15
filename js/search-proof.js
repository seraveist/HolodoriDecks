import { createSearchUpperBound } from "./search-upper-bound.js";
import { conceptMemberValue } from "./search-model.js?v=1.3.1";

// Canonical leader + increasing member indices covers every legal composition.
// Heuristics only order the tree. Strict score pruning preserves all tie-breaks.
export function certifyRecommendations({ states, fixed, options, cutoff, evaluate, expired, progress, nodeLimit = Infinity }) {
  const info = { certified: false, phase: "verification", nodes: 0, prunedBranches: 0,
    evaluatedCompositions: 0, remainingUpperBound: Infinity };
  const ordered = states.map(state => ({ ...state, pool: [...state.pool].sort((a, b) =>
    conceptMemberValue(b, options.simulationTarget) - conceptMemberValue(a, options.simulationTarget)
      || a.id.localeCompare(b.id)) }));
  for (const state of ordered) {
    if (expired()) return info;
    state.upper = createSearchUpperBound(state.leader, state.pool, fixed, options)(fixed, 0);
    progress(info);
  }
  ordered.sort((a, b) => b.upper - a.upper || a.leader.id.localeCompare(b.leader.id));
  const stack = [];
  for (let index = 0; index < ordered.length; index++) {
    const state = ordered[index];
    info.remainingUpperBound = state.upper;
    if (expired()) return info;
    if (state.upper < cutoff()) { info.prunedBranches++; continue; }
    const upperBound = createSearchUpperBound(state.leader, state.pool, fixed, options);
    const selected = [...fixed], used = new Set(fixed.map(card => card.characterId));
    function visit(start, upper) {
      if (expired() || info.nodes >= nodeLimit) return false;
      info.nodes++;
      if (upper < cutoff()) { info.prunedBranches++; return true; }
      stack.push(upper);
      // Ancestor bounds also cover their as-yet unvisited sibling branches.
      info.remainingUpperBound = Math.max(ordered[index + 1]?.upper ?? -Infinity, ...stack);
      if (selected.length === 5) {
        info.evaluatedCompositions++;
        evaluate(state.leader, selected);
      } else for (let i = start; i <= state.pool.length - (5 - selected.length); i++) {
        if (expired()) return false;
        const card = state.pool[i];
        if (used.has(card.characterId)) continue;
        selected.push(card);
        used.add(card.characterId);
        const bound = upperBound(selected, i + 1);
        if (!visit(i + 1, bound)) return false;
        selected.pop();
        used.delete(card.characterId);
      }
      stack.pop();
      progress(info);
      return !expired();
    }
    if (!visit(0, state.upper)) return info;
  }
  return { ...info, certified: true, phase: "complete", remainingUpperBound: null };
}
