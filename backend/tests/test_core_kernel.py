"""Packet 0 synthetic end-to-end checks for the SQLite and draft-review contracts."""
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier
from time import perf_counter_ns

import pytest

from backend.app.db import (
    MIGRATIONS, finalize_assessment, hot_backup, open_db, restore_backup, revise_assessment, verify_snapshot,
)
from backend.app.impact import scan_control_impacts, scan_spof
from backend.app.proposals import confirm_package, ignore_package, stage_package, start_chat


TABLE_NAMES = set("""
    workspaces entities licenses accounts corridors flows ui_layout_prefs
    evidences facts fact_evidences fact_proposals controls control_links sessions messages
    assessments assessment_issues actions decisions knowledge_items knowledge_fts
    egress_audit_log schema_migrations chat_turns chat_risk_decisions control_tests
    change_events impact_links private_knowledge private_knowledge_fts
    org_profile_snapshots workspace_risk_controls
""".split())


@pytest.fixture
def db():
    with closing(open_db()) as conn:
        yield conn


def obj(ref, kind, **fields):
    return {"ref": "@" + ref, "kind": kind, "fields": fields}


def bundle():
    # Deliberately supply references before their targets.
    return {"objects": [
        obj("planned", "fact", flow_id="@leg", field_name="settlement", value="T+1",
            state_layer="planned", epistemic_status="claimed", evidence_ids=["@memo"]),
        obj("leg", "flow", corridor_id="@route", via_account_id="@acc", flow_kind="fund_flow"),
        obj("acc", "account", name="合成账户", legal_holder_entity_id="@org"),
        obj("route", "corridor", name="合成走廊"),
        obj("org", "entity", name="虚构法人"),
        obj("memo", "evidence", description="虚构方案纪要"),
    ]}


def count(db, table):
    assert table in TABLE_NAMES
    return db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_migration_inventory_and_storage_gate(db, tmp_path):
    catalog = {row[1] for row in db.execute("PRAGMA table_list")
               if row[0] == "main" and row[2] in ("table", "virtual") and not row[1].startswith("sqlite_")}
    assert catalog == TABLE_NAMES
    assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert db.execute("PRAGMA recursive_triggers").fetchone()[0] == 1
    private = tmp_path / "private" / "synth.db"
    with closing(open_db(private)) as first:
        assert first.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    with closing(open_db(private)) as reopened:
        versions = [int(p.name[:4]) for p in sorted(MIGRATIONS.glob("*.sql"))]
        assert [r[0] for r in reopened.execute("SELECT version FROM schema_migrations ORDER BY version")] == versions
    git_dir = tmp_path / "synthetic-git"
    (git_dir / ".git").mkdir(parents=True)
    with pytest.raises(ValueError):
        open_db(git_dir / "blocked.sqlite")
    assert not (git_dir / "blocked.sqlite").exists()


