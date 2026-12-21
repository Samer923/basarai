"""The web routes for Brands and Brand Kits: requests, responses and error codes."""

import io

import pytest
from PIL import Image

from app.core import vault
from app.core.auth import User, get_current_user
from app.main import app
from app.routers import brands as brands_router
from app.routers import kit as kit_router
from tests.fake_supabase import FakeSupabaseClient

OWNER = User(id="user-owner", email="owner@example.com")
STRANGER = User(id="user-stranger", email="stranger@example.com")


@pytest.fixture
def db(monkeypatch):
    fake = FakeSupabaseClient()
    for module in (brands_router, kit_router, vault):
        monkeypatch.setattr(module, "get_service_client", lambda: fake)
    return fake


@pytest.fixture
def signed_in():
    def sign_in(user: User):
        app.dependency_overrides[get_current_user] = lambda: user

    sign_in(OWNER)
    yield sign_in
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def web(client, db, signed_in):
    return client


def _png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 64), "red").save(out, format="PNG")
    return out.getvalue()


def _create(web, name="Coffee Co") -> dict:
    response = web.post("/brands", json={"name": name})
    assert response.status_code == 201
    return response.json()


def test_create_brand_returns_201_with_the_brand(web):
    body = _create(web, "  Coffee Co ")

    assert body["name"] == "Coffee Co"
    assert body["kit_status"] == "not_started"
    assert body["logo_url"] is None
    assert set(body) == {"id", "name", "logo_url", "kit_status", "created_at", "updated_at"}


def test_create_brand_with_a_short_name_is_400(web):
    response = web.post("/brands", json={"name": "x"})

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert "Brand name must be between 2 and 120 characters" in error["message"]


def test_create_brand_with_a_duplicate_name_is_409(web):
    _create(web)

    response = web.post("/brands", json={"name": "COFFEE CO"})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DUPLICATE_BRAND_NAME"
    assert response.json()["error"]["request_id"]


def test_list_brands_returns_list_items(web):
    _create(web)

    body = web.get("/brands").json()

    assert [b["name"] for b in body] == ["Coffee Co"]
    assert set(body[0]) == {"id", "name", "logo_url", "kit_status", "created_at"}


def test_another_users_brand_is_404_on_every_brand_route(web, signed_in):
    brand_id = _create(web)["id"]
    signed_in(STRANGER)

    responses = [
        web.get(f"/brands/{brand_id}"),
        web.patch(f"/brands/{brand_id}", json={"name": "Stolen"}),
        web.request("DELETE", f"/brands/{brand_id}", json={"confirm_name": "Coffee Co"}),
        web.post(f"/brands/{brand_id}/logo", files={"file": ("logo.png", _png(), "image/png")}),
        web.delete(f"/brands/{brand_id}/logo"),
        web.get(f"/brands/{brand_id}/kit"),
        web.put(f"/brands/{brand_id}/kit", json={"answers": {"tagline": "Mine now"}}),
    ]

    assert [(r.status_code, r.json()["error"]["code"]) for r in responses] == [
        (404, "BRAND_NOT_FOUND")
    ] * len(responses)


def test_rename_brand_returns_the_renamed_brand(web):
    brand_id = _create(web)["id"]

    response = web.patch(f"/brands/{brand_id}", json={"name": "Tea Co"})

    assert response.status_code == 200
    assert response.json()["name"] == "Tea Co"


def test_rename_brand_to_a_duplicate_name_is_409(web):
    _create(web)
    tea_id = _create(web, "Tea Co")["id"]

    response = web.patch(f"/brands/{tea_id}", json={"name": "coffee co"})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DUPLICATE_BRAND_NAME"


def test_delete_brand_with_the_wrong_confirmation_is_400(web):
    brand_id = _create(web)["id"]

    response = web.request("DELETE", f"/brands/{brand_id}", json={"confirm_name": "nope"})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "NAME_MISMATCH"


def test_delete_brand_is_204_and_removes_it(web):
    brand_id = _create(web)["id"]

    response = web.request("DELETE", f"/brands/{brand_id}", json={"confirm_name": "Coffee Co"})

    assert response.status_code == 204
    assert web.get(f"/brands/{brand_id}").status_code == 404


def test_upload_logo_returns_its_url_and_delete_logo_is_204(web):
    brand_id = _create(web)["id"]

    uploaded = web.post(f"/brands/{brand_id}/logo", files={"file": ("logo.png", _png(), "image/png")})
    deleted = web.delete(f"/brands/{brand_id}/logo")

    assert uploaded.status_code == 200
    assert f"brands/{brand_id}/logo.png?v=" in uploaded.json()["logo_url"]
    assert deleted.status_code == 204
    assert web.get(f"/brands/{brand_id}").json()["logo_url"] is None


def test_upload_logo_of_an_unsupported_type_is_400(web):
    brand_id = _create(web)["id"]
    gif = io.BytesIO()
    Image.new("RGB", (8, 8)).save(gif, format="GIF")

    response = web.post(f"/brands/{brand_id}/logo", files={"file": ("a.gif", gif.getvalue(), "image/gif")})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_FILE_TYPE"


def test_delete_logo_without_a_logo_is_404(web):
    brand_id = _create(web)["id"]

    response = web.delete(f"/brands/{brand_id}/logo")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "LOGO_NOT_FOUND"


def test_get_kit_of_a_new_brand_is_not_started(web):
    brand_id = _create(web)["id"]

    body = web.get(f"/brands/{brand_id}/kit").json()

    assert body == {
        "brand_id": brand_id,
        "brand_name": "Coffee Co",
        "answers": {"tagline": None, "tone": None, "audience": None, "colors": [], "avoid_words": None},
        "summary": None,
        "status": "not_started",
        "completed_at": None,
        "updated_at": None,
    }


def test_put_kit_replaces_the_answers_and_derives_summary_and_status(web):
    brand_id = _create(web)["id"]
    web.put(
        f"/brands/{brand_id}/kit",
        json={"answers": {"tagline": "Old", "tone": "casual", "audience": "Commuters", "colors": ["#112233"]}},
    )

    response = web.put(f"/brands/{brand_id}/kit", json={"answers": {"tagline": "Fresh beans daily"}})

    assert response.status_code == 200
    body = response.json()
    assert body["answers"] == {
        "tagline": "Fresh beans daily",
        "tone": None,
        "audience": None,
        "colors": [],
        "avoid_words": None,
    }
    assert body["status"] == "in_progress"
    assert "Fresh beans daily" in body["summary"]
    assert web.get(f"/brands/{brand_id}/kit").json()["answers"]["tone"] is None


def test_put_kit_with_an_invalid_color_is_400(web):
    brand_id = _create(web)["id"]

    response = web.put(f"/brands/{brand_id}/kit", json={"answers": {"colors": ["red"]}})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_put_kit_repairs_a_stored_kit_that_breaks_todays_rules(web, db):
    brand_id = _create(web)["id"]
    db.seed("brand_kits", brand_id=brand_id, tagline="Old", tone="grumpy", audience="x", colors=[], status="in_progress")

    response = web.put(
        f"/brands/{brand_id}/kit",
        json={"answers": {"tone": "casual", "audience": "Commuters", "colors": ["#112233"]}},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "complete"
    assert response.json()["answers"]["tagline"] is None
