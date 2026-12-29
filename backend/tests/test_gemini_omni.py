"""The Omni client against Google's own answers, recorded from real calls (issue #23)."""

import base64
import json

import httpx
import pytest

from app.services.error_mapping import video_error_message
from app.services.providers.base import ProviderError
from app.services.providers.gemini_omni import (
    GeminiOmni,
    InlineImage,
    InputRefusedError,
    video_error,
)

BLOCKED = {"error": {"code": "content_blocked", "message": (
    "Input blocked: Sorry, we can't create videos with real people's names or likenesses. "
    "Please remove the reference and try again."
)}}
FREE_TIER = {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": (
    "Quota exceeded for metric: generate_video_requests, limit: 0. "
    "Free Tier is not supported for this model."
)}}
SPEND_LIMIT = {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": (
    "You exceeded your current spend limit for this project."
)}}


def _client(handler) -> GeminiOmni:
    return GeminiOmni(transport=httpx.MockTransport(handler))


async def _create(omni: GeminiOmni, **extra) -> str:
    return await omni.create(
        api_key="sk-test", model="gemini-omni-1.2-flash", prompt="A latte",
        aspect_ratio="9:16", length_seconds=8, **extra,
    )


@pytest.mark.asyncio
async def test_create_sends_a_background_720p_video_of_the_asked_length_and_returns_its_id():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["key"] = str(request.url), request.headers["x-goog-api-key"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"id": "v1_abc", "status": "in_progress"})

    interaction_id = await _create(_client(handler))

    assert interaction_id == "v1_abc"
    assert seen["url"].endswith("/v1beta/interactions")
    assert seen["key"] == "sk-test"
    body = seen["body"]
    assert (body["background"], body["store"]) == (True, True)
    assert body["response_format"] == {
        "type": "video", "aspect_ratio": "9:16", "resolution": "720p", "duration": "8s",
    }
    assert body["input"] == "A latte"


@pytest.mark.asyncio
async def test_images_go_first_then_the_prompt():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"id": "v1", "status": "in_progress"})

    await _create(
        _client(handler),
        start_image=InlineImage(b"start", "image/png"),
        logo=InlineImage(b"logo", "image/png"),
    )

    kinds = [(part["type"], part.get("data")) for part in seen["body"]["input"]]
    assert kinds == [
        ("image", base64.b64encode(b"start").decode()),
        ("image", base64.b64encode(b"logo").decode()),
        ("text", None),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "body", "code"),
    [
        (400, BLOCKED, "CONTENT_POLICY"),
        (429, FREE_TIER, "VIDEO_NOT_AVAILABLE"),
        (429, SPEND_LIMIT, "RATE_LIMITED"),
        (404, {"error": {"code": 404, "message": "models/gemini-omni-1.2-flash is not found"}}, "MODEL_RETIRED"),
        (401, {"error": {"code": 401, "message": "API key not valid"}}, "INVALID_KEY"),
        (500, {"error": {"code": 500, "message": "internal"}}, "PROVIDER_SERVER_ERROR"),
    ],
)
async def test_each_refusal_of_a_create_maps_to_its_code_and_video_message(status, body, code):
    omni = _client(lambda request: httpx.Response(status, json=body))

    with pytest.raises(ProviderError) as exc:
        await _create(omni)

    assert exc.value.code == code
    assert exc.value.user_message == video_error_message(code)
    assert "sk-test" not in exc.value.user_message


@pytest.mark.asyncio
async def test_a_bad_request_is_an_input_refusal_so_the_logo_can_be_dropped():
    omni = _client(lambda request: httpx.Response(400, json={"error": {"code": "invalid_request", "message": "x"}}))

    with pytest.raises(InputRefusedError) as exc:
        await _create(omni)

    assert exc.value.code == "PROVIDER_CLIENT_ERROR"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"id": "v1", "status": "in_progress"}, "in_progress", None),
        ({"id": "v1", "status": "completed"}, "completed", None),
        ({"id": "v1", "status": "failed", "errors": [{"code": "RESOURCE_EXHAUSTED", "message": "spend"}]},
         "failed", "RATE_LIMITED"),
        # Spec #30: a failed interaction with RESOURCE_EXHAUSTED is RATE_LIMITED, whatever it says;
        # only a refused create (HTTP 429) with "limit: 0" means the key has no video access.
        ({"id": "v1", "status": "failed",
          "errors": [{"code": "RESOURCE_EXHAUSTED", "message": "Quota exceeded, limit: 0"}]},
         "failed", "RATE_LIMITED"),
        ({"id": "v1", "status": "failed", "errors": [{"code": "safety", "message": "x"}]},
         "failed", "CONTENT_POLICY"),
        ({"id": "v1", "status": "cancelled"}, "failed", "PROVIDER_SERVER_ERROR"),
    ],
)
async def test_get_reports_how_the_interaction_stands(body, status, code):
    omni = _client(lambda request: httpx.Response(200, json=body))

    interaction = await omni.get(api_key="sk-test", interaction_id="v1")

    assert interaction.status == status
    assert (interaction.error.code if interaction.error else None) == code


@pytest.mark.asyncio
async def test_download_returns_the_inline_mp4_of_a_completed_interaction():
    clip = b"\x00\x00\x00\x18ftypmp42"
    completed = {"id": "v1", "status": "completed", "steps": [
        {"type": "user_input", "content": [{"type": "text", "text": "A latte"}]},
        {"type": "thought", "signature": "abc"},
        {"type": "model_output", "content": [
            {"type": "video", "mime_type": "video/mp4", "data": base64.b64encode(clip).decode()}
        ]},
    ]}
    omni = _client(lambda request: httpx.Response(200, json=completed))

    assert await omni.download(api_key="sk-test", interaction_id="v1") == clip


@pytest.mark.asyncio
async def test_cancel_posts_to_the_interactions_cancel_url():
    seen = {}

    def handler(request):
        seen["method"], seen["url"] = request.method, str(request.url)
        return httpx.Response(200, json={"id": "v1", "status": "cancelled"})

    await _client(handler).cancel(api_key="sk-test", interaction_id="v1")

    assert seen["method"] == "POST"
    assert seen["url"].endswith("/v1beta/interactions/v1/cancel")


def test_a_video_failure_from_google_never_shows_an_unfilled_time_limit():
    # The video wording names Basar's limits as placeholders; every path that makes a
    # ProviderError out of a code must fill them in before the User reads it.
    assert "{" not in video_error("TIMEOUT").user_message
