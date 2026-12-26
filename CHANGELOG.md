<!--
SPDX-FileCopyrightText: 2026 UltimateTunes contributors
SPDX-License-Identifier: GPL-3.0-or-later
-->

# Changelog

All notable changes to UltimateTunes (server and app share one version). Written by hand in the release PR: move the notes of `[Unreleased]` under `## [X.Y.Z] - YYYY-MM-DD` (see RELEASING.md). The Release workflow publishes the notes of the tagged version.

## [Unreleased]

## [1.0.0-rc.36] - 2026-12-26

### Added
- Android Auto: browse Home, Playlists, Library and Downloads on the car screen, with covers, search and voice. With no connection it lists what is on the phone. Android Auto shows apps from outside Google Play only after turning on *Unknown sources* in its developer settings. Not tried in a car yet.

### Changed
- The name under the icon follows the language of the phone: Music in English, Música in Spanish.

## [1.0.0-rc.35] - 2026-12-26

### Changed
- New app icon, in the style of the other apps of the suite.

## [1.0.0-rc.34] - 2026-12-26

### Changed
- The icon on the home screen now says Music. The app keeps its full name, UltimateTunes, in the system settings and inside the app.

## [1.0.0-rc.33] - 2026-12-08

Release candidate of 1.0: choose single songs for the iPod. The app itself is unchanged.

### Added
- Web: single songs can be put on an iPod, with a search by title, artist or album, next to the whole library, favourites, playlists and albums. The page says how many songs are chosen and about how big they are.
- Web: "iPods" is in the side menu, and what goes on the iPod is chosen above the sync.

### Fixed
- Web: after a sync, "Sync now" stays in sight while there is something else to copy, without choosing the iPod again.

## [1.0.0-rc.32] - 2026-12-08

Release candidate of 1.0: the web asks for the next songs ahead, and the iPod copies can have a worker of their own. The app itself is unchanged.

### Added
- Web: the next three songs of the queue are downloaded ahead of time, as the app does.
- Server: an optional second worker that only makes the iPod copies, so they do not wait for the downloads (Compose profile `ipod`).

## [1.0.0-rc.31] - 2026-12-08

Release candidate of 1.0: iPod copies no longer stall, and an empty iPod can be synced.

### Fixed
- iPod sync: the copies were not made while YouTube was blocking the downloads, although they do not use YouTube.
- Web and helper: an iPod with no songs on it can be synced.
- Web: the iPod page no longer shows "Sync now" when there is nothing to apply, which ended in a script error.

## [1.0.0-rc.30] - 2026-12-08

Release candidate of 1.0: no more audio glitches on the iPod.

### Fixed
- iPod sync: some songs played with glitches on the device. The copies are now encoded without perceptual noise substitution. After updating, the server makes every copy again as the iPod page asks for them, which takes a while on a large library, and the next sync replaces the songs on the iPod.
- Web: starting a radio from the song that is playing no longer starts it over.

## [1.0.0-rc.29] - 2026-12-08

Release candidate of 1.0: the iPod sync survives network cuts.

### Fixed
- Web: the iPod sync tries a download again after a network failure or a "too many requests" answer, and a sync that stops while copying carries on without copying the same songs again.
- Web: "Sync now" after a failed sync reads the iPod again first.
- Web and helper: a song already on the iPod is no longer removed while the server is making its copy again.
- Web: the iPod page waits only for copies still being made, not for the ones that failed, so a failed copy no longer holds back the sync.
- Web: the iPod page explains that on Linux the browser cannot open a drive mounted under `/run`, and what to do.

## [1.0.0-rc.28] - 2026-12-07

Release candidate of 1.0: sync an iPod nano from the browser, with nothing to install.

### Added
- Web: the "iPods" page syncs the device itself (Chrome, Chromium or Edge on a computer): choose its drive, check the changes and sync. It can leave on the iPod only what is chosen, and puts the previous library back if a sync is cut short.
- Web and server: "The whole library" as something an iPod carries.
- Helper: progress while it works, a summary of the dry run and `--replace-all`.

### Fixed
- Server: the iPod copies are also made from your own MP3 and FLAC files.
- Helper: a delivered sync report is no longer shown as an error.

## [1.0.0-rc.27] - 2026-12-07

Release candidate of 1.0: the server now makes the iPod copies.

