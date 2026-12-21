"""Generation tools: list the Platform Presets, start a Generation, then fetch it.

Starting returns at once; the image is made in the background (Codex stops a
tool after 60 seconds), so the Agent fetches the Generation until it is done.
"""

import base64
from uuid import UUID

import pydantic
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, ImageContent, TextContent, ToolAnnotations
from pydantic import BaseModel

from app.mcp.context import current_user_id, service_client, service_error_result
from app.models.generation import (
    GenerateRequest,
    GenerationStatusEnum,
    LogoModeEnum,
    PlatformPresetEnum,
    ProviderEnum,
)
from app.services import generations
from app.services.errors import ServiceError, ValidationError
from app.services.presets import PLATFORM_PRESETS


class PlatformPreset(BaseModel):
    id: str
    name: str
    width: int
    height: int


class PlatformPresetList(BaseModel):
    presets: list[PlatformPreset]


class StartedGeneration(BaseModel):
    id: str
    status: GenerationStatusEnum


def _request_error(error: pydantic.ValidationError) -> ValidationError:
    first = error.errors()[0]
    field = ".".join(str(part) for part in first["loc"]) or "request"
    return ValidationError("VALIDATION_ERROR", f"{field}: {first['msg']}")


def register(server: MCPServer) -> None:
    @server.tool(annotations=ToolAnnotations(title="List Platform Presets", read_only_hint=True))
    def list_platform_presets() -> PlatformPresetList:
        """List the Platform Presets: the image sizes a Generation can be made in.

        Each has an id (pass it as platform_preset to start_generation), a name
        such as "Instagram Story" and its width and height in pixels.
        """
        return PlatformPresetList(
            presets=[
                PlatformPreset(id=preset_id, name=name, width=width, height=height)
                for preset_id, (width, height, name) in PLATFORM_PRESETS.items()
            ]
        )

    @server.tool(
        annotations=ToolAnnotations(
            title="Start a Generation",
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=True,
        )
    )
    async def start_generation(
        brand_id: UUID,
        prompt: str,
        platform_preset: PlatformPresetEnum,
        provider: ProviderEnum,
        logo_mode: LogoModeEnum = LogoModeEnum.none,
    ) -> StartedGeneration:
        """Start making an on-brand image for a Brand; returns the Generation id at once.

        The image is made in the background, usually within a minute or two.
        Call get_generation with the returned id until its status is succeeded
        or failed. The Brand's Brand Kit, if complete, is used automatically.

        - prompt: what the image should show (3 to 4000 characters).
        - platform_preset: a Platform Preset id from list_platform_presets.
        - provider: openai or gemini; the Brand needs an active Provider Key for
          it (list_brands shows which providers have one).
        - logo_mode: none (default), prompt (describe the logo in the prompt),
          watermark (stamp the Brand logo on the image) or both. Watermark and
          both need a logo uploaded in the web app.

        Each Generation is paid for with the Brand's own Provider Key. At most 3
        Generations started by Agents may run at once across all the User's
        Brands; a 4th is refused until one of them finishes.
        """
        user_id = current_user_id()
        try:
            request = GenerateRequest(
                prompt=prompt, provider=provider, platform_preset=platform_preset, logo_mode=logo_mode
            )
        except pydantic.ValidationError as e:
            return service_error_result(_request_error(e))
        try:
            row, _task = await generations.start_agent_generation(
                service_client(), user_id, brand_id, request
            )
        except ServiceError as e:
            return service_error_result(e)
        return StartedGeneration(id=row["id"], status=row["status"])

    @server.tool(annotations=ToolAnnotations(title="Get a Generation", read_only_hint=True))
    def get_generation(generation_id: UUID) -> CallToolResult:
        """Fetch a Generation by id: its status, and once finished its image or error.

        status is pending or processing while the image is being made (fetch
        again in a few seconds), succeeded or failed once done.

        - succeeded: a preview of about 512 px as image content, image_url (the
          public full-size PNG) and the metadata (platform_preset, width,
          height, provider, model, created_at, completed_at).
        - failed: error_code and error_message, which says what the User can do.
        """
        user_id = current_user_id()
        try:
            fetched = generations.get_agent_generation(service_client(), user_id, generation_id)
        except ServiceError as e:
            return service_error_result(e)
        meta = fetched.generation.model_dump(mode="json")
        content: list[ImageContent | TextContent] = []
        if fetched.preview_png is not None:
            content.append(
                ImageContent(
                    type="image",
                    data=base64.b64encode(fetched.preview_png).decode(),
                    mime_type="image/png",
                )
            )
        content.append(TextContent(type="text", text=fetched.generation.model_dump_json()))
        return CallToolResult(content=content, structured_content=meta)
