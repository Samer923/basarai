# What does one video clip cost?

Research for #20 (map #18). Checked on 2026-12-22 against the official OpenAI and Google pricing, model and deprecation pages. Every figure below comes from a page linked in **Sources**. Prices are USD, before tax.

## Gist

There is one video model a Basar user can reach with their own key today: **Gemini Omni 1.2 Flash** (`gemini-omni-1.2-flash`) on the Gemini API, paid tier only. It costs **about $0.07 per second at 720p**, so **about $0.56 for an 8 s clip and $0.70 for the default 10 s clip**. Resolution moves the price from about $0.02/s (360p) to about $0.21/s (4K). OpenAI has had no video API since Sora 2 shut down on 2026-09-24. Every Veo model on the Gemini API is shut down too.

## Which models are reachable with a Provider Key

| Model | Key | Status on 2026-12-22 | Usable by Basar? |
| --- | --- | --- | --- |
| `gemini-omni-1.2-flash` | Gemini API | Stable, released 2026-11-05, no shutdown date announced [G3] | **Yes** (paid tier only) |
| `gemini-omni-1.1-flash` | Gemini API | Deprecated. Since 2026-12-10, requests route to 1.2 Flash and are billed at 1.2 Flash rates [G3][G4] | No, use 1.2 |
| `gemini-omni-flash-preview` | Gemini API | Shut down 2026-10-22 [G3] | No |
| `veo-3.1-generate-preview`, `veo-3.1-fast-generate-preview`, `veo-3.1-lite-generate-preview` | Gemini API | Shut down 2026-10-22; replacement is `gemini-omni-1.2-flash` [G3] | No |
| `veo-3.0-*`, `veo-2.0-*` | Gemini API | Shut down 2025-11-12 or 2026-06-30 [G3] | No |
| `genie-4` | Gemini API | Available, paid only. It streams an interactive, steerable "world" session; it does not return a single clip. About $0.10/s, billed until `complete()` is called [G1] | No, it is not a clip model |
| `veo-3.1-generate-001` / `-fast-` / `-lite-` | Google Cloud (Gemini Enterprise Agent Platform, formerly Vertex) | GA (Lite is Preview), but **pay-as-you-go: not supported**. It is only offered as Provisioned Throughput or Fixed quota, in `us-central1` [G5] | No, a Gemini API key cannot reach it and it has no per-request billing |
| `sora-2`, `sora-2-pro` and snapshots, plus the Videos API | OpenAI | Deprecation announced 2026-03-24, **shut down 2026-09-24**, "No one-to-one replacement" [O2][O3] | No |

The current OpenAI pricing page lists no video generation model at all, only image, audio and video *understanding* [O1]. **An OpenAI Provider Key cannot make videos.** This matches the GLOSSARY ("Gemini (images and videos)").

## Gemini Omni 1.2 Flash: how it is priced

Source: [G1] and [G2] (same table on both pages).

| | Free tier | Paid tier, per 1M tokens |
| --- | --- | --- |
| Input (text, image, video) | Not available | $1.50 |
| Output, including thinking tokens | Not available | $9.00 text, **$12.00 video** |

Google converts video tokens to seconds: **5,792 tokens per second of 720p video**. That is "approximately $0.07 per second (~$0.70 for a 10s clip, ~$1.04 for a 15s clip)". The other resolutions are 1,931 tokens/s for 360p, 8,688 tokens/s for 1080p (upsampled) and 17,376 tokens/s for 4K (upsampled) [G1].

### Price per second and per clip

Computed as tokens/s × $12 / 1M. This is the video-output part only (see "What is not knowable up front" below).

| Resolution | Tokens/s | $/s | 4 s | 6 s | 8 s | 10 s (default) | 15 s (max) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 360p | 1,931 | 0.0232 | 0.09 | 0.14 | 0.19 | 0.23 | 0.35 |
| **720p (default)** | 5,792 | **0.0695** | 0.28 | 0.42 | **0.56** | **0.70** | 1.04 |
| 1080p (upscaled) | 8,688 | 0.1043 | 0.42 | 0.63 | 0.83 | 1.04 | 1.56 |
| 4K (upscaled) | 17,376 | 0.2085 | 0.83 | 1.25 | 1.67 | 2.09 | 3.13 |

