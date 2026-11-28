# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Settings of podcast shows (`UT_` env vars; docs/podcasts.md, "Refresh")."""

from pydantic import Field

from ultimatetunes.settings import AreaSettings


class PodcastSettings(AreaSettings):
    # How often a followed show is checked for new episodes.
    podcast_refresh_interval_s: float = Field(default=4 * 3600.0, ge=3600)
    # How often the api looks for shows that are due; 0 turns the scheduled refresh off.
    podcast_refresh_tick_s: float = Field(default=60.0, ge=0)
    # Longest wait of a show whose checks keep failing (the interval doubles each time).
    podcast_refresh_backoff_max_s: float = Field(default=24 * 3600.0, ge=3600)
    # Episodes of a show the back catalogue is fetched up to.
    podcast_back_catalog_max: int = Field(default=500, ge=20, le=5000)
    # How often downloaded episodes are checked for expiry; 0 turns it off.
    podcast_expiry_interval_s: float = Field(default=600.0, ge=0)
