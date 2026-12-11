import io
import logging
import os
import re
import sqlite3
import threading
import time
from html import escape

import requests
import telebot
from flask import Flask
from PIL import Image, ImageDraw
from telebot import types

# ================= CONFIGURATION =================
BOT_TOKEN = os.environ.get(
    "BOT_TOKEN", "9286038427:AAENeotKJLMdmZDeXkSW1HnGhXLapMNnoN0"
).strip()
ADMIN_BOT_TOKEN = os.environ.get(
    "ADMIN_BOT_TOKEN", "9031493112:AAGhDrj2O1Y1A8GKZSW1i8kKKzhqhThQBVg"
).strip()
ADMIN_CHAT_ID = os.environ.get("ADMIN_CHAT_ID", "8628601100").strip()
OWNER_URL = os.environ.get("OWNER_URL", "https://t.me/ownerstcsakib").strip()

FREE_APK_LIMIT = 10
BEP20_ADDRESS = "0x785F13d2192363596542b808455b159BdcF2AD18"

PLANS = {
    "plan_30": {
        "name": "30 APK Make",
        "price": "$0.10",
        "credits": 30,
        "lifetime": False,
        "btn": "📦 30 APK Make — $0.10",
    },
    "plan_50": {
        "name": "50 APK Make",
        "price": "$0.15",
        "credits": 50,
        "lifetime": False,
        "btn": "📦 50 APK Make — $0.15",
    },
    "plan_99": {
        "name": "99 APK Make",
        "price": "$0.20",
        "credits": 99,
        "lifetime": False,
        "btn": "📦 99 APK Make — $0.20",
    },
    "plan_120": {
        "name": "120 APK Make",
        "price": "$0.25",
        "credits": 120,
        "lifetime": False,
        "btn": "📦 120 APK Make — $0.25",
    },
    "plan_lifetime": {
        "name": "Lifetime APK Build",
        "price": "$0.99",
        "credits": 0,
        "lifetime": True,
        "btn": "💎 Lifetime APK Build — $0.99",
    },
}

API_URL = "https://app-creator-x.ueu.workers.dev/api/v1/build"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BANNER_PATH = os.path.join(BASE_DIR, "apk_converter_banner.png")
DB_PATH = os.environ.get("DB_PATH", os.path.join(BASE_DIR, "stc_apk_engineer.db")).strip()

MAX_HTML_SIZE = 10 * 1024 * 1024
MAX_ZIP_SIZE = 10 * 1024 * 1024
MAX_ICON_SIZE = 6 * 1024 * 1024
MAX_ICON_PIXELS = 4_000_000
MAX_TOTAL_BODY = 16_842_752
MAX_TOTAL_FILES = MAX_TOTAL_BODY - 64 * 1024
MAX_APP_NAME_UTF16 = 80
MAX_APP_NAME_UTF8 = 120

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger("stc_apk_engineer")

if not BOT_TOKEN or ":" not in BOT_TOKEN:
    raise SystemExit("Set a valid BOT_TOKEN before running.")
if not ADMIN_BOT_TOKEN or ":" not in ADMIN_BOT_TOKEN:
    raise SystemExit("Set a valid ADMIN_BOT_TOKEN before running.")
if not ADMIN_CHAT_ID or not ADMIN_CHAT_ID.lstrip("-").isdigit():
    raise SystemExit("Set a valid numeric ADMIN_CHAT_ID before running.")

ADMIN_CHAT_ID_INT = int(ADMIN_CHAT_ID)

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML", threaded=True, num_threads=8)
admin_bot = telebot.TeleBot(ADMIN_BOT_TOKEN, parse_mode="HTML", threaded=True, num_threads=4)

sessions = {}
db_lock = threading.Lock()

app = Flask(__name__)


@app.route("/", methods=["GET", "HEAD"])
def health_root():
    return {
        "status": "online",
        "service": "STC APK ENGINEER",
        "powered_by": "STC COMMUNITY",
        "timestamp": int(time.time()),
    }, 200


@app.route("/ping", methods=["GET", "HEAD"])
@app.route("/health", methods=["GET", "HEAD"])
def health_ping():
    return "OK - STC APK ENGINEER ALIVE", 200


def run_web_server():
    port = int(os.environ.get("PORT", 8080))
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    logger.info("Keep-Alive HTTP server starting on port %s...", port)
    app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)


def init_db():
    db_dir = os.path.dirname(os.path.abspath(DB_PATH))
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    with db_lock:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        cur.execute(
            "CREATE TABLE IF NOT EXISTS users ("
            "user_id INTEGER PRIMARY KEY, username TEXT, full_name TEXT, "
            "apk_count INTEGER DEFAULT 0, extra_credits INTEGER DEFAULT 0, "
            "is_lifetime INTEGER DEFAULT 0, pending_order_id INTEGER DEFAULT NULL)"
        )
        cur.execute(
            "CREATE TABLE IF NOT EXISTS orders ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, username TEXT, "
            "full_name TEXT, plan_key TEXT, plan_name TEXT, plan_price TEXT, "
            "credits_to_add INTEGER DEFAULT 0, is_lifetime INTEGER DEFAULT 0, "
            "proof_text TEXT, status TEXT DEFAULT 'pending', created_at INTEGER)"
        )
        conn.commit()
        conn.close()


def ensure_user(user):
    if not user:
        return
    with db_lock:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        username = user.username or ""
        full_name = f"{user.first_name or ''} {user.last_name or ''}".strip() or "User"
        cur.execute("SELECT user_id FROM users WHERE user_id = ?", (user.id,))
        if cur.fetchone() is None:
            cur.execute(
                "INSERT INTO users (user_id, username, full_name, apk_count, extra_credits, is_lifetime) "
                "VALUES (?, ?, ?, 0, 0, 0)",
                (user.id, username, full_name),
            )
        else:
            cur.execute(
                "UPDATE users SET username = ?, full_name = ? WHERE user_id = ?",
                (username, full_name, user.id),
            )
        conn.commit()
        conn.close()


