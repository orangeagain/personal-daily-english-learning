"""Download a Reddit front-page feed and create English/Chinese study files."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Protocol

import praw
from dotenv import load_dotenv


TRANSLATION_INSTRUCTIONS = """\
You are a professional English-to-Simplified-Chinese translator creating material
for an English learner. Translate accurately and naturally without summarizing or
adding explanations. Preserve paragraph breaks, Markdown, URLs, usernames,
subreddit names, code, and quotations. Keep proper names in English when that is
more helpful. Return only the Chinese translation.
"""


@dataclass
class PostRecord:
    rank: int
    reddit_id: str
    source_feed: str
    created_at_utc: str
    subreddit: str
    author: str
    title_en: str
    body_en: str
    title_zh: str
    body_zh: str
    body_translation_truncated: bool
    score: int
    num_comments: int
    is_self: bool
    over_18: bool
    spoiler: bool
    url: str
    permalink: str


class Translator(Protocol):
    def translate(self, text: str) -> str: ...


class NullTranslator:
    def translate(self, text: str) -> str:
        return ""


class TranslationCache:
    def __init__(self, path: Path, enabled: bool = True) -> None:
        self.path = path
        self.enabled = enabled
        self.data: dict[str, str] = {}
        if enabled and path.exists():
            try:
                self.data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                print(f"Warning: ignoring unreadable translation cache: {path}", file=sys.stderr)

    @staticmethod
    def key(model: str, text: str) -> str:
        payload = f"{model}\0{TRANSLATION_INSTRUCTIONS}\0{text}".encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def get(self, key: str) -> str | None:
        return self.data.get(key) if self.enabled else None

    def put(self, key: str, value: str) -> None:
        if not self.enabled:
            return
        self.data[key] = value
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.path.with_suffix(self.path.suffix + ".tmp")
        temp_path.write_text(
            json.dumps(self.data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temp_path.replace(self.path)


class OpenAITranslator:
    def __init__(self, model: str, cache: TranslationCache) -> None:
        if not os.getenv("OPENAI_API_KEY", "").strip():
            raise SystemExit("Missing OPENAI_API_KEY for --translator openai.")
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise SystemExit("Missing dependency. Run: pip install -r requirements.txt") from exc

        self.client = OpenAI()
        self.model = model
        self.cache = cache

    def translate(self, text: str) -> str:
        text = text.strip()
        if not text:
            return ""

        cache_key = self.cache.key(self.model, text)
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached

        response = self.client.responses.create(
            model=self.model,
            instructions=TRANSLATION_INSTRUCTIONS,
            input=text,
            store=False,
        )
        translated = response.output_text.strip()
        if not translated:
            raise RuntimeError("The translation model returned empty text.")
        self.cache.put(cache_key, translated)
        return translated


def required_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise SystemExit(f"Missing {name}. Copy .env.example to .env and configure it.")
    return value


def create_reddit_client() -> praw.Reddit:
    client_secret = os.getenv("REDDIT_CLIENT_SECRET", "").strip()
    options: dict[str, Any] = {
        "client_id": required_env("REDDIT_CLIENT_ID"),
        "client_secret": client_secret or None,
        "user_agent": required_env("REDDIT_USER_AGENT"),
    }

    refresh_token = os.getenv("REDDIT_REFRESH_TOKEN", "").strip()
    if refresh_token:
        options["refresh_token"] = refresh_token
    else:
        if not client_secret:
            raise SystemExit(
                "Missing REDDIT_CLIENT_SECRET. Password flow requires a client secret."
            )
        options["username"] = required_env("REDDIT_USERNAME")
        options["password"] = required_env("REDDIT_PASSWORD")

    reddit = praw.Reddit(**options)
    try:
        username = reddit.user.me()
    except Exception as exc:
        raise SystemExit(f"Reddit authentication failed: {exc}") from exc
    if username is None:
        raise SystemExit("Reddit authentication did not return a logged-in user.")
    print(f"Authenticated as u/{username}")
    return reddit


def fetch_posts(
    reddit: praw.Reddit,
    feed: str,
    limit: int,
    time_filter: str,
) -> Iterable[Any]:
    listing = getattr(reddit.front, feed)
    options: dict[str, Any] = {"limit": limit}
    if feed in {"top", "controversial"}:
        options["time_filter"] = time_filter
    return listing(**options)


def translate_with_retry(
    translator: Translator,
    text: str,
    attempts: int = 3,
) -> str:
    for attempt in range(1, attempts + 1):
        try:
            return translator.translate(text)
        except Exception:
            if attempt == attempts:
                raise
            time.sleep(2 ** (attempt - 1))
    return ""


def build_records(
    submissions: Iterable[Any],
    translator: Translator,
    feed: str,
    include_nsfw: bool,
    only_self_posts: bool,
    max_body_chars: int,
    translation_delay: float,
) -> list[PostRecord]:
    records: list[PostRecord] = []
    seen_ids: set[str] = set()

    for submission in submissions:
        if submission.id in seen_ids:
            continue
        seen_ids.add(submission.id)
        if not include_nsfw and bool(submission.over_18):
            continue
        if only_self_posts and not bool(submission.is_self):
            continue

        rank = len(records) + 1
        body_en = submission.selftext or ""
        body_for_translation = body_en
        truncated = False
        if max_body_chars > 0 and len(body_for_translation) > max_body_chars:
            body_for_translation = body_for_translation[:max_body_chars]
            truncated = True

        print(f"[{rank}] Processing r/{submission.subreddit}: {submission.title[:80]}")
        title_zh = translate_with_retry(translator, submission.title)
        if translation_delay and body_for_translation:
            time.sleep(translation_delay)
        body_zh = translate_with_retry(translator, body_for_translation)
        if truncated:
            body_zh += f"\n\n[正文过长；中文翻译仅包含前 {max_body_chars} 个字符。]"
        if translation_delay:
            time.sleep(translation_delay)

        records.append(
            PostRecord(
                rank=rank,
                reddit_id=submission.id,
                source_feed=feed,
                created_at_utc=datetime.fromtimestamp(
                    submission.created_utc, tz=timezone.utc
                ).isoformat(),
                subreddit=str(submission.subreddit),
                author=str(submission.author or "[deleted]"),
                title_en=submission.title,
                body_en=body_en,
                title_zh=title_zh,
                body_zh=body_zh,
                body_translation_truncated=truncated,
                score=int(submission.score),
                num_comments=int(submission.num_comments),
                is_self=bool(submission.is_self),
                over_18=bool(submission.over_18),
                spoiler=bool(submission.spoiler),
                url=submission.url,
                permalink="https://www.reddit.com" + submission.permalink,
            )
        )
    return records


def metadata_line(record: PostRecord) -> str:
    return (
        f"r/{record.subreddit} · u/{record.author} · "
        f"score {record.score} · {record.num_comments} comments"
    )


def english_markdown(records: list[PostRecord], generated_at: str) -> str:
    parts = [
        "# Reddit English Reading",
        "",
        f"Generated: {generated_at}",
        "",
    ]
    for item in records:
        parts.extend(
            [
                f"## {item.rank}. {item.title_en}",
                "",
                metadata_line(item),
                "",
                item.body_en or "_This is a link/media post with no Reddit self-text._",
                "",
                f"[Open on Reddit]({item.permalink})",
                "",
                "---",
                "",
            ]
        )
    return "\n".join(parts)


def chinese_markdown(records: list[PostRecord], generated_at: str) -> str:
    parts = [
        "# Reddit 中文翻译",
        "",
        f"生成时间：{generated_at}",
        "",
    ]
    for item in records:
        parts.extend(
            [
                f"## {item.rank}. {item.title_zh or '（未翻译）'}",
                "",
                metadata_line(item),
                "",
                item.body_zh or "（此帖没有 Reddit 正文，或尚未翻译。）",
                "",
                f"[在 Reddit 打开]({item.permalink})",
                "",
                "---",
                "",
            ]
        )
    return "\n".join(parts)


def bilingual_markdown(records: list[PostRecord], generated_at: str) -> str:
    parts = [
        "# Reddit 英中对照阅读",
        "",
        f"Generated / 生成时间: {generated_at}",
        "",
    ]
    for item in records:
        parts.extend(
            [
                f"## {item.rank}. {item.title_en}",
                "",
                f"**中文标题：** {item.title_zh or '（未翻译）'}",
                "",
                metadata_line(item),
                "",
                "### English",
                "",
                item.body_en or "_This is a link/media post with no Reddit self-text._",
                "",
                "### 中文",
                "",
                item.body_zh or "（此帖没有 Reddit 正文，或尚未翻译。）",
                "",
                f"[Open Reddit / 打开 Reddit]({item.permalink})",
                "",
                "---",
                "",
            ]
        )
    return "\n".join(parts)


def export_records(records: list[PostRecord], output_dir: Path, feed: str) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now().astimezone()
    generated_at = now.isoformat(timespec="seconds")
    prefix = f"{now:%Y-%m-%d}_reddit_{feed}"

    paths = [
        output_dir / f"{prefix}_en.md",
        output_dir / f"{prefix}_zh.md",
        output_dir / f"{prefix}_bilingual.md",
        output_dir / f"{prefix}.jsonl",
    ]
    paths[0].write_text(english_markdown(records, generated_at), encoding="utf-8")
    paths[1].write_text(chinese_markdown(records, generated_at), encoding="utf-8")
    paths[2].write_text(bilingual_markdown(records, generated_at), encoding="utf-8")
    with paths[3].open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(asdict(record), ensure_ascii=False) + "\n")
    return paths


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch your authenticated Reddit front page for English study."
    )
    parser.add_argument(
        "--feed",
        choices=["best", "hot", "new", "rising", "top", "controversial"],
        default="best",
    )
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument(
        "--time-filter",
        choices=["hour", "day", "week", "month", "year", "all"],
        default="day",
        help="Used by --feed top or controversial.",
    )
    parser.add_argument(
        "--translator",
        choices=["openai", "none"],
        default="openai",
        help="Use 'none' to test Reddit access without translation cost.",
    )
    parser.add_argument(
        "--model",
        default=os.getenv("OPENAI_MODEL", "gpt-5.4-mini"),
        help="OpenAI model used for translation.",
    )
    parser.add_argument("--output-dir", type=Path, default=Path("output"))
    parser.add_argument("--include-nsfw", action="store_true")
    parser.add_argument("--only-self-posts", action="store_true")
    parser.add_argument(
        "--max-body-chars",
        type=int,
        default=12000,
        help="Translate at most this many body characters; 0 means unlimited.",
    )
    parser.add_argument(
        "--translation-delay",
        type=float,
        default=0.25,
        help="Seconds between translation calls.",
    )
    parser.add_argument("--no-cache", action="store_true")
    args = parser.parse_args()

    if not 1 <= args.limit <= 100:
        parser.error("--limit must be between 1 and 100.")
    if args.max_body_chars < 0:
        parser.error("--max-body-chars cannot be negative.")
    if args.translation_delay < 0:
        parser.error("--translation-delay cannot be negative.")
    return args


def main() -> None:
    load_dotenv()
    args = parse_args()
    reddit = create_reddit_client()
    cache = TranslationCache(
        args.output_dir / ".translation_cache.json",
        enabled=not args.no_cache,
    )
    translator: Translator
    if args.translator == "openai":
        translator = OpenAITranslator(args.model, cache)
    else:
        translator = NullTranslator()

    submissions = fetch_posts(reddit, args.feed, args.limit, args.time_filter)
    records = build_records(
        submissions=submissions,
        translator=translator,
        feed=args.feed,
        include_nsfw=args.include_nsfw,
        only_self_posts=args.only_self_posts,
        max_body_chars=args.max_body_chars,
        translation_delay=args.translation_delay if args.translator == "openai" else 0,
    )
    if not records:
        raise SystemExit("No posts matched the selected filters.")

    paths = export_records(records, args.output_dir, args.feed)
    print(f"\nSaved {len(records)} posts:")
    for path in paths:
        print(f"  {path.resolve()}")


if __name__ == "__main__":
    main()
