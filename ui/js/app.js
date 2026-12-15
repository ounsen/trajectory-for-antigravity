const { App, applyDocumentTheme, applyHostStyleVariables, McpUiOpenLinkResultSchema } = __EXT_APPS;

const app = new App({ name: "Trajectory", version: "0.2.0" }, {});

function showToast(msg, undoFn = null) {
  const node = el("toast");
  const txt = el("toast-text");
  const undoBtn = el("btn-toast-undo");
  txt.textContent = msg;
  state.toastUndoFn = typeof undoFn === "function" ? undoFn : null;
  undoBtn.hidden = !state.toastUndoFn;
  node.hidden = false;
  clearTimeout(showToast._tid);
  showToast._tid = setTimeout(() => {
    node.hidden = true;
    state.toastUndoFn = null;
    undoBtn.hidden = true;
  }, state.toastUndoFn ? 4200 : 2400);
}

function setErrorBanner(msg) {
  state.errorMsg = msg || "";
  const banner = el("error-banner");
  if (state.errorMsg) {
    el("error-banner-text").textContent = state.errorMsg;
    banner.hidden = false;
  } else {
    banner.hidden = true;
  }
}

function applyTheme(ctx) {
  if (!ctx) return;
  if (ctx.theme) {
    applyDocumentTheme(ctx.theme);
    document.documentElement.setAttribute("data-theme", ctx.theme);
  }
  if (ctx.styles?.variables) {
    applyHostStyleVariables(ctx.styles.variables);
  }
  if (ctx.locale) {
    applyLocale(ctx.locale);
    if (state.trajectory) renderAll();
  }
}

function extractStructured(res) {
  if (!res) return null;
  return res.structuredContent || res.structured_content || null;
}

async function callTool(name, args = {}) {
  const res = await app.callServerTool({ name, arguments: args });
  if (res?.isError) {
    const errTxt = res.content?.[0]?.text || "Tool error";
    throw new Error(errTxt);
  }
  return extractStructured(res);
}

async function openWorkspaceFile(uri) {
  if (!isSafeLocalFileUri(uri)) {
    showToast(t("fileInvalidUri"));
    return;
  }
  try {
    const res = await app.request(
      { method: "com.google.antigravity/toggle-aux-pane", params: { tabType: "fileView", uri } },
      McpUiOpenLinkResultSchema
    );
    if (res?.isError) {
      showToast(t("fileGlobalNote"));
    } else {
      showToast(t("fileOpened"));
    }
  } catch {
    showToast(t("fileGlobalNote"));
  }
}

async function openExternalUrl(url) {
  try {
    const u = new URL(url);
    if (u.protocol !== "http:" && u.protocol !== "https:" && u.protocol !== "mailto:") return;
    if (typeof app.openLink === "function") {
      await app.openLink({ url: u.href });
    }
  } catch {
  }
}

async function copyTextReliable(txt) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(txt);
      return true;
    }
  } catch {
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = txt;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    ta.style.pointerEvents = "none";
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}

function clearProgrammaticScroll() {
  state.programmaticScroll = false;
  clearTimeout(state.programmaticScrollTimer);
  state.programmaticScrollTimer = null;
}

function scrollToBottom(smooth = false) {
  const pane = el("table-pane");
  if (smooth && typeof pane.scrollTo === "function") {
    state.programmaticScroll = true;
    clearTimeout(state.programmaticScrollTimer);
    state.programmaticScrollTimer = setTimeout(clearProgrammaticScroll, 900);
    pane.scrollTo({ top: pane.scrollHeight, behavior: "smooth" });
  } else {
    clearProgrammaticScroll();
    pane.scrollTop = pane.scrollHeight;
  }
  updateVirtualLedgerOnScroll();
  updateViewportIndicator();
}

function isNearBottom() {
  const pane = el("table-pane");
  return pane.scrollHeight - pane.scrollTop - pane.clientHeight < 36;
}

function invalidateLiveCaches(traj) {
  const rows = traj?.rows || [];
  let selectedNeedsReload = null;
  const visitedSubs = new Set(traj?.conversation_id ? [traj.conversation_id] : []);

  const walkRows = (rowList, depth) => {
    for (const row of rowList) {
      const key = `${row.conversation_id}:${row.step_index}`;
      const cached = state.stepDetails.get(key);
      if (cached && (cached.status === "RUNNING" || row.status === "RUNNING" || !cached.found)) {
        state.stepDetails.delete(key);
        if (state.selectedRowId === row.id) {
          selectedNeedsReload = row;
        }
      }
      if (depth < 5 && row.kind === "subtool") {
        for (const sub of getRowSubagents(row)) {
          const subCid = sub.conversation_id;
          if (!subCid || visitedSubs.has(subCid)) continue;
          visitedSubs.add(subCid);
          const prevSteps = state.subagentSteps.get(subCid);
          if (state.expandedSubagents.has(subCid)) {
            if (prevSteps !== sub.steps_count || traj.is_live) {
              state.subagentSteps.set(subCid, sub.steps_count);
              ensureSubagentRows(subCid, true);
            }
            const nestedRows = state.subagentRows.get(subCid);
            if (nestedRows?.length) {
              walkRows(nestedRows, depth + 1);
            }
          }
        }
      }
    }
  };

  walkRows(rows, 0);
  if (selectedNeedsReload) {
    state.lastInspectorKey = "";
    ensureStepDetail(selectedNeedsReload.conversation_id, selectedNeedsReload.step_index, true);
  }
}

function ingestTrajectory(payload) {
  if (!payload) return;
  if (payload.unchanged) {
    if (state.trajectory) {
      let needsToolbar = false;
      if (typeof payload.is_live === "boolean" && state.trajectory.is_live !== payload.is_live) {
        state.trajectory.is_live = payload.is_live;
        el("live-dot").classList.toggle("live", Boolean(state.trajectory.is_live && state.autoFollow));
      }
      if (payload.pending_stale && state.trajectory.pending_action) {
        state.trajectory.pending_action = null;
        needsToolbar = true;
      }
      if (needsToolbar) renderToolbar();
    }
    updateCacheFreshnessUi();
    return;
  }

  let grew = false;
  if (payload.trajectory) {
    const cid = payload.trajectory.conversation_id;
    const sameSession = state.selectedSessionId === cid;
    if (!sameSession && state.selectedSessionId) {
      resetSessionState();
    }
    state.selectedSessionId = cid;
    state.lastEtag = payload.etag || payload.trajectory.etag || null;
    const nextCount = (payload.trajectory.rows || []).length;
    grew = sameSession && state.lastRowCount > 0 && nextCount > state.lastRowCount;
    state.lastRowCount = nextCount;
    state.trajectory = payload.trajectory;
    state.idleTicks = payload.trajectory.is_live || payload.trajectory.pending_action ? 0 : state.idleTicks;
    invalidateLiveCaches(payload.trajectory);
  } else {
    state.trajectory = null;
    state.lastEtag = null;
  }
  renderAll();
  if (grew && state.autoFollow) {
    scrollToBottom(false);
  }
  if (extractFreeTextQuery(getActiveQueryTokens())) {
    scheduleServerSearch();
  }
}

