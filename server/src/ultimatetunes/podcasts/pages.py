# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Stores a catalog show page: the follow, the refresh and the back catalogue all go through
here, inside the caller's transaction.

`list_seq` keeps the upstream order (larger is newer). Unknown episodes listed above the first
known one are newer: numbered above the maximum and first seen now. The others are back
catalogue: numbered below the minimum and dated to when the show was added, so a client does
not take them for new ones.
"""

from collections.abc import Mapping
from datetime import datetime

from ultimatetunes.core.clock import Clock, format_ts
from ultimatetunes.db.driver import Connection
from ultimatetunes.ids.uuid7 import new_id
from ultimatetunes.podcasts.catalog import CatalogShow, EpisodeInfo, ShowEpisode
from ultimatetunes.podcasts.repository import PodcastRepository, ShowRow


def _appeared(show: ShowRow, published: datetime | None, older_only: bool) -> str | None:
    """The earliest moment a new episode can have appeared; None when it is not new."""
    if show.refreshed_at is None or older_only:
        return None
    if published is None:
        return show.refreshed_at
    return max(show.refreshed_at, format_ts(published))


def store_page(
    conn: Connection,
    clock: Clock,
    page: CatalogShow,
    infos: Mapping[str, EpisodeInfo] | None = None,
    *,
    older_only: bool = False,
) -> tuple[ShowRow, list[str]]:
    """The show and the ids of the episodes added above the ones already known. `older_only`
    (the back catalogue) leaves those to the refresh, which gets their publication date."""
    repo = PodcastRepository(conn)
    now = format_ts(clock.now())
    show = repo.save_show(page, now, new_id(clock))
    known = repo.episodes_by_video([e.video_id for e in page.episodes])
    first_known = next(
        (
            index
            for index, item in enumerate(page.episodes)
            if (row := known.get(item.video_id)) is not None and row.show_id == show.id
        ),
        len(page.episodes),
    )
    above: list[ShowEpisode] = []
    below: list[ShowEpisode] = []
    for index, item in enumerate(page.episodes):
        row = known.get(item.video_id)
        if row is None:
            (above if index < first_known else below).append(item)
        elif row.show_id == show.id:  # one video has one episode row
            repo.update_episode(row, item, now)
    if older_only and first_known < len(page.episodes):
        above = []
    low, high = repo.sequence_bounds(show.id) or (1, 0)
    added: list[str] = []
    # `above` is newest first: the oldest of them gets the lowest new number.
    for offset, item in enumerate(reversed(above), start=1):
        info = (infos or {}).get(item.video_id)
        published = info.published_at if info else None
        episode_id = new_id(clock)
        repo.add_episode(
            episode_id=episode_id,
            show_id=show.id,
            item=item,
            list_seq=high + offset,
            info=info,
            published_at=None if published is None else format_ts(published),
            discovered_at=now,
            # Only what appeared since the last check is new: a first page is not.
            auto_from=_appeared(show, published, older_only),
        )
        added.append(episode_id)
    for offset, item in enumerate(below, start=1):
        repo.add_episode(
            episode_id=new_id(clock),
            show_id=show.id,
            item=item,
            list_seq=low - offset,
            info=None,
            published_at=None,
            discovered_at=show.created_at,
        )
    return show, added
