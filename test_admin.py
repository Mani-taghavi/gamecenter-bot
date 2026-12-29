import os, tempfile, unittest
from datetime import date, datetime
from zoneinfo import ZoneInfo
import admin
from core import engine as e

class T(unittest.TestCase):
    def test_admin(self):
        db = e.connect(os.path.join(tempfile.mkdtemp(), "t.db")); e.setup(db)
        db.execute("INSERT INTO users VALUES(1,111,'تست','09120000000')")
        tz = ZoneInfo("Asia/Tehran")
        now = datetime(2026, 12, 28, 12, 0, tzinfo=tz)
        game = db.execute("SELECT id FROM games WHERE name='FC 27'").fetchone()[0]
        e.book(db, 1, 1, [game], date(2026, 12, 29), datetime(2026, 12, 29, 18, tzinfo=tz), 60, "in_person", now)
        customer = []
        a = admin.Admin(db, lambda *x, **k: None, lambda m, **k: customer.append(k), [9], None, lambda: now)
        def send(who, text=None, data=None):
            msg = {"chat": {"type": "private"}, "from": {"id": who}, "text": text}
            a.handle({"callback_query": {"id": "q", "data": data, "from": {"id": who}, "message": msg}} if data else {"message": msg})
        row = lambda: tuple(db.execute("SELECT status,payment_status FROM reservations").fetchone())
        send(5, data="cancel:1")  # stranger is ignored
        self.assertEqual(row(), ("confirmed", "unpaid"))
        send(9, data="paid:1"); send(9, data="cancel:1")
        self.assertEqual(row(), ("cancelled", "paid"))
        self.assertEqual(customer[-1]["chat_id"], 111)
        send(9, data="set:price_ps5"); send(9, "۱۶۰۰۰۰")
        self.assertEqual(e.setting(db, "price_ps5"), "160000")

if __name__ == "__main__": unittest.main()
