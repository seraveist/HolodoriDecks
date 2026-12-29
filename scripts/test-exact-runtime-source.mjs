import { createHash } from "node:crypto";
import fs from "node:fs";
import assert from "node:assert/strict";
import {
  chartKey,
  chartMetadataMatchesEntry,
  convertRuntimeChartObject,
  loadSelectedChart,
  runtimeEntryMatchesChart,
} from "../js/chart-data.js";

const chartEntry = {
  musicId: "mtest",
  difficulty: "EXPERT",
  chartHash: "hash-test",
  chartAssetId: "chart_mtest_expert",
  fullComboNoteCount: 3,
  normalNoteCount: 2,
  metadataPath: null,
};
const sourceChart = {
  songId: "mtest",
  difficulty: "expert",
  upstreamChartHash: "hash-test",
  chartAssetId: "chart_mtest_expert",
  fullComboNoteCount: 3,
  normalNoteCount: 2,
  events: [
    [1_000_000, 0, 0],
    [2_000_000, 0, 1],
    [3_000_000, 1, 0],
  ],
  specialMarkerMicroseconds: [500_000, 1_500_000, 2_500_000, 3_500_000, 4_500_000],
  specialStartsAtCombo: [0, 1, 2, 3, 3],
  feverMarkerMicroseconds: {
    chargeStart: 2_000_000,
    chargeEnd: 2_500_000,
    feverStart: 3_000_000,
    feverEnd: 4_000_000,
  },
  source: {
    sus: { sha256: "sus-sha" },
    metadata: { sha256: "metadata-sha" },
  },
};

assert.equal(chartKey("mtest", "expert"), "mtest:EXPERT");
assert.equal(runtimeEntryMatchesChart({ ...chartEntry }, chartEntry), true);
assert.equal(runtimeEntryMatchesChart({ ...chartEntry, chartHash: "other" }, chartEntry), false);

const converted = convertRuntimeChartObject(sourceChart, chartEntry);
assert.deepEqual(converted.notes, [
  ["tap", 1],
  ["critical_tap", 2],
  ["flick", 3],
]);
assert.equal(converted.skills.length, 5);
assert.deepEqual(converted.skills[0], { slot: 1, time: 0.5, combo: 0 });
assert.deepEqual(converted.fever, { start: 3, end: 4 });
assert.deepEqual(converted.feverCharge, { start: 2, end: 2.5 });
assert.equal(converted.sourceRuntime, true);
assert.equal(chartMetadataMatchesEntry(converted, chartEntry), true);

assert.throws(() => convertRuntimeChartObject({
  ...sourceChart,
  events: [[1_000_000, 7, 0], [2_000_000, 0, 0], [3_000_000, 1, 0]],
}, chartEntry), /unsupported runtime note type/);
assert.throws(() => convertRuntimeChartObject({ ...sourceChart, upstreamChartHash: "stale" }, chartEntry), /chart hash mismatch/);

const sourceText = JSON.stringify(sourceChart);
const end = 10 + Buffer.byteLength(sourceText) - 1;
const contentRange = `bytes 10-${end}/${end + 1}`;
let reply = [sourceText, { status: 206, headers: { "Content-Range": contentRange } }];
let requests = 0;
const originalFetch = globalThis.fetch;
globalThis.fetch = async (url, options = {}) => {
  requests += 1;
  assert.equal(String(url), "https://example.test/pinned.json");
  assert.equal(options.headers?.Range, `bytes=10-${end}`);
  return new Response(...reply);
};

