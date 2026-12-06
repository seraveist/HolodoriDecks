import { formatNumber as formatLocaleNumber, getLocale, t } from "../i18n.js?v=1.3.1";
import {
  ATTRIBUTE_META,
  attributeStyle,
  cleanGameMarkup,
  escapeHtml,
  renderLandscapeCardArt,
  wirePortraitFallback,
} from "./cards.js?v=1.3.1";
import { getSlotLabel } from "./member.js?v=1.3.1";
import { requiredElement } from "./dom.js?v=1.3.1";
import { calculationSettings } from "../calculation-mode.js?v=1.3.1";

const HOLIDAY_LUNA_ID = "card-00028-5-uniq-0121-00";
const HOLIDAY_CONDITIONAL_SPECIAL_IDS = new Set([
  HOLIDAY_LUNA_ID,
  "card-04003-5-uniq-0122-00",
  "card-04013-5-uniq-0123-00",
]);

const LOCAL_COPY = Object.freeze({
  ko: {
    notSelected: "미선택",
    overallPower: "종합력",
    leaderOutfit: "의상 스킬",
    boardEffect: "Holo멤버 보드 효과",
    passiveSkill: "패시브 스킬",
    memoryEffect: "메모리 효과",
    memberEnhancement: "멤버 강화 보너스",
    selectedSongAverage: "악곡 기대 스코어",
    potentialSongScore: "악곡 최대 스코어",
    songMeta: (duration, notes, mode, accuracy) => `${duration}초 · ${accuracy === "estimated" ? "약 " : ""}${notes}노트 · ${mode === "auto" ? "AUTO 플레이" : "수동 ALL PERFECT"}`,
    chartExact: "실제 채보 노트·SP 순서 반영",
    chartMaster: "Master 풀콤보 노트 수 반영 · SP 타이밍 근사",
    chartEstimated: "노트 밀도 추정",
    lamyTarget: "라미 리더의 5기생 대상은 기본 종합력 상위 2명으로 계산합니다. 3명 이상일 때의 선택 순서는 실측 전입니다.",
    koyoriSupport: "코요리의 액티브 서포트는 자신과 동시에 발동한 액티브에 적용하는 모형입니다.",
    holidaySpecialAssumption: "홀리데이 SP는 조건 충족 시 조건부 서포트 값으로 계산합니다. 인게임 미검증입니다.",
    holidayLunaAssumption: "루나 발동률 보정은 기본 종합력 상위 큐트 2명에 상대 배율로 적용하며, 라이프는 1000으로 가정합니다.",
    specialTimeline: "스페셜 스킬 발동 순서",
    inactivePrefix: "비활성",
    skillInfoAria: (name) => `${name} 스킬 정보 보기`,
    duplicateInterval: "동일 주기 중복",
    activationSuccess: "발동 성공 시",
    expectedCoverage: "예상 커버율",
    memberTimelineAria: (name, interval, duration, coverage) => `${name} · ${interval}마다 발동 판정 · 성공 시 ${duration} 유지 · 예상 커버율 ${coverage}`,
    overlap: (count) => `${count}명 중복`,
    activationWindow: "발동 구간",
    teamAll: "팀 전체",
    teamCoverage: "팀 전체 예상 커버율",
    teamTimelineAria: (coverage, overlap) => `팀 전체 예상 커버율 ${coverage} · 중복 가능 구간 ${overlap}`,
    skillInformation: "스킬 정보",
    timelineTitle: "스킬 발동 구간",
    timelineNote: "청록은 발동 구간, 빨강은 중복 가능 구간입니다.",
    member: "멤버",
    songProgress: "곡 진행",
    expectedAverageScore: "악곡 기대 스코어",
    potentialUnitScore: "잠재 유닛 스코어",
    detailsShow: "+ 상세 보기",
    detailsHide: "- 접기",
    searchExact: "전체 조합 검사",
    searchApproximate: "유력 조합 탐색",
    searchScope: (search, decks, orders, expanded) => `${search} · ${decks}개 편성의 ${orders}가지 배치 비교${expanded ? " · 근접 후보 확대" : ""}`,
    recommendationAria: (rank) => `추천 TOP ${rank} 편성 카드`,
  },
  en: {
    notSelected: "Not selected",
    overallPower: "Overall Power",
    leaderOutfit: "Outfit Skill",
    boardEffect: "Holo Member Board Effect",
    passiveSkill: "Passive Skill",
    memoryEffect: "Memory Effect",
    memberEnhancement: "Member Enhancement Bonus",
    selectedSongAverage: "Expected Song Score",
    potentialSongScore: "Maximum Song Score",
    songMeta: (duration, notes, mode, accuracy) => `${duration}s · ${accuracy === "estimated" ? "approx. " : ""}${notes} notes · ${mode === "auto" ? "AUTO Play" : "Manual ALL PERFECT"}`,
    chartExact: "Exact chart notes and SP order applied",
    chartMaster: "Master full-combo note count applied · SP timing approximated",
    chartEstimated: "Estimated from note density",
    lamyTarget: "Lamy targets the two fifth-generation members with the highest base power. Selection among three or more is unverified.",
    koyoriSupport: "Koyori’s active support is modeled on her own and overlapping scoring actives.",
    holidaySpecialAssumption: "Holiday SP uses the conditional support value when its condition is met. This rule is unverified in-game.",
    holidayLunaAssumption: "Luna’s model uses a relative activation-rate boost for the two Cute members with the highest base power, and assumes 1,000 life.",
    specialTimeline: "Special Skill Order",
    inactivePrefix: "Inactive",
    skillInfoAria: (name) => `View skill information for ${name}`,
    duplicateInterval: "Duplicate activation cycle",
    activationSuccess: "if activated",
    expectedCoverage: "Expected coverage",
    memberTimelineAria: (name, interval, duration, coverage) => `${name} · activation check every ${interval} · lasts ${duration} on success · expected coverage ${coverage}`,
    overlap: (count) => `${count} overlapping members`,
    activationWindow: "activation window",
    teamAll: "Whole Team",
    teamCoverage: "Team expected coverage",
    teamTimelineAria: (coverage, overlap) => `Team expected coverage ${coverage} · possible overlap ${overlap}`,
    skillInformation: "Skill Information",
    timelineTitle: "Skill Activation Windows",
    timelineNote: "Teal shows activation windows; red shows possible overlap.",
    member: "Member",
    songProgress: "Song Progress",
    expectedAverageScore: "Expected Song Score",
    potentialUnitScore: "Potential Unit Score",
    detailsShow: "+ View Details",
    detailsHide: "- Collapse",
    searchExact: "All eligible compositions screened",
    searchApproximate: "Promising compositions screened",
    searchScope: (search, decks, orders, expanded) => `${search} · ${orders} orders compared across ${decks} decks${expanded ? " · Close candidates expanded" : ""}`,
    recommendationAria: (rank) => `Recommended TOP ${rank} deck cards`,
  },
  ja: {
    notSelected: "未選択",
    overallPower: "総合力",
    leaderOutfit: "衣装スキル",
    boardEffect: "Holoメンバーボード効果",
    passiveSkill: "パッシブスキル",
    memoryEffect: "メモリー効果",
    memberEnhancement: "メンバー強化ボーナス",
    selectedSongAverage: "楽曲期待スコア",
    potentialSongScore: "楽曲最大スコア",
    songMeta: (duration, notes, mode, accuracy) => `${duration}秒 · ${accuracy === "estimated" ? "約" : ""}${notes}ノーツ · ${mode === "auto" ? "AUTOプレイ" : "手動 ALL PERFECT"}`,
    chartExact: "実譜面ノーツ・SP順序を反映",
    chartMaster: "Masterのフルコンボ数を反映 · SP時刻は近似",
    chartEstimated: "ノーツ密度から推定",
    lamyTarget: "ラミィの衣装は基礎総合力が高い5期生2人を対象とします。3人以上の選出順は実機未検証です。",
    koyoriSupport: "こよりのアクティブサポートは自身および同時発動のスコアアップに適用するモデルです。",
    holidaySpecialAssumption: "ホリデーSPは条件成立時に条件付きサポート値を使用します。この仕様は実機未検証です。",
    holidayLunaAssumption: "ルーナは基礎総合力が高いキュート2人に発動率を倍率で補正し、ライフは1000と仮定します。",
    specialTimeline: "スペシャルスキル発動順",
    inactivePrefix: "非発動",
    skillInfoAria: (name) => `${name}のスキル情報を表示`,
    duplicateInterval: "同一周期の重複",
    activationSuccess: "発動成功時",
    expectedCoverage: "期待カバー率",
    memberTimelineAria: (name, interval, duration, coverage) => `${name} · ${interval}ごとに発動判定 · 成功時${duration}継続 · 期待カバー率 ${coverage}`,
    overlap: (count) => `${count}人重複`,
    activationWindow: "発動区間",
    teamAll: "チーム全体",
    teamCoverage: "チーム全体期待カバー率",
    teamTimelineAria: (coverage, overlap) => `チーム全体期待カバー率 ${coverage} · 重複可能区間 ${overlap}`,
    skillInformation: "スキル情報",
    timelineTitle: "スキル発動区間",
    timelineNote: "青緑は発動区間、赤は重複可能区間です。",
    member: "メンバー",
    songProgress: "楽曲進行",
    expectedAverageScore: "楽曲期待スコア",
    potentialUnitScore: "潜在ユニットスコア",
    detailsShow: "+ 詳細を見る",
    detailsHide: "- 閉じる",
    searchExact: "全編成を一次評価",
    searchApproximate: "有力な編成を一次評価",
    searchScope: (search, decks, orders, expanded) => `${search} · ${decks}編成の${orders}通りの配置を比較${expanded ? " · 僅差の候補を拡大" : ""}`,
    recommendationAria: (rank) => `おすすめ TOP ${rank} 編成カード`,
  },
});