async function refreshSessions(forceTitles = false) {
  if (state.sessionsInFlight) {
    state.pendingSessionsRefresh = true;
    if (state.sessionsPromise) await state.sessionsPromise;
    if (!state.sessionsInFlight && state.pendingSessionsRefresh) {
      state.pendingSessionsRefresh = false;
      return refreshSessions(forceTitles);
    }
    if (state.sessionsPromise) await state.sessionsPromise;
    return;
  }
  state.sessionsInFlight = true;
  const reqMask = state.maskSecrets;
  const reqSource = state.sourceFilter;
  const run = (async () => {
    try {
      const data = await callTool("app_list_sessions", {
        limit: 40,
        source: reqSource,
        force_titles: forceTitles,
        mask_secrets: reqMask,
      });
      if (data && reqMask === state.maskSecrets && reqSource === state.sourceFilter) {
        state.listing = data;
        state.lastSessionsFetchTs = Date.now();
        renderSourceSwitch();
        renderSessionSelect();
      }
    } catch (err) {
      setErrorBanner(`${t("errLoad")} (${err.message})`);
    } finally {
      state.sessionsInFlight = false;
      state.sessionsPromise = null;
    }
  })();
  state.sessionsPromise = run;
  await run;
  if (state.pendingSessionsRefresh || reqMask !== state.maskSecrets || reqSource !== state.sourceFilter) {
    state.pendingSessionsRefresh = false;
    await refreshSessions(false);
  }
}

async function refreshTrajectory(explicitCid = null, force = false) {
  if (state.inFlight) {
    if (explicitCid) state.pendingSessionId = explicitCid;
    if (force) state.pendingForce = true;
    return;
  }
  state.inFlight = true;
  const reqMask = state.maskSecrets;
  try {
    const target = explicitCid !== null ? explicitCid : state.selectedSessionId;
    const args = { mask_secrets: reqMask };
    if (target) args.conversation_id = target;
    if (!force && state.lastEtag && (!explicitCid || explicitCid === state.selectedSessionId)) {
      args.if_none_match = state.lastEtag;
    }
    const data = await callTool("app_get_trajectory", args);
    setErrorBanner("");
    if (data && !state.pendingSessionId && !state.pendingForce && reqMask === state.maskSecrets) {
      if (explicitCid && explicitCid !== state.selectedSessionId) {
        resetSessionState();
        state.selectedSessionId = explicitCid;
      }
      ingestTrajectory(data);
    }
  } catch (err) {
    setErrorBanner(`${t("errLoad")} (${err.message})`);
  } finally {
    state.inFlight = false;
    if (state.pendingSessionId || state.pendingForce || reqMask !== state.maskSecrets) {
      const nextCid = state.pendingSessionId;
      state.pendingSessionId = null;
      state.pendingForce = false;
      refreshTrajectory(nextCid, true);
    } else {
      scheduleNextPoll();
    }
  }
}

function scheduleNextPoll() {
  clearTimeout(state.pollTimer);
  state.pollTimer = null;
  if (document.hidden) return;
  const isLive = Boolean(state.trajectory?.is_live);
  const hasPending = Boolean(state.trajectory?.pending_action);
  let delay;
  if (isLive) {
    state.idleTicks = 0;
    delay = 3000;
  } else if (hasPending) {
    state.idleTicks = Math.min(state.idleTicks + 1, 10);
    delay = state.idleTicks <= 5 ? 5000 : 15000;
  } else {
    state.idleTicks = Math.min(state.idleTicks + 1, 10);
    delay = state.idleTicks <= 2 ? 15000 : 25000;
  }
  state.pollTimer = setTimeout(() => {
    state.pollTimer = null;
    if (document.hidden) return;
    if (state.dragging || state.panning) {
      scheduleNextPoll();
      return;
    }
    refreshTrajectory();
  }, delay);
}

async function ensureStepDetail(cid, stepIndex, force = false) {
  const key = `${cid}:${stepIndex}`;
  if ((!force && state.stepDetails.has(key)) || state.loadingSteps.has(key)) return;
  state.loadingSteps.add(key);
  const reqMask = state.maskSecrets;
  const reqEpoch = state.sessionEpoch;
  state.lastInspectorKey = "";
  renderInspector();
  if (!isWideLayout()) renderLedger();
  try {
    const detail = await callTool("app_get_step_detail", {
      conversation_id: cid,
      step_index: stepIndex,
      mask_secrets: reqMask,
    });
    if (detail && reqMask === state.maskSecrets && reqEpoch === state.sessionEpoch) {
      state.stepDetails.set(key, detail);
    }
  } catch (err) {
    if (reqMask === state.maskSecrets && reqEpoch === state.sessionEpoch) {
      state.stepDetails.set(key, { found: false, status: "RUNNING", error: String(err.message || err) });
    }
  } finally {
    state.loadingSteps.delete(key);
    if (reqEpoch !== state.sessionEpoch) return;
    if (reqMask !== state.maskSecrets && state.selectedRowId === key) {
      ensureStepDetail(cid, stepIndex, true);
      return;
    }
    state.lastInspectorKey = "";
    renderInspector();
    if (!isWideLayout()) renderLedger();
  }
}

async function ensureSubagentRows(subCid, force = false) {
  if ((!force && state.subagentRows.has(subCid)) || state.loadingSubagents.has(subCid)) return;
  state.loadingSubagents.add(subCid);
  const reqMask = state.maskSecrets;
  const reqEpoch = state.sessionEpoch;
  renderLedger();
  try {
    const data = await callTool("app_get_trajectory", {
      conversation_id: subCid,
      mask_secrets: reqMask,
    });
    if (reqMask === state.maskSecrets && reqEpoch === state.sessionEpoch) {
      const rows = data?.trajectory?.rows || [];
      state.subagentRows.set(subCid, rows);
      state.subagentSteps.set(subCid, rows.length);
    }
  } catch (err) {
    if (reqMask === state.maskSecrets && reqEpoch === state.sessionEpoch) {
      showToast(`${t("errSubagent")} (${err.message})`);
      if (!state.subagentRows.has(subCid)) state.subagentRows.set(subCid, []);
    }
  } finally {
    state.loadingSubagents.delete(subCid);
    if (reqEpoch !== state.sessionEpoch) return;
    if (reqMask !== state.maskSecrets && state.expandedSubagents.has(subCid)) {
      ensureSubagentRows(subCid, true);
      return;
    }
    renderLedger();
    renderInspector();
  }
}

function scheduleServerSearch() {
  clearTimeout(state.searchTimer);
  state.searchTimer = null;
  const q = extractFreeTextQuery(getActiveQueryTokens());
  state.serverSearchMatches.clear();
  if (!q || !state.trajectory?.conversation_id) {
    renderTimeline();
    renderLedger();
    return;
  }
  const reqId = ++state.searchReqSeq;
  const cid = state.trajectory.conversation_id;
  const reqMask = state.maskSecrets;
  const reqEpoch = state.sessionEpoch;
  state.searchTimer = setTimeout(async () => {
    try {
      const res = await callTool("app_search_trajectory", {
        conversation_id: cid,
        query: q,
        include_subagents: true,
        mask_secrets: reqMask,
      });
      if (
        reqId !== state.searchReqSeq ||
        reqMask !== state.maskSecrets ||
        reqEpoch !== state.sessionEpoch ||
        cid !== state.trajectory?.conversation_id
      ) {
        return;
      }
      const map = new Map();
      const autoExpand = new Set();
      let autoExpandChains = 0;
      for (const m of res?.matches || []) {
        map.set(m.row_id, m);
        if (m.parent_row_id && !map.has(m.parent_row_id)) {
          map.set(m.parent_row_id, { ...m, via_subagent: true });
        }
        for (const ancRowId of m.ancestor_row_ids || []) {
          if (ancRowId && !map.has(ancRowId)) {
            map.set(ancRowId, { ...m, via_subagent: true });
          }
        }
        const ancSubs = (m.ancestor_subagent_ids || []).filter(Boolean);
        if (ancSubs.length && autoExpandChains < 3) {
          let addedAny = false;
          for (const anc of ancSubs) {
            if (!autoExpand.has(anc)) {
              autoExpand.add(anc);
              addedAny = true;
            }
          }
          if (addedAny) autoExpandChains += 1;
        }
      }
      state.serverSearchMatches = map;
      for (const subCid of autoExpand) {
        state.expandedSubagents.add(subCid);
        ensureSubagentRows(subCid);
      }
      renderTimeline();
      renderLedger();
    } catch {
      if (reqId === state.searchReqSeq && reqEpoch === state.sessionEpoch) {
        state.serverSearchMatches.clear();
        renderTimeline();
        renderLedger();
      }
    }
  }, 200);
}

