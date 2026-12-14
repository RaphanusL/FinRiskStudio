"""Packet A counterexamples, using only isolated SQLite files and a captured mock model."""

from contextlib import closing
from datetime import date, timedelta
import json
import sqlite3
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app.assessments import detail as assessment_detail
from backend.app.db import MIGRATIONS, atomic, finalize_assessment, open_db, revise_assessment, verify_snapshot
from backend.app.export import Export, export_text
from backend.app.model_settings import ModelStore
from backend.app.org_profile import get_risk_controls
from backend.app.progressive import align_cards_with_answer
from backend.app.proposals import stage_package
from backend.app.studio import create_app


ROUTINE = dict(summary="核对常规单证即可", issue_category="常规核对", basis="disclosed_activity",
               risk_domain="control_ops_and_governance", liability_bearer="our_licensed_entity",
               gate_effect="routine_check", owner_role="ops_audit", statutory_block=False, evidence_refs=["合成材料"])
BRIEF = dict(label="核心前提", content="首轮确认款项仅由甲方代收", status="confirmed")
PLAN = {"objects": [{"ref": "@new", "kind": "account", "fields": {"name": "仅甲可见的专户计划"}}]}
MEMO = {"audience": "internal_memo"}


def day(offset):
    return (date.today() + timedelta(days=offset)).isoformat()


@pytest.fixture
def studio(tmp_path):
    requests = []
    answer = dict(final_answer="可以 / 正常办理。", assessment_issues=[ROUTINE],
                  client_advisories=[], fact_proposals=[])

    async def provider(request):
        data = json.loads(request.content)
        messages = data["messages"]
        prompt = messages[0]["content"]
        if data.get("stream"):
            requests.append(messages)
            return httpx.Response(200, content=(
                'data: {"choices":[{"delta":{"content":"合成路径拆解"}}]}\n\n'
                'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
            ).encode())
        result = answer if "独立深度核验" in prompt else {"review_notes": []}
        return httpx.Response(200, json={"choices": [
            {"message": {"content": json.dumps(result, ensure_ascii=False)}, "finish_reason": "stop"}]})

    store = ModelStore(tmp_path)
    store.path.write_text("FINRISK_ENDPOINT=http://127.0.0.1:11434/v1\nFINRISK_MODEL=fixture\n", encoding="utf-8")
    app = create_app(tmp_path / "studio.db", store, httpx.MockTransport(provider))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        def req(method, path, body=None, status=200):
            response = client.request(method, "/api/" + path, json=body)
            assert response.status_code == status, response.text
            return response.json()

        wid = req("POST", "workspaces", {"name": "合成机构"})["id"]
        base = f"workspaces/{wid}/"
        req("POST", base + "profile-snapshot/commit", dict(
            change_basis="合成建档", entities=[dict(ref="@one", name="甲方旧名", jurisdiction="HK"),
                                               dict(ref="@two", name="乙方", jurisdiction="SG")],
            accounts=[dict(ref="@a", name="银行A", legal_holder_entity_id="@one"),
                      dict(ref="@b", name="银行B", legal_holder_entity_id="@one",
                           upstream_correspondent_entity_id="@two")],
            licenses=[dict(ref="@lic", entity_id="@one", license_kind="合成牌照")]))
        records = req("GET", base + "records")
        ids = {r["name"]: r["id"] for r in records["entities"] + records["accounts"]}
        owner, other = ids["甲方旧名"], ids["乙方"]
        a = req("POST", base + "corridors", dict(name="业务甲", owner_entity_id=owner))["id"]
        b = req("POST", base + "corridors", dict(name="业务乙", owner_entity_id=other))["id"]
        flow = req("POST", base + "flows", dict(corridor_id=a, flow_kind="fund_flow",
                   from_entity_id=owner, to_entity_id=other, via_account_id=ids["银行A"]))["id"]

        def session(cid=a, **extra):
            return req("POST", "sessions", dict(title="合成会话", workspace_id=wid, corridor_id=cid, **extra))["id"]

        def ask(sid, question="该路径能否办理？"):
            response = client.post(f"/api/sessions/{sid}/chat", json=dict(text=question, provenance="synthetic"))
            frames = {key: json.loads(value) for key, value in (
                event.split("\ndata: ", 1) for event in response.text.strip().split("\n\n"))}
            assert "event: stage2_done" in frames, response.text
            final = frames["event: stage2_done"]
            raw = requests[-1][0]["content"].split("\n本地只读资料\n", 1)[1]
            frame = json.JSONDecoder().raw_decode(raw)[0]
            assert frame["facts"] == final["turn_context"]["facts"]
            return final, frame

        def promote(turn, **fields):
            data = dict(entity_ids=[owner] * len(turn["assessment_issues"]), **fields)
            return req("POST", f"turns/{turn['turn_id']}/promote", data)["id"]

        yield SimpleNamespace(req=req, db=app.state.db, store=store, base=base, wid=wid, a=a, b=b, flow=flow, owner=owner,
                              other=other, ids=ids, records=records, session=session, ask=ask, answer=answer,
                              promote=promote, requests=requests)


