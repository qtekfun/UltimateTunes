-- SPDX-FileCopyrightText: 2026 UltimateTunes contributors
-- SPDX-License-Identifier: GPL-3.0-or-later
-- The iPod copies were encoded with perceptual noise substitution, which an iPod nano plays with
-- glitches. Forget all of them: the next manifest asks for the copies again.
DELETE FROM ipod_derived;
