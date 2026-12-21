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