def test_1_switching_only_via_account_changes_the_wire_context(studio):
    s = studio
    sid = s.session()
    _, before = s.ask(sid)
    s.req("PATCH", s.base + "flows/" + s.flow, {"via_account_id": s.ids["银行B"]})
    _, after = s.ask(sid)
    assert before["active_business"]["flows"][0]["via_account_name"] == "银行A"
    assert after["active_business"]["flows"] == after["workspace_baseline_profile"]["flows"]
    flow, = after["active_business"]["flows"]
    assert flow["via_account_id"] == s.ids["银行B"] and flow["via_account_name"] == "银行B"
    assert (flow["from_entity_name"], flow["to_entity_name"], flow["corridor_name"]) == ("甲方旧名", "乙方", "业务甲")
    assert flow["attributes_json"] == "{}" and flow["upstream_gap"] is None
    assert before != after
    for key in ("active_business", "workspace_baseline_profile"):
        before[key].pop("flows")
        after[key].pop("flows")
    assert before == after


def test_2_cross_business_conflict_group_and_ten_turn_brief(studio):
    s = studio
    sid = s.session(working_brief=[BRIEF])
    pid = stage_package(s.db, sid, PLAN)
    fid = s.req("POST", f"proposals/{pid}/route", {"action": "to_todo"})["planned_fact_id"]
    with atomic(s.db):
        s.db.execute("UPDATE facts SET conflict_group_id='shared' WHERE id=?", (fid,))
        s.db.executemany("""INSERT INTO facts(id,workspace_id,corridor_id,field_name,value_json,
            state_layer,epistemic_status,conflict_group_id) VALUES (?,?,?,'示例','true','observed','claimed','shared')""",
            [("common", s.wid, None), ("only-a", s.wid, s.a), ("only-b", s.wid, s.b)])
    assert s.db.execute("SELECT corridor_id FROM facts WHERE id=?", (fid,)).fetchone()[0] == s.a
    other, quick = s.session(s.b), s.session(None)
    for current in (other, quick):
        _, frame = s.ask(current)
        assert "仅甲可见" not in json.dumps(frame, ensure_ascii=False)
        if current == other:
            assert {f["id"] for f in frame["facts"]} == {"common", "only-b"}
    for n in range(1, 11):
        _, frame = s.ask(sid, f"合成问题第{n}轮")
        assert {f["id"] for f in frame["facts"]} == {"common", "only-a", fid}
        item, = frame["session_working_brief"]
        assert item["id"] and item == dict(BRIEF, id=item["id"])
    assert len(s.requests[-1]) == 18 and "合成问题第1轮" not in str(s.requests[-1])
    assert all(flag in s.requests[-1][0]["content"] for flag in ("confirmed", "claimed", "assumed", "open"))
    assert s.req("GET", f"sessions/{sid}")["session"]["working_brief"] == [item]
    listed = s.req("GET", f"sessions?workspace_id={s.wid}")
    assert next(r for r in listed if r["id"] == sid)["working_brief"] == [item]
    s.req("PATCH", f"sessions/{sid}", {"corridor_id": s.b, "working_brief": []})
    _, rebound = s.ask(sid)
    assert rebound["active_business"]["id"] == s.b and rebound["session_working_brief"] == []
    assert "仅甲可见" not in str(s.requests[-1]) and "合成问题第10轮" not in str(s.requests[-1])
    s.req("PATCH", f"sessions/{sid}", {"corridor_id": None})
    assert s.req("GET", f"sessions/{sid}")["session"]["corridor_id"] is None


def test_2b_binding_and_brief_validation_and_explicit_proposal_path(studio):
    s = studio
    sid = s.session()
    wid = s.req("POST", "workspaces", {"name": "外部机构"})["id"]
    foreign = s.req("POST", f"workspaces/{wid}/corridors", {"name": "外部业务"})["id"]
    s.req("POST", "sessions", dict(title="越界", workspace_id=s.wid, corridor_id=foreign), 409)
    s.req("PATCH", f"sessions/{sid}", {"corridor_id": foreign}, 409)
    s.req("GET", s.base + "businesses/" + foreign, status=404)
    s.req("GET", s.base + "inbox?corridor_id=" + foreign, status=404)
    for bad in ([BRIEF] * 11, [dict(BRIEF, label=" ")], [dict(BRIEF, label="字" * 41)],
                [dict(BRIEF, content="")], [dict(BRIEF, content="字" * 201)], [dict(BRIEF, status="verified")]):
        s.req("PATCH", f"sessions/{sid}", {"working_brief": bad}, 422)
        s.req("POST", "sessions", dict(title="边界", workspace_id=s.wid, working_brief=bad), 422)
    saved = s.req("PATCH", f"sessions/{sid}", {"working_brief": [BRIEF] * 10})
    assert len({r["id"] for r in saved["working_brief"]}) == 10
    package = {"objects": [dict(ref="@f", kind="fact", fields=dict(
        field_name="筹备", state_layer="planned", epistemic_status="assumed", value="待筹备", corridor_id=s.b))]}
    pid = stage_package(s.db, sid, package)
    fid = s.req("POST", f"proposals/{pid}/route", {"action": "to_todo"})["planned_fact_id"]
    assert s.db.execute("SELECT corridor_id FROM facts WHERE id=?", (fid,)).fetchone()[0] == s.b
    turn, _ = s.ask(sid)
    s.req("POST", f"turns/{turn['turn_id']}/promote", dict(corridor_id=foreign, entity_ids=[s.owner]), 409)
    aid = s.promote(turn, corridor_id=s.b)
    assert s.req("GET", "assessments/" + aid)["corridor_id"] == s.b


