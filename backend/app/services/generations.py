"""Generations: making a Brand's images, and browsing and deleting past ones.

Every operation that a User calls takes the signed-in User's internal id; another
User's Brand or Generation is reported as not found.

Generating is split in two so that it can run in the background:
``start_generation`` checks the request and stores a ``pending`` Generation, and
``run_generation`` calls the image provider and stores the outcome. The web app
runs both in one request through ``generate``.
"""

import asyncio
import base64
import json
import logging
from binascii import Error as BinasciiError
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from storage3.exceptions import StorageException
from supabase import Client

from app.config import settings
from app.core.vault import read_secret
from app.models.generation import (
    AgentGeneration,
    GenerateRequest,
    GenerationDetailResponse,
    GenerationHistoryItem,
    GenerationHistoryPage,
    GenerationHistoryStatusEnum,
    GenerationResponse,
    LogoModeEnum,
    ProviderEnum,
)
from app.services.brands import get_owned_brand_row
from app.services.error_mapping import classify_provider_error
from app.services.errors import (
    InternalError,
    LimitReachedError,
    NotFoundError,
    ServiceError,
    UpstreamError,
    ValidationError,
)
from app.services.postprocess import downscale_preview, resize_to_preset
from app.services.presets import (
    MODEL_FOR_PROVIDER,
    PLATFORM_PRESETS,
    PRESET_TO_ASPECT_RATIO,
    build_download_filename,
)
from app.services.prompt_composer import (
    BrandContext,
    build_platform_context,
    compose_full_prompt,
)
from app.services.providers.base import ProviderError, ProviderResult
from app.services.providers.gemini_image import gemini_generate
from app.services.providers.openai_image import openai_generate
from app.services.watermark import apply_watermark

logger = logging.getLogger(__name__)

PROVIDER_TIMEOUT_SECONDS = 120.0

# A Generation still pending or processing this long after it was created is
# treated as failed: its background run died (for example in a server restart).
STALE_AFTER = timedelta(minutes=10)

_RUNNING_STATUSES = ("pending", "processing")

SOURCE_WEB = "web"
SOURCE_AGENT = "agent"

_WATERMARK_MODES = (LogoModeEnum.watermark.value, LogoModeEnum.both.value)


# -- shared helpers -----------------------------------------------------------


def build_public_image_url(image_path: str | None) -> str | None:
    if not image_path:
        return None
    return (
        f"{settings.SUPABASE_URL}/storage/v1/object/public/"
        f"{settings.STORAGE_BUCKET}/{image_path}"
    )


def _download_filename(image_url: str | None, row: dict, brand_name: str) -> str | None:
    if not image_url or not row.get("completed_at"):
        return None
    completed_at = row["completed_at"]
    if isinstance(completed_at, str):
        completed_at = datetime.fromisoformat(completed_at)
    return build_download_filename(
        brand_name=brand_name,
        preset_identifier=row["platform_preset"],
        completed_at=completed_at,
    )


def _generation_response(row: dict, brand_name: str) -> GenerationResponse:
    image_url = build_public_image_url(row.get("image_path"))
    return GenerationResponse(
        id=row["id"],
        prompt=row["prompt"],
        provider=row["provider"],
        model=row["model"],
        platform_preset=row["platform_preset"],
        width=row["width"],
        height=row["height"],
        logo_mode=row["logo_mode"],
        status=row["status"],
        image_url=image_url,
        download_filename=_download_filename(image_url, row, brand_name),
        error_code=row.get("error_code"),
        error_message=row.get("error_message"),
        created_at=row["created_at"],
        completed_at=row.get("completed_at"),
    )


# -- generating ---------------------------------------------------------------


def _active_key(client: Client, brand_id: UUID | str, provider: str) -> dict:
    result = (
        client.table("provider_keys")
        .select("*")
        .eq("brand_id", str(brand_id))
        .eq("provider", provider)
        .eq("is_active", True)
        .maybe_single()
        .execute()
    )
    if result is None or result.data is None:
        raise ValidationError(
            "NO_ACTIVE_KEY",
            f"No active {provider} key for this brand. Add or activate a key on the Keys page.",
        )
    return result.data


