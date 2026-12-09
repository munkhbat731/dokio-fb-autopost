import json
import os
from pathlib import Path
import re
import feedparser
import requests

RSS_FEEDS = [
    "https://techcrunch.com/feed/",
    "https://www.theverge.com/rss/index.xml",
    "https://feeds.arstechnica.com/arstechnica/technology-lab",
    "https://www.technologyreview.com/feed/",
]

SEEN_FILE = Path("seen.json")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
}

HIGH_IMPACT_KEYWORDS = [
    "ai", "artificial intelligence", "openai", "google", "apple", "microsoft",
    "nvidia", "meta", "tesla", "billion", "funding", "ipo", "acquisition",
    "launch", "release", "breakthrough", "security", "layoffs", "regulation",
    "economy", "market",
]


def load_seen() -> list[str]:
    if not SEEN_FILE.exists():
        return []
    return json.loads(SEEN_FILE.read_text(encoding="utf-8"))


def save_seen(seen: list[str]) -> None:
    SEEN_FILE.write_text(
        json.dumps(seen[-300:], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def extract_rss_image(entry: dict) -> str | None:
    for media_key in ("media_content", "media_thumbnail"):
        items = entry.get(media_key) or []
        for item in items:
            url = (item.get("url") or "").strip()
            if url.startswith("http"):
                return url

    for link_item in entry.get("links") or []:
        href = (link_item.get("href") or "").strip()
        rel = link_item.get("rel", "")
        mime = (link_item.get("type") or "").lower()
        if href.startswith("http") and (rel == "enclosure" or mime.startswith("image/")):
            return href

    html_blob = entry.get("summary") or entry.get("description") or ""
    match = re.search(r'<img[^>]+src=["\'](https?://[^"\']+)["\']', html_blob, re.IGNORECASE)
    if match:
        return match.group(1).strip()

    return None


def extract_og_image(article_url: str) -> str | None:
    try:
        res = requests.get(article_url, headers=HEADERS, timeout=15)
        res.raise_for_status()
        html = res.text

        patterns = [
            r'<meta[^>]+property=["\']og:image(?::secure_url)?["\'][^>]+content=["\'](https?://[^"\']+)["\']',
            r'<meta[^>]+content=["\'](https?://[^"\']+)["\'][^>]+property=["\']og:image(?::secure_url)?["\']',
            r'<meta[^>]+name=["\']twitter:image(?::src)?["\'][^>]+content=["\'](https?://[^"\']+)["\']',
        ]
        for pattern in patterns:
            match = re.search(pattern, html, re.IGNORECASE)
            if match:
                return match.group(1).strip()
    except Exception as exc:
        print(f"Could not fetch og:image from {article_url}: {exc}")
    return None


def is_reachable_image(image_url: str) -> bool:
    try:
        res = requests.get(image_url, headers=HEADERS, timeout=15, stream=True)
        content_type = (res.headers.get("Content-Type") or "").lower()
        if res.status_code == 200 and content_type.startswith("image/"):
            return True
    except Exception as exc:
        print(f"Image check failed for {image_url}: {exc}")
    return False


def find_article_image(entry: dict, link: str) -> str | None:
    candidates = [
        extract_og_image(link),
        extract_rss_image(entry),
    ]
    for candidate in candidates:
        if candidate and is_reachable_image(candidate):
            return candidate
    return None


def score_article(
    title: str,
    summary: str,
    feed_index: int,
    entry_index: int,
    has_image: bool,
) -> float:
    score = 0.0

    # Feed болон entry-ийн байрлалаас хамаарсан суурь оноо
    score += max(0.0, (len(RSS_FEEDS) - feed_index) * 3.0)
    score += max(0.0, (15 - entry_index) * 0.5)

    # Зурагтай мэдээнд нэмэлт оноо
    if has_image:
        score += 4.0

    # Мэдээний дэлгэрэнгүй байдал
    clean_summary = re.sub(r"<[^>]+>", " ", summary).strip()
    if len(clean_summary) > 120:
        score += 1.5

    # Чухал түлхүүр үгс
    haystack = f"{title} {clean_summary}".lower()
    for kw in HIGH_IMPACT_KEYWORDS:
        if re.search(r"\b" + re.escape(kw) + r"\b", haystack):
            score += 1.2

    return score


def pick_best_article(seen: list[str]) -> dict:
    seen_set = set(seen)
    candidates: list[dict] = []

    for feed_index, feed_url in enumerate(RSS_FEEDS):
        parsed = feedparser.parse(feed_url)
        for entry_index, entry in enumerate(parsed.entries[:10]):
            link = (entry.get("link") or "").strip()
            title = (entry.get("title") or "").strip()
            summary = (entry.get("summary") or entry.get("description") or "").strip()

            if not link or not title or link in seen_set:
                continue

            image_url = find_article_image(entry, link)
            score = score_article(
                title=title,
                summary=summary,
                feed_index=feed_index,
                entry_index=entry_index,
                has_image=bool(image_url),
            )

            candidates.append({
                "title": title,
                "summary": summary[:800],
                "link": link,
                "image_url": image_url,
                "score": score,
            })

    if not candidates:
        raise RuntimeError("No new unseen RSS articles found.")

    best = max(candidates, key=lambda item: item["score"])
    print(f"Selected top article (score={best['score']:.2f}): {best['title']}")
    return best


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


def post_to_facebook(message: str, image_url: str | None = None) -> None:
    page_id = os.environ["FB_PAGE_ID"]
    page_token = os.environ["FB_PAGE_TOKEN"]

    if image_url:
        photo_url = f"https://graph.facebook.com/v21.0/{page_id}/photos"
        res = requests.post(
            photo_url,
            data={
                "url": image_url,
                "caption": message,
                "access_token": page_token,
            },
            timeout=30,
        )
        if res.ok:
            print("Posted with image:", image_url)
            return
        print(f"Photo post failed ({res.status_code}), falling back to text post: {res.text}")

    feed_url = f"https://graph.facebook.com/v21.0/{page_id}/feed"
    res = requests.post(
        feed_url,
        data={
            "message": message,
            "access_token": page_token,
        },
        timeout=30,
    )
    res.raise_for_status()
    print("Posted text post.")


def main() -> None:
    seen = load_seen()
    article = pick_best_article(seen)
    post_text = generate_mn_post(article)
    post_to_facebook(post_text, article.get("image_url"))
    seen.append(article["link"])
    save_seen(seen)
    print("Posted successfully:", article["link"])


if __name__ == "__main__":
    main()
