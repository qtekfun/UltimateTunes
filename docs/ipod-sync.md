<!--
SPDX-FileCopyrightText: 2026 UltimateTunes contributors
SPDX-License-Identifier: GPL-3.0-or-later
-->

# Sync to iPod nano 6 and 7 (design proposal)

Status: proposal, 2026-12-06. Evidence: [`spikes/T53.md`](spikes/T53.md). Nothing here is decided until it is recorded in SPEC §11 (task T54).

## Goal

From the web version, put chosen playlists, favourites and albums on an iPod nano 6th or 7th generation, with cover art, and bring play counts back. Linux first. Own the code: no runtime dependency on other projects.

## Principles

1. **Read before write.** The first deliverables never write to a device. Writing comes after the reader and the verifier are trusted on both models.
2. **Never lose a library.** A failed or interrupted write must be recoverable: backup first, verify after, refuse what is not understood.
3. **The library stays as it is.** Files are never transcoded in the library (SPEC §11). The iPod gets a derived AAC copy.
4. **No device identifier leaves the machine or enters the repository.** The GUID (the device's serial) is read from the mounted volume and used only to sign. The server may keep a salted hash to recognise a device, never the GUID.
5. **No new runtime dependency without approval** (SPEC §6). The signature code is vendored from `dstaley/hashab` (Unlicense) and then ported, with the notice kept.

## Architecture

```
web (/web, server)             helper on the user's machine (Linux first)        the iPod (FAT32 volume)
  iPods page: devices,   <-->   ultimatetunes-ipod: reads SysInfo, pulls the  --> iPod_Control/ (iTunesCDB,
  sync sets, last sync          manifest and the derived files from the server,     itlp, ArtworkDB, Music)
        |                       writes and signs the library
  server: sync sets, export manifest, derived AAC copies (worker, ffmpeg)
```

- **Library `ultimatetunes_ipod`** (pure Python, no network): model of the device library, reader, verifier, writer, HashAB, backup and restore. It is the one that must be correct, with the most tests.
- **Helper CLI** on top of it: `scan`, `verify`, `backup`, `sync`, `restore`. Talks to the server only through the public API with an API key.
- **Server**: sync sets per device, an export manifest (tracks, tags, cover, derived file URL), and a worker job that makes the derived copy.
- **Web**: the page that chooses what to sync and shows the last result. The browser cannot see the mounted volume, so the helper does the writing. A browser-only writer (Chromium File System Access API plus a WebAssembly signature) is a later option, not a v1 goal.

## Phases and tasks

**Phase A — own the signature and read (no device writes)**
- T54 Decisions (coordinator): record in SPEC §11 the derived AAC copy (changing §9), vendoring HashAB, the `ipod/` package and its ownership entry, the device-id rule, and what is out of scope.
- T55 HashAB in Python, from the C sources. Tests with synthetic vectors. Real-device vectors only in a local, opt-in test that is never committed.
- T56 Reader and verifier: `iTunesCDB`, the SQLite set, `ArtworkDB`, `Locations.itdb.cbk`; `verify` reproduces the signatures of both models. Fixtures are synthetic.

**Phase B — own writer**
- T57 Writer: add and remove tracks, playlists. Regenerates the SQLite set and `.cbk`, signs `iTunesCDB` with scheme 3. Works on a copy first.
- T58 Artwork per model (nano 6 and nano 7 formats), from the embedded cover.
- T59 Safety: backup and restore, dry run, lock, write order, refusal of unknown schema or firmware; a local, opt-in test on the two real devices.

**Phase C — server**
- T60 Contracts (coordinator): export manifest, sync sets, derived-copy job.
- T61 Worker: derived AAC copy (ffmpeg native encoder, about 256 kbit/s, tags and square cover embedded), cached and evicted. **100 %** on the cache rules.
- T62 Server: sync sets per device, manifest endpoint, admin settings.

**Phase D — product**
- T63 Helper CLI: detect the mounted iPod, read `SysInfo`, run a sync end to end, restore.
- T64 Web page "iPods": register a device, choose what to sync, last result, how to run the helper.
- T65 Play counts and ratings back to the server (reads `Play Counts` before the write).

**Later, not planned**: browser-only writer, other iPod models, Windows and macOS.

## Open questions for the owner

1. **Reuse of iOpenPod code.** It is GPL-3.0-or-later, the same as this project, so copying with notices is allowed. The alternative is writing only from its documentation and our own captures. Copying is faster; writing from notes keeps the project independent of its structure.
2. **Vendoring HashAB.** The code is public domain but was derived from the device firmware. Accept it, or keep the signature step behind a documented provider interface.
3. **Bitrate and codec of the derived copy.** AAC about 256 kbit/s is the proposal; ALAC is possible and much bigger.
4. **Where the helper lives.** In this repository (`ipod/`), shipped in a release as a Python wheel, or as a separate project.

## Risks

- **A wrong write can leave an empty library.** Seen once with a generic library on a nano 6. Mitigation: principles 1 and 2, and tests on copies.
- **Firmware strictness is not fully known.** Only the signature is checked by our tools, and the device accepted what iOpenPod wrote. Other firmware versions are untested.
- **Two models only.** Anything else is out of scope until a device is available.
- **Provenance of the signature code** (open question 2).

## Which tracks are ours (T63)

The helper keeps no state on the computer: it recognises its own tracks on the device. A track it
adds gets a database id whose top 16 bits are `0x5554` ("UT") and whose low 48 bits are a hash of
the server track id and the SHA-256 of the derived copy, and a file named `F<nn>/U<xyz>.m4a`. A track
is ours only when both marks hold, so the helper never touches a track iTunes or another tool put
there. A new copy of a track has another id, so a changed track is removed and added again. The
server stores only `SHA-256(serial number, fixed salt)` as the device key. Decisions taken while
building it (2026-12-07): the helper is distributed from this repository as a Python package
(`ipod/`, `pipx install` from a release); `sync` is a dry run unless `--apply` is given; covers are
decoded by ffmpeg from the embedded picture of the derived copy; playlists, play counts and ratings
come later (T64, T65).

## Derived copies in operation (T61)

- **Turn it on:** set `UT_IPOD_DERIVE_ENABLED=true` for the worker. Both services mount the
  `ipod_derived` volume at `/ipod-derived` (`UT_IPOD_DERIVED_DIR`). Without the flag the manifest
  still lists tracks as `pending`, and nothing makes them.
- **Flow:** the manifest asks for a copy of each `pending` track. When no download waits, the worker
  claims one over the internal API; the api hashes the library file, the worker makes the AAC file
  with ffmpeg (256 kbit/s, native encoder, cover from the album's cover file), keeps the lease with
  a heartbeat, and reports. A failure backs off one minute, doubling up to six hours, five
  attempts; a changed or missing source fails for good.
- **Disk:** the api deletes the copies asked for longest ago once the total passes
  `UT_IPOD_DERIVED_BUDGET_BYTES` (10 GiB), never one used in the last `UT_IPOD_DERIVED_MIN_AGE_S`
  (an hour) or pinned by a running download.
- **Limits:** a retag after the copy is made is not picked up until the copy is evicted; a track
  whose album has no cover file gets a copy without cover.

## Play counts (T65)

The device keeps what was played since the last sync in `iPod_Control/iTunes/Play Counts`, one
entry per track in the order of the library it had. The helper reads it before writing (the order
changes once tracks are added or removed), reports the plays of its own tracks in the sync report,
then renames the file to `Play Counts.bak`. Plays that could not be delivered are kept in the state
folder and sent with the next report. A file whose size does not match the library is ignored.
Ratings are not reported: the contract only has a count and a time, and the server keeps no
ratings (SPEC: none in v1).

The server merges them in `IpodService.report` like a played scrobble: one `play_history` row
(client `ipod:<device id>`) and `user_track_stats` plus the count, the latest time kept, never
later than now. A play of a track that is not in the library is skipped. The same device, track
and time is merged once, so a replayed report counts once. One entry is limited to 100 000 plays.

## The sync in the browser (T68)

The *iPods* page does what the helper does, with the same code:

- `ipod-sync.js` copies `iPod_Control/{Device,iTunes,Artwork}` (and the names of the music files)
  into a web worker, which runs `ultimatetunes_ipod.browser` with Pyodide on that copy.
- The engine runs there with placeholders for the audio and answers a list: songs to copy (with
  size and SHA-256), library files to write in order, files to delete, and the report.
- The page applies the list to the drive: songs, library (read back and compared), deletions. The
  browser scales the covers; doing it in Python took most of the time.
- The server side is `/web/ipods/sync/` (session and CSRF) and `/web/ipod-runtime/` (Pyodide and
  the package, built by `server/docker/ipod_web.py`; `UT_IPOD_WEB_DIR`).

Unlike the helper, the page has no lock on the volume (do not run both at once) and no control
over when the system flushes the drive: eject it before unplugging.

## Security review (helper and server side)

Reviewed on 2026-12-07, all fixed in the same change:

- **Redirects:** `urllib` resends custom headers to the target of a redirect, so a redirect to
  another host (or to plain http) would have carried the API key. The helper's opener now refuses
  every redirect.
- **Unbounded input:** a download stops at the size the manifest promised (it was read to the end
  before the check); a JSON answer is limited to 32 MiB; the numbers of the manifest are limited
  to what the device library stores (a huge value would have broken the build after the backup).
- **Local files:** the state folder (backups, pending plays) is created owner-only (`0700`); the
  helper warns about a key file others can read; ffmpeg is run without stdin and with only the
  `file` protocol.
- **Server:** play counts were reported but dropped (found by this review); now merged and bounded.
- Checked and fine: restore only accepts manifest paths of the managed set; removed tracks are
  deleted only through the name function and inside `iPod_Control/Music`; the device key is never
  selected by a query; reports and deletes are scoped to the caller; the derived download is
  limited to tracks of the caller's devices.