def get_user_data(user_id):
    with db_lock:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        cur.execute(
            "SELECT apk_count, extra_credits, is_lifetime, pending_order_id, username, full_name "
            "FROM users WHERE user_id = ?",
            (user_id,),
        )
        row = cur.fetchone()
        conn.close()
        if not row:
            return {
                "apk_count": 0,
                "extra_credits": 0,
                "is_lifetime": 0,
                "pending_order_id": None,
                "username": "",
                "full_name": "User",
            }
        return {
            "apk_count": row[0],
            "extra_credits": row[1],
            "is_lifetime": row[2],
            "pending_order_id": row[3],
            "username": row[4],
            "full_name": row[5],
        }


def get_remaining_builds(user_id):
    udata = get_user_data(user_id)
    if udata["is_lifetime"]:
        return -1
    free_left = max(0, FREE_APK_LIMIT - udata["apk_count"])
    return free_left + max(0, udata["extra_credits"])


def can_build_apk(user_id):
    rem = get_remaining_builds(user_id)
    return rem == -1 or rem > 0


def consume_build_credit(user_id):
    with db_lock:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        cur.execute(
            "SELECT apk_count, extra_credits, is_lifetime FROM users WHERE user_id = ?",
            (user_id,),
        )
        row = cur.fetchone()
        if not row:
            conn.close()
            return
        apk_count, extra_credits, is_lifetime = row
        if is_lifetime:
            cur.execute("UPDATE users SET apk_count = apk_count + 1 WHERE user_id = ?", (user_id,))
        elif apk_count < FREE_APK_LIMIT:
            cur.execute("UPDATE users SET apk_count = apk_count + 1 WHERE user_id = ?", (user_id,))
        elif extra_credits > 0:
            cur.execute(
                "UPDATE users SET apk_count = apk_count + 1, extra_credits = extra_credits - 1 WHERE user_id = ?",
                (user_id,),
            )
        conn.commit()
        conn.close()


def create_order(user_id, username, full_name, plan_key, proof_text):
    plan = PLANS[plan_key]
    with db_lock:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO orders (user_id, username, full_name, plan_key, plan_name, plan_price, "
            "credits_to_add, is_lifetime, proof_text, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
            (
                user_id,
                username,
                full_name,
                plan_key,
                plan["name"],
                plan["price"],
                plan["credits"],
                1 if plan["lifetime"] else 0,
                proof_text,
                int(time.time()),
            ),
        )
        order_id = cur.lastrowid
        cur.execute("UPDATE users SET pending_order_id = ? WHERE user_id = ?", (order_id, user_id))
        conn.commit()
        conn.close()
        return order_id


def get_order(order_id):
    with db_lock:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        cur.execute(
            "SELECT id, user_id, username, full_name, plan_key, plan_name, plan_price, "
            "credits_to_add, is_lifetime, proof_text, status FROM orders WHERE id = ?",
            (order_id,),
        )
        row = cur.fetchone()
        conn.close()
        if not row:
            return None
        return {
            "id": row[0],
            "user_id": row[1],
            "username": row[2],
            "full_name": row[3],
            "plan_key": row[4],
            "plan_name": row[5],
            "plan_price": row[6],
            "credits_to_add": row[7],
            "is_lifetime": row[8],
            "proof_text": row[9],
            "status": row[10],
        }


def resolve_order(order_id, approved: bool):
    with db_lock:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        cur.execute(
            "SELECT user_id, credits_to_add, is_lifetime, status FROM orders WHERE id = ?",
            (order_id,),
        )
        row = cur.fetchone()
        if not row or row[3] != "pending":
            conn.close()
            return None
        user_id, credits_to_add, is_lifetime, _ = row
        new_status = "approved" if approved else "rejected"
        cur.execute("UPDATE orders SET status = ? WHERE id = ?", (new_status, order_id))
        if approved:
            if is_lifetime:
                cur.execute(
                    "UPDATE users SET is_lifetime = 1, pending_order_id = NULL WHERE user_id = ?",
                    (user_id,),
                )
            else:
                cur.execute(
                    "UPDATE users SET extra_credits = extra_credits + ?, pending_order_id = NULL WHERE user_id = ?",
                    (credits_to_add, user_id),
                )
        else:
            cur.execute(
                "UPDATE users SET pending_order_id = NULL WHERE user_id = ?",
                (user_id,),
            )
        conn.commit()
        conn.close()
        return user_id


def ensure_banner():
    if os.path.exists(BANNER_PATH):
        return
    w, h = 1024, 1024
    im = Image.new("RGB", (w, h), "#070b19")
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((120, 120, 904, 904), radius=80, fill="#0f172a", outline="#00d2ff", width=8)
    im.save(BANNER_PATH, "PNG", optimize=True)


def kb_main_menu(user_id=None):
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(types.InlineKeyboardButton("🚀 Create APK", callback_data="menu:new"))
    if user_id:
        udata = get_user_data(user_id)
        if not udata["is_lifetime"]:
            kb.add(types.InlineKeyboardButton("💎 Buy APK Plans / Pro", callback_data="sub:plans"))
    kb.add(
        types.InlineKeyboardButton("📘 How it works", callback_data="menu:help"),
        types.InlineKeyboardButton("ℹ️ About", callback_data="menu:about"),
    )
    kb.add(types.InlineKeyboardButton("👑 Contact Owner", url=OWNER_URL))
    return kb


