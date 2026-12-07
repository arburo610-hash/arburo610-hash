from datetime import date, timedelta
from dataclasses import replace
import unittest
from waiting_registry import WaitingEvent
from waiting_forecast import project_forecast, working_dates

def d(n):
    return date(2026, 11, n)

class ForecastTest(unittest.TestCase):
    def setUp(self):
        self.calendar = {d(n): d(n).weekday() < 5 and n != 4 for n in range(1,31)}
        self.event = WaitingEvent("W-1", 1, "Layout", d(16), "Report",
            resumed=d(20), blocks_stage=True, contract_excludes=True,
            contract_basis="Confirmed basis")

    def test_base(self):
        self.assertEqual(project_forecast(d(3),15,self.calendar,(),1,d(25))["finish"],d(24))

    def test_missing_day(self):
        del self.calendar[d(4)]
        with self.assertRaises(ValueError):
            project_forecast(d(3),15,self.calendar,(),1,d(25))

    def test_confirmed_wait(self):
        result = project_forecast(d(3),15,self.calendar,(self.event,),1,d(25))
        self.assertEqual(result["finish"],d(27))
        self.assertEqual(len(result["excluded_days"]),3)

    def test_unknown_impact(self):
        event = replace(self.event,blocks_stage=None)
        result = project_forecast(d(3),15,self.calendar,(event,),1,d(25))
        self.assertEqual(result["finish"],d(24))
        self.assertTrue(result["unresolved"])

    def test_open_wait(self):
        event = replace(self.event,resumed=None)
        result = project_forecast(d(3),15,self.calendar,(event,),1,d(19))
        self.assertTrue(result["provisional"])
        self.assertEqual(result["finish"],d(26))

    def test_missing_wait_calendar(self):
        del self.calendar[d(18)]
        with self.assertRaises(ValueError):
            project_forecast(d(3),15,self.calendar,(self.event,),1,d(25))

    def test_late_wait_does_not_rewrite_finished_quota(self):
        event = replace(self.event,sent=d(24),resumed=d(30))
        result = project_forecast(d(3),15,self.calendar,(event,),1,d(30))
        self.assertEqual(result["finish"],d(24))
        self.assertEqual(result["excluded_days"],frozenset())
