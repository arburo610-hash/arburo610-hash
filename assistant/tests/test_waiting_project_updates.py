from datetime import date
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from contextlib import ExitStack
import project_updates as updates
import waiting_storage as store
from waiting_report import WaitingAction

class MemorySheet:
    def __init__(self):
        self.rows = [store.HEADER.copy()]
    def get_all_values(self):
        return [r.copy() for r in self.rows]
    def append_rows(self, rows, **kwargs):
        assert kwargs == {"value_input_option":"RAW","table_range":"A1:E"}
        self.rows.extend(r.copy() for r in rows)

class WaitingProjectUpdatesTest(TestCase):
    def setUp(self):
        self.ws = MemorySheet()
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.contour = SimpleNamespace(name="pilot",pult_id="pult",projects={"ЖК ОСТРОВ":"project"})
        self.project = {"Проект":"ЖК ОСТРОВ"}
        self.stack.enter_context(patch.object(updates.sheets,"_active_contour",return_value=self.contour,create=True))
        self.stack.enter_context(patch.object(updates.sheets,"find_project",return_value=self.project,create=True))
        self.stack.enter_context(patch.object(updates.sheets,"_test_override_id",return_value="project",create=True))
        self.stack.enter_context(patch.object(updates.sheets,"_assert_test_write_allowed",create=True))
        self.stack.enter_context(patch.object(updates.sheets,"_gc",create=True)).return_value.open_by_key.return_value.worksheet.return_value = self.ws
        self.stack.enter_context(patch.object(updates.sheets,"_cache",{},create=True))
        self.stack.enter_context(patch.object(updates.sheets,"_rows_as_dicts",return_value=[],create=True))
        self.stack.enter_context(patch.object(updates,"_snapshot",return_value=(self.project,{},{"решения":[["ID"]],"задачи":[["ID"]]})))
        self.source = "Сегодня отправила заказчику визуализации. Жду обратной связи."
        self.proposal = updates.Proposal(project="ЖК ОСТРОВ",summary="Ожидание",project_id="project",pult_id="pult",source_message=self.source,report_date="2026-12-07",
            waiting_actions=[WaitingAction(action="open",stage=2,material="визуализации",event_date="today",evidence=self.source)])

    def test_prepare_validate_apply(self):
        draft = updates.prepare(self.proposal,self.source)
        self.assertEqual(len(draft.waiting_actions),1)
        self.assertEqual(len(self.ws.rows),1)
        self.assertTrue(updates.validate(draft))
        self.assertEqual(len(self.ws.rows),1)
        result = updates.apply(updates.Proposal.model_validate_json(draft.model_dump_json()))
        self.assertEqual(len(result),1)
        self.assertEqual(len(self.ws.rows),2)
        event = next(iter(store.read(self.ws,date(2026,12,7)).values()))[1]
        self.assertEqual(event.sent,date(2026,12,7))
        self.assertIsNone(event.blocks_stage)
        with self.assertRaises(ValueError):
            updates.apply(draft)
        self.assertEqual(len(self.ws.rows),2)

    def test_wrong_project_id(self):
        self.proposal.project_id = "other"
        with self.assertRaises(PermissionError):
            updates.apply(self.proposal)
        self.assertEqual(len(self.ws.rows),1)

    def test_wrong_pult(self):
        self.proposal.pult_id = "other"
        with self.assertRaises(PermissionError):
            updates.apply(self.proposal)
        self.assertEqual(len(self.ws.rows),1)

    def test_unavailable_registry(self):
        with patch.object(store,"read",side_effect=RuntimeError("Unavailable")):
            draft = updates.prepare(self.proposal,self.source)
        self.assertFalse(draft.waiting_actions)
        self.assertTrue(draft.unresolved)
        self.assertEqual(len(self.ws.rows),1)