def test_first_chat_then_atomic_package_and_conflict_history(db):
    session, message = start_chat(db, "虚构业务计划次日结算，可以先讨论吗？")
    proposal = stage_package(db, session, bundle(), message)
    formal = ("workspaces", "entities", "accounts", "corridors", "flows", "facts", "evidences")
    assert [count(db, table) for table in formal] == [0] * len(formal)
    assert count(db, "fact_proposals") == 1 and count(db, "messages") == 1
    edited = bundle()
    edited["objects"][4]["fields"]["name"] = "虚构法人甲"
    ids = confirm_package(db, proposal, edited_package=edited)
    assert confirm_package(db, proposal) == ids
    assert [count(db, table) for table in formal] == [1] * len(formal)
    assert db.execute("SELECT name FROM entities").fetchone()[0] == "虚构法人甲"
    assert tuple(db.execute("SELECT corridor_id,via_account_id FROM flows").fetchone()) == (ids["@route"], ids["@acc"])
    assert tuple(db.execute("SELECT fact_id,evidence_id FROM fact_evidences").fetchone()) == (ids["@planned"], ids["@memo"])
    assert db.execute("SELECT legal_holder_entity_id FROM accounts").fetchone()[0] == ids["@org"]
    more = {"objects": [
        obj("observed", "fact", flow_id=ids["@leg"], field_name="settlement", value="5 天",
            state_layer="observed", epistemic_status="claimed"),
        obj("oral", "evidence", description="虚构业务口述"),
        obj("written", "evidence", description="虚构书面协议"),
        *[obj(ref, "fact", corridor_id=ids["@route"], field_name="limit", value=amount,
              conflict_group_id="合成额度分歧", state_layer="observed", epistemic_status="conflicted",
              evidence_ids=[evidence])
          for ref, amount, evidence in [("a", 80000, "@oral"), ("b", 50000, "@written")]],
    ]}
    confirm_package(db, stage_package(db, session, more, message))
    states = {(row[0], json.loads(row[1])) for row in db.execute(
        "SELECT state_layer,value_json FROM facts WHERE field_name='settlement'")}
    assert states == {("planned", "T+1"), ("observed", "5 天")}
    sources = {(json.loads(row[0]), row[1]) for row in db.execute("""
        SELECT f.value_json,e.description FROM facts f JOIN fact_evidences l ON l.fact_id=f.id
        JOIN evidences e ON e.id=l.evidence_id WHERE conflict_group_id='合成额度分歧'
    """)}
    assert sources == {(50000, "虚构书面协议"), (80000, "虚构业务口述")}
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("invalid", ["missing", "wrong_type", "duplicate", "cross_workspace", "verified_text"])
def test_draft_rejects_invalid_references_and_unsupported_verification(db, invalid):
    session, message = start_chat(db, "合成测试")
    pack = bundle()
    if invalid == "missing":
        pack["objects"].pop()
    elif invalid == "wrong_type":
        pack["objects"][1]["fields"]["via_account_id"] = "@org"
    elif invalid == "duplicate":
        pack["objects"][2]["ref"] = "@org"
    elif invalid == "cross_workspace":
        db.execute("INSERT INTO workspaces(id,name) VALUES ('other','虚构乙')")
        db.execute("INSERT INTO accounts(id,workspace_id,name) VALUES ('secret','other','虚构乙账户')")
        pack["objects"][1]["fields"]["via_account_id"] = "secret"
    else:
        pack["objects"].append(obj("ctl", "control", name="虚构抽查", scope_desc="虚构样本",
                                   implementation_status="operational", verification_conclusion="verified_effective_in_scope",
                                   last_verified_at="2026-11-15", evidence_id="@memo"))
    with pytest.raises(ValueError):
        stage_package(db, session, pack, message)
    assert count(db, "fact_proposals") == count(db, "facts") == 0


