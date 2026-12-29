from datetime import UTC, datetime

import pytest
from fastapi import HTTPException

from app.models.admin import AdminBrandListItem, AdminBrandsPage
from app.routers.admin import _brands_range, _to_stats_response
from app.services.presets import video_cost_estimate_usd


def _make_admin_stats_row(**overrides):
    base = {
        "total_accounts": 12,
        "total_brands": 19,
        "total_generations": 40,
        "generations_pending": 3,
        "generations_processing": 2,
        "generations_succeeded": 29,
        "generations_failed": 6,
        "generations_openai": 23,
        "generations_gemini": 17,
        "generations_last_7d": 11,
        "generations_last_30d": 34,
        "brand_kits_complete": 15,
        "active_provider_keys": 8,
        "generations_image": 31,
        "generations_video": 9,
        "videos_succeeded_last_30d_by_length": {"4": 2, "8": 5, "12": 1},
        "failures_last_30d": [
            {"error_code": "CONTENT_POLICY", "image": 2, "video": 1},
            {"error_code": "VIDEO_NOT_AVAILABLE", "image": 0, "video": 3},
        ],
        "video_seconds_p50": 41.5,
        "video_seconds_p90": 132.0,
        "gemini_keys_without_video_access": 2,
    }
    base.update(overrides)
    return base


def test_admin_stats_response_maps_flat_view_row_to_nested_breakdowns():
    stats = _to_stats_response(_make_admin_stats_row())

    assert stats.total_accounts == 12
    assert stats.total_brands == 19
    assert stats.total_generations == 40
    assert stats.generations_by_status.pending == 3
    assert stats.generations_by_status.processing == 2
    assert stats.generations_by_status.succeeded == 29
    assert stats.generations_by_status.failed == 6
    assert stats.generations_by_provider.openai == 23
    assert stats.generations_by_provider.gemini == 17
    assert stats.generations_last_7d == 11
    assert stats.generations_last_30d == 34
    assert stats.brand_kits_complete == 15
    assert stats.active_provider_keys == 8
    assert (
        stats.generations_by_status.pending
        + stats.generations_by_status.processing
        + stats.generations_by_status.succeeded
        + stats.generations_by_status.failed
        == stats.total_generations
    )
    assert (
        stats.generations_by_provider.openai
        + stats.generations_by_provider.gemini
        == stats.total_generations
    )


def test_admin_stats_count_images_and_videos_beside_the_total():
    stats = _to_stats_response(_make_admin_stats_row())

    assert (stats.generations_by_kind.image, stats.generations_by_kind.video) == (31, 9)
    assert stats.generations_by_kind.image + stats.generations_by_kind.video == stats.total_generations


def test_video_spend_is_succeeded_videos_by_length_times_the_cost_estimate_price_table():
    stats = _to_stats_response(_make_admin_stats_row())

    # 2 x $0.28 + 5 x $0.56 + 1 x $0.83, the same prices as each video's Cost Estimate.
    expected = (
        2 * video_cost_estimate_usd(4) + 5 * video_cost_estimate_usd(8) + video_cost_estimate_usd(12)
    )
    assert stats.video_spend_last_30d_usd == pytest.approx(4.19)
    assert stats.video_spend_last_30d_usd == pytest.approx(float(expected))


def test_failures_are_one_row_per_error_code_with_images_and_videos():
    stats = _to_stats_response(_make_admin_stats_row())

    assert [(f.error_code, f.image, f.video) for f in stats.failures_last_30d] == [
        ("CONTENT_POLICY", 2, 1),
        ("VIDEO_NOT_AVAILABLE", 0, 3),
    ]


def test_video_times_and_flagged_keys_are_reported_and_empty_without_videos():
    stats = _to_stats_response(_make_admin_stats_row())
    empty = _to_stats_response(_make_admin_stats_row(
        videos_succeeded_last_30d_by_length={}, failures_last_30d=[],
        video_seconds_p50=None, video_seconds_p90=None, gemini_keys_without_video_access=0,
    ))

    assert (stats.video_seconds_p50, stats.video_seconds_p90) == (41.5, 132.0)
    assert stats.gemini_keys_without_video_access == 2
    assert (empty.video_spend_last_30d_usd, empty.failures_last_30d) == (0, [])
    assert (empty.video_seconds_p50, empty.video_seconds_p90) == (None, None)


def _make_admin_brand_item(**overrides):
    base = {
        "id": "00000000-0000-0000-0000-000000000001",
        "name": "Acme",
        "owner_user_id": "00000000-0000-0000-0000-000000000010",
        "owner_full_name": "Ada Lovelace",
        "kit_status": "complete",
        "generation_count": 4,
        "has_active_key": True,
        "video_count": 1,
        "created_at": datetime(2026, 6, 19, 12, 30, tzinfo=UTC),
    }
    base.update(overrides)
    return AdminBrandListItem(**base)


def test_admin_brands_page_shape():
    first = _make_admin_brand_item()
    second = _make_admin_brand_item(
        id="00000000-0000-0000-0000-000000000002",
        owner_full_name=None,
        generation_count=0,
        has_active_key=False,
    )

    page = AdminBrandsPage(items=[first, second], page=2, per_page=24, total=50)

    assert page.items == [first, second]
    assert first.video_count == 1
    assert page.page == 2
    assert page.per_page == 24
    assert page.total == 50


@pytest.mark.parametrize(
    ("page", "per_page", "expected"),
    [
        (1, 24, (0, 23)),
        (2, 24, (24, 47)),
        (3, 10, (20, 29)),
    ],
)
def test_brands_range_returns_inclusive_postgrest_range(page, per_page, expected):
    assert _brands_range(page, per_page) == expected


@pytest.mark.parametrize(
    ("page", "per_page"),
    [
        (0, 24),
        (1, 0),
        (1, 101),
    ],
)
def test_brands_range_rejects_out_of_bounds_values(page, per_page):
    with pytest.raises(HTTPException) as exc:
        _brands_range(page, per_page)

    assert exc.value.detail["error"]["code"] == "VALIDATION_ERROR"
