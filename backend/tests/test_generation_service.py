import base64
import io
import json

import pytest
from PIL import Image

from app.config import settings
from app.core import vault
from app.models.generation import GenerateRequest
from app.services import generation_history, generations
from app.services.errors import (
    InternalError,
    NotFoundError,
    UpstreamError,
    ValidationError,
)
from app.services.providers.base import ProviderError, ProviderResult
from tests.fake_supabase import FakeSupabaseClient

OWNER = "user-owner"
STRANGER = "user-stranger"


def _png(size=(64, 64), color="red") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format="PNG")
    return out.getvalue()


class FakeImageProvider:
    """Stands in for OpenAI and Gemini: returns a PNG, or raises what it is told to."""

    def __init__(self):
        self.calls: list[dict] = []
        self.error: Exception | None = None
        self.image_bytes = _png((256, 256))

    def _result(self, **kwargs) -> ProviderResult:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return ProviderResult(image_bytes=self.image_bytes, request_id="req_fake")

    async def openai(self, **kwargs) -> ProviderResult:
        return self._result(provider="openai", **kwargs)

    def gemini(self, **kwargs) -> ProviderResult:
        return self._result(provider="gemini", **kwargs)


@pytest.fixture
def db(monkeypatch):
    fake = FakeSupabaseClient()
    monkeypatch.setattr(vault, "get_service_client", lambda: fake)
    return fake


@pytest.fixture
def provider(monkeypatch):
    fake = FakeImageProvider()
    monkeypatch.setattr(generations, "openai_generate", fake.openai)
    monkeypatch.setattr(generations, "gemini_generate", fake.gemini)
    return fake


@pytest.fixture
def brand(db):
    brand = db.seed("brands", owner_user_id=OWNER, name="Coffee Co", logo_path=None)
    for name in ("openai", "gemini"):
        db.vault_secrets[f"secret-{name}"] = f"sk-{name}"
        db.seed(
            "provider_keys",
            brand_id=brand["id"],
            provider=name,
            is_active=True,
            vault_secret_id=f"secret-{name}",
        )
    return brand


def _request(**overrides) -> GenerateRequest:
    body = {
        "prompt": "A latte on a wooden table",
        "provider": "openai",
        "platform_preset": "instagram_post",
        "logo_mode": "none",
        **overrides,
    }
    return GenerateRequest(**body)


def _stored(db, path):
    return db.storage_objects.get((settings.STORAGE_BUCKET, path))


# -- generate -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_generate_with_openai_stores_a_png_and_succeeds(db, provider, brand):
    result = await generations.generate(db, OWNER, brand["id"], _request())

    assert result.status == "succeeded"
    assert result.model == "gpt-image-2"
    [row] = db.rows("generations")
    assert row["status"] == "succeeded"
    assert row["provider_request_id"] == "req_fake"
    image = Image.open(io.BytesIO(_stored(db, row["image_path"])))
    assert (image.format, image.size) == ("PNG", (1080, 1080))
    assert provider.calls[0]["api_key"] == "sk-openai"


@pytest.mark.asyncio
async def test_generate_composes_a_complete_brand_kit_into_the_prompt(db, provider, brand):
    db.seed(
        "brand_kits",
        brand_id=brand["id"],
        status="complete",
        tagline="Slow mornings, strong coffee",
        tone="warm",
        audience="Remote workers",
        colors=["#6F4E37"],
        avoid_words="cheap",
    )

    await generations.generate(db, OWNER, brand["id"], _request())

    prompt = provider.calls[0]["prompt"]
    assert "Slow mornings, strong coffee" in prompt
    assert "#6F4E37" in prompt


@pytest.mark.asyncio
async def test_generate_ignores_an_incomplete_brand_kit(db, provider, brand):
    db.seed("brand_kits", brand_id=brand["id"], status="in_progress", tagline="Draft tagline")

    result = await generations.generate(db, OWNER, brand["id"], _request())

    assert result.status == "succeeded"
    assert "Draft tagline" not in provider.calls[0]["prompt"]


