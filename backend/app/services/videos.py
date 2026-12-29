"""Video Generations: a Brand's short clips, made by Gemini Omni on the Brand's own key.

``start_video_generation`` checks the request and stores a ``pending`` video, then
hands it to a background run and returns at once. The run (``run_video``) sends the
request to Google (``processing``, ``sent_at`` set, the interaction id saved the
moment Google returns it), polls the interaction until it is done, then copies the
clip into Storage with its first frame (``succeeded``). Videos take from under a
minute to a few minutes, so the web app and Agents fetch the Generation until it
has finished.

A video survives a restart: at startup ``resume_video_generations`` picks up every
``processing`` video that has an interaction id. Every status change is a
conditional update, so two runs on one video (two containers, or a resume racing a
live run) change it once. Time limits read ``now`` and wait with ``sleep``; both,
the Omni client and the ffmpeg steps are module attributes the tests replace.
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from supabase import Client

from app.config import settings
from app.core.vault import read_secret
from app.models.generation import (
    GenerationKindEnum,
    GenerationSourceEnum,
    GenerationStatusEnum,
    LogoModeEnum,
    VideoRequest,
)
from app.services.brands import get_owned_brand_row
from app.services.error_mapping import VIDEO_ERROR_MESSAGES
from app.services.errors import LimitReachedError, ValidationError
from app.services.generations import (
    AGENT_RUNNING_LIMIT,
    brand_context,
    spawn_background,
    stale_before,
)
from app.services.presets import (
    PLATFORM_PRESETS,
    PRESET_TO_ASPECT_RATIO,
    VIDEO_MODEL,
    video_cost_estimate_usd,
)
from app.services.providers.base import ProviderError
from app.services.providers.gemini_omni import (
    GeminiOmni,
    InlineImage,
    InputRefusedError,
)
from app.services.video_postprocess import first_frame_jpeg, stamp_logo
from app.services.video_prompt import compose_video_prompt

logger = logging.getLogger(__name__)

omni = GeminiOmni()


def now() -> datetime:
    return datetime.now(UTC)


sleep = asyncio.sleep

# Google takes seconds to accept a prompt, and up to minutes when an image comes with it.
CREATE_TIME_LIMIT = timedelta(seconds=240)
# The TIMEOUT wording for a create call past CREATE_TIME_LIMIT: the 10-minute
# wording would say Google was making a video it never started.
CREATE_TIMEOUT_MESSAGE = (
    "Google didn't accept this video within 4 minutes, so Basar stopped waiting. Try again."
)
# From sending: past this Basar cancels the interaction and the video fails.
VIDEO_TIME_LIMIT = timedelta(minutes=10)
POLL_SECONDS = 10
COPY_ATTEMPTS = 3
COPY_BACKOFF_SECONDS = (5, 15)
# The most running Generations a User may have at once, images by Agents and videos.
RUNNING_LIMIT = AGENT_RUNNING_LIMIT

_RUNNING = (GenerationStatusEnum.pending.value, GenerationStatusEnum.processing.value)
_STAMPING_MODES = (LogoModeEnum.watermark.value, LogoModeEnum.both.value)
_LOGO_IMAGE_MODES = (LogoModeEnum.prompt.value, LogoModeEnum.both.value)
# Errors while polling that say nothing about the video itself: poll again.
_TRANSIENT_CODES = {"NETWORK", "TIMEOUT", "PROVIDER_SERVER_ERROR"}

# The web app's words point at its pages; an Agent's User needs to hear it's the web app.
_WEB_MESSAGES = {
    "NO_ACTIVE_KEY": (
        "Videos need a Gemini key on a paid plan. Add one on this Brand's Keys page."
    ),
    "VIDEO_NOT_AVAILABLE": (
        "This Brand's Gemini key can't make videos. Turn on billing for its project in "
        "AI Studio, then choose Check again."
    ),
    "LOGO_REQUIRED": (
        "This Logo Mode needs a Brand logo. Upload one on the Settings page, "
        "or use Logo Mode none or prompt."
    ),
    "START_IMAGE_INVALID": (
        "The Start Image must be one of this Brand's images that succeeded."
    ),
    "GENERATION_LIMIT_REACHED": (
        f"You already have {RUNNING_LIMIT} Generations in progress, the most at once. "
        "Wait for one to finish, then try again."
    ),
}
_AGENT_MESSAGES = {
    "NO_ACTIVE_KEY": (
        "Videos need a Gemini key on a paid plan, and this Brand has no active Gemini key. "
        "Ask the User to add one on the Keys page of the Basar web app."
    ),
    "VIDEO_NOT_AVAILABLE": (
        "This Brand's Gemini key can't make videos: free-plan keys have no video access. "
        "Ask the User to turn on billing for its project in Google AI Studio, then choose "
        "Check again on the Generate page of the Basar web app."
    ),
    "LOGO_REQUIRED": (
        "This Logo Mode needs a Brand logo. Ask the User to upload one on the Settings page "
        "of the Basar web app, or use Logo Mode none or prompt."
    ),
    "START_IMAGE_INVALID": (
        "start_image_generation_id must be the id of a succeeded image Generation of this "
        "Brand (list_generations with kind image and outcome succeeded)."
    ),
    "GENERATION_LIMIT_REACHED": (
        f"There are already {RUNNING_LIMIT} Generations running for this User (images "
        "started by Agents, and videos), the most allowed at once. Wait for one to finish "
        "(check it with get_generation), then start this one again."
    ),
}


def _refuse(code: str, source: str, error_type=ValidationError) -> Exception:
    messages = _AGENT_MESSAGES if source == GenerationSourceEnum.agent.value else _WEB_MESSAGES
    return error_type(code, messages[code])


# -- starting -------------------------------------------------------------------


def active_gemini_key(client: Client, brand_id: UUID | str) -> dict | None:
    result = (
        client.table("provider_keys")
        .select("*")
        .eq("brand_id", str(brand_id))
        .eq("provider", "gemini")
        .eq("is_active", True)
        .maybe_single()
        .execute()
    )
    return None if result is None else result.data


def _start_image(client: Client, brand_id: UUID | str, generation_id: UUID, source: str) -> dict:
    result = (
        client.table("generations")
        .select("*")
        .eq("id", str(generation_id))
        .eq("brand_id", str(brand_id))
        .maybe_single()
        .execute()
    )
    row = None if result is None else result.data
    if (
        row is None
        or row.get("kind", "image") != GenerationKindEnum.image.value
        or row["status"] != GenerationStatusEnum.succeeded.value
        or not row.get("image_path")
    ):
        raise _refuse("START_IMAGE_INVALID", source)
    return row


def _ratio(width: int, height: int) -> float:
    return width / height


def shape_warning(start_image: dict, preset_id: str) -> str | None:
    """The warning for a Start Image Google will crop, or None when the shapes match."""
    preset = PLATFORM_PRESETS[preset_id]
    image_ratio = _ratio(start_image["width"], start_image["height"])
    if abs(image_ratio - _ratio(preset.width, preset.height)) < 0.01:
        return None
    image_shape = PRESET_TO_ASPECT_RATIO.get(start_image["platform_preset"]) or (
        f"{start_image['width']}x{start_image['height']}"
    )
    if image_shape == PRESET_TO_ASPECT_RATIO[preset_id]:
        image_shape = f"{start_image['width']}x{start_image['height']}"
    return (
        f"The start image is {image_shape}, so Google will center-crop it to "
        f"{PRESET_TO_ASPECT_RATIO[preset_id]}."
    )


def _insert_capped(client: Client, values: dict, source: str) -> dict:
    """Store the pending video unless the User is at ``RUNNING_LIMIT`` (migration 00022 counts)."""
    rows = (
        client.rpc(
            "insert_capped_video_generation",
            {
                **{f"p_{column}": value for column, value in values.items()},
                "p_limit": RUNNING_LIMIT,
                "p_image_stale_before": stale_before().isoformat(),
                "p_video_stale_before": (now() - VIDEO_TIME_LIMIT).isoformat(),
            },
        )
        .execute()
        .data
    )
    if not rows:
        logger.info("video generation refused at the cap brand_id=%s", values["brand_id"])
        raise _refuse("GENERATION_LIMIT_REACHED", source, LimitReachedError)
    return rows[0]


async def start_video_generation(
    client: Client,
    user_id: str,
    brand_id: UUID | str,
    request: VideoRequest,
    *,
    source: GenerationSourceEnum = GenerationSourceEnum.web,
) -> dict:
    """Check the request, store a ``pending`` video, start making it; return the row at once.

    Refused before anything is stored, in this order: NotFoundError for a Brand the
    User doesn't own; ValidationError START_IMAGE_INVALID (not a succeeded image of
    this Brand), LOGO_REQUIRED (watermark or both without a Logo), NO_ACTIVE_KEY (no
    Gemini key), VIDEO_NOT_AVAILABLE (the key is known to have no video access);
    LimitReachedError GENERATION_LIMIT_REACHED at the in-progress cap.
    """
    source_value = source.value
    brand = get_owned_brand_row(client, user_id, brand_id)
    warnings: list[str] = []
    if request.start_image_generation_id is not None:
        start = _start_image(client, brand_id, request.start_image_generation_id, source_value)
        warning = shape_warning(start, request.platform_preset.value)
        if warning:
            warnings.append(warning)
    if request.logo_mode.value in _STAMPING_MODES and not brand.get("logo_path"):
        raise _refuse("LOGO_REQUIRED", source_value)
    key = active_gemini_key(client, brand_id)
    if key is None:
        raise _refuse("NO_ACTIVE_KEY", source_value)
    if key.get("no_video_access_at"):
        raise _refuse("VIDEO_NOT_AVAILABLE", source_value)

    preset = PLATFORM_PRESETS[request.platform_preset.value]
    values = {
        "id": str(uuid4()),
        "brand_id": str(brand_id),
        "prompt": request.prompt,
        "model": VIDEO_MODEL,
        "platform_preset": request.platform_preset.value,
        "width": preset.width,
        "height": preset.height,
        "logo_mode": request.logo_mode.value,
        "source": source_value,
        "length_seconds": request.length_seconds,
        "cost_estimate_usd": video_cost_estimate_usd(request.length_seconds),
        "start_image_generation_id": (
            str(request.start_image_generation_id) if request.start_image_generation_id else None
        ),
        "warnings": warnings,
    }
    row = _insert_capped(client, values, source_value)
    logger.info(
        "video start generation_id=%s brand_id=%s preset=%s length=%s logo_mode=%s source=%s",
        row["id"], row["brand_id"], row["platform_preset"], row["length_seconds"],
        row["logo_mode"], source_value,
    )
    spawn_background(run_video_safely(client, row["id"]))
    return row


# -- running ----------------------------------------------------------------------


def _iso(moment: datetime) -> str:
    return moment.isoformat()


def _as_datetime(value) -> datetime:
    return datetime.fromisoformat(value) if isinstance(value, str) else value


def _load(client: Client, generation_id: str) -> dict | None:
    result = client.table("generations").select("*").eq("id", generation_id).maybe_single().execute()
    return None if result is None else result.data


def _update_if(client: Client, generation_id: str, values: dict, statuses: tuple[str, ...]) -> dict | None:
    """Apply ``values`` only while the video is in one of ``statuses``; the new row, or None."""
    updated = (
        client.table("generations")
        .update(values)
        .eq("id", generation_id)
        .in_("status", list(statuses))
        .execute()
    )
    return updated.data[0] if updated.data else None


class CreateTimeoutError(ProviderError):
    """Google didn't return an interaction id within ``CREATE_TIME_LIMIT``."""

    def __init__(self):
        super().__init__("TIMEOUT", CREATE_TIMEOUT_MESSAGE)