function copy() {
  return LOCAL_COPY[getLocale()] ?? LOCAL_COPY.ko;
}

function statLabel(stat) {
  if (stat === "p") return t("target.performance");
  if (stat === "t") return t("target.technique");
  return t("target.sense");
}

function formatNumber(value) {
  return formatLocaleNumber(Math.round(Number(value) || 0));
}

function formatPercent(value, digits = 1) {
  return `${Number(value || 0).toFixed(digits)}%`;
}

function formatSeconds(value) {
  const seconds = Math.max(0, Number(value) || 0);
  return t("common.seconds", { value: Number.isInteger(seconds) ? seconds : seconds.toFixed(1) });
}

export function activationTimeline(row, totalDuration) {
  const timelineDuration = Math.max(1, Number(totalDuration) || 1);
  const exactChecks = Array.isArray(row?.activationChecks) ? row.activationChecks : [];
  if (exactChecks.length) {
    return exactChecks.map((check) => {
      const start = Math.max(0, Number(check?.time) || 0);
      const end = Math.min(timelineDuration, Math.max(start, Number(check?.end) || start));
      return {
        start,
        end,
        probability: Math.max(0, Math.min(1, Number(check?.probability) || 0)),
        startPercent: start / timelineDuration * 100,
        widthPercent: (end - start) / timelineDuration * 100,
      };
    }).filter((window) => window.end > window.start);
  }
  const interval = Math.max(0.001, Number(row?.interval) || timelineDuration);
  const activeDuration = Math.max(0, Number(row?.duration) || 0);
  const checks = Math.max(0, Math.floor(Number(row?.checks) || timelineDuration / interval));
  const probability = Math.max(0, Math.min(1, Number(row?.effectiveProbability) || 0));
  const windows = [];
  for (let check = 1; check <= checks; check += 1) {
    const start = check * interval;
    if (start >= timelineDuration || activeDuration <= 0) continue;
    const end = Math.min(timelineDuration, start + activeDuration);
    if (end <= start) continue;
    windows.push({
      start,
      end,
      probability,
      startPercent: start / timelineDuration * 100,
      widthPercent: (end - start) / timelineDuration * 100,
    });
  }
  return windows;
}