def test_failed_confirmation_rolls_back_entire_graph_and_can_retry(db):
    session, message = start_chat(db, "合成测试")
    proposal = stage_package(db, session, bundle(), message)
    # Introduce a database failure at the last business write, after all referenced objects exist.
    db.execute("""CREATE TEMP TRIGGER simulate_failure BEFORE INSERT ON facts
                  BEGIN SELECT RAISE(ABORT,'synthetic write failure'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="synthetic write failure"):
        confirm_package(db, proposal)
    assert db.execute("SELECT workspace_id FROM sessions").fetchone()[0] is None
    assert db.execute("SELECT status FROM fact_proposals").fetchone()[0] == "pending"
    assert [count(db, t) for t in ("entities", "accounts", "flows", "corridors", "workspaces", "facts")] == [0] * 6
    db.execute("DROP TRIGGER simulate_failure")
    assert len(confirm_package(db, proposal)) == 6
    with pytest.raises(ValueError):
        confirm_package(db, proposal, edited_package={"objects": []})


def test_concurrent_double_review_is_idempotent(tmp_path):
    path = tmp_path / "concurrency.sqlite"
    with closing(open_db(path)) as conn:
        session, message = start_chat(conn, "虚构并发提交")
        proposal = stage_package(conn, session, bundle(), message)
    ready = Barrier(2)

    def confirm():
        with closing(open_db(path)) as worker:
            ready.wait(timeout=10)
            return confirm_package(worker, proposal)

    with ThreadPoolExecutor(max_workers=2) as workers:
        first, second = (f.result(timeout=20) for f in [workers.submit(confirm), workers.submit(confirm)])
    assert first == second
    with closing(open_db(path)) as check:
        assert count(check, "facts") == count(check, "workspaces") == 1


def test_ignore_degraded_and_wrong_session(db):
    session, _ = start_chat(db, "虚构聊天")
    other, wrong_message = start_chat(db, "虚构另一会话")
    db.execute("""INSERT INTO messages(id,session_id,role,body,degraded_mode,degraded_reason)
                  VALUES ('bad',?,'assistant','虚构未完成输出',1,'timeout')""", (session,))
    for message_id in ("bad", wrong_message):
        with pytest.raises(sqlite3.IntegrityError):
            stage_package(db, session, bundle(), message_id)
    proposal = stage_package(db, other, bundle(), wrong_message)
    ignore_package(db, proposal)
    ignore_package(db, proposal)
    with pytest.raises(ValueError):
        confirm_package(db, proposal)
    assert count(db, "facts") == count(db, "workspaces") == 0


def issues_fixture(db):
    db.execute("INSERT INTO workspaces(id,name) VALUES ('ws','合成机构')")
    db.execute("INSERT INTO entities(id,workspace_id,name) VALUES ('org','ws','虚构甲')")
    db.execute("INSERT INTO assessments(id,workspace_id,assessment_date) VALUES ('v1','ws','2025-10-15')")
    db.executemany("""
        INSERT INTO assessment_issues(id,workspace_id,assessment_id,entity_id,issue_category,
            statutory_block,severity,evidence_sufficiency,action_priority,risk_domain,liability_bearer,
            gate_effect,owner_role)
        VALUES (?,'ws','v1','org','synthetic',?,'high','pending','urgent','aml_sanctions_tbml',
                'our_licensed_entity',?,'mlro_compliance')
    """, [("block", 1, "hard_block"), ("ordinary", 0, "verify_before_launch")])


def test_finalized_freezes_children_and_new_revision(db):
    issues_fixture(db)
    finalize_assessment(db, "v1")
    assert verify_snapshot(db, "v1")
    revision = revise_assessment(db, "v1")
    assert db.execute("SELECT prev_assessment_id FROM assessments WHERE id=?", (revision,)).fetchone()[0] == "v1"
    db.execute("UPDATE assessment_issues SET severity='review' WHERE assessment_id=?", (revision,))
    db.execute("UPDATE assessments SET snapshot_json='{\"change\":1}' WHERE id=?", (revision,))
    assert verify_snapshot(db, "v1")
    attempts = [
        ("UPDATE assessments SET status='draft' WHERE id='v1'", ()),
        ("DELETE FROM assessments WHERE id='v1'", ()),
        ("UPDATE assessment_issues SET statutory_block=0 WHERE id='block'", ()),
        ("DELETE FROM assessment_issues WHERE id='block'", ()),
        ("UPDATE assessment_issues SET assessment_id=? WHERE id='block'", (revision,)),
        ("UPDATE assessment_issues SET assessment_id='v1' WHERE assessment_id=?", (revision,)),
        ("""INSERT INTO assessment_issues(id,workspace_id,assessment_id,entity_id,issue_category,
             statutory_block,severity,evidence_sufficiency,action_priority)
             VALUES ('extra','ws','v1','org','new',0,'low','ok','normal')""", ()),
        ("INSERT OR REPLACE INTO assessments(id,workspace_id,assessment_date) VALUES ('v1','ws','2025-01-01')", ()),
    ]
    for sql, args in attempts:
        with pytest.raises(sqlite3.IntegrityError, match="finalized"):
            db.execute(sql, args)
    db.execute("UPDATE assessments SET degraded_mode=1 WHERE id=?", (revision,))
    with pytest.raises(ValueError):
        finalize_assessment(db, revision)
    assert verify_snapshot(db, "v1")


@pytest.mark.parametrize("waiver", ["accept_lawful_residual_risk", "approve_internal_policy_exception"])
def test_statutory_waivers_insert_update_and_reverse(db, waiver):
    issues_fixture(db)
    ins = "INSERT INTO decisions(id,workspace_id,issue_id,decision_kind,rationale) VALUES (?,'ws',?,?,'合成理由')"
    with pytest.raises(sqlite3.IntegrityError, match="statutory"):
        db.execute(ins, ("bad", "block", waiver))
    db.execute(ins, ("policy", "ordinary", waiver))
    db.execute(ins, ("decline", "block", "defer_or_reject_business"))
    for sql, args in [
        ("UPDATE decisions SET issue_id='block' WHERE id='policy'", ()),
        ("UPDATE decisions SET decision_kind=? WHERE id='decline'", (waiver,)),
        ("UPDATE assessment_issues SET statutory_block=1 WHERE id='ordinary'", ()),
    ]:
        with pytest.raises(sqlite3.IntegrityError, match="statutory"):
            db.execute(sql, args)
    for i, kind in enumerate(("correct_ai_error", "reassess_with_new_facts")):
        db.execute(ins, (str(i), "block", kind))


def impact_fixture(db):
    db.execute("INSERT INTO workspaces(id,name) VALUES ('ws','合成机构')")
    db.executemany("INSERT INTO entities(id,workspace_id,name) VALUES (?,'ws',?)",
                   [(v, "虚构" + v) for v in ("甲行", "乙行", "共同代理行", "独立代理行")])
    db.executemany("""INSERT INTO accounts(id,workspace_id,name,issuer_entity_id,upstream_correspondent_entity_id)
                    VALUES (?,'ws','虚构账户',?,?)""",
                   [("a", "甲行", "共同代理行"), ("b", "乙行", "共同代理行"),
                    ("d", "乙行", "独立代理行"), ("e", "乙行", None)])
    db.executemany("INSERT INTO corridors(id,workspace_id,name) VALUES (?,'ws','虚构业务')", [(r,) for r in "ABCDE"])
    db.executemany("""INSERT INTO flows(id,workspace_id,corridor_id,flow_kind,via_account_id)
                    VALUES (?,'ws',?,'fund_flow',?)""", [(r.lower(), r, r.lower() if r != "C" else None) for r in "ABCDE"])


def test_shared_correspondent_direct_indirect_and_unknown(db):
    impact_fixture(db)
    result = {r["corridor_id"]: (r["impact"], r["reason"]) for r in scan_spof(db, "ws", "共同代理行")}
    assert result == {"A": ("indirect", "upstream_correspondent_entity_id"),
                      "B": ("indirect", "upstream_correspondent_entity_id"),
                      "C": ("needs_verification", "missing_via_account"),
                      "E": ("needs_verification", "missing_upstream_correspondent")}
    direct = [r["corridor_id"] for r in scan_spof(db, "ws", "甲行") if r["impact"] == "direct"]
    assert direct == ["A"]


def test_expired_control_reaches_only_linked_business(db):
    impact_fixture(db)
    db.execute("INSERT INTO evidences(id,workspace_id,description,status) VALUES ('proof','ws','虚构抽查','verified')")
    db.executemany("""
        INSERT INTO controls(id,workspace_id,name,scope_desc,implementation_status,verification_conclusion,
                             evidence_id,last_verified_at,review_due_date)
        VALUES (?,'ws','虚构控制','合成抽样','operational','verified_effective_in_scope',
                'proof','2026-01-01','2026-07-01')
    """, [("shared",), ("via_entity",)])
    db.executemany("INSERT INTO control_links VALUES ('ws','shared',?,NULL)", [("A",), ("B",)])
    db.execute("INSERT INTO control_links VALUES ('ws','via_entity',NULL,'共同代理行')")
    assert scan_control_impacts(db, "ws", "2026-07-01") == []
    expected = {(control, corridor) for control in ("shared", "via_entity") for corridor in ("A", "B")}
    due = scan_control_impacts(db, "ws", "2026-07-02", evidence_id="proof")
    assert {(r["control_id"], r["corridor_id"]) for r in due} == expected
    db.execute("UPDATE evidences SET status='expired' WHERE id='proof'")
    expired = scan_control_impacts(db, "ws", "2026-06-30", evidence_id="proof")
    assert {(r["control_id"], r["corridor_id"]) for r in expired} == expected
    assert {r["conclusion"] for r in expired} == {"evidence_expired"}
    assert {tuple(r) for r in db.execute("SELECT implementation_status,verification_conclusion FROM controls")} == {
        ("operational", "evidence_expired")}


def dump_rows(db):
    return {table: sorted([tuple(r) for r in db.execute(f"SELECT * FROM {table}")], key=repr)
            for table in sorted(TABLE_NAMES)}


def test_wal_hot_backup_damage_and_isolated_recovery(tmp_path):
    live = tmp_path / "live" / "synthetic.db"
    backup = tmp_path / "backups" / "snapshot.sqlite"
    recovered = tmp_path / "recovery" / "recovered.sqlite"
    with closing(open_db(live)) as writer, closing(open_db(live)) as reader:
        reader.execute("BEGIN")
        assert count(reader, "facts") == 0
        session, msg = start_chat(writer, "虚构热备测试")
        confirm_package(writer, stage_package(writer, session, bundle(), msg))
        issues_fixture(writer)
        finalize_assessment(writer, "v1")
        writer.execute("""INSERT INTO knowledge_items(id,jurisdiction,legal_status,original_verified_date,payload_json)
                          VALUES ('synthetic','ZZ','effective','2026-11-30','{}')""")
        writer.execute("INSERT INTO knowledge_fts(id, core_rule) VALUES ('synthetic','虚构 构词')")
        writer.commit()
        assert count(reader, "facts") == 0 and count(writer, "facts") == 1
        before = dump_rows(writer)
        assert hot_backup(writer, backup) == backup
        with pytest.raises(FileExistsError):
            hot_backup(writer, backup)
    broken = b"SYNTHETIC CORRUPTION" * 256
    live.write_bytes(broken)
    with pytest.raises(sqlite3.DatabaseError):
        open_db(live)
    restore_backup(backup, recovered)
    assert live.read_bytes() == broken
    with closing(open_db(recovered)) as check:
        assert dump_rows(check) == before
        assert verify_snapshot(check, "v1")
        assert check.execute("SELECT id FROM knowledge_fts WHERE knowledge_fts MATCH '虚构'").fetchone()[0] == "synthetic"
    with pytest.raises(FileExistsError):
        restore_backup(backup, recovered)
    assert list(recovered.parent.glob(".finrisk-backup-*")) == []
    bad_backup = tmp_path / "damaged-backup.sqlite"
    bad_backup.write_bytes(broken)
    rejected = tmp_path / "recovery" / "invalid.sqlite"
    with pytest.raises(sqlite3.DatabaseError):
        restore_backup(bad_backup, rejected)
    assert not rejected.exists()


def test_two_character_fts_and_historical_filter(db):
    from backend.app.knowledge import load_pack, retrieve

    load_pack(db)
    times = []
    results = {}
    for query in ("退税", "对敲", "裸钻"):
        started = perf_counter_ns()
        rows = retrieve(db, query, assessment_date="2026-12-02", expand=False)
        times.append((perf_counter_ns() - started) / 1_000_000)
        assert rows, query
        results[query] = rows
    historical = retrieve(db, "退税", assessment_date="2025-10-15", expand=False)
    assert historical
    assert all(not row.get("effective_from") or row["effective_from"] <= "2025-10-15" for row in historical)
    upcoming = {row["id"] for row in results["退税"] if row.get("effective_from") == "2026-01-01"}
    assert upcoming and not upcoming.intersection(row["id"] for row in historical)
    print("FTS5 hit 3/3. Query times in ms:", [round(t, 3) for t in times])
    assert max(times) < 20
