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

    def test_pilot_notes_never_open_shared_table(self):
        import notes_sheets
        with patch.object(sheets,"_active_contour",return_value=self.pilot), patch.object(notes_sheets,"table_for") as target, patch.object(sheets,"_gc") as client:
            self.assertIsNone(notes_sheets.sync({"id":1}))
            target.assert_not_called()
            client.assert_not_called()

    def test_pilot_calendar_never_calls_google(self):
        import reminders
        with patch.object(sheets,"_active_contour",return_value=self.pilot), patch.object(reminders,"CALENDAR_ID","synthetic-calendar"), patch.object(reminders,"_session") as session:
            self.assertEqual(reminders.add_to_calendar({}),"календарь отключён в тестовом контуре")
            session.assert_not_called()

    def test_old_pilot_confirmation_inaccessible(self):
        import os
        import sqlite3
        import tempfile
        import update_state
        with tempfile.TemporaryDirectory() as tmp, patch.object(update_state,"DB",os.path.join(tmp,"requests.sqlite3")), patch.dict(os.environ,{"ASSISTANT_CONTOUR":"pilot","TEST_PULT_SPREADSHEET_ID":self.pilot.pult_id}):
            old_scope="pilot:"+self.pilot.pult_id
            with patch.object(update_state,"_scope",return_value=old_scope):
                update_state.start(123,456,"ЖК ОСТРОВ","synthetic")
                update_state.save("123:456","ready","{}")
            self.assertIsNone(update_state.get("123:456"))
            self.assertFalse(update_state.claim_apply("123:456"))
            self.assertFalse(update_state.claim_cancel("123:456"))
            update_state.start(123,457,"ЖК ОСТРОВ","new synthetic")
            update_state.save("123:457","ready","{}")
            self.assertTrue(update_state.claim_apply("123:457"))
            self.assertFalse(update_state.claim_apply("123:457"))
            with patch.object(update_state,"_scope",return_value=old_scope):
                self.assertEqual(update_state.get("123:456")["state"],"ready")

    def test_work_confirmation_scope_unchanged(self):
        import os
        import update_state
        with patch.dict(os.environ,{"ASSISTANT_CONTOUR":"work","TEST_PULT_SPREADSHEET_ID":contour_config.WORK.pult_id}):
            self.assertEqual(update_state._scope(),"work:"+contour_config.WORK.pult_id)

    def test_pilot_visit_cannot_write(self):
        import visits
        with patch.object(sheets,"_active_contour",return_value=self.pilot), patch.object(sheets,"append_records") as append:
            with self.assertRaises(PermissionError):
                visits.save_to_sheets(None,None)
            append.assert_not_called()


class WaitingFallbackTest(TestCase):
    def test_exact_pilot_report(self):
        import waiting_report
        from datetime import date
        source = "01.12.2026 отправила заказчику тестовую стилистическую концепцию второго этапа и жду обратной связи."
        action = waiting_report.explicit_open_candidate(source)
        self.assertIsNotNone(action)
        self.assertEqual((action.stage, action.event_date, action.material), (2, "2026-12-01", "тестовую стилистическую концепцию"))
        version, event = waiting_report.build(action, source, {}, date(2026,12,8), "synthetic")
        self.assertEqual(event.sent, date(2026,12,1))
        self.assertEqual(version, "-")

    def test_unsafe_reports_not_registered(self):
        import waiting_report
        for source in (
            "01.12.2026 планирую отправить заказчику концепцию второго этапа и жду обратной связи.",
            "01.12.2026 не отправила заказчику концепцию второго этапа и жду обратной связи.",
            "Отправила заказчику концепцию второго этапа и жду обратной связи.",
            "01.12.2026 отправила заказчику концепцию второго этапа и жду обратной связи?",
            "01.12.2026 отправила заказчику концепцию второго этапа и жду обратной связи. Возможно, ошиблась.",
        ):
            with self.subTest(source=source):
                self.assertIsNone(waiting_report.explicit_open_candidate(source))
        self.assertTrue(waiting_report.mentions_client_wait("Отправила заказчику концепцию второго этапа и жду обратной связи."))

    def test_prepare_recovers_missing_model_action(self):
        import project_updates as p
        from datetime import date
        source = "01.12.2026 отправила заказчику тестовую стилистическую концепцию второго этапа и жду обратной связи."
        proposal = p.Proposal(project="ЖК ОСТРОВ", summary="synthetic", source_message=source)
        with patch.object(p,"_check_proposal_target"), patch.object(p,"_snapshot",return_value=(None,None,{"задачи":[["ID","Задача"]],"решения":[["Тема"]]})), patch.object(p.waiting_storage,"_target"), patch.object(p.waiting_storage,"read",return_value={}):
            result=p.prepare(proposal,source)
            self.assertEqual(len(result.waiting_actions),1)
            self.assertEqual(result.waiting_actions[0].stage,2)


    def test_resume_russian_case_preserves_identity(self):
        import waiting_report as w
        from dataclasses import replace
        from datetime import date
        source = "01.12.2026 отправила заказчику тестовую стилистическую концепцию второго этапа и жду обратной связи."
        today = date(2026,12,10)
        _, event = w.build(w.explicit_open_candidate(source),source,{},today,"synthetic")
        event = replace(event,response=date(2026,12,7))
        current = {event.event_id:("v1",event)}
        report = "07.12.2026 возобновила работу над тестовой стилистической концепцией второго этапа."
        action = w.WaitingAction(action="resume",stage=2,material=event.material,event_date="2026-12-07",evidence=report,event_id=event.event_id,expected_version="v1")
        version, updated = w.build(action,report,current,today,"synthetic")
        self.assertEqual(version,"v1")
        self.assertEqual(updated.resumed,date(2026,12,7))
        self.assertEqual(updated.material,event.material)
        self.assertEqual(updated.event_id,event.event_id)
        self.assertEqual(updated.response,event.response)
        self.assertIsNone(updated.contract_excludes)
        other = replace(event,event_id="other")
        with self.assertRaises(ValueError):
            w.build(action,report,{**current,"other":("v2",other)},today,"synthetic")
        for bad in ("07.12.2026 не возобновила работу над тестовой стилистической концепцией второго этапа.", "07.12.2026 возобновила работу над другой концепцией второго этапа."):
            with self.assertRaises(ValueError):
                w.build(action.model_copy(update={"evidence":bad}),bad,current,today,"synthetic")
