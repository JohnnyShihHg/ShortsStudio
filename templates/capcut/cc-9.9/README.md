# CapCut Desktop 9.9 (`cc-9.9`) 骨架範本

從歷史剪映草稿（CapCut Desktop 9.2–10.0，`version: 360000`, `new_version: 197.0.0`, `app_id: 359289`, `app_source: "cc"`）抽出的**徹底去識別化**骨架範本。

## 檔案清單

- `draft_content.json`：空軌道與空素材表之主時間軸骨架（已清空 `device_id`、`hard_disk_id`、`mac_address`）。
- `draft_meta_info.json`：草稿中繼資料骨架（含 `__DRAFT_ID__`、`__DRAFT_NAME__`、`__DRAFT_FOLD_PATH__`、`__DRAFT_ROOT_PATH__` 佔位符）。
- `Timelines_project.json`、`timeline_layout.json`：多時間軸索引檔（`main_timeline_id` 與根目錄 `draft_content.json` 的 `id` 同步）。
- `draft_settings.ini`、`draft_virtual_store.json`、`draft_biz_config.json`、`performance_opt_info.json`：伴隨設定檔。
- `snippets.json`：影片／音訊／字幕片段、附加素材、`canvas_blur`、`模糊` 特效（`effect_id: 7399464929830423813`）、`鏡面` 遮罩（`resource_id: 7374021024985125377`）與 `draft_materials` 項目範本。

## 去識別化保證

- 不含任何真實帳號路徑、伺服器 IP、裝置／MAC／磁碟 ID、劇本文字或素材路徑。
- 由 `spikes/capcut/verify_spike.py` 自動稽查禁止字詞。
