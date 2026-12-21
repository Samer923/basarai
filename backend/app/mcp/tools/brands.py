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

    @server.tool(
        annotations=ToolAnnotations(
            title="Create Brand", read_only_hint=False, destructive_hint=False, idempotent_hint=False
        )
    )
    def create_brand(name: str) -> BrandResponse:
        """Create a Brand for the User from a name.

        The name is trimmed and must be 2 to 120 characters, and must differ
        (ignoring case) from the User's other Brand names. The new Brand starts
        with no Brand Kit and no Provider Key; Provider Keys are added in the web app.
        """
        try:
            return brands.create_brand(service_client(), current_user_id(), name)
        except ServiceError as e:
            return service_error_result(e)

    @server.tool(
        annotations=ToolAnnotations(
            title="Rename Brand", read_only_hint=False, destructive_hint=False, idempotent_hint=True
        )
    )
    def rename_brand(brand_id: UUID, name: str) -> BrandResponse:
        """Rename one of the User's Brands (brand_id from list_brands).

        The same name rules as create_brand apply: trimmed, 2 to 120
        characters, and not already used (ignoring case) by another of the User's Brands.
        """
        try:
            return brands.rename_brand(service_client(), current_user_id(), brand_id, name)
        except ServiceError as e:
            return service_error_result(e)
