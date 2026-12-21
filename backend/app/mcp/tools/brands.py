"""Brand tools."""

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import BaseModel

from app.mcp.context import current_user_id, service_client
from app.models.brand import BrandOverview
from app.services import brands


class BrandList(BaseModel):
    brands: list[BrandOverview]


def register(server: MCPServer) -> None:
    @server.tool(annotations=ToolAnnotations(title="List Brands", read_only_hint=True))
    def list_brands() -> BrandList:
        """List the User's Brands, newest first.

        Each Brand has its id (pass it to other tools), name, Brand Kit status
        (not_started, in_progress or complete) and whether it has an active
        Provider Key, with the providers (openai, gemini) that have one.
        A Generation needs an active Provider Key for its provider.
        """
        user_id = current_user_id()
        return BrandList(brands=brands.list_brand_overviews(service_client(), user_id))
