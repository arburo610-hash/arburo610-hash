import pathlib
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import project_menu


def row(name, target, status="В работе"):
    return {"Проект": name, "Таблица управления": "https://docs.google.com/spreadsheets/d/" + target + "/edit", "Статус": status}


class ProjectMenuTests(unittest.TestCase):
    def setUp(self):
        self.contour = SimpleNamespace(projects={"ЖК МОД": "mod"})
        self.rows = [row("ЖК МОД", "mod"), row("Новый проект", "new"), row("РИВЕР", "river", "Архив — на паузе")]

    def test_discovery_and_permissions(self):
        entries = project_menu.catalog(self.rows, self.contour, True)
        self.assertEqual(len(entries), 3)
        self.assertTrue(entries[0]["writable"])
        self.assertFalse(entries[1]["writable"])
        self.assertTrue(project_menu.is_archived(entries[2]))
        self.assertEqual(project_menu.resolve(entries, entries[2]["key"])["name"], "РИВЕР")
        with self.assertRaises(PermissionError):
            project_menu.resolve(entries, entries[1]["key"], write=True)

    def test_duplicate_links_and_names(self):
        for extra in (row("ЖК МОД", "other"), row("Другой", "mod")):
            entries = project_menu.catalog(self.rows + [extra], self.contour, True)
            self.assertFalse(entries[0]["writable"])
            with self.assertRaises(PermissionError):
                project_menu.resolve(entries, entries[0]["key"])

    def test_changed_target_invalidates_old_key(self):
        entries = project_menu.catalog(self.rows, self.contour, True)
        changed = project_menu.catalog([row("ЖК МОД", "changed")], self.contour, True)
        with self.assertRaises(PermissionError):
            project_menu.resolve(changed, entries[0]["key"], write=True)
        self.assertFalse(changed[0]["writable"])

    def test_disabled_writes(self):
        self.assertFalse(project_menu.catalog(self.rows, self.contour, False)[0]["writable"])

    def test_reject_external_links(self):
        bad = row("Чужая ссылка", "x")
        bad["Таблица управления"] = "https://example.com/spreadsheets/d/x/edit"
        self.assertEqual(project_menu.catalog([bad], self.contour, True), [])


if __name__ == "__main__":
    unittest.main()
