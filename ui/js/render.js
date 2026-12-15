const VIRT_THRESHOLD = 200;
const VIRT_OVERSCAN = 20;
const VIRT_ROW_HEIGHT = 30;
const VIRT_SUMMARY_HEIGHT = 28;
const VIRT_SUB_HEADER_HEIGHT = 24;
const VIRT_INLINE_DETAIL_HEIGHT = 340;

function isWideLayout() {
  return window.innerWidth >= 860;
}

function renderSourceSwitch() {
  const sources = state.listing?.sources_available || [];
  const sw = el("source-switch");
  sw.hidden = sources.length < 2;
  if (sw.hidden) return;
  for (const btn of sw.querySelectorAll(".src-btn")) {
    btn.classList.toggle("active", btn.dataset.source === state.sourceFilter);
  }
}

function renderSessionSelect() {
  const sessions = state.listing?.sessions || [];
  const multiSource = (state.listing?.sources_available || []).length > 1;
  const curId = state.trajectory?.conversation_id || state.selectedSessionId || "";
  const curMissing = Boolean(curId && !sessions.some((s) => s.conversation_id === curId));
  const curFallbackTitle = curMissing ? state.trajectory?.title || t("untitled") : "";
  const curFallbackSource = curMissing ? state.trajectory?.source || "app" : "";
  const sig =
    `${multiSource}|${curId}|${curMissing ? `${curFallbackSource}:${curFallbackTitle}` : ""}|` +
    sessions.map((s) => `${s.conversation_id}:${s.title}:${s.source}`).join("|");
  if (sig === state.lastSessionSig) return;
  state.lastSessionSig = sig;
  const sel = el("session-select");
  const allOpts = curMissing
    ? [{ conversation_id: curId, title: curFallbackTitle, source: curFallbackSource }, ...sessions]
    : sessions;
  sel.innerHTML = allOpts.length
    ? allOpts
        .map((s) => {
          const prefix = multiSource ? `[${(s.source || "app").toUpperCase()}] ` : "";
          const label = prefix + (s.title || t("untitled"));
          return `<option value="${esc(s.conversation_id)}"${s.conversation_id === curId ? " selected" : ""}>${esc(label)}</option>`;
        })
        .join("")
    : `<option value="">${esc(t("noSession"))}</option>`;
}

function renderToolbar(visibleRowsOverride = null) {
  const modeLabel =
    state.timelineMode === "realtime"
      ? t("modeRealtime")
      : state.timelineMode === "equal"
        ? t("modeEqual")
        : t("modeDuration");
  el("lbl-timeline-mode").textContent = modeLabel;
  el("btn-timeline-mode").setAttribute("aria-pressed", String(state.timelineMode !== "equal"));
  el("btn-turns").setAttribute("aria-pressed", String(state.turnsExpanded));
  el("btn-calls").setAttribute("aria-pressed", String(state.callsExpanded));
  el("btn-subcalls").setAttribute("aria-pressed", String(state.subcallsExpanded));
  el("btn-tokens").setAttribute("aria-pressed", String(state.showTokens));
  el("btn-bottlenecks").setAttribute("aria-pressed", String(state.showBottlenecks));
  el("btn-mask-secrets").setAttribute("aria-pressed", String(state.maskSecrets));
  el("btn-follow").setAttribute("aria-pressed", String(state.autoFollow));
  el("btn-nav-back").disabled = state.navPos <= 0;
  el("btn-nav-fwd").disabled = state.navPos < 0 || state.navPos >= state.navHistory.length - 1;

  const errCount = Number(state.trajectory?.errors_count || 0);
  const errGroup = el("err-group");
  errGroup.hidden = errCount === 0;
  if (errCount > 0) {
    el("err-pill-label").textContent = errCount === 1 ? t("errorsOne") : t("errorsMany", { n: errCount });
    el("btn-errors").setAttribute("aria-pressed", String(state.errorsOnly));
  }

  const toolChip = el("btn-clear-tool");
  toolChip.hidden = !state.toolFilter;
  if (state.toolFilter) {
    el("tool-filter-label").textContent = t("toolFilter", { name: state.toolFilter });
  }

  const bounds = getRangeBounds();
  const clearBtn = el("btn-clear-range");
  clearBtn.hidden = !bounds;
  if (bounds) {
    el("range-label").textContent = formatRangeText(bounds);
  }

  renderSourceSwitch();
  renderSessionSelect();

  el("live-dot").classList.toggle("live", Boolean(state.trajectory?.is_live && state.autoFollow));

  const pending = state.trajectory?.pending_action;
  const pBanner = el("pending-banner");
  if (pending) {
    pBanner.hidden = false;
    el("pending-text").textContent = pending.needs_user
      ? t("pendingReview", { tool: pending.tool_name })
      : t("pendingRunning", { tool: pending.tool_name });
  } else {
    pBanner.hidden = true;
  }
  renderToolbarSub(visibleRowsOverride);
}

function renderToolbarSub(visibleRowsOverride = null) {
  const sub = el("toolbar-sub");
  const statsEl = el("toolbar-stats");
  const chipsZone = el("query-chips-zone");
  const chipsEl = el("query-chips");
  const sumEl = el("query-match-summary");
  const rows = state.trajectory?.rows || [];
  if (!rows.length) {
    sub.hidden = true;
    return;
  }
  sub.hidden = false;
  const toolsCount = rows.filter((r) => r.kind === "tool" || r.kind === "subtool").length;
  const errCount = Number(state.trajectory?.errors_count || 0);
  let totalDur = 0;
  const sTs = state.trajectory?.session_start_ts;
  const eTs = state.trajectory?.session_end_ts;
  if (sTs !== null && sTs !== undefined && eTs !== null && eTs !== undefined && eTs >= sTs) {
    totalDur = eTs - sTs;
  } else {
    for (const r of rows) totalDur += Number(r.duration_s || 0);
  }
  const filtered = hasAnyActiveFilter();
  statsEl.classList.toggle("is-filtered", filtered);
  statsEl.innerHTML = [
    `<span class="tb-stat"><span class="tb-stat-lbl">${esc(t("statSteps"))}</span><span class="tb-stat-val">${rows.length}</span></span>`,
    `<span class="tb-stat"><span class="tb-stat-lbl">${esc(t("statTools"))}</span><span class="tb-stat-val">${toolsCount}</span></span>`,
    `<span class="tb-stat${errCount > 0 ? " is-err" : ""}"><span class="tb-stat-lbl">${esc(t("statErrors"))}</span><span class="tb-stat-val">${errCount}</span></span>`,
    totalDur > 0
      ? `<span class="tb-stat"><span class="tb-stat-lbl">${esc(t("statDuration"))}</span><span class="tb-stat-val">${esc(fmtDur(totalDur))}</span></span>`
      : "",
  ].join("");

  if (filtered) {
    const parsedCommitted = parseQueryTokens(state.queryTokens);
    const chipHtml = parsedCommitted
      .map((tok, idx) => {
        const cls = queryChipClass(tok);
        const titleAttr = tok.invalid ? ` title="${esc(t("invalidTokenTitle"))}"` : "";
        return `<span class="qchip ${cls}"${titleAttr}><span>${esc(tok.raw)}</span><button class="qchip-rm" type="button" data-rm-qchip="${idx}" aria-label="×">×</button></span>`;
      })
      .join("");
    const clearBtn = `<button class="qchip-clear" type="button" data-clear-qchips="1">${esc(t("clearFilters"))}</button>`;
    chipsEl.innerHTML = chipHtml + clearBtn;
    const vis = Array.isArray(visibleRowsOverride) ? visibleRowsOverride.length : getVisibleRows().length;
    const hiddenCount = Math.max(0, rows.length - vis);
    sumEl.textContent = t("matchSummary", { n: vis, total: rows.length, hidden: hiddenCount });
    chipsZone.hidden = false;
  } else {
    chipsEl.innerHTML = "";
    sumEl.textContent = "";
    chipsZone.hidden = true;
  }
}

