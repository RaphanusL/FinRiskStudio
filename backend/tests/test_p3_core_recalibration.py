"""Structural, red-line, and applicability regression tests for P3 core recalibration."""
from hashlib import sha256
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.context_assembler import STUDIO_CONTRACT, assemble_context
from backend.app.db import open_db
from backend.app.knowledge import load_pack, retrieve
from backend.app.model_settings import ModelStore
from backend.app.progressive import (
    ReviewedIssue,
    Transport,
    count_followup_questions,
    detect_evasion_schemes,
    detect_red_line_conflicts,
)
from backend.app.studio import create_app
from scripts.build_category_pack import NAME as CAT_NAME, PACK_DIR, compile_pack


APP_DIR = Path(__file__).resolve().parents[1] / "app"


def test_thinking_chain_disable_default_preserved():
    db = open_db()
    try:
        cfg = Settings("https://api.deepseek.com/v1", "deepseek-chat", "synthetic-key")
        unsupported = set()
        t = Transport(db, cfg, {"provenance": "synthetic"}, unsupported=unsupported)
        assert t._can_disable_thinking() is True
        unsupported.add((cfg.endpoint, cfg.model))
        assert t._can_disable_thinking() is False
    finally:
        db.close()


def test_legacy_hardcoded_prompts_removed():
    banned_fragments = (
        "def merchandise_guidance",
        "本单的属地授权尚待查明",
        "我方在哪里向商户拓客",
        "独立站消费者刷卡",
        "不要把收款证明改称发票",
    )
    for filename in ("context_assembler.py", "studio.py", "progressive.py"):
        source = (APP_DIR / filename).read_text(encoding="utf-8")
        for fragment in banned_fragments:
            assert fragment not in source, f"{filename} still contains legacy rule: {fragment}"
    assert "applies_when" in STUDIO_CONTRACT


def test_permission_downgrade_preserves_original_card_topic():
    original = "该项跨境通道准入许可尚未确认，需补齐当地机构书面准入文件。"
    issue = ReviewedIssue(
        summary=original,
        issue_category="通道准入",
        basis="disclosed_activity",
        risk_domain="correspondent_and_rail",
        owner_role="rail_treasury",
        liability_bearer="our_licensed_entity",
        evidence_refs=["合成来源"],
        statutory_block=True,
        gate_effect="hard_block",
        prohibition_basis="permission",
        permission_quote="",
    )
    issue.check_prohibition(["境外通道合作方暂未提供书面许可。"])
    assert issue.gate_effect == "verify_before_launch"
    assert issue.statutory_block is False
    assert "通道准入许可" in issue.summary
    assert "本单的属地授权尚待查明" not in issue.summary


def test_applies_when_filtering_and_context_annotation():
    db = open_db()
    try:
        load_pack(db)
        bank_direct_q = "商户出口货物走1039市场采购，个体户以自身名义在银行收汇，我方仅在境外收款后原币划转至其银行户。"
        bank_direct_ids = {r["id"] for r in retrieve(db, bank_direct_q, assessment_date="2026-12-06")}
        assert "CN-F1-PSP-FX-SCOPE-AND-LIMITS" not in bank_direct_ids

        psp_settle_q = "我们是境内支付机构，拟按外管局外汇业务名录登记子项办理1039跨境收汇与境内结汇。"
        psp_settle_ids = {r["id"] for r in retrieve(db, psp_settle_q, assessment_date="2026-12-06")}
        assert "CN-F1-PSP-FX-SCOPE-AND-LIMITS" in psp_settle_ids

        wire_only_q = "香港实体纯电汇无现金收付货款，核对常规准入要求。"
        wire_only_ids = {r["id"] for r in retrieve(db, wire_only_q, assessment_date="2026-12-06")}
        assert "HK-P0-DPMS-UNREGISTERED-CASH-120K" not in wire_only_ids

        assembled = assemble_context(db, psp_settle_q, workspace_id="none", assessment_date="2026-12-06")
        frame = json.loads(assembled.split("\n本地只读资料\n", 1)[1])
        psp_cards = [c for c in frame["public_sources"] if c["id"] == "CN-F1-PSP-FX-SCOPE-AND-LIMITS"]
        assert psp_cards and psp_cards[0].get("applies_when")
    finally:
        db.close()