function pushNavHistory() {
  if (state.navRestoring) return;
  const entry = {
    selectedRowId: state.selectedRowId,
    rangeStart: state.rangeStart,
    rangeEnd: state.rangeEnd,
  };
  const cur = state.navHistory[state.navPos];
  if (
    cur &&
    cur.selectedRowId === entry.selectedRowId &&
    cur.rangeStart === entry.rangeStart &&
    cur.rangeEnd === entry.rangeEnd
  ) {
    return;
  }
  if (state.navPos < state.navHistory.length - 1) {
    state.navHistory = state.navHistory.slice(0, state.navPos + 1);
  }
  state.navHistory.push(entry);
  if (state.navHistory.length > 50) {
    state.navHistory.shift();
  }
  state.navPos = state.navHistory.length - 1;
  el("btn-nav-back").disabled = state.navPos <= 0;
  el("btn-nav-fwd").disabled = state.navPos >= state.navHistory.length - 1;
}

function expandTurn(turn) {
  if (turn === undefined || turn === null) return false;
  const hadTurn = state.collapsedTurns.delete(turn);
  const hadCalls = state.collapsedCallTurns.delete(turn);
  if (!hadTurn && !hadCalls) return false;
  state.turnsExpanded = state.collapsedTurns.size === 0;
  state.callsExpanded = state.collapsedCallTurns.size === 0;
  return true;
}

function revealRowForNavigation(row) {
  if (!row) return;
  expandTurn(row.turn);
  const rootCid = state.trajectory?.conversation_id;
  if (rootCid && row.conversation_id && row.conversation_id !== rootCid) {
    state.expandedSubagents.add(row.conversation_id);
    for (const parentRow of state.trajectory?.rows || []) {
      if (parentRow.kind !== "subtool") continue;
      const subs = getRowSubagents(parentRow);
      if (subs.some((s) => s.conversation_id === row.conversation_id)) {
        expandTurn(parentRow.turn);
      }
    }
  }
}

function navigateHistory(delta) {
  const nextPos = state.navPos + delta;
  if (nextPos < 0 || nextPos >= state.navHistory.length) return;
  state.navPos = nextPos;
  const snap = state.navHistory[nextPos];
  state.navRestoring = true;
  try {
    state.selectedRowId = snap.selectedRowId;
    state.rangeStart = snap.rangeStart;
    state.rangeEnd = snap.rangeEnd;
    const row = snap.selectedRowId ? findRowById(snap.selectedRowId) : null;
    if (row) revealRowForNavigation(row);
    renderToolbar();
    renderSelectionUpdate(true);
    if (row) {
      ensureStepDetail(row.conversation_id, row.step_index);
      requestAnimationFrame(() => scrollRowIntoView(row.id));
    }
  } finally {
    state.navRestoring = false;
  }
}

function selectRow(rowId, cid, stepIndex, scroll = false, toggle = true) {
  if (toggle && state.selectedRowId === rowId && !scroll) {
    state.selectedRowId = null;
    pushNavHistory();
    renderSelectionUpdate();
    return;
  }
  state.selectedRowId = rowId;
  pushNavHistory();
  renderSelectionUpdate();
  ensureStepDetail(cid, stepIndex);
  if (scroll) {
    requestAnimationFrame(() => scrollRowIntoView(rowId));
  }
}

function jumpError(direction) {
  const errRows = (state.trajectory?.rows || []).filter((r) => r.is_error);
  if (!errRows.length) return;
  const idx = errRows.findIndex((r) => r.id === state.selectedRowId);
  const nextIdx = idx === -1 ? (direction > 0 ? 0 : errRows.length - 1) : (idx + direction + errRows.length) % errRows.length;
  const target = errRows[nextIdx];
  if (expandTurn(target.turn)) renderToolbar();
  selectRow(target.id, target.conversation_id, target.step_index, true, false);
}

function closeExportMenu(restoreFocus = false) {
  const menu = el("export-menu");
  if (typeof menu.hidePopover === "function") {
    try {
      menu.hidePopover();
    } catch {
    }
  }
  menu.hidden = true;
  state.exportMenuOpen = false;
  el("btn-export").setAttribute("aria-expanded", "false");
  if (restoreFocus) el("btn-export").focus();
}

function toggleExportMenu() {
  const menu = el("export-menu");
  const btn = el("btn-export");
  if (state.exportMenuOpen) {
    closeExportMenu();
    return;
  }
  const rect = btn.getBoundingClientRect();
  menu.hidden = false;
  if (typeof menu.showPopover === "function") {
    try {
      menu.showPopover();
    } catch {
    }
  }
  const menuW = menu.offsetWidth || 235;
  const menuH = menu.offsetHeight || 190;
  const maxLeft = Math.max(8, window.innerWidth - menuW - 8);
  const left = Math.max(8, Math.min(Math.round(rect.right - menuW), maxLeft));
  const openUp = rect.bottom + 4 + menuH > window.innerHeight - 8 && rect.top > menuH + 12;
  const top = openUp
    ? Math.max(8, Math.round(rect.top - menuH - 4))
    : Math.max(8, Math.min(Math.round(rect.bottom + 4), Math.max(8, window.innerHeight - menuH - 8)));
  menu.style.top = `${top}px`;
  menu.style.left = `${left}px`;
  state.exportMenuOpen = true;
  btn.setAttribute("aria-expanded", "true");
  const firstItem = menu.querySelector("[role='menuitem']");
  if (firstItem) firstItem.focus();
}