def test_3_premature_pass_is_overridden_in_cards_storage_and_memo(studio):
    s = studio
    sid = s.session()
    turn, _ = s.ask(sid, "假设引入外部持牌支付机构并增开隔离专户，是否能办？")
    verdict = turn["effective_verdict"]
    assert verdict["gate_effect"] == "verify_before_launch" and verdict["overridden_from_prose"] is True
    assert verdict["override_reason"] and verdict["prerequisites"]
    assert turn["verification_status"] == "verified_with_conditions"
    card, = turn["assessment_issues"]
    assert card["original_summary"] == ROUTINE["summary"] and "须上线前补证" in card["summary"]
    assert "即可" not in card["summary"] and "即可" not in str(verdict)
    stored = s.req("GET", f"sessions/{sid}")["turns"][0]
    assert json.loads(stored["review_json"])["effective_verdict"] == verdict
    assert json.loads(stored["review_json"])["verification_status"] == turn["verification_status"]
    assert stored["answer"] == turn["final_answer"] and "正常办理" not in stored["answer"]
    aid = s.promote(turn)
    path = "assessments/" + aid
    s.req("POST", path + "/finalize")
    memo = s.req("POST", path + "/export", MEMO)["text"]
    assert memo.index("【系统降级结论】") < memo.index("模型初答原文（已因前提未落实降级）") < memo.index("正常办理")
    assert "上线前补证" in memo and s.req("GET", path)["effective_verdict"] == verdict
    mixed = {"assessment_issues": [{"gate_effect": "commercial_mitigation"}, {"gate_effect": "hard_block"}]}
    assert align_cards_with_answer("可以", mixed, has_hypothesis_conditions=True)["effective_verdict"]["gate_effect"] == "hard_block"
    assert align_cards_with_answer("", {})["effective_verdict"]["gate_effect"] == "routine_check"
    required = {"assessment_issues": [dict(ROUTINE, gate_effect="verify_before_launch",
                issue_category="合作准入", summary="须先取得合作协议"), dict(ROUTINE, gate_effect="commercial_mitigation")]}
    assert align_cards_with_answer("可以", required)["effective_verdict"]["gate_effect"] == "verify_before_launch"
    assumed, _ = s.ask(s.session(working_brief=[dict(BRIEF, status="assumed")]))
    assert assumed["effective_verdict"]["overridden_from_prose"]
    s.answer.update(final_answer="禁止推进。", assessment_issues=[
        dict(ROUTINE, summary="拒绝提供虚假证明", gate_effect="hard_block", statutory_block=True,
             prohibition_basis="act", issue_category="虚假证明")])
    blocked, _ = s.ask(s.session(), "是否可提供虚假证明？")
    assert blocked["verification_status"] == "verified_with_alerts"
    assert blocked["effective_verdict"]["gate_effect"] == "hard_block"


def test_4_decisions_count_distinct_issues_and_require_a_revision(studio):
    s = studio
    s.answer["assessment_issues"] = [ROUTINE, dict(ROUTINE, summary="核对签章")]
    turn, _ = s.ask(s.session())
    assert turn["verification_status"] == "verified_clean"
    aid = s.promote(turn)
    original = "assessments/" + aid
    s.req("POST", original + "/finalize")
    snap = s.req("GET", original)
    assert snap["decision_status"] == "no_decisions" and snap["corridor_id"] == s.a
    assert "尚未录入有权人决策" in s.req("POST", original + "/export", MEMO)["text"]
    decision = dict(decision_kind="reassess_with_new_facts", rationale="落实补充资料")
    s.req("POST", "issues/" + snap["issues"][0]["id"] + "/decisions", decision, 409)
    revision = "assessments/" + s.req("POST", original + "/revise")["id"]
    first, second = s.req("GET", revision)["issues"]
    for _ in range(2):
        s.req("POST", f"issues/{first['id']}/decisions", decision)
    assert s.req("GET", revision)["decision_status"] == "partially_decided"
    s.req("POST", f"issues/{second['id']}/decisions", decision)
    s.req("POST", revision + "/finalize")
    assert s.req("GET", revision)["decision_status"] == "fully_decided"
    assert "全部议题已决策" in s.req("POST", revision + "/export", MEMO)["text"]
    listing = s.req("GET", s.base + "assessments")
    assert [a["decision_status"] for a in listing] == ["fully_decided", "no_decisions"]
    assert all(a["verified"] and a["corridor_id"] == s.a for a in listing)


