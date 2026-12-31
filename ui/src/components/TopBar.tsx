import type {
  AiStatus,
  CliRuntimeInfo,
  ProjectV1,
  SetupStatus,
  StageTabId,
  StaleEntry,
  StalenessMap,
} from "../bridge/types";

function isStaleEntry(entry: StaleEntry | undefined): boolean {
  if (typeof entry === "boolean") return entry;
  return Boolean(entry?.stale);
}

interface TopBarProps {
  project: ProjectV1 | null;
  activeTab: StageTabId | "home";
  onSelectTab: (tab: StageTabId | "home") => void;
  staleness?: StalenessMap;
  aiStatus?: AiStatus;
  cliRuntimes?: CliRuntimeInfo[];
  setupStatus?: SetupStatus | null;
  onOpenSetup?: () => void;
  onUndo?: () => void;
  connected?: boolean;
}

const TABS: Array<{ id: StageTabId; num: string; label: string; stageKey: string }> = [
  { id: "narration", num: "01", label: "剪輯腳本", stageKey: "narrate" },
  { id: "voice", num: "02", label: "配音", stageKey: "voice" },
  { id: "arrange", num: "03", label: "粗剪預覽", stageKey: "arrange" },
  { id: "deliver", num: "04", label: "交付", stageKey: "deliver" },
];

export function TopBar({
  project,
  activeTab,
  onSelectTab,
  staleness,
  aiStatus,
  cliRuntimes,
  setupStatus,
  onOpenSetup,
  onUndo,
  connected,
}: TopBarProps) {
  const readyCli = cliRuntimes?.find((c) => c.available && c.authenticated !== false);
  const badgeClass =
    aiStatus?.state === "running"
      ? "ai-badge running"
      : readyCli || (aiStatus?.state === "idle" && aiStatus.provider && aiStatus.provider !== "none")
        ? "ai-badge connected"
        : "ai-badge unavailable";

  let badgeLabel = "純手動模式";
  if (aiStatus?.state === "running") {
    badgeLabel = aiStatus.summary || "副導工作中…";
  } else if (readyCli) {
    const labelName =
      readyCli.name === "claude"
        ? "Claude"
        : readyCli.name === "codex"
          ? "Codex"
          : readyCli.name === "gemini"
            ? "Gemini"
            : readyCli.name;
    badgeLabel = `${labelName} 已連線`;
  } else if (aiStatus?.state === "idle" && aiStatus.provider && aiStatus.provider !== "none") {
    badgeLabel = `${aiStatus.provider} 已連線`;
  } else if (connected === false) {
    badgeLabel = "離線預覽";
  } else {
    badgeLabel = "純手動可用";
  }

  return (
    <header className="topbar">
      <div className="topbar-left">
        <button
          type="button"
          className="brand-link"
          onClick={() => onSelectTab("home")}
          title="回到首頁海報牆"
        >
          SHORTS STUDIO
        </button>
        {project && (
          <span className="episode-pill" title={project.title}>
            {project.title}
          </span>
        )}
      </div>

      {project && (
        <nav className="credits-tabs" aria-label="製作步驟">
          {TABS.map((t) => {
            const stageState = project.stages?.[t.stageKey]?.state;
            const isStale =
              stageState === "stale" ||
              (t.id === "narration" && isStaleEntry(staleness?.narration)) ||
              (t.id === "voice" && isStaleEntry(staleness?.voiceover)) ||
              (t.id === "arrange" && isStaleEntry(staleness?.timeline));
            return (
              <button
                key={t.id}
                type="button"
                className={`credit-tab ${activeTab === t.id ? "active" : ""}`}
                onClick={() => onSelectTab(t.id)}
              >
                <span className="mono" style={{ fontSize: "11px", marginRight: "6px", opacity: 0.7 }}>
                  {t.num}
                </span>
                {t.label}
                {isStale && <span className="stale-dot" title="上游已更新，需同步" />}
              </button>
            );
          })}
        </nav>
      )}

      <div className="topbar-right">
        {onOpenSetup && (
          <button
            type="button"
            className="btn-text setup-trigger"
            onClick={onOpenSetup}
            title="檢查或安裝執行環境套件"
          >
            {setupStatus?.installing ? `安裝套件中 ${setupStatus.overall_progress}%` : "環境套件"}
            {setupStatus && !setupStatus.ready && !setupStatus.installing && (
              <span className="stale-dot" title="尚有缺少的必要套件" />
            )}
          </button>
        )}
        {project && onUndo && (
          <button type="button" className="btn-text" onClick={onUndo} title="復原上一步">
            復原
          </button>
        )}
        <div className={badgeClass} title={aiStatus?.summary || badgeLabel}>
          <span className="ai-badge-dot" />
          <span>{badgeLabel}</span>
        </div>
      </div>
    </header>
  );
}
