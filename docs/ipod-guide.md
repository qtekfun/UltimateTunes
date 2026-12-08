<!--
SPDX-FileCopyrightText: 2026 UltimateTunes contributors
SPDX-License-Identifier: GPL-3.0-or-later
-->

# Putting your music on an iPod nano

User guide for the iPod sync (design and internals: [`ipod-sync.md`](ipod-sync.md)). It works
with the **iPod nano 6th generation** (tested on a real device) and the **7th generation**
(tested on a real device: add, remove and add again, library valid each time; the helper makes
a backup first anyway). It runs on Linux; the iPod shows up as a plain disk.

The pieces:

1. **The server** keeps an AAC copy of every track you want on the iPod (your library files are
   never touched or transcoded) and serves them.
2. **The page *iPods*** (Settings → iPods in the web player) says what goes on each iPod:
   the whole library, or favourites, playlists and albums, and a size limit.
3. **The helper** (`ultimatetunes-ipod`), a small command you run on the computer the iPod is
   plugged into. It downloads the copies, writes them into the iPod's library and brings the play
   counts back.

## 1. Turn it on in the server (once)

Off by default. In the server's `.env` add:

```
UT_IPOD_DERIVE_ENABLED=true
```

and restart (`docker compose up -d`). The compose file already mounts the volume for the copies.
Copies are made in the background while nothing else is downloading. For a large library you can
add a second worker that only makes copies: set `COMPOSE_PROFILES=ipod` (add it to the profiles you
already use) and leave `UT_IPOD_DERIVE_ENABLED` unset. They are kept within a disk
budget (`UT_IPOD_DERIVED_BUDGET_BYTES`, 10 GiB by default; see [`configuration.md`](configuration.md)).
Plan roughly 2 MB per minute of music.

## 2. Create a key for the computer

Sign in to `/admin` from your network, **API keys → new key**, name it after the computer. The
key is shown once. Save it in a file only you can read:

```
umask 077; printf '%s\n' 'utk_...' > ~/.ut-key
```

The helper warns if the file can be read by other users. The key never goes on the command line.

## 3. Install the helper

One line, no root and no pipx. You need Python 3.13 or newer (any newer one works) and, for the covers, `ffmpeg`
(Fedora: `sudo dnf install ffmpeg-free`; Debian or Ubuntu: `sudo apt install ffmpeg python3-venv`).

```
curl -fsSL https://raw.githubusercontent.com/qtekfun/UltimateTunes/v1.0.0-rc.29/tools/install-ipod.sh | sh
ultimatetunes-ipod --help
```

The script downloads the helper from that release's page, checks its SHA-256, installs it in its own
virtual environment (`~/.local/share/ultimatetunes-ipod-app`) and links `ultimatetunes-ipod` into
`~/.local/bin` (add it to your `PATH` if the script says so). The check catches a damaged download, not
a compromised release, so read the script first if you want to (it is short). Options go after `sh -s --`:

```
curl -fsSL <the same address> | sh -s -- --version 1.0.0-rc.29   # a given release (default: the newest)
curl -fsSL <the same address> | sh -s -- --uninstall             # remove it; backups are kept
```

