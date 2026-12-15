const SAFE_KINDS = new Set(["user", "assistant", "tool", "subtool", "context", "error"]);
const UUID_RE = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;

const I18N = {
  fr: {
    modeDuration: "Durée",
    modeRealtime: "Temps réel",
    modeEqual: "Égal",
    turns: "Tours",
    calls: "Appels",
    subcalls: "Sous-appels",
    tokens: "Tokens",
    bottlenecks: "Goulets",
    follow: "Suivre",
    searchPlaceholder: "Filtrer / Rechercher (/)",
    navBackTitle: "Historique : retour (Alt+←)",
    navFwdTitle: "Historique : avancer (Alt+→)",
    ariaToolbar: "Barre d'outils Trajectory",
    ariaNavBack: "Retour dans l'historique",
    ariaNavFwd: "Avancer dans l'historique",
    ariaPrevErr: "Erreur précédente",
    ariaNextErr: "Erreur suivante",
    ariaSession: "Session",
    ariaExport: "Exporter",
    ariaRefresh: "Actualiser",
    ariaSearch: "Filtrer ou rechercher dans la trajectoire",
    ariaTimeline: "Frise chronologique",
    ariaKindFilters: "Filtres par type d'étape",
    ariaResizer: "Redimensionner l'inspecteur",
    ariaClose: "Fermer",
    ariaZoomIn: "Zoomer la frise",
    ariaZoomOut: "Dézoomer la frise",
    ariaZoomReset: "Réinitialiser le zoom",
    zoomHint: "Molette : zoomer · Shift+glisser : déplacer",
    statSteps: "Étapes",
    statTools: "Outils",
    statErrors: "Erreurs",
    statDuration: "Durée",
    clearFilters: "Effacer",
    filtersCleared: "Filtres effacés",
    undo: "Annuler",
    matchSummary: "{n} / {total} · {hidden} filtrés",
    suggestHint: "↑↓ choisir · Tab compléter · Enter valider",
    tabOverview: "Aperçu",
    tabRawJson: "Brut (JSON)",
    rawJsonPlaceholder: "Filtrer dans le JSON brut…",
    chipFilterHint: "Cliquer pour filtrer",
    chipKind: "Type",
    chipTool: "Outil",
    chipStatus: "Statut",
    chipTurn: "Tour",
    chipStep: "Étape",
    chipDur: "Durée",
    chipExit: "Exit",
    chipModel: "Modèle",
    invalidTokenTitle: "Syntaxe de filtre non reconnue (ignoré)",
    laneIn: "Entrée",
    laneModel: "Modèle",
    laneTools: "Outils",
    emptySteps: "Aucune étape",
    emptySession: "Aucune étape trouvée dans cette session.",
    noSession: "Aucune session",
    untitled: "Session sans titre",
    unknown: "inconnu",
    bnTitle: "Goulets d'étranglement par outil",
    bnHint: "Clique sur un outil pour filtrer",
    openFile: "Ouvrir ↗",
    copy: "Copier",
    copied: "Copié",
    exported: "Exporté : {name}",
    exportedRedacted: "Exporté : {name} ({n} secret(s) masqué(s))",
    copiedMarkdown: "Markdown copié dans le presse-papiers",
    copiedMarkdownRedacted: "Markdown copié ({n} secret(s) masqué(s))",
    exportedClipboard: "Téléchargement indisponible — export copié dans le presse-papiers",
    exportedClipboardRedacted: "Téléchargement indisponible — export copié ({n} secret(s) masqué(s))",
    exportFailed: "Échec de l'export",
    exportEmpty: "Aucune étape à exporter avec le filtre actif",
    exportCancelled: "Export annulé",
    maskSecrets: "Secrets",
    maskSecretsTitle: "Masquer les secrets dans toute la vue (journal, recherche, inspecteur)",
    pendingReview: "Action en attente ({tool}) — valide ou réponds dans la conversation.",
    pendingRunning: "Étape en cours ({tool})…",
    runningBadge: "en cours",
    exportMenuTitle: "Exporter la trajectoire",
    expMdSummary: "Markdown · Résumé",
    expMdFull: "Markdown · Complet (diffs, sorties)",
    expMdCopy: "Copier en Markdown",
    expRedact: "Masquer les secrets",
    expSubagents: "Inclure les sous-agents",
    exportTitle: "Exporter en Markdown",
    refreshTitle: "Actualiser",
    followTitle: "Défilement automatique sur les nouvelles étapes",
    timelineModeTitle: "Mode de frise : Durée / Temps réel / Égal",
    turnsTitle: "Développer ou réduire tous les tours",
    callsTitle: "Développer ou réduire les appels d'outils",
    subcallsTitle: "Développer ou réduire les sous-appels",
    tokensTitle: "Afficher les métriques tokens, cache et contexte",
    bottlenecksTitle: "Afficher les outils les plus lents et les erreurs",
    errorsOne: "1 erreur",
    errorsMany: "{n} erreurs",
    turnWord: "Tour",
    stepWord: "Étape",
    steps: "étapes",
    tools: "outils",
    avgWord: "moy",
    failedTag: "Échec",
    toolFilter: "Outil : {name}",
    rangePrefix: "Plage",
    loadingDetail: "Chargement du détail…",
    loadingSub: "Chargement des sous-appels…",
    tabResponse: "Réponse",
    tabThinking: "Raisonnement",
    tabCalls: "Appels ({n})",
    viewRaw: "Brut",
    viewMd: "Markdown",
    lblError: "Erreur",
    lblDiff: "Modifications",
    lblNewFile: "Nouveau fichier",
    lblTruncated: "tronqué",
    lblCommand: "Commande",
    lblOutput: "Sortie",
    lblContent: "Contenu",
    lblArgs: "Arguments",
    collapsedTools: "{n} appel(s) d'outil réduits",
    toolOnly: "(appel d'outil uniquement)",
    emptyResponse: "(réponse vide)",
    contextCompacted: "Compactage du contexte",
    systemMessage: "Message système",
    fileOpened: "Ouvert dans Antigravity",
    fileGlobalNote: "Ouverture de fichier disponible dans le panneau droit d'une conversation.",
    fileInvalidUri: "Chemin de fichier local invalide ou introuvable.",
    callsUnit: "appels",
    badgeUser: "UTILISATEUR",
    badgeAssistant: "ASSISTANT",
    badgeTool: "OUTIL",
    badgeSubtool: "SOUS-OUTIL",
    badgeContext: "CONTEXTE",
    badgeCompacted: "COMPACTÉ",
    badgeError: "ERREUR",
    badgeTurn: "TOUR",
    filterAll: "Tous",
    sourceAll: "Tous",
    tokIn: "Entrée",
    tokCache: "Cache",
    tokOut: "Sortie",
    ctxLabel: "Contexte",
    dayUnit: "j",
    cacheWarm: "chaud",
    cacheUncertain: "incertain",
    cacheCold: "froid",
    cacheCompacted: "compacté",
    cacheTooltip: "Cache cumulé session : {cum}% · Dernier appel : {last} · {status} (cache implicite serveur best-effort, sans TTL fixe)",
    cacheTooltipNoLast: "Cache cumulé session : {cum}% (cache implicite serveur best-effort, sans TTL fixe)",
    cacheStatusWarm: "probablement chaud ({age})",
    cacheStatusUncertain: "état incertain ({age})",
    cacheStatusCold: "probablement expiré ({age})",
    cacheStatusCompacted: "préfixe réinitialisé par compactage",
    ctxLimitDefault: "Plafond par défaut ({max}) · surcharge via AGY_CLI_AUTO_COMPACT_OVERRIDE ou TRAJECTORY_CONTEXT_LIMIT",
    ctxLimitOverride: "Plafond personnalisé via {src} ({max})",
    ctxPeakNote: "Pic : {peak}",
    ctxCompactedNote: "Compacté depuis la dernière réponse — actualisé au prochain tour",
    perTurnOpen: "Par tour ▾",
    perTurnClose: "Par tour ▴",
    retry: "Réessayer",
    errConnect: "Connexion à l'hôte impossible.",
    errLoad: "Échec du chargement de la trajectoire.",
    errSubagent: "Échec du chargement du sous-agent.",
    matchField: "trouvé ({field})",
  },
  en: {
    modeDuration: "Duration",
    modeRealtime: "Real-time",
    modeEqual: "Equal",
    turns: "Turns",
    calls: "Calls",
    subcalls: "Sub-calls",
    tokens: "Tokens",
    bottlenecks: "Bottlenecks",
    follow: "Follow",
    searchPlaceholder: "Filter / Search (/)",
    navBackTitle: "History back (Alt+←)",
    navFwdTitle: "History forward (Alt+→)",
    ariaToolbar: "Trajectory toolbar",
    ariaNavBack: "History back",
    ariaNavFwd: "History forward",
    ariaPrevErr: "Previous error",
    ariaNextErr: "Next error",
    ariaSession: "Session",
    ariaExport: "Export",
    ariaRefresh: "Refresh",
    ariaSearch: "Filter or search trajectory",
    ariaTimeline: "Timeline",
    ariaKindFilters: "Step type filters",
    ariaResizer: "Resize inspector",
    ariaClose: "Close",
    ariaZoomIn: "Zoom in timeline",
    ariaZoomOut: "Zoom out timeline",
    ariaZoomReset: "Reset timeline zoom",
    zoomHint: "Wheel: zoom · Shift+drag: pan",
    statSteps: "Steps",
    statTools: "Tools",
    statErrors: "Errors",
    statDuration: "Duration",
    clearFilters: "Clear",
    filtersCleared: "Filters cleared",
    undo: "Undo",
    matchSummary: "{n} / {total} · {hidden} filtered",
    suggestHint: "↑↓ select · Tab complete · Enter commit",
    tabOverview: "Overview",
    tabRawJson: "Raw (JSON)",
    rawJsonPlaceholder: "Filter raw JSON…",
    chipFilterHint: "Click to filter",
    chipKind: "Kind",
    chipTool: "Tool",
    chipStatus: "Status",
    chipTurn: "Turn",
    chipStep: "Step",
    chipDur: "Duration",
    chipExit: "Exit",
    chipModel: "Model",
    invalidTokenTitle: "Unrecognized filter syntax (ignored)",
    laneIn: "Input",
    laneModel: "Model",
    laneTools: "Tools",
    emptySteps: "No steps",
    emptySession: "No steps found in this session.",
    noSession: "No session",
    untitled: "Untitled session",
    unknown: "unknown",
    bnTitle: "Tool bottlenecks",
    bnHint: "Click a tool to filter",
    openFile: "Open ↗",
    copy: "Copy",
    copied: "Copied",
    exported: "Exported: {name}",
    exportedRedacted: "Exported: {name} ({n} secret(s) redacted)",
    copiedMarkdown: "Markdown copied to clipboard",
    copiedMarkdownRedacted: "Markdown copied ({n} secret(s) redacted)",
    exportedClipboard: "Download unavailable — export copied to clipboard",
    exportedClipboardRedacted: "Download unavailable — export copied ({n} secret(s) redacted)",
    exportFailed: "Export failed",
    exportEmpty: "No steps match the active filter to export",
    exportCancelled: "Export cancelled",
    maskSecrets: "Secrets",
    maskSecretsTitle: "Mask secrets across the entire view (ledger, search, inspector)",
    pendingReview: "Pending action ({tool}) — approve or reply in the chat.",
    pendingRunning: "Running step ({tool})…",
    runningBadge: "running",
    exportMenuTitle: "Export trajectory",
    expMdSummary: "Markdown · Summary",
    expMdFull: "Markdown · Full (diffs, outputs)",
    expMdCopy: "Copy as Markdown",
    expRedact: "Redact secrets",
    expSubagents: "Include subagents",
    exportTitle: "Export as Markdown",
    refreshTitle: "Refresh",
    followTitle: "Auto-scroll to new live steps",
    timelineModeTitle: "Timeline scale: Duration / Real-time / Equal",
    turnsTitle: "Expand or collapse all turns",
    callsTitle: "Expand or collapse tool calls",
    subcallsTitle: "Expand or collapse sub-calls",
    tokensTitle: "Show tokens, cache and context metrics",
    bottlenecksTitle: "Show slowest tools and failures",
    errorsOne: "1 error",
    errorsMany: "{n} errors",
    turnWord: "Turn",
    stepWord: "Step",
    steps: "steps",
    tools: "tools",
    avgWord: "avg",
    failedTag: "Failed",
    toolFilter: "Tool: {name}",
    rangePrefix: "Range",
    loadingDetail: "Loading details…",
    loadingSub: "Loading sub-calls…",
    tabResponse: "Response",
    tabThinking: "Thinking",
    tabCalls: "Tool calls ({n})",
    viewRaw: "Raw",
    viewMd: "Markdown",
    lblError: "Error",
    lblDiff: "Changes",
    lblNewFile: "New file",
    lblTruncated: "truncated",
    lblCommand: "Command",
    lblOutput: "Output",
    lblContent: "Content",
    lblArgs: "Arguments",
    collapsedTools: "{n} tool call(s) collapsed",
    toolOnly: "(tool call only)",
    emptyResponse: "(empty response)",
    contextCompacted: "Context compaction",
    systemMessage: "System message",
    fileOpened: "Opened in Antigravity",
    fileGlobalNote: "Opening workspace files is available in the conversation side pane.",
    fileInvalidUri: "Invalid or missing local file path.",
    callsUnit: "calls",
    badgeUser: "USER",
    badgeAssistant: "ASSISTANT",
    badgeTool: "TOOL",
    badgeSubtool: "SUB-TOOL",
    badgeContext: "CONTEXT",
    badgeCompacted: "COMPACTED",
    badgeError: "ERROR",
    badgeTurn: "TURN",
    filterAll: "All",
    sourceAll: "All",
    tokIn: "In",
    tokCache: "Cache",
    tokOut: "Out",
    ctxLabel: "Context",
    dayUnit: "d",
    cacheWarm: "warm",
    cacheUncertain: "uncertain",
    cacheCold: "cold",
    cacheCompacted: "compacted",
    cacheTooltip: "Session cumulative cache: {cum}% · Last call: {last} · {status} (best-effort server implicit cache, no fixed TTL)",
    cacheTooltipNoLast: "Session cumulative cache: {cum}% (best-effort server implicit cache, no fixed TTL)",
    cacheStatusWarm: "likely warm ({age})",
    cacheStatusUncertain: "uncertain ({age})",
    cacheStatusCold: "likely expired ({age})",
    cacheStatusCompacted: "prefix reset by compaction",
    ctxLimitDefault: "Default limit ({max}) · override via AGY_CLI_AUTO_COMPACT_OVERRIDE or TRAJECTORY_CONTEXT_LIMIT",
    ctxLimitOverride: "Custom limit via {src} ({max})",
    ctxPeakNote: "Peak: {peak}",
    ctxCompactedNote: "Compacted since last response — refreshes on next turn",
    perTurnOpen: "Per turn ▾",
    perTurnClose: "Per turn ▴",
    retry: "Retry",
    errConnect: "Could not connect to host.",
    errLoad: "Failed to load trajectory.",
    errSubagent: "Failed to load subagent.",
    matchField: "match ({field})",
  },
};