def kb_plans_menu(user_id):
    udata = get_user_data(user_id)
    kb = types.InlineKeyboardMarkup(row_width=1)
    if not udata["pending_order_id"]:
        for key, plan in PLANS.items():
            kb.add(types.InlineKeyboardButton(plan["btn"], callback_data=f"plan:{key}"))
    kb.add(types.InlineKeyboardButton("👑 Contact Owner", url=OWNER_URL))
    kb.add(types.InlineKeyboardButton("⬅️ Back to menu", callback_data="menu:home"))
    return kb


def kb_plan_checkout(plan_key, has_pending=False):
    kb = types.InlineKeyboardMarkup(row_width=1)
    if not has_pending:
        kb.add(
            types.InlineKeyboardButton(
                "✅ I Have Paid (Submit Proof)", callback_data=f"sub:submit:{plan_key}"
            )
        )
    kb.add(types.InlineKeyboardButton("👑 Contact Owner", url=OWNER_URL))
    kb.add(
        types.InlineKeyboardButton("🔙 Change Plan", callback_data="sub:plans"),
        types.InlineKeyboardButton("⬅️ Back to menu", callback_data="menu:home"),
    )
    return kb


def kb_cancel():
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("✖️ Cancel", callback_data="flow:cancel"))
    return kb


def kb_back():
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(types.InlineKeyboardButton("👑 Contact Owner", url=OWNER_URL))
    kb.add(types.InlineKeyboardButton("⬅️ Back to menu", callback_data="menu:home"))
    return kb


def kb_confirm():
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        types.InlineKeyboardButton("✅ Build APK", callback_data="flow:build"),
        types.InlineKeyboardButton("✏️ Rename", callback_data="flow:rename"),
    )
    kb.add(types.InlineKeyboardButton("✖️ Cancel", callback_data="flow:cancel"))
    return kb


def progress(step, label):
    cells = ["✅" if i < step else ("🔵" if i == step else "⚪") for i in range(5)]
    row_str = "  ".join(cells)
    return f"<b>STC APK ENGINEER — Step {step + 1}/5 ({label})</b>\n{row_str}\n"


def reset(chat_id):
    sessions.pop(chat_id, None)
    try:
        bot.clear_step_handler_by_chat_id(chat_id)
    except Exception:
        pass


def safe_name(value):
    return escape(value or "")


def validate_app_name(value):
    value = (value or "").strip()
    if not value:
        return "Please send a non-empty app name."
    utf16_units = len(value.encode("utf-16-le")) // 2
    utf8_bytes = len(value.encode("utf-8"))
    if utf16_units > MAX_APP_NAME_UTF16:
        return f"Name is too long ({utf16_units}/80 UTF-16 units)."
    if utf8_bytes > MAX_APP_NAME_UTF8:
        return f"Name is too large ({utf8_bytes}/120 UTF-8 bytes)."
    if any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in value):
        return "The app name cannot contain control characters."
    return None


def validate_icon(content):
    if not content:
        return "The icon file is empty."
    try:
        with Image.open(io.BytesIO(content)) as image:
            if image.format not in ("PNG", "JPEG"):
                return "Only PNG and JPEG icons are supported."
            width, height = image.size
            if width * height > MAX_ICON_PIXELS:
                return "The icon is too large: maximum is 4 megapixels."
            if image.format == "PNG" and image.info.get("interlace"):
                return "Interlaced PNG icons are not supported. Please export a regular PNG."
    except Exception:
        return "That file is not a valid PNG or JPEG image."
    return None


def get_status_line(user_id):
    udata = get_user_data(user_id)
    if udata["is_lifetime"]:
        return f"💎 <b>Plan:</b> Lifetime APK Build (Unlimited) | Total Built: {udata['apk_count']}"
    rem = get_remaining_builds(user_id)
    free_left = max(0, FREE_APK_LIMIT - udata["apk_count"])
    return (
        f"📊 <b>Available Builds:</b> {rem} APK(s) "
        f"<i>(Free: {free_left}/{FREE_APK_LIMIT} + Paid: {udata['extra_credits']})</i>"
    )


def plans_overview_text(user_id, limit_reached=False):
    udata = get_user_data(user_id)
    header = (
        "🚫 <b>APK Build Limit Reached!</b>\n\n"
        if limit_reached
        else "💎 <b>STC APK ENGINEER — Subscription Plans</b>\n\n"
    )
    pending_note = (
        "\n\n⏳ <i>You already have a pending order under admin review. Please wait for approval.</i>"
        if udata["pending_order_id"]
        else "\n\n👇 <b>Select a package below to view payment instructions:</b>"
    )
    return (
        header
        + "1️⃣ <b>30 APK Make</b> — <code>$0.10</code>\n"
        + "2️⃣ <b>50 APK Make</b> — <code>$0.15</code>\n"
        + "3️⃣ <b>99 APK Make</b> — <code>$0.20</code>\n"
        + "4️⃣ <b>120 APK Make</b> — <code>$0.25</code>\n"
        + "5️⃣ <b>Lifetime APK Build</b> — <code>$0.99</code> <i>(Unlimited Forever)</i>\n\n"
        + "🌐 <b>Payment Method:</b> BEP-20 (BSC)"
        + pending_note
        + "\n\n⚡ <i>Powered by STC COMMUNITY</i>"
    )