async function runExport(mode = "full", action = "download") {
  closeExportMenu();
  const traj = state.trajectory;
  if (!traj?.conversation_id) return;
  const redact = Boolean(el("chk-export-redact").checked);
  const includeSubagents = Boolean(el("chk-export-subagents").checked);
  const hasFilter = hasAnyActiveFilter();
  const stepIndices = hasFilter ? getVisibleRows().map((r) => r.step_index) : null;
  if (hasFilter && (!stepIndices || stepIndices.length === 0)) {
    showToast(t("exportEmpty"));
    return;
  }
  const baseArgs = {
    conversation_id: traj.conversation_id,
    export_format: "markdown",
    mode: mode === "summary" ? "summary" : "full",
    redact,
    include_subagents: includeSubagents,
    lang: state.lang,
  };
  if (stepIndices !== null) baseArgs.step_indices = stepIndices;

  if (action === "copy") {
    try {
      const res = await callTool("app_export_trajectory", { ...baseArgs, save_to_disk: false });
      if (res?.content) {
        const copied = await copyTextReliable(res.content);
        if (copied) {
          showToast(
            res.redacted_count
              ? t("copiedMarkdownRedacted", { n: res.redacted_count })
              : t("copiedMarkdown")
          );
          return;
        }
      }
    } catch (err) {
      showToast(`${t("exportFailed")} (${err.message})`);
      return;
    }
    showToast(t("exportFailed"));
    return;
  }

  const caps = typeof app.getHostCapabilities === "function" ? app.getHostCapabilities() : null;
  const canHostDownload = Boolean(caps?.downloadFile && typeof app.downloadFile === "function");

  if (canHostDownload) {
    let res;
    try {
      res = await callTool("app_export_trajectory", { ...baseArgs, save_to_disk: false });
    } catch (err) {
      showToast(`${t("exportFailed")} (${err.message})`);
      return;
    }
    if (!res?.content || !res?.filename) {
      showToast(t("exportFailed"));
      return;
    }
    try {
      const dl = await app.downloadFile({
        contents: [
          {
            type: "resource",
            resource: {
              uri: `file:///${encodeURIComponent(res.filename)}`,
              mimeType: res.mime_type || "text/markdown",
              text: res.content,
            },
          },
        ],
      });
      if (!dl?.isError) {
        showToast(
          res.redacted_count
            ? t("exportedRedacted", { name: res.filename, n: res.redacted_count })
            : t("exported", { name: res.filename })
        );
        return;
      }
      showToast(t("exportCancelled"));
      return;
    } catch {
      showToast(t("exportCancelled"));
      return;
    }
  }

  try {
    const res = await callTool("app_export_trajectory", { ...baseArgs, save_to_disk: true });
    if (res?.saved) {
      const dest = res.path || res.filename;
      showToast(
        res.redacted_count
          ? t("exportedRedacted", { name: dest, n: res.redacted_count })
          : t("exported", { name: dest })
      );
      return;
    }
  } catch {
  }

  try {
    const res = await callTool("app_export_trajectory", { ...baseArgs, save_to_disk: false });
    if (res?.content) {
      const copied = await copyTextReliable(res.content);
      if (copied) {
        showToast(
          res.redacted_count
            ? t("exportedClipboardRedacted", { n: res.redacted_count })
            : t("exportedClipboard")
        );
      } else {
        showToast(t("exportFailed"));
      }
      return;
    }
  } catch (err) {
    showToast(`${t("exportFailed")} (${err.message})`);
    return;
  }
  showToast(t("exportFailed"));
}

el("btn-timeline-mode").addEventListener("click", () => {
  const order = ["duration", "realtime", "equal"];
  state.timelineMode = order[(order.indexOf(state.timelineMode) + 1) % order.length];
  if (state.timelineMode !== "realtime") {
    state.timelineZoom = 1;
    state.timelinePan = 0;
  }
  renderToolbar();
  renderTimeline();
  renderLedger();
});

el("btn-zoom-in").addEventListener("click", () => {
  setTimelineZoom(state.timelineZoom * 1.8, 0.5);
});

el("btn-zoom-out").addEventListener("click", () => {
  setTimelineZoom(state.timelineZoom / 1.8, 0.5);
});

el("btn-zoom-reset").addEventListener("click", () => {
  resetTimelineZoom();
});

el("btn-turns").addEventListener("click", () => {
  const turns = state.trajectory?.turns || [];
  state.turnsExpanded = !state.turnsExpanded;
  state.collapsedTurns.clear();
  if (!state.turnsExpanded) {
    for (const tr of turns) state.collapsedTurns.add(tr.turn);
  }
  renderToolbar();
  renderLedger();
});

el("btn-calls").addEventListener("click", () => {
  const turns = state.trajectory?.turns || [];
  state.callsExpanded = !state.callsExpanded;
  state.collapsedCallTurns.clear();
  if (!state.callsExpanded) {
    for (const tr of turns) state.collapsedCallTurns.add(tr.turn);
  }
  renderToolbar();
  renderLedger();
});

el("btn-subcalls").addEventListener("click", () => {
  state.subcallsExpanded = !state.subcallsExpanded;
  state.expandedSubagents.clear();
  if (state.subcallsExpanded) {
    for (const r of state.trajectory?.rows || []) {
      if (r.kind === "subtool") {
        for (const sub of getRowSubagents(r)) {
          if (sub.conversation_id) {
            state.expandedSubagents.add(sub.conversation_id);
            ensureSubagentRows(sub.conversation_id);
          }
        }
      }
    }
  }
  renderToolbar();
  renderLedger();
});

el("btn-tokens").addEventListener("click", () => {
  state.showTokens = !state.showTokens;
  renderToolbar();
  renderTokensBar();
});

el("btn-turn-metrics").addEventListener("click", () => {
  state.showTurnMetrics = !state.showTurnMetrics;
  renderTokensBar();
});

el("btn-bottlenecks").addEventListener("click", () => {
  state.showBottlenecks = !state.showBottlenecks;
  renderToolbar();
  renderBottlenecks();
});

el("btn-errors").addEventListener("click", () => {
  state.errorsOnly = !state.errorsOnly;
  renderToolbar();
  renderTimeline();
  renderLedger();
});

el("btn-prev-err").addEventListener("click", () => jumpError(-1));
el("btn-next-err").addEventListener("click", () => jumpError(1));

el("btn-clear-tool").addEventListener("click", () => {
  state.toolFilter = null;
  renderToolbar();
  renderBottlenecks();
  renderTimeline();
  renderLedger();
});

el("btn-clear-range").addEventListener("click", () => {
  state.rangeStart = null;
  state.rangeEnd = null;
  pushNavHistory();
  renderToolbar();
  renderTimeline();
  renderLedger();
});

el("btn-follow").addEventListener("click", async () => {
  if (!state.autoFollow || !isNearBottom()) {
    state.autoFollow = true;
    renderToolbar();
    await refreshTrajectory(null, true);
    scrollToBottom(true);
  } else {
    state.autoFollow = false;
    renderToolbar();
  }
});

el("source-switch").addEventListener("click", async (ev) => {
  const btn = ev.target.closest("[data-source]");
  if (!btn) return;
  const next = btn.dataset.source;
  if (next === state.sourceFilter) return;
  state.sourceFilter = next;
  state.lastSessionSig = "";
  await refreshSessions(false);
  const first = state.listing?.sessions?.[0]?.conversation_id;
  if (first && first !== state.selectedSessionId) {
    resetSessionState();
    refreshTrajectory(first, true);
  }
});

el("btn-export").addEventListener("click", (ev) => {
  ev.stopPropagation();
  toggleExportMenu();
});

el("export-menu").addEventListener("toggle", (ev) => {
  if (ev.newState === "closed") {
    state.exportMenuOpen = false;
    el("export-menu").hidden = true;
    el("btn-export").setAttribute("aria-expanded", "false");
  }
});

el("export-menu").addEventListener("click", (ev) => {
  const btn = ev.target.closest("[data-export-action]");
  if (!btn) return;
  runExport(btn.dataset.exportMode || "full", btn.dataset.exportAction || "download");
});

