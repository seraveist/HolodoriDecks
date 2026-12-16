// Master definitions are authoritative. ID parsing is only for archived snapshots.
export function skillTarget(targetId, masterRefs = null) {
  const id = String(targetId ?? "");
  if (masterRefs?.targets) {
    const row = masterRefs.targets[id];
    if (!row) return null;
    const type = String(row.type ?? "");
    const count = Number(row.targetCount ?? 0) || 5;
    if (!Number.isInteger(count) || count < 1 || count > 5) return null;
    if (type.endsWith("_ALL")) return { kind: "all", count: 5 };
    if (type.endsWith("_SELF")) return { kind: "self", count: 1 };
    if (type.endsWith("_ATTRIBUTE")) {
      const match = /ATTRIBUTE_(\d+)$/.exec(row.cardAttributeType ?? "");
      return match ? { kind: "attribute", value: Number(match[1]), count } : null;
    }
    if (type.endsWith("_CHARACTER_GROUPING") && row.characterGroupingId) {
      return { kind: "group", value: row.characterGroupingId, count };
    }
    return null;
  }
  if (id.endsWith("live_skill_effect_target-all")) return { kind: "all", count: 5 };
  if (id.endsWith("live_skill_effect_target-self")) return { kind: "self", count: 1 };
  let match = /live_skill_effect_target-attribute-attribute_(\d+)-(\d+)$/.exec(id);
  if (match) return { kind: "attribute", value: Number(match[1]), count: Number(match[2]) };
  match = /live_skill_effect_target-character_grouping-(.+)-(\d+)$/.exec(id);
  return match ? { kind: "group", value: match[1], count: Number(match[2]) } : null;
}