@pytest.mark.asyncio
async def test_generate_with_gemini_uses_the_gemini_key_and_aspect_ratio(db, provider, brand):
    result = await generations.generate(
        db, OWNER, brand["id"], _request(provider="gemini", platform_preset="instagram_story")
    )

    assert result.status == "succeeded"
    call = provider.calls[0]
    assert (call["provider"], call["api_key"], call["aspect_ratio"]) == ("gemini", "sk-gemini", "9:16")
    [row] = db.rows("generations")
    image = Image.open(io.BytesIO(_stored(db, row["image_path"])))
    assert image.size == (1080, 1920)


@pytest.mark.asyncio
async def test_generate_for_another_users_brand_is_not_found(db, provider, brand):
    with pytest.raises(NotFoundError) as exc:
        await generations.generate(db, STRANGER, brand["id"], _request())

    assert exc.value.code == "BRAND_NOT_FOUND"
    assert db.rows("generations") == []
    assert provider.calls == []


@pytest.mark.asyncio
async def test_generate_without_an_active_key_is_refused_before_storing(db, provider, brand):
    db.tables["provider_keys"] = [k for k in db.tables["provider_keys"] if k["provider"] != "gemini"]

    with pytest.raises(ValidationError) as exc:
        await generations.generate(db, OWNER, brand["id"], _request(provider="gemini"))

    assert exc.value.code == "NO_ACTIVE_KEY"
    assert db.rows("generations") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("logo_mode", ["watermark", "both"])
async def test_generate_a_watermark_without_a_logo_is_refused(db, provider, brand, logo_mode):
    with pytest.raises(ValidationError) as exc:
        await generations.generate(db, OWNER, brand["id"], _request(logo_mode=logo_mode))

    assert exc.value.code == "LOGO_REQUIRED"
    assert db.rows("generations") == []


@pytest.mark.asyncio
async def test_generate_a_watermark_stamps_the_logo(db, provider, brand):
    logo_path = f"brands/{brand['id']}/logo.png"
    db.storage_objects[(settings.STORAGE_BUCKET, logo_path)] = _png((32, 32), "blue")
    db.tables["brands"][0]["logo_path"] = logo_path
    plain = await generations.generate(db, OWNER, brand["id"], _request())

    stamped = await generations.generate(db, OWNER, brand["id"], _request(logo_mode="watermark"))

    rows = {row["id"]: row for row in db.rows("generations")}
    assert stamped.status == "succeeded"
    assert _stored(db, rows[stamped.id]["image_path"]) != _stored(db, rows[plain.id]["image_path"])


@pytest.mark.asyncio
async def test_a_provider_failure_is_recorded_and_raised(db, provider, brand):
    provider.error = ProviderError("RATE_LIMIT", "Rate limit exceeded")

    with pytest.raises(UpstreamError) as exc:
        await generations.generate(db, OWNER, brand["id"], _request())

    assert (exc.value.code, exc.value.message) == ("RATE_LIMIT", "Rate limit exceeded")
    [row] = db.rows("generations")
    assert (row["status"], row["error_code"], row.get("image_path")) == ("failed", "RATE_LIMIT", None)
    assert row["completed_at"]


@pytest.mark.asyncio
async def test_an_unexpected_failure_is_recorded_without_details(db, provider, brand):
    provider.image_bytes = b"not an image"

    with pytest.raises(InternalError) as exc:
        await generations.generate(db, OWNER, brand["id"], _request())

    assert exc.value.message == "Something went wrong. Please try again."
    [row] = db.rows("generations")
    assert (row["status"], row["error_code"]) == ("failed", "INTERNAL_ERROR")


# -- start, then run ----------------------------------------------------------


@pytest.mark.asyncio
async def test_a_started_generation_is_pending_until_it_runs(db, provider, brand):
    started = generations.start_generation(db, OWNER, brand["id"], _request())

    assert started["status"] == "pending"
    assert provider.calls == []

    finished = await generations.run_generation(db, started["id"])

    assert finished["status"] == "succeeded"
    assert db.rows("generations")[0]["status"] == "succeeded"


# -- history ------------------------------------------------------------------


def _seed_generation(db, brand, **overrides) -> dict:
    row = {
        "brand_id": brand["id"],
        "prompt": "A latte on a wooden table",
        "provider": "openai",
        "model": "gpt-image-2",
        "platform_preset": "instagram_post",
        "width": 1080,
        "height": 1080,
        "logo_mode": "none",
        "status": "succeeded",
        "image_path": None,
        "error_code": None,
        "error_message": None,
        "completed_at": "2026-06-07T12:30:15+00:00",
        "provider_request_id": "req_abc",
        **overrides,
    }
    return db.seed("generations", **row)


