# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The engine's dry run and guards on a synthetic volume, and the commands (fake server)."""

import io
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests import safety_volume as sv
from tests.test_cdb_writer import nano6
from ultimatetunes_ipod import cli
from ultimatetunes_ipod.errors import IpodError
from ultimatetunes_ipod.itunes.artwork_writer import RawImage
from ultimatetunes_ipod.sync import diff as differ
from ultimatetunes_ipod.sync import engine, identity
from ultimatetunes_ipod.sync.server import Manifest, ManifestTrack

NOW = datetime(2026, 12, 7, 1, 2, 3, tzinfo=UTC)


def item(track_id: str, sha: str | None = "c" * 64) -> ManifestTrack:
    return ManifestTrack(
        track_id, "Song " + track_id, "Artist", "Album", "", "", 1, 1, 2020, 1000, 10, sha, 256
    )


class FakeRemote:
    def __init__(self, *tracks: ManifestTrack, fail_report: bool = False) -> None:
        self.tracks = tracks
        self.reports: list[dict[str, object]] = []
        self.registered: list[tuple[str, str, str]] = []
        self.fail_report = fail_report

    def register(self, name: str, model: str, device_key: str) -> str:
        self.registered.append((name, model, device_key))
        return "dev1"

    def manifest(self, device_id: str) -> Manifest:
        return Manifest(device_id, "etag", self.tracks)

    def download(self, track_id: str, dest: Path, size: int, sha256: str) -> None:
        raise AssertionError("a dry run downloads nothing")

    def report(self, device_id: str, report: dict[str, object]) -> None:
        if self.fail_report:
            raise IpodError("down")
        self.reports.append(report)


def volume(tmp_path: Path) -> Path:
    return sv.make_volume(tmp_path / "pod", cdb=sv.sealed(nano6()))


def options(tmp_path: Path, *, apply: bool = False) -> engine.Options:
    return engine.Options(
        volume=tmp_path / "pod", state_dir=tmp_path / "state", now=lambda: NOW, apply=apply
    )


def test_a_dry_run_lists_the_plan_and_writes_nothing(tmp_path: Path) -> None:
    volume(tmp_path)
    before = sv.snapshot(tmp_path / "pod")
    remote = FakeRemote(item("a"), item("b"), item("c", None))
    outcome = engine.run(options(tmp_path), remote, lambda p: None)
    assert outcome.status == "dry-run"
    assert len(outcome.plan) == 2
    assert (outcome.added, outcome.removed) == (2, 0)  # what --apply would do
    assert outcome.skipped == 1
    assert remote.registered[0][1] == "nano6"
    assert len(remote.registered[0][2]) == 64
    assert sv.snapshot(tmp_path / "pod") == before
    assert not (tmp_path / "state").exists()


def test_apply_with_nothing_to_do_is_ok_and_writes_nothing(tmp_path: Path) -> None:
    volume(tmp_path)
    before = sv.snapshot(tmp_path / "pod")
    outcome = engine.run(options(tmp_path, apply=True), FakeRemote(), lambda p: None)
    assert outcome.status == "ok"
    assert outcome.plan == []
    assert sv.snapshot(tmp_path / "pod") == before


def test_removing_most_of_ours_needs_an_explicit_flag() -> None:
    from tests.test_sync_identity import on_device  # noqa: PLC0415

    gone = tuple(on_device(n, "x", n) for n in range(3))
    result = differ.Diff((), gone, 1, 0)
    with pytest.raises(engine.SyncError, match="allow-shrink"):
        engine._guard(result, 4, allow=False)
    engine._guard(result, 4, allow=True)
    engine._guard(differ.Diff((), gone[:1], 1, 0), 1, allow=False)
    engine._guard(result, 0, allow=False)


def test_old_backups_are_pruned(tmp_path: Path) -> None:
    for number in range(5):
        folder = tmp_path / f"2026120{number}-000000" / "files"
        folder.mkdir(parents=True)
        (folder / "x").write_bytes(b"1")
    engine._prune(tmp_path)
    assert len(list(tmp_path.iterdir())) == engine.KEEP_BACKUPS


def options_for_report() -> engine.Options:
    return engine.Options(volume=Path("x"), state_dir=Path("y"), now=lambda: NOW)


