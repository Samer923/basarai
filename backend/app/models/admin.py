from datetime import datetime

from pydantic import BaseModel


class GenerationStatusBreakdown(BaseModel):
    pending: int
    processing: int
    succeeded: int
    failed: int


class GenerationProviderBreakdown(BaseModel):
    openai: int
    gemini: int


class GenerationKindBreakdown(BaseModel):
    image: int
    video: int


class FailureCount(BaseModel):
    """How many Generations of each kind failed with one error code, over 30 days."""

    error_code: str
    image: int
    video: int


class AdminStatsResponse(BaseModel):
    total_accounts: int
    total_brands: int
    total_generations: int
    generations_by_status: GenerationStatusBreakdown
    generations_by_provider: GenerationProviderBreakdown
    generations_last_7d: int
    generations_last_30d: int
    brand_kits_complete: int
    active_provider_keys: int
    generations_by_kind: GenerationKindBreakdown
    video_spend_last_30d_usd: float
    """An estimate: succeeded videos by length times the Cost Estimate price table."""
    failures_last_30d: list[FailureCount]
    video_seconds_p50: float | None
    """Median time from sending a succeeded video to Google to its finish, over 30 days."""
    video_seconds_p90: float | None
    gemini_keys_without_video_access: int


class AdminBrandListItem(BaseModel):
    id: str
    name: str
    owner_user_id: str
    owner_full_name: str | None
    kit_status: str
    generation_count: int
    has_active_key: bool
    video_count: int = 0
    created_at: datetime


class AdminBrandsPage(BaseModel):
    items: list[AdminBrandListItem]
    page: int
    per_page: int
    total: int
