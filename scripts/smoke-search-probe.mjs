// Serialized into the browser by both pre-deployment and production smoke tests.
// Import only the modules/data served by that origin; do not use checkout scores.
export async function probeSearch(revision) {
  const [{ loadAppData }, { prepareScoreCards }, { runOptimization }, { runOptimizationAsync }] = await Promise.all([
    import("/js/data.js?v=" + revision),
    import("/js/card-prepare.js?v=" + revision),
    import("/js/optimizer-core.js?v=" + revision),
    import("/js/optimizer-client.js?v=" + revision),
  ]);
  const data = await loadAppData();
  const raw = [...new Map(data.cards.filter(card => Number(card.rarity) === 5)
    .map(card => [card.character_id, card])).values()].slice(0, 8);
  if (raw.length !== 8) throw new Error("Production search fixture needs eight distinct characters");
  const preparedCards = prepareScoreCards(raw, data.charactersById, {}, { levelMode: "max", masterRefs: data.masterRefs });
  const ownedCardIds = raw.map(card => card.id);
  const payload = { preparedCards, ownedCardIds,
    currentMembers: [ownedCardIds[0], null, null, null, null, null],
    lockedSlots: [true, false, false, false, false, false],
    accountBonuses: { memberEnhancementPermyriad: 0 }, simulationTarget: "score" };
  const worker = await runOptimizationAsync(payload);
  const verified = runOptimization(payload, { maxExactCases: 0, initialSearchMs: 0 });
  const rows = result => result.results?.map(row => [row.rankingValue, row.members]);
  if (!worker.ok || !worker.searchComplete || !verified.optimality?.certified
    || !verified.optimality.nodes || worker.results.length !== 5
    || JSON.stringify(rows(worker)) !== JSON.stringify(rows(verified))) {
    throw new Error("Served Worker/exhaustive and certified TOP5 disagree");
  }
  const controller = new AbortController();
  const stopped = await runOptimizationAsync(payload, {
    signal: controller.signal,
    onProgress() { controller.abort(); },
  });
  if (!stopped.cancelled || !stopped.ok || stopped.searchComplete || stopped.results.length !== 5) {
    throw new Error("Served optimizer did not preserve progress on cancellation");
  }
  return { certified: true, stopped: true, top5: worker.results.map(row => row.rankingValue),
    nodes: verified.optimality.nodes };
}
