import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

CHANNEL_URL = "https://t.me/s/play_standoff2"
STATE_FILE = Path("codes.json")
STATS_FILE = Path("stats.json")
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input",
             "link", "meta", "param", "source", "track", "wbr"}

class TelegramParser(HTMLParser):
    """Extract Telegram post text while respecting nested HTML elements."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.posts = []
        self.stack = []
        self.parts = []
        self.capture = False

    def handle_starttag(self, tag, attrs):
        classes = dict(attrs).get("class", "").split()
        if not self.capture and tag == "div" and "tgme_widget_message_text" in classes:
            self.capture = True
            self.stack = [tag]
            self.parts = []
            return
        if self.capture and tag not in VOID_TAGS:
            self.stack.append(tag)
        elif self.capture and tag == "br":
            self.parts.append("\n")

    def handle_startendtag(self, tag, attrs):
        if self.capture and tag == "br":
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if not self.capture:
            return
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index] == tag:
                del self.stack[index:]
                break
        if not self.stack:
            text = " ".join(part.strip() for part in self.parts if part.strip())
            if text:
                self.posts.append(re.sub(r"\\s+", " ", text).strip())
            self.capture = False
            self.parts = []

    def handle_data(self, data):
        if self.capture:
            self.parts.append(data)

def utc_now():
    return datetime.now(timezone.utc).isoformat()

def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default

def fetch_posts():
    request = urllib.request.Request(
        CHANNEL_URL,
        headers={"User-Agent": "Mozilla/5.0 (compatible; Standoff2Hub/2.0)"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        html = response.read().decode("utf-8", "replace")
        http_status = getattr(response, "status", 200)
    parser = TelegramParser()
    parser.feed(html)
    return parser.posts, http_status

def find_codes(posts):
    found = set()
    context = re.compile(
        r"promo(?:tional)?\\s*[- ]?code|promocode|промокод|промо\\s*код|"
        r"код\\s*(?:активации|для|:)|redeem|активируй\\s*код",
        re.IGNORECASE
    )
    token = re.compile(
        r"\\b(?=[A-Z0-9]{6,20}\\b)(?=[A-Z0-9]*[A-Z])"
        r"(?=[A-Z0-9]*[0-9])[A-Z0-9]+\\b"
    )
    matched_posts = 0
    for post in posts:
        if not context.search(post):
            continue
        matched_posts += 1
        for match in token.findall(post.upper()):
            found.add(match)
    return sorted(found), matched_posts

def send_notification(codes):
    token = os.environ.get("BOT_TOKEN")
    chat_id = os.environ.get("CHAT_ID")
    if not token or not chat_id:
        raise RuntimeError("BOT_TOKEN или CHAT_ID не настроен в GitHub Secrets")
    message = (
        "🎁 Новые кандидаты в промокоды Standoff 2:\\n"
        + "\\n".join(codes)
        + "\\n\\nИсточник: официальный Telegram-канал. Проверь активацию в игре."
    )
    payload = urllib.parse.urlencode({"chat_id": chat_id, "text": message}).encode()
    request = urllib.request.Request(
        "https://api.telegram.org/bot" + token + "/sendMessage",
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"}
    )
    with urllib.request.urlopen(request, timeout=25) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError("Telegram не подтвердил отправку уведомления")

def main():
    previous_stats = read_json(STATS_FILE, {})
    old_codes = set(read_json(STATE_FILE, []))
    attempt_time = utc_now()
    stats = dict(previous_stats)
    stats.update({
        "last_attempt_utc": attempt_time,
        "checks_attempted": int(previous_stats.get("checks_attempted", 0)) + 1,
        "source": "Telegram: @play_standoff2",
        "status": "checking",
        "last_error": None,
        "notification_error": None
    })

    try:
        posts, http_status = fetch_posts()
        found, matched_posts = find_codes(posts)
        new_codes = sorted(set(found) - old_codes)
        all_codes = sorted(old_codes | set(found))

        STATE_FILE.write_text(
            json.dumps(all_codes, ensure_ascii=False, indent=2) + "\\n",
            encoding="utf-8"
        )

        notification_error = None
        if new_codes:
            try:
                send_notification(new_codes)
                print("Notification sent for:", ", ".join(new_codes))
            except Exception as error:
                notification_error = str(error)
                print("WARNING: candidates saved, but notification failed:", notification_error)

        stats.update({
            "last_checked_utc": attempt_time,
            "last_success_utc": attempt_time,
            "checks_completed": int(previous_stats.get("checks_completed", 0)) + 1,
            "posts_fetched": len(posts),
            "posts_with_code_context": matched_posts,
            "candidates_found_this_check": len(found),
            "new_candidates_this_check": len(new_codes),
            "total_candidates": len(all_codes),
            "http_status": http_status,
            "status": "success",
            "last_error": None,
            "notification_error": notification_error
        })
        print(
            "Check successful:",
            len(posts), "posts read;",
            matched_posts, "posts with promo-code context;",
            len(found), "candidates found."
        )
    except Exception as error:
        stats.update({
            "status": "error",
            "last_error": str(error),
            "total_candidates": len(old_codes)
        })
        print("ERROR: source check failed:", str(error))
        STATS_FILE.write_text(
            json.dumps(stats, ensure_ascii=False, indent=2) + "\\n",
            encoding="utf-8"
        )
        return 1

    STATS_FILE.write_text(
        json.dumps(stats, ensure_ascii=False, indent=2) + "\\n",
        encoding="utf-8"
    )
    return 0

if __name__ == "__main__":
    sys.exit(main())
