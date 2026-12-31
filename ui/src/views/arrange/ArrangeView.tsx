import { useMemo, useRef, useState } from "react";
import { formatMs } from "../../bridge/http";
import type {
  AssetRequest,
  HostBridge,
  NarrationV1,
  ProjectV1,
  StageTabId,
  TimelineV1,
  VideoClip,
  VoiceoverV1,
} from "../../bridge/types";
import { Filmstrip } from "./Filmstrip";
import { PosterPlayer, type TimelineSegmentSpan } from "./PosterPlayer";

interface ArrangeViewProps {
  bridge: HostBridge;
  project: ProjectV1;
  narration?: NarrationV1 | null;
  voiceover?: VoiceoverV1 | null;
  timeline?: TimelineV1 | null;
  pacing: "fast" | "standard" | "relaxed";
  logoEnabled: boolean;
  onNavigate: (tab: StageTabId) => void;
  onFeedback: (msg: string) => void;
}

export function ArrangeView({
  bridge,
  project,
  narration,
  voiceover,
  timeline,
  pacing,
  logoEnabled,
  onNavigate,
  onFeedback,
}: ArrangeViewProps) {
  const [playheadMs, setPlayheadMs] = useState<number>(timeline?.ui.playhead_ms || 0);
  const [selectedClipId, setSelectedClipId] = useState<string | null>(
    timeline?.ui.selected?.[0] || timeline?.tracks.V1[0]?.clip_id || null
  );
  const [editingLineId, setEditingLineId] = useState<string | null>(null);
  const [captionDraft, setCaptionDraft] = useState<string>("");
  const [copiedPromptId, setCopiedPromptId] = useState<string | null>(null);
  const missingUploadRef = useRef<HTMLInputElement | null>(null);
  const [uploadTargetReq, setUploadTargetReq] = useState<AssetRequest | null>(null);

  const openRequests = useMemo(
    () => (project.asset_requests || []).filter((r) => r.status === "open"),
    [project.asset_requests]
  );

  const segments: TimelineSegmentSpan[] = useMemo(() => {
    const v1 = timeline?.tracks.V1 || [];
    const missingBeats = new Set(openRequests.map((r) => r.beat_id));
    let cursor = 0;
    return v1.map((clip, index) => {
      const speed = clip.speed || 1;
      const dur = Math.max(100, Math.round((clip.src.out_ms - clip.src.in_ms) / speed));
      const startMs = cursor;
      const endMs = cursor + dur;
      cursor = endMs;
      const isMissing =
        clip.src.asset_id === "missing" ||
        (Boolean(clip.beat_id) && missingBeats.has(clip.beat_id || "") && clip.by === "system");
      return { clip, index, startMs, endMs, durationMs: dur, isMissing };
    });
  }, [timeline, openRequests]);

  const selectedSegment = useMemo(
    () => segments.find((s) => s.clip.clip_id === selectedClipId) || segments[0] || null,
    [segments, selectedClipId]
  );

  const alignmentMap = useMemo(() => {
    const map = new Map<string, { start_ms: number; end_ms: number }>();
    for (const l of voiceover?.alignment.lines || []) {
      map.set(l.line_id, { start_ms: l.start_ms, end_ms: l.end_ms });
    }
    return map;
  }, [voiceover]);

  const allLines = useMemo(() => {
    const rows: Array<{
      line_id: string;
      beat_id: string;
      text: string;
      caption_text?: string | null;
      start_ms?: number;
    }> = [];
    for (const b of narration?.beats || []) {
      for (const l of b.lines) {
        const al = alignmentMap.get(l.line_id);
        rows.push({
          line_id: l.line_id,
          beat_id: b.beat_id,
          text: l.text,
          caption_text: l.caption_text,
          start_ms: al?.start_ms,
        });
      }
    }
    return rows;
  }, [narration, alignmentMap]);

  const masterAssetId = project.media.find((m) => m.kind === "master")?.asset_id || "m1";

  async function handleSaveCaptionTypo(lineId: string) {
    const res = await bridge.callTool("update_caption_text", {
      line_id: lineId,
      caption_text: captionDraft.trim(),
    });
    if (res.isError) {
      onFeedback(res.message || "更新字幕錯字失敗");
    } else {
      setEditingLineId(null);
      onFeedback("已更新字幕文字（免重配音）");
    }
  }

  async function handleChangePacing(nextPacing: "fast" | "standard" | "relaxed") {
    const res = await bridge.callTool("set_pacing", { pacing: nextPacing });
    if (res.isError) {
      onFeedback(res.message || "切換節奏失敗");
    }
  }

  async function handleToggleLayout(clip: VideoClip) {
    const nextLayout = clip.layout === "fit_blur" ? "fill" : "fit_blur";
    const res = await bridge.callTool("set_layout", {
      clip_id: clip.clip_id,
      layout: nextLayout,
    });
    if (res.isError) {
      onFeedback(res.message || "切換版面失敗");
    }
  }

  async function handleToggleSubBlur(clip: VideoClip) {
    const nextMode = clip.fx.sub_blur === "off" ? "auto" : "off";
    const res = await bridge.callTool("set_fx", {
      clip_id: clip.clip_id,
      sub_blur: nextMode,
    });
    if (res.isError) {
      onFeedback(res.message || "切換字幕遮罩失敗");
    }
  }

  async function handleToggleLock(clip: VideoClip) {
    const res = await bridge.callTool("set_lock", {
      clip_id: clip.clip_id,
      locked: !clip.locked,
    });
    if (res.isError) {
      onFeedback(res.message || "切換鎖定失敗");
    }
  }

  async function handlePickCandidate(clip: VideoClip, idx: number) {
    const res = await bridge.callTool("pick_candidate", {
      clip_id: clip.clip_id,
      candidate_index: idx,
    });
    if (res.isError) {
      onFeedback(res.message || "替換候選鏡失敗");
    }
  }

  async function handleResolveClipProposal(clipId: string, accept: boolean) {
    const res = await bridge.callTool(accept ? "accept_proposal" : "reject_proposal", {
      clip_id: clipId,
    });
    if (res.isError) {
      onFeedback(res.message || "處理紅筆換鏡失敗");
    }
  }

  async function handleCopyPrompt(key: string, text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedPromptId(key);
      window.setTimeout(() => setCopiedPromptId(null), 2000);
    } catch {
      onFeedback("無法複製到剪貼簿");
    }
  }

  async function handleMissingShotUpload(files: FileList | null) {
    if (!files || files.length === 0 || !uploadTargetReq) return;
    const arr = Array.from(files);
    let paths: string[] = [];
    if (bridge.uploadFiles) {
      const up = await bridge.uploadFiles(arr, "missing_shot", {
        request_id: uploadTargetReq.request_id,
      });
      if (up.error) {
        onFeedback(up.error);
        return;
      }
      paths = up.paths;
    } else {
      paths = arr.map((f) => f.name);
    }
    const res = await bridge.callTool("import_assets", {
      paths,
      origin: "ai_generated",
      request_id: uploadTargetReq.request_id,
    });
    if (res.isError) {
      onFeedback(res.message || "匯入補拍素材失敗");
    } else {
      onFeedback(`已匯入補鏡素材至 ${uploadTargetReq.request_id}`);
    }
    setUploadTargetReq(null);
  }

  return (
    <section className="arrange-workspace">
      <div className="arrange-columns">
        {/* Left: Script & Caption Typo Sync */}
        <aside className="arrange-col-left">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: "10px" }}>
            <span className="kicker">口白對照</span>
            <button type="button" className="btn-text" onClick={() => onNavigate("voice")}>
              重配音 →
            </button>
          </div>

          {allLines.length === 0 ? (
            <p style={{ fontSize: "12px", color: "var(--muted)" }}>尚無口白句對照。</p>
          ) : (
            allLines.map((line) => {
              const isEditing = editingLineId === line.line_id;
              const displayTxt = line.caption_text || line.text;
              return (
                <div
                  key={line.line_id}
                  style={{
                    padding: "8px 0",
                    borderBottom: "1px solid var(--hair)",
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <button
                      type="button"
                      className="btn-text"
                      style={{ padding: 0, textAlign: "left", color: "var(--ink)", fontSize: "13px" }}
                      onClick={() => {
                        if (line.start_ms !== undefined) {
                          setPlayheadMs(line.start_ms);
                        }
                      }}
                    >
                      <span className="mono" style={{ fontSize: "11px", color: "var(--muted)", marginRight: "6px" }}>
                        {line.line_id}
                      </span>
                      {displayTxt}
                    </button>
                    <button
                      type="button"
                      className="btn-text"
                      onClick={() => {
                        setEditingLineId(isEditing ? null : line.line_id);
                        setCaptionDraft(displayTxt);
                      }}
                    >
                      {isEditing ? "取消" : "僅改字幕錯字"}
                    </button>
                  </div>

                  {isEditing && (
                    <div style={{ display: "flex", gap: "6px", marginTop: "6px" }}>
                      <input
                        className="underline-input"
                        type="text"
                        value={captionDraft}
                        onChange={(e) => setCaptionDraft(e.target.value)}
                      />
                      <button
                        type="button"
                        className="btn-solid"
                        style={{ padding: "4px 10px", fontSize: "12px" }}
                        onClick={() => void handleSaveCaptionTypo(line.line_id)}
                      >
                        儲存
                      </button>
                    </div>
                  )}
                </div>
              );
            })
          )}
        </aside>

        {/* Center: 9:16 Poster Player */}
        <div className="arrange-col-center">
          <PosterPlayer
            bridge={bridge}
            timeline={timeline}
            narration={narration}
            voiceover={voiceover}
            segments={segments}
            playheadMs={playheadMs}
            onPlayheadChange={setPlayheadMs}
            selectedClipId={selectedSegment?.clip.clip_id}
            onSelectClip={(id) => setSelectedClipId(id)}
            pacing={pacing}
            onChangePacing={(p) => void handleChangePacing(p)}
            onToggleLayout={(c) => void handleToggleLayout(c)}
            onToggleSubBlur={(c) => void handleToggleSubBlur(c)}
            onToggleLock={(c) => void handleToggleLock(c)}
            logoEnabled={logoEnabled}
          />
        </div>

        {/* Right: Candidates + Red-pen Proposal + Missing-Shot Pack */}
        <aside className="arrange-col-right">
          {selectedSegment && (
            <div style={{ marginBottom: "18px", paddingBottom: "14px", borderBottom: "1px solid var(--hair)" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
                <span className="kicker">目前段落 · {selectedSegment.clip.clip_id}</span>
                <button
                  type="button"
                  className="btn-text"
                  onClick={() =>
                    void bridge.sendPrompt("幫這一段換一個更有張力的鏡頭候選", [
                      { kind: "clip", id: selectedSegment.clip.clip_id },
                    ])
                  }
                >
                  讓它再找找
                </button>
              </div>
              <div className="mono" style={{ fontSize: "12px", color: "var(--muted)", marginTop: "4px" }}>
                {formatMs(selectedSegment.clip.src.in_ms)} – {formatMs(selectedSegment.clip.src.out_ms)}
              </div>
              {selectedSegment.clip.reason && (
                <div style={{ fontSize: "12px", marginTop: "6px" }}>
                  {selectedSegment.clip.reason}
                </div>
              )}

              {selectedSegment.clip.crop.mode === "shots" && selectedSegment.clip.crop.shots && (
                <div style={{ marginTop: "8px", display: "flex", flexWrap: "wrap", gap: "6px" }}>
                  {selectedSegment.clip.crop.shots.map((sh) => (
                    <span
                      key={sh.shot_id}
                      className="mono"
                      style={{
                        fontSize: "11px",
                        padding: "2px 6px",
                        border: "1px solid var(--hair)",
                        background: "var(--paper-2)",
                      }}
                    >
                      {sh.shot_id} · {sh.layout || selectedSegment.clip.layout}
                    </span>
                  ))}
                </div>
              )}

              {selectedSegment.clip.proposal && (
                <div className="redpen-box" style={{ marginLeft: 0, marginTop: "10px" }}>
                  <div>
                    <div className="redpen-new">
                      副導建議換鏡：{formatMs(selectedSegment.clip.proposal.src.in_ms)}–
                      {formatMs(selectedSegment.clip.proposal.src.out_ms)}
                    </div>
                    {selectedSegment.clip.proposal.reason && (
                      <div style={{ fontSize: "12px", color: "var(--muted)" }}>
                        {selectedSegment.clip.proposal.reason}
                      </div>
                    )}
                  </div>
                  <div style={{ display: "flex", gap: "6px" }}>
                    <button
                      type="button"
                      className="btn-solid"
                      style={{ padding: "4px 10px" }}
                      onClick={() => void handleResolveClipProposal(selectedSegment.clip.clip_id, true)}
                    >
                      採用
                    </button>
                    <button
                      type="button"
                      className="btn-verb"
                      onClick={() => void handleResolveClipProposal(selectedSegment.clip.clip_id, false)}
                    >
                      不要
                    </button>
                  </div>
                </div>
              )}

              {/* Candidate Switcher */}
              <div style={{ marginTop: "12px" }}>
                <div className="kicker" style={{ marginBottom: "6px" }}>
                  備選段落（{selectedSegment.clip.candidates?.length || 0}）
                </div>
                {(selectedSegment.clip.candidates || []).map((cand, idx) => (
                  <div
                    key={`${cand.asset_id}-${cand.in_ms}-${idx}`}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: "8px",
                      padding: "6px 0",
                      borderBottom: "1px solid var(--hair)",
                    }}
                  >
                    <div style={{ minWidth: 0 }}>
                      <div className="mono" style={{ fontSize: "11px" }}>
                        {formatMs(cand.in_ms)}–{formatMs(cand.out_ms)} · {Math.round(cand.score * 100)}分
                      </div>
                      {cand.reason && (
                        <div style={{ fontSize: "12px", color: "var(--muted)" }}>{cand.reason}</div>
                      )}
                    </div>
                    <button
                      type="button"
                      className="btn-verb"
                      onClick={() => void handlePickCandidate(selectedSegment.clip, idx)}
                    >
                      換這顆
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Missing-Shot Pack */}
          <div>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
              <span className="kicker">一鍵補鏡工作包（{openRequests.length}）</span>
              <button type="button" className="btn-solid" style={{ padding: "5px 12px" }} onClick={() => onNavigate("deliver")}>
                前往交付 →
              </button>
            </div>

            <input
              ref={missingUploadRef}
              type="file"
              accept="video/*,image/*"
              style={{ display: "none" }}
              onChange={(e) => void handleMissingShotUpload(e.target.files)}
            />

            {openRequests.length === 0 ? (
              <p style={{ fontSize: "12px", color: "var(--muted)", marginTop: "8px" }}>
                目前所有段落皆已對應到長片鏡頭，無需補鏡。
              </p>
            ) : (
              openRequests.map((req) => {
                const imgPrompt = req.suggested_prompt?.image_prompt || req.suggested_prompt?.image_zh || "";
                const veoPrompt = req.suggested_prompt?.veo_lite_prompt || req.suggested_prompt?.video_en || "";
                return (
                  <div key={req.request_id} className="missing-pack-box">
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
                      <strong style={{ fontSize: "13px" }}>{req.need}</strong>
                      <span className="mono" style={{ fontSize: "11px", color: "var(--muted)" }}>
                        {(req.duration_ms / 1000).toFixed(1)}s
                      </span>
                    </div>

                    {req.reference_frames.length > 0 && (
                      <div className="ref-thumb-row">
                        {req.reference_frames.map((refPath) => (
                          <img
                            key={refPath}
                            src={bridge.mediaUrl(masterAssetId, "ref", refPath)}
                            alt={refPath}
                          />
                        ))}
                      </div>
                    )}

                    {imgPrompt && (
                      <div style={{ marginTop: "6px" }}>
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                          <span className="kicker">GPT / Gemini 生圖提示詞</span>
                          <button
                            type="button"
                            className="btn-text"
                            onClick={() => void handleCopyPrompt(`${req.request_id}-img`, imgPrompt)}
                          >
                            {copiedPromptId === `${req.request_id}-img` ? "已複製" : "複製"}
                          </button>
                        </div>
                        <pre className="prompt-pre">{imgPrompt}</pre>
                      </div>
                    )}

                    {veoPrompt && (
                      <div style={{ marginTop: "6px" }}>
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                          <span className="kicker">Google Flow Veo 3.1-Lite 提示詞</span>
                          <button
                            type="button"
                            className="btn-text"
                            onClick={() => void handleCopyPrompt(`${req.request_id}-veo`, veoPrompt)}
                          >
                            {copiedPromptId === `${req.request_id}-veo` ? "已複製" : "複製"}
                          </button>
                        </div>
                        <pre className="prompt-pre">{veoPrompt}</pre>
                      </div>
                    )}

                    <div style={{ marginTop: "8px" }}>
                      <button
                        type="button"
                        className="btn-ink"
                        style={{ width: "100%" }}
                        onClick={() => {
                          setUploadTargetReq(req);
                          missingUploadRef.current?.click();
                        }}
                      >
                        放入補拍素材（影片 / 圖片）
                      </button>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </aside>
      </div>

      <Filmstrip
        segments={segments}
        timeline={timeline}
        playheadMs={playheadMs}
        selectedClipId={selectedSegment?.clip.clip_id}
        onSelectClip={(id, startMs) => {
          setSelectedClipId(id);
          setPlayheadMs(startMs);
        }}
      />
    </section>
  );
}