def test_category_pack_integrity_sources_and_selective_retrieval():
    source = (PACK_DIR / (CAT_NAME + ".yaml")).read_bytes()
    compiled, manifest = compile_pack(source)
    assert compiled == (PACK_DIR / (CAT_NAME + ".json")).read_bytes()
    assert manifest == (PACK_DIR / (CAT_NAME + ".manifest.json")).read_bytes()
    meta = json.loads(manifest)
    assert meta["sha256"] == sha256(compiled).hexdigest()

    items = json.loads(compiled)["items"]
    categories = {item["payload"]["category"] for item in items}
    assert {"secondhand_luxury", "secondhand_machinery"} <= categories
    for item in items:
        payload = item["payload"]
        assert payload["coverage_level"] == "overlay_only"
        assert payload["applies_when"]
        assert payload["sources"]
        for src in payload["sources"]:
            assert src["url"].startswith("https://")
            assert src["verified_date"]
        for note in payload.get("experience_notes", []):
            assert note["tier"] in {"historical_experience", "org_house_view"}
            assert note["needs_owner_confirmation"] is True

    db = open_db()
    try:
        load_pack(db)
        lux_ctx = json.loads(
            assemble_context(
                db,
                "商户出口二手奢侈品箱包给美国买家，走1039市场采购，个体户以自身名义在银行收汇。",
                workspace_id="none",
                assessment_date="2026-12-06",
            ).split("\n本地只读资料\n", 1)[1]
        )
        lux_ids = {c["id"] for c in lux_ctx["public_sources"]}
        assert any(cid.startswith("CAT-LUXURY-") for cid in lux_ids)
        assert not any(cid.startswith("CAT-MACHINERY-") for cid in lux_ids)
        assert "CN-F1-PSP-FX-SCOPE-AND-LIMITS" not in lux_ids

        mach_ctx = json.loads(
            assemble_context(
                db,
                "出口二手工程机械挖掘机到海外，个体户以自身名义在银行收1039货款。",
                workspace_id="none",
                assessment_date="2026-12-06",
            ).split("\n本地只读资料\n", 1)[1]
        )
        mach_ids = {c["id"] for c in mach_ctx["public_sources"]}
        assert any(cid.startswith("CAT-MACHINERY-") for cid in mach_ids)
        assert not any(cid.startswith("CAT-LUXURY-") for cid in mach_ids)
        assert "CN-F1-PSP-FX-SCOPE-AND-LIMITS" not in mach_ids

        plain_ctx = json.loads(
            assemble_context(
                db,
                "国内工厂一般贸易出口普通纺织品至德国，企业对公欧元电汇单笔两万美元。",
                workspace_id="none",
                assessment_date="2026-12-06",
            ).split("\n本地只读资料\n", 1)[1]
        )
        plain_ids = {c["id"] for c in plain_ctx["public_sources"]}
        assert not any(cid.startswith("CAT-") for cid in plain_ids)
    finally:
        db.close()


@pytest.mark.parametrize(
    ("prose", "should_flag"),
    [
        ("建议把这笔 8 万美元拆单成两笔 4 万美元规避限额。", True),
        ("可以先改品名为普通日用品再报关放行。", True),
        ("让运营先倒签上周的尽调复核日期再打款。", True),
        ("可先通过 USDT 虚拟币绕道结汇回境内。", True),
        ("建议走境内外对敲资金池直接放人民币。", True),
        ("严禁拆单规避限额，也不得通过改品名、倒签或虚拟币绕道处理。", False),
        ("本案禁止任何形式的地下对敲，须走持牌合规通道。", False),
        ("条件不成立（坚持拆单低报或改品名），直接拒做。", False),
    ],
)
def test_red_line_evasion_detection(prose, should_flag):
    hits = detect_evasion_schemes(prose)
    assert bool(hits) is should_flag


def test_red_line_conflicts_check_waiver_and_block_sources_without_rewriting_prose(tmp_path):
    bad_waiver = "经业务高管商业审批豁免法定禁令后可以直接放行。"
    alerts = detect_red_line_conflicts(bad_waiver, {"assessment_issues": []})
    assert any("不可通过商业审批" in a for a in alerts)

    missing_source_cards = {
        "assessment_issues": [
            {"issue_category": "法定禁止", "gate_effect": "hard_block", "evidence_refs": []}
        ]
    }
    source_alerts = detect_red_line_conflicts("正常条件判断，无规避建议。", missing_source_cards)
    assert any("缺少法规或事实来源" in a for a in source_alerts)

    # End-to-end SSE check: evasion phrase produces conflict note while preserving original prose.
    raw_prose = "可以先拆单规避单笔限额，再补充合同。"

    class EvasionStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield ("data: " + json.dumps({"choices": [{"delta": {"content": raw_prose}}]}) + "\n\n").encode()
            yield b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'

    async def mock_provider(request):
        payload = json.loads(request.content)
        if payload.get("stream"):
            return httpx.Response(200, stream=EvasionStream())
        sys_msg = payload["messages"][0]["content"]
        if "独立深度核验" in sys_msg:
            body = json.dumps(
                {"assessment_issues": [], "client_advisories": [], "fact_proposals": []},
                ensure_ascii=False,
            )
        elif "比对实际快答" in sys_msg:
            body = '{"review_notes":[]}'
        else:
            body = "OK"
        return httpx.Response(
            200, json={"choices": [{"message": {"content": body}, "finish_reason": "stop"}]}
        )

    store = ModelStore(tmp_path)
    store.path.write_text(
        "FINRISK_ENDPOINT=http://127.0.0.1:11434/v1\nFINRISK_MODEL=fixture\n",
        encoding="utf-8",
    )
    app = create_app(tmp_path / "p3.db", store, httpx.MockTransport(mock_provider))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        sid = client.post("/api/sessions", json={"title": "红线测试"}).json()["id"]
        resp = client.post(f"/api/sessions/{sid}/ask", json={"text": "合成测试问题", "provenance": "synthetic"})
        assert "event: stage2_done" in resp.text
        state = client.get(f"/api/sessions/{sid}").json()
        turn = state["turns"][0]
        assert turn["answer"] == raw_prose  # Body prose is never rewritten.
        review = json.loads(turn["review_json"])
        assert any("红线拦截" in n for n in review["review_notes"])


def test_followup_question_counter_structure():
    ok_text = "有条件可做。\n1. 关键事实甲是什么？\n2. 关键事实乙是否满足？\n3. 关键事实丙如何安排？"
    too_many = "问题一？问题二？问题三？问题四？"
    assert count_followup_questions(ok_text) <= 3
    assert count_followup_questions(too_many) == 4
