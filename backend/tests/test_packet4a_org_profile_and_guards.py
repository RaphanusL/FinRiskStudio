"""Packet 4A specialized tests: two-layer org profile, change review snapshots, and four runtime guards."""

from contextlib import closing
from datetime import date, timedelta
import json
import sqlite3

from fastapi import HTTPException
from fastapi.testclient import TestClient
import httpx
import pytest

from backend.app.db import MIGRATIONS, atomic, finalize_assessment, open_db, verify_snapshot
from backend.app.export import Export, export_text
from backend.app.model_settings import ModelStore
from backend.app.progressive import HYPOTHESIS_TAG, STR_CONFIDENTIAL_NOTICE
from backend.app.proposals import stage_package
from backend.app.studio import create_app


class _Stage1Stream(httpx.AsyncByteStream):
    def __init__(self, text: str):
        self.text = text

    async def __aiter__(self):
        yield (
            "data: "
            + json.dumps({"choices": [{"delta": {"content": self.text}}]}, ensure_ascii=False)
            + "\n\n"
        ).encode()
        yield b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'


def _make_app(tmp_path, name, handler, *, endpoint="http://127.0.0.1:11434/v1", blacklist=""):
    store = ModelStore(tmp_path)
    lines = [f"FINRISK_ENDPOINT={endpoint}", "FINRISK_MODEL=fixture"]
    if blacklist:
        lines.append(f"FINRISK_BLACKLIST={blacklist}")
    store.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return create_app(tmp_path / f"{name}.db", store, httpx.MockTransport(handler))


def _parse_sse(raw_text: str) -> list[tuple[str, dict]]:
    frames = []
    for block in raw_text.strip().split("\n\n"):
        lines = block.splitlines()
        if len(lines) >= 2 and lines[0].startswith("event: ") and lines[1].startswith("data: "):
            frames.append((lines[0][7:].strip(), json.loads(lines[1][6:])))
    return frames


