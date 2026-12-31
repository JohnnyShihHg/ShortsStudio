import { useEffect, useRef, useState } from "react";
import { formatMs } from "../../bridge/http";
import type {
  AiStatus,
  HostBridge,
  NarrationBeat,
  NarrationMode,
  NarrationV1,
  ProjectV1,
  ScriptItem,
  ScriptV1,
  StageTabId,
} from "../../bridge/types";

interface NarrationViewProps {
  bridge: HostBridge;
  project: ProjectV1;
  script?: ScriptV1 | null;
  narration?: NarrationV1 | null;
  narrationVersion?: number | null;
  aiStatus?: AiStatus;
  onNavigate: (tab: StageTabId) => void;
  onFeedback: (msg: string) => void;
}

const ROLE_LABELS: Record<NarrationBeat["role"], string> = {
  hook: "開場懸念",
  setup: "背景鋪陳",
  rising: "衝突升高",
  twist: "關鍵轉折",
  cliffhanger: "停在懸念",
};

function estimateLineMs(text: string): number {
  const clean = text.replace(/[\s，。！？、…,.!?]/g, "");
  return Math.max(800, Math.round((clean.length / 4.8) * 1000));
}

function estimateBeatsMs(beats: NarrationBeat[]): number {
  let total = 0;
  for (const b of beats) {
    for (const line of b.lines) {
      if (line.source_span) {
        total += Math.max(400, line.source_span.end_ms - line.source_span.start_ms);
      } else {
        total += estimateLineMs(line.text);
      }
    }
    if (b.hold_ms) {
      total += b.hold_ms;
    }
  }
  return total;
}

function buildMiniMaxParagraphs(beats: NarrationBeat[]): string {
  return beats
    .map((beat) => {
      const joined = beat.lines
        .map((l) => l.text.trim())
        .filter(Boolean)
        .map((t) => (/[，。！？…,.!?]$/.test(t) ? t : `${t}，`))
        .join("");
      return joined.replace(/，$/, "。");
    })
    .filter(Boolean)
    .join("\n");
}

