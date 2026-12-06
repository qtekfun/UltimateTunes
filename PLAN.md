<!--
SPDX-FileCopyrightText: 2026 UltimateTunes contributors
SPDX-License-Identifier: GPL-3.0-or-later
-->

# UltimateTunes — Task plan

Rules: one task per branch `feat/tNN-<slug>`, its gates green before the PR (`make -C server check` and/or `./gradlew check`), merge only through a PR with GitHub CI green (`tools/ci-local.sh` runs the same gates locally) and the independent review without blocking findings. Tick `[x]` when done, with `*Result:*` when something differs from the plan. Every task is verifiable (a test or a described manual check). Paths each task may write: `.claude/ownership.json`.

**Waves.** Tasks of the same wave and different streams run **in parallel**, one subagent each, in their own worktree. Within a stream, tasks run in order. The coordinator stops at the **checkpoint** at the end of each wave and reports to the user (what was done, what fails, what is next) before starting the next wave.

| Stream | Area | Tasks |
| --- | --- | --- |
| A | Foundations, contracts (coordinator) | T00, T01, T02 |
| S | Risk spikes | T03a, T03b, T03c, T03d |
| B | Server core: auth, library | T04, T05 |
| C | Search and radio | T06, T07 |
| D | Download worker and tagging | T08, T09 |
| H | Lyrics and imports | T10, T11 |
| F | Android UI | T12, T13 |
| I | Release pipeline | T14 |
| L | Admin panel | T15 |
| E | Streaming while downloading | T16 |
| G | Android playback | T17, T18 |
| J | Contract tests and canary | T19 |
| — | Integration and hardening (coordinator) | T20–T24 |

## Wave 0 — Foundations (coordinator, sequential)
- [x] **T00 Monorepo skeleton**: `VERSION` read by Gradle and `pyproject.toml`; `server/` (uv project, src layout, FastAPI app factory, settings from env, `/healthz` and `/readyz`, JSON logging to stdout with secret redaction + test, graceful shutdown, `ultimatetunes migrate` command, `Makefile` with `check`), `server/Dockerfile` (non-root, read-only friendly, api/worker commands), `server/compose.yaml` (example) and `server/compose.test.yaml`; `android/` copied from UltimateCalendar's Gradle setup (version catalog, Hilt, Compose, Material 3, detekt, ktlint, Lint, Kover, verification metadata, licensee, forbidden dependencies) with modules `:app`, `:core:api`, `:core:player`, en/es strings, `HiltTestRunner`, empty screen. SPDX everywhere.
  - *Verification:* `make -C server check` and `./gradlew check assembleDebug` green; `docker compose -f server/compose.test.yaml up` answers `/healthz`.
- [x] **T01 Quality and CI**: all gates wired (coverage thresholds incl. the 100 % packages as empty-but-enforced lists), workflows of `.github/` green on a test PR, Dependabot (gradle, uv, docker, actions), gitleaks, Trivy. The author creates the `UT_*` signing secrets (RELEASING.md).
  - *Result:* forbidden-dependency failures proven by banning already-present deps (`fastapi`, `androidx.core`) on throwaway PRs #8/#9, since adding Sentry or Play Services needs the author's approval; the banned names themselves are unit-tested. Secrets `UT_*` created by the author.
  - *Verification:* test PR green; a forbidden dependency (Play Services in Android, `sentry-sdk` in the server) makes CI fail; a non-conventional PR title fails; a planted fake secret is caught by gitleaks.
