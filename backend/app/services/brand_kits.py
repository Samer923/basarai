"""Reading and updating a Brand's Brand Kit.

Every operation takes the signed-in User's internal id; another User's Brand is
reported as not found.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pydantic
from supabase import Client

from app.models.kit import KitAnswers, KitResponse, KitStatusEnum
from app.services.brands import get_owned_brand_row
from app.services.errors import ValidationError
from app.services.kit_summary import derive_status, derive_summary

_ANSWER_FIELDS = tuple(KitAnswers.model_fields)


def _fetch_kit_row(client: Client, brand_id: UUID | str) -> dict | None:
    result = (
        client.table("brand_kits")
        .select("*")
        .eq("brand_id", str(brand_id))
        .maybe_single()
        .execute()
    )
    return result.data if result is not None else None


def _answers_from_row(row: dict | None) -> KitAnswers:
    if row is None:
        return KitAnswers()
    return KitAnswers(
        tagline=row.get("tagline"),
        tone=row.get("tone"),
        audience=row.get("audience"),
        colors=row.get("colors") or [],
        avoid_words=row.get("avoid_words"),
    )


def _kit_response(brand: dict, row: dict | None) -> KitResponse:
    if row is None:
        return KitResponse(
            brand_id=brand["id"],
            brand_name=brand["name"],
            answers=KitAnswers(),
            summary=None,
            status=KitStatusEnum.not_started,
            completed_at=None,
            updated_at=None,
        )
    return KitResponse(
        brand_id=brand["id"],
        brand_name=brand["name"],
        answers=_answers_from_row(row),
        summary=row.get("summary"),
        status=row.get("status", KitStatusEnum.not_started),
        completed_at=row.get("completed_at"),
        updated_at=row.get("updated_at"),
    )


def _validated_answers(merged: dict[str, Any]) -> KitAnswers:
    try:
        return KitAnswers(**merged)
    except pydantic.ValidationError as e:
        first = e.errors()[0]
        field = ".".join(str(part) for part in first["loc"][:1]) or "answers"
        reason = first["msg"].removeprefix("Value error, ")
        raise ValidationError("VALIDATION_ERROR", f"{field}: {reason}") from e


def get_brand_kit(client: Client, user_id: str, brand_id: UUID | str) -> KitResponse:
    brand = get_owned_brand_row(client, user_id, brand_id)
    return _kit_response(brand, _fetch_kit_row(client, brand_id))


def update_brand_kit(
    client: Client, user_id: str, brand_id: UUID | str, changes: dict[str, Any]
) -> KitResponse:
    """Change the given answers, keep the rest, and rebuild summary and status."""
    brand = get_owned_brand_row(client, user_id, brand_id)

    unknown = [key for key in changes if key not in _ANSWER_FIELDS]
    if unknown:
        raise ValidationError(
            "VALIDATION_ERROR",
            f"{unknown[0]}: not a Brand Kit answer (expected one of {', '.join(_ANSWER_FIELDS)})",
        )

    existing = _fetch_kit_row(client, brand_id)
    # Merge with the raw stored answers: only the merged result is validated, so a
    # stored Kit that breaks today's rules can still be replaced.
    stored = {field: (existing or {}).get(field) for field in _ANSWER_FIELDS}
    stored["colors"] = stored["colors"] or []
    merged = {**stored, **changes}
    a = _validated_answers(merged)
    tone = a.tone.value if a.tone else None

    new_status = derive_status(
        tagline=a.tagline, tone=tone, audience=a.audience, colors=a.colors, avoid_words=a.avoid_words
    )
    summary = derive_summary(
        brand_name=brand["name"],
        tagline=a.tagline,
        tone=tone,
        audience=a.audience,
        colors=a.colors,
        avoid_words=a.avoid_words,
    )
    if new_status != KitStatusEnum.complete:
        completed_at = None
    elif (
        existing
        and existing.get("status") == KitStatusEnum.complete.value
        and existing.get("completed_at") is not None
    ):
        completed_at = existing["completed_at"]
    else:
        completed_at = datetime.now(UTC).isoformat()

    payload = {
        "brand_id": str(brand_id),
        "tagline": a.tagline,
        "tone": tone,
        "audience": a.audience,
        "colors": a.colors,
        "avoid_words": a.avoid_words,
        "summary": summary,
        "status": new_status.value,
        "completed_at": completed_at,
    }
    result = client.table("brand_kits").upsert(payload, on_conflict="brand_id").execute()
    row = result.data[0] if result.data else None
    return _kit_response(brand, row)
