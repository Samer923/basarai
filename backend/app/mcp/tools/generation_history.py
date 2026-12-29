"""Tools for a Brand's past Generations: browsing and deleting them."""

from uuid import UUID

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import BaseModel

from app.mcp.context import current_user_id, service_client
from app.models.generation import (
    GenerationHistoryPage,
    GenerationHistoryStatusEnum,
    ProviderEnum,
)
from app.services import generation_history


class DeletedGeneration(BaseModel):
    deleted: bool
    id: str


def register(server: MCPServer) -> None:
    @server.tool(annotations=ToolAnnotations(title="List Generations", read_only_hint=True))
    def list_generations(
        brand_id: UUID,
        outcome: GenerationHistoryStatusEnum | None = None,
        provider: ProviderEnum | None = None,
        cursor: str | None = None,
    ) -> GenerationHistoryPage:
        """List a Brand's finished Generations, newest first, 24 per page.

        Each item has the Generation's id, a prompt excerpt, provider, model,
        Platform Preset, size, Logo Mode, outcome (status: succeeded or failed),
        the image URL when it succeeded and the error message when it failed.
        Filter by ``outcome`` (matches each item's status) and ``provider`` (openai, gemini). When
        ``next_cursor`` is set, pass it back as ``cursor`` with the same filters
        for the next page.
        """
        return generation_history.list_generations(
            service_client(),
            current_user_id(),
            brand_id,
            provider=provider.value if provider else None,
            status=outcome.value if outcome else None,
            cursor=cursor,
        )

    @server.tool(
        annotations=ToolAnnotations(
            title="Delete Generation", read_only_hint=False, destructive_hint=True
        )
    )
    async def delete_generation(brand_id: UUID, generation_id: UUID) -> DeletedGeneration:
        """Permanently delete one of a Brand's Generations: its row and its stored image.

        This cannot be undone. Before calling it, ask the User to confirm they
        want this Generation deleted, naming it (for example by its prompt
        excerpt and date), and only call it once they have said yes.
        """
        await generation_history.delete_generation(
            service_client(), current_user_id(), brand_id, generation_id
        )
        return DeletedGeneration(deleted=True, id=str(generation_id))
