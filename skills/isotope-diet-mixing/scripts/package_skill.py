#!/usr/bin/env python3
"""Zip the skill folder for upload to claude.ai (Settings → Capabilities → Skills).

    python package_skill.py            # writes <repo>/dist/isotope-diet-mixing.zip

The archive holds one top-level folder, isotope-diet-mixing/, with SKILL.md at
its root. Caches are left out; the built browser app and its sources are included.
"""

import os
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
REPO = os.path.dirname(os.path.dirname(SKILL))
SKIP_DIRS = {"__pycache__"}


def package(out=None):
    out = out or os.path.join(REPO, "dist", "isotope-diet-mixing.zip")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for root, dirs, files in os.walk(SKILL):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for f in sorted(files):
                if f.endswith((".pyc", ".pyo")):
                    continue
                path = os.path.join(root, f)
                z.write(path, os.path.join("isotope-diet-mixing", os.path.relpath(path, SKILL)))
    return out


if __name__ == "__main__":
    print(package(sys.argv[1] if len(sys.argv) > 1 else None))
