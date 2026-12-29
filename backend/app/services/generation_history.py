"""A Brand's past Generations: browsing them page by page, opening one, deleting one.

Every operation takes the signed-in User's internal id; another User's Brand or
Generation is reported as not found. The history shows finished Generations only.
Listing it, or opening one, first records stale running Generations as failed (see
``generations.STALE_AFTER``), so a Generation whose run died still shows up.
"""

import base64
import json
import logging
from binascii import Error as BinasciiError
from datetime import datetime
from uuid import UUID

from storage3.exceptions import StorageException
from supabase import Client

from app.config import settings
from app.models.generation import (
    GenerationDetailResponse,
    GenerationHistoryItem,
    GenerationHistoryPage,
    GenerationHistoryStatusEnum,
    GenerationStatusEnum,
    ProviderEnum,
)
from app.services.brands import get_owned_brand_row
from app.services.errors import NotFoundError, UpstreamError, ValidationError
from app.services.generation_rows import download_filename, generation_fields
from app.services.generations import fail_if_stale, fail_stale_generations
from app.services.videos import cancel_running_video

logger = logging.getLogger(__name__)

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
    failed = row["status"] == GenerationStatusEnum.failed.value
    return GenerationHistoryItem(
        **{
            **generation_fields(row),
            "prompt_excerpt": _prompt_excerpt(row["prompt"]),
            "error_message": row.get("error_message") if failed else None,
        }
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
    fail_stale_generations(client, brand_id)

    query = (
        client.table("generations")
        .select("*")
        .eq("brand_id", str(brand_id))
        .in_("status", sorted(_HISTORY_STATUSES))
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


# -- one Generation -------------------------------------------------------------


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
    """One finished (or stale, now failed) Generation of the Brand; a running one is not found."""
    brand, row = _owned_generation_row(client, user_id, brand_id, generation_id)
    row = fail_if_stale(client, row)
    if row["status"] not in _HISTORY_STATUSES:
        raise NotFoundError("GENERATION_NOT_FOUND", "Generation not found")
    logger.info(
        "history detail brand_id=%s generation_id=%s status=%s",
        brand_id, generation_id, row["status"],
    )
    return GenerationDetailResponse(
        **generation_fields(row),
        provider_request_id=row.get("provider_request_id"),
        download_filename=download_filename(row, brand["name"]),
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


def _stored_files(row: dict) -> tuple[str, list[str]]:
    """The bucket and paths of a Generation's stored files: an image, or a clip and its first frame."""
    if row.get("kind") == "video":
        paths = [p for p in (row.get("video_path"), row.get("poster_path")) if p]
        return settings.VIDEO_STORAGE_BUCKET, paths
    return settings.STORAGE_BUCKET, [row["image_path"]] if row.get("image_path") else []


async def delete_generation(
    client: Client, user_id: str, brand_id: UUID | str, generation_id: UUID | str
) -> None:
    """Delete a Generation's stored files, then its row.

    A running video is first asked to stop at Google, best effort: the delete goes
    through even when that fails. Deleting an image keeps the videos made from it.
    """
    _brand, row = _owned_generation_row(client, user_id, brand_id, generation_id)
    await cancel_running_video(client, row)

    # The files go first so that a deleted image is never left publicly
    # reachable. If the row delete then fails, a retry heals it: removing an
    # already-missing file is not an error.
    bucket, paths = _stored_files(row)
    image_path = ", ".join(paths) or None
    if paths:
        try:
            client.storage.from_(bucket).remove(paths)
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
