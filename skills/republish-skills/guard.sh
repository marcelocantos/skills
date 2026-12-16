#!/bin/sh
# Refuse a publish whose tree contains vendor material.
# Exits 1 before any push when a directory named synced is present, or when
# a licence file reserves all rights to someone other than the owner.
set -eu
if [ "$#" -ne 1 ] || [ ! -d "$1" ]; then
  echo "publish guard: usage: guard.sh <tree>" >&2
  exit 2
fi
exec python3 - "$1" << 'PY'
import os
import subprocess
import sys

root = os.path.abspath(sys.argv[1])

GRANTS = (
    "permission is hereby granted",
    "apache license, version 2.0",
    "licensed under the apache license",
    "redistribution and use in source and binary forms, with or without",
    "gnu general public license",
    "mozilla public license, version",
)
LICENCE_NAMES = {
    "license", "license.txt", "license.md", "license.rst",
    "licence", "licence.txt", "licence.md", "licence.rst",
    "copying", "copying.txt", "copying.md",
}


def foreign_reservation(text):
    """Why this licence reserves all rights to someone else, or None."""
    low = text.lower()
    owner = ("marcelo cantos" in low) or ("marcelocantos" in low)
    has_grant = any(phrase in low for phrase in GRANTS)
    retains = "retains all right, title, and interest" in low
    prohibits = "users may not" in low and "distribut" in low
    reserves = "all rights reserved" in low or retains
    owner_retains = (
        "marcelo cantos retains all right, title, and interest" in low
        or "marcelocantos retains all right, title, and interest" in low
    )
    if retains and not owner_retains:
        return "retains all right, title, and interest for someone other than the owner"
    if has_grant and not prohibits:
        return None
    if prohibits and not owner:
        return "forbids distribution and the owner is not the rights holder"
    if reserves and not has_grant and not owner:
        return "all rights reserved to someone other than the owner"
    return None


def tracked_paths():
    if not os.path.exists(os.path.join(root, ".git")):
        return []
    result = subprocess.run(
        ["git", "-C", root, "ls-files", "-z"],
        check=False,
        capture_output=True,
    )
    if result.returncode != 0:
        return []
    return [p.decode() for p in result.stdout.split(b"\0") if p]


problems = []
seen = set()


def add(kind, path):
    key = (kind, path)
    if key not in seen:
        seen.add(key)
        problems.append(key)


for path in tracked_paths():
    parts = path.split("/")
    if "synced" in parts:
        add("directory named synced", path)

for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
    if os.path.basename(dirpath) == ".git":
        dirnames[:] = []
        continue
    if ".git" in dirnames:
        dirnames.remove(".git")
    for name in list(dirnames):
        if name == "synced":
            add("directory named synced", os.path.join(dirpath, name))
            dirnames.remove(name)
    for name in filenames:
        if name.lower() not in LICENCE_NAMES:
            continue
        full = os.path.join(dirpath, name)
        try:
            with open(full, errors="replace") as handle:
                text = handle.read()
        except OSError as err:
            add("unreadable licence file (%s)" % err.strerror, full)
            continue
        why = foreign_reservation(text)
        if why:
            add(why, full)

if problems:
    print("REFUSING PUBLISH: vendor material is in the tree and will not be pushed.", file=sys.stderr)
    for why, path in problems:
        print("  %s: %s" % (path, why), file=sys.stderr)
    sys.exit(1)

print("publish guard: ok")
PY