export function NarrationView({
  bridge,
  project,
  script,
  narration,
  narrationVersion,
  aiStatus,
  onNavigate,
  onFeedback,
}: NarrationViewProps) {
  const [localBeats, setLocalBeats] = useState<NarrationBeat[]>(narration?.beats || []);
  const [mode, setMode] = useState<NarrationMode>(narration?.mode || "condense_original");
  const [saving, setSaving] = useState(false);
  const [copiedMsg, setCopiedMsg] = useState<string | null>(null);
  const [previewScriptItem, setPreviewScriptItem] = useState<ScriptItem | null>(null);

  const isComposingRef = useRef(false);
  const saveTimerRef = useRef<number | null>(null);
  const beatsRef = useRef<NarrationBeat[]>(localBeats);
  const modeRef = useRef<NarrationMode>(mode);
  const pendingDraftRef = useRef<{ mode: NarrationMode; sawRunning: boolean } | null>(null);
  const runDeterministicRef = useRef<(targetMode: NarrationMode) => Promise<void>>(async () => {});

  useEffect(() => {
    if (narration) {
      setLocalBeats(narration.beats || []);
      beatsRef.current = narration.beats || [];
      setMode(narration.mode || "condense_original");
      modeRef.current = narration.mode || "condense_original";
    }
  }, [narration]);

  useEffect(() => {
    return () => {
      if (saveTimerRef.current !== null) {
        window.clearTimeout(saveTimerRef.current);
      }
    };
  }, []);

  const masterAssetId = project.media.find((m) => m.kind === "master")?.asset_id || "m1";
  const maxMs = narration?.max_ms || 180000;
  const estimatedMs =
    localBeats.length > 0 ? estimateBeatsMs(localBeats) : narration?.estimated_ms || 0;
  const isOverMax = estimatedMs > maxMs || Boolean(narration?.split_suggestion?.recommended);
  const inSweetSpot = estimatedMs >= 45000 && estimatedMs <= maxMs;
  const meterPct = Math.min(100, Math.round((estimatedMs / maxMs) * 100));

  async function persistBeats(nextBeats: NarrationBeat[], nextMode: NarrationMode) {
    setSaving(true);
    try {
      const baseVer =
        typeof narrationVersion === "number"
          ? narrationVersion
          : typeof narration?.version === "number"
            ? narration.version
            : undefined;
      const res = await bridge.callTool("save_narration", {
        beats: nextBeats,
        mode: nextMode,
        ...(baseVer !== undefined ? { base_version: baseVer } : {}),
      });
      if (res.isError) {
        onFeedback(res.message || "儲存剪輯腳本失敗");
      }
    } finally {
      setSaving(false);
    }
  }

  function scheduleSave(nextBeats: NarrationBeat[], nextMode: NarrationMode) {
    beatsRef.current = nextBeats;
    modeRef.current = nextMode;
    if (isComposingRef.current) {
      return;
    }
    if (saveTimerRef.current !== null) {
      window.clearTimeout(saveTimerRef.current);
    }
    saveTimerRef.current = window.setTimeout(() => {
      saveTimerRef.current = null;
      void persistBeats(beatsRef.current, modeRef.current);
    }, 350);
  }

  function handleLineChange(beatIdx: number, lineIdx: number, nextText: string) {
    const nextBeats = localBeats.map((b, bi) => {
      if (bi !== beatIdx) return b;
      return {
        ...b,
        lines: b.lines.map((l, li) => (li === lineIdx ? { ...l, text: nextText } : l)),
      };
    });
    setLocalBeats(nextBeats);
    scheduleSave(nextBeats, mode);
  }

  function handleCompositionStart() {
    isComposingRef.current = true;
    if (saveTimerRef.current !== null) {
      window.clearTimeout(saveTimerRef.current);
      saveTimerRef.current = null;
    }
  }

  function handleCompositionEnd(beatIdx: number, lineIdx: number, val: string) {
    isComposingRef.current = false;
    handleLineChange(beatIdx, lineIdx, val);
  }

  async function handleSwitchMode(nextMode: NarrationMode) {
    setMode(nextMode);
    modeRef.current = nextMode;
    if (localBeats.length > 0) {
      await persistBeats(localBeats, nextMode);
    }
  }

  async function handleResolveProposal(targetId: string, accept: boolean) {
    const res = await bridge.callTool("resolve_narration_proposal", {
      target_id: targetId,
      accept,
    });
    if (res.isError) {
      onFeedback(res.message || "處理紅筆提案失敗");
    }
  }

  async function handleToggleBeatLock(beatIdx: number) {
    const nextBeats = localBeats.map((b, bi) =>
      bi === beatIdx ? { ...b, locked: !b.locked } : b
    );
    setLocalBeats(nextBeats);
    await persistBeats(nextBeats, mode);
  }

  function handleAddLine(beatIdx: number) {
    const nextId = `n_${Date.now().toString(36).slice(-4)}`;
    const nextBeats = localBeats.map((b, bi) =>
      bi === beatIdx
        ? { ...b, lines: [...b.lines, { line_id: nextId, text: "新的一句" }] }
        : b
    );
    setLocalBeats(nextBeats);
    scheduleSave(nextBeats, mode);
  }

  function handleRemoveLine(beatIdx: number, lineIdx: number) {
    const targetBeat = localBeats[beatIdx];
    if (!targetBeat || targetBeat.lines.length <= 1) return;
    const nextBeats = localBeats.map((b, bi) =>
      bi === beatIdx
        ? { ...b, lines: b.lines.filter((_, li) => li !== lineIdx) }
        : b
    );
    setLocalBeats(nextBeats);
    scheduleSave(nextBeats, mode);
  }

  async function handleCopyMiniMax() {
    let textToCopy = buildMiniMaxParagraphs(localBeats);
    const res = await bridge.callTool("export_narration_text", { mode: "tts_paragraphs" });
    const exported =
      (res.structuredContent?.text as string | undefined) ||
      res.content?.find((c) => c.text)?.text;
    if (!res.isError && exported) {
      textToCopy = exported;
    }
    try {
      await navigator.clipboard.writeText(textToCopy);
      setCopiedMsg("已複製 MiniMax 配音稿");
      window.setTimeout(() => setCopiedMsg(null), 2200);
    } catch {
      onFeedback("無法存取剪貼簿，請手動選取複製");
    }
  }

  async function runDeterministicPropose(targetMode: NarrationMode) {
    const baseVer =
      typeof narrationVersion === "number"
        ? narrationVersion
        : typeof narration?.version === "number"
          ? narration.version
          : undefined;
    const res = await bridge.callTool("propose_narration", {
      mode: targetMode,
      deterministic: true,
      ...(baseVer !== undefined ? { base_version: baseVer } : {}),
    });
    if (res.isError) {
      onFeedback(res.message || "提取初稿失敗");
    }
  }
  runDeterministicRef.current = runDeterministicPropose;

  useEffect(() => {
    const pending = pendingDraftRef.current;
    if (!pending || !aiStatus) return;
    if (aiStatus.state === "running") {
      pending.sawRunning = true;
      return;
    }
    if (aiStatus.state === "unavailable" || aiStatus.reason === "CLI_NOT_FOUND") {
      pendingDraftRef.current = null;
      void runDeterministicRef.current(pending.mode);
      return;
    }
    if (pending.sawRunning && (aiStatus.state === "idle" || aiStatus.state === "error")) {
      pendingDraftRef.current = null;
    }
  }, [aiStatus]);

  async function handleDraftAction() {
    if (!aiStatus || aiStatus.state === "unavailable" || aiStatus.reason === "CLI_NOT_FOUND") {
      await runDeterministicPropose(mode);
      return;
    }
    pendingDraftRef.current = { mode, sawRunning: false };
    try {
      await bridge.sendPrompt(
        mode === "condense_original"
          ? "從長片劇本與原句提取 45–60 秒精華濃縮口白初稿（保留 source_span）"
          : "依長片劇本擬一份 45–60 秒懸疑短片口白初稿，寫入紅筆提案",
        [{ kind: "step", id: "narration" }]
      );
    } catch {
      if (pendingDraftRef.current) {
        pendingDraftRef.current = null;
        await runDeterministicPropose(mode);
      }
    }
  }

  async function handleDirectArrange() {
    const res = await bridge.callTool("build_timeline", { strategy: "auto" });
    if (res.isError) {
      onFeedback(res.message || "建立粗剪時間軸失敗");
      return;
    }
    onNavigate("arrange");
  }

  return (
    <section style={{ flex: 1, display: "flex", flexDirection: "column", minHeight: 0 }}>
      <div className="stage-toolbar">
        <div style={{ display: "flex", alignItems: "center", gap: "16px", flexWrap: "wrap" }}>
          <div className="mode-switch" role="group" aria-label="剪輯模式">
            <button
              type="button"
              className={mode === "condense_original" ? "active" : ""}
              onClick={() => void handleSwitchMode("condense_original")}
            >
              原片精華濃縮（45–180s 免配音）
            </button>
            <button
              type="button"
              className={mode === "rewrite_narration" ? "active" : ""}
              onClick={() => void handleSwitchMode("rewrite_narration")}
            >
              重寫／混編旁白（MiniMax TTS＋SUNO）
            </button>
          </div>

          <div className="duration-meter">
            <div className="duration-track" title="45s – 180s 建議區間">
              <div
                className={`duration-fill ${isOverMax ? "over-max" : inSweetSpot ? "in-range" : ""}`}
                style={{ width: `${meterPct}%` }}
              />
            </div>
            <span className="mono" style={{ fontSize: "12px", fontWeight: 700 }}>
              {formatMs(estimatedMs)} / 45–180s
            </span>
            {saving && (
              <span style={{ fontSize: "12px", color: "var(--muted)" }}>儲存中…</span>
            )}
          </div>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
          <button
            type="button"
            className="btn-verb"
            onClick={() => void handleDraftAction()}
            disabled={aiStatus?.state === "running"}
          >
            {mode === "condense_original" ? "提取精華初稿" : "擬初稿"}
          </button>

          {mode === "rewrite_narration" ? (
            <>
              <button type="button" className="btn-verb" onClick={() => void handleCopyMiniMax()}>
                {copiedMsg || "複製 MiniMax 配音稿"}
              </button>
              <button
                type="button"
                className="btn-solid"
                onClick={() => onNavigate("voice")}
              >
                下一步：配音 →
              </button>
            </>
          ) : (
            <button
              type="button"
              className="btn-solid"
              onClick={() => void handleDirectArrange()}
            >
              直接粗剪預覽 →
            </button>
          )}
        </div>
      </div>

      {isOverMax && (
        <div className="split-banner">
          <span>
            預估超過 180 秒（{formatMs(estimatedMs)}）
            {narration?.split_suggestion?.reason
              ? `：${narration.split_suggestion.reason}`
              : "：建議拆分為 EP1 / EP2"}
          </span>
          <button
            type="button"
            className="btn-verb danger"
            onClick={() =>
              void bridge.sendPrompt("請將目前超過 180 秒的剪輯腳本拆分為 EP1 與 EP2", [
                { kind: "step", id: "narration" },
              ])
            }
          >
            建議拆 EP1 / EP2
          </button>
        </div>
      )}

      <div className="narration-columns">
        {/* Left: Longform Script */}
        <aside className="script-pane">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: "12px" }}>
            <span className="kicker">長片原劇本</span>
            {previewScriptItem && (
              <button type="button" className="btn-text" onClick={() => setPreviewScriptItem(null)}>
                收起縮圖
              </button>
            )}
          </div>

          {previewScriptItem && (
            <div style={{ marginBottom: "16px", padding: "10px", background: "var(--paper-2)", border: "1px solid var(--hair)" }}>
              <div style={{ fontSize: "12px", fontWeight: 700, marginBottom: "6px" }}>
                對應原片段落（{previewScriptItem.item_id}）
              </div>
              <img
                src={bridge.mediaUrl(masterAssetId, "thumb")}
                alt={previewScriptItem.text}
                style={{ width: "100%", maxHeight: "140px", objectFit: "cover", display: "block", background: "#16130f" }}
                onError={(e) => {
                  e.currentTarget.style.display = "none";
                }}
              />
              <div style={{ fontSize: "12px", color: "var(--muted)", marginTop: "6px" }}>
                {previewScriptItem.text}
              </div>
            </div>
          )}

          {!script || script.acts.length === 0 ? (
            <p style={{ color: "var(--muted)", fontSize: "13px" }}>尚未載入長片劇本 docx。</p>
          ) : (
            script.acts.map((act) => (
              <div key={act.act_id} style={{ marginBottom: "18px" }}>
                <div style={{ fontWeight: 700, fontSize: "13px", marginBottom: "6px", color: "var(--ink)" }}>
                  {act.title || act.act_id}
                </div>
                {act.scenes.map((sc) => (
                  <div key={sc.scene_id} style={{ marginBottom: "10px" }}>
                    <div style={{ fontSize: "11px", color: "var(--muted)", marginBottom: "4px" }}>
                      {sc.place || sc.scene_id} {sc.time || ""}
                    </div>
                    {sc.items.map((item) => (
                      <div
                        key={item.item_id}
                        className="script-item-row"
                        onClick={() => setPreviewScriptItem(item)}
                        role="button"
                        tabIndex={0}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") setPreviewScriptItem(item);
                        }}
                      >
                        <span className="mono" style={{ fontSize: "11px", color: "var(--muted)", marginRight: "6px" }}>
                          {item.speaker ? `[${item.speaker}]` : `[${item.type}]`}
                        </span>
                        <span>{item.text}</span>
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            ))
          )}
        </aside>

        {/* Right: Line-by-line Narration Editor */}
        <div className="narration-pane">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: "14px" }}>
            <span className="kicker">
              {mode === "condense_original" ? "精華原句腳本（沿用原片聲音）" : "一行一句剪輯口白"}
            </span>
            {aiStatus?.state === "running" && (
              <span style={{ fontSize: "12px", color: "var(--muted)" }}>副導正在看劇本…</span>
            )}
          </div>

          {localBeats.length === 0 ? (
            <div style={{ padding: "40px 0", color: "var(--muted)" }}>
              尚未產生剪輯腳本。可點上方「{mode === "condense_original" ? "提取精華初稿" : "擬初稿"}」開始。
            </div>
          ) : (
            localBeats.map((beat, beatIdx) => (
              <div key={beat.beat_id} className="beat-block">
                <div className="beat-header">
                  <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
                    <span className="kicker">{ROLE_LABELS[beat.role] || beat.role}</span>
                    <span className="mono" style={{ fontSize: "11px", color: "var(--muted)" }}>
                      {beat.beat_id}
                    </span>
                    {beat.picture_hint && (
                      <span style={{ fontSize: "12px", color: "var(--muted)" }}>
                        · {beat.picture_hint}
                      </span>
                    )}
                  </div>
                  <div style={{ display: "flex", gap: "8px" }}>
                    <button
                      type="button"
                      className="btn-text"
                      onClick={() => handleAddLine(beatIdx)}
                    >
                      ＋加一句
                    </button>
                    <button
                      type="button"
                      className={`btn-verb ${beat.locked ? "active" : ""}`}
                      onClick={() => void handleToggleBeatLock(beatIdx)}
                    >
                      {beat.locked ? "已鎖定" : "鎖定"}
                    </button>
                  </div>
                </div>

                {beat.proposal && (
                  <div className="redpen-box">
                    <div>
                      <div className="redpen-new">
                        副導建議整段改為：{beat.proposal.lines.map((l) => l.text).join(" / ")}
                      </div>
                      {beat.proposal.reason && (
                        <div style={{ fontSize: "12px", color: "var(--muted)" }}>
                          {beat.proposal.reason}
                        </div>
                      )}
                    </div>
                    <div style={{ display: "flex", gap: "6px" }}>
                      <button
                        type="button"
                        className="btn-solid"
                        style={{ padding: "5px 12px" }}
                        onClick={() => void handleResolveProposal(beat.beat_id, true)}
                      >
                        採用
                      </button>
                      <button
                        type="button"
                        className="btn-verb"
                        onClick={() => void handleResolveProposal(beat.beat_id, false)}
                      >
                        不要
                      </button>
                    </div>
                  </div>
                )}

                {beat.lines.map((line, lineIdx) => {
                  const durMs = line.source_span
                    ? line.source_span.end_ms - line.source_span.start_ms
                    : estimateLineMs(line.text);
                  return (
                    <div key={line.line_id}>
                      <div className="line-row">
                        <span className="mono" style={{ fontSize: "11px", color: "var(--muted)", paddingTop: "8px" }}>
                          {line.line_id}
                        </span>
                        <div>
                          <input
                            className="line-input"
                            type="text"
                            value={line.text}
                            disabled={Boolean(beat.locked)}
                            onChange={(e) => handleLineChange(beatIdx, lineIdx, e.target.value)}
                            onCompositionStart={handleCompositionStart}
                            onCompositionEnd={(e) =>
                              handleCompositionEnd(beatIdx, lineIdx, e.currentTarget.value)
                            }
                          />
                          {line.source_span && (
                            <span className="mono" style={{ fontSize: "11px", color: "var(--gold)" }}>
                              原片 {formatMs(line.source_span.start_ms)}–{formatMs(line.source_span.end_ms)}
                            </span>
                          )}
                        </div>
                        <div style={{ display: "flex", alignItems: "center", gap: "8px", paddingTop: "6px" }}>
                          <span className="mono" style={{ fontSize: "11px", color: "var(--muted)" }}>
                            {(durMs / 1000).toFixed(1)}s
                          </span>
                          {beat.lines.length > 1 && !beat.locked && (
                            <button
                              type="button"
                              className="btn-text"
                              onClick={() => handleRemoveLine(beatIdx, lineIdx)}
                              title="刪除此句"
                            >
                              ×
                            </button>
                          )}
                        </div>
                      </div>

                      {line.proposal && (
                        <div className="redpen-box">
                          <div>
                            <span className="redpen-old">{line.text}</span>
                            <span className="redpen-new">{line.proposal.text}</span>
                            {line.proposal.reason && (
                              <div style={{ fontSize: "12px", color: "var(--muted)" }}>
                                {line.proposal.reason}
                              </div>
                            )}
                          </div>
                          <div style={{ display: "flex", gap: "6px", flexShrink: 0 }}>
                            <button
                              type="button"
                              className="btn-solid"
                              style={{ padding: "5px 12px" }}
                              onClick={() => void handleResolveProposal(line.line_id, true)}
                            >
                              採用
                            </button>
                            <button
                              type="button"
                              className="btn-verb"
                              onClick={() => void handleResolveProposal(line.line_id, false)}
                            >
                              不要
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            ))
          )}
        </div>
      </div>
    </section>
  );
}