def plan_checkout_text(user_id, plan_key):
    plan = PLANS[plan_key]
    udata = get_user_data(user_id)
    benefit = (
        "Unlimited Lifetime APK Builds"
        if plan["lifetime"]
        else f"+{plan['credits']} APK Build Credits"
    )
    pending_note = (
        "\n\n⏳ <i>Your payment proof is currently under admin review. Please wait for approval.</i>"
        if udata["pending_order_id"]
        else "\n\nAfter sending the exact payment, tap <b>✅ I Have Paid (Submit Proof)</b> and send your <b>Transaction Hash (TxID)</b> or <b>Payment Screenshot</b>."
    )
    return (
        f"💳 <b>STC APK ENGINEER — Checkout</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"📦 <b>Selected Plan:</b> {plan['name']}\n"
        f"🎁 <b>Benefit:</b> {benefit}\n"
        f"💰 <b>Amount to Pay:</b> <code>{plan['price']}</code> (USDT / BNB)\n"
        f"🌐 <b>Network:</b> BEP-20 (BSC)\n\n"
        f"📋 <b>BEP-20 ADDRESS (Tap to copy):</b>\n"
        f"<code>{BEP20_ADDRESS}</code>{pending_note}\n\n"
        f"⚡ <i>Powered by STC COMMUNITY</i>"
    )


def send_home(chat_id, intro=True):
    status_line = get_status_line(chat_id)
    text = (
        f"<b>STC APK ENGINEER</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🌐 Website → 📱 Android APK\n\n"
        f"Convert your HTML website or ZIP project into an Android APK in seconds.\n\n"
        f"{status_line}\n\n"
        f"⚡ <i>Powered by STC COMMUNITY</i>"
        if intro
        else f"<b>STC APK ENGINEER</b>\n\n{status_line}\n\nChoose an action below to continue:\n\n⚡ <i>Powered by STC COMMUNITY</i>"
    )
    if os.path.exists(BANNER_PATH):
        with open(BANNER_PATH, "rb") as photo:
            bot.send_photo(chat_id, photo, caption=text, reply_markup=kb_main_menu(chat_id))
    else:
        bot.send_message(chat_id, text, reply_markup=kb_main_menu(chat_id))


def flow_screen(chat_id, text, markup=None, source=None):
    session = sessions.get(chat_id)
    if session is None:
        return None
    msg = source
    if msg is None:
        msg = bot.send_message(chat_id, text, reply_markup=markup)
    elif msg.content_type == "photo":
        bot.edit_message_caption(text, chat_id, msg.message_id, reply_markup=markup)
    else:
        bot.edit_message_text(text, chat_id, msg.message_id, reply_markup=markup)
    session["ui_message"] = msg
    return msg


def flow_next(chat_id, text, handler, *args, source=None, markup=None):
    msg = flow_screen(chat_id, text, markup or kb_cancel(), source=source)
    bot.register_next_step_handler(msg, handler, *args)
    return msg


def edit_ui_message(message, text, markup=None):
    try:
        if message.content_type == "photo":
            bot.edit_message_caption(text, message.chat.id, message.message_id, reply_markup=markup)
        else:
            bot.edit_message_text(text, message.chat.id, message.message_id, reply_markup=markup)
    except Exception as exc:
        logger.debug("UI status update failed: %s", exc)


def api_error_message(resp):
    try:
        payload = resp.json()
        detail = payload.get("error", resp.text)
    except ValueError:
        detail = resp.text or f"HTTP {resp.status_code}"
    status_help = {
        400: "Please check the app name and uploaded files.",
        413: "The complete request is too large. Try smaller files.",
        415: "The upload format was rejected. Please try again.",
        429: "The build service is rate-limited. Please wait a minute and retry.",
        500: "The build service failed unexpectedly. Please retry with smaller files.",
    }.get(resp.status_code, "Please try again later.")
    return f"{escape(str(detail))}\n\n<i>{status_help}</i>"


