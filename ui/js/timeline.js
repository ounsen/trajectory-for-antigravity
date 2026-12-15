const TIMELINE_MAX_ZOOM = 200;

function getMaxTimelineZoom() {
  const total = state.realtimeBounds?.totalSpan || 0;
  return Math.max(TIMELINE_MAX_ZOOM, Math.min(5000, Math.ceil(total / 10)));
}

function isRealtimeActive() {
  return state.timelineMode === "realtime" && state.realtimeBounds !== null;
}

function isRealtimeZoomed() {
  return isRealtimeActive() && state.timelineZoom > 1;
}

function clampTimelinePan() {
  const maxZ = getMaxTimelineZoom();
  if (state.timelineZoom > maxZ) state.timelineZoom = maxZ;
  if (state.timelineZoom <= 1) {
    state.timelineZoom = 1;
    state.timelinePan = 0;
    return;
  }
  const maxPan = Math.max(0, 1 - 1 / state.timelineZoom);
  state.timelinePan = Math.max(0, Math.min(maxPan, state.timelinePan));
}

function ratioToGlobal(ratio) {
  const n = Number(ratio);
  const r = Math.max(0, Math.min(1, Number.isFinite(n) ? n : 0));
  if (!isRealtimeZoomed()) return r;
  return Math.max(0, Math.min(1, state.timelinePan + r / state.timelineZoom));
}

function globalToRatio(g) {
  const n = Number(g);
  const v = Number.isFinite(n) ? n : 0;
  if (!isRealtimeZoomed()) return v;
  return (v - state.timelinePan) * state.timelineZoom;
}

function setTimelineZoom(nextZoom, anchorRatio = 0.5) {
  if (!isRealtimeActive()) return;
  const parsedAnchor = Number(anchorRatio);
  const clampedAnchor = Math.max(0, Math.min(1, Number.isFinite(parsedAnchor) ? parsedAnchor : 0.5));
  const anchorGlobal = ratioToGlobal(clampedAnchor);
  const maxZ = getMaxTimelineZoom();
  const parsedZoom = Number(nextZoom);
  const clampedZoom = Math.max(1, Math.min(maxZ, Number.isFinite(parsedZoom) ? parsedZoom : 1));
  state.timelineZoom = clampedZoom < 1.02 ? 1 : Number(clampedZoom.toFixed(3));
  if (state.timelineZoom <= 1) {
    state.timelinePan = 0;
  } else {
    state.timelinePan = anchorGlobal - clampedAnchor / state.timelineZoom;
    clampTimelinePan();
  }
  renderTimeline();
}

function panTimelineBy(deltaTrackRatio) {
  if (!isRealtimeZoomed()) return;
  state.timelinePan += deltaTrackRatio / state.timelineZoom;
  clampTimelinePan();
  renderTimeline();
}

function resetTimelineZoom() {
  state.timelineZoom = 1;
  state.timelinePan = 0;
  renderTimeline();
}

function getRangeBounds() {
  if (state.rangeStart === null || state.rangeEnd === null) return null;
  const lo = Math.min(state.rangeStart, state.rangeEnd);
  const hi = Math.max(state.rangeStart, state.rangeEnd);
  if (hi - lo <= 1e-7) return null;
  return [lo, hi];
}

function formatRangeText(range) {
  if (!range) return "";
  if (isRealtimeActive() && state.realtimeBounds) {
    const total = state.realtimeBounds.totalSpan;
    const t1 = range[0] * total;
    const t2 = range[1] * total;
    const spanStep = t2 - t1 < 1 ? 0.1 : t2 - t1 < 3600 ? 1 : 60;
    return `${t("rangePrefix")} ${fmtAxisTick(t1, spanStep)}–${fmtAxisTick(t2, spanStep)}`;
  }
  return `${t("rangePrefix")} ${Math.round(range[0] * 100)}%–${Math.round(range[1] * 100)}%`;
}

