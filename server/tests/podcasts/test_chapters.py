# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Chapters from a description."""

from ultimatetunes.podcasts.chapters import Chapter, chapters


def test_lines_that_start_with_a_time() -> None:
    text = (
        "Intro text, see 12:00\n\n0:00 Welcome\n(4:30) - Tides\n[31:05] | Letters\n"
        "1:02:03 \u2013 The end"
    )
    assert chapters(text) == [
        Chapter(0, "Welcome"),
        Chapter(270_000, "Tides"),
        Chapter(1_865_000, "Letters"),
        Chapter(3_723_000, "The end"),
    ]


def test_what_is_left_out() -> None:
    text = "5:00 Five\n4:00 Earlier\n6:00\n7:99 Not a time\n1:75:00 No\n90:00 Long"
    assert [c.title for c in chapters(text)] == ["Five", "Long"]
    assert chapters(None) == []