def animate_build(message, stop_event):
    frames = ["◐", "◓", "◑", "◒"]
    stages = [
        ("Uploading website", "📤", 25),
        ("Preparing WebView", "🧩", 45),
        ("Compiling Android package", "⚙️", 70),
        ("Signing APK package", "🔐", 88),
        ("Finalizing APK", "📦", 96),
    ]
    index = 0
    while not stop_event.is_set():
        label, icon, percent = stages[index % len(stages)]
        filled = max(1, percent // 10)
        bar = "🟦" * filled + "▫️" * (10 - filled)
        text = (
            f"<b>{frames[index % len(frames)]} STC APK ENGINEER</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>BUILD IN PROGRESS</b>\n\n"
            f"{icon} <b>{label}</b>\n"
            f"{bar} <b>{percent}%</b>\n\n"
            f"☕ Please wait while STC Engine builds your APK…\n"
            f"⚡ <i>Powered by STC COMMUNITY</i>"
        )
        edit_ui_message(message, text)
        index += 1
        stop_event.wait(1.5)


HELP_TEXT = (
    "<b>📘 How STC APK ENGINEER Works</b>\n\n"
    "<b>1.</b> Tap <b>🚀 Create APK</b>\n"
    "<b>2.</b> Enter your app name (up to 80 UTF-16 units / 120 UTF-8 bytes)\n"
    "<b>3.</b> Upload <code>.html</code>, <code>.htm</code>, or a ZIP with <code>index.html</code> (up to 10 MiB)\n"
    "<b>4.</b> Upload a non-interlaced PNG/JPEG icon (up to 6 MiB, 4 MP)\n"
    "<b>5.</b> Review and build your APK\n\n"
    "⚡ <i>Powered by STC COMMUNITY</i>"
)

ABOUT_TEXT = (
    "<b>ℹ️ About STC APK ENGINEER</b>\n\n"
    "<b>STC APK ENGINEER</b> converts HTML websites and ZIP web projects into Android APKs.\n\n"
    "⚡ <b>Powered by STC COMMUNITY</b>"
)


@bot.message_handler(commands=["start", "menu"])
def cmd_start(message):
    ensure_user(message.from_user)
    reset(message.chat.id)
    send_home(message.chat.id)


@bot.message_handler(commands=["help"])
def cmd_help(message):
    ensure_user(message.from_user)
    bot.send_message(message.chat.id, HELP_TEXT, reply_markup=kb_back())


@bot.message_handler(commands=["about"])
def cmd_about(message):
    ensure_user(message.from_user)
    bot.send_message(message.chat.id, ABOUT_TEXT, reply_markup=kb_back())


@bot.message_handler(commands=["cancel"])
def cmd_cancel(message):
    ensure_user(message.from_user)
    reset(message.chat.id)
    bot.send_message(
        message.chat.id,
        "✖️ <b>Cancelled</b>\n\n⚡ <i>Powered by STC COMMUNITY</i>",
        reply_markup=kb_main_menu(message.chat.id),
    )


@bot.message_handler(commands=["newapk"])
def cmd_newapk(message):
    ensure_user(message.from_user)
    start_flow(message.chat.id)


@bot.message_handler(commands=["subscribe", "pro", "plans"])
def cmd_subscribe(message):
    ensure_user(message.from_user)
    reset(message.chat.id)
    udata = get_user_data(message.chat.id)
    if udata["is_lifetime"]:
        bot.send_message(
            message.chat.id,
            "💎 <b>You already have Lifetime APK Build!</b>\n\n⚡ <i>Powered by STC COMMUNITY</i>",
            reply_markup=kb_main_menu(message.chat.id),
        )
        return
    bot.send_message(
        message.chat.id,
        plans_overview_text(message.chat.id),
        reply_markup=kb_plans_menu(message.chat.id),
    )


@bot.callback_query_handler(func=lambda c: c.data == "menu:home")
def cb_home(call):
    ensure_user(call.from_user)
    chat_id = call.message.chat.id
    reset(chat_id)
    bot.answer_callback_query(call.id)
    edit_ui_message(
        call.message,
        f"<b>STC APK ENGINEER</b>\n\n{get_status_line(chat_id)}\n\n⚡ <i>Powered by STC COMMUNITY</i>",
        markup=kb_main_menu(chat_id),
    )


@bot.callback_query_handler(func=lambda c: c.data == "menu:help")
def cb_help(call):
    bot.answer_callback_query(call.id)
    edit_ui_message(call.message, HELP_TEXT, markup=kb_back())


@bot.callback_query_handler(func=lambda c: c.data == "menu:about")
def cb_about(call):
    bot.answer_callback_query(call.id)
    edit_ui_message(call.message, ABOUT_TEXT, markup=kb_back())


@bot.callback_query_handler(func=lambda c: c.data == "sub:plans")
def cb_sub_plans(call):
    ensure_user(call.from_user)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    udata = get_user_data(chat_id)
    if udata["is_lifetime"]:
        edit_ui_message(
            call.message,
            "💎 <b>You already have Lifetime APK Build!</b>",
            markup=kb_main_menu(chat_id),
        )
        return
    edit_ui_message(call.message, plans_overview_text(chat_id), markup=kb_plans_menu(chat_id))


@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("plan:"))
def cb_select_plan(call):
    ensure_user(call.from_user)
    chat_id = call.message.chat.id
    plan_key = call.data.split(":", 1)[1]
    if plan_key not in PLANS:
        bot.answer_callback_query(call.id, "Invalid plan.")
        return
    udata = get_user_data(chat_id)
    if udata["is_lifetime"]:
        bot.answer_callback_query(call.id, "Lifetime already active!")
        return
    bot.answer_callback_query(call.id)
    edit_ui_message(
        call.message,
        plan_checkout_text(chat_id, plan_key),
        markup=kb_plan_checkout(plan_key, has_pending=bool(udata["pending_order_id"])),
    )


@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("sub:submit:"))
def cb_sub_submit(call):
    ensure_user(call.from_user)
    chat_id = call.message.chat.id
    plan_key = call.data.split(":", 2)[2]
    if plan_key not in PLANS:
        bot.answer_callback_query(call.id, "Invalid plan.")
        return
    udata = get_user_data(chat_id)
    if udata["is_lifetime"] or udata["pending_order_id"]:
        bot.answer_callback_query(call.id, "Already active or pending!")
        return
    bot.answer_callback_query(call.id)
    plan = PLANS[plan_key]
    sessions[chat_id] = {"ui_message": call.message, "selected_plan": plan_key}
    flow_next(
        chat_id,
        f"🧾 <b>Submit Payment Proof — {plan['name']} ({plan['price']})</b>\n\nSend your <b>TxID</b> or <b>Screenshot</b>:",
        step_payment_proof,
        plan_key,
        source=call.message,
    )


