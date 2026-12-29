import { dataAssetRequest } from "./data-assets.js?v=1.3.4";

const GENERATED_BASE = new URL("../data/generated/", import.meta.url);
const CHART_INDEX_URL = new URL("chart-index.json", GENERATED_BASE);
const SCORE_RULES_URL = new URL("live-score-rules.json", GENERATED_BASE);
const EXACT_RUNTIME_INDEX_URL = new URL("exact-runtime-index.json", GENERATED_BASE);

const RUNTIME_NOTE_TYPES = Object.freeze([
  "tap",
  "flick",
  "long_start",
  "long_end",
  "long_flick_end",
  "long_continuation",
  "long_relay",
  "damage",
]);
const SCORING_NOTE_TYPES = new Set(RUNTIME_NOTE_TYPES
  .filter(type => type !== "damage")
  .flatMap(type => [type, `critical_${type}`]));

async function fetchOptionalJson(url, { signal = null, cache = "no-store" } = {}) {
  if (signal?.aborted) return null;
  try {
    const response = await fetch(url, { cache, signal });
    if (!response.ok || signal?.aborted) return null;
    return await response.json();
  } catch {
    return null;
  }
}

function versionedUrl(url, version) {
  const result = new URL(url);
  result.searchParams.set("v", String(version));
  return result;
}

export function chartKey(musicId, difficulty) {
  return `${String(musicId ?? "")}:${String(difficulty ?? "EXPERT").toUpperCase()}`;
}

function seconds(microseconds) {
  return Math.round(Number(microseconds)) / 1_000_000;
}

function runtimeNoteName(event) {
  const code = Number(event?.[1]);
  const critical = Number(event?.[2]) === 1;
  const base = RUNTIME_NOTE_TYPES[code];
  if (!base || base === "damage") throw new Error(`unsupported runtime note type: ${event?.[1]}`);
  return critical ? `critical_${base}` : base;
}

export function runtimeEntryMatchesChart(runtimeEntry, chartEntry) {
  if (!runtimeEntry || !chartEntry) return false;
  return String(runtimeEntry.musicId ?? "") === String(chartEntry.musicId ?? "")
    && String(runtimeEntry.difficulty ?? "").toUpperCase() === String(chartEntry.difficulty ?? "").toUpperCase()
    && String(runtimeEntry.chartHash ?? "") === String(chartEntry.chartHash ?? "")
    && Number(runtimeEntry.fullComboNoteCount) === Number(chartEntry.fullComboNoteCount)
    && Number(runtimeEntry.normalNoteCount) === Number(chartEntry.normalNoteCount)
    && (!runtimeEntry.chartAssetId || !chartEntry.chartAssetId
      || String(runtimeEntry.chartAssetId) === String(chartEntry.chartAssetId));
}

export function chartMetadataMatchesEntry(metadata, entry) {
  if (!metadata || !entry) return false;
  if (metadata.musicId !== entry.musicId
    || String(metadata.difficulty ?? "").toUpperCase() !== String(entry.difficulty ?? "").toUpperCase()
    || metadata.chartHash !== entry.chartHash
    || Number(metadata.fullComboNoteCount) !== Number(entry.fullComboNoteCount)
    || (entry.chartAssetId && metadata.chartAssetId !== entry.chartAssetId)) return false;
  const { notes, skills } = metadata;
  if (!Array.isArray(notes) || !notes.length || notes.length !== Number(entry.fullComboNoteCount)
    || !Array.isArray(skills)) return false;
  const shortChart = entry.musicId === "m9999" && skills.length < 5
    && /^[a-f0-9]{64}$/.test(metadata.susSha256 ?? "")
    && Array.isArray(metadata.sourceSpSlots) && metadata.sourceSpSlots.length === skills.length
    && skills.every((skill, i) => skill?.slot === metadata.sourceSpSlots[i] && Number.isInteger(skill.slot)
      && skill.slot >= 1 && skill.slot <= 5 && (!i || skill.slot > skills[i - 1].slot));
  if (skills.length !== 5 && !shortChart) return false;
  if (!notes.every((note, index) => Array.isArray(note) && SCORING_NOTE_TYPES.has(note[0])
    && Number.isFinite(note[1]) && note[1] >= 0
    && (index === 0 || note[1] >= notes[index - 1][1]))) return false;
  return skills.every((skill, index) => (shortChart || skill?.slot === index + 1)
    && Number.isFinite(skill.time) && skill.time >= 0
    && Number.isInteger(skill.combo) && skill.combo >= 0 && skill.combo <= notes.length
    && (index === 0 || (skill.time > skills[index - 1].time && skill.combo >= skills[index - 1].combo)));
}

