<!--
SPDX-FileCopyrightText: 2026 UltimateTunes contributors
SPDX-License-Identifier: GPL-3.0-or-later
-->

# ultimatetunes-ipod

Reader, signer and (later) writer for the libraries of iPod nano 6th and 7th generation. Design: [`docs/ipod-sync.md`](../docs/ipod-sync.md). Evidence: [`docs/spikes/T53.md`](../docs/spikes/T53.md). Third-party notices: [`NOTICE`](NOTICE).

No runtime dependency. Work from this directory with `uv sync --locked`, then `make check`.

## Layout

- `src/ultimatetunes_ipod/hashab/`: the HashAB signature (T55), a port of dstaley/hashab.
- `src/ultimatetunes_ipod/safety/`: identify a nano 6 or 7 or refuse it, back up and restore the files a sync may change, the single-writer lock, and the write plan (T59). Local opt-in test: `tests/test_safety_real.py`.
- `tests/`: synthetic data only. **No device identifier (serial, GUID) may appear in the repository.** Tests against real devices are local and opt-in (see `tests/test_hashab_real.py`).
- `tools/`: scripts that regenerate generated data from the upstream sources, and `compare_sqlite_set.py`, which rebuilds the SQLite set of a real device from its CDB and prints the differences per table and column (local, prints device data).