def _brand_context(client: Client, brand_id: UUID | str, brand_name: str) -> BrandContext | None:
    """The Brand Kit answers to compose into the prompt, or None unless the Kit is complete."""
    result = (
        client.table("brand_kits")
        .select("tagline, tone, audience, colors, avoid_words, status")
        .eq("brand_id", str(brand_id))
        .maybe_single()
        .execute()
    )
    if result is None or result.data is None:
        return None
    row = result.data
    if row.get("status") != "complete":
        return None
    return BrandContext(
        name=brand_name,
        tagline=row.get("tagline"),
        tone=row.get("tone"),
        audience=row.get("audience"),
        colors=row.get("colors") or [],
        avoid_words=row.get("avoid_words"),
    )


def _check_request(
    client: Client, user_id: str, brand_id: UUID | str, request: GenerateRequest
) -> None:
    brand = get_owned_brand_row(client, user_id, brand_id)
    if request.logo_mode.value in _WATERMARK_MODES and not brand.get("logo_path"):
        raise ValidationError(
            "LOGO_REQUIRED",
            "This logo mode requires an uploaded brand logo. Please upload a logo on the Settings page.",
        )
    _active_key(client, brand_id, request.provider.value)


def _pending_values(brand_id: UUID | str, request: GenerateRequest) -> dict:
    width, height, _label = PLATFORM_PRESETS[request.platform_preset.value]
    return {
        "id": str(uuid4()),
        "brand_id": str(brand_id),
        "prompt": request.prompt,
        "provider": request.provider.value,
        "model": MODEL_FOR_PROVIDER[request.provider.value],
        "platform_preset": request.platform_preset.value,
        "width": width,
        "height": height,
        "logo_mode": request.logo_mode.value,
    }


def _log_started(row: dict) -> None:
    logger.info(
        "generate start generation_id=%s brand_id=%s provider=%s preset=%s logo_mode=%s source=%s",
        row["id"], row["brand_id"], row["provider"], row["platform_preset"], row["logo_mode"],
        row.get("source"),
    )


def start_generation(
    client: Client, user_id: str, brand_id: UUID | str, request: GenerateRequest
) -> dict:
    """Check the request and store it as a ``pending`` web Generation; return its row.

    Raises NotFoundError for a Brand the User doesn't own, and ValidationError
    (LOGO_REQUIRED, NO_ACTIVE_KEY) when the Brand can't make this Generation.
    """
    _check_request(client, user_id, brand_id, request)
    values = {**_pending_values(brand_id, request), "status": "pending", "source": SOURCE_WEB}
    row = client.table("generations").insert(values).execute().data[0]
    _log_started(row)
    return row


async def _call_provider(row: dict, api_key: str, prompt: str) -> ProviderResult:
    try:
        if row["provider"] == "openai":
            return await asyncio.wait_for(
                openai_generate(
                    api_key=api_key,
                    prompt=prompt,
                    width=row["width"],
                    height=row["height"],
                    model=row["model"],
                ),
                timeout=PROVIDER_TIMEOUT_SECONDS,
            )
        return await asyncio.wait_for(
            asyncio.to_thread(
                gemini_generate,
                api_key=api_key,
                prompt=prompt,
                aspect_ratio=PRESET_TO_ASPECT_RATIO[row["platform_preset"]],
                model=row["model"],
            ),
            timeout=PROVIDER_TIMEOUT_SECONDS,
        )
    except TimeoutError as exc:
        raise ProviderError(
            "TIMEOUT", "The request took too long to complete. Please try again."
        ) from exc
    except ProviderError:
        raise
    except Exception as exc:
        code, user_msg = classify_provider_error(exc)
        raise ProviderError(code, user_msg) from exc