export function convertRuntimeChartObject(sourceChart, chartEntry) {
  const key = chartKey(chartEntry?.musicId, chartEntry?.difficulty);
  if (String(sourceChart?.songId ?? "") !== String(chartEntry?.musicId ?? "")) {
    throw new Error(`${key}: runtime music id mismatch`);
  }
  if (String(sourceChart?.difficulty ?? "").toUpperCase() !== String(chartEntry?.difficulty ?? "").toUpperCase()) {
    throw new Error(`${key}: runtime difficulty mismatch`);
  }
  if (String(sourceChart?.upstreamChartHash ?? "") !== String(chartEntry?.chartHash ?? "")) {
    throw new Error(`${key}: runtime chart hash mismatch`);
  }
  if (Number(sourceChart?.fullComboNoteCount) !== Number(chartEntry?.fullComboNoteCount)) {
    throw new Error(`${key}: runtime full-combo mismatch`);
  }
  if (Number(sourceChart?.normalNoteCount) !== Number(chartEntry?.normalNoteCount)) {
    throw new Error(`${key}: runtime normal-note mismatch`);
  }
  if (sourceChart?.chartAssetId && chartEntry?.chartAssetId
    && String(sourceChart.chartAssetId) !== String(chartEntry.chartAssetId)) {
    throw new Error(`${key}: runtime chart asset mismatch`);
  }

  const events = sourceChart?.events;
  const specialMarkers = sourceChart?.specialMarkerMicroseconds;
  const specialCombos = sourceChart?.specialStartsAtCombo;
  if (!Array.isArray(events) || events.length !== Number(chartEntry.fullComboNoteCount)) {
    throw new Error(`${key}: runtime event count mismatch`);
  }
  if (!Array.isArray(specialMarkers) || specialMarkers.length !== 5
    || !Array.isArray(specialCombos) || specialCombos.length !== 5) {
    throw new Error(`${key}: runtime SP markers are incomplete`);
  }

  const notes = events.map((event, index) => {
    const time = seconds(event?.[0]);
    if (!Number.isFinite(time) || time < 0) throw new Error(`${key}: invalid runtime note time`);
    if (index > 0 && time < seconds(events[index - 1]?.[0])) throw new Error(`${key}: runtime notes are not chronological`);
    return [runtimeNoteName(event), time];
  });
  const skills = specialMarkers.map((marker, index) => {
    const time = seconds(marker);
    const combo = Number(specialCombos[index]);
    if (!Number.isFinite(time) || time < 0 || !Number.isInteger(combo) || combo < 0) {
      throw new Error(`${key}: invalid runtime SP marker`);
    }
    if (index > 0 && time <= seconds(specialMarkers[index - 1])) {
      throw new Error(`${key}: runtime SP markers are not chronological`);
    }
    return { slot: index + 1, time, combo };
  });
  const marker = sourceChart?.feverMarkerMicroseconds;
  const fever = marker && Number.isFinite(Number(marker.feverStart)) && Number.isFinite(Number(marker.feverEnd))
    ? { start: seconds(marker.feverStart), end: seconds(marker.feverEnd) }
    : null;
  if (fever && fever.end <= fever.start) throw new Error(`${key}: invalid runtime Fever window`);

  const metadata = {
    version: 1,
    musicId: chartEntry.musicId,
    difficulty: chartEntry.difficulty,
    chartHash: chartEntry.chartHash ?? null,
    chartAssetId: chartEntry.chartAssetId ?? null,
    fullComboNoteCount: Number(chartEntry.fullComboNoteCount) || notes.length,
    notes,
    skills,
    fever,
    feverCharge: marker && Number.isFinite(Number(marker.chargeStart)) && Number.isFinite(Number(marker.chargeEnd))
      ? { start: seconds(marker.chargeStart), end: seconds(marker.chargeEnd) }
      : null,
    waveOffsetMicroseconds: Number(sourceChart?.waveOffsetMicroseconds) || 0,
    sourceRuntime: true,
    sourceChartKey: `${sourceChart.songId}:${String(sourceChart.difficulty).toLowerCase()}`,
    sourceSusSha256: sourceChart?.source?.sus?.sha256 ?? null,
    sourceMetadataSha256: sourceChart?.source?.metadata?.sha256 ?? null,
  };
  if (!chartMetadataMatchesEntry(metadata, chartEntry)) throw new Error(`${key}: invalid runtime metadata`);
  return metadata;
}