def fail_video(
    client: Client, generation_id: str, code: str, key_id: str | None = None,
    message: str | None = None,
) -> None:
    """Record a running video as failed with ``code``; a VIDEO_NOT_AVAILABLE flags its key.

    ``message`` replaces the code's usual video wording.
    """
    failed = _update_if(
        client,
        generation_id,
        {
            "status": GenerationStatusEnum.failed.value,
            "error_code": code,
            "error_message": message
            or VIDEO_ERROR_MESSAGES.get(code, VIDEO_ERROR_MESSAGES["PROVIDER_SERVER_ERROR"]),
            "completed_at": _iso(now()),
        },
        _RUNNING,
    )
    if failed is not None:
        logger.info("video failed code=%s generation_id=%s", code, generation_id)
    if code == "VIDEO_NOT_AVAILABLE" and key_id:
        client.table("provider_keys").update({"no_video_access_at": _iso(now())}).eq(
            "id", key_id
        ).execute()
        logger.info("gemini key flagged without video access key_id=%s", key_id)


async def _cancel_quietly(api_key: str, interaction_id: str) -> None:
    try:
        await omni.cancel(api_key=api_key, interaction_id=interaction_id)
    except Exception as e:  # noqa: BLE001 - best effort; the video fails or is deleted anyway
        logger.warning(
            "video cancel failed interaction_id=%s error_type=%s", interaction_id, type(e).__name__
        )