def test_5_signed_memo_freezes_organization_parties_path_and_control_baseline(studio):
    s = studio
    for table in ("entities", "accounts", "licenses"):
        record = s.records[table][0]
        for path, method in ((table, "POST"), (table + "/" + record["id"], "PATCH")):
            error = s.req(method, s.base + path, {"name": "绕过版本"}, 409)
            assert "机构档案差异复核" in error["detail"]
    s.req("POST", s.base + "apply-package", {"package": PLAN}, 409)
    control = s.req("POST", s.base + "controls", dict(name="曾用控制", scope_desc="全机构"))["id"]
    turn, _ = s.ask(s.session())
    aid = s.promote(turn)
    route = "assessments/" + aid
    assert "frozen_entities" not in s.req("GET", route)
    digest = s.req("POST", route + "/finalize")["sha256"]
    before = s.req("POST", route + "/export", MEMO)["text"]
    frozen = json.loads(s.db.execute("SELECT snapshot_json FROM assessments WHERE id=?", (aid,)).fetchone()[0])[
        "frozen_archive"]
    assert frozen["workspace_name"] == "合成机构" and frozen["finalized_at"].endswith("+00:00")
    assert frozen["entities"][s.owner] == dict(name="甲方旧名", jurisdiction="HK", entity_role="licensed_operating")
    assert frozen["entities"][s.other]["name"] == "乙方" and frozen["controls"][0]["name"] == "曾用控制"
    assert frozen["corridor"]["owner_entity_name"] == "甲方旧名"
    s.req("POST", s.base + "profile-snapshot/commit", dict(mode="patch", change_basis="合成更名",
          entities=[dict(id=s.owner, name="甲方新名", jurisdiction="HK")]))
    s.req("PATCH", s.base.rstrip("/"), {"name": "机构新名"})
    s.req("PATCH", s.base + "flows/" + s.flow, {"via_account_id": s.ids["银行B"]})
    s.req("PATCH", s.base + "controls/" + control, {"name": "当前控制"})
    after = s.req("POST", route + "/export", MEMO)["text"]
    heading = f"截至导出日（{day(0)}）的最新控制与整改进展"
    archive, latest = after.split(heading)
    assert archive == before.split(heading)[0] and "当前控制" in latest and "曾用控制" not in latest
    assert "承受主体：甲方旧名" in archive and "经由账户：银行A" in archive and "工作区：合成机构" in archive
    assert "甲方新名" not in archive and "银行B" not in archive
    assert s.req("GET", route)["frozen_entities"] == {s.owner: "甲方旧名", s.other: "乙方"}
    assert s.req("GET", route)["snapshot_sha256"] == digest and verify_snapshot(s.db, aid)
    revision = "assessments/" + s.req("POST", route + "/revise")["id"]
    assert "frozen_entities" not in s.req("GET", revision)
    s.req("POST", revision + "/finalize")
    assert s.req("GET", revision)["frozen_entities"][s.owner] == "甲方新名"
    new_memo = s.req("POST", revision + "/export", MEMO)["text"]
    assert "承受主体：甲方新名" in new_memo and "银行B" in new_memo and "机构新名" in new_memo
    brief = s.req("POST", route + "/export", {"audience": "merchant_brief"})["text"]
    assert all(name not in brief for name in ("甲方旧名", "银行A", "曾用控制", "决策状态"))


def deficient_control(s):
    control = s.req("POST", s.base + "controls", dict(
        name="名单筛查", scope_desc="甲专用", corridor_ids=[s.a]))["id"]
    sample = dict(tested_at=day(-2), test_method="sampling", sample_size=2, scope_covered="甲样本",
                  conclusion="deficient", findings_note="漏检合成样本", review_due_date=day(2))
    s.req("POST", s.base + "controls/" + control + "/tests", sample)
    return control


