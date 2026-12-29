# RainNexus provider routing

Discover `provider=rainnexus` in the tool registry. Read `.agents/skills/rainnexus/SKILL.md` before execution. Use the corresponding image, video, TTS, analysis or avatar tool within the selected pipeline's asset/review stages. Set `RAINNEXUS_MODEL_API_KEY` for images, enhanced H3, IndexTTS-2.5, Seedance and text. Other voices, avatar and transcription use App credentials.

Use `rainnexus_transcriber` only when segment timing is sufficient. Keep the existing Whisper/word-alignment path for karaoke or word-accurate subtitles. `rainnexus_avatar` needs a source video and authorized audio for lip sync. Pass local files in `images` to Qwen or MiniMax for character references. No documented music service is assumed. Plain text completion is available via `rainnexus_text`; the host Agent remains responsible for orchestration.

All estimates require an account tariff; pass the user-confirmed per-request `quoted_cost_usd` to budget checks. Actual returned `cost_usd` stays unknown until billing is available. HTTP 402 stops paid execution. Preserve job sidecars and resume task IDs after polling timeouts. A compile/test pass does not establish live access to a paid model.
