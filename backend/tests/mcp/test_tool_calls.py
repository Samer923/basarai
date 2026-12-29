"""What every tool call shares: error results with stable codes, and safe logs."""

import logging
import uuid

import pytest
from fastapi import HTTPException

import app.mcp.context as mcp_context


def _error(result):
    assert result["isError"] is True
    return result["structuredContent"]["error"]


@pytest.mark.parametrize(
    ("tool", "arguments", "argument"),
    [
        ("get_brand", {"brand_id": "not-a-uuid"}, "brand_id"),
        ("rename_brand", {"brand_id": "42", "name": "New"}, "brand_id"),
        ("get_brand_kit", {"brand_id": "not-a-uuid"}, "brand_id"),
        ("update_brand_kit", {"brand_id": "not-a-uuid", "answers": {}}, "brand_id"),
        ("list_generations", {"brand_id": str(uuid.uuid4()), "outcome": "running"}, "outcome"),
        ("delete_generation", {"brand_id": str(uuid.uuid4()), "generation_id": "x"}, "generation_id"),
        ("get_generation", {"generation_id": "not-a-uuid"}, "generation_id"),
        (
            "start_generation",
            {
                "brand_id": str(uuid.uuid4()), "prompt": "A latte",
                "platform_preset": "billboard", "provider": "openai",
            },
            "platform_preset",
        ),
    ],
)
def test_a_bad_argument_is_a_validation_error_naming_it(mcp, tool, arguments, argument):
    error = _error(mcp.call_tool(tool, arguments))

    assert error["code"] == "VALIDATION_ERROR"
    assert error["message"].startswith(f"{argument}: ")
    assert error["request_id"]


def test_a_missing_argument_is_a_validation_error_naming_it(mcp):
    error = _error(mcp.call_tool("get_brand", {}))

    assert error["code"] == "VALIDATION_ERROR"
    assert error["message"].startswith("brand_id: ")


def test_a_refused_operation_carries_a_request_id(mcp):
    result = mcp.call_tool("get_brand", {"brand_id": str(uuid.uuid4())})

    error = _error(result)
    assert error["code"] == "BRAND_NOT_FOUND"
    assert uuid.UUID(error["request_id"])
    assert error["request_id"] in result["content"][0]["text"]


def test_a_profile_that_cannot_be_resolved_is_an_internal_error_result(mcp, monkeypatch):
    def broken(_clerk_id):
        raise HTTPException(status_code=500, detail="Failed to resolve user profile")

    monkeypatch.setattr(mcp_context, "resolve_profile", broken)

    error = _error(mcp.call_tool("list_brands"))

    assert error["code"] == "INTERNAL_ERROR"


def test_an_unexpected_crash_is_an_internal_error_result_without_details(mcp, monkeypatch):
    def broken(_clerk_id):
        raise RuntimeError("secret detail sk-123")

    monkeypatch.setattr(mcp_context, "resolve_profile", broken)

    result = mcp.call_tool("list_brands")

    assert _error(result)["code"] == "INTERNAL_ERROR"
    assert "sk-123" not in str(result)


def _call_logs(caplog):
    return [r.getMessage() for r in caplog.records if r.name == "app.mcp.server"]


def test_every_tool_call_is_logged_with_request_id_tool_user_outcome_and_duration(mcp, caplog):
    caplog.set_level(logging.INFO)

    mcp.call_tool("list_brands")
    error = _error(mcp.call_tool("get_brand", {"brand_id": str(uuid.uuid4())}))

    ok_line, error_line = _call_logs(caplog)
    assert "tool=list_brands" in ok_line
    assert "outcome=ok" in ok_line
    assert "user=user_2agentTEST" in ok_line
    assert "duration_ms=" in ok_line
    assert "request_id=" in ok_line
    assert "tool=get_brand" in error_line
    assert "outcome=error" in error_line
    assert "code=BRAND_NOT_FOUND" in error_line
    assert f"request_id={error['request_id']}" in error_line


def test_call_logs_hold_no_token_or_prompt_text(mcp, caplog):
    caplog.set_level(logging.DEBUG)
    prompt = "A very particular secret latte prompt"

    mcp.call_tool(
        "start_generation",
        {
            "brand_id": str(uuid.uuid4()), "prompt": prompt,
            "platform_preset": "instagram_post", "provider": "openai",
        },
    )

    assert _call_logs(caplog)
    assert prompt not in caplog.text
    assert mcp.token not in caplog.text
