from datetime import date
from unittest import TestCase
from waiting_registry import WaitingEvent
from gantt_image import collect

class GanttWaitingTest(TestCase):
    def setUp(self):
        self.today = date(2026,12,16)
        self.records = [{"№":"2","Этап":"Концепция"}]

    def test_open_wait(self):
        event = WaitingEvent("W-1",2,"Визуализации",date(2026,12,10),"Отчёт")
        rows = collect(self.records,self.today,waiting=[event])
        row = next(r for r in rows if r[1]=="Ожидание")
        self.assertEqual(row[2:4],(event.sent,self.today))
        self.assertIn("ждём ответ",row[4])

    def test_response_separate_from_resume(self):
        event = WaitingEvent("W-1",2,"Визуализации",date(2026,12,10),"Отчёт",
                             response=date(2026,12,15))
        row = next(r for r in collect(self.records,self.today,waiting=[event]) if r[1]=="Ожидание")
        self.assertEqual(row[3],self.today)
        self.assertIn("ответ получен",row[4])

    def test_incomplete(self):
        row = next(r for r in collect(self.records,self.today,incomplete=True) if r[1]=="Ожидание")
        self.assertEqual(row[4],"данные неполны")

    def test_other_stage(self):
        event = WaitingEvent("W-1",1,"Планировка",date(2026,12,10),"Отчёт")
        row = next(r for r in collect(self.records,self.today,waiting=[event]) if r[1]=="Ожидание")
        self.assertIsNone(row[2])
