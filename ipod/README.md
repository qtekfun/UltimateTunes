<!--
SPDX-FileCopyrightText: 2026 UltimateTunes contributors
SPDX-License-Identifier: GPL-3.0-or-later
-->

# ultimatetunes-ipod

Reader, signer, writer and sync command for the libraries of iPod nano 6th and 7th generation. Design: [`docs/ipod-sync.md`](../docs/ipod-sync.md). Evidence: [`docs/spikes/T53.md`](../docs/spikes/T53.md). Third-party notices: [`NOTICE`](NOTICE).

No runtime dependency. Work from this directory with `uv sync --locked`, then `make check`.

## Layout

- `src/ultimatetunes_ipod/hashab/`: the HashAB signature (T55), a port of dstaley/hashab.
- `src/ultimatetunes_ipod/safety/`: identify a nano 6 or 7 or refuse it, back up and restore the files a sync may change, the single-writer lock, and the write plan (T59). Local opt-in test: `tests/test_safety_real.py`.
- `src/ultimatetunes_ipod/sync/`: the sync (T63): `identity` (which tracks are ours), `diff`, `server` (the client of the server, standard library only), `media` (covers through ffmpeg), `devices` (scan) and `engine` (identify, back up, write in the safe order, verify, restore on failure). `cli.py` is the command.
- `tests/`: synthetic data only. **No device identifier (serial, GUID) may appear in the repository.** Tests against real devices are local and opt-in (see `tests/test_hashab_real.py`).
- `tools/`: scripts that regenerate generated data from the upstream sources, and `compare_sqlite_set.py`, which rebuilds the SQLite set of a real device from its CDB and prints the differences per table and column (local, prints device data).

## Using it

Install it with `tools/install-ipod.sh` (one line, see the user guide: [`docs/ipod-guide.md`](../docs/ipod-guide.md)) or the wheel of a release with `pipx install`.

```
ultimatetunes-ipod scan                      # the iPods that are mounted
ultimatetunes-ipod verify /run/media/me/IPOD # read only: model, signature, tracks, SQLite set
ultimatetunes-ipod backup /run/media/me/IPOD # a verified copy of the files a sync may change
ultimatetunes-ipod sync /run/media/me/IPOD --server https://tunes.example --key-file ~/.ut-key
ultimatetunes-ipod sync ... --apply          # writes; without it `sync` only lists the plan
ultimatetunes-ipod restore /run/media/me/IPOD <backup> --yes
```

The API key comes from `--key-file` or `UT_API_KEY`, never from an argument. `sync --apply` takes the
lock and a verified backup (the last three are kept under `$XDG_DATA_HOME/ultimatetunes-ipod`),
downloads every new copy and checks its size and SHA-256, writes the whole result in the safe order
(`iTunesCDB` last), reads the device back and restores the backup if anything does not verify. It
only touches tracks it put there itself (docs/ipod-sync.md, "Which tracks are ours"); it refuses to
remove more than half of them without `--allow-shrink`.
