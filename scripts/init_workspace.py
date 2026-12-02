"""Initialize the private SQLite kernel from the pinned pack, without network or model credentials."""
import os
from pathlib import Path
import sys
from contextlib import closing

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.config import DEFAULT_DATA, validate_data_dir
from backend.app.db import open_db
from backend.app.knowledge import load_pack


def initialize():
    path = validate_data_dir(os.environ.get("FINRISK_DATA_DIR", DEFAULT_DATA))
    with closing(open_db(path / "finrisk.db")) as db:
        load_pack(db)
        rows = db.execute("SELECT count(*) FROM knowledge_items WHERE source_tier='public_core'").fetchone()[0]
        print(f"PASS private workspace {path} | {rows} public records | "
              f"WAL={db.execute('PRAGMA journal_mode').fetchone()[0]} FK={db.execute('PRAGMA foreign_keys').fetchone()[0]}")


if __name__ == "__main__":
    try:
        initialize()
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