export function teamActivationTimeline(rows, totalDuration) {
  const duration = Math.max(1, Number(totalDuration) || 1);
  const events = [];
  let windowId = 0;
  rows.forEach((row, rowIndex) => {
    activationTimeline(row, duration).forEach((window) => {
      const id = windowId++;
      events.push({ time: window.start, id, rowIndex, probability: window.probability, delta: 1 });
      events.push({ time: window.end, id, rowIndex, probability: window.probability, delta: -1 });
    });
  });
  events.sort((left, right) => left.time - right.time || left.delta - right.delta);

  const activeWindows = new Map();
  const segments = [];
  let cursor = 0;
  let eventIndex = 0;
  while (eventIndex < events.length) {
    const time = Math.max(0, Math.min(duration, events[eventIndex].time));
    if (time > cursor && activeWindows.size) {
      const activeRows = new Set([...activeWindows.values()].map((event) => event.rowIndex));
      const probability = 1 - [...activeWindows.values()].reduce((noneActive, event) => (
        noneActive * (1 - Math.max(0, Math.min(1, Number(event.probability) || 0)))
      ), 1);
      segments.push({
        start: cursor,
        end: time,
        count: activeRows.size,
        probability,
        startPercent: cursor / duration * 100,
        widthPercent: (time - cursor) / duration * 100,
      });
    }
    cursor = time;
    while (eventIndex < events.length
      && Math.max(0, Math.min(duration, events[eventIndex].time)) === time) {
      const event = events[eventIndex];
      if (event.delta > 0) activeWindows.set(event.id, event);
      else activeWindows.delete(event.id);
      eventIndex += 1;
    }
  }

  const expectedCoverage = segments.reduce((sum, segment) => (
    sum + (segment.end - segment.start) / duration * segment.probability
  ), 0);
  const overlapCoverage = segments.reduce((sum, segment) => (
    sum + (segment.count > 1 ? (segment.end - segment.start) / duration : 0)
  ), 0);
  return { segments, expectedCoverage, overlapCoverage };
}

