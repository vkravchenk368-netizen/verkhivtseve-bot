import os
import json
import urllib.request
import xml.etree.ElementTree as ET
import html
import re

BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = int(os.environ["ADMIN_ID"])
CHANNEL_ID = "-1005811520300"
STATE_FILE = "state.json"

RSS_FEEDS = [
    "https://0569.com.ua",
    "https://sobitie.com.ua",
    "https://nashemisto.dp.ua",
    "https://gorod.dp.ua"
]

KEYWORDS = [
    "верхівцев", "верховцев", "кам'янськ", "каменск", 
    "дніпропетровськ", "днепропетровск", "вільногірськ", "вольногорск"
]

def api_call(method, data):
    url = f"https://telegram.org{BOT_TOKEN}/{method}"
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
        if not cb:
            continue
        if cb["from"]["id"] != ADMIN_ID:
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

def fetch_and_send_news(state):
    sent_count = 0
    for feed_url in RSS_FEEDS:
        if sent_count >= 5:
            break
        try:
            req = urllib.request.Request(feed_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                xml_data = resp.read()
            root = ET.fromstring(xml_data)
            for item in root.findall(".//item"):
                if sent_count >= 5:
                    break
                link = (item.findtext("link") or "").strip()
                title = clean_html(item.findtext("title"))
                desc = clean_html(item.findtext("description"))
                
                if not link or link in state["seen"]:
                    continue
                
                full_text = f"{title} {desc}".lower()
                if any(kw in full_text for kw in KEYWORDS):
                    state["seen"].append(link)
                    short_desc = desc[:400] + "..." if len(desc) > 400 else desc
                    post_preview = f"<b>{html.escape(title)}</b>\n\n{html.escape(short_desc)}\n\n🔗 <a href='{link}'>Читати повністю</a>"
                    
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
            print(f"Feed error ({feed_url}):", e)

if __name__ == "__main__":
    st = load_state()
    check_moderation(st)
    fetch_and_send_news(st)
    save_state(st)
