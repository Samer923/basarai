"""ffmpeg post-processing on a real tiny clip: the first frame and the Logo stamp.

Needs ffmpeg and ffprobe, as the container has (Debian's package). CI installs them;
on a machine without them these tests are skipped.
"""

import hashlib
import io
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest
from PIL import Image

from app.services.video_postprocess import first_frame_jpeg, stamp_logo

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="needs ffmpeg and ffprobe",
)

WIDTH, HEIGHT = 320, 568  # 9:16-ish, small so the test is quick


def _clip() -> bytes:
    """One second of a solid dark-blue picture with a 440 Hz tone, H.264 and AAC like Omni's."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp, "clip.mp4")
        subprocess.run(
            [
                "ffmpeg", "-v", "error",
                "-f", "lavfi", "-i", f"color=c=0x102040:s={WIDTH}x{HEIGHT}:r=24:d=1",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out),
            ],
            check=True,
        )
        return out.read_bytes()


def _logo() -> bytes:
    """A pure white square Logo, easy to find on the dark clip."""
    out = io.BytesIO()
    Image.new("RGBA", (100, 100), (255, 255, 255, 255)).save(out, format="PNG")
    return out.getvalue()


def _audio_packets_md5(mp4: bytes) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp, "v.mp4")
        path.write_bytes(mp4)
        out = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a", "-c", "copy", "-f", "md5", "-"],
            check=True, capture_output=True,
        )
        return out.stdout.decode().strip()


def _streams(mp4: bytes) -> list[dict]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp, "v.mp4")
        path.write_bytes(mp4)
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)],
            check=True, capture_output=True,
        )
        return json.loads(out.stdout)["streams"]


def test_the_first_frame_is_a_jpeg_of_the_clips_size():
    frame = Image.open(io.BytesIO(first_frame_jpeg(_clip())))

    assert (frame.format, frame.size) == ("JPEG", (WIDTH, HEIGHT))


def test_the_stamp_lands_bottom_right_at_15_percent_of_the_width():
    stamped = stamp_logo(_clip(), _logo())
    frame = Image.open(io.BytesIO(first_frame_jpeg(stamped))).convert("L")

    # 15% of 320 px is a 48 px Logo; with the 20 px margin it spans x 252-299, y 500-547.
    bright = [
        (x, y) for y in range(HEIGHT) for x in range(WIDTH) if frame.getpixel((x, y)) > 150
    ]
    xs, ys = [x for x, _ in bright], [y for _, y in bright]
    assert abs(min(xs) - 252) <= 2 and abs(max(xs) - 299) <= 2
    assert abs(min(ys) - 500) <= 2 and abs(max(ys) - 547) <= 2
    # Elsewhere the clip is untouched dark blue.
    assert frame.getpixel((20, 20)) < 80


def test_the_stamp_keeps_the_audio_bit_exact_and_the_size():
    clip = _clip()

    stamped = stamp_logo(clip, _logo())

    assert _audio_packets_md5(stamped) == _audio_packets_md5(clip)
    video = next(s for s in _streams(stamped) if s["codec_type"] == "video")
    assert (video["width"], video["height"], video["codec_name"]) == (WIDTH, HEIGHT, "h264")
    assert hashlib.sha256(stamped).digest() != hashlib.sha256(clip).digest()
