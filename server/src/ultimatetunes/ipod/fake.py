# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""`FakeDerivedCopies`: derived copies for tests, no database and no ffmpeg."""

from ultimatetunes.ipod.derived import DerivedStatus


class FakeDerivedCopies:
    """Copies in memory. Tests put states in `copies`; a track without one is `pending`.
    `requested` lists every `request` call in order."""

    def __init__(self, copies: dict[str, DerivedStatus] | None = None) -> None:
        self.copies = copies if copies is not None else {}
        self.requested: list[str] = []

    def status(self, track_id: str) -> DerivedStatus:
        return self.copies.get(track_id, DerivedStatus("pending"))

    def request(self, track_id: str) -> None:
        self.requested.append(track_id)
