---
name: rainnexus
description: Optional RainNexus image and H3 video generation.
---

# RainNexus

Read this before using a RainNexus tool. Follow the selected production pipeline and its stage director. Development connectivity checks may use short synthetic inputs with the user's existing authorization.

## Credentials and prices

Set `RAINNEXUS_MODEL_API_KEY` in the local environment.

No account tariff is assumed. `estimate_cost` raises `PriceQuoteRequired` unless the user supplies a verified `quoted_cost_usd` for this request; `cost_usd=None` is unknown, not free. Usage fields are not currency. On HTTP 402 stop all subsequent paid calls in the run and inform the user. Do not retry creation, change providers, or submit a new task to bypass the error.

## Tools and capability boundaries

| Tool | Input / output | Limits |
|---|---|---|
| `rainnexus_image` | prompt, optional `images` with local files in `<Picture 1>` order | `qwen-image-2.1` default, 1k/2k with optional rgba for PNG/WebP. `minimaxh3-image-tela` up to 4k. Both take up to 16 images. `moss-image` accepts text and negative_prompt, 1k PNG only |
| `rainnexus_h3` | prompt, optional image_path and last_image_path | Landscape MP4 with native sound, 480p/720p 1–15s, 1080p 1–8s |

All tools require an explicit `output_path` under the active project. New synthesis uses the user's approved text and voice. Voice cloning needs authorized reference audio. Native CosyVoice/VoxCPM PCM is wrapped as mono signed 16-bit WAV at 24/48 kHz respectively. OmniVoice native cloning returns WAV directly. Do not normalize speaker identity across transcription files or invent word timestamps.

## Async recovery

Image and H3 write `<output_path>.rainnexus.json` before creating the job, then save the received task ID before polling. Re-running with the same inputs/output resumes the job; alternatively pass `task_id` with `output_path`. If creation timed out before receiving an ID, inspect the console and recover that ID. Never delete a submission-intent sidecar merely to retry an unknown paid request. A changed request needs a new output path. A failed or expired task is not automatically regenerated.

H3 uses Idempotency-Key; supply a stable `idempotency_key` for explicit recovery across output paths. Its download links expire after about 60 minutes; image and Seedance links expire after about 24 hours. Tools download immediately without forwarding credentials to asset hosts. Polling lasts up to 45 minutes, with at least 3 seconds between calls.


A transport error can occur after the provider accepted a paid request. No creation retry is automatic, including HTTP 429. Synchronous TTS/transcription/text calls have no job recovery contract; check billing before retrying after an ambiguous timeout.

[RainNexus API documentation](https://nexus.raindroprule.com/documents)
