# GameCenter Rasht: Telegram Reservation Bots

A Persian Telegram bot for booking consoles at a gaming centre, with a second private bot for management. Written in Python using only the standard library, with SQLite storage.

<p dir="rtl">ربات تلگرام رزرو تایم گیم‌سنتر رشت، همراه با ربات جداگانه برای مدیریت. انتخاب بازی، کنسول، تعداد دسته، تاریخ شمسی و ساعت؛ پرداخت کارت به کارت با تأیید رسید، یا پرداخت حضوری.</p>

## Features

**Customer bot**
- Registration with name and Iranian mobile number
- Multi-game selection; only consoles with *all* selected games are offered
- Controller count, Jalali dates, duration and free start times
- Double-booking protection, including simultaneous requests
- View and cancel upcoming reservations
- Card transfer with receipt upload (JPG, PNG or PDF), or pay in person
- An unpaid card booking is held for 30 minutes
- Only the latest selection menu stays in the chat

**Management bot** (restricted to approved Telegram IDs)
- Approve or reject payment receipts
- Upcoming reservations, cancellations and cash payments
- Recorded takings
- Change prices, card details, durations and contact text

## Business rules
- 7 consoles (console 4 is PS4, the rest PS5)
- Open 08:00 to 03:00 the next day, Asia/Tehran

| Hourly rate (toman) | 1 controller | Each extra controller |
|---|---|---|
| PS4 | 120,000 | +20,000 |
| PS5 | 150,000 | +50,000 |

## Setup
Requires Python 3.9+.

1. Create two bots with [@BotFather](https://t.me/BotFather): one for customers, one for management.
2. `pip install -r requirements.txt`
3. Set the variables listed in `.env.example` in your terminal. The file is a reference only and is not loaded automatically.

   PowerShell:
   ```powershell
   $env:BOT_TOKEN="..."
   $env:ADMIN_BOT_TOKEN="..."
   $env:ADMIN_IDS="..."
   ```
   Linux or macOS: `export BOT_TOKEN=...` and so on.
4. Run `python bot.py` and `python admin.py` in two terminals with the same variables.
5. Press **Start** in the management bot. Send `/id` to either bot to find your Telegram ID.
6. In the management bot, open **تنظیمات** and enter the card number and cardholder name. Card payment stays off until both are set.

For a server that stays online, see [deploy/SERVER.md](deploy/SERVER.md). On a first install there is no `gamecenter.db` to copy, so leave it out of the `scp` command.

## Tests
```
python -m unittest -v
```

## Project layout
| Path | Purpose |
|---|---|
| `core/engine.py` | Database, availability, pricing and booking rules |
| `bot.py` | Customer bot |
| `admin.py` | Management bot |
| `deploy/` | systemd services and server guide |
| `test_*.py` | Automated tests |

## Not yet included
Editing a booking, managing games or consoles and blocking times from the bot, reminders, and automatic backups. Booking progress is lost if the bot restarts; saved bookings are kept.

## Security
Never commit bot tokens or the database. The database holds customers' names and phone numbers.
