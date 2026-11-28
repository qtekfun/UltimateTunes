# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""`/ut/v1/podcasts` and the OpenSubsonic channels, against the contract schemas."""

from pathlib import Path
from typing import Any

import jsonschema  # type: ignore[import-untyped]  # dev-only, via schemathesis
import pytest
import respx
import yaml  # type: ignore[import-untyped]  # dev-only, via schemathesis
from fastapi.testclient import TestClient

from tests.podcasts.conftest import ANA, numbered, publish
from ultimatetunes.core.ratelimit import Limit
from ultimatetunes.core.services import Services
from ultimatetunes.podcasts.fake import (
    FOG_SIGNALS,
    NIGHT_PILOT,
    SHOW_ID,
    SLACK_WATER,
    FakePodcastCatalog,
)
from ultimatetunes.podcasts.service import podcast_settings
from ultimatetunes.search.catalog import CatalogUnavailable
from ultimatetunes.search.service import search_settings

OPENAPI = Path(__file__).resolve().parents[3] / "contracts" / "openapi"
SPECS = {
    name: yaml.safe_load((OPENAPI / name).read_text(encoding="utf-8"))
    for name in ("ut-v1.yaml", "opensubsonic-subset.yaml")
}
VIRTUAL = f"ytpodcast:{SHOW_ID}"
UNKNOWN = "0199d6a2-4c1e-7b3a-9f10-2a6c8e015999"
BASE = "/ut/v1/podcasts"


def valid(body: Any, component: str, spec: str = "ut-v1.yaml") -> Any:
    schema = {**SPECS[spec], "$ref": f"#/components/schemas/{component}"}
    jsonschema.Draft202012Validator(schema).validate(body)
    return body


def get(client: TestClient, path: str, component: str, user: str = "ana", **params: Any) -> Any:
    r = client.get(BASE + path, params=params, headers={"X-Api-Key": user})
    assert r.status_code == 200, r.text
    return valid(r.json(), component)


def follow(client: TestClient, user: str = "ana", **body: Any) -> Any:
    r = client.put(f"{BASE}/shows/{VIRTUAL}/follow", json=body, headers={"X-Api-Key": user})
    assert r.status_code == 200, r.text
    return valid(r.json(), "PodcastShow")


def rest(client: TestClient, name: str, user: str = "ana", **params: Any) -> Any:
    r = client.get(f"/rest/{name}", params={"f": "json", "apiKey": user, **params})
    assert r.status_code == 200
    return r.json()["subsonic-response"]


def rows(services: Services, table: str) -> int:
    with services.db.read() as conn:
        row = conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()  # noqa: S608
    assert row is not None
    return int(str(row["n"]))


def test_searching_and_viewing_create_nothing(client: TestClient, services: Services) -> None:
    found = get(client, "/search", "PodcastSearchResult", q="tide")
    assert found["shows"] == [
        {
            "id": VIRTUAL,
            "title": "Tide Tables",
            "author": None,
            "coverArt": VIRTUAL,
            "following": False,
        }
    ]
    first = found["episodes"][0]
    assert (first["id"], first["showId"]) == (f"ytepisode:{SLACK_WATER}", VIRTUAL)
    assert first["publishedDate"] == "2026-11-26"

    show = get(client, f"/shows/{VIRTUAL}", "PodcastShow")
    assert (show["id"], show["follow"], show["refreshedAt"]) == (VIRTUAL, None, None)
    page = get(client, f"/shows/{VIRTUAL}/episodes", "PodcastEpisodePage", limit=2)
    assert [e["id"] for e in page["episodes"]] == [
        f"ytepisode:{SLACK_WATER}",
        f"ytepisode:{NIGHT_PILOT}",
    ]
    assert page["nextOffset"] == 2
    rest_of = get(client, f"/shows/{VIRTUAL}/episodes", "PodcastEpisodePage", offset=2)
    assert (len(rest_of["episodes"]), rest_of["nextOffset"]) == (1, None)

    detail = get(client, f"/episodes/ytepisode:{SLACK_WATER}", "PodcastEpisodeDetail")
    assert (detail["showId"], detail["showTitle"]) == (VIRTUAL, "Tide Tables")
    assert detail["publishedAt"] == "2026-11-26T05:00:00.000Z"
    assert detail["durationMs"] == 4_381_000
    assert [c["startMs"] for c in detail["chapters"]] == [0, 270_000, 1_865_000]
    assert (detail["addedAt"], detail["state"], detail["download"]) == (None, "remote", None)
    assert rows(services, "podcast_shows") == rows(services, "podcast_episodes") == 0