el("export-menu").addEventListener("keydown", (ev) => {
  const items = [...el("export-menu").querySelectorAll("[role='menuitem']")];
  if (!items.length) return;
  const curIdx = items.indexOf(document.activeElement);
  if (ev.key === "ArrowDown") {
    ev.preventDefault();
    items[(curIdx + 1) % items.length].focus();
  } else if (ev.key === "ArrowUp") {
    ev.preventDefault();
    items[(curIdx <= 0 ? items.length - 1 : curIdx - 1)].focus();
  } else if (ev.key === "Escape") {
    ev.preventDefault();
    ev.stopPropagation();
    closeExportMenu(true);
  }
});

el("session-select").addEventListener("focus", () => {
  if (Date.now() - state.lastSessionsFetchTs > 10_000) {
    refreshSessions(false);
  }
});

el("session-select").addEventListener("change", (ev) => {
  const cid = ev.target.value;
  if (!cid || cid === state.selectedSessionId) return;
  resetSessionState();
  state.selectedSessionId = cid;
  refreshTrajectory(cid, true);
});

el("btn-refresh").addEventListener("click", async () => {
  state.idleTicks = 0;
  await Promise.all([refreshSessions(true), refreshTrajectory(null, true)]);
});

el("btn-retry").addEventListener("click", async () => {
  state.idleTicks = 0;
  setErrorBanner("");
  if (!state.connected) {
    await initConnection();
    return;
  }
  await Promise.all([refreshSessions(false), refreshTrajectory(null, true)]);
});

el("btn-nav-back").addEventListener("click", () => navigateHistory(-1));
el("btn-nav-fwd").addEventListener("click", () => navigateHistory(1));

el("btn-toast-undo").addEventListener("click", () => {
  const fn = state.toastUndoFn;
  state.toastUndoFn = null;
  el("toast").hidden = true;
  el("btn-toast-undo").hidden = true;
  if (typeof fn === "function") fn();
});

const splitResizer = el("split-resizer");
splitResizer.addEventListener("pointerdown", (ev) => {
  if (ev.button !== 0) return;
  ev.preventDefault();
  splitResizer.classList.add("dragging");
  try {
    splitResizer.setPointerCapture(ev.pointerId);
  } catch {
  }
  const onMove = (mv) => {
    const maxW = Math.min(720, Math.max(320, window.innerWidth - 300));
    const w = Math.max(300, Math.min(maxW, Math.round(window.innerWidth - mv.clientX)));
    state.inspectorWidth = w;
    el("inspector-pane").style.setProperty("--inspector-width", `${w}px`);
  };
  const onUp = (up) => {
    splitResizer.classList.remove("dragging");
    try {
      if (splitResizer.hasPointerCapture(up.pointerId)) splitResizer.releasePointerCapture(up.pointerId);
    } catch {
    }
    splitResizer.removeEventListener("pointermove", onMove);
    splitResizer.removeEventListener("pointerup", onUp);
    splitResizer.removeEventListener("pointercancel", onUp);
  };
  splitResizer.addEventListener("pointermove", onMove);
  splitResizer.addEventListener("pointerup", onUp);
  splitResizer.addEventListener("pointercancel", onUp);
});

splitResizer.addEventListener("dblclick", () => {
  state.inspectorWidth = null;
  el("inspector-pane").style.removeProperty("--inspector-width");
});

splitResizer.addEventListener("keydown", (ev) => {
  if (ev.key === "ArrowLeft" || ev.key === "ArrowRight") {
    ev.preventDefault();
    const pane = el("inspector-pane");
    const curW = state.inspectorWidth || pane.getBoundingClientRect().width || 420;
    const maxW = Math.min(720, Math.max(320, window.innerWidth - 300));
    const delta = ev.key === "ArrowLeft" ? 24 : -24;
    const nextW = Math.max(300, Math.min(maxW, Math.round(curW + delta)));
    state.inspectorWidth = nextW;
    pane.style.setProperty("--inspector-width", `${nextW}px`);
  } else if (ev.key === "Home" || ev.key === "Enter") {
    ev.preventDefault();
    state.inspectorWidth = null;
    el("inspector-pane").style.removeProperty("--inspector-width");
  }
});

const searchInput = el("search-input");
searchInput.addEventListener("focus", () => {
  state.suggestOpen = true;
  state.suggestIdx = -1;
  renderQuerySuggest();
});

searchInput.addEventListener("input", (ev) => {
  state.search = ev.target.value;
  state.suggestOpen = true;
  state.suggestIdx = -1;
  renderQuerySuggest();
  clearTimeout(state.localFilterTimer);
  const rowCount = (state.trajectory?.rows || []).length;
  if (rowCount > 300) {
    state.localFilterTimer = setTimeout(() => {
      state.localFilterTimer = null;
      renderTimeline();
      renderLedger();
    }, 70);
  } else {
    renderTimeline();
    renderLedger();
  }
  scheduleServerSearch();
});

searchInput.addEventListener("keydown", (ev) => {
  if (ev.isComposing) return;
  if (ev.key === "ArrowDown") {
    if (!state.suggestOpen) {
      state.suggestOpen = true;
      renderQuerySuggest();
    }
    if (state.suggestItems.length) {
      ev.preventDefault();
      state.suggestIdx = state.suggestIdx < 0 ? 0 : (state.suggestIdx + 1) % state.suggestItems.length;
      renderQuerySuggest();
    }
    return;
  }
  if (ev.key === "ArrowUp") {
    if (state.suggestOpen && state.suggestItems.length) {
      ev.preventDefault();
      state.suggestIdx = state.suggestIdx <= 0 ? state.suggestItems.length - 1 : state.suggestIdx - 1;
      renderQuerySuggest();
    }
    return;
  }
  if (ev.key === "Tab" && state.suggestOpen && state.suggestItems.length) {
    ev.preventDefault();
    const pickIdx = state.suggestIdx >= 0 ? state.suggestIdx : 0;
    applySuggestion(state.suggestItems[pickIdx], false);
    return;
  }
  if (ev.key === "Enter") {
    ev.preventDefault();
    const chosen = state.suggestOpen && state.suggestIdx >= 0 ? state.suggestItems[state.suggestIdx] : null;
    if (chosen) {
      applySuggestion(chosen, true);
    } else if (state.search.trim()) {
      commitSearchInputToChips();
    }
    return;
  }
  if (ev.key === "Escape") {
    if (state.suggestOpen) {
      ev.preventDefault();
      ev.stopPropagation();
      closeQuerySuggest();
    }
  }
});

el("query-suggest").addEventListener("mousedown", (ev) => {
  ev.preventDefault();
  const btn = ev.target.closest("[data-qs-idx]");
  if (!btn) return;
  const idx = Number(btn.dataset.qsIdx);
  applySuggestion(state.suggestItems[idx], true);
});

el("query-chips").addEventListener("click", (ev) => {
  const rm = ev.target.closest("[data-rm-qchip]");
  if (rm) {
    removeQueryToken(Number(rm.dataset.rmQchip));
    return;
  }
  if (ev.target.closest("[data-clear-qchips]")) {
    clearAllQueryFilters();
  }
});

el("kind-filter-bar").addEventListener("click", (ev) => {
  const btn = ev.target.closest("[data-kind-filter]");
  if (!btn) return;
  const val = btn.dataset.kindFilter || null;
  state.kindFilter = state.kindFilter === val ? null : val;
  renderKindFilters();
  renderTimeline();
  renderLedger();
});

el("btn-close-inspector").addEventListener("click", () => {
  state.selectedRowId = null;
  pushNavHistory();
  renderSelectionUpdate();
});

