import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

TOKEN = os.environ["BOT_TOKEN"]
WEBHOOK_SECRET = os.environ["WEBHOOK_SECRET"]
BASE_API = f"https://api.telegram.org/bot{TOKEN}/"
RAW_BASE = "https://raw.githubusercontent.com/ttyt59730-cmd/standoff-2-hub/main/"
SITE = "https://ttyt59730-cmd.github.io/standoff-2-hub/"
app = FastAPI(title="STANDOFF 2 HUB Telegram webhook")


def telegram(method, data):
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(BASE_API + method, data=body)
    with urllib.request.urlopen(req, timeout=20) as response:
        result = json.loads(response.read().decode())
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


def send(chat_id, message):
    telegram("sendMessage", {
        "chat_id": chat_id,
        "text": message,
        "disable_web_page_preview": "true",
    })


def answer_message(message):
    chat_id = message["chat"]["id"]
    text = (message.get("text") or "").strip()
    if not text.startswith("/"):
        return

    command = text.split()[0].split("@")[0].lower()
    if command in ("/start", "/help"):
        reply = (
            "⚡ STANDOFF 2 HUB — команды бота\n\n"
            "/codes — найденные кандидаты в промокоды\n"
            "/status — состояние проверки\n"
            "/news — официальный канал с новостями\n"
            "/site — открыть сайт HUB\n"
            "/help — помощь\n\n"
            "Важно: найденные комбинации — кандидаты, а не гарантированно рабочие промокоды."
        )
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
                f"Кандидатов: {stats.get('total_candidates', 0)}\n"
                f"Последняя проверка (UTC): {stats['last_checked_utc']}\n"
                f"Источник: {stats.get('source', 'Telegram Standoff 2')}\n"
                f"Состояние: {stats.get('status', 'неизвестно')}"
            )
        else:
            reply = "⏳ Статистика пока не появилась. Дождись первой проверки."
    elif command == "/news":
        reply = "📰 Официальный Telegram-канал Standoff 2:\nhttps://t.me/play_standoff2"
    elif command == "/site":
        reply = "🌐 STANDOFF 2 HUB:\n" + SITE
    else:
        reply = "Не знаю такую команду. Напиши /help."
    send(chat_id, reply)


@app.on_event("startup")
def configure_telegram():
    if os.environ.get("ENABLE_WEBHOOK", "false").lower() != "true":
        print("Webhook registration is disabled until the hosting service is ready.")
        return
    public_url = os.environ.get("RENDER_EXTERNAL_URL")
    if not public_url:
        raise RuntimeError("RENDER_EXTERNAL_URL is not set")
    commands = [
        {"command": "start", "description": "Запустить STANDOFF 2 HUB"},
        {"command": "help", "description": "Список команд"},
        {"command": "codes", "description": "Найденные кандидаты в промокоды"},
        {"command": "status", "description": "Статус автоматической проверки"},
        {"command": "news", "description": "Официальный канал Standoff 2"},
        {"command": "site", "description": "Открыть сайт HUB"},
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
async def telegram_webhook(request: Request, x_telegram_bot_api_secret_token: str | None = Header(default=None)):
    if x_telegram_bot_api_secret_token != WEBHOOK_SECRET:
        raise HTTPException(status_code=403, detail="Invalid webhook secret")
    update = await request.json()
    message = update.get("message")
    if message:
        try:
            answer_message(message)
        except Exception:
            # Return an error so Telegram can retry delivery.
            raise HTTPException(status_code=503, detail="Message processing failed")
    return JSONResponse({"ok": True})
