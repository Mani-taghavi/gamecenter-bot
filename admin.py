"""Management bot. Env: BOT_TOKEN, ADMIN_BOT_TOKEN, ADMIN_IDS, DB_PATH."""
import os
import bot
from core import engine as e

MENU = {"keyboard": [["رزروهای پیش‌رو", "رسیدهای در انتظار"], ["درآمد", "تنظیمات"]], "resize_keyboard": True}
SETTINGS = {"price_ps4": "قیمت PS4", "extra_ps4": "دسته اضافه PS4", "price_ps5": "قیمت PS5", "extra_ps5": "دسته اضافه PS5",
            "card_number": "شماره کارت", "card_name": "نام صاحب کارت", "durations": "مدت‌ها (دقیقه)",
            "hold_minutes": "مهلت رسید (دقیقه)", "contact": "متن ارتباط با ما"}

class Admin:
    def __init__(self, db, api, main_api, admins, relay, clock=None):
        self.db, self.api, self.admins, self.relay, self.editing = db, api, set(admins), relay, {}
        self.main = bot.Bot(db, main_api, {0}, clock)  # talks to customers

    def say(self, chat, text, markup=MENU):
        self.api("sendMessage", chat_id=chat, text=text, reply_markup=markup)

    def handle(self, update):
        q = update.get("callback_query")
        m = q["message"] if q else update.get("message")
        if not m or m["chat"]["type"] != "private":
            return
        uid, text = (q or m)["from"]["id"], "" if q else m.get("text", "")
        if text == "/id":
            return self.say(uid, str(uid), None)
        if uid not in self.admins:
            return
        if q:
            self.api("answerCallbackQuery", callback_query_id=q["id"])
        try:
            self.click(uid, q["data"]) if q else self.message(uid, text)
        except e.BookingError as err:
            self.say(uid, str(err))

    def card(self, uid, r):
        buttons = []
        if r["receipt_file_id"]:
            buttons.append(("مشاهده رسید", f"see:{r['id']}"))
        if r["status"] != "cancelled":
            if r["payment_status"] == "awaiting_verification":
                buttons += [("تأیید", f"ok:{r['id']}"), ("رد", f"no:{r['id']}")]
            if r["method"] == "in_person" and r["payment_status"] == "unpaid":
                buttons.append(("پرداخت شد", f"paid:{r['id']}"))
            buttons.append(("لغو رزرو", f"ask:{r['id']}"))
        self.say(uid, f"{r['full_name']} {r['phone']}\n{self.main.describe(r)}", bot.keys(buttons))

    def find(self, where, *args):
        return self.db.execute(f"""SELECT r.*, u.full_name, u.phone, u.telegram_id FROM reservations r
            JOIN users u ON u.id=r.user_id WHERE {where} ORDER BY r.start_utc LIMIT 20""", args).fetchall()

    def message(self, uid, text):
        now = e.stamp(self.main.clock())
        if text in ("رزروهای پیش‌رو", "رسیدهای در انتظار"):
            self.editing.pop(uid, None)
            if text == "رزروهای پیش‌رو":
                rows = self.find("r.end_utc>? AND r.status!='cancelled' AND (r.hold_until IS NULL OR r.hold_until>?)", now, now)
            else:
                rows = self.find("r.payment_status='awaiting_verification' AND r.status!='cancelled'")
            for r in rows:
                self.card(uid, r)
            return None if rows else self.say(uid, "موردی نیست.")
        if text == "درآمد":
            self.editing.pop(uid, None)
            total = self.db.execute("SELECT COALESCE(SUM(total_price),0) FROM reservations WHERE payment_status='paid'").fetchone()[0]
            return self.say(uid, f"کل درآمد تأیید شده: {total:,} تومان")
        if text == "تنظیمات":
            self.editing.pop(uid, None)
            return self.say(uid, "کدام را تغییر می‌دهید؟", bot.keys([(v, f"set:{k}") for k, v in SETTINGS.items()]))
        if uid in self.editing and text and text != "/start":
            e.set_setting(self.db, self.editing[uid], text)
            del self.editing[uid]
            return self.say(uid, "ذخیره شد.")
        self.editing.pop(uid, None)
        self.say(uid, "پنل مدیریت گیم‌سنتر")

    def click(self, uid, data):
        key, _, value = data.partition(":")
        if key == "set" and value in SETTINGS:
            self.editing[uid] = value
            return self.say(uid, f"{SETTINGS[value]}\nفعلی: {e.setting(self.db, value) or '-'}\nمقدار جدید را بفرستید:")
        rows = self.find("r.id=?", int(value))
        if not rows:
            return
        r = rows[0]
        if key == "see" and r["receipt_file_id"]:
            if not self.relay(uid, r["receipt_file_id"], r["code"]):
                self.say(uid, "رسید دریافت نشد.")
        elif key in ("ok", "no"):
            self.main.decide(0, r["id"], key == "ok")
            self.say(uid, f"{r['code']}: {'تأیید شد' if key == 'ok' else 'رد شد'}")
        elif key == "ask":
            self.say(uid, f"رزرو {r['code']} لغو شود؟", bot.keys([("بله، لغو شود", f"cancel:{r['id']}")]))
        elif key in ("paid", "cancel"):
            if not e.manage(self.db, r["id"], key, uid, self.main.clock()):
                return self.say(uid, "این عملیات دیگر ممکن نیست.")
            if key == "cancel":
                self.main.say(r["telegram_id"], f"رزرو {r['code']} لغو شد. برای اطلاعات بیشتر با گیم‌سنتر تماس بگیرید.")
            self.say(uid, "انجام شد.")

if __name__ == "__main__":
    token, admin_token = os.environ["BOT_TOKEN"], os.environ["ADMIN_BOT_TOKEN"]
    db = e.connect(os.environ.get("DB_PATH", "gamecenter.db"))
    e.setup(db)
    api, main_api = bot.make_api(admin_token), bot.make_api(token)
    admin = Admin(db, api, main_api, bot.admin_ids(), bot.make_relay(main_api, token, admin_token))
    bot.poll(api, admin.handle)
