"""Regression tests for importable RQ worker entry points."""
from __future__ import annotations

import unittest

from rq.utils import import_attribute


class RQWorkerImportTests(unittest.TestCase):
    def test_research_worker_entrypoint_is_importable_by_rq(self):
        worker = import_attribute("usiar.server.worker.process_research_job")
        self.assertTrue(callable(worker))
        self.assertEqual(worker.__module__, "usiar.server.worker")
        self.assertEqual(worker.__name__, "process_research_job")


if __name__ == "__main__":
    unittest.main()
