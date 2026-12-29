import os
import time
import json
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
import html
import re
from http.server import HTTPServer, BaseHTTPRequestHandler
import threading
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone, timedelta

BOT_TOKEN = os.environ["BOT_TOKEN"].strip()
ADMIN_ID = int(os.environ["ADMIN_ID"].strip())
CHANNEL_ID = "-1005811520300"
STATE_FILE = "state.json"

QUERIES = [
    "Верхівцеве OR Верховцево -графік -світла when:7d",
    "Дніпропетровська область новини -графік -світла when:1d",
    "головні новини України -графік -світла when:1d",
    "новини світу головне when:1d"
]

STOP_WORDS = [
    "графік", "график", "відключен", "отключен", "без світла", 
    "черг", "цек", "дтек", "alerts energy", "вул.", "пров.", 
    "просп.", "бульв.", "гороскоп", "погода на"
]

def get_feeds():
    host = "https://" + "news.google." + "com/rss/search?q="
    tail = "&hl=uk&gl=UA&ceid=UA:uk"
    return [host + urllib.parse.quote(q) + tail for q in QUERIES]

def api_call(method, data):
    host = "https://" + "api.telegram." + "org/bot"
    url = host + BOT_TOKEN + "/" + method
    req = urllib.request.Request(
        url,
        data=json.dumps(data).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        print(f"API error ({method}):", e)
        return {"ok": False, "description": str(e)}

def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"offset": 0, "seen": [], "pending": {}}

def save_state(state):
    state["seen"] = state["seen"][-400:]
    if len(state["pending"]) > 100:
        keys = list(state["pending"].keys())[-100:]
        state["pending"] = {k: state["pending"][k] for k in keys}
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

def clean_title(raw_html):
    text = re.sub(r"<[^>]+>", "", raw_html or "")
    text = html.unescape(text).strip()
    if " - " in text:
        text = text.rsplit(" - ", 1)[0].strip()
    return text

def rebuild_post_from_msg(msg):
    text = msg.get("text", "")
    entities = msg.get("entities", [])
    link = ""
    for ent in entities:
        if ent.get("type") == "text_link" and ent.get("url"):
            link = ent["url"]
            break
    lines = [line.strip() for line in text.split("\n") if line.strip() and "Читати джерело" not in line]
    title = lines[0] if lines else text
    if link:
        return f"<b>{html.escape(title)}</b>\n\n🔗 <a href='{link}'>Читати джерело</a>"
    return f"<b>{html.escape(title)}</b>"

def is_fresh(pub_date_str, max_hours=36):
    if not pub_date_str:
        return True
    try:
        dt = parsedate_to_datetime(pub_date_str)
        now = datetime.now(timezone.utc)
        return (now - dt) <= timedelta(hours=max_hours)
    except Exception:
        return True

def fetch_and_send_news(state):
    total_sent = 0
    for feed_url in get_feeds():
        if total_sent >= 12:
            break
        feed_sent = 0
        try:
            req = urllib.request.Request(feed_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                xml_data = resp.read()
            root = ET.fromstring(xml_data)
            
            items = root.findall(".//item")
            items.sort(
                key=lambda x: parsedate_to_datetime(x.findtext("pubDate")) if x.findtext("pubDate") else datetime.min.replace(tzinfo=timezone.utc),
                reverse=True
            )
            
            for item in items:
                if feed_sent >= 3 or total_sent >= 12:
                    break
                link = (item.findtext("link") or "").strip()
                title = clean_title(item.findtext("title"))
                pub_date = item.findtext("pubDate")
                title_lower = title.lower()
                
                if not link or title in state["seen"]:
                    continue
                if any(sw in title_lower for sw in STOP_WORDS):
                    continue
                if not is_fresh(pub_date, max_hours=36):
                    continue
                
                state["seen"].append(title)
                post_preview = f"<b>{html.escape(title)}</b>\n\n🔗 <a href='{link}'>Читати джерело</a>"
                
                res = api_call("sendMessage", {
                    "chat_id": ADMIN_ID,
                    "text": post_preview,
                    "parse_mode": "HTML",
                    "reply_markup": {
                        "inline_keyboard": [[
                            {"text": "✅ Опубликовать", "callback_data": "approve"},
                            {"text": "❌ Отклонить", "callback_data": "reject"}
                        ]]
                    }
                })
                if res.get("ok"):
                    msg_id = str(res["result"]["message_id"])
                    state["pending"][msg_id] = post_preview
                    feed_sent += 1
                    total_sent += 1
        except Exception as e:
            print("Feed error:", e)
    save_state(state)

class DummyHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Bot is alive")
    def log_message(self, format, *args):
        pass

def start_web():
    port = int(os.environ.get("PORT", 10000))
    HTTPServer(("0.0.0.0", port), DummyHandler).serve_forever()

if __name__ == "__main__":
    threading.Thread(target=start_web, daemon=True).start()
    st = load_state()
    last_fetch = 0
    print("Bot started 24/7...")
    while True:
        try:
            if time.time() - last_fetch > 7200:
                fetch_and_send_news(st)
                last_fetch = time.time()
            
            updates = api_call("getUpdates", {"offset": st["offset"], "timeout": 10})
            for upd in updates.get("result", []):
                st["offset"] = upd["update_id"] + 1
                cb = upd.get("callback_query")
                if not cb or cb.get("from", {}).get("id") != ADMIN_ID:
                    continue
                
                data = cb.get("data", "")
                msg = cb.get("message", {})
                msg_id = str(msg.get("message_id", ""))
                news_text = st["pending"].pop(msg_id, None) or rebuild_post_from_msg(msg)
                
                if data == "approve" and news_text:
                    final_post = f"{news_text}\n\n💙💛 НАШЕ ВЕРХІВЦЕВО"
                    res = api_call("sendMessage", {
                        "chat_id": CHANNEL_ID,
                        "text": final_post,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": False
                    })
                    if res.get("ok"):
                        api_call("editMessageText", {
                            "chat_id": ADMIN_ID,
                            "message_id": int(msg_id),
                            "text": f"✅ <b>ОПУБЛИКОВАНО В КАНАЛ:</b>\n\n{news_text}",
                            "parse_mode": "HTML"
                        })
                    else:
                        err = res.get("description", "ошибка")
                        api_call("sendMessage", {
                            "chat_id": ADMIN_ID,
                            "text": f"⚠️ Ошибка отправки в канал: <code>{html.escape(str(err))}</code>",
                            "parse_mode": "HTML"
                        })
                elif data == "reject" and news_text:
                    api_call("editMessageText", {
                        "chat_id": ADMIN_ID,
                        "message_id": int(msg_id),
                        "text": f"❌ <b>ОТКЛОНЕНО:</b>\n\n{news_text}",
                        "parse_mode": "HTML"
                    })
                api_call("answerCallbackQuery", {"callback_query_id": cb["id"]})
                save_state(st)
        except Exception as e:
            print("Loop error:", e)
            time.sleep(3)
