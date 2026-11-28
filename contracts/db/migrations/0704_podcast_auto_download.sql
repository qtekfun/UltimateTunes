-- SPDX-FileCopyrightText: 2026 UltimateTunes contributors
-- SPDX-License-Identifier: GPL-3.0-or-later
--
-- 0704_podcast_auto_download (PLAN T43): the new episodes still waiting for their automatic
-- download. auto_from: the earliest moment the episode can have appeared (the later of its
-- publication and the show's check before it was found). A follower gets it when automatic
-- download was already on by then. NULL: nothing pending (old, queued once or not wanted), so a
-- freed episode is never downloaded again on its own.
ALTER TABLE podcast_episodes ADD COLUMN auto_from TEXT;

CREATE INDEX ix_podcast_episodes_auto ON podcast_episodes (auto_from);
