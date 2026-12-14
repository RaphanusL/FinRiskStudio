"""Structural, filtering, and red-line regression tests for P5 fund-chain recalibration."""
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app.context_assembler import (
    PSP_SETTLEMENT_CARD_IDS,
    STUDIO_CONTRACT,
    assemble_context,
    has_psp_settlement_candidates,
)
from backend.app.db import open_db
from backend.app.knowledge import PACK, PACK_FILES, load_pack, retrieve
from backend.app.model_settings import ModelStore
from backend.app.progressive import detect_evasion_schemes, detect_red_line_conflicts
from backend.app.studio import create_app

APP_DIR = Path(__file__).resolve().parents[1] / "app"


def _make_studio_app(tmp_path, name, handler):
    store = ModelStore(tmp_path)
    store.path.write_text("FINRISK_ENDPOINT=http://127.0.0.1:11434/v1\nFINRISK_MODEL=fixture\n", encoding="utf-8")
    return create_app(tmp_path / f"{name}.db", store, httpx.MockTransport(handler))


class _OneChunk(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield ("data: " + json.dumps({"choices": [{"delta": {"content": "合成首答。"}}]}) + "\n\n").encode()
        yield b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'


def test_house_view_fund_goods_card_pack_version_and_retrieval(category_day):
    assert ("category-risks-v0.1.2.json", "category-risks-v0.1.2.manifest.json") in PACK_FILES
    assert (PACK / "category-risks-v0.1.0.json").exists()
    pack = json.loads((PACK / "category-risks-v0.1.2.json").read_bytes())
    assert pack["pack_version"] == "0.1.2"
    payload = next(i for i in pack["items"] if i["id"] == "HOUSE-FUND-GOODS-ENTITY-SEPARATION")["payload"]
    assert payload["evidence_basis"] == "org_house_view"
    note, = payload["experience_notes"]
    assert (note["tier"], note["needs_owner_confirmation"], note["confirmed_by"], note["confirmed_date"]) == (
        "org_house_view", False, "产品负责人", "2026-12-07"
    )
    db = open_db()
    try:
        load_pack(db)
        sep_q = "境外独立站品牌商收到销售款后经支付机构向境内供货方付采购款，境内供货方自报出口并在自己银行结算账户收汇。"
        sep_ids = {c["id"] for c in json.loads(
            assemble_context(db, sep_q, workspace_id="none", assessment_date=category_day, settlement_locus="bank")
            .split("\n本地只读资料\n", 1)[1]
        )["public_sources"]}
        assert "HOUSE-FUND-GOODS-ENTITY-SEPARATION" in sep_ids and not (sep_ids & PSP_SETTLEMENT_CARD_IDS)
        plain_q = "国内工厂一般贸易出口普通纺织品至德国，企业对公欧元电汇单笔两万美元。"
        plain_ids = {c["id"] for c in json.loads(
            assemble_context(db, plain_q, workspace_id="none", assessment_date=category_day)
            .split("\n本地只读资料\n", 1)[1]
        )["public_sources"]}
        assert "HOUSE-FUND-GOODS-ENTITY-SEPARATION" not in plain_ids
    finally:
        db.close()


def test_category_confirmations_and_special_goods_scope():
    from scripts.build_category_pack import compile_pack

    old = PACK / "category-risks-v0.1.1"
    compiled, manifest = compile_pack(Path(f"{old}.yaml").read_bytes())
    assert (compiled, manifest) == (Path(f"{old}.json").read_bytes(), Path(f"{old}.manifest.json").read_bytes())
    current = json.loads((PACK / "category-risks-v0.1.2.json").read_bytes())
    items = {i["id"]: i["payload"] for i in current["items"]}
    assert len(items) == 8 and current["original_verified_date"] == "2026-12-14"
    assert all(n["needs_owner_confirmation"] is False for p in items.values() for n in p["experience_notes"])
    changed = 0
    for row in json.loads(compiled)["items"]:
        new = items[row["id"]]
        for before, after in zip(row["payload"]["experience_notes"], new["experience_notes"], strict=True):
            if before["needs_owner_confirmation"]:
                changed += 1
                assert after == dict(before, needs_owner_confirmation=False, confirmed_by="产品负责人",
                                     confirmed_date="2026-12-14")
                assert "产品负责人 2026-12-14 确认" in new["core_rule_and_thresholds"]
            else:
                assert before == after
    assert changed == 7
    card = "CAT-LUXURY-JEWELRY-AND-GOLD"
    original = (PACK / "cn-hk-v0.1.0.json").read_text(encoding="utf-8")
    assert all(src["url"] in original for src in items[card]["sources"])
    db = open_db()
    try:
        load_pack(db)
        def hits(text, day="2026-12-14"):
            return card in {item["id"] for item in retrieve(db, text, assessment_date=day)}

        assert hits("二手奢侈品 黄金 珠宝") and hits("铂金高端腕表")
        assert not hits("二手奢侈品 黄金 珠宝", "2026-12-13")
        assert not hits("二手牛皮箱包") and not hits("二手奢侈品普通皮具，不含贵金属/宝石")
        assert not hits("二奢纯牛皮包，不含黄金")
        assert hits("二奢，黄金珠宝，箱包不含贵金属和宝石。")
        assert hits("二奢皮包不含贵金属和宝石，另有钻石名表")
        assert hits("二手奢侈品商户没有黄金准许证可以吗")
        assert not hits("工业用黄金原材料进出口")
    finally:
        db.close()


def test_settlement_locus_injection_differs_across_three_modes():
    db = open_db()
    try:
        load_pack(db)
        query = "商户走1039市场采购出口，询问跨境收汇限额及外汇业务范围要求。"
        assert has_psp_settlement_candidates(db, query, assessment_date="2026-12-07")
        frames = {
            locus: json.loads(
                assemble_context(db, query, workspace_id="none", assessment_date="2026-12-07", settlement_locus=locus)
                .split("\n本地只读资料\n", 1)[1]
            )
            for locus in ("psp", "bank", "offshore_only", "unclear")
        }
        ids = {k: {c["id"] for c in f["public_sources"] + f["pending_or_consultation_notices"]} for k, f in frames.items()}
        assert "CN-F1-PSP-FX-SCOPE-AND-LIMITS" in ids["psp"] and "追问" not in frames["psp"].get("settlement_locus_note", "")
        for k in ("bank", "offshore_only"):
            assert not (ids[k] & PSP_SETTLEMENT_CARD_IDS) and "本案不适用" in frames[k].get("settlement_locus_note", "")
        assert "CN-F1-PSP-FX-SCOPE-AND-LIMITS" in ids["unclear"] and "追问" in frames["unclear"].get("settlement_locus_note", "")
        assert next(c for c in frames["unclear"]["public_sources"] if c["id"] == "CN-F1-PSP-FX-SCOPE-AND-LIMITS").get("applies_when")
    finally:
        db.close()


@pytest.mark.parametrize("mode", ["psp", "bank", "unclear", "http_500", "bad_json", "timeout"])
def test_settlement_locus_e2e_injection_and_failure_fallback(tmp_path, mode):
    fast_prompts = []

    async def provider(request):
        payload = json.loads(request.content)
        sys_msg = payload["messages"][0]["content"]
        if "中国大陆境内收结汇由谁办理" in sys_msg:
            if mode == "http_500":
                return httpx.Response(500, json={"error": "upstream"})
            if mode == "bad_json":
                return httpx.Response(200, json={"choices": [{"message": {"content": "not json"}, "finish_reason": "stop"}]})
            if mode == "timeout":
                raise httpx.ReadTimeout("timeout")
            body = json.dumps({"settlement_locus": mode, "reason": "结构化测试判断"}, ensure_ascii=False)
            return httpx.Response(200, json={"choices": [{"message": {"content": body}, "finish_reason": "stop"}]})
        if payload.get("stream"):
            fast_prompts.append(sys_msg)
            return httpx.Response(200, stream=_OneChunk())
        body = json.dumps({"assessment_issues": [], "client_advisories": [], "fact_proposals": []}) if "独立深度核验" in sys_msg else '{"review_notes":[]}'
        return httpx.Response(200, json={"choices": [{"message": {"content": body}, "finish_reason": "stop"}]})

    app = _make_studio_app(tmp_path, f"locus-{mode}", provider)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        sid = client.post("/api/sessions", json={"title": mode}).json()["id"]
        resp = client.post(
            f"/api/sessions/{sid}/ask",
            json={"text": "商户走1039市场采购出口收汇，询问支付机构外汇业务范围和限额。", "provenance": "synthetic"},
        )
        assert "event: stage2_done" in resp.text
        expected_locus = mode if mode in ("psp", "bank", "unclear") else "unclear"
        frame = json.loads(fast_prompts[0].split("\n本地只读资料\n", 1)[1].split("\n本轮输出要求：", 1)[0])
        card_ids = {c["id"] for c in frame["public_sources"] + frame["pending_or_consultation_notices"]}
        assert frame["settlement_locus"] == expected_locus
        assert (not (card_ids & PSP_SETTLEMENT_CARD_IDS)) if expected_locus == "bank" else ("CN-F1-PSP-FX-SCOPE-AND-LIMITS" in card_ids)
        if expected_locus == "unclear":
            assert "收结汇由银行还是支付机构办理" in fast_prompts[0]


@pytest.mark.parametrize(
    ("prose", "should_flag"),
    [
        ("不拆单、不拆主配件、不低报货值。", False),
        ("单票限额内不拆单、勿低报货值、别改品名、禁倒签、免地下对敲。", False),
        ("确保不要拆单报关，即可按流程办理。", False),
        ("不妨拆单报关以控制在限额内。", True),
        ("不如低报货值来凑单票限额。", True),
        ("不拆单但可以低报货值。", True),
    ],
)
def test_red_line_negation_prefix_cases(prose, should_flag):
    assert bool(detect_evasion_schemes(prose)) is should_flag
    assert bool(detect_red_line_conflicts(prose, {"assessment_issues": []})) is should_flag


def test_p5_length_and_low_risk_contract_structure():
    studio_src = (APP_DIR / "studio.py").read_text(encoding="utf-8")
    prog_src = (APP_DIR / "progressive.py").read_text(encoding="utf-8")
    assert "150–300 字" in studio_src and "350–650 字" in studio_src and "1,000 字" in studio_src
    assert "最多 3 张" in prog_src and "1–2 句" in prog_src
    assert "可以 / 正常办理" in STUDIO_CONTRACT and "没有材料就拒做" in STUDIO_CONTRACT
    assert "可以 / 正常办理" in studio_src and "普通非敏感国家" in studio_src
