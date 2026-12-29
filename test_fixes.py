import os, tempfile, unittest
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
import bot
from core import engine as e

TZ = ZoneInfo("Asia/Tehran")
NOW = datetime(2026, 12, 28, 12, 0, tzinfo=TZ)
DAY = date(2026, 12, 29)
def at(h, m=0): return datetime(2026, 12, 29, h, m, tzinfo=TZ)

class T(unittest.TestCase):
    def setUp(self):
        self.db = e.connect(os.path.join(tempfile.mkdtemp(), "t.db")); e.setup(self.db)
        self.db.execute("INSERT INTO users VALUES(1,111,'تست','09120000000')")
        self.game = self.db.execute("SELECT id FROM games WHERE name='FC 27'").fetchone()[0]

    def test_two_hours_blocks_then_cancel_frees(self):
        for method in ("in_person", "bank_transfer"):
            rid = e.book(self.db, 1, 1, [self.game], DAY, at(14), 120, method, NOW)
            for minutes in (60, 90, 120, 180):
                for start in e.slots(self.db, 1, DAY, minutes, NOW):
                    self.assertTrue(start >= at(16) or start + timedelta(minutes=minutes) <= at(14))
            with self.assertRaises(e.BookingError): e.cancel_own(self.db, rid, 2, NOW)
            e.cancel_own(self.db, rid, 1, NOW)
            self.assertIn(at(14), e.slots(self.db, 1, DAY, 120, NOW))

    def test_only_latest_menu_stays(self):
        open_, n = set(), [0]
        def api(method, **p):
            if method == "sendMessage":
                n[0] += 1
                if "inline_keyboard" in p.get("reply_markup", {}): open_.add(n[0])
                return {"message_id": n[0]}
            if method == "deleteMessage": open_.discard(p["message_id"])
        b = bot.Bot(self.db, api, [], lambda: NOW)
        b.message(111, {"text": "رزرو تایم"})
        for data in (f"g:{self.game}", "gok", "c:1", "n:2", "d:2026-12-29", "m:120"):
            b.click(111, data); self.assertEqual(len(open_), 1)
        b.click(111, "t:2026-12-29T14:00:00+03:30"); b.click(111, "pay:in_person")
        self.assertEqual(open_, set())

if __name__ == "__main__": unittest.main()
