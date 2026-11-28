# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""ytmusicapi podcast responses → catalog records (shapes of spike T40, docs/spikes/T40.md).

Lenient like `search.parse`: an item without what is needed is skipped; a response with the
wrong top-level shape is `CatalogParseError`. The `date` of show and episode pages is the view
count and is never read.
"""

import re
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from typing import cast

from ultimatetunes.ids.virtual import is_browse_id, is_video_id
from ultimatetunes.podcasts.catalog import (
    CatalogShow,
    EpisodeHit,
    EpisodeInfo,
    ShowEpisode,
    ShowHit,
)
from ultimatetunes.search.catalog import CatalogNotFound, CatalogParseError
from ultimatetunes.search.parse import thumbnail

SHOW_PREFIX = "MPSP"
_DURATION_PART = re.compile(r"(\d+)\s*(hr|min|sec)")
_UNIT_S = {"hr": 3600, "min": 60, "sec": 1}
_AGO = re.compile(r"(\d+)\s*([smhd]) ago")


def _mapping(value: object) -> Mapping[str, object]:
    return cast("Mapping[str, object]", value) if isinstance(value, Mapping) else {}


def _items(value: object) -> list[Mapping[str, object]]:
    if not isinstance(value, list):
        raise CatalogParseError()
    return [_mapping(item) for item in value]


def _text(value: object) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def show_id(value: object) -> str | None:
    """The playlist id of a show, without its `MPSP` prefix."""
    text = _text(value)
    if text is None:
        return None
    bare = text.removeprefix(SHOW_PREFIX)
    return bare if is_browse_id(bare) else None


def duration_s(value: object) -> int | None:
    """`58 min`, `1 hr 16 min`, `13 min 32 sec` → seconds."""
    parts = _DURATION_PART.findall(value) if isinstance(value, str) else []
    return sum(int(number) * _UNIT_S[unit] for number, unit in parts) if parts else None


def search_date(value: object, today: date) -> date | None:
    """The display date of an episode search hit: `4d ago`, `Nov 15`, `Oct 30, 2024`."""
    text = _text(value)
    if text is None:
        return None
    ago = _AGO.fullmatch(text)
    if ago:
        number, unit = int(ago.group(1)), ago.group(2)
        return today - timedelta(days=number if unit == "d" else 0)
    for candidate, pattern in ((text, "%b %d, %Y"), (f"{text}, {today.year}", "%b %d, %Y")):
        try:
            found = datetime.strptime(candidate, pattern).replace(tzinfo=UTC).date()
        except ValueError:
            continue
        # A date without a year is in the past.
        if candidate != text and found > today:
            return found.replace(year=today.year - 1)
        return found
    return None


def search_shows(data: object) -> list[ShowHit]:
    hits: list[ShowHit] = []
    for item in _items(data):
        found = show_id(item.get("browseId"))
        title = _text(item.get("title"))
        if found is not None and title is not None:
            hits.append(ShowHit(found, title, thumbnail(item.get("thumbnails"))))
    return hits


def search_episodes(data: object, today: date) -> list[EpisodeHit]:
    hits: list[EpisodeHit] = []
    for item in _items(data):
        video = _text(item.get("videoId"))
        title = _text(item.get("title"))
        podcast = _mapping(item.get("podcast"))
        show = show_id(podcast.get("id"))
        show_title = _text(podcast.get("name"))
        if (
            video is None
            or not is_video_id(video)
            or title is None
            or show is None
            or show_title is None
            or item.get("isAvailable") is False
        ):
            continue
        hits.append(
            EpisodeHit(
                video,
                title,
                show,
                show_title,
                search_date(item.get("date"), today),
                thumbnail(item.get("thumbnails")),
            )
        )
    return hits


def show(data: object, playlist_id: str) -> CatalogShow:
    page = _mapping(data)
    title = _text(page.get("title"))
    if title is None:
        raise CatalogParseError()
    episodes: dict[str, ShowEpisode] = {}
    for item in _items(page.get("episodes")):
        video = _text(item.get("videoId"))
        name = _text(item.get("title"))
        if video is None or not is_video_id(video) or name is None:
            continue
        episodes.setdefault(
            video,
            ShowEpisode(
                video,
                name,
                _text(item.get("description")),
                duration_s(item.get("duration")),
                thumbnail(item.get("thumbnails")),
            ),
        )
    return CatalogShow(
        playlist_id,
        title,
        _text(_mapping(page.get("author")).get("name")),
        _text(page.get("description")),
        thumbnail(page.get("thumbnails")),
        tuple(episodes.values()),
    )


def _published(value: object) -> datetime | None:
    text = _text(value)
    if text is None:
        return None
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    return moment.astimezone(UTC) if moment.tzinfo else moment.replace(tzinfo=UTC)


def episode_info(page: object, player: object, video_id: str) -> EpisodeInfo:
    """`get_episode` (show, description) and `get_song` (exact length and publication time)."""
    data = _mapping(page)
    title = _text(data.get("title"))
    show = show_id(data.get("playlistId")) or show_id(_mapping(data.get("author")).get("id"))
    if title is None or show is None:
        raise CatalogNotFound()
    description = data.get("description")
    if isinstance(description, list):  # ytmusicapi's `Description`: a list of text elements
        description = "".join(str(element) for element in description)
    song = _mapping(player)
    length = _text(_mapping(song.get("videoDetails")).get("lengthSeconds"))
    microformat = _mapping(_mapping(song.get("microformat")).get("microformatDataRenderer"))
    return EpisodeInfo(
        video_id,
        show,
        title,
        _text(description),
        int(length) if length and length.isdigit() else duration_s(data.get("duration")),
        _published(microformat.get("publishDate")),
        thumbnail(data.get("thumbnails")),
    )
