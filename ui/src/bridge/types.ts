export type StageTabId = "narration" | "voice" | "arrange" | "deliver";

export type StageViewId =
  | "home"
  | "narration_editor"
  | "voiceover_panel"
  | "arrange_editor"
  | "deliver_panel";

export interface ContextItem {
  kind: string;
  id: string;
  label?: string;
  data?: Record<string, unknown>;
}

export interface ToolResult {
  content?: Array<{ type: string; text?: string }>;
  structuredContent?: Record<string, unknown>;
  data?: Record<string, unknown>;
  isError?: boolean;
  error_code?: string;
  message?: string;
}

export interface HostCapabilities {
  canSendMessage: boolean;
  canAttachContext: boolean;
  canImportFile: boolean;
  mediaMode: "http" | "blob" | "none";
}

export interface AiStatus {
  state: "idle" | "running" | "error" | "unavailable";
  provider?: "claude" | "codex" | "gemini" | "api" | "none";
  summary?: string;
  reason?: string;
}

export interface CliRuntimeStatus {
  name: string;
  available: boolean;
  authenticated?: boolean;
  path?: string | null;
  reason?: string | null;
  fallback_mode?: string | null;
}

export type CliRuntimeInfo = CliRuntimeStatus;

export interface SetupPackageStatus {
  id: string;
  label: string;
  required: boolean;
  approx_mb: number;
  status: "ready" | "missing" | "queued" | "downloading" | "extracting" | "error";
  progress: number;
  message: string;
  error?: string | null;
  target_path?: string;
}

export interface SetupStatus {
  ready: boolean;
  installing: boolean;
  overall_progress: number;
  missing_required: string[];
  packages: SetupPackageStatus[];
  last_error?: string | null;
}

export interface JobInfo {
  job_id: string;
  kind: string;
  status: "queued" | "running" | "done" | "error";
  progress?: number;
  message?: string;
}

export interface MediaAsset {
  asset_id: string;
  root: string;
  path: string;
  kind: "master" | "external_video" | "still" | "audio";
  origin: "master" | "external" | "ai_generated";
  fingerprint?: string | null;
  duration_ms?: number | null;
  width?: number | null;
  height?: number | null;
  fps?: number | null;
  provenance?: {
    tool?: string | null;
    prompt?: string | null;
    created_by?: string | null;
    request_id?: string | null;
  } | null;
}

export interface StageState {
  state: "pending" | "active" | "done" | "stale";
  artifact?: string | null;
}

export interface SuggestedPrompt {
  image_prompt?: string | null;
  veo_lite_prompt?: string | null;
  image_zh?: string | null;
  video_en?: string | null;
}

export interface AssetRequest {
  request_id: string;
  beat_id: string;
  need: string;
  duration_ms: number;
  aspect: "9:16" | "16:9" | "1:1";
  style?: "anime" | "photoreal" | "other" | null;
  reference_frames: string[];
  suggested_prompt?: SuggestedPrompt | null;
  status: "open" | "fulfilled" | "cancelled";
}

export interface ProjectV1 {
  schema: "project.v1";
  id: string;
  title: string;
  workflow: {
    id: string;
    version: number;
    params_override?: Record<string, unknown>;
  };
  series: {
    id: string;
    version: number;
  };
  media: MediaAsset[];
  sources?: Record<string, { root: string; path: string }> | null;
  stages: Record<string, StageState>;
  asset_requests?: AssetRequest[] | null;
  created_by: string;
  app_version: string;
}

export interface ProjectSummary {
  id: string;
  title: string;
  path: string;
  updated_at?: string;
  master_asset_id?: string | null;
  thumb_url?: string | null;
  stages?: Record<string, StageState>;
  mode?: "condense_original" | "rewrite_narration";
}

export interface ScriptItem {
  item_id: string;
  type: "visual" | "dialogue" | "sfx" | "os" | "text";
  speaker?: string;
  text: string;
}

export interface ScriptScene {
  scene_id: string;
  place?: string;
  time?: string;
  items: ScriptItem[];
}

