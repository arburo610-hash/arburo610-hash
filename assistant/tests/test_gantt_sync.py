"""Offline checks for test-only Ostrov Gantt synchronization."""
import datetime
import importlib.util
import os
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

fake_sheets = types.ModuleType("sheets")
fake_sheets.PULT_ID = "working-pult"
fake_sheets._pult_read_id = lambda: "test-pult"
fake_sheets._spreadsheet_id = lambda x: x
fake_sheets.find_project = lambda x: None
spec = importlib.util.spec_from_file_location(
    "pilot_gantt_sync", Path(__file__).resolve().parents[1] / "gantt_sync.py"
)
mod = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {"sheets": fake_sheets}):
    spec.loader.exec_module(mod)


class GanttSyncTests(unittest.TestCase):
    def setUp(self):
        self.weeks = [datetime.date(2026, 11, 2) + datetime.timedelta(weeks=i) for i in range(14)]

    def test_calendar_date_and_active_pause_are_separate(self):
        self.assertEqual(mod._date("03.11.2026"), datetime.date(2026, 11, 3))
        self.assertIsNone(mod._date(""))
        self.assertIsNone(mod._date("На паузе"))
        self.assertEqual(mod._date(46329), datetime.date(2026, 11, 3))
        with self.assertRaises(ValueError):
            mod._date("неизвестно")

    def test_initial_plan_never_requires_actual_start(self):
        src = {
            "План: старт": "03.11.2026", "План: завершение": "24.11.2026",
            "Факт: старт": "", "Факт: завершение": "",
            "Статус этапа": "Не начат", "Аванс": "Получен",
            "Акт": "Не подписан", "Прогноз: старт": "03.11.2026",
            "Прогноз: конец": "24.11.2026", "Паузы, раб. дни": "0"
        }
        projection = mod._projection(src, self.weeks, [])
        self.assertEqual(projection["actual_start"], "")
        self.assertEqual(projection["stage_status"], "Не начат")
        self.assertEqual(projection["plan_marks"][:4], ["■"] * 4)
        self.assertEqual(projection["pause_marks"], [""] * 14)

    def test_pause_marks_are_union_even_when_plan_dates_unknown(self):
        first = (datetime.date(2026, 11, 10), datetime.date(2026, 11, 13))
        second = (datetime.date(2026, 11, 12), datetime.date(2026, 11, 18))
        result = mod._marks(self.weeks, None, None, [first, second])
        self.assertEqual(result[:4], ["", "●", "●", ""])

    def test_invalid_plan_does_not_render(self):
        with self.assertRaises(ValueError):
            mod._marks(self.weeks, datetime.date(2026, 11, 24), datetime.date(2026, 11, 3))
        self.assertEqual(mod._marks(self.weeks, None, None), [""] * 14)

    def test_pauses_require_explicit_confirmation(self):
        ws = MagicMock()
        ws.get_all_values.return_value = [
            ["Этап №", "Начало паузы", "Дата возобновления", "Статус", "Влияет на прогноз"],
            ["1", "10.11.2026", "13.11.2026", "Завершена", "Да"],
            ["1", "20.11.2026", "23.11.2026", "Завершена", "Требует проверки"],
            ["2", "02.12.2026", "04.12.2026", "Отменена", "Да"]
        ]
        d = mod._pauses(ws)
        self.assertEqual(len(d[1]), 1)
        self.assertEqual(d[2], [])

    def test_test_only_pult_guard(self):
        with patch.dict(mod.os.environ, {"TEST_PULT_SPREADSHEET_ID": "wrong"}, clear=True):
            with self.assertRaises(PermissionError):
                mod._guard()


if __name__ == "__main__":
    unittest.main()
