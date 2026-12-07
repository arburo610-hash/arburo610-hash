from datetime import date,timedelta
from unittest import TestCase
from forecast_history import HEADER,prepare_rows,pending_rows
from waiting_registry import WaitingEvent

class ForecastHistoryTest(TestCase):
    def setUp(self):
        self.today=date(2026,12,10)
        base=date(2026,12,1)
        self.calendar={base+timedelta(days=i):(base+timedelta(days=i)).weekday()<5 for i in range(60)}
        self.row={"№":"2","Этап":"Концепция","Аванс":"Получен","Дата выполнения условий начала":"04.12.2026","Основание начала отсчёта":"Следующий рабочий день","Срок по соглашению, раб. дней":"5","План: старт":"07.12.2026","План: завершение":"11.12.2026"}
        self.pauses=[["Этап №","Начало паузы","Дата возобновления","Статус","Влияет на прогноз"]]

    def rows(self,current=None):
        return prepare_rows([self.row],self.calendar,{} if current is None else current,self.pauses,self.today)

    def test_determinism_and_no_mutation(self):
        original=self.row.copy()
        rows=self.rows()
        self.assertEqual(rows,self.rows())
        self.assertEqual(rows[0][5],"2026-12-11")
        self.assertEqual(pending_rows([HEADER,*rows],rows),[])
        self.assertEqual(self.row,original)

    def test_new_source_creates_new_version(self):
        event=WaitingEvent("W-1",2,"Layout",date(2026,12,7),"Report",blocks_stage=True,contract_excludes=True,contract_basis="Clause")
        first=self.rows()
        second=self.rows({"W-1":("version",event)})
        self.assertNotEqual(first[0][0],second[0][0])
        self.assertEqual(second[0][5],"2026-12-15")
        self.assertEqual(pending_rows([HEADER,*first],second),second)

    def test_incomplete_sources(self):
        with self.assertRaises(ValueError):
            prepare_rows([self.row],self.calendar,None,self.pauses,self.today)

    def test_unresolved_has_no_date(self):
        event=WaitingEvent("W-1",2,"Layout",date(2026,12,7),"Report")
        row=self.rows({"W-1":("version",event)})[0]
        self.assertEqual(row[3],"review_required")
        self.assertEqual(row[4:7],["","",""])

    def test_history_conflict(self):
        rows=self.rows()
        altered=rows[0].copy()
        altered[5]="2026-12-31"
        with self.assertRaises(ValueError):
            pending_rows([HEADER,altered],rows)

    def test_completed_not_written(self):
        self.row["Факт: завершение"]="09.12.2026"
        self.assertEqual(self.rows(),[])
