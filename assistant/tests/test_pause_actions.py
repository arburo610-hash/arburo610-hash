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
gantt.sync_summary = MagicMock(return_value={"changed": True})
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
            action="start", project_id=pause.TEST, pult_id="test-pult", stage=1,
            start="30.12.2099", reason="Клиент попросил паузу", pause_id="OST-P-001")
        ws = MagicMock()
        ws.get_all_values.return_value = [[
            "ID паузы", "Этап №", "Начало паузы", "Дата возобновления",
            "Статус", "Влияет на прогноз"
        ]]
        with patch.object(pause, "_guard", return_value=(types.SimpleNamespace(pult_id="test-pult"), pause.TEST)), patch.object(pause, "_ws", return_value=ws):
            with self.assertRaises(ValueError):
                pause.apply(fake)
        ws.batch_update.assert_not_called()

    def test_old_or_cross_contour_proposal_rejected_before_opening_sheet(self):
        profile = types.SimpleNamespace(pult_id="migration-pult")
        with patch.object(pause, "_guard", return_value=(profile, "migration-ostrov")), patch.object(pause, "_ws") as ws:
            for project_id, pult_id in ((pause.TEST, "test-pult"),
                                        ("migration-ostrov", ""),
                                        ("migration-ostrov", "test-pult")):
                proposal = types.SimpleNamespace(project_id=project_id, pult_id=pult_id, stage=1)
                with self.assertRaises(PermissionError):
                    pause.apply(proposal)
            ws.assert_not_called()

    def test_pause_refreshes_both_projections(self):
        with patch.object(pause.gantt_sync, "sync_summary", return_value={"changed": True}) as pult, \
             patch.object(pause.gantt_sync, "sync", return_value={"changed": False}) as gantt_sync:
            msg = pause._refresh_after_pause("Пауза сохранена")
            pult.assert_called_once_with()
            gantt_sync.assert_called_once_with()
            self.assertIn("Пульт: обновлён", msg)
            self.assertIn("Гант: уже актуален", msg)

    def test_pause_refresh_still_attempts_gantt_when_pult_fails(self):
        with patch.object(pause.gantt_sync, "sync_summary", side_effect=RuntimeError("test")), \
             patch.object(pause.gantt_sync, "sync", return_value={"changed": True}) as gantt_sync:
            with self.assertRaisesRegex(RuntimeError, "запись в проекте сохранена"):
                pause._refresh_after_pause("Пауза сохранена")
            gantt_sync.assert_called_once_with()

    def test_test_only_guard_blocks_invalid_flag(self):
        with patch.object(pause.gantt_sync, "_guard", side_effect=PermissionError("blocked")):
            with self.assertRaises(PermissionError):
                pause._guard()

if __name__ == "__main__":
    unittest.main()