def test_history_lists_only_finished_generations_newest_first(db, brand):
    old = _seed_generation(db, brand, created_at="2026-06-01T10:00:00+00:00")
    new = _seed_generation(
        db, brand, created_at="2026-06-02T10:00:00+00:00", status="failed",
        error_code="RATE_LIMIT", error_message="Rate limit exceeded",
    )
    # Still running (recent): left out. A stale one would be listed as failed.
    _seed_generation(db, brand, status="processing")

    page = generation_history.list_generations(db, OWNER, brand["id"])

    assert [item.id for item in page.items] == [new["id"], old["id"]]
    assert page.items[0].error_message == "Rate limit exceeded"
    assert page.next_cursor is None


def test_history_pages_through_every_generation_once(db, brand):
    rows = [
        _seed_generation(db, brand, created_at=f"2026-06-01T10:{minute:02d}:00+00:00")
        for minute in range(50)
    ]
    # Two Generations started in the same instant still page apart.
    rows.append(_seed_generation(db, brand, created_at="2026-06-01T10:49:00+00:00"))

    seen, cursor = [], None
    while True:
        page = generation_history.list_generations(db, OWNER, brand["id"], cursor=cursor)
        seen += [item.id for item in page.items]
        cursor = page.next_cursor
        if cursor is None:
            break

    assert len(seen) == len(rows) == len(set(seen))
    assert set(seen) == {row["id"] for row in rows}


def test_history_filters_by_provider_and_outcome(db, brand):
    gemini_ok = _seed_generation(db, brand, provider="gemini")
    _seed_generation(db, brand, provider="openai")
    gemini_failed = _seed_generation(db, brand, provider="gemini", status="failed")

    succeeded = generation_history.list_generations(db, OWNER, brand["id"], provider="gemini", status="succeeded")
    failed = generation_history.list_generations(db, OWNER, brand["id"], status="failed")

    assert [item.id for item in succeeded.items] == [gemini_ok["id"]]
    assert [item.id for item in failed.items] == [gemini_failed["id"]]


def test_history_shows_a_prompt_excerpt(db, brand):
    _seed_generation(db, brand, prompt="word " * 100)

    [item] = generation_history.list_generations(db, OWNER, brand["id"]).items

    assert len(item.prompt_excerpt) == 120
    assert item.prompt_excerpt.endswith("…")


def _cursor(payload) -> str:
    raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return base64.urlsafe_b64encode(raw).decode()


@pytest.mark.parametrize(
    "filters",
    [
        {"provider": "dalle"},
        {"status": "pending"},
        {"cursor": "not-a-cursor!!"},
        {"cursor": _cursor(b"not json")},
        {"cursor": _cursor({"wrong": 1})},
        {"cursor": _cursor({"c": 1, "i": "00000000-0000-0000-0000-000000000001"})},
        {"cursor": _cursor({"c": "2026-06-07T12:30:00Z", "i": 1})},
        {"cursor": _cursor({"c": "not-a-date", "i": "00000000-0000-0000-0000-000000000001"})},
        {"cursor": _cursor({"c": "2026-06-07T12:30:00Z", "i": "not-a-uuid"})},
    ],
)
def test_history_refuses_an_unknown_filter_or_cursor(db, brand, filters):
    with pytest.raises(ValidationError) as exc:
        generation_history.list_generations(db, OWNER, brand["id"], **filters)

    assert exc.value.code == "VALIDATION_ERROR"


def test_history_of_another_users_brand_is_not_found(db, brand):
    _seed_generation(db, brand)

    with pytest.raises(NotFoundError) as exc:
        generation_history.list_generations(db, STRANGER, brand["id"])

    assert exc.value.code == "BRAND_NOT_FOUND"


# -- detail -------------------------------------------------------------------


def test_detail_returns_a_finished_generation(db, brand):
    row = _seed_generation(db, brand, image_path=f"brands/{brand['id']}/generations/x.png")

    detail = generation_history.get_generation(db, OWNER, brand["id"], row["id"])

    assert detail.id == row["id"]
    assert detail.provider_request_id == "req_abc"
    assert detail.image_url.endswith(f"brands/{brand['id']}/generations/x.png")
    assert detail.download_filename.endswith(".png")


