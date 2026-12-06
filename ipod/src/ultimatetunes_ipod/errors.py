# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Errors of the iPod package."""


class IpodError(Exception):
    """Base class of every error this package raises on purpose."""


class FormatError(IpodError, ValueError):
    """A file does not have the structure the device writes."""
