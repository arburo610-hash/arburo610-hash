"""Offline regression checks for the Ostrov report evidence rules.
No Telegram, Google or OpenAI calls; use actual pure function bodies.
"""
import ast
import pathlib
import unittest

SOURCE = (pathlib.Path(__file__).resolve().parents[1] / "project_updates.py").read_text(encoding="utf-8")
tree = ast.parse(SOURCE)
names = {"_quote_matches", "completion_evidence", "grounded_dependency"}
module = ast.Module(body=[n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names], type_ignores=[])
ns = {}
exec(compile(module, "project_updates.py", "exec"), ns)
completion = ns["completion_evidence"]
dependency = ns["grounded_dependency"]

REPORT = ("24 ноября передала заказчикам финальную планировку и альбом ТЗ. "
          "Первый этап условно завершён по содержанию. "
          "Ожидаю подписания акта и оплаты. "
          "После получения оплаты необходимо оформить финальный чек первого этапа "
          "и приступить к стилистической концепции.")

class ReportEvidenceTests(unittest.TestCase):
    def test_explicit_delivery_without_internal_id(self):
        self.assertTrue(completion("передала заказчикам финальную планировку и альбом ТЗ", REPORT))

    def test_generic_stage_completion_not_evidence(self):
        self.assertFalse(completion("Первый этап условно завершён по содержанию", REPORT))

    def test_invented_archicad_completion_rejected(self):
        self.assertFalse(completion("создала файл ArchiCAD", REPORT))

    def test_future_action_not_completion(self):
        self.assertFalse(completion("После получения оплаты необходимо оформить финальный чек", REPORT))

    def test_literal_payment_dependency(self):
        self.assertTrue(dependency("После получения оплаты",
            "После получения оплаты необходимо оформить финальный чек первого этапа", REPORT))

    def test_invented_additional_dependency(self):
        self.assertFalse(dependency("После получения оплаты и подписания акта",
            "После получения оплаты необходимо оформить финальный чек первого этапа", REPORT))

    def test_empty_evidence(self):
        self.assertFalse(completion("", REPORT))
        self.assertFalse(dependency("После получения оплаты", "", REPORT))

    def test_negated_completion(self):
        self.assertFalse(completion("не передала планировку", "не передала планировку"))

if __name__ == "__main__":
    unittest.main()
