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


    def test_apply_requires_valid_version_and_passes_evidence(self):
        from unittest.mock import patch
        from waiting_impact import apply_impact
        target = dict(project_name="ЖК ОСТРОВ",project_id="project",pult_id="pult")
        with patch("waiting_storage.apply_confirmed",return_value="new") as write:
            result = apply_impact(self.current,"W-1","v",**target,**self.args)
            self.assertEqual(result,"new")
            args = write.call_args.args
            self.assertEqual(args[:3],("ЖК ОСТРОВ","project","pult"))
            self.assertTrue(args[3].blocks_stage)
            self.assertEqual(args[4:],("v","Designer confirmation",self.today))
            with self.assertRaises(ValueError):
                apply_impact(self.current,"W-1","stale",**target,**self.args)
            write.assert_called_once()