### Fixed
- Server: with iPod sync turned on, the worker never made any copy, so every sync stayed "waiting for a copy" with nothing in the logs.
- Server: copies that cannot be made no longer hold back the ones that can.

## [1.0.0-rc.26] - 2026-12-07

Release candidate of 1.0: fixes to the iPods page and updated dependencies.

### Fixed
- Web: the "iPods" page can add albums (it could only remove them), lays out its checkboxes and fields properly, and saves more than a handful of playlists and albums.

### Changed
- Updated dependencies (server Python packages and build tools, Android build tool).

## [1.0.0-rc.25] - 2026-12-07

Release candidate of 1.0: the iPod sync gets its installer, a nano 7 test and a fix for play counts. The app is unchanged.

### Added
- `ultimatetunes-ipod`: a one-line install script (`tools/install-ipod.sh`, no root, checks the SHA-256) and the helper as a wheel with its SHA-256 on every release. User guide in docs/ipod-guide.md.
- CI checks the helper (`ipod/`) on every change.

### Changed
- `ultimatetunes-ipod` works with Python 3.13 and newer (it was limited to 3.13).
- Tested on a real nano 7 as well as a nano 6.

### Fixed
- Server: play counts reported by the helper are now added to the user's plays (they were accepted and dropped).
- `ultimatetunes-ipod`: it no longer follows redirects (the API key could have gone to another host), caps downloads and answers, keeps its state folder private, and `scan` skips volumes it cannot read.

## [1.0.0-rc.24] - 2026-12-07

Release candidate of 1.0: first support for syncing an iPod nano 6 or 7 with the server. The server makes iPod copies only when the admin turns that on; the app is unchanged.

### Added
- Server: iPod sync API (`/ut/v1/ipod`): devices, a manifest of what each carries, derived AAC copies, and sync reports. The worker makes the copies only with `UT_IPOD_DERIVE_ENABLED=true` (new `ipod_derived` volume in the Compose file, see docs/configuration.md).
- Web: an "iPods" page, linked from Settings, to choose what each iPod carries.
- `ipod/`: the `ultimatetunes-ipod` helper (scan, verify, backup, restore, sync with `--apply`), which writes the device library itself, with a verified backup first and play counts reported back. Tested on a real nano 6; the nano 7 is not tested yet.

## [1.0.0-rc.23] - 2026-12-06

Release candidate of 1.0: a fix for songs that played as their music video, and favourites in the now playing view.

### Added
- Web: favourite a song and add it to a playlist from the now playing view.

### Fixed
- Server: a music video found in a search, album, artist or radio list is no longer remembered as a track, so the studio version is played and downloaded instead of the live or clip video. Servers that already cached such videos need the cached track entries of video-only items cleared once.

### Changed
- Server: filelock updated to 4.3.3 (security advisories).

## [1.0.0-rc.22] - 2026-11-28

Release candidate of 1.0: the app shows podcasts. Episodes cannot be played from the app yet.

### Added
- Android: search podcasts on YouTube Music and follow shows.
- Android: "Podcasts" in the Library, show and episode pages with chapters, mark as played, keep, ask the server to download, automatic download per show.
- Android: "Continue listening" and "New episodes" on Home; the followed shows and the progress also read with no connection.

## [1.0.0-rc.21] - 2026-11-28

Release candidate of 1.0: podcast episodes on the server. The app does not show podcasts yet. The server needs `ultimatetunes migrate` (migration 0704).

### Added
- Server: podcast episodes can be downloaded, played while they download, and deleted (`/ut/v1/podcasts` and the OpenSubsonic podcast endpoints).
- Server: new episodes of a show followed with automatic download are downloaded on their own.
- Server: downloaded episodes expire; the admin panel sets the days and a size limit separate from the music one.

### Fixed
- Server: episode downloads show up in the admin download queue and in failure notices.

## [1.0.0-rc.20] - 2026-11-28

Release candidate of 1.0: the server side of podcasts, first part. The app does not show them yet.

### Added
- Server: search YouTube Music podcasts, follow shows, episode pages with chapters, scheduled checks for new episodes (`/ut/v1/podcasts` and the OpenSubsonic channel endpoints).
- Server: listening position, played marks and "continue listening" per user.
- Server: groundwork for episode downloads (queue, worker, limits and expiry). Episodes cannot be downloaded or played yet.