- [x] **T02 Contracts and stubs**: `contracts/openapi/ut-v1.yaml`, `contracts/openapi/opensubsonic-subset.yaml` (JSON + XML shapes, error codes), `contracts/openapi/internal-worker.yaml`, `contracts/db/migrations/0001_init.sql` (all v1 tables of the spec), `contracts/errors.md`, `contracts/ids.md` (`yt:`, `ytalbum:`, `ytartist:`, library UUIDs, aliasing). Migrator (portable SQL; CI applies all migrations on SQLite **and** PostgreSQL), repository layer, `LibraryStore`/`StagingStore` interfaces with filesystem implementations. **Router stubs** for every area returning "not implemented" (error 0 / 501) so streams only fill their own modules; core interfaces (`TtlCache`, `JobQueue`, `RateLimiter`, `InFlight`, `MusicCatalog`, `Downloader`, `Clock`) with in-memory implementations and fakes. `:core:api`: `TunesApi` client, models, and a **fake server** (MockWebServer dispatcher) built from the contract examples. Migration number ranges per stream in `contracts/db/README.md`.
  - *Verification:* OpenAPI files validate; migrations apply on an empty SQLite; schemathesis runs against the stubs (expected "not implemented"); the Android fake server answers every endpoint used by the UI.
- [ ] **Checkpoint 0** — report to the user and wait for approval.

## Wave 0b — Risk spikes (parallel, 4 subagents; reports only, spike code is not merged)
- [x] **T03a Streaming a growing file**: serve a file being written (chunked, no Content-Length, no Range) to ExoPlayer and to one third-party client (Tempo or Substreamer); measure time to first sound; behaviour on seek and on failure. *Verification:* report in `docs/spikes/T03a.md` + decision in SPEC §11.
  - *Result:* Media3 tested in a JVM harness, not on a device; third-party clients untested (manual protocol in the report).
- [x] **T03b YouTube Music from the server**: ytmusicapi search, watch playlist (radio), playlist read, without account, from the home IP; rate behaviour. *Verification:* report `docs/spikes/T03b.md`.
- [x] **T03c yt-dlp today**: required JS runtime, PO-token situation, best Opus/M4A format selection, time to first byte, download time per track, auto-update method inside a read-only container. *Verification:* report `docs/spikes/T03c.md` + Dockerfile changes proposed.
  - *Result:* no real download (repo hook); time to first byte and download time are estimates, pending the author's exception.
- [x] **T03d Spotify playlists**: options to read a public playlist (Web API with client credentials vs alternatives), their terms and limits. *Verification:* report `docs/spikes/T03d.md` + decision (or RF-08 Spotify stays disabled).
- [ ] **Checkpoint 0b** — report, decisions recorded in SPEC §11.

## Wave 1 — Parallel build (6 subagents, then L)
- [x] **T04 [B] Users, keys and auth**: users, roles, Argon2id; API keys (create/list/revoke, hashed, last use); OpenSubsonic auth rules (apiKey alone, key as password, `t`/`s` → 42, `apiKey`+`u` → 43); `/ut/v1/keys`; rate limiter with lockout; audit log; bootstrap admin CLI. **100 %** in `auth/`.
  - *Verification:* tests for every auth rule and lockout; no secret in logs (test).
- [x] **T05 [B] Library and browsing**: register files (scan of `/music`), artists/albums/songs, `ping`, `getLicense`, `getOpenSubsonicExtensions`, `tokenInfo`, `getMusicFolders`, `getArtists`, `getArtist`, `getAlbum`, `getSong`, `getAlbumList2`, `getRandomSongs`, `getCoverArt` (with sizes), `stream`/`download` of library files with Range, `replayGain` fields; JSON and XML.
  - *Verification:* tests per endpoint and format; Tempo plays a local track against the test stack (manual, noted in the PR).
  - *Result:* `registerTrack` (`/internal/v1/library/tracks`) was left to integration PR #42, which also landed the T09 adoption rule; Tempo playback against the test stack not done yet.
- [x] **T06 [C] Search**: `MusicCatalog` on ytmusicapi (+ fake), `search3` merging library and external results with virtual ids, `TtlCache` for queries, id resolution `yt:` ↔ library (**100 %**).
  - *Verification:* tests with the fake catalog; recorded ytmusicapi responses as fixtures.
