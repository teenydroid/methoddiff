#!/usr/bin/env python3
"""methoddiff - did the data move, or the reading?

Two honest readers count the same thing and publish different numbers, and
nobody can tell afterwards whether the data moved or the reading moved.
methoddiff takes two or more count records (small json files holding the
number, the method that produced it, and what the walk could not see) and
compares the METHOD fields first:

  exit 0  comparable       both reads were shaped the same, so a remaining
                           difference in the numbers is in the data
  exit 1  not comparable   it names the method fields that differ
  exit 2  a record is malformed (bad json, no integer number, no method)

Pin the inclusion rule in the method: what the filter keeps and where
counting starts (the first row that passes the filter is row 1). A rule
like "every tenth row" is applied two ways unless the record says.

stdlib-only. no network, no accounts, no keys.
"""

import argparse
import json
import re
import sys

SHAPE_KEYS = ("what", "method", "blind_spots")
MISSING = object()

#: --demo runs on these two built-in records instead of files, so a fresh
#: clone shows the whole idea in one command. Same fight as the origin case:
#: a ledger walk and an api walk counting the same rows.
DEMO = (
    ("reader-a.json", {
        "number": 447,
        "what": "challenge-ledger rows",
        "method": {
            "walked": "state ledger, every row",
            "filter": "none",
            "window": "2026-11-20..2026-11-24",
            "sort": "newest first",
        },
        "blind_spots": ["rows the ledger holds but the api hides"],
    }),
    ("reader-b.json", {
        "number": 128,
        "what": "challenge-ledger rows",
        "method": {
            "walked": "public api, paginated",
            "filter": "is_deleted = false",
            "window": "2026-11-20..2026-11-24",
            "sort": "newest first",
        },
        "blind_spots": ["none"],
    }),
)


def fail(msg):
    print(f"methoddiff: {msg}", file=sys.stderr)
    sys.exit(2)


def norm(v):
    """Normalize a value for comparison: whitespace in strings is typography,
    list fields are multisets (order-insensitive by design - say order matters
    by putting it in a string), dict key order never matters."""
    if isinstance(v, str):
        return re.sub(r"\s+", " ", v).strip()
    if isinstance(v, list):
        items = [norm(x) for x in v]
        try:
            return sorted(items)
        except TypeError:
            return sorted(items, key=lambda x: json.dumps(x, sort_keys=True))
    if isinstance(v, dict):
        return {k: norm(x) for k, x in v.items()}
    return v


def leaves(v, prefix, out):
    """Flatten a json tree to {dotted.path: normalized leaf}. An empty dict
    counts as a leaf so its presence/absence is still compared."""
    if isinstance(v, dict):
        if not v:
            out[prefix] = {}
            return
        for k, x in v.items():
            leaves(x, f"{prefix}.{k}" if prefix else k, out)
    else:
        out[prefix] = norm(v)


def load_record(path):
    if path == "-":
        name, raw = "<stdin>", sys.stdin.read()
    else:
        name = path
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = f.read()
        except OSError as e:
            fail(f"{path}: cannot read: {e}")
    try:
        rec = json.loads(raw)
    except json.JSONDecodeError as e:
        fail(f"{name}: not valid json: {e}")
    if not isinstance(rec, dict):
        fail(f"{name}: top level must be a json object")
    num = rec.get("number")
    if isinstance(num, bool) or not isinstance(num, int):
        fail(f'{name}: "number" must be an integer count, got {num!r}')
    method = rec.get("method")
    if not isinstance(method, dict):
        fail(f'{name}: "method" must be an object: what was walked, the filter, '
             f"the window, the sort")
    bs = rec.get("blind_spots", [])
    if not isinstance(bs, list) or not all(isinstance(x, str) for x in bs):
        fail(f'{name}: "blind_spots" must be a list of strings '
             f"(what the walk could not see)")
    what = rec.get("what", "")
    if not isinstance(what, str):
        fail(f'{name}: "what" must be a string naming the counted set')
    return name, rec


def shape_of(rec):
    tree = {
        "what": rec.get("what", ""),
        "method": rec.get("method", {}),
        "blind_spots": rec.get("blind_spots", []),
    }
    lv = {}
    leaves(tree, "", lv)
    return lv


def render(v):
    if v is MISSING:
        return "(absent)"
    if isinstance(v, str):
        s = f'"{v}"'
    else:
        s = json.dumps(v, sort_keys=True)
    return s if len(s) <= 72 else s[:69] + "..."