function formatCacheFreshnessDisplay(tsum, nowMs) {
  const now = nowMs === undefined ? Date.now() : nowMs;
  const fresh = classifyCacheFreshness(tsum?.last_model_ts, now, Boolean(tsum?.context_compacted_pending));
  const cumPct = tsum?.cache_hit_pct ?? 0;
  const hasLast = tsum?.last_cache_hit_pct !== null && tsum?.last_cache_hit_pct !== undefined;
  const lastIn = Number(tsum?.last_input_tokens || 0);
  const lastCache = Number(tsum?.last_cache_read_tokens || 0);
  const lastStr = hasLast
    ? `${tsum.last_cache_hit_pct}% (${fmtTokens(lastCache)} / ${fmtTokens(lastIn + lastCache)})`
    : "";
  if (!fresh) {
    return {
      state: "",
      pillText: "",
      pillClass: "",
      tooltip: t("cacheTooltipNoLast", { cum: cumPct }),
    };
  }
  const ageStr = fresh.ageSec !== null ? fmtRelativeAge(fresh.ageSec, t("dayUnit")) : "";
  let pillText = "";
  let statusText = "";
  if (fresh.state === "compacted") {
    pillText = t("cacheCompacted");
    statusText = t("cacheStatusCompacted");
  } else if (fresh.state === "warm") {
    pillText = `${t("cacheWarm")} · ${ageStr}`;
    statusText = t("cacheStatusWarm", { age: ageStr });
  } else if (fresh.state === "uncertain") {
    pillText = `${t("cacheUncertain")} · ${ageStr}`;
    statusText = t("cacheStatusUncertain", { age: ageStr });
  } else {
    pillText = `${t("cacheCold")} · ${ageStr}`;
    statusText = t("cacheStatusCold", { age: ageStr });
  }
  const tooltip = hasLast
    ? t("cacheTooltip", { cum: cumPct, last: lastStr, status: statusText })
    : `${t("cacheTooltipNoLast", { cum: cumPct })} · ${statusText}`;
  return {
    state: fresh.state,
    pillText,
    pillClass: `cache-fresh is-${fresh.state}`,
    tooltip,
  };
}

function updateCacheFreshnessUi() {
  const tsum = state.trajectory?.token_summary;
  if (!state.showTokens || !tsum || !tsum.total_tokens) return;
  const container = el("tokens-metrics");
  const statEl = container.querySelector("[data-cache-stat]");
  if (!statEl) return;
  const info = formatCacheFreshnessDisplay(tsum);
  statEl.title = info.tooltip;
  const pillEl = statEl.querySelector(".cache-fresh");
  if (pillEl && info.pillText) {
    pillEl.classList.toggle("is-warm", info.state === "warm");
    pillEl.classList.toggle("is-uncertain", info.state === "uncertain");
    pillEl.classList.toggle("is-cold", info.state === "cold");
    pillEl.classList.toggle("is-compacted", info.state === "compacted");
    pillEl.textContent = info.pillText;
  }
}

function renderTokensBar() {
  const bar = el("tokens-bar");
  const tsum = state.trajectory?.token_summary;
  if (!state.showTokens || !tsum || !tsum.total_tokens) {
    bar.hidden = true;
    return;
  }
  bar.hidden = false;

  const cacheCls = tsum.cache_hit_pct >= 50 ? " good" : "";
  const modelName = state.trajectory?.model || t("unknown");
  const cacheInfo = formatCacheFreshnessDisplay(tsum);
  const freshPillHtml = cacheInfo.pillText
    ? `<span class="${esc(cacheInfo.pillClass)}">${esc(cacheInfo.pillText)}</span>`
    : "";
  el("tokens-metrics").innerHTML = [
    `<span class="tok-stat"><span class="tok-val">${esc(modelName)}</span></span>`,
    `<span class="tok-stat"><span class="tok-lbl">${esc(t("tokIn"))}</span><span class="tok-val">${esc(fmtTokens(tsum.input_tokens))}</span></span>`,
    `<span class="tok-stat" data-cache-stat="1" title="${esc(cacheInfo.tooltip)}"><span class="tok-lbl">${esc(t("tokCache"))}</span><span class="tok-val${cacheCls}">${esc(fmtTokens(tsum.cache_read_tokens))} (${esc(tsum.cache_hit_pct)}%)</span>${freshPillHtml}</span>`,
    `<span class="tok-stat"><span class="tok-lbl">${esc(t("tokOut"))}</span><span class="tok-val">${esc(fmtTokens(tsum.output_tokens))}</span></span>`,
  ].join("");

  const ctxPct = Number(tsum.context_pct || 0);
  const ctxPrefix = tsum.context_compacted_pending ? "~" : "";
  el("ctx-label").textContent = `${t("ctxLabel")} ${ctxPrefix}${fmtTokens(tsum.context_current_tokens)} / ${fmtTokens(tsum.context_window_max)} (${ctxPct}%)`;
  const limitSrc = tsum.context_limit_source || "default";
  const maxFmt = fmtTokens(tsum.context_window_max);
  const ctxTipParts = [
    limitSrc === "default"
      ? t("ctxLimitDefault", { max: maxFmt })
      : t("ctxLimitOverride", { src: limitSrc, max: maxFmt }),
  ];
  if (tsum.context_peak_tokens > 0) {
    ctxTipParts.push(t("ctxPeakNote", { peak: fmtTokens(tsum.context_peak_tokens) }));
  }
  if (tsum.context_compacted_pending) {
    ctxTipParts.push(t("ctxCompactedNote"));
  }
  el("context-gauge").title = ctxTipParts.join(" · ");
  const fill = el("ctx-fill");
  fill.style.width = `${ctxPct > 0 ? Math.max(2, Math.min(100, ctxPct)) : 0}%`;
  fill.classList.toggle("warn", ctxPct >= 65 && ctxPct < 85);
  fill.classList.toggle("crit", ctxPct >= 85);

  const series = tsum.context_series || [];
  const spark = el("ctx-spark");
  if (series.length >= 2) {
    const maxV = Math.max(tsum.context_peak_tokens || 1, 1);
    const pts = series.map((pt, idx) => {
      const x = (idx / Math.max(1, series.length - 1)) * 78 + 1;
      const y = 16 - (Math.min(pt.context_tokens, maxV) / maxV) * 14;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    });
    const cpLines = series
      .map((pt, idx) => {
        if (!pt.is_checkpoint) return "";
        const x = (idx / Math.max(1, series.length - 1)) * 78 + 1;
        return `<line x1="${x.toFixed(1)}" y1="1" x2="${x.toFixed(1)}" y2="17" stroke="var(--c-context-span)" stroke-width="1" stroke-dasharray="2 1" />`;
      })
      .join("");
    spark.innerHTML = `${cpLines}<polyline fill="none" stroke="var(--c-blue)" stroke-width="1.3" points="${pts.join(" ")}" />`;
    spark.hidden = false;
  } else {
    spark.hidden = true;
  }

  const toggleBtn = el("btn-turn-metrics");
  toggleBtn.textContent = state.showTurnMetrics ? t("perTurnClose") : t("perTurnOpen");
  toggleBtn.setAttribute("aria-expanded", String(state.showTurnMetrics));

  const panel = el("turns-metrics-panel");
  panel.hidden = !state.showTurnMetrics;
  if (state.showTurnMetrics) {
    const turns = state.trajectory?.turns || [];
    panel.innerHTML = `<table class="turn-metrics-table">
      <thead><tr>
        <th>${esc(t("turnWord"))}</th>
        <th class="num">${esc(t("tokIn"))}</th>
        <th class="num">${esc(t("tokCache"))}</th>
        <th class="num">${esc(t("tokOut"))}</th>
        <th class="num">${esc(t("ctxLabel"))}</th>
      </tr></thead>
      <tbody>${turns
        .map((tr) => {
          const tp = (tr.input_tokens || 0) + (tr.cache_read_tokens || 0);
          const pct = tp > 0 ? `${Math.round(((tr.cache_read_tokens || 0) / tp) * 100)}%` : "0%";
          return `<tr>
            <td>#${tr.turn} · ${esc((tr.prompt || "").slice(0, 38))}</td>
            <td class="num">${esc(fmtTokens(tr.input_tokens || 0))}</td>
            <td class="num">${esc(fmtTokens(tr.cache_read_tokens || 0))} (${pct})</td>
            <td class="num">${esc(fmtTokens(tr.output_tokens || 0))}</td>
            <td class="num">${esc(fmtTokens(tr.context_peak || 0))}</td>
          </tr>`;
        })
        .join("")}</tbody>
    </table>`;
  }
}

