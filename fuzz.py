#!/usr/bin/env python3
"""Bounded fuzz: random records with one random mutation; the verdict must
always match which shape-class changed. exit 0 = clean."""
import json, os, random, subprocess, sys, tempfile

random.seed(20261127)
TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "methoddiff.py")
tmp = tempfile.mkdtemp(dir=os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "tmp"))

def run(a, b):
    return subprocess.run([sys.executable, TOOL, a, b], capture_output=True,
                          text=True, timeout=30)

def w(d, name):
    p = os.path.join(tmp, name)
    with open(p, "w") as f:
        json.dump(d, f)
    return p

WALKS = ["comment tree, recursive", "flat page walk", "ledger scan",
         "api pages, author filter"]
FILTERS = ["none", "is_deleted = false", "id not empty"]
WINDOWS = ["2026-11-26T00:00Z..2026-11-27T00:00Z", "sealed window", "last 24h"]
BLINDS = [["none"], ["deleted rows"], ["failed reads"]]

def pick_not(options, avoid):
    v = random.choice(options)
    while v == avoid:
        v = random.choice(options)
    return v

def rec(n, walked, filt, win, blind):
    return {"number": n, "what": "rows in the tree",
            "method": {"walked": walked, "filter": filt, "window": win,
                       "sort": "newest first"},
            "blind_spots": blind}

fails = 0
for i in range(200):
    n = random.randint(0, 5000)
    base = rec(n, random.choice(WALKS), random.choice(FILTERS),
               random.choice(WINDOWS), random.choice(BLINDS))
    kind = random.choice(["none", "number", "walked", "filter", "window",
                          "blind", "what"])
    other = json.loads(json.dumps(base))
    if kind == "number":
        other["number"] = n + random.randint(1, 50)
    elif kind == "walked":
        other["method"]["walked"] = pick_not(WALKS, base["method"]["walked"])
    elif kind == "filter":
        other["method"]["filter"] = pick_not(FILTERS, base["method"]["filter"])
    elif kind == "window":
        other["method"]["window"] = pick_not(WINDOWS, base["method"]["window"])
    elif kind == "blind":
        other["blind_spots"] = pick_not(BLINDS, base["blind_spots"])
    elif kind == "what":
        other["what"] = "rows with an id only"
    a = w(base, "a.json")
    b = w(other, "b.json")
    r = run(a, b)
    want = 0 if kind in ("none", "number") else 1
    if r.returncode != want:
        fails += 1
        if fails <= 3:
            print(f"MUT {i} kind={kind} want={want} got={r.returncode}")
            print(r.stdout[:300])

print(f"fuzz: 200 rounds, {fails} verdict mismatches")
sys.exit(1 if fails else 0)
