import httpx
from google.genai import errors as genai_errors

ERROR_USER_MESSAGES: dict[str, str] = {
    "INVALID_KEY":           "Your provider key was rejected. Please check your keys.",
    "RATE_LIMITED":          "The provider is currently rate-limiting your account. Please try again in a moment.",
    "CONTENT_POLICY":        "The provider refused this prompt due to its content policy. Please try a different description.",
    "TIMEOUT":               "The request took too long to complete. Please try again.",
    "NETWORK":               "Could not reach the provider. Please check your connection and try again.",
    "EMPTY_RESPONSE":        "The provider returned no image. Please try again.",
    "PROVIDER_CLIENT_ERROR": "The provider rejected this request. Please try again or adjust your prompt.",
    "PROVIDER_SERVER_ERROR": "The provider service is temporarily unavailable. Please try again.",
}


def _result(code: str) -> tuple[str, str]:
    return (code, ERROR_USER_MESSAGES[code])


def _classify_status(status: int, body: str) -> tuple[str, str]:
    body = body.lower()
    if status == 401:
        return _result("INVALID_KEY")
    if status == 429:
        return _result("RATE_LIMITED")
    if status in (400, 403) and (
        "api key" in body or "api_key" in body or "permission" in body or "credential" in body
    ):
        return _result("INVALID_KEY")
    if status in (400, 422) and ("policy" in body or "safety" in body or "blocked" in body):
        return _result("CONTENT_POLICY")
    if 400 <= status < 500:
        return _result("PROVIDER_CLIENT_ERROR")
    return _result("PROVIDER_SERVER_ERROR")


def classify_provider_error(exc: Exception) -> tuple[str, str]:
    if isinstance(exc, httpx.TimeoutException):
        return _result("TIMEOUT")

    if isinstance(exc, (httpx.ConnectError, httpx.ReadError, httpx.WriteError, httpx.RemoteProtocolError)):
        return _result("NETWORK")

    if isinstance(exc, httpx.HTTPStatusError):
        body = exc.response.text if exc.response is not None else ""
        return _classify_status(exc.response.status_code, body)

    if isinstance(exc, genai_errors.APIError):
        body = f"{exc.status or ''} {exc.message or ''}"
        return _classify_status(exc.code, body)

    return _result("PROVIDER_SERVER_ERROR")


# What a failed video tells the User. Codes shared with images keep their meaning,
# but the words are about a video; links to AI Studio are added by the web app.
VIDEO_ERROR_MESSAGES: dict[str, str] = {
    **ERROR_USER_MESSAGES,
    "CONTENT_POLICY": (
        "Google blocked this prompt. Videos can't show real people's names or likenesses. "
        "Remove the reference and try again. You weren't charged."
    ),
    "VIDEO_NOT_AVAILABLE": (
        "This Gemini key can't make videos: free-plan keys have no video access. "
        "Turn on billing for its project in AI Studio, then try again."
    ),
    "RATE_LIMITED": (
        "Google stopped this video: your key hit its spending or usage limit. "
        "Try again later, or raise the limit in AI Studio."
    ),
    "TIMEOUT": (
        "This video took too long. Google didn't finish it within 10 minutes, "
        "so Basar cancelled it. Try again."
    ),
    "INTERRUPTED": (
        "This video was interrupted: Basar restarted before Google accepted it. Try again."
    ),
    "STORAGE_FAILED": (
        "Basar couldn't save this video. Google made it, but copying it into Basar "
        "failed 3 times. Try again."
    ),
    "MODEL_RETIRED": (
        "Video is unavailable for now: Google retired the video model Basar uses, "
        "and we're moving to the new one."
    ),
    "EMPTY_RESPONSE": "Google returned no video. Try again.",
    "INVALID_KEY": "Google rejected this Brand's Gemini key. Check it on the Keys page.",
}