function renderBottlenecks() {
  const bar = el("bottlenecks-bar");
  const stats = state.trajectory?.tool_stats || [];
  bar.hidden = !state.showBottlenecks || !stats.length;
  if (bar.hidden) return;

  let maxTotal = 0.1;
  for (const s of stats) {
    const v = Number(s.total_s || 0);
    if (v > maxTotal) maxTotal = v;
  }
  el("bottlenecks-grid").innerHTML = stats
    .slice(0, 10)
    .map((st) => {
      const pct = Math.max(4, Math.min(100, (Number(st.total_s || 0) / maxTotal) * 100));
      const active = state.toolFilter === st.name ? " active" : "";
      const errHtml = st.errors ? `<span class="bn-err">${st.errors} err</span>` : "";
      return `<button class="bn-item${active}" data-filter-tool="${esc(st.name)}">
        <div class="bn-top">
          <span class="bn-name">${esc(st.name)}</span>
          <span class="bn-dur">${esc(fmtDur(st.total_s))}</span>
        </div>
        <div class="bn-sub">
          <span>${st.count} ${esc(t("callsUnit"))} · ${esc(t("avgWord"))} ${esc(fmtDur(st.avg_s))}</span>
          ${errHtml}
        </div>
        <div class="bn-track"><div class="bn-fill${st.errors ? " has-err" : ""}" style="width:${pct.toFixed(1)}%"></div></div>
      </button>`;
    })
    .join("");
}

function renderKindFilters() {
  const bar = el("kind-filter-bar");
  const rows = state.trajectory?.rows || [];
  if (!rows.length) {
    bar.hidden = true;
    return;
  }
  bar.hidden = false;
  const counts = { user: 0, assistant: 0, tool: 0, subtool: 0, context: 0, error: 0 };
  for (const r of rows) {
    if (r.kind in counts) counts[r.kind] += 1;
    if (r.is_error && r.kind !== "error") counts.error += 1;
  }
  const defs = [
    { key: null, label: t("filterAll"), count: rows.length },
    { key: "user", label: t("badgeUser"), count: counts.user },
    { key: "assistant", label: t("badgeAssistant"), count: counts.assistant },
    { key: "tool", label: t("badgeTool"), count: counts.tool },
    { key: "subtool", label: t("badgeSubtool"), count: counts.subtool },
    { key: "context", label: t("badgeContext"), count: counts.context },
    { key: "error", label: t("badgeError"), count: counts.error },
  ].filter((d) => d.key === null || d.count > 0);

  bar.innerHTML = defs
    .map((d) => {
      const active = state.kindFilter === d.key ? " active" : "";
      const val = d.key === null ? "" : d.key;
      return `<button class="kf-pill${active}" data-kind-filter="${esc(val)}"><span>${esc(d.label)}</span><span class="kf-cnt">${d.count}</span></button>`;
    })
    .join("");
}

function getVisibleRows() {
  const rows = state.trajectory?.rows || [];
  const activeTokens = getActiveQueryTokens();
  const inRangeIds = getSelectedRowIdsInRange();
  return rows.filter((r) => {
    if (inRangeIds && !inRangeIds.has(r.id)) return false;
    if (state.errorsOnly && !r.is_error) return false;
    if (state.kindFilter === "error") {
      if (!r.is_error) return false;
    } else if (state.kindFilter && r.kind !== state.kindFilter) {
      return false;
    }
    if (!rowMatchesToolFilter(r)) return false;
    if (activeTokens.length && !rowMatchesQuery(r, activeTokens, state.serverSearchMatches)) return false;
    return true;
  });
}

function getRowSubagents(row) {
  if (Array.isArray(row.subagents) && row.subagents.length) return row.subagents;
  if (row.subagent?.conversation_id) return [row.subagent];
  return [];
}

