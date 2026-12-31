import { formatMs } from "../../bridge/http";
import type { TimelineV1 } from "../../bridge/types";
import type { TimelineSegmentSpan } from "./PosterPlayer";

interface FilmstripProps {
  segments: TimelineSegmentSpan[];
  timeline?: TimelineV1 | null;
  playheadMs: number;
  selectedClipId?: string | null;
  onSelectClip: (clipId: string, startMs: number) => void;
}

export function Filmstrip({
  segments,
  timeline,
  playheadMs,
  selectedClipId,
  onSelectClip,
}: FilmstripProps) {
  const totalMs = segments.length > 0 ? segments[segments.length - 1].endMs : 0;
  const playheadPct = totalMs > 0 ? Math.min(100, Math.max(0, (playheadMs / totalMs) * 100)) : 0;
  const bgmCount = timeline?.tracks.A2.length || 0;
  const v2Count = timeline?.tracks.V2.length || 0;

  return (
    <div className="filmstrip-wrap">
      <div style={{ display: "flex", justifyContent: "space-between", fontSize: "11px", color: "#bdb3a3" }}>
        <span>
          膠卷時間軸 · {segments.length} 段
          {v2Count > 0 ? ` · V2 疊加 ${v2Count}` : ""}
          {bgmCount > 0 ? ` · A2 配樂 ${bgmCount}` : ""}
        </span>
        <span className="mono">{formatMs(playheadMs)} / {formatMs(totalMs)}</span>
      </div>

      <div className="filmstrip-perfs" />

      <div className="filmstrip-track">
        {segments.length === 0 ? (
          <div style={{ padding: "12px", color: "#9A9184", fontSize: "12px" }}>
            尚未產生時間軸片段
          </div>
        ) : (
          <>
            <div className="filmstrip-playhead" style={{ left: `${playheadPct}%` }} />
            {segments.map((seg) => {
              const flexGrow = Math.max(1, Math.round(seg.durationMs / 500));
              const isSelected = seg.clip.clip_id === selectedClipId;
              const lineRange =
                seg.clip.covers && seg.clip.covers.length > 0
                  ? seg.clip.covers.length > 1
                    ? `${seg.clip.covers[0]}–${seg.clip.covers[seg.clip.covers.length - 1]}`
                    : seg.clip.covers[0]
                  : seg.clip.clip_id;
              return (
                <button
                  key={seg.clip.clip_id}
                  type="button"
                  className={`filmstrip-clip ${isSelected ? "selected" : ""} ${seg.isMissing ? "missing" : ""}`}
                  style={{ flex: `${flexGrow} 1 72px` }}
                  onClick={() => onSelectClip(seg.clip.clip_id, seg.startMs)}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", width: "100%" }}>
                    <span className="mono">{seg.clip.clip_id}</span>
                    <span>{seg.clip.locked ? "鎖" : ""}</span>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between", width: "100%", marginTop: "6px" }}>
                    <span style={{ color: seg.isMissing ? "#ff8b83" : "#d8cfc1" }}>
                      {seg.isMissing ? "缺鏡 →" : lineRange}
                    </span>
                    <span className="mono" style={{ opacity: 0.75 }}>
                      {(seg.durationMs / 1000).toFixed(1)}s
                    </span>
                  </div>
                </button>
              );
            })}
          </>
        )}
      </div>

      <div className="filmstrip-perfs" />
    </div>
  );
}
