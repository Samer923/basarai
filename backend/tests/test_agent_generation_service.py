"""Agent Generations: started at once, made in the background, fetched later."""

import io
from datetime import UTC, datetime, timedelta

import pytest
from PIL import Image

from app.services import generation_history, generations
from app.services.errors import LimitReachedError, NotFoundError, ValidationError
from app.services.providers.base import ProviderError
from tests import test_generation_service as web_generation_tests
from tests.test_generation_service import OWNER, STRANGER, _request

# The fake Supabase, fake image provider and a Brand with OpenAI and Gemini keys.
db = web_generation_tests.db
provider = web_generation_tests.provider
brand = web_generation_tests.brand


async def _start_and_finish(db, brand, **overrides):
    started = await generations.start_agent_generation(
        db, OWNER, brand["id"], _request(**overrides)
    )
    await generations.drain_background_runs()
    return started


# -- start --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_agent_generation_is_stored_pending_from_an_agent_and_returned_at_once(
    db, provider, brand
):
    started = await generations.start_agent_generation(db, OWNER, brand["id"], _request())

    assert started["status"] == "pending"
    [row] = db.rows("generations")
    assert (row["id"], row["source"], row["status"]) == (started["id"], "agent", "pending")
    assert provider.calls == []

    await generations.drain_background_runs()

    assert db.rows("generations")[0]["status"] == "succeeded"


@pytest.mark.asyncio
async def test_without_an_active_key_the_agent_is_told_to_add_one_in_the_web_app(db, provider, brand):
    db.tables["provider_keys"] = [k for k in db.tables["provider_keys"] if k["provider"] != "gemini"]

    with pytest.raises(ValidationError) as exc:
        await generations.start_agent_generation(db, OWNER, brand["id"], _request(provider="gemini"))

    assert exc.value.code == "NO_ACTIVE_KEY"
    assert "web app" in exc.value.message
    assert db.rows("generations") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("logo_mode", ["watermark", "both"])
async def test_a_watermark_without_a_logo_tells_the_agent_to_upload_one_in_the_web_app(
    db, provider, brand, logo_mode
):
    with pytest.raises(ValidationError) as exc:
        await generations.start_agent_generation(db, OWNER, brand["id"], _request(logo_mode=logo_mode))

    assert exc.value.code == "LOGO_REQUIRED"
    assert "web app" in exc.value.message
    assert db.rows("generations") == []


@pytest.mark.asyncio
async def test_starting_for_another_users_brand_is_not_found(db, provider, brand):
    with pytest.raises(NotFoundError):
        await generations.start_agent_generation(db, STRANGER, brand["id"], _request())

    assert db.rows("generations") == []


# -- fetch --------------------------------------------------------------------


def _seed(db, brand, **overrides) -> dict:
    row = {
        "brand_id": brand["id"],
        "prompt": "A latte on a wooden table",
        "provider": "openai",
        "model": "gpt-image-2",
        "platform_preset": "instagram_post",
        "width": 1080,
        "height": 1080,
        "logo_mode": "none",
        "status": "pending",
        "source": "agent",
        **overrides,
    }
    return db.seed("generations", **row)


@pytest.mark.parametrize("status", ["pending", "processing"])
def test_fetching_a_running_generation_gives_its_status_only(db, brand, status):
    row = _seed(db, brand, status=status)

    fetched = generations.get_agent_generation(db, OWNER, row["id"])

    assert fetched.generation.status == status
    assert fetched.generation.image_url is None
    assert fetched.preview_png is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("provider_name", "preset", "size"),
    [("openai", "instagram_post", (1080, 1080)), ("gemini", "instagram_story", (1080, 1920))],
)
async def test_a_succeeded_generation_comes_with_a_small_preview_url_and_metadata(
    db, provider, brand, provider_name, preset, size
):
    started = await _start_and_finish(db, brand, provider=provider_name, platform_preset=preset)

    fetched = generations.get_agent_generation(db, OWNER, started["id"])

    g = fetched.generation
    assert (g.status, g.provider, g.platform_preset, (g.width, g.height)) == (
        "succeeded", provider_name, preset, size,
    )
    assert g.brand_id == brand["id"]
    assert g.created_at is not None
    assert g.image_url.endswith(f"brands/{brand['id']}/generations/{started['id']}.png")
    preview = Image.open(io.BytesIO(fetched.preview_png))
    assert preview.format == "PNG"
    assert max(preview.size) == 512
    assert preview.size[0] / preview.size[1] == pytest.approx(size[0] / size[1], rel=0.01)


