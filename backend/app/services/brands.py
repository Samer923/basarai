"""Operations on a User's Brands.

Every operation takes the signed-in User's internal id and only ever sees that
User's Brands: another User's Brand is reported as not found.
"""

import io
import logging
from urllib.parse import urlencode
from uuid import UUID

from PIL import Image
from postgrest.exceptions import APIError
from supabase import Client

from app.config import settings
from app.core.vault import delete_secret
from app.models.brand import BrandListItem, BrandResponse, _validate_brand_name
from app.services.errors import ConflictError, NotFoundError, ValidationError

logger = logging.getLogger(__name__)

MAX_LOGO_BYTES = 5 * 1024 * 1024
LOGO_MAX_SIZE = (512, 512)
_LOGO_FORMATS = {
    "PNG": ("png", "image/png"),
    "JPEG": ("jpg", "image/jpeg"),
    "WEBP": ("webp", "image/webp"),
}


def get_owned_brand_row(client: Client, user_id: str, brand_id: UUID | str) -> dict:
    result = (
        client.table("brands")
        .select("*")
        .eq("id", str(brand_id))
        .eq("owner_user_id", user_id)
        .maybe_single()
        .execute()
    )
    if result is None or result.data is None:
        raise NotFoundError("BRAND_NOT_FOUND", "Brand not found")
    return result.data


def build_logo_url(logo_path: str | None, updated_at: str | None = None) -> str | None:
    if logo_path is None:
        return None
    logo_url = f"{settings.SUPABASE_URL}/storage/v1/object/public/{settings.STORAGE_BUCKET}/{logo_path}"
    if updated_at:
        return f"{logo_url}?{urlencode({'v': updated_at})}"
    return logo_url


def _kit_status(client: Client, brand_id: str) -> str:
    result = (
        client.table("brand_kits")
        .select("status")
        .eq("brand_id", brand_id)
        .maybe_single()
        .execute()
    )
    if result is None or result.data is None:
        return "not_started"
    return result.data["status"]


