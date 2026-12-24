import json
import os
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import feedparser
import requests

FEEDS = {
    "OpenAI News": "https://openai.com/news/rss.xml",
    "Google DeepMind": "https://deepmind.google/blog/rss.xml",
    "Hugging Face Blog": "https://huggingface.co/blog/feed.xml",
    "Hacker News (AI, 100+ pts)": "https://hnrss.org/newest?q=AI&points=100",
    "Ars Technica": "https://feeds.arstechnica.com/arstechnica/index",
    # Optional high-volume paper feed (kept filtered):
    # "arXiv cs.AI": "https://rss.arxiv.org/rss/cs.AI",
}

# Feeds that aren't AI-only and require at least one positive match
FILTERED_FEEDS = {"Ars Technica", "arXiv cs.AI"}

# Source-level base boost (primary labs & open-source tooling start higher)
SOURCE_BOOST = {
    "Hugging Face Blog": 2,
    "Google DeepMind": 2,
    "OpenAI News": 1,
    "Hacker News (AI, 100+ pts)": 2,
    "Ars Technica": 0,
}

# Weighted topic buckets: {tag: (weight, [regex patterns])}
TOPIC_RULES = {
    "agents": (4, [r"\bagents?\b", r"\bagentic\b", r"\bmcp\b", r"\btool[- ]?call", r"\bswarm\b", r"\bharness\b"]),
    "open-weights": (4, [r"\bopen[- ]?weight", r"\bopen[- ]?source\b", r"\blora\b", r"\bgguf\b", r"\bquantiz", r"\bqwen\b", r"\bnemotron\b", r"\bllama\b"]),
    "inference": (3, [r"\binference\b", r"\bvllm\b", r"\bvulkan\b", r"\bcuda\b", r"\bkv[- ]?cache\b", r"\bedge\b", r"\bon[- ]?device\b", r"\bandroid\b", r"\bwasm\b", r"\btokenizer"]),
    "coding": (3, [r"\bcodex\b", r"\bcoding\b", r"\bcode review\b", r"\bsdk\b", r"\bapi\b", r"\bcli\b"]),
    "models": (2, [r"\bmodel\b", r"\bllm\b", r"\bgpt\b", r"\bgemini\b", r"\bclaude\b", r"\breasoning\b", r"\bfine[- ]?tun", r"\bdistill", r"\bbenchmark\b"]),
}

# Noise penalties (push PR/business fluff below engineering signal)
NOISE_PENALTIES = [
    (r"\bfunding\b|\braises \$|\bvaluation\b|\binvestment\b|\bipo\b", -4),
    (r"\bholiday\b|\bsanta\b|\bnorad\b|\blends?\b|\bhousing\b", -5),
    (r"\bhow .+ uses\b|\bcustomer story\b|\bturns conversation\b", -3),
    (r"\bpolicy\b|\belection\b|\bglobal affairs\b|\bregulation\b", -2),
]

MIN_SCORE_TO_KEEP = 1  # Drop negative/zero-signal noise on all feeds
STATE_FILE = "seen_ai_news.json"
LOOKBACK_HOURS = 24


def load_seen() -> set[str]:
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    return set()


def save_seen(seen: set[str]) -> None:
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(seen)[-2000:], f, indent=2)


def entry_timestamp(entry) -> datetime | None:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if not parsed:
        return None
    return datetime(*parsed[:6], tzinfo=timezone.utc)


def score_item(source: str, title: str, summary: str) -> tuple[int, list[str]]:
    text = f"{title} {summary}".lower()
    score = SOURCE_BOOST.get(source, 0)
    tags: list[str] = []
    topic_hits = 0

    for tag, (weight, patterns) in TOPIC_RULES.items():
        if any(re.search(pat, text) for pat in patterns):
            score += weight
            tags.append(tag)
            topic_hits += 1

    # Give extra weight when the keyword is in the title itself
    title_lower = title.lower()
    for tag, (_, patterns) in TOPIC_RULES.items():
        if any(re.search(pat, title_lower) for pat in patterns):
            score += 1

    for pat, penalty in NOISE_PENALTIES:
        if re.search(pat, text):
            score += penalty

    if source in FILTERED_FEEDS and topic_hits == 0:
        return -99, []

    return score, tags


def fetch_daily_items() -> list[dict]:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=LOOKBACK_HOURS)
    seen = load_seen()
    items: list[dict] = []
    headers = {"User-Agent": "AIDevDigest/1.1"}

    for source, url in FEEDS.items():
        try:
            resp = requests.get(url, headers=headers, timeout=15)
            resp.raise_for_status()
            feed = feedparser.parse(resp.content)
        except Exception as e:
            print(f"[WARN] Failed to fetch {source}: {e}")
            continue

        for entry in feed.entries:
            link = (entry.get("link") or entry.get("id") or "").strip()
            title = entry.get("title", "Untitled").strip()
            summary = entry.get("summary", "")

            if not link or link in seen:
                continue

            ts = entry_timestamp(entry)
            if ts and ts < cutoff:
                continue

            score, tags = score_item(source, title, summary)
            seen.add(link)

            if score < MIN_SCORE_TO_KEEP:
                continue

            items.append({
                "source": source,
                "title": title,
                "link": link,
                "score": score,
                "tags": tags,
                "published": ts.strftime("%Y-%m-%d %H:%M UTC") if ts else "unknown",
                "domain": urlparse(link).netloc,
            })

    save_seen(seen)
    items.sort(key=lambda x: (-x["score"], x["published"]), reverse=False)
    return items


def format_digest(items: list[dict]) -> str:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if not items:
        return f"# AI Dev Digest — {today}\n\nNo high-signal items in the last {LOOKBACK_HOURS}h."

    lines = [
        f"# AI Dev Digest — {today} ({len(items)} ranked items)",
        "",
        "Sorted by relevance score (`score | [tags] | source | timestamp`).",
        "",
    ]

    for i, item in enumerate(items, start=1):
        tag_str = " ".join(f"`{t}`" for t in item["tags"]) if item["tags"] else "`general`"
        lines.append(
            f"{i}. **[S:{item['score']}]** [{item['title']}]({item['link']}) — "
            f"{tag_str} · {item['source']} · `{item['published']}`"
        )

    return "\n".join(lines).strip()


def run_once() -> None:
    items = fetch_daily_items()
    digest_text = format_digest(items)
    print(digest_text)

    dated_file = f"digest_{datetime.now(timezone.utc).strftime('%Y-%m-%d')}.md"
    for path in (dated_file, "latest_digest.md"):
        with open(path, "w", encoding="utf-8") as f:
            f.write(digest_text + "\n")


if __name__ == "__main__":
    run_once()
