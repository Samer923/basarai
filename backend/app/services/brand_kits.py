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


def _stored_answers(row: dict | None) -> dict[str, Any]:
    """The answers as stored, unvalidated: a stored Kit may break today's rules."""
    row = row or {}
    answers = {field: row.get(field) for field in _ANSWER_FIELDS}
    answers["colors"] = answers["colors"] or []
    return answers


def _kit_response(brand: dict, row: dict | None) -> KitResponse:
    answers = KitAnswers(**_stored_answers(row))
    row = row or {}
    return KitResponse(
        brand_id=brand["id"],
        brand_name=brand["name"],
        answers=answers,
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
    # Only the merged result is validated, so a stored Kit that breaks today's
    # rules can still be replaced.
    answers = _validated_answers({**_stored_answers(existing), **changes}).model_dump(mode="json")

    new_status = derive_status(**answers)
    summary = derive_summary(brand_name=brand["name"], **answers)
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
        **answers,
        "summary": summary,
        "status": new_status.value,
        "completed_at": completed_at,
    }
    result = client.table("brand_kits").upsert(payload, on_conflict="brand_id").execute()
    row = result.data[0] if result.data else None
    return _kit_response(brand, row)
