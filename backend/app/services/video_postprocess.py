"""ffmpeg work on a finished clip: stamping the Logo and taking the first frame.

Both run the ``ffmpeg`` binary (Debian's package in the container) on temporary
files and block, so callers run them in a thread. ``-threads`` is pinned: left
alone, ffmpeg sizes its pools from the host's cores, not the container's share.
"""

import io
import json
import subprocess
import tempfile
from pathlib import Path

from app.services.watermark import WATERMARK_MARGIN_PX, prepare_logo

FFMPEG_THREADS = "2"
_TIMEOUT_SECONDS = 180


class VideoProcessingError(Exception):
    """ffmpeg could not process the clip."""


def _run(args: list[str]) -> bytes:
    try:
        done = subprocess.run(args, capture_output=True, timeout=_TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise VideoProcessingError(f"{args[0]} did not run: {type(exc).__name__}") from exc
    if done.returncode != 0:
        tail = done.stderr.decode(errors="replace")[-500:]
        raise VideoProcessingError(f"{args[0]} exited {done.returncode}: {tail}")
    return done.stdout


def video_size(mp4_path: Path) -> tuple[int, int]:
    out = _run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-of", "json", str(mp4_path),
    ])
    stream = json.loads(out)["streams"][0]
    return int(stream["width"]), int(stream["height"])


def first_frame_jpeg(mp4: bytes) -> bytes:
    """The clip's first frame as a JPEG of the clip's size."""
    with tempfile.TemporaryDirectory() as tmp:
        source, frame = Path(tmp, "in.mp4"), Path(tmp, "frame.jpg")
        source.write_bytes(mp4)
        _run([
            "ffmpeg", "-v", "error", "-threads", FFMPEG_THREADS, "-i", str(source),
            "-frames:v", "1", "-q:v", "2", str(frame),
        ])
        return frame.read_bytes()


def stamp_logo(mp4: bytes, logo: bytes) -> bytes:
    """The clip with the Logo bottom-right, sized and faded as on images; audio copied as is."""
    with tempfile.TemporaryDirectory() as tmp:
        source, logo_png, stamped = Path(tmp, "in.mp4"), Path(tmp, "logo.png"), Path(tmp, "out.mp4")
        source.write_bytes(mp4)
        width, height = video_size(source)
        out = io.BytesIO()
        prepare_logo(logo, width, height).save(out, format="PNG")
        logo_png.write_bytes(out.getvalue())
        margin = WATERMARK_MARGIN_PX
        _run([
            "ffmpeg", "-v", "error", "-threads", FFMPEG_THREADS,
            "-i", str(source), "-i", str(logo_png),
            "-filter_complex", f"[0:v][1:v]overlay=W-w-{margin}:H-h-{margin}:format=auto[v]",
            "-map", "[v]", "-map", "0:a?",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "copy", "-movflags", "+faststart", str(stamped),
        ])
        return stamped.read_bytes()
