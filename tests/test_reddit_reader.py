from pathlib import Path
from types import SimpleNamespace

from reddit_reader import (
    NullTranslator,
    OpenAITranslator,
    TranslationCache,
    bilingual_markdown,
    build_records,
    export_records,
)


def fake_submission(**overrides):
    values = {
        "id": "abc123",
        "created_utc": 1_700_000_000,
        "subreddit": "learnenglish",
        "author": "example_user",
        "title": "A useful English title",
        "selftext": "A short body.\n\nA second paragraph.",
        "score": 42,
        "num_comments": 7,
        "is_self": True,
        "over_18": False,
        "spoiler": False,
        "url": "https://www.reddit.com/r/learnenglish/comments/abc123/example/",
        "permalink": "/r/learnenglish/comments/abc123/example/",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_build_records_filters_nsfw_and_duplicates():
    records = build_records(
        submissions=[
            fake_submission(),
            fake_submission(),
            fake_submission(id="nsfw", over_18=True),
        ],
        translator=NullTranslator(),
        feed="best",
        include_nsfw=False,
        only_self_posts=False,
        max_body_chars=100,
        translation_delay=0,
    )

    assert len(records) == 1
    assert records[0].reddit_id == "abc123"
    assert records[0].permalink.startswith("https://www.reddit.com/")


def test_body_translation_truncation():
    class EchoTranslator:
        def translate(self, text: str) -> str:
            return f"ZH:{text}"

    records = build_records(
        submissions=[fake_submission(selftext="abcdefghij")],
        translator=EchoTranslator(),
        feed="best",
        include_nsfw=True,
        only_self_posts=False,
        max_body_chars=5,
        translation_delay=0,
    )

    assert records[0].body_en == "abcdefghij"
    assert records[0].body_translation_truncated is True
    assert "ZH:abcde" in records[0].body_zh


def test_translation_cache_round_trip(tmp_path: Path):
    cache = TranslationCache(tmp_path / "cache.json")
    key = cache.key("model", "hello")
    cache.put(key, "你好")

    reloaded = TranslationCache(tmp_path / "cache.json")
    assert reloaded.get(key) == "你好"


def test_openai_translator_uses_responses_api_and_cache(tmp_path: Path):
    calls = []

    class FakeResponses:
        def create(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(output_text="你好")

    translator = OpenAITranslator.__new__(OpenAITranslator)
    translator.client = SimpleNamespace(responses=FakeResponses())
    translator.model = "test-model"
    translator.cache = TranslationCache(tmp_path / "cache.json")

    assert translator.translate("hello") == "你好"
    assert translator.translate("hello") == "你好"
    assert len(calls) == 1
    assert calls[0]["store"] is False


def test_exports_all_formats(tmp_path: Path):
    records = build_records(
        submissions=[fake_submission()],
        translator=NullTranslator(),
        feed="best",
        include_nsfw=True,
        only_self_posts=False,
        max_body_chars=100,
        translation_delay=0,
    )

    paths = export_records(records, tmp_path, "best")

    assert len(paths) == 4
    assert all(path.exists() for path in paths)
    assert "A useful English title" in bilingual_markdown(records, "now")