try {
  const runtimeEntry = {
    ...chartEntry,
    start: 10,
    end,
    length: Buffer.byteLength(sourceText),
    objectSha256: createHash("sha256").update(sourceText).digest("hex"),
  };
  const resources = {
    version: "test",
    chartsByKey: new Map([["mtest:EXPERT", chartEntry]]),
    runtimeIndex: { source: { url: "https://example.test/pinned.json" } },
    runtimeChartsByKey: new Map([["mtest:EXPERT", runtimeEntry]]),
  };
  const result = await loadSelectedChart(resources, "mtest", "EXPERT");
  assert.equal(requests, 1);
  assert.equal(result.metadata.sourceRuntime, true);
  assert.equal(result.metadata.notes.length, 3);

  reply = [sourceText, { status: 206 }];
  assert.equal((await loadSelectedChart(resources, "mtest", "EXPERT")).metadata.sourceRuntime, true);
  for (const invalidReply of [
    [sourceText],
    [sourceText, { status: 206, headers: { "Content-Range": `bytes 0-${end}/${end + 1}` } }],
    [sourceText.slice(1), { status: 206 }],
    [sourceText.replace('mtest', 'mxxxx'), { status: 206 }],
  ]) {
    reply = invalidReply;
    assert.equal((await loadSelectedChart(resources, "mtest", "EXPERT")).metadata, null);
  }
  reply = [sourceText, { status: 206 }];
  const noDigest = { ...resources, runtimeChartsByKey: new Map([["mtest:EXPERT", { ...runtimeEntry, objectSha256: null }]]) };
  const beforeMissingDigest = requests;
  assert.equal((await loadSelectedChart(noDigest, "mtest", "EXPERT")).metadata, null);
  assert.equal(requests, beforeMissingDigest);

  const runtimeFetch = globalThis.fetch;
  const http = (status, retry = "0") => new Response(null, { status, headers: { "Retry-After": retry } });
  for (const [status, expected] of [[503, 2], [429, 2], [403, 1], [200, 1]]) {
    const caches = [];
    globalThis.fetch = async (url, options) => {
      caches.push(options.cache);
      return caches.length === 1 ? http(status) : runtimeFetch(url, options);
    };
    const result = await loadSelectedChart(resources, "mtest", "EXPERT");
    assert.deepEqual(caches, ["force-cache", "reload"].slice(0, expected));
    assert.equal(Boolean(result?.metadata), expected === 2);
  }
  const localResources = {
    ...resources,
    chartsByKey: new Map([["mtest:EXPERT", { ...chartEntry, metadataPath: "./charts/mtest-EXPERT.json" }]]),
  };
  const localMetadata = { ...chartEntry, notes: converted.notes, skills: converted.skills };
  const localUrl = new URL("../data/generated/charts/mtest-EXPERT.json?v=test", import.meta.url).href;
  async function checkLocal(replies, outcome) {
    const calls = [];
    const reports = [];
    const { signal } = new AbortController();
    globalThis.fetch = async (url, options) => {
      calls.push({ url: String(url), cache: options.cache, signal: options.signal });
      if (String(url) !== localUrl) return runtimeFetch(url, options);
      const reply = replies[calls.length - 1];
      if (reply instanceof Error) throw reply;
      return reply;
    };
    const selected = await loadSelectedChart(localResources, "mtest", "EXPERT", {
      signal, onLocalResult: report => reports.push(report),
    });
    const expected = replies.map(() => [localUrl, "no-store"]);
    if (outcome !== "ok") expected.push([resources.runtimeIndex.source.url, "force-cache"]);
    assert.deepEqual(calls.map(call => [call.url, call.cache]), expected);
    assert.ok(calls.every(call => call.signal === signal));
    assert.equal(reports.length, 1);
    assert.equal(reports[0].url, localUrl);
    assert.equal(reports[0].outcome, outcome);
    assert.deepEqual(reports[0].attempts.map(a => [a.attempt, a.status]),
      replies.map((reply, i) => [i + 1, reply.status ?? null]));
    assert.deepEqual(reports[0].attempts.map(a => a.errorName), replies.map(r => r instanceof Error ? r.name : r.errorName));
    assert.ok(reports[0].attempts.every(a => Number.isFinite(a.elapsedMs) && a.elapsedMs >= 0));
    assert.equal(selected.metadata.notes.length, 3);
    assert.equal(selected.metadata.skills.length, 5);
    assert.equal(Boolean(selected.metadata.sourceRuntime), outcome !== "ok");
  }

  await checkLocal([Response.json(localMetadata)], "ok");
  for (const status of [408, 429, 500, 502, 503, 504]) {
    await checkLocal([http(status), Response.json(localMetadata)], "ok");
  }
  await checkLocal([new TypeError("Failed to fetch"), Response.json(localMetadata)], "ok");
  await checkLocal([new TypeError("offline"), new TypeError("offline")], "network-error");
  await checkLocal([http(503), http(503)], "http-error");
  await checkLocal([http(429, "3")], "http-error");
  await checkLocal([http(503, "invalid")], "http-error");
  for (const status of [403, 404]) await checkLocal([http(status)], "http-error");
  await checkLocal([new Response("{")], "invalid-json");
  await checkLocal([http(503), new Response("{")], "invalid-json");
  const interrupted = { ok: true, status: 200, errorName: "TypeError", json: async () => { throw new TypeError("body interrupted"); } };
  await checkLocal([interrupted, Response.json(localMetadata)], "ok");
  await checkLocal([interrupted, interrupted], "body-read-error");
  await checkLocal([http(503), interrupted], "body-read-error");
  const brokenMetadata = [
    { ...localMetadata, chartHash: "old" },
    { ...localMetadata, difficulty: "HARD" },
    { ...localMetadata, notes: converted.notes.slice(1) },
    { ...localMetadata, notes: [...converted.notes].reverse() },
    { ...localMetadata, notes: [["unknown", 1], ...converted.notes.slice(1)] },
    { ...localMetadata, skills: converted.skills.slice(1) },
    { ...localMetadata, skills: converted.skills.map(s => ({ ...s, slot: 1 })) },
    { ...localMetadata, skills: converted.skills.map(s => ({ ...s, combo: 999 })) },
  ];
  for (const metadata of brokenMetadata) {
    await checkLocal([Response.json(metadata)], "invalid-metadata");
  }
  globalThis.fetch = async (url) => String(url).includes("mtest-EXPERT.json")
    ? { ok: true, json: async () => brokenMetadata[0] }
    : http(503);
  const fallback = await loadSelectedChart(localResources, "mtest", "EXPERT");
  assert.equal(fallback.metadata, null);
  assert.equal(fallback.fullComboNoteCount, chartEntry.fullComboNoteCount);
  globalThis.fetch = runtimeFetch;

  const staleResources = {
    ...resources,
    runtimeChartsByKey: new Map([["mtest:EXPERT", { ...runtimeEntry, chartHash: "stale" }]]),
  };
  const beforeStale = requests;
  const stale = await loadSelectedChart(staleResources, "mtest", "EXPERT");
  assert.equal(requests, beforeStale, "stale range entry should be rejected before network access");
  assert.equal(stale.metadata, null);
} finally {
  globalThis.fetch = originalFetch;
}

