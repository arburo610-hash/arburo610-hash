"""Offline regression checks for the Ostrov report evidence rules.
No Telegram, Google or OpenAI calls; use actual pure function bodies.
"""
import ast
import pathlib
import re
import unittest
from types import SimpleNamespace

SOURCE = (pathlib.Path(__file__).resolve().parents[1] / "project_updates.py").read_text(encoding="utf-8")
tree = ast.parse(SOURCE)
names = {"_quote_matches", "literal_completion_quote", "completion_diagnostic",
         "completion_evidence", "redundant_stage_note", "grounded_dependency",
         "advance_dependency_key", "redundant_advance_dependency", "question_evidence", "decision_evidence", "decision_key", "prepare_decision_content", "inspect_new_decision", "replace_decision_atomic", "waiting_evidence"}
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

    def test_full_sentence_quote_does_not_consume_following_sentence(self):
        report = ("Рабочий файл проекта в ArchiCAD создан. "
                  "Ответы заказчиков на анкету систематизированы и использованы при подготовке технического задания. "
                  "К разработке стилистической концепции приступлю после получения аванса второго этапа.")
        for quote in ("Рабочий файл проекта в ArchiCAD создан.",
                      "Ответы заказчиков на анкету систематизированы и использованы при подготовке технического задания."):
            self.assertTrue(completion(quote, report), quote)
        self.assertFalse(completion("К разработке стилистической концепции приступлю после получения аванса второго этапа.", report))

    def test_sentence_boundary_preserves_local_negation_and_questions(self):
        for quote, source in (
            ("файл создан.", "Файл еще не создан."), # nonliteral
            ("файл создан.", "Почти файл создан. Затем отправлю альбом."),
            ("файл создан", "Файл создан не полностью. Затем отправлю альбом."),
            ("файл создан.", "Не уверен, что файл создан. Следующий шаг согласование."),
            ("Файл создан?", "Файл создан? Потом подготовлю альбом."),
            ("Файл создан", "Файл создан? Потом подготовлю альбом."),
        ):
            self.assertFalse(completion(quote, source), (quote, source))
        self.assertTrue(completion("Альбом отправлен!", "Альбом отправлен! Теперь нужно дождаться ответа."))
        self.assertTrue(completion("Файл создан.", "Акт еще не подписан. Файл создан. Жду оплаты."))
        self.assertFalse(completion("Файл создан", "Файл создан частично, после получения материалов доделаю."))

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

    def test_literal_recovery_is_formatting_only(self):
        source = "Ответы заказчиков на анкету систематизированы и использованы при подготовке технического задания."
        recover = ns["literal_completion_quote"]
        exact = recover("«Ответы заказчиков  на анкету систематизированы.»", source)
        self.assertEqual(exact, "Ответы заказчиков на анкету систематизированы")
        self.assertTrue(completion(exact, source))
        self.assertEqual(recover("Ответы анкеты систематизированы", source), "")
        self.assertEqual(recover("Систематизировала ответы анкеты", source), "")
        self.assertEqual(ns["completion_diagnostic"]("", source), "цитата не указана")
        self.assertIn("не совпадает дословно", ns["completion_diagnostic"]("Ответы анкеты систематизированы", source))
        self.assertTrue(ns["completion_diagnostic"]("Файл создан", "Файл создан не полностью"))
        self.assertTrue(ns["completion_diagnostic"]("создам файл", "создам файл"))

    def test_redundant_stage_note_only_for_literal_duplicate(self):
        source = "Файл создан. Ответы систематизированы. Ожидаем оплаты."
        patch = SimpleNamespace(section="этапы", column="Блокер / примечание",
                                expected="Ожидаем подписания.",
                                value="Ожидаем подписания. Файл создан. Ответы систематизированы.")
        guard = ns["redundant_stage_note"]
        self.assertTrue(guard(patch, source, ["Файл создан.", "Ответы систематизированы."]))
        patch.value += " Ожидаем оплаты."
        self.assertFalse(guard(patch, source, ["Файл создан.", "Ответы систематизированы."]))
        patch.value = "Файл создан."
        self.assertFalse(guard(patch, source, ["Файл создан."]))

    def test_repeated_advance_dependency(self):
        guard = ns["redundant_advance_dependency"]
        patch = SimpleNamespace(section="задачи", column="Зависит от / ожидаем",
                                expected="Ожидаем оплаты аванса этапа 2 от заказчика.",
                                value="К разработке стилистической концепции приступлю после получения аванса второго этапа.")
        self.assertTrue(guard(patch))
        for changed in (
            "После получения аванса третьего этапа.",
            "После получения аванса второго этапа и подписания акта.",
            "После частичного получения аванса второго этапа.",
            "После получения аванса второго этапа до 10 декабря.",
            "Не после получения аванса второго этапа.",
            "После получения аванса второго этапа от поставщика.",
            "Аванс второго этапа получен.",
        ):
            patch.value = changed
            self.assertFalse(guard(patch), changed)
        patch.value = "После получения аванса второго этапа."
        patch.expected = "Ожидаем оплаты аванса этапа 2 от заказчика и подписания акта."
        self.assertFalse(guard(patch))

    def test_mod_accepted_planning(self):
        report = "Планировочные решения полностью отработаны, обсуждены с заказчиком и приняты."
        self.assertTrue(completion(report, report))
        for phrase in ("Планировка принята", "Решения обсуждены",
                       "Планировку отработала", "Вопросы решены"):
            self.assertTrue(completion(phrase, phrase), phrase)

    def test_mod_completion_guards(self):
        for quote, source in (
            ("решения приняты", "Не все решения приняты."),
            ("планировки отработаны", "Планировки отработаны частично."),
            ("решения обсуждены", "Решения обсуждены?"),
            ("планировка принята", "Если планировка принята, начнем работу."),
            ("решения приняты", "Решения пока не приняты."),
            ("отработала гостиную", "Планирую, чтобы отработала гостиную."),
            ("приняты", "Решения обсуждались."),
        ):
            self.assertFalse(completion(quote, source), (quote, source))

    def test_question_status_evidence(self):
        check = ns["question_evidence"]
        cases = [
            ("Решён", "Расположение гардеробной согласовано.", True),
            ("Решён", "Расположение гардеробной пока не согласовано.", False),
            ("Решён", "Этап 1 завершён.", False),
            ("Ожидаем", "Ожидаем ответ заказчицы по выбору квартиры.", True),
            ("Закрыт без решения", "Вопрос о дозамерах прежней квартиры потерял актуальность.", True),
            ("Закрыт без решения", "Возможно, вопрос потерял актуальность.", False),
            ("Закрыт без решения", "Заказчица рассматривает другую квартиру.", False),
        ]
        for value, evidence, expected in cases:
            with self.subTest(value=value, evidence=evidence):
                self.assertEqual(check(SimpleNamespace(value=value, evidence=evidence), evidence), expected)
        self.assertFalse(check(SimpleNamespace(value="Закрыт без решения",
            evidence="вопрос потерял актуальность"), "Возможно, вопрос потерял актуальность."))
        self.assertFalse(check(SimpleNamespace(value="Ожидаем", evidence="Жду ответ."), "Ответ получен."))

    def test_new_decision_evidence_and_duplicates(self):
        check = ns["inspect_new_decision"]
        report = "Заказчица согласовала светлую отделку."
        decision = SimpleNamespace(topic="Цвет отделки", content=report, evidence=report)
        check(decision, report, [])
        for records in (
            [{"Тема": "цвет отделки", "Решение / изменение": "Другой цвет"}],
            [{"Тема": "Палитра", "Решение / изменение": report.rstrip(".")}],
        ):
            with self.assertRaises(ValueError):
                check(decision, report, records)
        for quote in ("Заказчица хочет рассмотреть светлую отделку.",
                      "Заказчица пока не согласовала светлую отделку.",
                      "Возможно, заказчица согласовала светлую отделку.",
                      "Вероятно, заказчица согласовала светлую отделку.",
                      "Заказчица предварительно согласовала светлую отделку.",
                      "Кажется, заказчица согласовала светлую отделку.",
                      "Заказчица условно согласовала светлую отделку.",
                      "Заказчица согласовала светлую отделку?"):
            with self.assertRaises(ValueError):
                check(SimpleNamespace(topic="Цвет", content=quote, evidence=quote), quote, [])
        for content in ("=1+1", "Заказчица согласовала тёмную отделку."):
            with self.assertRaises(ValueError):
                check(SimpleNamespace(topic="Цвет", content=content, evidence=report), report, [])

    def test_live_mod_final_layout_approval(self):
        quote = "Заказчица согласовала итоговое планировочное решение по первоначальной квартире ЖК МОД."
        report = quote + " Это решение относится к первоначальному объекту. При смене квартиры его актуальность необходимо проверить отдельно."
        decision = SimpleNamespace(topic="Согласование итоговой планировки", content=quote, evidence=quote)
        old = {"ID": "MOD-R-020", "Тема": "Текущий статус планировочного решения",
               "Статус записи": "Актуально",
               "Решение / изменение": "Первое планировочное решение передано заказчице 21.09.2026; получены подробные комментарии. Следующая работа — внести правки и перейти к детальному обсуждению."}
        check = ns["inspect_new_decision"]
        check(decision, report, [old])
        duplicate = {"ID": "MOD-R-023", "Тема": "Итоговая планировка",
                     "Статус записи": "Актуально", "Решение / изменение": quote}
        with self.assertRaises(ValueError):
            check(decision, report, [old, duplicate])
        for rejected in ("Заказчица не согласовала итоговое планировочное решение.",
                         "Заказчица возможно согласовала итоговое планировочное решение.",
                         "Заказчица согласовала итоговое планировочное решение?"):
            with self.assertRaises(ValueError):
                check(SimpleNamespace(topic=decision.topic, content=rejected, evidence=rejected), rejected, [old])

    def test_live_mod_replacement_preview_uses_verified_source(self):
        quote = "По тестовой записи MOD-R-024 согласовано изменение: цвет контрольного образца — серый вместо белого."
        source = quote + " Прежнее решение заменено."
        old = {"ID": "MOD-R-024", "Тема": "ТЕСТ — цвет контрольного образца",
               "Статус записи": "Актуально", "Решение / изменение": "Цвет контрольного образца — белый."}
        decision = SimpleNamespace(topic=old["Тема"], content="Серый цвет контрольного образца.",
                                   evidence=quote, previous_id=old["ID"], previous_content=old["Решение / изменение"])
        ns["prepare_decision_content"](decision, source)
        self.assertEqual(decision.content, quote)
        self.assertEqual(decision.evidence, quote)
        ns["inspect_new_decision"](decision, source, [old])
        with self.assertRaises(ValueError):
            ns["inspect_new_decision"](decision, source, [{**old, "Статус записи": "Заменено"}])
        for bad in ("По тестовой записи MOD-R-024 не согласовано изменение: цвет контрольного образца — серый вместо белого.",
                    "По тестовой записи MOD-R-024 согласовано изменение: цвет контрольного образца — серый вместо белого?"):
            decision.evidence = bad
            decision.content = "Серый цвет."
            ns["prepare_decision_content"](decision, bad)
            self.assertEqual(decision.content, "Серый цвет.")
            with self.assertRaises(ValueError):
                ns["inspect_new_decision"](decision, bad, [old])

    def test_decision_replacement_and_stale_record(self):
        check = ns["inspect_new_decision"]
        report = "Заказчица согласовала светлую отделку вместо темной."
        old = {"ID": "MOD-R-023", "Тема": "Отделка",
               "Статус записи": "Актуально", "Решение / изменение": "Темная отделка"}
        decision = SimpleNamespace(topic="Отделка", content=report, evidence=report,
                                   previous_id="MOD-R-023", previous_content="Темная отделка")
        check(decision, report, [old])
        for records in ([], [{**old, "Статус записи": "Заменено"}],
                        [{**old, "Решение / изменение": "Другая отделка"}], [old, old]):
            with self.assertRaises(ValueError):
                check(decision, report, records)
        decision.evidence = decision.content = "Заказчица согласовала светлую отделку."
        with self.assertRaises(ValueError):
            check(decision, decision.evidence, [old])

    def test_repeated_replacement_preserves_historical_records(self):
        check = ns["inspect_new_decision"]
        report = "Заказчица согласовала нейтральную отделку вместо светлой."
        historical = {"ID": "MOD-R-023", "Тема": "Отделка",
                      "Статус записи": "Заменено", "Решение / изменение": "Темная отделка"}
        current = {"ID": "MOD-R-024", "Тема": "Отделка",
                   "Статус записи": "Актуально", "Решение / изменение": "Светлая отделка"}
        decision = SimpleNamespace(topic="Отделка", content=report, evidence=report,
                                   previous_id="MOD-R-024", previous_content="Светлая отделка")
        check(decision, report, [historical, current])
        with self.assertRaises(ValueError):
            check(decision, report, [historical, current,
                  {**current, "ID": "MOD-R-099"}])
        decision.content = "Заказчица согласовала нейтральную отделку"
        with self.assertRaises(ValueError):
            check(decision, report, [historical, current])

    def test_atomic_decision_replacement_payload(self):
        from unittest.mock import Mock, patch
        ws = Mock()
        ws.id = 42
        grid = [["ID", "Тема", "Статус записи", "Предыдущее решение ID"],
                ["MOD-R-023", "Отделка", "Актуально", ""],
                ["MOD-R-029", "Мебель", "Актуально", ""]]
        record = {"Тема": "Отделка", "Статус записи": "Актуально",
                  "Предыдущее решение ID": "MOD-R-023"}
        decision = SimpleNamespace(previous_id="MOD-R-023")
        with patch.dict(ns, {"sheets": SimpleNamespace(_cache={})}):
            ids = ns["replace_decision_atomic"](ws, grid, decision, record)
        self.assertEqual(ids, ["MOD-R-030"])
        ws.spreadsheet.batch_update.assert_called_once()
        requests = ws.spreadsheet.batch_update.call_args.args[0]["requests"]
        self.assertEqual(len(requests), 2)
        update = requests[0]["updateCells"]
        self.assertEqual(update["start"], {"sheetId": 42, "rowIndex": 1, "columnIndex": 2})
        self.assertEqual(update["rows"][0]["values"][0]["userEnteredValue"]["stringValue"], "Заменено")
        cells = requests[1]["appendCells"]["rows"][0]["values"]
        self.assertEqual([c["userEnteredValue"]["stringValue"] for c in cells],
                         ["MOD-R-030", "Отделка", "Актуально", "MOD-R-023"])

    def test_waiting_evidence_from_report(self):
        check = ns["waiting_evidence"]
        for phrase in ("Дальнейшая работа зависит от выбора квартиры.",
                       "Ожидаем ответ заказчицы.",
                       "Приступим после получения аванса."):
            self.assertTrue(check(phrase, phrase), phrase)
        for phrase in ("Возможно, работа зависит от выбора квартиры.",
                       "Не ожидаем ответа.",
                       "Ожидаем ответ?",
                       "Ответ получен."):
            self.assertFalse(check(phrase, phrase), phrase)
        self.assertFalse(check("Ожидаем ответ.", "Ответ получен."))

    def test_live_mod_waiting_and_redundant_dependency(self):
        report = ("Планировочные решения первого этапа полностью отработаны, обсуждены с заказчицей и приняты. "
                  "Дальнейшая работа зависит от выбора квартиры заказчицей и согласования новых условий сотрудничества. "
                  "До этого момента задача по проверке актуальности ранее разработанных материалов находится в ожидании.")
        quote = "До этого момента задача по проверке актуальности ранее разработанных материалов находится в ожидании."
        self.assertTrue(ns["waiting_evidence"](quote, report))
        for phrase in ("Задача не находится в ожидании.", "Возможно, задача находится в ожидании.",
                       "Задача находится в ожидании?"):
            self.assertFalse(ns["waiting_evidence"](phrase, phrase))
        self.assertTrue(completion("Планировочные решения первого этапа полностью отработаны, обсуждены с заказчицей и приняты.", report))
        patch = SimpleNamespace(section="задачи", column="Зависит от / ожидаем",
            expected="Зависит от выбора нового объекта заказчиком и согласования новых условий сотрудничества",
            value="Дальнейшая работа зависит от выбора квартиры заказчицей и согласования новых условий сотрудничества.")
        guard = ns["redundant_advance_dependency"]
        self.assertTrue(guard(patch))
        for changed in ("Дальнейшая работа зависит от выбора квартиры заказчицей.",
                        "Дальнейшая работа зависит от выбора квартиры заказчицей и согласования новых условий сотрудничества и оплаты аванса.",
                        "Дальнейшая работа не зависит от выбора квартиры заказчицей и согласования новых условий сотрудничества."):
            patch.value = changed
            self.assertFalse(guard(patch), changed)

    def test_negated_completion(self):
        self.assertFalse(completion("не передала планировку", "не передала планировку"))

class SpokenReportCommandTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        source = (pathlib.Path(__file__).resolve().parents[1] / "assistant_bot.py").read_text(encoding="utf-8")
        names = {"spoken_report_command", "handle_spoken_report_command", "report_mode", "report_mode_button", "project_update_draft"}
        module = ast.Module(body=[n for n in ast.parse(source).body
                                  if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                                  and n.name in names], type_ignores=[])
        self.ns = {"re": re, "allowed": lambda update: True,
                   "Update": object, "ContextTypes": SimpleNamespace(DEFAULT_TYPE=object)}
        exec(compile(module, "assistant_bot.py", "exec"), self.ns)

    def test_strict_commands(self):
        parse = self.ns["spoken_report_command"]
        for phrase, target in (("Обновить проект МОД.", "МОД"),
                               ("Начать отчёт по ЖК Острову", "ОСТРОВ"),
                               ("Обновить ОСТРОВ!", "ОСТРОВ"),
                               ("Обнови проект мод.", "МОД"),
                               ("Обнови МОД", "МОД"),
                               ("Обновим МОД", "МОД"),
                               ("Отчёт МОД", "МОД"),
                               ("Отчёт по МОД", "МОД"),
                               ("Отчёт по Острову", "ОСТРОВ"),
                               ("Начни отчёт по МОД", "МОД"),
                               ("Обнови проект ЖК Остров", "ОСТРОВ")):
            self.assertEqual(parse(phrase), ("start", target))
        self.assertEqual(parse("Отмена отчёта."), ("cancel", ""))
        self.assertEqual(parse("Отмени отчёт"), ("cancel", ""))
        for phrase in ("Обнови комод", "В новой моды", "Что сейчас по МОД?", "Дай сводку по всем проектам",
                       "Нужно обновить проект МОД после согласования",
                       "Обновить проект МОД. Планировка согласована.",
                       "Обнови проект МОД, планировка согласована.",
                       "Обновить проект Гранат", "Не обновлять проект МОД"):
            self.assertIsNone(parse(phrase), phrase)

    async def test_report_mode_routing(self):
        from unittest.mock import AsyncMock
        handle = self.ns["handle_spoken_report_command"]
        update = SimpleNamespace(message=SimpleNamespace(reply_text=AsyncMock()))
        context = SimpleNamespace(chat_data={})
        self.assertTrue(await handle(update, context, "Обнови проект мод."))
        self.assertEqual(context.chat_data["report_project"], "МОД")
        self.assertTrue(await handle(update, context, "Обновить проект ОСТРОВ"))
        self.assertEqual(context.chat_data["report_project"], "МОД")
        self.assertFalse(await handle(update, context, "Заказчица согласовала планировку."))
        self.assertTrue(await handle(update, context, "Отмена отчёта"))
        self.assertNotIn("report_project", context.chat_data)
        context.chat_data["visit"] = True
        self.assertFalse(await handle(update, context, "Обновить проект МОД"))
        self.assertNotIn("report_project", context.chat_data)
        context.chat_data.clear()
        self.ns["allowed"] = lambda update: False
        self.assertFalse(await handle(update, context, "Обновить проект МОД"))
        self.assertNotIn("report_project", context.chat_data)


    async def test_unified_commands_and_buttons(self):
        from unittest.mock import AsyncMock
        update = SimpleNamespace(message=SimpleNamespace(reply_text=AsyncMock()))
        context = SimpleNamespace(chat_data={})
        self.ns["command_args"] = lambda update: "МОД"
        self.ns["prepare_project_report"] = AsyncMock()
        from unittest.mock import Mock
        import project_menu
        rows = [{"Проект": "ЖК МОД", "Таблица управления": "https://docs.google.com/spreadsheets/d/mod/edit"}]
        contour = SimpleNamespace(projects={"ЖК МОД": "mod"})
        self.ns["menu_catalog"] = lambda: project_menu.catalog(rows, contour, True)
        self.ns["sheets"] = SimpleNamespace(find_project=lambda name: rows[0])
        self.ns["project_menu"] = project_menu
        self.ns["log"] = Mock()
        async def foreground(fn, *args):
            return fn(*args)
        self.ns["foreground_sheets"] = foreground
        await self.ns["project_update_draft"](update, context)
        self.assertEqual(context.chat_data["report_project"], "ЖК МОД")
        self.ns["command_args"] = lambda update: "ОСТРОВ"
        await self.ns["report_mode"](update, context)
        self.assertEqual(context.chat_data["report_project"], "ЖК МОД")
        query = SimpleNamespace(data="report_mode:ОСТРОВ", answer=AsyncMock(),
                                message=update.message)
        callback = SimpleNamespace(callback_query=query)
        await self.ns["report_mode_button"](callback, context)
        self.assertEqual(context.chat_data["report_project"], "ЖК МОД")
        query.data = "report_mode:cancel"
        await self.ns["report_mode_button"](callback, context)
        self.assertNotIn("report_project", context.chat_data)
        query.data = "report_mode:ОСТРОВ"
        await self.ns["report_mode_button"](callback, context)
        self.assertEqual(context.chat_data["report_project"], "ОСТРОВ")
        self.ns["command_args"] = lambda update: "МОД | Факты"
        await self.ns["project_update_draft"](update, context)
        self.ns["prepare_project_report"].assert_not_awaited()
        context.chat_data.clear()
        await self.ns["project_update_draft"](update, context)
        self.ns["prepare_project_report"].assert_awaited_once_with(update, context, "МОД", "Факты")
        context.chat_data["visit"] = True
        await self.ns["report_mode_button"](callback, context)
        self.assertNotIn("report_project", context.chat_data)


