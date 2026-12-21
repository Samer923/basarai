"""The Provider Key web routes report another User's Brand as not found."""

import pytest

from app.core.auth import User, get_current_user
from app.main import app
from app.routers import keys as keys_router
from tests.fake_supabase import FakeSupabaseClient

OWNER = User(id="user-owner", email="owner@example.com")
STRANGER = User(id="user-stranger", email="stranger@example.com")


@pytest.fixture
def db(monkeypatch):
    fake = FakeSupabaseClient()
    monkeypatch.setattr(keys_router, "get_service_client", lambda: fake)
    return fake


@pytest.fixture
def brand(db):
    brand = db.seed("brands", owner_user_id=OWNER.id, name="Coffee Co")
    db.seed("provider_keys", brand_id=brand["id"], provider="openai", is_active=True, key_hint="abcd")
    return brand


@pytest.fixture
def sign_in():
    yield lambda user: app.dependency_overrides.__setitem__(get_current_user, lambda: user)
    app.dependency_overrides.pop(get_current_user, None)


def test_owner_lists_the_brands_keys(client, brand, sign_in):
    sign_in(OWNER)

    response = client.get(f"/brands/{brand['id']}/keys")

    assert response.status_code == 200
    assert [key["key_hint"] for key in response.json()] == ["abcd"]


@pytest.mark.parametrize(
    ("method", "suffix", "body"),
    [
        ("get", "", None),
        ("post", "", {"provider": "openai", "key": "sk-test-1234"}),
        ("post", "/00000000-0000-0000-0000-000000000001/validate", None),
        ("patch", "/00000000-0000-0000-0000-000000000001/activate", None),
        ("delete", "/00000000-0000-0000-0000-000000000001", None),
    ],
)
def test_another_users_brand_is_404_for_every_key_route(client, db, brand, sign_in, method, suffix, body):
    sign_in(STRANGER)

    kwargs = {"json": body} if body is not None else {}
    response = client.request(method.upper(), f"/brands/{brand['id']}/keys{suffix}", **kwargs)

    assert response.status_code == 404
    error = response.json()["error"]
    assert (error["code"], error["message"]) == ("BRAND_NOT_FOUND", "Brand not found")
    assert error["request_id"]
    assert len(db.rows("provider_keys")) == 1