def _mark_failed(client: Client, generation_id: str, code: str, message: str) -> None:
    client.table("generations").update(
        {
            "status": "failed",
            "error_code": code,
            "error_message": (message or "")[:1000],
            "completed_at": datetime.now(UTC).isoformat(),
        }
    ).eq("id", generation_id).execute()


def _touch_key(client: Client, key_id: str, now_iso: str) -> None:
    try:
        client.table("provider_keys").update({"last_used_at": now_iso}).eq("id", key_id).execute()
    except Exception:
        logger.warning("Failed to update last_used_at for key %s (non-critical)", key_id, exc_info=True)


async def _make_image(client: Client, row: dict, brand: dict) -> dict:
    generation_id = row["id"]
    brand_id = row["brand_id"]
    client.table("generations").update({"status": "processing"}).eq("id", generation_id).execute()

    key = _active_key(client, brand_id, row["provider"])
    brand_has_logo = bool(brand.get("logo_path"))
    prompt = compose_full_prompt(
        user_prompt=row["prompt"],
        brand_context=_brand_context(client, brand_id, brand["name"]),
        platform=build_platform_context(
            preset_id=row["platform_preset"],
            width=row["width"],
            height=row["height"],
            aspect_ratio=PRESET_TO_ASPECT_RATIO[row["platform_preset"]],
        ),
        logo_mode=row["logo_mode"],
        brand_has_logo=brand_has_logo,
    )
    result = await _call_provider(row, read_secret(key["vault_secret_id"]), prompt)

    image_bytes = resize_to_preset(result.image_bytes, row["width"], row["height"])
    bucket = client.storage.from_(settings.STORAGE_BUCKET)
    if row["logo_mode"] in _WATERMARK_MODES and brand_has_logo:
        image_bytes = apply_watermark(image_bytes, bucket.download(brand["logo_path"]))

    image_path = f"brands/{brand_id}/generations/{generation_id}.png"
    bucket.upload(image_path, image_bytes, {"content-type": "image/png", "upsert": "false"})

    now_iso = datetime.now(UTC).isoformat()
    succeeded = {
        "status": "succeeded",
        "image_path": image_path,
        "provider_request_id": result.request_id,
        "completed_at": now_iso,
    }
    updated = client.table("generations").update(succeeded).eq("id", generation_id).execute()
    _touch_key(client, key["id"], now_iso)
    logger.info("generate success generation_id=%s brand_id=%s", generation_id, brand_id)
    if updated.data:
        return updated.data[0]
    logger.warning("No row data returned for succeeded generation %s", generation_id)
    return {**row, **succeeded, "error_code": None, "error_message": None}


async def run_generation(client: Client, generation_id: UUID | str) -> dict:
    """Make the image for a started Generation and store the outcome; return the final row.

    A failure is recorded on the Generation as ``failed`` and then raised:
    UpstreamError with the provider's error code, or InternalError for anything
    unexpected. Neither message holds a Provider Key or other secret.
    """
    generation_id = str(generation_id)
    row = (
        client.table("generations").select("*").eq("id", generation_id).single().execute().data
    )
    brand = client.table("brands").select("*").eq("id", row["brand_id"]).single().execute().data
    try:
        return await _make_image(client, row, brand)
    except (ProviderError, ValidationError) as e:
        code = e.code
        message = e.user_message if isinstance(e, ProviderError) else e.message
        _mark_failed(client, generation_id, code, message)
        logger.info(
            "generate failed code=%s generation_id=%s brand_id=%s", code, generation_id, row["brand_id"]
        )
        if isinstance(e, ValidationError):
            raise
        raise UpstreamError(code, message) from e
    except Exception as e:
        # Only the error type: an exception message could hold a Provider Key.
        logger.error(
            "generate pipeline unexpected error generation_id=%s brand_id=%s error_type=%s",
            generation_id, row["brand_id"], type(e).__name__,
        )
        _mark_failed(client, generation_id, "INTERNAL_ERROR", "Internal error")
        raise InternalError("INTERNAL_ERROR", "Something went wrong. Please try again.") from e


