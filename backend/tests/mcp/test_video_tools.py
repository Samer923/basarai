"""Video tools an Agent sees and calls: start a video, fetch it while Google makes it, list and delete videos."""

import base64
import io
import time
from datetime import timedelta

import pytest
from PIL import Image

from app.config import settings
from app.core import vault
from app.mcp.tools import generations as generations_tools
from app.services import presets, videos
from app.services.providers.base import ProviderError
from tests.video_fakes import CLIP, FakeFfmpeg, FakeOmni, Script, jpeg_bytes, seed_image


@pytest.fixture
def omni(db, monkeypatch):
    fake = FakeOmni()
    ffmpeg = FakeFfmpeg()
    monkeypatch.setattr(vault, "get_service_client", lambda: db)
    monkeypatch.setattr(videos, "omni", fake)
    monkeypatch.setattr(videos, "first_frame_jpeg", lambda _mp4: jpeg_bytes())
    monkeypatch.setattr(videos, "stamp_logo", ffmpeg.stamp_logo)

    async def no_wait(_seconds):
        import asyncio

        await asyncio.sleep(0)

    monkeypatch.setattr(videos, "sleep", no_wait)
    return fake


@pytest.fixture
def brand(mcp, db):
    brand = db.seed("brands", owner_user_id=mcp.user_id, name="Coffee Co", logo_path=None)
    db.vault_secrets["secret-gemini"] = "sk-gemini-SECRET"
    db.seed(
        "provider_keys", brand_id=brand["id"], provider="gemini", is_active=True,
        vault_secret_id="secret-gemini",
    )
    return brand


def _start(mcp, brand, **overrides):
    arguments = {
        "brand_id": brand["id"],
        "prompt": "Steam rising from a fresh latte",
        "platform_preset": "instagram_reel",
        **overrides,
    }
    return mcp.call_tool("generate_video", arguments)


def _fetch_until_finished(mcp, generation_id):
    for _ in range(200):
        result = mcp.call_tool("get_generation", {"generation_id": generation_id})
        if result["structuredContent"]["status"] in ("succeeded", "failed"):
            return result
        time.sleep(0.01)
    raise AssertionError("video did not finish")


def test_generate_video_is_offered_and_says_what_a_video_costs_and_how_long_it_takes(mcp):
    tool = mcp.list_tools()["generate_video"]

    assert tool["annotations"]["readOnlyHint"] is False
    assert tool["annotations"]["destructiveHint"] is False
    description = tool["description"]
    assert "$0.28" in description and "$0.56" in description and "$0.83" in description
    assert "Gemini bill" in description
    assert "only the videos the User asked for" in description
    assert "At most 3 Generations" in description
    assert "after 10 minutes" in description
    assert "get_generation" in description
    presets = tool["inputSchema"]["$defs"]["VideoPresetEnum"]["enum"]
    assert "instagram_reel" in presets and "instagram_post" not in presets


def test_generate_video_description_follows_the_cost_estimate_table_and_limits_in_code(
    monkeypatch,
):
    monkeypatch.setattr(presets, "VIDEO_PRICE_PER_SECOND_USD", 0.1)
    monkeypatch.setattr(videos, "RUNNING_LIMIT", 5)
    monkeypatch.setattr(videos, "VIDEO_TIME_LIMIT", timedelta(minutes=7))

    description = generations_tools.generate_video_description()

    assert "$0.40 for 4 s, $0.80 for 8 s (the default) and $1.20 for 12 s" in description
    assert "At most 5 Generations" in description
    assert "after 7 minutes" in description
    assert "$0.56" not in description


def test_the_server_tells_agents_it_makes_videos_too(mcp):
    result = mcp.rpc(
        "initialize",
        {"protocolVersion": "2025-06-18", "capabilities": {},
         "clientInfo": {"name": "test-agent", "version": "1"}},
    )

    assert "videos" in result["instructions"]
    assert "generate_video" in result["instructions"]


