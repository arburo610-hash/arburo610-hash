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


class MemoryHistory:
    def __init__(self):
        self.rows=[HEADER.copy()]
        self.calls=0
    def get_all_values(self):
        return [r.copy() for r in self.rows]
    def append_rows(self,rows,**kwargs):
        assert kwargs=={"value_input_option":"RAW","table_range":"A1:I"}
        self.calls+=1
        self.rows.extend(r.copy() for r in rows)

class HistoryAppendTest(TestCase):
    def setUp(self):
        from forecast_history import append_verified
        self.append=append_verified
        self.ws=MemoryHistory()
        self.row=["id","2026-12-10","2","calculated_quota","2026-12-07","2026-12-11","0","source","contractual"]

    def test_append_and_duplicate(self):
        self.assertEqual(self.append(self.ws,[self.row]),1)
        self.assertEqual(self.append(self.ws,[self.row]),0)
        self.assertEqual(self.ws.calls,1)

    def test_missing_readback(self):
        from unittest.mock import Mock
        self.ws.append_rows=Mock()
        with self.assertRaisesRegex(RuntimeError,"не повторять"):
            self.append(self.ws,[self.row])
        self.ws.append_rows.assert_called_once()

    def test_uncertain_append(self):
        original=self.ws.append_rows
        def fail(rows,**kwargs):
            original(rows,**kwargs)
            raise TimeoutError("Lost acknowledgement")
        self.ws.append_rows=fail
        with self.assertRaisesRegex(RuntimeError,"не повторять"):
            self.append(self.ws,[self.row])
        self.assertEqual(self.ws.calls,1)

    def test_wrong_header(self):
        self.ws.rows=[["Unexpected"]]
        with self.assertRaises(ValueError):
            self.append(self.ws,[self.row])
        self.assertEqual(self.ws.calls,0)

    def test_disabled_pilot_guard(self):
        from unittest.mock import patch
        from forecast_history import save_pilot_snapshot
        with patch.dict("os.environ",{"FORECAST_HISTORY_ENABLED":"false"}):
            with self.assertRaises(PermissionError):
                save_pilot_snapshot("ЖК ОСТРОВ","project","pult",date(2026,12,10))
