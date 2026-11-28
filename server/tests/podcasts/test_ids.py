# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Podcast ids and cover art ids (contracts/ids.md)."""

import pytest

from ultimatetunes.errors import InvalidId
from ultimatetunes.podcasts import ids

UUID = "0199d6a2-4c1e-7b3a-9f10-2a6c8e015001"


def test_show_and_episode_ids() -> None:
    assert ids.parse_show_id(UUID.upper()) == ids.PodcastId("show", UUID, virtual=False)
    assert ids.parse_show_id("ytpodcast:PLabc") == ids.PodcastId("show", "PLabc", virtual=True)
    assert ids.parse_episode_id("ytepisode:Pd4Kx9Lm2Qa").value == "Pd4Kx9Lm2Qa"
    assert ids.parse_episode_id(UUID).virtual is False
    assert ids.show_virtual_id("PLabc") == "ytpodcast:PLabc"
    assert ids.episode_virtual_id("Pd4Kx9Lm2Qa") == "ytepisode:Pd4Kx9Lm2Qa"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "ytpodcast:",
        "ytpodcast:a b",
        "ytpodcast:" + "a" * 65,
        "ytepisode:Pd4Kx9Lm2Qa",
        "YTPODCAST:PLabc",
        "yt:Pd4Kx9Lm2Qa",
        "../etc",
        "ytpodcast:%2e%2e",
    ],
)
def test_bad_show_ids(text: str) -> None:
    with pytest.raises(InvalidId):
        ids.parse_show_id(text)


@pytest.mark.parametrize(
    "text", ["ytepisode:short", "ytepisode:Pd4Kx9Lm2Qaa", "ytpodcast:PLabc", "nope"]
)
def test_bad_episode_ids(text: str) -> None:
    with pytest.raises(InvalidId):
        ids.parse_episode_id(text)


def test_cover_ids() -> None:
    assert ids.parse_cover_id(f"pd-{UUID}") == ids.PodcastId("show", UUID, virtual=False)
    assert ids.parse_cover_id(f"pe-{UUID.upper()}") == ids.PodcastId("episode", UUID, False)
    assert ids.parse_cover_id("ytpodcast:PLabc").kind == "show"
    assert ids.parse_cover_id("ytepisode:Pd4Kx9Lm2Qa").kind == "episode"
    assert ids.is_cover_id("pd-x")
    assert not ids.is_cover_id("al-x")
    for bad in ("pd-x", "pe-", "al-" + UUID):
        with pytest.raises(InvalidId):
            ids.parse_cover_id(bad)
