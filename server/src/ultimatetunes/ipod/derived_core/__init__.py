# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Core of the derived AAC copy made for iPods (PLAN T61, SPEC section 11, 2026-12-06).

The library keeps its original Opus or M4A; for iPod sync the worker makes a separate M4A
with ffmpeg's native `aac` encoder. This package holds the pieces, none of them wired into
the worker loop or the HTTP routes yet:

- `layout`: where a copy lives under the derived root.
- `state`: the pure state machine (pending, ready, failed), lease and retry backoff.
- `eviction`: which copies to delete to stay under a byte budget.
- `repository`: the `ipod_derived` table (portable SQL).
- `ffmpeg`: the argument lists for the conversion and the cover.
- `derive`: runs the conversion through an injected `Runner` and verifies the result.
"""
