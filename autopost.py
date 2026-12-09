import json
import os
from pathlib import Path
import feedparser
import requests

RSS_FEEDS = [
    "https://techcrunch.com/feed/",
    "https://www.theverge.com/rss/index.xml",
    "https://feeds.arstechnica.com/arstechnica/technology-lab",
    "https://www.technologyreview.com/feed/",
]

SEEN_FILE = Path("seen.json")


def load_seen() -> list[str]:
    if not SEEN_FILE.exists():
        return []
    return json.loads(SEEN_FILE.read_text(encoding="utf-8"))


def save_seen(seen: list[str]) -> None:
    SEEN_FILE.write_text(json.dumps(seen[-300:], ensure_ascii=False, indent=2), encoding="utf-8")


def pick_new_article(seen: list[str]) -> dict:
    seen_set = set(seen)
    for feed_url in RSS_FEEDS:
        parsed = feedparser.parse(feed_url)
        for entry in parsed.entries[:15]:
            link = (entry.get("link") or "").strip()
            title = (entry.get("title") or "").strip()
            summary = (entry.get("summary") or entry.get("description") or "").strip()
            if link and title and link not in seen_set:
                return {
                    "title": title,
                    "summary": summary[:800],
                    "link": link,
                }
    raise RuntimeError("No new unseen RSS articles found.")


def generate_mn_post(article: dict) -> str:
    api_key = os.environ["LLM_API_KEY"]
    base_url = os.environ.get("LLM_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
    model = os.environ.get("LLM_MODEL", "openai/gpt-4o-mini")

    prompt = f"""
Чи бизнес ба технологийн сошиал хуудасны редактор.
Доорх мэдээнд тулгуурлан Facebook Page дээр оруулах цэгцтэй, уншихад сонирхолтой МОНГОЛ хэл дээрх пост бич.

Шаардлага:
- Богино, хүчтэй 1 гарчиг
- Гол санааг 2-3 цэгээр (bullet) энгийн, ойлгомжтой тайлбарла
- Төгсгөлд нь 1 өгүүлбэрийн дүгнэлт/уриа болон 3-4 hashtag нэм
- Хамгийн сүүлд эх сурвалжийн линк: {article["link"]}
- Илүү үг, англи тайлбар битгий бич.

Мэдээний гарчиг: {article["title"]}
Товч агуулга: {article["summary"]}
"""

    res = requests.post(
        f"{base_url}/chat/completions",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.7,
        },
        timeout=60,
    )
    res.raise_for_status()
    data = res.json()
    return data["choices"][0]["message"]["content"].strip()


def post_to_facebook(message: str) -> None:
    page_id = os.environ["FB_PAGE_ID"]
    page_token = os.environ["FB_PAGE_TOKEN"]
    url = f"https://graph.facebook.com/v21.0/{page_id}/feed"
    res = requests.post(
        url,
        data={
            "message": message,
            "access_token": page_token,
        },
        timeout=30,
    )
    res.raise_for_status()


def main() -> None:
    seen = load_seen()
    article = pick_new_article(seen)
    post_text = generate_mn_post(article)
    post_to_facebook(post_text)
    seen.append(article["link"])
    save_seen(seen)
    print("Posted successfully:", article["link"])


if __name__ == "__main__":
    main()
