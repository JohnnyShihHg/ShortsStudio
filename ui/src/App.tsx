import { useEffect, useMemo, useRef, useState } from "react";
import { extractToolMessage, HttpHostBridge } from "./bridge/http";
import type {
  AiStatus,
  CliRuntimeStatus,
  ProjectSummary,
  SetupStatus,
  StageTabId,
  StudioSnapshot,
} from "./bridge/types";
import { DirectorBar } from "./components/DirectorBar";
import { NewEpisodeModal } from "./components/NewEpisodeModal";
import { SetupPanel } from "./components/SetupPanel";
import { TopBar } from "./components/TopBar";
import {
  ArrangeView,
  DeliverView,
  HomeView,
  NarrationView,
  VoiceView,
} from "./views";

function normalizeStageTab(step: string | null | undefined): StageTabId | null {
  if (!step) return null;
  if (step === "narrate" || step === "narration") return "narration";
  if (step === "voice" || step === "arrange" || step === "deliver") return step;
  return null;
}

function normalizeCliRuntimes(
  raw: Record<string, CliRuntimeStatus> | CliRuntimeStatus[] | undefined
): Record<string, CliRuntimeStatus> | undefined {
  if (!raw) return undefined;
  if (Array.isArray(raw)) {
    const out: Record<string, CliRuntimeStatus> = {};
    for (const item of raw) {
      if (item && item.name) {
        out[item.name] = item;
      }
    }
    return Object.keys(out).length > 0 ? out : undefined;
  }
  return raw;
}

