from datetime import date
from dataclasses import replace
from unittest import TestCase
from waiting_registry import WaitingEvent
from waiting_storage import HEADER, _encode, _decode, _version, _history

class StorageTest(TestCase):
    def setUp(self):
        self.today = date(2026,12,16)
        self.event = WaitingEvent("W-1",2,"Layout",date(2026,12,10),"Report")

    def row(self,event,previous="-",source="Confirmed report"):
        payload = _encode(event)
        return [event.event_id,_version(previous,payload,source),previous,payload,source]

    def test_roundtrip(self):
        self.assertEqual(_decode(_encode(self.event)),self.event)

    def test_history(self):
        first = self.row(self.event)
        updated = replace(self.event,response=date(2026,12,15))
        second = self.row(updated,first[1])
        self.assertEqual(_history([HEADER,first,second],self.today)["W-1"],(second[1],updated))

    def test_stale(self):
        first = self.row(self.event)
        second = self.row(replace(self.event,response=self.today))
        with self.assertRaises(ValueError):
            _history([HEADER,first,second],self.today)

    def test_tampering(self):
        first = self.row(self.event)
        first[4] = "Changed source"
        with self.assertRaises(ValueError):
            _history([HEADER,first],self.today)

    def test_wrong_header(self):
        with self.assertRaises(ValueError):
            _history([["ID"]],self.today)
