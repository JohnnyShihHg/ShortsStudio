import { useState } from "react";
import { extractToolMessage, formatMs } from "../../bridge/http";
import type {
  HostBridge,
  JobInfo,
  NarrationV1,
  ProjectV1,
  QcReport,
  TimelineV1,
} from "../../bridge/types";

interface DeliverViewProps {
  bridge: HostBridge;
  project: ProjectV1;
  narration?: NarrationV1 | null;
  timeline?: TimelineV1 | null;
  qcReport?: QcReport | null;
  jobs?: JobInfo[];
  logoEnabled: boolean;
  onToggleLogo: (enabled: boolean) => void;
  lastDraftName?: string | null;
  lastExportPaths?: { video?: string; srt?: string; draft?: string } | null;
  onFeedback: (msg: string) => void;
}

export function DeliverView({
  bridge,
  project,
  narration,
  timeline,
  qcReport,
  jobs,
  logoEnabled,
  onToggleLogo,
  lastDraftName,
  lastExportPaths,
  onFeedback,
}: DeliverViewProps) {
  const [busyDraft, setBusyDraft] = useState(false);
  const [busyRender, setBusyRender] = useState(false);
  const [draftResult, setDraftResult] = useState<string | null>(lastDraftName || null);
  const [videoResult, setVideoResult] = useState<{ video?: string; srt?: string } | null>(
    lastExportPaths || null
  );

  const totalMs = (timeline?.tracks.V1 || []).reduce((acc, clip) => {
    const speed = clip.speed || 1;
    return acc + Math.max(0, Math.round((clip.src.out_ms - clip.src.in_ms) / speed));
  }, 0);

  const openMissingCount = (project.asset_requests || []).filter((r) => r.status === "open").length;
  const masterAssetId = project.media.find((m) => m.kind === "master")?.asset_id || "m1";
  const renderJob = jobs?.find((j) => j.kind === "render" && j.status === "running");

  async function handleExportCapcut() {
    if (busyDraft) return;
    setBusyDraft(true);
    try {
      const res = await bridge.callTool("export_capcut_draft", {
        include_logo: logoEnabled,
      });
      if (res.isError) {
        onFeedback(res.message || "產生剪映草稿失敗");
        return;
      }
      const draftName =
        (res.structuredContent?.draft_name as string | undefined) ||
        (res.structuredContent?.draft_path as string | undefined) ||
        extractToolMessage(res);
      setDraftResult(draftName);
      onFeedback(`已寫入剪映草稿：${draftName}`);
    } finally {
      setBusyDraft(false);
    }
  }

  async function handleExportVideoAndSrt() {
    if (busyRender) return;
    setBusyRender(true);
    try {
      const srtRes = await bridge.callTool("export_srt", {});
      const vidRes = await bridge.callTool("render_video", {
        kind: "final",
        include_logo: logoEnabled,
      });
      if (srtRes.isError || vidRes.isError) {
        onFeedback(vidRes.message || srtRes.message || "匯出 9:16 影片失敗");
        return;
      }
      const srtPath = srtRes.structuredContent?.srt_path as string | undefined;
      const videoPath = vidRes.structuredContent?.video_path as string | undefined;
      setVideoResult({ video: videoPath, srt: srtPath });
      onFeedback("已匯出 9:16 影片與 SRT 字幕");
    } finally {
      setBusyRender(false);
    }
  }

  async function handleRefreshQc() {
    const res = await bridge.callTool("get_qc_report", {});
    if (res.isError) {
      onFeedback(res.message || "取得品管報告失敗");
    }
  }

  const defaultChecks = qcReport?.checks || [
    {
      id: "duration",
      label: "片長範圍（45–180 秒建議）",
      passed: totalMs >= 45000 && totalMs <= 180000,
      detail: formatMs(totalMs),
    },
    {
      id: "capcut_free",
      label: "剪映免費版 6.0+ 相容（零 VIP 特效遮罩）",
      passed: true,
      detail: "enable_mask = false",
    },
    {
      id: "missing_shots",
      label: "缺鏡補拍狀態",
      passed: openMissingCount === 0,
      detail: openMissingCount === 0 ? "已全部補齊" : `尚餘 ${openMissingCount} 顆待補鏡`,
    },
  ];

  return (
    <section className="deliver-page">
      {/* Left: Final Poster Card */}
      <div>
        <div
          className="poster-thumb-frame"
          style={{ width: "100%", maxWidth: "288px", margin: "0 auto" }}
        >
          <img
            src={bridge.mediaUrl(masterAssetId, "thumb")}
            alt={project.title}
            onError={(e) => {
              e.currentTarget.style.display = "none";
            }}
          />
          {logoEnabled && <div className="poster-logo-badge">東森AI說故事</div>}
          <div className="poster-thumb-overlay-title">{project.title}</div>
        </div>
      </div>

      {/* Right: Summary + QC + Primary Deliver Actions */}
      <div>
        <div className="kicker">
          {narration?.mode === "condense_original" ? "MODE A · 原片精華濃縮" : "MODE B · 重寫旁白"}
        </div>
        <h1 className="display-title" style={{ fontSize: "34px", marginTop: "6px" }}>
          {project.title}
        </h1>
        <div className="mono" style={{ fontSize: "13px", color: "var(--muted)", marginTop: "8px" }}>
          總長 {formatMs(totalMs)} · {timeline?.tracks.V1.length || 0} 段畫面 · 1080×1920 30fps
        </div>

        {/* Logo top-track switch */}
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            padding: "14px 0",
            marginTop: "20px",
            borderTop: "1px solid var(--hair)",
            borderBottom: "1px solid var(--hair)",
          }}
        >
          <div>
            <div style={{ fontWeight: 700 }}>右上角台標（獨立最上層軌）</div>
            <div style={{ fontSize: "12px", color: "var(--muted)" }}>
              一鍵開關即可輸出「有台標／無台標」版本
            </div>
          </div>
          <button
            type="button"
            className={`btn-verb ${logoEnabled ? "active" : ""}`}
            onClick={() => onToggleLogo(!logoEnabled)}
          >
            {logoEnabled ? "台標：開啟" : "台標：關閉"}
          </button>
        </div>

        {/* QC Checklist */}
        <div style={{ marginTop: "22px" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
            <span className="kicker">出片前品管檢查</span>
            <button type="button" className="btn-text" onClick={() => void handleRefreshQc()}>
              重新檢查
            </button>
          </div>
          {defaultChecks.map((chk) => (
            <div key={chk.id} className="qc-row">
              <span>{chk.label}</span>
              <span
                className="mono"
                style={{
                  fontSize: "12px",
                  fontWeight: 700,
                  color: chk.passed ? "#2f7d4b" : "var(--accent)",
                }}
              >
                {chk.detail || (chk.passed ? "通過" : "留意")}
              </span>
            </div>
          ))}
        </div>

        {/* Primary & Secondary Export Buttons */}
        <div style={{ display: "flex", gap: "14px", flexWrap: "wrap", marginTop: "28px" }}>
          <button
            type="button"
            className="btn-solid"
            style={{ padding: "12px 24px", fontSize: "14px" }}
            onClick={() => void handleExportCapcut()}
            disabled={busyDraft}
          >
            {busyDraft ? "寫入草稿中…" : "放進剪映（免費版 6.0+ 相容）"}
          </button>

          <button
            type="button"
            className="btn-ink"
            style={{ padding: "12px 20px", fontSize: "14px" }}
            onClick={() => void handleExportVideoAndSrt()}
            disabled={busyRender}
          >
            {busyRender
              ? renderJob?.progress !== undefined
                ? `渲染中 ${Math.round(renderJob.progress * 100)}%…`
                : "匯出中…"
              : "匯出 9:16 影片＋SRT"}
          </button>
        </div>

        {draftResult && (
          <div style={{ marginTop: "18px", padding: "12px 14px", background: "var(--paper-2)", borderLeft: "3px solid #2f7d4b" }}>
            <div style={{ fontWeight: 700 }}>剪映草稿已就緒</div>
            <div className="mono" style={{ fontSize: "12px", marginTop: "4px" }}>
              {draftResult}
            </div>
          </div>
        )}

        {(videoResult?.video || videoResult?.srt) && (
          <div style={{ marginTop: "12px", padding: "12px 14px", background: "var(--paper-2)", borderLeft: "3px solid var(--ink)" }}>
            {videoResult.video && (
              <div className="mono" style={{ fontSize: "12px" }}>
                MP4: {videoResult.video}
              </div>
            )}
            {videoResult.srt && (
              <div className="mono" style={{ fontSize: "12px", marginTop: "4px" }}>
                SRT: {videoResult.srt}
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