- [x] **T07 [C] Radio**: `/ut/v1/radio`, `getSimilarSongs2`, local-first mapping. *Verification:* tests with fixtures.
  - *Result:* also delivered Listen Now (#39), library-only; `favouriteRadios` holds starred songs.
- [x] **T08 [D] Download worker**: worker loop on the internal worker API (claim with **lease** + heartbeat, progress, complete, fail; expired leases go back to the queue), `Downloader` on yt-dlp writing to `/staging` with progress, format policy (from T03c), retries with backoff, yt-dlp self-update into `/opt/ytdlp`, `canary` command; api side: job endpoints, deduplication per video id, job state machine (**100 %**).
  - *Verification:* tests with the fake downloader; a killed worker leaves a job that is retried.
  - *Result:* `/ut/v1/tracks/{id}/request|status` are still stubs (they need T06's materialization; open for integration); `canary` moves to T19.
- [x] **T09 [D] Tagging and archive**: MusicBrainz lookup (1 req/s queue) + Cover Art Archive, `needs_review`, mutagen tags for Opus and M4A, ReplayGain via ffmpeg, path sanitizer (**100 %**), atomic move to `/music`, library registration through the internal API.
  - *Verification:* golden-file tests on generated audio; malicious titles (`../`, NUL, reserved names, 300-char names) end inside `/music`.
  - *Result:* registration through the internal API landed in #42 with the adoption rule (a retry after a crash adopts its own file by SHA-256; contracts updated).
- [x] **T10 [H] Lyrics**: LRCLIB client, storage, `getLyricsBySongId` (synced + plain). *Verification:* respx fixtures.
- [x] **T11 [H] Playlist import**: YouTube Music playlists; Spotify from an uploaded file (generic CSV, Exportify CSV, data-export JSON; T03d); matching to YT Music; import jobs and progress; result as a user playlist. *Verification:* fixtures; a 50-track fixture playlist imports with a match report.
- [x] **T12 [F] Android shell (Apple Music style)**: theme and design system (§5), tabs, mini player and full player UI (no real playback), large-title headers, artwork grids, colours from artwork, Connect screen (URL + key, QR), Listen Now and Radio screens, against the fake server. *Verification:* Compose UI tests of navigation; previews; screenshots from the fake data reviewed in the PR.
  - *Result:* the QR button is a placeholder; the UI tests first ran on the author's Pixel with T13 (the phone was in fastboot during T12).
- [x] **T13 [F] Android Library, Search, Playlists, Lyrics view, Import and Settings screens** (UI + view models, fake server). *Verification:* view-model tests with Turbine; UI tests of search → result → album.
  - *Result:* add-to-playlist, context menus and starring from rows moved to T18.
- [x] **T14 [I] Release pipeline**: validate `release.yml` with a `v0.0.1-rc.1` dry run on a fork branch or with the author: signed APK, SHA-256, GHCR multi-arch image with `X.Y.Z` and `latest` tags (rc → no `latest`), `nightly.yml` skeleton, `tools/check-store-texts.sh`. *Verification:* a pre-release exists with APK and image (deleted afterwards if the author wants).
  - *Result:* pipeline verified with dry runs; publishing paused — no spending, homelab only (no `v0.0.1-rc.1` pre-release; release PR #32 was merged, so `VERSION` on master is already `0.0.1-rc.1`).
- [x] **T15 [L] Admin panel** (starts when T04 is merged): sessions, CSRF, network allowlist, users, keys (with QR for the app), downloads queue, library (space, `needs_review`, delete), yt-dlp status/update, audit log, notifications (ntfy/webhook), en/es. *Verification:* every admin route has a 403 test for non-admins and a CSRF test; HTMX vendored (no external request from the panel).
- [x] **Checkpoint 1** — report.
  - *Result:* reached 2026-10-12: T04–T15 merged; GitHub Actions disabled, merges gated by `tools/ci-local.sh` + independent review (SPEC §11).

## Wave 2 — Parallel build (3 subagents)
- [x] **T16 [E] Streaming while downloading**: `stream` of `yt:` ids tees `/staging` while the job runs (per T03a), `InFlight` registry, several listeners on one download, no seek on partial, clean error on failure, alias `yt:` → library id once archived; streaming state machine **100 %**. Depends T05, T08.
  - *Verification:* integration test with the fake downloader writing slowly; two clients on the same track; failure mid-stream.
  - *Result:* merged #44 (with #49: `/ut/v1/tracks/{id}/request|status`); streaming state machine 100 %.
- [x] **T17 [G] Android playback**: Media3 `MediaSessionService`, `SimpleCache` LRU 2 GB configurable, cache policy (**100 %**), queue **prefetch** planner (**100 %**: request next track on the server + preload), offline downloads (Media3 downloads, separate from cache; playlists/albums marked offline stay in sync via WorkManager, RF-12), first-play status polling, ReplayGain applied, real server connection with encrypted API key. Depends T12, T05.
  - *Verification:* unit tests of cache/prefetch; instrumented test against the test stack: play, cache hit on replay with network off.
  - *Result:* merged #47; instrumented playback tests green on the author's Pixel 8 (in-process server).
- [x] **T18 [G] Android features wired**: radio queue, synced lyrics with seek, favourites, playlists, play queue sync, import screen, settings, **export to the phone** (RF-14: SAF folder picker, original files with tags, progress notification, skips tracks not fully available). Depends T17. *Verification:* UI tests on the fake server; manual run on the author's phone noted in the PR.
  - *Result:* merged #50; 32 instrumented tests green on the Pixel 8; manual run against a real server moved to T20/T23.
- [x] **T19 [J] Contract tests and canary**: schemathesis against the real app for every contract, XML and JSON; OpenSubsonic compatibility checks with one third-party client (manual matrix in `docs/compat.md`); canary (one fixed Creative Commons track) scheduled on the server with alert, GitHub job manual only (T03c). Depends T05, T06.
  - *Verification:* CI job green; the server canary runs green against the test stack config (a run on GitHub is best effort: runner IPs get the bot wall).
  - *Result:* merged #45; canary wired into the api and the worker by #49; canary track license confirmation pending from the author.
- [x] **Checkpoint 2** — report.
  - *Result:* reached 2026-10-12: T16–T19 merged; the repo is public and GitHub Actions CI is back on (free minutes); Release and Nightly stay disabled.

## Wave 3 — Integration and hardening (coordinator, sequential)
- [x] **T20 End-to-end**: compose test stack + emulator: search → play external → archived → replay from disk → offline from cache; two users; worker killed mid-download. *Verification:* `e2e` workflow green.
  - *Result:* merged #52; `tools/e2e/run.sh` on a fresh stack (server e2e 3 passed, `e2e` workflow green on a labelled PR). The device half runs on the author's Pixel 8 instead of an emulator (local only, through `adb reverse`).
- [x] **T21 Measurements**: first-sound times (external and library), search p95, RAM idle, 50,000-track library browse. Results in SPEC §6. *Verification:* numbers recorded; regressions become issues.
  - *Result:* merged #57 (`docs/measurements.md`, `tools/bench/`); every target met on the server side once #54 (`getArtists` without planner statistics, fixed by #58) and #55 (worker claim poll, fixed by #59) were closed. External first sound measured with a modelled download; a timed phone measurement is pending (the Pixel 8's MediaCodec was crashing then).
- [x] **T22 Hardening and public access**: `SECURITY.md` threat model and checklist completed and reviewed by the `independent-reviewer` agent in security mode; Caddy example (TLS, HSTS, limits), admin kept LAN/Tailscale-only by default, ZAP baseline scan in CI against the test stack, dependency and image scan clean. *Verification:* checklist all ticked; scan report attached.
  - *Result:* merged #56 (separate internal listener, trusted proxies, admin logout revocation, search/cache/body limits, `deploy/`); ZAP baseline 0 FAIL / 0 WARN, as a manual workflow. A later exposure audit added #61 and #63/#65. Left to the author on the homelab: TLS certificate, rate limits through the real proxy, backup restore test; release signing waits for publishing.
- [x] **T23 Identity and store assets**: icon, screenshots from a test with invented artists and covers, store texts en/es, README images. *Verification:* `tools/check-store-texts.sh` green; images in `fastlane/`.
  - *Result:* merged #53, with the T18 export follow-ups. The manual SAF export on the phone was blocked by a system MediaProvider crash loop at the time.
- [ ] **T24 Release 1.0.0** following RELEASING.md. *Verification:* GitHub Release with APK and image; Obtainium update tested on the author's phone.
  - *Status:* release candidate 1.0.0-rc.1 prepared by the coordinator (release PR); publishing needs the author (enable the `Release` workflow and push the tag; RELEASING.md). See `docs/decisions.md` D1 and D12.
- *Wave 3 result (2026-10-12):* besides T20–T23, Wave 3 delivered: security audit fixes before exposure (#61 exposure hardening, #63 download limits, catalog budget and auth brakes, #65), performance fixes found by T21 (#58, #59), the web player at `/` (#66, RF-15), container architecture docs (#67), deployment examples (Caddy and Tailscale in #56, Traefik with Authelia in #61, Traefik behind Cloudflare Tunnel in #68), authenticated ntfy notifications (#69), and Android polish (#64 full player sheet, #70). Decisions in SPEC §11.

## Wave 4 — Android: offline, playlists and interface (before 1.0.0)
Asked by the owner (SPEC §11, T28). Order: T28; then T29, T30 and T31 in parallel (**rc after them**); T32; T33 (**rc**); T34; T35 (**rc**); T36; T37 and T38 in parallel; T39 (**rc**); then T24.

- [x] **T28 Preparation** (coordinator): spec and plan, `:core:library` skeleton. *Verification:* `./gradlew check` green.
  - *Result:* no path-ownership entries for T28 to T39: the wave is guarded by running its tasks one at a time, or in parallel only on separate paths, and by review.
- [x] **T29 Visual fixes**: artwork accent reaches the player; theme container colours; artwork size caps; large cover in the full player; status bar icons over the player; buffering indicator; feedback for Play Next/Last; long titles; navigation transitions. *Verification:* tests for the accent and the new states; checked on the phone in light and dark.
  - *Result:* the larger cover was dropped (the server ignores the requested size); no automated test for the accent or the buffering indicator; the check on the phone is pending.
- [x] **T30 Data and playlist fixes**: deleting a playlist kept offline frees its downloads; edits sync at once; the open playlist refreshes and failed changes roll back; form POST and chunking; clear error messages; "Remove download" for songs kept through a collection; another server's downloads are freed (not on disconnect, SPEC §11); no sync before the server config is restored. *Verification:* a failing test for each before its fix, including the request-size limit.
  - *Result:* the request-size limit was not reproduced against a server (the test checks form POSTs in parts); too many new songs is the only new error message.
- [x] **T31 Server: reordering large playlists**: songs already in the playlist do not count against the cap of new downloads per request. *Verification:* `make -C server check`; test with more than 50 pending songs.
  - *Result:* merged #164 (with #163, a lint fix); tested with the cap lowered to 1 rather than with 50 pending songs.
- [x] **T32 Local catalog** (`:core:library`): Room database, full sync (a failed page changes nothing), repository, pending-change storage. Depends T28, T30. *Verification:* unit tests on the fake server and an in-memory database.
  - *Result:* no screen uses it yet; not run on a device.
- [x] **T33 New main screens, offline**: three tabs (Home with radio, Library, Search) and one layout (SPEC §5); Library with filters and "On this phone"; Settings from every tab, reorganised; all library data from the catalog; unavailable songs dimmed; Offline mode filters; connectivity state; a failed refresh keeps what is shown; covers of downloaded songs; skip to the next available song; `yt:` aliases applied offline. Depends T32. *Verification:* view model and UI tests; airplane-mode run on the phone. *Result:* no storage bar, Settings groups are in the page (not subpages), search and album artist rows have no overflow, no catalog sync on app resume, offline notification artwork missing; airplane-mode run on a phone pending. From its review, to fix with T34: the automatic skip can override a song picked while it is looking; a song that failed stays skipped in a new queue until something plays; a damaged local database can crash the app. `ConnectViewModelTest` "connecting clears what was typed" is flaky.
- [x] **T34 Local search**: search the catalog (case and accent insensitive), merged with the server's results when connected; recent searches. Depends T32. *Verification:* tests; airplane-mode run on the phone.
  - *Result:* merged #178 and #182 (recent searches, per phone, and the three points left from the T33 review); airplane-mode run on a phone pending.
- [x] **T35 Offline changes**: queue for playlists, favourites and scrobbles, replayed on reconnect (**100 %** on its state machine). Depends T33. Rewriting playlists of more than 1,000 songs without losing any. *Verification:* tests for every operation and conflict; edits made in airplane mode appear in the web player.
  - *Result:* merged #184; the 100 % rule covers the queue rules (`core.library.pending`), not the stateful replay; no airplane-mode run or web player check yet. Left from its review: two local playlists of the same name could merge after a lost create; a refusal of every song bisects one request at a time; a kept playlist whose create is refused stays in the offline selection.
- [ ] **T36 Playlist editor**: add songs from the playlist with search and multi-selection; drag to reorder; swipe to remove with undo; duplicate warning; overflow button on song rows. Depends T34, T35. *Verification:* UI tests on the fake server.
- [ ] **T37 Player**: shuffle, repeat, favourite, editable queue. Depends T36 (reuses drag to reorder). *Verification:* unit tests in `:core:player`; run on the phone.
- [ ] **T38 Lists and downloads**: now-playing and downloaded marks; Downloads with progress, failures, size and bulk removal; menus for albums, artists and playlists; pull to refresh; lyrics auto-scroll yields to the user. Depends T36. *Verification:* view model and UI tests.
- [ ] **T39 Adaptive layout and store assets**: landscape, large fonts, tablets, accessibility pass; new screenshots and store texts. Depends T37, T38. *Verification:* screenshot test; `tools/check-store-texts.sh` green.

## Wave 5 — Podcasts (design: `docs/podcasts.md`)
Order: T40 and T41 can start while T33 to T35 run; T42 to T48 after T35 (**rc**); then T36 to T39. Phase 2 (T49 to T52) after 1.0 unless the owner says otherwise.

- [x] **T40 Spike**: YouTube Music podcasts from the server: `ytmusicapi` calls without an account; `yt-dlp` on episodes (formats, size, time); streaming and seeking on a long episode not yet downloaded. *Verification:* report `docs/spikes/T40.md` and a decision in SPEC §11. *Result:* `docs/spikes/T40.md`; decision in SPEC §11 (2026-11-28). Not verified: the production server's address, the image's yt-dlp, Media3 on a real episode.
- [x] **T41 Contracts** (coordinator): OpenSubsonic podcast endpoints, `/ut/v1/podcasts`, ids, migrations, error codes, fake catalog and fake server examples. Depends T40. *Verification:* contracts validate; migrations apply on SQLite and PostgreSQL. *Result:* also the internal worker API (`EpisodeJob`, `registerEpisode`), a rebuilt `jobs` table, and server stubs (501) for every new path until T42 to T44. No new `TunesError`. The fake catalog is its own `FakePodcastCatalog`; the stored format list with several audio languages is left to T43.
- [x] **T42 Server: shows**: search, follow, show and episode pages, scheduled refresh. Depends T41. *Verification:* tests with the fake catalog. *Result:* self-reviewed (no subagents, by the owner's order). Not run against the real YouTube Music. An unexpected error refreshing one show stops that tick; the claimed shows are retried ten minutes later.
- [x] **T43 Server: episodes**: download, stream, expiry, size limit, admin panel. Depends T42. *Verification:* tests with the fake downloader; expiry with an injected clock (**100 %** on its rules). *Result:* also automatic download of new episodes (migration 0704). Self-reviewed (no subagents, by the owner's order). Not run against the real YouTube Music.
- [x] **T44 Server: progress**: position, played, keep, speed and settings per user; newest wins. Depends T41. *Verification:* tests including out-of-order updates. *Result:* self-reviewed (no subagents, by the owner's order).
- [x] **T45 Android data**: shows, episodes and progress in the catalog (database migration); progress offline through the pending changes. Depends T35, T42, T44. *Verification:* unit tests. *Result:* progress keeps only the last state per episode instead of joining the playlist queue (SPEC §11). The app does not sync podcasts yet: T46 calls it. Self-reviewed (no subagents, by the owner's order).
- [x] **T46 Android screens**: Home shelves, Library and Search filters, show and episode pages, chapters. Depends T45. *Verification:* view model and UI tests. *Result:* view model tests only, no new instrumented UI tests; not tried on a device. Playing episodes is T47. Self-reviewed (no subagents, by the owner's order).
- [ ] **T47 Android player**: episode mode with resume, speed, skips, chapters; sleep timer (also for music). Depends T45. *Verification:* unit tests in `:core:player`; run on the phone.
- [ ] **T48 Android automatic**: download of new episodes, removal of played ones, periodic check and notification. Depends T45. *Verification:* worker tests; run on the phone.
- [ ] **T49 RSS rules** (coordinator): threat model, the new outbound rule and any dependency **approved by the owner**; contracts. *Verification:* decision in SPEC §11.
- [ ] **T50 Server: feeds**: safe fetcher and parser (**100 %** on address and size rules), add by address, OPML import and export. Depends T49. *Verification:* tests for private addresses, redirects, oversized and hostile XML.
- [ ] **T51 Worker: feed episodes**. Depends T50. *Verification:* tests with a local fake feed.
- [ ] **T52 App and security review**: add by address and OPML in the app and the panel; independent review in security mode. Depends T51. *Verification:* review without blocking findings.

## Wave 6 — iPod nano 6 and 7 sync (proposal: `docs/ipod-sync.md`; evidence: `docs/spikes/T53.md`)
- [x] **T53 Spike**: sync to iPod nano 6 and 7 from Linux: layout, signatures, free HashAB, artwork, what to own. *Verification:* report `docs/spikes/T53.md`. *Result:* works on both models with an external tool; the free signature code reproduces every valid signature found. Our own writer is not verified.
- [x] **T54 Decisions** (coordinator): derived AAC copy and the §9 change, vendoring HashAB, the `ipod/` package and its ownership entry, the device-id rule. *Verification:* decision in SPEC §11, approved by the owner. *Result:* decided on 2026-12-06 (SPEC §11): own code written from documentation, not copied; HashAB vendored and ported; derived AAC copy at about 256 kbit/s; helper in `ipod/`. No ownership entry is needed for `ipod/`: the file guard only restricts tasks that have one.
- [x] **T55 HashAB in Python**. Depends T54. *Verification:* synthetic vectors; a local opt-in test with real signatures that is never committed. *Result:* package `ipod/` (`ultimatetunes_ipod.hashab`, no runtime dependency). The port equals the upstream C code on 60 synthetic vectors made by that code (`tools/gen_hashab_vectors.py`); the opt-in test verified every signature found on a nano 6 and a nano 7. 100 % lines and branches on `hashab`, 96 tests. Self-reviewed (no independent reviewer, by the owner's order). Not wired into CI: that needs a workflow change, which waits for the owner's order; until then `make -C ipod check` is the gate and runs locally.
- [x] **T56 iPod reader and verifier**. Depends T55. *Verification:* synthetic fixtures; `verify` reproduces the signatures of a nano 6 and a nano 7 in a local test. *Result:* in `ipod/`: `iTunesCDB` container (read, check, seal), `Locations.itdb.cbk`, `SysInfo`, dataset walker, tracks and playlists (`entries`), SQLite set inspector and `ArtworkDB` reader. Validated on a nano 6 and a nano 7 locally (counts, signatures, `quick_check`, artwork file sizes); synthetic tests only in the repository, 100 % lines and branches on the package. Notes for the writer: the nano 7 stores its master playlist in two datasets (2 and 3); UTF-8 strings in MHODs have not been seen on a device; phase A was self-reviewed only.
- [ ] **T57 iPod writer**: add and remove tracks, playlists, regenerate the SQLite set and `.cbk`, sign. Depends T56. *Verification:* output re-read by the verifier; works on a copy before a device.
- [ ] **T58 iPod artwork** for both models. Depends T57. *Verification:* fixtures per model; cover seen on a nano 6 and a nano 7.
- [ ] **T59 iPod safety**: backup and restore, dry run, lock, refusal of unknown schema or firmware. Depends T57. *Verification:* interrupted-write tests on copies; restore tried on both devices.
- [x] **T60 Contracts** (coordinator): export manifest, sync sets, derived-copy job. Depends T54. *Verification:* contracts validate. *Result:* `ut-v1.yaml` gains tag `ipod` and five paths (devices, one device, its manifest, its reports, the derived file download) plus schemas; migration `0705_ipod_sync` adds `ipod_devices`, `ipod_device_sources`, `ipod_sync_reports` and `ipod_derived`; the routes are `not_implemented` stubs in `server/src/ultimatetunes/ipod/routes.py` until T61 and T62. The device is identified by a hash the helper makes, never by its serial number. The worker job for the derived copy (`internal-worker.yaml`) is left to T61, which writes it with the cache rules.
- [ ] **T61 Worker: derived AAC copy**, cached and evicted. Depends T60. *Verification:* tests with the fake downloader; **100 %** on the cache rules.
- [ ] **T62 Server: sync sets and manifest**. Depends T60. *Verification:* tests with the fake catalog.
- [ ] **T63 Helper CLI**: scan, verify, backup, sync, restore. Depends T59, T62. *Verification:* end to end on a copy, then on a nano 6 and a nano 7.
- [ ] **T64 Web page "iPods"**. Depends T62. *Verification:* web tests; run in the browser.
- [ ] **T65 Play counts and ratings back**. Depends T63. *Verification:* tests with a fixture; run on a device.

## Phase 5 — Kubernetes (after 1.0, when the author decides)
- [ ] **T25 PostgreSQL driver**: repository layer on psycopg; full test suite on both databases in CI; SQLite → PostgreSQL data migration command. *Verification:* CI matrix green; a copy of the real library migrated and checked.
- [ ] **T26 Shared state on Redis**: `TtlCache`, `RateLimiter`, `InFlight`, `JobQueue` implementations with the same contract tests as the in-process ones. *Verification:* two api replicas share rate limits and deduplicate downloads (integration test).
- [ ] **T27 Kubernetes packaging**: Kustomize base + overlays (or Helm, decided then): api Deployment + HPA, worker Deployment, migrate Job, Ingress with TLS, PVCs (RWX) or S3-compatible `LibraryStore`, NetworkPolicies (worker without ingress, admin internal), PodSecurity restricted. *Verification:* deployed on a kind/k3s cluster in CI and on the author's homelab; e2e suite green against it.