async def generate(
    client: Client, user_id: str, brand_id: UUID | str, request: GenerateRequest
) -> GenerationResponse:
    """Start a Generation and wait for its image: the web app's synchronous flow."""
    brand = get_owned_brand_row(client, user_id, brand_id)
    row = start_generation(client, user_id, brand_id, request)
    return _generation_response(await run_generation(client, row["id"]), brand["name"])


# -- Agent Generations: start now, fetch later ---------------------------------

# The web app's messages point at its pages; an Agent's User needs to know it's the web app.
_AGENT_MESSAGES = {
    "NO_ACTIVE_KEY": (
        "This Brand has no active key for this provider. "
        "Add or activate one on the Keys page of the Basar web app, then try again."
    ),
    "LOGO_REQUIRED": (
        "This Logo Mode needs a Brand logo. "
        "Upload one on the Settings page of the Basar web app, or use Logo Mode none or prompt."
    ),
}

PREVIEW_MAX_SIDE = 512

# How many Agent Generations one User may have running at once, across all their
# Brands, so that an Agent stuck in a loop can't run up the provider bill.
AGENT_RUNNING_LIMIT = 3

# Background runs are kept referenced so the event loop doesn't drop them.
_background_runs: set[asyncio.Task] = set()


async def _run_in_background(client: Client, generation_id: str) -> None:
    try:
        await run_generation(client, generation_id)
    except ServiceError as e:
        # run_generation has already recorded the failure on the Generation.
        logger.info("background generation failed generation_id=%s code=%s", generation_id, e.code)
    except Exception as e:  # noqa: BLE001 - logged by type only, then recorded
        # Only the error type is logged: a message could hold a secret.
        logger.error(
            "background generation crashed generation_id=%s error_type=%s",
            generation_id, type(e).__name__,
        )
        try:
            _mark_failed(client, generation_id, "INTERNAL_ERROR", "Internal error")
        except Exception:  # noqa: BLE001 - best effort; the stale rule covers it
            logger.error("could not mark generation failed generation_id=%s", generation_id)


def _insert_capped_agent_generation(
    client: Client, brand_id: UUID | str, request: GenerateRequest
) -> dict:
    """Store a pending Agent Generation unless the User is at ``AGENT_RUNNING_LIMIT``.

    The database function (migration 00019) counts and inserts under a per-User
    lock, so parallel starts cannot slip past the cap.
    """
    values = _pending_values(brand_id, request)
    rows = (
        client.rpc(
            "insert_capped_agent_generation",
            {
                **{f"p_{column}": value for column, value in values.items()},
                "p_limit": AGENT_RUNNING_LIMIT,
                "p_stale_before": stale_before().isoformat(),
            },
        )
        .execute()
        .data
    )
    if not rows:
        logger.info("agent generation refused at the cap brand_id=%s", brand_id)
        raise LimitReachedError(
            "AGENT_GENERATION_LIMIT_REACHED",
            f"There are already {AGENT_RUNNING_LIMIT} Agent Generations running for this "
            "User, the most allowed at once. Wait for one to finish (check it with "
            "get_generation until it succeeds or fails), then start this one again.",
        )
    return rows[0]


async def start_agent_generation(
    client: Client, user_id: str, brand_id: UUID | str, request: GenerateRequest
) -> tuple[dict, asyncio.Task]:
    """Store a ``pending`` Agent Generation and make its image in the background.

    Returns the row at once, with the background task (awaiting it is optional).
    Raises the same errors as ``start_generation``, and LimitReachedError
    (AGENT_GENERATION_LIMIT_REACHED) while the User already has
    ``AGENT_RUNNING_LIMIT`` Agent Generations running, across all their Brands.
    Web Generations and stale ones don't count.
    """
    try:
        _check_request(client, user_id, brand_id, request)
    except ValidationError as e:
        if e.code in _AGENT_MESSAGES:
            raise ValidationError(e.code, _AGENT_MESSAGES[e.code]) from e
        raise
    row = _insert_capped_agent_generation(client, brand_id, request)
    _log_started(row)
    task = asyncio.get_running_loop().create_task(_run_in_background(client, row["id"]))
    _background_runs.add(task)
    task.add_done_callback(_background_runs.discard)
    return row, task