function computeRealtimeLayout(spans) {
  let firstTs = null;
  for (const sp of spans) {
    if (sp.start_ts !== null && sp.start_ts !== undefined) {
      const n = Number(sp.start_ts);
      if (Number.isFinite(n)) {
        firstTs = n;
        break;
      }
    }
  }
  let minTs = Infinity;
  let maxTs = -Infinity;
  const timed = [];
  let prevEnd = firstTs !== null ? firstTs : 0;
  for (const sp of spans) {
    let s = sp.start_ts !== null && sp.start_ts !== undefined ? Number(sp.start_ts) : prevEnd;
    if (!Number.isFinite(s)) s = prevEnd;
    const rawDur = Number(sp.duration_s);
    const safeDur = Math.max(0.25, Number.isFinite(rawDur) && rawDur > 0 ? rawDur : 0.3);
    let e =
      sp.end_ts !== null && sp.end_ts !== undefined
        ? Number(sp.end_ts)
        : s + safeDur;
    if (!Number.isFinite(e) || e <= s) e = s + safeDur;
    prevEnd = e;
    if (s < minTs) minTs = s;
    if (e > maxTs) maxTs = e;
    timed.push({ sp, s, e });
  }
  const totalSpan = Math.max(maxTs - minTs, 1);
  state.realtimeBounds = { minTs, maxTs, totalSpan };

  const laneEnds = { 0: [], 1: [], 2: [] };
  const byLaneCount = { 0: 1, 1: 1, 2: 1 };
  const items = timed.map(({ sp, s, e }) => {
    const lane = Number(sp.lane ?? 2);
    const tracks = laneEnds[lane] || (laneEnds[lane] = []);
    let subLane = -1;
    for (let i = 0; i < tracks.length; i++) {
      if (tracks[i] <= s + 0.02) {
        subLane = i;
        tracks[i] = e;
        break;
      }
    }
    if (subLane === -1) {
      subLane = Math.min(tracks.length, 3);
      tracks[subLane] = e;
    }
    byLaneCount[lane] = Math.max(byLaneCount[lane], Math.min(tracks.length, 4));
    const left = (s - minTs) / totalSpan;
    const width = Math.max(1e-9, (e - s) / totalSpan);
    return {
      ...sp,
      left,
      width: Math.min(1 - left, width),
      right: Math.min(1, left + width),
      offsetS: s - minTs,
      subLane,
    };
  });
  return items.map((it) => ({ ...it, subLaneCount: byLaneCount[Number(it.lane ?? 2)] || 1 }));
}

function computeSpanLayout(spans) {
  if (!spans.length) {
    state.realtimeBounds = null;
    return [];
  }
  if (state.timelineMode === "realtime") {
    const hasTs = spans.some((sp) => sp.start_ts !== null && sp.start_ts !== undefined);
    if (hasTs) return computeRealtimeLayout(spans);
  }
  state.realtimeBounds = null;
  let weights;
  if (state.timelineMode === "duration") {
    const raw = spans.map((sp) => Math.max(0.2, Number(sp.duration_s || 0.25)));
    const sorted = [...raw].sort((a, b) => a - b);
    const p85 = sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.85))] || 2;
    const cap = Math.max(12, p85 * 5);
    weights = raw.map((d) => Math.min(d, cap));
  } else {
    weights = spans.map(() => 1);
  }
  const total = weights.reduce((a, b) => a + b, 0) || 1;
  let acc = 0;
  return spans.map((sp, i) => {
    const w = weights[i] / total;
    const item = {
      ...sp,
      left: acc,
      width: w,
      right: acc + w,
      subLane: 0,
      subLaneCount: 1,
    };
    acc += w;
    return item;
  });
}

function renderZoomControls() {
  const box = el("timeline-zoom");
  if (!box) return;
  const isRt = isRealtimeActive();
  box.hidden = !isRt;
  if (!isRt) return;
  clampTimelinePan();
  const z = state.timelineZoom;
  const label =
    z >= 1000
      ? `${(z / 1000).toFixed(1).replace(/\.0$/, "")}k×`
      : z >= 10
        ? `${Math.round(z)}×`
        : Number.isInteger(z)
          ? `${z}×`
          : `${z.toFixed(1)}×`;
  const resetBtn = el("btn-zoom-reset");
  resetBtn.textContent = label;
  resetBtn.classList.toggle("is-zoomed", z > 1);
  el("btn-zoom-out").disabled = z <= 1;
  el("btn-zoom-in").disabled = z >= getMaxTimelineZoom();
}

