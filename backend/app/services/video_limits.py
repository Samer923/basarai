"""How long Basar waits on a video, in one place.

``videos.py`` enforces these limits and ``error_mapping.py`` tells the User about them,
so they live here: the wording and the limit it describes always change together.
"""

from datetime import timedelta

# Google takes seconds to accept a prompt, and up to minutes when an image comes with it.
CREATE_TIME_LIMIT = timedelta(seconds=240)
# From sending: past this Basar cancels the interaction and the video fails.
VIDEO_TIME_LIMIT = timedelta(minutes=10)


def in_minutes(limit: timedelta) -> str:
    """A limit as the User reads it, such as "4 minutes"."""
    return f"{int(limit.total_seconds() // 60)} minutes"
