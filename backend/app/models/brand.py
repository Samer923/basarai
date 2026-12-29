from datetime import datetime

from pydantic import BaseModel, field_validator

from app.models.generation import ProviderEnum


def validate_brand_name(v: str) -> str:
    v = v.strip()
    if len(v) < 2 or len(v) > 120:
        raise ValueError("Brand name must be between 2 and 120 characters")
    return v


class CreateBrandRequest(BaseModel):
    name: str

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        return validate_brand_name(v)


class UpdateBrandRequest(BaseModel):
    name: str

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        return validate_brand_name(v)


class BrandResponse(BaseModel):
    id: str
    name: str
    logo_url: str | None = None
    kit_status: str = "not_started"
    created_at: datetime
    updated_at: datetime


class BrandListItem(BaseModel):
    id: str
    name: str
    logo_url: str | None = None
    kit_status: str = "not_started"
    created_at: datetime


class DeleteBrandRequest(BaseModel):
    confirm_name: str


class LogoUploadResponse(BaseModel):
    logo_url: str


class BrandOverview(BaseModel):
    """What an Agent sees of a Brand when choosing one to work with."""

    id: str
    name: str
    kit_status: str = "not_started"
    has_active_provider_key: bool
    active_providers: list[ProviderEnum]