def stale_before(now: datetime | None = None) -> datetime:
    """Running Generations created before this instant are stale (see ``STALE_AFTER``)."""
    return (now or datetime.now(UTC)) - STALE_AFTER


def _is_stale(row: dict) -> bool:
    if row["status"] not in _RUNNING_STATUSES:
        return False
    created_at = row["created_at"]
    if isinstance(created_at, str):
        created_at = datetime.fromisoformat(created_at)
    return created_at < stale_before()


def _fail_stale(client: Client, row: dict) -> dict:
    failed = {
        "status": "failed",
        "error_code": "TIMEOUT",
        "error_message": "The Generation did not finish in time. Please start it again.",
        "completed_at": datetime.now(UTC).isoformat(),
    }
    # Only while still running, so a run that just finished keeps its outcome.
    updated = (
        client.table("generations")
        .update(failed)
        .eq("id", row["id"])
        .in_("status", list(_RUNNING_STATUSES))
        .execute()
    )
    logger.info("generation stale marked failed generation_id=%s", row["id"])
    if updated.data:
        return updated.data[0]
    return client.table("generations").select("*").eq("id", row["id"]).single().execute().data


@dataclass
class FetchedGeneration:
    generation: AgentGeneration
    preview_png: bytes | None
    """A PNG about ``PREVIEW_MAX_SIDE`` px on its longest side, once succeeded."""


def _preview(client: Client, image_path: str) -> bytes | None:
    try:
        stored = client.storage.from_(settings.STORAGE_BUCKET).download(image_path)
        return downscale_preview(stored, PREVIEW_MAX_SIDE)
    except Exception as e:  # noqa: BLE001 - no preview rather than no result
        logger.warning("preview failed path=%s error_type=%s", image_path, type(e).__name__)
        return None


def get_agent_generation(
    client: Client, user_id: str, generation_id: UUID | str
) -> FetchedGeneration:
    """One of the User's Generations in any status, by id alone.

    A stale running Generation is recorded as failed first. Raises NotFoundError
    (GENERATION_NOT_FOUND) for an unknown id or another User's Generation.
    """
    not_found = NotFoundError("GENERATION_NOT_FOUND", "Generation not found")
    try:
        generation_id = str(UUID(str(generation_id)))
    except ValueError:
        raise not_found from None
    result = (
        client.table("generations").select("*").eq("id", generation_id).maybe_single().execute()
    )
    if result is None or result.data is None:
        raise not_found
    row = result.data
    try:
        get_owned_brand_row(client, user_id, row["brand_id"])
    except NotFoundError:
        raise not_found from None

    if _is_stale(row):
        row = _fail_stale(client, row)
    image_url = build_public_image_url(row.get("image_path"))
    generation = AgentGeneration(
        id=row["id"],
        brand_id=row["brand_id"],
        status=row["status"],
        prompt=row["prompt"],
        provider=row["provider"],
        model=row["model"],
        platform_preset=row["platform_preset"],
        width=row["width"],
        height=row["height"],
        logo_mode=row["logo_mode"],
        image_url=image_url,
        error_code=row.get("error_code"),
        error_message=row.get("error_message"),
        created_at=row["created_at"],
        completed_at=row.get("completed_at"),
    )
    preview = _preview(client, row["image_path"]) if row["status"] == "succeeded" else None
    return FetchedGeneration(generation=generation, preview_png=preview)


# -- history ------------------------------------------------------------------

