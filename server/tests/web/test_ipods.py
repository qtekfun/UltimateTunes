# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The "iPods" page: a user sees and edits only their own iPods; the helper registers them."""

from fastapi.testclient import TestClient

from tests.web.conftest import People, login, make_client
from ultimatetunes.auth.service import AuthService
from ultimatetunes.core.services import Services

GIB = 1024**3


def register(client: TestClient, auth: AuthService, user_id: str, name: str, key: str) -> str:
    secret = auth.create_key(user_id, "helper", actor=None).secret
    r = client.post(
        "/ut/v1/ipod/devices",
        json={"name": name, "model": "nano6", "deviceKey": key * 64},
        headers={"X-Api-Key": secret},
    )
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def test_the_page_lists_only_my_ipods_and_saves_what_they_carry(
    app_factory: object, people: People, services: Services
) -> None:
    with make_client(app_factory) as ana, make_client(app_factory) as bob:
        ana_csrf = login(ana, people.ana)
        bob_csrf = login(bob, people.bob)
        auth: AuthService = ana.app.state.web.auth  # type: ignore[attr-defined]
        assert "No iPods yet." in ana.get("/web/ipods").text
        mine = register(ana, auth, people.ana.user.id, "Ana's pod", "a")
        theirs = register(bob, auth, people.bob.user.id, "Bob's pod", "b")
        page = ana.get("/web/ipods").text
        assert "Ana&#39;s pod" in page
        assert "Bob" not in page
        with services.db.read() as conn:
            row = conn.execute("SELECT id FROM albums LIMIT 1").fetchone()
        assert row is not None
        album = str(row["id"])
        # Every album of the library can be chosen, none ticked yet.
        page = ana.get("/web/ipods").text
        assert f'name="album" value="{album}">' in page

        form = {
            "csrf": ana_csrf,
            "name": "Kitchen pod",
            "max_gb": "8",
            "starred": "1",
            "library": "1",
            "album": album,
        }
        r = ana.post(f"/web/ipods/{mine}/settings", data=form)
        assert r.status_code == 303
        assert r.headers["location"] == "/web/ipods?done=saved"
        saved = ana.get("/ut/v1/ipod/devices", headers=_key(ana, auth, people)).json()
        device = saved["devices"][0]
        assert device["name"] == "Kitchen pod"
        assert device["maxBytes"] == 8 * GIB
        assert {(s["kind"], s["id"]) for s in device["sources"]} == {
            ("starred", "starred"),
            ("album", album),
            ("library", "library"),
        }
        after = ana.get("/web/ipods?done=saved").text
        assert "Saved." in after
        assert 'name="library" value="1" checked>' in after
        assert after.count(f'value="{album}"') == 1  # listed once, ticked
        assert f'name="album" value="{album}" checked>' in after
        many = {**form, "album": [f"a{n}" for n in range(201)]}
        r = ana.post(f"/web/ipods/{mine}/settings", data=many)
        assert r.status_code == 400
        assert "at most 200" in r.text

        # Another user's device is not found, for both actions.
        r = ana.post(f"/web/ipods/{theirs}/settings", data={**form})
        assert r.status_code == 404
        r = ana.post(f"/web/ipods/{theirs}/delete", data={"csrf": ana_csrf})
        assert r.status_code == 404
        assert bob.get("/web/ipods").text.count("Bob&#39;s pod") >= 1
        assert bob_csrf


def _key(client: TestClient, auth: AuthService, people: People) -> dict[str, str]:
    return {"X-Api-Key": auth.create_key(people.ana.user.id, "reader", actor=None).secret}


def test_a_bad_size_or_source_is_refused_and_delete_removes(
    app_factory: object, people: People
) -> None:
    with make_client(app_factory) as ana:
        csrf = login(ana, people.ana)
        auth: AuthService = ana.app.state.web.auth  # type: ignore[attr-defined]
        mine = register(ana, auth, people.ana.user.id, "Pod", "c")
        base = {"csrf": csrf, "name": "Pod"}
        for size in ("abc", "0", "-3", "99999"):
            r = ana.post(f"/web/ipods/{mine}/settings", data={**base, "max_gb": size})
            assert r.status_code == 400
            assert "whole number of GB" in r.text
        r = ana.post(f"/web/ipods/{mine}/settings", data={**base, "playlist": "no-such-list"})
        assert r.status_code == 400
        r = ana.post(f"/web/ipods/{mine}/settings", data={**base, "max_gb": ""})
        assert r.status_code == 303
        r = ana.post(f"/web/ipods/{mine}/delete", data={"csrf": csrf})
        assert r.status_code == 303
        assert "No iPods yet." in ana.get("/web/ipods").text


def test_settings_links_to_the_page(client: TestClient, ana: str) -> None:
    assert "/web/ipods" in client.get("/web/settings").text


def test_the_page_is_in_spanish_when_asked(client: TestClient, ana: str) -> None:
    r = client.get("/web/ipods", headers={"Accept-Language": "es"})
    assert "Todavía no hay iPods." in r.text
