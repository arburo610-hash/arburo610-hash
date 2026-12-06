"""Offline checks for test-only Ostrov Gantt synchronization."""
import datetime
import importlib.util
import os
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import contour_config

fake_sheets = types.ModuleType("sheets")
fake_sheets._active_contour = lambda: contour_config.PILOT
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

    def test_last_update_uses_confirmed_journal_not_poll_time(self):
        ws = MagicMock()
        ws.get_all_values.return_value = [
            ["Дата", "Тип", "Источник"],
            ["04.12.2026", "Изменение", "Подтверждённое сообщение в тестовом Telegram"],
            ["05.12.2026", "Изменение", "Подтверждённое сообщение в тестовом Telegram"],
            ["06.12.2026", "Заметка", "Подтверждённое сообщение в тестовом Telegram"],
            ["07.12.2026", "Изменение", "Неподтверждённый черновик"]
        ]
        self.assertEqual(mod._last_confirmed_report_date(ws), datetime.date(2026, 12, 5))
        ws.get_all_values.return_value = ws.get_all_values.return_value[:1]
        self.assertIsNone(mod._last_confirmed_report_date(ws))

    def test_summary_repairs_stale_date_without_rewriting_counts(self):
        client, book, panel, journal, ws = [MagicMock() for _ in range(5)]
        client.open_by_key.side_effect = lambda key: book if key == mod.TEST else MagicMock(worksheet=lambda name: ws)
        book.worksheet.side_effect = lambda name: panel if name == "00 Панель" else journal
        panel.get.return_value = [
            ["Проект", mod.PROJECT, "", "Активные задачи", "3"],
            ["Статус проекта", "Ожидаем подписания", "", "В ожидании", "0"],
            ["Текущий этап", "Этап 1", "", "Блокирующие вопросы", "0"],
            ["План завершения этапа", "24.11.2026", "", "Актуальные решения", "1"]
        ]
        journal.get_all_values.return_value = [
            ["Дата", "Тип", "Источник"],
            ["05.12.2026", "Изменение", "Подтверждённое сообщение в тестовом Telegram"]
        ]
        book.values_batch_get.side_effect = lambda *args, **kwargs: {"valueRanges": [
            {"values": panel.get.return_value}, {"values": journal.get_all_values.return_value}]}
        headers = ["Проект","Статус","Текущий этап / период","Ближайший срок",
                   "Активные задачи","В ожидании","Блокеры","Актуальные решения",
                   "Таблица управления","В общем брифе","Последнее обновление"]
        row = [mod.PROJECT, "Ожидаем подписания", "Этап 1", "24.11.2026",
               "3", "0", "0", "1", mod.TEST, "Да", "04.11.2026"]
        def read(address, **kwargs):
            if address == "A1:K30": return [headers, row]
            if address == "B2:K2": return [row[1:]]
            if address == "A2:K2": return [row]
            if address == "K2": return [["05.12.2026"]]
            raise AssertionError(address)
        ws.get.side_effect = read
        sent = []
        def mutate_ranges(changes, **kwargs):
            sent.extend(dict(change) for change in changes)
            # Match gspread's in-place qualification of supplied ranges.
            for change in changes:
                change["range"] = "'Проекты'!" + change["range"]
        ws.batch_update.side_effect = mutate_ranges
        with patch.object(mod, "_guard", return_value=(contour_config.PILOT, mod.TEST)), patch.object(mod.sheets, "_gc", return_value=client, create=True), \
             patch.object(mod.sheets, "_test_override_id", return_value=mod.TEST, create=True), \
             patch.object(mod.sheets, "_cache", {}, create=True):
            self.assertTrue(mod.sync_summary()["changed"])
            ws.batch_update.assert_called_once()
            self.assertEqual(sent, [{"range": "K2", "values": [["05.12.2026"]]}])
            row[10] = "05.12.2026"
            ws.batch_update.reset_mock()
            self.assertFalse(mod.sync_summary()["changed"])
            ws.batch_update.assert_not_called()

    def test_active_pause_retains_explicit_forecast_status(self):
        ws = MagicMock()
        ws.get_all_values.return_value = [
            ["Этап №", "Начало паузы", "Дата возобновления", "Статус", "Влияет на прогноз"],
            ["1", "10.11.2020", "", "Активна", "Да"],
            ["2", "10.11.2020", "", "Активна", "Нет"],
            ["3", "10.11.2020", "13.11.2020", "Завершена", "Да"]
        ]
        active = set()
        pauses = mod._pauses(ws, active)
        self.assertEqual(active, {1})
        src = {"План: старт": "03.11.2026", "План: завершение": "24.11.2026",
               "Прогноз: старт": "03.11.2026", "Прогноз: конец": ""}
        result = mod._projection(src, self.weeks, pauses[1], active_pause=True)
        self.assertEqual(result["pred_end"], "На паузе")
        self.assertEqual(result["end"], "24.11.2026")
        src["Прогноз: конец"] = "27.11.2026"
        result = mod._projection(src, self.weeks, [], active_pause=False)
        self.assertEqual(result["pred_end"], "27.11.2026")
        self.assertEqual(result["end"], "24.11.2026")

    def test_mod_guard_rejects_working_project_and_unknown_project(self):
        env = {"TEST_PULT_SPREADSHEET_ID": mod.PULT, "PULT_SYNC_ENABLED": "true"}
        record = {"Проект": mod.MOD_PROJECT, "Таблица управления": mod.MOD_PRODUCTION}
        with patch.dict(mod.os.environ, env, clear=True), \
             patch.object(mod.sheets, "_pult_read_id", return_value=mod.PULT), \
             patch.object(mod.sheets, "find_project", return_value=record):
            with self.assertRaises(PermissionError):
                mod._guard(mod.MOD_PROJECT)
            with self.assertRaises(PermissionError):
                mod._guard("Другой проект")
            record["Таблица управления"] = mod.MOD_TEST
            mod._guard(mod.MOD_PROJECT)

    def test_mod_summary_updates_only_its_row(self):
        client, book, panel, journal, ws = [MagicMock() for _ in range(5)]
        client.open_by_key.side_effect = lambda key: book if key == mod.MOD_TEST else MagicMock(worksheet=lambda name: ws)
        book.worksheet.side_effect = lambda name: panel if name == "00 Панель" else journal
        panel.get.return_value = [
            ["Проект", mod.MOD_PROJECT, "", "Активные задачи", "12"],
            ["Статус проекта", "В работе", "", "В ожидании", "0"],
            ["Текущий этап", "Этап 2", "", "Блокирующие вопросы", "16"],
            ["План завершения этапа", "Не задан", "", "Актуальные решения", "20"]
        ]
        journal.get_all_values.return_value = [["Дата", "Тип", "Источник"]]
        book.values_batch_get.side_effect = lambda *args, **kwargs: {"valueRanges": [
            {"values": panel.get.return_value}, {"values": journal.get_all_values.return_value}]}
        headers = ["Проект","Статус","Текущий этап / период","Ближайший срок",
                   "Активные задачи","В ожидании","Блокеры","Актуальные решения","Таблица управления",
                   "В общем брифе","Последнее обновление"]
        row = [mod.MOD_PROJECT, "В работе", "Старый этап", "Старый срок",
               "11", "0", "16", "20", mod.MOD_TEST, "Да", "04.11.2026"]
        other = [mod.PROJECT, "", "", "", "3", "0", "0", "1", mod.TEST, "Да", "05.12.2026"]
        expected = ["В работе", "Этап 2", "Не задан", 12, 0, 16, 20]
        def read(address, **kwargs):
            if address == "A1:K30": return [headers, other, row]
            if address == "B3:K3": return [row[1:]]
            if address == "A3:K3": return [row]
            if address == "B3:H3": return [[str(v) for v in expected]]
            raise AssertionError(address)
        ws.get.side_effect = read
        with patch.object(mod, "_guard", return_value=(contour_config.PILOT, mod.MOD_TEST)), patch.object(mod.sheets, "_gc", return_value=client, create=True), \
             patch.object(mod.sheets, "_test_override_id", return_value=mod.MOD_TEST, create=True), \
             patch.object(mod.sheets, "_cache", {}, create=True):
            self.assertTrue(mod.sync_mod_summary()["changed"])
            ws.batch_update.assert_called_once_with([{"range": "B3:H3", "values": [expected]}], raw=True)
            row[1:8] = [str(v) for v in expected]
            ws.batch_update.reset_mock()
            ws.get.reset_mock()
            self.assertFalse(mod.sync_mod_summary()["changed"])
            ws.batch_update.assert_not_called()
            ws.get.assert_called_once_with("A1:K30", value_render_option="FORMATTED_VALUE")
            self.assertEqual(book.values_batch_get.call_count, 2)
            book.worksheet.assert_not_called()

    def test_migration_guard_checks_exact_target(self):
        profile = contour_config.MIGRATION
        target = profile.projects[mod.PROJECT]
        record = {"Проект": mod.PROJECT, "Таблица управления": target}
        with patch.dict(mod.os.environ, {"PULT_SYNC_ENABLED": "true"}, clear=True), \
             patch.object(mod.sheets, "_active_contour", return_value=profile), \
             patch.object(mod.sheets, "_pult_read_id", return_value=profile.pult_id), \
             patch.object(mod.sheets, "find_project", return_value=record):
            self.assertEqual(mod._guard(), (profile, target))
            record["Таблица управления"] = mod.TEST
            with self.assertRaises(PermissionError):
                mod._guard()
            with self.assertRaises(PermissionError):
                mod._guard("ЖК Братьев Гранат")

    def test_mod_gantt_only_updates_derived_cells(self):
        profile = contour_config.MIGRATION
        target = profile.projects[mod.MOD_PROJECT]
        client, book, panel, gantt = [MagicMock() for _ in range(4)]
        client.open_by_key.side_effect = lambda key: book if key == target else MagicMock(worksheet=lambda name: gantt)
        book.worksheet.return_value = panel
        panel.get_all_values.return_value = [
            ["№", "Этап", "План: старт", "План: завершение", "Факт: старт",
             "Факт: завершение", "Статус этапа", "Аванс", "Акт", "Статус выполнения работ"],
            ["1", "Планировка", "", "", "", "", "В работе", "Получен", "Не подписан", "Работы выполнены"],
            ["2", "Концепция", "", "", "", "", "Не начат", "Не получен", "Не подписан", ""],
            ["3", "Мебель", "", "", "", "", "Не начат", "Не получен", "Не подписан", ""],
        ]
        rows = [
            [mod.MOD_PROJECT, str(i), title, "", "", "", "", status, "", advance,
             "Не подписан", "Нет плановых дат", "Открыть источник"]
            for i, title, status, advance in [(1, "Планировка", "В работе", "Получен"),
                                             (2, "Концепция", "Не начат", "Не получен"),
                                             (3, "Мебель", "Не начат", "Не получен")]
        ]
        desired = ["", "", "", "", "В работе", "Работы выполнены",
                   "Получен", "Не подписан", "Нет плановых дат"]
        written = []
        def read(address, **kwargs):
            if address == "A3:M3":
                return [["Проект", "№", "Этап из таблицы", "План: старт", "План: финиш",
                         "Факт: старт", "Факт: финиш", "Статус этапа", "Статус работ",
                         "Аванс", "Акт", "Даты", "Источник"]]
            if address == "A4:AE6":
                return rows
            if address == "M4:M6":
                return [[f'=HYPERLINK("https://docs.google.com/spreadsheets/d/{target}/edit";"Открыть источник")']] * 3
            if address == "D4:L4":
                return [desired if written else rows[0][3:12]]
            raise AssertionError(address)
        gantt.get.side_effect = read
        def write(changes, **kwargs):
            written.extend(changes)
            rows[0][3:12] = desired
        gantt.batch_update.side_effect = write
        with patch.object(mod, "_guard", return_value=(profile, target)), \
             patch.object(mod, "_weeks", return_value=self.weeks), \
             patch.object(mod.sheets, "_gc", return_value=client, create=True), \
             patch.object(mod.sheets, "_cache", {}, create=True):
            self.assertTrue(mod.sync_mod_gantt()["changed"])
            self.assertEqual(written, [{"range": "D4:L4", "values": [desired]}])
            self.assertFalse(mod.sync_mod_gantt()["changed"])
            gantt.batch_update.assert_called_once()

    def test_test_only_pult_guard(self):
        with patch.dict(mod.os.environ, {"TEST_PULT_SPREADSHEET_ID": "wrong"}, clear=True):
            with self.assertRaises(PermissionError):
                mod._guard()


if __name__ == "__main__":
    unittest.main()