HISTORY_PAGE_SIZE = 24

PROMPT_EXCERPT_LENGTH = 120

_HISTORY_STATUSES = {s.value for s in GenerationHistoryStatusEnum}
_HISTORY_PROVIDERS = {p.value for p in ProviderEnum}


def _prompt_excerpt(prompt: str) -> str:
    if len(prompt) <= PROMPT_EXCERPT_LENGTH:
        return prompt
    return prompt[: PROMPT_EXCERPT_LENGTH - 1].rstrip() + "…"


def _encode_cursor(created_at: str, row_id: str) -> str:
    payload = json.dumps({"c": created_at, "i": row_id}, separators=(",", ":"))
    return base64.urlsafe_b64encode(payload.encode()).decode()


def _decode_cursor(cursor: str) -> tuple[str, str]:
    invalid = ValidationError("VALIDATION_ERROR", "Invalid cursor")
    try:
        payload = json.loads(base64.urlsafe_b64decode(cursor.encode()).decode())
    except (BinasciiError, UnicodeDecodeError, json.JSONDecodeError):
        raise invalid from None
    if not isinstance(payload, dict):
        raise invalid
    created_at, row_id = payload.get("c"), payload.get("i")
    if not isinstance(created_at, str) or not isinstance(row_id, str):
        raise invalid
    try:
        return datetime.fromisoformat(created_at).isoformat(), str(UUID(row_id))
    except ValueError:
        raise invalid from None


def _history_item(row: dict) -> GenerationHistoryItem:
    return GenerationHistoryItem(
        id=row["id"],
        prompt_excerpt=_prompt_excerpt(row["prompt"]),
        provider=row["provider"],
        model=row["model"],
        platform_preset=row["platform_preset"],
        width=row["width"],
        height=row["height"],
        logo_mode=row["logo_mode"],
        status=row["status"],
        image_url=build_public_image_url(row.get("image_path")),
        error_message=row.get("error_message") if row.get("status") == "failed" else None,
        created_at=row["created_at"],
        completed_at=row.get("completed_at"),
    )


def list_generations(
    client: Client,
    user_id: str,
    brand_id: UUID | str,
    *,
    provider: str | None = None,
    status: str | None = None,
    cursor: str | None = None,
) -> GenerationHistoryPage:
    """A page of the Brand's finished Generations, newest first.

    ``status`` filters by outcome (succeeded or failed) and ``provider`` by image
    provider; pass a page's ``next_cursor`` back as ``cursor`` for the next page.
    """
    get_owned_brand_row(client, user_id, brand_id)
    if provider is not None and provider not in _HISTORY_PROVIDERS:
        raise ValidationError("VALIDATION_ERROR", f"Invalid provider filter: {provider}")
    if status is not None and status not in _HISTORY_STATUSES:
        raise ValidationError("VALIDATION_ERROR", f"Invalid status filter: {status}")

    query = (
        client.table("generations")
        .select("*")
        .eq("brand_id", str(brand_id))
        .in_("status", ["succeeded", "failed"])
    )
    if provider:
        query = query.eq("provider", provider)
    if status:
        query = query.eq("status", status)
    if cursor:
        cursor_created_at, cursor_id = _decode_cursor(cursor)
        query = query.or_(
            f"created_at.lt.{cursor_created_at},"
            f"and(created_at.eq.{cursor_created_at},id.lt.{cursor_id})"
        )
    rows = (
        query.order("created_at", desc=True)
        .order("id", desc=True)
        .limit(HISTORY_PAGE_SIZE + 1)
        .execute()
        .data
        or []
    )

    has_next = len(rows) > HISTORY_PAGE_SIZE
    rows = rows[:HISTORY_PAGE_SIZE]
    next_cursor = _encode_cursor(rows[-1]["created_at"], rows[-1]["id"]) if has_next else None
    logger.info(
        "history list brand_id=%s provider=%s status=%s cursor=%s returned=%d has_next=%s",
        brand_id, provider, status, bool(cursor), len(rows), has_next,
    )
    return GenerationHistoryPage(
        items=[_history_item(row) for row in rows],
        next_cursor=next_cursor,
        page_size=HISTORY_PAGE_SIZE,
    )