el("btn-open-file").addEventListener("click", (ev) => {
  openWorkspaceFile(ev.currentTarget.dataset.openUri);
});

el("btn-mask-secrets").addEventListener("click", () => {
  const prevRow = findRowById(state.selectedRowId);
  state.maskSecrets = !state.maskSecrets;
  if (state.maskSecrets) {
    el("chk-export-redact").checked = true;
  }
  state.stepDetails.clear();
  state.subagentRows.clear();
  state.serverSearchMatches.clear();
  state.lastEtag = null;
  state.lastInspectorKey = "";
  state.lastSessionSig = "";
  if (state.maskSecrets) {
    state.trajectory = null;
    state.listing = null;
    renderAll();
  } else {
    renderToolbar();
    if (!isWideLayout()) renderLedger();
  }
  refreshSessions(false);
  refreshTrajectory(state.selectedSessionId, true);
  for (const subCid of state.expandedSubagents) {
    ensureSubagentRows(subCid, true);
  }
  if (prevRow) {
    ensureStepDetail(prevRow.conversation_id, prevRow.step_index, true);
  }
});

el("btn-copy-detail").addEventListener("click", async () => {
  const row = findRowById(state.selectedRowId);
  if (!row) return;
  const det = state.stepDetails.get(`${row.conversation_id}:${row.step_index}`);
  const txt = getInspectorCopyText(row, det);
  const ok = await copyTextReliable(txt);
  if (ok) {
    const btn = el("btn-copy-detail");
    btn.textContent = t("copied");
    clearTimeout(btn._copyTid);
    btn._copyTid = setTimeout(() => {
      btn.textContent = t("copy");
    }, 1200);
  }
});

el("bottlenecks-grid").addEventListener("click", (ev) => {
  const item = ev.target.closest("[data-filter-tool]");
  if (!item) return;
  const name = item.dataset.filterTool;
  state.toolFilter = state.toolFilter === name ? null : name;
  renderToolbar();
  renderBottlenecks();
  renderTimeline();
  renderLedger();
});

const tablePane = el("table-pane");
tablePane.addEventListener("wheel", clearProgrammaticScroll, { passive: true });
tablePane.addEventListener("pointerdown", clearProgrammaticScroll);
tablePane.addEventListener("scrollend", clearProgrammaticScroll);
tablePane.addEventListener("scroll", () => {
  if (isNearBottom()) {
    if (state.programmaticScroll) clearProgrammaticScroll();
  } else if (!state.programmaticScroll && state.autoFollow) {
    state.autoFollow = false;
    renderToolbar();
  }
  if (!state.scrollRaf) {
    state.scrollRaf = requestAnimationFrame(() => {
      state.scrollRaf = 0;
      updateVirtualLedgerOnScroll();
      updateViewportIndicator();
    });
  }
});

const track = el("timeline-track");
const hoverLine = el("timeline-hover-line");
const tooltip = el("timeline-tooltip");

function trackRatio(ev) {
  const rect = track.getBoundingClientRect();
  return Math.max(0, Math.min(1, (ev.clientX - rect.left) / Math.max(rect.width, 1)));
}

track.addEventListener(
  "wheel",
  (ev) => {
    if (!isRealtimeActive()) return;
    ev.preventDefault();
    const ratio = trackRatio(ev);
    if (ev.shiftKey || Math.abs(ev.deltaX) > Math.abs(ev.deltaY)) {
      const deltaPx = Math.abs(ev.deltaX) > Math.abs(ev.deltaY) ? ev.deltaX : ev.deltaY;
      const w = Math.max(track.getBoundingClientRect().width, 1);
      panTimelineBy(deltaPx / w);
      return;
    }
    const factor = ev.deltaY < 0 ? 1.35 : 1 / 1.35;
    setTimelineZoom(state.timelineZoom * factor, ratio);
  },
  { passive: false }
);

function cancelTimelineInteraction() {
  const pd = state.pointerDown;
  const wasDragging = state.dragging;
  const wasPanning = state.panning;
  const hadDragRaf = Boolean(state.dragRaf);
  state.pointerDown = null;
  state.dragging = false;
  state.panning = false;
  track.classList.remove("is-panning");
  if (state.dragRaf) {
    cancelAnimationFrame(state.dragRaf);
    state.dragRaf = 0;
  }
  if (pd) {
    try {
      if (track.hasPointerCapture(pd.id)) track.releasePointerCapture(pd.id);
    } catch {
    }
    if (wasDragging && pd.mode === "range") {
      state.rangeStart = pd.prevRangeStart;
      state.rangeEnd = pd.prevRangeEnd;
      updateTimelineSelectionOverlay();
      renderToolbar();
    } else if (wasPanning && hadDragRaf) {
      renderTimeline();
    }
  }
  if (!state.pollTimer && !document.hidden) scheduleNextPoll();
}

track.addEventListener("pointermove", (ev) => {
  const ratio = trackRatio(ev);
  hoverLine.style.left = `${(ratio * 100).toFixed(3)}%`;
  hoverLine.hidden = false;

  if (state.pointerDown) {
    const heldButtons = state.pointerDown.mode === "pan" ? (ev.buttons & 5) : (ev.buttons & 1);
    if (!heldButtons) {
      cancelTimelineInteraction();
    } else if (state.pointerDown.mode === "pan") {
      const movedPx = Math.abs(ev.clientX - state.pointerDown.clientX);
      if (!state.panning && movedPx >= 3) {
        state.panning = true;
        track.classList.add("is-panning");
        try {
          track.setPointerCapture(state.pointerDown.id);
        } catch {
        }
      }
      if (state.panning) {
        const deltaTrack = ratio - state.pointerDown.startRatio;
        state.timelinePan = state.pointerDown.startPan - deltaTrack / Math.max(1, state.timelineZoom);
        clampTimelinePan();
        if (!state.dragRaf) {
          state.dragRaf = requestAnimationFrame(() => {
            state.dragRaf = 0;
            renderTimeline();
          });
        }
      }
    } else {
      const movedPx = Math.abs(ev.clientX - state.pointerDown.clientX);
      const movedRatio = Math.abs(ratio - state.pointerDown.startRatio);
      if (!state.dragging && (movedPx >= 4 || movedRatio >= 0.008)) {
        state.dragging = true;
        try {
          track.setPointerCapture(state.pointerDown.id);
        } catch {
        }
      }
      if (state.dragging) {
        state.rangeStart = state.pointerDown.anchorGlobal;
        state.rangeEnd = ratioToGlobal(ratio);
        if (!state.dragRaf) {
          state.dragRaf = requestAnimationFrame(() => {
            state.dragRaf = 0;
            updateTimelineSelectionOverlay();
          });
        }
      }
    }
  }

  const targetSpan = state.dragging || state.panning ? null : ev.target.closest(".tl-span");
  if (targetSpan) {
    tooltip.textContent = targetSpan.dataset.label || "";
    tooltip.hidden = false;
    const tipW = Math.min(tooltip.offsetWidth || 220, Math.max(60, window.innerWidth - 12));
    const maxTipLeft = Math.max(6, window.innerWidth - tipW - 6);
    tooltip.style.left = `${Math.max(6, Math.min(maxTipLeft, ev.clientX + 10))}px`;
    tooltip.style.top = `${Math.max(6, Math.min(window.innerHeight - 30, ev.clientY + 14))}px`;
  } else {
    tooltip.hidden = true;
  }
});

track.addEventListener("pointerleave", () => {
  hoverLine.hidden = true;
  tooltip.hidden = true;
});