def _brand_response(client: Client, row: dict) -> BrandResponse:
    return BrandResponse(
        id=row["id"],
        name=row["name"],
        logo_url=build_logo_url(row.get("logo_path"), row.get("updated_at")),
        kit_status=_kit_status(client, row["id"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _clean_name(name: str) -> str:
    try:
        return _validate_brand_name(name)
    except ValueError as e:
        raise ValidationError("VALIDATION_ERROR", str(e)) from e


def _is_duplicate_name(error: APIError) -> bool:
    return "uq_brands_owner_name_ci" in str(error) or "duplicate key" in str(error)


def create_brand(client: Client, user_id: str, name: str) -> BrandResponse:
    name = _clean_name(name)
    try:
        result = (
            client.table("brands")
            .insert({"owner_user_id": user_id, "name": name})
            .execute()
        )
    except APIError as e:
        if _is_duplicate_name(e):
            raise ConflictError(
                "DUPLICATE_BRAND_NAME", "A brand with this name already exists"
            ) from e
        raise
    return _brand_response(client, result.data[0])


def get_brand(client: Client, user_id: str, brand_id: UUID | str) -> BrandResponse:
    return _brand_response(client, get_owned_brand_row(client, user_id, brand_id))


def list_brands(client: Client, user_id: str) -> list[BrandListItem]:
    result = (
        client.table("brands")
        .select("*")
        .eq("owner_user_id", user_id)
        .order("created_at", desc=True)
        .execute()
    )
    rows = result.data or []
    kit_statuses: dict[str, str] = {}
    if rows:
        kit_result = (
            client.table("brand_kits")
            .select("brand_id, status")
            .in_("brand_id", [row["id"] for row in rows])
            .execute()
        )
        kit_statuses = {k["brand_id"]: k["status"] for k in kit_result.data or []}
    return [
        BrandListItem(
            id=row["id"],
            name=row["name"],
            logo_url=build_logo_url(row.get("logo_path"), row.get("updated_at")),
            kit_status=kit_statuses.get(row["id"], "not_started"),
            created_at=row["created_at"],
        )
        for row in rows
    ]


def rename_brand(client: Client, user_id: str, brand_id: UUID | str, name: str) -> BrandResponse:
    brand = get_owned_brand_row(client, user_id, brand_id)
    name = _clean_name(name)
    if name == brand["name"]:
        return _brand_response(client, brand)
    try:
        result = (
            client.table("brands")
            .update({"name": name})
            .eq("id", str(brand_id))
            .execute()
        )
    except APIError as e:
        if _is_duplicate_name(e):
            raise ConflictError(
                "DUPLICATE_BRAND_NAME", "A brand with this name already exists"
            ) from e
        raise
    return _brand_response(client, result.data[0])


def delete_brand(client: Client, user_id: str, brand_id: UUID | str, confirm_name: str) -> None:
    """Delete a Brand with its stored images, logo and Provider Key secrets."""
    brand = get_owned_brand_row(client, user_id, brand_id)
    if confirm_name != brand["name"]:
        raise ValidationError("NAME_MISMATCH", "Confirmation name does not match brand name")
    bucket = client.storage.from_(settings.STORAGE_BUCKET)

    gen_result = (
        client.table("generations")
        .select("image_path")
        .eq("brand_id", str(brand_id))
        .not_.is_("image_path", "null")
        .execute()
    )
    for gen in gen_result.data or []:
        try:
            bucket.remove([gen["image_path"]])
        except Exception as e:
            logger.warning(f"Failed to delete generation image {gen['image_path']}: {e}", exc_info=True)

    if brand.get("logo_path"):
        try:
            bucket.remove([brand["logo_path"]])
        except Exception as e:
            logger.warning(f"Failed to delete logo {brand['logo_path']}: {e}", exc_info=True)

    keys_result = (
        client.table("provider_keys")
        .select("vault_secret_id")
        .eq("brand_id", str(brand_id))
        .execute()
    )
    for key in keys_result.data or []:
        try:
            delete_secret(key["vault_secret_id"])
        except Exception as e:
            logger.warning(f"Failed to delete vault secret: {e}", exc_info=True)

    # DB cascade removes the Brand's kit, keys and generations rows.
    client.table("brands").delete().eq("id", str(brand_id)).execute()


def _remove_quietly(client: Client, path: str, context: str) -> None:
    try:
        client.storage.from_(settings.STORAGE_BUCKET).remove([path])
    except Exception as e:
        logger.warning(f"Failed to delete {context} {path}: {e}", exc_info=True)


def upload_logo(client: Client, user_id: str, brand_id: UUID | str, file_bytes: bytes) -> str:
    """Store a Brand's logo, resized to fit 512 px, and return its public URL."""
    brand = get_owned_brand_row(client, user_id, brand_id)

    if len(file_bytes) > MAX_LOGO_BYTES:
        raise ValidationError("VALIDATION_ERROR", "File size exceeds 5 MB limit")
    try:
        img = Image.open(io.BytesIO(file_bytes))
        img.thumbnail(LOGO_MAX_SIZE)
    except Exception as e:
        logger.warning(f"Image processing failed: {e}")
        raise ValidationError("VALIDATION_ERROR", "Invalid or corrupted image file") from e

    # Trust the decoded format, not the client's content type.
    if img.format not in _LOGO_FORMATS:
        raise ValidationError("INVALID_FILE_TYPE", "Only PNG, JPG, and WebP images are accepted")
    ext, mime_type = _LOGO_FORMATS[img.format]

    output = io.BytesIO()
    img.save(output, format=img.format)

    storage_path = f"brands/{brand_id}/logo.{ext}"
    old_logo_path = brand.get("logo_path")

    client.storage.from_(settings.STORAGE_BUCKET).upload(
        storage_path, output.getvalue(), {"content-type": mime_type, "upsert": "true"}
    )

    try:
        update_result = (
            client.table("brands").update({"logo_path": storage_path}).eq("id", str(brand_id)).execute()
        )
    except Exception:
        if old_logo_path != storage_path:
            _remove_quietly(client, storage_path, "uploaded logo after DB error")
        raise

    if old_logo_path and old_logo_path != storage_path:
        _remove_quietly(client, old_logo_path, "old logo")

    if not update_result.data:
        _remove_quietly(client, storage_path, "uploaded logo after missing brand update")
        raise NotFoundError("BRAND_NOT_FOUND", "Brand not found")

    return build_logo_url(storage_path, update_result.data[0].get("updated_at"))


def delete_logo(client: Client, user_id: str, brand_id: UUID | str) -> None:
    brand = get_owned_brand_row(client, user_id, brand_id)
    if not brand.get("logo_path"):
        raise NotFoundError("LOGO_NOT_FOUND", "Brand has no logo to delete")
    _remove_quietly(client, brand["logo_path"], "logo")
    client.table("brands").update({"logo_path": None}).eq("id", str(brand_id)).execute()
