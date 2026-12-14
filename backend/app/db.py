"""Local SQLite kernel. Mutating helpers participate in an existing transaction."""
import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone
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
            if version == 10:
                _backfill_v10(db)
            if version == 11:
                _backfill_v11(db)


def normalize_capabilities(value):
    if isinstance(value, dict):
        return {key: normalize_capabilities(item) for key, item in value.items()}
    if isinstance(value, list):
        return [normalize_capabilities(item) for item in value]
    return "live_unverified" if value == "verified_effective" else value


def _backfill_v11(db):
    for wid, raw in db.execute("SELECT workspace_id,control_capabilities_json FROM workspace_risk_controls").fetchall():
        before = json.loads(raw)
        after = normalize_capabilities(before)
        if after != before:
            db.execute("UPDATE workspace_risk_controls SET control_capabilities_json=? WHERE workspace_id=?",
                       (json.dumps(after, ensure_ascii=False), wid))


def _backfill_v10(db):
    """Smoothly upgrade legacy workspaces with existing profile rows and unbound sessions."""
    today = date.today().isoformat()
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    workspaces = db.execute(
        "SELECT id, unlicensed_elsewhere_declared, active_snapshot_id FROM workspaces ORDER BY rowid"
    ).fetchall()
    for ws in workspaces:
        wid = ws["id"]
        if ws["active_snapshot_id"]:
            continue
        entities = [
            dict(r)
            for r in db.execute(
                "SELECT * FROM entities WHERE workspace_id=? ORDER BY rowid", (wid,)
            )
        ]
        licenses = [
            dict(r)
            for r in db.execute(
                "SELECT * FROM licenses WHERE workspace_id=? ORDER BY rowid", (wid,)
            )
        ]
        accounts = [
            dict(r)
            for r in db.execute(
                "SELECT * FROM accounts WHERE workspace_id=? ORDER BY rowid", (wid,)
            )
        ]
        if not (entities or licenses or accounts):
            continue
        snapshot_payload = {
            "entities": entities,
            "licenses": licenses,
            "accounts": accounts,
            "unlicensed_elsewhere_declared": bool(ws["unlicensed_elsewhere_declared"]),
        }
        snap_json = json.dumps(snapshot_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        snap_sha = hashlib.sha256(snap_json.encode()).hexdigest()
        snap_id = uuid4().hex
        label = f"{today} 生效版"
        diff_json = json.dumps({"summary": "存量档案迁移初始化", "diffs": []}, ensure_ascii=False)
        db.execute(
            """INSERT INTO org_profile_snapshots(
                snapshot_id, workspace_id, revision_no, effective_date, display_label,
                snapshot_json, snapshot_sha256, diff_json, change_basis, created_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (snap_id, wid, 1, today, label, snap_json, snap_sha, diff_json, "存量档案迁移初始化", created_at),
        )
        db.execute(
            "UPDATE workspaces SET active_snapshot_id=?, onboarding_completed=1 WHERE id=?",
            (snap_id, wid),
        )
    default_ws = db.execute("SELECT id FROM workspaces WHERE is_default=1 LIMIT 1").fetchone()
    if default_ws:
        db.execute(
            "UPDATE sessions SET workspace_id=? WHERE workspace_id IS NULL",
            (default_ws["id"],),
        )


def _private_path(path):
    raw = Path(path).absolute()
    validate_data_dir(raw.parent)
    resolved = raw.resolve()
    if resolved.parent != raw.parent:
        validate_data_dir(resolved.parent)
    return resolved


class StudioConnection(sqlite3.Connection):
    _authorizer = None

    def set_authorizer(self, callback):
        super().set_authorizer(callback)
        self._authorizer = callback

    @contextmanager
    def merchant_projection(self):
        previous = self._authorizer

        def authorize(operation, table, column, schema, trigger):
            # SQLite reads the workspace key when inserting the disclosure audit record.
            if operation == sqlite3.SQLITE_READ and table not in {"assessments", "workspaces"}:
                return sqlite3.SQLITE_DENY
            if previous is not None:
                return previous(operation, table, column, schema, trigger)
            return sqlite3.SQLITE_OK

        # Installing the callback also invalidates previously prepared statements.
        self.set_authorizer(authorize)
        try:
            yield
        finally:
            self.set_authorizer(previous)


def open_db(path=":memory:", *, check_same_thread=True):
    if str(path) != ":memory:":
        path = _private_path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, check_same_thread=check_same_thread, factory=StudioConnection)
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


def snapshot_data(raw):
    value = json.loads(raw)
    return value if isinstance(value, dict) else {"legacy_snapshot": value}


def _snapshot_digest(db, row):
    archive = dict(row)
    for field in ("status", "snapshot_sha256", "profile_updated_since_finalized"):
        archive.pop(field, None)
    if archive.get("corridor_id") is None:
        archive.pop("corridor_id", None)
    v10_meta = ("profile_snapshot_id", "profile_snapshot_label", "contains_policy_waiver")
    if (
        archive.get("profile_snapshot_id") is None
        and archive.get("profile_snapshot_label") is None
        and not archive.get("contains_policy_waiver")
    ):
        for name in v10_meta:
            archive.pop(name, None)
    archive["issues"] = []
    for issue in db.execute("SELECT * FROM assessment_issues WHERE assessment_id=? ORDER BY id", (row["id"],)):
        fields = dict(issue)
        if fields.get("summary") is None:
            fields.pop("summary", None)
        classification = ("risk_domain", "liability_bearer", "gate_effect", "owner_role")
        if all(fields.get(name) is None for name in classification):
            # Keep the original signed representation of a pre-classification issue.
            for name in classification:
                fields.pop(name, None)
        archive["issues"].append(fields)
    payload = json.dumps(archive, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def _freeze_archive(db, row):
    from .impact import business_entities, business_paths

    wid = row["workspace_id"]
    paths = business_paths(db, wid)
    path = paths.get(row["corridor_id"])
    entity_ids = business_entities(path) if path else set()
    issues = db.execute("SELECT entity_id,flow_id FROM assessment_issues WHERE assessment_id=?",
                        (row["id"],)).fetchall()
    entity_ids.update(issue["entity_id"] for issue in issues)
    flow_ids = {issue["flow_id"] for issue in issues if issue["flow_id"]}
    issue_flows = []
    for other in paths.values():
        if other is path:
            continue
        flows = [flow for flow in other["flows"] if flow["id"] in flow_ids]
        if flows:
            issue_flows.extend(flows)
            entity_ids.update(business_entities(dict(other, flows=flows)))
    entities = {}
    for r in db.execute("""
        SELECT id,name,jurisdiction,entity_role FROM entities WHERE workspace_id=?
    """, (wid,)):
        if r["id"] in entity_ids:
            entities[r["id"]] = {key: r[key] for key in ("name", "jurisdiction", "entity_role")}
    controls = [dict(r) for r in db.execute("""
        SELECT id,name,scope_desc,implementation_status,verification_conclusion,
               last_verified_at,review_due_date,evidence_id
        FROM controls WHERE workspace_id=? ORDER BY id
    """, (wid,))]
    return {
        "workspace_name": db.execute("SELECT name FROM workspaces WHERE id=?", (wid,)).fetchone()[0],
        "entities": entities,
        "corridor": path,
        "issue_flows": issue_flows,
        "controls": controls,
        "finalized_at": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
    }


def finalize_assessment(db, assessment_id):
    with atomic(db):
        row = db.execute("SELECT * FROM assessments WHERE id=?", (assessment_id,)).fetchone()
        if row is None or row["status"] != "draft" or row["degraded_mode"]:
            raise ValueError("A healthy draft assessment is required")
        if "contains_policy_waiver" in row.keys() and row["contains_policy_waiver"]:
            decision_kinds = [
                r[0]
                for r in db.execute(
                    """SELECT d.decision_kind FROM decisions d
                    JOIN assessment_issues i ON d.issue_id=i.id
                    WHERE i.assessment_id=?""",
                    (assessment_id,),
                )
            ]
            if "accept_lawful_residual_risk" in decision_kinds or not any(
                k in ("approve_internal_policy_exception", "defer_or_reject_business")
                for k in decision_kinds
            ):
                raise ValueError("policy waiver requires exception decision")
        if db.execute("SELECT 1 FROM schema_migrations WHERE version=5").fetchone():
            snapshot = snapshot_data(row["snapshot_json"])
            snapshot["formal_decisions"] = [dict(d) for d in db.execute("""
                SELECT d.* FROM decisions d JOIN assessment_issues i ON d.issue_id=i.id
                WHERE i.assessment_id=? ORDER BY d.rowid""", (assessment_id,))]
            if "corridor_id" in row.keys():
                snapshot["frozen_archive"] = _freeze_archive(db, row)
            db.execute("UPDATE assessments SET snapshot_json=? WHERE id=?",
                       (json.dumps(snapshot, ensure_ascii=False), assessment_id))
            row = db.execute("SELECT * FROM assessments WHERE id=?", (assessment_id,)).fetchone()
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
        version = db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0]
        copied = "workspace_id,session_id,assessment_date,snapshot_json"
        if version >= 10:
            copied += ",profile_snapshot_id,profile_snapshot_label,contains_policy_waiver"
        if version >= 11:
            copied += ",corridor_id"
        db.execute(f"""INSERT INTO assessments(id,prev_assessment_id,{copied})
                       SELECT ?,id,{copied} FROM assessments WHERE id=?""", (revision_id, previous_id))
        before = db.execute("SELECT snapshot_json FROM assessments WHERE id=?", (previous_id,)).fetchone()
        snapshot = snapshot_data(before[0])
        origins = snapshot.get("issue_origins", {})
        candidates = snapshot.get("candidate_decisions", {})
        snapshot.update(issue_origins={}, candidate_decisions={})
        for issue in db.execute("SELECT * FROM assessment_issues WHERE assessment_id=?", (previous_id,)):
            fields = dict(issue)
            original_id = fields["id"]
            new_id = uuid4().hex
            fields.update(id=new_id, assessment_id=revision_id)
            db.execute("INSERT INTO assessment_issues (" + ",".join(fields) + ") VALUES (" +
                       ",".join("?" for _ in fields) + ")", tuple(fields.values()))
            snapshot["issue_origins"][new_id] = origins.get(original_id, original_id)
            if original_id in candidates:
                snapshot["candidate_decisions"][new_id] = candidates[original_id]
            db.execute("""INSERT INTO decisions(id,workspace_id,issue_id,decision_kind,rationale,recorded_at)
                SELECT lower(hex(randomblob(16))),workspace_id,?,decision_kind,rationale,recorded_at
                FROM decisions WHERE issue_id=?""", (new_id, original_id))
        snapshot.pop("formal_decisions", None)
        snapshot.pop("frozen_archive", None)
        db.execute("UPDATE assessments SET snapshot_json=? WHERE id=?",
                   (json.dumps(snapshot, ensure_ascii=False), revision_id))
    return revision_id
