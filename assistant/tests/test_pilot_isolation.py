from unittest import TestCase
from unittest.mock import patch
import sheets
import contour_config

def row(name, target):
    return {"Проект":name,"Таблица управления":"https://docs.google.com/spreadsheets/d/"+target+"/edit"}

class PilotIsolationTest(TestCase):
    def setUp(self):
        self.pilot=contour_config.PILOT
        self.rows=[row(name,target) for name,target in self.pilot.projects.items()]
        self.other=row("ЖК Братьев Гранат","synthetic-outside-id")
        self.rows.append(self.other)

    def test_pilot_filters_registry(self):
        with patch.object(sheets,"_active_contour",return_value=self.pilot), patch.object(sheets,"_cached",return_value=self.rows):
            self.assertEqual(sheets.list_projects(),self.rows[:2])
            self.assertIsNone(sheets.find_project("ЖК Братьев Гранат"))
            with self.assertRaises(PermissionError):
                sheets._test_override_id(self.other)

    def test_wrong_link_rejected(self):
        bad=[row("ЖК ОСТРОВ","synthetic-outside-id")]
        with patch.object(sheets,"_active_contour",return_value=self.pilot), patch.object(sheets,"_cached",return_value=bad):
            with self.assertRaises(PermissionError):
                sheets.list_projects()

    def test_alias_collision_rejected(self):
        duplicate=self.rows+[row("Архив",self.pilot.projects["ЖК ОСТРОВ"])]
        with patch.object(sheets,"_active_contour",return_value=self.pilot), patch.object(sheets,"_cached",return_value=duplicate):
            with self.assertRaises(ValueError):
                sheets.list_projects()

    def test_work_registry_unchanged(self):
        with patch.object(sheets,"_active_contour",return_value=contour_config.WORK), patch.object(sheets,"_cached",return_value=self.rows):
            self.assertEqual(sheets.list_projects(),self.rows)
            self.assertIsNone(sheets._test_override_id(self.other))