console.log("exact runtime source tests: OK");


const actualRuntime = JSON.parse(fs.readFileSync(new URL("../data/generated/exact-runtime-index.json", import.meta.url), "utf8"));
const actualCharts = JSON.parse(fs.readFileSync(new URL("../data/generated/chart-index.json", import.meta.url), "utf8"));
assert.equal(actualRuntime.currentMasterSourceCommit, actualCharts.source_commit);
assert.equal(actualRuntime.currentMasterChartCount, actualCharts.chart_count);
assert.equal(actualRuntime.runtimeExactCount, Object.keys(actualRuntime.charts ?? {}).length);
for (const [key, runtime] of Object.entries(actualRuntime.charts ?? {})) {
  assert.equal(runtimeEntryMatchesChart(runtime, actualCharts.charts?.[key]), true, `${key}: runtime/master mismatch`);
  assert.match(runtime.objectSha256, /^[0-9a-f]{64}$/, `${key}: missing Runtime object digest`);
}
console.log(`exact runtime index coherence: ${actualRuntime.runtimeExactCount}/${actualRuntime.currentMasterChartCount}`);

// Production's dual-source sample must wait for valid Local data even when Runtime is available.
const sampleKey = "m0049:EXPERT";
const sampleEntry = actualCharts.charts[sampleKey];
const sampleUrl = new URL(sampleEntry.metadataPath, new URL("../data/generated/chart-index.json", import.meta.url));
const sampleMetadata = JSON.parse(fs.readFileSync(sampleUrl, "utf8"));
const sampleRequests = [];
try {
  const pending = Promise.withResolvers();
  globalThis.fetch = async url => {
    sampleRequests.push(String(url));
    return pending.promise;
  };
  const loading = loadSelectedChart({
    version: actualCharts.source_commit,
    chartsByKey: new Map([[sampleKey, sampleEntry]]),
    runtimeIndex: actualRuntime,
    runtimeChartsByKey: new Map([[sampleKey, actualRuntime.charts[sampleKey]]]),
  }, "m0049", "EXPERT");
  await new Promise(resolve => setImmediate(resolve));
  pending.resolve(Response.json(sampleMetadata));
  const selected = await loading;
  assert.deepEqual(sampleRequests, [`${sampleUrl.href}?v=${actualCharts.source_commit}`]);
  assert.ok(!selected.metadata.sourceRuntime);
  assert.equal(selected.metadata.notes.length, 720);
  assert.equal(selected.metadata.skills.length, 5);
} finally {
  globalThis.fetch = originalFetch;
}
