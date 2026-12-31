# P0-02 技術驗證：官方 CLI 執行期連本機 MCP ＋ 雙緩衝多段影音同步預覽 ＋ 獨立桌面啟動器

- 日期：2026-12-31
- 狀態：done（TDD 5/5 通過）
- 產出：
  - `spikes/desktop-cli-preview/{__init__.py,server_spike.py,cli_probe.py,mock_cli.py,launcher_probe.py,ShortsStudioPrototype.cs,preview.html}`
  - `engine/tests/test_p002_spike.py`

## 1. 本機環境實測探針（2026-12-31）

| 項目 | 實測結果 | 路徑／版本 | 對 P1 架構影響 |
|---|---|---|---|
| `claude` CLI | `NOT_FOUND` | — | 須降級回 `manual_deterministic`，絕不阻塞手動／確定性流程 |
| `codex` CLI | `NOT_FOUND` | — | 同上 |
| `gemini` CLI | `NOT_FOUND` | — | 同上 |
| `cargo` / `cl` (MSVC) | `NOT_FOUND` | — | 開發機無法建置 Rust/Tauri v2，改以 .NET 4 `csc.exe` 建置原生桌面啟動器 |
| `.NET Framework 4 csc.exe` | **FOUND** | `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe` | 內建於所有 Windows 10/11，零額外編譯器依賴，可直接產出 `/target:winexe` |
| `msedge.exe` | **FOUND** | `C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe` | 支援 `--app=<url>` 與獨立 `--user-data-dir` 無網址列桌面視窗模式 |
| Edge WebView2 Runtime | **FOUND** | `159.0.4402.78` (`C:\Program Files (x86)\Microsoft\EdgeWebView\Application`) | 系統原生具備，未來亦可升級嵌入式 WebView2 或 Tauri v2 |

## 2. 本機 HTTP (`206 Partial Content`) ＋ 最小 `ToolRegistry` ＋ MCP `stdio` 雙接頭驗證

- **Port 交握協定**：`server_spike.py serve --port 0 --token <tok>` 綁定 `127.0.0.1` 隨機埠後，第一時間於 stdout 輸出單行 UTF-8 JSON `{"status":"ready","port":<int>,"pid":<int>}` 並 `flush()`，避免啟動器猜埠。
- **Token 驗證**：所有 `/api/*`、`/media/*` 與 `/` 靜態頁面皆驗證 `X-Studio-Token` 標頭或 `?token=` Query 參數（供 `<video>`/`EventSource` 使用），缺漏或錯誤回傳 `401 Unauthorized`。
- **HTTP `206 Partial Content` 串流**：以 `engine/tests/fixtures/generated/master_16x9.mp4` 實測：
  - `Range: bytes=0-1023`、`bytes=4096-8191` 與開放尾段 `bytes=<N>-` 皆回傳 `206`，帶 `Accept-Ranges: bytes`、`Content-Range` 與精確位元組切片。
  - 超界範圍正確回傳 `416 Range Not Satisfiable`（`Content-Range: bytes */<total>`）。
- **MCP `stdio` 與 HTTP 單一寫入（避免 `.lock`／SSE 腦裂）**：
  - `server_spike.py --mcp` 同時支援「Standalone 本機模式」與「Proxy 模式」（當環境變數 `SHORTS_STUDIO_ENGINE_URL` 與 `SHORTS_STUDIO_TOKEN` 存在時，將 `tools/list` 與 `tools/call` 轉發至運行中的 `serve` 實例並帶 `X-Studio-Actor: ai`）。
  - 實測透過 MCP `stdio` 修改 `L1`/`L2` 後，HTTP `POST /api/tools/get_state` 即時讀到相同狀態；且 `locked == True` 時 HTTP（`423`）與 MCP（`isError: true, error_code: "LOCKED"`）皆一致阻擋 `ai` 寫入。

### 驗證抓到的 Windows 環境坑點（P1 必避）

