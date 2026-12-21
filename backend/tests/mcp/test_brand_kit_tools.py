"""Brand Kit tools an Agent sees and calls."""


def test_get_brand_kit_is_offered_read_only_and_update_brand_kit_is_not(mcp):
    tools = mcp.list_tools()

    assert tools["get_brand_kit"]["annotations"]["readOnlyHint"] is True
    assert tools["update_brand_kit"]["annotations"]["readOnlyHint"] is False
    assert tools["update_brand_kit"]["annotations"]["destructiveHint"] is False


def test_get_brand_kit_returns_the_answers_summary_and_status(mcp, db):
    brand = db.seed("brands", owner_user_id=mcp.user_id, name="Coffee Co")
    db.seed(
        "brand_kits",
        brand_id=brand["id"],
        tagline="Fresh every morning",
        tone="friendly",
        audience="Commuters",
        colors=["#AA33FF"],
        avoid_words="cheap",
        summary="Coffee Co: friendly.",
        status="complete",
    )

    result = mcp.call_tool("get_brand_kit", {"brand_id": brand["id"]})

    assert result["isError"] is False
    kit = result["structuredContent"]
    assert kit["answers"] == {
        "tagline": "Fresh every morning",
        "tone": "friendly",
        "audience": "Commuters",
        "colors": ["#AA33FF"],
        "avoid_words": "cheap",
    }
    assert kit["summary"] == "Coffee Co: friendly."
    assert kit["status"] == "complete"


def test_another_users_brand_kit_is_not_found(mcp, db):
    theirs = db.seed("brands", owner_user_id="someone-else", name="Not Mine")

    for name, arguments in [
        ("get_brand_kit", {"brand_id": theirs["id"]}),
        ("update_brand_kit", {"brand_id": theirs["id"], "answers": {"tagline": "Hi"}}),
    ]:
        result = mcp.call_tool(name, arguments)

        assert result["isError"] is True
        assert result["structuredContent"]["error"]["code"] == "BRAND_NOT_FOUND"


def test_update_brand_kit_changes_only_the_answers_given_and_completes_the_kit(mcp, db):
    brand = db.seed("brands", owner_user_id=mcp.user_id, name="Coffee Co")
    db.seed(
        "brand_kits",
        brand_id=brand["id"],
        tagline="Fresh every morning",
        tone="friendly",
        colors=["#AA33FF"],
        status="in_progress",
    )

    result = mcp.call_tool(
        "update_brand_kit", {"brand_id": brand["id"], "answers": {"audience": "Commuters"}}
    )

    assert result["isError"] is False
    kit = result["structuredContent"]
    assert kit["answers"] == {
        "tagline": "Fresh every morning",
        "tone": "friendly",
        "audience": "Commuters",
        "colors": ["#AA33FF"],
        "avoid_words": None,
    }
    assert kit["status"] == "complete"
    assert "Commuters" in kit["summary"]
    assert mcp.call_tool("get_brand_kit", {"brand_id": brand["id"]})["structuredContent"] == kit


def test_an_answer_set_to_null_is_cleared(mcp, db):
    brand = db.seed("brands", owner_user_id=mcp.user_id, name="Coffee Co")
    db.seed("brand_kits", brand_id=brand["id"], tagline="Old", colors=["#AA33FF"])

    result = mcp.call_tool(
        "update_brand_kit", {"brand_id": brand["id"], "answers": {"tagline": None, "colors": None}}
    )

    answers = result["structuredContent"]["answers"]
    assert answers["tagline"] is None
    assert answers["colors"] == []


def test_a_wrong_answer_is_refused_naming_it_and_why_and_nothing_changes(mcp, db):
    brand = db.seed("brands", owner_user_id=mcp.user_id, name="Coffee Co")
    db.seed("brand_kits", brand_id=brand["id"], tagline="Kept", colors=["#AA33FF"])

    result = mcp.call_tool(
        "update_brand_kit",
        {"brand_id": brand["id"], "answers": {"tagline": "New", "colors": ["red"]}},
    )

    assert result["isError"] is True
    error = result["structuredContent"]["error"]
    assert (error["code"], error["message"]) == ("VALIDATION_ERROR", "colors: Invalid hex color: red")
    kit = mcp.call_tool("get_brand_kit", {"brand_id": brand["id"]})["structuredContent"]
    assert kit["answers"]["tagline"] == "Kept"
