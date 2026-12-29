import os, tempfile, threading, unittest
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from core import engine as e

TZ = ZoneInfo("Asia/Tehran")
NOW = datetime(2026, 12, 28, 12, 0, tzinfo=TZ)
DAY = date(2026, 12, 29)
def at(h, m=0, d=DAY): return datetime(d.year, d.month, d.day, h, m, tzinfo=TZ)

class T(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "t.db")
        self.db = e.connect(self.path); e.setup(self.db)
        self.db.execute("INSERT INTO users VALUES(1,111,'تست','09120000000')")
    def ids(self, *names):
        return [self.db.execute("SELECT id FROM games WHERE normalized=?", (e.norm(n),)).fetchone()[0] for n in names]
    def book(self, start, minutes=120, method="in_person", db=None, now=NOW):
        return e.book(db or self.db, 1, 1, self.ids("FC 27"), DAY, start, minutes, method, now)
    def row(self, rid): return self.db.execute("SELECT * FROM reservations WHERE id=?", (rid,)).fetchone()

    def test_matching(self):
        self.assertEqual(e.compatible(self.db, self.ids("GTA VI", "FC 27")), [1, 3, 7])
        self.assertEqual(e.compatible(self.db, self.ids("GTA VI", "Minecraft")), [7])
        self.assertEqual(e.compatible(self.db, self.ids("GTA V", "Minecraft")), [])
    def test_across_midnight_and_closing(self):
        s = e.slots(self.db, 1, DAY, 120, NOW)
        self.assertEqual(s[-1], at(1, d=DAY + timedelta(1)))
        rid = self.book(at(23))
        self.assertNotIn(at(0, 30, DAY + timedelta(1)), e.slots(self.db, 1, DAY, 60, NOW))
        self.assertEqual(self.row(rid)["operating_day"], "2026-12-29")
    def test_controller_prices(self):
        self.assertEqual((e.rate(self.db, 4, 1), e.rate(self.db, 4, 3)), (120000, 160000))
        self.assertEqual((e.rate(self.db, 1, 1), e.rate(self.db, 1, 2)), (150000, 200000))
    def test_overlap_and_price_snapshot(self):
        rid = self.book(at(18))
        with self.assertRaises(e.BookingError): self.book(at(19))
        self.book(at(20))
        self.db.execute("UPDATE settings SET value='999' WHERE key='price_ps5'")
        self.assertEqual(self.row(rid)["total_price"], 300000)
    def test_simultaneous(self):
        results, games = [], self.ids("FC 27")
        def go():
            db = e.connect(self.path)
            try: results.append(e.book(db, 1, 1, games, DAY, at(18), 120, "in_person", NOW))
            except e.BookingError: results.append(None)
            finally: db.close()
        threads = [threading.Thread(target=go) for _ in range(8)]
        for t in threads: t.start()
        for t in threads: t.join()
        self.assertEqual((len(results), sum(r is not None for r in results)), (8, 1))
    def test_payment_flow(self):
        rid = self.book(at(18), method="bank_transfer")
        with self.assertRaises(e.BookingError): e.submit_receipt(self.db, rid, 2, "f", NOW)
        e.submit_receipt(self.db, rid, 1, "f", NOW)
        e.review(self.db, rid, 1, False, NOW, "ناخوانا")
        e.submit_receipt(self.db, rid, 1, "f2", NOW)
        e.review(self.db, rid, 1, True, NOW)
        self.assertEqual((self.row(rid)["payment_status"], self.row(rid)["status"]), ("paid", "confirmed"))
    def test_hold_expiry_and_block(self):
        self.book(at(18), method="bank_transfer")
        self.book(at(18), now=NOW + timedelta(hours=1))
        self.db.execute("INSERT INTO blocked_slots(console_id,start_utc,end_utc) VALUES(1,?,?)",
                        (e.stamp(at(9)), e.stamp(at(10))))
        self.assertNotIn(at(9), e.slots(self.db, 1, DAY, 60, NOW))
    def test_phone_and_aliases(self):
        self.assertEqual(e.phone("+98 ۹۱۲ 000 0000"), "09120000000")
        with self.assertRaises(e.BookingError): e.phone("12345")
        self.assertEqual(e.compatible(self.db, self.ids("PES 2021")), [4, 6, 7])

if __name__ == "__main__": unittest.main()