### Fixed
- Android: a server answer no longer undoes an album star tapped while it was on its way.

## [1.0.0-rc.19] - 2026-11-28

Release candidate of 1.0: playlists and favourites work without a connection on Android.

### Added
- Android: create, rename, add to, remove from and delete playlists, and mark favourites, with no connection. The changes show at once and are sent when the server is reachable again; plays are counted too.
- Android: recent searches on the Search screen.

### Fixed
- Android: playlists with more than a thousand songs and additions of many new songs are sent in parts.
- Android: a new queue gives songs that failed before another chance.

## [1.0.0-rc.18] - 2026-11-27

Release candidate of 1.0: searching works without a connection on Android.

### Added
- Android: search shows what is in your library on the phone at once, ignoring case and accents. With no connection, in offline mode or when the server does not answer, it says so and shows the phone's results instead of an error.

### Fixed
- Android: a damaged local catalog no longer crashes the app, and choosing a song while unavailable ones are being skipped is respected.

## [1.0.0-rc.17] - 2026-11-27

Release candidate of 1.0: new animations in the Android app.

### Changed
- Android: a new screen slides in over the previous one, and switching tabs is almost instant.
- Android: the full player opens and closes with a spring, and its artwork grows out of the mini player's.

## [1.0.0-rc.16] - 2026-11-27

Release candidate of 1.0: new design of the Android app, and the library can be browsed without a connection. Searching without a connection is not in this one yet.

### Added
- Android: Library, albums, artists, playlists and favourites work without a connection; what is not on the phone is dimmed, and playback skips to the next song that is.
- Android: "On this phone" filter in Library, sync state and "Sync now" in Settings, and pull to refresh.

### Changed
- Android: three tabs (Home, Library, Search) with one layout; radio is part of Home, and Settings opens from every tab.
- Android: new permission to know whether there is a network.
- Android build: Gradle 9.9.3.
- Server: dependency updates, including ytmusicapi 1.12.4.

## [1.0.0-rc.15] - 2026-11-27

Release candidate of 1.0: fixes in playlists, downloads and the player on Android, and reordering of large playlists on the server. Browsing and searching without a connection are not in this one yet.

### Added
- Android: a loading indicator on the player and the mini player, and a message after "Play Next" and "Play Last".

### Changed
- Android: the artist and the play button of the full player take the artwork's colour; secondary buttons use the app's accent instead of purple; long titles scroll; screens change faster.
- Android: songs on the phone because of an album, a playlist or the whole library no longer offer "Download" in their menu.
- Android: connecting to a new address of the same server keeps your downloads; they are freed only when the other server has none of a sample of those songs.
- Android build: Gradle 9.9.2, AGP 9.5.3, KSP 2.3.14, Compose 2026.11.01 and lifecycle 2.11.1, compiled against Android 37.1.
- Server: dependency updates.

### Fixed
- Android: deleting a playlist kept offline now frees its downloads, and changes to a kept playlist sync at once.
- Android: playlist changes are sent in order and undone if they fail, the open playlist refreshes, and a late answer from the server no longer undoes a change.
- Android: very long playlists can be created and added to, and very long play queues are saved (the 1,000 songs around the current one) instead of failing on request size limits; adding more than 50 songs that are not in the library yet says why it cannot.
- Android: the sync no longer runs before the saved server is restored.
- Android: cover size limits apply on wide screens, and status bar icons stay visible over the full player.
- Server: a playlist with many songs still downloading can be reordered.

## [1.0.0-rc.14] - 2026-11-12

Release candidate of 1.0: Disconnect ends the session on the server, export and sync again from Settings, and downloads always take the audio track, never the video.

### Added
- Android: Settings has "Export Again" (once an export folder is picked), which copies every finished download that is not yet in the folder, and "Sync Now" (while your whole library is kept offline), which reads the library again at once, downloads new or missing songs and retries failed ones.

### Changed
- Android: "Disconnect" now revokes this device's key on the server. Without a connection to the server it still disconnects, and the key stays valid until you revoke it from another device or the admin panel.
- Android: a sync that could not finish (a big library, songs the server is still fetching) retries within minutes instead of waiting for the next 12-hour run, and the app resumes a stopped sync when it starts.
- Server: revoked API keys disappear from the lists, and from the database, 30 days after they were revoked (`UT_AUTH_REVOKED_KEY_RETENTION_DAYS`).
- Android build: AGP 9.5.1, Gradle 9.9.1, KSP 2.3.13, mockk 1.14.12 and kotlinx-serialization 1.13.0.