function renderTimeAxis() {
  const axisEl = el("timeline-axis");
  const plot = el("timeline-plot");
  const isRt = isRealtimeActive();
  plot.classList.toggle("is-realtime", isRt);
  axisEl.hidden = !isRt;
  renderZoomControls();
  if (!isRt) {
    axisEl.innerHTML = "";
    return;
  }
  clampTimelinePan();
  const total = state.realtimeBounds.totalSpan;
  const viewStartOffset = state.timelinePan * total;
  const viewSpan = total / Math.max(1, state.timelineZoom);
  const viewEndOffset = viewStartOffset + viewSpan;
  const steps = [0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1200, 3600, 7200, 21600, 86400];
  const step = steps.find((st) => viewSpan / st <= 7) || Math.ceil(viewSpan / 6);
  const firstTick = Math.ceil(viewStartOffset / step) * step;
  const ticks = [];
  for (let sec = firstTick; sec <= viewEndOffset + step * 0.001; sec += step) {
    const pct = ((sec - viewStartOffset) / Math.max(viewSpan, 0.001)) * 100;
    if (pct < -0.5 || pct > 96) continue;
    const clampedPct = Math.max(0, pct);
    const lbl = fmtAxisTick(sec, step);
    ticks.push(`<span class="tl-tick" style="left:${clampedPct.toFixed(2)}%">${esc(lbl)}</span>`);
  }
  axisEl.innerHTML = ticks.join("");
}

function updateTimelineSelectionOverlay() {
  const selEl = el("timeline-selection");
  const edgesEl = el("timeline-selection-edges");
  const clearBtn = el("btn-clear-range");
  const range = getRangeBounds();
  if (range) {
    const rawLo = globalToRatio(range[0]);
    const rawHi = globalToRatio(range[1]);
    const hasOverlap = rawHi > 0 && rawLo < 1;
    if (hasOverlap) {
      const visLo = Math.max(0, Math.min(1, rawLo));
      const visHi = Math.max(visLo, Math.min(1, rawHi));
      const leftPct = `${(visLo * 100).toFixed(3)}%`;
      const widthCss = `max(2px, ${((visHi - visLo) * 100).toFixed(3)}%)`;
      selEl.style.left = leftPct;
      selEl.style.width = widthCss;
      edgesEl.style.left = leftPct;
      edgesEl.style.width = widthCss;
    }
    selEl.hidden = !hasOverlap;
    edgesEl.hidden = !hasOverlap;
    clearBtn.hidden = false;
    el("range-label").textContent = formatRangeText(range);
  } else {
    selEl.hidden = true;
    edgesEl.hidden = true;
    clearBtn.hidden = true;
  }
}

function renderTimeline() {
  const traj = state.trajectory;
  const lanesEl = el("timeline-lanes");
  const boundsEl = el("timeline-boundaries");
  const emptyEl = el("timeline-empty");
  const selEl = el("timeline-selection");
  const edgesEl = el("timeline-selection-edges");

  const spans = traj?.spans || [];
  if (!spans.length) {
    lanesEl.innerHTML = "";
    boundsEl.innerHTML = "";
    emptyEl.hidden = false;
    selEl.hidden = true;
    edgesEl.hidden = true;
    el("timeline-viewport").hidden = true;
    state.spanLayout = [];
    state.realtimeBounds = null;
    renderTimeAxis();
    return;
  }

  emptyEl.hidden = true;
  const layout = computeSpanLayout(spans);
  state.spanLayout = layout;
  renderTimeAxis();

  const activeTokens = getActiveQueryTokens();
  const rowById = new Map((traj.rows || []).map((r) => [r.id, r]));
  const range = getRangeBounds();
  const isRt = isRealtimeActive();

  const boundaries = [];
  for (let i = 1; i < layout.length; i++) {
    if (layout[i].turn_start) {
      const visLeft = globalToRatio(layout[i].left);
      if (visLeft >= 0 && visLeft <= 1) {
        boundaries.push(`<div class="tl-boundary" style="left:${(visLeft * 100).toFixed(3)}%"></div>`);
      }
    }
  }
  boundsEl.innerHTML = boundaries.join("");

  const baseTops = [0, 14, 28];
  const spanHtml = [];
  for (const sp of layout) {
    const rawVisLeft = globalToRatio(sp.left);
    const rawVisRight = globalToRatio(sp.right);
    if (isRt && (rawVisRight <= 0 || rawVisLeft >= 1)) {
      continue;
    }
    const visLeft = Math.max(0, Math.min(1, rawVisLeft));
    const visRight = Math.max(visLeft, Math.min(1, rawVisRight));
    const visWidth = Math.max(0, visRight - visLeft);

    const row = rowById.get(sp.row_id);
    const matchKind =
      !state.kindFilter ||
      (state.kindFilter === "error" ? Boolean(row?.is_error) : row?.kind === state.kindFilter);
    const matchSearch =
      matchKind &&
      (!activeTokens.length || (row && rowMatchesQuery(row, activeTokens, state.serverSearchMatches))) &&
      (!state.errorsOnly || Boolean(row?.is_error)) &&
      rowMatchesToolFilter(row);
    const inRange = !range || (sp.right >= range[0] && sp.left <= range[1]);
    const isCurrent = sp.row_id === state.selectedRowId;
    const wStyle = isRt
      ? `max(3px, ${(visWidth * 100).toFixed(3)}%)`
      : `max(2px, calc(${(visWidth * 100).toFixed(3)}% - 1.5px))`;
    let posExtra = "";
    if (isRt && sp.subLaneCount > 1) {
      const laneTop = baseTops[sp.lane] ?? 28;
      const laneH = sp.lane === 2 ? 12 : 10;
      const h = Math.max(2.5, (laneH - (sp.subLaneCount - 1)) / sp.subLaneCount);
      const top = laneTop + sp.subLane * (h + 1);
      posExtra = `top:${top.toFixed(1)}px;height:${h.toFixed(1)}px;`;
    }
    const lbl = formatSpanLabel(sp) + (isRt && sp.offsetS !== undefined ? ` · +${fmtDur(sp.offsetS)}` : "");
    spanHtml.push(
      `<div class="tl-span" data-row-id="${esc(sp.row_id)}" data-lane="${sp.lane}" data-kind="${esc(sp.kind)}" data-error="${sp.is_error}" data-selected="${inRange}" data-search-match="${matchSearch}" data-current="${isCurrent}" data-label="${esc(lbl)}" style="left:${(visLeft * 100).toFixed(3)}%;width:${wStyle};${posExtra}"></div>`
    );
  }
  lanesEl.innerHTML = spanHtml.join("");

  updateTimelineSelectionOverlay();
  updateViewportIndicator();
}