function t(key, vars = {}) {
  const dict = I18N[state.lang] || I18N.en;
  let str = dict[key] ?? I18N.en[key] ?? key;
  for (const [k, v] of Object.entries(vars)) {
    str = str.replace(`{${k}}`, String(v));
  }
  return str;
}

function safeKind(kind) {
  return SAFE_KINDS.has(kind) ? kind : "tool";
}

function localizedBadge(row) {
  if (row.kind === "user") return t("badgeUser");
  if (row.kind === "assistant") return t("badgeAssistant");
  if (row.kind === "tool") return t("badgeTool");
  if (row.kind === "subtool") return t("badgeSubtool");
  if (row.kind === "error") return t("badgeError");
  if (row.kind === "context") {
    return row.is_checkpoint || row.badge === "COMPACTED" || row.badge === "COMPACTÉ"
      ? t("badgeCompacted")
      : t("badgeContext");
  }
  return row.badge || "";
}

function resolveLocaleLang(locale) {
  const lc = String(locale || "").trim().toLowerCase();
  return lc.startsWith("fr") ? "fr" : "en";
}

function applyLocale(locale) {
  state.lang = resolveLocaleLang(locale);
  document.documentElement.lang = state.lang;
  el("lbl-turns").textContent = t("turns");
  el("lbl-calls").textContent = t("calls");
  el("lbl-subcalls").textContent = t("subcalls");
  el("lbl-tokens").textContent = t("tokens");
  el("lbl-bottlenecks").textContent = t("bottlenecks");
  el("lbl-follow").textContent = t("follow");
  el("lbl-lane-in").textContent = t("laneIn");
  el("lbl-lane-model").textContent = t("laneModel");
  el("lbl-lane-tools").textContent = t("laneTools");
  el("lbl-bn-title").textContent = t("bnTitle");
  el("lbl-bn-hint").textContent = t("bnHint");
  el("timeline-empty").textContent = t("emptySteps");
  el("empty-state").textContent = t("emptySession");
  el("search-input").placeholder = t("searchPlaceholder");
  el("btn-open-file").textContent = t("openFile");
  el("lbl-mask-secrets").textContent = t("maskSecrets");
  el("btn-mask-secrets").title = t("maskSecretsTitle");
  el("btn-copy-detail").textContent = t("copy");
  el("btn-retry").textContent = t("retry");
  el("src-all").textContent = t("sourceAll");
  el("lbl-export-title").textContent = t("exportMenuTitle");
  el("exp-md-summary").textContent = t("expMdSummary");
  el("exp-md-full").textContent = t("expMdFull");
  el("exp-md-copy").textContent = t("expMdCopy");
  el("lbl-export-redact").textContent = t("expRedact");
  el("lbl-export-subagents").textContent = t("expSubagents");
  el("btn-timeline-mode").title = t("timelineModeTitle");
  el("btn-turns").title = t("turnsTitle");
  el("btn-calls").title = t("callsTitle");
  el("btn-subcalls").title = t("subcallsTitle");
  el("btn-tokens").title = t("tokensTitle");
  el("btn-bottlenecks").title = t("bottlenecksTitle");
  el("btn-follow").title = t("followTitle");
  el("btn-export").title = t("exportTitle");
  el("btn-refresh").title = t("refreshTitle");
  el("btn-nav-back").title = t("navBackTitle");
  el("btn-nav-fwd").title = t("navFwdTitle");
  el("btn-toast-undo").textContent = t("undo");
  el("btn-zoom-in").title = t("ariaZoomIn");
  el("btn-zoom-out").title = t("ariaZoomOut");
  el("btn-zoom-reset").title = t("zoomHint");
  el("toolbar").setAttribute("aria-label", t("ariaToolbar"));
  el("btn-nav-back").setAttribute("aria-label", t("ariaNavBack"));
  el("btn-nav-fwd").setAttribute("aria-label", t("ariaNavFwd"));
  el("btn-prev-err").setAttribute("aria-label", t("ariaPrevErr"));
  el("btn-next-err").setAttribute("aria-label", t("ariaNextErr"));
  el("session-select").setAttribute("aria-label", t("ariaSession"));
  el("btn-export").setAttribute("aria-label", t("ariaExport"));
  el("btn-refresh").setAttribute("aria-label", t("ariaRefresh"));
  el("search-input").setAttribute("aria-label", t("ariaSearch"));
  el("timeline-root").setAttribute("aria-label", t("ariaTimeline"));
  el("kind-filter-bar").setAttribute("aria-label", t("ariaKindFilters"));
  el("split-resizer").setAttribute("aria-label", t("ariaResizer"));
  el("btn-close-inspector").setAttribute("aria-label", t("ariaClose"));
  el("btn-zoom-in").setAttribute("aria-label", t("ariaZoomIn"));
  el("btn-zoom-out").setAttribute("aria-label", t("ariaZoomOut"));
  el("btn-zoom-reset").setAttribute("aria-label", t("ariaZoomReset"));
  state.lastInspectorKey = "";
  state.lastSessionSig = "";
}
