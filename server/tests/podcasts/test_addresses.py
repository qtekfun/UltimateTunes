# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Addresses of `createPodcastChannel`."""

import pytest

from ultimatetunes.errors import UnsupportedUrl
from ultimatetunes.podcasts.addresses import show_id_from_url


@pytest.mark.parametrize(
    "url",
    [
        "https://music.youtube.com/playlist?list=PLabc",
        "https://music.youtube.com/playlist?list=MPSPPLabc",
        "https://music.youtube.com/browse/MPSPPLabc",
        "https://www.youtube.com/podcast/PLabc/",
        "https://youtube.com/watch?v=Pd4Kx9Lm2Qa&list=PLabc",
    ],
)
def test_allowed_addresses(url: str) -> None:
    assert show_id_from_url(url) == "PLabc"


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/feed.xml",
        "https://example.com/browse/MPSPPLabc",
        "https://music.youtube.com/browse/UCabc",
        "ftp://music.youtube.com/podcast/PLabc",
        "https://user:@music.youtube.com/podcast/PLabc",
        "https://music.youtube.com:8443/podcast/PLabc",
        "https://music.youtube.com/podcast/a%20b",
        "https://[bad/podcast/PLabc",
        "https://music.youtube.com/podcast/" + "a" * 3000,
    ],
)
def test_everything_else_is_refused(url: str) -> None:
    with pytest.raises(UnsupportedUrl):
        show_id_from_url(url)