def _seed_legacy_v0009_db(db_path):
    with closing(sqlite3.connect(db_path)) as old:
        old.row_factory = sqlite3.Row
        old.execute("PRAGMA foreign_keys=ON")
        for i, file in enumerate(sorted(MIGRATIONS.glob("*.sql"))[:9], 1):
            old.executescript(file.read_text(encoding="utf-8"))
            old.execute("INSERT INTO schema_migrations(version) VALUES (?)", (i,))
        old.execute("INSERT INTO workspaces(id,name,is_default) VALUES ('w1','机构甲存量档案',1)")
        old.execute("INSERT INTO workspaces(id,name,is_default) VALUES ('w_empty','空白待建档案',0)")
        old.execute(
            "INSERT INTO entities(id,workspace_id,name,entity_kind,jurisdiction) "
            "VALUES ('e1','w1','香港持牌子公司','licensed_psp','HK')"
        )
        old.execute(
            "INSERT INTO licenses(id,workspace_id,entity_id,license_kind,scope_desc) "
            "VALUES ('l1','w1','e1','HK_MSO','货币兑换及跨境汇款服务')"
        )
        old.execute(
            "INSERT INTO accounts(id,workspace_id,name,account_kind,legal_holder_entity_id) "
            "VALUES ('acc1','w1','合作银行 A 香港结算户','bank_settlement','e1')"
        )
        old.execute("INSERT INTO sessions(id,workspace_id,title) VALUES ('s1','w1','存量绑定会话')")
        old.execute("INSERT INTO sessions(id,workspace_id,title) VALUES ('s_orphan',NULL,'历史游离会话')")
        old.executemany(
            "INSERT INTO messages(id,session_id,role,body) VALUES (?,?,?,?)",
            [("m1", "s1", "user", "存量问题"), ("a1", "s1", "assistant", "存量答复")],
        )
        old.execute(
            "INSERT INTO chat_turns(id,session_id,answer_id,state,review_json,disclosure) "
            "VALUES ('m1','s1','a1','complete','{\"assessment_issues\":[]}','local_only')"
        )
        old.execute(
            "INSERT INTO assessments(id,workspace_id,session_id,assessment_date,snapshot_json) "
            "VALUES ('as1','w1','s1','2026-12-08',?)",
            (
                json.dumps(
                    {
                        "question": "存量问题",
                        "answer": "存量答复",
                        "client_advisories": [],
                        "merchant_doc_requests": ["商业发票"],
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        old.execute(
            "INSERT INTO assessment_issues(id,workspace_id,assessment_id,entity_id,issue_category,"
            "statutory_block,severity,evidence_sufficiency,action_priority,risk_domain,liability_bearer,"
            "gate_effect,owner_role,summary) VALUES ('i1','w1','as1','e1','常规核对',0,'low','sufficient',"
            "'low','control_ops_and_governance','our_licensed_entity','routine_check','ops_audit','存量核对')"
        )
        old.commit()
    with closing(sqlite3.connect(db_path)) as old_conn:
        old_conn.row_factory = sqlite3.Row
        return finalize_assessment(old_conn, "as1")


def test_1_v0009_to_0010_migration_backfill_and_zero_digest_corruption(tmp_path):
    legacy = tmp_path / "legacy-0009.db"
    digest_before = _seed_legacy_v0009_db(legacy)

    with closing(open_db(legacy)) as db:
        assert db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] == 11
        assert db.execute("PRAGMA foreign_key_check").fetchone() is None

        # Existing populated workspace receives initial snapshot and onboarding_completed=1
        ws1 = dict(db.execute("SELECT * FROM workspaces WHERE id='w1'").fetchone())
        assert ws1["onboarding_completed"] == 1
        assert ws1["active_snapshot_id"] is not None
        assert ws1["unlicensed_elsewhere_declared"] == 1

        snap = dict(
            db.execute(
                "SELECT * FROM org_profile_snapshots WHERE snapshot_id=?",
                (ws1["active_snapshot_id"],),
            ).fetchone()
        )
        assert snap["revision_no"] == 1
        assert snap["change_basis"] == "存量档案迁移初始化"
        assert len(snap["snapshot_sha256"]) == 64
        assert snap["display_label"].endswith("生效版")

        # Immutable snapshot trigger blocks UPDATE
        with pytest.raises(sqlite3.IntegrityError), atomic(db):
            db.execute(
                "UPDATE org_profile_snapshots SET change_basis='篡改' WHERE snapshot_id=?",
                (snap["snapshot_id"],),
            )

        # Empty legacy workspace remains onboarding_completed=0 with no snapshot
        ws_empty = dict(db.execute("SELECT * FROM workspaces WHERE id='w_empty'").fetchone())
        assert ws_empty["onboarding_completed"] == 0
        assert ws_empty["active_snapshot_id"] is None

        # Orphan session is attached to default workspace
        orphan = db.execute("SELECT workspace_id FROM sessions WHERE id='s_orphan'").fetchone()
        assert orphan[0] == "w1"

        # Historical finalized assessment digest remains intact
        assert verify_snapshot(db, "as1") is True
        assert db.execute("SELECT snapshot_sha256 FROM assessments WHERE id='as1'").fetchone()[0] == digest_before


def test_2_presets_and_parse_draft_zero_db_write_with_egress_gate(tmp_path):
    async def never_called(request):
        raise AssertionError("network must not be called when EgressGate blocks")

    app = _make_app(tmp_path, "presets-egress", never_called, blacklist="内部受限代号")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        presets_res = client.get("/api/onboarding/presets")
        assert presets_res.status_code == 200
        presets = presets_res.json()["presets"]
        assert len(presets) == 4
        # Deep-water fields default to unknown
        hk_preset = next(p for p in presets if p["preset_id"] == "hk_mso")
        assert hk_preset["draft"]["accounts"][0]["legal_ownership_status"] == "unknown"
        assert hk_preset["draft"]["accounts"][0]["setoff_waived_status"] == "unknown"
        assert hk_preset["draft"]["entities"][0]["pcg_status"] == "unknown"

        wid = client.post("/api/workspaces", json={"name": "机构甲草稿解析验证"}).json()["id"]

        # EgressGate blocks CN ID, bank card, restricted_str, and blacklist terms
        for bad_text in (
            "我方香港持牌子公司法人证件号 110101199001010011，持有香港 MSO 牌照",
            "合作银行 A 结算卡号 4111 1111 1111 1111 用于跨境收款",
            "涉及 restricted_str 事项的香港持牌子公司",
            "内部受限代号 持有香港 MSO 牌照",
        ):
            blocked = client.post(
                f"/api/workspaces/{wid}/onboarding/parse-draft",
                json={"text": bad_text, "provenance": "manually_redacted", "use_model": False},
            )
            assert blocked.status_code == 403
            assert "草稿解析已拦截" in blocked.json()["detail"]

        # Clean redacted text parses into structured draft JSON without writing formal tables
        ok = client.post(
            f"/api/workspaces/{wid}/onboarding/parse-draft",
            json={
                "text": "机构甲持有香港 MSO 牌照与境内技术支持子公司，在合作银行 A 开立隔离专户。",
                "provenance": "manually_redacted",
                "use_model": False,
            },
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["persisted"] is False
        draft = body["draft"]
        assert any(e["entity_role"] == "licensed_operating" and e["jurisdiction"] == "HK" for e in draft["entities"])
        assert any(e["entity_role"] == "group_tech_ops" for e in draft["entities"])
        assert draft["licenses"][0]["license_kind"] == "HK_MSO"
        assert draft["accounts"][0]["legal_ownership_status"] == "unknown"
        assert draft["accounts"][0]["setoff_waived_status"] == "unknown"

        # Verify zero writes to formal workspace tables, while egress audit log captured all calls
        db = app.state.db
        for table in ("entities", "licenses", "accounts", "org_profile_snapshots", "workspace_risk_controls"):
            assert db.execute(f"SELECT count(*) FROM {table} WHERE workspace_id=?", (wid,)).fetchone()[0] == 0
        logs = db.execute("SELECT decision FROM egress_audit_log WHERE workspace_id=?", (wid,)).fetchall()
        decisions = [r[0] for r in logs]
        assert decisions.count("block") == 4
        assert decisions.count("allow") == 1


def test_3_preview_diff_commit_impact_risk_controls_and_active_ref_guards(tmp_path):
    app = _make_app(tmp_path, "snapshot-loop", lambda req: httpx.Response(200, json={"choices": []}))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        wid = client.post("/api/workspaces", json={"name": "机构甲快照闭环验证"}).json()["id"]
        today = date.today()
        soon = (today + timedelta(days=15)).isoformat()
        expired = (today - timedelta(days=5)).isoformat()

        initial_payload = {
            "mode": "full",
            "unlicensed_elsewhere_declared": True,
            "entities": [
                {
                    "ref": "@hk",
                    "name": "香港持牌子公司",
                    "entity_kind": "licensed_psp",
                    "jurisdiction": "HK",
                    "entity_role": "licensed_operating",
                    "control_relation": "controlled_subsidiary",
                    "ops_substance_status": "local_substantive",
                    "pcg_status": "no_parent_guarantee",
                },
                {
                    "ref": "@tech",
                    "name": "境内技术支持子公司",
                    "entity_kind": "tech_support_entity",
                    "jurisdiction": "CN",
                    "entity_role": "group_tech_ops",
                    "control_relation": "controlled_subsidiary",
                    "ops_substance_status": "cross_border_outsourced",
                    "outsourcing_sla_status": "verified",
                },
            ],
            "licenses": [
                {
                    "ref": "@lic_hk",
                    "entity_id": "@hk",
                    "license_kind": "HK_MSO",
                    "scope_desc": "货币兑换及跨境汇款服务",
                    "renewal_due_date": soon,
                    "volume_cap_note": "单日核定上限 500 万美元",
                }
            ],
            "accounts": [
                {
                    "ref": "@acc_a",
                    "name": "合作银行 A 主用结算户",
                    "account_kind": "bank_settlement",
                    "legal_holder_entity_id": "@hk",
                    "instruction_controller_entity_id": "@hk",
                    "channel_status": "primary_active",
                    "correspondent_bank": "国际清算行甲",
                    "local_licensed_partner": "当地持牌合作机构乙",
                    "review_due_date": expired,
                },
                {
                    "ref": "@acc_b",
                    "name": "合作银行 B 备用结算户",
                    "account_kind": "bank_settlement",
                    "legal_holder_entity_id": "@hk",
                    "instruction_controller_entity_id": "@hk",
                    "channel_status": "verified_standby",
                    "correspondent_bank": "国际清算行甲",
                    "local_licensed_partner": "当地持牌合作机构乙",
                },
            ],
        }

        # 1. Missing or blank change_basis rejected with 422
        assert (
            client.post(
                f"/api/workspaces/{wid}/profile-snapshot/commit",
                json={**initial_payload, "change_basis": "   "},
            ).status_code
            == 422
        )

        # 2. Preview detects shared underlying dependency & <=30d/expired reminders
        prev1 = client.post(
            f"/api/workspaces/{wid}/profile-snapshot/preview-diff",
            json=initial_payload,
        )
        assert prev1.status_code == 200
        p1 = prev1.json()
        assert len(p1["diffs"]) >= 5
        assert len(p1["shared_dependency_warnings"]) == 2
        assert all(w["label"] == "共用底层清算行或合作机构" for w in p1["shared_dependency_warnings"])
        assert len(p1["expiry_reminders"]) == 2
        assert all(r["label"] == "证照续期与协议年审提醒" for r in p1["expiry_reminders"])

        # 3. Commit revision 1
        c1 = client.post(
            f"/api/workspaces/{wid}/profile-snapshot/commit",
            json={**initial_payload, "change_basis": "首次机构档案确认生效"},
        )
        assert c1.status_code == 200
        c1_body = c1.json()
        assert c1_body["revision_no"] == 1
        assert c1_body["display_label"] == f"{today.isoformat()} 生效版"
        assert c1_body["onboarding_completed"] == 1

        recs = client.get(f"/api/workspaces/{wid}/records").json()
        hk_eid = next(e["id"] for e in recs["entities"] if e["name"] == "香港持牌子公司")
        acc_a_id = next(a["id"] for a in recs["accounts"] if a["name"] == "合作银行 A 主用结算户")
        acc_b_id = next(a["id"] for a in recs["accounts"] if a["name"] == "合作银行 B 备用结算户")

        # 4. Layer 2: Create active corridor + flow + finalized assessment referencing hk_eid & acc_a_id
        cor_id = client.post(
            f"/api/workspaces/{wid}/corridors",
            json={"name": "中港一般贸易收付路径", "owner_entity_id": hk_eid},
        ).json()["id"]
        flow_res = client.post(
            f"/api/workspaces/{wid}/flows",
            json={
                "corridor_id": cor_id,
                "flow_kind": "fund_flow",
                "from_entity_id": hk_eid,
                "via_account_id": acc_a_id,
            },
        )
        assert flow_res.status_code == 200
        flow_id = flow_res.json()["id"]

        db = app.state.db
        with atomic(db):
            db.execute(
                "INSERT INTO assessments(id,workspace_id,assessment_date,snapshot_json,profile_snapshot_id,profile_snapshot_label) "
                "VALUES ('as-fin',?,?,?, ?, ?)",
                (
                    wid,
                    today.isoformat(),
                    json.dumps({"question": "中港通道准入评估", "answer": "核准通过", "client_advisories": [], "merchant_doc_requests": []}, ensure_ascii=False),
                    c1_body["snapshot_id"],
                    c1_body["display_label"],
                ),
            )
            db.execute(
                "INSERT INTO assessment_issues(id,workspace_id,assessment_id,entity_id,flow_id,issue_category,"
                "statutory_block,severity,evidence_sufficiency,action_priority,risk_domain,liability_bearer,"
                "gate_effect,owner_role,summary) VALUES ('iss-fin',?,'as-fin',?,?,'通道准入',0,'medium','sufficient',"
                "'medium','correspondent_and_rail','our_licensed_entity','routine_check','rail_treasury','核验主用通道协议')",
                (wid, hk_eid, flow_id),
            )
        finalize_assessment(db, "as-fin")
        assert verify_snapshot(db, "as-fin") is True

        # 5. Deactivate acc_a and add negative redlines to acc_b -> preview hits corridor & finalized assessment
        update_payload = {
            "mode": "patch",
            "accounts": [
                {
                    "id": acc_a_id,
                    "name": "合作银行 A 主用结算户",
                    "account_kind": "bank_settlement",
                    "legal_holder_entity_id": hk_eid,
                    "instruction_controller_entity_id": hk_eid,
                    "channel_status": "primary_active",
                    "correspondent_bank": "国际清算行甲",
                    "is_active": False,
                },
                {
                    "id": acc_b_id,
                    "name": "合作银行 B 备用结算户",
                    "account_kind": "bank_settlement",
                    "legal_holder_entity_id": hk_eid,
                    "instruction_controller_entity_id": hk_eid,
                    "channel_status": "verified_standby",
                    "correspondent_bank": "国际清算行甲",
                    "negative_redlines": ["禁止高风险转口贸易"],
                    "is_active": True,
                },
            ],
        }
        prev2 = client.post(
            f"/api/workspaces/{wid}/profile-snapshot/preview-diff",
            json=update_payload,
        ).json()
        assert prev2["impact_summary"]["has_restrictive_changes"] is True
        assert any(c["id"] == cor_id for c in prev2["impact_summary"]["affected_corridors"])
        assert any(a["id"] == "as-fin" for a in prev2["impact_summary"]["affected_assessments"])

        # Commit revision 2 on same day with create_review_actions=True
        c2 = client.post(
            f"/api/workspaces/{wid}/profile-snapshot/commit",
            json={**update_payload, "change_basis": "合作银行 A 暂停承做且合作银行 B 新增禁入红线", "create_review_actions": True},
        )
        assert c2.status_code == 200
        c2_body = c2.json()
        assert c2_body["revision_no"] == 2
        assert c2_body["display_label"] == f"{today.isoformat()} 生效版（修订 2）"
        assert len(c2_body["created_action_ids"]) == 1

        # Finalized assessment is flagged profile_updated_since_finalized=1 while digest stays verified!
        asmt_row = db.execute(
            "SELECT profile_updated_since_finalized FROM assessments WHERE id='as-fin'"
        ).fetchone()
        assert asmt_row[0] == 1
        assert verify_snapshot(db, "as-fin") is True

        # Layer 2 referential integrity: creating a flow referencing deactivated acc_a_id is rejected with 409
        bad_flow = client.post(
            f"/api/workspaces/{wid}/flows",
            json={
                "corridor_id": cor_id,
                "flow_kind": "fund_flow",
                "from_entity_id": hk_eid,
                "via_account_id": acc_a_id,
            },
        )
        assert bad_flow.status_code == 409

        # 6. Layer 2 risk controls update immediately WITHOUT creating a new profile snapshot
        assert client.put(f"/api/workspaces/{wid}/risk-controls", json={
            "control_capabilities": {"sanctions_screening": "verified_effective"}
        }).status_code == 422
        rc_put = client.put(
            f"/api/workspaces/{wid}/risk-controls",
            json={
                "control_capabilities": {
                    "sanctions_screening": "live_unverified",
                    "shipping_doc_screening": "not_equipped",
                    "cross_merchant_linkage": "manual_review",
                    "post_tx_category_drift": "not_equipped",
                    "str_reporting": "live_unverified",
                },
                "allow_prefunding": "prohibited",
                "max_float_days_limit": 2,
                "daily_ledger_reconciliation": "verified",
                "escalation_threshold_note": "单笔超过 50 万美元须合规负责人审批",
                "standard_contract_role": "pure_clearing_agent",
            },
        )
        assert rc_put.status_code == 200
        rc_get = client.get(f"/api/workspaces/{wid}/risk-controls").json()
        assert rc_get["control_capabilities"]["sanctions_screening"] == "live_unverified"
        assert rc_get["control_capabilities"]["shipping_doc_screening"] == "not_equipped"
        assert rc_get["allow_prefunding"] == "prohibited"
        assert rc_get["max_float_days_limit"] == 2
        # Snapshot count remains 2 (risk controls do not bump Layer 1 snapshot)
        snaps = client.get(f"/api/workspaces/{wid}/profile-snapshots").json()
        assert len(snaps) == 2


def test_4_session_list_strict_workspace_isolation(tmp_path):
    app = _make_app(tmp_path, "session-iso", lambda req: httpx.Response(200, json={"choices": []}))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        wid_a = client.post("/api/workspaces", json={"name": "机构甲"}).json()["id"]
        wid_b = client.post("/api/workspaces", json={"name": "机构乙"}).json()["id"]

        sid_a1 = client.post("/api/sessions", json={"title": "机构甲审单1", "workspace_id": wid_a}).json()["id"]
        sid_a2 = client.post("/api/sessions", json={"title": "机构甲审单2", "workspace_id": wid_a}).json()["id"]
        sid_b1 = client.post("/api/sessions", json={"title": "机构乙审单1", "workspace_id": wid_b}).json()["id"]

        # Omitting workspace_id is rejected
        assert client.get("/api/sessions").status_code == 422
        assert client.get("/api/sessions?workspace_id=   ").status_code == 422

        list_a = client.get(f"/api/sessions?workspace_id={wid_a}").json()
        list_b = client.get(f"/api/sessions?workspace_id={wid_b}").json()
        assert {s["id"] for s in list_a} == {sid_a1, sid_a2}
        assert {s["id"] for s in list_b} == {sid_b1}


def test_5_hypothesis_condition_guard_blocks_unconditional_routine_check(tmp_path):
    stage1_text = (
        "- **交易角色与资金链路**：境外买方 → 香港持牌子公司 → 外部境内持牌支付机构 → 境内商户\n"
        "- **货物流与贸易方式**：0110 一般贸易出口\n"
        "- **已核实前提**：我方仅持有香港 MSO 牌照\n"
        "- **待厘清关键变量**：外部境内持牌支付机构合作协议尚未签署"
    )
    # Mock model attempts an unconditional pass with routine_check despite hypothesis premise
    cards_body = json.dumps(
        {
            "final_answer": "可以 / 正常办理。引入外部境内持牌支付机构并新开隔离专户后即可常规承做。",
            "assessment_issues": [
                {
                    "summary": "核对常规单证即可",
                    "issue_category": "常规核对",
                    "basis": "disclosed_activity",
                    "risk_domain": "control_ops_and_governance",
                    "liability_bearer": "our_licensed_entity",
                    "gate_effect": "routine_check",
                    "owner_role": "ops_audit",
                    "statutory_block": False,
                    "evidence_refs": ["一般贸易常规核对"],
                }
            ],
            "client_advisories": [],
            "fact_proposals": [],
        },
        ensure_ascii=False,
    )

    captured_prompts = []

    async def provider(request):
        payload = json.loads(request.content)
        sys_msg = payload["messages"][0]["content"]
        captured_prompts.append(sys_msg)
        if payload.get("stream"):
            return httpx.Response(200, stream=_Stage1Stream(stage1_text))
        if "独立深度核验" in sys_msg:
            return httpx.Response(200, json={"choices": [{"message": {"content": cards_body}, "finish_reason": "stop"}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"review_notes":[]}'}, "finish_reason": "stop"}]})

    app = _make_app(tmp_path, "hyp-guard", provider)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        wid = client.post("/api/workspaces", json={"name": "机构甲假设守卫验证"}).json()["id"]
        presets = {p["preset_id"]: p["draft"] for p in client.get("/api/onboarding/presets").json()["presets"]}
        client.post(
            f"/api/workspaces/{wid}/profile-snapshot/commit",
            json={**presets["hk_mso"], "change_basis": "单持牌初始化"},
        )
        assert client.put(f"/api/workspaces/{wid}/risk-controls", json={
            "control_capabilities": {"sanctions_screening": "verified_effective"}
        }).status_code == 422
        rc_put = client.put(
            f"/api/workspaces/{wid}/risk-controls",
            json={
                "control_capabilities": {
                    "sanctions_screening": "live_unverified",
                    "shipping_doc_screening": "not_equipped",
                    "cross_merchant_linkage": "live_unverified",
                    "post_tx_category_drift": "live_unverified",
                    "str_reporting": "live_unverified",
                }
            },
        )
        assert rc_put.status_code == 200
        sid = client.post("/api/sessions", json={"title": "假设前提测试", "workspace_id": wid}).json()["id"]

        resp = client.post(
            f"/api/sessions/{sid}/chat",
            json={
                "text": "假设引入外部境内持牌支付机构并向合作银行增开隔离专户，能否承做欧盟到境内的跨境货款收付？",
                "provenance": "synthetic",
            },
        )
        assert resp.status_code == 200
        events = dict(_parse_sse(resp.text))
        s2 = events["stage2_done"]
        assert s2["has_hypothesis_conditions"] is True
        assert s2["hypothesis_tag"] == HYPOTHESIS_TAG
        assert len(s2["hypothesis_prerequisites"]) >= 1
        # Must NOT output unconditional routine_check green-light card
        assert all(i["gate_effect"] != "routine_check" for i in s2["assessment_issues"])
        assert any(i["gate_effect"] == "verify_before_launch" for i in s2["assessment_issues"])

        # Prompt injected active workspace baseline and not_equipped capability warning
        assert any("workspace_baseline_profile" in p and "航运与物流单证筛查" in p for p in captured_prompts)

        turn = client.get(f"/api/sessions/{sid}").json()["turns"][0]
        assert turn["has_hypothesis_conditions"] == 1
        assert json.loads(turn["hypothesis_prerequisites_json"])

        # Regression: bank-side settlement mentioning "不触发我方境内支付机构外汇名录子项" must NOT falsely trigger CN_PSP hypothesis
        from backend.app.progressive import detect_hypothesis_conditions

        false_hyp, false_prereqs = detect_hypothesis_conditions(
            "review",
            "某境内出口商以一般贸易（0110）向欧盟买方出口家电，由香港 MSO 主体代收买方电汇货款后直付境内出口商同名商业银行外汇账户并由出口商自行结汇。",
            "结论：可以有条件承做；境内收结汇在出口商银行端完成，按现有事实不触发我方境内支付机构外汇名录子项，如实际由我方境内主体办理结汇则另核。",
            {"assessment_issues": []},
            baseline={"unlicensed_elsewhere_declared": True, "licenses": [{"license_kind": "HK_MSO"}]},
            settlement_locus="bank",
        )
        assert false_hyp is False
        assert false_prereqs == []


def test_6_single_turn_policy_waiver_banner_and_exception_approval_lock(tmp_path):
    stage1_text = (
        "- **交易角色与资金链路**：境外买方 → 香港持牌子公司 → 境内出口商银行账户\n"
        "- **货物流与贸易方式**：0110 一般贸易\n"
        "- **已核实前提**：香港持牌子公司持有 MSO 牌照\n"
        "- **待厘清关键变量**：是否取得内部例外审批"
    )
    cards_body = json.dumps(
        {
            "final_answer": "仅从外部法规与合作银行准入看，具备完整贸易单证时可附条件办理。",
            "assessment_issues": [
                {
                    "summary": "该业务触及机构内部行业限制口径，须履行例外审批",
                    "issue_category": "内部制度例外",
                    "basis": "disclosed_activity",
                    "risk_domain": "control_ops_and_governance",
                    "liability_bearer": "our_licensed_entity",
                    "gate_effect": "commercial_mitigation",
                    "owner_role": "mlro_compliance",
                    "statutory_block": False,
                    "evidence_refs": ["机构内部口径"],
                }
            ],
            "client_advisories": [],
            "fact_proposals": [],
        },
        ensure_ascii=False,
    )

    seen_contexts = []

    async def provider(request):
        payload = json.loads(request.content)
        sys_msg = payload["messages"][0]["content"]
        if "\n本地只读资料\n" in sys_msg:
            frame = json.loads(sys_msg.split("\n本地只读资料\n", 1)[1].split("\n多轮状态继承纪律", 1)[0].split("\n本轮输出要求：", 1)[0])
            seen_contexts.append(frame)
        if payload.get("stream"):
            return httpx.Response(200, stream=_Stage1Stream(stage1_text))
        if "独立深度核验" in sys_msg:
            return httpx.Response(200, json={"choices": [{"message": {"content": cards_body}, "finish_reason": "stop"}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"review_notes":[]}'}, "finish_reason": "stop"}]})

    app = _make_app(tmp_path, "policy-waiver", provider)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        wid = client.post("/api/workspaces", json={"name": "机构甲口径豁免验证"}).json()["id"]
        presets = {p["preset_id"]: p["draft"] for p in client.get("/api/onboarding/presets").json()["presets"]}
        commit_res = client.post(
            f"/api/workspaces/{wid}/profile-snapshot/commit",
            json={**presets["hk_mso"], "change_basis": "建档确认"},
        ).json()
        eid = client.get(f"/api/workspaces/{wid}/records").json()["entities"][0]["id"]

        pol_title = "二手设备类贸易暂停受理内部要求"
        pol = client.post(
            f"/api/workspaces/{wid}/private-knowledge",
            json={
                "source_tier": "org_house_view",
                "title": pol_title,
                "body": "本机构内部暂停受理二手工程机械设备相关跨境收付。",
                "applicability_conditions": "香港跨境收付业务",
                "jurisdiction": "HK",
                "entity_id": eid,
                "review_due_date": (date.today() + timedelta(days=90)).isoformat(),
                "provenance": "synthetic",
            },
        )
        assert pol.status_code == 200
        pid = pol.json()["id"]

        sid = client.post("/api/sessions", json={"title": "口径豁免测算", "workspace_id": wid}).json()["id"]
        resp = client.post(
            f"/api/sessions/{sid}/chat",
            json={
                "text": "香港收款处理二手工程机械出口货款，仅测算外部法规与合作银行准入条件。",
                "provenance": "synthetic",
                "waived_policy_ids": [pid],
            },
        )
        assert resp.status_code == 200

        # Waived policy is removed from hard private knowledge constraints
        assert seen_contexts
        assert all(
            pid not in [p["id"] for p in ctx.get("workspace_private_knowledge", [])]
            for ctx in seen_contexts
        )

        # Persisted answer deterministically starts with exact waiver banner
        expected_prefix = (
            f"【内部口径豁免测算】本轮未适用内部审单要求：《{pol_title}》。"
            "以下分析仅反映外部法规与合作机构准入条件，不作为常规业务准入依据。"
        )
        snap = client.get(f"/api/sessions/{sid}").json()
        turn = snap["turns"][0]
        assert turn["answer"].splitlines()[0] == expected_prefix
        assert json.loads(turn["waived_policy_ids_json"]) == [pid]
        assert turn["profile_snapshot_id"] == commit_res["snapshot_id"]

        # Promote to assessment -> contains_policy_waiver == 1
        aid = client.post(
            f"/api/turns/{turn['id']}/promote",
            json={"entity_ids": [eid]},
        ).json()["id"]
        asmt = client.get(f"/api/assessments/{aid}").json()
        assert asmt["contains_policy_waiver"] == 1
        assert asmt["profile_snapshot_id"] == commit_res["snapshot_id"]
        assert asmt["profile_snapshot_label"] == commit_res["display_label"]
        iid = asmt["issues"][0]["id"]

        # Cannot finalize without exception or reject decision
        assert client.post(f"/api/assessments/{aid}/finalize").status_code == 409

        # Cannot record ordinary accept_lawful_residual_risk pass on a policy-waiver assessment
        assert (
            client.post(
                f"/api/issues/{iid}/decisions",
                json={"decision_kind": "accept_lawful_residual_risk", "rationale": "试图按常规残余风险放行"},
            ).status_code
            == 409
        )

        # Recording approve_internal_policy_exception unlocks finalization
        ok_dec = client.post(
            f"/api/issues/{iid}/decisions",
            json={"decision_kind": "approve_internal_policy_exception", "rationale": "经风控委员会特批内部制度例外"},
        )
        assert ok_dec.status_code == 200
        fin = client.post(f"/api/assessments/{aid}/finalize")
        assert fin.status_code == 200
        assert verify_snapshot(app.state.db, aid) is True


def test_7_str_confidentiality_blocks_merchant_tips_and_prevents_tipping_off(tmp_path):
    stage1_text = (
        "- **交易角色与资金链路**：境外付款方 → 香港持牌子公司结算户（当前挂账待查）\n"
        "- **货物流与贸易方式**：涉疑异常资金入账\n"
        "- **已核实前提**：已向 JFIU 提交 STR 并收到不同意处理书（LNC）\n"
        "- **待厘清关键变量**：核心涉疑处置约束已明确"
    )
    # Even if model tries to emit client_advisories, backend must strip them completely
    cards_body = json.dumps(
        {
            "final_answer": "严禁向商户透露 STR 报送与 JFIU 协查状态，亦不可盲目原路退汇，须严格按不同意处理书范围暂缓处置并由合规负责人统一对接。",
            "assessment_issues": [
                {
                    "summary": "严禁向客户披露可疑交易报告或协查原因，遵守禁止通风报信法定义务",
                    "issue_category": "法定保密与反通风报信",
                    "basis": "disclosed_activity",
                    "prohibition_basis": "act",
                    "risk_domain": "aml_sanctions_tbml",
                    "liability_bearer": "our_licensed_entity",
                    "gate_effect": "hard_block",
                    "owner_role": "mlro_compliance",
                    "statutory_block": True,
                    "evidence_refs": ["香港有组织及严重罪行条例反通风报信条款"],
                }
            ],
            "client_advisories": [
                {
                    "summary": "模型误生成的对客沟通话术",
                    "merchant_impact": "应被后端硬性阻断",
                    "suggested_client_adjustment": "不可展示",
                }
            ],
            "fact_proposals": [],
        },
        ensure_ascii=False,
    )

    seen_prompts = []

    async def provider(request):
        payload = json.loads(request.content)
        sys_msg = payload["messages"][0]["content"]
        seen_prompts.append(sys_msg)
        if payload.get("stream"):
            return httpx.Response(200, stream=_Stage1Stream(stage1_text))
        if "独立深度核验" in sys_msg:
            return httpx.Response(200, json={"choices": [{"message": {"content": cards_body}, "finish_reason": "stop"}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"review_notes":[]}'}, "finish_reason": "stop"}]})

    app = _make_app(tmp_path, "str-guard", provider)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        wid = client.post("/api/workspaces", json={"name": "机构甲涉疑保密验证"}).json()["id"]
        sid = client.post("/api/sessions", json={"title": "STR 事中处置", "workspace_id": wid}).json()["id"]

        resp = client.post(
            f"/api/sessions/{sid}/chat",
            json={
                "text": "我们已就某笔入账向 JFIU 提交可疑交易报告（STR）并收到不同意处理书（LNC），商户不断催款询问资金去向，怎么回复商户以及能否原路退汇？",
                "provenance": "synthetic",
            },
        )
        assert resp.status_code == 200
        events = dict(_parse_sse(resp.text))
        s2 = events["stage2_done"]
        assert s2["confidentiality_mode"] == "str_confidential"
        assert s2["client_advisories"] == []
        assert s2["merchant_tips"] == []
        assert s2["merchant_tips_notice"] == STR_CONFIDENTIAL_NOTICE

        turn = client.get(f"/api/sessions/{sid}").json()["turns"][0]
        assert turn["confidentiality_mode"] == "str_confidential"
        assert any("反通风报信" in p and "不同意处理书" in p for p in seen_prompts)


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
def test_8a_merchant_brief_34_sensitive_counterexamples_still_blocked(source, term):
    with closing(open_db()) as db:
        with atomic(db):
            db.execute("INSERT INTO workspaces(id,name) VALUES ('w','机构甲')")
            db.execute("INSERT INTO entities(id,workspace_id,name) VALUES ('e','w','香港持牌子公司')")
            db.execute(
                "INSERT INTO assessments(id,workspace_id,assessment_date,snapshot_json) VALUES ('a','w','2026-12-09',?)",
                (
                    json.dumps(
                        {
                            "question": "合成测试",
                            "answer": "合成答复",
                            "client_advisories": [{"summary": term if source == "advisory" else "请核对贸易单证"}],
                            "merchant_doc_requests": ["商业发票"],
                        },
                        ensure_ascii=False,
                    ),
                ),
            )
            db.execute(
                "INSERT INTO assessment_issues(id,workspace_id,assessment_id,entity_id,issue_category,"
                "statutory_block,severity,evidence_sufficiency,action_priority,"
                "risk_domain,liability_bearer,gate_effect,owner_role) "
                "VALUES ('i','w','a','e','核对',0,'low','sufficient','low',"
                "'control_ops_and_governance','our_licensed_entity','routine_check','ops_audit')"
            )
        finalize_assessment(db, "a")
        form = Export(audience="merchant_brief", merchant_doc_requests=[term] if source == "request" else [])
        with pytest.raises(HTTPException) as exc:
            export_text(db, "a", form, ["合成名单甲"])
        assert exc.value.status_code == 403


def test_8b_merchant_authorizer_denies_new_tables_and_proposal_route_guards(tmp_path):
    app = _make_app(tmp_path, "auth-and-routes", lambda req: httpx.Response(200, json={"choices": []}))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        wid = client.post("/api/workspaces", json={"name": "机构甲白名单与提案验证"}).json()["id"]
        presets = {p["preset_id"]: p["draft"] for p in client.get("/api/onboarding/presets").json()["presets"]}
        client.post(
            f"/api/workspaces/{wid}/profile-snapshot/commit",
            json={**presets["hk_mso"], "change_basis": "白名单验证建档"},
        )
        assert client.put(f"/api/workspaces/{wid}/risk-controls", json={
            "control_capabilities": {"sanctions_screening": "verified_effective"}
        }).status_code == 422
        rc_put = client.put(
            f"/api/workspaces/{wid}/risk-controls",
            json={
                "control_capabilities": {
                    "sanctions_screening": "live_unverified",
                    "shipping_doc_screening": "live_unverified",
                    "cross_merchant_linkage": "live_unverified",
                    "post_tx_category_drift": "live_unverified",
                    "str_reporting": "live_unverified",
                }
            },
        )
        assert rc_put.status_code == 200
        recs = client.get(f"/api/workspaces/{wid}/records").json()
        eid = recs["entities"][0]["id"]
        acc_id = recs["accounts"][0]["id"]

        # 1. Verify merchant_projection set_authorizer strictly denies reading org_profile_snapshots & workspace_risk_controls
        db = app.state.db
        with atomic(db):
            db.execute(
                "INSERT INTO assessments(id,workspace_id,assessment_date,snapshot_json) VALUES ('a-wl',?,'2026-12-09',?)",
                (
                    wid,
                    json.dumps(
                        {
                            "question": "正常出口收汇",
                            "answer": "正常办理",
                            "client_advisories": [{"summary": "请提前备齐商业发票与提单"}],
                            "merchant_doc_requests": ["商业发票", "海运提单"],
                        },
                        ensure_ascii=False,
                    ),
                ),
            )
            db.execute(
                "INSERT INTO assessment_issues(id,workspace_id,assessment_id,entity_id,issue_category,"
                "statutory_block,severity,evidence_sufficiency,action_priority,"
                "risk_domain,liability_bearer,gate_effect,owner_role) "
                "VALUES ('i-wl',?,'a-wl',?,'核对',0,'low','sufficient','low',"
                "'control_ops_and_governance','our_licensed_entity','routine_check','ops_audit')",
                (wid, eid),
            )
        finalize_assessment(db, "a-wl")

        with db.merchant_projection():
            with pytest.raises(sqlite3.DatabaseError):
                db.execute("SELECT * FROM org_profile_snapshots").fetchall()
            with pytest.raises(sqlite3.DatabaseError):
                db.execute("SELECT * FROM workspace_risk_controls").fetchall()

        brief = client.post(f"/api/assessments/a-wl/export", json={"audience": "merchant_brief"})
        assert brief.status_code == 200
        assert "商业发票" in brief.json()["text"]

        # 2. Verify 4-way proposal routing blocks direct HTTP confirm into Layer 1 formal tables
        sid = client.post("/api/sessions", json={"title": "提案分流验证", "workspace_id": wid}).json()["id"]
        with atomic(db):
            db.execute("INSERT INTO messages(id,session_id,role,body) VALUES ('m-r1',?,'user','补全条款')", (sid,))

        # 2a. Filling existing unknown account attribute -> classified as profile_unknown_fill -> HTTP confirm rejected (409)
        pid_fill = stage_package(
            db,
            sid,
            {
                "objects": [
                    {
                        "ref": "@f_setoff",
                        "kind": "fact",
                        "fields": {
                            "account_id": acc_id,
                            "field_name": "setoff_waived_status",
                            "value": "waived",
                            "state_layer": "observed",
                            "epistemic_status": "claimed",
                        },
                    }
                ]
            },
            "m-r1",
            turn_mode="review",
        )
        route_fill = db.execute("SELECT proposal_route FROM fact_proposals WHERE id=?", (pid_fill,)).fetchone()[0]
        assert route_fill == "profile_unknown_fill"
        assert client.post(f"/api/proposals/{pid_fill}/confirm").status_code == 409

        # 2b. Proposing a new unopened partner/account -> classified as planned_todo -> HTTP confirm rejected (409)
        pid_new = stage_package(
            db,
            sid,
            {
                "objects": [
                    {
                        "ref": "@ent_new",
                        "kind": "entity",
                        "fields": {"name": "拟引入外部持牌合作方", "entity_kind": "licensed_psp", "jurisdiction": "SG"},
                    }
                ]
            },
            "m-r1",
            turn_mode="review",
        )
        route_new = db.execute("SELECT proposal_route FROM fact_proposals WHERE id=?", (pid_new,)).fetchone()[0]
        assert route_new == "planned_todo"
        assert client.post(f"/api/proposals/{pid_new}/confirm").status_code == 409
        assert len(client.get(f"/api/workspaces/{wid}/records").json()["entities"]) == 1


def test_10_four_way_proposal_routing_persistence_bridges(tmp_path):
    async def handler(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

    app = _make_app(tmp_path, "proposal-bridges", handler)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        wid = client.post("/api/workspaces", json={"name": "机构丙"}).json()["id"]
        preset = next(p for p in client.get("/api/onboarding/presets").json()["presets"] if p["preset_id"] == "hk_mso")
        commit_r = client.post(
            f"/api/workspaces/{wid}/profile-snapshot/commit",
            json={**preset["draft"], "change_basis": "机构档案初始配置核对启用"},
        )
        assert commit_r.status_code == 200
        recs = client.get(f"/api/workspaces/{wid}/records").json()
        eid = recs["entities"][0]["id"]
        acc_id = recs["accounts"][0]["id"]

        sid = client.post("/api/sessions", json={"title": "四路提案持久化", "workspace_id": wid}).json()["id"]
        db = app.state.db
        with atomic(db):
            db.execute("INSERT INTO messages(id,session_id,role,body) VALUES ('m-b1',?,'user','补全与归类')", (sid,))

        # 1. profile_unknown_fill -> snapshot commit with source_proposal_id marks proposal confirmed
        pid_fill = stage_package(
            db,
            sid,
            {
                "objects": [
                    {
                        "ref": "@f_setoff",
                        "kind": "fact",
                        "fields": {
                            "account_id": acc_id,
                            "field_name": "setoff_waived_status",
                            "value": "waived",
                            "state_layer": "observed",
                            "epistemic_status": "claimed",
                        },
                    }
                ]
            },
            "m-b1",
            turn_mode="review",
        )
        acc_row = recs["accounts"][0]
        snap_r = client.post(
            f"/api/workspaces/{wid}/profile-snapshot/commit",
            json={
                "mode": "patch",
                "accounts": [
                    {
                        "id": acc_id,
                        "name": acc_row["name"],
                        "account_kind": acc_row["account_kind"],
                        "legal_holder_entity_id": acc_row["legal_holder_entity_id"],
                        "instruction_controller_entity_id": acc_row["instruction_controller_entity_id"],
                        "legal_ownership_status": acc_row["legal_ownership_status"],
                        "setoff_waived_status": "waived",
                        "channel_status": acc_row["channel_status"],
                        "correspondent_bank": acc_row["correspondent_bank"],
                        "is_active": True,
                    }
                ],
                "change_basis": "核对开户协议补全银行抵销权放弃状态",
                "source_proposal_id": pid_fill,
            },
        )
        assert snap_r.status_code == 200
        assert snap_r.json()["confirmed_proposal_id"] == pid_fill
        assert db.execute("SELECT status FROM fact_proposals WHERE id=?", (pid_fill,)).fetchone()[0] == "confirmed"
        assert db.execute("SELECT setoff_waived_status FROM accounts WHERE id=?", (acc_id,)).fetchone()[0] == "waived"

        # 2. planned_todo -> POST /api/proposals/{pid}/route (to_todo) writes planned fact without polluting Layer 1
        pid_todo = stage_package(
            db,
            sid,
            {
                "objects": [
                    {
                        "ref": "@ent_sg",
                        "kind": "entity",
                        "fields": {"name": "拟筹备新加坡合作机构", "entity_kind": "licensed_psp", "jurisdiction": "SG"},
                    }
                ]
            },
            "m-b1",
            turn_mode="design_sandbox",
        )
        todo_r = client.post(
            f"/api/proposals/{pid_todo}/route",
            json={"action": "to_todo", "note": "待法务评估合作协议"},
        )
        assert todo_r.status_code == 200
        assert todo_r.json()["planned_fact_id"]
        assert db.execute("SELECT status FROM fact_proposals WHERE id=?", (pid_todo,)).fetchone()[0] == "confirmed"
        recs_after_todo = client.get(f"/api/workspaces/{wid}/records").json()
        assert len(recs_after_todo["entities"]) == 1  # Layer 1 untouched
        assert any(f["field_name"] == "planned_todo" and f["state_layer"] == "planned" for f in recs_after_todo["facts"])

        # 3. internal_policy -> POST /api/proposals/{pid}/route (to_internal_policy) writes private_knowledge
        pid_policy = stage_package(
            db,
            sid,
            {
                "objects": [
                    {
                        "ref": "@ctrl_1",
                        "kind": "control",
                        "fields": {
                            "name": "二手机械单笔超额人工复核",
                            "scope_desc": "二手机械单笔超过五万美元须提交人工审单复核",
                            "implementation_status": "designed",
                        },
                    }
                ]
            },
            "m-b1",
            turn_mode="review",
        )
        pol_r = client.post(
            f"/api/proposals/{pid_policy}/route",
            json={"action": "to_internal_policy", "jurisdiction": "HK"},
        )
        assert pol_r.status_code == 200
        assert pol_r.json()["private_knowledge_id"]
        assert db.execute("SELECT status FROM fact_proposals WHERE id=?", (pid_policy,)).fetchone()[0] == "confirmed"
        pk_rows = client.get(f"/api/workspaces/{wid}/private-knowledge").json()
        assert any(r["id"] == pol_r.json()["private_knowledge_id"] and r["source_tier"] == "org_house_view" for r in pk_rows)

        # 4. active_corridor -> POST /api/proposals/{pid}/confirm writes corridor cleanly
        pid_corr = stage_package(
            db,
            sid,
            {
                "objects": [
                    {
                        "ref": "@cor_1",
                        "kind": "corridor",
                        "fields": {"name": "欧盟至香港货款直付路径", "owner_entity_id": eid},
                    }
                ]
            },
            "m-b1",
            turn_mode="review",
        )
        corr_r = client.post(f"/api/proposals/{pid_corr}/confirm")
        assert corr_r.status_code == 200
        assert db.execute("SELECT status FROM fact_proposals WHERE id=?", (pid_corr,)).fetchone()[0] == "confirmed"
        assert len(client.get(f"/api/workspaces/{wid}/records").json()["corridors"]) == 1
