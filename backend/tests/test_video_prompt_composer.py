"""The video prompt composer: how the Brand Kit, the shape, the Logo and a Start Image shape a video prompt."""

import re

import pytest

from app.services.prompt_composer import BrandContext
from app.services.video_prompt import compose_video_prompt, nearest_color_name

REQUEST = "A barista pours latte art in a sunny cafe"

BRAND = BrandContext(
    name="Nour Bakery",
    tagline="Fresh every morning",
    tone="playful",
    audience="young families in Cairo",
    colors=["#2563EB", "#F59E0B"],
    avoid_words="cheap, discount",
)


def _compose(**overrides) -> str:
    args = {
        "user_prompt": REQUEST,
        "brand_context": BRAND,
        "vertical": True,
        "logo_shown": False,
        "from_start_image": False,
        **overrides,
    }
    return compose_video_prompt(**args)


def test_the_role_comes_first_and_the_users_request_last():
    prompt = _compose()

    assert prompt.startswith("You are a social media video director.")
    assert prompt.rstrip().endswith(REQUEST)
    sections = [m.group(0) for m in re.finditer(r"=== [A-Z ]+ ===", prompt)]
    assert sections == ["=== BRAND IDENTITY ===", "=== COMPOSITION ===", "=== VIDEO REQUEST ==="]


def test_the_model_is_told_never_to_draw_the_section_headers():
    assert "never reproduce them" in _compose()


def test_every_video_is_one_continuous_shot():
    assert "One continuous shot, no cuts." in _compose()
    assert "One continuous shot, no cuts." in _compose(brand_context=None, from_start_image=True)


@pytest.mark.parametrize(
    ("tone", "words"),
    [
        ("formal", "steady, slow camera moves"),
        ("casual", "relaxed"),
        ("playful", "upbeat music"),
        ("professional", "smooth, deliberate"),
        ("friendly", "warm"),
    ],
)
def test_each_tone_sets_default_pacing_camera_and_sound(tone, words):
    prompt = _compose(brand_context=BrandContext(name="B", tone=tone))

    assert words in prompt
    assert "unless the request says otherwise" in prompt


def test_sound_is_music_and_ambience_with_no_speech_unless_asked_in_the_requests_language():
    prompt = _compose()

    assert "No speech unless the request asks someone to speak" in prompt
    assert "in the language the request asks for" in prompt


def test_colors_are_named_and_never_sent_as_hex():
    prompt = _compose()

    assert "bright blue" in prompt
    assert "amber" in prompt
    assert "#" not in prompt
    assert not re.search(r"\b[0-9A-Fa-f]{6}\b", prompt)


@pytest.mark.parametrize(
    ("hex_color", "name"),
    [("#2563EB", "bright blue"), ("#000000", "black"), ("#FFFFFF", "white"), ("#DC2626", "red"),
     ("#16A34A", "green"), ("#F59E0B", "amber")],
)
def test_a_hex_color_becomes_its_nearest_plain_name(hex_color, name):
    assert nearest_color_name(hex_color) == name


def test_no_words_go_on_screen_unless_asked_and_the_tagline_is_context_only():
    prompt = _compose()

    assert "Don't put any words on screen unless the request asks for them, and spell them exactly." in prompt
    assert "Fresh every morning" in prompt
    assert "context only" in prompt


def test_audience_and_words_to_avoid_are_kept():
    prompt = _compose()

    assert "young families in Cairo" in prompt
    assert "cheap, discount" in prompt


def test_each_shape_has_its_composition_note():
    vertical = _compose(vertical=True)
    landscape = _compose(vertical=False)

    assert "Full-screen vertical. Keep the subject in the middle, away from the top and bottom" in vertical
    assert "Landscape. Keep the subject large and clear, since it is often watched small." in landscape


def test_without_a_brand_kit_there_is_no_brand_section():
    prompt = _compose(brand_context=None)

    assert "=== BRAND IDENTITY ===" not in prompt
    assert "One continuous shot, no cuts." in prompt


# -- the Logo ---------------------------------------------------------------------


def test_a_shown_logo_adds_the_logo_layer_before_the_request():
    prompt = _compose(logo_shown=True)

    assert "=== LOGO ===" in prompt
    assert "The extra image is the brand's logo. Show it clearly at least once" in prompt
    assert prompt.index("=== LOGO ===") < prompt.index("=== VIDEO REQUEST ===")


def test_no_logo_layer_when_the_logo_is_not_shown():
    assert "=== LOGO ===" not in _compose(logo_shown=False)


def test_a_logo_given_as_text_only_still_asks_for_it():
    prompt = _compose(logo_text_only=True)

    assert "=== LOGO ===" in prompt
    assert "extra image" not in prompt
    assert "logo" in prompt.split("=== LOGO ===")[1].lower()


# -- a Start Image -------------------------------------------------------------------


def test_a_start_image_is_animated_unchanged():
    prompt = _compose(from_start_image=True)

    assert "Animate the provided first frame. Keep everything in it unchanged, including any text and the logo." in prompt


def test_a_start_image_drops_visual_style_and_colors_but_keeps_motion_sound_audience_and_avoid_words():
    prompt = _compose(from_start_image=True)

    assert "bright blue" not in prompt
    assert "Visual style" not in prompt
    assert "upbeat music" in prompt
    assert "young families in Cairo" in prompt
    assert "cheap, discount" in prompt
    assert "away from the top and bottom" not in prompt