function collectSubagentEntries(subagents, depth, activeTokens, wide, items, renderedIds, visited, rootParentRowId = "") {
  if (depth > 5) return;
  for (const sub of subagents) {
    const subCid = sub.conversation_id;
    if (!subCid || visited.has(subCid)) continue;
    if (!state.expandedSubagents.has(subCid)) continue;
    visited.add(subCid);

    if (subagents.length > 1) {
      items.push({
        type: "raw",
        height: VIRT_SUB_HEADER_HEIGHT,
        rootParentRowId,
        html: `<tr class="sub-header-row"><td colspan="2" style="padding-left:${14 + depth * 12}px">↳ ${esc(sub.role || sub.type_name)} · ${sub.steps_count || 0} ${esc(t("steps"))}</td></tr>`,
      });
    }
    if (state.loadingSubagents.has(subCid)) {
      items.push({
        type: "raw",
        height: VIRT_ROW_HEIGHT,
        rootParentRowId,
        html: `<tr class="sub-child-row"><td colspan="2" style="padding-left:${16 + depth * 12}px"><span class="prose-text muted">${esc(t("loadingSub"))}</span></td></tr>`,
      });
      continue;
    }
    const children = state.subagentRows.get(subCid) || [];
    for (const child of children) {
      if (state.errorsOnly && !child.is_error) continue;
      if (state.kindFilter === "error") {
        if (!child.is_error) continue;
      } else if (state.kindFilter && child.kind !== state.kindFilter) {
        continue;
      }
      if (!rowMatchesToolFilter(child)) continue;
      if (activeTokens.length && !rowMatchesQuery(child, activeTokens, state.serverSearchMatches)) continue;
      renderedIds.push(child.id);
      items.push({
        type: "row",
        height: VIRT_ROW_HEIGHT,
        rowId: child.id,
        row: child,
        depth,
        rootParentRowId,
      });
      if (!wide && state.selectedRowId === child.id) {
        items.push({
          type: "inline-detail",
          height: VIRT_INLINE_DETAIL_HEIGHT,
          row: child,
          rootParentRowId,
        });
      }
      if (child.kind === "subtool") {
        const nested = getRowSubagents(child);
        if (nested.length) {
          collectSubagentEntries(nested, depth + 1, activeTokens, wide, items, renderedIds, visited, rootParentRowId);
        }
      }
    }
  }
}

function preserveRawFilterFocus(container, renderFn) {
  const activeEl = document.activeElement;
  let restoreRawFilter = null;
  if (activeEl && activeEl.matches && activeEl.matches("[data-raw-json-filter]") && container.contains(activeEl)) {
    restoreRawFilter = {
      start: activeEl.selectionStart,
      end: activeEl.selectionEnd,
    };
  }
  renderFn();
  if (restoreRawFilter) {
    const nextInp = container.querySelector("[data-raw-json-filter]");
    if (nextInp) {
      nextInp.focus({ preventScroll: true });
      if (restoreRawFilter.start !== null && restoreRawFilter.end !== null) {
        try {
          nextInp.setSelectionRange(restoreRawFilter.start, restoreRawFilter.end);
        } catch {
        }
      }
    }
  }
}

function renderLedgerEntryHtml(entry, hlQuery, maxDur) {
  if (entry.type === "row") {
    return renderSingleRowHtml(entry.row, hlQuery, entry.depth, maxDur, entry.rootParentRowId);
  }
  if (entry.type === "inline-detail") {
    return `<tr class="inline-detail-row"><td colspan="2"><div class="inline-detail-wrap">${renderDetailContentHtml(entry.row)}</div></td></tr>`;
  }
  return entry.html || "";
}

function renderVirtualSlice(force = false) {
  const vw = state.virtualWindow;
  const tbody = el("ledger-body");
  const pane = el("table-pane");
  if (!vw || !vw.active) return;

  const viewTop = pane.scrollTop || 0;
  const viewH = pane.clientHeight || 600;
  const firstVis = findVirtualIndexAtY(vw.tops, viewTop);
  const lastVis = findVirtualIndexAtY(vw.tops, viewTop + viewH);
  const nextStart = Math.max(0, firstVis - VIRT_OVERSCAN);
  const nextEnd = Math.min(vw.items.length - 1, lastVis + VIRT_OVERSCAN);

  const atStartEdge = nextStart === 0 && vw.startIdx === 0;
  const atEndEdge = nextEnd === vw.items.length - 1 && vw.endIdx === vw.items.length - 1;
  if (
    !force &&
    vw.startIdx !== -1 &&
    (atStartEdge || firstVis >= vw.startIdx + 6) &&
    (atEndEdge || lastVis <= vw.endIdx - 6)
  ) {
    return;
  }

  vw.startIdx = nextStart;
  vw.endIdx = nextEnd;
  const topPx = vw.tops[nextStart];
  const bottomPx = Math.max(0, vw.totalHeight - vw.tops[nextEnd + 1]);
  const html = [];
  if (topPx > 0) {
    html.push(`<tr class="virt-spacer" aria-hidden="true"><td colspan="2" style="height:${topPx}px"></td></tr>`);
  }
  for (let i = nextStart; i <= nextEnd; i++) {
    html.push(renderLedgerEntryHtml(vw.items[i], vw.hlQuery, vw.maxDur));
  }
  if (bottomPx > 0) {
    html.push(`<tr class="virt-spacer" aria-hidden="true"><td colspan="2" style="height:${bottomPx}px"></td></tr>`);
  }
  preserveRawFilterFocus(tbody, () => {
    tbody.innerHTML = html.join("");
  });
}

function updateVirtualLedgerOnScroll() {
  if (state.virtualWindow?.active) {
    renderVirtualSlice(false);
  }
}

function scrollRowIntoView(rowId) {
  const pane = el("table-pane");
  const vw = state.virtualWindow;
  if (vw && vw.active) {
    const idx = vw.indexByRowId.get(rowId);
    if (idx !== undefined) {
      if (idx < vw.startIdx || idx > vw.endIdx) {
        const targetTop = vw.tops[idx];
        const viewH = pane.clientHeight || 600;
        pane.scrollTop = Math.max(0, targetTop - Math.floor(viewH / 2));
        renderVirtualSlice(true);
      }
    }
  }
  const tr = el("ledger-body").querySelector(`tr[data-row-id="${CSS.escape(rowId)}"]`);
  if (tr && typeof tr.scrollIntoView === "function") {
    tr.scrollIntoView({ behavior: "smooth", block: "center" });
  }
  updateViewportIndicator();
}

