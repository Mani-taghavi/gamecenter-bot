"""Booking rules shared by the bot and the admin API. No UI code here."""
import re, sqlite3
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, telegram_id INTEGER UNIQUE NOT NULL,
  full_name TEXT NOT NULL, phone TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS consoles(id INTEGER PRIMARY KEY, active INTEGER NOT NULL DEFAULT 1, kind TEXT NOT NULL DEFAULT 'ps5');
CREATE TABLE IF NOT EXISTS games(id INTEGER PRIMARY KEY, name TEXT NOT NULL, normalized TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS console_games(console_id INTEGER REFERENCES consoles, game_id INTEGER REFERENCES games ON DELETE CASCADE,
  PRIMARY KEY(console_id, game_id));
CREATE TABLE IF NOT EXISTS reservations(id INTEGER PRIMARY KEY, code TEXT UNIQUE, user_id INTEGER NOT NULL REFERENCES users,
  console_id INTEGER NOT NULL REFERENCES consoles, operating_day TEXT NOT NULL, start_utc TEXT NOT NULL, end_utc TEXT NOT NULL,
  hourly_price INTEGER NOT NULL, total_price INTEGER NOT NULL,
  method TEXT NOT NULL CHECK(method IN ('bank_transfer','in_person')),
  payment_status TEXT NOT NULL DEFAULT 'unpaid' CHECK(payment_status IN ('unpaid','awaiting_verification','paid','rejected')),
  status TEXT NOT NULL CHECK(status IN ('pending','confirmed','cancelled','completed')),
  hold_until TEXT, receipt_file_id TEXT, controllers INTEGER NOT NULL DEFAULT 1);
CREATE INDEX IF NOT EXISTS ix_slot ON reservations(console_id, start_utc, end_utc);
CREATE TABLE IF NOT EXISTS reservation_games(reservation_id INTEGER REFERENCES reservations, game_name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS blocked_slots(id INTEGER PRIMARY KEY, console_id INTEGER REFERENCES consoles,
  start_utc TEXT NOT NULL, end_utc TEXT NOT NULL, reason TEXT);
CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY, admin_id INTEGER, reservation_id INTEGER,
  previous TEXT, new TEXT, note TEXT, at TEXT);
"""
# Starting values; editable in the settings table.
DEFAULTS = {"open": "08:00", "close": "05:00", "slot_minutes": "30", "durations": "60,90,120,180", "price_gta6": "200000",
            "max_advance_days": "14", "hold_minutes": "30", "timezone": "Asia/Tehran",
            "price_ps4": "120000", "extra_ps4": "20000", "price_ps5": "150000", "extra_ps5": "50000",
            "max_controllers": "4"}
LIBRARY = {
 1: "GTA VI|FC 27|WWE 2K26|FC 24|Split Fiction|Crash Team Racing",
 2: "GTA VI|GTA V|Call of Duty: Black Ops 3|FC 26",
 3: "GTA VI|FC 27|Tekken|Need for Speed",
 4: "FC 21|PES 2021|Minecraft|It Takes Two|Need for Speed|Mortal Kombat 11|Call of Duty: Black Ops 3|Crash Team Racing|A Way Out",
 5: "WWE 2K26|FC 27|PES 27|Mortal Kombat 11|Call of Duty: Black Ops 3|UFC 6|Ghost of Tsushima",
 6: "PES 21|FC 27|WWE 2K26|Black Ops 3|Rocket League|eFootball",
 7: "GTA VI|FC 27|PES 2021|Mortal Kombat 1|UFC 6|Crash Team Racing|It Takes Two|Minecraft"}
ALIASES = {"pes21": "PES 2021", "blackops3": "Call of Duty: Black Ops 3"}

class BookingError(Exception):
    """Message is Persian and safe to show a customer."""

def norm(name):
    return re.sub(r"[\W_]+", "", name.casefold())

def phone(raw):
    s = raw.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    s = re.sub(r"[\s\-()]", "", s)
    m = re.fullmatch(r"(?:\+98|0098|98|0)?(9[0-9]{9})", s)
    if not m:
        raise BookingError("شماره موبایل معتبر نیست.")
    return "0" + m[1]

def stamp(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M")

def connect(path):
    db = sqlite3.connect(path, timeout=10, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db

@contextmanager
def tx(db):
    db.execute("BEGIN IMMEDIATE")  # one writer at a time: check + insert is atomic
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise

def setup(db):
    db.executescript(SCHEMA)
    with tx(db):
        db.executemany("INSERT OR IGNORE INTO settings VALUES(?,?)", DEFAULTS.items())
        # one-time update for databases created with the old 03:00 closing time
        if db.execute("INSERT OR IGNORE INTO settings VALUES('hours_v2','1')").rowcount:
            db.execute("UPDATE settings SET value='05:00' WHERE key='close' AND value='03:00'")
        if db.execute("SELECT 1 FROM consoles").fetchone():
            return
        for console, names in LIBRARY.items():
            db.execute("INSERT INTO consoles(id,kind) VALUES(?,?)", (console, "ps4" if console == 4 else "ps5"))
            for name in names.split("|"):
                assign(db, console, name)

def assign(db, console, name):
    name = ALIASES.get(norm(name), name.strip())
    db.execute("INSERT OR IGNORE INTO games(name, normalized) VALUES(?,?)", (name, norm(name)))
    gid = db.execute("SELECT id FROM games WHERE normalized=?", (norm(name),)).fetchone()[0]
    db.execute("INSERT OR IGNORE INTO console_games VALUES(?,?)", (console, gid))
    return gid

def setting(db, key):
    row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else None

def compatible(db, game_ids):
    ids = sorted(set(game_ids))
    if not ids:
        return []
    q = f"""SELECT c.id FROM consoles c JOIN console_games g ON g.console_id=c.id
        WHERE c.active=1 AND g.game_id IN ({','.join('?'*len(ids))})
        GROUP BY c.id HAVING COUNT(*)=? ORDER BY c.id"""
    return [r[0] for r in db.execute(q, (*ids, len(ids)))]

def window(db, day):
    """Opening and closing instants of an operating day."""
    tz = ZoneInfo(setting(db, "timezone"))
    opened, closed = (time.fromisoformat(setting(db, k)) for k in ("open", "close"))
    start = datetime.combine(day, opened, tz)
    end = datetime.combine(day + timedelta(days=closed <= opened), closed, tz)
    return start, end

def is_free(db, console, start, end, now):
    a, b, n = stamp(start), stamp(end), stamp(now)
    return not db.execute("""
      SELECT 1 FROM reservations WHERE console_id=? AND status!='cancelled' AND start_utc<? AND end_utc>?
        AND (hold_until IS NULL OR hold_until>?)
      UNION ALL SELECT 1 FROM blocked_slots WHERE console_id=? AND start_utc<? AND end_utc>?""",
      (console, b, a, n, console, b, a)).fetchone()

def slots(db, console, day, minutes, now):
    if str(minutes) not in setting(db, "durations").split(","):
        return []
    today = now.astimezone(ZoneInfo(setting(db, "timezone"))).date()
    if (day - today).days > int(setting(db, "max_advance_days")):
        return []
    if not db.execute("SELECT 1 FROM consoles WHERE id=? AND active=1", (console,)).fetchone():
        return []
    t, close = window(db, day)
    out, length = [], timedelta(minutes=minutes)
    while t + length <= close:
        if t > now and is_free(db, console, t, t + length, now):
            out.append(t)
        t += timedelta(minutes=int(setting(db, "slot_minutes")))
    return out

def rate(db, console, controllers, game_ids=()):
    """Hourly price in toman for this console and controller count."""
    if not 1 <= controllers <= int(setting(db, "max_controllers")):
        raise BookingError("تعداد دسته معتبر نیست.")
    kind = db.execute("SELECT kind FROM consoles WHERE id=?", (console,)).fetchone()[0]
    ids = list(game_ids)
    gta6 = ids and db.execute(f"SELECT 1 FROM games WHERE normalized='gtavi' AND id IN ({','.join('?'*len(ids))})", ids).fetchone()
    return int(setting(db, "price_gta6" if gta6 else f"price_{kind}")) + int(setting(db, f"extra_{kind}")) * (controllers - 1)

def book(db, user_id, console, game_ids, day, start, minutes, now, controllers=1):
    with tx(db):
        if console not in compatible(db, game_ids):
            raise BookingError("این کنسول همه بازی‌های انتخابی را ندارد.")
        if start not in slots(db, console, day, minutes, now):
            raise BookingError("این زمان دیگر در دسترس نیست. لطفاً زمان دیگری انتخاب کنید.")
        price = rate(db, console, controllers, game_ids)
        rid = db.execute("""INSERT INTO reservations(user_id,console_id,operating_day,start_utc,end_utc,
            hourly_price,total_price,method,status,controllers) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (user_id, console, day.isoformat(), stamp(start), stamp(start + timedelta(minutes=minutes)),
             price, round(price * minutes / 60), "in_person", "confirmed", controllers)).lastrowid
        db.execute("UPDATE reservations SET code=? WHERE id=?", (f"GCR-{day.year}-{rid:04d}", rid))
        for gid in set(game_ids):
            db.execute("INSERT INTO reservation_games SELECT ?, name FROM games WHERE id=?", (rid, gid))
        return rid

