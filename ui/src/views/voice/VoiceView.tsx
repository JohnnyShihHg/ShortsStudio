import { useRef, useState } from "react";
import { formatMs } from "../../bridge/http";
import type {
  HostBridge,
  NarrationV1,
  StageTabId,
  VoiceoverV1,
} from "../../bridge/types";

interface VoiceViewProps {
  bridge: HostBridge;
  narration?: NarrationV1 | null;
  voiceover?: VoiceoverV1 | null;
  onNavigate: (tab: StageTabId) => void;
  onFeedback: (msg: string) => void;
}

export function VoiceView({
  bridge,
  narration,
  voiceover,
  onNavigate,
  onFeedback,
}: VoiceViewProps) {
  const [dragVo, setDragVo] = useState(false);
  const [dragBgm, setDragBgm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [manualPaths, setManualPaths] = useState("");
  const voInputRef = useRef<HTMLInputElement | null>(null);
  const bgmInputRef = useRef<HTMLInputElement | null>(null);

  const isModeA = narration?.mode === "condense_original" || voiceover?.mode === "condense_original";

  async function handleVoiceFiles(fileList: FileList | null) {
    if (!fileList || fileList.length === 0 || busy) return;
    const files = Array.from(fileList).sort((a, b) =>
      a.name.localeCompare(b.name, undefined, { numeric: true })
    );
    setBusy(true);
    try {
      let paths: string[] = [];
      if (bridge.uploadFiles) {
        const up = await bridge.uploadFiles(files, "voiceover");
        if (up.error) {
          onFeedback(up.error);
          return;
        }
        paths = up.paths;
      } else {
        paths = files.map((f) => f.name);
      }
      const imp = await bridge.callTool("import_voiceover", { paths, gap_ms: 180 });
      if (imp.isError) {
        onFeedback(imp.message || "匯入配音失敗");
        return;
      }
      const align = await bridge.callTool("align_voiceover", {});
      if (align.isError) {
        onFeedback(align.message || "對齊失敗");
        return;
      }
      onFeedback("已完成配音對齊並產生初版時間軸");
    } finally {
      setBusy(false);
    }
  }

  async function handleManualImport(e: React.FormEvent) {
    e.preventDefault();
    const paths = manualPaths
      .split(/\r?\n|,/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (paths.length === 0 || busy) return;
    setBusy(true);
    try {
      const imp = await bridge.callTool("import_voiceover", { paths, gap_ms: 180 });
      if (imp.isError) {
        onFeedback(imp.message || "匯入配音失敗");
        return;
      }
      const align = await bridge.callTool("align_voiceover", {});
      if (align.isError) {
        onFeedback(align.message || "對齊失敗");
        return;
      }
      setManualPaths("");
      onFeedback("已完成配音對齊");
    } finally {
      setBusy(false);
    }
  }

  async function handleBgmFiles(fileList: FileList | null) {
    if (!fileList || fileList.length === 0 || busy) return;
    const files = [fileList[0]];
    setBusy(true);
    try {
      let path = files[0].name;
      if (bridge.uploadFiles) {
        const up = await bridge.uploadFiles(files, "bgm");
        if (up.error) {
          onFeedback(up.error);
          return;
        }
        if (up.paths[0]) path = up.paths[0];
      }
      const res = await bridge.callTool("set_music", {
        src: { root: "project", path },
        gain_db: -14,
        fade_out_ms: 1500,
      });
      if (res.isError) {
        onFeedback(res.message || "設定配樂失敗");
      } else {
        onFeedback("已加入配樂並自動壓低在口白下方");
      }
    } finally {
      setBusy(false);
    }
  }

  async function handleGoArrange() {
    setBusy(true);
    try {
      const res = await bridge.callTool("build_timeline", { strategy: "auto" });
      if (res.isError) {
        onFeedback(res.message || "建立粗剪時間軸失敗");
        return;
      }
      onNavigate("arrange");
    } finally {
      setBusy(false);
    }
  }

  const lineTextMap = new Map<string, string>();
  for (const b of narration?.beats || []) {
    for (const l of b.lines) {
      lineTextMap.set(l.line_id, l.caption_text || l.text);
    }
  }

  const mismatchMap = new Map<string, string>();
  for (const m of voiceover?.mismatches || []) {
    mismatchMap.set(m.line_id, `${m.kind}: ${m.detail}`);
  }

  if (isModeA) {
    return (
      <section className="voice-page">
        <div className="kicker">MODE A · ORIGINAL VOICE & BGM</div>
        <h1 className="display-title" style={{ fontSize: "34px", marginTop: "8px" }}>
          已採用原片口白與原片配樂（免外部配音）
        </h1>
        <p style={{ color: "var(--muted)", marginTop: "12px", maxWidth: "620px" }}>
          目前為原片精華濃縮模式，系統會直接沿用長片原句時間區間音軌，不會重疊播放雙重聲音。若想改用 MiniMax 旁白，可切回「01 剪輯腳本」切換模式。
        </p>
        <div style={{ display: "flex", gap: "12px", marginTop: "24px" }}>
          <button type="button" className="btn-solid" onClick={() => void handleGoArrange()} disabled={busy}>
            {busy ? "排片中…" : "前往粗剪預覽 →"}
          </button>
          <button type="button" className="btn-verb" onClick={() => onNavigate("narration")}>
            ← 回剪輯腳本
          </button>
        </div>
      </section>
    );
  }

  return (
    <section className="voice-page">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-end", marginBottom: "24px" }}>
        <div>
          <div className="kicker">MODE B · MINIMAX TTS & SUNO</div>
          <h1 className="display-title" style={{ fontSize: "30px", marginTop: "6px" }}>
            配音與配樂對齊
          </h1>
        </div>
        <button
          type="button"
          className="btn-solid"
          onClick={() => void handleGoArrange()}
          disabled={busy}
        >
          {busy ? "處理中…" : "進入粗剪預覽 →"}
        </button>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "1fr 320px", gap: "24px", alignItems: "start" }}>
        <div>
          <div
            className={`dropzone-poster ${dragVo ? "drag-over" : ""}`}
            onDragOver={(e) => {
              e.preventDefault();
              setDragVo(true);
            }}
            onDragLeave={() => setDragVo(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragVo(false);
              void handleVoiceFiles(e.dataTransfer.files);
            }}
            onClick={() => voInputRef.current?.click()}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => {
              if (e.key === "Enter") voInputRef.current?.click();
            }}
          >
            <input
              ref={voInputRef}
              type="file"
              accept=".mp3,.wav,.m4a,.aac,audio/*"
              multiple
              style={{ display: "none" }}
              onChange={(e) => void handleVoiceFiles(e.target.files)}
            />
            <div style={{ fontSize: "18px", fontWeight: 700, marginBottom: "6px" }}>
              {busy ? "正在匯入並對齊語音…" : "把 MiniMax 配音檔拖進來"}
            </div>
            <div style={{ fontSize: "13px", color: "var(--muted)" }}>
              支援單一整段 MP3，或多個分句 MP3（自動依檔名順序拼接）
            </div>
          </div>

          <form onSubmit={handleManualImport} style={{ display: "flex", gap: "10px", marginTop: "12px" }}>
            <input
              className="underline-input"
              type="text"
              value={manualPaths}
              onChange={(e) => setManualPaths(e.target.value)}
              placeholder="或貼上本機 MP3 路徑（多檔請以逗號分隔）"
            />
            <button type="submit" className="btn-verb" disabled={busy || !manualPaths.trim()}>
              匯入對齊
            </button>
          </form>
        </div>

        <div
          className={`dropzone-poster ${dragBgm ? "drag-over" : ""}`}
          style={{ padding: "24px 18px" }}
          onDragOver={(e) => {
            e.preventDefault();
            setDragBgm(true);
          }}
          onDragLeave={() => setDragBgm(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragBgm(false);
            void handleBgmFiles(e.dataTransfer.files);
          }}
          onClick={() => bgmInputRef.current?.click()}
          role="button"
          tabIndex={0}
          onKeyDown={(e) => {
            if (e.key === "Enter") bgmInputRef.current?.click();
          }}
        >
          <input
            ref={bgmInputRef}
            type="file"
            accept=".mp3,.wav,.m4a,audio/*"
            style={{ display: "none" }}
            onChange={(e) => void handleBgmFiles(e.target.files)}
          />
          <div style={{ fontSize: "14px", fontWeight: 700, marginBottom: "4px" }}>
            選配 SUNO 配樂
          </div>
          <div style={{ fontSize: "12px", color: "var(--muted)" }}>
            自動壓低音量並於片尾淡出
          </div>
        </div>
      </div>

      {voiceover && (
        <div style={{ marginTop: "28px" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
            <span className="kicker">逐句對齊結果（{voiceover.alignment.engine}）</span>
            {voiceover.audio && (
              <span className="mono" style={{ fontSize: "12px", color: "var(--muted)" }}>
                總長 {formatMs(voiceover.audio.duration_ms)}
                {voiceover.segments_imported && voiceover.segments_imported.length > 1
                  ? ` · 已拼接 ${voiceover.segments_imported.length} 檔`
                  : ""}
              </span>
            )}
          </div>

          <table className="align-table">
            <thead>
              <tr>
                <th>句號</th>
                <th>字幕內容</th>
                <th>開始</th>
                <th>結束</th>
                <th>吻合度</th>
                <th>狀態</th>
              </tr>
            </thead>
            <tbody>
              {voiceover.alignment.lines.map((al) => {
                const mismatch = mismatchMap.get(al.line_id);
                return (
                  <tr key={al.line_id}>
                    <td className="mono">{al.line_id}</td>
                    <td style={{ fontWeight: 700 }}>{lineTextMap.get(al.line_id) || "—"}</td>
                    <td className="mono">{formatMs(al.start_ms)}</td>
                    <td className="mono">{formatMs(al.end_ms)}</td>
                    <td className="mono">{Math.round(al.score * 100)}%</td>
                    <td style={{ color: mismatch ? "var(--accent)" : "var(--muted)" }}>
                      {mismatch || "正常"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
