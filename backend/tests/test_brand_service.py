import io

import pytest
from PIL import Image

from app.config import settings
from app.core import vault
from app.services import brands
from app.services.errors import ConflictError, NotFoundError, ValidationError
from tests.fake_supabase import FakeSupabaseClient

OWNER = "user-owner"
STRANGER = "user-stranger"


@pytest.fixture
def db(monkeypatch):
    fake = FakeSupabaseClient()
    monkeypatch.setattr(vault, "get_service_client", lambda: fake)
    return fake


def _image_bytes(fmt: str, size=(1024, 768)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, "red").save(out, format=fmt)
    return out.getvalue()


def _stored(db, path):
    return db.storage_objects.get((settings.STORAGE_BUCKET, path))


def test_created_brand_can_be_fetched_by_its_owner(db):
    created = brands.create_brand(db, OWNER, "  Coffee Co  ")

    fetched = brands.get_brand(db, OWNER, created.id)

    assert fetched.name == "Coffee Co"
    assert fetched.kit_status == "not_started"
    assert fetched.logo_url is None


def test_another_users_brand_is_not_found(db):
    created = brands.create_brand(db, OWNER, "Coffee Co")

    with pytest.raises(NotFoundError) as exc:
        brands.get_brand(db, STRANGER, created.id)

    assert exc.value.code == "BRAND_NOT_FOUND"


@pytest.mark.parametrize("name", ["", " A ", "x" * 121])
def test_create_brand_refuses_names_outside_2_to_120_characters(db, name):
    with pytest.raises(ValidationError) as exc:
        brands.create_brand(db, OWNER, name)

    assert exc.value.code == "VALIDATION_ERROR"
    assert exc.value.message == "Brand name must be between 2 and 120 characters"
    assert db.rows("brands") == []


def test_create_brand_refuses_a_name_the_user_already_has_in_any_case(db):
    brands.create_brand(db, OWNER, "Coffee Co")

    with pytest.raises(ConflictError) as exc:
        brands.create_brand(db, OWNER, "coffee co")

    assert exc.value.code == "DUPLICATE_BRAND_NAME"


def test_two_users_can_each_have_a_brand_with_the_same_name(db):
    brands.create_brand(db, OWNER, "Coffee Co")

    other = brands.create_brand(db, STRANGER, "Coffee Co")

    assert other.name == "Coffee Co"


def test_list_brands_shows_only_the_users_brands_newest_first_with_kit_status(db):
    older = db.seed("brands", owner_user_id=OWNER, name="Older", created_at="2026-01-01T00:00:00+00:00")
    db.seed("brands", owner_user_id=OWNER, name="Newer", created_at="2026-02-01T00:00:00+00:00")
    db.seed("brands", owner_user_id=STRANGER, name="Not mine")
    db.seed("brand_kits", brand_id=older["id"], status="complete")

    listed = brands.list_brands(db, OWNER)

    assert [(b.name, b.kit_status) for b in listed] == [
        ("Newer", "not_started"),
        ("Older", "complete"),
    ]


def test_list_brands_for_a_user_without_brands_is_empty(db):
    assert brands.list_brands(db, OWNER) == []


def test_rename_brand_changes_the_name(db):
    created = brands.create_brand(db, OWNER, "Coffee Co")

    renamed = brands.rename_brand(db, OWNER, created.id, "  Tea Co ")

    assert renamed.name == "Tea Co"
    assert brands.get_brand(db, OWNER, created.id).name == "Tea Co"


def test_rename_brand_to_its_current_name_is_allowed(db):
    created = brands.create_brand(db, OWNER, "Coffee Co")

    assert brands.rename_brand(db, OWNER, created.id, "Coffee Co").name == "Coffee Co"


def test_rename_brand_refuses_a_name_another_of_the_users_brands_has(db):
    brands.create_brand(db, OWNER, "Coffee Co")
    tea = brands.create_brand(db, OWNER, "Tea Co")

    with pytest.raises(ConflictError) as exc:
        brands.rename_brand(db, OWNER, tea.id, "COFFEE CO")

    assert exc.value.code == "DUPLICATE_BRAND_NAME"


