"""Offline test of report target binding; no external calls."""
import ast
import pathlib
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

base = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(base))
import contour_config as c

tree = ast.parse((base / "project_updates.py").read_text(encoding="utf-8"))
names = {"_report_target", "_check_proposal_target"}
module = ast.Module(body=[node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names], type_ignores=[])
fake = MagicMock()
ns = {"sheets": fake}
exec(compile(module, "project_updates.py", "exec"), ns)


class ReportContourTests(unittest.TestCase):
    def test_bound_proposal_only(self):
        profile = c.MIGRATION
        target = profile.projects["ЖК МОД"]
        fake._active_contour.return_value = profile
        fake.find_project.return_value = {"Проект": "ЖК МОД"}
        fake._test_override_id.return_value = target
        proposal = SimpleNamespace(project="ЖК МОД", project_id=target, pult_id=profile.pult_id)
        self.assertEqual(ns["_check_proposal_target"](proposal), (profile, target))
        for project_id, pult_id in (("", ""), (c.PILOT.projects["ЖК МОД"], c.PILOT.pult_id), (target, c.PILOT.pult_id)):
            proposal.project_id, proposal.pult_id = project_id, pult_id
            with self.assertRaises(PermissionError):
                ns["_check_proposal_target"](proposal)
        fake._gc.assert_not_called()
