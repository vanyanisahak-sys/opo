import tempfile
import unittest
from pathlib import Path

from usiar.knowledge import KnowledgeStore


class KnowledgeStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = KnowledgeStore(Path(self.tmp.name) / "knowledge.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_proposed_record_is_searchable_but_unverified(self):
        self.store.add({"pattern_id": "p-1", "title": "Atomic update", "mechanism": "shared state race", "problem": "lost update", "solution": "use atomic compare and swap"})
        found = self.store.search("shared state race")
        self.assertEqual(found[0]["pattern_id"], "p-1")
        self.assertEqual(found[0]["trust_level"], "unverified-proposal")

    def test_verified_requires_evidence_and_verification(self):
        record = {"pattern_id": "p-2", "title": "Validated input", "mechanism": "untrusted input", "problem": "bad input", "solution": "validate at boundary", "status": "verified"}
        with self.assertRaises(ValueError):
            self.store.add(record)
        record["evidence"] = [{"kind": "reproduction"}]
        record["verification"] = [{"kind": "regression-test", "result": "passed"}]
        self.store.add(record)
        self.assertEqual(self.store.search("validated input")[0]["trust_level"], "evidence-backed")

    def test_rejected_records_are_not_retrieved(self):
        self.store.add({"pattern_id": "p-3", "title": "Bad candidate", "mechanism": "wrong assumption", "problem": "x", "solution": "y", "status": "rejected"})
        self.assertEqual(self.store.search("bad candidate"), [])


if __name__ == "__main__":
    unittest.main()
