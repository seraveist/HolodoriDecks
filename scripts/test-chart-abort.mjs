import assert from "node:assert/strict";
import { getEventListeners } from "node:events";
import { loadSelectedChart } from "../js/chart-data.js";

const chart = {
  musicId: "m-test",
  difficulty: "EXPERT",
  chartHash: "chart-hash",
  chartAssetId: "chart_m-test_expert",
  fullComboNoteCount: 1,
  normalNoteCount: 1,
};
const runtime = {
  ...chart,
  start: 0,
  end: 9,
  length: 10,
  objectSha256: "a".repeat(64),
};
const resources = {
  version: "test",
  chartsByKey: new Map([["m-test:EXPERT", chart]]),
  runtimeIndex: { source: { url: "https://example.test/runtime.json" } },
  runtimeChartsByKey: new Map([["m-test:EXPERT", runtime]]),
};

const originalFetch = globalThis.fetch;
const localResources = {
  ...resources,
  chartsByKey: new Map([["m-test:EXPERT", { ...chart, metadataPath: "./charts/m-test-EXPERT.json" }]]),
};

try {
  for (const source of [resources, localResources]) {
    const controller = new AbortController();
    const calls = [];
    let aborted = false;
    globalThis.fetch = (url, options) => new Promise((_resolve, reject) => {
      calls.push({ url: String(url), signal: options.signal });
      options.signal.addEventListener("abort", () => {
        aborted = true;
        reject(new DOMException("Aborted", "AbortError"));
      }, { once: true });
    });

    const loading = loadSelectedChart(source, "m-test", "EXPERT", { signal: controller.signal });
    controller.abort();
    assert.equal(await loading, null, "a cancelled load must not return a fallback chart");
    assert.equal(calls.length, 1);
    assert.equal(calls[0].signal, controller.signal);
    assert.equal(calls[0].url === resources.runtimeIndex.source.url, source === resources);
    assert.equal(aborted, true, "aborting the calculation should abort the chart fetch");
  }

  const controller = new AbortController();
  const calls = [];
  const reports = [];
  globalThis.fetch = async url => {
    calls.push(String(url));
    return new Response(null, { status: 503, headers: { "Retry-After": "2" } });
  };
  const loading = loadSelectedChart(localResources, "m-test", "EXPERT", {
    signal: controller.signal, onLocalResult: report => reports.push(report),
  });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(getEventListeners(controller.signal, "abort").length, 1, "waiting for Local retry");
  controller.abort();
  assert.equal(await loading, null);
  assert.equal(getEventListeners(controller.signal, "abort").length, 0);
  assert.equal(calls.length, 1, "abort during backoff must suppress both retry and Runtime");
  assert.match(calls[0], /m-test-EXPERT\.json/);
  assert.equal(reports[0].outcome, "aborted");
  assert.equal(reports[0].attempts[0].status, 503);
} finally {
  globalThis.fetch = originalFetch;
}

console.log("chart fetch AbortSignal regression: OK");
