"""Tools for a Brand's past Generations: browsing and deleting them."""

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from app.mcp.context import current_user_id, service_client, service_error_result
from app.models.generation import GenerationHistoryPage, GenerationHistoryStatusEnum, ProviderEnum
from app.services import generations
from app.services.errors import ServiceError


def register(server: MCPServer) -> None:
    @server.tool(annotations=ToolAnnotations(title="List Generations", read_only_hint=True))
    def list_generations(
        brand_id: str,
        outcome: GenerationHistoryStatusEnum | None = None,
        provider: ProviderEnum | None = None,
        cursor: str | None = None,
    ) -> GenerationHistoryPage:
        """List a Brand's finished Generations, newest first, 24 per page.

        Each item has the Generation's id, a prompt excerpt, provider, model,
        Platform Preset, size, Logo Mode, outcome (status: succeeded or failed),
        the image URL when it succeeded and the error message when it failed.
        Filter by ``outcome`` and ``provider`` (openai, gemini). When
        ``next_cursor`` is set, pass it back as ``cursor`` with the same filters
        for the next page.
        """
        user_id = current_user_id()
        try:
            return generations.list_generations(
                service_client(),
                user_id,
                brand_id,
                provider=provider.value if provider else None,
                status=outcome.value if outcome else None,
                cursor=cursor,
            )
        except ServiceError as e:
            return service_error_result(e)