### Fixed
- Server: a song the catalog knows as a video (music video or user upload) is downloaded from its audio track when there is one, so the library no longer ends up with the audio of a video. The song keeps its id. If no audio track is found, the video is still used. Import matching also prefers an audio track over a video.
- API: listing imports with an absurdly large `offset` answers 400 (`invalid_parameter`, maximum 100000) instead of a server error.

### Security
- Server image: newest `python:3.13-slim` base plus the Debian security fixes (apt and zlib).

## [1.0.0-rc.13] - 2026-10-26

Release candidate of 1.0: keep your whole library offline for flights, home-screen icons for the web player and a canary that no longer sends false alerts.

### Added
- Android: Settings, Playback and Offline, has "Keep my whole library offline" with a storage limit (2 to 100 GB, 10 GB by default). New songs download by themselves (over Wi-Fi only, if you chose so) and songs removed from the library are freed. If the library is bigger than the limit, starred songs come first, then the most played, then the newest, and Settings shows how many did not fit. Songs, albums and playlists you download yourself are never removed for it, and turning it off frees only what it had downloaded. Before turning it on, Settings shows the size of your library (an estimate when the server does not report sizes).

### Fixed
- Web player: adding it to the iOS home screen now shows the app icon (a PNG touch icon; iOS ignores SVG), and a web app manifest with 192, 512 and maskable icons lets Android and desktop browsers install it as an app. Remove and add the shortcut again to see the new icon.
- Server: the worker's download canary now uses the YouTube cookies stored in the admin panel or the app, as real downloads do. Before, on a server address that YouTube asks to sign in ("confirm you're not a bot"), every download worked but the daily canary failed with `rate_limited_upstream` and sent a false alert. The worker reads the cookies from the api over the internal network (`GET /internal/v1/youtube-cookies`); they stay in memory and a private temporary file, and are never logged.

## [1.0.0-rc.12] - 2026-10-24

Release candidate of 1.0: sign in to the app with your username and password, a new full player, and an optional size limit for the library.

### Added
- Android: the Connect screen signs in with username and password (the default; an API key still works). The server creates a key for the phone, named after its model, and asks for the two-factor code when the account has one. No need for the admin panel's QR code. Your proxy must pass `POST /ut/v1/keys` for this to work away from home (docs/admin-guide.md).
- Server: optional library size limit (admin panel, Library, "Size limit"; off by default). Above it, the audio of the least played songs is freed down to 90 % of the limit; starred songs, albums and artists, songs not from YouTube and songs added in the last 30 days (adjustable) are never freed. A freed song keeps its plays and playlist entries and is downloaded again when played.
- API: `POST /ut/v1/keys` answers `second_factor_required` when the password is right and the account needs its two-factor code.

### Changed
- Android: new full player. The artwork fills the top and fades into its colours, a large title, the artist and a round play button in the artwork's accent colour, a bar scrubber, the lyrics line being sung and the song that plays next.
- Android: Settings lists only your live API keys; revoked ones are no longer shown.

### Security
- Server: the image is built on a `python:3.13-slim` with the patched libexpat, and `filelock` (development only) is updated to 4.2.1.
- If you ever scanned a connect QR code with Google Lens and it searched the web instead of opening the app, the key went to Google: revoke it and sign in with your password.

## [1.0.0-rc.11] - 2026-10-23

Release candidate of 1.0: security fixes on the server. The Android app only updates its build tools and libraries; it works as in 1.0.0-rc.10.

### Security
- Server: the optional PO token provider (Compose profile `pot`) now runs upstream's Deno build of bgutil 2.0.2 instead of the Node.js build, whose Node.js 26.10.0 is affected by CVE-2026-111497 ("Node2Shell", a Brotli decoder flaw that can allow remote code execution). Upstream has not rebuilt the Node.js image yet. The container runs as the image's own user `1993:1993`, with the same hardening and networks. Deno, which the worker also uses, is not affected. Nothing else in the stack ships Node.js. If you use the `pot` profile, take the new `compose.yaml` and run `docker compose --profile pot up -d`.
- Server: `certifi` updated to 2026.10.19 for PYSEC-2026-4320.