def test_following(client: TestClient, services: Services) -> None:
    show = follow(client, speed=1.2)
    assert show["id"] != VIRTUAL
    assert show["coverArt"] == f"pd-{show['id']}"
    assert show["follow"] == {
        "speed": 1.2,
        "autoDownload": False,
        "followedAt": "2026-10-12T08:00:00.000Z",
    }
    assert rows(services, "podcast_episodes") == 3
    # Omitted fields keep their value; the second follow asks the catalog nothing.
    again = follow(client, autoDownload=True)
    assert (again["follow"]["speed"], again["follow"]["autoDownload"]) == (1.2, True)
    assert services.podcasts.calls == ["show"]  # type: ignore[attr-defined]

    listed = get(client, "/shows", "PodcastShowList")["shows"]
    assert [s["id"] for s in listed] == [show["id"]]
    assert get(client, "/shows", "PodcastShowList", user="ben")["shows"] == []
    # Both forms of the id resolve to the row.
    for ref in (VIRTUAL, show["id"]):
        assert get(client, f"/shows/{ref}", "PodcastShow")["id"] == show["id"]
    found = get(client, "/search", "PodcastSearchResult", q="tide")
    assert found["shows"][0]["following"] is True
    assert found["shows"][0]["id"] == show["id"]
    assert found["shows"][0]["author"] == "Harbour Radio Club"
    assert found["episodes"][0]["showId"] == show["id"]
    assert found["episodes"][0]["coverArt"].startswith("pe-")


def test_auto_download_since(client: TestClient, services: Services) -> None:
    def since() -> object:
        with services.db.read() as conn:
            row = conn.execute("SELECT auto_download_since FROM podcast_follows").fetchone()
        assert row is not None
        return row["auto_download_since"]

    follow(client)
    assert since() is None
    follow(client, autoDownload=True)
    first = since()
    services.clock.advance(60)  # type: ignore[attr-defined]
    follow(client, autoDownload=True)
    assert since() == first is not None
    follow(client, autoDownload=False)
    assert since() is None


def test_unfollowing(client: TestClient) -> None:
    # Not following, and no row at all: still 204.
    assert client.delete(f"{BASE}/shows/{VIRTUAL}/follow").status_code == 204
    show = follow(client)
    follow(client, user="ben")
    for _ in range(2):
        assert client.delete(f"{BASE}/shows/{show['id']}/follow").status_code == 204
    assert get(client, "/shows", "PodcastShowList")["shows"] == []
    assert len(get(client, "/shows", "PodcastShowList", user="ben")["shows"]) == 1
    assert client.delete(f"{BASE}/shows/{UNKNOWN}/follow").status_code == 404


@pytest.mark.parametrize(
    ("method", "path", "status"),
    [
        ("GET", f"/shows/{UNKNOWN}", 404),
        ("GET", f"/shows/{UNKNOWN}/episodes", 404),
        ("GET", f"/episodes/{UNKNOWN}", 404),
        ("PUT", f"/shows/{UNKNOWN}/follow", 404),
        ("GET", "/shows/ytpodcast:PLunknown", 404),
        ("GET", "/episodes/ytepisode:unknownunkn", 404),
        ("GET", "/shows/nonsense", 400),
        ("GET", "/search", 400),
    ],
)
def test_errors(client: TestClient, method: str, path: str, status: int) -> None:
    assert client.request(method, BASE + path, json={}).status_code == status


