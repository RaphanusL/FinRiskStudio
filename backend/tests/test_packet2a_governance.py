"""Synthetic Packet 2A acceptance through HTTP, direct SQLite guards, and captured model requests."""

import json
import sqlite3
from contextlib import closing

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.app.db import MIGRATIONS, atomic, finalize_assessment, open_db, verify_snapshot
from backend.app.export import Export, export_text
from backend.app.model_settings import ModelStore
from backend.app.progressive import Transport
from backend.app.studio import create_app
from backend.tests.studio_fixture import provider


@pytest.fixture
def studio(tmp_path):
    traffic = []

    async def capture(request):
        traffic.append(json.loads(request.content))
        return await provider(request)

    store = ModelStore(tmp_path)
    store.path.write_text(
        "FINRISK_ENDPOINT=https://model.invalid/v1\nFINRISK_MODEL=fixture\n"
        "FINRISK_API_KEY=fixture\nFINRISK_BLACKLIST=合成名单甲\n",
        encoding="utf8",
    )
    app = create_app(tmp_path / "fixture.db", store, httpx.MockTransport(capture))
    with TestClient(app, base_url="http://127.0.0.1") as client:

        def request(method, path, data=None, code=200):
            response = client.request(method, "/api/" + path, json=data)
            assert response.status_code == code, response.text
            return response.json()

        yield request, app.state.db, traffic, client


def test_gate_order_survives_stream_storage_and_decision(studio, monkeypatch):
    req, _, _, client = studio
    completion = Transport.completion

    async def interleaved(wire, *args, **kwargs):
        cards = json.loads(await completion(wire, *args, **kwargs))
        commercial, hard = cards["assessment_issues"]
        first = dict(hard, summary="先核境内招揽", statutory_block=False, gate_effect="verify_before_launch")
        second = dict(first, summary="再核通道承做")
        routine = dict(first, summary="请再次核实我方注册地址", basis="routine_identity_check")
        cards["assessment_issues"] = [commercial, routine, first, hard, second]
        return json.dumps(cards, ensure_ascii=False)

    monkeypatch.setattr(Transport, "completion", interleaved)
    sid = req("POST", "sessions", {"title": "测试门控顺序"})["id"]
    result = client.post(f"/api/sessions/{sid}/ask", json={"text": "合成", "provenance": "synthetic"})
    events = {name: json.loads(body) for name, body in
              (entry.split("\ndata: ", 1) for entry in result.text.strip().split("\n\n"))}
    ready = events["event: cards_ready"]
    final = events["event: stage2_done"]
    expected = ["拒绝与实收不符的全额证明", "先核境内招揽", "再核通道承做", "约定差额的商业承担方"]
    tid = ready["turn_id"]
    req("POST", f"turns/{tid}/issues/3/decision", {"rationale": "仅接受末项商业风险"})
    req("POST", f"turns/{tid}/issues/0/decision", {"rationale": "尝试豁免"}, 409)
    saved = req("GET", f"sessions/{sid}")
    for frame in (ready, final, json.loads(saved["turns"][0]["review_json"])):
        assert [card["summary"] for card in frame["assessment_issues"]] == expected
    assert saved["decisions"][0]["issue_index"] == 3


def test_remembered_consent_rejects_stale_destination_and_profile(studio):
    req, _, traffic, client = studio
    wid = req("POST", "workspaces", {"name": "合成档案"})["id"]
    sid = req("POST", "sessions", {"title": "范围", "workspace_id": wid})["id"]
    path = f"sessions/{sid}/ask"
    def scope():
        return req("GET", f"settings/model?for_disclosure=true&workspace_id={wid}")["disclosure_scope"]
    form = {"text": "合成材料", "provenance": "manually_redacted", "disclosure_scope": scope()}
    req("POST", f"workspaces/{wid}/evidences", {"description": "新增的合成证据"})
    req("POST", path, form, 412)
    assert not traffic
    form["disclosure_scope"] = scope()
    req("PUT", "settings/model", {"model": "other", "endpoint": "https://model.invalid/v1"})
    before = len(traffic)
    req("POST", path, form, 412)
    assert len(traffic) == before
    form.update(disclosure_scope=scope(), text="[confidential] 合成材料")
    blocked = client.post("/api/" + path, json=form)
    assert "event: failed" in blocked.text and "event: cards_ready" not in blocked.text
    assert len(traffic) == before


