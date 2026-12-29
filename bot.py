import json
import os
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api.telegram.org/bot" + os.environ["BOT_TOKEN"] + "/"
STATE_FILE = Path("bot_state.json")
CODES_FILE = Path("codes.json")
STATS_FILE = Path("stats.json")
SITE = "https://ttyt59730-cmd.github.io/standoff-2-hub/"


def api(method, data=None):
    payload = urllib.parse.urlencode(data or {}).encode()
    request = urllib.request.Request(API + method, data=payload)
    with urllib.request.urlopen(request, timeout=25) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError("Telegram API request failed: " + method)
    return result["result"]


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def send(chat_id, text):
    api("sendMessage", {"chat_id": chat_id, "text": text, "disable_web_page_preview": "true"})


def handle_message(message, codes, stats):
    chat_id = message["chat"]["id"]
    text = (message.get("text") or "").strip()
    if not text.startswith("/"):
        return
    command = text.split()[0].split("@")[0].lower()

    if command in ("/start", "/help"):
        send(chat_id,
             "⚡ STANDOFF 2 HUB — команды бота\n\n"
             "/codes — список найденных кандидатов\n"
             "/status — состояние автоматической проверки\n"
             "/news — официальный канал с новостями\n"
             "/site — открыть сайт HUB\n"
             "/help — помощь\n\n"
             "Важно: найденные комбинации — кандидаты, а не гарантированно рабочие промокоды. Проверяй их в игре.")
    elif command == "/codes":
        if not codes:
            answer = "🎁 Пока кандидатов в промокоды нет."
        else:
            answer = "🎁 Кандидаты в промокоды:\n" + "\n".join(codes[-30:])
            answer += "\n\nАктивация не гарантирована — проверь в игре."
        send(chat_id, answer)
    elif command == "/status":
        if stats.get("last_checked_utc"):
            answer = (
                "📊 STANDOFF 2 HUB — статус\n"
                f"Успешных проверок: {stats.get('checks_completed', 0)}\n"
                f"Кандидатов в списке: {stats.get('total_candidates', len(codes))}\n"
                f"Последняя проверка (UTC): {stats['last_checked_utc']}\n"
                f"Источник: {stats.get('source', 'Telegram Standoff 2')}\n"
                f"Состояние: {stats.get('status', 'неизвестно')}"
            )
        else:
            answer = "⏳ Статистика пока не появилась. Дождись первой успешной проверки."
        send(chat_id, answer)
    elif command == "/news":
        send(chat_id, "📰 Официальный Telegram-канал Standoff 2:\nhttps://t.me/play_standoff2")
    elif command == "/site":
        send(chat_id, "🌐 STANDOFF 2 HUB:\n" + SITE)
    else:
        send(chat_id, "Не знаю такую команду. Напиши /help.")


def main():
    commands = [
        {"command": "start", "description": "Запустить STANDOFF 2 HUB"},
        {"command": "help", "description": "Список команд"},
        {"command": "codes", "description": "Найденные кандидаты в промокоды"},
        {"command": "status", "description": "Статус автоматической проверки"},
        {"command": "news", "description": "Официальный канал Standoff 2"},
        {"command": "site", "description": "Открыть сайт HUB"},
    ]
    api("setMyCommands", {"commands": json.dumps(commands, ensure_ascii=False)})

    state = read_json(STATE_FILE, {"offset": 0})
    offset = int(state.get("offset", 0))
    updates = api("getUpdates", {"offset": offset, "limit": 100, "timeout": 0, "allowed_updates": json.dumps(["message"])})
    codes = read_json(CODES_FILE, [])
    stats = read_json(STATS_FILE, {})

    for update in updates:
        update_id = int(update["update_id"])
        message = update.get("message")
        if message:
            handle_message(message, codes, stats)
        offset = max(offset, update_id + 1)

    STATE_FILE.write_text(json.dumps({"offset": offset}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Processed {len(updates)} Telegram update(s); next offset: {offset}")


if __name__ == "__main__":
    main()
