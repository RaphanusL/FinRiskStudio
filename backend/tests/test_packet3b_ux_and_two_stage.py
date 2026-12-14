"""Packet 3B specialized tests: two-stage reasoning, live turn topology, simplified rail & 2-layer archive."""
import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend.app.model_settings import ModelStore
from backend.app.progressive import extract_turn_topology, parse_stage1_facts
from backend.app.studio import create_app

ROOT = Path(__file__).resolve().parents[2]


class _Stage1Stream(httpx.AsyncByteStream):
    def __init__(self, text: str):
        self.text = text

    async def __aiter__(self):
        mid = max(1, len(self.text) // 2)
        for chunk in (self.text[:mid], self.text[mid:]):
            if chunk:
                yield (
                    "data: "
                    + json.dumps({"choices": [{"delta": {"content": chunk}}]}, ensure_ascii=False)
                    + "\n\n"
                ).encode()
        yield b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'


def _parse_sse(raw_text: str) -> list[tuple[str, dict]]:
    frames = []
    for block in raw_text.strip().split("\n\n"):
        lines = block.splitlines()
        if len(lines) >= 2 and lines[0].startswith("event: ") and lines[1].startswith("data: "):
            frames.append((lines[0][7:].strip(), json.loads(lines[1][6:])))
    return frames


def _make_app(tmp_path, name, handler):
    store = ModelStore(tmp_path)
    store.path.write_text("FINRISK_ENDPOINT=http://127.0.0.1:11434/v1\nFINRISK_MODEL=fixture\n", encoding="utf-8")
    return create_app(tmp_path / f"{name}.db", store, httpx.MockTransport(handler))


def test_1_two_stage_sse_order_live_topology_and_cross_turn_memory(tmp_path):
    stage1_turn1 = (
        "- **交易角色与资金链路**：欧盟买方 → 香港持牌主体（MSO） → 香港合作银行结算账户 → 境内出口商同名外汇户\n"
        "- **货物流与贸易方式**：境内出口商直发欧盟买方，0110 一般贸易，资金与货流一致\n"
        "- **已核实前提**：具备完整买卖合同、商业发票、报关单与海运提单；我方持有香港 MSO 牌照\n"
        "- **待厘清关键变量**：核心交易要素已齐备"
    )
    final_turn1 = "可以 / 正常办理。该笔一般贸易 0110 出口货款链路清晰，单证齐全，常规核对单证一致与收款账户户名即可。"
    stage1_turn2 = (
        "- **交易角色与资金链路**：欧盟买方 → 香港持牌主体（MSO） → 境内出口商同名外汇户\n"
        "- **货物流与贸易方式**：境内出口商直发欧盟买方，改按主体分离采购结构\n"
        "- **已核实前提**：沿用前轮香港 MSO 持牌与银行同名收汇前提，本轮新增境外销售主体采购合同\n"
        "- **待厘清关键变量**：采购合同与原始提单抬头是否衔接"
    )
    final_turn2 = "有条件可做，前提是核清境外销售主体与境内供货方之间的真实采购合同与物流单证闭环。"

    seen_stage1_payloads = []

    async def provider(request):
        payload = json.loads(request.content)
        sys_msg = payload["messages"][0]["content"]
        if payload.get("stream"):
            seen_stage1_payloads.append(payload)
            text = stage1_turn1 if len(seen_stage1_payloads) == 1 else stage1_turn2
            return httpx.Response(200, stream=_Stage1Stream(text))
        if "独立深度核验" in sys_msg:
            is_first = len(seen_stage1_payloads) == 1
            body = json.dumps(
                {
                    "final_answer": final_turn1 if is_first else final_turn2,
                    "assessment_issues": [
                        {
                            "summary": (
                                "核对香港收款账户户名与 MSO 持牌法人完全一致"
                                if is_first
                                else "补齐境外销售主体与境内供货方的真实采购合同"
                            ),
                            "issue_category": "常规核对" if is_first else "贸易背景",
                            "basis": "disclosed_activity",
                            "risk_domain": "control_ops_and_governance",
                            "liability_bearer": "our_licensed_entity",
                            "gate_effect": "verify_before_launch",
                            "owner_role": "ops_audit",
                            "statutory_block": False,
                            "evidence_refs": ["一般贸易常规核对规则"],
                        }
                    ],
                    "client_advisories": [],
                    "fact_proposals": [],
                },
                ensure_ascii=False,
            )
            return httpx.Response(200, json={"choices": [{"message": {"content": body}, "finish_reason": "stop"}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"review_notes":[]}'}, "finish_reason": "stop"}]})

    app = _make_app(tmp_path, "two-stage", provider)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        wid = client.post("/api/workspaces", json={"name": "香港单牌照测试"}).json()["id"]
        assert client.post(
            f"/api/workspaces/{wid}/profile-snapshot/commit",
            json={
                "mode": "full",
                "unlicensed_elsewhere_declared": True,
                "change_basis": "单测初始化香港持牌主体",
                "entities": [
                    {"ref": "@hk", "name": "香港持牌主体（MSO）", "entity_kind": "licensed_psp", "jurisdiction": "HK"}
                ],
                "licenses": [
                    {"ref": "@lic", "entity_id": "@hk", "license_kind": "HK_MSO", "scope_desc": "货币兑换及跨境汇款服务"}
                ],
                "accounts": [
                    {
                        "ref": "@acc",
                        "name": "香港合作银行结算账户",
                        "account_kind": "bank_settlement",
                        "legal_holder_entity_id": "@hk",
                        "instruction_controller_entity_id": "@hk",
                    }
                ],
            },
        ).status_code == 200
        sid = client.post("/api/sessions", json={"title": "两阶段审单", "workspace_id": wid}).json()["id"]

        resp1 = client.post(
            f"/api/sessions/{sid}/ask",
            json={"text": "一般贸易0110家电出口欧盟，香港MSO代收后付境内出口商同名外汇户。", "provenance": "synthetic"},
        )
        events = _parse_sse(resp1.text)
        names = [e[0] for e in events]
        assert names[0] == "turn_started"
        assert "stage1_delta" in names
        idx_s1 = names.index("stage1_done")
        idx_cards = names.index("cards_ready")
        idx_s2 = names.index("stage2_done")
        assert idx_s1 < idx_cards < idx_s2

        s1_payload = events[idx_s1][1]
        assert "欧盟买方" in s1_payload["stage1_facts"]["fund_chain"]
        topo = s1_payload["turn_topology"]
        assert 3 <= len(topo["nodes"]) <= 7
        assert 2 <= len(topo["edges"]) <= 8
        # Archived workspace entities/accounts must be solid (is_hypothetical=False); external buyer dashed (True).
        node_by_name = {n["name"]: n for n in topo["nodes"]}
        assert node_by_name["香港持牌主体（MSO）"]["is_hypothetical"] is False
        assert node_by_name["欧盟买方"]["is_hypothetical"] is True
        assert any(e["flow_kind"] == "fund_flow" for e in topo["edges"])
        assert any(e["flow_kind"] == "goods_flow" for e in topo["edges"])

        # Single source of truth: unconditional pass final_answer downgrades verify_before_launch to routine_check
        s2_payload = events[idx_s2][1]
        assert s2_payload["final_answer"] == final_turn1
        assert s2_payload["assessment_issues"][0]["gate_effect"] == "routine_check"
        snap = client.get(f"/api/sessions/{sid}").json()
        assert snap["turns"][0]["answer"] == final_turn1
        saved_review = json.loads(snap["turns"][0]["review_json"])
        assert saved_review["stage1_summary"] == stage1_turn1
        assert saved_review["turn_topology"]["nodes"]

        # Turn 2: verify cross-turn memory inherits Stage-1 verified premises and Turn-1 final verdict
        resp2 = client.post(
            f"/api/sessions/{sid}/ask",
            json={"text": "补充：改用境外销售主体采购结构，是否仍可直接办理？", "provenance": "synthetic"},
        )
        assert "event: stage2_done" in resp2.text
        turn2_history = [m["content"] for m in seen_stage1_payloads[1]["messages"] if m["role"] == "assistant"]
        assert turn2_history
        assert "前序事实" in turn2_history[-1]
        assert "具备完整买卖合同" in turn2_history[-1]
        assert final_turn1 in turn2_history[-1]


def test_2_review_mode_auto_topology_extraction_without_arrows():
    facts = parse_stage1_facts(
        "- 交易角色与资金链路：东南亚买方 → 香港MSO主体 → 境内供货方银行户\n"
        "- 货物流与贸易方式：二手机械设备由境内工厂出口至东南亚买方\n"
        "- 已核实前提：持有香港 MSO 牌照\n"
        "- 待厘清关键变量：合作银行是否准入二手设备"
    )
    assert "东南亚买方" in facts["fund_chain"]
    assert "二手机械设备" in facts["goods_and_trade"]

    # Even when Stage-1 text has no arrows, heuristic extracts live review topology from business roles.
    topo = extract_turn_topology(
        "已识别一般贸易出口收汇结构。",
        "欧盟买方电汇货款给香港MSO，经合作银行结算账户付给境内出口商。",
        {"entities": [{"name": "香港持牌主体（MSO）"}], "accounts": [{"name": "香港合作银行结算账户"}]},
    )
    assert len(topo["nodes"]) >= 3
    assert len(topo["edges"]) >= 2
    assert any(n["is_hypothetical"] is False for n in topo["nodes"])
    assert any(n["is_hypothetical"] is True for n in topo["nodes"])

    # Screenshot 4/5 regression: arrow goods chain "境内出口商 → 欧盟，0110 一般贸易" must merge into closed loop
    # without creating a pseudo-node "欧盟，0110 一般贸易" or splitting exporter from its self-named bank account.
    closed_topo = extract_turn_topology(
        "- **交易角色与资金链路**：欧盟买方 → 香港持牌 MSO（SCT_HK，HK_MSO）收款账户 → 境内出口商同名商业银行外汇账户（出口商自行结汇）\n"
        "- **货物流与贸易方式**：境内出口商 → 欧盟，0110 一般贸易；报关、合同、收汇主体均为该境内出口商\n"
        "- **已核实前提**：SCT_HK 持有 HK_MSO 牌照\n"
        "- **待厘清关键变量**：核心要素齐备",
        "某境内出口贸易商以一般贸易（0110）方式向欧盟买方出口家用电器，由香港 MSO 主体代收后直付境内出口商同名商业银行外汇账户并由出口商自行结汇。",
        {
            "entities": [{"id": "e_hk", "name": "SCT_HK"}],
            "accounts": [{"id": "a_hk", "name": "ocbc", "legal_holder_entity_id": "e_hk"}],
        },
    )
    closed_names = [n["name"] for n in closed_topo["nodes"]]
    assert not any("0110" in nm for nm in closed_names)
    assert len(closed_topo["nodes"]) == 3
    assert any(not n["is_hypothetical"] and "SCT_HK" in n["name"] for n in closed_topo["nodes"])
    goods_edges = [e for e in closed_topo["edges"] if e["flow_kind"] == "goods_flow"]
    fund_edges = [e for e in closed_topo["edges"] if e["flow_kind"] == "fund_flow"]
    assert len(goods_edges) == 1 and "0110" in goods_edges[0]["label"]
    assert len(fund_edges) == 2 and len({e["label"] for e in fund_edges}) == 2
    # Every node participates in the single connected loop
    connected_ids = {e["source"] for e in closed_topo["edges"]} | {e["target"] for e in closed_topo["edges"]}
    assert connected_ids == {n["id"] for n in closed_topo["nodes"]}


def test_3_simplified_rail_and_frontend_ux_contracts():
    studio_src = (ROOT / "frontend" / "src" / "Studio.tsx").read_text(encoding="utf-8")
    api_src = (ROOT / "frontend" / "src" / "studio-api.ts").read_text(encoding="utf-8")
    archive_src = (ROOT / "frontend" / "src" / "WorkspaceData.tsx").read_text(encoding="utf-8")
    css_src = (ROOT / "frontend" / "src" / "studio.css").read_text(encoding="utf-8")

    # Four primary destinations, with no secondary archive entry.
    assert '["工作台", "业务与评估", "待办与复核", "机构档案与知识"]' in studio_src
    assert "archive-entry-btn" not in studio_src and "定稿与待办" not in studio_src
    assert "inbox?.counts.total" in studio_src
    rail_src = (ROOT / "frontend" / "src" / "WorkbenchRail.tsx").read_text(encoding="utf-8")
    reply_src = (ROOT / "frontend" / "src" / "TurnAnswer.tsx").read_text(encoding="utf-8")
    assert 'proposals.filter((p) => p.status === "pending")' in rail_src
    assert "overridden_from_prose" in reply_src and "original_answer" in reply_src

    # Right rail 2-block simplification: no raw domain/owner_role concatenation, zero empty advisory/proposal placeholders
    assert "issue-domain" not in rail_src
    assert "暂无待确认变更项" not in rail_src
    assert "(cards?.client_advisories.length || 0) > 0 &&" in rail_src
    assert "查看依据" in rail_src
    assert "判断与动作清单" in rail_src
    assert "stage2-skeleton" in reply_src and "rail-skeleton-wrap" in rail_src
    assert "当前对话实时路径草图（未写入正式档案）" in rail_src

    # Human-readable labels & reduced-motion shimmer guard
    assert 'hard_block: "禁止推进"' in api_src
    assert 'our_licensed_entity: "由我方持牌主体负责"' in api_src
    assert "prefers-reduced-motion: no-preference" in css_src
    assert "studio-shimmer" in css_src

    # Org profile and four-step onboarding wizard
    wizard_src = (ROOT / "frontend" / "src" / "OnboardingWizard.tsx").read_text(encoding="utf-8")
    assert "机构档案初始配置" in wizard_src
    assert "粘贴机构与通道概况，生成配置草稿" in wizard_src
    assert "主体、牌照与通道" in archive_src
    assert "风控基线与自报概况" in archive_src and "法规与机构口径" in archive_src
    assert "<Register " not in archive_src and "<EvidenceRegister " in archive_src
    assert "集团股权、外包与担保关系" in archive_src
    assert "风控能力自报" in archive_src and '"verified_effective"' not in api_src


def test_4_templates_default_topology_and_two_layer_quick_extract(tmp_path):
    app = _make_app(tmp_path, "archive-3b", lambda req: httpx.Response(200, json={"choices": []}))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        # 1. Presets are form drafts only; workspace creation stays empty until snapshot commit
        presets = {p["preset_id"]: p["draft"] for p in client.get("/api/onboarding/presets").json()["presets"]}
        wid_mso = client.post("/api/workspaces", json={"name": "MSO拓扑模板", "template": "hk_mso"}).json()["id"]
        assert client.get(f"/api/workspaces/{wid_mso}/records").json()["entities"] == []
        assert client.post(
            f"/api/workspaces/{wid_mso}/profile-snapshot/commit",
            json={**presets["hk_mso"], "change_basis": "确认香港 MSO 草稿建档"},
        ).status_code == 200
        rec_mso = client.get(f"/api/workspaces/{wid_mso}/records").json()
        assert len(rec_mso["entities"]) == 1
        assert len(rec_mso["licenses"]) == 1
        assert len(rec_mso["accounts"]) == 1

        wid_hub = client.post("/api/workspaces", json={"name": "双枢纽拓扑模板", "template": "hk_sg_hub"}).json()["id"]
        assert client.post(
            f"/api/workspaces/{wid_hub}/profile-snapshot/commit",
            json={**presets["hk_sg_hub"], "change_basis": "确认港新双持牌草稿建档"},
        ).status_code == 200
        rec_hub = client.get(f"/api/workspaces/{wid_hub}/records").json()
        assert len(rec_hub["entities"]) == 2
        assert len(rec_hub["licenses"]) == 2
        assert len(rec_hub["accounts"]) == 2

        # 2. One-sentence quick profile extraction previews without mutating DB, then applies atomically
        wid_blank = client.post("/api/workspaces", json={"name": "一句话建档工作区", "template": "blank"}).json()["id"]
        ext = client.post(
            f"/api/workspaces/{wid_blank}/quick-extract",
            json={"text": "我司仅持有香港 MSO 牌照，在香港某银行开有美元和港币对公账户"},
        )
        assert ext.status_code == 200
        pkg = ext.json()["package"]
        kinds = [o["kind"] for o in pkg["objects"]]
        assert {"entity", "license", "account", "fact"}.issubset(set(kinds))

        # Still untouched before human confirmation
        before = client.get(f"/api/workspaces/{wid_blank}/records").json()
        assert before["entities"] == [] and before["licenses"] == [] and before["accounts"] == []

        applied = client.post(f"/api/workspaces/{wid_blank}/apply-package", json={"package": pkg})
        assert applied.status_code == 200
        after = client.get(f"/api/workspaces/{wid_blank}/records").json()
        assert len(after["entities"]) == 1 and after["entities"][0]["jurisdiction"] == "HK"
        assert len(after["licenses"]) == 1 and after["licenses"][0]["license_kind"] == "HK_MSO"
        assert len(after["accounts"]) == 1 and "USD/HKD" in after["accounts"][0]["name"]
        assert len(after["facts"]) == 1 and after["facts"][0]["field_name"] == "settlement_currencies"

        # 3. Verify logical table count (32 tables excluding FTS5 shadow tables) & FK integrity
        db = app.state.db
        table_count = db.execute(
            "SELECT count(*) FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' AND name NOT LIKE '%_fts_%'"
        ).fetchone()[0]
        assert table_count == 32
        assert db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] == 11
        assert db.execute("PRAGMA foreign_key_check").fetchone() is None
