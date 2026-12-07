import { runOptimization } from "./optimizer-core.js?v=1.3.1";

self.addEventListener("message", (event) => {
  const { id, payload, budget = 120_000 } = event.data ?? {};
  try {
    const result = runOptimization(payload, {
      deadline: performance.now() + Math.max(100, budget - 1500),
      onProgress: result => self.postMessage({ id, ok: true, progress: true, result }),
    });
    self.postMessage({ id, ok: true, result });
  } catch (error) {
    self.postMessage({ id, ok: false, error: error instanceof Error ? error.message : String(error) });
  }
});