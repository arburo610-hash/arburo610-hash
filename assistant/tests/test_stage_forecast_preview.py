from datetime import date, timedelta
from unittest import TestCase
from stage_forecast_preview import preview_stage
from waiting_registry import WaitingEvent

class StagePreviewTests(TestCase):
    def setUp(self):
        self.today = date(2026,12,7)
        self.calendar = {date(2026,12,1)+timedelta(days=i): (date(2026,12,1)+timedelta(days=i)).weekday()<5 for i in range(60)}
        self.row = {"№":"2","Аванс":"Получен","Дата выполнения условий начала":"04.12.2026",
                    "Основание начала отсчёта":"Следующий рабочий день",
                    "Срок по соглашению, раб. дней":"5","План: старт":"07.12.2026",
                    "План: завершение":"11.12.2026"}
    def test_completed_preserves_fact(self):
        row = dict(self.row, **{"Факт: завершение":"04.12.2026"})
        r = preview_stage(row,None,None,None,self.today)
        self.assertEqual(r["actual_finish"],date(2026,12,4))
        self.assertIsNone(r["calculated_finish"])
    def test_conditions_not_confirmed(self):
        row = dict(self.row, **{"Дата выполнения условий начала":""})
        self.assertEqual(preview_stage(row,self.calendar,[],[],self.today)["status"],"conditions_pending")
    def test_missing_advance(self):
        row = dict(self.row, **{"Аванс":"Не получен"})
        self.assertEqual(preview_stage(row,self.calendar,[],[],self.today)["status"],"conditions_pending")
    def test_quota_not_operational_forecast(self):
        original = self.row.copy()
        r = preview_stage(self.row,self.calendar,[],[],self.today)
        self.assertEqual(r["calculated_finish"],date(2026,12,11))
        self.assertEqual(r["status"],"calculated_quota")
        self.assertIsNone(r["operational_forecast"])
        self.assertEqual(original,self.row)
    def test_incomplete_sources(self):
        self.assertEqual(preview_stage(self.row,self.calendar,None,[],self.today)["status"],"sources_incomplete")
    def test_calendar_gap(self):
        del self.calendar[date(2026,12,8)]
        self.assertEqual(preview_stage(self.row,self.calendar,[],[],self.today)["status"],"calculation_unavailable")
    def test_expired_quota(self):
        r = preview_stage(self.row,self.calendar,[],[],date(2026,12,14))
        self.assertEqual(r["status"],"remaining_work_required")
        self.assertIsNone(r["operational_forecast"])
    def test_unresolved_wait(self):
        e = WaitingEvent("W-1",2,"Layout",date(2026,12,7),"Report")
        r = preview_stage(self.row,self.calendar,[e],[],self.today)
        self.assertEqual(r["status"],"review_required")
        self.assertEqual(r["calculated_finish"],date(2026,12,11))
