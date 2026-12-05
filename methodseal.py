#!/usr/bin/env python3
"""Append a count record to a methoddiff hash chain.

The output directory is the record store. Hashing proves consistency with a
preserved head, not when a record was written or who wrote it.
"""

import argparse
import json
import os
import sys
from pathlib import Path

from methodchain import GENESIS, digest, load


def record_name(number):
    # Keep lexical and numeric order equal even after six-digit records.
    return f"{number:019d}.json"


def next_record(directory):
    previous_hash = GENESIS
    number = 1
    while True:
        path = directory / record_name(number)
        if not path.exists():
            break
        previous = load(str(path))
        if previous["previous_hash"] != previous_hash:
            raise ValueError(f"{path}: previous_hash does not match the preceding record")
        actual = digest(previous, previous_hash)
        if actual != previous["record_hash"]:
            raise ValueError(f"{path}: record_hash does not match its contents")
        previous_hash = actual
        number += 1
    expected = {record_name(n) for n in range(1, number)}
    unexpected = sorted(path.name for path in directory.glob("*.json")
                        if path.name not in expected)
    if unexpected:
        raise ValueError(f"{directory / unexpected[0]}: expected contiguous numbered record {record_name(number)}")
    return previous_hash, number


def fsync_directory(directory):
    """Make a created or removed directory entry durable before acknowledging it."""
    descriptor = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def ensure_directory(directory):
    """Create the record store and sync its parent when it is new."""
    if directory.exists():
        return
    directory.mkdir(parents=True, exist_ok=True)
    fsync_directory(directory.parent)


def publish(record, destination):
    """Publish a complete record without replacing a concurrent writer's head."""
    temporary = destination.with_name(f".{destination.name}.{os.getpid()}.tmp")
    linked = False
    try:
        with temporary.open("x", encoding="utf-8") as handle:
            json.dump(record, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        # link() fails if destination exists, so publication is atomic and exclusive.
        os.link(temporary, destination)
        linked = True
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
    if linked:
        fsync_directory(destination.parent)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", help="count record to append, or - for stdin")
    parser.add_argument("directory", type=Path, help="directory of numbered JSON records")
    args = parser.parse_args()
    try:
        if args.record == "-":
            record = json.load(sys.stdin)
        else:
            with open(args.record, encoding="utf-8") as handle:
                record = json.load(handle)
        if not isinstance(record, dict):
            raise ValueError("record must be a JSON object")
        if "record_hash" in record or "previous_hash" in record:
            raise ValueError("input must not contain chain hash fields")
        if isinstance(record.get("number"), bool) or not isinstance(record.get("number"), int):
            raise ValueError("number must be an integer")
        if not isinstance(record.get("method"), dict):
            raise ValueError("method must be an object")
        ensure_directory(args.directory)
        previous_hash, number = next_record(args.directory)
        record["previous_hash"] = previous_hash
        record["record_hash"] = digest(record, previous_hash)
        destination = args.directory / record_name(number)
        publish(record, destination)
        print(json.dumps({"ok": True, "record": str(destination),
                          "head": record["record_hash"]}, sort_keys=True))
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        print(f"methodseal: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