def test_registry_sampling_assessment_revision_remediation_and_backup(studio, tmp_path):
    req, db, _, client = studio
    wid = req("POST", "workspaces", {"name": "合成集团"})["id"]
    req("PATCH", "workspaces/" + wid, {"name": "合成机构"})
    base = "workspaces/" + wid + "/"
    sid = req("POST", "sessions", {"title": "合成会话"})["id"]
    outcome = client.post(
        "/api/sessions/" + sid + "/ask", json={"text": "松港公司持有MSO牌照", "provenance": "synthetic"}
    )
    assert "event: stage2_done" in outcome.text
    tid = req("GET", "sessions/" + sid)["turns"][0]["id"]
    promote = "turns/" + tid + "/promote"
    req("POST", promote, {}, 409)
    req("POST", "sessions/" + sid + "/bind", {"workspace_id": wid})
    req("POST", promote, {}, 409)
    eid = req("POST", base + "entities", {"name": "合成法人"})["id"]
    lic = req("POST", base + "licenses", {"entity_id": eid, "license_kind": "合成许可", "scope_desc": "合成业务"})["id"]
    req("PATCH", base + "licenses/" + lic, {"scope_desc": "直改业务"}, 409)
    account = req("POST", base + "accounts", {
        "name": "虚构账户", "legal_holder_entity_id": eid, "legal_ownership_status": "confirmed",
        "setoff_waived_status": "unknown", "upstream_correspondent_entity_id": eid,
    })["id"]
    req(
        "PATCH",
        base + "accounts/" + account,
        {
            "legal_ownership_status": "unknown",
            "setoff_waived_status": "unknown",
            "upstream_correspondent_entity_id": eid,
        },
        409,
    )
    initial = req("GET", base + "records")
    assert initial["licenses"][0]["scope_desc"] == "合成业务"
    assert initial["accounts"][0]["legal_ownership_status"] == "confirmed"
    corridor = req("POST", base + "corridors", {"name": "测试走廊"})["id"]
    ev = req("POST", base + "evidences", {"description": "抽样底稿"})["id"]
    evidence = base + "evidences/" + ev
    req("POST", evidence + "/verify", {"verified_note": " "}, 422)
    c = req(
        "POST", base + "controls", {"name": "复核控制", "scope_desc": "测试范围", "corridor_ids": [corridor]}
    )["id"]
    tests = base + "controls/" + c + "/tests"
    sample = dict(
        tested_at="2026-12-01",
        test_method="sampling",
        sample_size=2,
        scope_covered="两个样本",
        conclusion="verified_effective_in_scope",
        evidence_id=ev,
        findings_note="均一致",
        review_due_date="2027-02-01",
    )
    req("POST", tests, sample, 409)
    req("POST", evidence + "/verify", {"verified_note": "核对两份原始材料"})
    req("POST", tests, {**sample, "test_method": "inquiry_only"}, 409)
    req("POST", tests, {**sample, "sample_size": 0}, 409)
    req("POST", tests, {**sample, "test_method": "reperformance", "sample_size": None})
    req("POST", tests, {**sample, "tested_at": "2026-12-02", "conclusion": "deficient"})
    rec = req("GET", base + "records")
    assert len(rec["control_tests"]) == 2 and rec["controls"][0]["verification_conclusion"] == "deficient"
    assert rec["control_impacts"][0]["corridor_id"] == corridor and rec["upstream_gaps"]
    assert rec["evidences"][0]["verified_at"] and rec["evidences"][0]["verified_note"]
    for sql in ("DELETE FROM control_tests", "UPDATE control_tests SET sample_size=0"):
        with pytest.raises(sqlite3.IntegrityError), atomic(db):
            db.execute(sql)
    other = req("POST", "workspaces", {"name": "其他工作区"})["id"]
    foreign = req("POST", "workspaces/" + other + "/entities", {"name": "外部测试主体"})["id"]
    req("POST", "sessions/" + sid + "/bind", {"workspace_id": other}, 409)
    req("POST", promote, {"entity_ids": [eid, foreign]}, 409)
    req("POST", "turns/" + tid + "/issues/1/decision", {"rationale": "测试聊天候选"})
    aid = req("POST", promote, {"merchant_doc_requests": ["原始合同"]})["id"]
    assert req("POST", promote, {})["id"] == aid
    route = "assessments/" + aid
    detail = req("GET", route)
    block, ordinary = [i["id"] for i in detail["issues"]]
    assert all(i["entity_id"] == eid and i["summary"] for i in detail["issues"])
    assert detail["candidate_decisions"] == {ordinary: "测试聊天候选"} and not detail["decisions"]
    path = "issues/" + ordinary
    for kind in ("accept_lawful_residual_risk", "approve_internal_policy_exception"):
        req("POST", "issues/" + block + "/decisions", {"decision_kind": kind, "rationale": "尝试豁免"}, 409)
        key = req("POST", path + "/decisions", {"decision_kind": kind, "rationale": "人工决定"})["id"]
        assert "豁免" in req("PATCH", path, {"gate_effect": "hard_block"}, 409)["detail"]
        req("DELETE", "decisions/" + key)
    req("PATCH", path, {"gate_effect": "hard_block"})
    assert not req("GET", route)["candidate_decisions"]
    for kind in ("correct_ai_error", "reassess_with_new_facts", "defer_or_reject_business"):
        req("POST", path + "/decisions", {"decision_kind": kind, "rationale": "补证后判断"})
    req("PATCH", route, {"merchant_doc_requests": ["合同", "物流凭证"]})
    digest = req("POST", route + "/finalize")["sha256"]
    assert req("GET", base + "assessments")[0]["verified"]
    req("PATCH", route, {"merchant_doc_requests": []}, 409)
    req("PATCH", path, {"summary": "改写原件"}, 409)
    action = req("POST", path + "/actions", {"description": "补核原件", "owner_role": "ops_audit"})["id"]
    req("PATCH", "actions/" + action, {"status": "in_progress"})
    req("PATCH", "actions/" + action, {"status": "closed", "resolution_note": "无证据"}, 409)
    req("PATCH", "actions/" + action, {"status": "cancelled"}, 409)
    req(
        "PATCH",
        "actions/" + action,
        {"status": "closed", "resolution_note": "原件一致", "closing_evidence_id": ev},
    )
    assert req("GET", route)["actions"][0]["closed_at"]
    memo = req("POST", route + "/export", {"audience": "internal_memo"})["text"]
    assert all(
        s in memo
        for s in ("工作区：合成机构", "初版 " + aid, "补核原件", "均一致", "补证后判断", "物流凭证")
    )
    brief = req(
        "POST", route + "/export", {"audience": "merchant_brief", "merchant_doc_requests": ["送货单"]}
    )["text"]
    assert "送货单" in brief and "退税" in brief and "补证后判断" not in brief
    assert req("GET", route)["merchant_doc_requests"] == ["合同", "物流凭证"]
    revision = "assessments/" + req("POST", route + "/revise")["id"]
    assert req("GET", revision + "/diff")["changes"] == []
    revised_issue = req("GET", revision)["issues"][0]["id"]
    req("PATCH", "issues/" + revised_issue, {"summary": "修订摘要"})
    req("PATCH", revision, {"merchant_doc_requests": ["合同"]})
    assert len(req("GET", revision + "/diff")["changes"]) == 2
    req("POST", revision + "/finalize")
    rev_memo = req("POST", revision + "/export", {"audience": "internal_memo"})["text"]
    assert "修订自 " + aid in rev_memo and "修订摘要" in rev_memo
    assert verify_snapshot(db, aid) and req("GET", route)["snapshot_sha256"] == digest
    backup = req("POST", "backups")
    with closing(open_db(tmp_path / "backups" / backup["filename"])) as copy:
        assert verify_snapshot(copy, aid) and copy.execute("SELECT closed_at FROM actions").fetchone()[0]
    req("PATCH", evidence, {"sensitivity": "restricted_str"})
    req("POST", route + "/export", {"audience": "internal_memo"}, 403)
    req("POST", evidence + "/expire")
    req("POST", evidence + "/withdraw")
    assert req("GET", base + "records")["evidences"][0]["status"] == "withdrawn"


