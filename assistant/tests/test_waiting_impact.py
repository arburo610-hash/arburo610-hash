from datetime import date
from unittest import TestCase
from waiting_registry import WaitingEvent
from waiting_impact import prepare_impact

class ImpactTest(TestCase):
    def setUp(self):
        self.today = date(2026,12,7)
        self.event = WaitingEvent("W-1",2,"Layout",date(2026,12,1),"Report")
        self.current = {"W-1":("v",self.event)}
        self.args = dict(blocks_stage=True,contract_excludes=True,contract_basis="Clause confirmed",evidence="Designer confirmation",today=self.today)

    def test_prepare_preserves_original(self):
        version, event = prepare_impact(self.current,"W-1","v",**self.args)
        self.assertEqual(version,"v")
        self.assertTrue(event.blocks_stage)
        self.assertTrue(event.contract_excludes)
        self.assertIsNone(self.current["W-1"][1].blocks_stage)
        self.assertEqual(event.sent,self.event.sent)

    def test_explicit_decisions(self):
        for key in ("blocks_stage","contract_excludes"):
            with self.assertRaises(ValueError):
                prepare_impact(self.current,"W-1","v",**{**self.args,key:None})

    def test_basis_required(self):
        with self.assertRaises(ValueError):
            prepare_impact(self.current,"W-1","v",**{**self.args,"contract_basis":""})

    def test_stale(self):
        with self.assertRaises(ValueError):
            prepare_impact(self.current,"W-1","other",**self.args)

    def test_parallel_work(self):
        _,event = prepare_impact(self.current,"W-1","v",**{**self.args,"blocks_stage":False})
        self.assertFalse(event.blocks_stage)
