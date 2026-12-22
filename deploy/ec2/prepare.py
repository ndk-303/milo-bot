"""Build a code-only archive and a separate, consistent SQLite snapshot."""
import sqlite3
import tarfile
from contextlib import closing
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]


def prepare(root: Path = ROOT) -> None:
    env = dotenv_values(root / ".env")
    store = env.get("OPENAI_VECTOR_STORE_ID")
    if not store or not env.get("OPENAI_API_KEY"):
        raise SystemExit("Set OPENAI_API_KEY and OPENAI_VECTOR_STORE_ID in .env first")
    source = (root / (env.get("STATE_DB") or "data/state.db")).resolve()
    target = root / "data/ec2"
    target.mkdir(parents=True, exist_ok=True)
    snapshot = target / "state.db"
    if source == snapshot.resolve():
        raise SystemExit("The snapshot must be separate from the live database")
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
        with closing(sqlite3.connect(snapshot)) as backup:
            db.backup(backup)
            count = backup.execute(
                "SELECT count(*) FROM article_sync WHERE store_id=?", (store,)
            ).fetchone()[0]
            if not count or backup.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise SystemExit("Check SQLite integrity and the configured store ID")
    patterns = (
        "Dockerfile", ".dockerignore", "main.py", "requirements.txt",
        "backend/*.py", "backend/prompt.txt", "frontend/index.html",
        "frontend/assets/*.css", "frontend/assets/*.js", "frontend/assets/*.svg",
        "deploy/ec2/install.sh", "deploy/ec2/*.service", "deploy/ec2/*.timer",
    )
    with tarfile.open(target / "app.tar.gz", "w:gz") as archive:
        for pattern in patterns:
            for path in sorted(root.glob(pattern)):
                if path.is_file() and not path.is_symlink():
                    archive.add(path, arcname=path.relative_to(root).as_posix())
    print(f"Prepared data/ec2/app.tar.gz and separate data/ec2/state.db ({count} articles)")


if __name__ == "__main__":
    prepare()
