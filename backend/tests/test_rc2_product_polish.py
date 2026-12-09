"""Tests for RC2 product polish: session management, default workspace, and runtime identity."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
import pytest

from backend.app.db import MIGRATIONS, atomic, open_db
from backend.app.model_settings import ModelStore
from backend.app.studio import create_app

ROOT = Path(__file__).resolve().parents[2]


def _make_client(tmp_path):
    store = ModelStore(tmp_path)
    app = create_app(tmp_path / "rc2.db", store)
    return app


def _seed_turn(db, sid, tid, aid, *, commercial_issue=False):
    review = {
        "assessment_issues": [
            {
                "summary": "合成商业风险议题",
                "risk_domain": "credit_sla_and_loss",
                "liability_bearer": "our_licensed_entity",
                "gate_effect": "commercial_mitigation",
                "owner_role": "credit_risk",
            }
        ]
        if commercial_issue
        else [],
        "client_advisories": [],
        "review_notes": [],
        "deep_verified": True,
    }
    db.executemany(
        "INSERT INTO messages(id,session_id,role,body) VALUES(?,?,?,?)",
        [(tid, sid, "user", "合成问题"), (aid, sid, "assistant", "合成答复")],
    )
    db.execute(
        "INSERT INTO chat_turns(id,session_id,answer_id,state,review_json,disclosure) VALUES(?,?,?,'complete',?,'local_only')",
        (tid, sid, aid, json.dumps(review, ensure_ascii=False)),
    )


def test_session_rename_validation_and_persistence(tmp_path):
    app = _make_client(tmp_path)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        wid = client.post("/api/workspaces", json={"name": "机构甲工作区"}).json()["id"]
        sid = client.post("/api/sessions", json={"title": "初始标题", "workspace_id": wid}).json()["id"]

        ok = client.patch(f"/api/sessions/{sid}", json={"title": "  新整理标题  "})
        assert ok.status_code == 200
        assert ok.json() == {"id": sid, "title": "新整理标题"}
        assert client.get(f"/api/sessions/{sid}").json()["session"]["title"] == "新整理标题"
        assert client.get("/api/sessions").status_code == 422
        assert client.get(f"/api/sessions?workspace_id={wid}").json()[0]["title"] == "新整理标题"

        # Blank / whitespace-only title rejected
        assert client.patch(f"/api/sessions/{sid}", json={"title": ""}).status_code == 422
        assert client.patch(f"/api/sessions/{sid}", json={"title": "   \t\n "}).status_code == 422

        # Title over 80 chars rejected; exact 80 chars accepted
        assert client.patch(f"/api/sessions/{sid}", json={"title": "测" * 81}).status_code == 422
        exact = client.patch(f"/api/sessions/{sid}", json={"title": "测" * 80})
        assert exact.status_code == 200 and exact.json()["title"] == "测" * 80

        # Non-existent session returns 404
        assert client.patch("/api/sessions/missing-id", json={"title": "合法标题"}).status_code == 404


def test_session_delete_cleans_plain_session_transactional(tmp_path):
    app = _make_client(tmp_path)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        sid = client.post("/api/sessions", json={"title": "待删除普通会话"}).json()["id"]
        db = app.state.db
        with atomic(db):
            _seed_turn(db, sid, "t1", "a1", commercial_issue=True)
            _seed_turn(db, sid, "t2", "a2", commercial_issue=False)
            db.execute(
                "INSERT INTO chat_risk_decisions(turn_id,issue_index,rationale) VALUES('t1',0,'合成商业核准')"
            )
            pkg = json.dumps({"objects": [{"ref": "@e", "kind": "entity", "fields": {"name": "合成主体"}}]}, ensure_ascii=False)
            db.execute(
                "INSERT INTO fact_proposals(id,session_id,source_message_id,package_json,status) VALUES('p1',?,'t1',?,'pending')",
                (sid, pkg),
            )
            db.execute(
                "INSERT INTO fact_proposals(id,session_id,source_message_id,package_json,status) VALUES('p2',?,'t2',?,'ignored')",
                (sid, pkg),
            )

        resp = client.delete(f"/api/sessions/{sid}")
        assert resp.status_code == 200
        assert resp.json() == {"deleted": True, "id": sid}
        assert client.get(f"/api/sessions/{sid}").status_code == 404
        assert db.execute("SELECT count(*) FROM sessions WHERE id=?", (sid,)).fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM messages WHERE session_id=?", (sid,)).fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM chat_turns WHERE session_id=?", (sid,)).fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM chat_risk_decisions WHERE turn_id='t1'").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM fact_proposals WHERE session_id=?", (sid,)).fetchone()[0] == 0
        assert db.execute("PRAGMA foreign_key_check").fetchone() is None
        assert client.delete(f"/api/sessions/{sid}").status_code == 404


def test_session_delete_rejects_assessment_and_confirmed_proposal_with_409(tmp_path):
    app = _make_client(tmp_path)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        wid = client.post("/api/workspaces", json={"name": "合成持牌主体"}).json()["id"]
        sid_assess = client.post(
            "/api/sessions", json={"title": "已转草稿会话", "workspace_id": wid}
        ).json()["id"]
        sid_prop = client.post(
            "/api/sessions", json={"title": "已入账提议会话", "workspace_id": wid}
        ).json()["id"]

        db = app.state.db
        with atomic(db):
            _seed_turn(db, sid_assess, "ta1", "aa1")
            db.execute(
                "INSERT INTO assessments(id,workspace_id,session_id,assessment_date) VALUES('as1',?,?,'2026-12-08')",
                (wid, sid_assess),
            )
            _seed_turn(db, sid_prop, "tp1", "ap1")
            pkg = json.dumps({"objects": [{"ref": "@e", "kind": "entity", "fields": {"name": "已入账主体"}}]}, ensure_ascii=False)
            db.execute(
                "INSERT INTO fact_proposals(id,session_id,source_message_id,package_json,status,resolved_refs_json) "
                "VALUES('pc1',?,'tp1',?,'confirmed',?)",
                (sid_prop, pkg, json.dumps({"@e": "e1"})),
            )

        r1 = client.delete(f"/api/sessions/{sid_assess}")
        assert r1.status_code == 409
        assert "审计链" in r1.json()["detail"]
        assert client.get(f"/api/sessions/{sid_assess}").status_code == 200
        assert db.execute("SELECT count(*) FROM assessments WHERE id='as1'").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM chat_turns WHERE session_id=?", (sid_assess,)).fetchone()[0] == 1

        r2 = client.delete(f"/api/sessions/{sid_prop}")
        assert r2.status_code == 409
        assert "审计链" in r2.json()["detail"]
        assert client.get(f"/api/sessions/{sid_prop}").status_code == 200
        assert db.execute("SELECT count(*) FROM fact_proposals WHERE id='pc1' AND status='confirmed'").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM messages WHERE session_id=?", (sid_prop,)).fetchone()[0] == 2


def test_default_workspace_api_and_migration_0008_uniqueness(tmp_path):
    app = _make_client(tmp_path)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        w1 = client.post("/api/workspaces", json={"name": "香港持牌子公司档案"}).json()["id"]
        w2 = client.post("/api/workspaces", json={"name": "新加坡持牌子公司档案"}).json()["id"]

        initial = {w["id"]: w["is_default"] for w in client.get("/api/workspaces").json()}
        assert initial == {w1: 0, w2: 0}

        set1 = client.post(f"/api/workspaces/{w1}/default", json={"is_default": True})
        assert set1.status_code == 200 and set1.json() == {"id": w1, "is_default": 1}
        spaces = client.get("/api/workspaces").json()
        assert spaces[0]["id"] == w1 and spaces[0]["is_default"] == 1
        assert {w["id"]: w["is_default"] for w in spaces} == {w1: 1, w2: 0}

        # Switching default automatically clears previous default
        set2 = client.post(f"/api/workspaces/{w2}/default", json={"is_default": True})
        assert set2.status_code == 200 and set2.json() == {"id": w2, "is_default": 1}
        assert {w["id"]: w["is_default"] for w in client.get("/api/workspaces").json()} == {w1: 0, w2: 1}

        # Cancelling default clears it
        unset = client.post(f"/api/workspaces/{w2}/default", json={"is_default": False})
        assert unset.status_code == 200 and unset.json() == {"id": w2, "is_default": 0}
        assert {w["id"]: w["is_default"] for w in client.get("/api/workspaces").json()} == {w1: 0, w2: 0}

        # Missing workspace returns 404
        assert client.post("/api/workspaces/missing/default", json={"is_default": True}).status_code == 404

        # Direct SQLite partial unique index & CHECK constraint enforcement
        db = app.state.db
        with atomic(db):
            db.execute("UPDATE workspaces SET is_default=1 WHERE id=?", (w1,))
        with pytest.raises(sqlite3.IntegrityError), atomic(db):
            db.execute("UPDATE workspaces SET is_default=1 WHERE id=?", (w2,))
        with pytest.raises(sqlite3.IntegrityError), atomic(db):
            db.execute("UPDATE workspaces SET is_default=2 WHERE id=?", (w2,))

    # Verify upgrade from pre-0008 schema preserves existing rows with is_default=0
    legacy_path = tmp_path / "pre0008.db"
    with closing(sqlite3.connect(legacy_path)) as old:
        for i, file in enumerate(sorted(MIGRATIONS.glob("*.sql"))[:7], 1):
            old.executescript(file.read_text(encoding="utf-8"))
            old.execute("INSERT INTO schema_migrations(version) VALUES (?)", (i,))
        old.execute("INSERT INTO workspaces VALUES ('old-w', '旧库工作区')")
        old.commit()
    with closing(open_db(legacy_path)) as upgraded:
        row = upgraded.execute("SELECT id, name, is_default FROM workspaces WHERE id='old-w'").fetchone()
        assert tuple(row) == ("old-w", "旧库工作区", 0)
        assert upgraded.execute("SELECT 1 FROM schema_migrations WHERE version=8").fetchone() is not None
        latest_ver = max(int(p.name[:4]) for p in MIGRATIONS.glob("[0-9][0-9][0-9][0-9]_*.sql"))
        assert upgraded.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] == latest_ver


def test_runtime_identity_never_exposes_host_absolute_paths(tmp_path):
    app = _make_client(tmp_path)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        info = client.get("/api/runtime-identity").json()
        assert "data_dir" not in info
        assert "db_path" not in info
        assert info["isolated_data_dir"] is True
        assert info["data_dir_name"] == tmp_path.name
        assert info["db_name"] == "rc2.db"
        serialized = json.dumps(info, ensure_ascii=False)
        assert str(tmp_path) not in serialized
        assert ":\\" not in serialized and ":/" not in serialized
        assert "/Users/" not in serialized and "\\Users\\" not in serialized


def test_safe_markdown_and_build_script_hygiene():
    md_src = (ROOT / "frontend" / "src" / "SafeMarkdown.tsx").read_text(encoding="utf-8")
    assert "dangerouslySetInnerHTML" not in md_src
    assert "innerHTML" not in md_src
    assert "rehype-raw" not in md_src
    build_src = (ROOT / "scripts" / "build_knowledge_pack.py").read_text(encoding="utf-8")
    assert "FINRISK_SKILL_SOURCE" in build_src
    assert "D:\\" not in build_src and "C:\\" not in build_src