def test_a_lost_report_is_noted_not_raised() -> None:
    outcome = engine.Outcome("ok")
    engine._report(
        engine._Session(options_for_report(), FakeRemote(fail_report=True), "d", NOW), outcome
    )
    assert "report was not delivered" in outcome.errors[0]
    ok = FakeRemote()
    engine._report(
        engine._Session(options_for_report(), ok, "d", NOW), engine.Outcome("ok", added=1)
    )
    assert ok.reports[0]["status"] == "ok"
    assert ok.reports[0]["added"] == 1


def test_download_failures_are_collected_and_the_rest_continue(tmp_path: Path) -> None:
    class Flaky(FakeRemote):
        def download(self, track_id: str, dest: Path, size: int, sha256: str) -> None:
            if track_id == "bad":
                raise IpodError("mismatch")
            dest.write_bytes(b"x")

    outcome = engine.Outcome("ok")
    session = engine._Session(options(tmp_path), Flaky(), "device", NOW)
    done = engine._download(session, (item("bad"), item("good")), tmp_path, outcome)
    assert list(done) == ["good"]
    assert "download of" in outcome.errors[0]


# --- commands ----------------------------------------------------------------------------


class Out:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def __call__(self, text: str) -> None:
        self.lines.append(text)

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


def deps(out: Out, remote: FakeRemote | None = None, mounts: str = "") -> cli.Deps:
    return cli.Deps(
        out=out,
        mounts=lambda: mounts,
        now=lambda: NOW,
        server=lambda url, key: remote or FakeRemote(),
        cover=lambda p: None,
    )


def test_scan_reports_devices_and_the_empty_case(tmp_path: Path) -> None:
    out = Out()
    assert cli.main(["scan"], {}, deps(out)) == cli.OK
    assert "no iPod" in out.text
    pod = volume(tmp_path)
    out = Out()
    cli.main(["scan"], {}, deps(out, mounts=f"/dev/x {pod} vfat rw 0 0"))
    assert "NANO_6" in out.text
    broken = tmp_path / "b"
    (broken / "iPod_Control").mkdir(parents=True)
    out = Out()
    cli.main(["scan"], {}, deps(out, mounts=f"/dev/x {broken} vfat rw 0 0"))
    assert "not usable" in out.text


def test_verify_a_healthy_and_a_refused_volume(tmp_path: Path) -> None:
    pod = volume(tmp_path)
    out = Out()
    code = cli.main(["verify", str(pod)], {}, deps(out))
    assert "tracks: 5" in out.text
    assert code in (cli.OK, cli.FAILED)
    out = Out()
    assert cli.main(["verify", str(tmp_path / "none")], {}, deps(out)) == cli.FAILED
    assert out.text.startswith("error:")


def test_backup_then_restore_needs_yes(tmp_path: Path) -> None:
    pod = volume(tmp_path)
    dest = tmp_path / "bk"
    out = Out()
    assert cli.main(["backup", str(pod), "--dest", str(dest)], {}, deps(out)) == cli.OK
    assert "backed up" in out.text
    out = Out()
    assert cli.main(["restore", str(pod), str(dest)], {}, deps(out)) == cli.USAGE
    assert "--yes" in out.text
    out = Out()
    assert cli.main(["restore", str(pod), str(dest), "--yes"], {}, deps(out)) == cli.OK
    assert "restored" in out.text
    out = Out()
    env = {"XDG_DATA_HOME": str(tmp_path / "data")}
    assert cli.main(["backup", str(pod)], env, deps(out)) == cli.OK
    assert (tmp_path / "data" / "ultimatetunes-ipod" / "backups").is_dir()


def test_sync_needs_server_and_key_and_never_prints_the_key(tmp_path: Path) -> None:
    pod = volume(tmp_path)
    out = Out()
    assert cli.main(["sync", str(pod)], {}, deps(out)) == cli.USAGE
    keyfile = tmp_path / "key"
    keyfile.write_text("topsecret\n", encoding="utf-8")
    out = Out()
    env = {"XDG_DATA_HOME": str(tmp_path / "data"), "UT_SERVER_URL": "https://t.example"}
    code = cli.main(
        ["sync", str(pod), "--key-file", str(keyfile)], env, deps(out, FakeRemote(item("a")))
    )
    assert code == cli.OK
    assert "dry run" in out.text
    assert "+ Artist - Song a" in out.text
    assert "topsecret" not in out.text
    out = Out()
    env2 = {"UT_API_KEY": "k", "XDG_DATA_HOME": str(tmp_path / "data")}
    assert cli.main(["sync", str(pod), "--server", "https://t.example"], env2, deps(out)) == cli.OK