1. **`HTTP_PROXY` 劫持本機 `127.0.0.1`**：沙盒或公司內網環境若設有 `HTTP_PROXY` / `HTTPS_PROXY`，Python `urllib.request.urlopen()` 會將 `127.0.0.1` 導向代理而回 `400`。P1 的 `mcp -> http` 代理與測試客戶端必須顯式使用 `urllib.request.build_opener(urllib.request.ProxyHandler({}))`。
2. **`uv` `.venv\Scripts\python.exe` 雙層行程**：Windows 下透過 `.venv\Scripts\python.exe` 啟動時，`ready.pid` 為子 Python 解譯器 PID，而非外層 shim PID；啟動器使用 Win32 Job Object 時因預設繼承子行程，關閉 Job Object 可一併回收外層 shim 與內層引擎。
3. **`.NET Framework 4` `Encoding.UTF8` 預設含 BOM**：C# 寫入 JSON 交換檔須明確使用 `new UTF8Encoding(false)`，避免 Python `json.loads` 遭遇 `\ufeff`。

## 3. 官方 CLI 探針與優雅降級

- `cli_probe.py` 透過 `shutil.which` 偵測 `claude`、`codex`、`gemini`。
- 未安裝或未登入時回傳結構化狀態 `{available: false, reason: "NOT_FOUND", fallback_mode: "manual_deterministic"}`，**不拋出例外、不阻塞任何確定性流程**（模式 A 原片濃縮、模式 B 對齊、`build_timeline`、剪映草稿匯出與 9:16 成片渲染皆可 100% 離線手動完成）。
- 以 `mock_cli.py` 驗證無頭 CLI 子行程透過 `SHORTS_STUDIO_ENGINE_URL` + `SHORTS_STUDIO_TOKEN` 驅動 `server_spike.py --mcp` 成功完成狀態更新。

## 4. 免安裝桌面啟動器可行性（Win32 Job Object ＋ Edge `--app`）

- `ShortsStudioPrototype.cs` 以 `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe /target:winexe` 編譯成功（無任何 MSVC／Rust 依賴，且完全獨立於 `engine/` 之外）。
- 實測流程：
  1. 建立 `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` Win32 Job Object，將 `CreateNoWindow = true` 的引擎 sidecar 納入控管。
  2. 讀取 stdout `ready` JSON 取得動態埠號，輪詢 `/api/health`（`200`）並驗證 `/media/master` Range `206`。
  3. 隔離 `--user-data-dir` 啟動 `msedge.exe --app=http://127.0.0.1:<port>/?token=<tok>`（防止 Edge 將視窗委派給既有瀏覽器行程而提早退出），結束時呼叫 `/api/shutdown` 並關閉 Job Object，`psutil.pid_exists(sidecar_pid)` 確認零殘留孤兒行程。
- **P1-05 實作建議**：正式 `desktop/ShortsStudioLauncher.cs` 需再補上「若 Edge `--app` 因使用者手動整合視窗仍提早返回時，改以監控 `/api/health` 活躍 SSE 連線心跳維持引擎生命週期」的雙重防線。

## 5. 雙 `<video>` 緩衝 ＋ Web Audio 主時鐘 ＋ 低解析 `<canvas>` 模糊原型

- `spikes/desktop-cli-preview/preview.html` 實作：
  - **雙 `<video>` 交替預載**（`#video-a` / `#video-b`）：主層播放時背景緩衝層預先 `currentTime` 定位下一段 `inMs`，切換時以 `opacity` 與 `z-index` 交替消除黑屏。
  - **Web Audio API 主時鐘**：以 `AudioContext.currentTime` 驅動時間軸推進與跨段切鏡。
  - **低解析 `<canvas>` 模糊模擬**：`#bg-blur-canvas`（`90×160`）模擬 `fit_blur` 半放大補底背景，`#sub-blur-canvas`（`160×32`）裁切原片底部 `0.80..0.92` 區域並以低解析模糊繪製遮罩。
  - **硬體紅線自檢**：全文掃描確認 **0 處** CSS 濾鏡層語法（嚴禁於 `<video>` 上層疊加動態視窗模糊），可直接作為 `P1-11` 粗剪預覽元件雛形。
