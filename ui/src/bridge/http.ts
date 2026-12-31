import type {
  AiStatus,
  ContextItem,
  HostBridge,
  HostCapabilities,
  SetupStatus,
  StageTabId,
  StudioSnapshot,
  ToolResult,
} from "./types";

declare global {
  interface Window {
    __SHORTS_STUDIO_TOKEN__?: string;
  }
}

function resolveToken(): string {
  if (typeof window === "undefined") {
    return "";
  }
  const params = new URLSearchParams(window.location.search);
  const qTok = params.get("token");
  if (qTok) {
    return qTok;
  }
  return window.__SHORTS_STUDIO_TOKEN__ || "";
}

export class HttpHostBridge implements HostBridge {
  private readonly token: string;
  private readonly baseUrl: string;
  private stateListeners = new Set<(snapshot: StudioSnapshot) => void>();
  private aiListeners = new Set<(status: AiStatus) => void>();
  private focusListeners = new Set<
    (payload: { step?: StageTabId; focus_id?: string; play_range?: [number, number] }) => void
  >();
  private setupListeners = new Set<(status: SetupStatus) => void>();
  private eventSource: EventSource | null = null;
  private lastSnapshot: StudioSnapshot | null = null;
  private reconnectTimer: number | null = null;

  constructor(baseUrl = "", token?: string) {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
    this.token = token ?? resolveToken();
  }

  private authHeaders(extra?: Record<string, string>): Record<string, string> {
    const headers: Record<string, string> = {
      "X-Studio-Actor": "user",
      ...(extra || {}),
    };
    if (this.token) {
      headers["X-Studio-Token"] = this.token;
    }
    return headers;
  }

  private withTokenQuery(path: string): string {
    if (!this.token) {
      return `${this.baseUrl}${path}`;
    }
    const sep = path.includes("?") ? "&" : "?";
    return `${this.baseUrl}${path}${sep}token=${encodeURIComponent(this.token)}`;
  }

  public capabilities(): HostCapabilities {
    return {
      canSendMessage: true,
      canAttachContext: true,
      canImportFile: true,
      mediaMode: "http",
    };
  }

  public mediaUrl(
    assetId: string,
    kind: "proxy" | "thumb" | "audio" | "ref",
    refPath?: string
  ): string {
    const safeAsset = encodeURIComponent(assetId || "m1");
    const base = `/media/${safeAsset}/${kind}`;
    const q = refPath ? `?path=${encodeURIComponent(refPath)}` : "";
    return this.withTokenQuery(`${base}${q}`);
  }

  public async checkHealth(): Promise<{
    ok: boolean;
    cli_runtimes?: Array<{ name: string; available: boolean; authenticated?: boolean; reason?: string }>;
  }> {
    try {
      const resp = await fetch(`${this.baseUrl}/api/health`, {
        method: "GET",
        headers: this.authHeaders(),
      });
      if (!resp.ok) {
        return { ok: false };
      }
      const data = (await resp.json()) as Record<string, unknown>;
      return {
        ok: true,
        cli_runtimes: Array.isArray(data.cli_runtimes)
          ? (data.cli_runtimes as Array<{ name: string; available: boolean; authenticated?: boolean; reason?: string }>)
          : undefined,
      };
    } catch {
      return { ok: false };
    }
  }

