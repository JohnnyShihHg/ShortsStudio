import type { CliRuntimeInfo, SetupPackageStatus, SetupStatus } from "../bridge/types";

interface SetupPanelProps {
  open: boolean;
  setupStatus: SetupStatus | null;
  cliRuntimes?: CliRuntimeInfo[];
  onClose: () => void;
  onInstall: (packages?: string[]) => Promise<void>;
  onRecheck: () => Promise<void>;
}

function statusText(pkg: SetupPackageStatus): string {
  switch (pkg.status) {
    case "ready":
      return "已就緒";
    case "downloading":
      return pkg.message || `下載中 ${pkg.progress}%`;
    case "extracting":
      return pkg.message || "解壓中";
    case "queued":
      return "等待安裝";
    case "error":
      return "安裝失敗";
    default:
      return "待安裝";
  }
}

export function SetupPanel({
  open,
  setupStatus,
  cliRuntimes,
  onClose,
  onInstall,
  onRecheck,
}: SetupPanelProps) {
  if (!open) {
    return null;
  }

  const packages = setupStatus?.packages || [];
  const installing = Boolean(setupStatus?.installing);
  const ready = Boolean(setupStatus?.ready);
  const overall = setupStatus?.overall_progress ?? 0;

  return (
    <div className="modal-overlay" role="dialog" aria-modal="true" aria-label="環境套件安裝">
      <div className="modal-sheet setup-sheet">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
          <div>
            <div className="kicker">RUNTIME SETUP</div>
            <h2 className="display-title" style={{ fontSize: "24px", marginTop: "4px" }}>
              環境套件狀態
            </h2>
          </div>
          <button type="button" className="btn-text" onClick={onClose}>
            關閉
          </button>
        </div>

        <div className="setup-overall">
          <div className="setup-overall-head">
            <span>
              {ready
                ? "所有必要執行套件皆已就緒"
                : installing
                  ? `正在自動安裝缺少的套件… ${overall}%`
                  : `尚有 ${setupStatus?.missing_required?.length ?? 0} 項必要套件待安裝`}
            </span>
            <span className="mono">{overall}%</span>
          </div>
          <div className="setup-progress-track">
            <div
              className={`setup-progress-fill ${ready ? "ready" : ""}`}
              style={{ width: `${Math.max(0, Math.min(100, overall))}%` }}
            />
          </div>
        </div>

        <div className="setup-package-list">
          {packages.length === 0 ? (
            <div style={{ color: "var(--muted)", padding: "12px 0", fontSize: "13px" }}>
              尚未取得環境檢查資料，請點選「重新檢查」。
            </div>
          ) : (
            packages.map((pkg) => (
              <div key={pkg.id} className="setup-package-row">
                <div className="setup-package-top">
                  <span className="setup-package-name">
                    {pkg.label}
                    <span className="mono setup-package-size">~{pkg.approx_mb} MB</span>
                  </span>
                  <span
                    className={`setup-package-state ${
                      pkg.status === "ready"
                        ? "is-ready"
                        : pkg.status === "error"
                          ? "is-error"
                          : pkg.status === "downloading" || pkg.status === "extracting"
                            ? "is-busy"
                            : ""
                    }`}
                  >
                    {statusText(pkg)}
                  </span>
                </div>
                <div className="setup-progress-track thin">
                  <div
                    className={`setup-progress-fill ${
                      pkg.status === "ready"
                        ? "ready"
                        : pkg.status === "error"
                          ? "error"
                          : ""
                    }`}
                    style={{ width: `${Math.max(0, Math.min(100, pkg.progress))}%` }}
                  />
                </div>
                {pkg.error && <div className="setup-package-error">{pkg.error}</div>}
              </div>
            ))
          )}
        </div>

        <div className="setup-cli-section">
          <div className="kicker" style={{ marginBottom: "8px" }}>
            AI CLI（選配，未安裝仍可純手動操作）
          </div>
          <div className="setup-cli-list">
            {(cliRuntimes && cliRuntimes.length > 0
              ? cliRuntimes
              : [
                  { name: "claude", available: false },
                  { name: "codex", available: false },
                  { name: "gemini", available: false },
                ]
            ).map((cli) => (
              <span
                key={cli.name}
                className={`setup-cli-chip ${cli.available ? "is-ready" : ""}`}
              >
                <span className="mono">{cli.name}</span>
                <span>{cli.available ? "已偵測" : "未安裝"}</span>
              </span>
            ))}
          </div>
        </div>

        <div style={{ display: "flex", justifyContent: "flex-end", gap: "12px", marginTop: "22px" }}>
          <button type="button" className="btn-verb" onClick={() => void onRecheck()} disabled={installing}>
            重新檢查
          </button>
          {!ready && (
            <button
              type="button"
              className="btn-solid"
              onClick={() => void onInstall()}
              disabled={installing}
            >
              {installing ? "安裝中…" : "安裝缺少套件"}
            </button>
          )}
          <button type="button" className={ready ? "btn-solid" : "btn-verb"} onClick={onClose}>
            {ready ? "開始使用" : "稍後處理"}
          </button>
        </div>
      </div>
    </div>
  );
}
