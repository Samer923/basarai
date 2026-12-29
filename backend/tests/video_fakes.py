"""Test doubles for making videos: a scriptable Omni client, a clock, and ffmpeg stand-ins.

The fake Omni client answers the way the Interactions API does (see
``app.services.providers.gemini_omni``): ``create`` returns an interaction id,
``get`` reports it in progress until it is told to finish, ``download`` returns the
MP4 of a completed one, ``cancel`` stops one. Errors are the ProviderErrors the
real client raises.
"""

import asyncio
import io
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from PIL import Image

from app.config import settings
from app.services.providers.base import ProviderError
from app.services.providers.gemini_omni import InputRefusedError, Interaction

CLIP = b"\x00\x00\x00\x18ftypmp42fake-clip"


@dataclass
class Script:
    """How one interaction behaves."""

    polls_until_done: int = 1
    fail_with: ProviderError | None = None
    never_finish: bool = False
    download_failures: int = 0


class FakeOmni:
    def __init__(self):
        self.created: list[dict] = []
        self.cancelled: list[str] = []
        self.gets: list[str] = []
        self.downloads: list[str] = []
        self.script = Script()
        self.create_error: ProviderError | None = None
        self.refuse_logo_with_start_image = False
        self.cancel_error: ProviderError | None = None
        self.create_delay_seconds = 0.0
        self.create_hangs = False  # the create call never returns
        self.clock: FakeClock | None = None
        self._polls: dict[str, int] = {}
        self._download_attempts: dict[str, int] = {}

    async def create(self, *, api_key, model, prompt, aspect_ratio, length_seconds,
                     start_image=None, logo=None) -> str:
        if self.create_hangs:
            await asyncio.Event().wait()
        if self.create_delay_seconds and self.clock is not None:
            await self.clock.sleep(self.create_delay_seconds)
        call = {
            "api_key": api_key, "model": model, "prompt": prompt, "aspect_ratio": aspect_ratio,
            "length_seconds": length_seconds, "start_image": start_image, "logo": logo,
        }
        self.created.append(call)
        if self.create_error is not None:
            raise self.create_error
        if self.refuse_logo_with_start_image and start_image is not None and logo is not None:
            raise InputRefusedError("PROVIDER_CLIENT_ERROR", "refused")
        interaction_id = f"interaction-{len(self.created)}"
        self._polls[interaction_id] = 0
        return interaction_id

    async def get(self, *, api_key, interaction_id) -> Interaction:
        await asyncio.sleep(0)  # a real call yields to other runs, so two runs interleave
        self.gets.append(interaction_id)
        if interaction_id in self.cancelled:
            return Interaction("failed", ProviderError("CANCELLED", "cancelled"))
        self._polls[interaction_id] = self._polls.get(interaction_id, 0) + 1
        if self.script.never_finish or self._polls[interaction_id] < self.script.polls_until_done:
            return Interaction("in_progress")
        if self.script.fail_with is not None:
            return Interaction("failed", self.script.fail_with)
        return Interaction("completed")

    async def download(self, *, api_key, interaction_id) -> bytes:
        await asyncio.sleep(0)
        self.downloads.append(interaction_id)
        attempts = self._download_attempts.get(interaction_id, 0) + 1
        self._download_attempts[interaction_id] = attempts
        if attempts <= self.script.download_failures:
            raise ProviderError("NETWORK", "download failed")
        return CLIP

    async def cancel(self, *, api_key, interaction_id) -> None:
        self.cancelled.append(interaction_id)
        if self.cancel_error is not None:
            raise self.cancel_error


@dataclass
class FakeClock:
    """A clock that only moves when the code under test sleeps."""

    current: datetime = field(default_factory=lambda: datetime(2026, 12, 29, 12, 0, tzinfo=UTC))
    slept: list[float] = field(default_factory=list)

    def now(self) -> datetime:
        return self.current

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.current += timedelta(seconds=seconds)

    def advance(self, **delta) -> None:
        self.current += timedelta(**delta)


class FakeFfmpeg:
    """Stands in for app.services.video_postprocess; the real one is tested on a real clip."""

    def __init__(self):
        self.stamped: list[tuple[bytes, bytes]] = []
        self.stamp_error: Exception | None = None

    def first_frame_jpeg(self, mp4: bytes) -> bytes:
        return b"\xff\xd8first-frame-of:" + mp4[:8]

    def stamp_logo(self, mp4: bytes, logo: bytes) -> bytes:
        if self.stamp_error is not None:
            raise self.stamp_error
        self.stamped.append((mp4, logo))
        return b"stamped:" + mp4


def png_bytes(size: tuple[int, int] = (64, 64), color: str = "white") -> bytes:
    """A real PNG of ``size``: what a stored image Generation holds."""
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format="PNG")
    return out.getvalue()


def jpeg_bytes(size: tuple[int, int] = (720, 1280), color: str = "navy") -> bytes:
    """A real JPEG of ``size``: what a video's first frame looks like."""
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format="JPEG")
    return out.getvalue()


def seed_image(db, brand, size: tuple[int, int] = (1080, 1080), **overrides) -> dict:
    """A succeeded image Generation of ``brand``, with its PNG in Storage: a Start Image."""
    path = f"brands/{brand['id']}/generations/{uuid4()}.png"
    db.storage_objects[(settings.STORAGE_BUCKET, path)] = png_bytes(size)
    return db.seed(
        "generations",
        **{
            "brand_id": brand["id"], "prompt": "A latte", "provider": "openai",
            "model": "gpt-image-2", "platform_preset": "instagram_post",
            "width": size[0], "height": size[1], "logo_mode": "none",
            "status": "succeeded", "image_path": path,
            "completed_at": datetime.now(UTC).isoformat(), **overrides,
        },
    )
