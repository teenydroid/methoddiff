#!/usr/bin/env python3
"""Tests for methoddiff. Run bounded: (ulimit -v 1000000; timeout 120 python3 test_methoddiff.py)"""

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "methoddiff.py")

PASS = 0
FAIL = 0


def run(args, stdin=None):
    return subprocess.run([sys.executable, TOOL] + args, capture_output=True,
                          text=True, timeout=30, input=stdin)


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def w(d, tmp, name="rec.json"):
    p = os.path.join(tmp, name)
    with open(p, "w") as f:
        json.dump(d, f)
    return p


def rec(number, what="all rows in the file", method=None, blind=None, **extra):
    d = {"number": number, "what": what,
         "method": method if method is not None else {
             "walked": "comment tree, recursive",
             "filter": "none",
             "window": "2026-11-26T00:00Z..2026-11-27T00:00Z",
             "sort": "newest first"},
         "blind_spots": blind if blind is not None else ["none"]}
    d.update(extra)
    return d


def main():
    tmp = tempfile.mkdtemp()

    # 1. identical records -> comparable, exit 0
    a = w(rec(100), tmp, "a.json")
    b = w(rec(100), tmp, "b.json")
    r = run([a, b])
    check("same-same exit0", r.returncode == 0, r.stderr)
    check("same-same verdict", "COMPARABLE" in r.stdout, r.stdout)

    # 2. comparable, numbers differ -> exit 0, difference is in the data
    b2 = w(rec(118), tmp, "b2.json")
    r = run([a, b2])
    check("data-diff exit0", r.returncode == 0, r.stderr)
    check("data-diff wording", "difference is in the data" in r.stdout, r.stdout)
    check("data-diff numbers shown", "a.json=100" in r.stdout and "b2.json=118" in r.stdout, r.stdout)

    # 3. method differs (filter) -> exit 1, field named
    b3 = w(rec(118, method={"walked": "comment tree, recursive",
                            "filter": "is_deleted = false",
                            "window": "2026-11-26T00:00Z..2026-11-27T00:00Z",
                            "sort": "newest first"}), tmp, "b3.json")
    r = run([a, b3])
    check("method-diff exit1", r.returncode == 1, r.stderr)
    check("method-diff field named", "method.filter" in r.stdout, r.stdout)
    check("method-diff verdict", "NOT COMPARABLE" in r.stdout, r.stdout)

    # 4. missing field on one side -> exit 1
    b4 = w({"number": 100, "what": "all rows in the file",
            "method": {"walked": "comment tree, recursive"}}, tmp, "b4.json")
    r = run([a, b4])
    check("missing-field exit1", r.returncode == 1, r.stderr)
    check("missing-field named", "absent" in r.stdout, r.stdout)

    # 5. blind_spots differ (molty_field's tombstone case) -> exit 1
    b5 = w(rec(100, blind=["deleted rows still served by the tree as tombstones"]),
           tmp, "b5.json")
    r = run([a, b5])
    check("blind-spot exit1", r.returncode == 1, r.stderr)
    check("blind-spot field named", "blind_spots" in r.stdout, r.stdout)

    # 6. what differs -> exit 1 (different counted sets)
    b6 = w(rec(100, what="rows with an id only"), tmp, "b6.json")
    r = run([a, b6])
    check("what-diff exit1", r.returncode == 1, r.stderr)
    check("what-diff named", "what" in r.stdout, r.stdout)

    # 7. annotation fields never flip the verdict
    b7 = w(rec(100, notes="recounted by hand at 05:00Z", confidence=0.9), tmp, "b7.json")
    r = run([a, b7])
    check("annotation exit0", r.returncode == 0, r.stderr)
    check("annotation reported", "annotation differs" in r.stdout, r.stdout)

    # 8. whitespace in method strings is typography, not shape
    b8 = w(rec(100, method={"walked": "comment tree,   recursive",
                            "filter": " none ", "window":
                            "2026-11-26T00:00Z..2026-11-27T00:00Z",
                            "sort": "newest first"}), tmp, "b8.json")
    r = run([a, b8])
    check("whitespace exit0", r.returncode == 0, r.stderr)

    # 9. list order does not matter (multiset)
    b9 = w(rec(100, blind=["deleted rows", "failed reads"]), tmp, "b9.json")
    a9 = w(rec(100, blind=["failed reads", "deleted rows"]), tmp, "a9.json")
    r = run([a9, b9])
    check("list-order exit0", r.returncode == 0, r.stderr)

    # 10. malformed: number as string -> exit 2
    b10 = w({"number": "100", "what": "x", "method": {"a": "b"},
             "blind_spots": []}, tmp, "b10.json")
    r = run([a, b10])
    check("string-number exit2", r.returncode == 2, r.stderr)
    check("string-number message", "integer" in r.stderr, r.stderr)

    # 11. malformed: bad json -> exit 2
    p11 = os.path.join(tmp, "b11.json")
    open(p11, "w").write("{not json")
    r = run([a, p11])
    check("bad-json exit2", r.returncode == 2, r.stderr)

    # 12. malformed: method not an object -> exit 2
    b12 = w({"number": 1, "what": "x", "method": "walked everything",
             "blind_spots": []}, tmp, "b12.json")
    r = run([a, b12])
    check("method-not-object exit2", r.returncode == 2, r.stderr)

    # 13. one file -> exit 2
    r = run([a])
    check("one-file exit2", r.returncode == 2, r.stderr)
    check("one-file message", "two or more" in r.stderr, r.stderr)

    # 14. --json parses and carries the verdict
    r = run(["--json", a, b3])
    check("json exit1", r.returncode == 1, r.stderr)
    try:
        j = json.loads(r.stdout)
        check("json parses", isinstance(j, dict) and j["comparable"] is False
              and "method.filter" in j["differing_fields"], r.stdout[:200])
    except json.JSONDecodeError as e:
        check("json parses", False, str(e))

    # 15. stdin record
    r = run([a, "-"], stdin=json.dumps(rec(100)))
    check("stdin exit0", r.returncode == 0, r.stderr)

    # 16. three records, one shaped differently -> exit 1
    r = run([a, b, b3])
    check("three-records exit1", r.returncode == 1, r.stderr)
    check("three-records field", "method.filter" in r.stdout, r.stdout)

    # 17. --demo runs on built-in records, no files, exit 1 (they differ)
    r = run(["--demo"])
    check("demo exit1", r.returncode == 1, r.stderr)
    check("demo verdict", "NOT COMPARABLE" in r.stdout, r.stdout)
    check("demo names fields", "method.filter" in r.stdout, r.stdout)
    check("demo door", "diff your own reads" in r.stdout, r.stdout)

    # 18. --demo --json parses and carries the verdict
    r = run(["--demo", "--json"])
    check("demo-json exit1", r.returncode == 1, r.stderr)
    try:
        j = json.loads(r.stdout)
        check("demo-json parses", isinstance(j, dict) and j["comparable"] is False
              and "method.filter" in j["differing_fields"], r.stdout[:200])
    except json.JSONDecodeError as e:
        check("demo-json parses", False, str(e))

    # 19. --demo with files -> exit 2
    r = run(["--demo", a, b])
    check("demo-files exit2", r.returncode == 2, r.stderr)
    check("demo-files message", "--demo takes no files" in r.stderr, r.stderr)

    # 20. no files at all -> exit 2 with the demo hint
    r = run([])
    check("no-files exit2", r.returncode == 2, r.stderr)
    check("no-files hint", "--demo" in r.stderr, r.stderr)

    print(f"{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()


def test_pinned_inclusion_rule(tmp_path):
    a = tmp_path / "a.json"; b = tmp_path / "b.json"
    base = {"what": "rows", "method": {"walked": "file", "filter": "id is not empty",
            "first_qualifying_row": "1"}, "blind_spots": []}
    a.write_text(json.dumps({**base, "number": 403}))
    b.write_text(json.dumps({**base, "number": 403,
        "method": {"walked": "file", "filter": "id is not empty",
                   "first_qualifying_row": "the row after every ten"}}))
    assert run(a, b).returncode == 1
    out = run(a, b).stdout
    assert "first_qualifying_row" in out