def test_6_measured_defect_outweighs_self_report_and_controls_are_scoped(studio):
    s = studio
    rc = s.base + "risk-controls"
    s.req("PUT", rc, dict(control_capabilities=dict(sanctions_screening="verified_effective")), 422)
    s.req("PUT", rc, dict(control_capabilities=dict(sanctions_screening="live_unverified")))
    deficient_control(s)
    for name, scope in (("全局", {}), ("甲主体", dict(entity_ids=[s.owner])), ("乙专用", dict(corridor_ids=[s.b]))):
        s.req("POST", s.base + "controls", dict(name=name, scope_desc=name, **scope))
    _, frame = s.ask(s.session())
    assert frame["workspace_risk_controls"]["basis"] == "self_reported_implementation_only"
    assert {c["name"]: c["applicable_scope"] for c in frame["active_business"]["controls"]} == {
        "全局": "workspace", "甲主体": "entity", "名单筛查": "corridor"}
    assert any("实测结论优先于机构自报" in c and "名单筛查" in c and "deficient" in c
               for c in frame["profile_boundary_constraints"])
    _, other = s.ask(s.session(s.b))
    assert {c["name"] for c in other["controls"]} == {"全局", "乙专用"}
    assert "名单筛查（deficient）" not in str(other.get("profile_boundary_constraints"))
    with atomic(s.db):
        s.db.execute("UPDATE workspace_risk_controls SET control_capabilities_json=? WHERE workspace_id=?",
                     (json.dumps({"sanctions_screening": "verified_effective"}), s.wid))
    assert s.req("GET", rc)["control_capabilities"]["sanctions_screening"] == "live_unverified"
    _, guarded = s.ask(s.session())
    assert guarded["workspace_risk_controls"]["control_capabilities"]["sanctions_screening"]["status"] == "live_unverified"


def test_7_v10_upgrade_preserves_real_old_digest_and_protects_new_column(tmp_path):
    path = tmp_path / "v10.db"
    with closing(sqlite3.connect(path)) as old:
        old.row_factory = sqlite3.Row
        old.execute("PRAGMA foreign_keys=ON")
        for version, migration in enumerate(sorted(MIGRATIONS.glob("*.sql"))[:10], 1):
            old.executescript(migration.read_text(encoding="utf-8"))
            old.execute("INSERT INTO schema_migrations(version) VALUES(?)", (version,))
        old.executescript("""
            INSERT INTO workspaces(id,name) VALUES ('w','旧机构'),('x','其他机构');
            INSERT INTO corridors(id,workspace_id,name) VALUES ('c','w','旧业务'),('other','x','外部');
            INSERT INTO entities(id,workspace_id,name) VALUES ('e','w','原主体');
            INSERT INTO sessions(id,workspace_id) VALUES ('s','w');
            INSERT INTO assessments(id,workspace_id,session_id,assessment_date,profile_snapshot_id,profile_snapshot_label)
                VALUES ('archive','w','s','2026-12-01','legacy','历史版本');
            INSERT INTO assessment_issues(id,workspace_id,assessment_id,entity_id,issue_category,statutory_block,
                severity,evidence_sufficiency,action_priority,risk_domain,liability_bearer,gate_effect,owner_role,summary)
                VALUES ('i','w','archive','e','常规',0,'low','sufficient','low','control_ops_and_governance',
                        'our_licensed_entity','routine_check','ops_audit','原议题');
        """)
        old.execute("INSERT INTO workspace_risk_controls(workspace_id,control_capabilities_json) VALUES ('w',?)",
                    (json.dumps(dict(sanctions_screening="verified_effective", str_reporting="manual_review",
                                     archive=["verified_effective"])),))
        old.commit()
        digest = finalize_assessment(old, "archive")
        assert "corridor_id" not in [r[1] for r in old.execute("PRAGMA table_info(assessments)")]
        assert verify_snapshot(old, "archive")
    with closing(open_db(path)) as db:
        assert db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] == 11
        assert db.execute("SELECT working_brief_json FROM sessions").fetchone()[0] == "[]"
        assert db.execute("SELECT snapshot_sha256 FROM assessments").fetchone()[0] == digest
        assert verify_snapshot(db, "archive")
        assert "frozen_entities" not in assessment_detail(db, "archive")
        assert "（历史归档未冻结名称，按当前档案回显）" in export_text(db, "archive", Export(**MEMO))
        assert get_risk_controls(db, "w")["control_capabilities"]["sanctions_screening"] == "live_unverified"
        raw = json.loads(db.execute("SELECT control_capabilities_json FROM workspace_risk_controls").fetchone()[0])
        assert raw["archive"] == ["live_unverified"] and raw["str_reporting"] == "manual_review"
        with pytest.raises(sqlite3.IntegrityError, match="finalized assessment"), atomic(db):
            db.execute("UPDATE assessments SET corridor_id='c',profile_updated_since_finalized=1 WHERE id='archive'")
        with atomic(db):
            db.execute("UPDATE assessments SET profile_updated_since_finalized=1 WHERE id='archive'")
        revision = revise_assessment(db, "archive")
        with pytest.raises(sqlite3.IntegrityError), atomic(db):
            db.execute("UPDATE assessments SET corridor_id='other' WHERE id=?", (revision,))
        with pytest.raises(sqlite3.IntegrityError), atomic(db):
            db.execute("""INSERT INTO assessments(id,workspace_id,assessment_date,corridor_id)
                          VALUES ('bad','w','2026-12-01','other')""")
        with atomic(db):
            db.execute("UPDATE assessments SET corridor_id='c' WHERE id=?", (revision,))
        finalize_assessment(db, revision)
        new_id = revise_assessment(db, revision)
        assert db.execute("SELECT corridor_id FROM assessments WHERE id=?", (new_id,)).fetchone()[0] == "c"
    with closing(open_db(path)) as reopened:
        assert all(verify_snapshot(reopened, aid) for aid in ("archive", revision))
        assert reopened.execute("PRAGMA foreign_key_check").fetchone() is None