def test_bad_follow_settings(client: TestClient) -> None:
    for body in ({"speed": 4}, {"loud": True}):
        r = client.put(f"{BASE}/shows/{VIRTUAL}/follow", json=body)
        assert r.status_code == 400


def test_search_limits(
    client: TestClient, services: Services, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = search_settings()
    limit = Limit(config.search_user_rate_per_s, config.search_user_burst)
    for _ in range(int(config.search_user_burst)):
        services.rate_limiter.hit(f"search:user:{ANA}", limit)
    r = client.get(f"{BASE}/search", params={"q": "tide"})
    assert r.status_code == 429
    off = config.model_copy(update={"external_search": False})
    monkeypatch.setattr("ultimatetunes.podcasts.service.search_settings", lambda: off)
    r = client.get(f"{BASE}/search", params={"q": "tide"})
    assert (r.status_code, r.json()["code"]) == (409, "feature_disabled")


def test_the_back_catalogue(
    client: TestClient, services: Services, fake: FakePodcastCatalog
) -> None:
    publish(fake, *numbered(47))  # 50 episodes in all
    show = follow(client)
    path = f"/shows/{show['id']}/episodes"
    assert rows(services, "podcast_episodes") == 20
    # Someone who does not follow gets what is known, and nothing more is fetched.
    other = get(client, path, "PodcastEpisodePage", user="ben", limit=30)
    assert (len(other["episodes"]), other["nextOffset"]) == (20, None)

    first = get(client, path, "PodcastEpisodePage", limit=30)
    assert [e["title"] for e in first["episodes"]][:2] == ["Number 0", "Number 1"]
    assert first["nextOffset"] == 30
    second = get(client, path, "PodcastEpisodePage", offset=30, limit=30)
    assert second["nextOffset"] is None
    assert [e["title"] for e in second["episodes"]][-3:] == [
        "Slack water",
        "The night pilot",
        "Fog signals",
    ]
    calls = len(fake.calls)
    get(client, path, "PodcastEpisodePage", offset=30, limit=30)
    assert len(fake.calls) == calls  # complete: not asked again
    assert rows(services, "podcast_episodes") == 50
    # Back catalogue is dated to when the show was added, not "new".
    newest = get(client, "/new", "PodcastEpisodeList", limit=100)["episodes"]
    assert [e["title"] for e in newest][:2] == ["Number 0", "Number 1"]
    assert {e["addedAt"] for e in newest} == {"2026-10-12T08:00:00.000Z"}


def test_the_back_catalogue_leaves_new_episodes_to_the_refresh(
    client: TestClient, services: Services, fake: FakePodcastCatalog
) -> None:
    publish(fake, *numbered(47))
    show = follow(client)
    publish(fake, *numbered(1, start=100))
    page = get(client, f"/shows/{show['id']}/episodes", "PodcastEpisodePage", limit=30)
    assert page["episodes"][0]["title"] == "Number 0"
    assert rows(services, "podcast_episodes") == 29


def test_the_back_catalogue_stops_at_its_cap(
    client: TestClient,
    services: Services,
    fake: FakePodcastCatalog,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capped = podcast_settings().model_copy(update={"podcast_back_catalog_max": 25})
    monkeypatch.setattr("ultimatetunes.podcasts.service.podcast_settings", lambda: capped)
    publish(fake, *numbered(47))
    show = follow(client)
    page = get(client, f"/shows/{show['id']}/episodes", "PodcastEpisodePage", limit=100)
    assert (len(page["episodes"]), page["nextOffset"]) == (25, None)


def test_a_failing_back_catalogue_serves_what_is_known(
    client: TestClient, services: Services, fake: FakePodcastCatalog
) -> None:
    publish(fake, *numbered(47))
    show = follow(client)
    fake.fail_with = CatalogUnavailable()
    page = get(client, f"/shows/{show['id']}/episodes", "PodcastEpisodePage", limit=30)
    assert len(page["episodes"]) == 20
    r = client.get(f"{BASE}/shows/{show['id']}/episodes", params={"offset": 20})
    assert r.status_code == 502


def test_stored_episodes_carry_the_callers_progress(client: TestClient, services: Services) -> None:
    show = follow(client)
    page = get(client, f"/shows/{show['id']}/episodes", "PodcastEpisodePage")
    episode = page["episodes"][0]["id"]
    with services.db.transaction() as conn:
        conn.execute(
            "INSERT INTO podcast_progress (user_id, episode_id, position_ms, played, keep_file,"
            " changed_at, updated_at) VALUES (?, ?, 5000, 0, 1, ?, ?)",
            (ANA, episode, "2026-10-12T07:00:00.000Z", "2026-10-12T07:00:00.000Z"),
        )
    for ref in (episode, f"ytepisode:{SLACK_WATER}"):
        detail = get(client, f"/episodes/{ref}", "PodcastEpisodeDetail")
        assert detail["id"] == episode
        assert detail["progress"]["positionMs"] == 5000
        assert detail["progress"]["keep"] is True
    assert (
        get(client, f"/episodes/{episode}", "PodcastEpisodeDetail", user="ben")["progress"] is None
    )


@pytest.mark.parametrize("content", [b"", b"{", b"\xff\x00", b"[]"])
def test_an_unreadable_follow_body_is_a_problem(client: TestClient, content: bytes) -> None:
    r = client.put(
        f"{BASE}/shows/{VIRTUAL}/follow",
        content=content,
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 400
    assert r.headers["content-type"] == "application/problem+json"


@pytest.mark.parametrize(("state", "code"), [("downloading", None), ("failed", "x_code")])
def test_download_state(
    client: TestClient, services: Services, state: str, code: str | None
) -> None:
    follow(client)
    with services.db.transaction() as conn:
        conn.execute("UPDATE podcast_episodes SET state = ?, error_code = ?", (state, code))
    detail = get(client, f"/episodes/ytepisode:{FOG_SIGNALS}", "PodcastEpisodeDetail")
    error = detail["download"]["error"]
    assert error is None if code is None else error["code"] == code


def test_an_unknown_episode_of_a_known_show(
    client: TestClient, services: Services, fake: FakePodcastCatalog
) -> None:
    show = follow(client)
    publish(fake, *numbered(1))
    detail = get(client, "/episodes/ytepisode:vid00000000", "PodcastEpisodeDetail")
    assert (detail["id"], detail["showId"]) == ("ytepisode:vid00000000", show["id"])
    assert (detail["publishedAt"], detail["durationMs"]) == (None, None)
    assert rows(services, "podcast_episodes") == 3


def test_subsonic_channels(client: TestClient) -> None:
    assert (
        rest(
            client, "createPodcastChannel", url=f"https://music.youtube.com/playlist?list={SHOW_ID}"
        )["status"]
        == "ok"
    )
    body = rest(client, "getPodcasts")
    valid({"subsonic-response": body}, "GetPodcastsResponse", "opensubsonic-subset.yaml")
    channel = body["podcasts"]["channel"][0]
    assert channel["url"] == f"https://music.youtube.com/playlist?list={SHOW_ID}"
    assert [e["status"] for e in channel["episode"]] == ["new"] * 3
    bare = rest(client, "getPodcasts", id=channel["id"], includeEpisodes="false")
    assert "episode" not in bare["podcasts"]["channel"][0]

    newest = rest(client, "getNewestPodcasts", count=2)
    valid({"subsonic-response": newest}, "GetNewestPodcastsResponse", "opensubsonic-subset.yaml")
    assert [e["title"] for e in newest["newestPodcasts"]["episode"]] == [
        "Slack water",
        "The night pilot",
    ]
    one = rest(client, "getPodcastEpisode", id=f"ytepisode:{SLACK_WATER}")
    valid({"subsonic-response": one}, "GetPodcastEpisodeResponse", "opensubsonic-subset.yaml")
    assert one["podcastEpisode"]["streamId"] == one["podcastEpisode"]["id"]

    assert rest(client, "deletePodcastChannel", id=channel["id"])["status"] == "ok"
    assert rest(client, "getPodcasts")["podcasts"]["channel"] == []
    # A known show can still be asked for by id after unfollowing.
    assert rest(client, "getPodcasts", id=channel["id"])["podcasts"]["channel"]


def test_subsonic_ready_episode(client: TestClient, services: Services) -> None:
    follow(client)
    with services.db.transaction() as conn:
        conn.execute(
            "UPDATE podcast_episodes SET state = 'ready', content_type = 'audio/webm',"
            " size_bytes = 57400000, duration_ms = 4381000 WHERE yt_video_id = ?",
            (SLACK_WATER,),
        )
    episode = rest(client, "getPodcastEpisode", id=f"ytepisode:{SLACK_WATER}")["podcastEpisode"]
    assert (episode["status"], episode["suffix"], episode["bitRate"]) == ("completed", "webm", 105)


@pytest.mark.parametrize(
    ("name", "params", "code"),
    [
        ("getPodcasts", {"id": UNKNOWN}, 70),
        ("getPodcasts", {"id": VIRTUAL}, 70),
        ("getPodcastEpisode", {"id": UNKNOWN}, 70),
        ("getPodcastEpisode", {}, 10),
        ("getNewestPodcasts", {"count": 0}, 0),
        ("createPodcastChannel", {"url": "https://example.com/feed.xml"}, 0),
        ("deletePodcastChannel", {"id": UNKNOWN}, 70),
        ("deletePodcastChannel", {"id": "nonsense"}, 70),
    ],
)
def test_subsonic_errors(client: TestClient, name: str, params: dict[str, Any], code: int) -> None:
    assert rest(client, name, **params)["error"]["code"] == code


def test_covers(client: TestClient, respx_mock: respx.MockRouter) -> None:
    image = respx_mock.get(url__regex=r"https://(i\.ytimg\.com|yt3\.googleusercontent\.com)/.*")
    image.respond(200, content=b"jpeg", headers={"content-type": "image/jpeg"})

    def cover(ref: str) -> bytes:
        r = client.get("/rest/getCoverArt", params={"id": ref, "f": "json"})
        assert r.headers["content-type"] == "image/jpeg", r.text
        return bytes(r.content)

    # Without rows: from a search, then from the catalog.
    get(client, "/search", "PodcastSearchResult", q="tide")
    assert cover(VIRTUAL) == b"jpeg"
    assert cover(f"ytepisode:{SLACK_WATER}") == b"jpeg"
    show = follow(client)
    page = get(client, f"/shows/{show['id']}/episodes", "PodcastEpisodePage")
    assert cover(show["coverArt"]) == b"jpeg"
    assert cover(page["episodes"][0]["coverArt"]) == b"jpeg"
    # An episode without a thumbnail of its own shows its show's.
    assert cover(page["episodes"][1]["coverArt"]) == b"jpeg"
    assert cover(show["coverArt"]) == b"jpeg"  # from the disk cache
    assert image.call_count == 5
    for ref in (f"pd-{UNKNOWN}", f"pe-{UNKNOWN}"):
        r = client.get("/rest/getCoverArt", params={"id": ref, "f": "json"})
        assert r.json()["subsonic-response"]["error"]["code"] == 70


def test_covers_of_items_never_seen(client: TestClient, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(url__regex=r"https://.*").respond(
        200, content=b"png", headers={"content-type": "image/png"}
    )
    for ref in (VIRTUAL, f"ytepisode:{SLACK_WATER}"):
        assert client.get("/rest/getCoverArt", params={"id": ref}).content == b"png"
    # Fog signals has no thumbnail anywhere.
    r = client.get("/rest/getCoverArt", params={"id": f"ytepisode:{FOG_SIGNALS}", "f": "json"})
    assert r.json()["subsonic-response"]["error"]["code"] == 70
