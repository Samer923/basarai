"""Generation tools: list the options, start an image or a video, then fetch it.

Starting returns at once; the image or video is made in the background (Codex
stops a tool after 60 seconds), so the Agent fetches the Generation until it is done.
"""

import base64
from uuid import UUID

import pydantic
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, ImageContent, TextContent, ToolAnnotations
from pydantic import BaseModel

from app.mcp.context import current_user_id, service_client, validation_error
from app.models.generation import (
    GenerateRequest,
    GenerationKindEnum,
    GenerationOptions,
    GenerationSourceEnum,
    GenerationStatusEnum,
    ImagePresetEnum,
    LogoModeEnum,
    ProviderEnum,
    VideoLengthSeconds,
    VideoPresetEnum,
    VideoRequest,
)
from app.services import generations, presets, videos
from app.services.generation_rows import generation_fields

DEFAULT_VIDEO_LENGTH: int = VideoRequest.model_fields["length_seconds"].default


class StartedGeneration(BaseModel):
    """A Generation just started, image or video; get_generation fetches the rest."""

    id: str
    status: GenerationStatusEnum
    kind: GenerationKindEnum
    length_seconds: int | None
    start_image_generation_id: str | None
    cost_estimate_usd: float | None
    """For a video: what Google will likely charge the User's Gemini key, in US dollars."""
    image_url: str | None
    video_url: str | None
    warnings: list[str]

    @classmethod
    def from_row(cls, row: dict) -> "StartedGeneration":
        """The Generation just stored, as the Agent sees it."""
        fields = generation_fields(row)
        return cls(
            id=fields["id"],
            status=fields["status"],
            kind=fields["kind"],
            length_seconds=fields["length_seconds"],
            start_image_generation_id=fields["start_image_generation_id"],
            cost_estimate_usd=fields["cost_estimate_usd"],
            image_url=fields["image_url"],
            video_url=fields["video_url"],
            warnings=fields["warnings"],
        )


def _cost_estimate_label(seconds: int) -> str:
    return f"${presets.video_cost_estimate_usd(seconds):.2f} for {seconds} s"


