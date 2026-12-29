import io

from PIL import Image

WATERMARK_SCALE = 0.15
WATERMARK_OPACITY = 0.70
WATERMARK_MARGIN_PX = 20


def prepare_logo(logo_bytes: bytes, base_width: int, base_height: int) -> Image.Image:
    """The Logo sized and faded for a watermark on a ``base_width`` x ``base_height`` picture."""
    logo = Image.open(io.BytesIO(logo_bytes)).convert("RGBA")
    max_logo_w = max(1, round(base_width * WATERMARK_SCALE))
    max_logo_h = max(1, base_height - (2 * WATERMARK_MARGIN_PX))
    scale = min(max_logo_w / logo.width, max_logo_h / logo.height)
    target = (max(1, round(logo.width * scale)), max(1, round(logo.height * scale)))
    logo = logo.resize(target, Image.Resampling.LANCZOS)
    r, g, b, a = logo.split()
    a = a.point(lambda px: int(px * WATERMARK_OPACITY))
    return Image.merge("RGBA", (r, g, b, a))


def apply_watermark(image_bytes: bytes, logo_bytes: bytes) -> bytes:
    base = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
    logo = prepare_logo(logo_bytes, base.width, base.height)
    x = base.width - logo.width - WATERMARK_MARGIN_PX
    y = base.height - logo.height - WATERMARK_MARGIN_PX
    base.alpha_composite(logo, dest=(x, y))

    out = io.BytesIO()
    base.convert("RGB").save(out, format="PNG")
    return out.getvalue()
