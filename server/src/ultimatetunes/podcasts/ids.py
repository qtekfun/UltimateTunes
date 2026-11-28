# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Podcast ids (contracts/ids.md "Podcast ids"): a library UUID, `ytpodcast:<playlistId>` or
`ytepisode:<videoId>`, and the cover art ids `pd-<uuid>` / `pe-<uuid>`. Anything else is
`InvalidId` before any lookup.
"""

from dataclasses import dataclass
from typing import Literal

from ultimatetunes.errors import InvalidId
from ultimatetunes.ids.virtual import is_browse_id, is_uuid, is_video_id

SHOW_PREFIX = "ytpodcast:"
EPISODE_PREFIX = "ytepisode:"
SHOW_COVER = "pd-"
EPISODE_COVER = "pe-"

Kind = Literal["show", "episode"]


@dataclass(frozen=True)
class PodcastId:
    """`value` is a row UUID, or the YouTube id when `virtual`."""

    kind: Kind
    value: str
    virtual: bool


def show_virtual_id(playlist_id: str) -> str:
    return SHOW_PREFIX + playlist_id


def episode_virtual_id(video_id: str) -> str:
    return EPISODE_PREFIX + video_id


def _parse(text: str, kind: Kind, prefix: str) -> PodcastId:
    if text.startswith(prefix):
        payload = text[len(prefix) :]
        valid = is_browse_id(payload) if kind == "show" else is_video_id(payload)
        if not valid:
            raise InvalidId()
        return PodcastId(kind, payload, virtual=True)
    lowered = text.lower()
    if not is_uuid(lowered):
        raise InvalidId()
    return PodcastId(kind, lowered, virtual=False)


def parse_show_id(text: str) -> PodcastId:
    return _parse(text, "show", SHOW_PREFIX)


def parse_episode_id(text: str) -> PodcastId:
    return _parse(text, "episode", EPISODE_PREFIX)


def is_cover_id(text: str) -> bool:
    return text.startswith((SHOW_COVER, EPISODE_COVER, SHOW_PREFIX, EPISODE_PREFIX))


def parse_cover_id(text: str) -> PodcastId:
    for cover, kind in ((SHOW_COVER, "show"), (EPISODE_COVER, "episode")):
        if text.startswith(cover):
            value = text[len(cover) :].lower()
            if not is_uuid(value):
                raise InvalidId()
            return PodcastId("show" if kind == "show" else "episode", value, virtual=False)
    if text.startswith(SHOW_PREFIX):
        return parse_show_id(text)
    if text.startswith(EPISODE_PREFIX):
        return parse_episode_id(text)
    raise InvalidId()
