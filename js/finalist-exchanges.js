import { compositionKey } from "./order.js?v=1.3.1";
import { singleCardExchanges } from "./search-candidates.js?v=1.3.1";

// Verify exact competitors immediately. A song score in one feasible order is a
// lower bound, so also try alternate orders on the strongest remaining near misses.
export function recheckFinalists({ states, space, preparedCards, verified, getBest,
  scoreOrder, confirm, expired, tryAlternateOrders }) {
  const byLeader = new Map(states.map(state => [state.leader.id, state]));
  const checkedLeaders = new Set();
  const checkedMembers = new Set();
  const checkedOrders = new Set();
  const nearMisses = new Map();
  let alternatesLeft = tryAlternateOrders ? getBest().length * 2 : 0;

  function scan(result, role) {
    const [leaderId, ...ids] = result.members;
    const members = ids.map(id => preparedCards.get(id));
    const state = byLeader.get(leaderId);
    for (const [leader, next] of singleCardExchanges(state, states, space, members, role)) {
      if (expired()) return;
      const row = { members: [leader.id, ...next.map(card => card.id)] };
      const key = compositionKey(row);
      const order = row.members.join("|");
      if (verified.has(key) || checkedOrders.has(order)) continue;
      checkedOrders.add(order);
      row.rankingValue = scoreOrder(leader, next);
      if (row.rankingValue >= getBest().at(-1).rankingValue) {
        confirm(row);
        nearMisses.delete(key);
      } else if (alternatesLeft && row.rankingValue > (nearMisses.get(key)?.rankingValue ?? -Infinity)) {
        nearMisses.set(key, row);
      }
    }
  }

  while (!expired()) {
    const best = getBest();
    // Keep distinct SP placements even when two leaders share all five members.
    const leaderSeed = best.find(row => !checkedLeaders.has(row.members.slice(1).join("|")));
    if (leaderSeed) {
      checkedLeaders.add(leaderSeed.members.slice(1).join("|"));
      scan(leaderSeed, "leader");
      continue;
    }
    const memberSeed = best.find(row => !checkedMembers.has(row.members.join("|")));
    if (memberSeed) {
      checkedMembers.add(memberSeed.members.join("|"));
      scan(memberSeed, "member");
      continue;
    }
    if (!alternatesLeft || !nearMisses.size) return;
    const next = [...nearMisses.values()].reduce((a, b) => b.rankingValue > a.rankingValue ? b : a);
    nearMisses.delete(compositionKey(next));
    alternatesLeft--;
    confirm(next);
  }
}
