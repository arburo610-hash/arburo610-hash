"""Offline checks for promotion of verified migration destinations."""
import ast
import datetime
import os
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import contour_config as config
import update_state


class WorkContourTests(unittest.TestCase):
    def test_exact_promotion(self):
        c = config.WORK
        self.assertEqual(c.name, "work")
        self.assertEqual(c.pult_id, config.MIGRATION.pult_id)
        self.assertEqual(dict(c.projects), dict(config.MIGRATION.projects))
        self.assertIs(config.validate_contour("work", c.pult_id, dict(c.projects), set(c.projects.values())), c)

    def test_reject_wrong_destinations(self):
        c = config.WORK
        projects = dict(c.projects)
        for pult, mapping, allowed in [
            (config.PILOT.pult_id, projects, set(projects.values())),
            (c.pult_id, dict(config.PILOT.projects), set(projects.values())),
            (c.pult_id, projects, set(projects.values()) | {"unapproved"}),
            (c.pult_id, projects, set()),
        ]:
            with self.subTest(pult=pult, allowed=allowed):
                with self.assertRaises(PermissionError):
                    config.validate_contour("work", pult, mapping, allowed)
        name, target = next(iter(projects.items()))
        with self.assertRaises(PermissionError):
            config.require_project(c, name, "wrong", target)

    def test_confirmation_scope_separated(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(update_state, "DB", str(pathlib.Path(folder) / "requests.sqlite")):
            with patch.dict(os.environ, {"ASSISTANT_CONTOUR": "migration", "TEST_PULT_SPREADSHEET_ID": config.MIGRATION.pult_id}):
                update_state.start(1, 2, "ЖК МОД", "migration report")
                update_state.save("1:2", "ready", "{}")
            with patch.dict(os.environ, {"ASSISTANT_CONTOUR": "work", "TEST_PULT_SPREADSHEET_ID": config.WORK.pult_id}):
                self.assertIsNone(update_state.get("1:2"))
                self.assertFalse(update_state.claim_apply("1:2"))
                update_state.start(1, 3, "ЖК МОД", "work report")
                update_state.save("1:3", "ready", "{}")
                self.assertTrue(update_state.claim_apply("1:3"))
                self.assertFalse(update_state.claim_apply("1:3"))
            with patch.dict(os.environ, {"ASSISTANT_CONTOUR": "migration", "TEST_PULT_SPREADSHEET_ID": config.MIGRATION.pult_id}):
                self.assertEqual(update_state.get("1:2")["state"], "ready")
                self.assertIsNone(update_state.get("1:3"))

    def test_report_history(self):
        tree = ast.parse((ROOT / "gantt_sync.py").read_text(encoding="utf-8"))
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_confirmed_date_from_rows")
        ns = {"_date": lambda s: datetime.date.fromisoformat(s)}
        exec(compile(ast.Module(body=[node], type_ignores=[]), "gantt_sync.py", "exec"), ns)
        migration = "Подтверждённое сообщение в миграционном Telegram"
        work = "Подтверждённое сообщение в рабочем Telegram"
        pilot = "Подтверждённое сообщение в тестовом Telegram"
        rows = [["Дата", "Тип", "Источник"], ["2026-12-06", "Изменение", migration], ["2026-12-09", "Изменение", pilot]]
        read = ns["_confirmed_date_from_rows"]
        self.assertEqual(read(rows, (migration, work)), datetime.date(2026, 12, 6))
        rows.append(["2026-12-07", "Изменение", work])
        self.assertEqual(read(rows, (migration, work)), datetime.date(2026, 12, 7))


if __name__ == "__main__":
    unittest.main()