def test_state_dir_follows_xdg_then_home() -> None:
    assert cli.state_dir({"XDG_DATA_HOME": "/x"}) == Path("/x/ultimatetunes-ipod")
    assert cli.state_dir({}).name == "ultimatetunes-ipod"


def test_removed_tracks_lose_their_files_but_nothing_outside_music(tmp_path: Path) -> None:
    from tests.test_sync_identity import on_device  # noqa: PLC0415

    music = tmp_path / "iPod_Control" / "Music" / "F07"
    music.mkdir(parents=True)
    mine = music / "UABC.m4a"
    mine.write_bytes(b"x")
    outside = tmp_path / "keep.txt"
    outside.write_bytes(b"y")
    gone = (
        on_device(1, ":iPod_Control:Music:F07:UABC.m4a"),
        on_device(2, ":iPod_Control:Music:F07:UMISSING.m4a"),
        on_device(3, ":iPod_Control:Music:..:..:..:keep.txt"),
        on_device(4, "nocolons"),
    )
    engine._delete_files(tmp_path, gone)
    assert not mine.exists()
    assert outside.exists()


# --- a full apply on a synthetic volume --------------------------------------------------


def full_volume(tmp_path: Path) -> Path:
    import sqlite3  # noqa: PLC0415

    from tests.test_sqlite_writer import make_template  # noqa: PLC0415
    from ultimatetunes_ipod.itunes import artwork_writer as art  # noqa: PLC0415

    pod = sv.make_volume(tmp_path / "pod", cdb=sv.sealed(nano6()))
    control = pod / "iPod_Control"
    library = control / "iTunes" / "iTunes Library.itlp"
    for old in library.iterdir():
        old.unlink()
    make_template(library)
    connection = sqlite3.connect(library / "Library.itdb")
    connection.execute("UPDATE version_info SET major = 1, minor = 115")
    connection.commit()
    connection.close()
    from ultimatetunes_ipod.itunes import sqlite_writer  # noqa: PLC0415

    sqlite_writer.write_locations_book(library, sv.GUID, sv.RANDOM)
    store = art.ArtworkStore.empty(art.NANO6, bytes(range(24)))
    files = store.serialise()
    for name, content in files.files.items():
        (control / "Artwork" / name).write_bytes(content)
    return pod


class Copies(FakeRemote):
    def __init__(self, *tracks: ManifestTrack, bad: str = "") -> None:
        super().__init__(*tracks)
        self.bad = bad

    def download(self, track_id: str, dest: Path, size: int, sha256: str) -> None:
        if track_id == self.bad:
            raise IpodError("does not match")
        dest.write_bytes(b"m4a-" + track_id.encode())


def picture(path: Path) -> RawImage | None:
    from tests.test_artwork_writer import gradient  # noqa: PLC0415

    return gradient(600, 600) if path.name.startswith("000000") else None


def test_a_full_sync_adds_then_removes_and_the_device_stays_valid(tmp_path: Path) -> None:
    from ultimatetunes_ipod.itunes import container, entries  # noqa: PLC0415
    from ultimatetunes_ipod.safety.identify import identify  # noqa: PLC0415

    pod = full_volume(tmp_path)
    remote = Copies(item("a"), item("b"), item("c"))
    outcome = engine.run(options(tmp_path, apply=True), remote, picture)
    assert outcome.status == "ok"
    assert (outcome.added, outcome.removed) == (3, 0)
    tree = container.body((pod / "iPod_Control/iTunes/iTunesCDB").read_bytes())
    assert len(entries.read_tracks(tree)) == 5 + 3
    assert identify(pod).signature.value == "valid"
    assert len(list((pod / "iPod_Control/Music").glob("F*/U*.m4a"))) == 3
    assert remote.reports[-1]["status"] == "ok"
    assert not list((tmp_path / "state" / "work").iterdir())

    # the same manifest again changes nothing; an empty one removes ours and their files
    again = engine.run(
        options(tmp_path, apply=True), Copies(item("a"), item("b"), item("c")), picture
    )
    assert again.status == "ok"
    assert again.kept == 3
    assert again.plan == []
    shrink = engine.Options(
        volume=pod, state_dir=tmp_path / "state", now=lambda: NOW, apply=True, allow_shrink=True
    )
    gone = engine.run(shrink, Copies(), picture)
    assert gone.removed == 3
    assert not list((pod / "iPod_Control/Music").glob("F*/U*.m4a"))
    tree = container.body((pod / "iPod_Control/iTunes/iTunesCDB").read_bytes())
    assert len(entries.read_tracks(tree)) == 5


