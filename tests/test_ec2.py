import sqlite3
import tarfile
from contextlib import closing

import pytest

from deploy.ec2.prepare import prepare


def test_ec2_snapshot_and_archive(tmp_path):
    (tmp_path / ".env").write_text("OPENAI_API_KEY=test\nOPENAI_VECTOR_STORE_ID=vs_test\n")
    (tmp_path / "main.py").write_text("print('hello')")
    (tmp_path / "key.pem").write_text("never ship this")
    data = tmp_path / "data"
    data.mkdir()
    with closing(sqlite3.connect(data / "state.db")) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE article_sync(store_id TEXT)")
        db.execute("INSERT INTO article_sync VALUES ('vs_other')")
        db.commit()
        with pytest.raises(SystemExit, match="store ID"):
            prepare(tmp_path)
        db.execute("INSERT INTO article_sync VALUES ('vs_test')")
        db.commit()
        prepare(tmp_path)

    with closing(sqlite3.connect(data / "ec2/state.db")) as snapshot:
        assert snapshot.execute("SELECT COUNT(*) FROM article_sync").fetchone() == (2,)
    with tarfile.open(data / "ec2/app.tar.gz") as archive:
        assert archive.getnames() == ["main.py"]
