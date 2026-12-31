---
name: shot-picking
description: Guidelines for selecting continuous longform segments, handling wide/two-person framing, and raising missing-shot requests.
---

# Shot Picking Craft (`shot-picking`)

1. **Pick continuous longform segments**: each `V1` clip should cover 2–5 narration lines as a continuous span from the master video, preserving original editorial cut rhythm (`crop.mode = "shots"`).
2. **Semantic & visual alignment**: match `picture_hint`, `script_items`, and narration meaning to `shots.sqlite` descriptions and English taxonomy tags (`framing`, `emotion`, `subject`).
3. **Respect framing rules**:
   - Single-subject shots use `layout: "fill"` with clamped `(cx, cy)` so no black bars appear.
   - Wide scenes or two-person split shots use `layout: "fit_blur"` (half-zoom `fit_zoom ≈ 2.0`, never `scale = 1.0`).
4. **Avoid repetition**: do not reuse the same `shot_id` across back-to-back clips unless `locked: true`.
5. **Missing-shot threshold**: if no shot scores `>= 0.25` or covers the beat's visual need, do not force an unrelated shot—create an `AssetRequest` + Missing-Shot Pack (2–3 PNG reference frames + GPT/Gemini `image_prompt` + Google Flow `Veo 3.1-Lite [Lower Priority]` `veo_lite_prompt`).
6. **Subtitle edits vs re-voicing**: fixing subtitle typos uses `update_caption_text` only; never replace timeline video unnecessarily.
