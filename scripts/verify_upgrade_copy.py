"""Offline schema rehearsal. Only byte reads are permitted on the source DB and WAL."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.config import DEFAULT_DATA, validate_data_dir
from backend.app.db import hot_backup, open_db, restore_backup, verify_snapshot


def fingerprint(path):
    result = {}
    for key, target in (("db", path), ("wal", Path(str(path) + "-wal"))):
        if target.is_symlink():
            raise ValueError("拒绝跟随源文件链接")
        if key == "wal" and not target.exists():
            continue
        with target.open("rb") as stream:
            result[key] = hashlib.file_digest(stream, "sha256").hexdigest()
    return result


def version(db):
    return db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0]


def check(db):
    schema = version(db)
    if schema != 11 or [r[0] for r in db.execute("PRAGMA integrity_check")] != ["ok"]:
        raise ValueError("版本或数据库完整性检查未通过")
    if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise ValueError("存在外键错误")
    signed = 0
    for (aid,) in db.execute("SELECT id FROM assessments WHERE status='finalized'"):
        if not verify_snapshot(db, aid):
            raise ValueError("定稿摘要校验未通过")
        signed += 1
    if db.execute("""SELECT 1 FROM workspace_risk_controls,
            json_tree(control_capabilities_json) WHERE atom='verified_effective' LIMIT 1""").fetchone():
        raise ValueError("仍有已废止的自报状态")
    return dict(schema_version=schema, integrity_check="ok", foreign_key_errors=0,
                finalized=signed, snapshots_verified=signed, verified_effective=0)


def rehearse(source, report):
    source = Path(os.path.abspath(source))
    if source.suffix.lower() != ".db" or validate_data_dir(source.parent) != source.parent or source.is_symlink():
        raise ValueError("仅接受独立的数据库主文件，拒绝链接或重定向")
    before = report["before_sha256"] = fingerprint(source)
    try:
        if Path(str(source) + "-journal").exists():
            raise ValueError("发现回滚日志，不能仅凭主文件和 WAL 验证")
        temp = Path(tempfile.gettempdir()).resolve()
        if any(root == temp or root in temp.parents for root in (DEFAULT_DATA.resolve(), source.parent)):
            raise ValueError("系统临时目录与源目录重叠")
        with tempfile.TemporaryDirectory(prefix="finrisk-upgrade-", dir=temp) as folder:
            root = validate_data_dir(folder)
            target = root / "copy.db"
            # Copy only bytes, never source permissions or shared-memory locks.
            shutil.copyfile(source, target)
            if "wal" in before:
                shutil.copyfile(str(source) + "-wal", str(target) + "-wal")
            copied = report["copy_sha256"] = fingerprint(target)
            if copied != before or fingerprint(source) != before:
                raise ValueError("复制期间源库发生变化或副本不一致")
            if target.resolve().parent != root or target.samefile(source):
                raise ValueError("禁止原地打开源库")
            # SQLite rebuilds the WAL index in the private directory only.
            with closing(sqlite3.connect(target.as_uri() + "?mode=rw", uri=True)) as db:
                report["from_version"] = version(db)
            with closing(open_db(target)) as db:
                report["upgrade"] = check(db)
                backup = hot_backup(db, root / "backup.db")
            restored = restore_backup(backup, root / "restored.db")
            with closing(sqlite3.connect(restored.as_uri() + "?mode=ro", uri=True)) as db:
                db.row_factory = sqlite3.Row
                report["restore"] = check(db)
            if report["restore"] != report["upgrade"]:
                raise ValueError("备份还原核验不一致")
            report["hot_backup_restore"] = "ok"
        report["temporary_directory_removed"] = not root.exists()
    finally:
        after = report["after_sha256"] = fingerprint(source)
        report["source_unchanged"] = after == before
        if after != before:
            raise ValueError("演练前后主文件或 WAL 发生变化，结果无效")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="源 .db 文件，若有同名 WAL 一并只读复制")
    report = {"status": "failed"}
    try:
        rehearse(parser.parse_args().source, report)
        report["status"] = "passed"
    except (OSError, sqlite3.Error, ValueError) as exc:
        report["error"] = str(exc)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
