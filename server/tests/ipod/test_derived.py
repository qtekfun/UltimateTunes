# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The `DerivedCopies` seam: its database stand-in, the fake and the settings."""

from pathlib import Path

import pytest
from fastapi import FastAPI
from starlette.requests import Request

from tests.ipod.conftest import track
from ultimatetunes.core.clock import FakeClock
from ultimatetunes.core.services import Services
from ultimatetunes.ipod.derived import DbDerivedCopies, DerivedStatus, derived_copies
from ultimatetunes.ipod.fake import FakeDerivedCopies
from ultimatetunes.ipod.settings import IpodSettings


def insert(  # noqa: PLR0913 - one row of the table
    services: Services,
    n: int,
    sha: str,
    state: str,
    created: str,
    *,
    path: str | None = None,
    size: int | None = None,
    digest: str | None = None,
) -> None:
    with services.db.transaction() as tx:
        tx.execute(
            "INSERT INTO ipod_derived (track_id, source_sha256, state, format, bitrate_kbps,"
            " path, size_bytes, sha256, created_at, last_used_at)"
            " VALUES (?, ?, ?, 'm4a-aac', 128, ?, ?, ?, ?, ?)",
            (track(n), sha, state, path, size, digest, created, created),
        )


def count(services: Services) -> object:
    with services.db.read() as conn:
        return conn.execute("SELECT COUNT(*) FROM ipod_derived").scalar()


def test_no_row_is_pending_and_request_records_one_row(
    services: Services, clock: FakeClock
) -> None:
    copies = DbDerivedCopies(services.db, clock)
    assert copies.status(track(1)) == DerivedStatus("pending")
    copies.request(track(1))
    copies.request(track(1))  # idempotent
    assert copies.status(track(1)) == DerivedStatus("pending", bitrate_kbps=256)
    with services.db.read() as conn:
        rows = conn.execute("SELECT source_sha256, state, created_at FROM ipod_derived").fetchall()
    assert [(r["source_sha256"], r["state"], r["created_at"]) for r in rows] == [
        ("", "pending", "2026-10-12T08:00:00.000Z")
    ]


def test_a_ready_copy_wins_over_pending_and_the_newest_over_older(
    services: Services, clock: FakeClock
) -> None:
    insert(services, 1, "a", "pending", "2026-01-03")
    insert(services, 1, "b", "ready", "2026-01-01", path="old.m4a", size=1, digest="1" * 64)
    insert(services, 1, "c", "ready", "2026-01-02", path="new.m4a", size=2, digest="2" * 64)
    copies = DbDerivedCopies(services.db, clock)
    assert copies.status(track(1)) == DerivedStatus("ready", 2, "2" * 64, 128)
    copies.request(track(1))  # a copy exists: nothing is added
    assert count(services) == 3


def test_failed_only_when_every_copy_failed(services: Services, clock: FakeClock) -> None:
    copies = DbDerivedCopies(services.db, clock)
    insert(services, 1, "a", "failed", "2026-01-01")
    assert copies.status(track(1)) == DerivedStatus("failed", bitrate_kbps=128)
    insert(services, 1, "b", "pending", "2026-01-02")
    assert copies.status(track(1)).state == "pending"
    copies.request(track(1))  # a failed copy is not retried here
    assert count(services) == 2


def test_a_ready_row_without_its_file_facts_is_not_ready(
    services: Services, clock: FakeClock
) -> None:
    insert(services, 1, "a", "ready", "2026-01-01", path="x.m4a", size=5)  # no sha256
    insert(services, 2, "a", "ready", "2026-01-01", size=5, digest="3" * 64)  # no path
    copies = DbDerivedCopies(services.db, clock)
    assert copies.status(track(1)).state == "pending"
    assert copies.status(track(2)).state == "pending"


def test_the_fake_is_pending_until_told_otherwise() -> None:
    fake = FakeDerivedCopies()
    assert fake.status("t") == DerivedStatus("pending")
    fake.request("t")
    fake.request("t")
    assert fake.requested == ["t", "t"]
    assert FakeDerivedCopies({"t": DerivedStatus("failed")}).status("t").state == "failed"


def request_for(app: FastAPI) -> Request:
    return Request({"type": "http", "app": app, "headers": []})


def test_an_installed_implementation_wins_over_the_stand_in(services: Services) -> None:
    app = FastAPI()
    app.state.services = services
    assert isinstance(derived_copies(request_for(app)), DbDerivedCopies)
    installed = FakeDerivedCopies()
    app.state.ipod_derived = installed
    assert derived_copies(request_for(app)) is installed


def test_the_derived_root_is_a_setting(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("UT_IPOD_DERIVED_DIR", raising=False)
    assert IpodSettings().ipod_derived_dir == Path("/data/ipod-derived")
    monkeypatch.setenv("UT_IPOD_DERIVED_DIR", str(tmp_path))
    assert IpodSettings().ipod_derived_dir == tmp_path