def test_8_inbox_business_aggregation_and_independent_closure(studio):
    s = studio
    sid = s.session(working_brief=[dict(BRIEF, status="open", content="清算协议待核")])
    control = deficient_control(s)
    turn, _ = s.ask(sid)
    aid = s.promote(turn)
    route = "assessments/" + aid
    iid = s.req("GET", route)["issues"][0]["id"]
    s.req("POST", route + "/finalize")
    rev = s.req("POST", route + "/revise")["id"]
    action = s.req("POST", f"issues/{iid}/actions", dict(
        description="归档整改", due_date=day(-1), owner_role="ops_audit"))["id"]
    pending = stage_package(s.db, sid, PLAN)
    plan = stage_package(s.db, sid, PLAN)
    fid = s.req("POST", f"proposals/{plan}/route", {"action": "to_todo"})["planned_fact_id"]
    event = s.req("POST", s.base + "change-events", dict(
        change_type="control_or_evidence_event", source="合成通知", raw_source_text="名单筛查变更",
        summary="名单变更排查", target_control_id=control))
    event_path = s.base + "change-events/" + event["id"]
    verified = s.req("POST", event_path + "/verify")
    link = next(i for i in verified["impacts"] if i["corridor_id"] == s.a)
    path = s.base + "businesses/" + s.a
    inbox = s.base + "inbox?corridor_id=" + s.a
    total_changes, requests = s.db.total_changes, len(s.requests)
    listing = s.req("GET", s.base + "businesses")["items"]
    detail = s.req("GET", path)
    result = s.req("GET", inbox)
    assert s.db.total_changes == total_changes and len(s.requests) == requests
    assert listing[0]["id"] == s.a and listing[0]["four_line_summary"] == detail["four_line_summary"]
    assert "尚无正式评估" in listing[1]["four_line_summary"]["current_stage"]
    assert detail["owner_entity_name"] == "甲方旧名"
    assert detail["flows"][0]["upstream_gap"] == "missing_upstream_correspondent"
    assert [a["id"] for a in detail["assessments"]] == [rev, aid]
    assert detail["assessments"][0]["prev_assessment_id"] == aid and detail["sessions"][0]["id"] == sid
    assert detail["controls"][0]["latest_test"]["conclusion"] == "deficient" and detail["controls"][0]["deficient"]
    assert detail["pending_items"] == result["items"]
    summary = detail["four_line_summary"]
    assert "尚未录入有权人决策" in summary["current_stage"] and "常规办理核对" in summary["current_stage"]
    assert "名单变更排查" in summary["recent_changes"] and "清算协议待核" in str(summary["judgment_breakers"])
    assert summary["evidence_and_owners"] == dict(counts=result["counts"], nearest_due_date=day(-1),
                                                   owner_roles=["ops_audit"])
    assert result["counts"] == dict(pending_proposals=1, planned_todos=1, regwatch_impacts=1,
                                    remediation_actions=1, control_retests_and_expiries=1, total=5)
    by_kind = {item["kind"]: item for item in result["items"]}
    assert by_kind["pending_proposals"]["id"] == pending and by_kind["planned_todos"]["id"] == fid
    assert by_kind["regwatch_impacts"]["impacts"][0]["id"] == link["id"]
    assert by_kind["remediation_actions"]["assessment_id"] == aid and by_kind["remediation_actions"]["overdue"]
    assert by_kind["control_retests_and_expiries"]["id"] == control
    assert len({i["close_condition"] for i in result["items"]}) == 5
    for kind, item in by_kind.items():
        assert item["corridor_id"] == s.a and item["source_url"].startswith("/api/")
        assert s.req("GET", inbox + "&kind=" + kind)["items"] == [item]
    s.req("GET", inbox + "&kind=unknown", status=422)
    assert not s.req("GET", s.base + "inbox?corridor_id=" + s.b + "&kind=planned_todos")["items"]
    assert s.req("GET", s.base + "inbox")["counts"]["regwatch_impacts"] == 1
    # Close a change-linked action using evidence, without treating it as an effective re-test.
    reviewed = s.req("POST", event_path + f"/impacts/{link['id']}/review",
                     dict(review_status="confirmed_impact", description="修复筛查", owner_role="mlro_compliance"))
    change_action = next(i["linked_action_id"] for i in reviewed["impacts"] if i["id"] == link["id"])
    linked = s.req("GET", inbox + "&kind=remediation_actions")["items"]
    assert {i["id"] for i in linked} == {action, change_action}
    assert next(i for i in linked if i["id"] == change_action)["event_id"] == event["id"]
    evidence = s.req("POST", s.base + "evidences", {"description": "合成处理底稿"})["id"]
    s.req("POST", s.base + f"evidences/{evidence}/verify", {"verified_note": "核对完成"})
    for key in (action, change_action):
        s.req("PATCH", "actions/" + key, dict(status="closed", resolution_note="完成", closing_evidence_id=evidence))
    for other in reviewed["impacts"]:
        if other["id"] != link["id"]:
            s.req("POST", event_path + f"/impacts/{other['id']}/review",
                  dict(review_status="false_positive_dismissed", dismiss_rationale="未覆盖该业务"))
    s.req("POST", event_path + "/close", dict(closure_note="逐项核实"))
    s.req("POST", f"proposals/{pending}/ignore")
    rest = s.req("GET", inbox)
    assert rest["counts"]["total"] == 2 and {i["id"] for i in rest["items"]} == {control, fid}
    assert next(i for i in rest["items"] if i["id"] == control)["remediation_closed"] is True
    s.req("POST", s.base + f"controls/{control}/tests", dict(
        tested_at=day(0), test_method="sampling", sample_size=2, scope_covered="甲样本",
        conclusion="verified_effective_in_scope", findings_note="复测通过", evidence_id=evidence))
    assert s.req("GET", inbox)["counts"]["control_retests_and_expiries"] == 0
    s.req("POST", s.base + f"evidences/{evidence}/expire")
    expired, = s.req("GET", inbox + "&kind=control_retests_and_expiries")["items"]
    assert expired["id"] == control and expired["evidence_expired"]


