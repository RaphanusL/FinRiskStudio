import asyncio
import json
import httpx
import pytest
from backend.app.launcher import ensure_private_workspace, pick_loopback_port
from backend.app.model_settings import ModelStore
from backend.app.progressive import Comparison, ReviewedIssue, _clean_note
from backend.app.proposals import confirm_package, stage_package, validate_package
from backend.app.llm_client import Proposals
from backend.app.studio import create_app
from backend.tests.studio_fixture import provider


@pytest.mark.parametrize(
    "value", ["unknown", " 待核 ", None, {}, [], {"amount": "未知"}]
)
def test_placeholder_is_never_a_fact(value):
    with pytest.raises(ValueError):
        validate_package(
            {
                "objects": [
                    {
                        "ref": "@f",
                        "kind": "fact",
                        "fields": {
                            "field_name": "实收金额",
                            "value": value,
                            "state_layer": "observed",
                            "epistemic_status": "claimed",
                        },
                    }
                ]
            }
        )


def test_merchant_advice_excludes_admission_materials():
    def advisory(text):
        return dict(
            summary=text, merchant_impact="成本", suggested_client_adjustment="准备材料"
        )

    good = advisory("商户退税差额举证")
    parsed = Proposals(
        assessment_issues=[],
        fact_proposals=[],
        client_advisories=[
            advisory("KYCC"),
            advisory("工厂名单"),
            advisory("完整汇款报文"),
            good,
            good,
        ],
    )
    assert [a.summary for a in parsed.client_advisories] == [good["summary"]]


def test_gated_requests_secret_binding_and_capability_cache(tmp_path):
    async def scenario():
        seen = []

        async def inspect(request):
            seen.append((request.url.host, json.loads(request.content)))
            return await provider(request)

        store = ModelStore(tmp_path)
        app = create_app(tmp_path / "app.db", store, httpx.MockTransport(inspect))
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1"
            ) as client,
        ):
            config = dict(
                endpoint="https://example.test/v1",
                model="deepseek-flash",
                api_key="fixture-only-secret",
            )
            r = await client.put("/api/settings/model", json=config)
            assert r.status_code == 200 and config["api_key"] not in r.text
            assert ModelStore(tmp_path).status() == r.json()
            assert (
                await client.put(
                    "/api/settings/model",
                    json={**config, "api_key": None, "endpoint": "https://other.test"},
                )
            ).status_code == 409
            assert len(seen) == 1
            assert (
                await client.put(
                    "/api/settings/model",
                    json=config,
                    headers={"Origin": "https://other.test"},
                )
            ).status_code == 403
            r = await client.put(
                "/api/settings/model",
                json={**config, "api_key": {"oops": config["api_key"]}},
            )
            assert r.status_code == 422 and config["api_key"] not in r.text
            sid = (await client.post("/api/sessions", json={"title": "合成"})).json()[
                "id"
            ]
            path = f"/api/sessions/{sid}/ask"
            blocked = await client.post(path, json={"text": "仅供本机"})
            assert (
                "event: failed" in blocked.text
                and "stage1_delta" not in blocked.text
                and len(seen) == 1
            )
            for _ in range(2):
                result = await client.post(
                    path,
                    json={"text": "松港公司持有MSO牌照", "provenance": "synthetic"},
                )
                assert "event: stage2_done" in result.text
            assert sum("thinking" in p for _, p in seen) == 1
            assert all(
                "仅供本机" not in json.dumps(p, ensure_ascii=False) for _, p in seen
            )
            audit = app.state.db.execute(
                "SELECT decision,count(*) FROM egress_audit_log GROUP BY decision"
            ).fetchall()
            assert dict(audit)["allow"] == len(seen) and dict(audit)["block"] >= 1

            # Confirm a workspace fact and verify external endpoint receives mounted profile when manually_redacted.
            wid = app.state.db.execute("SELECT id FROM workspaces").fetchone()
            if not wid:
                s2 = (await client.post("/api/sessions", json={"title": "建档"})).json()["id"]
                pid = stage_package(
                    app.state.db,
                    s2,
                    {
                        "objects": [
                            {"ref": "@e", "kind": "entity", "fields": {"name": "星海持牌主体", "jurisdiction": "HK"}},
                            {
                                "ref": "@f",
                                "kind": "fact",
                                "fields": {
                                    "field_name": "single_tx_cap_usd",
                                    "value": 50000,
                                    "state_layer": "observed",
                                    "epistemic_status": "claimed",
                                    "entity_id": "@e",
                                },
                            },
                        ]
                    },
                )
                confirm_package(app.state.db, pid)
                wid = app.state.db.execute("SELECT workspace_id FROM sessions WHERE id=?", (s2,)).fetchone()[0]
            s3 = (
                await client.post(
                    "/api/sessions", json={"title": "带档案外发", "workspace_id": wid}
                )
            ).json()["id"]
            seen.clear()
            r_prof = await client.post(
                f"/api/sessions/{s3}/ask",
                json={"text": "核对星海额度", "provenance": "manually_redacted"},
            )
            assert "event: stage2_done" in r_prof.text
            assert any("single_tx_cap_usd" in json.dumps(p, ensure_ascii=False) for _, p in seen)

    asyncio.run(scenario())


