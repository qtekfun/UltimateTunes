# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Show addresses of `createPodcastChannel`: YouTube Music or YouTube playlist and podcast URLs
on the import host allowlist. Parsed locally and never fetched: only the id leaves this module.
RSS and every other address are `UnsupportedUrl`.
"""

from urllib.parse import urlsplit

from ultimatetunes.errors import UnsupportedUrl
from ultimatetunes.ids.virtual import is_browse_id
from ultimatetunes.imports.urls import ALLOWED_HOSTS, MAX_URL_LENGTH, playlist_id_from_url
from ultimatetunes.podcasts.parse import SHOW_PREFIX

_PODCAST_PATHS = ("/browse/", "/podcast/")


def show_id_from_url(url: str) -> str:
    """The show id (a playlist id without `MPSP`) of an allowed address."""
    if len(url) > MAX_URL_LENGTH:
        raise UnsupportedUrl("The URL is too long")
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        raise UnsupportedUrl("The URL cannot be parsed") from None
    for prefix in _PODCAST_PATHS:
        if not parts.path.startswith(prefix):
            continue
        payload = parts.path[len(prefix) :].rstrip("/")
        if prefix == "/browse/" and not payload.startswith(SHOW_PREFIX):
            break
        found = payload.removeprefix(SHOW_PREFIX)
        if (
            parts.scheme.lower() not in ("https", "http")
            or (parts.hostname or "").lower() not in ALLOWED_HOSTS
            or parts.username is not None
            or parts.password is not None
            or port is not None
            or not is_browse_id(found)
        ):
            raise UnsupportedUrl("Not a YouTube Music show address")
        return found
    return playlist_id_from_url(url).removeprefix(SHOW_PREFIX)
