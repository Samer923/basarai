import pytest

from app.services import brand_kits, brands
from app.services.errors import NotFoundError, ValidationError
from tests.fake_supabase import FakeSupabaseClient

OWNER = "user-owner"
STRANGER = "user-stranger"

COMPLETE = {"tone": "casual", "audience": "Busy commuters", "colors": ["#aa3300"]}


@pytest.fixture
def db():
    return FakeSupabaseClient()


@pytest.fixture
def brand(db):
    return brands.create_brand(db, OWNER, "Coffee Co")


def test_a_new_brand_has_an_empty_not_started_kit(db, brand):
    kit = brand_kits.get_brand_kit(db, OWNER, brand.id)

    assert kit.brand_name == "Coffee Co"
    assert kit.status == "not_started"
    assert kit.summary is None
    assert kit.answers.model_dump() == {
        "tagline": None,
        "tone": None,
        "audience": None,
        "colors": [],
        "avoid_words": None,
    }


def test_update_changes_only_the_answers_given(db, brand):
    brand_kits.update_brand_kit(db, OWNER, brand.id, {"tagline": "Fresh beans", "tone": "casual"})

    kit = brand_kits.update_brand_kit(db, OWNER, brand.id, {"audience": "Busy commuters"})

    assert kit.answers.tagline == "Fresh beans"
    assert kit.answers.tone == "casual"
    assert kit.answers.audience == "Busy commuters"
    assert brand_kits.get_brand_kit(db, OWNER, brand.id).answers == kit.answers


def test_update_rebuilds_the_summary_from_all_answers(db, brand):
    brand_kits.update_brand_kit(db, OWNER, brand.id, {"tagline": "Fresh beans"})

    kit = brand_kits.update_brand_kit(db, OWNER, brand.id, {"tone": "playful"})

    assert kit.summary == (
        "Brand: Coffee Co\n"
        "Tagline: Fresh beans\n"
        "Tone: playful\n"
        "Audience: None specified\n"
        "Colors: None specified\n"
        "Avoid: None specified"
    )


def test_kit_becomes_in_progress_then_complete_as_required_answers_arrive(db, brand):
    partial = brand_kits.update_brand_kit(db, OWNER, brand.id, {"tone": "casual"})
    complete = brand_kits.update_brand_kit(db, OWNER, brand.id, COMPLETE)

    assert partial.status == "in_progress"
    assert partial.completed_at is None
    assert complete.status == "complete"
    assert complete.completed_at is not None
    assert brands.get_brand(db, OWNER, brand.id).kit_status == "complete"


def test_completed_at_is_kept_when_a_complete_kit_is_edited(db, brand):
    first = brand_kits.update_brand_kit(db, OWNER, brand.id, COMPLETE)

    edited = brand_kits.update_brand_kit(db, OWNER, brand.id, {"tagline": "New tagline"})

    assert edited.status == "complete"
    assert edited.completed_at == first.completed_at


def test_clearing_a_required_answer_takes_the_kit_out_of_complete(db, brand):
    brand_kits.update_brand_kit(db, OWNER, brand.id, COMPLETE)

    kit = brand_kits.update_brand_kit(db, OWNER, brand.id, {"colors": []})

    assert kit.status == "in_progress"
    assert kit.completed_at is None


def test_colors_are_stored_in_upper_case(db, brand):
    kit = brand_kits.update_brand_kit(db, OWNER, brand.id, {"colors": ["#aa33ff"]})

    assert kit.answers.colors == ["#AA33FF"]


@pytest.mark.parametrize(
    ("changes", "field", "reason"),
    [
        ({"tone": "grumpy"}, "tone", "'formal', 'casual', 'playful', 'professional' or 'friendly'"),
        ({"colors": ["red"]}, "colors", "Invalid hex color: red"),
        ({"colors": ["#ABC"]}, "colors", "Invalid hex color: #ABC"),
        ({"colors": ["#000000"] * 4}, "colors", "At most 3 colors are allowed"),
        ({"tagline": "x" * 161}, "tagline", "Tagline must be 160 characters or less"),
        ({"audience": "x"}, "audience", "Audience must be at least 2 characters"),
        ({"audience": "x" * 501}, "audience", "Audience must be 500 characters or less"),
        ({"avoid_words": "x" * 501}, "avoid_words", "Avoid words must be 500 characters or less"),
        ({"slogan": "Hi"}, "slogan", "not a Brand Kit answer"),
    ],
)
def test_invalid_answers_are_refused_naming_the_answer_and_why(db, brand, changes, field, reason):
    brand_kits.update_brand_kit(db, OWNER, brand.id, {"tagline": "Kept"})

    with pytest.raises(ValidationError) as exc:
        brand_kits.update_brand_kit(db, OWNER, brand.id, changes)

    assert exc.value.code == "VALIDATION_ERROR"
    assert exc.value.message.startswith(f"{field}: ")
    assert reason in exc.value.message
    assert brand_kits.get_brand_kit(db, OWNER, brand.id).answers.tagline == "Kept"


def test_another_users_brand_kit_is_not_found(db, brand):
    with pytest.raises(NotFoundError) as exc:
        brand_kits.get_brand_kit(db, STRANGER, brand.id)

    assert exc.value.code == "BRAND_NOT_FOUND"


def test_updating_another_users_brand_kit_is_not_found_and_changes_nothing(db, brand):
    with pytest.raises(NotFoundError):
        brand_kits.update_brand_kit(db, STRANGER, brand.id, {"tagline": "Stolen"})

    assert db.rows("brand_kits") == []


LEGACY_KIT = {
    "tagline": "Old",
    "tone": "grumpy",
    "audience": "x",
    "colors": ["#111111", "#222222", "#333333", "#444444"],
    "avoid_words": None,
    "status": "in_progress",
}


def test_a_stored_kit_that_breaks_todays_rules_can_be_replaced_in_full(db, brand):
    db.seed("brand_kits", brand_id=brand.id, **LEGACY_KIT)

    kit = brand_kits.update_brand_kit(
        db, OWNER, brand.id, {"tagline": None, "avoid_words": None, **COMPLETE}
    )

    assert kit.status == "complete"
    assert kit.answers.model_dump() == {
        "tagline": None,
        "tone": "casual",
        "audience": "Busy commuters",
        "colors": ["#AA3300"],
        "avoid_words": None,
    }
