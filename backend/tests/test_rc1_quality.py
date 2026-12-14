"""Structural tests for RC1 quality fixes (card consistency, undisclosed facts, follow-ups)."""
from contextlib import closing
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.context_assembler import STUDIO_CONTRACT
from backend.app.db import open_db
from backend.app.llm_client import Issue
from backend.app.model_settings import ModelStore
from backend.app.progressive import (
    ENUM_LABELS,
    align_cards_with_answer,
    is_unconditional_pass_answer,
)
from backend.app.studio import create_app

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("可以，正常办理，常规核对单证与收汇路径即可。", True),
        ("# 结论：能做，按标准货物贸易流程办理。", True),
        ("有条件可做，前提是先取得收单行书面准入。", False),
        ("能办，但须先核清以下两项条件。", False),
        ("不能直接上线，存在法定硬阻塞。", False),
    ],
)
def test_unconditional_pass_detection(answer, expected):
    assert is_unconditional_pass_answer(answer) is expected


def test_pass_answer_converts_blocking_cards_to_routine_check_and_db_accepts_it(tmp_path):
    raw_card = {
        "summary": "核对合同、发票与实付金额一致并留存归档。",
        "issue_category": "常规核对",
        "risk_domain": "control_ops_and_governance",
        "liability_bearer": "our_licensed_entity",
        "gate_effect": "verify_before_launch",
        "owner_role": "ops_audit",
        "statutory_block": False,
        "evidence_refs": ["常规贸易规则"],
    }
    aligned = align_cards_with_answer("可以 / 正常办理，常规核对单证即可。", {"assessment_issues": [dict(raw_card)]})
    assert aligned["assessment_issues"][0]["gate_effect"] == "routine_check"
    assert aligned["assessment_issues"][0]["statutory_block"] is False
    assert all(i["gate_effect"] != "verify_before_launch" for i in aligned["assessment_issues"])

    conditional = align_cards_with_answer("有条件可做，须先取得许可。", {"assessment_issues": [dict(raw_card)]})
    assert conditional["assessment_issues"][0]["gate_effect"] == "verify_before_launch"

    assert ENUM_LABELS["routine_check"] == "办理核对"
    ok_issue = Issue.model_validate(aligned["assessment_issues"][0])
    assert ok_issue.gate_effect == "routine_check"
    with pytest.raises(ValidationError):
        Issue.model_validate({**aligned["assessment_issues"][0], "statutory_block": True})

    with closing(open_db(tmp_path / "rc1.db")) as db:
        db.execute("INSERT INTO workspaces(id,name) VALUES ('w','合成工作区')")
        db.execute("INSERT INTO entities (id,workspace_id,name) VALUES ('e','w','合成主体')")
        db.execute("INSERT INTO assessments (id,workspace_id,assessment_date) VALUES ('a','w','2026-12-07')")
        db.execute(
            "INSERT INTO assessment_issues (id,workspace_id,assessment_id,entity_id,issue_category,"
            "statutory_block,severity,evidence_sufficiency,action_priority,risk_domain,liability_bearer,"
            "gate_effect,owner_role,summary) VALUES ('i','w','a','e','常规核对',0,'low','sufficient',"
            "'low','control_ops_and_governance','our_licensed_entity','routine_check','ops_audit','常规归档')"
        )
        assert db.execute("SELECT gate_effect FROM assessment_issues WHERE id='i'").fetchone()[0] == "routine_check"


def test_pass_answer_e2e_sse_emits_non_blocking_card(tmp_path):
    class _PassStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield ("data: " + json.dumps({"choices": [{"delta": {"content": "可以 / 正常办理。常规核对单证即可。"}}]}) + "\n\n").encode()
            yield b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'

    async def provider(request):
        payload = json.loads(request.content)
        if payload.get("stream"):
            return httpx.Response(200, stream=_PassStream())
        sys_msg = payload["messages"][0]["content"]
        if "独立深度核验" in sys_msg:
            body = json.dumps({
                "assessment_issues": [{
                    "summary": "入账时常规核对单证与金额一致。",
                    "issue_category": "单证核对",
                    "basis": "disclosed_activity",
                    "risk_domain": "control_ops_and_governance",
                    "liability_bearer": "our_licensed_entity",
                    "gate_effect": "verify_before_launch",
                    "owner_role": "ops_audit",
                    "statutory_block": False,
                    "evidence_refs": ["合成规则"],
                }],
                "client_advisories": [],
                "fact_proposals": [],
            }, ensure_ascii=False)
        else:
            body = '{"review_notes":[]}'
        return httpx.Response(200, json={"choices": [{"message": {"content": body}, "finish_reason": "stop"}]})

    store = ModelStore(tmp_path)
    store.path.write_text("FINRISK_ENDPOINT=http://127.0.0.1:11434/v1\nFINRISK_MODEL=fixture\n", encoding="utf-8")
    app = create_app(tmp_path / "rc1-sse.db", store, httpx.MockTransport(provider))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        sid = client.post("/api/sessions", json={"title": "低风险可办理"}).json()["id"]
        resp = client.post(f"/api/sessions/{sid}/ask", json={"text": "合成常规交易问题", "provenance": "synthetic"})
        assert "event: stage2_done" in resp.text
        review = json.loads(client.get(f"/api/sessions/{sid}").json()["turns"][0]["review_json"])
        gates = [i["gate_effect"] for i in review["assessment_issues"]]
        assert gates == ["routine_check"] and "verify_before_launch" not in gates


def test_rc1_prompt_contracts_and_frontend_sync():
    studio_src = (ROOT / "backend" / "app" / "studio.py").read_text(encoding="utf-8")
    prog_src = (ROOT / "backend" / "app" / "progressive.py").read_text(encoding="utf-8")
    for text in (STUDIO_CONTRACT, studio_src):
        assert "条件句" in text and "若……则……" in text and "我方子项不含 / 已含" in text
    assert "非低风险问题" in studio_src and "1–3 个" in studio_src
    assert "低风险问题" in studio_src and "0–1 个" in studio_src
    assert "不重复问已陈述的事实" in studio_src and "索要整批单证" in studio_src
    assert "routine_check" in prog_src and "办理核对" in prog_src
    assert 'routine_check: "办理核对"' in (ROOT / "frontend" / "src" / "studio-api.ts").read_text(encoding="utf-8")
    assert "routine_check" in (ROOT / "frontend" / "src" / "WorkbenchRail.tsx").read_text(encoding="utf-8")
    assert "routine_check" in (ROOT / "frontend" / "src" / "Assessments.tsx").read_text(encoding="utf-8")


def test_version_sync_and_runtime_identity(tmp_path):
    from backend.app import __version__

    assert __version__ == "0.5.0"
    assert f'version = "{__version__}"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))["version"] == __version__
    lock = json.loads((ROOT / "frontend" / "package-lock.json").read_bytes())
    assert lock["version"] == lock["packages"][""]["version"] == __version__
    store = ModelStore(tmp_path)
    app = create_app(tmp_path / "identity.db", store)
    assert app.version == __version__
    with TestClient(app, base_url="http://127.0.0.1") as client:
        info = client.get("/api/runtime-identity").json()
        assert info["version"] == __version__
        assert info["instance"] == "test"
        assert info["isolated_data_dir"] is True
        assert info["data_dir_name"] == tmp_path.name
        assert info["db_name"] == "identity.db"
        assert "data_dir" not in info and "db_path" not in info
        assert "psp-intl-v0.2.1.json" in info["knowledge_packs"]
        assert "category-risks-v0.1.2.json" in info["knowledge_packs"]