def minimal_draft(db, advice="请保留发票"):
    db.execute("INSERT INTO workspaces(id,name) VALUES ('w','合成集团')")
    snap = dict(
        client_advisories=[
            dict(
                summary=advice,
                merchant_impact="备查",
                suggested_client_adjustment="保留原件",
                internal_note="内部字段不可输出",
            )
        ],
        merchant_doc_requests=["发票"],
    )
    db.execute(
        "INSERT INTO assessments(id,workspace_id,assessment_date,snapshot_json) VALUES ('a','w','2026-12-01',?)",
        (json.dumps(snap, ensure_ascii=False),),
    )
    finalize_assessment(db, "a")


@pytest.mark.parametrize("source", ["advisory", "request"])
@pytest.mark.parametrize(
    "term",
    [
        "STR",
        "SAR",
        "可疑交易",
        "制裁命中",
        "冻结义务",
        "OFAC冻结",
        "名单命中",
        "tipping",
        "通风报信",
        "我方无牌",
        "超牌照",
        "借牌",
        "restricted_str",
        "confidential",
        "合成名单甲",
        "110101199001010011",
        "4111 1111 1111 1111",
    ],
)
def test_merchant_blocks_model_and_manual_text_and_audits_without_plaintext(source, term):
    with closing(open_db()) as db:
        minimal_draft(db, term if source == "advisory" else "安全提示")
        form = Export(audience="merchant_brief", merchant_doc_requests=[term] if source == "request" else [])
        with pytest.raises(HTTPException) as exc:
            export_text(db, "a", form, ["合成名单甲"])
        assert exc.value.status_code == 403
        log = dict(db.execute("SELECT * FROM egress_audit_log").fetchone())
        assert log["decision"] == "block" and len(log["payload_sha256"]) == 64
        assert log["field_names"] == "[]" and term not in log["payload_sha256"]
        assert all(k not in log for k in ("text", "body", "payload"))


