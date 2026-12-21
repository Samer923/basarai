from uuid import UUID

from fastapi import APIRouter, Depends

from app.core.auth import User, get_current_user
from app.core.supabase import get_service_client
from app.models.kit import KitResponse, UpsertKitRequest
from app.routers.service_errors import to_http_error
from app.services import brand_kits as kit_service
from app.services.errors import ServiceError

router = APIRouter(prefix="/brands/{brand_id}/kit", tags=["brand-kit"])


@router.get("", response_model=KitResponse)
async def get_kit(brand_id: UUID, current_user: User = Depends(get_current_user)):
    try:
        return kit_service.get_brand_kit(get_service_client(), current_user.id, brand_id)
    except ServiceError as e:
        raise to_http_error(e) from e


@router.put("", response_model=KitResponse)
async def upsert_kit(
    brand_id: UUID,
    body: UpsertKitRequest,
    current_user: User = Depends(get_current_user),
):
    # PUT replaces the whole Brand Kit: every answer is passed, omitted ones as empty.
    try:
        return kit_service.update_brand_kit(
            get_service_client(), current_user.id, brand_id, body.answers.model_dump()
        )
    except ServiceError as e:
        raise to_http_error(e) from e
