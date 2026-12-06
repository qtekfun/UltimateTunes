# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""What the device says about itself in `iPod_Control/Device/SysInfo`.

The FireWire GUID is the device's serial number and the key of its signatures. It is kept out of
`repr` so that logging a `SysInfo` never leaks it, and it must never reach the repository, logs or
fixtures (docs/ipod-sync.md).
"""

import re
from dataclasses import dataclass, field

from ultimatetunes_ipod.errors import FormatError

_GUID = re.compile(r"^(?:0x)?([0-9A-Fa-f]{16})$")


@dataclass(frozen=True)
class SysInfo:
    model_number: str
    family: str
    generation: str
    capacity: str
    guid: bytes = field(repr=False)

    def __repr__(self) -> str:
        return (
            f"SysInfo(model_number={self.model_number!r}, family={self.family!r}, "
            f"generation={self.generation!r}, capacity={self.capacity!r}, guid=<hidden>)"
        )


def parse_sysinfo(text: str) -> SysInfo:
    """Read the `key: value` lines of a `SysInfo` file."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        key, separator, value = line.partition(":")
        if separator:
            values[key.strip()] = value.strip()
    match = _GUID.match(values.get("FirewireGuid", ""))
    if match is None:
        message = "SysInfo has no usable FirewireGuid"
        raise FormatError(message)
    return SysInfo(
        model_number=values.get("ModelNumStr", ""),
        family=values.get("ModelFamily", ""),
        generation=values.get("Generation", ""),
        capacity=values.get("Capacity", ""),
        guid=bytes.fromhex(match.group(1)),
    )
