# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Safety layer for writing to an iPod nano 6 or 7: identify, back up, lock, plan, restore."""

from ultimatetunes_ipod.safety.backup import (
    Manifest,
    RestoreReport,
    backup,
    read_manifest,
    restore,
    verify_backup,
)
from ultimatetunes_ipod.safety.errors import (
    BackupError,
    InsufficientSpaceError,
    InvalidPlanError,
    LockHeldError,
    RestoreError,
    Unsupported,
    WriteFailedError,
)
from ultimatetunes_ipod.safety.fs import FileSystem, RealFileSystem
from ultimatetunes_ipod.safety.identify import DeviceInfo, Model, identify
from ultimatetunes_ipod.safety.layout import StepKind
from ultimatetunes_ipod.safety.lock import VolumeLock
from ultimatetunes_ipod.safety.plan import Plan, Step, SyncOutput, build_plan, check_space, execute

__all__ = [
    "BackupError",
    "DeviceInfo",
    "FileSystem",
    "InsufficientSpaceError",
    "InvalidPlanError",
    "LockHeldError",
    "Manifest",
    "Model",
    "Plan",
    "RealFileSystem",
    "RestoreError",
    "RestoreReport",
    "Step",
    "StepKind",
    "SyncOutput",
    "Unsupported",
    "VolumeLock",
    "WriteFailedError",
    "backup",
    "build_plan",
    "check_space",
    "execute",
    "identify",
    "read_manifest",
    "restore",
    "verify_backup",
]
