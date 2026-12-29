"""Pruning after successful recycling must not disturb other jobs or receipts."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from autoclip import AnalysisQueue
from automation import Automation, _Job


A, B, C = (f"{n:024x}" for n in range(3))


def task(key, kind, error=""):
    return {"id": key, "mtime": 2., "size": 10, "title": key, "kind": kind, "weight": 2, "error": error}


class QueueRemovalTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.archive = Mock()
        self.reopen()
        self.auto.configure(dict(autoAnalyze=True, autoClip=True))
        self.receipt = (A, 1., 10)
        self.auto.done = 1
        self.auto.held = True
        self.auto.pending = {A: _Job(A, (2., 10), True, True), B: _Job(B, (2., 10), True, False)}
        self.auto.failed = {C: _Job(C, (2., 10), False, True, error="source")}
        self.auto._save(self.receipt)
        batch = self.batch
        batch.batch = dict(batch._new_batch(False, True), planned=True, held=True,
                           done=1, failed=1, total=4)
        batch.state = batch._batch_status("paused")
        batch.state.update(id=A, title="old", failedId=C, error="missing")
        batch.jobs = {"quick-"+A: task(A, "quick"), "full-"+A: task(A, "full"),
                      "full-"+B: task(B, "full")}
        batch.failures = {"damage-"+C: task(C, "damage", "source")}
        batch.store.save(batch.batch, {**batch.jobs, **batch.failures})

    def reopen(self):
        self.batch = AnalysisQueue(self.archive, self.data, Mock())
        self.auto = Automation(self.batch, self.archive, Mock(), self.data, Mock())

    def test_partial_batch_prunes_all_passes_and_persists_once_per_queue(self):
        with patch.object(self.auto.store, "save", wraps=self.auto.store.save) as automatic, \
                patch.object(self.batch.store, "save", wraps=self.batch.store.save) as analysis:
            self.auto.discard_sources(iter([A, C, A]))
            self.auto.discard_sources([A, C])
            self.auto.discard_sources([])
            self.auto.discard_sources(["unknown"])
            automatic.assert_called_once()
            analysis.assert_called_once()
        self.assertIsNone(self.batch.status()["id"])
        self.assertFalse(self.batch.status()["error"])
        self.reopen()
        result = self.auto.queue_status()
        for lane in ("batch", "automatic"):
            self.assertTrue(result[lane]["paused"])
            self.assertEqual(result[lane]["pending"], 1)
            self.assertEqual(result[lane]["failed"], 0)
            self.assertEqual(result[lane]["done"], 1)
            self.assertEqual(result[lane]["total"], 2)
        self.assertEqual(set(self.auto.pending), {B})
        self.assertEqual(set(self.batch.jobs), {"full-"+B})
        self.assertEqual(self.auto.completed, {self.receipt})

    def test_last_pending_removal_preserves_unrelated_failures(self):
        self.auto.discard_sources({A, B})
        self.assertEqual(self.batch.status()["state"], "idle")
        self.assertEqual(self.auto.state, "error")
        self.reopen()
        self.assertFalse(self.batch.batch)
        self.assertEqual(set(self.batch.failures), {"damage-"+C})
        self.assertEqual(set(self.auto.failed), {C})
        self.auto.discard_sources([C])
        self.assertEqual(self.auto.state, "idle")
        self.reopen()
        self.assertFalse(self.auto.queue_status()["batch"]["rows"])
        self.assertFalse(self.auto.queue_status()["automatic"]["rows"])
        self.assertEqual(self.auto.completed, {self.receipt})

    def test_stale_worker_cannot_process_a_recycled_source(self):
        job = self.auto.pending[A]
        self.auto.held = False
        self.auto.discard_sources([A])
        self.auto._run(job)
        self.archive.get.assert_not_called()
        self.assertNotIn(A, self.auto.failed)
        self.assertEqual(set(self.auto.pending), {B})

    def test_batch_failure_cleanup_does_not_start_an_unplanned_batch(self):
        self.batch.batch = dict(self.batch._new_batch(False, True), held=True)
        self.batch.jobs.clear()
        self.batch.store.save(self.batch.batch, self.batch.failures, reset=True)
        self.batch.discard_sources([C])
        self.reopen()
        self.batch.restore()
        self.assertIsNone(self.batch.worker)
        self.assertFalse(self.batch.failures)
        self.assertTrue(self.batch.batch["held"])
        self.assertFalse(self.batch.batch["planned"])
