"""Brand Kit tools."""

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

from app.mcp.context import current_user_id, service_client, service_error_result
from app.models.kit import KitResponse
from app.services import brand_kits
from app.services.errors import ServiceError


class KitAnswerChanges(BaseModel):
    """The Brand Kit answers to change. Leave out an answer to keep it as it is.

    Types are loose on purpose: the service applies the web app's rules and
    names the answer that breaks them.
    """

    model_config = ConfigDict(extra="forbid")

    tagline: str | None = Field(None, description="Up to 160 characters.")
    tone: str | None = Field(
        None, description="One of formal, casual, playful, professional, friendly."
    )
    audience: str | None = Field(None, description="Who the Brand speaks to, 2 to 500 characters.")
    colors: list[str] | None = Field(
        None, description='Up to 3 hex colors like "#AA33FF". An empty list clears them.'
    )
    avoid_words: str | None = Field(None, description="Words to avoid, up to 500 characters.")


def register(server: MCPServer) -> None:
    @server.tool(annotations=ToolAnnotations(title="Get Brand Kit", read_only_hint=True))
    def get_brand_kit(brand_id: str) -> KitResponse:
        """Read a Brand's Brand Kit.

        Returns the answers (tagline, tone, audience, colors, avoid_words), the
        summary built from them and the status (not_started, in_progress or
        complete). Get the brand_id from list_brands.
        """
        try:
            return brand_kits.get_brand_kit(service_client(), current_user_id(), brand_id)
        except ServiceError as e:
            return service_error_result(e)

    @server.tool(
        annotations=ToolAnnotations(
            title="Update Brand Kit",
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=True,
        )
    )
    def update_brand_kit(brand_id: str, answers: KitAnswerChanges) -> KitResponse:
        """Fill in or change some of a Brand's Brand Kit answers.

        Pass only the answers to change; the others stay as they are. Set an
        answer to null (or colors to []) to clear it. The summary is rebuilt,
        and the status becomes complete once the required answers are filled
        in. Returns the whole Brand Kit after the change. A wrong answer is
        refused with VALIDATION_ERROR naming the answer and why, and nothing
        is changed.
        """
        changes = answers.model_dump(exclude_unset=True)
        if changes.get("colors", ...) is None:
            changes["colors"] = []
        try:
            return brand_kits.update_brand_kit(
                service_client(), current_user_id(), brand_id, changes
            )
        except ServiceError as e:
            return service_error_result(e)
