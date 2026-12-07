from datetime import date
from unittest import TestCase
from waiting_report import WaitingAction, build

class ReportTest(TestCase):
    def setUp(self):
        self.today = date(2026,12,7)
        self.source = "Сегодня отправила заказчику визуализации. Жду обратной связи."
        self.action = WaitingAction(action="open",stage=2,material="визуализации",
            event_date="today",evidence=self.source)
    def test_open(self):
        version,event = build(self.action,self.source,{},self.today,"project",report_date=self.today)
        self.assertEqual(version,"-")
        self.assertEqual(event.sent,self.today)
        self.assertIsNone(event.blocks_stage)
        self.assertIsNone(event.contract_excludes)
    def test_invented_date(self):
        with self.assertRaises(ValueError):
            build(self.action.model_copy(update={"event_date":"2026-12-06"}),self.source,{},self.today,"project",report_date=self.today)
    def test_negation(self):
        source = "Сегодня не отправила заказчику визуализации. Жду обратной связи."
        with self.assertRaises(ValueError):
            build(self.action.model_copy(update={"evidence":source}),source,{},self.today,"project",report_date=self.today)
    def test_duplicate(self):
        _,event = build(self.action,self.source,{},self.today,"project",report_date=self.today)
        with self.assertRaises(ValueError):
            build(self.action,self.source,{event.event_id:("v",event)},self.today,"project",report_date=self.today)
    def test_response(self):
        _,event = build(self.action,self.source,{},self.today,"project",report_date=self.today)
        source = "Сегодня получила комментарии заказчика на визуализации."
        action = WaitingAction(action="response",stage=2,material="визуализации",
            event_date="today",evidence=source,event_id=event.event_id,expected_version="v")
        _,updated = build(action,source,{event.event_id:("v",event)},self.today,"project",report_date=self.today)
        self.assertEqual(updated.response,self.today)
        self.assertIsNone(updated.resumed)
        with self.assertRaises(ValueError):
            build(action,source,{event.event_id:("other",event)},self.today,"project",report_date=self.today)

    def test_confirmation_next_day_preserves_original_date(self):
        _,event = build(self.action,self.source,{},date(2026,12,8),"project",report_date=self.today)
        self.assertEqual(event.sent,self.today)
    def test_yesterday(self):
        source = self.source.replace("Сегодня","Вчера")
        action = self.action.model_copy(update={"event_date":"yesterday","evidence":source})
        _,event = build(action,source,{},self.today,"project",report_date=self.today)
        self.assertEqual(event.sent,date(2026,12,6))
    def test_retry_without_original_date_is_rejected(self):
        with self.assertRaises(ValueError):
            build(self.action,self.source,{},self.today,"project")

    def test_truncated_negation(self):
        evidence = "отправила заказчику визуализации. Жду обратной связи."
        source = "Сегодня не " + evidence
        action = self.action.model_copy(update={"evidence":evidence})
        with self.assertRaises(ValueError):
            build(action,source,{},self.today,"project",report_date=self.today)

    def test_payment_is_not_feedback(self):
        _,event = build(self.action,self.source,{},self.today,"project",report_date=self.today)
        source = "Сегодня получила оплату заказчика за визуализации."
        action = WaitingAction(action="response",stage=2,material="визуализации",
            event_date="today",evidence=source,event_id=event.event_id,expected_version="v")
        with self.assertRaises(ValueError):
            build(action,source,{event.event_id:("v",event)},self.today,"project",report_date=self.today)

    def test_question_is_not_fact(self):
        source = self.source.rstrip(".") + "?"
        action = self.action.model_copy(update={"evidence":source[:-1]})
        with self.assertRaises(ValueError):
            build(action,source,{},self.today,"project",report_date=self.today)
