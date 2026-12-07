import datetime as dt
import unittest
from waiting_periods import waiting_days, eligible_days, union_days, forecast_finish

def d(day):
    return dt.date(2026, 11, day)

class WaitingPeriodsTest(unittest.TestCase):
    def setUp(self):
        self.calendar = {d(i) for i in range(1,31)
                         if d(i).weekday()<5 and i!=4}
    def eligible(self, sent, resumed, **kwargs):
        return eligible_days(sent,resumed,self.calendar,
                             blocks_stage=kwargs.get("blocks_stage",True),
                             contract_excludes=kwargs.get("contract_excludes",True))
    def test_short_wait(self):
        self.assertEqual(self.eligible(d(16),d(18)),set())
    def test_all_days_after_threshold(self):
        self.assertEqual(self.eligible(d(16),d(20)),{d(17),d(18),d(19)})
    def test_weekend_and_holiday(self):
        self.assertEqual(self.eligible(d(3),d(9)),{d(5),d(6)})
    def test_parallel_and_unconfirmed_contract(self):
        self.assertFalse(self.eligible(d(16),d(20),blocks_stage=False))
        self.assertFalse(self.eligible(d(16),d(20),contract_excludes=False))
    def test_ostrov_review(self):
        self.assertEqual(waiting_days(d(24),dt.date(2026,12,2),
                         self.calendar|{dt.date(2026,12,1)}),
                         {d(25),d(26),d(27),d(30),dt.date(2026,12,1)})
    def test_overlap(self):
        self.assertEqual(union_days([{d(17),d(18)},{d(18),d(19)}]),
                         {d(17),d(18),d(19)})
    def test_open_wait_excludes_today(self):
        self.assertEqual(waiting_days(d(16),None,self.calendar,today=d(19)),
                         {d(17),d(18)})
    def test_forecast(self):
        self.assertEqual(forecast_finish(d(3),15,self.calendar,set()),d(24))
        self.assertEqual(forecast_finish(d(3),15,self.calendar,{d(17),d(18)}),d(26))
    def test_insufficient_calendar(self):
        with self.assertRaises(ValueError):
            forecast_finish(d(3),100,self.calendar,set())
