import json
from unittest.mock import Mock

import pytest

import main as job
from backend.ingest import Article
from backend.sync import SyncStats


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(job, "load_dotenv", lambda: None)
    monkeypatch.setenv("STATE_DB", "volume/state.db")
    monkeypatch.setenv("OPENAI_API_KEY", "private-example")
    monkeypatch.setenv("OPENAI_VECTOR_STORE_ID", "vs_test")
    monkeypatch.setenv("ARTICLE_LIMIT", "30")
    monkeypatch.setattr(job, "OpenAI", Mock())
    articles = [Article(n, "Guide", f"https://support.optisigns.com/{n}", "Instructions")
                for n in range(30)]
    monkeypatch.setattr(job, "fetch_articles", Mock(return_value=articles))
    monkeypatch.setattr(job, "sync", Mock(return_value=SyncStats(added=30)))
    return articles


def test_job_summary(env, capsys):
    assert job.main() == 0
    assert json.loads(capsys.readouterr().out)["added"] == 30
    job.sync.assert_called_once()


def test_no_upload_if_partial_or_offline(env, capsys):
    env.pop()
    assert job.main() == 1
    job.fetch_articles.side_effect = ConnectionError("private-example")
    assert job.main() == 1
    job.sync.assert_not_called()
    assert "private-example" not in capsys.readouterr().out


def test_index_failure(env, capsys):
    job.sync.return_value = SyncStats(added=29, failed=1)
    assert job.main() == 1
    assert json.loads(capsys.readouterr().out)["failed"] == 1


def test_store_reuse(env, monkeypatch):
    monkeypatch.delenv("OPENAI_VECTOR_STORE_ID")
    create = job.OpenAI.return_value.vector_stores.create
    create.return_value.id = "vs_new"
    assert job.main() == job.main() == 0
    create.assert_called_once()
    assert job.sync.call_args.args[-1] == "vs_new"
