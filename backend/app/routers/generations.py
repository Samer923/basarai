from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.core.auth import User, get_current_user
from app.core.supabase import get_service_client
from app.models.generation import (
    GenerateRequest,
    GenerationDetailResponse,
    GenerationHistoryPage,
    GenerationOptions,
    GenerationResponse,
    VideoRequest,
)
from app.services import generation_history
from app.services import generations as generation_service
from app.services import videos as video_service
from app.services.brands import get_owned_brand_row
from app.services.generation_rows import download_filename, generation_fields
from app.services.presets import generation_options

router = APIRouter(prefix="/brands/{brand_id}", tags=["generations"])

# Outside /brands/{brand_id}: the options are the same for every Brand.
options_router = APIRouter(tags=["generations"])


@options_router.get("/generation-options", response_model=GenerationOptions)
async def list_generation_options(
    _current_user: User = Depends(get_current_user),
) -> GenerationOptions:
    return generation_options()


@router.post("/generate", response_model=GenerationResponse)
async def generate_image(
    brand_id: UUID,
    body: GenerateRequest,
    current_user: User = Depends(get_current_user),
) -> GenerationResponse:
    return await generation_service.generate(get_service_client(), current_user.id, brand_id, body)


@router.post("/generate-video", response_model=GenerationResponse, status_code=202)
async def generate_video(
    brand_id: UUID,
    body: VideoRequest,
    current_user: User = Depends(get_current_user),
) -> GenerationResponse:
    """Start a video and return it ``pending``; fetch it until it has finished."""
    client = get_service_client()
    brand = get_owned_brand_row(client, current_user.id, brand_id)
    row = await video_service.start_video_generation(client, current_user.id, brand_id, body)
    return GenerationResponse(
        **generation_fields(row), download_filename=download_filename(row, brand["name"])
    )


@router.post("/video-access/check-again", status_code=204)
async def check_video_access_again(
    brand_id: UUID,
    current_user: User = Depends(get_current_user),
) -> None:
    """Forget that the Brand's Gemini key can't make videos; the next video tests it."""
    video_service.check_video_access_again(get_service_client(), current_user.id, brand_id)


@router.get("/generations", response_model=GenerationHistoryPage)
async def list_generation_history(
    brand_id: UUID,
    current_user: User = Depends(get_current_user),
    provider: str | None = Query(None),
    status: str | None = Query(None),
    kind: str | None = Query(None),
    cursor: str | None = Query(None),
) -> GenerationHistoryPage:
    return generation_history.list_generations(
        get_service_client(),
        current_user.id,
        brand_id,
        provider=provider,
        status=status,
        kind=kind,
        cursor=cursor,
    )


@router.get("/generations/{generation_id}", response_model=GenerationDetailResponse)
async def get_generation_detail(
    brand_id: UUID,
    generation_id: UUID,
    current_user: User = Depends(get_current_user),
) -> GenerationDetailResponse:
    return generation_history.get_generation(
        get_service_client(), current_user.id, brand_id, generation_id
    )


@router.delete("/generations/{generation_id}", status_code=204)
async def delete_generation(
    brand_id: UUID,
    generation_id: UUID,
    current_user: User = Depends(get_current_user),
) -> None:
    await generation_history.delete_generation(
        get_service_client(), current_user.id, brand_id, generation_id
    )
