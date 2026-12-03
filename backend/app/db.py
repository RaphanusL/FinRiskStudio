"""Local SQLite kernel. Mutating helpers participate in an existing transaction."""
import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from tempfile import mkstemp
from uuid import uuid4

from .config import validate_data_dir


MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


@contextmanager
def atomic(db):
    if db.in_transaction:
        point = "kernel_" + uuid4().hex
        db.execute(f"SAVEPOINT {point}")
        try:
            yield
        except BaseException:
            db.execute(f"ROLLBACK TO {point}")
            raise
        finally:
            db.execute(f"RELEASE {point}")
    else:
        db.execute("BEGIN IMMEDIATE")
        try:
            yield
            db.commit()
        except BaseException:
            db.rollback()
            raise


def _migrate(db):
    files = sorted(MIGRATIONS.glob("[0-9][0-9][0-9][0-9]_*.sql"))
    if not files:
        raise RuntimeError("Migration files missing")
    versions = [int(file.name[:4]) for file in files]
    if versions != list(range(1, len(files) + 1)):
        raise RuntimeError("Migration sequence incomplete")
    with atomic(db):
        present = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
        ).fetchone()
        applied = [row[0] for row in db.execute(
            "SELECT version FROM schema_migrations ORDER BY version"
        )] if present else []
        if applied != versions[:len(applied)]:
            raise RuntimeError("Unsupported schema version")
        for file, version in zip(files[len(applied):], versions[len(applied):]):
            statement = ""
            for line in file.read_text(encoding="utf-8").splitlines(keepends=True):
                statement += line
                if sqlite3.complete_statement(statement):
                    db.execute(statement)
                    statement = ""
            if statement.strip():
                raise RuntimeError(f"Incomplete migration: {file.name}")
            db.execute("INSERT INTO schema_migrations(version) VALUES (?)", (version,))


def _private_path(path):
    raw = Path(path).absolute()
    validate_data_dir(raw.parent)
    resolved = raw.resolve()
    if resolved.parent != raw.parent:
        validate_data_dir(resolved.parent)
    return resolved


def open_db(path=":memory:", *, check_same_thread=True):
    if str(path) != ":memory:":
        path = _private_path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, check_same_thread=check_same_thread)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA recursive_triggers=ON")
        db.execute("PRAGMA journal_mode=WAL")
        _migrate(db)
    except BaseException:
        db.close()
        raise
    return db


def _check_database(db):
    if db.execute("PRAGMA integrity_check").fetchall()[0][0] != "ok":
        raise sqlite3.DatabaseError("Database integrity check failed")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise sqlite3.DatabaseError("Foreign key violation")
    if not db.execute("SELECT 1 FROM schema_migrations WHERE version=1").fetchone():
        raise sqlite3.DatabaseError("Unrecognized archive")
    for (assessment_id,) in db.execute("SELECT id FROM assessments WHERE status='finalized'"):
        if not verify_snapshot(db, assessment_id):
            raise sqlite3.DatabaseError("Assessment snapshot digest mismatch")


def _copy_verified(db, destination):
    if db.in_transaction:
        raise ValueError("Commit or roll back before backup")
    path = _private_path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    if any(Path(str(path) + suffix).exists() for suffix in ("", "-wal", "-shm", "-journal")):
        raise FileExistsError("Database or SQLite sidecars exist at the destination")
    fd, temp_name = mkstemp(prefix=".finrisk-backup-", suffix=".sqlite", dir=path.parent)
    os.close(fd)
    temp = Path(temp_name)
    try:
        copy = sqlite3.connect(temp)
        copy.row_factory = sqlite3.Row
        try:
            db.backup(copy)
            _check_database(copy)
        finally:
            copy.close()
        # Publish only a complete, verified copy. Both primitives refuse an existing target.
        if os.name == "nt":
            temp.rename(path)
        else:
            os.link(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    return path


def hot_backup(db, destination):
    """Write and verify a consistent snapshot of a live committed WAL database."""
    return _copy_verified(db, destination)


def restore_backup(backup_path, isolated_destination):
    """Restore a read-only backup into a new location without replacing any live file."""
    source = _private_path(backup_path)
    db = sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        _check_database(db)
        return _copy_verified(db, isolated_destination)
    finally:
        db.close()


def _snapshot_digest(db, row):
    archive = dict(row)
    for field in ("status", "snapshot_sha256"):
        del archive[field]
    archive["issues"] = []
    for issue in db.execute("SELECT * FROM assessment_issues WHERE assessment_id=? ORDER BY id", (row["id"],)):
        fields = dict(issue)
        classification = ("risk_domain", "liability_bearer", "gate_effect", "owner_role")
        if all(fields.get(name) is None for name in classification):
            # Keep the original signed representation of a pre-classification issue.
            for name in classification:
                fields.pop(name, None)
        archive["issues"].append(fields)
    payload = json.dumps(archive, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def finalize_assessment(db, assessment_id):
    with atomic(db):
        row = db.execute("SELECT * FROM assessments WHERE id=?", (assessment_id,)).fetchone()
        if row is None or row["status"] != "draft" or row["degraded_mode"]:
            raise ValueError("A healthy draft assessment is required")
        digest = _snapshot_digest(db, row)
        db.execute("UPDATE assessments SET status='finalized', snapshot_sha256=? WHERE id=?",
                   (digest, assessment_id))
    return digest


def verify_snapshot(db, assessment_id):
    row = db.execute("SELECT * FROM assessments WHERE id=?", (assessment_id,)).fetchone()
    return bool(row and row["status"] == "finalized" and row["snapshot_sha256"] == _snapshot_digest(db, row))


def revise_assessment(db, previous_id):
    """Branch a new draft and copy the issue contents with fresh issue IDs."""
    with atomic(db):
        if not verify_snapshot(db, previous_id):
            raise ValueError("A verified finalized predecessor is required")
        revision_id = uuid4().hex
        db.execute("""
            INSERT INTO assessments(id, workspace_id, session_id, prev_assessment_id,
                                    assessment_date, snapshot_json)
            SELECT ?, workspace_id, session_id, id, assessment_date, snapshot_json
            FROM assessments WHERE id=?
        """, (revision_id, previous_id))
        db.execute("""
            INSERT INTO assessment_issues(id, workspace_id, assessment_id, entity_id, flow_id,
                control_id, issue_category, statutory_block, severity, evidence_sufficiency, action_priority,
                risk_domain, liability_bearer, gate_effect, owner_role)
            SELECT lower(hex(randomblob(16))), workspace_id, ?, entity_id, flow_id, control_id,
                   issue_category, statutory_block, severity, evidence_sufficiency, action_priority,
                   risk_domain, liability_bearer, gate_effect, owner_role
            FROM assessment_issues WHERE assessment_id=?
        """, (revision_id, previous_id))
    return revision_id
