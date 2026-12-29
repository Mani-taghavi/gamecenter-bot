import os, tempfile, unittest
from datetime import date, datetime
from zoneinfo import ZoneInfo
import bot
from core import engine as e

class T(unittest.TestCase):
    def test_full_flow(self):
        db = e.connect(os.path.join(tempfile.mkdtemp(), "t.db")); e.setup(db)
        db.execute("UPDATE settings SET value='0000000000000000' WHERE key='card_number'")
        db.execute("UPDATE settings SET value='Test' WHERE key='card_name'")
        sent = []
        now = datetime(2026, 12, 28, 12, 0, tzinfo=ZoneInfo("Asia/Tehran"))
        b = bot.Bot(db, lambda m, **p: sent.append((m, p)), [9], lambda: now)
        def msg(**kw): b.handle({"message": {"chat": {"type": "private"}, "from": {"id": 1}, "message_id": 5, **kw}})
        def tap(data, who=1): b.handle({"callback_query": {"id": "q", "data": data, "from": {"id": who}, "message": {"chat": {"type": "private"}}}})
        for text in ("/start", "علی رضایی", "09121234567", "رزرو تایم"): msg(text=text)
        game = db.execute("SELECT id FROM games WHERE name='FC 27'").fetchone()[0]
        for data in (f"g:{game}", "gok", "c:1", "n:2", "d:2026-12-29", "m:120",
                     "t:2026-12-29T18:00:00+03:30", "pay:bank_transfer"): tap(data)
        msg(photo=[{"file_id": "abc"}])
        status = lambda: tuple(db.execute("SELECT total_price,payment_status,status FROM reservations").fetchone())
        tap("ok:1", who=1)  # a customer cannot approve
        self.assertEqual(status(), (400000, "awaiting_verification", "pending"))
        tap("ok:1", who=9)
        self.assertEqual(status(), (400000, "paid", "confirmed"))
        self.assertIn("copyMessage", [m for m, _ in sent])
    def test_jalali(self):
        self.assertEqual(bot.jalali(date(2026, 12, 29)), "8 دی 1405")
        self.assertEqual(bot.jalali(date(2026, 3, 21)), "1 فروردین 1405")

if __name__ == "__main__": unittest.main()