### Request settings that matter for the estimate

From the Omni guide [G4]:

- **Duration**: `response_format.duration`, any whole second from 3 to 15 s. **If you leave it out, the clip is 10 s.** When the duration is set, it overrides any length mentioned in the prompt, and more than 15 s is an invalid-argument error. First-and-last-frame interpolation allows only 3–10 s.
- **Resolution**: `response_format.resolution` is `360p`, `720p` (default), `1080p` or `4k`. 1080p and 4K are upscaled.
- **Aspect ratio**: 16:9 (default) or 9:16. The pricing page states its token rates per resolution and does not mention aspect ratio [G1].
- **Audio**: Omni always makes "synchronized video and native audio". The guide shows no way to turn audio off, and the price has no separate audio line. **With or without audio costs the same, because there is no "without".** Basar would strip the audio itself (for example with ffmpeg) if a Platform Preset needs silence.
- Output is one clip per request.

### Free tier

**None for video.** Omni's Free Tier column is "Not available" [G1]. To be on a paid tier, the user must link a billing account and, on Prepay, buy at least about $5 of credits (Tier 1) [G6]. This is why the GLOSSARY says only a paid-plan Gemini key can make videos. Google AI Studio usage is free in the AI Studio UI [G1], but that does not cover API calls with a key.

## How the user's bill works (Gemini API)

From [G6]:

- Billing runs on tokens: input, output and cached input tokens, plus how long cache storage lasts. There is no per-clip fee.
- **Prepay** (the default for new accounts): the user buys credits, and usage is drawn from the balance "within minutes". At $0 every key in the account fails with **HTTP 402 Payment Required** until more credits are added. Credits expire after 12 months and are non-refundable. A single purchase can be at most $5,000.
- **Postpay**: billed through Cloud Billing.
- **Monthly spend caps** by tier: Tier 1 $250, Tier 2 $2,000, Tier 3 $20,000–$100,000+. Users can also set a project-level cap themselves (experimental; it lags about 10 minutes, so overages are possible).
- The cost graphs in AI Studio can take up to 24 hours to update. Basar should not promise that "your bill will show this now".

Basar consequence: a 402 from Gemini means "out of credits", not "bad key". It should be surfaced differently from a 401/403.

## Is the cost fully knowable before the request?

**Almost, but not exactly.** Duration and resolution, which Basar sets, fix the video-output tokens. That part dominates the price and is deterministic. Two small parts are not known in advance:

1. **Thinking tokens.** Omni's output price "includ[es] thinking tokens" at $9.00/1M, and the REST response contains a `thought` step [G1][G4]. Their count is not knowable beforehand. Per 1,000 thinking tokens it is $0.009, which is noise next to the $0.56–$0.70 for the video.
2. **Input tokens.** These are the prompt text and, for a video made from a Start Image, the image. They are charged at $1.50/1M [G1]. A prompt of a few hundred tokens plus one image comes to fractions of a cent.

So the Cost Estimate can be **duration × $/s for the chosen resolution**, labelled "about" or "≈". A small margin (a few percent, or a flat +$0.01) covers thinking and input tokens. Basar could also read the real token usage from the response afterwards, if the Interactions API returns it. The guide we read does not show a usage field, so this needs checking in the prototype or sample-clip ticket.

**Basar must always send `duration` explicitly.** When `duration` is set, it wins over any length named in the prompt. When it is not set, the default is 10 s, and the guide does not say whether a length named in the prompt then changes it. Either way the estimate could be wrong.

## Failed and blocked requests

Gemini API billing rules [G6], which apply to Omni like any Gemini model:

