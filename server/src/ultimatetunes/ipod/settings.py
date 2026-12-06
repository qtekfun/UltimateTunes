# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Settings of the iPod sync (`UT_` env vars; docs/ipod-sync.md)."""

from pathlib import Path

from ultimatetunes.settings import AreaSettings


class IpodSettings(AreaSettings):
    # Where the derived AAC copies live. A directory of its own, never inside `/music`; the api
    # reads it (downloads), the derived-copy job puts files there (PLAN T61). Paths in the
    # `ipod_derived` table are relative to it.
    ipod_derived_dir: Path = Path("/data/ipod-derived")
