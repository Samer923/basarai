"""Opening, creating and renaming a Brand through the MCP endpoint."""


def test_get_brand_is_offered_read_only(mcp):
    tools = mcp.list_tools()

    assert tools["get_brand"]["annotations"]["readOnlyHint"] is True


def test_get_brand_returns_the_brand_with_its_kit_status(mcp, db):
    brand = db.seed("brands", owner_user_id=mcp.user_id, name="Coffee Co")
    db.seed("brand_kits", brand_id=brand["id"], status="complete")

    result = mcp.call_tool("get_brand", {"brand_id": brand["id"]})

    assert result["isError"] is False
    content = result["structuredContent"]
    assert content["id"] == brand["id"]
    assert content["name"] == "Coffee Co"
    assert content["kit_status"] == "complete"


def test_get_brand_of_another_user_is_not_found(mcp, db):
    theirs = db.seed("brands", owner_user_id="someone-else", name="Not Mine")

    result = mcp.call_tool("get_brand", {"brand_id": theirs["id"]})

    assert result["isError"] is True
    assert result["structuredContent"]["error"]["code"] == "BRAND_NOT_FOUND"


def test_create_brand_creates_a_brand_the_user_then_lists(mcp):
    result = mcp.call_tool("create_brand", {"name": "  Tea House  "})

    assert result["isError"] is False
    created = result["structuredContent"]
    assert created["name"] == "Tea House"
    assert created["kit_status"] == "not_started"
    listed = mcp.call_tool("list_brands")["structuredContent"]["brands"]
    assert [b["id"] for b in listed] == [created["id"]]


def test_create_brand_refuses_a_name_the_web_app_refuses(mcp):
    result = mcp.call_tool("create_brand", {"name": "x"})

    assert result["isError"] is True
    error = result["structuredContent"]["error"]
    assert (error["code"], error["message"]) == (
        "VALIDATION_ERROR", "Brand name must be between 2 and 120 characters",
    )


def test_create_brand_refuses_a_name_the_user_already_has(mcp, db):
    db.seed("brands", owner_user_id=mcp.user_id, name="Coffee Co")

    result = mcp.call_tool("create_brand", {"name": "coffee co"})

    assert result["isError"] is True
    assert result["structuredContent"]["error"]["code"] == "DUPLICATE_BRAND_NAME"


def test_rename_brand_renames_the_users_brand(mcp, db):
    brand = db.seed("brands", owner_user_id=mcp.user_id, name="Coffee Co")

    result = mcp.call_tool("rename_brand", {"brand_id": brand["id"], "name": "Coffee & Co"})

    assert result["isError"] is False
    assert result["structuredContent"]["name"] == "Coffee & Co"
    reopened = mcp.call_tool("get_brand", {"brand_id": brand["id"]})["structuredContent"]
    assert reopened["name"] == "Coffee & Co"


def test_rename_brand_refuses_a_name_the_web_app_refuses(mcp, db):
    brand = db.seed("brands", owner_user_id=mcp.user_id, name="Coffee Co")

    result = mcp.call_tool("rename_brand", {"brand_id": brand["id"], "name": "y" * 121})

    assert result["isError"] is True
    assert result["structuredContent"]["error"]["code"] == "VALIDATION_ERROR"


def test_rename_brand_of_another_user_is_not_found(mcp, db):
    theirs = db.seed("brands", owner_user_id="someone-else", name="Not Mine")

    result = mcp.call_tool("rename_brand", {"brand_id": theirs["id"], "name": "Mine Now"})

    assert result["isError"] is True
    assert result["structuredContent"]["error"]["code"] == "BRAND_NOT_FOUND"
    assert db.rows("brands")[0]["name"] == "Not Mine"