def _download(client: Client, bucket: str, path: str) -> bytes:
    return client.storage.from_(bucket).download(path)


def _inputs(client: Client, row: dict, brand: dict) -> tuple[InlineImage | None, InlineImage | None]:
    """The Start Image and the Logo to show Google, when the video asks for them."""
    start_image = None
    if row.get("start_image_generation_id"):
        start = _load(client, row["start_image_generation_id"])
        if start and start.get("image_path"):
            start_image = InlineImage(
                _download(client, settings.STORAGE_BUCKET, start["image_path"]), "image/png"
            )
    logo = None
    if row["logo_mode"] in _LOGO_IMAGE_MODES and brand.get("logo_path"):
        logo = InlineImage(_download(client, settings.STORAGE_BUCKET, brand["logo_path"]), _mime(brand["logo_path"]))
    return start_image, logo


def _mime(path: str) -> str:
    lowered = path.lower()
    if lowered.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    if lowered.endswith(".webp"):
        return "image/webp"
    return "image/png"


def compose_prompt(
    client: Client, row: dict, brand: dict, *, logo_shown: bool, logo_text_only: bool,
    from_start_image: bool,
) -> str:
    preset = PLATFORM_PRESETS[row["platform_preset"]]
    return compose_video_prompt(
        user_prompt=row["prompt"],
        brand_context=brand_context(client, row["brand_id"], brand["name"]),
        vertical=preset.height > preset.width,
        logo_shown=logo_shown,
        logo_text_only=logo_text_only,
        from_start_image=from_start_image,
    )


