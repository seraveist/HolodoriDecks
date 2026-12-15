import assert from "node:assert/strict";
import { runOptimizationAsync } from "../js/optimizer-client.js";

function member(id) {
  return {
    id,
    characterId: `char-${id}`,
    characterName: id,
    attribute: 1,
    groupings: new Set(),
    profile: { level: 80, currentLevel: 80, maxLevel: 80, potential: 0, levelMode: "current" },
    stats: { p: 5000, t: 4000, s: 3000 },
    enhancementPermyriad: 0,
    passive: null,
    active: {
      level: 1,
      interval: 20,
      probability: 0.8,
      duration: 8,
      baseScoreUp: 40,
      conditionalScoreUp: 40,
      condition: null,
      description: id,
    },
    special: {
      level: 1,
      duration: 0,
      support: 0,
      activationRateUp: 0,
      condition: null,
      description: id,
    },
  };
}

const leader = {
  id: "L",
  characterId: "char-L",
  characterName: "L",
  leader: {
    primaryCondition: [],
    primaryEffects: { p: 0, t: 0, s: 0, support: 0 },
    additionalCondition: [],
    additionalEffects: { p: 0, t: 0, s: 0, support: 0 },
    description: "",
  },
};
const members = ["A", "B", "C", "D", "E"].map(member);
const preparedCards = new Map([leader, ...members].map((row) => [row.id, row]));
const payload = {
  preparedCards,
  ownedCardIds: ["L", ...members.map((row) => row.id)],
  currentMembers: ["L", null, null, null, null, null],
  lockedSlots: [true, false, false, false, false, false],
  searchMusic: null,
  exactMusic: null,
  difficulty: "EXPERT",
  playMode: "manual",
  simulationTarget: "score",
  separateRole: true,
  hasExactOrder: false,
  resultCount: 1,
};

class HangingWorker {
  static instances = [];

  constructor() {
    this.listeners = new Map();
    this.terminated = false;
    HangingWorker.instances.push(this);
  }

  addEventListener(type, listener) {
    if (!this.listeners.has(type)) this.listeners.set(type, []);
    this.listeners.get(type).push(listener);
  }

  postMessage(message) {
    this.message = message;
  }

  terminate() {
    this.terminated = true;
  }
}

const originalWorker = globalThis.Worker;
try {
  globalThis.Worker = HangingWorker;

  const controller = new AbortController();
  const cancelledPromise = runOptimizationAsync(payload, {
    signal: controller.signal,
    timeoutMs: 5_000,
  });
  assert.equal(HangingWorker.instances.length, 1);
  controller.abort();
  const cancelled = await cancelledPromise;
  assert.equal(cancelled.cancelled, true, "AbortSignal should cancel the pending optimizer request");
  assert.equal(HangingWorker.instances[0].terminated, true, "cancelled Worker should terminate immediately");

  HangingWorker.instances.length = 0;
  // An invalid payload would throw if any failure path tried a main-thread
  // recomputation. The pending worker must instead end with a recoverable error.
  const fallback = await runOptimizationAsync({}, { timeoutMs: 1_000 });
  assert.equal(fallback.ok, false, "Worker watchdog must not restart the search on the UI thread");
  assert.ok(fallback.reason);
  assert.equal(HangingWorker.instances.length, 1);
  assert.equal(HangingWorker.instances[0].terminated, true, "timed-out Worker should terminate before fallback result is used");

  const checkpoint = { ok: true, results: [{ rankingValue: 123 }], searchComplete: false };
  const updates = [];
  const interrupted = runOptimizationAsync({}, { timeoutMs: 1000, onProgress: row => updates.push(row) });
  const partialWorker = HangingWorker.instances.at(-1);
  for (const listener of partialWorker.listeners.get("message")) {
    listener({ data: { id: partialWorker.message.id, ok: true, progress: true, result: checkpoint } });
  }
  assert.deepEqual(updates, [checkpoint]);
  assert.equal(partialWorker.terminated, false);
  assert.equal(await interrupted, checkpoint);
  assert.equal(partialWorker.terminated, true);

  const originalTimeout = globalThis.setTimeout;
  try {
    let scheduled = false;
    globalThis.setTimeout = (...args) => { scheduled = true; return originalTimeout(...args); };
    const stop = new AbortController();
    const unlimited = runOptimizationAsync({}, { signal: stop.signal });
    const worker = HangingWorker.instances.at(-1);
    assert.equal(worker.message.budget, null);
    assert.equal(scheduled, false, "Default search must not schedule a watchdog");
    for (const listener of worker.listeners.get("message")) {
      listener({ data: { id: worker.message.id, ok: true, progress: true, result: checkpoint } });
    }
    stop.abort();
    assert.deepEqual(await unlimited, { ...checkpoint, cancelled: true });
    assert.equal(worker.terminated, true);
  } finally {
    globalThis.setTimeout = originalTimeout;
  }

  for (const event of ["error", "message"]) {
    const promise = runOptimizationAsync({});
    const worker = HangingWorker.instances.at(-1);
    for (const listener of worker.listeners.get(event)) {
      listener({ data: { id: worker.message.id, ok: false } });
    }
    assert.equal((await promise).ok, false);
    assert.ok(worker.terminated);
  }

  const pending = runOptimizationAsync({}, { timeoutMs: 5_000 });
  const responsive = HangingWorker.instances.at(-1);
  const success = { ok: true, results: [] };
  await new Promise((resolve) => setTimeout(resolve, 10));
  for (const listener of responsive.listeners.get("message")) {
    listener({ data: { id: responsive.message.id, ok: true, result: success } });
  }
  assert.equal(await pending, success, "Use the worker's result without recomputing it");
  assert.ok(responsive.terminated);

  globalThis.Worker = class { constructor() { throw new Error("unavailable"); } };
  assert.equal((await runOptimizationAsync({})).ok, false);
  globalThis.Worker = class extends HangingWorker {
    postMessage() { throw new Error("clone failed"); }
  };
  assert.equal((await runOptimizationAsync({})).ok, false);
  const explicit = await runOptimizationAsync(payload, { preferWorker: false });
  assert.equal(explicit.ok, true, "Explicit non-worker calculation must still work after lazy import");
  assert.equal(explicit.results.length, 1);
  const beforeImport = new AbortController();
  const importing = runOptimizationAsync(payload, { preferWorker: false, signal: beforeImport.signal });
  beforeImport.abort();
  assert.equal((await importing).cancelled, true, "Cancellation during lazy import must prevent calculation");
} finally {
  if (originalWorker === undefined) delete globalThis.Worker;
  else globalThis.Worker = originalWorker;
}

console.log("optimizer client cancellation/watchdog regression: OK");
