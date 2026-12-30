"""Compare two offline copies of a stopped scraper output directory."""

import argparse
import os
from pathlib import Path

from rehearsal import archive_hash


def inventory(root):
    files = {}

    def fail(error):
        raise error

    for directory, dirs, names in os.walk(root, onerror=fail):
        for name in dirs + names:
            path = Path(directory) / name
            if path.is_symlink() or os.path.isjunction(path):
                raise ValueError("Review linked files separately")
            if name not in dirs:
                if not path.is_file():
                    raise ValueError("Unexpected file type")
                files[path.relative_to(root)] = (
                    path.stat().st_size,
                    archive_hash(path),
                )
    if not files:
        raise ValueError("Empty or missing scraper directory")
    return files


def compare(source, copy):
    if source.samefile(copy):
        raise ValueError("Provide a separate copy")
    before, after = inventory(source), inventory(copy)
    changed = sum(before.get(p) != after.get(p) for p in before.keys() | after.keys())
    if changed:
        raise ValueError(f"{changed} files missing, extra or changed")
    print(len(before), "files verified,", sum(n for n, _ in before.values()), "bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("copy", type=Path)
    args = parser.parse_args()
    compare(args.source, args.copy)
