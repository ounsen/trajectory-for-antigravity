const state = {
  lang: "en",
  connected: false,
  sessionEpoch: 0,
  listing: null,
  sourceFilter: "all",
  trajectory: null,
  selectedSessionId: null,
  lastEtag: null,
  lastSessionSig: "",
  lastSessionsFetchTs: 0,
  lastInspectorKey: "",
  timelineMode: "duration",
  timelineZoom: 1,
  timelinePan: 0,
  turnsExpanded: true,
  callsExpanded: true,
  subcallsExpanded: false,
  showTokens: true,
  showTurnMetrics: false,
  showBottlenecks: false,
  errorsOnly: false,
  kindFilter: null,
  toolFilter: null,
  autoFollow: true,
  lastRowCount: 0,
  collapsedTurns: new Set(),
  collapsedCallTurns: new Set(),
  expandedSubagents: new Set(),
  subagentRows: new Map(),
  subagentSteps: new Map(),
  loadingSubagents: new Set(),
  search: "",
  queryTokens: [],
  suggestOpen: false,
  suggestIdx: -1,
  suggestItems: [],
  searchTimer: null,
  localFilterTimer: null,
  searchReqSeq: 0,
  serverSearchMatches: new Map(),
  rangeStart: null,
  rangeEnd: null,
  selectedRowId: null,
  assistantTab: "content",
  inspectorMode: "overview",
  rawJsonFilter: "",
  inspectorWidth: null,
  navHistory: [],
  navPos: -1,
  navRestoring: false,
  toastUndoFn: null,
  markdownView: false,
  maskSecrets: false,
  stepDetails: new Map(),
  loadingSteps: new Set(),
  inFlight: false,
  pendingSessionId: null,
  pendingForce: false,
  sessionsInFlight: false,
  sessionsPromise: null,
  pendingSessionsRefresh: false,
  pollTimer: null,
  sessionsTimer: null,
  freshnessTimer: null,
  scrollRaf: 0,
  dragRaf: 0,
  programmaticScroll: false,
  programmaticScrollTimer: null,
  idleTicks: 0,
  pointerDown: null,
  dragging: false,
  panning: false,
  spanLayout: [],
  realtimeBounds: null,
  renderedRowIds: [],
  virtualWindow: null,
  errorMsg: "",
  exportMenuOpen: false,
};

const el = (id) => document.getElementById(id);

function resetSessionState() {
  state.sessionEpoch += 1;
  clearTimeout(state.searchTimer);
  state.searchTimer = null;
  clearTimeout(state.localFilterTimer);
  state.localFilterTimer = null;
  state.searchReqSeq += 1;
  state.selectedRowId = null;
  state.lastEtag = null;
  state.lastRowCount = 0;
  state.lastInspectorKey = "";
  state.rangeStart = null;
  state.rangeEnd = null;
  state.timelineZoom = 1;
  state.timelinePan = 0;
  state.errorsOnly = false;
  state.kindFilter = null;
  state.toolFilter = null;
  state.queryTokens = [];
  state.search = "";
  state.suggestOpen = false;
  state.suggestIdx = -1;
  state.suggestItems = [];
  state.navHistory = [];
  state.navPos = -1;
  state.inspectorMode = "overview";
  state.rawJsonFilter = "";
  const searchInp = el("search-input");
  if (searchInp) searchInp.value = "";
  state.collapsedTurns.clear();
  state.collapsedCallTurns.clear();
  state.expandedSubagents.clear();
  state.subagentRows.clear();
  state.subagentSteps.clear();
  state.loadingSubagents.clear();
  state.stepDetails.clear();
  state.loadingSteps.clear();
  state.serverSearchMatches.clear();
  state.virtualWindow = null;
  state.programmaticScroll = false;
  clearTimeout(state.programmaticScrollTimer);
  state.programmaticScrollTimer = null;
  const pane = el("table-pane");
  if (pane) pane.scrollTop = 0;
  state.idleTicks = 0;
}
