"""Offline integration checks for Sheets routing (no Google calls)."""
import importlib.util
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import contour_config as c
spec = importlib.util.spec_from_file_location("isolated_sheets", Path(__file__).resolve().parents[1] / "sheets.py")
s = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {"gspread": types.ModuleType("gspread")}):
    spec.loader.exec_module(s)


def env(profile):
    return {"ASSISTANT_CONTOUR": profile.name,
            "TEST_PULT_SPREADSHEET_ID": profile.pult_id,
            "TEST_PROJECT_SHEET_OVERRIDES_JSON": json.dumps(dict(profile.projects)),
            "PROJECT_UPDATE_TEST_SHEET_IDS": ",".join(profile.projects.values()),
            "PROJECT_UPDATES_ENABLED": "true"}


def record(name, target):
    return {"Проект": name, "Таблица управления": "https://docs.google.com/spreadsheets/d/" + target + "/edit"}


class RequestPacingTests(unittest.TestCase):
    def test_sliding_limits_and_independent_buckets(self):
        from collections import deque
        clock = [0.0]
        def sleep(delay):
            clock[0] += delay
        with patch.object(s, "_read_requests", deque()), patch.object(s, "_write_requests", deque()), \
             patch.object(s.time, "monotonic", side_effect=lambda: clock[0]), \
             patch.object(s.time, "sleep", side_effect=sleep) as sleeper:
            for _ in range(35):
                s._pace_request("get")
            for _ in range(30):
                s._pace_request("post")
            sleeper.assert_not_called()
            s._pace_request("get")
            self.assertEqual(clock[0], 60.0)
            s._pace_request("post")
            self.assertEqual(clock[0], 60.0)
            self.assertEqual(len(s._read_requests), 1)
            self.assertEqual(len(s._write_requests), 1)

    def test_client_wrapper_does_not_retry_write(self):
        client = MagicMock()
        original = client.http_client.request
        original.side_effect = RuntimeError("request failed")
        with patch.dict(s.os.environ, {"GOOGLE_SERVICE_ACCOUNT_JSON": "{}"}, clear=True), \
             patch.object(s, "_client", None), \
             patch.object(s.gspread, "service_account_from_dict", return_value=client, create=True), \
             patch.object(s, "_pace_request") as pace:
            self.assertIs(s._gc(), client)
            self.assertIs(s._gc(), client)
            with self.assertRaises(RuntimeError):
                client.http_client.request("post", "endpoint", json={"data": []})
            original.assert_called_once_with("post", "endpoint", json={"data": []})
            pace.assert_called_once_with("post")


class SheetsContourTests(unittest.TestCase):
    def test_exact_profiles_and_legacy_pilot(self):
        for profile in (c.PILOT, c.MIGRATION):
            with patch.dict(s.os.environ, env(profile), clear=True):
                self.assertEqual(s._pult_read_id(), profile.pult_id)
                for name, target in profile.projects.items():
                    self.assertEqual(s._test_override_id(record(name, target)), target)
                    s._assert_test_write_allowed(target)
        legacy = env(c.PILOT)
        del legacy["ASSISTANT_CONTOUR"]
        with patch.dict(s.os.environ, legacy, clear=True):
            self.assertIs(s._active_contour(), c.PILOT)

    def test_work_read_only_and_no_fallback(self):
        with patch.dict(s.os.environ, {}, clear=True):
            self.assertEqual(s._pult_read_id(), s.PULT_ID)
            with self.assertRaises(PermissionError):
                s._assert_test_write_allowed("anything")
        with patch.dict(s.os.environ, {"ASSISTANT_CONTOUR": "migration"}, clear=True):
            with self.assertRaises(PermissionError):
                s._pult_read_id()

    def test_crossed_links_and_permissions(self):
        p = c.MIGRATION
        with patch.dict(s.os.environ, env(p), clear=True):
            with self.assertRaises(PermissionError):
                s._test_override_id(record("ЖК ОСТРОВ", c.PILOT.projects["ЖК ОСТРОВ"]))
            self.assertIsNone(s._test_override_id(record("ЖК Братьев Гранат", "working")))
            for target in ("working", c.PILOT.projects["ЖК МОД"], p.pult_id):
                with self.assertRaises(PermissionError):
                    s._assert_test_write_allowed(target)

    def test_unknown_profile_and_mixed_environment(self):
        for delta in ({"ASSISTANT_CONTOUR": "production"},
                      {"TEST_PULT_SPREADSHEET_ID": c.PILOT.pult_id},
                      {"PROJECT_UPDATE_TEST_SHEET_IDS": "working"},
                      {"TEST_PROJECT_SHEET_OVERRIDES_JSON": "invalid"}):
            with patch.dict(s.os.environ, {**env(c.MIGRATION), **delta}, clear=True):
                with self.assertRaises(PermissionError):
                    s._pult_read_id()

    def test_history_rows_are_not_projects(self):
        client = MagicMock()
        ws = client.open_by_key.return_value.worksheet.return_value
        ws.get_all_values.return_value = [
            ["Проект", "Статус", "Таблица управления"],
            ["ЖК МОД", "В работе", record("ЖК МОД", c.MIGRATION.projects["ЖК МОД"])["Таблица управления"]],
            ["Историческая сводка", "", ""],
            ["ЖК МОД", "Прежний статус", "Прежний этап"],
        ]
        with patch.dict(s.os.environ, env(c.MIGRATION), clear=True), patch.object(s, "_gc", return_value=client), patch.object(s, "_cache", {}):
            self.assertEqual(len(s.list_projects()), 1)
            self.assertEqual(s.list_projects()[0]["Проект"], "ЖК МОД")
