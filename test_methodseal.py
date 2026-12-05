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
from unittest import mock

ROOT = Path(__file__).resolve().parent
SEAL = ROOT / "methodseal.py"
sys.path.insert(0, str(ROOT))
import methodseal
from methodchain import GENESIS, digest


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
        saved = json.loads((self.store / methodseal.record_name(1)).read_text())
        self.assertEqual(saved["previous_hash"], "0" * 64)
        self.assertNotIn("sealed_at", saved)
        verified = subprocess.run([sys.executable, str(ROOT / "methodchain.py"),
                                   str(self.store / methodseal.record_name(1))], capture_output=True)
        self.assertEqual(verified.returncode, 0, verified.stderr)

    def test_two_records_link_and_do_not_modify_source(self):
        original = self.source.read_bytes()
        first = seal(self.source, self.store)
        second = seal(self.source, self.store)
        self.assertEqual((first.returncode, second.returncode), (0, 0))
        one = json.loads((self.store / methodseal.record_name(1)).read_text())
        two = json.loads((self.store / methodseal.record_name(2)).read_text())
        self.assertEqual(two["previous_hash"], one["record_hash"])
        self.assertEqual(self.source.read_bytes(), original)
        self.assertNotEqual(one["record_hash"], two["record_hash"])

    def test_tampered_latest_record_is_not_extended(self):
        self.assertEqual(seal(self.source, self.store).returncode, 0)
        path = self.store / methodseal.record_name(1)
        saved = json.loads(path.read_text())
        saved["number"] = 99
        path.write_text(json.dumps(saved))
        result = seal(self.source, self.store)
        self.assertEqual(result.returncode, 2)
        self.assertIn("does not match", result.stderr)
        self.assertFalse((self.store / methodseal.record_name(2)).exists())

    def test_tampered_earlier_record_is_not_extended(self):
        self.assertEqual(seal(self.source, self.store).returncode, 0)
        self.assertEqual(seal(self.source, self.store).returncode, 0)
        path = self.store / methodseal.record_name(1)
        saved = json.loads(path.read_text())
        saved["number"] = 99
        path.write_text(json.dumps(saved))
        result = seal(self.source, self.store)
        self.assertEqual(result.returncode, 2)
        self.assertFalse((self.store / methodseal.record_name(3)).exists())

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
        (self.store / methodseal.record_name(1)).write_text("not json")
        result = seal(self.source, self.store)
        self.assertEqual(result.returncode, 2)
        self.assertEqual((self.store / methodseal.record_name(1)).read_text(), "not json")

    def test_failed_write_leaves_no_partial_record_or_temporary_file(self):
        def partial_dump(value, handle, **kwargs):
            handle.write('{"partial":')
            raise OSError("simulated write failure")

        self.store.mkdir()
        destination = self.store / methodseal.record_name(1)
        with mock.patch("methodseal.json.dump", partial_dump):
            with self.assertRaises(OSError):
                methodseal.publish(record(), destination)
        self.assertFalse(destination.exists())
        self.assertEqual(list(self.store.iterdir()), [])

    def test_failed_publication_preserves_concurrent_destination(self):
        self.store.mkdir()
        destination = self.store / methodseal.record_name(1)
        destination.write_text("concurrent writer", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            methodseal.publish(record(), destination)
        self.assertEqual(destination.read_text(encoding="utf-8"), "concurrent writer")
        self.assertEqual(list(self.store.iterdir()), [destination])

    def test_success_syncs_new_store_parent_and_record_directory(self):
        calls = []
        real_fsync_directory = methodseal.fsync_directory

        def observe(directory):
            calls.append(Path(directory))
            real_fsync_directory(directory)

        with mock.patch("methodseal.fsync_directory", observe):
            methodseal.ensure_directory(self.store)
            methodseal.publish(record(), self.store / methodseal.record_name(1))
        self.assertEqual(calls, [self.root, self.store])

    def test_existing_store_does_not_resync_its_parent(self):
        self.store.mkdir()
        with mock.patch("methodseal.fsync_directory", wraps=methodseal.fsync_directory) as sync:
            methodseal.ensure_directory(self.store)
            methodseal.publish(record(), self.store / methodseal.record_name(1))
        sync.assert_called_once_with(self.store)

    def test_directory_sync_failure_does_not_report_success(self):
        self.store.mkdir()
        real_fsync_directory = methodseal.fsync_directory

        def fail(directory):
            if Path(directory) == self.store:
                raise OSError("simulated sync failure")
            real_fsync_directory(directory)

        with mock.patch("methodseal.fsync_directory", fail):
            with self.assertRaisesRegex(OSError, "simulated sync failure"):
                methodseal.publish(record(), self.store / methodseal.record_name(1))
        self.assertTrue((self.store / methodseal.record_name(1)).exists())
        self.assertEqual(list(self.store.glob("*.tmp")), [])

    def test_record_names_keep_numeric_order_after_six_digits(self):
        self.assertLess(methodseal.record_name(999999), methodseal.record_name(1000000))
        self.assertLess(methodseal.record_name(1000000), methodseal.record_name(1000001))

    def test_record_names_sort_numerically_across_widths(self):
        numbers = [1, 2, 999999, 1000000, 1000001, 10**19]
        names = [methodseal.record_name(number) for number in numbers]
        self.assertEqual(sorted(names), names)

    def test_next_record_verifies_beyond_six_digits(self):
        self.store.mkdir()
        previous_hash = GENESIS
        for number in range(1, 1000001):
            value = record()
            value["previous_hash"] = previous_hash
            previous_hash = digest(value, previous_hash)
            value["record_hash"] = previous_hash
            (self.store / methodseal.record_name(number)).write_text(json.dumps(value))
        head, number = methodseal.next_record(self.store)
        self.assertEqual(head, previous_hash)
        self.assertEqual(number, 1000001)


if __name__ == "__main__":
    unittest.main()