function cardProfile(state, card) {
  const setting = state.ownedCardSettings?.[card.id];
  return setting ? `${state.levelMode === "max" ? "MAX" : `Lv${setting.level}`} · ${t("card.potential")} ${setting.potential}` : "";
}

function resultCard(card, index, state, fixed) {
  const slot = getSlotLabel(index);
  if (!card) {
    return `<div class="result-card empty"><div><span class="result-empty-mark">＋</span>${escapeHtml(slot)}<br>${escapeHtml(copy().notSelected)}</div></div>`;
  }
  const attribute = ATTRIBUTE_META[Number(card.attribute)] ?? ATTRIBUTE_META[1];
  const leaderBadge = index === 0 ? `<span class="result-card-role is-leader">${t("slot.leader")}</span>` : "";
  return `<article class="result-card${fixed ? " is-fixed" : ""}">
    ${renderLandscapeCardArt(card, { showMeta: false })}
    <div class="result-card-copy" style="${attributeStyle(card)}">
      <div class="result-card-meta">
        ${leaderBadge}
        <span class="result-card-level card-copy-meta">${escapeHtml(cardProfile(state, card))}</span>
        <span class="result-card-attribute" aria-label="${escapeHtml(t("card.typeAria", { type: attribute.name }))}"><img src="${attribute.icon}" alt="">${escapeHtml(attribute.name)}</span>
      </div>
      <div class="result-card-identity">
        <div class="result-card-title-line">
          <span class="result-card-rarity card-copy-rarity" aria-label="${escapeHtml(t("card.rarityAria", { rarity: card.rarity }))}">★${Number(card.rarity)}</span>
          <strong class="result-card-character card-copy-character">${escapeHtml(card.character_name)}</strong>
        </div>
        <span class="result-card-name card-copy-name">${escapeHtml(card.name)}</span>
      </div>
    </div>
  </article>`;
}

function leaderDescription(card) {
  return cleanGameMarkup(card?.leader?.description) || t("card.infoNone");
}

function metric(label, value, className = "") {
  return `<div class="result-metric ${className}"><span>${escapeHtml(label)}</span><strong>${formatNumber(value)}</strong></div>`;
}

function summaryMemberGroups(cards) {
  const leader = cards[0]?.character_name ?? copy().notSelected;
  const members = cards.slice(1).map((card) => card?.character_name).filter(Boolean).join(" · ") || copy().notSelected;
  return `<div class="result-summary-members">
    <span><b class="is-leader">${t("slot.leader")}</b><strong>${escapeHtml(leader)}</strong></span>
    <span><b>${copy().member}</b><strong>${escapeHtml(members)}</strong></span>
  </div>`;
}

function calculationRow(label, value, suffix = "") {
  const formatted = suffix === "%" ? formatPercent(value) : `${formatNumber(value)}${suffix}`;
  return `<span><i>${escapeHtml(label)}</i><b>${formatted}</b></span>`;
}

