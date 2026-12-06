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
    # Disk budget of the derived copies (bytes). Above it the api evicts the copies nobody
    # asked for the longest, never one used less than `ipod_derived_min_age_s` ago or pinned.
    ipod_derived_budget_bytes: int = 10 * 1024**3
    ipod_derived_min_age_s: int = 3600
    # Seconds between two eviction passes; 0 turns eviction off.
    ipod_evict_interval_s: int = 600
    # The worker makes derived copies only when told to (it needs the derived volume
    # mounted read-write and `/music` readable). Off by default.
    ipod_derive_enabled: bool = False