// Only selected charts get a second transport attempt. Parse and validate once.
async function fetchChartResponse(url, { signal, range, attempts, read }) {
  for (let attempt = 0; attempt < 2; attempt++) {
    if (signal?.aborted) return null;
    const started = attempts ? performance.now() : 0;
    let response;
    let errorName;
    try {
      response = await fetch(url, range ? {
        headers: { Range: range },
        cache: attempt ? "reload" : "force-cache",
        mode: "cors", signal,
      } : { cache: "no-store", signal });
      if (read && response.ok && !signal?.aborted) await read(response);
    } catch (error) {
      errorName = error?.name;
      if (signal?.aborted || errorName === "AbortError") return null;
      if (attempt || (!range && errorName !== "TypeError" && errorName !== "NetworkError")) {
        return response ?? null;
      }
      continue;
    } finally {
      attempts?.push({
        attempt: attempt + 1, status: response?.status ?? null, errorName,
        elapsedMs: Math.round(performance.now() - started),
      });
    }
    if (attempt || ![408, 429, 500, 502, 503, 504].includes(response.status)) return response;
    const retry = response.headers.get("retry-after");
    const delay = retry === null ? 300 : /^\d+$/.test(retry)
      ? Number(retry) * 1000 : Math.max(0, Date.parse(retry) - Date.now());
    if (!Number.isFinite(delay) || delay > 2000) return response;
    try { await response.body?.cancel(); } catch { /* transport already closed */ }
    if (signal?.aborted) return null;
    await new Promise(resolve => {
      function finish() {
        clearTimeout(timer);
        signal?.removeEventListener("abort", finish);
        resolve();
      }
      const timer = setTimeout(finish, delay);
      signal?.addEventListener("abort", finish, { once: true });
    });
  }
}

async function loadRuntimeMetadata(resources, chartEntry, runtimeEntry, { signal = null } = {}) {
  if (signal?.aborted) return null;
  const sourceUrl = resources?.runtimeIndex?.source?.url;
  if (!sourceUrl || !runtimeEntryMatchesChart(runtimeEntry, chartEntry)) return null;
  const start = Number(runtimeEntry.start);
  const end = Number(runtimeEntry.end);
  const length = Number(runtimeEntry.length);
  const expectedSha = runtimeEntry.objectSha256;
  if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) || !Number.isSafeInteger(length)
    || start < 0 || end < start || length !== end - start + 1
    || typeof expectedSha !== "string" || !/^[0-9a-f]{64}$/.test(expectedSha)
    || !globalThis.crypto?.subtle) return null;

  const response = await fetchChartResponse(sourceUrl, { signal, range: `bytes=${start}-${end}` });
  if (!response) return null;
  // GitHub Raw does not expose Content-Range to cross-origin browser scripts.
  // The mandatory digest binds the returned bytes to this chart even then.
  const contentRange = response.headers.get("content-range");
  if (signal?.aborted || response.status !== 206 || (contentRange !== null
    && !new RegExp(`^bytes ${start}-${end}/(?:[0-9]+|\\*)$`, "i").test(contentRange))) {
    try { await response.body?.cancel(); } catch { /* ignore */ }
    return null;
  }

  try {
    const bytes = await response.arrayBuffer();
    if (signal?.aborted || bytes.byteLength !== length) return null;
    const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes);
    const actualSha = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
    if (signal?.aborted || actualSha !== expectedSha) return null;
    const sourceChart = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes));
    return convertRuntimeChartObject(sourceChart, chartEntry);
  } catch {
    return null;
  }
}