function calculationBreakdown(score) {
  const power = score.detail?.power ?? {};
  const bonus = score.detail?.scoreBonus ?? {};
  const rawEnhancement = Math.max(0, Number(power.enhancement) || 0);
  const displayedEnhancement = rawEnhancement <= 1 ? 0 : rawEnhancement;
  return `
    <div class="calculation-breakdown">
      <article class="calculation-card">
        <header><span>${escapeHtml(copy().overallPower)}</span><strong>${formatNumber(score.overallPower)}</strong></header>
        <div class="calculation-rows">
          ${calculationRow(t("power.member"), power.memberParameter)}
          ${calculationRow(copy().leaderOutfit, power.outfit)}
          ${calculationRow(copy().boardEffect, power.board ?? 0)}
          ${calculationRow(copy().passiveSkill, power.passive)}
          ${calculationRow(copy().memoryEffect, power.memory ?? 0)}
          ${calculationRow(copy().memberEnhancement, displayedEnhancement)}
        </div>
      </article>
      <article class="calculation-card">
        <header><span>${t("result.scoreBonus")}</span><strong>${formatPercent(score.scoreBonusPct)}</strong></header>
        <div class="calculation-rows">
          ${calculationRow(copy().leaderOutfit, bonus.outfit ?? 0, "%")}
          ${calculationRow(t("bonus.active"), bonus.active ?? 0, "%")}
          ${calculationRow(copy().boardEffect, bonus.board ?? 0, "%")}
          ${calculationRow(copy().passiveSkill, bonus.passive, "%")}
          ${calculationRow(t("bonus.special"), bonus.special, "%")}
        </div>
      </article>
    </div>`;
}

function specialSkillTimeline(projection, label = copy().specialTimeline) {
  const windows = projection?.specialWindows ?? [];
  if (!windows.length) return "";
  return `<div class="special-skill-order"><strong>${escapeHtml(label)}</strong><ol>${windows.map((window) => `<li><b>SP ${window.slot}</b><span>${escapeHtml(window.characterName)} · ${formatSeconds(window.start)}–${formatSeconds(window.end)}</span></li>`).join("")}</ol></div>`;
}

function songProjection(score, song, difficulty) {
  const projection = score.songProjection;
  if (!projection || !song) return "";
  const accuracy = projection.context.chartAccuracy ?? "estimated";
  const accuracyText = accuracy === "exact" ? copy().chartExact : accuracy === "master" ? copy().chartMaster : copy().chartEstimated;
  return `
    <div class="song-projection">
      <div class="song-projection-score"><span>${escapeHtml(copy().selectedSongAverage)}</span><strong>${formatNumber(projection.averageScore)}</strong></div>
      <div class="song-projection-score"><span>${escapeHtml(copy().potentialSongScore)}</span><strong>${formatNumber(projection.maxScore)}</strong></div>
      <p><b>${escapeHtml(song.title)} · ${escapeHtml(difficulty)}</b><span>${escapeHtml(copy().songMeta(projection.context.duration, formatNumber(projection.context.notes), projection.playMode, accuracy))}</span></p>
      <p class="song-projection-accuracy"><span>${escapeHtml(accuracyText)}</span></p>
      ${specialSkillTimeline(projection)}
    </div>`;
}

function diagnosticSkillPayload(row) {
  return encodeURIComponent(JSON.stringify([
    {
      label: `${t("skill.active")} Lv${row.activeLevel}`,
      description: cleanGameMarkup(row.activeAvailable === false
        ? `${copy().inactivePrefix} · ${row.activeDescription}`
        : row.activeDescription),
    },
    {
      label: `${t("skill.passive")} Lv${row.passiveLevel}`,
      description: cleanGameMarkup(row.passiveActive
        ? row.passiveDescription
        : `${copy().inactivePrefix} · ${row.passiveDescription}`),
    },
    { label: `${t("skill.special")} Lv${row.specialLevel}`, description: cleanGameMarkup(row.specialDescription) },
  ]));
}