export interface ScriptAct {
  act_id: string;
  title: string;
  scenes: ScriptScene[];
}

export interface ScriptV1 {
  schema: "script.v1";
  acts: ScriptAct[];
}

export interface SourceSpan {
  asset_id: string;
  start_ms: number;
  end_ms: number;
}

export interface LineProposal {
  text: string;
  reason?: string | null;
}

export interface NarrationLine {
  line_id: string;
  text: string;
  caption_text?: string | null;
  source_span?: SourceSpan | null;
  proposal?: LineProposal | null;
}

export interface BeatProposal {
  lines: NarrationLine[];
  reason?: string | null;
}

export interface NarrationBeat {
  beat_id: string;
  role: "hook" | "setup" | "rising" | "twist" | "cliffhanger";
  lines: NarrationLine[];
  picture_hint?: string | null;
  script_items?: string[] | null;
  locked?: boolean;
  hold_ms?: number | null;
  proposal?: BeatProposal | null;
}

export interface SplitSuggestion {
  recommended: boolean;
  reason: string;
  ep1_end_beat_id?: string | null;
  estimated_ep1_ms?: number | null;
  estimated_ep2_ms?: number | null;
}

export type NarrationMode = "condense_original" | "rewrite_narration";

export interface NarrationV1 {
  schema: "narration.v1";
  mode: NarrationMode;
  episode_part: number;
  based_on: Record<string, string>;
  target_ms: number;
  max_ms: number;
  voice: "first_person" | "third_person" | "narrator";
  beats: NarrationBeat[];
  estimated_ms: number;
  split_suggestion?: SplitSuggestion | null;
  ai_reason?: string | null;
  version?: number;
}

export interface AlignedLine {
  line_id: string;
  start_ms: number;
  end_ms: number;
  score: number;
}

export interface VoiceoverMismatch {
  line_id: string;
  kind: "missing" | "misread" | "low_confidence" | "extra";
  detail: string;
}

export interface VoiceoverV1 {
  schema: "voiceover.v1";
  mode?: NarrationMode;
  based_on: { narration: string };
  audio?: {
    root: string;
    path: string;
    duration_ms: number;
    source: "import" | "tts";
  } | null;
  segments_imported?: Array<{
    path: string;
    duration_ms: number;
    order: number;
  }>;
  alignment: {
    engine: string;
    lines: AlignedLine[];
  };
  mismatches: VoiceoverMismatch[];
}

export interface CropKey {
  t: number;
  cx: number;
  cy: number;
  zoom: number;
}

export interface CropShot {
  shot_id: string;
  in_ms: number;
  out_ms: number;
  layout?: "fill" | "fit_blur" | "fit_black" | null;
  cx: number;
  cy: number;
  zoom: number;
  fit_zoom?: number | null;
}

export interface CropSpec {
  mode: "center" | "manual" | "keyframes" | "shots";
  cx?: number | null;
  cy?: number | null;
  zoom?: number | null;
  keys?: CropKey[] | null;
  shots?: CropShot[] | null;
}

export interface ClipCandidate {
  asset_id: string;
  in_ms: number;
  out_ms: number;
  score: number;
  reason?: string | null;
  tags?: Record<string, string>;
}

export interface ClipProposal {
  src: { asset_id: string; in_ms: number; out_ms: number };
  layout?: string | null;
  reason?: string | null;
}

export interface VideoClip {
  clip_id: string;
  beat_id?: string | null;
  covers?: string[] | null;
  at_ms?: number | null;
  src: { asset_id: string; in_ms: number; out_ms: number };
  speed?: number;
  layout: "fill" | "fit_blur" | "fit_black";
  fit_zoom?: number | null;
  crop: CropSpec;
  candidates?: ClipCandidate[];
  proposal?: ClipProposal | null;
  fx: {
    sub_blur: "auto" | "off" | "manual";
    blur_box?: { y: number; h: number } | null;
  };
  locked: boolean;
  by: "ai" | "user" | "system";
  reason?: string | null;
}

