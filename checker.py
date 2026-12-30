import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

TELEGRAM_URL = "https://t.me/s/play_standoff2"
YOUTUBE_FEED = "https://www.youtube.com/feeds/videos.xml?channel_id=UC7FmLoQa5uWZKGg4pxgKmLg"
TIKTOK_URL = "https://www.tiktok.com/@standoff2en"
STATE_FILE = Path("codes.json")
CANDIDATES_FILE = Path("candidates.json")
STATS_FILE = Path("stats.json")
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input",
             "link", "meta", "param", "source", "track", "wbr"}
USER_AGENT = "Mozilla/5.0 (compatible; Standoff2Hub/3.0)"

class TelegramParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.posts, self.stack, self.parts = [], [], []
        self.capture = False

    def handle_starttag(self, tag, attrs):
        classes = dict(attrs).get("class", "").split()
        if not self.capture and tag == "div" and "tgme_widget_message_text" in classes:
            self.capture, self.stack, self.parts = True, [tag], []
        elif self.capture and tag not in VOID_TAGS:
            self.stack.append(tag)
        elif self.capture and tag == "br":
            self.parts.append(" ")

    def handle_startendtag(self, tag, attrs):
        if self.capture and tag == "br":
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if not self.capture:
            return
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index] == tag:
                del self.stack[index:]
                break
        if not self.stack:
            text = re.sub(r"\s+", " ", " ".join(self.parts)).strip()
            if text:
                self.posts.append(text)
            self.capture, self.parts = False, []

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

def request_text(url, accept="text/html,application/xml;q=0.9,*/*;q=0.8"):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8", "replace"), getattr(response, "status", 200)

def fetch_telegram():
    body, status = request_text(TELEGRAM_URL)
    parser = TelegramParser()
    parser.feed(body)
    return [{"text": post, "url": TELEGRAM_URL} for post in parser.posts], status

def fetch_youtube():
    body, status = request_text(YOUTUBE_FEED, "application/atom+xml,application/xml")
    root = ET.fromstring(body)
    ns = {
        "atom": "http://www.w3.org/2005/Atom",
        "yt": "http://www.youtube.com/xml/schemas/2015",
        "media": "http://search.yahoo.com/mrss/"
    }
    posts = []
    for entry in root.findall("atom:entry", ns):
        title = entry.findtext("atom:title", default="", namespaces=ns)
        link = entry.find("atom:link", ns)
        video_url = link.attrib.get("href", "") if link is not None else ""
        published = entry.findtext("atom:published", default="", namespaces=ns)
        video_id = entry.findtext("yt:videoId", default="", namespaces=ns)
        description = entry.findtext(".//media:description", default="", namespaces=ns)
        posts.append({
            "text": html.unescape(title + " " + description),
            "url": video_url or (f"https://www.youtube.com/watch?v={video_id}" if video_id else YOUTUBE_FEED),
            "published": published
        })
    return posts, status

CONTEXT = re.compile(
    r"promo(?:tional)?\s*[- ]?code|promocode|промокод|промо\s*код|"
    r"код\s*(?:активации|для|:)|redeem|активируй\s*код|secret\s*code",
    re.IGNORECASE
)
TOKEN = re.compile(
    r"\b(?=[A-Z0-9]{6,20}\b)(?=[A-Z0-9]*[A-Z])"
    r"(?=[A-Z0-9]*[0-9])[A-Z0-9]+\b"
)

def find_candidates(posts, source):
    found = []
    for post in posts:
        text = post.get("text", "")
        if not CONTEXT.search(text):
            continue
        for code in TOKEN.findall(text.upper()):
            found.append({
                "code": code,
                "source": source,
                "url": post.get("url", ""),
                "published": post.get("published", "")
            })
    return found

