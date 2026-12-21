"""Brand tools an Agent sees and calls."""

FORBIDDEN_WORDS = ("key", "logo", "admin")

# Deleting a Generation is the only delete an Agent may do (spec #5).
ALLOWED_DELETES = {"delete_generation"}


def test_list_brands_is_offered_read_only(mcp):
    tools = mcp.list_tools()

    assert tools["list_brands"]["annotations"]["readOnlyHint"] is True


def test_no_provider_key_brand_delete_logo_or_admin_tool_is_offered(mcp):
    names = mcp.list_tools()

    assert [n for n in names if any(word in n for word in FORBIDDEN_WORDS)] == []
    assert [n for n in names if "delete" in n and n not in ALLOWED_DELETES] == []


def test_list_brands_returns_only_the_users_brands_with_kit_and_key_status(mcp, db):
    mine = db.seed("brands", owner_user_id=mcp.user_id, name="Coffee Co")
    db.seed("brand_kits", brand_id=mine["id"], status="in_progress")
    db.seed("provider_keys", brand_id=mine["id"], provider="gemini", is_active=True)
    db.seed("brands", owner_user_id="someone-else", name="Not Mine")

    result = mcp.call_tool("list_brands")

    assert result["isError"] is False
    assert result["structuredContent"] == {
        "brands": [
            {
                "id": mine["id"],
                "name": "Coffee Co",
                "kit_status": "in_progress",
                "has_active_provider_key": True,
                "active_providers": ["gemini"],
            }
        ]
    }
