# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# ruff: noqa: INP001  (a build-time script copied into a stage of the Dockerfile, not a package)
"""What the web page needs to sync an iPod in the browser: Pyodide and our own sync code.

    python ipod_web.py OUT PACKAGE_DIR

Downloads the pinned `pyodide-core` release (checked against its SHA-256), keeps only the files
a browser loads, and zips PACKAGE_DIR (`ipod/src/ultimatetunes_ipod`) next to them. Used by
server/Dockerfile, and by hand to try the page without an image (set UT_IPOD_WEB_DIR to OUT).
Pyodide is MPL-2.0: https://github.com/pyodide/pyodide (the release named here is its source).
"""

import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from fetch import fetch

PYODIDE_VERSION = "314.0.8"
PYODIDE_SHA256 = "ff3e5f9d9bc8e98ff30b99515535fc24d375994f47a978c61975d653e162ca37"
URL = (
    "https://github.com/pyodide/pyodide/releases/download/"
    f"{PYODIDE_VERSION}/pyodide-core-{PYODIDE_VERSION}.tar.bz2"
)
KEEP = (
    "pyodide.mjs",
    "pyodide.asm.mjs",
    "pyodide.asm.wasm",
    "python_stdlib.zip",
    "pyodide-lock.json",
)
PACKAGE_ZIP = "ultimatetunes_ipod.zip"
_EPOCH = (1980, 1, 1, 0, 0, 0)


def pack(package: Path, dest: Path) -> None:
    """The package's sources in a zip that is the same for the same sources."""
    sources = sorted(package.rglob("*.py"))
    if not sources:
        raise SystemExit(f"no Python sources in {package}")
    with zipfile.ZipFile(dest, "w") as out:
        for path in sources:
            name = (Path(package.name) / path.relative_to(package)).as_posix()
            out.writestr(zipfile.ZipInfo(name, _EPOCH), path.read_bytes())


def unpack(archive: Path, out: Path) -> None:
    with tarfile.open(archive, "r:bz2") as tar:
        for name in KEEP:
            member = tar.extractfile(f"pyodide/{name}")
            if member is None:
                raise SystemExit(f"{name} is not in {archive.name}")
            (out / name).write_bytes(member.read())


def main(argv: list[str]) -> None:
    out, package = Path(argv[1]), Path(argv[2])
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as work:
        archive = Path(work) / "pyodide-core.tar.bz2"
        sys.stdout.write(fetch(URL, archive, PYODIDE_SHA256))
        unpack(archive, out)
    pack(package, out / PACKAGE_ZIP)
    (out / "PYODIDE.txt").write_text(
        f"Pyodide {PYODIDE_VERSION}, Mozilla Public License 2.0, unmodified.\n"
        f"Source: https://github.com/pyodide/pyodide/tree/{PYODIDE_VERSION}\n"
    )


if __name__ == "__main__":
    main(sys.argv)
