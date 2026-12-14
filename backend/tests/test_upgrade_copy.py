from contextlib import closing
import sqlite3

import pytest

from backend.app.db import MIGRATIONS, finalize_assessment
from scripts import verify_upgrade_copy as upgrade


def test_v10_wal_only_archive_copy_rehearsal(tmp_path, monkeypatch):
    source = tmp_path / "sample.db"
    with closing(sqlite3.connect(source)) as old:
        old.row_factory = sqlite3.Row
        old.execute("PRAGMA journal_mode=WAL")
        old.execute("PRAGMA wal_autocheckpoint=0")
        for n, migration in enumerate(sorted(MIGRATIONS.glob("*.sql"))[:10], 1):
            old.executescript(migration.read_text(encoding="utf-8"))
            old.execute("INSERT INTO schema_migrations(version) VALUES (?)", (n,))
        old.commit()
        old.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        old.executescript("""
            INSERT INTO workspaces(id,name) VALUES ('w','合成机构');
            INSERT INTO assessments(id,workspace_id,assessment_date) VALUES ('a','w','2026-12-01');
            INSERT INTO workspace_risk_controls(workspace_id,control_capabilities_json)
                VALUES ('w','{"nested":["verified_effective"]}');
        """)
        finalize_assessment(old, "a")
        report = {}
        connect = sqlite3.connect

        def isolated(path, *args, **kwargs):
            assert str(source) not in str(path) and source.as_uri() not in str(path)
            return connect(path, *args, **kwargs)

        monkeypatch.setattr(sqlite3, "connect", isolated)
        upgrade.rehearse(source, report)
        assert "wal" in report["before_sha256"]
        assert report["before_sha256"] == report["copy_sha256"] == report["after_sha256"]
        assert report["from_version"] == upgrade.version(old) == 10
        assert report["restore"] == report["upgrade"]
        assert report["restore"]["snapshots_verified"] == 1
        assert report["restore"]["verified_effective"] == 0
        assert report["temporary_directory_removed"]


def test_refuse_inconsistent_copy_and_no_in_place_upgrade(tmp_path, monkeypatch):
    source = tmp_path / "sample.db"
    source.write_bytes(b"unchanged")
    monkeypatch.setattr(upgrade.shutil, "copyfile", lambda src, dst: dst.write_bytes(b"bad"))
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: pytest.fail("opened an inconsistent copy"))
    report = {}
    with pytest.raises(ValueError, match="副本不一致"):
        upgrade.rehearse(source, report)
    assert report["source_unchanged"] and source.read_bytes() == b"unchanged"


def test_accepts_parent_relative_source_path(tmp_path):
    source = tmp_path / "sample.db"
    with closing(sqlite3.connect(source)) as db:
        for n, migration in enumerate(sorted(MIGRATIONS.glob("*.sql")), 1):
            db.executescript(migration.read_text(encoding="utf-8"))
            db.execute("INSERT INTO schema_migrations(version) VALUES (?)", (n,))
        db.commit()
    nested = tmp_path / "nested"
    nested.mkdir()
    report = {}
    upgrade.rehearse(nested / ".." / "sample.db", report)
    assert report["source_unchanged"] and report["upgrade"]["schema_version"] == 11
