#!/usr/bin/env python3
"""Reject an unintended IDF checkout; allow explicit, recorded local experiments."""
import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]

def versions():
    values = {}
    for line in (ROOT / "configs/build-versions.mk").read_text().splitlines():
        if line and not line.startswith("#"):
            key, value = line.replace(":=", "=").replace("?=", "=").split("=", 1)
            values[key.strip()] = value.strip()
    return values

def s31_submodules():
    path = ROOT / "configs/esp-idf-s31-submodules.txt"
    return [
        line.strip()
        for line in path.read_text().splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]

def verify_submodules(idf_path, allow_unpinned, parser):
    required = s31_submodules()
    status_out = subprocess.check_output(
        ["git", "-C", str(idf_path), "submodule", "status", "--recursive", "--", *required],
        text=True,
    )
    bad = []
    seen = set()
    for line in status_out.splitlines():
        if not line:
            continue
        state = line[0]
        parts = line[1:].split()
        if len(parts) < 2:
            continue
        sha, sub_path = parts[0], parts[1]
        seen.add(sub_path)
        if state != " ":
            bad.append(f"{sub_path} (state='{state}', sha={sha})")
    missing = [s for s in required if s not in seen]
    for s in missing:
        bad.append(f"{s} (missing from git submodule status)")
    if bad:
        message = "ESP-IDF S31 submodule mismatch: " + "; ".join(bad)
        if not allow_unpinned:
            parser.exit(1, message + "; run targeted submodule update or set S31_ALLOW_UNPINNED=1\n")
        print("WARNING: " + message, file=sys.stderr)
    print(f"IDF S31 submodules verified: {len(required) - len(bad)}/{len(required)}")

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--idf", type=Path, required=True)
    p.add_argument("--allow-unpinned", action="store_true")
    a = p.parse_args()
    actual = subprocess.check_output(["git", "-C", str(a.idf), "rev-parse", "HEAD"], text=True).strip()
    expected = versions()["ESP_IDF_REF"]
    if actual != expected:
        message = f"IDF revision {actual} differs from pinned {expected}"
        if not a.allow_unpinned:
            p.exit(1, message + "; select the pinned checkout or explicitly set S31_ALLOW_UNPINNED=1\n")
        print("WARNING: " + message, file=sys.stderr)
    print("IDF revision: " + actual)
    verify_submodules(a.idf, a.allow_unpinned, p)

if __name__ == "__main__":
    main()