def test_merchant_sql_authorizer_denies_internal_reads():
    with closing(open_db()) as db:
        minimal_draft(db)
        prohibited = {
            "assessment_issues",
            "actions",
            "decisions",
            "controls",
            "accounts",
            "entities",
            "control_tests",
            "evidences",
        }

        def authorizer(op, table, column, schema, trigger):
            return (
                sqlite3.SQLITE_DENY
                if op == sqlite3.SQLITE_READ and table in prohibited
                else sqlite3.SQLITE_OK
            )

        db.set_authorizer(authorizer)
        text = export_text(db, "a", Export(audience="merchant_brief"))
        assert "发票" in text and "内部字段" not in text


def test_external_context_history_and_comparison(studio):
    req, db, traffic, client = studio
    wid = req("POST", "workspaces", {"name": "合成档案"})["id"]
    sid = req("POST", "sessions", {"title": "模拟", "workspace_id": wid})["id"]
    base = "workspaces/" + wid + "/evidences"
    evidence = req(
        "POST", base, {"description": "测试", "sensitivity": "internal", "provenance": "synthetic"}
    )["id"]
    with atomic(db):
        db.execute(
            """INSERT INTO facts(id,workspace_id,field_name,value_json,state_layer,epistemic_status)
            VALUES ('f',?,'合成额度字段','501','observed','claimed')""",
            (wid,),
        )
        db.execute("INSERT INTO fact_evidences VALUES (?,'f',?)", (wid, evidence))

    def ask(text):
        traffic.clear()
        return client.post(
            "/api/sessions/" + sid + "/ask", json={"text": text, "provenance": "synthetic"}
        ).text

    assert "event: stage2_done" in ask("历史问题标记甲")
    assert len(traffic) == 3 and all("合成额度字段" in json.dumps(p, ensure_ascii=False) for p in traffic)
    for protection in (
        {"sensitivity": "confidential"},
        {"sensitivity": "internal", "provenance": "local_only"},
    ):
        req("PATCH", base + "/" + evidence, protection)
        assert "event: stage2_done" in ask("脱敏业务问题")
        wire = json.dumps(traffic, ensure_ascii=False)
        assert (
            len(traffic) == 3
            and "比对实际快答" in wire
            and "合成额度字段" not in wire
            and "历史问题标记甲" not in wire
        )
    req("PATCH", base + "/" + evidence, {"sensitivity": "restricted_str"})
    assert "event: failed" in ask("脱敏问题") and not traffic
    assert (
        "restricted_str"
        in db.execute("SELECT reason_codes FROM egress_audit_log ORDER BY id DESC").fetchone()[0]
    )