def test_rename_brand_refuses_a_too_short_name(db):
    created = brands.create_brand(db, OWNER, "Coffee Co")

    with pytest.raises(ValidationError):
        brands.rename_brand(db, OWNER, created.id, "x")

    assert brands.get_brand(db, OWNER, created.id).name == "Coffee Co"


def test_rename_another_users_brand_is_not_found_and_changes_nothing(db):
    created = brands.create_brand(db, OWNER, "Coffee Co")

    with pytest.raises(NotFoundError):
        brands.rename_brand(db, STRANGER, created.id, "Stolen")

    assert brands.get_brand(db, OWNER, created.id).name == "Coffee Co"



def test_delete_brand_needs_the_exact_name_as_confirmation(db):
    created = brands.create_brand(db, OWNER, "Coffee Co")

    with pytest.raises(ValidationError) as exc:
        brands.delete_brand(db, OWNER, created.id, confirm_name="coffee co")

    assert exc.value.code == "NAME_MISMATCH"
    assert brands.get_brand(db, OWNER, created.id).name == "Coffee Co"


def test_delete_brand_removes_the_brand_its_images_logo_and_key_secrets(db):
    created = brands.create_brand(db, OWNER, "Coffee Co")
    brands.upload_logo(db, OWNER, created.id, _image_bytes("PNG"))
    image_path = f"brands/{created.id}/generations/1.png"
    db.storage.from_(settings.STORAGE_BUCKET).upload(image_path, b"png")
    db.seed("generations", brand_id=created.id, image_path=image_path)
    db.seed("generations", brand_id=created.id, image_path=None)
    db.seed("provider_keys", brand_id=created.id, vault_secret_id="secret-1")

    brands.delete_brand(db, OWNER, created.id, confirm_name="Coffee Co")

    assert brands.list_brands(db, OWNER) == []
    assert db.storage_objects == {}
    assert db.rpc_calls == [("delete_vault_secret", {"secret_id": "secret-1"})]


def test_delete_brand_removes_its_video_clips_and_posters(db):
    created = brands.create_brand(db, OWNER, "Coffee Co")
    videos = db.storage.from_(settings.VIDEO_STORAGE_BUCKET)
    for name in ("1.mp4", "1.jpg", "2.mp4"):
        videos.upload(f"brands/{created.id}/generations/{name}", b"bytes")
    db.seed("generations", brand_id=created.id, kind="video", image_path=None,
            video_path=f"brands/{created.id}/generations/1.mp4", poster_path=f"brands/{created.id}/generations/1.jpg")
    # A video whose poster was never made still has its clip removed.
    db.seed("generations", brand_id=created.id, kind="video", image_path=None,
            video_path=f"brands/{created.id}/generations/2.mp4", poster_path=None)
    db.seed("generations", brand_id=created.id, kind="video", image_path=None,
            video_path=None, poster_path=None)

    brands.delete_brand(db, OWNER, created.id, confirm_name="Coffee Co")

    assert db.storage_objects == {}


def test_delete_another_users_brand_is_not_found_and_keeps_it(db):
    created = brands.create_brand(db, OWNER, "Coffee Co")

    with pytest.raises(NotFoundError):
        brands.delete_brand(db, STRANGER, created.id, confirm_name="Coffee Co")

    assert brands.get_brand(db, OWNER, created.id).name == "Coffee Co"


def test_upload_logo_stores_a_resized_copy_and_shows_it_on_the_brand(db):
    created = brands.create_brand(db, OWNER, "Coffee Co")

    logo_url = brands.upload_logo(db, OWNER, created.id, _image_bytes("PNG"))

    stored = _stored(db, f"brands/{created.id}/logo.png")
    assert Image.open(io.BytesIO(stored)).size == (512, 384)
    assert f"/storage/v1/object/public/{settings.STORAGE_BUCKET}/brands/{created.id}/logo.png?v=" in logo_url
    assert brands.get_brand(db, OWNER, created.id).logo_url == logo_url


