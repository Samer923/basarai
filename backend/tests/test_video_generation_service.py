"""Video Generations: started at once, made by Gemini Omni in the background, stored in Basar."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from app.config import settings
from app.models.generation import VideoRequest
from app.services import generation_history, generations, videos
from app.services.errors import LimitReachedError, NotFoundError, ValidationError
from app.services.providers.base import ProviderError
from tests import test_generation_service as web_generation_tests
from tests.test_generation_service import OWNER, STRANGER
from tests.test_generation_service import _request as _image_request
from tests.video_fakes import CLIP, FakeClock, FakeFfmpeg, FakeOmni, Script

# The fake Supabase and a Brand with OpenAI and Gemini keys.
db = web_generation_tests.db
brand = web_generation_tests.brand


@pytest.fixture
def clock(monkeypatch):
    fake = FakeClock()
    monkeypatch.setattr(videos, "now", fake.now)
    monkeypatch.setattr(videos, "sleep", fake.sleep)
    return fake


@pytest.fixture
def omni(monkeypatch, clock):
    fake = FakeOmni()
    fake.clock = clock
    monkeypatch.setattr(videos, "omni", fake)
    return fake


@pytest.fixture
def ffmpeg(monkeypatch):
    fake = FakeFfmpeg()
    monkeypatch.setattr(videos, "first_frame_jpeg", fake.first_frame_jpeg)
    monkeypatch.setattr(videos, "stamp_logo", fake.stamp_logo)
    return fake


def _video(**overrides) -> VideoRequest:
    body = {
        "prompt": "Steam rising from a fresh latte",
        "platform_preset": "instagram_reel",
        "length_seconds": 8,
        "logo_mode": "none",
        **overrides,
    }
    return VideoRequest(**body)


def _video_file(db, path):
    return db.storage_objects.get((settings.VIDEO_STORAGE_BUCKET, path))


async def _start_and_finish(db, brand, **overrides) -> dict:
    started = await videos.start_video_generation(db, OWNER, brand["id"], _video(**overrides))
    await generations.drain_background_runs()
    return started


# -- start --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_video_is_stored_pending_with_its_length_and_cost_estimate(db, brand, omni, ffmpeg):
    started = await videos.start_video_generation(db, OWNER, brand["id"], _video(length_seconds=12))

    assert started["status"] == "pending"
    [row] = db.rows("generations")
    assert (row["kind"], row["platform_preset"], row["width"], row["height"]) == (
        "video", "instagram_reel", 720, 1280,
    )
    assert (row["length_seconds"], float(row["cost_estimate_usd"])) == (12, 0.83)
    assert (row["provider"], row["model"]) == ("gemini", "gemini-omni-1.2-flash")
    await generations.drain_background_runs()


@pytest.mark.asyncio
async def test_a_video_runs_in_the_background_to_an_mp4_and_its_first_frame_in_storage(
    db, brand, omni, ffmpeg
):
    started = await _start_and_finish(db, brand, platform_preset="youtube_video")

    [row] = db.rows("generations")
    assert row["id"] == started["id"]
    assert row["status"] == "succeeded"
    assert row["provider_request_id"] == "interaction-1"
    assert row["sent_at"] is not None
    assert _video_file(db, row["video_path"]) == CLIP
    assert _video_file(db, row["poster_path"]).startswith(b"\xff\xd8")
    [call] = omni.created
    assert (call["api_key"], call["aspect_ratio"], call["length_seconds"]) == ("sk-gemini", "16:9", 8)


# -- refused before anything is stored ---------------------------------------------


def test_an_image_preset_or_another_length_is_not_a_video_request():
    with pytest.raises(ValueError):
        _video(platform_preset="instagram_post")
    with pytest.raises(ValueError):
        _video(length_seconds=10)


@pytest.mark.asyncio
async def test_a_brand_without_a_gemini_key_is_told_videos_need_one(db, brand, omni, ffmpeg):
    db.tables["provider_keys"] = [k for k in db.tables["provider_keys"] if k["provider"] != "gemini"]

    with pytest.raises(ValidationError) as exc:
        await videos.start_video_generation(db, OWNER, brand["id"], _video())

    assert exc.value.code == "NO_ACTIVE_KEY"
    assert "Gemini key on a paid plan" in exc.value.message
    assert db.rows("generations") == []


@pytest.mark.asyncio
async def test_another_users_brand_is_not_found(db, brand, omni, ffmpeg):
    with pytest.raises(NotFoundError):
        await videos.start_video_generation(db, STRANGER, brand["id"], _video())

    assert db.rows("generations") == []


def _seed_running(db, brand, kind="video", source="web", **overrides) -> dict:
    row = {
        "brand_id": brand["id"], "prompt": "Running", "provider": "gemini",
        "model": "gemini-omni-1.2-flash", "logo_mode": "none", "status": "processing",
        "source": source, "kind": kind,
        **(
            {"platform_preset": "instagram_reel", "width": 720, "height": 1280,
             "length_seconds": 8, "cost_estimate_usd": 0.56}
            if kind == "video" else
            {"platform_preset": "instagram_post", "width": 1080, "height": 1080}
        ),
        **overrides,
    }
    return db.seed("generations", **row)


@pytest.mark.asyncio
async def test_a_fourth_generation_in_progress_is_refused_with_a_clear_message(
    db, brand, omni, ffmpeg, clock
):
    _seed_running(db, brand, sent_at=clock.now().isoformat())
    _seed_running(db, brand, kind="image", source="agent")
    _seed_running(db, brand, sent_at=clock.now().isoformat())

    with pytest.raises(LimitReachedError) as exc:
        await videos.start_video_generation(db, OWNER, brand["id"], _video())

    assert exc.value.code == "GENERATION_LIMIT_REACHED"
    assert "3 Generations in progress" in exc.value.message
    assert len(db.rows("generations")) == 3


@pytest.mark.asyncio
async def test_a_video_past_the_image_cutoff_still_holds_its_slot_until_ten_minutes(
    db, brand, omni, ffmpeg, clock
):
    long_ago = (clock.now() - timedelta(minutes=9)).isoformat()
    for _ in range(3):
        _seed_running(db, brand, created_at=long_ago, sent_at=long_ago)

    with pytest.raises(LimitReachedError):
        await videos.start_video_generation(db, OWNER, brand["id"], _video())

    clock.advance(minutes=1, seconds=1)
    started = await videos.start_video_generation(db, OWNER, brand["id"], _video())
    assert started["status"] == "pending"
    await generations.drain_background_runs()


@pytest.mark.asyncio
async def test_a_running_video_counts_toward_an_agents_image_cap(db, brand, omni, ffmpeg, clock):
    sent = datetime.now(UTC).isoformat()
    for _ in range(3):
        _seed_running(db, brand, sent_at=sent)

    with pytest.raises(LimitReachedError):
        await generations.start_agent_generation(db, OWNER, brand["id"], _image_request())


@pytest.mark.asyncio
async def test_web_images_and_finished_videos_take_no_slot(db, brand, omni, ffmpeg, clock):
    _seed_running(db, brand, kind="image", source="web")
    _seed_running(db, brand, status="failed", error_code="TIMEOUT",
                  completed_at=clock.now().isoformat())
    _seed_running(db, brand, sent_at=clock.now().isoformat())
    _seed_running(db, brand, sent_at=clock.now().isoformat())

    started = await videos.start_video_generation(db, OWNER, brand["id"], _video())

    assert started["status"] == "pending"
    await generations.drain_background_runs()


# -- failures and video access ------------------------------------------------------


def _gemini_key(db) -> dict:
    return next(k for k in db.rows("provider_keys") if k["provider"] == "gemini")


@pytest.mark.asyncio
async def test_a_blocked_prompt_fails_with_the_video_wording(db, brand, omni, ffmpeg):
    omni.create_error = ProviderError("CONTENT_POLICY", "blocked")

    await _start_and_finish(db, brand)

    [row] = db.rows("generations")
    assert (row["status"], row["error_code"]) == ("failed", "CONTENT_POLICY")
    assert "real people's names or likenesses" in row["error_message"]
    assert "You weren't charged" in row["error_message"]


@pytest.mark.asyncio
async def test_no_video_access_fails_the_video_and_flags_the_gemini_key(db, brand, omni, ffmpeg):
    omni.create_error = ProviderError("VIDEO_NOT_AVAILABLE", "no access")

    await _start_and_finish(db, brand)

    [row] = db.rows("generations")
    assert (row["status"], row["error_code"]) == ("failed", "VIDEO_NOT_AVAILABLE")
    assert "Turn on billing" in row["error_message"]
    assert _gemini_key(db)["no_video_access_at"] is not None


@pytest.mark.asyncio
async def test_a_limit_learnt_while_google_runs_fails_without_flagging_the_key(db, brand, omni, ffmpeg):
    omni.script = Script(polls_until_done=2, fail_with=ProviderError("RATE_LIMITED", "limit"))

    await _start_and_finish(db, brand)

    [row] = db.rows("generations")
    assert (row["status"], row["error_code"]) == ("failed", "RATE_LIMITED")
    assert "spending or usage limit" in row["error_message"]
    assert _gemini_key(db).get("no_video_access_at") is None


@pytest.mark.asyncio
async def test_a_flagged_key_is_refused_before_anything_is_stored(db, brand, omni, ffmpeg):
    key = _gemini_key(db)
    db.table("provider_keys").update({"no_video_access_at": "2026-12-29T10:00:00+00:00"}).eq(
        "id", key["id"]
    ).execute()

    with pytest.raises(ValidationError) as exc:
        await videos.start_video_generation(db, OWNER, brand["id"], _video())

    assert exc.value.code == "VIDEO_NOT_AVAILABLE"
    assert "Turn on billing" in exc.value.message
    assert db.rows("generations") == []
    assert omni.created == []


@pytest.mark.asyncio
async def test_check_again_clears_the_flag_so_the_next_video_tries_the_key(db, brand, omni, ffmpeg):
    key = _gemini_key(db)
    db.table("provider_keys").update({"no_video_access_at": "2026-12-29T10:00:00+00:00"}).eq(
        "id", key["id"]
    ).execute()

    videos.check_video_access_again(db, OWNER, brand["id"])

    assert _gemini_key(db)["no_video_access_at"] is None
    await _start_and_finish(db, brand)
    assert db.rows("generations")[0]["status"] == "succeeded"
    assert omni.created


@pytest.mark.asyncio
async def test_a_replacement_gemini_key_starts_without_the_flag(db, brand, omni, ffmpeg):
    old = _gemini_key(db)
    db.table("provider_keys").update(
        {"is_active": False, "no_video_access_at": "2026-12-29T10:00:00+00:00"}
    ).eq("id", old["id"]).execute()
    db.vault_secrets["secret-new"] = "sk-new"
    db.seed("provider_keys", brand_id=brand["id"], provider="gemini", is_active=True,
            vault_secret_id="secret-new")

    await _start_and_finish(db, brand)

    assert db.rows("generations")[0]["status"] == "succeeded"
    assert omni.created[0]["api_key"] == "sk-new"


@pytest.mark.asyncio
async def test_a_retired_model_fails_with_its_own_code(db, brand, omni, ffmpeg):
    omni.create_error = ProviderError("MODEL_RETIRED", "gone")

    await _start_and_finish(db, brand)

    [row] = db.rows("generations")
    assert (row["status"], row["error_code"]) == ("failed", "MODEL_RETIRED")
    assert "retired the video model" in row["error_message"]


# -- long waits and restarts ----------------------------------------------------------


@pytest.mark.asyncio
async def test_the_interaction_id_is_saved_as_soon_as_google_returns_it(db, brand, omni, ffmpeg):
    omni.script = Script(never_finish=True)
    seen = {}

    async def get_once(*, api_key, interaction_id):
        seen["row"] = db.rows("generations")[0]
        raise RuntimeError("stop here")

    omni.get = get_once
    await _start_and_finish(db, brand)

    assert seen["row"]["provider_request_id"] == "interaction-1"
    assert seen["row"]["status"] == "processing"


@pytest.mark.asyncio
async def test_a_create_call_past_240_seconds_fails_with_timeout(db, brand, omni, ffmpeg):
    omni.create_delay_seconds = 241

    await _start_and_finish(db, brand)

    [row] = db.rows("generations")
    assert (row["status"], row["error_code"]) == ("failed", "TIMEOUT")
    assert "didn't accept this video within 4 minutes" in row["error_message"]
    assert omni.cancelled == ["interaction-1"]


@pytest.mark.asyncio
async def test_a_create_call_that_never_returns_is_given_up_at_the_time_limit(
    db, brand, omni, ffmpeg, monkeypatch
):
    # The real 240 s would make the test wait 240 s, so the limit is shortened; the
    # create call hangs for good, so only the wait_for limit can end it.
    monkeypatch.setattr(videos, "CREATE_TIME_LIMIT", timedelta(seconds=0.05))
    omni.create_hangs = True

    await asyncio.wait_for(_start_and_finish(db, brand), timeout=5)

    [row] = db.rows("generations")
    assert (row["status"], row["error_code"]) == ("failed", "TIMEOUT")
    assert "didn't accept this video within 4 minutes" in row["error_message"]
    assert row.get("provider_request_id") is None
    assert omni.cancelled == []


@pytest.mark.asyncio
async def test_ten_minutes_after_sending_the_interaction_is_cancelled_and_the_video_fails(
    db, brand, omni, ffmpeg, clock
):
    omni.script = Script(never_finish=True)

    await _start_and_finish(db, brand)

    [row] = db.rows("generations")
    assert (row["status"], row["error_code"]) == ("failed", "TIMEOUT")
    assert "within 10 minutes" in row["error_message"]
    assert omni.cancelled == ["interaction-1"]
    assert sum(clock.slept) >= 600


@pytest.mark.asyncio
async def test_a_slow_video_that_finishes_inside_ten_minutes_succeeds(db, brand, omni, ffmpeg):
    omni.script = Script(polls_until_done=30)  # about five minutes of polling

    await _start_and_finish(db, brand)

    assert db.rows("generations")[0]["status"] == "succeeded"


@pytest.mark.asyncio
async def test_a_failed_copy_is_retried_and_then_succeeds(db, brand, omni, ffmpeg):
    omni.script = Script(download_failures=2)

    await _start_and_finish(db, brand)

    [row] = db.rows("generations")
    assert row["status"] == "succeeded"
    assert len(omni.downloads) == 3


@pytest.mark.asyncio
async def test_a_copy_failing_three_times_fails_with_storage_failed(db, brand, omni, ffmpeg):
    omni.script = Script(download_failures=3)

    await _start_and_finish(db, brand)

    [row] = db.rows("generations")
    assert (row["status"], row["error_code"]) == ("failed", "STORAGE_FAILED")
    assert "failed 3 times" in row["error_message"]
    assert len(omni.downloads) == 3


def _seed_sent(db, brand, clock, interaction_id="interaction-9", **overrides) -> dict:
    sent = clock.now().isoformat()
    return _seed_running(db, brand, provider_request_id=interaction_id, sent_at=sent,
                         created_at=sent, **overrides)


@pytest.mark.asyncio
async def test_startup_resumes_a_processing_video_with_an_id_to_completion(db, brand, omni, ffmpeg, clock):
    row = _seed_sent(db, brand, clock)

    assert videos.resume_video_generations(db) == 1
    await generations.drain_background_runs()

    stored = db.rows("generations")[0]
    assert stored["status"] == "succeeded"
    assert omni.created == []
    assert omni.gets[0] == "interaction-9"
    assert _video_file(db, stored["video_path"]) == CLIP
    assert row["id"] == stored["id"]


@pytest.mark.asyncio
async def test_a_video_with_an_id_is_never_ended_by_age_alone(db, brand, omni, ffmpeg, clock):
    old = (clock.now() - timedelta(hours=1)).isoformat()
    _seed_running(db, brand, provider_request_id="interaction-9", created_at=old,
                  sent_at=clock.now().isoformat())

    fetched = generations.get_agent_generation(db, OWNER, db.rows("generations")[0]["id"])

    assert fetched.generation.status == "processing"


@pytest.mark.asyncio
async def test_a_video_never_accepted_by_google_is_interrupted_after_300_seconds(
    db, brand, omni, ffmpeg, clock
):
    lost = (clock.now() - timedelta(seconds=301)).isoformat()
    recent = clock.now().isoformat()
    lost_row = _seed_running(db, brand, created_at=lost, sent_at=lost)
    recent_row = _seed_running(db, brand, created_at=recent, sent_at=recent)

    videos.resume_video_generations(db)

    by_id = {r["id"]: r for r in db.rows("generations")}
    assert (by_id[lost_row["id"]]["status"], by_id[lost_row["id"]]["error_code"]) == ("failed", "INTERRUPTED")
    assert "restarted before Google accepted it" in by_id[lost_row["id"]]["error_message"]
    assert by_id[recent_row["id"]]["status"] == "processing"


@pytest.mark.asyncio
async def test_an_unsent_video_counts_its_300_seconds_from_sending_not_from_creation(
    db, brand, omni, ffmpeg, clock
):
    # Ticket #33: age counts from sent_at. Waiting in line before sending doesn't count.
    created = (clock.now() - timedelta(seconds=400)).isoformat()
    sent = (clock.now() - timedelta(seconds=100)).isoformat()
    _seed_running(db, brand, created_at=created, sent_at=sent)

    videos.resume_video_generations(db)

    assert db.rows("generations")[0]["status"] == "processing"


def test_reading_an_unsent_video_counts_its_300_seconds_from_sending(db, brand):
    # Reading a Generation runs the same rule on the real clock.
    real_now = datetime.now(UTC)
    row = _seed_running(db, brand, created_at=(real_now - timedelta(seconds=400)).isoformat(),
                        sent_at=(real_now - timedelta(seconds=100)).isoformat())

    fetched = generations.get_agent_generation(db, OWNER, row["id"])

    assert fetched.generation.status == "processing"


@pytest.mark.asyncio
async def test_a_video_never_sent_before_a_restart_is_interrupted_after_300_seconds(
    db, brand, omni, ffmpeg, clock
):
    # A restart between storing and sending leaves a pending row with no sent_at;
    # PR #44 keeps ending those too, counted from creation.
    lost = (clock.now() - timedelta(seconds=301)).isoformat()
    _seed_running(db, brand, status="pending", created_at=lost)

    videos.resume_video_generations(db)

    [stored] = db.rows("generations")
    assert (stored["status"], stored["error_code"]) == ("failed", "INTERRUPTED")


@pytest.mark.asyncio
async def test_a_processing_video_with_no_sent_at_is_swept_like_the_read_path_ends_it(
    db, brand, omni, ffmpeg, clock
):
    # The 300 s count starts at sent_at, else created_at (migration 00022's COALESCE), so
    # the startup sweep and reading the Generation agree on a processing row without one.
    lost = (clock.now() - timedelta(seconds=301)).isoformat()
    _seed_running(db, brand, created_at=lost, sent_at=None)

    videos.resume_video_generations(db)

    [stored] = db.rows("generations")
    assert (stored["status"], stored["error_code"]) == ("failed", "INTERRUPTED")


@pytest.mark.asyncio
async def test_a_restart_during_the_copy_resumes_the_copy(db, brand, omni, ffmpeg, clock):
    omni.script = Script(polls_until_done=1, download_failures=1)
    _seed_sent(db, brand, clock)

    videos.resume_video_generations(db)
    await generations.drain_background_runs()

    assert db.rows("generations")[0]["status"] == "succeeded"


@pytest.mark.asyncio
async def test_two_runs_on_one_video_change_it_once(db, brand, omni, ffmpeg, clock):
    row = _seed_sent(db, brand, clock)
    updates = []
    original = videos._update_if

    def counting(client, generation_id, values, statuses):
        result = original(client, generation_id, values, statuses)
        if result is not None and values.get("status") == "succeeded":
            updates.append(generation_id)
        return result

    videos._update_if = counting
    try:
        await asyncio.gather(videos.run_video(db, row["id"]), videos.run_video(db, row["id"]))
    finally:
        videos._update_if = original

    assert updates == [row["id"]]
    assert db.rows("generations")[0]["status"] == "succeeded"


@pytest.mark.asyncio
async def test_a_second_start_of_a_pending_video_sends_it_once(db, brand, omni, ffmpeg):
    row = await videos.start_video_generation(db, OWNER, brand["id"], _video())

    await videos.run_video(db, row["id"])
    await generations.drain_background_runs()

    assert len(omni.created) == 1


# -- deleting a running video -------------------------------------------------------------


@pytest.mark.asyncio
async def test_deleting_a_running_video_asks_google_to_stop_it(db, brand, omni, ffmpeg, clock):
    row = _seed_sent(db, brand, clock)

    await generation_history.delete_generation(db, OWNER, brand["id"], row["id"])

    assert omni.cancelled == ["interaction-9"]
    assert db.rows("generations") == []


@pytest.mark.asyncio
async def test_deleting_a_running_video_goes_through_when_the_cancel_fails(db, brand, omni, ffmpeg, clock):
    row = _seed_sent(db, brand, clock)
    omni.cancel_error = ProviderError("NETWORK", "down")

    await generation_history.delete_generation(db, OWNER, brand["id"], row["id"])

    assert db.rows("generations") == []


@pytest.mark.asyncio
async def test_deleting_a_finished_video_removes_its_mp4_and_first_frame(db, brand, omni, ffmpeg):
    await _start_and_finish(db, brand)
    [row] = db.rows("generations")

    await generation_history.delete_generation(db, OWNER, brand["id"], row["id"])

    assert _video_file(db, row["video_path"]) is None
    assert _video_file(db, row["poster_path"]) is None
    assert db.rows("generations") == []
    assert omni.cancelled == []


# -- the Brand Kit, the Logo and the Start Image -------------------------------------------


def _complete_kit(db, brand):
    db.seed("brand_kits", brand_id=brand["id"], status="complete", tagline="Fresh daily",
            tone="formal", audience="office workers", colors=["#2563EB"], avoid_words="cheap")


def _with_logo(db, brand) -> bytes:
    logo = web_generation_tests._png((40, 40), "blue")
    path = f"brands/{brand['id']}/logo.png"
    db.storage_objects[(settings.STORAGE_BUCKET, path)] = logo
    db.table("brands").update({"logo_path": path}).eq("id", brand["id"]).execute()
    return logo


@pytest.mark.asyncio
async def test_a_video_is_sent_the_brand_kit_composed_prompt_with_colors_as_names(db, brand, omni, ffmpeg):
    _complete_kit(db, brand)

    await _start_and_finish(db, brand)

    prompt = omni.created[0]["prompt"]
    assert prompt.startswith("You are a social media video director.")
    assert "steady, slow camera moves" in prompt
    assert "bright blue" in prompt and "#2563EB" not in prompt
    assert prompt.rstrip().endswith("Steam rising from a fresh latte")


@pytest.mark.asyncio
@pytest.mark.parametrize("logo_mode", ["watermark", "both"])
async def test_watermark_and_both_without_a_logo_are_refused_up_front(db, brand, omni, ffmpeg, logo_mode):
    with pytest.raises(ValidationError) as exc:
        await videos.start_video_generation(db, OWNER, brand["id"], _video(logo_mode=logo_mode))

    assert exc.value.code == "LOGO_REQUIRED"
    assert db.rows("generations") == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("logo_mode", "stamped", "logo_sent"),
    [("none", False, False), ("prompt", False, True), ("watermark", True, False), ("both", True, True)],
)
async def test_each_logo_mode_stamps_and_shows_the_logo_as_it_says(
    db, brand, omni, ffmpeg, logo_mode, stamped, logo_sent
):
    logo = _with_logo(db, brand)

    await _start_and_finish(db, brand, logo_mode=logo_mode)

    [row] = db.rows("generations")
    assert row["status"] == "succeeded"
    assert bool(ffmpeg.stamped) == stamped
    assert (_video_file(db, row["video_path"]) == b"stamped:" + CLIP) == stamped
    if stamped:
        # The first frame is taken from the stamped clip, so it carries the Logo too.
        assert _video_file(db, row["poster_path"]).endswith(b"stamped:")
    call = omni.created[0]
    assert (call["logo"] is not None) == logo_sent
    if logo_sent:
        assert call["logo"].data == logo
        assert "The extra image is the brand's logo" in call["prompt"]


@pytest.mark.asyncio
async def test_a_failed_stamp_counts_as_a_failed_copy(db, brand, omni, ffmpeg):
    _with_logo(db, brand)
    ffmpeg.stamp_error = RuntimeError("ffmpeg exited 1")

    await _start_and_finish(db, brand, logo_mode="watermark")

    [row] = db.rows("generations")
    assert (row["status"], row["error_code"]) == ("failed", "STORAGE_FAILED")


def _seed_image(db, brand, **overrides) -> dict:
    path = f"brands/{brand['id']}/generations/start.png"
    db.storage_objects[(settings.STORAGE_BUCKET, path)] = web_generation_tests._png((64, 64))
    row = {
        "brand_id": brand["id"], "prompt": "A croissant", "provider": "openai",
        "model": "gpt-image-2", "platform_preset": "instagram_post", "width": 1080,
        "height": 1080, "logo_mode": "none", "status": "succeeded", "image_path": path,
        "completed_at": datetime.now(UTC).isoformat(), **overrides,
    }
    return db.seed("generations", **row)


@pytest.mark.asyncio
async def test_a_start_image_is_sent_as_the_first_frame_and_remembered(db, brand, omni, ffmpeg):
    start = _seed_image(db, brand, platform_preset="instagram_story", width=1080, height=1920)

    await _start_and_finish(db, brand, start_image_generation_id=start["id"])

    video = next(r for r in db.rows("generations") if r["kind"] == "video")
    assert video["start_image_generation_id"] == start["id"]
    assert video["warnings"] == []
    call = omni.created[0]
    assert call["start_image"].data == db.storage_objects[(settings.STORAGE_BUCKET, start["image_path"])]
    assert "Animate the provided first frame" in call["prompt"]


@pytest.mark.asyncio
async def test_a_start_image_of_another_shape_is_allowed_with_a_crop_warning(db, brand, omni, ffmpeg):
    start = _seed_image(db, brand)  # 1:1

    started = await _start_and_finish(db, brand, start_image_generation_id=start["id"])

    assert started["warnings"] == ["The start image is 1:1, so Google will center-crop it to 9:16."]


@pytest.mark.asyncio
async def test_a_start_image_must_be_a_succeeded_image_of_the_same_brand(db, brand, omni, ffmpeg):
    other_brand = db.seed("brands", owner_user_id=OWNER, name="Tea Co", logo_path=None)
    failed = _seed_image(db, brand, status="failed", image_path=None, error_code="TIMEOUT")
    elsewhere = _seed_image(db, other_brand)
    a_video = _seed_running(db, brand, status="failed", error_code="TIMEOUT",
                            completed_at=datetime.now(UTC).isoformat())

    for bad in (failed, elsewhere, a_video):
        with pytest.raises(ValidationError) as exc:
            await videos.start_video_generation(
                db, OWNER, brand["id"], _video(start_image_generation_id=bad["id"])
            )
        assert exc.value.code == "START_IMAGE_INVALID"
    assert not [r for r in db.rows("generations") if r["kind"] == "video" and r["status"] == "pending"]


@pytest.mark.asyncio
async def test_google_refusing_the_logo_beside_a_start_image_falls_back_to_words(db, brand, omni, ffmpeg):
    _with_logo(db, brand)
    start = _seed_image(db, brand)
    omni.refuse_logo_with_start_image = True

    await _start_and_finish(db, brand, start_image_generation_id=start["id"], logo_mode="prompt")

    assert [call["logo"] is not None for call in omni.created] == [True, False]
    retry = omni.created[1]["prompt"]
    assert "=== LOGO ===" in retry and "extra image" not in retry
    assert next(r for r in db.rows("generations") if r["kind"] == "video")["status"] == "succeeded"


@pytest.mark.asyncio
async def test_deleting_a_start_image_keeps_the_videos_made_from_it(db, brand, omni, ffmpeg):
    start = _seed_image(db, brand)
    await _start_and_finish(db, brand, start_image_generation_id=start["id"])

    await generation_history.delete_generation(db, OWNER, brand["id"], start["id"])

    [video] = db.rows("generations")
    assert (video["kind"], video["status"]) == ("video", "succeeded")
    assert video["start_image_generation_id"] == start["id"]


# -- History -------------------------------------------------------------------------------


def _history_fixture(db, brand, clock):
    image = _seed_image(db, brand)
    finished = _seed_running(db, brand, status="succeeded", provider_request_id="i-1",
                             video_path="v.mp4", poster_path="v.jpg",
                             completed_at=clock.now().isoformat())
    running = _seed_sent(db, brand, clock)
    agent_image = _seed_running(db, brand, kind="image", source="agent", status="processing")
    return image, finished, running, agent_image


def test_history_shows_running_videos_beside_finished_generations(db, brand, clock):
    image, finished, running, agent_image = _history_fixture(db, brand, clock)

    page = generation_history.list_generations(db, OWNER, brand["id"])

    ids = {item.id for item in page.items}
    assert ids == {image["id"], finished["id"], running["id"]}
    running_item = next(i for i in page.items if i.id == running["id"])
    assert (running_item.kind, running_item.status) == ("video", "processing")


def test_history_filters_by_kind_and_counts_each_kind(db, brand, clock):
    image, finished, running, _ = _history_fixture(db, brand, clock)

    videos_page = generation_history.list_generations(db, OWNER, brand["id"], kind="video")
    images_page = generation_history.list_generations(db, OWNER, brand["id"], kind="image")

    assert {i.id for i in videos_page.items} == {finished["id"], running["id"]}
    assert {i.id for i in images_page.items} == {image["id"]}
    assert videos_page.counts.model_dump() == {"everything": 3, "image": 1, "video": 2}


def test_history_counts_follow_the_other_filters(db, brand, clock):
    _history_fixture(db, brand, clock)

    page = generation_history.list_generations(db, OWNER, brand["id"], status="succeeded")

    assert page.counts.model_dump() == {"everything": 2, "image": 1, "video": 1}


def test_an_unknown_kind_filter_is_refused(db, brand):
    with pytest.raises(ValidationError):
        generation_history.list_generations(db, OWNER, brand["id"], kind="gif")


def test_a_running_video_can_be_opened_with_its_cost_and_length(db, brand, clock):
    running = _seed_sent(db, brand, clock)

    detail = generation_history.get_generation(db, OWNER, brand["id"], running["id"])

    assert (detail.kind, detail.status, detail.length_seconds, detail.cost_estimate_usd) == (
        "video", "processing", 8, 0.56,
    )
    assert detail.video_url is None and detail.download_filename is None


def test_a_finished_video_links_its_mp4_and_first_frame_and_downloads_as_mp4(db, brand, clock):
    _, finished, _, _ = _history_fixture(db, brand, clock)

    detail = generation_history.get_generation(db, OWNER, brand["id"], finished["id"])

    assert detail.video_url.endswith(f"/{settings.VIDEO_STORAGE_BUCKET}/v.mp4")
    assert detail.poster_url.endswith(f"/{settings.VIDEO_STORAGE_BUCKET}/v.jpg")
    assert detail.image_url is None
    assert detail.download_filename.startswith("coffee-co-instagram_reel-")
    assert detail.download_filename.endswith(".mp4")
