import json
import os
import re
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

CHANNEL_URL = "https://t.me/s/play_standoff2"
STATE_FILE = Path("codes.json")
STATS_FILE = Path("stats.json")

class TelegramParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.posts = []
        self.capture = False
        self.depth = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        if tag == "div" and "tgme_widget_message_text" in classes:
            self.capture = True
            self.depth = 1
            self.parts = []
        elif self.capture:
            if tag == "br":
                self.parts.append("\n")
            elif tag in ("div", "p"):
                self.depth += 1

    def handle_endtag(self, tag):
        if self.capture and tag in ("div", "p"):
            self.depth -= 1
            if self.depth <= 0:
                self.posts.append(" ".join(self.parts))
                self.capture = False
                self.depth = 0

    def handle_data(self, data):
        if self.capture:
            self.parts.append(data)

def fetch_posts():
    req = urllib.request.Request(CHANNEL_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=25) as response:
        html = response.read().decode("utf-8", "replace")
    parser = TelegramParser()
    parser.feed(html)
    return parser.posts

def find_codes(posts):
    found = set()
    context = re.compile(r"promo\s*code|promocode|promo-code|промокод|промо\s*код|код\s*:", re.I)
    token = re.compile(r"\b(?=[A-Z0-9]{6,20}\b)(?=[A-Z0-9]*[A-Z])(?=[A-Z0-9]*\d)[A-Z0-9]+\b")
    for post in posts:
        if not context.search(post):
            continue
        for match in token.findall(post.upper()):
            found.add(match)
    return sorted(found)

def main():
    old = set(json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else [])
    posts = fetch_posts()
    found = set(find_codes(posts))
    new = sorted(found - old)

    # Keep the public list in sync, including when there are no new candidates.
    all_seen = sorted(old | found)
    if new:
        token = os.environ["BOT_TOKEN"]
        chat_id = os.environ["CHAT_ID"]
        message = "🎁 Новые кандидаты в промокоды Standoff 2:\n" + "\n".join(new) + "\n\nИсточник: официальный Telegram-канал. Проверь активацию в игре."
        payload = urllib.parse.urlencode({"chat_id": chat_id, "text": message}).encode()
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data=payload,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        with urllib.request.urlopen(request, timeout=25) as response:
            result = json.loads(response.read().decode())
        if not result.get("ok"):
            raise RuntimeError("Telegram notification failed")
        print("Notified about:", ", ".join(new))
    else:
        print("No new promo-code candidates found.")

    STATE_FILE.write_text(json.dumps(all_seen, ensure_ascii=False, indent=2) + "\n")
    previous_stats = json.loads(STATS_FILE.read_text()) if STATS_FILE.exists() else {}
    from datetime import datetime, timezone
    stats = {
        "last_checked_utc": datetime.now(timezone.utc).isoformat(),
        "checks_completed": int(previous_stats.get("checks_completed", 0)) + 1,
        "total_candidates": len(all_seen),
        "source": "Telegram: @play_standoff2",
        "status": "success"
    }
    STATS_FILE.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n")

if __name__ == "__main__":
    import urllib.parse
    main()
