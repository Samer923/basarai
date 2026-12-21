from uuid import UUID

from fastapi import APIRouter, Depends, File, UploadFile, status

from app.core.auth import User, get_current_user
from app.core.supabase import get_service_client
from app.models.brand import (
    BrandListItem,
    BrandResponse,
    CreateBrandRequest,
    DeleteBrandRequest,
    LogoUploadResponse,
    UpdateBrandRequest,
)
from app.routers.service_errors import to_http_error
from app.services import brands as brand_service
from app.services.errors import ServiceError

router = APIRouter(prefix="/brands", tags=["brands"])


@router.post("", response_model=BrandResponse, status_code=status.HTTP_201_CREATED)
async def create_brand(
    body: CreateBrandRequest, current_user: User = Depends(get_current_user)
):
    try:
        return brand_service.create_brand(get_service_client(), current_user.id, body.name)
    except ServiceError as e:
        raise to_http_error(e) from e


@router.get("", response_model=list[BrandListItem])
async def list_brands(current_user: User = Depends(get_current_user)):
    return brand_service.list_brands(get_service_client(), current_user.id)


@router.get("/{brand_id}", response_model=BrandResponse)
async def get_brand(brand_id: UUID, current_user: User = Depends(get_current_user)):
    try:
        return brand_service.get_brand(get_service_client(), current_user.id, brand_id)
    except ServiceError as e:
        raise to_http_error(e) from e


@router.patch("/{brand_id}", response_model=BrandResponse)
async def update_brand(
    brand_id: UUID,
    body: UpdateBrandRequest,
    current_user: User = Depends(get_current_user),
):
    try:
        return brand_service.rename_brand(get_service_client(), current_user.id, brand_id, body.name)
    except ServiceError as e:
        raise to_http_error(e) from e


@router.delete("/{brand_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_brand(
    brand_id: UUID,
    body: DeleteBrandRequest,
    current_user: User = Depends(get_current_user),
):
    try:
        brand_service.delete_brand(get_service_client(), current_user.id, brand_id, body.confirm_name)
    except ServiceError as e:
        raise to_http_error(e) from e


@router.post("/{brand_id}/logo", response_model=LogoUploadResponse)
async def upload_logo(
    brand_id: UUID,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
):
    file_bytes = await file.read()
    try:
        logo_url = brand_service.upload_logo(get_service_client(), current_user.id, brand_id, file_bytes)
    except ServiceError as e:
        raise to_http_error(e) from e
    return LogoUploadResponse(logo_url=logo_url)


@router.delete("/{brand_id}/logo", status_code=status.HTTP_204_NO_CONTENT)
async def delete_logo(brand_id: UUID, current_user: User = Depends(get_current_user)):
    try:
        brand_service.delete_logo(get_service_client(), current_user.id, brand_id)
    except ServiceError as e:
        raise to_http_error(e) from e