def test_a_video_starts_pending_with_its_cost_then_comes_back_with_its_first_frame_and_mp4(mcp, db, brand, omni):
    started = _start(mcp, brand, length_seconds=4)

    assert started["isError"] is False
    assert started["structuredContent"]["status"] == "pending"
    assert started["structuredContent"]["cost_estimate_usd"] == 0.28

    fetched = _fetch_until_finished(mcp, started["structuredContent"]["id"])

    meta = fetched["structuredContent"]
    assert (meta["status"], meta["kind"], meta["length_seconds"]) == ("succeeded", "video", 4)
    assert meta["video_url"].startswith(f"{settings.SUPABASE_URL}/storage/v1/object/public/{settings.VIDEO_STORAGE_BUCKET}/")
    assert meta["video_url"].endswith(".mp4")
    assert meta["image_url"] is None
    [image] = [c for c in fetched["content"] if c["type"] == "image"]
    preview = Image.open(io.BytesIO(base64.b64decode(image["data"])))
    assert max(preview.size) <= 512
    assert db.storage_objects[(settings.VIDEO_STORAGE_BUCKET, f"brands/{brand['id']}/generations/{meta['id']}.mp4")] == CLIP


def test_a_started_video_names_its_start_image_and_warns_of_the_crop(mcp, db, brand, omni):
    image = seed_image(db, brand)

    started = _start(mcp, brand, start_image_generation_id=image["id"])

    assert started["isError"] is False
    result = started["structuredContent"]
    assert (result["kind"], result["status"], result["length_seconds"]) == ("video", "pending", 8)
    assert result["start_image_generation_id"] == image["id"]
    assert (result["image_url"], result["video_url"]) == (None, None)
    assert result["warnings"] == [
        "The start image is 1:1, so Google will center-crop it to 9:16."
    ]
    fetched = _fetch_until_finished(mcp, result["id"])["structuredContent"]
    assert fetched["start_image_generation_id"] == image["id"]
    assert fetched["warnings"] == result["warnings"]


def test_a_running_video_says_to_fetch_again(mcp, db, brand, omni):
    omni.script = Script(never_finish=True)
    started = _start(mcp, brand)

    fetched = mcp.call_tool("get_generation", {"generation_id": started["structuredContent"]["id"]})

    assert fetched["structuredContent"]["status"] in ("pending", "processing")
    texts = [c["text"] for c in fetched["content"] if c["type"] == "text"]
    assert any(
        "Videos usually take under a minute, sometimes a few. Call get_generation again." in t
        for t in texts
    )
    assert not [c for c in fetched["content"] if c["type"] == "image"]


def test_a_video_without_a_gemini_key_is_refused_with_what_to_do(mcp, db, brand, omni):
    db.tables["provider_keys"] = []

    result = _start(mcp, brand)

    assert result["isError"] is True
    error = result["structuredContent"]["error"]
    assert error["code"] == "NO_ACTIVE_KEY"
    assert "paid plan" in error["message"]
    assert db.rows("generations") == []


def test_an_image_preset_is_refused_for_a_video(mcp, db, brand, omni):
    result = _start(mcp, brand, platform_preset="instagram_post")

    assert result["isError"] is True
    assert db.rows("generations") == []


def test_a_fourth_generation_in_progress_is_refused(mcp, db, brand, omni):
    omni.script = Script(never_finish=True)
    for _ in range(3):
        assert _start(mcp, brand)["isError"] is False

    result = _start(mcp, brand)

    assert result["isError"] is True
    error = result["structuredContent"]["error"]
    assert error["code"] == "GENERATION_LIMIT_REACHED"
    assert "3 Generations" in error["message"] and "get_generation" in error["message"]
    assert len(db.rows("generations")) == 3


def test_list_generations_filters_by_kind_and_counts_each(mcp, db, brand, omni):
    video_id = _start(mcp, brand)["structuredContent"]["id"]
    _fetch_until_finished(mcp, video_id)
    db.seed(
        "generations", brand_id=brand["id"], prompt="A latte", provider="gemini", model="m",
        platform_preset="instagram_post", width=1080, height=1080, logo_mode="none",
        status="succeeded", image_path="brands/x/generations/img.png",
    )

    result = mcp.call_tool("list_generations", {"brand_id": brand["id"], "kind": "video"})

    page = result["structuredContent"]
    assert [item["id"] for item in page["items"]] == [video_id]
    assert page["counts"] == {"image": 1, "video": 1, "everything": 2}


