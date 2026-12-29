"""Turning a stored Generation row into what callers see; shared by generating and the history."""

from datetime import datetime

from app.config import settings
from app.services.presets import build_download_filename


def build_public_url(path: str | None, bucket: str) -> str | None:
    if not path:
        return None
    return f"{settings.SUPABASE_URL}/storage/v1/object/public/{bucket}/{path}"


def build_public_image_url(image_path: str | None) -> str | None:
    return build_public_url(image_path, settings.STORAGE_BUCKET)


def as_datetime(value: str | datetime) -> datetime:
    """A row timestamp as a datetime: the database returns ISO strings."""
    return datetime.fromisoformat(value) if isinstance(value, str) else value


def download_filename(row: dict, brand_name: str) -> str | None:
    """The file name to download a succeeded Generation's image or MP4 under, else None."""
    is_video = row.get("kind") == "video"
    if not row.get("video_path" if is_video else "image_path") or not row.get("completed_at"):
        return None
    return build_download_filename(
        brand_name=brand_name,
        preset_identifier=row["platform_preset"],
        completed_at=as_datetime(row["completed_at"]),
        extension="mp4" if is_video else "png",
    )


def generation_fields(row: dict) -> dict:
    """The fields every Generation response model shares, taken from a row."""
    return {
        "id": row["id"],
        "prompt": row["prompt"],
        "provider": row["provider"],
        "model": row["model"],
        "kind": row["kind"],
        "platform_preset": row["platform_preset"],
        "width": row["width"],
        "height": row["height"],
        "logo_mode": row["logo_mode"],
        "status": row["status"],
        "image_url": build_public_image_url(row.get("image_path")),
        "video_url": build_public_url(row.get("video_path"), settings.VIDEO_STORAGE_BUCKET),
        "poster_url": build_public_url(row.get("poster_path"), settings.VIDEO_STORAGE_BUCKET),
        "length_seconds": row.get("length_seconds"),
        "start_image_generation_id": row.get("start_image_generation_id"),
        "cost_estimate_usd": (
            float(row["cost_estimate_usd"]) if row.get("cost_estimate_usd") is not None else None
        ),
        "warnings": list(row.get("warnings") or []),
        "error_code": row.get("error_code"),
        "error_message": row.get("error_message"),
        "created_at": row["created_at"],
        "completed_at": row.get("completed_at"),
    }
