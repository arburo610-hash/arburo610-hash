from datetime import date
from dataclasses import replace
from unittest import TestCase
from waiting_registry import WaitingEvent
from waiting_brief import summarize, lines

class WaitingBriefTest(TestCase):
    def setUp(self):
        self.today = date(2026,12,16)
        self.event = WaitingEvent("W-1",2,"Визуализации",date(2026,12,10),"Отчёт")
        self.calendar = {date(2026,12,n): date(2026,12,n).weekday()<5 for n in range(10,17)}

    def test_calendar(self):
        row = summarize([self.event],self.today,self.calendar)[0]
        self.assertEqual(row["рабочие дни"],3)
        self.assertEqual(row["статус"],"Ждём ответ заказчика")

    def test_missing_calendar(self):
        self.assertIsNone(summarize([self.event],self.today)[0]["рабочие дни"])

    def test_calendar_gap(self):
        del self.calendar[date(2026,12,12)]
        self.assertIsNone(summarize([self.event],self.today,self.calendar)[0]["рабочие дни"])

    def test_answer_without_resume(self):
        row = summarize([replace(self.event,response=date(2026,12,15))],self.today)[0]
        self.assertIn("Ответ получен",row["статус"])

    def test_resumed_not_listed(self):
        self.assertEqual(summarize([replace(self.event,resumed=self.today)],self.today),[])

    def test_unavailable_not_empty(self):
        self.assertNotEqual(lines(None),lines([]))