function diagnosticTable(score, cards) {
  const leader = cards[0];
  const cardsById = new Map(cards.filter(Boolean).map((card) => [card.id, card]));
  const diagnostics = score.diagnostics ?? [];
  const timelineDuration = Math.max(1, Number(score.context?.duration) || 110);
  const rows = diagnostics.map((row) => `
    <tr>
      <td><b>${row.slot}</b></td>
      <td class="diagnostic-member-cell"><button class="diagnostic-member-trigger" type="button" aria-label="${escapeHtml(copy().skillInfoAria(row.characterName))}" data-skill-tooltip="${diagnosticSkillPayload(row)}"><strong>${escapeHtml(row.characterName)}</strong><span class="diagnostic-member-meta">Lv${row.profile.level} · ${t("card.potential")} ${row.profile.potential}</span></button></td>
      <td>${row.leaderConditionMatched ? `<span class="diagnostic-leader-badge">${t("result.leaderCondition")}</span>` : ""}</td>
      <td>Lv${row.activeLevel}</td>
      <td><span class="diag-interval ${row.collision ? "is-collision" : "is-normal"}"${row.collision ? ` aria-label="${escapeHtml(copy().duplicateInterval)}"` : ""}>${formatSeconds(row.interval)}</span></td>
      <td>${formatPercent(row.probability * 100, 0)}</td>
      <td>${formatSeconds(row.duration)}</td>
      <td>${t("common.times", { value: row.checks })}</td>
      <td>${t("common.times", { value: row.expectedActivations.toFixed(1) })}</td>
      <td>${row.passiveActive ? `<span class="diag-ok">${t("result.active")}</span>` : `<span class="diag-off">${t("result.inactive")}</span>`}</td>
    </tr>`).join("");
  const memberTimelineRows = diagnostics.map((row) => {
    const coverage = Math.max(0, Math.min(100, Number(row.coverage) * 100 || 0));
    const card = cardsById.get(row.cardId);
    const style = card ? attributeStyle(card) : "";
    const coverageText = formatPercent(coverage, 1);
    const windows = activationTimeline(row, timelineDuration).map((window) => `
      <i class="diagnostic-activation-window" style="--start:${window.startPercent.toFixed(3)}%;--span:${window.widthPercent.toFixed(3)}%" title="${formatSeconds(window.start)}–${formatSeconds(window.end)} · ${escapeHtml(copy().activationSuccess)}" aria-hidden="true"></i>`).join("");
    return `<div class="diagnostic-timeline-row" style="${style}">
      <strong>${escapeHtml(row.characterName)}</strong>
      <span title="${escapeHtml(copy().expectedCoverage)}">${coverageText}</span>
      <div class="diagnostic-timeline-cell"><div class="diagnostic-skill-timeline" role="img" aria-label="${escapeHtml(copy().memberTimelineAria(row.characterName, formatSeconds(row.interval), formatSeconds(row.duration), coverageText))}">${windows}</div></div>
    </div>`;
  }).join("");
  const teamTimeline = teamActivationTimeline(diagnostics, timelineDuration);
  const teamWindows = teamTimeline.segments.map((segment) => `
    <i class="diagnostic-team-window ${segment.count > 1 ? "is-overlap" : "is-covered"}" style="--start:${segment.startPercent.toFixed(3)}%;--span:${segment.widthPercent.toFixed(3)}%;--probability:${segment.probability.toFixed(3)}" title="${formatSeconds(segment.start)}–${formatSeconds(segment.end)} · ${escapeHtml(segment.count > 1 ? copy().overlap(segment.count) : copy().activationWindow)}" aria-hidden="true"></i>`).join("");
  const teamCoverage = formatPercent(teamTimeline.expectedCoverage * 100, 1);
  const teamOverlap = formatPercent(teamTimeline.overlapCoverage * 100, 1);
  const teamTimelineRow = `<div class="diagnostic-timeline-row diagnostic-team-row">
    <strong>${escapeHtml(copy().teamAll)}</strong>
    <span title="${escapeHtml(copy().teamCoverage)}">${teamCoverage}</span>
    <div class="diagnostic-timeline-cell"><div class="diagnostic-skill-timeline" role="img" aria-label="${escapeHtml(copy().teamTimelineAria(teamCoverage, teamOverlap))}">${teamWindows}</div></div>
  </div>`;
  const timelineTicks = [0, 0.25, 0.5, 0.75, 1]
    .map((ratio) => `<span>${formatSeconds(timelineDuration * ratio)}</span>`)
    .join("");
  return `
    <section class="skill-diagnostics">
      <div class="skill-result-head">
        <div><span class="skill-kicker">SKILL INFORMATION</span><h3>${escapeHtml(copy().skillInformation)}</h3></div>
        <div class="diagnostic-leader-effect"><b>${t("skill.leader")}</b><strong>${escapeHtml(leader?.character_name ?? copy().notSelected)}</strong><span>${escapeHtml(leaderDescription(leader))}</span></div>
      </div>
      <div class="diagnostic-scroll">
        <table class="diagnostic-table">
          <thead><tr><th>#</th><th>${escapeHtml(copy().member)}</th><th>${t("result.leaderCondition")}</th><th>${t("result.activeLevel")}</th><th>${t("result.interval")}</th><th>${t("result.probability")}</th><th>${t("result.skillDuration")}</th><th>${t("result.checks")}</th><th>${t("result.expectedActivations")}</th><th>${t("result.passive")}</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
    </section>
    <section class="skill-timeline-panel">
      <div class="skill-result-head timeline-result-head">
        <div><span class="skill-kicker">ACTIVATION TIMELINE</span><h3>${escapeHtml(copy().timelineTitle)}</h3></div>
        <span class="timeline-head-note">${escapeHtml(copy().timelineNote)}</span>
      </div>
      <div class="diagnostic-timeline">
        <div class="diagnostic-timeline-columns" aria-hidden="true"><span>${escapeHtml(copy().member)}</span><span>${escapeHtml(copy().expectedCoverage)}</span><span>${escapeHtml(copy().songProgress)}</span></div>
        <div class="diagnostic-timeline-list">${memberTimelineRows}${teamTimelineRow}</div>
        <div class="diagnostic-timeline-scale" aria-hidden="true"><div>${timelineTicks}</div></div>
      </div>
    </section>`;
}

