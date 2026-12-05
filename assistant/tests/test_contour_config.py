"""Offline safety checks for isolated contour configuration."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import contour_config as c


class ContourTests(unittest.TestCase):
    def validate(self, contour):
        return c.validate_contour(contour.name, contour.pult_id,
                                  dict(contour.projects), set(contour.projects.values()))

    def test_exact_profiles(self):
        for profile in (c.PILOT, c.MIGRATION):
            self.assertIs(self.validate(profile), profile)
            for name, sheet in profile.projects.items():
                self.assertEqual(c.require_project(profile, name, sheet, sheet), sheet)

    def test_mixed_profiles(self):
        with self.assertRaises(PermissionError):
            c.validate_contour("migration", c.PILOT.pult_id,
                               dict(c.MIGRATION.projects), c.MIGRATION.projects.values())
        with self.assertRaises(PermissionError):
            c.validate_contour("migration", c.MIGRATION.pult_id,
                               dict(c.PILOT.projects), c.PILOT.projects.values())

    def test_unknown_and_working(self):
        for name in ("", "production", "unknown"):
            with self.assertRaises(PermissionError):
                c.validate_contour(name, c.MIGRATION.pult_id, {}, set())
        with self.assertRaises(PermissionError):
            c.require_project(c.MIGRATION, "ЖК ОСТРОВ", "working", "working")
        with self.assertRaises(PermissionError):
            c.require_project(c.MIGRATION, "ЖК Братьев Гранат", "working", "working")

    def test_extra_or_missing_permission(self):
        p = c.MIGRATION
        for ids in (set(), set(p.projects.values()) | {"working"}):
            with self.assertRaises(PermissionError):
                c.validate_contour(p.name, p.pult_id, dict(p.projects), ids)

    def test_wrong_project_and_wrong_link(self):
        p = c.MIGRATION
        ost = p.projects["ЖК ОСТРОВ"]
        mod = p.projects["ЖК МОД"]
        with self.assertRaises(PermissionError):
            c.require_project(p, "ЖК ОСТРОВ", ost, mod)
        with self.assertRaises(PermissionError):
            c.require_project(p, "ЖК ОСТРОВ", mod, ost)


if __name__ == "__main__":
    unittest.main()
