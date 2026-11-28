# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Chapters from the description: each line that starts with a time (`m:ss` or `h:mm:ss`), in
ascending order (contracts/openapi/ut-v1.yaml). A line without a title, or one whose time is not
after the previous chapter, is left out.
"""

import re
from dataclasses import dataclass

# The time, optionally in brackets, then separators, then the title.
_LINE = re.compile(
    r"[\[(]?(?:(\d{1,2}):)?(\d{1,3}):([0-5]\d)(?![\d:])[\])]?"
    r"[\s\-\u2013\u2014:|.]*(.*)"
)


@dataclass(frozen=True)
class Chapter:
    start_ms: int
    title: str


def chapters(description: str | None) -> list[Chapter]:
    found: list[Chapter] = []
    for line in (description or "").splitlines():
        match = _LINE.match(line.strip())
        if match is None:
            continue
        hours, minutes, seconds, title = match.groups()
        if hours is not None and int(minutes) >= 60:  # noqa: PLR2004 - minutes of an hour
            continue
        start = (int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds)) * 1000
        title = title.strip()
        if title and (not found or start > found[-1].start_ms):
            found.append(Chapter(start, title))
    return found
