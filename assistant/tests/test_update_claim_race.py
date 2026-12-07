from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import update_state as state

class UpdateClaimRaceTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = patch.object(state, "DB", str(Path(tmp.name) / "requests.sqlite3"))
        scope = patch.object(state, "_scope", return_value="offline-test")
        db.start()
        scope.start()
        self.addCleanup(db.stop)
        self.addCleanup(scope.stop)
        self.key = "123:456"
        state.start(123,456,"Test project","Report")
        state.save(self.key,"ready","{}")

    def test_apply_then_cancel(self):
        self.assertTrue(state.claim_apply(self.key))
        self.assertFalse(state.claim_cancel(self.key))
        self.assertEqual(state.get(self.key)["state"],"applying")

    def test_cancel_then_apply(self):
        self.assertTrue(state.claim_cancel(self.key))
        self.assertFalse(state.claim_apply(self.key))
        self.assertEqual(state.get(self.key)["state"],"cancelled")

    def test_parallel_claims(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(state.claim_apply,self.key)
            b = pool.submit(state.claim_cancel,self.key)
            winners = (a.result(),b.result())
        self.assertEqual(sum(winners),1)
        self.assertEqual(state.get(self.key)["state"],"applying" if winners[0] else "cancelled")

    def test_needs_review_cannot_be_cancelled_or_applied(self):
        state.claim_apply(self.key)
        state.save(self.key,"needs_review",detail="Uncertain result")
        self.assertFalse(state.claim_cancel(self.key))
        self.assertFalse(state.claim_apply(self.key))
        self.assertEqual(state.get(self.key)["state"],"needs_review")
