from datetime import date, timedelta
from unittest import TestCase
from unittest.mock import patch
from waiting_report import WaitingAction, build
import waiting_storage as store
from waiting_brief import summarize
from gantt_image import collect, render
from stage_forecast_preview import preview_stage
from test_waiting_apply import FakeSheet

class PipelineTest(TestCase):
    def test_delivery_response_resume(self):
        ws = FakeSheet()
        base = date(2026,12,7)
        calendar = {base+timedelta(days=i): (base+timedelta(days=i)).weekday()<5 for i in range(-7,60)}
        row = {'№':'2','Этап':'Концепция','Аванс':'Получен','Дата выполнения условий начала':'04.12.2026','Основание начала отсчёта':'Следующий рабочий день','Срок по соглашению, раб. дней':'10','План: старт':'07.12.2026','План: завершение':'18.12.2026'}
        original = row.copy()
        def submit(action, source, today, event_id='', version=''):
            proposal = WaitingAction(action=action,stage=2,material='визуализации',event_date='today',evidence=source,event_id=event_id,expected_version=version)
            expected,event = build(proposal,source,store.read(ws,today),today,'project',report_date=today)
            with patch.object(store,'_target',return_value=ws), patch.object(store.sheets,'_cache',{},create=True):
                return store.apply_confirmed('ЖК ОСТРОВ','project','pult',event,expected,source,today),event
        version,event = submit('open','Сегодня отправила заказчику визуализации. Жду обратной связи.',base)
        today = date(2026,12,10)
        events = [v[1] for v in store.read(ws,today).values()]
        self.assertEqual(summarize(events,today,calendar)[0]['рабочие дни'],2)
        self.assertEqual(preview_stage(row,calendar,events,[],today)['status'],'review_required')
        self.assertEqual(preview_stage(row,calendar,events,[],today)['calculated_finish'],date(2026,12,18))
        self.assertTrue(any(r[1]=='Ожидание' and 'ждём ответ' in r[4] for r in collect([row],today,waiting=events)))
        version,event = submit('response','Сегодня получила комментарии заказчика на визуализации.',today,event.event_id,version)
        self.assertIn('Ответ получен',summarize([event],today,calendar)[0]['статус'])
        today = date(2026,12,11)
        version,event = submit('resume','Сегодня возобновила работу над визуализации.',today,event.event_id,version)
        self.assertEqual(summarize([event],today,calendar),[])
        self.assertEqual(len(ws.rows),4)
        self.assertEqual(row,original)
        self.assertEqual(render([('Тестовый проект',[row],[],[event])],today).read(8),b'\x89PNG\r\n\x1a\n')
