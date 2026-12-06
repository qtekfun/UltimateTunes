# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Regenerate `tests/data/hashab_vectors.json` with the upstream C code of dstaley/hashab.

usage: gen_hashab_vectors.py <upstream checkout>/src <output file>

Needs a C compiler (`cc`). The inputs are synthetic: seeded random bytes plus a few edge cases
and a made-up GUID. No real device data is used or written.
"""

import json
import random
import shutil
import subprocess  # nosec B404 - fixed argument lists only, no shell
import sys
import tempfile
from pathlib import Path

DRIVER = r"""
#include <stdint.h>
#include <stdio.h>
#include "calcHashAB.h"
static void unhex(const char *s, uint8_t *o, int n) {
  for (int i = 0; i < n; i++) { unsigned v; sscanf(s + 2 * i, "%2x", &v); o[i] = (uint8_t)v; }
}
int main(void) {
  char a[64], b[32], c[64];
  while (scanf("%63s %31s %63s", a, b, c) == 3) {
    uint8_t s[20], g[8], r[23], t[57];
    unhex(a, s, 20); unhex(b, g, 8); unhex(c, r, 23);
    calcHashAB(t, s, g, r);
    for (int i = 0; i < 57; i++) printf("%02x", t[i]);
    printf("\n");
  }
  return 0;
}
"""
SOURCES = ("calcHashAB", "edonr", "cipher", "cipher_tables", "expand", "hash", "reduce")
COUNT = 60


def cases() -> list[tuple[bytes, bytes, bytes]]:
    rng = random.Random(53)  # noqa: S311 - synthetic test data, not a secret  # nosec B311 - synthetic test data, not a secret
    edge = [
        (bytes(20), bytes(8), bytes(23)),
        (b"\xff" * 20, b"\xff" * 8, b"\xff" * 23),
        (bytes(range(20)), bytes(range(8)), bytes(range(23))),
    ]
    return edge + [
        (rng.randbytes(20), rng.randbytes(8), rng.randbytes(23))  # synthetic test data
        for _ in range(COUNT - len(edge))
    ]


def main() -> None:
    source, target = Path(sys.argv[1]), Path(sys.argv[2])
    compiler = shutil.which("cc")
    if compiler is None:
        message = "a C compiler (cc) is needed"
        raise SystemExit(message)
    with tempfile.TemporaryDirectory() as tmp:
        driver, binary = Path(tmp) / "driver.c", Path(tmp) / "driver"
        driver.write_text(DRIVER, encoding="utf-8")
        files = [str(source / f"{name}.c") for name in SOURCES]
        subprocess.run(  # nosec B603 - fixed argument list: the compiler, and files named by the caller
            [
                compiler,
                "-std=c11",
                "-fwrapv",
                "-O1",
                f"-I{source}",
                "-o",
                str(binary),
                str(driver),
                *files,
            ],
            check=True,
        )
        data = cases()
        stdin = "".join(f"{s.hex()} {g.hex()} {r.hex()}\n" for s, g, r in data)
        result = subprocess.run(  # nosec B603 - runs the binary this script just built, with no arguments
            [str(binary)], input=stdin, capture_output=True, text=True, check=True
        )
    signatures = result.stdout.split()
    vectors = [
        {"sha1": s.hex(), "guid": g.hex(), "random": r.hex(), "signature": sig}
        for (s, g, r), sig in zip(data, signatures, strict=True)
    ]
    target.write_text(json.dumps(vectors, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