@pytest.mark.asyncio
async def test_a_complete_brand_kit_is_used_for_an_agent_generation(db, provider, brand):
    db.seed(
        "brand_kits", brand_id=brand["id"], status="complete",
        tagline="Slow mornings, strong coffee", tone="warm", audience="Remote workers",
        colors=["#6F4E37"], avoid_words="cheap",
    )

    started = await _start_and_finish(db, brand)

    assert "Slow mornings, strong coffee" in provider.calls[0]["prompt"]
    assert generations.get_agent_generation(db, OWNER, started["id"]).generation.status == "succeeded"


@pytest.mark.asyncio
async def test_a_failed_generation_gives_its_error_code_and_message_without_the_key(
    db, provider, brand
):
    provider.error = ProviderError("RATE_LIMIT", "Rate limit exceeded")

    started = await _start_and_finish(db, brand)

    g = generations.get_agent_generation(db, OWNER, started["id"]).generation
    assert (g.status, g.error_code, g.error_message) == ("failed", "RATE_LIMIT", "Rate limit exceeded")
    assert g.image_url is None
    assert "sk-openai" not in g.model_dump_json()


@pytest.mark.asyncio
async def test_a_crash_before_the_provider_call_still_ends_failed(db, provider, brand, monkeypatch):
    def broken_secret(_secret_id):
        raise RuntimeError("vault said sk-openai")

    monkeypatch.setattr(generations, "read_secret", broken_secret)

    started = await _start_and_finish(db, brand)

    g = generations.get_agent_generation(db, OWNER, started["id"]).generation
    assert (g.status, g.error_code) == ("failed", "INTERNAL_ERROR")
    assert "sk-openai" not in g.model_dump_json()


@pytest.mark.asyncio
async def test_a_key_removed_before_the_run_tells_the_agent_to_add_one_in_the_web_app(
    db, provider, brand, monkeypatch
):
    real_run = generations.run_generation

    async def run_after_key_removed(client, generation_id):
        db.tables["provider_keys"] = []
        return await real_run(client, generation_id)

    monkeypatch.setattr(generations, "run_generation", run_after_key_removed)

    started = await _start_and_finish(db, brand)

    g = generations.get_agent_generation(db, OWNER, started["id"]).generation
    assert (g.status, g.error_code) == ("failed", "NO_ACTIVE_KEY")
    assert "web app" in g.error_message


@pytest.mark.asyncio
async def test_a_crash_tells_the_agent_to_try_again(db, provider, brand, monkeypatch):
    def broken_secret(_secret_id):
        raise RuntimeError("vault down")

    monkeypatch.setattr(generations, "read_secret", broken_secret)

    started = await _start_and_finish(db, brand)

    g = generations.get_agent_generation(db, OWNER, started["id"]).generation
    assert "try again" in g.error_message.lower()


@pytest.mark.parametrize("status", ["pending", "processing"])
def test_a_generation_running_well_past_the_provider_timeout_is_failed(db, brand, status):
    long_ago = datetime.now(UTC) - generations.STALE_AFTER - timedelta(seconds=1)
    row = _seed(db, brand, status=status, created_at=long_ago.isoformat())

    g = generations.get_agent_generation(db, OWNER, row["id"]).generation

    assert (g.status, g.error_code) == ("failed", "TIMEOUT")
    assert g.error_message
    assert db.rows("generations")[0]["status"] == "failed"


def test_a_generation_still_within_the_limit_keeps_running(db, brand):
    recent = datetime.now(UTC) - generations.STALE_AFTER + timedelta(seconds=30)
    row = _seed(db, brand, status="processing", created_at=recent.isoformat())

    assert generations.get_agent_generation(db, OWNER, row["id"]).generation.status == "processing"


def test_the_stale_limit_is_well_past_the_longest_provider_timeout():
    assert generations.STALE_AFTER.total_seconds() >= 3 * generations.PROVIDER_TIMEOUT_SECONDS


@pytest.mark.parametrize("generation_id", ["missing", "00000000-0000-0000-0000-000000000009"])
def test_fetching_an_unknown_generation_is_not_found(db, brand, generation_id):
    with pytest.raises(NotFoundError) as exc:
        generations.get_agent_generation(db, OWNER, generation_id)

    assert exc.value.code == "GENERATION_NOT_FOUND"


