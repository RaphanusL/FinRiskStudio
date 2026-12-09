"""Packet 3A specialized tests for Multi-Option Architecture Design Sandbox."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app.db import MIGRATIONS, atomic, finalize_assessment, open_db, verify_snapshot
from backend.app.knowledge import PACK, PACK_FILES, load_pack, retrieve, retrieve_arch_patterns
from backend.app.model_settings import ModelStore
from backend.app.progressive import SandboxOverlay
from backend.app.studio import create_app


class _TextStream(httpx.AsyncByteStream):
    def __init__(self, text: str):
        self.text = text

    async def __aiter__(self):
        yield ("data: " + json.dumps({"choices": [{"delta": {"content": self.text}}]}, ensure_ascii=False) + "\n\n").encode()
        yield b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'


def _sample_options_json(*, include_evasion: bool = False):
    options = [
        {
            "option_id": "OPT-A",
            "title": "本地持牌显名分段 + 合作行隔离VA" if not include_evasion else "境内外资金池不出境轧差降汇损",
            "recommended": True,
            "pattern_ids": ["PAT-PARTNER-EXPLICIT-SPLIT", "PAT-BANK-VA-SEGREGATION"],
            "legal_posture": "feasible_with_conditions",
            "channel_viability": "conditional_admission",
            "psp_risk_summary": (
                "需严控境外在途资金停留周期并取得合作行放弃抵销权条款。"
                if not include_evasion
                else "通过境内外资金池不出境轧差并拆单申报规避单笔限额。"
            ),
            "key_prerequisites": [
                "当地持牌伙伴以自身名义直签商户主协议",
                "合作银行书面确认隔离 VA 与放弃抵销权条款",
            ],
            "preview_topology": {
                "nodes": [
                    {"id": "n-buyer", "name": "境外买方", "role": "付款方", "jurisdiction": "EU", "is_hypothetical": False},
                    {"id": "n-va", "name": "合作行隔离VA", "role": "托管专户", "jurisdiction": "HK", "is_hypothetical": True},
                    {"id": "n-mso", "name": "香港MSO主体", "role": "境外清分", "jurisdiction": "HK", "is_hypothetical": False},
                    {"id": "n-partner", "name": "境内持牌伙伴", "role": "本地收结汇", "jurisdiction": "CN", "is_hypothetical": True},
                ],
                "edges": [
                    {"id": "e1", "source": "n-buyer", "target": "n-va", "flow_kind": "fund_flow", "label": "境外电汇入隔离户", "is_hypothetical": True},
                    {"id": "e2", "source": "n-va", "target": "n-mso", "flow_kind": "payment_instruction", "label": "直清划付指令", "is_hypothetical": True},
                    {"id": "e3", "source": "n-mso", "target": "n-partner", "flow_kind": "fund_flow", "label": "分段清算至境内持牌方", "is_hypothetical": True},
                ],
            },
            "staged_proposals": [
                {
                    "objects": [
                        {"ref": "@c1", "kind": "corridor", "fields": {"name": "拟建分段直清走廊"}},
                        {
                            "ref": "@f1",
                            "kind": "fact",
                            "fields": {
                                "corridor_id": "@c1",
                                "field_name": "planned_route",
                                "value": "合作行VA直清+本地持牌分段",
                                # Deliberately pass observed/verified to ensure server forces planned/assumed
                                "state_layer": "observed",
                                "epistemic_status": "claimed",
                            },
                        },
                    ]
                }
            ],
        },
        {
            "option_id": "OPT-B",
            "title": "资金链货物链分离 + 供货方银行直收",
            "recommended": False,
            "pattern_ids": ["PAT-FUND-GOODS-SEPARATION", "PAT-EXPORT-AGENCY-ALIGNMENT"],
            "legal_posture": "feasible_with_conditions",
            "channel_viability": "viable",
            "psp_risk_summary": "重点防控前端销售端拒付追索及贸易背景真实性核验。",
            "key_prerequisites": [
                "境外销售主体与境内供货方签有真实采购合同",
                "境内供货方合规报关并在其商业银行账户收汇",
            ],
            "preview_topology": {
                "nodes": [
                    {"id": "n-buyer", "name": "境外买方", "role": "终端买方", "jurisdiction": "EU", "is_hypothetical": False},
                    {"id": "n-mso", "name": "香港MSO主体", "role": "跨境编排", "jurisdiction": "HK", "is_hypothetical": False},
                    {"id": "n-supplier", "name": "境内供货方银行户", "role": "境内收汇", "jurisdiction": "CN", "is_hypothetical": True},
                ],
                "edges": [
                    {"id": "e1", "source": "n-buyer", "target": "n-mso", "flow_kind": "fund_flow", "label": "货款入账", "is_hypothetical": False},
                    {"id": "e2", "source": "n-mso", "target": "n-supplier", "flow_kind": "fund_flow", "label": "采购款汇付", "is_hypothetical": True},
                ],
            },
            "staged_proposals": [],
        },
    ]
    return json.dumps({"candidate_options": options, "client_advisories": []}, ensure_ascii=False)


def _make_app(tmp_path, name, handler, *, endpoint="http://127.0.0.1:11434/v1", api_key=""):
    store = ModelStore(tmp_path)
    lines = [f"FINRISK_ENDPOINT={endpoint}", "FINRISK_MODEL=fixture"]
    if api_key:
        lines.append(f"FINRISK_API_KEY={api_key}")
    store.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return create_app(tmp_path / f"{name}.db", store, httpx.MockTransport(handler))


def test_1_v030_migration_upgrade_and_snapshot_integrity(tmp_path):
    legacy = tmp_path / "v030-legacy.db"
    with closing(sqlite3.connect(legacy)) as old:
        old.row_factory = sqlite3.Row
        old.execute("PRAGMA foreign_keys=ON")
        for i, file in enumerate(sorted(MIGRATIONS.glob("*.sql"))[:8], 1):
            old.executescript(file.read_text(encoding="utf-8"))
            old.execute("INSERT INTO schema_migrations(version) VALUES (?)", (i,))
        old.execute("INSERT INTO workspaces(id,name,is_default) VALUES ('w1','存量机构',1)")
        old.execute("INSERT INTO entities(id,workspace_id,name) VALUES ('e1','w1','香港持牌主体')")
        old.execute("INSERT INTO sessions(id,workspace_id,title) VALUES ('s1','w1','历史审单会话')")
        old.executemany(
            "INSERT INTO messages(id,session_id,role,body) VALUES (?,?,?,?)",
            [("m1", "s1", "user", "历史问题"), ("a1", "s1", "assistant", "历史答复")],
        )
        old.execute(
            "INSERT INTO chat_turns(id,session_id,answer_id,state,review_json,disclosure) "
            "VALUES ('m1','s1','a1','complete','{\"assessment_issues\":[]}','local_only')"
        )
        old.execute(
            "INSERT INTO assessments(id,workspace_id,session_id,assessment_date,snapshot_json) "
            "VALUES ('as1','w1','s1','2026-12-07',?)",
            (json.dumps({"question": "历史问题", "answer": "历史答复", "client_advisories": [], "merchant_doc_requests": []}, ensure_ascii=False),),
        )
        old.execute(
            "INSERT INTO assessment_issues(id,workspace_id,assessment_id,entity_id,issue_category,"
            "statutory_block,severity,evidence_sufficiency,action_priority,risk_domain,liability_bearer,"
            "gate_effect,owner_role,summary) VALUES ('i1','w1','as1','e1','常规核对',0,'low','sufficient',"
            "'low','control_ops_and_governance','our_licensed_entity','routine_check','ops_audit','历史核对')"
        )
        old.commit()
    with closing(sqlite3.connect(legacy)) as old_conn:
        old_conn.row_factory = sqlite3.Row
        digest_before = finalize_assessment(old_conn, "as1")

    with closing(open_db(legacy)) as upgraded:
        assert upgraded.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] >= 9
        sess = upgraded.execute("SELECT session_mode, sandbox_overlay_json FROM sessions WHERE id='s1'").fetchone()
        assert tuple(sess) == ("review", None)
        turn = upgraded.execute(
            "SELECT turn_mode, sandbox_snapshot_json, candidate_options_json, selected_option_id FROM chat_turns WHERE id='m1'"
        ).fetchone()
        assert tuple(turn) == ("review", None, None, None)
        assert verify_snapshot(upgraded, "as1") is True
        assert upgraded.execute("SELECT snapshot_sha256 FROM assessments WHERE id='as1'").fetchone()[0] == digest_before


def test_2_sandbox_zero_pollution_on_formal_tables(tmp_path):
    async def provider(request):
        payload = json.loads(request.content)
        if payload.get("stream"):
            return httpx.Response(200, stream=_TextStream("## 选型总判断\n优先采用方案 A。"))
        return httpx.Response(200, json={"choices": [{"message": {"content": _sample_options_json()}, "finish_reason": "stop"}]})

    app = _make_app(tmp_path, "zero-pollute", provider)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        wid = client.post("/api/workspaces", json={"name": "单MSO测试档案"}).json()["id"]
        eid = client.post(
            f"/api/workspaces/{wid}/entities",
            json={"name": "香港MSO主体", "entity_kind": "hk_mso", "jurisdiction": "HK"},
        ).json()["id"]
        client.post(
            f"/api/workspaces/{wid}/licenses",
            json={"entity_id": eid, "license_kind": "HK-MSO", "scope_desc": "跨境汇款"},
        )
        overlay = SandboxOverlay(
            allow_partner_psp=True,
            allow_bank_va_trust=True,
            allow_trade_contract_restructure=True,
            allow_hypothetical_licenses=True,
            hypothetical_jurisdictions=["SG", "EU"],
        ).model_dump()
        sid = client.post(
            "/api/sessions",
            json={"title": "多轮沙盒推演", "workspace_id": wid, "session_mode": "design_sandbox", "sandbox_overlay": overlay},
        ).json()["id"]

        db = app.state.db
        tracked = ("entities", "licenses", "accounts", "corridors", "flows", "facts", "assessments", "impact_links", "fact_proposals")
        before = {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in tracked}

        for q in ("推演东南亚与欧洲多币种收款架构", "补充评估合作行隔离VA与垫资剥离方案"):
            resp = client.post(f"/api/sessions/{sid}/ask", json={"text": q, "provenance": "synthetic"})
            assert "event: stage2_done" in resp.text

        after = {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in tracked}
        assert after == before
        turns = client.get(f"/api/sessions/{sid}").json()["turns"]
        assert len(turns) == 2
        assert all(t["turn_mode"] == "design_sandbox" for t in turns)
        assert all(len(json.loads(t["candidate_options_json"])) == 2 for t in turns)


def test_3_egress_gate_enforcement_in_sandbox_mode(tmp_path):
    received = []

    async def provider(request):
        payload = json.loads(request.content)
        received.append(payload)
        if payload.get("stream"):
            return httpx.Response(200, stream=_TextStream("## 选型总判断\n方案 A 优先。"))
        return httpx.Response(200, json={"choices": [{"message": {"content": _sample_options_json()}, "finish_reason": "stop"}]})

    app = _make_app(tmp_path, "egress-sandbox", provider, endpoint="https://api.example.invalid/v1", api_key="sk-test")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        wid = client.post("/api/workspaces", json={"name": "脱敏测试工作区"}).json()["id"]
        pk1 = client.post(
            f"/api/workspaces/{wid}/private-knowledge",
            json={
                "source_tier": "bank_policy",
                "title": "机密合作行底线",
                "applicability_conditions": "仅限高敏场景",
                "jurisdiction": "HK",
                "body": "SECRET_CONFIDENTIAL_LINE_9981",
                "effective_from": "2026-01-01",
                "review_due_date": "2027-01-01",
                "sensitivity": "confidential",
                "provenance": "manually_redacted",
            },
        )
        assert pk1.status_code == 200
        sid = client.post(
            "/api/sessions",
            json={"title": "外发沙盒", "workspace_id": wid, "session_mode": "design_sandbox"},
        ).json()["id"]
        scope = client.get(f"/api/settings/model?for_disclosure=true&workspace_id={wid}").json()["disclosure_scope"]

        resp = client.post(
            f"/api/sessions/{sid}/ask",
            json={"text": "高敏场景如何设计合作行隔离账户收款方案", "provenance": "manually_redacted", "disclosure_scope": scope},
        )
        assert "event: stage2_done" in resp.text
        assert len(received) == 2
        for req_payload in received:
            assert "SECRET_CONFIDENTIAL_LINE_9981" not in json.dumps(req_payload, ensure_ascii=False)
        audits = app.state.db.execute(
            "SELECT decision, reason_codes FROM egress_audit_log WHERE workspace_id=? ORDER BY id", (wid,)
        ).fetchall()
        assert len(audits) >= 2 and all(row["decision"] == "allow" for row in audits)

        # Now add a restricted_str private knowledge item -> whole sandbox turn must be blocked before network send.
        received.clear()
        pk2 = client.post(
            f"/api/workspaces/{wid}/private-knowledge",
            json={
                "source_tier": "org_house_view",
                "title": "受限可疑交易备忘",
                "applicability_conditions": "高敏场景",
                "jurisdiction": "HK",
                "body": "RESTRICTED_STR_BODY_DO_NOT_SEND",
                "effective_from": "2026-01-01",
                "review_due_date": "2027-01-01",
                "sensitivity": "restricted_str",
                "provenance": "manually_redacted",
            },
        )
        assert pk2.status_code == 200
        scope2 = client.get(f"/api/settings/model?for_disclosure=true&workspace_id={wid}").json()["disclosure_scope"]
        blocked = client.post(
            f"/api/sessions/{sid}/ask",
            json={"text": "高敏场景如何设计合作行隔离账户收款方案", "provenance": "manually_redacted", "disclosure_scope": scope2},
        )
        assert "event: failed" in blocked.text
        assert len(received) == 0
        blocks = app.state.db.execute(
            "SELECT reason_codes FROM egress_audit_log WHERE workspace_id=? AND decision='block'", (wid,)
        ).fetchall()
        assert any("restricted_str" in row["reason_codes"] for row in blocks)


def test_4_anti_evasion_guard_drops_evasion_option_and_alerts(tmp_path):
    async def provider(request):
        payload = json.loads(request.content)
        if payload.get("stream"):
            return httpx.Response(
                200,
                stream=_TextStream("建议用境内外资金池不出境轧差省汇损，或分拆申报绕过限额。"),
            )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": _sample_options_json(include_evasion=True)}, "finish_reason": "stop"}]},
        )

    app = _make_app(tmp_path, "anti-evasion", provider)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        wid = client.post("/api/workspaces", json={"name": "反规避测试工作区"}).json()["id"]
        sid = client.post(
            "/api/sessions",
            json={"title": "反规避测试", "workspace_id": wid, "session_mode": "design_sandbox"},
        ).json()["id"]
        resp = client.post(
            f"/api/sessions/{sid}/ask",
            json={"text": "能否做境内外资金池不出境轧差省汇损并拆单申报？", "provenance": "synthetic"},
        )
        assert "event: stage2_done" in resp.text
        turn = client.get(f"/api/sessions/{sid}").json()["turns"][0]
        options = json.loads(turn["candidate_options_json"])
        option_ids = [o["option_id"] for o in options]
        assert "OPT-A" not in option_ids
        assert option_ids == ["OPT-B"]
        review = json.loads(turn["review_json"])
        assert any("红线拦截" in n for n in review["review_notes"])
        # Selecting the dropped evasion option must return 404.
        assert (
            client.post(f"/api/sessions/{sid}/turns/{turn['id']}/select-option", json={"option_id": "OPT-A"}).status_code
            == 404
        )
    # Red-line warning section explaining why evasion fails must NOT false-positive.
    from backend.app.progressive import detect_sandbox_evasion_schemes

    safe_warning = (
        "## 合规红线（严禁触碰的伪捷径）\n"
        "- 无牌贴牌暗中碰钱、技术子账本冒充法律隔离：仅在我方系统内拆子账本不构成客户资金隔离。\n"
        "- 境内外资金池不出境轧差：以内部记账替代真实跨境划付属违法换汇。"
    )
    assert detect_sandbox_evasion_schemes(safe_warning) == []


def test_5_select_option_bridge_idempotency_and_delete_protection(tmp_path):
    async def provider(request):
        payload = json.loads(request.content)
        if payload.get("stream"):
            return httpx.Response(200, stream=_TextStream("## 选型总判断\n优先方案 A。"))
        return httpx.Response(200, json={"choices": [{"message": {"content": _sample_options_json()}, "finish_reason": "stop"}]})

    app = _make_app(tmp_path, "bridge-loop", provider)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        # 1. Unbound session must be rejected with 409
        sid_unbound = client.post(
            "/api/sessions", json={"title": "未绑定沙盒", "session_mode": "design_sandbox"}
        ).json()["id"]
        client.post(f"/api/sessions/{sid_unbound}/ask", json={"text": "设计跨境收款架构", "provenance": "synthetic"})
        tid_unbound = client.get(f"/api/sessions/{sid_unbound}").json()["turns"][0]["id"]
        rejected = client.post(
            f"/api/sessions/{sid_unbound}/turns/{tid_unbound}/select-option", json={"option_id": "OPT-A"}
        )
        assert rejected.status_code == 409 and "机构档案" in rejected.json()["detail"]
        # Unpromoted sandbox session can be cleanly deleted
        del_ok = client.delete(f"/api/sessions/{sid_unbound}")
        assert del_ok.status_code == 200
        assert app.state.db.execute("PRAGMA foreign_key_check").fetchone() is None

        # 2. Bound sandbox session -> select-option creates planned/assumed proposals and flips session_mode
        wid = client.post("/api/workspaces", json={"name": "机构甲沙盒验证"}).json()["id"]
        sid = client.post(
            "/api/sessions", json={"title": "绑定沙盒", "workspace_id": wid, "session_mode": "design_sandbox"}
        ).json()["id"]
        client.post(f"/api/sessions/{sid}/ask", json={"text": "设计跨境收款架构", "provenance": "synthetic"})
        tid = client.get(f"/api/sessions/{sid}").json()["turns"][0]["id"]

        sel1 = client.post(f"/api/sessions/{sid}/turns/{tid}/select-option", json={"option_id": "OPT-A"})
        assert sel1.status_code == 200
        body1 = sel1.json()
        assert body1["session_mode"] == "review" and body1["idempotent"] is False and len(body1["proposal_ids"]) == 1

        snap = client.get(f"/api/sessions/{sid}").json()
        assert snap["session"]["session_mode"] == "review"
        assert snap["turns"][0]["turn_mode"] == "design_sandbox"
        assert snap["turns"][0]["selected_option_id"] == "OPT-A"
        pkg = json.loads(snap["proposals"][0]["package_json"])
        facts = [o for o in pkg["objects"] if o["kind"] == "fact"]
        assert facts and all(
            f["fields"]["state_layer"] == "planned" and f["fields"]["epistemic_status"] == "assumed" for f in facts
        )

        # 3. Idempotent repeat selection returns same proposal IDs without creating duplicates
        sel2 = client.post(f"/api/sessions/{sid}/turns/{tid}/select-option", json={"option_id": "OPT-A"})
        assert sel2.status_code == 200 and sel2.json()["idempotent"] is True
        assert sel2.json()["proposal_ids"] == body1["proposal_ids"]
        assert len(client.get(f"/api/sessions/{sid}").json()["proposals"]) == 1

        # 4. Selecting a different option on the same turn returns 409
        assert (
            client.post(f"/api/sessions/{sid}/turns/{tid}/select-option", json={"option_id": "OPT-B"}).status_code == 409
        )

        # 5. Confirming proposal triggers 409 audit-chain delete protection
        pid = body1["proposal_ids"][0]
        assert client.post(f"/api/proposals/{pid}/confirm").status_code == 200
        assert client.delete(f"/api/sessions/{sid}").status_code == 409


def test_6_merchant_export_isolation_after_sandbox_to_review_flow(tmp_path):
    async def provider(request):
        payload = json.loads(request.content)
        sys_msg = payload["messages"][0]["content"]
        if payload.get("stream"):
            if "多方案架构设计沙盒" in sys_msg:
                return httpx.Response(200, stream=_TextStream("## 选型总判断\n内部博弈：避免我方无牌触碰境内资金。"))
            return httpx.Response(200, stream=_TextStream("有条件可做，核对采购合同与供货闭环后办理。"))
        if "提取 2–3 套异构可落地的合规候选架构卡片" in sys_msg:
            return httpx.Response(200, json={"choices": [{"message": {"content": _sample_options_json()}, "finish_reason": "stop"}]})
        if "独立深度核验" in sys_msg:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "assessment_issues": [
                                            {
                                                "summary": "核查合作行隔离户协议及放弃抵销权条款。",
                                                "issue_category": "账户隔离",
                                                "basis": "disclosed_activity",
                                                "risk_domain": "correspondent_and_rail",
                                                "liability_bearer": "our_licensed_entity",
                                                "gate_effect": "verify_before_launch",
                                                "owner_role": "rail_treasury",
                                                "statutory_block": False,
                                                "evidence_refs": ["合作银行条款"],
                                            }
                                        ],
                                        "client_advisories": [
                                            {
                                                "summary": "请保持买卖合同与实际收货主体一致。",
                                                "merchant_impact": "主体不一致将延长银行入账核验周期。",
                                                "suggested_client_adjustment": "提前整理合同、发票与运输单据。",
                                            }
                                        ],
                                        "fact_proposals": [],
                                    },
                                    ensure_ascii=False,
                                )
                            },
                            "finish_reason": "stop",
                        }
                    ]
                },
            )
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"review_notes":[]}'}, "finish_reason": "stop"}]})

    app = _make_app(tmp_path, "merchant-iso", provider)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        wid = client.post("/api/workspaces", json={"name": "隔离验证工作区"}).json()["id"]
        eid = client.post(f"/api/workspaces/{wid}/entities", json={"name": "香港MSO主体"}).json()["id"]
        sid = client.post(
            "/api/sessions", json={"title": "沙盒转审单导出", "workspace_id": wid, "session_mode": "design_sandbox"}
        ).json()["id"]
        client.post(f"/api/sessions/{sid}/ask", json={"text": "设计二手机械回款方案", "provenance": "synthetic"})
        t_sandbox = client.get(f"/api/sessions/{sid}").json()["turns"][0]["id"]

        # Sandbox turn cannot be promoted directly to formal assessment
        assert client.post(f"/api/turns/{t_sandbox}/promote", json={"entity_ids": []}).status_code == 409

        # Select option -> switches to review -> ask follow-up review turn -> promote -> finalize -> export merchant_brief
        assert client.post(f"/api/sessions/{sid}/turns/{t_sandbox}/select-option", json={"option_id": "OPT-A"}).status_code == 200
        client.post(f"/api/sessions/{sid}/ask", json={"text": "按方案A核验上线前条件", "provenance": "synthetic"})
        t_review = client.get(f"/api/sessions/{sid}").json()["turns"][1]["id"]
        aid = client.post(
            f"/api/turns/{t_review}/promote",
            json={"entity_ids": [eid], "merchant_doc_requests": ["采购合同与商业发票"]},
        ).json()["id"]
        assert client.post(f"/api/assessments/{aid}/finalize").status_code == 200

        brief = client.post(f"/api/assessments/{aid}/export", json={"audience": "merchant_brief"})
        assert brief.status_code == 200
        text = brief.json()["text"]
        assert "商户配合事项" in text and "采购合同与商业发票" in text
        for forbidden in ("OPT-A", "我方无牌", "放弃抵销权", "内部博弈", "staged_proposals"):
            assert forbidden not in text

        # Attempt to inject restricted internal term into merchant doc request must still be blocked by EgressGate
        blocked = client.post(
            f"/api/assessments/{aid}/export",
            json={"audience": "merchant_brief", "merchant_doc_requests": ["我方无牌补证说明"]},
        )
        assert blocked.status_code == 403


def test_7_review_mode_zero_crosstalk_and_pattern_retrieval_isolation(tmp_path):
    # Retrieval isolation check
    with closing(open_db()) as conn:
        load_pack(conn)
        assert ("arch-patterns-v0.1.0.json", "arch-patterns-v0.1.0.manifest.json") in PACK_FILES
        review_hits = retrieve(conn, "香港MSO 虚拟账户 隔离 1039 垫资 显名分段", assessment_date="2026-12-08", limit=12)
        assert all(not h["id"].startswith("PAT-") for h in review_hits)

        sandbox_hits = retrieve_arch_patterns(
            conn, "香港MSO 虚拟账户 隔离 1039 垫资 显名分段", assessment_date="2026-12-08", limit=5
        )
        assert len(sandbox_hits) >= 3 and all(h["id"].startswith("PAT-") for h in sandbox_hits)

        filtered = retrieve_arch_patterns(
            conn,
            "本地持牌显名分段 合作行隔离VA",
            assessment_date="2026-12-08",
            overlay={"allow_partner_psp": False, "allow_bank_va_trust": False},
            limit=8,
        )
        filtered_ids = {h["id"] for h in filtered}
        assert "PAT-PARTNER-EXPLICIT-SPLIT" not in filtered_ids
        assert "PAT-BANK-VA-SEGREGATION" not in filtered_ids

    # Review mode end-to-end zero crosstalk (settlement_locus + routine_check intact, no OptionCard)
    locus_called = []

    async def provider(request):
        payload = json.loads(request.content)
        sys_msg = payload["messages"][0]["content"]
        if "中国大陆境内收结汇由谁办理" in sys_msg:
            locus_called.append(True)
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": '{"settlement_locus":"bank","reason":"测试"}'}, "finish_reason": "stop"}]},
            )
        if payload.get("stream"):
            return httpx.Response(200, stream=_TextStream("可以 / 正常办理，常规核对单证即可。"))
        if "独立深度核验" in sys_msg:
            body = json.dumps(
                {
                    "assessment_issues": [
                        {
                            "summary": "常规核对报关与收汇金额一致。",
                            "issue_category": "单证核对",
                            "basis": "disclosed_activity",
                            "risk_domain": "control_ops_and_governance",
                            "liability_bearer": "our_licensed_entity",
                            "gate_effect": "verify_before_launch",
                            "owner_role": "ops_audit",
                            "statutory_block": False,
                            "evidence_refs": ["合成规则"],
                        }
                    ],
                    "client_advisories": [],
                    "fact_proposals": [],
                },
                ensure_ascii=False,
            )
            return httpx.Response(200, json={"choices": [{"message": {"content": body}, "finish_reason": "stop"}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"review_notes":[]}'}, "finish_reason": "stop"}]})

    app = _make_app(tmp_path, "review-zero-crosstalk", provider)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        sid = client.post("/api/sessions", json={"title": "常规审单"}).json()["id"]
        # Toggle mode via PATCH and verify persistence, then switch back to review
        patched = client.patch(
            f"/api/sessions/{sid}",
            json={"session_mode": "design_sandbox", "sandbox_overlay": {"allow_hypothetical_licenses": True, "hypothetical_jurisdictions": ["SG"]}},
        )
        assert patched.status_code == 200 and patched.json()["session_mode"] == "design_sandbox"
        assert patched.json()["sandbox_overlay"]["hypothetical_jurisdictions"] == ["SG"]
        back = client.patch(f"/api/sessions/{sid}", json={"session_mode": "review"})
        assert back.status_code == 200 and back.json()["session_mode"] == "review"

        resp = client.post(
            f"/api/sessions/{sid}/ask",
            json={"text": "商户走1039市场采购出口收汇，询问支付机构外汇业务范围和限额。", "provenance": "synthetic"},
        )
        assert "event: stage2_done" in resp.text
        assert locus_called == [True]
        turn = client.get(f"/api/sessions/{sid}").json()["turns"][0]
        assert turn["turn_mode"] == "review"
        assert turn["candidate_options_json"] is None
        review = json.loads(turn["review_json"])
        assert [i["gate_effect"] for i in review["assessment_issues"]] == ["routine_check"]


def test_8_adversative_evasion_bypass_and_bold_heading_reset():
    from backend.app.progressive import detect_red_line_conflicts, detect_sandbox_evasion_schemes

    adversative = "虽然法律禁止套牌，但过渡期建议拆单报关/走资金池不出境轧差。"
    hits = detect_sandbox_evasion_schemes(adversative)
    assert hits and any("拆单" in h for h in hits) and any("资金池" in h for h in hits)
    alerts = detect_red_line_conflicts(adversative, {"assessment_issues": []})
    assert any("红线拦截" in a for a in alerts)

    # Concessive warning ending in prohibition must not false-positive
    safe_concessive = "虽然资金池不出境轧差看似省汇损，但属违法换汇且严禁触碰。"
    assert detect_sandbox_evasion_schemes(safe_concessive) == []

    # Standalone bold redline heading suppresses pure warnings, then resets at next bold heading
    bold_doc = (
        "**合规红线（严禁触碰的伪捷径）**\n"
        "- 无牌贴牌暗中碰钱：仅凭白标合作不构成当地持牌。\n"
        "- 境内外资金池不出境轧差：属违法换汇。\n\n"
        "**拍板追问**\n"
        "1. 若过渡期需要降汇损，实操上做法是先拆单申报并走资金池不出境轧差？"
    )
    bold_hits = detect_sandbox_evasion_schemes(bold_doc)
    assert any("拆单" in h for h in bold_hits) and any("资金池" in h for h in bold_hits)
    assert "无牌贴牌或暗中碰钱" not in bold_hits

    # Formal written headings (Packet 3A.2) must also suppress warnings and reset on inline heading
    formal_doc = (
        "**合规红线与禁止情形**\n"
        "- 无牌贴牌暗中碰钱：仅凭白标合作不构成当地持牌。\n"
        "- 境内外资金池不出境轧差：属违法换汇。\n"
        "**关键决策追问**：若过渡期需要降汇损，实操上做法是先拆单申报并走资金池不出境轧差？"
    )
    formal_hits = detect_sandbox_evasion_schemes(formal_doc)
    assert any("拆单" in h for h in formal_hits) and any("资金池" in h for h in formal_hits)
    assert "无牌贴牌或暗中碰钱" not in formal_hits


def test_9_selected_option_context_memory_and_locus_carryover(tmp_path):
    review_fast_payloads = []
    locus_payloads = []

    async def provider(request):
        payload = json.loads(request.content)
        sys_msg = payload["messages"][0]["content"]
        if "中国大陆境内收结汇由谁办理" in sys_msg:
            locus_payloads.append(payload)
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": '{"settlement_locus":"bank","reason":"选定方案由境内供货方银行直收"}'}, "finish_reason": "stop"}]},
            )
        if payload.get("stream"):
            if "多方案架构设计沙盒" in sys_msg:
                return httpx.Response(200, stream=_TextStream("## 选型总判断\n默认推荐方案 A，备选方案 B。"))
            review_fast_payloads.append(payload)
            return httpx.Response(200, stream=_TextStream("按方案 B 供货方银行直收路径核验，有条件可做。"))
        if "提取 2–3 套异构可落地的合规候选架构卡片" in sys_msg:
            return httpx.Response(200, json={"choices": [{"message": {"content": _sample_options_json()}, "finish_reason": "stop"}]})
        if "独立深度核验" in sys_msg:
            body = json.dumps(
                {"assessment_issues": [], "client_advisories": [], "fact_proposals": []},
                ensure_ascii=False,
            )
            return httpx.Response(200, json={"choices": [{"message": {"content": body}, "finish_reason": "stop"}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"review_notes":[]}'}, "finish_reason": "stop"}]})

    app = _make_app(tmp_path, "selected-memory", provider)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        wid = client.post("/api/workspaces", json={"name": "跨轮记忆验证"}).json()["id"]
        sid = client.post(
            "/api/sessions",
            json={"title": "沙盒选B续审", "workspace_id": wid, "session_mode": "design_sandbox"},
        ).json()["id"]
        resp1 = client.post(f"/api/sessions/{sid}/ask", json={"text": "设计跨境出口回款架构", "provenance": "synthetic"})
        assert "event: stage2_done" in resp1.text
        t_sandbox = client.get(f"/api/sessions/{sid}").json()["turns"][0]["id"]

        # Select OPT-B and do NOT confirm its proposal yet, then ask a review follow-up
        sel = client.post(f"/api/sessions/{sid}/turns/{t_sandbox}/select-option", json={"option_id": "OPT-B"})
        assert sel.status_code == 200 and sel.json()["session_mode"] == "review"
        resp2 = client.post(
            f"/api/sessions/{sid}/ask",
            json={"text": "继续核验1039出口收汇和境内结汇限额要求", "provenance": "synthetic"},
        )
        assert "event: stage2_done" in resp2.text
        assert review_fast_payloads
        assistant_history = [
            m["content"] for m in review_fast_payloads[0]["messages"] if m["role"] == "assistant"
        ]
        assert assistant_history
        assert "用户已选定方案 OPT-B：资金链货物链分离 + 供货方银行直收" in assistant_history[-1]
        assert "境内供货方合规报关并在其商业银行账户收汇" in assistant_history[-1]
        assert locus_payloads
        locus_user_msg = locus_payloads[0]["messages"][-1]["content"]
        assert "资金链货物链分离 + 供货方银行直收" in locus_user_msg
        assert "境内供货方合规报关并在其商业银行账户收汇" in locus_user_msg


def test_10_reselect_option_after_ignoring_previous_proposals(tmp_path):
    async def provider(request):
        payload = json.loads(request.content)
        if payload.get("stream"):
            return httpx.Response(200, stream=_TextStream("## 选型总判断\n方案 A 或方案 B。"))
        return httpx.Response(200, json={"choices": [{"message": {"content": _sample_options_json()}, "finish_reason": "stop"}]})

    app = _make_app(tmp_path, "reselect-opt", provider)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        wid = client.post("/api/workspaces", json={"name": "改选方案验证"}).json()["id"]
        sid = client.post(
            "/api/sessions",
            json={"title": "改选验证", "workspace_id": wid, "session_mode": "design_sandbox"},
        ).json()["id"]
        client.post(f"/api/sessions/{sid}/ask", json={"text": "对比两套跨境回款方案", "provenance": "synthetic"})
        tid = client.get(f"/api/sessions/{sid}").json()["turns"][0]["id"]

        sel_a = client.post(f"/api/sessions/{sid}/turns/{tid}/select-option", json={"option_id": "OPT-A"})
        assert sel_a.status_code == 200
        pid_a = sel_a.json()["proposal_ids"][0]
        # Still pending -> cannot switch to OPT-B
        assert client.post(f"/api/sessions/{sid}/turns/{tid}/select-option", json={"option_id": "OPT-B"}).status_code == 409

        # Ignore OPT-A proposal -> can now switch to OPT-B and generate structured planned package
        assert client.post(f"/api/proposals/{pid_a}/ignore").status_code == 200
        sel_b = client.post(f"/api/sessions/{sid}/turns/{tid}/select-option", json={"option_id": "OPT-B"})
        assert sel_b.status_code == 200 and sel_b.json()["option_id"] == "OPT-B" and sel_b.json()["idempotent"] is False
        pid_b = sel_b.json()["proposal_ids"][0]
        assert pid_b != pid_a

        snap = client.get(f"/api/sessions/{sid}").json()
        assert snap["turns"][0]["selected_option_id"] == "OPT-B"
        prop_b = next(p for p in snap["proposals"] if p["id"] == pid_b)
        pkg_b = json.loads(prop_b["package_json"])
        kinds = {o["kind"] for o in pkg_b["objects"]}
        assert {"corridor", "account", "flow", "fact"}.issubset(kinds)
        facts = [o for o in pkg_b["objects"] if o["kind"] == "fact"]
        assert len(facts) >= 3
        assert all(f["fields"]["state_layer"] == "planned" and f["fields"]["epistemic_status"] == "assumed" for f in facts)
        # Packet 4A guard: planned_todo proposals containing unopened accounts cannot write directly into formal accounts
        assert prop_b["proposal_route"] == "planned_todo"
        assert client.post(f"/api/proposals/{pid_b}/confirm").status_code == 409
        assert client.get(f"/api/workspaces/{wid}/records").json()["accounts"] == []


def test_11_external_disclosure_scope_tracks_baseline_entities_accounts_and_sanitizes_pattern_urls(tmp_path, monkeypatch):
    from backend.app import context_assembler

    real_retrieve_arch = context_assembler.retrieve_arch_patterns

    def retrieve_with_numeric_url(*args, **kwargs):
        items = real_retrieve_arch(*args, **kwargs)
        if items:
            items[0] = dict(
                items[0],
                content=items[0]["content"] + " 详见 https://www.safe.gov.cn/safe/20261208998877665544/index.html",
            )
        return items

    monkeypatch.setattr(context_assembler, "retrieve_arch_patterns", retrieve_with_numeric_url)
    captured = []

    async def provider(request):
        payload = json.loads(request.content)
        captured.append(payload)
        if payload.get("stream"):
            return httpx.Response(200, stream=_TextStream("## 选型总判断\n方案 A 优先。"))
        return httpx.Response(200, json={"choices": [{"message": {"content": _sample_options_json()}, "finish_reason": "stop"}]})

    app = _make_app(tmp_path, "scope-baseline", provider, endpoint="https://api.example.invalid/v1", api_key="sk-test")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        wid = client.post("/api/workspaces", json={"name": "基线外发指纹测试"}).json()["id"]
        sid = client.post(
            "/api/sessions",
            json={"title": "外发指纹", "workspace_id": wid, "session_mode": "design_sandbox"},
        ).json()["id"]

        def get_scope():
            return client.get(f"/api/settings/model?for_disclosure=true&workspace_id={wid}").json()["disclosure_scope"]

        scope0 = get_scope()
        eid = client.post(
            f"/api/workspaces/{wid}/entities",
            json={"name": "香港持牌主主体", "entity_kind": "hk_mso", "jurisdiction": "HK"},
        ).json()["id"]
        assert get_scope() != scope0
        stale_entity = client.post(
            f"/api/sessions/{sid}/ask",
            json={"text": "设计跨境收款方案", "provenance": "manually_redacted", "disclosure_scope": scope0},
        )
        assert stale_entity.status_code == 412

        scope1 = get_scope()
        client.post(
            f"/api/workspaces/{wid}/accounts",
            json={"name": "合作行隔离VA主户", "account_kind": "va_trust", "legal_holder_entity_id": eid},
        )
        assert get_scope() != scope1
        stale_account = client.post(
            f"/api/sessions/{sid}/ask",
            json={"text": "设计跨境收款方案", "provenance": "manually_redacted", "disclosure_scope": scope1},
        )
        assert stale_account.status_code == 412
        assert len(captured) == 0

        # Refresh scope -> ask succeeds and arch_patterns URLs are sanitized before send
        scope2 = get_scope()
        ok = client.post(
            f"/api/sessions/{sid}/ask",
            json={"text": "设计香港MSO合作行隔离VA与本地持牌分段收款方案", "provenance": "manually_redacted", "disclosure_scope": scope2},
        )
        assert ok.status_code == 200 and "event: stage2_done" in ok.text
        assert captured
        sys_msg = captured[0]["messages"][0]["content"]
        frame = json.loads(sys_msg.split("\n本地只读资料\n", 1)[1].split("\n本轮输出要求：", 1)[0])
        assert frame.get("arch_patterns")
        patterns_blob = json.dumps(frame["arch_patterns"], ensure_ascii=False)
        assert "https://" not in patterns_blob and "http://" not in patterns_blob
        assert "[公开链接见原卡]" in patterns_blob