function renderLedger(visibleRowsOverride = null, updateSub = true) {
  const traj = state.trajectory;
  const tbody = el("ledger-body");
  const empty = el("empty-state");
  const countEl = el("search-count");

  const rows = traj?.rows || [];
  if (!rows.length) {
    tbody.innerHTML = "";
    state.renderedRowIds = [];
    state.virtualWindow = null;
    empty.hidden = false;
    countEl.hidden = true;
    el("timeline-viewport").hidden = true;
    if (updateSub) renderToolbarSub([]);
    return;
  }

  const activeTokens = getActiveQueryTokens();
  const hlQuery = extractFreeTextTerms(activeTokens);
  const turnsByNum = new Map((traj.turns || []).map((tr) => [tr.turn, tr]));
  const visibleRows = Array.isArray(visibleRowsOverride) ? visibleRowsOverride : getVisibleRows();
  let maxDur = 0.1;
  for (const r of rows) {
    const d = Number(r.duration_s || 0);
    if (d > maxDur) maxDur = d;
  }

  if (activeTokens.length) {
    countEl.textContent = `${visibleRows.length}/${rows.length}`;
    countEl.hidden = false;
  } else {
    countEl.hidden = true;
  }
  if (updateSub) renderToolbarSub(visibleRows);

  if (!visibleRows.length) {
    tbody.innerHTML = "";
    state.renderedRowIds = [];
    state.virtualWindow = null;
    empty.hidden = false;
    el("timeline-viewport").hidden = true;
    return;
  }
  empty.hidden = true;

  const items = [];
  const renderedIds = [];
  const renderedCollapsedTurns = new Set();
  const renderedCollapsedToolsByTurn = new Set();
  const wide = isWideLayout();
  const filterBypass = Boolean(
    activeTokens.length || state.errorsOnly || state.toolFilter || state.kindFilter || getRangeBounds()
  );

  const toolStatsByTurn = new Map();
  for (const r of visibleRows) {
    if (r.kind !== "tool") continue;
    let st = toolStatsByTurn.get(r.turn);
    if (!st) {
      st = { count: 0, errors: 0 };
      toolStatsByTurn.set(r.turn, st);
    }
    st.count += 1;
    if (r.is_error) st.errors += 1;
  }

  for (const row of visibleRows) {
    const turnNum = row.turn;
    const isTurnCollapsed = state.collapsedTurns.has(turnNum) && !filterBypass;

    if (isTurnCollapsed) {
      if (renderedCollapsedTurns.has(turnNum)) continue;
      renderedCollapsedTurns.add(turnNum);
      const tm = turnsByNum.get(turnNum);
      const turnSummaryParts = [];
      if (tm) {
        turnSummaryParts.push(`${tm.steps} ${esc(t("steps"))}`);
        turnSummaryParts.push(`${tm.tools + (tm.subcalls || 0)} ${esc(t("tools"))}`);
        if (tm.errors) turnSummaryParts.push(`${tm.errors} err`);
        if (tm.duration_s) turnSummaryParts.push(esc(fmtDur(tm.duration_s)));
      }
      items.push({
        type: "raw",
        height: VIRT_SUMMARY_HEIGHT,
        html: `<tr class="summary-row" data-toggle-turn="${turnNum}">
          <td>
            <div class="cell-event">
              <span class="turn-tag">${esc(t("turnWord"))} ${turnNum}</span>
              <span class="chev">›</span>
              <span class="kind-badge kb-user">${esc(t("badgeTurn"))}</span>
            </div>
          </td>
          <td>
            <div class="cell-content">
              <span class="prose-text">${esc(tm?.prompt || `${t("turnWord")} ${turnNum}`)}</span>
              <span class="row-dur">${turnSummaryParts.join(" · ")}</span>
            </div>
          </td>
        </tr>`,
      });
      continue;
    }

    const hideToolsInTurn = state.collapsedCallTurns.has(turnNum) && !filterBypass;
    if (hideToolsInTurn && row.kind === "tool") {
      if (!renderedCollapsedToolsByTurn.has(turnNum)) {
        renderedCollapsedToolsByTurn.add(turnNum);
        const turnTools = toolStatsByTurn.get(turnNum) || { count: 0, errors: 0 };
        items.push({
          type: "raw",
          height: VIRT_SUMMARY_HEIGHT,
          html: `<tr class="summary-row" data-toggle-turn-calls="${turnNum}">
            <td>
              <div class="cell-event">
                <span class="chev">›</span>
                <span class="kind-badge kb-tool">${esc(t("badgeTool"))}</span>
              </div>
            </td>
            <td>
              <div class="cell-content">
                <span class="prose-text muted">${esc(t("collapsedTools", { n: turnTools.count }))}${turnTools.errors ? ` · ${turnTools.errors} err` : ""}</span>
              </div>
            </td>
          </tr>`,
        });
      }
      continue;
    }

    renderedIds.push(row.id);
    items.push({
      type: "row",
      height: VIRT_ROW_HEIGHT,
      rowId: row.id,
      row,
      depth: 0,
      rootParentRowId: "",
    });

    if (!wide && state.selectedRowId === row.id) {
      items.push({
        type: "inline-detail",
        height: VIRT_INLINE_DETAIL_HEIGHT,
        row,
        rootParentRowId: "",
      });
    }

    if (row.kind === "subtool") {
      const subs = getRowSubagents(row);
      if (subs.length) {
        collectSubagentEntries(subs, 1, activeTokens, wide, items, renderedIds, new Set([row.conversation_id]), row.id);
      }
    }
  }

  state.renderedRowIds = renderedIds;

  if (items.length > VIRT_THRESHOLD) {
    const tops = new Array(items.length + 1);
    const indexByRowId = new Map();
    let acc = 0;
    for (let i = 0; i < items.length; i++) {
      tops[i] = acc;
      if (items[i].rowId) indexByRowId.set(items[i].rowId, i);
      acc += items[i].height;
    }
    tops[items.length] = acc;
    state.virtualWindow = {
      active: true,
      items,
      tops,
      totalHeight: acc,
      indexByRowId,
      startIdx: -1,
      endIdx: -1,
      hlQuery,
      maxDur,
    };
    renderVirtualSlice(true);
  } else {
    state.virtualWindow = null;
    const html = items.map((entry) => renderLedgerEntryHtml(entry, hlQuery, maxDur));
    preserveRawFilterFocus(tbody, () => {
      tbody.innerHTML = html.join("");
    });
  }
  updateViewportIndicator();
}