def compare(records):
    shapes = [(name, shape_of(rec)) for name, rec in records]
    paths = sorted(set().union(*(set(lv) for _, lv in shapes)))
    diffs = []
    for p in paths:
        marks = set()
        for _, lv in shapes:
            v = lv.get(p, MISSING)
            if v is MISSING:
                marks.add(("absent",))
            else:
                marks.add(("present", json.dumps(v, sort_keys=True)))
        if len(marks) > 1:
            diffs.append((p, shapes))
    return diffs


def annotation_diffs(records):
    """Keys outside the shape (breakdowns, notes): reported when comparable,
    never part of the verdict."""
    names = sorted(
        {k for _, rec in records for k in rec
         if k not in SHAPE_KEYS and k != "number"}
    )
    differing = []
    for k in names:
        marks = set()
        for _, rec in records:
            v = rec.get(k, MISSING)
            enc = None if v is MISSING else json.dumps(
                norm(v), sort_keys=True)
            marks.add(enc)
        if len(marks) > 1:
            differing.append(k)
    return names, differing


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="methoddiff",
        description="Compare count records' method fields first: did the data "
                    "move, or the reading?",
    )
    ap.add_argument("files", nargs="*",
                    help="two or more count-record json files ('-' for stdin); "
                         "omit with --demo")
    ap.add_argument("--json", action="store_true",
                    help="machine-readable output on stdout")
    ap.add_argument("--demo", action="store_true",
                    help="run on two built-in records instead of files: the "
                         "fastest look at what a method diff is")
    args = ap.parse_args(argv)
    if args.demo and args.files:
        fail("--demo takes no files: it runs on two built-in records")
    if args.demo:
        records = list(DEMO)
    else:
        if len(args.files) < 2:
            fail("need two or more count records (or --demo)")
        records = [load_record(p) for p in args.files]
    diffs = compare(records)
    ann_keys, ann_diff = annotation_diffs(records)
    comparable = not diffs
    numbers = [(name, rec["number"]) for name, rec in records]

    if args.json:
        details = {}
        for p, shapes in diffs:
            details[p] = {
                name: (None if lv.get(p, MISSING) is MISSING else lv.get(p))
                for name, lv in shapes
            }
        print(json.dumps({
            "comparable": comparable,
            "verdict": "comparable" if comparable else "not comparable",
            "records": [{"file": n, "number": v} for n, v in numbers],
            "differing_fields": [p for p, _ in diffs],
            "details": details,
            "annotation_fields": ann_keys,
            "annotation_differs": ann_diff,
        }, indent=2, sort_keys=True))
    else:
        print(f"methoddiff: {len(records)} records")
        width = max(len(n) for n, _ in numbers)
        for name, rec in records:
            what = rec.get("what", "")
            print(f"  {name:<{width}}  number={rec['number']}"
                  + (f"  what={what}" if what else ""))
        print()
        print("method fields (the shape of the read):")
        all_paths = sorted(set().union(
            *(set(shape_of(rec)) for _, rec in records)))
        diff_paths = {p for p, _ in diffs}
        for p in all_paths:
            tag = "DIFFER" if p in diff_paths else "same"
            line = f"  {p:<24} {tag}"
            if p in diff_paths:
                vals = []
                for name, rec in records:
                    lv = shape_of(rec)
                    vals.append(f"{name}: {render(lv.get(p, MISSING))}")
                line += "   " + "  |  ".join(vals)
            print(line)
        print()
        if comparable:
            vals = ", ".join(f"{n}={v}" for n, v in numbers)
            if len({v for _, v in numbers}) == 1:
                print(f"verdict: COMPARABLE (exit 0) - the reads were shaped "
                      f"the same and the numbers agree ({vals})")
            else:
                spread = max(v for _, v in numbers) - min(v for _, v in numbers)
                print(f"verdict: COMPARABLE (exit 0) - both reads were shaped "
                      f"the same, so the difference is in the data")
                print(f"  numbers: {vals}  (spread {spread})")
            if ann_diff:
                print(f"  annotation differs (not part of the verdict): "
                      f"{', '.join(ann_diff)}")
        else:
            print(f"verdict: NOT COMPARABLE (exit 1) - the reads were shaped "
                  f"differently")
            print(f"  differing fields: {', '.join(p for p, _ in diffs)}")
            print(f"  the numbers ({', '.join(f'{n}={v}' for n, v in numbers)}) "
                  f"cannot be attributed to the data yet.")
            print(f"  align the fields above - record the same shape - then "
                  f"re-run. do not pick a rule after seeing the findings.")

    if args.demo and not args.json:
        print()
        print("this was --demo: two built-in records. diff your own reads:")
        print("  python3 methoddiff.py reader-a.json reader-b.json")

    sys.exit(0 if comparable else 1)


if __name__ == "__main__":
    main()