def cancel_own(db, rid, user_id, now):
    """A customer cancels their own upcoming reservation, which frees the time."""
    with tx(db):
        done = db.execute("""UPDATE reservations SET status='cancelled' WHERE id=? AND user_id=?
            AND status IN ('pending','confirmed') AND start_utc>?""", (rid, user_id, stamp(now))).rowcount
        if not done:
            raise BookingError("این رزرو قابل لغو نیست.")
        db.execute("INSERT INTO audit_log(reservation_id,new,at) VALUES(?,'customer_cancel',?)", (rid, stamp(now)))
    return db.execute("SELECT * FROM reservations WHERE id=?", (rid,)).fetchone()

def manage(db, rid, action, admin_id, now):
    """'paid' (cash received) or 'cancel'. Returns False if it no longer applies."""
    change, cond = {"paid": ("payment_status='paid'", "method='in_person' AND payment_status='unpaid'"),
                    "cancel": ("status='cancelled'", "1")}[action]
    with tx(db):
        done = db.execute(f"UPDATE reservations SET {change} WHERE id=? AND status!='cancelled' AND {cond}", (rid,)).rowcount
        if done:
            db.execute("INSERT INTO audit_log(admin_id,reservation_id,new,at) VALUES(?,?,?,?)", (admin_id, rid, action, stamp(now)))
    return bool(done)

def set_setting(db, key, value):
    value = value.strip()
    if key.startswith(("price", "extra", "hold")):
        if not value.isdecimal():
            raise BookingError("فقط عدد وارد کنید.")
        value = str(int(value))
    if key == "durations" and not all(x.strip().isdecimal() and int(x) > 0 for x in value.split(",")):
        raise BookingError("مثال درست: 60,90,120")
    if key == "durations":
        value = ",".join(str(int(x)) for x in value.split(","))
    if not value:
        raise BookingError("مقدار خالی است.")
    db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
