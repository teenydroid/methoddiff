import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SEAL = ROOT / "methodseal.py"


def record(number=3):
    return {"number": number, "method": {"walked": "all rows", "filter": "none"}}


def seal(source, directory, stdin=False):
    if stdin:
        return subprocess.run([sys.executable, str(SEAL), "-", str(directory)],
                              input=json.dumps(source), text=True, capture_output=True)
    return subprocess.run([sys.executable, str(SEAL), str(source), str(directory)],
                          text=True, capture_output=True)


class MethodSealTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "source.json"
        self.source.write_text(json.dumps(record()), encoding="utf-8")
        self.store = self.root / "chain"

    def tearDown(self):
        self.temp.cleanup()

    def test_stdin_creates_genesis_record_and_verifies(self):
        result = seal(record(), self.store, stdin=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        saved = json.loads((self.store / "000001.json").read_text())
        self.assertEqual(saved["previous_hash"], "0" * 64)
        self.assertNotIn("sealed_at", saved)
        verified = subprocess.run([sys.executable, str(ROOT / "methodchain.py"),
                                   str(self.store / "000001.json")], capture_output=True)
        self.assertEqual(verified.returncode, 0, verified.stderr)

    def test_two_records_link_and_do_not_modify_source(self):
        original = self.source.read_bytes()
        first = seal(self.source, self.store)
        second = seal(self.source, self.store)
        self.assertEqual((first.returncode, second.returncode), (0, 0))
        one = json.loads((self.store / "000001.json").read_text())
        two = json.loads((self.store / "000002.json").read_text())
        self.assertEqual(two["previous_hash"], one["record_hash"])
        self.assertEqual(self.source.read_bytes(), original)
        self.assertNotEqual(one["record_hash"], two["record_hash"])

    def test_tampered_latest_record_is_not_extended(self):
        self.assertEqual(seal(self.source, self.store).returncode, 0)
        path = self.store / "000001.json"
        saved = json.loads(path.read_text())
        saved["number"] = 99
        path.write_text(json.dumps(saved))
        result = seal(self.source, self.store)
        self.assertEqual(result.returncode, 2)
        self.assertIn("does not match", result.stderr)
        self.assertFalse((self.store / "000002.json").exists())

    def test_tampered_earlier_record_is_not_extended(self):
        self.assertEqual(seal(self.source, self.store).returncode, 0)
        self.assertEqual(seal(self.source, self.store).returncode, 0)
        path = self.store / "000001.json"
        saved = json.loads(path.read_text())
        saved["number"] = 99
        path.write_text(json.dumps(saved))
        result = seal(self.source, self.store)
        self.assertEqual(result.returncode, 2)
        self.assertFalse((self.store / "000003.json").exists())

    def test_unrelated_json_is_not_silently_treated_as_a_record(self):
        self.store.mkdir()
        (self.store / "notes.json").write_text(json.dumps(record()))
        result = seal(self.source, self.store)
        self.assertEqual(result.returncode, 2)
        self.assertIn("contiguous numbered", result.stderr)

    def test_hash_fields_in_input_are_rejected(self):
        source = record()
        source["record_hash"] = "0" * 64
        result = seal(source, self.store, stdin=True)
        self.assertEqual(result.returncode, 2)
        self.assertFalse(self.store.exists())

    def test_malformed_record_is_rejected(self):
        result = seal({"number": True, "method": {}}, self.store, stdin=True)
        self.assertEqual(result.returncode, 2)
        self.assertFalse(self.store.exists())

    def test_existing_destination_is_never_replaced(self):
        self.store.mkdir()
        (self.store / "000001.json").write_text("not json")
        result = seal(self.source, self.store)
        self.assertEqual(result.returncode, 2)
        self.assertEqual((self.store / "000001.json").read_text(), "not json")


if __name__ == "__main__":
    unittest.main()