### Changed
- Android: Gradle 9.8.2, AndroidX WebKit 1.18.0, Palette 1.1.0, DataStore 1.3.0, OkHttp 5.5.1 and kotlinx-serialization 1.12.0. No change in behaviour.

## [1.0.0-rc.10] - 2026-10-15

Release candidate of 1.0: steadier volume, no more songs cutting out, three songs prefetched ahead and a back button that closes the player. Android only; the server is unchanged since 1.0.0-rc.7.

### Changed
- Android: the next three songs in the queue (in play order, with shuffle and repeat) that are not in your library yet are downloaded by your server ahead of time, so they are archived and ready when their turn comes. The very next song and any library song among them are also preloaded on the phone.

### Fixed
- Android: songs without ReplayGain (not in your library yet, played offline, or the first moment of each song) no longer play much louder than the rest. They now play at the average level of your library, and the volume is set as soon as the song changes.
- Android: songs your server had already downloaded no longer cut out after a minute or so. The start preloaded from YouTube was being continued with the bytes of the archived file; the queue now switches to the library song before it plays.
- Android: back from the full player closes it and shows the list under it, instead of leaving that list.

## [1.0.0-rc.9] - 2026-10-14

Release candidate of 1.0: the Android app now finishes the YouTube sign-in after Google's 2-step approval and can reach a server on your home network. The server is unchanged since 1.0.0-rc.7.

### Fixed
- Android: signing in to YouTube (Settings > YouTube account) no longer stays on the same screen after Google's 2-step approval. Google's login can leave the session only on google.com; the app now takes the sign-in window to YouTube Music so the YouTube session gets created, then captures it. "I'm signed in - continue" looks again at once, and a line under the page shows what the app sees (page host, Google/YouTube session yes or no, blocked hosts; never a secret). The window now presents Chrome's client hints instead of "Android WebView".
- Android: on Android 17 the app asks for the "Local network" permission when your server's address is on your home network, and explains it when the connection is blocked, instead of spinning forever.

## [1.0.0-rc.8] - 2026-10-14

Release candidate of 1.0: the in-app YouTube sign-in now finishes on its own. The server is unchanged since 1.0.0-rc.7.

### Fixed
- Android: after signing in to Google in Settings > YouTube account, the sign-in no longer stays loading. The app now checks the session every second, captures it as soon as it exists, and has an "I'm signed in - continue" button that works even while a page is still loading. The login starts on music.youtube.com with a normal mobile Chrome identity so Google does not treat the WebView as an embedded app, and a blocked or failed page shows a message instead of an endless spinner.

## [1.0.0-rc.7] - 2026-10-13

Release candidate of 1.0: sign in to YouTube once from the app so your server can download through that session.

### Added
- YouTube session for downloads: when YouTube challenges your server's address ("Sign in to confirm you're not a bot", "The page needs to be reloaded", intermittent 403s), an admin can give the server a YouTube session. In the Android app, Settings > YouTube account > Sign in to YouTube opens a Google/YouTube login (use a throwaway account, never your main one), captures that session's cookies, uploads them to your own server and wipes them from the phone. The server stores them encrypted (`UT_YTDLP_COOKIES_KEY`, off until you set it), the worker uses a private temporary copy per download, and nothing is logged. The admin panel has a "YouTube account" page (status, clear, manual paste); `PUT/GET/DELETE /ut/v1/youtube-cookies` are admin-only.

### Security
- The sign-in screen is the one user-initiated place where the app talks to Google, restricted to Google and YouTube hosts, with the cookies wiped from the phone as soon as they are uploaded or the screen closes.
- The cookies are encrypted at rest with a dedicated Fernet key, never logged, and never leave your server except to YouTube.

## [1.0.0-rc.6] - 2026-10-13

Release candidate of 1.0: recommendations, charts, optional two-factor sign-in, and more reliable downloads.