export function App() {
  const bridge = useMemo(() => new HttpHostBridge(), []);
  const [snapshot, setSnapshot] = useState<StudioSnapshot>({
    project: null,
    projects: [],
    connected: false,
  });
  const [activeTab, setActiveTab] = useState<StageTabId | "home">("home");
  const activeTabRef = useRef<StageTabId | "home">(activeTab);
  activeTabRef.current = activeTab;
  const prevProjectIdRef = useRef<string | null>(null);
  const lastActiveStepRef = useRef<StageTabId | null>(null);
  const [aiStatus, setAiStatus] = useState<AiStatus>({
    state: "unavailable",
    provider: "none",
  });
  const [logs, setLogs] = useState<string[]>([]);
  const [toast, setToast] = useState<string | null>(null);
  const [newModalOpen, setNewModalOpen] = useState(false);
  const [creatingProject, setCreatingProject] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [logoEnabled, setLogoEnabled] = useState(true);
  const [setupStatus, setSetupStatus] = useState<SetupStatus | null>(null);
  const [setupModalOpen, setSetupModalOpen] = useState(false);
  const autoSetupTriggeredRef = useRef(false);
  const wasInstallingSetupRef = useRef(false);

  function pushFeedback(msg: string) {
    setToast(msg);
    setLogs((prev) => [...prev.slice(-30), `${new Date().toLocaleTimeString()} ${msg}`]);
    window.setTimeout(() => {
      setToast((cur) => (cur === msg ? null : cur));
    }, 3600);
  }

  useEffect(() => {
    let mounted = true;

    async function init() {
      const [health, state] = await Promise.all([
        bridge.checkHealth(),
        bridge.fetchState(),
      ]);
      if (!mounted) return;

      const mergedRuntimes =
        normalizeCliRuntimes(state.cli_runtimes) ||
        normalizeCliRuntimes(health.cli_runtimes);
      const merged: StudioSnapshot = {
        ...state,
        cli_runtimes: mergedRuntimes,
        connected: health.ok || state.connected,
      };
      setSnapshot((prev) => ({
        ...merged,
        cli_runtimes: merged.cli_runtimes || prev?.cli_runtimes,
      }));
      const runtimeList = merged.cli_runtimes ? Object.values(merged.cli_runtimes) : [];
      const readyRuntime = runtimeList.find((c) => c.available && c.authenticated !== false);
      if (merged.ai_status) {
        if (
          merged.ai_status.state === "idle" &&
          !merged.ai_status.provider &&
          runtimeList.length > 0 &&
          !readyRuntime
        ) {
          setAiStatus({ ...merged.ai_status, state: "unavailable", provider: "none" });
        } else {
          setAiStatus(merged.ai_status);
        }
      } else if (readyRuntime) {
        setAiStatus({
          state: "idle",
          provider: (readyRuntime.name as AiStatus["provider"]) || "claude",
        });
      }
      if (merged.logo_enabled !== undefined) {
        setLogoEnabled(merged.logo_enabled);
      }
      if (merged.setup_status) {
        setSetupStatus(merged.setup_status);
        wasInstallingSetupRef.current = merged.setup_status.installing;
        if (
          merged.connected &&
          !merged.setup_status.ready &&
          !merged.setup_status.installing &&
          !autoSetupTriggeredRef.current
        ) {
          autoSetupTriggeredRef.current = true;
          setSetupModalOpen(true);
          void bridge.installSetupPackages();
        }
      }

      if (merged.project) {
        prevProjectIdRef.current = merged.project.id;
        const initStep = normalizeStageTab(merged.active_step || merged.ui_focus?.step);
        lastActiveStepRef.current = initStep;
        setActiveTab(initStep || "narration");
      } else if (merged.connected && (!merged.projects || merged.projects.length === 0)) {
        prevProjectIdRef.current = null;
        lastActiveStepRef.current = null;
        const listRes = await bridge.callTool("list_projects", {});
        const listed = listRes.structuredContent?.projects as ProjectSummary[] | undefined;
        if (mounted && Array.isArray(listed)) {
          setSnapshot((prev) => ({ ...prev, projects: listed }));
        }
      }
    }

    void init();

    const unsubState = bridge.onStateChanged((next) => {
      if (!mounted) return;
      setSnapshot((prev) => ({
        ...next,
        cli_runtimes: normalizeCliRuntimes(next.cli_runtimes) || prev?.cli_runtimes,
      }));
      if (next.ai_status) setAiStatus(next.ai_status);
      if (next.logo_enabled !== undefined) setLogoEnabled(next.logo_enabled);
      if (next.setup_status) setSetupStatus(next.setup_status);

      const nextStep = normalizeStageTab(next.active_step || next.ui_focus?.step);
      if (!next.project) {
        prevProjectIdRef.current = null;
        lastActiveStepRef.current = null;
        return;
      }

      const prevId = prevProjectIdRef.current;
      prevProjectIdRef.current = next.project.id;
      if (
        (prevId === null && activeTabRef.current === "home") ||
        (prevId !== null && prevId !== next.project.id)
      ) {
        lastActiveStepRef.current = nextStep;
        setActiveTab(nextStep || "narration");
      } else if (nextStep && nextStep !== lastActiveStepRef.current) {
        lastActiveStepRef.current = nextStep;
        setActiveTab(nextStep);
      }
    });

    const unsubAi = bridge.onAiStatusChanged((st) => {
      if (!mounted) return;
      setAiStatus(st);
      if (st.summary) {
        setLogs((prev) => [...prev.slice(-30), `[副導] ${st.summary}`]);
      }
    });

    const unsubFocus = bridge.onFocusRequested?.((payload) => {
      if (!mounted) return;
      const target = normalizeStageTab(payload.step);
      if (target) {
        lastActiveStepRef.current = target;
        setActiveTab(target);
      }
    });

    const unsubSetup = bridge.onSetupProgress?.((nextSetup) => {
      if (!mounted) return;
      const wasInstalling = wasInstallingSetupRef.current;
      wasInstallingSetupRef.current = nextSetup.installing;
      setSetupStatus(nextSetup);
      if (wasInstalling && !nextSetup.installing && nextSetup.ready) {
        pushFeedback("環境套件已自動安裝完成");
        window.setTimeout(() => {
          if (mounted) {
            setSetupModalOpen(false);
          }
        }, 1500);
      }
    });

    return () => {
      mounted = false;
      unsubState();
      unsubAi();
      unsubFocus?.();
      unsubSetup?.();
    };
  }, [bridge]);

  async function handleOpenProject(path: string) {
    const res = await bridge.callTool("open_project", { path });
    if (res.isError) {
      pushFeedback(extractToolMessage(res));
      return;
    }
    const fresh = await bridge.fetchState();
    setSnapshot((prev) => ({
      ...fresh,
      cli_runtimes: normalizeCliRuntimes(fresh.cli_runtimes) || prev?.cli_runtimes,
    }));
    prevProjectIdRef.current = fresh.project?.id ?? null;
    const nextStep = normalizeStageTab(fresh.active_step || fresh.ui_focus?.step);
    lastActiveStepRef.current = nextStep;
    setActiveTab(nextStep || "narration");
  }

  async function handleCreateProject(args: {
    master_path: string;
    script_docx_path?: string;
    title?: string;
  }) {
    setCreatingProject(true);
    setCreateError(null);
    try {
      const res = await bridge.callTool("create_project", args);
      if (res.isError) {
        setCreateError(extractToolMessage(res));
        return;
      }
      const fresh = await bridge.fetchState();
      setSnapshot((prev) => ({
        ...fresh,
        cli_runtimes: normalizeCliRuntimes(fresh.cli_runtimes) || prev?.cli_runtimes,
      }));
      prevProjectIdRef.current = fresh.project?.id ?? null;
      lastActiveStepRef.current = null;
      setNewModalOpen(false);
      setActiveTab("narration");
      pushFeedback("已建立新集數專案");
    } finally {
      setCreatingProject(false);
    }
  }

  async function handleUndo() {
    const res = await bridge.callTool("undo", {});
    if (res.isError) {
      pushFeedback(extractToolMessage(res));
    } else {
      pushFeedback("已復原上一步");
    }
  }

  async function handleRecheckSetup() {
    const fresh = await bridge.fetchSetupStatus();
    if (fresh) {
      setSetupStatus(fresh);
    }
  }

  async function handleInstallSetup(packages?: string[]) {
    const res = await bridge.installSetupPackages(packages);
    if (res.status) {
      wasInstallingSetupRef.current = res.status.installing;
      setSetupStatus(res.status);
    }
  }

  const project = snapshot.project;
  const effectiveTab: StageTabId | "home" = !project ? "home" : activeTab;
  const cliRuntimeList = useMemo(
    () => (snapshot.cli_runtimes ? Object.values(snapshot.cli_runtimes) : undefined),
    [snapshot.cli_runtimes]
  );

  return (
    <div className="studio-shell">
      <TopBar
        project={project}
        activeTab={effectiveTab}
        onSelectTab={(tab) => setActiveTab(tab)}
        staleness={snapshot.staleness}
        aiStatus={aiStatus}
        cliRuntimes={cliRuntimeList}
        setupStatus={setupStatus}
        onOpenSetup={() => setSetupModalOpen(true)}
        onUndo={project ? () => void handleUndo() : undefined}
        connected={snapshot.connected}
      />

      {toast && (
        <div
          role="status"
          style={{
            background: "var(--ink)",
            color: "var(--paper)",
            padding: "8px 28px",
            fontSize: "13px",
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
          }}
        >
          <span>{toast}</span>
          <button
            type="button"
            className="btn-text"
            style={{ color: "var(--paper)" }}
            onClick={() => setToast(null)}
          >
            ×
          </button>
        </div>
      )}

      <main className="studio-main">
        {effectiveTab === "home" || !project ? (
          <HomeView
            bridge={bridge}
            projects={snapshot.projects || []}
            onOpenProject={handleOpenProject}
            onOpenNewModal={() => {
              setCreateError(null);
              setNewModalOpen(true);
            }}
            busy={creatingProject}
          />
        ) : effectiveTab === "narration" ? (
          <NarrationView
            bridge={bridge}
            project={project}
            script={snapshot.script}
            narration={snapshot.narration}
            narrationVersion={snapshot.narration_version}
            aiStatus={aiStatus}
            onNavigate={(t) => setActiveTab(t)}
            onFeedback={pushFeedback}
          />
        ) : effectiveTab === "voice" ? (
          <VoiceView
            bridge={bridge}
            narration={snapshot.narration}
            voiceover={snapshot.voiceover}
            onNavigate={(t) => setActiveTab(t)}
            onFeedback={pushFeedback}
          />
        ) : effectiveTab === "arrange" ? (
          <ArrangeView
            bridge={bridge}
            project={project}
            narration={snapshot.narration}
            voiceover={snapshot.voiceover}
            timeline={snapshot.timeline}
            pacing={snapshot.pacing || "standard"}
            logoEnabled={logoEnabled}
            onNavigate={(t) => setActiveTab(t)}
            onFeedback={pushFeedback}
          />
        ) : (
          <DeliverView
            bridge={bridge}
            project={project}
            narration={snapshot.narration}
            timeline={snapshot.timeline}
            qcReport={snapshot.qc_report}
            jobs={snapshot.jobs}
            logoEnabled={logoEnabled}
            onToggleLogo={(enabled) => setLogoEnabled(enabled)}
            lastDraftName={snapshot.last_draft_name}
            lastExportPaths={snapshot.last_export_paths}
            onFeedback={pushFeedback}
          />
        )}
      </main>

      {project && effectiveTab !== "home" && (
        <DirectorBar
          activeStep={effectiveTab}
          selectedId={snapshot.timeline?.ui.selected?.[0] || null}
          aiStatus={aiStatus}
          logs={logs}
          onSendPrompt={async (text, ctx) => {
            setLogs((prev) => [...prev.slice(-30), `[指令] ${text}`]);
            await bridge.sendPrompt(text, ctx);
          }}
        />
      )}

      <NewEpisodeModal
        open={newModalOpen}
        busy={creatingProject}
        error={createError}
        onClose={() => setNewModalOpen(false)}
        onCreate={handleCreateProject}
      />

      <SetupPanel
        open={setupModalOpen}
        setupStatus={setupStatus}
        cliRuntimes={cliRuntimeList}
        onClose={() => setSetupModalOpen(false)}
        onInstall={handleInstallSetup}
        onRecheck={handleRecheckSetup}
      />
    </div>
  );
}
