---
name: story-narration
description: Short-form AI story narration guidelines for both condense_original (Mode A) and rewrite_narration (Mode B).
---

# Story Narration Craft (`story-narration`)

## Dual Modes (45–180s, EP2 Split)

- **Mode A (`condense_original` 原片精華濃縮)**:
  - Extract dramatic dialogue and OS lines directly from `script.v1` + `lines.json` with accurate `source_span` (`asset_id`, `start_ms`, `end_ms`).
  - Keep original speaker rhythm; no external TTS needed.
- **Mode B (`rewrite_narration` 重寫／混編旁白)**:
  - Write gripping first-person or suspenseful third-person narration (or blend original lines with fresh narration).
  - Format short subtitle lines (4–9 Traditional Chinese characters per line, ~22–28 lines for 45–60s).
  - When exporting for MiniMax TTS (`export_narration_text(mode="tts_paragraphs")`), join lines within each beat with natural Chinese punctuation (`，。！？`) so speech flows naturally.

## Narrative Arc & Duration Guardrails

1. **Target window**: default `45–60s` (`target_ms=55000`), hard cap `180s` (`max_ms=180000`). If material exceeds 180s, recommend an EP1 / EP2 split (`split_suggestion`).
2. **Cold hook (`hook`)**: open immediately with a question, anomaly, or chilling detail—never slow exposition.
3. **Escalation (`setup` → `rising` → `twist`)**: raise stakes clearly in 3–5 beats.
4. **Cliffhanger (`cliffhanger`)**: stop on peak tension or unanswered mystery. **NEVER reveal the ending resolution or final twist spoiler.**
5. **Reference historical examples**: consult `get_preferences(scope="narration")` for the creator's preferred phrasing before proposing drafts.
