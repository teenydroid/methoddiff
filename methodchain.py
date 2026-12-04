#!/usr/bin/env python3
"""Verify the hash chain on ordered methoddiff count records.

This detects edits relative to a preserved chain head. It is not a trusted
clock: a writer who still controls every record can rewrite the whole chain.
"""

import argparse
import hashlib
import json
import sys

GENESIS = "0" * 64


def fail(message):
    print(f"methodchain: {message}", file=sys.stderr)
    sys.exit(2)


def canonical(record):
    body = {key: value for key, value in record.items()
            if key not in ("record_hash", "previous_hash")}
    return json.dumps(body, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def digest(record, previous):
    return hashlib.sha256(previous.encode("ascii") + b"\n"
                          + canonical(record)).hexdigest()


def load(path):
    try:
        with open(path, encoding="utf-8") as handle:
            record = json.load(handle)
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        fail(f"{path}: cannot load: {error}")
    if not isinstance(record, dict):
        fail(f"{path}: record must be a JSON object")
    if not isinstance(record.get("number"), int) or isinstance(record["number"], bool):
        fail(f"{path}: number must be an integer")
    if not isinstance(record.get("method"), dict):
        fail(f"{path}: method must be an object")
    for field in ("record_hash", "previous_hash"):
        value = record.get(field)
        if (not isinstance(value, str) or len(value) != 64
                or any(c not in "0123456789abcdef" for c in value)):
            fail(f"{path}: {field} must be 64 lowercase hexadecimal characters")
    return record


def verify(records):
    expected_previous = GENESIS
    rows = []
    for position, (path, record) in enumerate(records, 1):
        try:
            expected_hash = digest(record, record["previous_hash"])
        except UnicodeError as error:
            fail(f"{path}: cannot encode record: {error}")
        linked = record["previous_hash"] == expected_previous
        intact = record["record_hash"] == expected_hash
        rows.append({"position": position, "file": path,
                     "previous_hash_matches": linked,
                     "record_hash_matches": intact})
        if not linked or not intact:
            return False, rows
        expected_previous = expected_hash
    return True, rows


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="methodchain",
        description="Verify an ordered chain of hashed methoddiff records.")
    parser.add_argument("files", nargs="+", help="records in chain order")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    records = [(path, load(path)) for path in args.files]
    ok, rows = verify(records)
    result = {"chain_valid": ok, "records_checked": len(rows),
              "head": (records[-1][1]["record_hash"] if ok else None),
              "records": rows,
              "time_proof": False,
              "limit": "a preserved later head detects earlier edits; a fully "
                       "rewritten chain needs an external anchor"}
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        for row in rows:
            state = "ok" if all((row["previous_hash_matches"],
                                 row["record_hash_matches"])) else "BROKEN"
            print(f"{row['position']}: {state} {row['file']}")
        print(f"verdict: {'CHAIN VALID' if ok else 'CHAIN BROKEN'}")
        if ok:
            print(f"head: {result['head']}")
        else:
            print("head: unavailable; only a valid chain has a verified head")
        print("limit: this is not a trusted timestamp; preserve the head "
              "somewhere the writer cannot rewrite")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