To update, run it again with the new release's address. Prefer pipx? Every release also has the
file `ultimatetunes_ipod-<version>-py3-none-any.whl` and its `.sha256` on the
[releases page](https://github.com/qtekfun/UltimateTunes/releases): `pipx install ./ultimatetunes_ipod-*.whl`.
The helper has no dependency besides Python.

## From the browser, with nothing installed

On a computer with Chrome, Chromium or Edge, sections 2 and 3 are not needed. Brave has folder
access turned off: enable `brave://flags/#file-system-access-api` first. Open
**Settings → iPods** in the web player (over `https`), plug the iPod in and press **Choose the
iPod…**; pick the drive itself (the folder that holds `iPod_Control`) and allow the page to write
to it. The first time, the iPod appears in the list below: tick what it carries, save, and choose
it again.

**On Linux**, Chromium browsers refuse any folder under `/run`, where most desktops mount a USB
drive. Show the iPod somewhere else first, choose `/mnt/ipod`, and release it before ejecting:

```
sudo mkdir -p /mnt/ipod && sudo mount --bind /run/media/$USER/IPOD /mnt/ipod
sudo umount /mnt/ipod    # afterwards, before ejecting
```

The page shows what will be added and removed; **Sync now** does it. Keep the tab open and the
iPod plugged in until it says it is done, then eject it from the desktop. **Leave only what is
chosen here** is the page's `--replace-all` (see below), and it asks before removing more songs
than it keeps.

A short network failure does not stop it: a download is tried again for a while. If a sync stops
while it is still copying songs, those already on the iPod stay, and **Sync now** (or choosing the
iPod again) carries on from there.

A copy of the library files is kept in the browser while it writes them. If a sync is cut short
at that point (cable pulled, tab closed), choose the same iPod again in the same browser and the
page offers to put the previous library back. Firefox and Safari cannot write to a drive: use the
helper.

## 4. Choose what goes on the iPod

In the web, open **iPods** in the side menu: tick the whole library, favourites, playlists, albums
or single songs, and save. What you untick leaves the iPod on the next sync.

Plug the iPod in and let the desktop mount it. Then run the helper once, which also introduces the
iPod to the server (nothing is written without `--apply`):

```
ultimatetunes-ipod scan
ultimatetunes-ipod sync /run/media/$USER/IPOD --server https://tunes.example --key-file ~/.ut-key --name "My nano"
```

Open **Settings → iPods** in the web player: your iPod is listed. Tick **The whole library**, or
the favourites, playlists and albums you want, set a size limit if you like, and save. With the
whole library, check that the server's `UT_IPOD_DERIVED_BUDGET_BYTES` has room for a copy of every
song (about 8 MB each). The server starts making the copies
(a few seconds per track). A track whose copy is not ready yet is simply left for the next sync;
the dry run counts it as "waiting for a copy". A song already on the iPod whose copy the server is making
again stays there meanwhile.

## 5. Sync

```
ultimatetunes-ipod sync /run/media/$USER/IPOD --server https://tunes.example --key-file ~/.ut-key
```

With no `--apply` this is a **dry run**: it lists what would be added (`+`) and removed (`-`) and
writes nothing; its last line counts them. When the list looks right, repeat the command adding
`--apply`, which says what it is doing as it goes (`downloading 45/190`). To avoid retyping,
export `UT_SERVER_URL` and `UT_API_KEY` or keep the options in a shell alias.

What `--apply` does, in this order, and stops at the first problem:

1. Identifies the device. Anything that is not a supported nano 6 or 7 is refused before a file is
   touched.
2. Locks the volume (one writer at a time) and makes a **verified backup** of the library files it
   may change (the last three are kept).
3. Downloads the new copies and checks each one's size and SHA-256.
4. Builds the whole new library in memory and writes it, the music first and `iTunesCDB` last.
5. Reads the device back and checks the signatures and the database. **If anything does not
   verify, it restores the backup** and reports the failure.
6. Removes the files of the tracks it took off, reads the play counts, and reports to the server
   (the page *iPods* shows the last sync).

The list and the summary line are printed at the end: that is when it has finished. A large
first sync takes a while, and for most of the download the iPod itself shows nothing. Eject it
from the desktop afterwards, as usual.

### What it touches, and what it leaves alone

It only adds and removes **its own tracks**, recognised by a mark in their database id and by
their file names (`iPod_Control/Music/F<nn>/U<xyz>.m4a`). Music you put on the iPod some other way
is never touched. As a guard, it refuses to remove more than half of its tracks in one go (for
example after choosing the wrong sources) unless you pass `--allow-shrink`. Playlists on the
iPod are not created yet.

### Replacing everything on the iPod

`--replace-all` leaves on the iPod only what you chose on the server: every other track is
removed, **whoever put it there**, with its music file. Run it first without `--apply` to read the
list. Those files are not in the automatic backup (it holds the library, not the music), so copy
the whole iPod first if you may want them back:

```
cp -a /run/media/$USER/IPOD ~/ipod-copy
```

It refuses to write while copies are still being made on the server, never acts on an empty
selection, and removes nothing if a download fails. Playlists made on the iPod stay, without the
removed songs.

## Play counts

What you play on the iPod is read at the next sync and added to your plays on the server, like a
play on the phone. They count once even if a report is sent twice. If the server cannot be
reached, they wait on the computer and are sent next time. Ratings are not synced. Plays of a
track that the same sync removes are lost.

## If something goes wrong

- `ultimatetunes-ipod verify <volume>` checks the device read-only (signature, tracks, database).
- `ultimatetunes-ipod backup <volume>` makes a verified backup on demand.
- `ultimatetunes-ipod restore <volume> <backup-folder> --yes` puts a backup back. The backups of
  the sync are in `~/.local/share/ultimatetunes-ipod/backups` (or `$XDG_DATA_HOME/…`), the newest
  last; that folder is private to you.
- **"not usable (…)"** in `scan`: the iPod is a model other than nano 6 or 7, or it is not mounted
  as FAT. The helper does not touch it.
- **Nothing added, "waiting for a copy N"**: the copies are not made yet; check that
  `UT_IPOD_DERIVE_ENABLED=true` and wait; the dry run shows how many are still waiting.
- **A sync was interrupted** (cable pulled): run `restore` with the newest backup, then sync again.
  The backup is verified before it is used.
- **The iPod shows an empty library after a sync**: restore the newest backup, and please report it
  with the model and the helper's output (without the key, serial number or file names you do not
  want to share).

## Security notes

- Use an `https` address for the server whenever the traffic leaves your network. Over plain `http`
  the key travels unencrypted (acceptable on a LAN or inside Tailscale, which encrypts it itself).
- The helper never follows a redirect, so the key cannot be sent to another host by a misbehaving
  server or proxy.
- The server only learns a hash of the iPod's serial number, never the number itself.
- The key lives in a file or an environment variable, never in the command line or the output.
