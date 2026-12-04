"""Offline regression checks for the Ostrov report evidence rules.
No Telegram, Google or OpenAI calls; use actual pure function bodies.
"""
import ast
import pathlib
import re
import unittest

SOURCE = (pathlib.Path(__file__).resolve().parents[1] / "project_updates.py").read_text(encoding="utf-8")
tree = ast.parse(SOURCE)
names = {"_quote_matches", "completion_evidence", "grounded_dependency"}
module = ast.Module(body=[n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names], type_ignores=[])
ns = {"re": re}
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

    def test_passive_forms_from_spoken_report(self):
        report = ("Рабочий файл проекта в ArchiCAD создан. "
                  "Ответы заказчиков на анкету систематизированы и использованы при подготовке технического задания. "
                  "К разработке стилистической концепции приступлю после получения аванса второго этапа.")
        for quote in ("Рабочий файл проекта в ArchiCAD создан",
                      "Ответы заказчиков на анкету систематизированы"):
            self.assertTrue(completion(quote, report), quote)
        self.assertFalse(completion("К разработке стилистической концепции приступлю", report))

    def test_passive_and_active_forms(self):
        for phrase in ("Файл создан", "Файл создала", "Документы подготовлены",
                       "Планировка согласована", "Альбом отправлен", "Обмеры получены",
                       "Ответы систематизированы", "Материалы собраны", "Ведомость заполнена"):
            self.assertTrue(completion(phrase, phrase), phrase)

    def test_partial_future_and_negation_cannot_be_hidden_by_quote(self):
        for quote, source in (
            ("файл создан", "Файл создан не полностью"),
            ("создала файл", "Почти создала файл"),
            ("создала файл", "Не создала файл"),
            ("систематизированы", "Ответы систематизированы частично"),
            ("подготовила альбом", "Планирую, чтобы подготовила альбом"),
            ("отправлен", "Альбом пока не отправлен"),
            ("приступила к разработке", "Приступила к разработке планировки"),
            ("подготовить файл", "Нужно подготовить файл"),
            ("работы выполнены", "Этап 1: работы выполнены"),
        ):
            self.assertFalse(completion(quote, source), (quote, source))

    def test_negated_completion(self):
        self.assertFalse(completion("не передала планировку", "не передала планировку"))

if __name__ == "__main__":
    unittest.main()
