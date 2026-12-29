"""The video prompt: the User's request shaped by the Brand Kit for Gemini Omni.

Same layers as the image prompt (``prompt_composer``): role, Brand Identity,
Composition, Logo, and the User's request last. Video adds motion and sound, and
two rules learnt from sample clips (issue #23): colors go in as plain names,
since a hex code once came out painted on a shelf, and no words go on screen
unless the request asks for them.
"""

from app.services.prompt_composer import TONE_STYLE_MAP, BrandContext

ROLE = (
    "You are a social media video director. Create one short, high-quality video "
    "following these specifications. The bracketed section headers (lines wrapped in "
    "=== ===) are instructions for you only — never reproduce them, the section names, "
    "or any of this metadata as visible text or speech in the video."
)

ONE_SHOT = "One continuous shot, no cuts."

NO_WORDS = "Don't put any words on screen unless the request asks for them, and spell them exactly."

SOUND = (
    "Sound: music and ambience that fit the brand. No speech unless the request asks "
    "someone to speak; then the speech is in the language the request asks for."
)

# Pacing, camera and sound for each Brand Kit tone: defaults the request can override.
TONE_MOTION: dict[str, str] = {
    "formal": "steady, slow camera moves, calm pacing, understated ambient or orchestral sound",
    "casual": "relaxed, handheld-feeling camera, easy pacing, laid-back acoustic music",
    "playful": "lively pacing, energetic camera moves, upbeat music",
    "professional": "smooth, deliberate camera moves, measured pacing, clean modern music",
    "friendly": "warm, gentle camera moves, unhurried pacing, cheerful light music",
}

VERTICAL_NOTE = (
    "Full-screen vertical. Keep the subject in the middle, away from the top and bottom, "
    "where the app's buttons sit."
)
LANDSCAPE_NOTE = "Landscape. Keep the subject large and clear, since it is often watched small."
START_IMAGE_NOTE = (
    "Animate the provided first frame. Keep everything in it unchanged, including any "
    "text and the logo."
)

LOGO_IMAGE = (
    "The extra image is the brand's logo. Show it clearly at least once, for example on a "
    "sign, a package or the final frame, without changing its shape or colors."
)
LOGO_TEXT = (
    "Feature the brand's logo clearly at least once, for example on a sign, a package or "
    "the final frame."
)

# A fixed list of plain color names; each Brand Kit color becomes the nearest one.
COLOR_NAMES: dict[str, tuple[int, int, int]] = {
    "black": (0, 0, 0),
    "charcoal": (55, 65, 81),
    "gray": (128, 128, 128),
    "light gray": (209, 213, 219),
    "white": (255, 255, 255),
    "cream": (253, 246, 227),
    "beige": (225, 205, 170),
    "brown": (120, 72, 36),
    "tan": (196, 154, 108),
    "maroon": (128, 0, 32),
    "red": (220, 38, 38),
    "coral": (248, 113, 113),
    "pink": (244, 114, 182),
    "light pink": (251, 207, 232),
    "magenta": (217, 70, 239),
    "purple": (126, 34, 206),
    "lavender": (196, 181, 253),
    "navy blue": (30, 41, 99),
    "dark blue": (30, 58, 138),
    "bright blue": (37, 99, 235),
    "sky blue": (125, 200, 245),
    "teal": (13, 148, 136),
    "turquoise": (45, 212, 191),
    "dark green": (20, 83, 45),
    "green": (22, 163, 74),
    "lime green": (132, 204, 22),
    "olive": (128, 128, 0),
    "yellow": (250, 204, 21),
    "gold": (202, 160, 40),
    "amber": (245, 158, 11),
    "orange": (234, 88, 12),
}


def nearest_color_name(hex_color: str) -> str:
    """The plain name nearest to a ``#RRGGBB`` color, so no hex code reaches the model."""
    value = hex_color.lstrip("#")
    r, g, b = (int(value[i : i + 2], 16) for i in (0, 2, 4))

    def distance(rgb: tuple[int, int, int]) -> float:
        # Weighted for how the eye sees differences in red, green and blue.
        dr, dg, db = r - rgb[0], g - rgb[1], b - rgb[2]
        return 2 * dr * dr + 4 * dg * dg + 3 * db * db

    return min(COLOR_NAMES, key=lambda name: distance(COLOR_NAMES[name]))


def _color_names(colors: list[str]) -> list[str]:
    names: list[str] = []
    for color in colors:
        name = nearest_color_name(color)
        if name not in names:
            names.append(name)
    return names


def _brand_lines(brand: BrandContext, *, from_start_image: bool) -> list[str]:
    lines = [f"Brand: {brand.name}"]
    if brand.tagline:
        lines.append(f'Tagline, as context only: "{brand.tagline}"')
    if brand.tone in TONE_MOTION:
        if not from_start_image and brand.tone in TONE_STYLE_MAP:
            lines.append(f"Visual style: {TONE_STYLE_MAP[brand.tone].split('. ')[0]}.")
        lines.append(
            f"Motion and sound, unless the request says otherwise: {TONE_MOTION[brand.tone]}."
        )
    if brand.audience:
        lines.append(f"Target audience: {brand.audience} — the video should resonate with them.")
    if brand.colors and not from_start_image:
        lines.append(f"Brand colors: {', '.join(_color_names(brand.colors))} — use them as the dominant palette.")
    if brand.avoid_words:
        lines.append(f"AVOID the following in all visual, spoken and written elements: {brand.avoid_words}")
    return lines


def compose_video_prompt(
    *,
    user_prompt: str,
    brand_context: BrandContext | None,
    vertical: bool,
    logo_shown: bool,
    from_start_image: bool,
    logo_text_only: bool = False,
) -> str:
    """The full prompt for a video.

    ``logo_shown``: the Logo goes to the model as an extra image. ``logo_text_only``:
    the Logo is asked for in words only (Google refused the image). With
    ``from_start_image`` the first frame is kept as it is, so visual style and colors
    are left out.
    """
    sections = [ROLE]
    if brand_context is not None:
        sections.append(
            "=== BRAND IDENTITY ===\n"
            + "\n".join(_brand_lines(brand_context, from_start_image=from_start_image))
        )
    if from_start_image:
        note = START_IMAGE_NOTE
    else:
        note = VERTICAL_NOTE if vertical else LANDSCAPE_NOTE
    sections.append("=== COMPOSITION ===\n" + "\n".join([note, ONE_SHOT, NO_WORDS, SOUND]))
    if logo_shown or logo_text_only:
        sections.append("=== LOGO ===\n" + (LOGO_IMAGE if logo_shown else LOGO_TEXT))
    sections.append(f"=== VIDEO REQUEST ===\n{user_prompt}")
    return "\n\n".join(sections)