track.addEventListener("pointerdown", (ev) => {
  const wantsPan = isRealtimeZoomed() && (ev.shiftKey || ev.button === 1);
  if (ev.button === 1) ev.preventDefault();
  if (!wantsPan && ev.button !== 0) return;
  if (wantsPan) ev.preventDefault();
  const hit = wantsPan ? null : ev.target.closest(".tl-span");
  const startRatio = trackRatio(ev);
  state.pointerDown = {
    id: ev.pointerId,
    mode: wantsPan ? "pan" : "range",
    startRatio,
    anchorGlobal: ratioToGlobal(startRatio),
    startPan: state.timelinePan,
    prevRangeStart: state.rangeStart,
    prevRangeEnd: state.rangeEnd,
    clientX: ev.clientX,
    clientY: ev.clientY,
    hitRowId: hit?.dataset.rowId || null,
  };
  state.dragging = false;
  state.panning = false;
});

track.addEventListener("pointerup", (ev) => {
  if (!state.pointerDown) return;
  const pd = state.pointerDown;
  const wasDragging = state.dragging;
  const wasPanning = state.panning;
  state.pointerDown = null;
  state.dragging = false;
  state.panning = false;
  track.classList.remove("is-panning");
  if (state.dragRaf) {
    cancelAnimationFrame(state.dragRaf);
    state.dragRaf = 0;
  }
  if (wasPanning || pd.mode === "pan") {
    try {
      if (track.hasPointerCapture(pd.id)) track.releasePointerCapture(pd.id);
    } catch {
    }
    if (wasPanning) renderTimeline();
    if (!state.pollTimer && !document.hidden) scheduleNextPoll();
    return;
  }
  if (wasDragging) {
    try {
      if (track.hasPointerCapture(pd.id)) track.releasePointerCapture(pd.id);
    } catch {
    }
    const end = ratioToGlobal(trackRatio(ev));
    const minSpan = 0.008 / Math.max(1, isRealtimeActive() ? state.timelineZoom : 1);
    if (Math.abs(end - pd.anchorGlobal) < minSpan) {
      state.rangeStart = null;
      state.rangeEnd = null;
    } else {
      state.rangeStart = pd.anchorGlobal;
      state.rangeEnd = end;
    }
    pushNavHistory();
    const vis = getVisibleRows();
    renderToolbar(vis);
    renderTimeline();
    renderLedger(vis, false);
    if (!state.pollTimer && !document.hidden) scheduleNextPoll();
    return;
  }
  const hitRowId =
    pd.hitRowId ||
    document.elementFromPoint(ev.clientX, ev.clientY)?.closest?.(".tl-span")?.dataset.rowId ||
    null;
  if (hitRowId) {
    const row = findRowById(hitRowId);
    if (row) {
      if (expandTurn(row.turn)) renderToolbar();
      selectRow(row.id, row.conversation_id, row.step_index, true, false);
    }
  }
});

track.addEventListener("pointercancel", () => {
  cancelTimelineInteraction();
});

track.addEventListener("dblclick", () => {
  if (getRangeBounds()) {
    state.rangeStart = null;
    state.rangeEnd = null;
    pushNavHistory();
    renderToolbar();
    renderTimeline();
    renderLedger();
  } else if (isRealtimeZoomed()) {
    resetTimelineZoom();
  }
});

track.addEventListener("keydown", (ev) => {
  if (ev.altKey) return;
  if (ev.key === "+" || ev.key === "=") {
    if (isRealtimeActive()) {
      ev.preventDefault();
      setTimelineZoom(state.timelineZoom * 1.8, 0.5);
    }
    return;
  }
  if (ev.key === "-" || ev.key === "_") {
    if (isRealtimeZoomed()) {
      ev.preventDefault();
      setTimelineZoom(state.timelineZoom / 1.8, 0.5);
    }
    return;
  }
  if (ev.key === "0") {
    if (isRealtimeZoomed()) {
      ev.preventDefault();
      resetTimelineZoom();
    }
    return;
  }
  if (ev.key === "ArrowLeft" || ev.key === "ArrowRight") {
    if (!state.spanLayout.length) return;
    ev.preventDefault();
    const curIdx = state.spanLayout.findIndex((s) => s.row_id === state.selectedRowId);
    const nextIdx =
      curIdx === -1
        ? (ev.key === "ArrowRight" ? 0 : state.spanLayout.length - 1)
        : Math.max(0, Math.min(state.spanLayout.length - 1, curIdx + (ev.key === "ArrowRight" ? 1 : -1)));
    const sp = state.spanLayout[nextIdx];
    const row = sp ? findRowById(sp.row_id) : null;
    if (row) {
      if (expandTurn(row.turn)) renderToolbar();
      selectRow(row.id, row.conversation_id, row.step_index, true, false);
    }
  } else if ((ev.key === "Escape" || ev.key === "Backspace") && getRangeBounds()) {
    ev.preventDefault();
    ev.stopPropagation();
    state.rangeStart = null;
    state.rangeEnd = null;
    pushNavHistory();
    renderToolbar();
    renderTimeline();
    renderLedger();
  }
});

document.addEventListener("input", (ev) => {
  const rawInp = ev.target?.closest?.("[data-raw-json-filter]");
  if (!rawInp) return;
  state.rawJsonFilter = rawInp.value;
  const row = findRowById(state.selectedRowId);
  if (!row) return;
  const det = state.stepDetails.get(`${row.conversation_id}:${row.step_index}`);
  const payload = det?.raw_entry || det || row;
  const formatted = formatJsonHighlighted(payload, state.rawJsonFilter);
  const sec = rawInp.closest(".detail-section");
  if (!sec) return;
  const pre = sec.querySelector("[data-raw-json-pre]");
  const cnt = sec.querySelector("[data-raw-json-count]");
  if (pre) pre.innerHTML = formatted.html;
  if (cnt) {
    cnt.textContent = state.rawJsonFilter.trim()
      ? `${formatted.matchCount}/${formatted.totalLines}`
      : `${formatted.totalLines} L`;
  }
});

document.addEventListener("click", (ev) => {
  if (state.exportMenuOpen && !ev.target.closest(".export-wrap")) {
    closeExportMenu();
  }
  if (state.suggestOpen && !ev.target.closest("#query-wrap")) {
    closeQuerySuggest();
  }

  const addFilterBtn = ev.target.closest("[data-add-filter]");
  if (addFilterBtn) {
    ev.stopPropagation();
    addQueryToken(addFilterBtn.dataset.addFilter);
    return;
  }

  const inspModeBtn = ev.target.closest("[data-insp-mode]");
  if (inspModeBtn) {
    ev.stopPropagation();
    state.inspectorMode = inspModeBtn.dataset.inspMode === "raw" ? "raw" : "overview";
    state.lastInspectorKey = "";
    renderInspector();
    if (!isWideLayout()) renderLedger();
    return;
  }

  const extLink = ev.target.closest("[data-ext-url]");
  if (extLink) {
    ev.stopPropagation();
    openExternalUrl(extLink.dataset.extUrl);
    return;
  }

  const copyInline = ev.target.closest("[data-copy-inline]");
  if (copyInline) {
    ev.stopPropagation();
    const row = findRowById(copyInline.dataset.copyInline);
    if (row) {
      const det = state.stepDetails.get(`${row.conversation_id}:${row.step_index}`);
      const txt = getInspectorCopyText(row, det);
      copyTextReliable(txt).then((ok) => {
        if (ok) {
          copyInline.textContent = t("copied");
          clearTimeout(copyInline._copyTid);
          copyInline._copyTid = setTimeout(() => {
            copyInline.textContent = t("copy");
          }, 1200);
        }
      });
    }
    return;
  }

  const fileBtn = ev.target.closest("[data-open-uri]");
  if (fileBtn && fileBtn.id !== "btn-open-file") {
    ev.stopPropagation();
    openWorkspaceFile(fileBtn.dataset.openUri);
    return;
  }

  const tabBtn = ev.target.closest("[data-asst-tab]");
  if (tabBtn) {
    ev.stopPropagation();
    state.assistantTab = tabBtn.dataset.asstTab;
    state.lastInspectorKey = "";
    renderInspector();
    if (!isWideLayout()) renderLedger();
    return;
  }

  const mdBtn = ev.target.closest("[data-md-mode]");
  if (mdBtn) {
    ev.stopPropagation();
    state.markdownView = mdBtn.dataset.mdMode === "md";
    state.lastInspectorKey = "";
    renderInspector();
    if (!isWideLayout()) renderLedger();
    return;
  }
});

