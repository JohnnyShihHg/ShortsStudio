import { useEffect, useMemo, useRef, useState } from "react";
import { formatMs } from "../../bridge/http";
import type {
  HostBridge,
  MediaAsset,
  NarrationV1,
  ProjectV1,
  TimelineV1,
  VideoClip,
  VoiceoverV1,
} from "../../bridge/types";

export interface TimelineSegmentSpan {
  clip: VideoClip;
  index: number;
  startMs: number;
  endMs: number;
  durationMs: number;
  isMissing: boolean;
}

interface PosterPlayerProps {
  bridge: HostBridge;
  project?: ProjectV1 | null;
  timeline?: TimelineV1 | null;
  narration?: NarrationV1 | null;
  voiceover?: VoiceoverV1 | null;
  segments: TimelineSegmentSpan[];
  playheadMs: number;
  onPlayheadChange: (ms: number) => void;
  selectedClipId?: string | null;
  onSelectClip: (clipId: string) => void;
  pacing: "fast" | "standard" | "relaxed";
  onChangePacing: (pacing: "fast" | "standard" | "relaxed") => void;
  onToggleLayout: (clip: VideoClip) => void;
  onToggleSubBlur: (clip: VideoClip) => void;
  onToggleLock: (clip: VideoClip) => void;
  logoEnabled: boolean;
}

