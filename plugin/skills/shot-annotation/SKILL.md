---
name: shot-annotation
description: Candidate-only visual annotation protocol using English stable taxonomy IDs from taxonomies/ai-story.yaml.
---

# Shot Annotation (`shot-annotation`)

1. **Candidate-only lazy annotation**: inspect contact sheets from `get_untagged_shots(batch=12)` or `inspect_frames(shot_id, n=4)` for candidate shots rather than scanning the entire film upfront.
2. **Use English stable taxonomy IDs ONLY** (per `taxonomies/ai-story.yaml`):
   - `framing`: `extreme_closeup | closeup | medium | wide | scenery | pov`
   - `subject`: `single | two_person | group | object | environment`
   - `emotion`: `horror | tense | sad | warm | funny | calm`
   - `motion`: `static | push | pan | action`
   - `layout_difficulty`: `centered | off_center | two_split | wide_scene`
   - `style`: `anime | photoreal | other`
3. **Write concise Traditional Chinese description**: one clear sentence describing subject, action, and lighting/mood for human & semantic search.
4. **Provide normalized subject boxes**: `[x, y, w, h]` in `[0..1]` coordinates excluding the bottom burned-in subtitle strip (`y >= 0.78`) and corner logo.
5. **Save via `write_shot_annotations`**: persist validated tags, descriptions, and subject boxes back to `index/shots.sqlite`.
