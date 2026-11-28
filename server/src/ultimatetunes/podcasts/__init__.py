# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Podcasts (docs/podcasts.md, PLAN Wave 5). Separate from the music: episodes are not tracks.

Shows (T42): the catalog (`ytmusic`, `parse`, `guard`; `fake` in tests), the database
(`repository`, `pages`), the caller's view (`service`, `views`), the scheduled refresh
(`refresh`, `web`) and `/ut/v1` routes (`show_routes`). Progress (T44): `progress`,
`progress_routes`. The other operations are stubs
(`routes.py`, `subsonic/routes/podcasts.py`, `internal_api.py`) until T43.
"""