def test_detail_of_a_failed_generation_has_its_error_and_no_download(db, brand):
    row = _seed_generation(db, brand, status="failed", error_code="RATE_LIMIT", error_message="Slow down")

    detail = generation_history.get_generation(db, OWNER, brand["id"], row["id"])

    assert (detail.error_code, detail.error_message) == ("RATE_LIMIT", "Slow down")
    assert detail.image_url is None
    assert detail.download_filename is None


@pytest.mark.parametrize("status", ["pending", "processing"])
def test_detail_of_an_unfinished_generation_is_not_found(db, brand, status):
    row = _seed_generation(db, brand, status=status)

    with pytest.raises(NotFoundError) as exc:
        generation_history.get_generation(db, OWNER, brand["id"], row["id"])

    assert exc.value.code == "GENERATION_NOT_FOUND"


def test_detail_of_another_users_generation_is_not_found(db, brand):
    row = _seed_generation(db, brand)

    with pytest.raises(NotFoundError) as exc:
        generation_history.get_generation(db, STRANGER, brand["id"], row["id"])

    assert exc.value.code == "BRAND_NOT_FOUND"


def test_detail_of_a_generation_in_another_brand_is_not_found(db, brand):
    other = db.seed("brands", owner_user_id=OWNER, name="Tea Co")
    row = _seed_generation(db, other)

    with pytest.raises(NotFoundError) as exc:
        generation_history.get_generation(db, OWNER, brand["id"], row["id"])

    assert exc.value.code == "GENERATION_NOT_FOUND"


# -- delete -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_delete_removes_the_row_and_the_stored_image(db, brand):
    path = f"brands/{brand['id']}/generations/x.png"
    db.storage_objects[(settings.STORAGE_BUCKET, path)] = _png()
    row = _seed_generation(db, brand, image_path=path)
    kept = _seed_generation(db, brand)

    await generation_history.delete_generation(db, OWNER, brand["id"], row["id"])

    assert [r["id"] for r in db.rows("generations")] == [kept["id"]]
    assert _stored(db, path) is None


@pytest.mark.asyncio
async def test_delete_a_failed_generation_without_an_image(db, brand):
    row = _seed_generation(db, brand, status="failed", image_path=None)

    await generation_history.delete_generation(db, OWNER, brand["id"], row["id"])

    assert db.rows("generations") == []


@pytest.mark.asyncio
async def test_delete_when_the_image_is_already_gone_still_removes_the_row(db, brand):
    row = _seed_generation(db, brand, image_path="brands/x/generations/x.png")
    db.fail_storage_removal("Object not found", status=404)

    await generation_history.delete_generation(db, OWNER, brand["id"], row["id"])

    assert db.rows("generations") == []


@pytest.mark.asyncio
async def test_delete_when_storage_fails_keeps_the_row(db, brand):
    row = _seed_generation(db, brand, image_path="brands/x/generations/x.png")
    db.fail_storage_removal()

    with pytest.raises(UpstreamError) as exc:
        await generation_history.delete_generation(db, OWNER, brand["id"], row["id"])

    assert exc.value.code == "STORAGE_DELETE_FAILED"
    assert len(db.rows("generations")) == 1


@pytest.mark.asyncio
async def test_delete_another_users_generation_is_not_found(db, brand):
    path = f"brands/{brand['id']}/generations/x.png"
    db.storage_objects[(settings.STORAGE_BUCKET, path)] = _png()
    row = _seed_generation(db, brand, image_path=path)

    with pytest.raises(NotFoundError):
        await generation_history.delete_generation(db, STRANGER, brand["id"], row["id"])

    assert len(db.rows("generations")) == 1
    assert _stored(db, path) is not None


@pytest.mark.asyncio
async def test_delete_a_missing_generation_is_not_found(db, brand):
    with pytest.raises(NotFoundError) as exc:
        await generation_history.delete_generation(db, OWNER, brand["id"], "00000000-0000-0000-0000-000000000009")

    assert exc.value.code == "GENERATION_NOT_FOUND"
