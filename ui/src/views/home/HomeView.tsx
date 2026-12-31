import type { HostBridge, ProjectSummary } from "../../bridge/types";

interface HomeViewProps {
  bridge: HostBridge;
  projects: ProjectSummary[];
  onOpenProject: (path: string) => Promise<void>;
  onOpenNewModal: () => void;
  busy?: boolean;
}

function summarizeStage(stages?: ProjectSummary["stages"]): string {
  if (!stages) return "草稿";
  if (stages.deliver?.state === "done") return "已完成交付";
  if (stages.arrange?.state === "active" || stages.arrange?.state === "done") return "粗剪預覽";
  if (stages.voice?.state === "active" || stages.voice?.state === "done") return "配音對齊";
  if (stages.narrate?.state === "active" || stages.narrate?.state === "done") return "剪輯腳本";
  return "剛建立";
}

export function HomeView({
  bridge,
  projects,
  onOpenProject,
  onOpenNewModal,
  busy,
}: HomeViewProps) {
  return (
    <section className="home-page">
      <div className="home-header">
        <div>
          <div className="kicker">EBC AI STORY · SHORTS WORKBENCH</div>
          <h1 className="display-title" style={{ fontSize: "38px", marginTop: "6px" }}>
            近期集數海報牆
          </h1>
        </div>
        <button type="button" className="btn-solid" onClick={onOpenNewModal} disabled={busy}>
          開新的一集
        </button>
      </div>

      {projects.length === 0 ? (
        <div style={{ padding: "64px 0", textAlign: "center", color: "var(--muted)" }}>
          <p style={{ fontSize: "16px", margin: "0 0 16px" }}>尚未建立任何集數。</p>
          <button type="button" className="btn-ink" onClick={onOpenNewModal}>
            從長片母帶開新的一集
          </button>
        </div>
      ) : (
        <div className="home-poster-wall">
          {projects.map((p) => {
            const thumbSrc =
              p.thumb_url ||
              (p.master_asset_id ? bridge.mediaUrl(p.master_asset_id, "thumb") : null);
            return (
              <button
                key={p.id || p.path}
                type="button"
                className="poster-entry"
                onClick={() => onOpenProject(p.path)}
                disabled={busy}
              >
                <div className="poster-thumb-frame">
                  {thumbSrc ? (
                    <img
                      src={thumbSrc}
                      alt={p.title}
                      onError={(e) => {
                        e.currentTarget.style.display = "none";
                      }}
                    />
                  ) : (
                    <div className="poster-thumb-placeholder" />
                  )}
                  <div className="poster-thumb-overlay-title">{p.title}</div>
                </div>
                <div className="poster-entry-meta">
                  <span>{summarizeStage(p.stages)}</span>
                  <span className="mono">{p.updated_at ? p.updated_at.slice(0, 10) : ""}</span>
                </div>
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}