def test_an_empty_library_can_be_filled(tmp_path: Path) -> None:
    from ultimatetunes_ipod.itunes import cdb_writer, container, entries  # noqa: PLC0415
    from ultimatetunes_ipod.safety.identify import identify  # noqa: PLC0415

    pod = full_volume(tmp_path)
    empty = nano6()
    for track in entries.read_tracks(empty):
        empty = cdb_writer.remove_track(empty, track.track_id)
    (pod / "iPod_Control/iTunes/iTunesCDB").write_bytes(sv.sealed(empty))
    outcome = engine.run(options(tmp_path, apply=True), Copies(item("a"), item("b")), picture)
    assert (outcome.status, outcome.added) == ("ok", 2)
    tree = container.body((pod / "iPod_Control/iTunes/iTunesCDB").read_bytes())
    assert len(entries.read_tracks(tree)) == 2
    assert identify(pod).signature.value == "valid"


def test_one_failed_download_is_partial_and_the_rest_is_written(tmp_path: Path) -> None:
    pod = full_volume(tmp_path)
    remote = Copies(item("a"), item("b"), bad="a")
    outcome = engine.run(options(tmp_path, apply=True), remote, lambda p: None)
    assert outcome.status == "partial"
    assert outcome.added == 1
    assert len(list((pod / "iPod_Control/Music").glob("F*/U*.m4a"))) == 1