def test_upgrade_populated_v4_and_db_guards(tmp_path):
    path = tmp_path / "old.db"
    with closing(sqlite3.connect(path)) as old:
        old.row_factory = sqlite3.Row
        for i, file in enumerate(sorted(MIGRATIONS.glob("*.sql"))[:4], 1):
            old.executescript(file.read_text(encoding="utf8"))
            old.execute("INSERT INTO schema_migrations(version) VALUES (?)", (i,))
        old.executescript("""INSERT INTO workspaces VALUES ('w','合成'); INSERT INTO entities(id,workspace_id,name) VALUES('e','w','合成主体');
            INSERT INTO controls(id,workspace_id,name,scope_desc) VALUES('c','w','测试','全部');
            INSERT INTO control_links VALUES ('w','c',NULL,'e');
            INSERT INTO assessments(id,workspace_id,assessment_date) VALUES ('a','w','2026-12-01');""")
        for i, bearer in enumerate(("correspondent_or_partner_bank", "merchant_spillover_to_psp")):
            old.execute(
                """INSERT INTO assessment_issues(id,workspace_id,assessment_id,entity_id,control_id,issue_category,
                severity,evidence_sufficiency,action_priority,risk_domain,liability_bearer,gate_effect,owner_role)
                VALUES (?,'w','a','e','c','模拟','unknown','unknown','unknown','correspondent_and_rail',?,
                'commercial_mitigation','rail_treasury')""",
                (str(i), bearer),
            )
        digest = finalize_assessment(old, "a")
        old.commit()
    with closing(open_db(path)) as db:
        assert (
            verify_snapshot(db, "a")
            and db.execute("SELECT snapshot_sha256 FROM assessments").fetchone()[0] == digest
        )
        assert db.execute("PRAGMA foreign_key_check").fetchone() is None
        assert db.execute("SELECT count(*) FROM control_links").fetchone()[0] == 1
        db.execute("INSERT INTO actions(id,workspace_id,issue_id,description) VALUES ('t','w','0','模拟')")
        for changes in (
            "status='other'",
            "status='cancelled'",
            "status='closed',closed_at='today',resolution_note='无证据'",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute("UPDATE actions SET " + changes + " WHERE id='t'")


def test_reclassification_between_review_and_compare_blocks_transport(tmp_path):
    calls = []

    async def reclassify(request):
        payload = json.loads(request.content)
        calls.append(payload)
        result = await provider(request)
        if "独立深度核验" in payload["messages"][0]["content"]:
            with atomic(app.state.db):
                app.state.db.execute("UPDATE evidences SET sensitivity='confidential' WHERE id='ev'")
        return result

    store = ModelStore(tmp_path)
    store.path.write_text(
        "FINRISK_ENDPOINT=https://model.invalid/v1\nFINRISK_MODEL=fixture\nFINRISK_API_KEY=fixture\n",
        encoding="utf8",
    )
    app = create_app(tmp_path / "model.db", store, httpx.MockTransport(reclassify))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        db = app.state.db
        with atomic(db):
            db.execute("INSERT INTO workspaces(id,name) VALUES ('w','合成')")
            db.execute("INSERT INTO sessions(id,workspace_id) VALUES ('s','w')")
            db.execute(
                "INSERT INTO evidences(id,workspace_id,description,provenance) VALUES ('ev','w','模拟','synthetic')"
            )
            db.execute("""INSERT INTO controls(id,workspace_id,name,scope_desc,evidence_id)
                          VALUES ('c','w','模拟复核','指定范围','ev')""")
        resp = client.post("/api/sessions/s/ask", json={"text": "请检查模拟业务", "provenance": "synthetic"})
        assert "event: failed" in resp.text and "event: stage2_done" not in resp.text
        assert len(calls) == 2 and all("比对实际快答" not in p["messages"][0]["content"] for p in calls)
        assert (
            "confidential"
            in db.execute("SELECT reason_codes FROM egress_audit_log ORDER BY id DESC").fetchone()[0]
        )
        turn = db.execute("SELECT id FROM chat_turns").fetchone()[0]
        assert client.post("/api/turns/" + turn + "/promote", json={}).status_code == 409


def test_direct_control_and_action_constraints(studio):
    req, db, _, _ = studio
    wid = req("POST", "workspaces", {"name": "测试"})["id"]
    base = "workspaces/" + wid + "/"
    cid = req("POST", base + "controls", {"name": "仅测试", "scope_desc": "模拟"})["id"]
    ev = req("POST", base + "evidences", {"description": "待核"})["id"]
    sql = """INSERT INTO control_tests(id,workspace_id,control_id,evidence_id,tested_at,test_method,
        sample_size,scope_covered,conclusion,findings_note) VALUES ('t',?,?,?,'2026-01-01',?,?,'模拟',
        'verified_effective_in_scope','模拟')"""
    with pytest.raises(sqlite3.IntegrityError), atomic(db):
        db.execute(sql, (wid, cid, ev, "reperformance", None))
    req("POST", base + "evidences/" + ev + "/verify", {"verified_note": "模拟通过"})
    for method, size in (("sampling", 0), ("walkthrough", None), ("inquiry_only", 20)):
        with pytest.raises(sqlite3.IntegrityError), atomic(db):
            db.execute(sql, (wid, cid, ev, method, size))
    test = "workspaces/" + wid + "/controls/" + cid + "/tests"
    body = dict(
        test_method="inquiry_only",
        tested_at="2026-01-02",
        scope_covered="模拟",
        findings_note="无法证实",
        conclusion="inconclusive",
    )
    req("POST", test, body)
    req("POST", test, {**body, "tested_at": "2026-01-01", "conclusion": "deficient"})
    records = req("GET", base + "records")
    assert records["controls"][0]["verification_conclusion"] == "inconclusive"
    assert records["controls"][0]["last_verified_at"] == "2026-01-02"
    assert len(records["control_tests"]) == 2


def test_legacy_unproven_closure_rolls_back_entire_migration(tmp_path):
    path = tmp_path / "old-actions.db"
    with closing(sqlite3.connect(path)) as old:
        for version, file in enumerate(sorted(MIGRATIONS.glob("*.sql"))[:4], 1):
            old.executescript(file.read_text(encoding="utf8"))
            old.execute("INSERT INTO schema_migrations(version) VALUES (?)", (version,))
        old.executescript("""INSERT INTO workspaces VALUES ('w','模拟');
            INSERT INTO entities(id,workspace_id,name) VALUES ('e','w','模拟主体');
            INSERT INTO assessments(id,workspace_id,assessment_date) VALUES ('a','w','2026-01-01');
            INSERT INTO assessment_issues(id,workspace_id,assessment_id,entity_id,issue_category,severity,
              evidence_sufficiency,action_priority,risk_domain,liability_bearer,gate_effect,owner_role)
              VALUES ('i','w','a','e','测试','unknown','unknown','unknown','credit_sla_and_loss',
              'our_licensed_entity','commercial_mitigation','credit_risk');
            INSERT INTO actions(id,workspace_id,issue_id,description,status) VALUES ('t','w','i','旧记录','closed');""")
    with pytest.raises(sqlite3.IntegrityError, match="resolution note"):
        open_db(path)
    with closing(sqlite3.connect(path)) as untouched:
        assert untouched.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] == 4
        assert untouched.execute("SELECT status FROM actions").fetchone()[0] == "closed"
        assert [r[1] for r in untouched.execute("PRAGMA table_info(evidences)")] == [
            "id",
            "workspace_id",
            "description",
            "status",
        ]