export interface AudioClip {
  clip_id: string;
  src:
    | { kind: "voiceover"; ref: string }
    | { root: string; path: string }
    | { asset_id: string; in_ms: number; out_ms: number };
  at_ms: number;
  gain_db?: number | null;
  duck_under?: string | null;
  fade_in_ms?: number;
  fade_out_ms?: number;
}

export interface TimelineV1 {
  schema: "timeline.v1";
  version: number;
  based_on: Record<string, string>;
  format: {
    width: number;
    height: number;
    fps: number;
  };
  tracks: {
    V1: VideoClip[];
    V2: VideoClip[];
    A1: AudioClip[];
    A2: AudioClip[];
    A3: AudioClip[];
    T: Array<{ from: string; style: string }>;
  };
  links?: Array<{ link_id: string; clip_ids: string[] }> | null;
  ui: {
    selected: string[];
    playhead_ms: number;
  };
}

export interface MediaIndexV1 {
  schema: "media-index.v1";
  index_id: string;
  asset_id: string;
  fingerprint: string;
  proxy_ready: boolean;
  proxy_path?: string | null;
  lines_source: "srt" | "ocr" | "asr" | "none";
  burned_sub_box?: { y: number; h: number } | null;
  shot_count: number;
  annotated_shot_count: number;
  updated_at: string;
}

export type StaleEntry = boolean | { stale: boolean; reason?: string | null };

export interface StalenessMap {
  narration?: StaleEntry;
  voiceover?: StaleEntry;
  timeline?: StaleEntry;
  reasons?: Record<string, string>;
}

export interface QcCheckItem {
  id: string;
  label: string;
  passed: boolean;
  detail?: string;
}

export interface QcReport {
  passed: boolean;
  checks: QcCheckItem[];
  capcut_draft_path?: string | null;
  video_path?: string | null;
  srt_path?: string | null;
}

export interface StudioSnapshot {
  project: ProjectV1 | null;
  projects?: ProjectSummary[];
  script?: ScriptV1 | null;
  narration?: NarrationV1 | null;
  narration_version?: number | null;
  voiceover?: VoiceoverV1 | null;
  timeline?: TimelineV1 | null;
  media_index?: MediaIndexV1 | null;
  staleness?: StalenessMap;
  jobs?: JobInfo[];
  ai_status?: AiStatus;
  cli_runtimes?: Record<string, CliRuntimeStatus>;
  setup_status?: SetupStatus;
  qc_report?: QcReport | null;
  pacing?: "fast" | "standard" | "relaxed";
  logo_enabled?: boolean;
  active_step?: string | null;
  active_focus_id?: string | null;
  ui_focus?: { step?: string | null; focus_id?: string | null; play_range?: [number, number] };
  last_draft_name?: string | null;
  last_export_paths?: { video?: string; srt?: string; draft?: string } | null;
  connected?: boolean;
}

export interface HostBridge {
  callTool(name: string, args: Record<string, unknown>): Promise<ToolResult>;
  sendPrompt(text: string, context?: ContextItem[]): Promise<void>;
  uploadFiles?(
    files: File[],
    kind: "voiceover" | "bgm" | "missing_shot" | "script" | "master",
    extra?: Record<string, string>
  ): Promise<{ paths: string[]; error?: string }>;
  fetchState?(): Promise<StudioSnapshot>;
  fetchSetupStatus?(): Promise<SetupStatus | null>;
  installSetupPackages?(packages?: string[]): Promise<{ started: boolean; installing: boolean; status?: SetupStatus }>;
  onSetupProgress?(cb: (status: SetupStatus) => void): () => void;
  onStateChanged(cb: (snapshot: StudioSnapshot) => void): () => void;
  onAiStatusChanged(cb: (status: AiStatus) => void): () => void;
  onFocusRequested?(cb: (payload: { step?: StageTabId; focus_id?: string; play_range?: [number, number] }) => void): () => void;
  mediaUrl(assetId: string, kind: "proxy" | "thumb" | "audio" | "ref" | "master", refPath?: string): string;
  capabilities(): HostCapabilities;
}