export function PosterPlayer({
  bridge,
  project,
  timeline,
  narration,
  voiceover,
  segments,
  playheadMs,
  onPlayheadChange,
  onSelectClip,
  pacing,
  onChangePacing,
  onToggleLayout,
  onToggleSubBlur,
  onToggleLock,
  logoEnabled,
}: PosterPlayerProps) {
  const [playing, setPlaying] = useState(false);
  const [activeBuffer, setActiveBuffer] = useState<"A" | "B">("A");
  const [fetchedMedia, setFetchedMedia] = useState<MediaAsset[]>([]);
  const [videoAspect, setVideoAspect] = useState<number>(16 / 9);

  const videoARef = useRef<HTMLVideoElement | null>(null);
  const videoBRef = useRef<HTMLVideoElement | null>(null);
  const stillImgRef = useRef<HTMLImageElement | null>(null);
  const voiceAudioRef = useRef<HTMLAudioElement | null>(null);
  const bgCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const subCanvasRef = useRef<HTMLCanvasElement | null>(null);

  const audioCtxRef = useRef<AudioContext | null>(null);
  const lastAudioTimeRef = useRef<number>(0);
  const playheadRef = useRef<number>(playheadMs);
  const playingRef = useRef<boolean>(playing);
  const activeBufferRef = useRef<"A" | "B">(activeBuffer);
  const activeClipIdxRef = useRef<number>(0);
  const rafRef = useRef<number | null>(null);

  useEffect(() => {
    if (project?.media) return;
    let active = true;
    if (bridge.fetchState) {
      void bridge.fetchState().then((snap) => {
        if (active && snap.project?.media) {
          setFetchedMedia(snap.project.media);
        }
      });
    }
    const unsub = bridge.onStateChanged((snap) => {
      if (active && snap.project?.media) {
        setFetchedMedia(snap.project.media);
      }
    });
    return () => {
      active = false;
      unsub();
    };
  }, [bridge, project?.media]);

  const mediaAssets = project?.media || fetchedMedia;
  const mediaAssetsRef = useRef<MediaAsset[]>(mediaAssets);
  mediaAssetsRef.current = mediaAssets;

  playheadRef.current = playheadMs;
  playingRef.current = playing;
  activeBufferRef.current = activeBuffer;

  const totalMs = segments.length > 0 ? segments[segments.length - 1].endMs : 0;
  const isModeA = narration?.mode === "condense_original" || voiceover?.mode === "condense_original";

  const activeSegment = useMemo(() => {
    if (segments.length === 0) return null;
    return (
      segments.find((s) => playheadMs >= s.startMs && playheadMs < s.endMs) ||
      segments[segments.length - 1]
    );
  }, [segments, playheadMs]);

  const activeV2Span = useMemo(() => {
    const v2 = timeline?.tracks.V2 || [];
    for (let i = v2.length - 1; i >= 0; i--) {
      const clip = v2[i];
      if (clip.at_ms == null) continue;
      const speed = clip.speed || 1;
      const dur = Math.max(100, Math.round((clip.src.out_ms - clip.src.in_ms) / speed));
      if (playheadMs >= clip.at_ms && playheadMs < clip.at_ms + dur) {
        return { clip, startMs: clip.at_ms, endMs: clip.at_ms + dur, durationMs: dur };
      }
    }
    return null;
  }, [timeline, playheadMs]);

  const effectiveClip = activeV2Span?.clip || activeSegment?.clip || null;
  const effectiveIsMissing = Boolean(activeSegment?.isMissing && !activeV2Span);

  function resolveClipMedia(clip: VideoClip, assets: MediaAsset[]): { url: string; isStill: boolean; asset?: MediaAsset } {
    const assetId = clip.src.asset_id;
    const asset = assets.find((m) => m.asset_id === assetId);
    if (!asset) {
      if (!assetId || assetId === "m1") {
        return { url: bridge.mediaUrl(assetId || "m1", "proxy"), isStill: false };
      }
      return { url: bridge.mediaUrl(assetId, "master"), isStill: false };
    }
    const isStill = asset.kind === "still";
    if (asset.kind === "master" || asset.origin === "master") {
      return { url: bridge.mediaUrl(asset.asset_id, "proxy"), isStill: false, asset };
    }
    if (asset.root === "project" && asset.path) {
      return { url: bridge.mediaUrl(asset.asset_id, "proxy", asset.path), isStill, asset };
    }
    return { url: bridge.mediaUrl(asset.asset_id, "master"), isStill, asset };
  }

  const effectiveMedia = useMemo(() => {
    if (!effectiveClip || effectiveIsMissing) return null;
    return resolveClipMedia(effectiveClip, mediaAssets);
  }, [effectiveClip, effectiveIsMissing, mediaAssets]);

  const activeShot = useMemo(() => {
    if (!effectiveClip) return null;
    if (effectiveClip.crop.mode === "shots" && effectiveClip.crop.shots && effectiveClip.crop.shots.length > 0) {
      const spanStart = activeV2Span ? activeV2Span.startMs : activeSegment?.startMs || 0;
      const srcMs = effectiveClip.src.in_ms + Math.max(0, playheadMs - spanStart);
      return (
        effectiveClip.crop.shots.find((sh) => srcMs >= sh.in_ms && srcMs < sh.out_ms) ||
        effectiveClip.crop.shots[0]
      );
    }
    return null;
  }, [effectiveClip, activeV2Span, activeSegment, playheadMs]);

  const activeShotLayout = activeShot?.layout || effectiveClip?.layout || "fill";

  const activeFitZoom = useMemo(() => {
    const raw = activeShot?.fit_zoom ?? effectiveClip?.fit_zoom ?? 2.0;
    return Math.max(1.6, Math.min(2.4, raw));
  }, [activeShot, effectiveClip]);

  const activeCropOffset = useMemo(() => {
    if (activeShot) return { cx: activeShot.cx, cy: activeShot.cy };
    if (effectiveClip?.crop.mode === "manual" && effectiveClip.crop.cx != null && effectiveClip.crop.cy != null) {
      return { cx: effectiveClip.crop.cx, cy: effectiveClip.crop.cy };
    }
    return { cx: 0.5, cy: 0.5 };
  }, [activeShot, effectiveClip]);

  const activeCaption = useMemo(() => {
    if (!voiceover || !narration) return "";
    const aligned = voiceover.alignment.lines.find(
      (l) => playheadMs >= l.start_ms && playheadMs <= l.end_ms
    );
    if (!aligned) return "";
    for (const beat of narration.beats) {
      const found = beat.lines.find((l) => l.line_id === aligned.line_id);
      if (found) return found.caption_text || found.text;
    }
    return "";
  }, [voiceover, narration, playheadMs]);

  const voiceAudioUrl = useMemo(() => {
    if (isModeA || !voiceover?.audio) return null;
    return bridge.mediaUrl("voiceover", "audio");
  }, [bridge, isModeA, voiceover]);

  function getBuffers() {
    const a = videoARef.current;
    const b = videoBRef.current;
    return activeBufferRef.current === "A"
      ? { current: a, standby: b }
      : { current: b, standby: a };
  }

  function syncBufferToClip(
    el: HTMLVideoElement | null,
    clip: VideoClip | null | undefined,
    isMissing: boolean,
    offsetMs: number
  ) {
    if (!el || !clip || isMissing) return;
    const resolved = resolveClipMedia(clip, mediaAssetsRef.current);
    if (resolved.isStill) return;
    if (el.getAttribute("data-src") !== resolved.url) {
      el.setAttribute("data-src", resolved.url);
      el.src = resolved.url;
    }
    const targetSec = Math.max(0, (clip.src.in_ms + offsetMs) / 1000);
    if (Math.abs(el.currentTime - targetSec) > 0.2) {
      try {
        el.currentTime = targetSec;
      } catch {
        // ignore if metadata not yet loaded
      }
    }
  }

  const effectiveClipRef = useRef<VideoClip | null>(effectiveClip);
  const effectiveIsMissingRef = useRef<boolean>(effectiveIsMissing);
  const effectiveMediaRef = useRef(effectiveMedia);
  const activeFitZoomRef = useRef<number>(activeFitZoom);
  effectiveClipRef.current = effectiveClip;
  effectiveIsMissingRef.current = effectiveIsMissing;
  effectiveMediaRef.current = effectiveMedia;
  activeFitZoomRef.current = activeFitZoom;

  // Sync current & preload standby when playhead jumps externally or active segment changes
  useEffect(() => {
    if (!activeSegment && !activeV2Span) return;
    if (activeSegment) {
      activeClipIdxRef.current = activeSegment.index;
    }
    const { current, standby } = getBuffers();
    if (effectiveMedia?.isStill) {
      current?.pause();
      standby?.pause();
    } else if (activeV2Span) {
      const offset = Math.max(0, playheadMs - activeV2Span.startMs);
      syncBufferToClip(current, activeV2Span.clip, false, offset);
      if (current) {
        current.muted = !isModeA;
      }
    } else if (activeSegment) {
      const offset = Math.max(0, playheadMs - activeSegment.startMs);
      syncBufferToClip(current, activeSegment.clip, activeSegment.isMissing, offset);
      if (current) {
        current.muted = !isModeA;
      }
    }
    if (standby) {
      standby.muted = true;
    }
    const nextSeg = activeSegment ? segments[activeSegment.index + 1] || null : null;
    if (nextSeg) {
      syncBufferToClip(standby, nextSeg.clip, nextSeg.isMissing, 0);
    }
    if (!playingRef.current && voiceAudioRef.current && voiceAudioUrl) {
      const targetSec = playheadMs / 1000;
      if (Math.abs(voiceAudioRef.current.currentTime - targetSec) > 0.25) {
        try {
          voiceAudioRef.current.currentTime = targetSec;
        } catch {
          // ignore
        }
      }
    }
  }, [activeSegment, activeV2Span, effectiveMedia, playheadMs, segments, mediaAssets, isModeA, voiceAudioUrl]);

  // Main Web Audio clock + dual-buffer swap + low-res canvas blur loop
  useEffect(() => {
    function drawCanvases(videoEl: HTMLVideoElement | null, clip: VideoClip | null, isMissing: boolean) {
      if (isMissing || !clip) return;
      const stillEl = effectiveMediaRef.current?.isStill ? stillImgRef.current : null;
      const sourceEl: CanvasImageSource | null =
        stillEl && stillEl.complete && stillEl.naturalWidth > 0
          ? stillEl
          : videoEl && videoEl.readyState >= 2
            ? videoEl
            : null;
      if (!sourceEl) return;

      const srcW = stillEl ? stillEl.naturalWidth : videoEl?.videoWidth || 0;
      const srcH = stillEl ? stillEl.naturalHeight : videoEl?.videoHeight || 0;
      if (srcW <= 0 || srcH <= 0) return;

      const bgCanvas = bgCanvasRef.current;
      const subCanvas = subCanvasRef.current;
      if (bgCanvas && activeShotLayout === "fit_blur") {
        const ctx = bgCanvas.getContext("2d");
        if (ctx) {
          const targetAspect = bgCanvas.width / bgCanvas.height;
          const srcAspect = srcW / srcH;
          let sx = 0;
          let sy = 0;
          let sw = srcW;
          let sh = srcH;
          if (srcAspect > targetAspect) {
            sw = Math.round(sh * targetAspect);
            sx = Math.round((srcW - sw) / 2);
          } else {
            sh = Math.round(sw / targetAspect);
            sy = Math.round((srcH - sh) / 2);
          }
          ctx.save();
          ctx.filter = "blur(6px)";
          ctx.drawImage(sourceEl, sx, sy, sw, sh, 0, 0, bgCanvas.width, bgCanvas.height);
          ctx.restore();
        }
      }
      if (subCanvas && clip.fx.sub_blur !== "off") {
        const ctx = subCanvas.getContext("2d");
        if (ctx) {
          const box = clip.fx.blur_box || { y: 0.8, h: 0.12 };
          const sy = Math.floor(srcH * box.y);
          const sh = Math.max(1, Math.floor(srcH * box.h));
          let sx = 0;
          let sw = srcW;
          if (activeShotLayout === "fit_blur") {
            sw = Math.max(1, Math.floor(srcW / activeFitZoomRef.current));
            sx = Math.max(0, Math.floor((srcW - sw) / 2));
          }
          ctx.save();
          ctx.filter = "blur(5px)";
          ctx.drawImage(sourceEl, sx, sy, sw, sh, 0, 0, subCanvas.width, subCanvas.height);
          ctx.restore();
        }
      }
    }

    function step() {
      const { current, standby } = getBuffers();
      const curSeg = segments[activeClipIdxRef.current] || null;
      drawCanvases(current, effectiveClipRef.current || curSeg?.clip || null, effectiveIsMissingRef.current);

      if (playingRef.current && totalMs > 0) {
        const nowSec = audioCtxRef.current
          ? audioCtxRef.current.currentTime
          : performance.now() / 1000;
        const deltaMs = Math.max(0, (nowSec - lastAudioTimeRef.current) * 1000);
        lastAudioTimeRef.current = nowSec;

        let nextMs = playheadRef.current + deltaMs;
        if (nextMs >= totalMs) {
          nextMs = 0;
          activeClipIdxRef.current = 0;
          const firstSeg = segments[0] || null;
          if (firstSeg) {
            syncBufferToClip(current, firstSeg.clip, firstSeg.isMissing, 0);
          }
          if (voiceAudioRef.current && voiceAudioUrl) {
            voiceAudioRef.current.currentTime = 0;
          }
        } else if (curSeg && nextMs >= curSeg.endMs && activeClipIdxRef.current + 1 < segments.length) {
          const nextIdx = activeClipIdxRef.current + 1;
          const nextSeg = segments[nextIdx];
          activeClipIdxRef.current = nextIdx;
          const nextBuf: "A" | "B" = activeBufferRef.current === "A" ? "B" : "A";
          activeBufferRef.current = nextBuf;
          setActiveBuffer(nextBuf);

          if (standby && current) {
            syncBufferToClip(standby, nextSeg.clip, nextSeg.isMissing, 0);
            standby.muted = !isModeA;
            standby.play().catch(() => undefined);
            current.muted = true;
            current.pause();
          }
          onSelectClip(nextSeg.clip.clip_id);
          const preloadSeg = segments[nextIdx + 1] || null;
          if (preloadSeg) {
            syncBufferToClip(current, preloadSeg.clip, preloadSeg.isMissing, 0);
          }
        }

        onPlayheadChange(nextMs);
      }

      rafRef.current = requestAnimationFrame(step);
    }

    rafRef.current = requestAnimationFrame(step);
    return () => {
      if (rafRef.current !== null) {
        cancelAnimationFrame(rafRef.current);
      }
    };
  }, [segments, totalMs, activeShotLayout, isModeA, voiceAudioUrl, onPlayheadChange, onSelectClip]);

  function togglePlay() {
    if (!audioCtxRef.current && typeof window !== "undefined") {
      const Ctor = window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (Ctor) {
        audioCtxRef.current = new Ctor();
      }
    }
    if (audioCtxRef.current && audioCtxRef.current.state === "suspended") {
      void audioCtxRef.current.resume();
    }

    const nextPlaying = !playing;
    setPlaying(nextPlaying);
    playingRef.current = nextPlaying;

    const { current } = getBuffers();
    if (nextPlaying) {
      lastAudioTimeRef.current = audioCtxRef.current
        ? audioCtxRef.current.currentTime
        : performance.now() / 1000;
      if (current) {
        current.play().catch(() => undefined);
      }
      if (voiceAudioRef.current && voiceAudioUrl) {
        voiceAudioRef.current.currentTime = playheadRef.current / 1000;
        voiceAudioRef.current.play().catch(() => undefined);
      }
    } else {
      videoARef.current?.pause();
      videoBRef.current?.pause();
      voiceAudioRef.current?.pause();
    }
  }

  const blurBox = effectiveClip?.fx.blur_box || { y: 0.8, h: 0.12 };
  const shiftPct = (0.5 - activeCropOffset.cx) * 38;
  const fitShiftPct = (0.5 - activeCropOffset.cx) * ((activeFitZoom - 1) / activeFitZoom) * 100;
  const videoTransformStyle =
    activeShotLayout === "fill"
      ? { transform: `translate(calc(-50% + ${shiftPct}%), -50%)` }
      : activeShotLayout === "fit_blur"
        ? { transform: `translate(calc(-50% + ${fitShiftPct}%), -50%) scale(${activeFitZoom})` }
        : undefined;

  const srcAspect =
    effectiveMedia?.asset?.width && effectiveMedia?.asset?.height
      ? effectiveMedia.asset.width / effectiveMedia.asset.height
      : videoAspect;
  const fgHeightFrac =
    activeShotLayout === "fit_blur"
      ? Math.min(1, ((9 / 16) / Math.max(0.1, srcAspect)) * activeFitZoom)
      : activeShotLayout === "fit_black"
        ? Math.min(1, (9 / 16) / Math.max(0.1, srcAspect))
        : 1;
  const fgTopFrac = (1 - fgHeightFrac) / 2;
  const subTopPct = (fgTopFrac + blurBox.y * fgHeightFrac) * 100;
  const subHeightPct = blurBox.h * fgHeightFrac * 100;

  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: "12px" }}>
      <div className={`poster-player-frame layout-${activeShotLayout}`}>
        <canvas ref={bgCanvasRef} className="poster-bg-canvas" width={90} height={160} />

        <video
          ref={videoARef}
          className={`poster-video-buf ${!effectiveMedia?.isStill && activeBuffer === "A" ? "active" : ""}`}
          style={videoTransformStyle}
          playsInline
          preload="auto"
          muted={!isModeA || activeBuffer !== "A"}
          onLoadedMetadata={(e) => {
            if (e.currentTarget.videoWidth > 0 && e.currentTarget.videoHeight > 0) {
              setVideoAspect(e.currentTarget.videoWidth / e.currentTarget.videoHeight);
            }
          }}
        />
        <video
          ref={videoBRef}
          className={`poster-video-buf ${!effectiveMedia?.isStill && activeBuffer === "B" ? "active" : ""}`}
          style={videoTransformStyle}
          playsInline
          preload="auto"
          muted={!isModeA || activeBuffer !== "B"}
          onLoadedMetadata={(e) => {
            if (e.currentTarget.videoWidth > 0 && e.currentTarget.videoHeight > 0) {
              setVideoAspect(e.currentTarget.videoWidth / e.currentTarget.videoHeight);
            }
          }}
        />

        {effectiveMedia?.isStill && (
          <img
            ref={stillImgRef}
            className="poster-video-buf active"
            src={effectiveMedia.url}
            alt={effectiveClip?.clip_id || "still"}
            style={videoTransformStyle}
          />
        )}

        {effectiveClip && effectiveClip.fx.sub_blur !== "off" && !effectiveIsMissing && (
          <canvas
            ref={subCanvasRef}
            className="poster-sub-canvas"
            width={160}
            height={32}
            style={{
              top: `${subTopPct.toFixed(2)}%`,
              height: `${subHeightPct.toFixed(2)}%`,
            }}
          />
        )}

        {effectiveIsMissing && (
          <div className="poster-empty-overlay">
            <div className="kicker" style={{ color: "var(--accent)", marginBottom: "8px" }}>
              MISSING SHOT
            </div>
            <div style={{ fontSize: "15px", fontWeight: 700 }}>此段目前缺鏡</div>
            <div style={{ fontSize: "12px", color: "#cfc6b8", marginTop: "6px" }}>
              右側「補鏡工作包」已備妥原片參考幀與 AI 提示詞
            </div>
          </div>
        )}

        {logoEnabled && <div className="poster-logo-badge">東森AI說故事</div>}

        {activeCaption && <div className="poster-caption-overlay">{activeCaption}</div>}

        {voiceAudioUrl && (
          <audio ref={voiceAudioRef} src={voiceAudioUrl} preload="auto" style={{ display: "none" }} />
        )}
      </div>

      {/* Transport & clip verbs */}
      <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap", justifyContent: "center" }}>
        <button type="button" className="btn-solid" onClick={togglePlay}>
          {playing ? "暫停" : "播放"}
        </button>
        <span className="mono" style={{ fontSize: "12px", minWidth: "92px", textAlign: "center" }}>
          {formatMs(playheadMs)} / {formatMs(totalMs)}
        </span>
        {activeSegment && (
          <>
            <button
              type="button"
              className="btn-verb"
              onClick={() => onToggleLayout(activeSegment.clip)}
            >
              {activeShotLayout === "fit_blur" ? "改滿版填滿" : "改半放大補底"}
            </button>
            <button
              type="button"
              className="btn-verb"
              onClick={() => onToggleSubBlur(activeSegment.clip)}
            >
              {activeSegment.clip.fx.sub_blur === "off" ? "字幕遮罩：關" : "字幕遮罩：開"}
            </button>
            <button
              type="button"
              className={`btn-verb ${activeSegment.clip.locked ? "active" : ""}`}
              onClick={() => onToggleLock(activeSegment.clip)}
            >
              {activeSegment.clip.locked ? "已鎖定" : "鎖定"}
            </button>
          </>
        )}
      </div>

      {/* Pacing toggle */}
      <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
        <span className="kicker">節奏</span>
        {(
          [
            ["fast", "快"],
            ["standard", "標準"],
            ["relaxed", "緩"],
          ] as const
        ).map(([val, label]) => (
          <button
            key={val}
            type="button"
            className={`btn-verb ${pacing === val ? "active" : ""}`}
            onClick={() => onChangePacing(val)}
          >
            {label}
          </button>
        ))}
      </div>
    </div>
  );
}
