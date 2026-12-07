from datetime import date,timedelta
from unittest import TestCase
from stage_forecast_preview import annotate_records
from gantt_image import collect,render
from waiting_registry import WaitingEvent

class ProjectionTest(TestCase):
    def setUp(self):
        self.today=date(2026,12,10)
        base=date(2026,12,1)
        self.calendar={base+timedelta(days=i):(base+timedelta(days=i)).weekday()<5 for i in range(60)}
        self.row={"№":"2","Этап":"Концепция","Аванс":"Получен","Дата выполнения условий начала":"04.12.2026","Основание начала отсчёта":"Следующий рабочий день","Срок по соглашению, раб. дней":"5","План: старт":"07.12.2026","План: завершение":"11.12.2026","Прогноз: старт":"07.12.2026","Прогноз: конец":"14.12.2026"}
        self.pauses=[["Этап №","Начало паузы","Дата возобновления","Статус","Влияет на прогноз"]]

    def test_separate_layer(self):
        original=self.row.copy()
        rows=annotate_records([self.row],self.calendar,[],self.pauses,self.today)
        bands=collect(rows,self.today)
        by_kind={b[1]:b for b in bands}
        self.assertEqual(by_kind["План"][3],date(2026,12,11))
        self.assertEqual(by_kind["Прогноз"][3],date(2026,12,14))
        self.assertEqual(by_kind["Расчёт"][3],date(2026,12,11))
        self.assertEqual(self.row,original)
        self.assertEqual(render([("Test",rows)],self.today).read(8),b"\x89PNG\r\n\x1a\n")

    def test_unavailable_registry(self):
        rows=annotate_records([self.row],self.calendar,None,self.pauses,self.today)
        projection=rows[0]["_contractual_projection"]
        self.assertIsNone(projection["finish"])
        self.assertIn("неполны",projection["note"])

    def test_unresolved_wait(self):
        event=WaitingEvent("W-1",2,"Layout",date(2026,12,7),"Report")
        rows=annotate_records([self.row],self.calendar,[event],self.pauses,self.today)
        self.assertIsNone(rows[0]["_contractual_projection"]["finish"])

    def test_open_confirmed_wait(self):
        event=WaitingEvent("W-1",2,"Layout",date(2026,12,7),"Report",blocks_stage=True,contract_excludes=True,contract_basis="Clause")
        rows=annotate_records([self.row],self.calendar,[event],self.pauses,self.today)
        self.assertEqual(rows[0]["_contractual_projection"]["finish"],date(2026,12,15))
        self.assertIn("предварительно",rows[0]["_contractual_projection"]["note"])

    def test_completed_no_projection(self):
        row={**self.row,"Факт: завершение":"09.12.2026"}
        rows=annotate_records([row],None,None,None,self.today)
        self.assertNotIn("_contractual_projection",rows[0])
