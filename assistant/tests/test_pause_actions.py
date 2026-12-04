"""Safety checks for the isolated Ostrov client-pause workflow."""
import datetime
import importlib.util
import pathlib
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

base = pathlib.Path(__file__).resolve().parents[1]
sheets = types.ModuleType("sheets")
gantt = types.ModuleType("gantt_sync")
gantt.TEST = "test-ostrov"
gantt.PROJECT = "ЖК ОСТРОВ"
gantt._guard = MagicMock()
gantt.sync = MagicMock(return_value={"changed": True})
pyd = types.ModuleType("pydantic")
pyd.BaseModel = object
spec = importlib.util.spec_from_file_location("pause_actions_test", base / "pause_actions.py")
pause = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {"sheets": sheets, "gantt_sync": gantt, "pydantic": pyd}):
    spec.loader.exec_module(pause)

class PauseTests(unittest.TestCase):
    def test_exact_date_required(self):
        self.assertEqual(pause._parse("10.11.2026"), datetime.date(2026, 11, 10))
        for bad in ("скоро", "31.11.2026", "2026-11-10", ""):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                pause._parse(bad)

    def test_active_pause_unique(self):
        rows = [(2, {"Этап №": "1", "Статус": "Активна"}),
                (3, {"Этап №": "2", "Статус": "Активна"})]
        self.assertEqual(pause._active(rows, 1)[0], 2)
        with self.assertRaises(ValueError):
            pause._active(rows + [(4, {"Этап №": "1", "Статус": "Активна"})], 1)

    def test_ignore_calculated_column_for_free_slot(self):
        ws = MagicMock()
        ws.get_all_values.return_value = [[
            "ID паузы", "Этап №", "Начало паузы", "Дата возобновления",
            "Статус", "Влияет на прогноз"
        ]]
        self.assertEqual(pause._rows(ws), [])

    def test_apply_rejects_future_pause_before_sheet_write(self):
        fake = types.SimpleNamespace(
            action="start", project_id=pause.TEST, stage=1,
            start="30.12.2099", reason="Клиент попросил паузу", pause_id="OST-P-001")
        ws = MagicMock()
        ws.get_all_values.return_value = [[
            "ID паузы", "Этап №", "Начало паузы", "Дата возобновления",
            "Статус", "Влияет на прогноз"
        ]]
        with patch.object(pause, "_guard"), patch.object(pause, "_ws", return_value=ws):
            with self.assertRaises(ValueError):
                pause.apply(fake)
        ws.batch_update.assert_not_called()

    def test_test_only_guard_blocks_invalid_flag(self):
        with patch.object(pause.gantt_sync, "_guard", side_effect=PermissionError("blocked")):
            with self.assertRaises(PermissionError):
                pause._guard()

if __name__ == "__main__":
    unittest.main()