function renderSingleRowHtml(row, q, depth, maxDur = 1, rootParentRowId = "") {
  const isSubChild = depth > 0;
  const isSel = state.selectedRowId === row.id;
  const subs = row.kind === "subtool" ? getRowSubagents(row) : [];
  const subCids = subs.map((s) => s.conversation_id).filter(Boolean);
  const subOpen = subCids.length > 0 && subCids.some((c) => state.expandedSubagents.has(c));
  const badgeClass = `kb-${esc(safeKind(row.kind))}`;
  const clockStr = fmtClockTime(row.created_at, row.start_ts);
  const timeHtml = clockStr ? `<span class="row-time">${esc(clockStr)}</span>` : "";
  const dotCls = row.is_error
    ? "s-err"
    : row.status === "RUNNING"
      ? "s-run"
      : row.kind === "tool" || row.kind === "subtool"
        ? "s-ok"
        : "";
  const statusDot = `<span class="status-dot${dotCls ? ` ${dotCls}` : ""}" aria-hidden="true"></span>`;
  const turnMarker = !isSubChild && row.turn_start
    ? `<span class="turn-tag" data-toggle-turn="${row.turn}">T${row.turn}</span>`
    : "";
  const chev = subCids.length
    ? `<span class="chev${subOpen ? " open" : ""}" data-toggle-sub="${esc(subCids.join(","))}">›</span>`
    : `<span class="chev${isSel && !isWideLayout() ? " open" : ""}">›</span>`;

  let contentHtml = "";
  let durStr = "";
  if (state.timelineMode !== "equal" && row.duration_s !== null && row.duration_s !== undefined) {
    const pct = Math.max(4, Math.min(100, (Number(row.duration_s) / Math.max(maxDur, 0.1)) * 100));
    const fillCls = row.is_error ? " is-err" : row.kind === "assistant" ? " is-assistant" : "";
    durStr = `<span class="row-dur-wrap"><span class="row-dur-bar"><span class="row-dur-fill${fillCls}" style="width:${pct.toFixed(1)}%"></span></span><span class="row-dur">${esc(fmtDur(row.duration_s))}</span></span>`;
  }

  const hasQueryTerms = Array.isArray(q) ? q.length > 0 : Boolean(q);
  const srvMatch = hasQueryTerms ? state.serverSearchMatches.get(row.id) : null;
  const matchPill =
    srvMatch && !rowMatchesLocal(row, q)
      ? `<span class="match-pill" title="${esc(srvMatch.snippet || "")}">${esc(t("matchField", { field: srvMatch.field }))}</span>`
      : "";

  if (row.kind === "tool" || row.kind === "subtool") {
    const fileBtn = row.file_uri
      ? `<button class="file-link" data-open-uri="${esc(row.file_uri)}" title="${esc(row.file_path || row.file_name)}">${esc(row.file_name)}</button>`
      : "";
    const exitHtml = row.exit_code !== null && row.exit_code !== undefined
      ? `<span class="exit-pill ${row.exit_code === 0 ? "exit-ok" : "exit-err"}">exit ${row.exit_code}</span>`
      : row.status === "RUNNING"
        ? `<span class="running-pill">${esc(t("runningBadge"))}</span>`
        : "";
    const resPreview = row.kind === "subtool" ? formatSubtoolSummary(row) : row.result_preview || "";
    contentHtml = `<div class="cell-content">
      <span class="tool-call-col"><span class="tool-name">${highlight(row.tool_name || "tool", q)}</span>${fileBtn}<span class="tool-args">${highlight(row.args_preview || "", q)}</span></span>
      <span class="tool-arrow">→</span>
      ${exitHtml}
      ${matchPill}
      <span class="tool-res${row.is_error ? " is-err" : ""}">${highlight(resPreview, q)}</span>
      ${durStr}
    </div>`;
  } else {
    let displayText = row.text || "";
    if (row.tool_only) displayText = t("toolOnly");
    else if (row.empty_response) displayText = t("emptyResponse");
    else if (row.kind === "user" && !displayText) displayText = t("untitled");
    else if (row.kind === "context" && !displayText) displayText = row.is_checkpoint ? t("contextCompacted") : t("systemMessage");
    const cls = row.tool_only || row.empty_response ? "prose-text muted" : row.kind === "context" ? "prose-text is-ctx" : row.is_error ? "tool-res is-err" : "prose-text";
    contentHtml = `<div class="cell-content">${matchPill}<span class="${cls}">${highlight(displayText, q)}</span>${durStr}</div>`;
  }

  const indentStyle = isSubChild ? ` style="padding-left:${10 + depth * 12}px"` : "";
  const parentAttr = isSubChild && rootParentRowId ? ` data-parent-row-id="${esc(rootParentRowId)}"` : "";
  return `<tr class="ledger-row${isSel ? " is-selected" : ""}${row.is_error ? " is-error" : ""}${isSubChild ? " sub-child-row" : ""}" aria-selected="${isSel}" data-row-id="${esc(row.id)}"${parentAttr} data-cid="${esc(row.conversation_id)}" data-step="${row.step_index}" data-turn-start="${!isSubChild && row.turn_start}">
    <td${indentStyle}>
      <div class="cell-event">
        ${turnMarker}
        ${timeHtml}
        ${chev}
        ${statusDot}
        <span class="kind-badge ${badgeClass}">${esc(localizedBadge(row))}</span>
      </div>
    </td>
    <td>${contentHtml}</td>
  </tr>`;
}

function findRowById(rowId) {
  if (!rowId) return null;
  const main = (state.trajectory?.rows || []).find((r) => r.id === rowId);
  if (main) return main;
  for (const list of state.subagentRows.values()) {
    const found = list.find((r) => r.id === rowId);
    if (found) return found;
  }
  return null;
}

function renderDiffBlocksHtml(diffBlocks) {
  return diffBlocks
    .map((blk) => {
      const linesHtml = (blk.lines || [])
        .map((ln) => {
          const sign = ln.kind === "add" ? "+" : ln.kind === "del" ? "-" : ln.kind === "hunk" ? "" : " ";
          const k = ["add", "del", "hunk", "ctx"].includes(ln.kind) ? ln.kind : "ctx";
          return `<div class="diff-line diff-${k}"><span class="diff-sign">${sign}</span><span>${esc(ln.text)}</span></div>`;
        })
        .join("");
      const lbl = blk.is_new_file ? t("lblNewFile") : t("lblDiff");
      const trunc = blk.truncated ? ` · ${t("lblTruncated")}` : "";
      return `<div class="detail-section">
        <div class="detail-label"><span>${esc(lbl)}${esc(trunc)}</span><span><span style="color:var(--diff-add-fg)">+${blk.added}</span> <span style="color:var(--diff-del-fg)">-${blk.removed}</span></span></div>
        <div class="diff-box">${linesHtml}</div>
      </div>`;
    })
    .join("");
}

function resolveAssistantTab(det) {
  const hasContent = Boolean(det?.content);
  const hasThinking = Boolean(det?.thinking);
  const hasCalls = Boolean(det?.tool_calls && det.tool_calls.length);
  let activeTab = state.assistantTab;
  if (activeTab === "raw") return { activeTab: "raw", hasContent, hasThinking, hasCalls };
  if (activeTab === "content" && !hasContent) activeTab = hasThinking ? "thinking" : hasCalls ? "calls" : "content";
  if (activeTab === "thinking" && !hasThinking) activeTab = hasContent ? "content" : hasCalls ? "calls" : "thinking";
  if (activeTab === "calls" && !hasCalls) activeTab = hasContent ? "content" : hasThinking ? "thinking" : "calls";
  return { activeTab, hasContent, hasThinking, hasCalls };
}