### Added
- Recommendations: `GET /ut/v1/recommendations` builds "Recommended for you" and "Because you played ..." shelves from your own plays and favourites, seeded into the existing YouTube Music radio (nothing about your listening leaves the server).
- Charts and moods: country charts and mood playlists from YouTube Music (`/ut/v1/charts`, `/ut/v1/moods`), with a setting for the default country.
- Optional ListenBrainz popular-recordings shelves (off by default; the server sends only a public artist MusicBrainz id to `api.listenbrainz.org`, never your history).
- Android: "Recommended for you" and a Charts screen in Listen Now.
- Optional TOTP two-factor sign-in for the admin panel, the web player and password key creation (API keys stay single-factor). The secret is encrypted at rest with `UT_TOTP_ENCRYPTION_KEY`; ten single-use recovery codes; `UT_AUTH_REQUIRE_2FA` can require it for admins or everyone. See docs/2fa.md.
- `ultimatetunes refetch-failed [--truncated] [--dry-run]` re-queues failed downloads and replaces half-archived files.

### Changed
- Worker: yt-dlp now tries the next player client after a 403 as well as an extractor error, defaults to `web_safari,tv` (fallback `default`), and `UT_YTDLP_PLAYER_CLIENTS` is forwarded by the example compose file.
- A download that ends shorter than announced is never archived or served as complete.
- The optional PO token provider is bumped to bgutil 2.0.2, which fixes critical vulnerabilities in 2.0.0.

### Security
- `POST /ut/v1/keys` requires the second factor for accounts that enabled it, and refuses accounts the 2FA policy covers until they enroll.
- New outbound host for the server: `api.listenbrainz.org`, only when ListenBrainz recommendations are switched on.

## [1.0.0-rc.5] - 2026-10-13

Release candidate of 1.0 that makes the server's security activity analysable (for CrowdSec, a SIEM or a log search). The app is unchanged since 1.0.0-rc.1.

### Added
- Server: a structured JSON security event log (`ultimatetunes.security`) with the real client address: every sign-in success and failure (web, admin, API keys), throttling and lockouts, denied admin/network access, CSRF failures, rejected sessions, rate-limit hits, and a copy of each audit entry. New `docs/logging.md` lists every event and field.

### Changed
- Server: the access log is now UltimateTunes' own (JSON, real client address after trusted-proxy resolution, credentials in the query string redacted), replacing uvicorn's; it also covers the internal worker listener. Secrets are never logged.

## [1.0.0-rc.4] - 2026-10-13

Release candidate of 1.0: the web player and the admin panel now carry the app's icon. The app is unchanged since 1.0.0-rc.1.

### Changed
- Web player and admin panel: the logo and favicon are the app's launcher icon (same gradient and note), shown next to the name in the sidebar, the phone top bar and both sign-in pages; the empty-state and missing-cover placeholders use the app's note.

## [1.0.0-rc.3] - 2026-10-13

Release candidate of 1.0 with better MusicBrainz matching. The app is unchanged since 1.0.0-rc.1.

### Fixed
- Server: far fewer songs end up "needs review". The MusicBrainz search no longer sends YouTube Music's comma-joined artists and the "(feat. X)" part of the title as exact phrases (it often found nothing); it searches the title without "feat." and the first artist, then one looser search if needed.
- Server: artists are compared as a set, featured artists included (found even when their accents differ), so "A, B" matches a credit "A & B" or "A feat. B".

### Changed
- Server: with the default threshold, a live, remix or acoustic take never matches the studio recording (and the other way round), and a "feat." version never matches a solo recording; both stay "needs review" instead of getting the wrong tags. Remasters, radio edits and original mixes still match.

### Security
- The repository's command guard lets the coordinator push release tags, but only the tag of the current `VERSION`, from `master`; it refuses deleting, moving or forcing tags (covered by `tools/tests/guard-bash.test.sh`).

## [1.0.0-rc.2] - 2026-10-13

First published release candidate of 1.0. It contains everything listed under 1.0.0-rc.1 (never published) plus the changes below. The app is unchanged since 1.0.0-rc.1; the server gains an optional PO token provider against YouTube's bot check.

### Added
- Server: optional PO token provider for yt-dlp (`pot` Compose profile, `UT_YTDLP_POT_PROVIDER_URL`) against YouTube's "Sign in to confirm you're not a bot". Off by default; only the worker can reach it; the plugin is pinned in the image with only its HTTP provider.
- Docs: step-by-step Tailscale deployment (`deploy/tailscale/`) with a Compose overlay and `.env.example`; a "First admin" section (there is no default account or password).

### Changed
- One-off commands run inside the running api (`docker compose exec api ultimatetunes bootstrap-admin <name>`); `docker compose run --rm api ...` clashes with the api's pinned internal address.