let diagnosticTooltip = null;

function hideDiagnosticTooltip() {
  if (diagnosticTooltip) diagnosticTooltip.hidden = true;
}

function wireDiagnosticTooltips(container) {
  diagnosticTooltip ??= document.body.appendChild(Object.assign(document.createElement("div"), {
    id: "result-skill-tooltip",
    className: "result-skill-tooltip",
  }));
  diagnosticTooltip.setAttribute("role", "tooltip");
  diagnosticTooltip.hidden = true;

  const show = (trigger) => {
    let skills = [];
    try {
      skills = JSON.parse(decodeURIComponent(trigger.dataset.skillTooltip ?? ""));
    } catch {
      return;
    }
    diagnosticTooltip.innerHTML = skills.map((skill) => `<span><b>${escapeHtml(skill.label)}</b><em>${escapeHtml(skill.description)}</em></span>`).join("");
    diagnosticTooltip.hidden = false;
    const triggerRect = trigger.getBoundingClientRect();
    const tooltipRect = diagnosticTooltip.getBoundingClientRect();
    const left = Math.min(window.innerWidth - tooltipRect.width - 12, Math.max(12, triggerRect.left));
    const below = triggerRect.bottom + 8;
    const top = below + tooltipRect.height <= window.innerHeight - 12
      ? below
      : Math.max(12, triggerRect.top - tooltipRect.height - 8);
    diagnosticTooltip.style.left = `${left}px`;
    diagnosticTooltip.style.top = `${top}px`;
  };

  container.querySelectorAll("[data-skill-tooltip]").forEach((trigger) => {
    trigger.setAttribute("aria-describedby", diagnosticTooltip.id);
    trigger.addEventListener("pointerenter", () => show(trigger));
    trigger.addEventListener("pointerleave", hideDiagnosticTooltip);
    trigger.addEventListener("focus", () => show(trigger));
    trigger.addEventListener("blur", hideDiagnosticTooltip);
    trigger.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        hideDiagnosticTooltip();
        trigger.blur();
      }
    });
  });
}