function findVirtualIndexAtY(tops, y) {
  let lo = 0;
  let hi = Math.max(0, tops.length - 2);
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (tops[mid + 1] <= y) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

function updateViewportIndicator() {
  const vp = el("timeline-viewport");
  const pane = el("table-pane");
  if (!state.spanLayout.length || pane.scrollHeight <= pane.clientHeight + 20) {
    vp.hidden = true;
    return;
  }
  const byId = new Map(state.spanLayout.map((s) => [s.row_id, s]));
  const topY = pane.scrollTop;
  const botY = topY + pane.clientHeight;
  let s1 = null;
  let s2 = null;

  const vw = state.virtualWindow;
  if (vw && vw.active && vw.items.length) {
    const i1 = findVirtualIndexAtY(vw.tops, topY);
    const i2 = findVirtualIndexAtY(vw.tops, botY);
    for (let i = i1; i <= i2 && i < vw.items.length; i++) {
      const it = vw.items[i];
      const sp =
        (it.rowId ? byId.get(it.rowId) : null) ||
        (it.rootParentRowId ? byId.get(it.rootParentRowId) : null);
      if (!sp) continue;
      if (s1 === null) s1 = sp;
      s2 = sp;
    }
  } else {
    const rows = pane.querySelectorAll("tr.ledger-row");
    if (!rows.length) {
      vp.hidden = true;
      return;
    }
    for (const tr of rows) {
      const y = tr.offsetTop;
      const h = tr.offsetHeight;
      if (y + h < topY) continue;
      if (y > botY) break;
      const sp = byId.get(tr.dataset.rowId) || (tr.dataset.parentRowId ? byId.get(tr.dataset.parentRowId) : null);
      if (!sp) continue;
      if (s1 === null) s1 = sp;
      s2 = sp;
    }
  }

  if (!s1 || !s2) {
    vp.hidden = true;
    return;
  }
  const gLeft = Math.min(s1.left, s2.left);
  const gRight = Math.max(s1.right, s2.right);
  const visLeft = Math.max(0, Math.min(1, globalToRatio(gLeft)));
  const visRight = Math.max(0, Math.min(1, globalToRatio(gRight)));
  if (visRight <= visLeft) {
    vp.hidden = true;
    return;
  }
  vp.style.left = `${(visLeft * 100).toFixed(2)}%`;
  vp.style.width = `${Math.max(2, (visRight - visLeft) * 100).toFixed(2)}%`;
  vp.hidden = false;
}

function getSelectedRowIdsInRange() {
  const range = getRangeBounds();
  if (!range) return null;
  const set = new Set();
  for (const sp of state.spanLayout) {
    if (sp.right >= range[0] && sp.left <= range[1]) {
      set.add(sp.row_id);
    }
  }
  return set;
}