el("ledger-body").addEventListener("click", (ev) => {
  if (ev.target.closest("[data-open-uri]") || ev.target.closest("[data-asst-tab]") || ev.target.closest("[data-insp-mode]") || ev.target.closest("[data-add-filter]") || ev.target.closest("[data-raw-json-filter]") || ev.target.closest("[data-md-mode]") || ev.target.closest("[data-ext-url]") || ev.target.closest("[data-copy-inline]")) return;

  const turnToggle = ev.target.closest("[data-toggle-turn]");
  if (turnToggle) {
    ev.stopPropagation();
    const tn = Number(turnToggle.dataset.toggleTurn);
    if (state.collapsedTurns.has(tn)) state.collapsedTurns.delete(tn);
    else state.collapsedTurns.add(tn);
    state.turnsExpanded = state.collapsedTurns.size === 0;
    renderToolbar();
    renderLedger();
    return;
  }

  const callToggle = ev.target.closest("[data-toggle-turn-calls]");
  if (callToggle) {
    ev.stopPropagation();
    const tn = Number(callToggle.dataset.toggleTurnCalls);
    state.collapsedCallTurns.delete(tn);
    state.callsExpanded = state.collapsedCallTurns.size === 0;
    renderToolbar();
    renderLedger();
    return;
  }

  const subToggle = ev.target.closest("[data-toggle-sub]");
  if (subToggle) {
    ev.stopPropagation();
    const cids = (subToggle.dataset.toggleSub || "").split(",").filter(Boolean);
    if (cids.length) {
      const anyOpen = cids.some((c) => state.expandedSubagents.has(c));
      for (const subCid of cids) {
        if (anyOpen) {
          state.expandedSubagents.delete(subCid);
        } else {
          state.expandedSubagents.add(subCid);
          ensureSubagentRows(subCid);
        }
      }
      renderLedger();
    }
    return;
  }

  const tr = ev.target.closest("tr.ledger-row");
  if (tr) {
    selectRow(tr.dataset.rowId, tr.dataset.cid, Number(tr.dataset.step), false, true);
  }
});

document.addEventListener("keydown", (ev) => {
  const extTarget = ev.target?.closest?.("[data-ext-url]");
  if (extTarget && (ev.key === "Enter" || ev.key === " ")) {
    ev.preventDefault();
    openExternalUrl(extTarget.dataset.extUrl);
    return;
  }

  const tag = (ev.target?.tagName || "").toLowerCase();
  const inInput = tag === "input" || tag === "textarea" || tag === "select";

  if (ev.key === "/" && !inInput) {
    ev.preventDefault();
    el("search-input").focus();
    el("search-input").select();
    return;
  }

  if (ev.key === "Escape") {
    if (state.exportMenuOpen) {
      closeExportMenu(true);
      return;
    }
    if (inInput) {
      ev.target.blur();
      return;
    }
    if (state.selectedRowId) {
      state.selectedRowId = null;
      pushNavHistory();
      renderSelectionUpdate();
    } else if (hasAnyActiveFilter()) {
      clearAllQueryFilters();
    }
    return;
  }

  if (inInput) return;

  if (ev.altKey && ev.key === "ArrowLeft") {
    ev.preventDefault();
    navigateHistory(-1);
    return;
  }
  if (ev.altKey && ev.key === "ArrowRight") {
    ev.preventDefault();
    navigateHistory(1);
    return;
  }

  if (ev.key === "ArrowDown" || ev.key === "j") {
    if (!state.renderedRowIds.length) return;
    ev.preventDefault();
    const curIdx = state.renderedRowIds.indexOf(state.selectedRowId);
    const nextIdx = curIdx === -1 ? 0 : Math.min(state.renderedRowIds.length - 1, curIdx + 1);
    const row = findRowById(state.renderedRowIds[nextIdx]);
    if (row) selectRow(row.id, row.conversation_id, row.step_index, true, false);
  } else if (ev.key === "ArrowUp" || ev.key === "k") {
    if (!state.renderedRowIds.length) return;
    ev.preventDefault();
    const curIdx = state.renderedRowIds.indexOf(state.selectedRowId);
    const prevIdx = curIdx <= 0 ? 0 : curIdx - 1;
    const row = findRowById(state.renderedRowIds[prevIdx]);
    if (row) selectRow(row.id, row.conversation_id, row.step_index, true, false);
  }
});

window.addEventListener("resize", () => {
  state.lastInspectorKey = "";
  renderInspector();
  renderLedger();
  updateViewportIndicator();
});

function resumePolling() {
  if (document.hidden) return;
  updateCacheFreshnessUi();
  state.idleTicks = 0;
  refreshTrajectory();
}

window.addEventListener("focus", resumePolling);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) resumePolling();
});

app.ontoolinput = (inp) => {
  const raw = inp?.arguments?.conversation_id;
  const cid = typeof raw === "string" ? raw.trim() : "";
  if (UUID_RE.test(cid) && cid !== state.selectedSessionId) {
    resetSessionState();
    state.selectedSessionId = cid;
  }
};

app.ontoolresult = (res) => {
  const data = extractStructured(res);
  if (!data) return;
  if (data.requested_conversation_id) {
    if (data.requested_conversation_id !== state.trajectory?.conversation_id) {
      refreshTrajectory(data.requested_conversation_id, true);
    } else {
      refreshTrajectory(null, false);
    }
    return;
  }
  if (data.trajectory) {
    ingestTrajectory(data);
  }
};

app.onhostcontextchanged = (ctx) => applyTheme(ctx);

async function initConnection() {
  try {
    if (!state.connected) {
      await app.connect();
      state.connected = true;
    }
    applyTheme(app.getHostContext());
    await Promise.all([refreshSessions(false), refreshTrajectory(null, true)]);
    if (!state.sessionsTimer) {
      state.sessionsTimer = setInterval(() => {
        if (!document.hidden) refreshSessions(false);
      }, 30_000);
    }
    if (!state.freshnessTimer) {
      state.freshnessTimer = setInterval(() => {
        if (!document.hidden) updateCacheFreshnessUi();
      }, 15_000);
    }
  } catch (err) {
    setErrorBanner(`${t("errConnect")} (${err.message || err})`);
  }
}

applyLocale(null);
initConnection();