async def _create(client: Client, row: dict, brand: dict, api_key: str) -> str:
    """Send the video to Google and return its interaction id; ProviderError on failure."""
    start_image, logo = _inputs(client, row, brand)
    request = {
        "api_key": api_key,
        "model": row["model"],
        "aspect_ratio": PRESET_TO_ASPECT_RATIO[row["platform_preset"]],
        "length_seconds": row["length_seconds"],
        "start_image": start_image,
    }
    begun = now()
    try:
        interaction_id = await asyncio.wait_for(
            _create_with_logo_fallback(client, row, brand, request, logo),
            timeout=CREATE_TIME_LIMIT.total_seconds(),
        )
    except TimeoutError as exc:
        raise CreateTimeoutError from exc
    if now() - begun > CREATE_TIME_LIMIT:
        await _cancel_quietly(api_key, interaction_id)
        raise CreateTimeoutError
    return interaction_id


async def _create_with_logo_fallback(client, row, brand, request: dict, logo) -> str:
    from_start_image = request["start_image"] is not None
    try:
        return await omni.create(
            **request,
            prompt=compose_prompt(
                client, row, brand, logo_shown=logo is not None, logo_text_only=False,
                from_start_image=from_start_image,
            ),
            logo=logo,
        )
    except InputRefusedError:
        # Whether Google takes a reference image beside a first frame isn't documented;
        # if it refuses the pair, the Logo is asked for in words only.
        if logo is None or not from_start_image:
            raise
        logger.info("video logo refused with a start image, retrying as text generation_id=%s", row["id"])
        return await omni.create(
            **request,
            prompt=compose_prompt(
                client, row, brand, logo_shown=False, logo_text_only=True,
                from_start_image=from_start_image,
            ),
            logo=None,
        )


