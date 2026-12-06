# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""`python -m ultimatetunes_ipod`."""

import os
import sys

from ultimatetunes_ipod.cli import main

if __name__ == "__main__":  # pragma: no cover - the entry point, tested through `main`
    sys.exit(main(sys.argv[1:], os.environ))
