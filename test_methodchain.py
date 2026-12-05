#!/usr/bin/env python3
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "methodchain.py")


def run(paths):
    return subprocess.run([sys.executable, TOOL, "--json", *paths],
                          capture_output=True, text=True, timeout=30)


def make(path, number, previous):
    record = {"number": number, "what": "rows",
              "method": {"filter": "none"}, "blind_spots": [],
              "previous_hash": previous}
    unsigned = {key: value for key, value in record.items()
                if key not in ("record_hash", "previous_hash")}
    body = json.dumps(unsigned, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode()
    record["record_hash"] = hashlib.sha256(
        previous.encode("ascii") + b"\n" + body).hexdigest()
    Path(path).write_text(json.dumps(record, indent=2), encoding="utf-8")
    return record


def main():
    checks = 0
    with tempfile.TemporaryDirectory() as folder:
        root = os.path.join(folder)
        a = os.path.join(root, "a.json")
        b = os.path.join(root, "b.json")
        first = make(a, 10, "0" * 64)
        second = make(b, 11, first["record_hash"])
        result = run([a, b])
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout)["chain_valid"] is True
        assert json.loads(result.stdout)["head"] == second["record_hash"]
        checks += 1

        changed = json.loads(Path(a).read_text())
        changed["method"]["filter"] = "chosen after the result"
        Path(a).write_text(json.dumps(changed))
        result = run([a, b])
        assert result.returncode == 1, result.stdout
        rows = json.loads(result.stdout)["records"]
        assert rows[0]["record_hash_matches"] is False
        assert len(rows) == 1
        assert json.loads(result.stdout)["head"] is None
        checks += 1

        make(a, 10, "0" * 64)
        result = run([b, a])
        assert result.returncode == 1
        assert json.loads(result.stdout)["records"][0]["previous_hash_matches"] is False
        checks += 1

        broken = json.loads(Path(b).read_text())
        broken["record_hash"] = second["record_hash"].upper()
        Path(b).write_text(json.dumps(broken))
        result = run([a, b])
        assert result.returncode == 2
        assert "lowercase hexadecimal" in result.stderr
        checks += 1

        make(a, 10, "0" * 64)
        make(b, 11, first["record_hash"])
        relinked = json.loads(Path(b).read_text())
        relinked["previous_hash"] = "1" * 64
        Path(b).write_text(json.dumps(relinked))
        result = run([a, b])
        assert result.returncode == 1
        row = json.loads(result.stdout)["records"][1]
        assert row["previous_hash_matches"] is False
        assert row["record_hash_matches"] is False
        checks += 1

        for field, value in (("number", None), ("method", None),
                             ("number", True), ("method", [])):
            make(a, 10, "0" * 64)
            malformed = json.loads(Path(a).read_text())
            if value is None:
                del malformed[field]
            else:
                malformed[field] = value
            Path(a).write_text(json.dumps(malformed))
            result = run([a])
            assert result.returncode == 2, (field, value, result.stderr)
            assert "Traceback" not in result.stderr
            checks += 1

        Path(a).write_bytes(b'{"number": 1, "method": {}, "previous_hash": "'
                            + b'0' * 64 + b'", "record_hash": "' + b'0' * 64
                            + b'", "what": "\xff"}')
        result = run([a])
        assert result.returncode == 2
        assert "Traceback" not in result.stderr
        checks += 1

        surrogate = json.loads(Path(b).read_text())
        surrogate["what"] = "\ud800"
        Path(a).write_text(json.dumps(surrogate))
        result = run([a])
        assert result.returncode == 2
        assert "Traceback" not in result.stderr
        checks += 1

    print(f"{checks} passed, 0 failed")


if __name__ == "__main__":
    main()