class ProjectionRetryTests(unittest.IsolatedAsyncioTestCase):
    async def test_quota_retry_only_projection(self):
        from unittest.mock import AsyncMock, Mock
        source = (pathlib.Path(__file__).resolve().parents[1] / "assistant_bot.py").read_text(encoding="utf-8")
        node = next(n for n in ast.parse(source).body
                    if isinstance(n, ast.AsyncFunctionDef) and n.name == "refresh_projection")
        quota = RuntimeError("quota exceeded")
        quota.response = SimpleNamespace(status_code=429)
        thread = AsyncMock(side_effect=[quota, quota, {"changed": True}])
        sleep = AsyncMock()
        scope = {"asyncio": SimpleNamespace(sleep=sleep), "background_sheets": thread, "log": Mock()}
        exec(compile(ast.Module(body=[node], type_ignores=[]), "assistant_bot.py", "exec"), scope)
        projection = Mock()
        result = await scope["refresh_projection"](projection)
        self.assertEqual(result, {"changed": True})
        self.assertEqual(thread.await_count, 3)
        self.assertEqual([x.args for x in sleep.await_args_list], [(65,), (130,)])
        self.assertTrue(all(x.args == (projection,) for x in thread.await_args_list))
        thread.reset_mock(side_effect=True)
        sleep.reset_mock()
        thread.side_effect = PermissionError("wrong contour")
        with self.assertRaises(PermissionError):
            await scope["refresh_projection"](projection)
        self.assertEqual(thread.await_count, 1)
        sleep.assert_not_awaited()
        thread.reset_mock(side_effect=True)
        thread.side_effect = quota
        with self.assertRaises(RuntimeError):
            await scope["refresh_projection"](projection)
        self.assertEqual(thread.await_count, 3)


    async def test_foreground_before_next_background_operation(self):
        import asyncio
        from unittest.mock import patch
        source = (pathlib.Path(__file__).resolve().parents[1] / "assistant_bot.py").read_text(encoding="utf-8")
        nodes = [n for n in ast.parse(source).body
                 if isinstance(n, ast.AsyncFunctionDef)
                 and n.name in {"foreground_sheets", "background_sheets"}]
        scope = {"asyncio": asyncio, "_SHEETS_OPERATION": asyncio.Lock(), "_FOREGROUND_WAITERS": 0}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "assistant_bot.py", "exec"), scope)
        entered = asyncio.Event()
        release = asyncio.Event()
        order = []
        async def worker(fn, *args):
            order.append(fn)
            if fn == "first":
                entered.set()
                await release.wait()
            return fn
        with patch.object(asyncio, "to_thread", side_effect=worker):
            first = asyncio.create_task(scope["background_sheets"]("first"))
            await entered.wait()
            manual = asyncio.create_task(scope["foreground_sheets"]("manual"))
            await asyncio.sleep(0)
            last = asyncio.create_task(scope["background_sheets"]("last"))
            await asyncio.sleep(0)
            self.assertEqual(order, ["first"])
            release.set()
            await asyncio.wait_for(asyncio.gather(first, manual, last), timeout=2)
            self.assertEqual(order, ["first", "manual", "last"])
            self.assertEqual(scope["_FOREGROUND_WAITERS"], 0)



if __name__ == "__main__":
    unittest.main()