def send_notification(items):
    token, chat_id = os.environ.get("BOT_TOKEN"), os.environ.get("CHAT_ID")
    if not token or not chat_id:
        raise RuntimeError("BOT_TOKEN или CHAT_ID не настроен в GitHub Secrets")
    lines = []
    for item in items:
        line = f"• {item['code']} — {item['source']}"
        if item.get("url"):
            line += f"\n{item['url']}"
        lines.append(line)
    message = "🎁 Новые кандидаты в промокоды Standoff 2:\n\n" + "\n\n".join(lines) + "\n\nЭто неподтверждённые кандидаты. Проверь активацию в игре."
    payload = urllib.parse.urlencode({"chat_id": chat_id, "text": message}).encode()
    request = urllib.request.Request(
        "https://api.telegram.org/bot" + token + "/sendMessage",
        data=payload, headers={"Content-Type": "application/x-www-form-urlencoded"}
    )
    with urllib.request.urlopen(request, timeout=25) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError("Telegram не подтвердил отправку уведомления")

def main():
    previous = read_json(STATS_FILE, {})
    known_codes = set(read_json(STATE_FILE, []))
    old_records = read_json(CANDIDATES_FILE, [])
    if not isinstance(old_records, list):
        old_records = []
    old_keys = {(x.get("code"), x.get("source"), x.get("url")) for x in old_records}
    attempt = utc_now()
    stats = dict(previous)
    stats.update({
        "last_attempt_utc": attempt,
        "checks_attempted": int(previous.get("checks_attempted", 0)) + 1,
        "status": "checking",
        "last_error": None,
        "notification_error": None,
        "sources": {}
    })
    source_configs = [
        ("Telegram @play_standoff2", fetch_telegram),
        ("YouTube @Standoff2Live (official)", fetch_youtube)
    ]
    all_posts, all_items = [], []
    for name, fetcher in source_configs:
        try:
            posts, http_status = fetcher()
            items = find_candidates(posts, name)
            all_posts.extend(posts)
            all_items.extend(items)
            stats["sources"][name] = {
                "status": "success", "http_status": http_status,
                "posts_fetched": len(posts), "candidates_found": len(items)
            }
            print(f"{name}: {len(posts)} posts read, {len(items)} candidates.")
        except Exception as error:
            stats["sources"][name] = {"status": "error", "error": str(error)}
            print(f"WARNING: {name} failed: {error}")

    # TikTok has no general public feed API for arbitrary account monitoring.
    # Research API access requires prior approval for eligible non-profit/academic research.
    stats["sources"]["TikTok @standoff2en"] = {
        "status": "not_connected",
        "url": TIKTOK_URL,
        "note": "No general public feed API. Automated access requires approved TikTok Research API eligibility; no scraping or login bypass is used."
    }

    new_records = []
    for item in all_items:
        key = (item["code"], item["source"], item["url"])
        if key not in old_keys:
            item["found_at_utc"] = attempt
            new_records.append(item)
            old_keys.add(key)
    records = old_records + new_records
    codes = sorted(known_codes | {item["code"] for item in all_items})
    STATE_FILE.write_text(json.dumps(codes, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    CANDIDATES_FILE.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    notification_error = None
    if new_records:
        try:
            send_notification(new_records)
        except Exception as error:
            notification_error = str(error)
            print("WARNING: candidates saved, but notification failed:", notification_error)

    succeeded = sum(1 for x in stats["sources"].values() if x.get("status") == "success")
    failed = sum(1 for x in stats["sources"].values() if x.get("status") == "error")
    stats.update({
        "last_checked_utc": attempt if succeeded else previous.get("last_checked_utc"),
        "last_success_utc": attempt if succeeded else previous.get("last_success_utc"),
        "checks_completed": int(previous.get("checks_completed", 0)) + (1 if succeeded else 0),
        "posts_fetched": len(all_posts),
        "posts_with_code_context": sum(1 for p in all_posts if CONTEXT.search(p.get("text", ""))),
        "candidates_found_this_check": len(all_items),
        "new_candidates_this_check": len(new_records),
        "total_candidates": len(codes),
        "source": "Telegram @play_standoff2 + YouTube @Standoff2Live",
        "status": "success" if succeeded and not failed else ("partial" if succeeded else "error"),
        "last_error": None if succeeded else "All automated sources failed",
        "notification_error": notification_error
    })
    STATS_FILE.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not succeeded:
        return 1
    return 0

if __name__ == "__main__":
    sys.exit(main())
