import { useState } from "react";
import type { AiStatus, ContextItem, StageTabId } from "../bridge/types";

interface DirectorBarProps {
  activeStep: StageTabId;
  selectedId?: string | null;
  aiStatus?: AiStatus;
  logs: string[];
  onSendPrompt: (text: string, context: ContextItem[]) => Promise<void>;
}

export function DirectorBar({
  activeStep,
  selectedId,
  aiStatus,
  logs,
  onSendPrompt,
}: DirectorBarProps) {
  const [text, setText] = useState("");
  const [showLog, setShowLog] = useState(false);

  const isRunning = aiStatus?.state === "running";
  const isUnavailable = aiStatus?.state === "unavailable";

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = text.trim();
    if (!trimmed || isRunning) {
      return;
    }
    const ctx: ContextItem[] = [
      { kind: "step", id: activeStep },
      ...(selectedId ? [{ kind: "selection", id: selectedId }] : []),
    ];
    setText("");
    await onSendPrompt(trimmed, ctx);
  }

  return (
    <>
      {showLog && logs.length > 0 && (
        <div className="log-drawer" aria-live="polite">
          {logs.slice(-12).map((line, idx) => (
            <div key={idx}>{line}</div>
          ))}
        </div>
      )}
      <form className="director-bar" onSubmit={handleSubmit}>
        <span className="kicker" style={{ whiteSpace: "nowrap" }}>
          副導指令
        </span>
        <input
          className="director-input"
          type="text"
          value={text}
          onChange={(e) => setText(e.target.value)}
          disabled={isRunning}
          placeholder={
            isUnavailable
              ? "對這一顆說點什麼……（目前未連線副導 CLI，仍可純手動完成全部剪輯）"
              : "對這一顆說點什麼……（Enter 送出）"
          }
        />
        {isRunning && (
          <span className="director-busy">
            {aiStatus?.summary || "副導正在看劇本／挑畫面…"}
          </span>
        )}
        <button type="submit" className="btn-verb" disabled={isRunning || !text.trim()}>
          送出
        </button>
        {logs.length > 0 && (
          <button
            type="button"
            className="btn-text"
            onClick={() => setShowLog((prev) => !prev)}
          >
            {showLog ? "收起紀錄" : `紀錄 (${logs.length})`}
          </button>
        )}
      </form>
    </>
  );
}
