"""Retired entrypoints cannot perform external reads or writes."""
import ast
import pathlib
import unittest
from unittest.mock import MagicMock

BASE = pathlib.Path(__file__).resolve().parents[1]


class RetiredPultTests(unittest.TestCase):
    def test_retired_entrypoints_fail_before_external_calls(self):
        tree = ast.parse((BASE / "pult_sync.py").read_text(encoding="utf-8"))
        funcs = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                 and node.name in ("draft", "apply")]
        fake = MagicMock()
        ns = {"PultProposal": object, "sheets": fake}
        exec(compile(ast.Module(body=funcs, type_ignores=[]), "pult_sync.py", "exec"), ns)
        with self.assertRaises(PermissionError):
            ns["draft"]()
        with self.assertRaises(PermissionError):
            ns["apply"](object())
        self.assertEqual(fake.mock_calls, [])

    def test_startup_validates_before_telegram_construction(self):
        tree = ast.parse((BASE / "assistant_bot.py").read_text(encoding="utf-8"))
        main = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "main")
        fake = MagicMock()
        fake._active_contour.side_effect = PermissionError("wrong contour")
        app = MagicMock()
        ns = {"sheets": fake, "Application": app}
        exec(compile(ast.Module(body=[main], type_ignores=[]), "assistant_bot.py", "exec"), ns)
        with self.assertRaises(PermissionError):
            ns["main"]()
        fake._active_contour.assert_called_once_with()
        self.assertEqual(app.mock_calls, [])
