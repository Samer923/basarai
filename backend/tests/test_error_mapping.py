from datetime import timedelta

import httpx

from app.services import video_limits
from app.services.error_mapping import (
    ERROR_USER_MESSAGES,
    classify_provider_error,
    video_error_code,
    video_error_message,
)


def _status_error(code: int, body: str = "") -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://example.com/")
    response = httpx.Response(code, content=body.encode(), request=request)
    return httpx.HTTPStatusError(message=f"HTTP {code}", request=request, response=response)


def test_all_error_codes_have_messages():
    expected_codes = {
        "INVALID_KEY", "RATE_LIMITED", "CONTENT_POLICY", "TIMEOUT",
        "NETWORK", "EMPTY_RESPONSE", "PROVIDER_CLIENT_ERROR", "PROVIDER_SERVER_ERROR",
    }
    assert expected_codes.issubset(ERROR_USER_MESSAGES.keys())


def test_timeout_exception():
    exc = httpx.TimeoutException("timed out")
    code, msg = classify_provider_error(exc)
    assert code == "TIMEOUT"
    assert msg == ERROR_USER_MESSAGES["TIMEOUT"]


def test_connect_error_is_network():
    exc = httpx.ConnectError("connection refused")
    code, _ = classify_provider_error(exc)
    assert code == "NETWORK"


def test_401_is_invalid_key():
    code, _ = classify_provider_error(_status_error(401))
    assert code == "INVALID_KEY"


def test_429_is_rate_limited():
    code, _ = classify_provider_error(_status_error(429))
    assert code == "RATE_LIMITED"


def test_400_with_policy_body_is_content_policy():
    code, _ = classify_provider_error(_status_error(400, '{"error": "content policy violation"}'))
    assert code == "CONTENT_POLICY"


def test_400_without_policy_keyword_is_client_error():
    code, _ = classify_provider_error(_status_error(400, '{"error": "invalid parameter"}'))
    assert code == "PROVIDER_CLIENT_ERROR"


def test_500_is_server_error():
    code, _ = classify_provider_error(_status_error(500))
    assert code == "PROVIDER_SERVER_ERROR"


def test_unknown_exception_falls_back_to_server_error():
    code, _ = classify_provider_error(RuntimeError("who knows"))
    assert code == "PROVIDER_SERVER_ERROR"


def test_messages_never_leak_exception_detail():
    exc = _status_error(500, "this should not leak to users")
    _, msg = classify_provider_error(exc)
    assert "this should not leak" not in msg


def _genai_error(code: int, message: str = "", status: str = ""):
    from google.genai import errors

    return errors.APIError(code, {"error": {"code": code, "message": message, "status": status}})


def test_genai_404_model_not_found_is_client_error_not_server_error():
    code, _ = classify_provider_error(
        _genai_error(404, "Model is not found: models/x for api version v1", "NOT_FOUND")
    )
    assert code == "PROVIDER_CLIENT_ERROR"


def test_genai_invalid_api_key_is_invalid_key():
    code, _ = classify_provider_error(
        _genai_error(400, "API key not valid. Please pass a valid API key.", "INVALID_ARGUMENT")
    )
    assert code == "INVALID_KEY"


def test_genai_429_is_rate_limited():
    code, _ = classify_provider_error(_genai_error(429, "Quota exceeded", "RESOURCE_EXHAUSTED"))
    assert code == "RATE_LIMITED"


def test_genai_503_is_server_error():
    code, _ = classify_provider_error(_genai_error(503, "overloaded", "UNAVAILABLE"))
    assert code == "PROVIDER_SERVER_ERROR"


def test_a_video_failure_message_reads_basar_time_limits_from_the_constants(monkeypatch):
    # The wording and the limit Basar enforces must change together: the message says
    # how long Basar waited, so it is built from the limit rather than retyped beside it.
    monkeypatch.setattr(video_limits, "CREATE_TIME_LIMIT", timedelta(seconds=120))
    monkeypatch.setattr(video_limits, "VIDEO_TIME_LIMIT", timedelta(minutes=7))

    assert "within 2 minutes" in video_error_message("CREATE_TIMEOUT")
    assert "within 7 minutes" in video_error_message("TIMEOUT")


def test_a_create_that_never_got_an_interaction_id_is_still_recorded_as_a_timeout():
    # spec-30: one TIMEOUT code reaches the User and the admin counts; only the
    # wording tells a create that was never accepted from a video Google never finished.
    assert video_error_code("CREATE_TIMEOUT") == "TIMEOUT"
    assert video_error_code("STORAGE_FAILED") == "STORAGE_FAILED"


def test_an_unknown_video_failure_falls_back_to_the_provider_server_error_wording():
    assert video_error_message("NO_SUCH_CODE") == video_error_message("PROVIDER_SERVER_ERROR")