def test_upload_logo_in_a_new_format_removes_the_old_file(db):
    created = brands.create_brand(db, OWNER, "Coffee Co")
    brands.upload_logo(db, OWNER, created.id, _image_bytes("PNG"))

    brands.upload_logo(db, OWNER, created.id, _image_bytes("JPEG"))

    assert _stored(db, f"brands/{created.id}/logo.png") is None
    assert _stored(db, f"brands/{created.id}/logo.jpg") is not None


@pytest.mark.parametrize(
    ("data", "code", "message"),
    [
        (b"x" * (5 * 1024 * 1024 + 1), "VALIDATION_ERROR", "File size exceeds 5 MB limit"),
        (b"not an image", "VALIDATION_ERROR", "Invalid or corrupted image file"),
        (_image_bytes("GIF"), "INVALID_FILE_TYPE", "Only PNG, JPG, and WebP images are accepted"),
    ],
)
def test_upload_logo_refuses_bad_files(db, data, code, message):
    created = brands.create_brand(db, OWNER, "Coffee Co")

    with pytest.raises(ValidationError) as exc:
        brands.upload_logo(db, OWNER, created.id, data)

    assert (exc.value.code, exc.value.message) == (code, message)
    assert db.storage_objects == {}


def test_upload_logo_to_another_users_brand_is_not_found(db):
    created = brands.create_brand(db, OWNER, "Coffee Co")

    with pytest.raises(NotFoundError):
        brands.upload_logo(db, STRANGER, created.id, _image_bytes("PNG"))

    assert db.storage_objects == {}


def test_delete_logo_removes_the_file_and_clears_the_brand_logo(db):
    created = brands.create_brand(db, OWNER, "Coffee Co")
    brands.upload_logo(db, OWNER, created.id, _image_bytes("PNG"))

    brands.delete_logo(db, OWNER, created.id)

    assert db.storage_objects == {}
    assert brands.get_brand(db, OWNER, created.id).logo_url is None


def test_delete_logo_of_a_brand_without_logo_is_not_found(db):
    created = brands.create_brand(db, OWNER, "Coffee Co")

    with pytest.raises(NotFoundError) as exc:
        brands.delete_logo(db, OWNER, created.id)

    assert exc.value.code == "LOGO_NOT_FOUND"


def test_delete_logo_of_another_users_brand_is_not_found_and_keeps_it(db):
    created = brands.create_brand(db, OWNER, "Coffee Co")
    brands.upload_logo(db, OWNER, created.id, _image_bytes("PNG"))

    with pytest.raises(NotFoundError) as exc:
        brands.delete_logo(db, STRANGER, created.id)

    assert exc.value.code == "BRAND_NOT_FOUND"
    assert _stored(db, f"brands/{created.id}/logo.png") is not None


def test_brand_overview_reports_kit_status_and_active_provider_keys(db):
    with_key = brands.create_brand(db, OWNER, "Coffee Co")
    without_key = brands.create_brand(db, OWNER, "Tea Co")
    db.seed("brand_kits", brand_id=with_key.id, status="complete")
    db.seed("provider_keys", brand_id=with_key.id, provider="openai", is_active=True)
    db.seed("provider_keys", brand_id=with_key.id, provider="gemini", is_active=False)
    db.seed("provider_keys", brand_id=without_key.id, provider="gemini", is_active=False)

    overview = {b.name: b for b in brands.list_brand_overviews(db, OWNER)}

    assert overview["Coffee Co"].id == with_key.id
    assert overview["Coffee Co"].kit_status == "complete"
    assert overview["Coffee Co"].has_active_provider_key is True
    assert overview["Coffee Co"].active_providers == ["openai"]
    assert overview["Tea Co"].kit_status == "not_started"
    assert overview["Tea Co"].has_active_provider_key is False
    assert overview["Tea Co"].active_providers == []


def test_brand_overview_lists_only_the_users_own_brands(db):
    brands.create_brand(db, OWNER, "Coffee Co")
    brands.create_brand(db, STRANGER, "Stranger Co")

    assert [b.name for b in brands.list_brand_overviews(db, OWNER)] == ["Coffee Co"]
    assert brands.list_brand_overviews(db, "user-without-brands") == []
