"""Gemini Omni: Google's video model, reached through the Interactions API.

``create`` starts a video in the background and returns its interaction id;
``get`` says whether it is still running, done or failed; ``download`` returns the
finished MP4; ``cancel`` stops a running one. Google keeps an interaction for 55
days, so every call but ``create`` works from any process that knows the id.
Every failure is raised as a ProviderError carrying a Basar error code and the
video wording of its message.

Shapes checked against Google with real calls (sample clips, issue #23): a
create answers ``{id, status: "in_progress"}``; a completed interaction holds a
``steps`` list whose ``model_output`` step has ``[{type: "video", mime_type:
"video/mp4", data}]`` with the clip as base64; a blocked prompt is HTTP 400 with
error code ``content_blocked``.
"""

import base64
import logging
from dataclasses import dataclass
from typing import Literal

import httpx

from app.config import settings
from app.services.error_mapping import VIDEO_ERROR_MESSAGES, classify_provider_error
from app.services.providers.base import ProviderError

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT_SECONDS = 120.0

# Google's codes for a refused prompt or image, lower-cased.
_BLOCKED_CODES = {
    "content_blocked", "safety", "prohibited_content", "blocklist", "image_safety",
    "image_prohibited_content",
}
_LIMIT_CODES = {"resource_exhausted", "rate_limit_exceeded", "quota_exceeded"}
# A key without video access is refused like a rate limit; only the message differs.
_NO_VIDEO_ACCESS_MARKS = ("limit: 0", "free tier")


def _interactions_url() -> str:
    return f"{settings.GOOGLE_API_URL}/v1beta/interactions"


@dataclass(frozen=True)
class Interaction:
    status: Literal["in_progress", "completed", "failed"]
    error: ProviderError | None = None
    """Why it failed; None unless ``status`` is failed."""


@dataclass(frozen=True)
class InlineImage:
    data: bytes
    mime_type: str


class InputRefusedError(ProviderError):
    """Google refused what it was sent (the prompt or an image) as a bad request."""


def video_error(code: str) -> ProviderError:
    return ProviderError(code, VIDEO_ERROR_MESSAGES.get(code, VIDEO_ERROR_MESSAGES["PROVIDER_SERVER_ERROR"]))


class GeminiOmni:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None):
        self._transport = transport

    async def create(
        self,
        *,
        api_key: str,
        model: str,
        prompt: str,
        aspect_ratio: str,
        length_seconds: int,
        start_image: InlineImage | None = None,
        logo: InlineImage | None = None,
    ) -> str:
        """Start a 720p video and return its interaction id.

        ``start_image`` becomes the first frame (Google center-crops it to the
        video's shape); ``logo`` is shown to the model as a reference image.
        """
        images = [_image_part(image) for image in (start_image, logo) if image is not None]
        logger.info(
            "gemini_omni create model=%s aspect_ratio=%s length_seconds=%d images=%d",
            model, aspect_ratio, length_seconds, len(images),
        )
        body = await self._request(
            "POST",
            _interactions_url(),
            api_key,
            creating=True,
            json={
                "model": model,
                "input": [*images, {"type": "text", "text": prompt}] if images else prompt,
                "response_format": {
                    "type": "video",
                    "aspect_ratio": aspect_ratio,
                    "resolution": "720p",
                    # Always sent: left out, Google makes a 10 s clip.
                    "duration": f"{length_seconds}s",
                },
                "background": True,
                "store": True,
            },
        )
        return body["id"]

    async def get(self, *, api_key: str, interaction_id: str) -> Interaction:
        body = await self._request("GET", f"{_interactions_url()}/{interaction_id}", api_key)
        status = body.get("status")
        if status in ("in_progress", "completed"):
            return Interaction(status)
        logger.warning(
            "gemini_omni stopped interaction_id=%s status=%s", interaction_id, status
        )
        return Interaction("failed", video_error(failed_interaction_code(body)))

    async def download(self, *, api_key: str, interaction_id: str) -> bytes:
        """The MP4 of a completed interaction."""
        body = await self._request("GET", f"{_interactions_url()}/{interaction_id}", api_key)
        for step in body.get("steps") or []:
            if step.get("type") != "model_output":
                continue
            for part in step.get("content") or []:
                if part.get("type") == "video" and part.get("data"):
                    return base64.b64decode(part["data"])
        raise video_error("EMPTY_RESPONSE")

    async def cancel(self, *, api_key: str, interaction_id: str) -> None:
        await self._request("POST", f"{_interactions_url()}/{interaction_id}/cancel", api_key)

    async def _request(self, method: str, url: str, api_key: str, *, creating: bool = False, **kwargs) -> dict:
        timeout = httpx.Timeout(REQUEST_TIMEOUT_SECONDS, read=None if creating else REQUEST_TIMEOUT_SECONDS)
        try:
            async with httpx.AsyncClient(transport=self._transport, timeout=timeout) as http:
                response = await http.request(
                    method, url, headers={"x-goog-api-key": api_key}, **kwargs
                )
                response.raise_for_status()
                return response.json()
        except Exception as exc:
            code = request_error_code(exc, creating=creating)
            error_type = InputRefusedError if _is_bad_request(exc) else ProviderError
            raise error_type(code, video_error(code).user_message) from exc


def request_error_code(exc: Exception, *, creating: bool) -> str:
    """The Basar error code of a request to Google that failed."""
    if isinstance(exc, httpx.HTTPStatusError):
        status, google_code = exc.response.status_code, _google_code(exc.response)
        if status == 429:
            return _limit_code(exc.response.text)
        if status == 402:  # prepaid credits used up
            return "RATE_LIMITED"
        if status == 404 and creating:
            return "MODEL_RETIRED"
        if status == 400 and google_code in _BLOCKED_CODES:
            return "CONTENT_POLICY"
        if status == 400 and google_code == "model_not_found":
            return "MODEL_RETIRED"
    code, _ = classify_provider_error(exc)
    return code


def failed_interaction_code(body: dict) -> str:
    """The Basar error code of a video Google accepted and then didn't make."""
    errors = body.get("errors") or ([body["error"]] if isinstance(body.get("error"), dict) else [])
    codes = {str(e.get("code", "")).lower() for e in errors if isinstance(e, dict)}
    if codes & _BLOCKED_CODES:
        return "CONTENT_POLICY"
    if "model_not_found" in codes:
        return "MODEL_RETIRED"
    if codes & _LIMIT_CODES:
        # Only a refused create (HTTP 429) can mean the key has no video access; an
        # interaction Google accepted and then stopped hit a spending or usage limit.
        return "RATE_LIMITED"
    return "PROVIDER_SERVER_ERROR"


def _limit_code(message: str) -> str:
    lowered = message.lower()
    return "VIDEO_NOT_AVAILABLE" if any(m in lowered for m in _NO_VIDEO_ACCESS_MARKS) else "RATE_LIMITED"


def _is_bad_request(exc: Exception) -> bool:
    return isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 400


def _image_part(image: InlineImage) -> dict:
    return {"type": "image", "data": base64.b64encode(image.data).decode(), "mime_type": image.mime_type}


def _google_code(response: httpx.Response) -> str | None:
    try:
        return str(response.json()["error"]["code"]).lower()
    except (ValueError, KeyError, TypeError):
        return None