### Security
- Public pages no longer link to the admin panel.
- The Caddy example refuses password sign-in for device keys (`POST /ut/v1/keys`) from outside the LAN and tailnet, like the Traefik examples.
- File secrets in the deployment guides stay readable by the containers (uid 10001) inside an owner-only folder.

## [1.0.0-rc.1] - 2026-10-13

First release candidate of 1.0: the server, the web player, the admin panel and the Android app work end to end. Install it, deploy it and run the SECURITY.md checklist; 1.0.0 will follow from the same code.

### Added
- Server: library scan, browsing and streaming over OpenSubsonic (JSON and XML, Range, cover art sizes, ReplayGain fields, per-user favourites and play counts).
- Server: external YouTube Music tracks stream while they download, then are tagged (MusicBrainz, Cover Art Archive), archived into the library with safe paths, and served from disk afterwards; `needs review` for uncertain tags.
- Server: Listen Now shelves, local-first radio and `getSimilarSongs2`; track request and status endpoints; `ultimatetunes scan-library`.
- Server: download limits per file and per user (track length, file size, queued jobs, bytes per day), a per-user catalog budget, a minimum free disk space that pauses downloads, and notifications when it runs low.
- Server: notifications to ntfy or a webhook, with optional token or basic-auth credentials from environment variables or Docker secrets.
- Web player at `/`: Listen Now, Radio, Library, Search, playlist imports, settings and a now-playing view, with its own sign-in (session cookie; the API key never reaches the browser). `UT_WEB_ENABLED=false` turns it off.
- Admin panel: users and roles, per-device API keys with a QR code, downloads queue, needs-review list, audit log, notifications, yt-dlp update and canary; overview of what needs attention, disk space and budgets; paged and filterable lists; confirmations for destructive actions; English and Spanish.
- "Sign out every device" in the web player (own account) and the admin panel (any user).
- Android: Library, Search, playlists, synced lyrics, imports and settings; Media3 playback with a client cache, queue prefetch and offline downloads; export of songs to the phone; the full player slides as a sheet that follows the finger.
- Android: connect by scanning the admin panel's QR code with the phone's camera app; the app always asks before connecting.
- Deployment examples: Caddy, Traefik, Tailscale, and Traefik behind Cloudflare Tunnel with Authelia.
- Docs: admin guide, configuration reference of every `UT_*` setting, architecture and connections, web player, measurements.

### Changed
- Workers long-poll for jobs, so new downloads start at once.
- SQLite planner statistics are kept fresh automatically.
- Android: one message area above the player, re-tapping a tab returns to its first screen, no white flash at launch in dark mode; new launcher icon and store assets.

### Security
- Hardening for public access: threat model and checklist in SECURITY.md, admin panel limited to the admin networks, split password lockout for admin networks and outside, connection and header limits, pinned egress network for the worker, internal listener bound to the internal network.
- Outside sign-in failures per username cost a growing delay (1 s doubling to 5 min) instead of a lockout; global failure budget and limited concurrent password checks; IPv6 counted per /64.
- Forwarded client addresses are read from the right and stop at the first untrusted hop.
- ffmpeg only accepts the expected containers and codecs; the api's `/tmp` is `noexec`; HEAD requests never start a download.
- Notification targets on loopback, link-local or multicast addresses are refused, and credentials are only sent to the configured host.

## [0.0.1-rc.1] - 2026-10-12

First pre-release, to validate the release pipeline. Not ready for use yet: the server information endpoint the app checks first, playback, downloads to the library, Listen Now and the admin panel are still being built, so the app cannot connect to a server in this version.

### Added
- Server: Docker image (api + worker, non-root, read-only), health probes, JSON logs with secret redaction, SQLite migrations checked on PostgreSQL.
- Server: user accounts and per-device API keys (Argon2id, revocable keys, lockout, audit log, `ultimatetunes bootstrap-admin`), OpenSubsonic authentication rules.
- Server: search (library + YouTube Music), radio and synced lyrics (LRCLIB) over OpenSubsonic and `/ut/v1`.
- Server: worker image with ffmpeg, Deno and a signature-verified yt-dlp.
- Android: Apple Music-style shell with Connect, Listen Now, Radio and the full-player UI (UI only, verified against the test fake server; no playback yet).
- Signed APK and multi-arch server image published by tag.