def generate_video_description() -> str:
    """generate_video's description, with the Cost Estimates and limits Basar enforces today."""
    *shorter, longest = presets.VIDEO_LENGTHS_SECONDS
    cost_estimates = ", ".join(
        _cost_estimate_label(s) + (" (the default)" if s == DEFAULT_VIDEO_LENGTH else "")
        for s in shorter
    ) + f" and {_cost_estimate_label(longest)}"
    lengths = ", ".join(str(s) for s in shorter) + f" or {longest}"
    minutes = int(videos.VIDEO_TIME_LIMIT.total_seconds() // 60)
    limit = videos.RUNNING_LIMIT
    return f"""Start making an on-brand video with sound for a Brand; returns the Generation id at once.

Google makes it on the Brand's Gemini key, which must be on a paid plan:
about {cost_estimates}, on the User's own Gemini bill. Tell the User the price
before starting one, and make only the videos the User asked for.
Videos usually take under a minute, sometimes a few; Basar cancels one
after {minutes} minutes. Call get_generation with the returned id until its
status is succeeded or failed. The Brand Kit, if complete, shapes it.

- prompt: what the video should show and sound like (3 to 4000
  characters). No speech unless asked for.
- platform_preset: the id of a Platform Preset of kind video, from
  list_generation_options: vertical 9:16 or landscape 16:9, 720p.
- length_seconds: {lengths}.
- logo_mode: none (default), prompt (Google is shown the Brand logo),
  watermark (Basar stamps it bottom right) or both. Watermark and both
  need a logo uploaded in the web app.
- start_image_generation_id: a succeeded image Generation of the same
  Brand to animate as the first frame. Another shape is center-cropped
  (warnings says so).

At most {limit} Generations may be in progress at once across all the User's
Brands (every running video, and images started by Agents); one more is
refused until one finishes.
"""


RUNNING_VIDEO_NOTE = "Videos usually take under a minute, sometimes a few. Call get_generation again."


def register(server: MCPServer) -> None:
    @server.tool(annotations=ToolAnnotations(title="List Generation options", read_only_hint=True))
    def list_generation_options() -> GenerationOptions:
        """List what a Generation can be made with: the Platform Presets, and the video lengths with their prices.

        - presets: named targets, such as an Instagram post or story, that fix a
          Generation's size and shape. Each has an id, a name such as "Instagram
          Story", its width and height in pixels, and its kind: image or video.
          Pass the id of an image preset as platform_preset to start_generation.
        - video_lengths: how long a video can be, in seconds, each with its Cost
          Estimate in US dollars on the User's own Gemini bill. Pass the id of a
          video preset and one of these lengths to generate_video.
        """
        return presets.generation_options()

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
        platform_preset: ImagePresetEnum,
        provider: ProviderEnum,
        logo_mode: LogoModeEnum = LogoModeEnum.none,
    ) -> StartedGeneration:
        """Start making an on-brand image for a Brand; returns the Generation id at once.

        The image is made in the background, usually within a minute or two.
        Call get_generation with the returned id until its status is succeeded
        or failed. The Brand's Brand Kit, if complete, is used automatically.

        - prompt: what the image should show (3 to 4000 characters).
        - platform_preset: the id of a Platform Preset of kind image, from
          list_generation_options.
        - provider: openai or gemini; the Brand needs an active Provider Key for
          it (list_brands shows which providers have one).
        - logo_mode: none (default), prompt (describe the logo in the prompt),
          watermark (stamp the Brand logo on the image) or both. Watermark and
          both need a logo uploaded in the web app.

        Each Generation is paid for with the Brand's own Provider Key. At most 3
        Generations started by Agents may run at once across all the User's
        Brands; a 4th is refused until one of them finishes.
        """
        try:
            request = GenerateRequest(
                prompt=prompt, provider=provider, platform_preset=platform_preset, logo_mode=logo_mode
            )
        except pydantic.ValidationError as e:
            raise validation_error(e) from None
        row = await generations.start_agent_generation(
            service_client(), current_user_id(), brand_id, request
        )
        return StartedGeneration.from_row(row)

    @server.tool(
        annotations=ToolAnnotations(
            title="Make a video",
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=True,
        ),
        description=generate_video_description(),
    )
    async def generate_video(
        brand_id: UUID,
        prompt: str,
        platform_preset: VideoPresetEnum,
        length_seconds: VideoLengthSeconds = DEFAULT_VIDEO_LENGTH,
        logo_mode: LogoModeEnum = LogoModeEnum.none,
        start_image_generation_id: UUID | None = None,
    ) -> StartedGeneration:
        try:
            request = VideoRequest(
                prompt=prompt,
                platform_preset=platform_preset,
                length_seconds=length_seconds,
                logo_mode=logo_mode,
                start_image_generation_id=start_image_generation_id,
            )
        except pydantic.ValidationError as e:
            raise validation_error(e) from None
        row = await videos.start_video_generation(
            service_client(), current_user_id(), brand_id, request, source=GenerationSourceEnum.agent
        )
        return StartedGeneration.from_row(row)

    @server.tool(annotations=ToolAnnotations(title="Get a Generation", read_only_hint=True))
    def get_generation(generation_id: UUID) -> CallToolResult:
        """Fetch a Generation by id: its status, and once finished its image, video or error.

        status is pending or processing while it is being made (fetch again in a
        few seconds; a video usually takes under a minute, sometimes a few),
        succeeded or failed once done. kind says image or video.

        - succeeded image: a preview of about 512 px as image content, image_url
          (the public full-size PNG) and the metadata (platform_preset, width,
          height, provider, model, created_at, completed_at).
        - succeeded video: a preview of its first frame as image content,
          video_url (the public MP4, with sound), poster_url (the first frame),
          length_seconds, cost_estimate_usd and the same metadata.
        - failed: error_code and error_message, which says what the User can do.
        """
        fetched = generations.get_agent_generation(
            service_client(), current_user_id(), generation_id
        )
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
        running = fetched.generation.status in (
            GenerationStatusEnum.pending, GenerationStatusEnum.processing
        )
        if running and fetched.generation.kind == GenerationKindEnum.video:
            content.append(TextContent(type="text", text=RUNNING_VIDEO_NOTE))
        return CallToolResult(content=content, structured_content=meta)
