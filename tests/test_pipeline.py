"""Run the real entry point with only Zendesk and the OpenAI client replaced."""
import json
from unittest.mock import MagicMock

import httpx

import main


def test_daily_pipeline(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("STATE_DB", str(tmp_path / "state.db"))
    monkeypatch.setenv("OPENAI_API_KEY", "offline")
    monkeypatch.setenv("OPENAI_VECTOR_STORE_ID", "vs_test")
    monkeypatch.delenv("ARTICLE_LIMIT", raising=False)
    monkeypatch.setattr(main, "load_dotenv", lambda: None)
    raw = [
        {"id": i, "title": f"Article {i}", "body": "<p>Original</p>",
         "html_url": f"https://support.optisigns.com/hc/en-us/articles/{i}"}
        for i in range(30)
    ]

    def get(self, url, **kwargs):
        return httpx.Response(200, json={"articles": raw}, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.Client, "get", get)
    factory = MagicMock()
    monkeypatch.setattr(main, "OpenAI", factory)
    provider = factory.return_value.with_options.return_value
    provider.files.create.side_effect = [MagicMock(id=f"file-{i}") for i in range(32)]
    files = provider.vector_stores.files
    files.create.return_value.status = "completed"
    files.delete.return_value.deleted = True

    def run():
        assert main.main() == 0
        summary = json.loads(capsys.readouterr().out)
        return tuple(summary[key] for key in ("added", "updated", "skipped", "files_completed"))

    assert run() == (30, 0, 0, 30)
    assert run() == (0, 0, 30, 0)
    first, second = [json.loads(line) for line in (tmp_path / "state.runs.jsonl").read_text().splitlines()]
    assert first["store_id"] == second["store_id"] == "vs_test"
    assert first["articles_processed"] == second["articles_processed"] == 30
    assert first["files_uploaded"] == first["files_indexed"] == 30
    assert second["files_uploaded"] == second["files_indexed"] == second["chunks_submitted"] == 0
    assert first["tokenizer"] in ("cl100k_base", "utf8_bytes")
    raw[0]["body"] = "<h2>New version</h2>"
    raw.append(dict(raw[1], id=30, html_url=raw[1]["html_url"] + "0"))
    assert run() == (1, 1, 29, 2)
    assert provider.files.create.call_count == 32
    files.delete.assert_called_once_with("file-0", vector_store_id="vs_test")
    assert "## New version" in (tmp_path / "articles/0.md").read_text(encoding="utf-8")