async def run_video(client: Client, generation_id: UUID | str) -> None:
    """Take a video from where it stands to succeeded or failed; a finished one is left alone."""
    generation_id = str(generation_id)
    row = _load(client, generation_id)
    if row is None or row["status"] not in _RUNNING:
        return
    brand = client.table("brands").select("*").eq("id", row["brand_id"]).single().execute().data
    key = active_gemini_key(client, row["brand_id"])

    if row["status"] == GenerationStatusEnum.pending.value:
        row = _update_if(
            client,
            generation_id,
            {"status": GenerationStatusEnum.processing.value, "sent_at": _iso(now())},
            (GenerationStatusEnum.pending.value,),
        )
        if row is None:  # another run has it
            return
        if key is None:
            fail_video(client, generation_id, "NO_ACTIVE_KEY")
            return
        api_key = read_secret(key["vault_secret_id"])
        try:
            interaction_id = await _create(client, row, brand, api_key)
        except CreateTimeoutError as e:
            fail_video(client, generation_id, e.code, message=e.user_message)
            return
        except ProviderError as e:
            fail_video(client, generation_id, e.code, key["id"])
            return
        row = _update_if(
            client, generation_id, {"provider_request_id": interaction_id},
            (GenerationStatusEnum.processing.value,),
        )
        if row is None:  # deleted while Google accepted it
            await _cancel_quietly(api_key, interaction_id)
            return
        logger.info("video sent generation_id=%s interaction_id=%s", generation_id, interaction_id)
    elif not row.get("provider_request_id"):
        return  # sent by a run that died before Google answered: the stale rule ends it
    if key is None:
        fail_video(client, generation_id, "NO_ACTIVE_KEY")
        return
    await _follow(client, row, brand, key)


async def _follow(client: Client, row: dict, brand: dict, key: dict) -> None:
    generation_id, interaction_id = row["id"], row["provider_request_id"]
    api_key = read_secret(key["vault_secret_id"])
    deadline = _as_datetime(row["sent_at"]) + VIDEO_TIME_LIMIT
    while True:
        current = _load(client, generation_id)
        if current is None or current["status"] != GenerationStatusEnum.processing.value:
            return  # deleted, or finished by another run
        if now() >= deadline:
            await _cancel_quietly(api_key, interaction_id)
            fail_video(client, generation_id, "TIMEOUT")
            return
        try:
            interaction = await omni.get(api_key=api_key, interaction_id=interaction_id)
        except ProviderError as e:
            if e.code in _TRANSIENT_CODES:
                await sleep(POLL_SECONDS)
                continue
            fail_video(client, generation_id, e.code, key["id"])
            return
        if interaction.status == "in_progress":
            await sleep(POLL_SECONDS)
            continue
        if interaction.status == "failed":
            code = interaction.error.code if interaction.error else "PROVIDER_SERVER_ERROR"
            fail_video(client, generation_id, code, key["id"])
            return
        await _copy(client, current, brand, key, api_key)
        return


def _video_paths(row: dict) -> tuple[str, str]:
    base = f"brands/{row['brand_id']}/generations/{row['id']}"
    return f"{base}.mp4", f"{base}.jpg"


async def _copy_once(client: Client, row: dict, brand: dict, api_key: str) -> tuple[str, str]:
    mp4 = await omni.download(api_key=api_key, interaction_id=row["provider_request_id"])
    if row["logo_mode"] in _STAMPING_MODES and brand.get("logo_path"):
        logo = _download(client, settings.STORAGE_BUCKET, brand["logo_path"])
        mp4 = await asyncio.to_thread(stamp_logo, mp4, logo)
    poster = await asyncio.to_thread(first_frame_jpeg, mp4)
    video_path, poster_path = _video_paths(row)
    bucket = client.storage.from_(settings.VIDEO_STORAGE_BUCKET)
    bucket.upload(video_path, mp4, {"content-type": "video/mp4", "upsert": "true"})
    bucket.upload(poster_path, poster, {"content-type": "image/jpeg", "upsert": "true"})
    return video_path, poster_path


