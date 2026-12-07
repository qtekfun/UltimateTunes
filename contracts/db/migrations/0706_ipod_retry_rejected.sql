-- SPDX-FileCopyrightText: 2026 UltimateTunes contributors
-- SPDX-License-Identifier: GPL-3.0-or-later
-- The iPod copy refused MP3 and FLAC library files and marked them failed for good. Forget those
-- refusals: the next manifest asks for the copies again.
DELETE FROM ipod_derived WHERE state = 'failed' AND failure LIKE '%rejected: FfmpegError%';