def test_fetching_another_users_generation_is_not_found(db, brand):
    row = _seed(db, brand)

    with pytest.raises(NotFoundError) as exc:
        generations.get_agent_generation(db, STRANGER, row["id"])

    assert exc.value.code == "GENERATION_NOT_FOUND"


# -- web history --------------------------------------------------------------


@pytest.mark.asyncio
async def test_agent_generations_appear_in_the_brands_web_history(db, provider, brand):
    started = await _start_and_finish(db, brand)

    page = generation_history.list_generations(db, OWNER, brand["id"])

    assert [item.id for item in page.items] == [started["id"]]


def _long_ago():
    return (datetime.now(UTC) - generations.STALE_AFTER - timedelta(seconds=1)).isoformat()


@pytest.mark.parametrize("status", ["pending", "processing"])
def test_a_stale_generation_nobody_fetched_shows_in_the_history_as_failed(db, brand, status):
    row = _seed(db, brand, status=status, created_at=_long_ago())

    [item] = generation_history.list_generations(db, OWNER, brand["id"]).items

    assert (item.id, item.status) == (row["id"], "failed")
    assert item.error_message
    stored = db.rows("generations")[0]
    assert (stored["status"], stored["error_code"]) == ("failed", "TIMEOUT")


def test_a_generation_still_running_stays_out_of_the_history_and_keeps_running(db, brand):
    _seed(db, brand, status="processing")

    assert generation_history.list_generations(db, OWNER, brand["id"]).items == []
    assert db.rows("generations")[0]["status"] == "processing"


def test_listing_one_brands_history_leaves_other_brands_stale_rows_alone(db, brand):
    other_brand = db.seed("brands", owner_user_id=OWNER, name="Tea Co", logo_path=None)
    _seed(db, other_brand, status="pending", created_at=_long_ago())

    generation_history.list_generations(db, OWNER, brand["id"])

    assert db.rows("generations")[0]["status"] == "pending"


def test_a_stale_generation_opened_in_the_web_detail_view_is_failed(db, brand):
    row = _seed(db, brand, status="pending", created_at=_long_ago())

    detail = generation_history.get_generation(db, OWNER, brand["id"], row["id"])

    assert (detail.status, detail.error_code) == ("failed", "TIMEOUT")


# -- the cap on running Agent Generations ---------------------------------------


@pytest.mark.asyncio
async def test_a_fourth_running_agent_generation_across_brands_is_refused(db, provider, brand):
    other_brand = db.seed("brands", owner_user_id=OWNER, name="Tea Co", logo_path=None)
    _seed(db, brand, status="pending")
    _seed(db, brand, status="processing")
    _seed(db, other_brand, status="pending")

    with pytest.raises(LimitReachedError) as exc:
        await generations.start_agent_generation(db, OWNER, brand["id"], _request())

    assert exc.value.code == "AGENT_GENERATION_LIMIT_REACHED"
    assert "3" in exc.value.message
    assert "wait" in exc.value.message.lower()
    assert len(db.rows("generations")) == 3
    assert provider.calls == []


@pytest.mark.asyncio
async def test_running_web_generations_dont_count_toward_the_cap(db, provider, brand):
    for _ in range(3):
        _seed(db, brand, status="processing", source="web")
    _seed(db, brand, status="pending")
    _seed(db, brand, status="pending")

    started = await _start_and_finish(db, brand)

    assert db.rows("generations")[-1]["id"] == started["id"]


@pytest.mark.asyncio
async def test_another_users_running_agent_generations_dont_count(db, provider, brand):
    strangers_brand = db.seed("brands", owner_user_id=STRANGER, name="Coffee Co", logo_path=None)
    for _ in range(3):
        _seed(db, strangers_brand, status="processing")

    await _start_and_finish(db, brand)


def _finished(status):
    return {
        "status": status,
        "completed_at": datetime.now(UTC).isoformat(),
        **({"error_code": "RATE_LIMIT"} if status == "failed" else {}),
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "freed",
    [
        _finished("succeeded"),
        _finished("failed"),
        {"status": "processing", "created_at": (datetime.now(UTC) - generations.STALE_AFTER - timedelta(seconds=1)).isoformat()},
    ],
    ids=["succeeded", "failed", "stale"],
)
async def test_a_finished_failed_or_stale_generation_frees_a_slot(db, provider, brand, freed):
    _seed(db, brand, status="pending")
    _seed(db, brand, status="processing")
    _seed(db, brand, **freed)

    started = await generations.start_agent_generation(db, OWNER, brand["id"], _request())
    await generations.drain_background_runs()

    assert started["status"] == "pending"