async def _copy(client: Client, row: dict, brand: dict, key: dict, api_key: str) -> None:
    """Download the clip, stamp it if asked, take its first frame, store both; retried."""
    generation_id = row["id"]
    for attempt in range(COPY_ATTEMPTS):
        try:
            video_path, poster_path = await _copy_once(client, row, brand, api_key)
            break
        except Exception as e:  # noqa: BLE001 - logged by type; retried, then STORAGE_FAILED
            logger.warning(
                "video copy failed generation_id=%s attempt=%d error_type=%s",
                generation_id, attempt + 1, type(e).__name__,
            )
            if attempt + 1 == COPY_ATTEMPTS:
                fail_video(client, generation_id, "STORAGE_FAILED")
                return
            await sleep(COPY_BACKOFF_SECONDS[attempt])

    finished = _update_if(
        client,
        generation_id,
        {
            "status": GenerationStatusEnum.succeeded.value,
            "video_path": video_path,
            "poster_path": poster_path,
            "completed_at": _iso(now()),
        },
        (GenerationStatusEnum.processing.value,),
    )
    if finished is None:
        if _load(client, generation_id) is None:  # deleted while copying: leave nothing behind
            _remove_quietly(client, [video_path, poster_path])
        return
    client.table("provider_keys").update({"last_used_at": _iso(now())}).eq("id", key["id"]).execute()
    logger.info("video succeeded generation_id=%s", generation_id)


def _remove_quietly(client: Client, paths: list[str]) -> None:
    try:
        client.storage.from_(settings.VIDEO_STORAGE_BUCKET).remove(paths)
    except Exception as e:  # noqa: BLE001
        logger.warning("video files removal failed error_type=%s", type(e).__name__)


async def run_video_safely(client: Client, generation_id: str) -> None:
    """``run_video`` for a background task: anything unexpected fails the video, logged by type."""
    try:
        await run_video(client, generation_id)
    except Exception as e:  # noqa: BLE001
        # Only the type: an exception message could hold a Provider Key.
        logger.error(
            "video run crashed generation_id=%s error_type=%s", generation_id, type(e).__name__
        )
        try:
            fail_video(client, generation_id, "INTERNAL_ERROR")
        except Exception:  # noqa: BLE001 - the stale rule covers it
            logger.error("could not mark video failed generation_id=%s", generation_id)


# -- video access -------------------------------------------------------------------


def check_video_access_again(client: Client, user_id: str, brand_id: UUID | str) -> None:
    """Forget that the Brand's Gemini key can't make videos, so the next video tries it.

    Nothing is sent to Google: the next video is the test. Raises NotFoundError for
    a Brand the User doesn't own.
    """
    get_owned_brand_row(client, user_id, brand_id)
    client.table("provider_keys").update({"no_video_access_at": None}).eq(
        "brand_id", str(brand_id)
    ).eq("provider", "gemini").execute()
    logger.info("video access flag cleared brand_id=%s", brand_id)


# -- restarts and deletes -----------------------------------------------------------


def resume_video_generations(client: Client) -> int:
    """At startup: follow every video Google is making, and end those it never accepted.

    A ``processing`` video with an interaction id is followed again, whatever its age
    (its 10-minute limit still holds). One still unsent past ``UNSENT_AFTER`` is
    failed as INTERRUPTED. Returns how many videos were resumed.
    """
    from app.services.generations import fail_unsent_videos

    fail_unsent_videos(client, now())
    rows = (
        client.table("generations")
        .select("id, provider_request_id")
        .eq("kind", GenerationKindEnum.video.value)
        .eq("status", GenerationStatusEnum.processing.value)
        .execute()
        .data
        or []
    )
    resumed = [row["id"] for row in rows if row.get("provider_request_id")]
    for generation_id in resumed:
        spawn_background(run_video_safely(client, generation_id))
    if resumed:
        logger.info("videos resumed count=%d", len(resumed))
    return len(resumed)


async def cancel_running_video(client: Client, row: dict) -> None:
    """Ask Google to stop a running video before it is deleted; never raises."""
    if row.get("kind") != GenerationKindEnum.video.value or row["status"] not in _RUNNING:
        return
    if not row.get("provider_request_id"):
        return
    try:
        key = active_gemini_key(client, row["brand_id"])
        if key is None:
            return
        api_key = read_secret(key["vault_secret_id"])
    except Exception as e:  # noqa: BLE001
        logger.warning("video cancel skipped error_type=%s", type(e).__name__)
        return
    await _cancel_quietly(api_key, row["provider_request_id"])