# -- one Generation -----------------------------------------------------------


def _owned_generation_row(
    client: Client, user_id: str, brand_id: UUID | str, generation_id: UUID | str
) -> tuple[dict, dict]:
    brand = get_owned_brand_row(client, user_id, brand_id)
    result = (
        client.table("generations")
        .select("*")
        .eq("id", str(generation_id))
        .eq("brand_id", str(brand_id))
        .maybe_single()
        .execute()
    )
    if result is None or result.data is None:
        raise NotFoundError("GENERATION_NOT_FOUND", "Generation not found")
    return brand, result.data


def get_generation(
    client: Client, user_id: str, brand_id: UUID | str, generation_id: UUID | str
) -> GenerationDetailResponse:
    """One finished Generation of the Brand; an unfinished one is not found."""
    brand, row = _owned_generation_row(client, user_id, brand_id, generation_id)
    if row["status"] not in _HISTORY_STATUSES:
        raise NotFoundError("GENERATION_NOT_FOUND", "Generation not found")
    logger.info(
        "history detail brand_id=%s generation_id=%s status=%s",
        brand_id, generation_id, row["status"],
    )
    image_url = build_public_image_url(row.get("image_path"))
    return GenerationDetailResponse(
        id=row["id"],
        prompt=row["prompt"],
        provider=row["provider"],
        model=row["model"],
        platform_preset=row["platform_preset"],
        width=row["width"],
        height=row["height"],
        logo_mode=row["logo_mode"],
        status=row["status"],
        provider_request_id=row.get("provider_request_id"),
        image_url=image_url,
        download_filename=_download_filename(image_url, row, brand["name"]),
        error_code=row.get("error_code"),
        error_message=row.get("error_message"),
        created_at=row["created_at"],
        completed_at=row.get("completed_at"),
    )


def _is_already_missing(exc: StorageException) -> bool:
    status_code = str(getattr(exc, "status", ""))
    error_code = str(getattr(exc, "code", "")).lower()
    message = str(getattr(exc, "message", str(exc))).lower()
    return (
        status_code == "404"
        or error_code in {"not_found", "notfound", "object_not_found", "objectnotfound"}
        or "not found" in message
        or "does not exist" in message
    )


def delete_generation(
    client: Client, user_id: str, brand_id: UUID | str, generation_id: UUID | str
) -> None:
    """Delete a Generation's stored image, then its row."""
    _brand, row = _owned_generation_row(client, user_id, brand_id, generation_id)

    # The image goes first so that a deleted image is never left publicly
    # reachable. If the row delete then fails, a retry heals it: removing an
    # already-missing image is not an error.
    image_path = row.get("image_path")
    if image_path:
        try:
            client.storage.from_(settings.STORAGE_BUCKET).remove([image_path])
        except StorageException as exc:
            if not _is_already_missing(exc):
                logger.warning(
                    "storage delete failed brand_id=%s generation_id=%s path=%s error=%s",
                    brand_id, generation_id, image_path, exc,
                )
                raise UpstreamError(
                    "STORAGE_DELETE_FAILED", "Failed to delete stored image. Please try again."
                ) from exc

    try:
        client.table("generations").delete().eq("id", str(generation_id)).eq(
            "brand_id", str(brand_id)
        ).execute()
    except Exception as exc:
        logger.exception(
            "db delete failed after storage removal brand_id=%s generation_id=%s path=%s",
            brand_id, generation_id, image_path,
        )
        raise UpstreamError(
            "DELETE_FAILED", "Failed to delete the generation. Please try again."
        ) from exc

    logger.info("generation deleted brand_id=%s generation_id=%s", brand_id, generation_id)