def step_payment_proof(message, plan_key):
    ensure_user(message.from_user)
    chat_id = message.chat.id
    udata = get_user_data(chat_id)
    if udata["is_lifetime"] or udata["pending_order_id"] or plan_key not in PLANS:
        reset(chat_id)
        send_home(chat_id, intro=False)
        return
    proof_text = ""
    photo_file_id = None
    doc_file_id = None
    if message.photo:
        photo_file_id = message.photo[-1].file_id
        proof_text = (message.caption or "").strip() or "[Screenshot Attached]"
    elif message.document:
        doc_file_id = message.document.file_id
        proof_text = (message.caption or "").strip() or f"[File: {message.document.file_name or 'document'}]"
    elif message.text:
        proof_text = message.text.strip()
    else:
        flow_next(chat_id, "⚠️ Send a TxID or Screenshot:", step_payment_proof, plan_key)
        return
    plan = PLANS[plan_key]
    username = message.from_user.username or ""
    full_name = f"{message.from_user.first_name or ''} {message.from_user.last_name or ''}".strip() or "User"
    order_id = create_order(chat_id, username, full_name, plan_key, proof_text)
    reset(chat_id)
    user_mention = f"@{escape(username)}" if username else "No Username"
    credit_desc = "Lifetime Unlimited" if plan["lifetime"] else f"+{plan['credits']} APKs"
    admin_caption = (
        f"🔔 <b>NEW STC ORDER #{order_id}</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"👤 <b>User:</b> {escape(full_name)} ({user_mention})\n"
        f"🆔 <b>User ID:</b> <code>{chat_id}</code>\n"
        f"📦 <b>Package:</b> {plan['name']} ({credit_desc})\n"
        f"💰 <b>Price:</b> {plan['price']} (BEP-20)\n"
        f"📝 <b>Proof:</b>\n<code>{escape(proof_text)}</code>"
    )
    admin_kb = types.InlineKeyboardMarkup(row_width=2)
    admin_kb.add(
        types.InlineKeyboardButton("✅ Approve", callback_data=f"adm:approve:{order_id}"),
        types.InlineKeyboardButton("❌ Reject", callback_data=f"adm:reject:{order_id}"),
    )
    try:
        if photo_file_id:
            f_info = bot.get_file(photo_file_id)
            f_bytes = bot.download_file(f_info.file_path)
            admin_bot.send_photo(ADMIN_CHAT_ID_INT, f_bytes, caption=admin_caption, reply_markup=admin_kb)
        elif doc_file_id:
            f_info = bot.get_file(doc_file_id)
            f_bytes = bot.download_file(f_info.file_path)
            admin_bot.send_document(
                ADMIN_CHAT_ID_INT, ("proof_file", f_bytes), caption=admin_caption, reply_markup=admin_kb
            )
        else:
            admin_bot.send_message(ADMIN_CHAT_ID_INT, admin_caption, reply_markup=admin_kb)
    except Exception as exc:
        logger.exception("Failed to forward order #%s", order_id)
        bot.send_message(
            chat_id,
            f"⚠️ Order #{order_id} saved ({escape(str(exc))}).",
            reply_markup=kb_main_menu(chat_id),
        )
        return
    bot.send_message(
        chat_id,
        f"✅ <b>Order #{order_id} Submitted!</b>\n\n⚡ <i>Powered by STC COMMUNITY</i>",
        reply_markup=kb_main_menu(chat_id),
    )


@bot.callback_query_handler(func=lambda c: c.data == "menu:new")
def cb_new(call):
    ensure_user(call.from_user)
    bot.answer_callback_query(call.id)
    start_flow(call.message.chat.id, edit=call.message)


@bot.callback_query_handler(func=lambda c: c.data == "flow:cancel")
def cb_cancel(call):
    chat_id = call.message.chat.id
    reset(chat_id)
    bot.answer_callback_query(call.id, "Cancelled")
    edit_ui_message(
        call.message,
        "✖️ <b>Cancelled</b>\n\n⚡ <i>Powered by STC COMMUNITY</i>",
        markup=kb_main_menu(chat_id),
    )


@bot.callback_query_handler(func=lambda c: c.data == "flow:rename")
def cb_rename(call):
    chat_id = call.message.chat.id
    if chat_id not in sessions:
        bot.answer_callback_query(call.id, "Session expired.")
        return
    bot.answer_callback_query(call.id)
    sessions[chat_id]["ui_message"] = call.message
    flow_next(chat_id, progress(0, "New app name") + "📛 <b>Send the new app name</b>", step_app_name, True)


@bot.callback_query_handler(func=lambda c: c.data == "flow:build")
def cb_build(call):
    chat_id = call.message.chat.id
    if chat_id not in sessions or "icon" not in sessions[chat_id]:
        bot.answer_callback_query(call.id, "Session expired.")
        return
    if not can_build_apk(chat_id):
        reset(chat_id)
        bot.answer_callback_query(call.id, "Limit reached!")
        edit_ui_message(
            call.message,
            plans_overview_text(chat_id, limit_reached=True),
            markup=kb_plans_menu(chat_id),
        )
        return
    bot.answer_callback_query(call.id, "Build started")
    sessions[chat_id]["ui_message"] = call.message
    flow_screen(
        chat_id, progress(4, "Building") + "⚙️ <b>Preparing your APK…</b>", source=call.message
    )
    threading.Thread(target=build_apk, args=(chat_id,), daemon=True).start()


def start_flow(chat_id, edit=None):
    if not can_build_apk(chat_id):
        reset(chat_id)
        sub_msg = plans_overview_text(chat_id, limit_reached=True)
        kb = kb_plans_menu(chat_id)
        if edit:
            edit_ui_message(edit, sub_msg, markup=kb)
        else:
            bot.send_message(chat_id, sub_msg, reply_markup=kb)
        return
    sessions[chat_id] = {}
    flow_next(
        chat_id,
        progress(0, "App name") + "📛 <b>What should your app be called?</b>",
        step_app_name,
        source=edit,
    )


def step_app_name(message, rename=False):
    chat_id = message.chat.id
    if chat_id not in sessions:
        return
    name = (message.text or "").strip()
    name_error = validate_app_name(name)
    if name_error:
        flow_next(
            chat_id, progress(0, "App name") + f"⚠️ {escape(name_error)}", step_app_name, rename
        )
        return
    sessions[chat_id]["app_name"] = name
    if rename:
        show_confirmation(chat_id)
        return
    flow_next(
        chat_id,
        progress(1, "Website")
        + f"✅ Name: <b>{safe_name(name)}</b>\n\n📄 Send <code>.html</code>, <code>.htm</code>, or <code>.zip</code>:",
        step_html_file,
    )


