"""Run one Zendesk → OpenAI synchronization and emit a JSON summary."""
import json
import os
import sqlite3
import sys
from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI
from backend.chunks import tokenizer_name

from backend.ingest import fetch_articles, write_articles
from backend.sync import sync


def resolve_store(db: sqlite3.Connection, client: OpenAI) -> str:
    if configured := os.getenv("OPENAI_VECTOR_STORE_ID"):
        return configured
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS default_store (id TEXT PRIMARY KEY)")
        saved = db.execute("SELECT id FROM default_store").fetchone()
        if saved:
            return saved[0]
        store = client.vector_stores.create(name="Support articles")
        db.execute("INSERT INTO default_store VALUES (?)", (store.id,))
        return store.id


def main() -> int:
    load_dotenv()
    path = Path(os.getenv("STATE_DB") or "data/state.db")
    report = {"started": datetime.now(timezone.utc).isoformat(), "status": "error"}
    try:
        key = os.getenv("OPENAI_API_KEY") or os.getenv("API_KEY")
        if not key:
            raise ValueError("missing key")
        limit = os.getenv("ARTICLE_LIMIT", "").strip()
        articles = fetch_articles(limit=int(limit) if limit else None)
        report["articles"] = len(articles)
        if len(articles) < 30:
            report["reason"] = "fewer than 30 eligible articles"
            return 1
        path.parent.mkdir(parents=True, exist_ok=True)
        write_articles(articles, path.parent / "articles")
        report["tokenizer"] = tokenizer_name()
        client = OpenAI(api_key=key, timeout=30)
        with closing(sqlite3.connect(path)) as db:
            store_id = resolve_store(db, client)
            report["store_id"] = store_id
            stats = sync(articles, db, client, store_id)
            report.update(asdict(stats))
            report["files_completed"] = stats.files_indexed
            if stats.failed:
                return 1
        report["status"] = "ok"
        return 0
    except Exception as exc:
        # Never forward raw provider errors, request URLs or credentials.
        report["error"] = type(exc).__name__
        if not (os.getenv("OPENAI_API_KEY") or os.getenv("API_KEY")):
            report["reason"] = "set OPENAI_API_KEY or API_KEY"
        return 1
    finally:
        report["finished"] = datetime.now(timezone.utc).isoformat()
        print(json.dumps(report), flush=True)
        if "store_id" in report:
            try:
                with path.with_suffix(".runs.jsonl").open("a", encoding="utf-8") as journal:
                    journal.write(json.dumps(report) + "\n")
            except OSError as exc:
                print(json.dumps({"journal_error": type(exc).__name__}), file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
