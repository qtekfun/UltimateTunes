-- SPDX-FileCopyrightText: 2026 UltimateTunes contributors
-- SPDX-License-Identifier: GPL-3.0-or-later
--
-- 0705_ipod_sync (PLAN T60): iPods registered by users, what goes on them, the result of each sync
-- and the derived AAC copies made for them (docs/ipod-sync.md).
--
-- ipod_devices.device_key: hex SHA-256 of the device serial number and a salt only the user's helper
-- knows. The serial number itself is never stored. Unique per user.
-- ipod_devices.model: 'nano6' or 'nano7'. No CHECK, so a new model needs no table rebuild.
-- ipod_devices.max_bytes: cap on the derived files of one manifest, NULL for none.
CREATE TABLE ipod_devices (
    id TEXT NOT NULL PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    model TEXT NOT NULL,
    device_key TEXT NOT NULL,
    max_bytes BIGINT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE UNIQUE INDEX ux_ipod_devices_key ON ipod_devices (user_id, device_key);

-- kind: 'playlist', 'album' or 'starred'. source_id is the playlist or album id, or 'starred'.
-- position keeps the order the user chose; the manifest follows it.
CREATE TABLE ipod_device_sources (
    device_id TEXT NOT NULL REFERENCES ipod_devices (id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    kind TEXT NOT NULL,
    source_id TEXT NOT NULL,
    PRIMARY KEY (device_id, position)
);

-- One row per report from the helper. The newest row is the device's last sync.
-- status: 'ok', 'partial', 'failed' or 'cancelled'. errors is a JSON array of short messages as TEXT.
CREATE TABLE ipod_sync_reports (
    id TEXT NOT NULL PRIMARY KEY,
    device_id TEXT NOT NULL REFERENCES ipod_devices (id) ON DELETE CASCADE,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    status TEXT NOT NULL,
    added INTEGER NOT NULL,
    removed INTEGER NOT NULL,
    errors TEXT NOT NULL,
    reported_at TEXT NOT NULL
);

CREATE INDEX ix_ipod_sync_reports_device ON ipod_sync_reports (device_id, reported_at);

-- The derived copy of a library track made for iPods. At most one per track and source version.
-- state: 'pending', 'ready' or 'failed'. path is relative to the derived-files root, set when ready.
-- source_sha256: hash of the library file it was made from, so a changed source gets a new copy.
-- last_used_at drives the eviction of copies nobody asked for lately.
CREATE TABLE ipod_derived (
    track_id TEXT NOT NULL REFERENCES tracks (id) ON DELETE CASCADE,
    source_sha256 TEXT NOT NULL,
    state TEXT NOT NULL,
    format TEXT NOT NULL,
    bitrate_kbps INTEGER NOT NULL,
    path TEXT,
    size_bytes BIGINT,
    sha256 TEXT,
    failure TEXT,
    created_at TEXT NOT NULL,
    last_used_at TEXT NOT NULL,
    PRIMARY KEY (track_id, source_sha256)
);

CREATE INDEX ix_ipod_derived_used ON ipod_derived (last_used_at);