function getInspectorCopyText(row, det) {
  if (!row) return "";
  if ((row.kind === "assistant" && state.assistantTab === "raw") || (row.kind !== "assistant" && state.inspectorMode === "raw")) {
    return JSON.stringify(det?.raw_entry || det || row, null, 2);
  }
  if (det?.diff_blocks && det.diff_blocks.length) {
    return det.diff_blocks
      .map((blk) =>
        (blk.lines || [])
          .map((ln) => {
            const sign = ln.kind === "add" ? "+" : ln.kind === "del" ? "-" : ln.kind === "hunk" ? "" : " ";
            return `${sign}${ln.text}`;
          })
          .join("\n")
      )
      .join("\n\n");
  }
  if (det?.command_info) {
    return `$ ${det.command_info.command}\n\n${det.command_info.output}`;
  }
  if (row.kind === "assistant" && det) {
    const { activeTab, hasContent, hasThinking, hasCalls } = resolveAssistantTab(det);
    if (activeTab === "thinking" && hasThinking) return det.thinking;
    if (activeTab === "calls" && hasCalls) return JSON.stringify(det.tool_calls, null, 2);
    if (hasContent) return det.content;
  }
  return det?.content || det?.error || row.result_preview || row.text || "";
}

function renderInspectorChipsHtml(row, det) {
  const chips = [];
  const mkChip = (k, v, filterExpr, isErr = false) => {
    const cls = `dchip${isErr ? " is-err" : ""}`;
    if (filterExpr) {
      return `<button class="${cls}" type="button" data-add-filter="${esc(filterExpr)}" title="${esc(t("chipFilterHint"))}"><span class="dchip-k">${esc(k)}</span><span class="dchip-v">${esc(v)}</span></button>`;
    }
    return `<span class="${cls}"><span class="dchip-k">${esc(k)}</span><span class="dchip-v">${esc(v)}</span></span>`;
  };
  chips.push(mkChip(t("chipKind"), localizedBadge(row), `kind:${safeKind(row.kind)}`, row.kind === "error"));
  if (row.tool_name) {
    chips.push(mkChip(t("chipTool"), row.tool_name, `tool:${row.tool_name}`));
  }
  const stVal = row.is_error ? "error" : row.status === "RUNNING" ? "running" : "ok";
  chips.push(mkChip(t("chipStatus"), stVal, `status:${stVal}`, row.is_error));
  if (row.turn !== undefined && row.turn !== null) {
    chips.push(mkChip(t("chipTurn"), `#${row.turn}`, `turn:${row.turn}`));
  }
  chips.push(mkChip(t("chipStep"), `#${det.step_index}`, null));
  if (row.duration_s !== null && row.duration_s !== undefined) {
    chips.push(mkChip(t("chipDur"), fmtDur(row.duration_s), null));
  }
  const ec = det.command_info?.exit_code ?? row.exit_code;
  if (ec !== null && ec !== undefined) {
    chips.push(mkChip(t("chipExit"), String(ec), `exit:${ec}`, ec !== 0));
  }
  if (det.model) {
    chips.push(mkChip(t("chipModel"), det.model, null));
  }
  return `<div class="detail-chips">${chips.join("")}</div>`;
}

function renderRawJsonSectionHtml(det, row) {
  const payload = det?.raw_entry || det || row;
  const formatted = formatJsonHighlighted(payload, state.rawJsonFilter);
  const cntText = state.rawJsonFilter.trim()
    ? `${formatted.matchCount}/${formatted.totalLines}`
    : `${formatted.totalLines} L`;
  return `<div class="detail-section">
    <div class="raw-json-bar">
      <input class="raw-json-input" type="search" data-raw-json-filter="1" value="${esc(state.rawJsonFilter)}" placeholder="${esc(t("rawJsonPlaceholder"))}" aria-label="${esc(t("rawJsonPlaceholder"))}" />
      <span class="raw-json-count" data-raw-json-count="1">${esc(cntText)}</span>
    </div>
    <pre class="detail-pre" data-raw-json-pre="1">${formatted.html}</pre>
  </div>`;
}

function renderDetailContentHtml(row) {
  const key = `${row.conversation_id}:${row.step_index}`;
  if (state.loadingSteps.has(key)) {
    return `<div class="prose-text muted">${esc(t("loadingDetail"))}</div>`;
  }
  const det = state.stepDetails.get(key);
  if (!det) {
    return `<pre class="detail-pre">${esc(row.result_preview || row.text || "")}</pre>`;
  }

  const meta = [];
  if (row.tokens?.tok_per_s) meta.push(`${row.tokens.tok_per_s} tok/s`);
  if (det.output_tokens) meta.push(`${t("tokIn")} ${det.input_tokens || 0} · ${t("tokCache")} ${det.cache_read_tokens || 0} · ${t("tokOut")} ${det.output_tokens}`);
  if (det.created_at) meta.push(det.created_at.replace("T", " ").replace("Z", " UTC"));

  const fileInlineLabel = det.file_name ? `${det.file_name} ↗` : t("openFile");
  const fileInlineBtn = !isWideLayout() && det.file_uri
    ? `<button class="tb-btn tb-file-open" data-open-uri="${esc(det.file_uri)}">${esc(fileInlineLabel)}</button>`
    : "";
  const copyInlineBtn = !isWideLayout()
    ? `<button class="tb-btn" data-copy-inline="${esc(row.id)}">${esc(t("copy"))}</button>`
    : "";

  const blocks = [renderInspectorChipsHtml(row, det)];
  if (meta.length || fileInlineBtn || copyInlineBtn) {
    blocks.push(`<div class="detail-meta">${meta.map((m) => `<span>${esc(m)}</span>`).join("")}${fileInlineBtn}${copyInlineBtn}</div>`);
  }

  if (row.kind === "assistant") {
    const { activeTab, hasContent, hasThinking, hasCalls } = resolveAssistantTab(det);

    const tabBtns = [];
    if (hasContent) tabBtns.push(`<button class="detail-tab${activeTab === "content" ? " active" : ""}" data-asst-tab="content">${esc(t("tabResponse"))}</button>`);
    if (hasThinking) tabBtns.push(`<button class="detail-tab${activeTab === "thinking" ? " active" : ""}" data-asst-tab="thinking">${esc(t("tabThinking"))}</button>`);
    if (hasCalls) tabBtns.push(`<button class="detail-tab${activeTab === "calls" ? " active" : ""}" data-asst-tab="calls">${esc(t("tabCalls", { n: det.tool_calls.length }))}</button>`);
    tabBtns.push(`<button class="detail-tab${activeTab === "raw" ? " active" : ""}" data-asst-tab="raw">${esc(t("tabRawJson"))}</button>`);

    const canMd = activeTab === "content" || activeTab === "thinking";
    const mdToggle = canMd
      ? `<div class="detail-tabs">
          <button class="detail-tab${!state.markdownView ? " active" : ""}" data-md-mode="raw">${esc(t("viewRaw"))}</button>
          <button class="detail-tab${state.markdownView ? " active" : ""}" data-md-mode="md">${esc(t("viewMd"))}</button>
        </div>`
      : "";
    blocks.push(`<div class="detail-tabs-row"><div class="detail-tabs">${tabBtns.join("")}</div>${mdToggle}</div>`);

    if (activeTab === "raw") {
      blocks.push(renderRawJsonSectionHtml(det, row));
    } else if (activeTab === "thinking" && hasThinking) {
      blocks.push(state.markdownView ? renderSafeMarkdown(det.thinking) : `<pre class="detail-pre">${esc(det.thinking)}</pre>`);
    } else if (activeTab === "calls" && hasCalls) {
      blocks.push(`<pre class="detail-pre">${esc(JSON.stringify(det.tool_calls, null, 2))}</pre>`);
    } else if (hasContent) {
      blocks.push(state.markdownView ? renderSafeMarkdown(det.content) : `<pre class="detail-pre">${esc(det.content)}</pre>`);
    }
    return blocks.join("");
  }

  const mode = state.inspectorMode === "raw" ? "raw" : "overview";
  blocks.push(`<div class="detail-tabs-row"><div class="detail-tabs">
    <button class="detail-tab${mode === "overview" ? " active" : ""}" data-insp-mode="overview">${esc(t("tabOverview"))}</button>
    <button class="detail-tab${mode === "raw" ? " active" : ""}" data-insp-mode="raw">${esc(t("tabRawJson"))}</button>
  </div></div>`);

  if (mode === "raw") {
    blocks.push(renderRawJsonSectionHtml(det, row));
    return blocks.join("");
  }

  if (det.error) {
    blocks.push(`<div class="detail-section"><div class="detail-label">${esc(t("lblError"))}</div><pre class="detail-pre is-err">${esc(det.error)}</pre></div>`);
  }

  if (det.diff_blocks && det.diff_blocks.length) {
    blocks.push(renderDiffBlocksHtml(det.diff_blocks));
    if (det.content) {
      blocks.push(`<div class="detail-section"><div class="detail-label">${esc(t("lblOutput"))}</div><pre class="detail-pre">${esc(det.content)}</pre></div>`);
    }
    return blocks.join("");
  }

  if (det.command_info) {
    const ec = det.command_info.exit_code;
    const ecBadge = ec !== null && ec !== undefined
      ? `<span class="exit-pill ${ec === 0 ? "exit-ok" : "exit-err"}">exit ${ec}</span>`
      : "";
    blocks.push(`<div class="detail-section"><div class="detail-label"><span>${esc(t("lblCommand"))}</span>${ecBadge}</div><pre class="term-cmd">$ ${esc(det.command_info.command)}</pre></div>`);
    if (det.command_info.output) {
      blocks.push(`<div class="detail-section"><div class="detail-label">${esc(t("lblOutput"))}</div><pre class="detail-pre${ec && ec !== 0 ? " is-err" : ""}">${esc(det.command_info.output)}</pre></div>`);
    }
    return blocks.join("");
  }

  if (det.tool_args && Object.keys(det.tool_args).length) {
    blocks.push(`<div class="detail-section"><div class="detail-label">${esc(t("lblArgs"))}</div><pre class="detail-pre">${esc(JSON.stringify(det.tool_args, null, 2))}</pre></div>`);
  }
  if (det.content) {
    blocks.push(`<div class="detail-section"><div class="detail-label">${esc(t("lblContent"))}</div><pre class="detail-pre">${esc(det.content)}</pre></div>`);
  }
  return blocks.join("");
}

