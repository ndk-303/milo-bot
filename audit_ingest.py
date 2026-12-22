"""Measure live Help Center conversion and splitting without calling OpenAI."""
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from backend import chunks
from backend.ingest import API_URL, fetch_articles, select_articles, write_articles


def main():
    articles = fetch_articles()
    sample = select_articles(articles, 30)
    if len(sample) != 30 or not chunks._encoding():
        raise RuntimeError("This comparison requires 30 articles and tiktoken")
    write_articles(sample, Path("data/articles"))
    report = {
        "scope": "Live Zendesk ingestion only. No upload, indexing or chat.",
        "source": API_URL,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "articles": len(articles),
        "articles_with_images": sum("![" in a.markdown for a in articles),
        "articles_with_empty_links": sum(bool(re.search(r"\[\s*\]\(", a.markdown)) for a in articles),
        "sample_ids": [a.id for a in sample],
        "youtube_sources": [a.url for a in sample if "youtube" in a.title.lower()],
        "tokenizer": chunks.tokenizer_name(),
        "sample_parts": sum(len(chunks.split_article(a)) for a in sample),
    }
    with patch.object(chunks, "_encoding", return_value=None):
        report["sample_parts_byte_fallback"] = sum(len(chunks.split_article(a)) for a in sample)
    output = Path("docs/evidence/ingestion.json")
    output.parent.mkdir(exist_ok=True, parents=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
