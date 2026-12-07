import datetime as dt
import unittest
import gantt_image

class GanttImageTest(unittest.TestCase):
    def test_calendar_extends_to_february(self):
        today = dt.date(2026,12,7)
        rows = gantt_image.collect([{"№":"2","Этап":"Концепция",
            "План: старт":"08.12.2026","План: завершение":"10.02.2027",
            "Статус прогноза":"План условный"}], today)
        self.assertEqual(rows[0][4], "предварительно")
        self.assertEqual(gantt_image.bounds(rows,today), (dt.date(2026,12,1),dt.date(2027,3,1)))
        self.assertIsNone(rows[2][2])
    def test_actual_open_only_when_started(self):
        today = dt.date(2026,12,7)
        rows = gantt_image.collect([{"Этап":"ТЗ","Факт: старт":"06.11.2026",
                                     "Статус этапа":"В работе"}],today)
        self.assertEqual(rows[2][3],today)
    def test_png(self):
        try:
            import PIL
        except ImportError:
            self.skipTest("Pillow unavailable in test environment")
        picture = gantt_image.render([("ЖК ОСТРОВ", [{"Этап":"ТЗ"}])],dt.date(2026,12,7))
        self.assertEqual(picture.read(8),b"\x89PNG\r\n\x1a\n")
