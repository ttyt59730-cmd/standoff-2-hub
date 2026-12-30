import hashlib
import psycopg
import json
import os
import urllib.error
import urllib.parse
import urllib.request

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

TOKEN = os.environ["BOT_TOKEN"]
WEBHOOK_SECRET = os.environ["WEBHOOK_SECRET"]
BASE_API = f"https://api.telegram.org/bot{TOKEN}/"
RAW_BASE = "https://raw.githubusercontent.com/ttyt59730-cmd/standoff-2-hub/main/"
SITE = "https://ttyt59730-cmd.github.io/standoff-2-hub/"
OWNER_ID = 6776577394
app = FastAPI(title="STANDOFF 2 HUB Telegram webhook")


def telegram(method, data=None):
    body = urllib.parse.urlencode(data or {}).encode()
    req = urllib.request.Request(BASE_API + method, data=body)
    with urllib.request.urlopen(req, timeout=20) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError(f"Telegram API error: {method}")
    return result["result"]


def read_remote_json(filename, default):
    try:
        req = urllib.request.Request(RAW_BASE + filename, headers={"Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, json.JSONDecodeError, TimeoutError):
        return default


def init_database():
    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=10) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS bot_users (
                user_hash TEXT PRIMARY KEY,
                first_seen TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)


def save_user(user_id):
    # Store a one-way hash rather than raw Telegram IDs.
    digest = hashlib.sha256(str(user_id).encode("utf-8")).hexdigest()
    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=10) as conn:
        inserted = conn.execute(
            "INSERT INTO bot_users (user_hash) VALUES (%s) ON CONFLICT DO NOTHING RETURNING user_hash",
            (digest,),
        ).fetchone()
        total = conn.execute("SELECT COUNT(*) FROM bot_users").fetchone()[0]
    return total, inserted is not None


def count_users():
    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=10) as conn:
        return conn.execute("SELECT COUNT(*) FROM bot_users").fetchone()[0]


def menu_keyboard():
    return {
        "inline_keyboard": [
            [{"text": "🌐 ОТКРЫТЬ STANDOFF 2 HUB", "url": SITE}],
            [
                {"text": "📢 TELEGRAM", "url": "https://t.me/play_standoff2"},
                {"text": "▶️ YOUTUBE", "url": "https://www.youtube.com/@Standoff2Live"},
            ],
            [{"text": "🎵 TIKTOK", "url": "https://www.tiktok.com/@standoff2en"}],
        ]
    }


def send(chat_id, message):
    telegram("sendMessage", {
        "chat_id": chat_id,
        "text": message,
        "disable_web_page_preview": "true",
        "reply_markup": json.dumps(menu_keyboard(), ensure_ascii=False),
    })


def answer_message(message):
    chat_id = message["chat"]["id"]
    sender_id = message.get("from", {}).get("id")
    text = (message.get("text") or "").strip()
    if not text.startswith("/"):
        return

    command = text.split()[0].split("@")[0].lower()
    if command == "/users":
        if sender_id != OWNER_ID:
            return
        total = count_users()
        reply = f"👥 STANDOFF 2 HUB — статистика\n\nВсего уникальных пользователей: {total}"
    elif command == "/start":
        if sender_id is not None:
            save_user(sender_id)
        reply = (
            "╔════════════════════╗\n"
            "   ❄️ STANDOFF 2 HUB ❄️\n"
            "╚════════════════════╝\n\n"
            "🎮 ТВОЙ ЦЕНТР STANDOFF 2\n"
            "Промокоды • Новости • Мониторинг\n\n"
            "📋 КОМАНДЫ БОТА\n"
            "🎁 /codes — промокоды\n"
            "📊 /status — статус мониторинга\n"
            "📰 /news — новости\n"
            "📡 /sources — источники\n"
            "🌐 /site — открыть сайт HUB\n"
            "❔ /help — это меню\n\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "ℹ️ Коды публикуются как кандидаты. Их активация не гарантирована — проверяй в игре.\n\n"
            "✨ Удачной игры!"
        )
    elif command == "/help":
        reply = "🎮 STANDOFF 2 HUB\n\nКоманды: /codes, /status, /news, /sources, /site, /help"
    elif command == "/codes":
        codes = read_remote_json("codes.json", [])
        reply = ("🎁 Пока кандидатов в промокоды нет." if not codes else
                 "🎁 Кандидаты в промокоды:\n" + "\n".join(str(code) for code in codes[-30:]) +
                 "\n\nАктивация не гарантирована — проверь в игре.")
    elif command == "/status":
        stats = read_remote_json("stats.json", {})
        if stats.get("last_checked_utc"):
            reply = (
                "📊 STANDOFF 2 HUB — статус\n"
                f"Успешных проверок: {stats.get('checks_completed', 0)}\n"
                f"Кандидатов в списке: {stats.get('total_candidates', 0)}\n"
                f"Последняя проверка (UTC): {stats['last_checked_utc']}\n"
                f"Источник: {stats.get('source', 'Telegram Standoff 2')}\n"
                f"Состояние: {stats.get('status', 'неизвестно')}"
            )
        else:
            reply = "⏳ Статистика пока не появилась. Дождись первой успешной проверки."
    elif command == "/news":
        reply = "📰 Официальный Telegram-канал Standoff 2:\nhttps://t.me/play_standoff2"
    elif command == "/site":
        reply = "🌐 STANDOFF 2 HUB\n\nОткрывай сайт:\n" + SITE
    elif command == "/sources":
        reply = (
            "📡 ИСТОЧНИКИ STANDOFF 2 HUB\n\n"
            "📢 Telegram — https://t.me/play_standoff2\n"
            "▶️ YouTube — https://www.youtube.com/@Standoff2Live\n"
            "🎵 TikTok — https://www.tiktok.com/@standoff2en\n\n"
            "ℹ️ Доступность автоматической проверки зависит от возможностей каждого источника."
        )
    else:
        reply = "Не знаю такую команду. Напиши /help."
    send(chat_id, reply)


@app.on_event("startup")
def configure_telegram():
    init_database()
    public_url = os.environ.get("RENDER_EXTERNAL_URL")
    if not public_url:
        raise RuntimeError("RENDER_EXTERNAL_URL is not set by the hosting service")
    commands = [
        {"command": "start", "description": "Запустить STANDOFF 2 HUB"},
        {"command": "help", "description": "Список команд"},
        {"command": "codes", "description": "Найденные кандидаты в промокоды"},
        {"command": "status", "description": "Статус автоматической проверки"},
        {"command": "news", "description": "Официальный канал Standoff 2"},
        {"command": "site", "description": "Открыть сайт HUB"},
        {"command": "sources", "description": "Ссылки на источники HUB"},
    ]
    telegram("setMyCommands", {"commands": json.dumps(commands, ensure_ascii=False)})
    telegram("setWebhook", {
        "url": public_url.rstrip("/") + "/telegram",
        "secret_token": WEBHOOK_SECRET,
        "allowed_updates": json.dumps(["message"]),
        "drop_pending_updates": "false",
    })


@app.get("/")
def health():
    return {"service": "STANDOFF 2 HUB", "status": "online"}


@app.post("/telegram")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
):
    if x_telegram_bot_api_secret_token != WEBHOOK_SECRET:
        raise HTTPException(status_code=403, detail="Invalid webhook secret")
    update = await request.json()
    message = update.get("message")
    if message:
        try:
            answer_message(message)
        except Exception:
            raise HTTPException(status_code=503, detail="Message processing failed")
    return JSONResponse({"ok": True})
