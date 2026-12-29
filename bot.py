"""Telegram bot (long polling, standard library only). Env: BOT_TOKEN, ADMIN_IDS, DB_PATH."""
import json, os, time, urllib.request, uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from core import engine as e

MENU = {"keyboard": [["رزرو تایم", "رزروهای من"], ["راهنمای استفاده", "ارتباط با گیم‌سنتر"]], "resize_keyboard": True}
PAY = {"unpaid": "پرداخت نشده", "awaiting_verification": "در انتظار بررسی", "paid": "پرداخت شده", "rejected": "رد شده"}
STATE = {"pending": "در انتظار", "confirmed": "تأیید شده", "cancelled": "لغو شده", "completed": "انجام شده"}
MONTHS = "فروردین اردیبهشت خرداد تیر مرداد شهریور مهر آبان آذر دی بهمن اسفند".split()

def jalali(d):
    y = d.year + 1 if d.month > 2 else d.year
    n = (355666 + 365 * d.year + (y + 3) // 4 - (y + 99) // 100 + (y + 399) // 400 + d.day
         + [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334][d.month - 1])
    jy, n = -1595 + 33 * (n // 12053), n % 12053
    jy, n = jy + 4 * (n // 1461), n % 1461
    if n > 365:
        jy, n = jy + (n - 1) // 365, (n - 1) % 365
    jm, jd = (n // 31, n % 31) if n < 186 else (6 + (n - 186) // 30, (n - 186) % 30)
    return f"{jd + 1} {MONTHS[jm]} {jy}"

def keys(buttons, width=2):
    rows = [buttons[i:i + width] for i in range(0, len(buttons), width)]
    return {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in rows]}

class Bot:
    def __init__(self, db, api, admins, clock=None, admin_api=None, relay=None):
        self.db, self.api, self.admins, self.flow = db, api, set(admins), {}
        self.menus = {}  # chat -> message id of the one open selection menu
        self.admin_api, self.relay = admin_api or api, relay
        self.clock = clock or (lambda: datetime.now(ZoneInfo(e.setting(db, "timezone"))))

    def say(self, chat, text, markup=None):
        extra = {"reply_markup": markup} if markup else {}
        sent = self.api("sendMessage", chat_id=chat, text=text, **extra)
        if markup and "inline_keyboard" in markup:
            self.close_menu(chat)
            if sent:
                self.menus[chat] = sent["message_id"]

    def close_menu(self, chat):
        if chat in self.menus:
            self.api("deleteMessage", chat_id=chat, message_id=self.menus.pop(chat))

    def one(self, sql, *args):
        return self.db.execute(sql, args).fetchone()

    def waiting(self, uid):
        """The reservation this user still owes a receipt for."""
        return self.one("""SELECT * FROM reservations WHERE user_id=? AND method='bank_transfer' AND status='pending'
            AND payment_status IN ('unpaid','rejected') AND hold_until>? ORDER BY id DESC""", uid, e.stamp(self.clock()))

    def handle(self, update):
        q = update.get("callback_query")
        m = q["message"] if q else update.get("message")
        if not m or m["chat"]["type"] != "private":
            return
        tid = (q or m)["from"]["id"]
        if q:
            self.api("answerCallbackQuery", callback_query_id=q["id"])
        try:
            self.click(tid, q["data"]) if q else self.message(tid, m)
        except e.BookingError as err:
            self.say(tid, str(err))
        except (KeyError, ValueError):
            self.say(tid, "لطفاً دوباره از «رزرو تایم» شروع کنید.", MENU)

    def message(self, tid, m):
        text, user = m.get("text", ""), self.one("SELECT * FROM users WHERE telegram_id=?", tid)
        f = self.flow.setdefault(tid, {})
        if text == "/id":
            return self.say(tid, str(tid))
        if text == "/profile" or (not user and (text == "/start" or "step" not in f)):
            f.clear(); f["step"] = "name"
            return self.say(tid, "نام و نام خانوادگی خود را بنویسید:")
        if f.get("step") == "name":
            if not 3 <= len(text.strip()) <= 60:
                return self.say(tid, "لطفاً نام کامل را وارد کنید.")
            f.update(step="phone", name=text.strip())
            return self.say(tid, "شماره موبایل را بفرستید:", {"keyboard": [[{"text": "ارسال شماره من", "request_contact": True}]], "resize_keyboard": True})
        if f.get("step") == "phone":
            c = m.get("contact")
            if c and c.get("user_id") != tid:
                raise e.BookingError("لطفاً شماره خودتان را ارسال کنید.")
            number = e.phone(c["phone_number"] if c else text)
            self.db.execute("""INSERT INTO users(telegram_id,full_name,phone) VALUES(?,?,?) ON CONFLICT(telegram_id)
                DO UPDATE SET full_name=excluded.full_name, phone=excluded.phone""", (tid, f["name"], number))
            f.clear()
            return self.say(tid, "ثبت شد.", MENU)
        if m.get("photo") or m.get("document"):
            return self.receipt(tid, user, m)
        if text == "رزرو تایم":
            f.clear(); f["games"] = set()
            return self.say(tid, "چه بازی‌هایی می‌خوای بازی کنی؟", self.games(f))
        if text == "رزروهای من":
            rows = self.db.execute("SELECT * FROM reservations WHERE user_id=? ORDER BY id DESC LIMIT 5", (user["id"],)).fetchall()
            cancel = [(f"لغو {r['code']}", f"cx:{r['id']}") for r in rows
                      if r["status"] in ("pending", "confirmed") and r["start_utc"] > e.stamp(self.clock())]
            return self.say(tid, "\n\n".join(map(self.describe, rows)) or "رزروی ندارید.", keys(cancel, 1) if cancel else MENU)
        if text == "راهنمای استفاده":
            return self.say(tid, "بازی، کنسول، تعداد دسته، تاریخ و ساعت را انتخاب کنید. ویرایش اطلاعات: /profile", MENU)
        if text == "ارتباط با گیم‌سنتر":
            return self.say(tid, e.setting(self.db, "contact") or "لطفاً حضوری به گیم‌سنتر مراجعه کنید.", MENU)
        self.say(tid, "یکی از گزینه‌ها را انتخاب کنید.", MENU)

    def games(self, f):
        rows = self.db.execute("SELECT id,name FROM games WHERE id IN (SELECT game_id FROM console_games) ORDER BY name")
        buttons = [(("✅ " if i in f["games"] else "") + n, f"g:{i}") for i, n in rows]
        return keys(buttons + [("تأیید بازی‌ها", "gok")])

    def describe(self, r):
        tz = ZoneInfo(e.setting(self.db, "timezone"))
        a, b = (datetime.fromisoformat(r[k] + "+00:00").astimezone(tz) for k in ("start_utc", "end_utc"))
        names = "، ".join(x[0] for x in self.db.execute("SELECT game_name FROM reservation_games WHERE reservation_id=?", (r["id"],)))
        expired = r["status"] == "pending" and r["hold_until"] and r["hold_until"] <= e.stamp(self.clock())
        return (f"{r['code']}\n{jalali(date.fromisoformat(r['operating_day']))} | {a:%H:%M} تا {b:%H:%M}\n"
                f"کنسول {r['console_id']} | دسته: {r['controllers']}\n{names}\n{r['total_price']:,} تومان\n"
                f"پرداخت: {PAY[r['payment_status']]} | وضعیت: {'منقضی' if expired else STATE[r['status']]}")

    def click(self, tid, data):
        key, _, value = data.partition(":")
        if key in ("ok", "no"):
            return self.decide(tid, int(value), key == "ok")
        user = self.one("SELECT * FROM users WHERE telegram_id=?", tid)
        if key == "cx":
            return self.say(tid, "این رزرو لغو شود؟", keys([("بله، لغو شود", f"cy:{int(value)}"), ("خیر", "keep:")], 1))
        if key == "keep":
            return self.close_menu(tid)
        if key == "cy":
            r = e.cancel_own(self.db, int(value), user["id"], self.clock())
            self.close_menu(tid)
            self.say(tid, f"رزرو {r['code']} لغو شد.", MENU)
            note = "\nمبلغ پرداخت شده بود؛ بازپرداخت را بررسی کنید." if r["payment_status"] in ("paid", "awaiting_verification") else ""
            for a in self.admins:
                self.admin_api("sendMessage", chat_id=a, text=f"لغو توسط مشتری\n{user['full_name']} {user['phone']}\n{self.describe(r)}{note}")
            return
        f, now = self.flow[tid], self.clock()
        if key == "g":
            f["games"] ^= {int(value)}
            return self.say(tid, "بازی‌های انتخابی را تغییر دهید یا تأیید کنید:", self.games(f))
        if key == "gok":
            found = e.compatible(self.db, f["games"])
            if not found:
                return self.say(tid, "متأسفانه هیچ کنسولی تمام بازی‌های انتخابی شما را ندارد. لطفاً ترکیب بازی‌ها را تغییر دهید.")
            return self.say(tid, "کنسول را انتخاب کنید:", keys([(f"کنسول {c}" + (" (PS4)" if c == 4 else " (PS5)"), f"c:{c}") for c in found]))
        if key == "c":
            f["console"] = int(value)
            top = int(e.setting(self.db, "max_controllers"))
            return self.say(tid, "چند دسته؟", keys([(f"{n} دسته - ساعتی {e.rate(self.db, f['console'], n):,}", f"n:{n}") for n in range(1, top + 1)], 1))
        if key == "n":
            f["n"] = int(value)
            last = int(e.setting(self.db, "max_advance_days"))
            days = [now.date() + timedelta(i) for i in range(-1, last + 1)]
            return self.say(tid, "تاریخ:", keys([(jalali(d), f"d:{d}") for d in days if e.window(self.db, d)[1] > now], 3))
        if key == "d":
            f["day"] = date.fromisoformat(value)
            return self.say(tid, "مدت:", keys([(f"{int(x) / 60:g} ساعت", f"m:{x}") for x in e.setting(self.db, "durations").split(",")]))
        if key == "m":
            f["minutes"] = int(value)
            free = e.slots(self.db, f["console"], f["day"], f["minutes"], now)
            if not free:
                return self.say(tid, "زمان خالی وجود ندارد. تاریخ، مدت یا کنسول دیگری انتخاب کنید.")
            label = lambda t: f"{t:%H:%M}" + (" بامداد" if t.date() > f["day"] else "")
            return self.say(tid, "ساعت شروع:", keys([(label(t), f"t:{t.isoformat()}") for t in free], 3))
        if key == "t":
            f["start"] = datetime.fromisoformat(value)
            price = round(e.rate(self.db, f["console"], f["n"]) * f["minutes"] / 60)
            end = f["start"] + timedelta(minutes=f["minutes"])
            names = "، ".join(self.one("SELECT name FROM games WHERE id=?", g)[0] for g in f["games"])
            return self.say(tid, f"{user['full_name']} - {user['phone']}\n{names}\nکنسول {f['console']} | دسته: {f['n']}\n"
                f"{jalali(f['day'])} | {f['start']:%H:%M} تا {end:%H:%M}\nمبلغ کل: {price:,} تومان",
                keys([("کارت به کارت", "pay:bank_transfer"), ("پرداخت حضوری", "pay:in_person"), ("ویرایش رزرو", "edit")], 1))
        if key == "edit":
            return self.say(tid, "بازی‌ها را تغییر دهید:", self.games(f))
        if key == "pay" and value in ("bank_transfer", "in_person"):
            if value == "bank_transfer" and self.waiting(user["id"]):
                raise e.BookingError("اول رسید رزرو قبلی را بفرستید.")
            if value == "bank_transfer" and not (e.setting(self.db, "card_number") and e.setting(self.db, "card_name")):
                raise e.BookingError("پرداخت کارت به کارت فعلاً فعال نیست. پرداخت حضوری را انتخاب کنید.")
            rid = e.book(self.db, user["id"], f["console"], f["games"], f["day"], f["start"], f["minutes"], value, now, f["n"])
            del self.flow[tid]
            self.close_menu(tid)
            r = self.one("SELECT * FROM reservations WHERE id=?", rid)
            if value == "in_person":
                self.say(tid, "رزرو ثبت شد. هزینه را در گیم‌سنتر پرداخت کنید.\n\n" + self.describe(r), MENU)
                for a in self.admins:
                    self.admin_api("sendMessage", chat_id=a, text=f"رزرو حضوری\n{user['full_name']} {user['phone']}\n{self.describe(r)}")
                return
            return self.say(tid, f"مبلغ {r['total_price']:,} تومان را به این کارت واریز کنید:\n{e.setting(self.db, 'card_number')}\n"
                f"به نام {e.setting(self.db, 'card_name')}\n\nسپس تا {e.setting(self.db, 'hold_minutes')} دقیقه عکس یا PDF رسید را همین‌جا بفرستید.\nکد: {r['code']}", MENU)

    def receipt(self, tid, user, m):
        r, doc = self.waiting(user["id"]), m.get("document")
        if not r:
            raise e.BookingError("رزروی در انتظار رسید ندارید یا مهلت آن تمام شده است.")
        if doc and (doc.get("mime_type") not in ("image/jpeg", "image/png", "application/pdf") or doc.get("file_size", 0) > 10_000_000):
            raise e.BookingError("فقط JPG، PNG یا PDF تا ۱۰ مگابایت.")
        e.submit_receipt(self.db, r["id"], user["id"], doc["file_id"] if doc else m["photo"][-1]["file_id"], self.clock())
        self.say(tid, "رسید دریافت شد و در انتظار تأیید است.", MENU)
        r = self.one("SELECT * FROM reservations WHERE id=?", r["id"])
        for a in self.admins:
            caption = f"{user['full_name']} {user['phone']}\n{self.describe(r)}"[:1024]
            markup = keys([("تأیید", f"ok:{r['id']}"), ("رد", f"no:{r['id']}")])
            if self.relay:
                self.relay(a, r["receipt_file_id"], caption, markup)
            else:
                self.api("copyMessage", chat_id=a, from_chat_id=tid, message_id=m["message_id"], caption=caption, reply_markup=markup)

    def decide(self, tid, rid, approve):
        if tid not in self.admins:
            return
        e.review(self.db, rid, tid, approve, self.clock())
        owner = self.one("SELECT u.telegram_id, r.code FROM reservations r JOIN users u ON u.id=r.user_id WHERE r.id=?", rid)
        self.say(owner[0], f"پرداخت رزرو {owner[1]} تأیید شد." if approve else
                 f"رسید رزرو {owner[1]} تأیید نشد. لطفاً رسید صحیح را دوباره بفرستید.")
        if tid:  # 0 means the web panel
            self.say(tid, f"{owner[1]}: {'تأیید شد' if approve else 'رد شد'}")

def make_api(token):
    base = f"https://api.telegram.org/bot{token}/"
    def api(method, **params):
        req = urllib.request.Request(base + method, json.dumps(params).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=40) as res:
                return json.load(res)["result"]
        except OSError as err:  # never log the URL: it holds the token
            print(method, "failed:", err)
    return api

def make_relay(api, token, admin_token):
    """Copy a receipt from the customer bot to the admin bot (file ids differ between bots)."""
    def relay(chat, file_id, caption, markup=None):
        info = api("getFile", file_id=file_id)
        if not info:
            return False
        name = "receipt." + info["file_path"].rsplit(".", 1)[-1]
        boundary = uuid.uuid4().hex
        fields = {"chat_id": chat, "caption": caption, "reply_markup": json.dumps(markup or {"inline_keyboard": []})}
        body = "".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in fields.items()).encode()
        try:
            with urllib.request.urlopen(f"https://api.telegram.org/file/bot{token}/{info['file_path']}", timeout=40) as res:
                data = res.read()
            body += (f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="{name}"\r\n'
                     "Content-Type: application/octet-stream\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
            req = urllib.request.Request(f"https://api.telegram.org/bot{admin_token}/sendDocument", body,
                                         {"Content-Type": f"multipart/form-data; boundary={boundary}"})
            urllib.request.urlopen(req, timeout=60).close()
            return True
        except OSError as err:
            print("receipt relay failed:", err)
            return False
    return relay

def poll(api, handle):
    offset = 0
    while True:
        updates = api("getUpdates", offset=offset, timeout=30)
        if updates is None:
            time.sleep(5)
        for u in updates or []:
            offset = u["update_id"] + 1
            try:
                handle(u)
            except Exception as err:
                print("update failed:", repr(err))

def admin_ids():
    return [int(x) for x in os.environ.get("ADMIN_IDS", "").split(",") if x.strip()]

def main():
    token, admin_token = os.environ["BOT_TOKEN"], os.environ["ADMIN_BOT_TOKEN"]
    api = make_api(token)
    db = e.connect(os.environ.get("DB_PATH", "gamecenter.db"))
    e.setup(db)
    bot = Bot(db, api, admin_ids(), admin_api=make_api(admin_token), relay=make_relay(api, token, admin_token))
    poll(api, bot.handle)

if __name__ == "__main__":
    main()
