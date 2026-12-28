import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { isDeepStrictEqual } from "node:util";

export function productionChanges(base = process.env.PREVIOUS_DEPLOYMENT, head = process.env.DEPLOYMENT_SHA) {
  if (!base) return { charts: [], portraits: [] }; // Periodic health samples.
  for (const sha of [base, head]) assert.match(sha, /^[0-9a-f]{40}$/);
  const git = (...args) => execFileSync("git", args, { encoding: "utf8", maxBuffer: 16 << 20 });
  if (base === head) base = head + "^"; // Explicit verification after propagation.
  const files = new Set(git("diff", "--name-only", "--no-renames", base, head, "--", "assets", "data/generated").trim().split("\n"));
  const portraits = [...files].filter(path => /^assets\/(cards|characters)\/[\w-]+\.webp$/.test(path));
  const changed = new Set();
  const index = (sha, name) => JSON.parse(git("show", sha + ":data/generated/" + name + ".json")).charts;
  for (const name of ["chart-index", "exact-runtime-index"]) {
    const before = index(base, name), after = index(head, name);
    for (const [key, row] of Object.entries(after)) {
      if (!isDeepStrictEqual(before[key], row) ||
          (row.metadataPath && files.has("data/generated/" + row.metadataPath.slice(2)))) changed.add(key);
    }
    for (const key of Object.keys(before)) if (!after[key]) changed.add(key);
  }
  return { charts: [...changed], portraits };
}
