import hashlib
import json
import logging
import os
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from threading import Lock
from time import monotonic, sleep

from openai import APIError, OpenAI

from backend.chunks import article_header, split_article
from backend.ingest import Article

POLL_TIMEOUT = 120
POLL_INTERVAL = 1
REQUEST_TIMEOUT = 30
MEMORY_LOCK = Lock()
LOGGER = logging.getLogger(__name__)


@dataclass
class SyncStats:
    articles_processed: int = 0
    added: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0
    files_uploaded: int = 0
    files_indexed: int = 0
    chunks_submitted: int = 0
    chunks_estimated: int = 0

    @property
    def files_completed(self) -> int:
        return self.files_indexed

    @property
    def counts(self) -> tuple[int, int, int]:
        return self.added, self.updated, self.skipped


@dataclass
class ArticleState:
    active_hash: str | None = None
    pending_hash: str | None = None
    active: list[str] = field(default_factory=list)
    pending: dict[str, tuple[str, bool]] = field(default_factory=dict)
    retired: list[str] = field(default_factory=list)


class IndexingError(RuntimeError):
    pass


@contextmanager
def _article_lock(directory: Path | None, store_id: str, article_id: int):
    if directory is None:
        with MEMORY_LOCK:
            yield
        return

    key = hashlib.sha256(json.dumps([store_id, article_id]).encode()).hexdigest()
    with (directory / key).open("a+b") as lockfile:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(lockfile.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lockfile.fileno(), fcntl.LOCK_EX)
        yield
        # Closing the file releases its operating-system lock, even after a crash.


def _save_state(db, key, state: ArticleState) -> None:
    with db:
        db.execute(
            """INSERT INTO article_sync (store_id, article_id, state) VALUES (?, ?, ?)
               ON CONFLICT (store_id, article_id) DO UPDATE SET state = excluded.state""",
            (*key, json.dumps(asdict(state))),
        )


def _detach(files, store_id: str, file_id: str) -> None:
    try:
        result = files.delete(file_id, vector_store_id=store_id)
        if not result.deleted:
            raise IndexingError("Vector store did not confirm detach")
    except APIError as exc:
        if getattr(exc, "status_code", None) != 404:
            raise


def _cleanup(db, key, files, state: ArticleState) -> None:
    while state.retired:
        _detach(files, key[0], state.retired[0])
        state.retired.pop(0)
        _save_state(db, key, state)


def _attach_and_poll(files, store_id, file_id, article, fresh, stats):
    attached = None
    if not fresh:
        try:
            attached = files.retrieve(file_id, vector_store_id=store_id)
        except APIError as exc:
            if getattr(exc, "status_code", None) != 404:
                raise
    if attached is None:
        attached = files.create(
            vector_store_id=store_id,
            file_id=file_id,
            attributes={"article_id": str(article.id), "title": article.title, "url": article.url},
            chunking_strategy={
                "type": "static",
                "static": {"max_chunk_size_tokens": 800, "chunk_overlap_tokens": 0},
            },
        )
        stats.chunks_submitted += 1

    deadline = monotonic() + POLL_TIMEOUT
    while attached.status == "in_progress":
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError("Vector store indexing timed out")
        sleep(min(POLL_INTERVAL, remaining))
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError("Vector store indexing timed out")
        attached = files.retrieve(
            file_id, vector_store_id=store_id, timeout=min(REQUEST_TIMEOUT, remaining)
        )
    return attached.status


def _index_pending(db, key, client, article, parts, state, stats):
    store_id = key[0]
    files = client.vector_stores.files
    for index, part in enumerate(parts):
        slot = str(index)
        file_id, completed = state.pending.get(slot, (None, False))
        if completed:
            continue
        fresh = file_id is None
        if fresh:
            uploaded = client.files.create(
                file=(f"{article.id}-{index + 1}.md", part.encode("utf-8"), "text/markdown"),
                purpose="assistants",
            )
            file_id = uploaded.id
            stats.files_uploaded += 1
            state.pending[slot] = (file_id, False)
            _save_state(db, key, state)

        status = _attach_and_poll(files, store_id, file_id, article, fresh, stats)
        if status != "completed":
            _detach(files, store_id, file_id)
            del state.pending[slot]
            _save_state(db, key, state)
            raise IndexingError(f"Vector store indexing ended in {status}")

        state.pending[slot] = (file_id, True)
        _save_state(db, key, state)
        stats.files_indexed += 1
        stats.chunks_estimated += 1


def _sync_article(db, client, store_id: str, article: Article, stats: SyncStats) -> str:
    key = (store_id, article.id)
    row = db.execute(
        "SELECT state FROM article_sync WHERE store_id = ? AND article_id = ?", key
    ).fetchone()
    state = ArticleState(**json.loads(row[0])) if row else ArticleState()
    files = client.vector_stores.files

    digest = hashlib.sha256((article_header(article) + article.markdown).encode()).hexdigest()
    parts = split_article(article) if state.active_hash != digest else []
    # A different tokenizer or splitter may change part boundaries between runs.
    pending_hash = hashlib.sha256(json.dumps(parts).encode()).hexdigest() if parts else None
    if state.pending_hash != pending_hash and state.pending:
        state.retired.extend(file_id for file_id, _ in state.pending.values())
        state.pending.clear()
        state.pending_hash = None
        _save_state(db, key, state)
    _cleanup(db, key, files, state)
    if state.active_hash == digest:
        return "skipped"

    state.pending_hash = pending_hash
    try:
        _index_pending(db, key, client, article, parts, state, stats)
    except (APIError, IndexingError, ValueError, OSError):
        # Persist rollback before making network calls. A failed detach is
        # retried before indexing on the next run. Single files can resume.
        if len(parts) > 1 and state.pending:
            state.retired.extend(file_id for file_id, _ in state.pending.values())
            state.pending.clear()
            state.pending_hash = None
            _save_state(db, key, state)
            _cleanup(db, key, files, state)
        raise

    outcome = "updated" if state.active_hash else "added"
    state.retired = state.active
    state.active = [file_id for file_id, _ in state.pending.values()]
    state.active_hash = digest
    state.pending.clear()
    state.pending_hash = None
    _save_state(db, key, state)
    _cleanup(db, key, files, state)
    return outcome


def sync(articles: list[Article], db: sqlite3.Connection, client: OpenAI, store_id: str) -> SyncStats:
    with db:
        db.execute(
            """CREATE TABLE IF NOT EXISTS article_sync (
                store_id TEXT NOT NULL,
                article_id INTEGER NOT NULL,
                state TEXT NOT NULL,
                PRIMARY KEY (store_id, article_id)
            )"""
        )
    database_path = db.execute("PRAGMA database_list").fetchone()[2]
    directory = Path(database_path + ".locks") if database_path else None
    if directory is not None:
        directory.mkdir(exist_ok=True)

    client = client.with_options(max_retries=0, timeout=REQUEST_TIMEOUT)
    stats = SyncStats()
    for article in articles:
        stats.articles_processed += 1
        try:
            with _article_lock(directory, store_id, article.id):
                outcome = _sync_article(db, client, store_id, article, stats)
        except (APIError, IndexingError, ValueError, OSError) as exc:
            outcome = "failed"
            LOGGER.warning(
                "%s",
                json.dumps({"article_id": article.id, "error": type(exc).__name__}),
            )
        setattr(stats, outcome, getattr(stats, outcome) + 1)
    return stats
