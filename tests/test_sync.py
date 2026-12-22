import sqlite3
from dataclasses import replace
from types import SimpleNamespace

import pytest
from openai import APIError

from backend.chunks import split_article, token_count
from backend.ingest import Article
from backend.sync import sync


def api_error(status):
    error = APIError("test failure", None, body=None)
    error.status_code = status
    return error


class FakeFiles:
    def __init__(self):
        self.uploads = []

    def create(self, *, file, purpose):
        assert purpose == "assistants"
        self.uploads.append(file)
        return SimpleNamespace(id=f"file-{len(self.uploads)}")


class FakeVectorFiles:
    def __init__(self):
        self.attached = {}
        self.index_failure_at = None
        self.detach_failure = set()
        self.detached = []

    def create(self, *, vector_store_id, file_id, attributes, chunking_strategy):
        assert set(attributes) == {"article_id", "title", "url"}
        assert chunking_strategy == {
            "type": "static",
            "static": {"max_chunk_size_tokens": 800, "chunk_overlap_tokens": 0},
        }
        status = "failed" if file_id == self.index_failure_at else "in_progress"
        self.attached[vector_store_id, file_id] = status
        return SimpleNamespace(status=status)

    def retrieve(self, file_id, *, vector_store_id, timeout=None):
        key = (vector_store_id, file_id)
        if key not in self.attached:
            raise api_error(404)
        status = self.attached[key]
        if status == "in_progress":
            status = self.attached[key] = "completed"
        return SimpleNamespace(status=status)

    def delete(self, file_id, *, vector_store_id):
        self.detached.append(file_id)
        if file_id in self.detach_failure:
            raise api_error(500)
        if self.attached.pop((vector_store_id, file_id), None) is None:
            raise api_error(404)
        return SimpleNamespace(deleted=True)


class FakeOpenAI:
    def __init__(self):
        self.files = FakeFiles()
        self.vector_stores = SimpleNamespace(files=FakeVectorFiles())

    def with_options(self, **options):
        assert options == {"max_retries": 0, "timeout": 30}
        return self


def article(article_id=1, body="Article content."):
    title = f"Guide {article_id}"
    url = f"https://support.optisigns.com/hc/en-us/articles/{article_id}"
    return Article(article_id, title, url, body)


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setattr("backend.sync.POLL_INTERVAL", 0)
    client = FakeOpenAI()
    database = tmp_path / "state.db"

    def run_sync(articles, store_id="test-store"):
        connection = sqlite3.connect(database)
        try:
            return sync(articles, connection, client, store_id)
        finally:
            connection.close()

    return run_sync, client


def test_three_runs_with_reopened_database(run):
    run_sync, fake = run
    articles = [article(article_id) for article_id in range(1, 31)]
    first = run_sync(articles)
    second = run_sync(articles)
    articles[0] = article(body="Changed article content.")
    third = run_sync(articles)
    assert first.counts == (30, 0, 0)
    assert second.counts == (0, 0, 30)
    assert third.counts == (0, 1, 29)
    assert len(fake.files.uploads) == 31
    assert (first.files_completed, first.chunks_submitted, first.chunks_estimated) == (30, 30, 30)
    assert (second.files_completed, second.chunks_submitted, second.chunks_estimated) == (0, 0, 0)


def two_part_article():
    for repetitions in range(25, 500, 25):
        candidate = article(body="long paragraph " * repetitions)
        if len(split_article(candidate)) == 2:
            return candidate
    pytest.fail("Expected a two-part article")


def test_index_failure_rolls_back_all_new_parts(run):
    run_sync, fake = run
    vector_files = fake.vector_stores.files
    run_sync([article()])
    changed = two_part_article()
    vector_files.index_failure_at = "file-3"
    failed = run_sync([changed])
    assert failed.failed == 1
    assert ("test-store", "file-1") in vector_files.attached
    assert ("test-store", "file-2") not in vector_files.attached
    assert (failed.articles_processed, failed.files_uploaded, failed.files_indexed) == (1, 2, 1)
    assert ("test-store", "file-3") not in vector_files.attached
    succeeded = run_sync([changed])
    assert succeeded.counts == (0, 1, 0)
    assert len(fake.files.uploads) == 5
    assert set(vector_files.attached) == {("test-store", "file-4"), ("test-store", "file-5")}


def test_rollback_retries_detach_before_reindex(run):
    run_sync, fake = run
    files = fake.vector_stores.files
    run_sync([article()])
    files.index_failure_at = "file-3"
    files.detach_failure.add("file-2")
    assert run_sync([two_part_article()]).failed == 1
    assert run_sync([two_part_article()]).files_uploaded == 0
    files.detach_failure.clear()
    assert run_sync([article()]).skipped == 1
    assert set(files.attached) == {("test-store", "file-1")}


def test_byte_fallback_is_visible(caplog, monkeypatch):
    from backend import chunks
    monkeypatch.setattr(chunks, "_encoding", lambda: None)
    assert chunks.tokenizer_name() == "utf8_bytes"
    assert "increase upload volume" in caplog.text


def test_detach_progress_survives_restart_and_missing_file(run):
    run_sync, fake = run
    vector_files = fake.vector_stores.files
    run_sync([two_part_article()])
    vector_files.detach_failure.add("file-2")
    updated = article()
    assert run_sync([updated]).failed == 1
    assert vector_files.detached == ["file-1", "file-2"]
    vector_files.detach_failure.clear()
    del vector_files.attached["test-store", "file-2"]
    assert run_sync([updated]).counts == (0, 0, 1)
    assert vector_files.detached == ["file-1", "file-2", "file-2"]
    assert len(fake.files.uploads) == 3


def test_absent_article_stays_active_and_stores_are_independent(run):
    run_sync, fake = run
    run_sync([article(), article(2)])
    assert run_sync([article(2)]).counts == (0, 0, 1)
    assert run_sync([article()], store_id="other-store").counts == (1, 0, 0)
    assert set(fake.vector_stores.files.attached) == {
        ("test-store", "file-1"),
        ("test-store", "file-2"),
        ("other-store", "file-3"),
    }


def test_chunks_preserve_markdown_and_respect_token_limit():
    base = article(body="First section.\n")
    header = f"# {base.title}\n\nArticle URL: {base.url}\n\n"
    body = "## First\n\nA short paragraph.\n\n## Second\n\n" + "🦉 tiếng Việt <|endoftext|> " * 250
    parts = split_article(replace(base, markdown=body))
    assert len(parts) > 1
    assert parts[0] == header + "## First\n\nA short paragraph.\n\n"
    assert all(part.startswith(header) for part in parts)
    assert all(token_count(part) <= 700 for part in parts)
    assert "".join(part.removeprefix(header) for part in parts) == body


def test_poll_timeout_resumes_the_existing_attachment(run, monkeypatch):
    run_sync, fake = run
    monkeypatch.setattr("backend.sync.POLL_TIMEOUT", 0)
    article_to_sync = article()
    assert run_sync([article_to_sync]).failed == 1
    assert fake.vector_stores.files.attached == {("test-store", "file-1"): "in_progress"}

    monkeypatch.setattr("backend.sync.POLL_TIMEOUT", 120)
    recovered = run_sync([article_to_sync])
    assert recovered.counts == (1, 0, 0)
    assert recovered.files_completed == 1
    assert recovered.files_uploaded == 0
    assert recovered.chunks_submitted == 0
    assert len(fake.files.uploads) == 1