def test_a_failed_verification_restores_the_device(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pod = full_volume(tmp_path)
    before = sv.snapshot(pod)

    def refuse(opts: engine.Options, expected: set[int]) -> None:
        raise engine.SyncError("no")

    monkeypatch.setattr(engine, "_verify", refuse)
    remote = Copies(item("a"))
    outcome = engine.run(options(tmp_path, apply=True), remote, lambda p: None)
    assert outcome.status == "failed"
    assert "SyncError" in outcome.errors[0]
    assert sv.snapshot(pod) == before
    assert remote.reports[-1]["status"] == "failed"


def test_verification_refuses_a_library_that_lacks_the_new_tracks(tmp_path: Path) -> None:
    pod = full_volume(tmp_path)
    with pytest.raises(engine.SyncError, match="does not hold"):
        engine._verify(options(tmp_path), {12345})
    sound = pod / "iPod_Control/iTunes/iTunes Library.itlp/Library.itdb"
    sound.write_bytes(b"damaged")
    with pytest.raises(IpodError):
        engine._verify(options(tmp_path), set())


def test_a_device_without_artwork_database_is_refused_and_restored(tmp_path: Path) -> None:
    pod = full_volume(tmp_path)
    (pod / "iPod_Control/Artwork/ArtworkDB").unlink()
    before = sv.snapshot(pod)
    outcome = engine.run(options(tmp_path, apply=True), Copies(item("a")), lambda p: None)
    assert outcome.status == "failed"
    assert "ArtworkDB" in outcome.errors[0]
    assert sv.snapshot(pod) == before


def test_verification_checks_the_signature_and_the_sqlite_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace  # noqa: PLC0415

    from ultimatetunes_ipod.itunes.container import SignatureStatus  # noqa: PLC0415

    full_volume(tmp_path)
    name = "ultimatetunes_ipod.sync.engine."
    with monkeypatch.context() as patch:
        patch.setattr(
            name + "identify", lambda v: SimpleNamespace(signature=SignatureStatus.INVALID)
        )
        with pytest.raises(engine.SyncError, match="signature"):
            engine._verify(options(tmp_path), set())
    fake = SimpleNamespace(
        SET_DIR="iTunes Library.itlp", inspect_set=lambda f: SimpleNamespace(healthy=False)
    )
    monkeypatch.setattr(name + "sqlite_set", fake)
    with pytest.raises(engine.SyncError, match="SQLite"):
        engine._verify(options(tmp_path), set())


def test_sync_prints_errors_and_no_dry_run_note_when_applied(tmp_path: Path) -> None:
    pod = full_volume(tmp_path)
    out = Out()
    env = {"XDG_DATA_HOME": str(tmp_path / "data"), "UT_API_KEY": "k", "UT_SERVER_URL": "https://t"}
    remote = Copies(item("a"), item("b"), bad="a")
    code = cli.main(["sync", str(pod), "--apply"], env, deps(out, remote))
    assert code == cli.OK
    assert "partial" in out.text
    assert "error: download of" in out.text
    assert "dry run" not in out.text


def test_the_default_output_goes_to_stdout(capsys: pytest.CaptureFixture[str]) -> None:
    cli._write("hello")
    assert capsys.readouterr().out == "hello\n"


def test_python_dash_m_runs_the_command(monkeypatch: pytest.MonkeyPatch) -> None:
    import runpy  # noqa: PLC0415
    import sys  # noqa: PLC0415

    monkeypatch.setattr(sys, "argv", ["ultimatetunes-ipod", "verify", "/nonexistent-volume"])
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("ultimatetunes_ipod", run_name="__main__")
    assert stop.value.code == 1


def test_the_real_opener_is_the_one_that_refuses_redirects(monkeypatch: pytest.MonkeyPatch) -> None:
    import urllib.request  # noqa: PLC0415

    from ultimatetunes_ipod.sync import server  # noqa: PLC0415

    seen: list[float] = []

    def fake(request: urllib.request.Request, timeout: float) -> object:
        seen.append(timeout)
        return "answer"

    monkeypatch.setattr(server._OPENER, "open", fake)
    request = urllib.request.Request("https://t.example/x")
    assert str(server._open(request, 5.0)) == "answer"
    assert seen == [5.0]


def test_extras_of_a_tree_without_tracks_is_empty() -> None:
    from ultimatetunes_ipod.itunes import entries  # noqa: PLC0415

    assert entries.read_extras(b"") == {}


# --- play counts ---------------------------------------------------------------------------


def write_counts(pod: Path, rows: list[tuple[int, int]]) -> None:
    import struct  # noqa: PLC0415

    head = b"mhdp" + struct.pack("<III", 0x60, 28, len(rows)) + bytes(0x60 - 16)
    body = b"".join(struct.pack("<II", c, t) + bytes(20) for c, t in rows)
    (pod / "iPod_Control/iTunes/Play Counts").write_bytes(head + body)


def test_plays_are_reported_once_and_the_file_is_consumed(tmp_path: Path) -> None:
    pod = full_volume(tmp_path)
    songs = (item("a"), item("b"))
    engine.run(options(tmp_path, apply=True), Copies(*songs), lambda p: None)
    # five foreign tracks, then ours in the order they were added
    write_counts(pod, [(9, 1)] * 5 + [(2, 3_900_000_000), (0, 0)])
    dry = engine.run(options(tmp_path), Copies(*songs), lambda p: None)
    assert dry.plays == 1
    assert (pod / "iPod_Control/iTunes/Play Counts").exists()

    remote = Copies(*songs)
    done = engine.run(options(tmp_path, apply=True), remote, lambda p: None)
    assert done.status == "ok"
    assert done.plays == 1
    sent = remote.reports[-1]["plays"]
    assert sent == [{"trackId": "a", "count": 2, "lastPlayedAt": "2027-08-01T21:20:00Z"}]
    assert not (pod / "iPod_Control/iTunes/Play Counts").exists()
    assert (pod / "iPod_Control/iTunes/Play Counts.bak").exists()
    assert not (tmp_path / "state" / "pending-plays.json").exists()


def test_undelivered_plays_wait_for_the_next_sync(tmp_path: Path) -> None:
    pod = full_volume(tmp_path)
    songs = (item("a"),)
    engine.run(options(tmp_path, apply=True), Copies(*songs), lambda p: None)
    write_counts(pod, [(1, 1)] * 5 + [(4, 0)])
    down = Copies(*songs)
    down.fail_report = True
    first = engine.run(options(tmp_path, apply=True), down, lambda p: None)
    assert "not delivered" in first.errors[0]
    assert (tmp_path / "state" / "pending-plays.json").exists()

    up = Copies(*songs)
    engine.run(options(tmp_path, apply=True), up, lambda p: None)
    assert up.reports[-1]["plays"] == [{"trackId": "a", "count": 4}]
    assert not (tmp_path / "state" / "pending-plays.json").exists()


def test_plays_ride_along_with_a_library_change(tmp_path: Path) -> None:
    pod = full_volume(tmp_path)
    engine.run(options(tmp_path, apply=True), Copies(item("a")), lambda p: None)
    write_counts(pod, [(1, 1)] * 5 + [(3, 0)])
    remote = Copies(item("a"), item("b"))
    outcome = engine.run(options(tmp_path, apply=True), remote, lambda p: None)
    assert outcome.added == 1
    assert remote.reports[-1]["plays"] == [{"trackId": "a", "count": 3}]


def test_a_key_file_other_users_can_read_is_warned_about(tmp_path: Path) -> None:
    pod = volume(tmp_path)
    keyfile = tmp_path / "key"
    keyfile.write_text("topsecret\n", encoding="utf-8")
    keyfile.chmod(0o644)
    env = {"XDG_DATA_HOME": str(tmp_path / "data"), "UT_SERVER_URL": "https://t.example"}
    out = Out()
    cli.main(["sync", str(pod), "--key-file", str(keyfile)], env, deps(out, FakeRemote(item("a"))))
    assert "can be read by other users" in out.text
    assert "topsecret" not in out.text
    keyfile.chmod(0o600)
    out = Out()
    cli.main(["sync", str(pod), "--key-file", str(keyfile)], env, deps(out, FakeRemote(item("a"))))
    assert "can be read" not in out.text


def test_the_state_folder_is_private(tmp_path: Path) -> None:
    from ultimatetunes_ipod.sync import engine  # noqa: PLC0415

    state = tmp_path / "a" / "state"
    engine._private(state)
    assert state.stat().st_mode & 0o777 == 0o700
    state.chmod(0o755)
    engine._private(state)  # an existing folder is tightened too
    assert state.stat().st_mode & 0o777 == 0o700


def test_a_sync_says_what_it_is_doing_and_how_far_it_is(tmp_path: Path) -> None:
    full_volume(tmp_path)
    seen: list[tuple[str, int, int]] = []
    told = replace(options(tmp_path, apply=True), progress=lambda *step: seen.append(step))
    engine.run(told, Copies(item("a"), item("b"), bad="a"), picture)
    stages = list(dict.fromkeys(stage for stage, _, _ in seen))
    assert stages == [
        "backing up the iPod library",
        "downloading",
        "preparing the new library",
        "writing to the iPod, do not unplug it",
        "checking the iPod",
    ]
    assert [s[1:] for s in seen if s[0] == "downloading"] == [(1, 2), (2, 2)]  # failed ones too
    writes = [s[1:] for s in seen if s[0].startswith("writing")]
    assert writes == [(n, len(writes)) for n in range(1, len(writes) + 1)]


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_progress_counts_in_place_on_a_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    screen = Terminal()
    monkeypatch.setattr(sys, "stderr", screen)
    cli.Deps().progress("checking", 0, 0)
    cli.Deps().progress("downloading", 1, 2)
    cli.Deps().progress("downloading", 2, 2)
    assert screen.getvalue() == ("checking...\n\r\x1b[Kdownloading 1/2\r\x1b[Kdownloading 2/2\n")


def test_progress_in_a_log_is_a_few_lines(capsys: pytest.CaptureFixture[str]) -> None:
    for done in range(1, 61):
        cli.Deps().progress("downloading", done, 60)
    assert capsys.readouterr().err.splitlines() == [
        "downloading 25/60",
        "downloading 50/60",
        "downloading 60/60",
    ]


# --- replace all -------------------------------------------------------------------------


def replacing(tmp_path: Path, *, apply: bool = True) -> engine.Options:
    return replace(options(tmp_path, apply=apply), replace_all=True)


def library(pod: Path) -> list[str]:
    from ultimatetunes_ipod.itunes import container, entries  # noqa: PLC0415

    tree = container.body((pod / "iPod_Control/iTunes/iTunesCDB").read_bytes())
    return [t.location for t in entries.read_tracks(tree)]


def foreign_files(pod: Path) -> list[Path]:
    """A music file for each track the device came with."""
    made = []
    for location in library(pod):
        path = pod / "iPod_Control/Music" / identity.music_key(location)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"not ours")
        made.append(path)
    return made


