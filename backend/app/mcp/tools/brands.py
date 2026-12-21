"""Brand tools."""

from uuid import UUID

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import BaseModel

from app.mcp.context import current_user_id, service_client, service_error_result
from app.models.brand import BrandOverview, BrandResponse
from app.services import brands
from app.services.errors import ServiceError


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

    @server.tool(annotations=ToolAnnotations(title="Get Brand", read_only_hint=True))
    def get_brand(brand_id: UUID) -> BrandResponse:
        """Open one of the User's Brands by its id (from list_brands).

        Returns its name, logo URL (or null), Brand Kit status (not_started,
        in_progress or complete) and when it was created and last changed.
        """
        try:
            return brands.get_brand(service_client(), current_user_id(), brand_id)
        except ServiceError as e:
            return service_error_result(e)
