from dataclasses import replace
from datetime import date, timedelta
import unittest
from waiting_registry import WaitingEvent, register, revise, stage_exclusions

def d(day):
    return date(2026, 11, day)

class WaitingRegistryTest(unittest.TestCase):
    def setUp(self):
        self.today = d(25)
        self.event = WaitingEvent("W-1", 2, "Visualizations", d(16), "Designer report")
        self.calendar = {d(i) for i in range(1, 26) if d(i).weekday() < 5 and i != 4}

    def test_open_response_resume(self):
        records = register((), self.event, self.today)
        self.assertEqual(records[0].status, "waiting")
        answered = replace(self.event, response=d(19))
        records = revise(records, self.event, answered, self.today)
        self.assertEqual(records[0].status, "response_received")
        resumed = replace(answered, resumed=d(20))
        records = revise(records, answered, resumed, self.today)
        self.assertEqual(records[0].status, "resumed")

    def test_duplicate(self):
        with self.assertRaises(ValueError):
            register((self.event,), replace(self.event, event_id="W-2", sent=d(17)), self.today)

    def test_stale_preview(self):
        answered = replace(self.event, response=d(19))
        with self.assertRaises(ValueError):
            revise((answered,), self.event, replace(self.event, resumed=d(20)), self.today)

    def test_history(self):
        answered = replace(self.event, response=d(19))
        with self.assertRaises(ValueError):
            revise((answered,), answered, replace(answered, response=d(20)), self.today)

    def test_future(self):
        with self.assertRaises(ValueError):
            register((), replace(self.event, sent=d(26)), self.today)

    def test_unknown_does_not_extend(self):
        self.assertEqual(stage_exclusions((self.event,), 2, self.calendar, self.today), set())

    def test_basis_required(self):
        with self.assertRaises(ValueError):
            register((), replace(self.event, contract_excludes=True), self.today)

    def test_overlap(self):
        a = replace(self.event, resumed=d(20), blocks_stage=True,
                    contract_excludes=True, contract_basis="Confirmed basis")
        b = replace(a, event_id="W-2", material="Other material", sent=d(17), resumed=d(23))
        self.assertEqual(stage_exclusions((a,b),2,self.calendar,self.today),
                         {d(17),d(18),d(19),d(20)})

    def test_short(self):
        a = replace(self.event, resumed=d(18), blocks_stage=True,
                    contract_excludes=True, contract_basis="Confirmed basis")
        self.assertFalse(stage_exclusions((a,),2,self.calendar,self.today))

    def test_duplicate_after_response_before_resume(self):
        answered = replace(self.event, response=d(19))
        with self.assertRaises(ValueError):
            register((answered,), replace(self.event,event_id="W-2",sent=d(20)),self.today)