export async function loadChartResources(manifest = {}) {
  const version = manifest.source_commit || manifest.master_version || Date.now();
  const [index, scoreRules, runtimeIndex] = await Promise.all(
    [CHART_INDEX_URL, SCORE_RULES_URL, EXACT_RUNTIME_INDEX_URL].map(url => {
      const request = dataAssetRequest(url, manifest);
      return fetchOptionalJson(request.url, { cache: request.cache });
    }),
  );
  const charts = index?.charts && typeof index.charts === "object" ? index.charts : {};
  const runtimeCharts = runtimeIndex?.charts && typeof runtimeIndex.charts === "object" ? runtimeIndex.charts : {};
  return {
    version,
    index: index ?? { version: 1, charts: {}, chart_count: 0, exact_metadata_count: 0 },
    scoreRules: scoreRules ?? null,
    chartsByKey: new Map(Object.entries(charts)),
    runtimeIndex: runtimeIndex ?? null,
    runtimeChartsByKey: new Map(Object.entries(runtimeCharts)),
  };
}

export async function loadSelectedChart(resources, musicId, difficulty, { signal = null, onLocalResult } = {}) {
  if (!resources || !musicId || signal?.aborted) return null;
  const key = chartKey(musicId, difficulty);
  const entry = resources.chartsByKey.get(key);
  if (!entry) return null;

  if (entry.metadataPath) {
    const metadataUrl = versionedUrl(new URL(entry.metadataPath, CHART_INDEX_URL), resources.version);
    const attempts = onLocalResult ? [] : undefined;
    let metadata, failure;
    const response = await fetchChartResponse(metadataUrl, {
      signal, attempts,
      async read(reply) {
        try {
          metadata = await reply.json();
          failure = undefined;
        } catch (error) {
          failure = error?.name === "SyntaxError" ? "invalid-json" : "body-read-error";
          if (failure === "body-read-error") throw error;
        }
      },
    });
    if (!response) failure = "network-error";
    else if (!response.ok) failure = "http-error";
    else if (!signal?.aborted && !failure && !chartMetadataMatchesEntry(metadata, entry)) failure = "invalid-metadata";
    onLocalResult?.({ url: metadataUrl.href, attempts, outcome: signal?.aborted ? "aborted" : failure ?? "ok" });
    if (signal?.aborted) return null;
    if (!failure) return { ...entry, metadata };
  }

  const runtimeEntry = resources.runtimeChartsByKey?.get(key);
  const metadata = runtimeEntry ? await loadRuntimeMetadata(resources, entry, runtimeEntry, { signal }) : null;
  if (signal?.aborted) return null;
  return { ...entry, metadata: metadata ?? null };
}

// Deduplicate concurrent requests. A failed load remains retryable.
export function createChartResourcesLoader(manifest, load = loadChartResources) {
  let pending = null;
  return function ensureChartResources() {
    if (!pending) {
      pending = Promise.resolve().then(() => load(manifest)).then(resources => {
        if (!resources?.index?.chart_count || !resources?.scoreRules || resources.runtimeIndex === null) pending = null;
        return resources;
      }, error => {
        pending = null;
        throw error;
      });
    }
    return pending;
  };
}