def test_review_note_enum_sanitization_and_launcher_workspace(tmp_path):
    note = _clean_note("应改为verify_before_launch而非hard_block，归mlro_compliance复核")
    assert "verify_before_launch" not in note and "hard_block" not in note
    assert "上线前补证" in note and "硬阻塞" in note and "合规负责人" in note

    ws = ensure_private_workspace(tmp_path / "priv")
    assert (ws / ".env.local").exists()
    port, running = pick_loopback_port(0)
    assert port > 0 and running is False


def test_review_requires_changed_action_and_grounded_excerpt():
    answer = "银行拒收这条通道，所以全业务违法。"
    agree = {"change": "none", "excerpt": "", "correction": "正确，维持原决定。"}
    material = {"change": "release", "excerpt": "全业务违法", "correction": "暂停该银行通道，另核备线。"}
    assert Comparison(review_notes=[agree]).corrections(answer) == []
    assert Comparison(review_notes=[agree, material]).corrections(answer) == [material["correction"]]
    with pytest.raises(ValueError, match="未定位"):
        Comparison(review_notes=[dict(material, excerpt="不存在的原话")]).corrections(answer)


@pytest.mark.parametrize(("source", "quote", "hard"), [
    ("我是香港 MSO，准备直接结汇。", "我是香港 MSO", False),
    ("我们没有境内支付许可。", "没有境内支付许可", True),
    ("如果我们没有境内支付许可，就不能做吗？", "没有境内支付许可", False),
    ("团队已在内地招揽。", "没有境内支付许可", False),
])
def test_permission_gate_requires_disclosed_absence(source, quote, hard):
    issue = ReviewedIssue(summary="境内展业", issue_category="许可范围", basis="disclosed_activity",
                          risk_domain="licensing_and_statutory", owner_role="mlro_compliance",
                          liability_bearer="our_licensed_entity", evidence_refs=[], statutory_block=True,
                          gate_effect="hard_block", prohibition_basis="permission", permission_quote=quote)
    issue.check_prohibition([source])
    assert issue.statutory_block is hard
    assert issue.gate_effect == ("hard_block" if hard else "verify_before_launch")


@pytest.mark.parametrize(("finding", "expected"), [
    ("制裁名单条目同名，身份尚未核实，暂停付款直至排除。", "verify_before_launch"),
    ("经逐项核对已确认同一受封锁主体，适用禁令且无许可。", "hard_block"),
])
def test_unresolved_match_preserves_hold_until_confirmed(finding, expected):
    issue = ReviewedIssue(summary=finding, issue_category="制裁筛查", basis="disclosed_activity",
                          risk_domain="aml_sanctions_tbml", owner_role="mlro_compliance",
                          liability_bearer="our_licensed_entity", statutory_block=True, evidence_refs=[],
                          gate_effect="hard_block", prohibition_basis="sanctions")
    issue.check_prohibition([finding])
    assert issue.gate_effect == expected
    assert issue.statutory_block == (expected == "hard_block")