def test_replace_all_leaves_only_what_the_server_lists(tmp_path: Path) -> None:
    from ultimatetunes_ipod.safety.identify import identify  # noqa: PLC0415

    pod = full_volume(tmp_path)
    old = foreign_files(pod)
    stray = pod / "iPod_Control/Music/F00/stray.mp3"  # in no library: not this tool's business
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_bytes(b"x")

    dry = engine.run(replacing(tmp_path, apply=False), Copies(item("a"), item("b")), picture)
    assert (dry.added, dry.removed) == (2, 5)
    assert all(path.exists() for path in old)

    outcome = engine.run(replacing(tmp_path), Copies(item("a"), item("b")), picture)
    assert (outcome.status, outcome.added, outcome.removed) == ("ok", 2, 5)
    assert len(library(pod)) == 2
    assert not any(path.exists() for path in old)
    assert stray.exists()
    assert identify(pod).signature.value == "valid"

    # again, with none of those: even a library of only our tracks can be swapped whole
    swapped = engine.run(replacing(tmp_path), Copies(item("c")), picture)
    assert (swapped.status, swapped.added, swapped.removed) == ("ok", 1, 2)
    assert len(library(pod)) == 1


def test_replace_all_never_acts_on_an_empty_or_half_made_selection(tmp_path: Path) -> None:
    pod = full_volume(tmp_path)
    before = sv.snapshot(pod)
    for remote in (Copies(), Copies(item("a", None))):
        with pytest.raises(engine.SyncError, match="only empty it"):
            engine.run(replacing(tmp_path, apply=False), remote, picture)
    half = Copies(item("a"), item("b", None))
    assert engine.run(replacing(tmp_path, apply=False), half, picture).skipped == 1
    with pytest.raises(engine.SyncError, match="1 copies are still being made"):
        engine.run(replacing(tmp_path), half, picture)
    assert sv.snapshot(pod) == before


