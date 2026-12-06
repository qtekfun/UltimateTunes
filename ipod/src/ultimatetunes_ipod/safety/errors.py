# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Typed refusals and failures of the safety layer."""

from ultimatetunes_ipod.errors import IpodError


class Unsupported(IpodError):  # noqa: N818 - the name is the refusal itself
    """The volume is not a device this package knows how to write to safely."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class LockHeldError(IpodError):
    """Another writer holds the volume (or the lock file cannot be trusted)."""


class BackupError(IpodError):
    """A backup cannot be made, or is damaged, tampered with or incomplete."""


class RestoreError(IpodError):
    """A restore could not be completed or did not leave the volume as the backup says."""


class InsufficientSpaceError(IpodError):
    """The volume does not have room for what is about to be written."""

    def __init__(self, required: int, free: int) -> None:
        super().__init__(f"{required} bytes needed, {free} free")
        self.required = required
        self.free = free


class InvalidPlanError(IpodError, ValueError):
    """A write plan breaks the rules (target outside the allowed files, wrong order)."""


class WriteFailedError(IpodError):
    """A step of a plan failed; the steps before it are complete, the ones after never ran."""

    def __init__(self, index: int, target: str, cause: OSError) -> None:
        super().__init__(f"step {index} ({target}) failed: {cause.strerror or cause}")
        self.index = index
        self.target = target