def step_html_file(message):
    chat_id = message.chat.id
    if chat_id not in sessions:
        return
    if not message.document:
        flow_next(chat_id, progress(1, "Website") + "⚠️ Upload as document:", step_html_file)
        return
    doc = message.document
    filename = doc.file_name or "index.html"
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ("html", "htm", "zip"):
        flow_next(chat_id, progress(1, "Website") + "⚠️ Only .html, .htm, or .zip:", step_html_file)
        return
    limit = MAX_ZIP_SIZE if ext == "zip" else MAX_HTML_SIZE
    if doc.file_size and doc.file_size > limit:
        flow_next(
            chat_id, progress(1, "Website") + f"⚠️ Max size {limit:,} bytes:", step_html_file
        )
        return
    try:
        info = bot.get_file(doc.file_id)
        content = bot.download_file(info.file_path)
    except Exception as exc:
        flow_next(chat_id, progress(1, "Website") + f"⚠️ {escape(str(exc))}", step_html_file)
        return
    sessions[chat_id]["html"] = (filename, content)
    flow_next(
        chat_id,
        progress(2, "Icon") + f"✅ Website: <code>{escape(filename)}</code>\n\n🖼️ Send PNG or JPEG icon:",
        step_icon_file,
    )


def step_icon_file(message):
    chat_id = message.chat.id
    if chat_id not in sessions:
        return
    filename = "icon.jpg"
    if message.document:
        doc = message.document
        filename = doc.file_name or "icon.png"
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if ext not in ("png", "jpg", "jpeg"):
            flow_next(chat_id, progress(2, "Icon") + "⚠️ Send PNG or JPEG:", step_icon_file)
            return
        file_id = doc.file_id
    elif message.photo:
        file_id = message.photo[-1].file_id
    else:
        flow_next(chat_id, progress(2, "Icon") + "⚠️ Send an image:", step_icon_file)
        return
    try:
        info = bot.get_file(file_id)
        content = bot.download_file(info.file_path)
    except Exception as exc:
        flow_next(chat_id, progress(2, "Icon") + f"⚠️ {escape(str(exc))}", step_icon_file)
        return
    icon_error = validate_icon(content)
    if icon_error:
        flow_next(chat_id, progress(2, "Icon") + f"⚠️ {escape(icon_error)}", step_icon_file)
        return
    html_size = len(sessions[chat_id]["html"][1])
    if html_size + len(content) > MAX_TOTAL_FILES:
        reset(chat_id)
        bot.send_message(chat_id, "⚠️ Files too large together.", reply_markup=kb_main_menu(chat_id))
        return
    sessions[chat_id]["icon"] = (filename, content)
    show_confirmation(chat_id)


def show_confirmation(chat_id):
    session = sessions[chat_id]
    html_name, html_bytes = session["html"]
    icon_name, icon_bytes = session["icon"]
    text = progress(3, "Review") + (
        f"<b>📋 Ready to build</b>\n\n"
        f"📛 <b>Name:</b> {safe_name(session['app_name'])}\n"
        f"📄 <b>Website:</b> <code>{escape(html_name)}</code> ({len(html_bytes):,} bytes)\n"
        f"🖼️ <b>Icon:</b> <code>{escape(icon_name)}</code> ({len(icon_bytes):,} bytes)"
    )
    flow_screen(chat_id, text, kb_confirm())


def build_apk(chat_id):
    session = sessions.get(chat_id)
    if not session:
        return
    ui_message = session.get("ui_message")
    stop_event = threading.Event()
    animation_thread = (
        threading.Thread(target=animate_build, args=(ui_message, stop_event), daemon=True)
        if ui_message
        else None
    )
    if animation_thread:
        animation_thread.start()
    app_name = session["app_name"]
    html_name, html_bytes = session["html"]
    icon_name, icon_bytes = session["icon"]
    html_mime = "application/zip" if html_name.lower().endswith(".zip") else "text/html"
    icon_mime = "image/png" if icon_name.lower().endswith("png") else "image/jpeg"
    files = {
        "html": (html_name, html_bytes, html_mime),
        "icon": (icon_name, icon_bytes, icon_mime),
    }
    try:
        resp = requests.post(API_URL, data={"app_name": app_name}, files=files, timeout=120)
        stop_event.set()
        if animation_thread:
            animation_thread.join(timeout=2)
        content_type = resp.headers.get("Content-Type", "")
        if resp.status_code == 200 and "application/vnd.android.package-archive" in content_type:
            consume_build_credit(chat_id)
            udata = get_user_data(chat_id)
            quota_footer = (
                "💎 <b>Lifetime APK Build:</b> Unlimited"
                if udata["is_lifetime"]
                else f"📊 <b>Remaining Builds:</b> {get_remaining_builds(chat_id)}"
            )
            if ui_message:
                edit_ui_message(ui_message, "<b>✅ APK BUILD COMPLETE</b>")
            disposition = resp.headers.get("Content-Disposition", "")
            match = re.search(r'filename=(?:"([^"]+)"|([^;]+))', disposition)
            apk_name = (match.group(1) or match.group(2)).strip() if match else f"{app_name}.apk"
            if not apk_name.lower().endswith(".apk"):
                apk_name += ".apk"
            bot.send_document(
                chat_id,
                (apk_name, resp.content),
                caption=(
                    f"🎉 <b>Build complete!</b>\n\n"
                    f"✅ <code>{escape(apk_name)}</code>\n"
                    f"{quota_footer}\n\n"
                    f"⚡ <i>Powered by STC COMMUNITY</i>"
                ),
                reply_markup=kb_main_menu(chat_id),
            )
        else:
            msg_err = f"❌ <b>BUILD FAILED</b> ({resp.status_code})\n\n{api_error_message(resp)}"
            if ui_message:
                edit_ui_message(ui_message, msg_err, kb_main_menu(chat_id))
            else:
                bot.send_message(chat_id, msg_err, reply_markup=kb_main_menu(chat_id))
    except requests.RequestException as exc:
        stop_event.set()
        if animation_thread:
            animation_thread.join(timeout=2)
        msg_unavail = f"❌ <b>SERVICE UNAVAILABLE</b>\n\n{escape(str(exc))}"
        if ui_message:
            edit_ui_message(ui_message, msg_unavail, kb_main_menu(chat_id))
        else:
            bot.send_message(chat_id, msg_unavail, reply_markup=kb_main_menu(chat_id))
    finally:
        stop_event.set()
        reset(chat_id)


