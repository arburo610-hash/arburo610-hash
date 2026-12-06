"""Ensure a brief never invents tasks for inaccessible projects."""
import sys
import importlib.util
from unittest.mock import MagicMock
import unittest
from pathlib import Path
from unittest.mock import patch

# GitHub offline checks do not install runtime Google, audio or Pydantic deps.
# Load the isolated preflight module with mocks for its external dependencies.
module_path = Path(__file__).resolve().parents[1] / "brief_snapshot.py"
spec = importlib.util.spec_from_file_location("brief_snapshot_unit", module_path)
brief_snapshot = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {"reminders": MagicMock(), "sheets": MagicMock()}):
    spec.loader.exec_module(brief_snapshot)


class BriefSnapshotTests(unittest.TestCase):
    def test_inaccessible_project_is_marked_not_assumed_empty(self):
        projects = [
            {"Проект": "ЖК МОД", "Статус": "В работе", "Текущий этап / период": "Этап 2"},
            {"Проект": "ЖК ОСТРОВ", "Статус": "Ожидание подписания и оплаты",
             "Активные задачи": "5"},
        ]
        def fake_read(name, section, only_open=False):
            if name == "ЖК ОСТРОВ":
                raise PermissionError("permission denied")
            return {"записи": [{"№": "2", "Статус выполнения работ": "В работе"}]}
        with patch.object(brief_snapshot.sheets, "list_projects", return_value=projects), \
             patch.object(brief_snapshot.sheets, "pult_read_source", return_value="ТЕСТОВЫЙ Пульт"), \
             patch.object(brief_snapshot.sheets, "read_project_section", side_effect=fake_read), \
             patch.object(brief_snapshot.reminders, "find", return_value=[]):
            snapshot = brief_snapshot.gather()
        island = snapshot["проекты"][1]
        self.assertIn("неполный", island["доступ"])
        self.assertEqual(island["разделы"]["задачи"]["записи"], [])
        self.assertEqual(island["разделы"]["задачи"]["состояние"], "недоступен")
        self.assertEqual(island["сведения_пульта"]["Активные задачи"], "5")
        self.assertIn("ТЕСТОВЫЙ БРИФ", brief_snapshot.prompt(snapshot))

    def test_old_today_text_is_not_due_today(self):
        today = __import__("datetime").date(2026, 11, 4)
        for task_id, old_due in [
            ("MOD-T-012", "28.09.2026"),
            ("MOD-T-017", "02.10.2026"),
            ("TASK-021", "26.10–01.11.2026")
        ]:
            task = brief_snapshot._annotate_task({
                "ID": task_id, "Срок": old_due,
                "Следующий шаг": "Провести созвон сегодня"
            }, today)
            self.assertFalse(task["Срок приходится на дату брифа"])
            self.assertIn("В ПРОШЛОМ", task["Проверка даты для брифа"])
            self.assertIn("историческое", task["Предупреждение о старой формулировке"])

    def test_current_explicit_date_can_be_due_today(self):
        today = __import__("datetime").date(2026, 11, 4)
        task = brief_snapshot._annotate_task({
            "ID": "X", "Срок": "04.11.2026", "Следующий шаг": "Проверить сегодня"
        }, today)
        self.assertTrue(task["Срок приходится на дату брифа"])
        self.assertNotIn("Предупреждение о старой формулировке", task)

    def test_missing_date_is_not_due_today(self):
        today = __import__("datetime").date(2026, 11, 4)
        task = brief_snapshot._annotate_task({
            "ID": "X", "Срок": "", "Следующий шаг": "Сделать сегодня"
        }, today)
        self.assertFalse(task["Срок приходится на дату брифа"])

    def test_brief_intent(self):
        for phrase in ("Подготовь актуальный управленческий отчёт по всем моим активным проектам",
                       "Дай сводку по всем проектам", "сводка", "утренний бриф"):
            self.assertTrue(brief_snapshot.is_brief_request(phrase), phrase)
        for phrase in ("Запиши отчёт по всем проектам", "Что по ЖК МОД?",
                       "Отправь отчёт по всем проектам", "Фото обоев"):
            self.assertFalse(brief_snapshot.is_brief_request(phrase), phrase)

    def test_spoken_brief_variants_and_marker(self):
        for phrase in ("Подготовь управленческий отчёт",
                       "Сделай отчёт по моим текущим проектам",
                       "Расскажи как обстоят дела во всех проектах",
                       "Расскажи что мне делать дальше по каждому проекту",
                       "Составь актуальную сводку",
                       "Подготовь отчет по всем активным проектам и скажи что мне нужно сделать"):
            self.assertTrue(brief_snapshot.is_brief_request(phrase), phrase)
        for phrase in ("Обнови статус всех проектов", "Подготовь отчёт заказчику по всем проектам",
                       "Сделай отчёт по ЖК МОД", "Управленческий отчёт по ЖК ОСТРОВ"):
            self.assertFalse(brief_snapshot.is_brief_request(phrase), phrase)
        self.assertEqual(brief_snapshot.mark_verified_brief("Ответ", {"тестовый_бриф": True}),
                         "БРИФ v4.1 | Проверенный снимок | ТЕСТОВЫЙ\nОтвет")

    def test_stage_number_inflections(self):
        for label in ("Этап 1", "Подготовка к этапу 1", "Подготовка этапа 1",
                      "Работа над этапом 1", "1. Планировка"):
            self.assertEqual(brief_snapshot._stage_number(label), 1, label)
        self.assertIsNone(brief_snapshot._stage_number("Вне этапа"))

    def test_task_categories(self):
        today = __import__("datetime").date(2026, 12, 5)
        stage = {"№": "1", "Статус выполнения работ": "Работы выполнены"}
        prep = brief_snapshot._annotate_task({
            "Этап": "Подготовка к этапу 1", "Задача": "Создать файл проекта",
            "Ответственный": "Я", "Статус": "Не начата"
        }, today, [stage])
        self.assertIn("не повторять", prep["Категория для брифа"])
        ready = brief_snapshot._annotate_task({
            "Этап": "Этап 2", "Задача": "Доработать эскизы", "Ответственный": "Я"
        }, today)
        self.assertIn("кандидат на выполнение", ready["Категория для брифа"])
        waiting = brief_snapshot._annotate_task({
            "Этап": "Этап 1", "Задача": "Оформить чек", "Ответственный": "Я",
            "Зависит от / ожидаем": "Ожидаем оплаты"
        }, today, [stage])
        self.assertIn("ожидание", waiting["Категория для брифа"])
        self.assertFalse(ready["Срок приходится на дату брифа"])

    def test_test_source_uses_override_for_each_project(self):
        projects = [{"Проект": "ЖК ОСТРОВ", "Статус": "В работе"},
                    {"Проект": "Другой", "Статус": "В работе"}]
        with patch.object(brief_snapshot.sheets, "list_projects", return_value=projects), patch.object(brief_snapshot.sheets, "pult_read_source", return_value="ТЕСТОВЫЙ Пульт"), patch.object(brief_snapshot.sheets, "_test_override_id", side_effect=lambda p: "test" if p["Проект"] == "ЖК ОСТРОВ" else None), patch.object(brief_snapshot.sheets, "read_project_section", return_value={"записи": []}), patch.object(brief_snapshot.reminders, "find", return_value=[]):
            snapshot = brief_snapshot.gather()
        self.assertEqual(snapshot["проекты"][0]["источник"], "тестовая копия проекта")
        self.assertIn("без тестовой подмены", snapshot["проекты"][1]["источник"])

    def test_selection_separates_review_and_prioritizes_current_stage(self):
        today = __import__("datetime").date(2026, 12, 5)
        stages = [{"№": "1", "Статус выполнения работ": "Работы выполнены"},
                  {"№": "2", "Статус выполнения работ": "В работе"}]
        def task(id, stage, title, **extra):
            return brief_snapshot._annotate_task(dict(
                {"ID": id, "Этап": stage, "Задача": title, "Ответственный": "Я",
                 "Статус": "Не начата"}, **extra), today, stages)
        tasks = [task("OLD", "Подготовка к этапу 1", "Создать файл проекта"),
                 task("LATER", "Этап 3", "Дозамеры"),
                 task("CURRENT", "Этап 2", "Эскизы"),
                 task("WAIT", "Этап 2", "Начать работу", **{"Зависит от / ожидаем": "Ожидаем оплаты"})]
        snap = {"проекты": [
            {"проект": "Архив", "сведения_пульта": {"Статус": "Завершён"}},
            {"проект": "Активный", "сведения_пульта": {"Статус": "В работе"},
             "разделы": {"этапы": {"записи": stages, "состояние": "доступен"},
                         "задачи": {"записи": tasks, "состояние": "доступен"},
                         "вопросы": {"записи": [], "состояние": "доступен"}}}]}
        result = brief_snapshot.select_brief(snap)
        project = result["активные"][0]
        self.assertEqual(project["мои кандидаты"][0]["ID"], "CURRENT")
        self.assertNotIn("OLD", [x["ID"] for x in project["мои кандидаты"]])
        self.assertEqual(project["сверка (только проверить, не исполнять)"][0]["ID"], "OLD")
        self.assertEqual(project["условные действия"][0]["ID"], "WAIT")
        self.assertEqual(result["архив"][0]["проект"], "Архив")
        self.assertEqual(result["фокус (кандидаты или сверка, не план дня)"][0]["ID"], "CURRENT")

    def test_mod_waiting_and_completed_stage_review(self):
        today = __import__("datetime").date(2026, 12, 6)
        stages = [{"№": "1", "Статус выполнения работ": "Работы выполнены"}]
        def task(title, **extra):
            return brief_snapshot._annotate_task(dict(
                {"Этап": "Этап 1", "Задача": title, "Ответственный": "Я",
                 "Статус": "Не начата"}, **extra), today, stages)
        old = task("Обсудить планировочное решение")
        self.assertIn("сверить", old["Категория для брифа"])
        document = task("Подготовить акт")
        self.assertIn("кандидат на выполнение", document["Категория для брифа"])
        waiting = task("Проверить актуальность материалов",
                       **{"Зависит от / ожидаем": "Зависит от выбора квартиры",
                          "Срок": "06.12.2026"})
        self.assertIn("ожидание", waiting["Категория для брифа"])
        self.assertFalse(waiting["Срок приходится на дату брифа"])
        stale_wait = task("Доработать эскизы", **{"Статус": "Ожидание",
                          "Срок": "01.10.2026"})
        self.assertIn("ожидание", stale_wait["Категория для брифа"])

    def test_live_mod_and_ostrov_blocked_candidates(self):
        today = __import__("datetime").date(2026, 12, 6)
        mod_stages = [{"№": "1", "Статус выполнения работ": "Работы выполнены",
                       "Блокер / примечание": "В связи с возможной сменой квартиры дальнейшая работа зависит от выбора нового объекта заказчиком и согласования новых условий сотрудничества."}]
        ost_stages = [{"№": "1", "Статус этапа": "Не начат", "Аванс": "Не получен"}]
        def make_task(id, stage, title, dep, stages):
            return brief_snapshot._annotate_task({
                "ID": id, "Этап": stage, "Задача": title,
                "Ответственный": "Я", "Статус": "Не начата",
                "Зависит от / ожидаем": dep}, today, stages)
        mod_tasks = [
            make_task("MOD-T-009", "Этап 3", "Перед началом этапа 3 выполнить дозамеры помещений",
                      "Доступ в квартиру / получение ключей", mod_stages),
            make_task("MOD-TEST", "Этап 2", "Проработать эскизы", "", mod_stages)]
        ost_tasks = [
            make_task("OST-T-004", "Подготовка к этапу 1", "Создать файл проекта в ArchiCAD",
                      "Исходные обмеры / имеющиеся планы", ost_stages),
            make_task("OST-TEST", "Этап 1", "Разработать планировку", "", ost_stages)]
        def project(name, status, stages, tasks):
            return {"проект": name, "сведения_пульта": {"Статус": status},
                    "разделы": {k: {"состояние": "доступен", "записи": v}
                                for k, v in (("этапы", stages), ("задачи", tasks), ("вопросы", []))}}
        result = brief_snapshot.select_brief({"проекты": [
            project("ЖК МОД", "В работе", mod_stages, mod_tasks),
            project("ЖК ОСТРОВ", "Ожидание подписания и оплаты", ost_stages, ost_tasks)]})
        for row in result["активные"]:
            self.assertEqual(row["мои кандидаты"], [])
            self.assertEqual(len(row["условные действия"]), 2)
            self.assertTrue(row["условие дальнейшей работы"])
        self.assertEqual(result["фокус (кандидаты или сверка, не план дня)"], [])
        self.assertEqual(result["назначено на сегодня в проверенной выборке"], 0)
        rendered = brief_snapshot.render_brief({"проекты": [
            project("ЖК МОД", "В работе", mod_stages, mod_tasks),
            project("ЖК ОСТРОВ", "Ожидание подписания и оплаты", ost_stages, ost_tasks)]})
        for block in rendered.split("Мои кандидаты (проверить актуальность):")[1:]:
            self.assertNotIn("-T-", block.split("Ожидания / условия")[0])
            self.assertIn("Не выделены", block.split("Ожидания / условия")[0])
        self.assertIn("MOD-T-009", rendered)
        self.assertIn("OST-T-004", rendered)

    def test_closed_without_resolution_excluded(self):
        rows, count = brief_snapshot._meaningful_rows({"записи": [
            {"ID": "Q1", "Статус": "Закрыт без решения"},
            {"ID": "Q2", "Статус": "Открыт"}]}, "вопросы", 35)
        self.assertEqual(count, 1)
        self.assertEqual(rows[0]["ID"], "Q2")

    def test_historical_dependency_does_not_hide_review(self):
        today = __import__("datetime").date(2026, 12, 6)
        for id, title, dep in [
            ("TASK-001", "Оформить ведомость", "Ведомость по плитке отправлена заказчице"),
            ("TASK-005", "Заполнить ведомость", "Ведомость по плитке уже отправлена заказчице"),
            ("TASK-010", "Отправить просчёт по дверям", "Количество по дверям внесено; остаётся согласовать производителя"),
        ]:
            row = brief_snapshot._annotate_task({"ID": id, "Задача": title,
                "Этап": "3. Рабочая документация", "Ответственный": "Я",
                "Статус": "В работе", "Срок": "29.09.2026",
                "Зависит от / ожидаем": dep}, today)
            self.assertTrue(row["Категория для брифа"].startswith("сверить"), id)
            self.assertFalse(row["Срок приходится на дату брифа"])
        old = brief_snapshot._annotate_task({"ID": "MOD-T-001",
            "Задача": "Собрать исходные материалы для ТЗ", "Этап": "Этап 1",
            "Ответственный": "Я", "Статус": "Не начата",
            "Зависит от / ожидаем": "Получены ФИО и адрес; часть материалов ещё нужно собрать"},
            today, [{"№": "1", "Статус выполнения работ": "Работы выполнены"}])
        self.assertTrue(old["Категория для брифа"].startswith("сверить"))
        wait = brief_snapshot._annotate_task({"ID": "MOD-T-022", "Задача": "Проверить материалы",
            "Этап": "Этап 1", "Статус": "Ожидание", "Ответственный": "Я",
            "Зависит от / ожидаем": "Зависит от выбора нового объекта"},
            today, [{"№": "1", "Статус выполнения работ": "Работы выполнены"}])
        self.assertTrue(wait["Категория для брифа"].startswith("ожидание"))

    def test_completed_project_not_queried(self):
        with patch.object(brief_snapshot.sheets, "list_projects", return_value=[
            {"Проект": "ЖК Талисман", "Статус": "Завершён"}
        ]), patch.object(brief_snapshot.sheets, "pult_read_source", return_value="ТЕСТОВЫЙ Пульт"), \
             patch.object(brief_snapshot.sheets, "read_project_section") as read, \
             patch.object(brief_snapshot.reminders, "find", return_value=[]):
            result = brief_snapshot.gather()
        read.assert_not_called()
        self.assertIn("не проверялся", result["проекты"][0]["доступ"])


if __name__ == "__main__":
    unittest.main()
