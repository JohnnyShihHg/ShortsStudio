import { useState } from "react";

interface NewEpisodeModalProps {
  open: boolean;
  busy: boolean;
  error?: string | null;
  onClose: () => void;
  onCreate: (args: { master_path: string; script_docx_path?: string; title?: string }) => Promise<void>;
}

export function NewEpisodeModal({
  open,
  busy,
  error,
  onClose,
  onCreate,
}: NewEpisodeModalProps) {
  const [masterPath, setMasterPath] = useState("");
  const [docxPath, setDocxPath] = useState("");
  const [title, setTitle] = useState("");

  if (!open) {
    return null;
  }

  const hasLogoSuffix = /-logo\.(mp4|mov|mxf)$/i.test(masterPath.trim());

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!masterPath.trim() || busy) {
      return;
    }
    await onCreate({
      master_path: masterPath.trim(),
      script_docx_path: docxPath.trim() || undefined,
      title: title.trim() || undefined,
    });
  }

  return (
    <div className="modal-overlay" role="dialog" aria-modal="true" aria-label="開新的一集">
      <div className="modal-sheet">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
          <h2 className="display-title" style={{ fontSize: "24px" }}>
            開新的一集
          </h2>
          <button type="button" className="btn-text" onClick={onClose} disabled={busy}>
            關閉
          </button>
        </div>

        <form onSubmit={handleSubmit}>
          <div className="field-group">
            <label className="field-label" htmlFor="new-master-path">
              長片母帶路徑（自動優先搜尋無台標版與同集劇本）
            </label>
            <input
              id="new-master-path"
              className="underline-input"
              type="text"
              value={masterPath}
              onChange={(e) => setMasterPath(e.target.value)}
              placeholder="例：\\10.3.19.234\...\三國暗影錄AI.mp4 或本機路徑"
              required
              autoFocus
            />
            {hasLogoSuffix && (
              <span style={{ fontSize: "12px", color: "var(--gold)" }}>
                偵測到 -LOGO 檔名：建案時會優先檢查同資料夾是否有無台標母帶。
              </span>
            )}
          </div>

          <div className="field-group">
            <label className="field-label" htmlFor="new-docx-path">
              劇本 .docx 路徑（選填，留空將自動於同資料夾與 01 腳本搜尋）
            </label>
            <input
              id="new-docx-path"
              className="underline-input"
              type="text"
              value={docxPath}
              onChange={(e) => setDocxPath(e.target.value)}
              placeholder="留空自動比對"
            />
          </div>

          <div className="field-group">
            <label className="field-label" htmlFor="new-ep-title">
              集數片名（選填，預設取自母帶檔名）
            </label>
            <input
              id="new-ep-title"
              className="underline-input"
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="例：三國暗影錄：萬里歸蜀 Short"
            />
          </div>

          {error && (
            <p style={{ color: "var(--accent)", fontSize: "13px", marginTop: "14px" }}>{error}</p>
          )}

          <div style={{ display: "flex", justifyContent: "flex-end", gap: "12px", marginTop: "24px" }}>
            <button type="button" className="btn-verb" onClick={onClose} disabled={busy}>
              取消
            </button>
            <button type="submit" className="btn-solid" disabled={busy || !masterPath.trim()}>
              {busy ? "建立中…" : "建立專案"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