  public async fetchState(): Promise<StudioSnapshot> {
    try {
      const resp = await fetch(`${this.baseUrl}/api/state`, {
        method: "GET",
        headers: this.authHeaders(),
      });
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}`);
      }
      const snapshot = (await resp.json()) as StudioSnapshot;
      snapshot.connected = true;
      this.lastSnapshot = snapshot;
      return snapshot;
    } catch {
      const offline: StudioSnapshot = this.lastSnapshot ?? {
        project: null,
        projects: [],
        ai_status: {
          state: "unavailable",
          provider: "none",
          summary: "尚未連線至本機引擎",
          reason: "OFFLINE",
        },
        connected: false,
      };
      return offline;
    }
  }

  public async callTool(name: string, args: Record<string, unknown>): Promise<ToolResult> {
    try {
      const resp = await fetch(`${this.baseUrl}/api/tools/${encodeURIComponent(name)}`, {
        method: "POST",
        headers: this.authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(args || {}),
      });
      const data = (await resp.json()) as ToolResult & { error?: string };
      if (!data.structuredContent && data.data) {
        data.structuredContent = data.data;
      }
      if (!resp.ok && !data.isError) {
        return {
          isError: true,
          error_code: `HTTP_${resp.status}`,
          message: data.message || data.error || `呼叫 ${name} 失敗（HTTP ${resp.status}）`,
        };
      }
      // Refresh state proactively if tool mutated anything and SSE hasn't delivered yet
      void this.refreshAndNotify();
      return data;
    } catch (err) {
      return {
        isError: true,
        error_code: "NETWORK_ERROR",
        message: err instanceof Error ? err.message : "無法連線至本機引擎",
      };
    }
  }

  public async sendPrompt(text: string, context?: ContextItem[]): Promise<void> {
    this.emitAiStatus({
      state: "running",
      summary: "副導正在查看目前畫面與劇本…",
    });
    try {
      const resp = await fetch(`${this.baseUrl}/api/ai/prompt`, {
        method: "POST",
        headers: this.authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          prompt: text,
          text,
          context: context || [],
        }),
      });
      if (!resp.ok) {
        const body = (await resp.json().catch(() => ({}))) as { message?: string; reason?: string };
        this.emitAiStatus({
          state: resp.status === 503 ? "unavailable" : "error",
          summary: body.message || "目前無法呼叫副導 CLI（可純手動完成所有操作）",
          reason: body.reason,
        });
        return;
      }
      const result = (await resp.json().catch(() => ({}))) as {
        available?: boolean;
        status?: AiStatus;
        ai_status?: AiStatus;
        reason?: string;
        message?: string;
      };
      if (result.available === false) {
        this.emitAiStatus({
          state: "unavailable",
          provider: "none",
          summary: result.message || "未偵測到官方 CLI，已維持純手動確定性模式",
          reason: result.reason,
        });
      } else if (result.ai_status || result.status) {
        this.emitAiStatus((result.ai_status || result.status)!);
      }
    } catch (err) {
      this.emitAiStatus({
        state: "error",
        summary: err instanceof Error ? err.message : "副導連線失敗",
      });
    }
  }

  public async uploadFiles(
    files: File[],
    kind: "voiceover" | "bgm" | "missing_shot" | "script" | "master",
    extra?: Record<string, string>
  ): Promise<{ paths: string[]; error?: string }> {
    const form = new FormData();
    form.append("kind", kind);
    if (extra) {
      for (const [k, v] of Object.entries(extra)) {
        form.append(k, v);
      }
    }
    for (const f of files) {
      form.append("files", f, f.name);
    }
    try {
      const resp = await fetch(`${this.baseUrl}/api/upload`, {
        method: "POST",
        headers: this.authHeaders(),
        body: form,
      });
      const data = (await resp.json()) as { paths?: string[]; path?: string; error?: string; message?: string };
      if (!resp.ok) {
        return {
          paths: [],
          error: data.message || data.error || `上傳失敗（HTTP ${resp.status}）`,
        };
      }
      const paths = Array.isArray(data.paths)
        ? data.paths
        : data.path
          ? [data.path]
          : [];
      return { paths };
    } catch (err) {
      return {
        paths: [],
        error: err instanceof Error ? err.message : "上傳過程發生網路錯誤",
      };
    }
  }

  public async fetchSetupStatus(): Promise<SetupStatus | null> {
    try {
      const resp = await fetch(`${this.baseUrl}/api/setup/status`, {
        method: "GET",
        headers: this.authHeaders(),
      });
      if (!resp.ok) {
        return null;
      }
      return (await resp.json()) as SetupStatus;
    } catch {
      return null;
    }
  }

  public async installSetupPackages(
    packages?: string[]
  ): Promise<{ started: boolean; installing: boolean; status?: SetupStatus }> {
    try {
      const resp = await fetch(`${this.baseUrl}/api/setup/install`, {
        method: "POST",
        headers: this.authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(packages ? { packages } : {}),
      });
      if (!resp.ok) {
        return { started: false, installing: false };
      }
      const data = (await resp.json()) as {
        started?: boolean;
        installing?: boolean;
        status?: SetupStatus;
      };
      if (data.status) {
        this.emitSetupProgress(data.status);
      }
      return {
        started: Boolean(data.started),
        installing: Boolean(data.installing),
        status: data.status,
      };
    } catch {
      return { started: false, installing: false };
    }
  }

  public onSetupProgress(cb: (status: SetupStatus) => void): () => void {
    this.setupListeners.add(cb);
    this.ensureSse();
    return () => {
      this.setupListeners.delete(cb);
      this.teardownSseIfUnused();
    };
  }

  public onStateChanged(cb: (snapshot: StudioSnapshot) => void): () => void {
    this.stateListeners.add(cb);
    this.ensureSse();
    return () => {
      this.stateListeners.delete(cb);
      this.teardownSseIfUnused();
    };
  }

  public onAiStatusChanged(cb: (status: AiStatus) => void): () => void {
    this.aiListeners.add(cb);
    this.ensureSse();
    return () => {
      this.aiListeners.delete(cb);
      this.teardownSseIfUnused();
    };
  }

  public onFocusRequested(
    cb: (payload: { step?: StageTabId; focus_id?: string; play_range?: [number, number] }) => void
  ): () => void {
    this.focusListeners.add(cb);
    this.ensureSse();
    return () => {
      this.focusListeners.delete(cb);
      this.teardownSseIfUnused();
    };
  }

  private async refreshAndNotify(): Promise<void> {
    const snap = await this.fetchState();
    this.emitSnapshot(snap);
  }

  private emitSnapshot(snap: StudioSnapshot): void {
    this.lastSnapshot = snap;
    for (const cb of this.stateListeners) {
      cb(snap);
    }
  }

  private emitAiStatus(status: AiStatus): void {
    for (const cb of this.aiListeners) {
      cb(status);
    }
  }

  private emitSetupProgress(status: SetupStatus): void {
    for (const cb of this.setupListeners) {
      cb(status);
    }
  }

  private ensureSse(): void {
    if (typeof window === "undefined" || typeof EventSource === "undefined") {
      return;
    }
    if (this.eventSource) {
      return;
    }

    const url = this.withTokenQuery("/api/events");
    const es = new EventSource(url);
    this.eventSource = es;

    es.addEventListener("state_changed", (ev) => {
      try {
        const parsed = JSON.parse((ev as MessageEvent<string>).data) as StudioSnapshot;
        if (parsed && typeof parsed === "object" && "project" in parsed) {
          parsed.connected = true;
          this.emitSnapshot(parsed);
          return;
        }
      } catch {
        // Fall through to full state fetch
      }
      void this.refreshAndNotify();
    });

    es.addEventListener("ai_status", (ev) => {
      try {
        const status = JSON.parse((ev as MessageEvent<string>).data) as AiStatus;
        this.emitAiStatus(status);
      } catch {
        // ignore malformed status
      }
    });

    es.addEventListener("job_progress", () => {
      void this.refreshAndNotify();
    });

    es.addEventListener("setup_progress", (ev) => {
      try {
        const status = JSON.parse((ev as MessageEvent<string>).data) as SetupStatus;
        this.emitSetupProgress(status);
      } catch {
        // ignore malformed setup payload
      }
    });

    es.addEventListener("focus", (ev) => {
      try {
        const payload = JSON.parse((ev as MessageEvent<string>).data) as {
          step?: StageTabId;
          focus_id?: string;
          play_range?: [number, number];
        };
        for (const cb of this.focusListeners) {
          cb(payload);
        }
      } catch {
        // ignore
      }
    });

    es.onerror = () => {
      if (this.eventSource) {
        this.eventSource.close();
        this.eventSource = null;
      }
      if (
        this.reconnectTimer === null &&
        (this.stateListeners.size > 0 || this.aiListeners.size > 0 || this.setupListeners.size > 0)
      ) {
        this.reconnectTimer = window.setTimeout(() => {
          this.reconnectTimer = null;
          this.ensureSse();
        }, 3000);
      }
    };
  }

  private teardownSseIfUnused(): void {
    if (
      this.stateListeners.size === 0 &&
      this.aiListeners.size === 0 &&
      this.focusListeners.size === 0 &&
      this.setupListeners.size === 0
    ) {
      if (this.reconnectTimer !== null) {
        window.clearTimeout(this.reconnectTimer);
        this.reconnectTimer = null;
      }
      if (this.eventSource) {
        this.eventSource.close();
        this.eventSource = null;
      }
    }
  }
}

export function formatMs(ms: number): string {
  const safe = Math.max(0, Math.round(ms));
  const totalSec = safe / 1000;
  const mins = Math.floor(totalSec / 60);
  const secs = (totalSec % 60).toFixed(1).padStart(4, "0");
  return mins > 0 ? `${mins}:${secs}` : `${totalSec.toFixed(1)}s`;
}

export function extractToolMessage(res: ToolResult): string {
  if (res.message) return res.message;
  const firstText = res.content?.find((c) => c.text)?.text;
  if (firstText) return firstText;
  return res.isError ? "操作失敗" : "已完成";
}