@bot.message_handler(func=lambda m: True, content_types=["text", "document", "photo"])
def fallback(message):
    ensure_user(message.from_user)
    bot.send_message(
        message.chat.id,
        "Choose an option below:\n\n⚡ <i>Powered by STC COMMUNITY</i>",
        reply_markup=kb_main_menu(message.chat.id),
    )


@admin_bot.message_handler(commands=["start", "help"])
def admin_cmd_start(message):
    if message.chat.id != ADMIN_CHAT_ID_INT:
        admin_bot.send_message(
            message.chat.id, f"⛔ Unauthorized.\nYour Chat ID: <code>{message.chat.id}</code>"
        )
        return
    admin_bot.send_message(
        message.chat.id,
        "🛡️ <b>STC APK ENGINEER — Order Manager</b>\n\n⚡ <i>Powered by STC COMMUNITY</i>",
    )


@admin_bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("adm:"))
def admin_cb_decision(call):
    if call.message.chat.id != ADMIN_CHAT_ID_INT:
        admin_bot.answer_callback_query(call.id, "Unauthorized")
        return
    parts = call.data.split(":")
    if len(parts) != 3 or not parts[2].isdigit():
        admin_bot.answer_callback_query(call.id, "Invalid order")
        return
    action, order_id = parts[1], int(parts[2])
    order = get_order(order_id)
    if not order:
        admin_bot.answer_callback_query(call.id, "Not found")
        return
    if order["status"] != "pending":
        admin_bot.answer_callback_query(call.id, f"Already {order['status']}!")
        return
    approved = action == "approve"
    user_id = resolve_order(order_id, approved=approved)
    if not user_id:
        admin_bot.answer_callback_query(call.id, "Processed")
        return
    status_badge = (
        f"✅ <b>APPROVED ({escape(order['plan_name'])} Active)</b>"
        if approved
        else "❌ <b>REJECTED</b>"
    )
    user_mention = f"@{escape(order['username'])}" if order["username"] else "No Username"
    updated_text = (
        f"🧾 <b>STC ORDER #{order_id}</b>\n"
        f"👤 {escape(order['full_name'])} ({user_mention})\n"
        f"🆔 <code>{user_id}</code>\n"
        f"📦 {escape(order['plan_name'])} ({escape(order['plan_price'])})\n"
        f"📝 <code>{escape(order['proof_text'])}</code>\n"
        f"📌 {status_badge}"
    )
    try:
        if call.message.content_type in ("photo", "document"):
            admin_bot.edit_message_caption(
                updated_text, call.message.chat.id, call.message.message_id, reply_markup=None
            )
        else:
            admin_bot.edit_message_text(
                updated_text, call.message.chat.id, call.message.message_id, reply_markup=None
            )
    except Exception:
        pass
    admin_bot.answer_callback_query(call.id, "Done!")
    try:
        if approved:
            benefit = (
                "💎 <b>LIFE TIME APK BUILD</b> active!"
                if order["is_lifetime"]
                else f"📦 <b>{escape(order['plan_name'])}</b> (+{order['credits_to_add']} APKs) active!"
            )
            bot.send_message(
                user_id,
                f"🎉 <b>Order Approved! (#{order_id})</b>\n\n{benefit}\n\n⚡ <i>Powered by STC COMMUNITY</i>",
                reply_markup=kb_main_menu(user_id),
            )
        else:
            bot.send_message(
                user_id,
                f"❌ <b>Order Rejected (#{order_id})</b>\n\n⚡ <i>Powered by STC COMMUNITY</i>",
                reply_markup=kb_main_menu(user_id),
            )
    except Exception:
        pass


def clear_webhook_safely(bot_instance, name):
    try:
        bot_instance.remove_webhook()
    except Exception:
        pass


def run_admin_bot():
    clear_webhook_safely(admin_bot, "Order Bot")
    while True:
        try:
            admin_bot.infinity_polling(skip_pending=False, timeout=20, long_polling_timeout=20)
        except Exception as exc:
            logger.exception("Order Bot error: %s", exc)
            time.sleep(3)


def run_main_bot():
    clear_webhook_safely(bot, "Main Bot")
    while True:
        try:
            bot.infinity_polling(skip_pending=False, timeout=20, long_polling_timeout=20)
        except Exception as exc:
            logger.exception("Main Bot error: %s", exc)
            time.sleep(3)


if __name__ == "__main__":
    init_db()
    ensure_banner()
    logger.info("STC APK ENGINEER starting up…")
    threading.Thread(target=run_web_server, daemon=True).start()
    threading.Thread(target=run_admin_bot, daemon=True).start()
    run_main_bot()
