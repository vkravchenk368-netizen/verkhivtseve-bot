import os
import json
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
import html
import re
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone, timedelta

BOT_TOKEN = os.environ["BOT_TOKEN"].strip()
ADMIN_ID = int(os.environ["ADMIN_ID"].strip())
CHANNEL_ID = "-1005811520300"
STATE_FILE = "state.json"

QUERIES = [
    "Верхівцеве when:3d",
    "Верховцево when:3d",
    "Кам'янське район when:1d",
    "Дніпропетровська область новини when:1d"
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
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        print(f"API error ({method}):", e)
        return {}

def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"offset": 0, "seen": [], "pending": {}}

def save_state(state):
    state["seen"] = state["seen"][-300:]
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

def clean_html(raw_html):
    text = re.sub(r"<[^>]+>", "", raw_html or "")
    return html.unescape(text).strip()

def check_moderation(state):
    updates = api_call("getUpdates", {"offset": state["offset"], "timeout": 5})
    for upd in updates.get("result", []):
        state["offset"] = upd["update_id"] + 1
        cb = upd.get("callback_query")
        if not cb or cb["from"]["id"] != ADMIN_ID:
            continue
        
        data = cb.get("data", "")
        msg_id = str(cb["message"]["message_id"])
        
        if data == "approve" and msg_id in state["pending"]:
            news_text = state["pending"].pop(msg_id)
            final_post = f"{news_text}\n\n💙💛 НАШЕ ВЕРХІВЦЕВО"
            api_call("sendMessage", {
                "chat_id": CHANNEL_ID,
                "text": final_post,
                "parse_mode": "HTML",
                "disable_web_page_preview": False
            })
            api_call("editMessageText", {
                "chat_id": ADMIN_ID,
                "message_id": int(msg_id),
                "text": f"✅ <b>ОПУБЛИКОВАНО В КАНАЛ:</b>\n\n{news_text}",
                "parse_mode": "HTML"
            })
        elif data == "reject" and msg_id in state["pending"]:
            news_text = state["pending"].pop(msg_id)
            api_call("editMessageText", {
                "chat_id": ADMIN_ID,
                "message_id": int(msg_id),
                "text": f"❌ <b>ОТКЛОНЕНО:</b>\n\n{news_text}",
                "parse_mode": "HTML"
            })
        api_call("answerCallbackQuery", {"callback_query_id": cb["id"]})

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
    sent_count = 0
    for feed_url in get_feeds():
        if sent_count >= 5:
            break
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
                if sent_count >= 5:
                    break
                link = (item.findtext("link") or "").strip()
                title = clean_html(item.findtext("title"))
                pub_date = item.findtext("pubDate")
                
                if not link or title in state["seen"]:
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
                    sent_count += 1
        except Exception as e:
            print("Feed error:", e)

if __name__ == "__main__":
    st = load_state()
    check_moderation(st)
    fetch_and_send_news(st)
    save_state(st)
