#!/usr/bin/env python3
"""Regenerate audit/SHA256SUMS over every delivered file.

The host live audit copies the package without version control
metadata, including .gitignore.  That file is therefore not part
of the delivered package and must never be sealed here, or the
manifest check fails on a file the host copy cannot contain.
"""
import hashlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANIFEST = os.path.join(ROOT, "audit", "SHA256SUMS")


def main():
    entries = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in (".git", "__pycache__", ".ruff_cache"))
        for name in sorted(filenames):
            if name.endswith(".pyc"):
                continue
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, ROOT)
            if rel in (os.path.join("audit", "SHA256SUMS"),
                       ".gitignore"):
                continue
            with open(path, "rb") as fh:
                digest = hashlib.sha256(fh.read()).hexdigest()
            entries.append("%s  %s" % (digest, rel))
    entries.sort(key=lambda line: line.split("  ", 1)[1])
    with open(MANIFEST, "w", encoding="utf-8") as fh:
        fh.write("\n".join(entries) + "\n")
    print("manifest: %d files sealed" % len(entries))
    return 0


if __name__ == "__main__":
    sys.exit(main())