def test_a_copy_the_server_gave_up_on_does_not_block_replace_all(tmp_path: Path) -> None:
    full_volume(tmp_path)
    given_up = replace(item("b", None), copy_failed=True)
    outcome = engine.run(replacing(tmp_path), Copies(item("a"), given_up), picture)
    assert (outcome.status, outcome.added, outcome.removed) == ("ok", 1, 5)
    assert "! Artist - Song b: the server could not make its copy" in outcome.plan


def test_replace_all_removes_nothing_when_a_download_fails(tmp_path: Path) -> None:
    pod = full_volume(tmp_path)
    old = foreign_files(pod)
    before = library(pod)
    outcome = engine.run(replacing(tmp_path), Copies(item("a"), item("b"), bad="b"), picture)
    assert (outcome.status, outcome.removed) == ("failed", 0)
    assert library(pod) == before
    assert all(path.exists() for path in old)


def test_a_file_that_cannot_be_deleted_does_not_undo_the_sync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pod = full_volume(tmp_path)

    def refuse(volume: Path, gone: object) -> None:
        raise PermissionError("read only")

    monkeypatch.setattr(engine, "_delete_files", refuse)
    outcome = engine.run(replacing(tmp_path), Copies(item("a")), picture)
    assert (outcome.status, outcome.added) == ("partial", 1)
    assert "still on the iPod" in outcome.errors[0]
    assert len(library(pod)) == 1


def test_the_replace_all_dry_run_warns_that_files_are_not_backed_up(tmp_path: Path) -> None:
    pod = full_volume(tmp_path)
    out = Out()
    env = {"XDG_DATA_HOME": str(tmp_path / "data"), "UT_API_KEY": "k", "UT_SERVER_URL": "https://t"}
    code = cli.main(["sync", str(pod), "--replace-all"], env, deps(out, Copies(item("a"))))
    assert code == cli.OK
    assert "dry-run: +1 -5" in out.text
    assert "warning: --replace-all deletes music files" in out.text


def test_replace_all_keeps_what_an_earlier_sync_already_put_there(tmp_path: Path) -> None:
    full_volume(tmp_path)
    engine.run(replacing(tmp_path), Copies(item("a"), item("b")), picture)
    again = engine.run(replacing(tmp_path), Copies(item("a"), item("b"), item("c")), picture)
    assert (again.added, again.removed, again.kept) == (1, 0, 2)
