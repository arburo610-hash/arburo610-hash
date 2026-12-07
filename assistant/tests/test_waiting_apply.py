from datetime import date
from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch, Mock
import waiting_storage as store
from waiting_registry import WaitingEvent

class FakeSheet:
    def __init__(self):
        self.rows = [store.HEADER.copy()]
        self.calls = 0
    def get_all_values(self):
        return [r.copy() for r in self.rows]
    def append_rows(self, rows, **kwargs):
        self.calls += 1
        if kwargs != {"value_input_option":"RAW","table_range":"A1:E"}:
            raise AssertionError("Unsafe write options")
        self.rows.extend(r.copy() for r in rows)

class ApplyTest(TestCase):
    def setUp(self):
        self.today = date(2026,12,16)
        self.event = WaitingEvent("W-1",2,"Layout",date(2026,12,10),"Report")
        self.ws = FakeSheet()
        self.target = patch.object(store,"_target",return_value=self.ws)
        self.cache = patch.object(store.sheets,"_cache",{},create=True)
        self.target.start()
        self.cache.start()
        self.addCleanup(self.target.stop)
        self.addCleanup(self.cache.stop)

    def apply(self,event,version):
        return store.apply_confirmed("ЖК ОСТРОВ","project","pult",event,version,"Confirmed",self.today)

    def test_append_and_readback(self):
        version = self.apply(self.event,"-")
        self.assertEqual(store.read(self.ws,self.today)["W-1"],(version,self.event))
        updated = replace(self.event,response=self.today)
        new = self.apply(updated,version)
        self.assertEqual(len(self.ws.rows),3)
        self.assertEqual(store.read(self.ws,self.today)["W-1"],(new,updated))

    def test_repeat_rejected(self):
        self.apply(self.event,"-")
        with self.assertRaises(ValueError):
            self.apply(self.event,"-")
        self.assertEqual(self.ws.calls,1)

    def test_stale_revision(self):
        version = self.apply(self.event,"-")
        self.apply(replace(self.event,response=self.today),version)
        with self.assertRaises(ValueError):
            self.apply(replace(self.event,resumed=self.today),version)
        self.assertEqual(self.ws.calls,2)

    def test_uncertain_write_not_retried(self):
        original = self.ws.append_rows
        def fail_after_append(rows, **kwargs):
            original(rows,**kwargs)
            raise TimeoutError("Lost acknowledgement")
        self.ws.append_rows = fail_after_append
        with self.assertRaisesRegex(RuntimeError,"не повторять"):
            self.apply(self.event,"-")
        self.assertEqual(self.ws.calls,1)
        with self.assertRaises(ValueError):
            self.apply(self.event,"-")
        self.assertEqual(self.ws.calls,1)

    def test_missing_readback(self):
        self.ws.append_rows = Mock()
        with self.assertRaisesRegex(RuntimeError,"не повторять"):
            self.apply(self.event,"-")
        self.ws.append_rows.assert_called_once()
