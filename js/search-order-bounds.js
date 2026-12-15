// Unit scores can change with order only when a capped passive target has a
// tie in base total parameters. Enumerate those relative orders before pruning;
// the final representative still uses the existing full 120-order comparison.
function tiedTargets(members, leader) {
  const power = (member) => member.stats.p + member.stats.t + member.stats.s;
  const tiedPowers = new Set();
  const capped = [];
  const targets = members.flatMap(owner => [owner.passive?.effect?.target, owner.passive?.additionalEffect?.target]);
  for (const effects of [leader?.leader?.primaryEffects, leader?.leader?.additionalEffects]) {
    for (const item of effects?.targeted ?? []) targets.push(item.target);
  }
  for (const target of targets) {
    if (!target || target.kind === "self") continue;
    const eligible = members.filter((member) => target.kind === "all"
      || (target.kind === "attribute" && member.attribute === target.value)
      || (target.kind === "group" && member.groupings.has(target.value)))
      .sort((a, b) => power(b) - power(a));
    const count = target.count ?? 5;
    if (count > 0 && count < eligible.length
      && power(eligible[count - 1]) === power(eligible[count])) {
      tiedPowers.add(power(eligible[count]));
      capped.push({ count, eligible: new Set(eligible.map(member => member.id)) });
    }
  }
  return { tiedPowers, capped };
}

export function orderIndependentTargets(members, leader) {
  return tiedTargets(members, leader).tiedPowers.size === 0;
}

export function unitScoreOrders(members, leader) {
  const power = member => member.stats.p + member.stats.t + member.stats.s;
  const { tiedPowers, capped } = tiedTargets(members, leader);
  if (!tiedPowers.size) return [members];
  let orders = [members];
  for (const total of tiedPowers) {
    const positions = members.flatMap((member, index) => power(member) === total ? [index] : []);
    const variants = permutations(positions.map((index) => members[index]));
    orders = orders.flatMap((order) => variants.map((variant) => {
      const next = [...order];
      positions.forEach((position, index) => { next[position] = variant[index]; });
      return next;
    }));
  }
  // Relative slot orders that select the same capped targets have identical
  // Unit Scores. Keep one representative; song placement still tests all 5!.
  const selections = new Set();
  return orders.filter(order => {
    const key = capped.map(target => order.filter(member => target.eligible.has(member.id))
      .sort((a, b) => power(b) - power(a)).slice(0, target.count)
      .map(member => member.id).sort().join("|")).join("::");
    if (selections.has(key)) return false;
    selections.add(key);
    return true;
  });
}

function permutations(values) {
  if (values.length <= 1) return [values];
  return values.flatMap((value, index) => permutations(values.filter((_, i) => i !== index))
    .map((tail) => [value, ...tail]));
}