function resultDetails(result, index, data, state, song, open) {
  const cards = result.members.map((cardId) => data.cardsById.get(cardId) ?? null);
  const score = result.score;
  const expectedValue = Number(score.rankingScore) || Number(score.unitScore) || 0;
  const potentialValue = Number(score.potentialRankingScore)
    || Number(score.estimatedSongMax)
    || Number(score.potentialUnitScore)
    || expectedValue;
  const expectedLabel = song ? copy().expectedAverageScore : t("result.unitScore");
  const potentialLabel = song ? copy().potentialSongScore : copy().potentialUnitScore;
  const potentialTarget = calculationSettings(state).simulationTarget === "potential";
  const targetLabel = potentialTarget ? potentialLabel : expectedLabel;
  const targetValue = potentialTarget ? potentialValue : expectedValue;
  const comparisonLabel = potentialTarget ? expectedLabel : potentialLabel;
  const comparisonValue = potentialTarget ? expectedValue : potentialValue;
  const statMetrics = ["p", "t", "s"].map((stat) => metric(
    statLabel(stat),
    score.deckStats?.[stat],
  )).join("");
  const comparisonSummary = `<small>${escapeHtml(comparisonLabel)} ${formatNumber(comparisonValue)}</small>`;
  const rank = index + 1;
  const memberIds = result.members.slice(1);
  const holidayAssumptions = [];
  if (result.members[0] === "card-00030-5-uniq-0125-00") holidayAssumptions.push(copy().lamyTarget);
  if (memberIds.includes("card-00037-5-uniq-0124-00")) holidayAssumptions.push(copy().koyoriSupport);
  if (memberIds.some((id) => HOLIDAY_CONDITIONAL_SPECIAL_IDS.has(id))) {
    holidayAssumptions.push(copy().holidaySpecialAssumption);
  }
  if (memberIds.includes(HOLIDAY_LUNA_ID)) {
    holidayAssumptions.push(copy().holidayLunaAssumption);
  }

  return `
    <details class="recommendation-result-card" data-result-index="${index}"${open ? " open" : ""}>
      <summary>
        <div class="result-summary-header">
          <span class="result-top-number">${t("result.top", { rank })}</span>
          <div class="result-summary-score">
            <span>${escapeHtml(targetLabel)}</span>
            <strong>${formatNumber(targetValue)}</strong>
            ${comparisonSummary}
          </div>
          ${summaryMemberGroups(cards)}
          <span class="result-expand-label" aria-hidden="true"><span class="is-collapsed">${escapeHtml(copy().detailsShow)}</span><span class="is-expanded">${escapeHtml(copy().detailsHide)}</span></span>
        </div>
        <div class="result-members result-members-preview" aria-label="${escapeHtml(copy().recommendationAria(rank))}">
          ${cards.map((card, cardIndex) => resultCard(
            card,
            cardIndex,
            state,
            Boolean(state.lockedSlots[cardIndex] && state.members[cardIndex] === card?.id),
          )).join("")}
        </div>
      </summary>
      <div class="recommendation-result-body">
        ${songProjection(score, song, state.difficulty)}
        ${holidayAssumptions.length ? `<p class="timeline-head-note" data-holiday-scoring-note>${escapeHtml(holidayAssumptions.join(" "))}</p>` : ""}
        <div class="result-context-row">
          <div class="result-metrics">
            ${metric(expectedLabel, expectedValue, potentialTarget ? "" : "is-concept")}
            ${metric(potentialLabel, potentialValue, potentialTarget ? "is-concept" : "")}
            ${metric(copy().overallPower, score.overallPower)}
            ${statMetrics}
          </div>
        </div>
        ${calculationBreakdown(score)}
        ${diagnosticTable(score, cards)}
      </div>
    </details>`;
}

export function renderResult(data, state, recommendation = null) {
  const container = requiredElement("#recommendation-results");
  const previouslyOpen = new Set(
    [...container.querySelectorAll("details[open]")].map((details) => details.dataset.resultIndex),
  );
  const results = recommendation?.results ?? [];
  const settings = calculationSettings(state);
  const song = settings.musicId ? data.musicById.get(settings.musicId) : null;

  if (!results.length) {
    hideDiagnosticTooltip();
    container.innerHTML = `<div class="empty-state result-empty-state"><span aria-hidden="true">✦</span><p>${escapeHtml(t("result.initial"))}</p></div>`;
    return;
  }

  const orderScope = recommendation.orderOptimization;
  const searchMethod = recommendation.searchMode === "exact" ? copy().searchExact : copy().searchApproximate;
  const searchScope = orderScope && song ? copy().searchScope(
    searchMethod,
    formatNumber(orderScope.shortlistedCount),
    formatNumber(orderScope.evaluatedCount),
    recommendation.shortlistExpanded,
  ) : "";
  const scopeNote = searchScope ? `<p class="timeline-head-note" data-search-scope>${escapeHtml(searchScope)}</p>` : "";
  container.innerHTML = scopeNote + results.map((result, index) => resultDetails(
    result,
    index,
    data,
    state,
    song,
    previouslyOpen.has(String(index)),
  )).join("");
  wirePortraitFallback(container);
  wireDiagnosticTooltips(container);
}