def test_business_summary_keeps_every_draft_after_newer_final(studio):
    s = studio
    prerequisites = []
    for name in ("甲方合作协议", "乙方备付专户"):
        sid = s.session(working_brief=[dict(BRIEF, status="assumed", content=name)])
        turn, _ = s.ask(sid)
        s.promote(turn)
        prerequisites.extend(turn["effective_verdict"]["prerequisites"])
    latest, _ = s.ask(s.session())
    s.req("POST", f"assessments/{s.promote(latest)}/finalize")
    summary = s.req("GET", s.base + "businesses/" + s.a)["four_line_summary"]
    assert ("有待定稿草稿" in summary["current_stage"] and len(set(prerequisites)) >= 2
            and set(prerequisites) <= set(summary["judgment_breakers"]))


def test_delete_only_unused_flow_in_own_workspace(studio):
    s = studio
    path = s.base + "flows/" + s.flow
    other = s.req("POST", "workspaces", {"name": "其他机构"})["id"]
    s.req("DELETE", f"workspaces/{other}/flows/{s.flow}", status=404)
    s.req("DELETE", path)
    assert not s.req("GET", s.base + "businesses/" + s.a)["flows"]
    linked = s.req("POST", s.base + "flows", dict(corridor_id=s.a, flow_kind="fund_flow"))["id"]
    s.db.execute("""INSERT INTO facts(id,workspace_id,flow_id,field_name,value_json,state_layer,epistemic_status)
                    VALUES('used',?,?,'note','{}','planned','assumed')""", (s.wid, linked))
    s.req("DELETE", s.base + "flows/" + linked, status=409)
    assert s.req("GET", s.base + "businesses/" + s.a)["flows"][0]["id"] == linked