function renderInspector() {
  const pane = el("inspector-pane");
  const resizer = el("split-resizer");
  const row = findRowById(state.selectedRowId);
  if (!row || !isWideLayout()) {
    pane.hidden = true;
    resizer.hidden = true;
    state.lastInspectorKey = "";
    return;
  }
  const key = `${row.conversation_id}:${row.step_index}`;
  const det = state.stepDetails.get(key);
  const loading = state.loadingSteps.has(key);
  const detSig = det
    ? `${det.status}:${det.content?.length || 0}:${det.error?.length || 0}:${det.thinking?.length || 0}:${det.diff_blocks?.length || 0}:${det.command_info ? det.command_info.output?.length || 1 : 0}`
    : "none";
  const inspKey = `${key}|${loading}|${detSig}|${state.assistantTab}|${state.inspectorMode}|${state.markdownView}|${state.maskSecrets}|${state.lang}`;
  pane.hidden = false;
  resizer.hidden = false;
  if (state.inspectorWidth) {
    pane.style.setProperty("--inspector-width", `${state.inspectorWidth}px`);
  }
  if (inspKey === state.lastInspectorKey) return;
  state.lastInspectorKey = inspKey;

  const fileUri = det?.file_uri || row.file_uri || null;
  el("inspector-title").innerHTML = `<span class="kind-badge kb-${esc(safeKind(row.kind))}">${esc(localizedBadge(row))}</span><span>${esc(row.tool_name || `${t("stepWord")} #${row.step_index}`)}</span>`;
  const openBtn = el("btn-open-file");
  openBtn.hidden = !fileUri;
  if (fileUri) {
    openBtn.dataset.openUri = fileUri;
    openBtn.title = det?.file_path || row.file_path || fileUri;
  }
  const inspBody = el("inspector-body");
  preserveRawFilterFocus(inspBody, () => {
    inspBody.innerHTML = renderDetailContentHtml(row);
  });
}

function renderSelectionUpdate(forceRebuild = false) {
  renderInspector();
  if (!isWideLayout() || forceRebuild) {
    renderLedger();
    renderTimeline();
    return;
  }
  const tbody = el("ledger-body");
  const lanesEl = el("timeline-lanes");
  const selId = state.selectedRowId;
  let targetFound = !selId;
  for (const prev of tbody.querySelectorAll("tr.ledger-row.is-selected")) {
    if (prev.dataset.rowId !== selId) {
      prev.classList.remove("is-selected");
      prev.setAttribute("aria-selected", "false");
    } else {
      targetFound = true;
    }
  }
  if (selId && !targetFound) {
    const nextTr = tbody.querySelector(`tr.ledger-row[data-row-id="${CSS.escape(selId)}"]`);
    if (nextTr) {
      nextTr.classList.add("is-selected");
      nextTr.setAttribute("aria-selected", "true");
      targetFound = true;
    }
  }
  if (!targetFound) {
    const vw = state.virtualWindow;
    if (vw && vw.active && vw.indexByRowId.has(selId)) {
      scrollRowIntoView(selId);
    } else {
      renderLedger();
    }
  }
  for (const prevSp of lanesEl.querySelectorAll('.tl-span[data-current="true"]')) {
    if (prevSp.dataset.rowId !== selId) prevSp.dataset.current = "false";
  }
  if (selId) {
    const nextSp = lanesEl.querySelector(`.tl-span[data-row-id="${CSS.escape(selId)}"]`);
    if (nextSp) nextSp.dataset.current = "true";
  }
}

function renderAll() {
  renderTimeline();
  const vis = getVisibleRows();
  renderToolbar(vis);
  renderTokensBar();
  renderBottlenecks();
  renderKindFilters();
  renderInspector();
  renderLedger(vis, false);
}
