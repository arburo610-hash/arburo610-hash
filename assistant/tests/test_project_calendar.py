from datetime import date
from unittest import TestCase
from project_calendar import parse_calendar, formal_pauses
from waiting_forecast import project_forecast
from waiting_registry import WaitingEvent

def d(n):
    return date(2026,11,n)

class CalendarTests(TestCase):
    def test_calendar(self):
        self.assertEqual(parse_calendar([["Дата","Тип дня"],["04.11.2026","Выходной"],["05.11.2026","Рабочий"]]),{d(4):False,d(5):True})

    def test_duplicate(self):
        with self.assertRaises(ValueError):
            parse_calendar([["Дата","Тип дня"],["04.11.2026","Выходной"],["04.11.2026","Рабочий"]])

    def test_overlap(self):
        calendar = {d(i): d(i).weekday()<5 and i!=4 for i in range(1,31)}
        event = WaitingEvent("W-1",1,"Layout",d(16),"Report",resumed=d(20),
                             blocks_stage=True,contract_excludes=True,contract_basis="Confirmed")
        result = project_forecast(d(3),15,calendar,[event],1,d(25),formal_pauses=[(d(18),d(23))])
        self.assertEqual(result["excluded_days"],frozenset({d(17),d(18),d(19),d(20)}))
        self.assertEqual(result["finish"],d(30))

    def test_open_pause(self):
        calendar = {d(i): d(i).weekday()<5 and i!=4 for i in range(1,31)}
        result = project_forecast(d(3),15,calendar,[],1,d(19),formal_pauses=[(d(17),None)])
        self.assertTrue(result["provisional"])
        self.assertEqual(result["excluded_days"],frozenset({d(17),d(18)}))

    def test_formal_pause_parser(self):
        header = ["Этап №","Начало паузы","Дата возобновления","Статус","Влияет на прогноз"]
        self.assertEqual(formal_pauses([header,["1","17.11.2026","","Активна","Да"]],1,d(19)),[(d(17),None)])