| How the request ends | Input tokens | Output + thinking tokens |
| --- | --- | --- |
| HTTP 4xx / 5xx error (still counts against quota) | Not billed | Not billed |
| HTTP 200, prompt blocked (`blockReason`, no output) | Not billed | Not billed |
| HTTP 200, `finishReason: SAFETY` | **Billed** | Not billed (or only chunks already streamed) |
| HTTP 200, other non-standard `finishReason` (unary) | Not billed | Not billed |
| Stream cancelled after chunks | May be billed | Billed up to the last delivered chunk |

So a clip that fails or is blocked costs the user **at most the input tokens (fractions of a cent)**, never the video. Omni runs safety filters on both the prompt and the generated video [G4]. A video rejected after generation falls under the `SAFETY` row: input billed, output not. Basar should use unary, non-streamed requests (the guide's recommended fast path is `stream=false` [G4]), so the "partial stream" rows do not apply.

## Comparison table

| Provider / model | Reachable with Provider Key | $/s (720p) | 8 s clip @720p | 10 s clip @720p | Resolutions | Lengths | Audio | Free tier | Failed request |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **Gemini Omni 1.2 Flash** | Gemini, paid | ≈ $0.070 | ≈ $0.56 | ≈ $0.70 | 360p ($0.023/s), 720p, 1080p ($0.104/s), 4K ($0.209/s) | 3–15 s, default 10 s | Always on, no extra charge | None | Video not billed; input billed only on `SAFETY` |
| Genie 4 | Gemini, paid | ≈ $0.10 (24 fps, 16:9 stream) | n/a (session) | n/a | 16:9 only | Open session | Bundled | None | n/a (not a clip model) |
| Veo 3.x / 2.0 (Gemini API) | — | — | — | — | — | — | — | — | Shut down ≤ 2026-10-22 |
| Veo 3.1 GA (Google Cloud) | No (no pay-as-you-go) | — | — | — | — | 4/6/8 s | — | — | Provisioned/fixed quota only |
| Sora 2 / 2 Pro (OpenAI) | — | — | — | — | — | — | — | — | Shut down 2026-09-24 |

## What this means for the map

- "Which video models?": in practice there is only one choice today, `gemini-omni-1.2-flash`. OpenAI keys are images-only.
- "How is cost shown and guarded?": the estimate is a lookup of $/s by resolution × duration, plus a small margin for thinking and input tokens. Always send `duration`. Treat 402 as "out of Gemini credits".
- The sample-clip ticket should check: (a) whether the response returns token usage, (b) the typical thinking-token count, and (c) whether 9:16 costs the same as 16:9.
- Prices are token-based and Google has changed models twice in 2026 (Veo → Omni preview → 1.1 → 1.2). Keep the $/s table in one place, such as config, so it is easy to update.

## Sources

- [G1] Gemini Developer API pricing, "Gemini Omni 1.2 Flash" and "Genie 4" sections and Notes: https://aistudio.google.com/docs/pricing (also at https://ai.google.dev/gemini-api/docs/pricing)
- [G2] Gemini Omni Flash model page (limits, versions, pricing): https://aistudio.google.com/docs/models/gemini-omni-flash
- [G3] Gemini deprecations, "Veo models", "Gemini Omni Flash models" and "Genie models": https://aistudio.google.com/docs/deprecations
- [G4] Generate and edit videos with Gemini Omni Flash (duration, resolution, aspect ratio, audio, limitations, technical details): https://aistudio.google.com/docs/omni
- [G5] Veo 3.1 on Gemini Enterprise Agent Platform (consumption options, lengths): https://docs.cloud.google.com/gemini/platform/models/veo/3-1-generate
- [G6] Gemini API Billing (tiers, Prepay, spend caps, processing times, "Am I charged for failed, blocked, or canceled requests?"): https://aistudio.google.com/docs/billing
- [O1] OpenAI API pricing (no video generation models listed): https://developers.openai.com/api/docs/pricing
- [O2] OpenAI deprecations, Sora 2 models and Videos API (notice 2026-03-24): https://developers.openai.com/api/docs/deprecations
- [O3] OpenAI "Video generation with Sora" guide (shutdown banner: shut down 2026-09-24): https://developers.openai.com/api/docs/guides/video-generation