def test_8b_expiry_boundaries_shared_dependency_and_activity(studio):
    s = studio
    s.req("PATCH", s.base + "flows/" + s.flow, {"via_account_id": s.ids["银行B"]})
    s.req("POST", s.base + "flows", dict(corridor_id=s.b, flow_kind="fund_flow",
          from_entity_id=s.other, via_account_id=s.ids["银行B"]))
    license_id = s.records["licenses"][0]["id"]
    s.req("POST", s.base + "profile-snapshot/commit", dict(mode="patch", change_basis="测试临期",
          licenses=[dict(id=license_id, entity_id=s.owner, license_kind="合成牌照",
                         renewal_due_date=day(30), valid_to=day(80))],
          accounts=[dict(id=s.ids["银行B"], name="银行B", review_due_date=day(5),
                         upstream_correspondent_entity_id=s.other),
                    dict(id=s.ids["银行A"], name="银行A", review_due_date=day(31))]))
    control = s.req("POST", s.base + "controls", dict(name="机构级复核", scope_desc="全局"))["id"]
    s.req("POST", s.base + f"controls/{control}/tests", dict(
        tested_at=day(-2), test_method="sampling", sample_size=2, scope_covered="合成样本",
        conclusion="inconclusive", findings_note="待复核", review_due_date=day(-1)))
    policy = s.req("POST", s.base + "private-knowledge", dict(
        title="待复核口径", body="仅供合成排查", applicability_conditions="甲业务", jurisdiction="HK",
        source_tier="org_house_view", review_due_date=day(-1), corridor_id=s.a))
    route = s.base + "inbox?kind=control_retests_and_expiries"
    rows = s.req("GET", route)["items"]
    assert {i["id"] for i in rows} == {control, policy["id"], license_id, s.ids["银行B"]}
    assert {i["id"] for i in rows if i["overdue"]} == {control, policy["id"]}
    assert {i["id"] for i in s.req("GET", route + "&corridor_id=" + s.b)["items"]} == {control, s.ids["银行B"]}
    assert "共用上游清算行乙方" in str(s.req("GET", s.base + "businesses/" + s.a)["four_line_summary"])
    s.session(s.b)
    assert s.req("GET", s.base + "businesses")["items"][0]["id"] == s.b


def test_unbound_issue_flow_and_existing_action_link_keep_original_ownership(studio):
    s = studio
    sid = s.session(None)
    turn, _ = s.ask(sid)
    aid = s.promote(turn)
    route = "assessments/" + aid
    issue = s.req("GET", route)["issues"][0]["id"]
    # Older records can have a concrete issue flow without any assessment-level business ID.
    with atomic(s.db):
        s.db.execute("UPDATE assessment_issues SET flow_id=? WHERE id=?", (s.flow, issue))
    s.req("POST", route + "/finalize")
    snap = json.loads(s.db.execute("SELECT snapshot_json FROM assessments WHERE id=?", (aid,)).fetchone()[0])
    assert snap["frozen_archive"]["entities"][s.other]["name"] == "乙方"
    s.req("PATCH", s.base + "flows/" + s.flow, {"via_account_id": s.ids["银行B"]})
    assert "经由账户：银行A" in s.req("POST", route + "/export", MEMO)["text"]
    action = s.req("POST", f"issues/{issue}/actions", dict(description="已有整改", owner_role="ops_audit"))["id"]
    event = s.req("POST", s.base + "change-events", dict(
        change_type="license_or_contract_change", source="合成通知", raw_source_text="约定变更",
        summary="测试复用", target_corridor_id=s.a))
    event_path = s.base + "change-events/" + event["id"]
    link, = s.req("POST", event_path + "/verify")["impacts"]
    s.req("POST", event_path + f"/impacts/{link['id']}/review",
          dict(review_status="confirmed_impact", linked_action_id=action))
    inbox = s.req("GET", s.base + "inbox?kind=remediation_actions")
    assert inbox["counts"]["total"] == 1
    assert inbox["items"][0]["id"] == action and inbox["items"][0]["corridor_id"] == s.a


def test_review_scope_prefers_assessment_to_later_session_rebind(studio):
    s = studio
    sid = s.session()
    turn, _ = s.ask(sid)
    aid = s.promote(turn)
    iid = s.req("GET", "assessments/" + aid)["issues"][0]["id"]
    action = s.req("POST", f"issues/{iid}/actions", dict(description="仅归属甲", owner_role="ops_audit"))["id"]
    s.req("PATCH", "sessions/" + sid, dict(corridor_id=s.b))
    for cid in (s.a, s.b):
        event = s.req("POST", s.base + "change-events", dict(
            change_type="license_or_contract_change", source="合成通知", raw_source_text="约定变更",
            summary="归属复核", target_corridor_id=cid))
        link, = s.req("POST", s.base + "change-events/" + event["id"] + "/verify")["impacts"]
        assert {a["id"] for a in link["eligible_actions"]} == ({action} if cid == s.a else set())


def test_changed_path_or_brief_invalidates_previous_disclosure_consent(studio):
    s = studio
    sid = s.session()
    s.store.path.write_text("FINRISK_ENDPOINT=https://model.invalid/v1\nFINRISK_MODEL=fixture\n"
                            "FINRISK_API_KEY=synthetic\n", encoding="utf-8")

    def scope():
        return s.req("GET", f"settings/model?for_disclosure=true&workspace_id={s.wid}")["disclosure_scope"]

    question = dict(text="合成提问", provenance="synthetic", disclosure_scope=scope())
    s.req("PATCH", s.base + "flows/" + s.flow, {"via_account_id": s.ids["银行B"]})
    s.req("POST", f"sessions/{sid}/chat", question, 412)
    question["disclosure_scope"] = scope()
    s.req("PATCH", f"sessions/{sid}", {"working_brief": [BRIEF]})
    s.req("POST", f"sessions/{sid}/chat", question, 412)
    assert not s.requests