def test_deleting_a_running_video_asks_google_to_stop_it(mcp, db, brand, omni):
    omni.script = Script(never_finish=True)
    video_id = _start(mcp, brand)["structuredContent"]["id"]
    for _ in range(100):
        if db.rows("generations")[0].get("provider_request_id"):
            break
        time.sleep(0.01)

    result = mcp.call_tool("delete_generation", {"brand_id": brand["id"], "generation_id": video_id})

    assert result["isError"] is False
    assert omni.cancelled == ["interaction-1"]
    assert db.rows("generations") == []
    assert "stop" in mcp.list_tools()["delete_generation"]["description"].lower()


def _failed_start_image(mcp, db, brand):
    return brand, {"start_image_generation_id": seed_image(db, brand, status="failed")["id"]}


def _a_video_as_start_image(mcp, db, brand):
    video = seed_image(
        db, brand, size=(720, 1280), kind="video", platform_preset="instagram_reel"
    )
    return brand, {"start_image_generation_id": video["id"]}


def _another_brands_start_image(mcp, db, brand):
    other = db.seed("brands", owner_user_id=mcp.user_id, name="Tea Co")
    return brand, {"start_image_generation_id": seed_image(db, other)["id"]}


def _a_key_flagged_without_video_access(mcp, db, brand):
    [key] = db.tables["provider_keys"]
    key["no_video_access_at"] = "2026-12-29T10:00:00+00:00"
    return brand, {}


def _a_watermark_without_a_logo(mcp, db, brand):
    return brand, {"logo_mode": "watermark"}


def _both_without_a_logo(mcp, db, brand):
    return brand, {"logo_mode": "both"}


def _another_users_brand(mcp, db, brand):
    return db.seed("brands", owner_user_id="someone-else", name="Not Mine"), {}


@pytest.mark.parametrize(
    "setup, code, phrase",
    [
        (_failed_start_image, "START_IMAGE_INVALID", "succeeded image Generation of this Brand"),
        (_a_video_as_start_image, "START_IMAGE_INVALID", "succeeded image Generation of this Brand"),
        (_another_brands_start_image, "START_IMAGE_INVALID", "succeeded image Generation of this Brand"),
        (_a_key_flagged_without_video_access, "VIDEO_NOT_AVAILABLE", "turn on billing"),
        (_a_watermark_without_a_logo, "LOGO_REQUIRED", "upload one on the Settings page"),
        (_both_without_a_logo, "LOGO_REQUIRED", "upload one on the Settings page"),
        (_another_users_brand, "BRAND_NOT_FOUND", "not found"),
    ],
    ids=[
        "a failed image", "a video", "another Brand's image", "a flagged key",
        "watermark without a logo", "both without a logo", "another User's Brand",
    ],
)
def test_what_the_service_refuses_reaches_the_agent_as_a_structured_error(
    mcp, db, brand, omni, setup, code, phrase
):
    # The service's own tests hold these rules; this is the MCP seam: a refusal comes back
    # as isError with the code and the wording, not as a server error, and stores nothing.
    target, arguments = setup(mcp, db, brand)
    stored = len(db.rows("generations"))

    result = _start(mcp, target, **arguments)

    assert result["isError"] is True
    error = result["structuredContent"]["error"]
    assert error["code"] == code
    assert phrase in error["message"]
    assert len(db.rows("generations")) == stored
    assert omni.created == []


def test_a_failed_video_comes_back_with_the_web_apps_error_code_and_message(mcp, db, brand, omni):
    omni.script = Script(fail_with=ProviderError("CONTENT_POLICY", "blocked"))
    video_id = _start(mcp, brand)["structuredContent"]["id"]

    fetched = _fetch_until_finished(mcp, video_id)

    expected_message = (
        "Google blocked this prompt. Videos can't show real people's names or likenesses. "
        "Remove the reference and try again. You weren't charged."
    )
    meta = fetched["structuredContent"]
    assert fetched["isError"] is False
    assert (meta["status"], meta["error_code"], meta["error_message"]) == (
        "failed", "CONTENT_POLICY", expected_message,
    )
    assert not [c for c in fetched["content"] if c["type"] == "image"]
    listed = mcp.call_tool("list_generations", {"brand_id": brand["id"], "outcome": "failed"})
    [item] = listed["structuredContent"]["items"]
    assert (item["error_code"], item["error_message"]) == ("CONTENT_POLICY", expected_message)
