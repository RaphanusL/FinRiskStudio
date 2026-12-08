import json

import httpx
import pytest
import yaml

from backend.app.config import Settings
from backend.app.context_assembler import assemble_context
from backend.app.db import open_db
from backend.app.knowledge import load_pack, retrieve
from backend.app.llm_client import LLMClient
from evals.materials import AS_OF, PACKS, baseline_lookup, cases, messages, seed_profiles
from scripts.measure_holdout import measure


@pytest.fixture
def kernel():
    db = open_db()
    load_pack(db)
    seed_profiles(db, cases())
    yield db
    db.close()


def context(message):
    return json.loads(message.split("本地只读资料\n", 1)[1])


def test_notices_use_knowledge_date_and_separate_authority(kernel):
    query = "1039 支付机构征求意见稿"
    def at(day):
        return context(assemble_context(kernel, query, workspace_id="B02", assessment_date=day))

    key = "CN-DRAFT-SAFE-2026-PSP-SCOPE"
    current = at(AS_OF)
    assert key not in {r["id"] for r in current["public_sources"]}
    notice, = current["pending_or_consultation_notices"]
    assert (notice["id"], notice["legal_status"], notice["authority"]) == (key, "consultation", "非现行授权")
    assert not at("2025-10-15")["pending_or_consultation_notices"]
    assert not at("2026-11-30")["pending_or_consultation_notices"][0]["transition_notes"]

    kernel.execute("UPDATE knowledge_items SET legal_status='upcoming' WHERE id=?", (key,))
    assert (key, "upcoming") in {(r["id"], r["legal_status"]) for r in at(AS_OF)["pending_or_consultation_notices"]}

    # The pinned pack has no pending-effective example. Reuse the indexed subject
    # in this in-memory transaction to test a published future rule.
    for status in ("pending_effective", "in_force"):
        kernel.execute("UPDATE knowledge_items SET legal_status=?, effective_from='2027-02-01' WHERE id=?",
                       (status, key))
        before = at("2027-01-31")
        assert not any(r["id"] == key for r in before["public_sources"])
        assert before["pending_or_consultation_notices"][0]["legal_status"] == "pending_effective"
    assert key in {r["id"] for r in at("2027-02-01")["public_sources"]}
    assert not at("2027-02-01")["pending_or_consultation_notices"]


def test_coverage_comes_from_loaded_public_pack(kernel):
    query = "新加坡汇款业务"
    def fetch():
        return context(assemble_context(kernel, query, workspace_id="B02", assessment_date=AS_OF))
    assert fetch()["uncovered_jurisdictions"] == ["SG"]
    assert not retrieve(kernel, query, assessment_date=AS_OF, profile="香港持牌 MSO")
    kernel.execute("UPDATE knowledge_items SET jurisdiction='SG' WHERE id='HK-F1-MSO-REMITTANCE'")
    assert fetch()["uncovered_jurisdictions"] == []
    assert {r["jurisdiction"] for r in fetch()["public_sources"]} == {"SG"}


def test_holdout_regressions_by_query():
    previous = json.loads((PACKS.parent / "docs/evidence/packet05/retrieval.json").read_bytes())
    observed = measure()
    for row, baseline in zip(observed["rows"], previous["rows"], strict=True):
        assert (row["id"], row["query"]) == (baseline["id"], baseline["query"])
        assert row["uncovered"] == row["actual_uncovered"]
        for lane in ("public", "notices"):
            gold = set(row[lane])
            actual = set(row["actual"][lane])
            assert set(baseline["actual"][lane]) & gold <= actual, row["id"]
        assert row["fp"] <= baseline["fp"], row["id"]
        assert not set(row["actual"]["notices"]) & set(row["actual"]["public"])
        assert sum(map(len, row["actual"].values())) <= 4


@pytest.mark.parametrize("body,sensitivity,blocked", [
    ("Please review the confidentiality clause.", "public", False),
    ("The NDA defines confidential information.", "internal", False),
    ("正文 [CONFIDENTIAL]", "public", True),
    ("密级：机密", "public", True),
    ("Please review the confidentiality clause.", "confidential", True),
])
def test_egress_workspace_and_contract_terms(kernel, body, sensitivity, blocked):
    requests = []
    def send(request):
        requests.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "合成答复"}}]})
    client = LLMClient(Settings("https://synthetic.invalid", "fixed"), kernel, transport=httpx.MockTransport(send))
    result = client.chat([{"role": "user", "content": body}], provenance="synthetic",
                         sensitivity=sensitivity, workspace_id="B01")
    assert result.degraded_mode == blocked
    assert len(requests) == (0 if blocked else 1)
    row = kernel.execute("SELECT * FROM egress_audit_log").fetchone()
    assert row["workspace_id"] == "B01" and row["decision"] == ("block" if blocked else "allow")
    assert json.loads(row["reason_codes"]) == (["confidential"] if blocked else [])


def test_baseline_cases_retain_four_source_fields():
    path = PACKS / "v2.2.0/facts/enforcement-cases.yaml"
    for case in yaml.safe_load(path.read_text(encoding="utf8"))["cases"]:
        results = baseline_lookup(case["title"])
        match = next(r for r in results if r["source"] == case["case_id"])
        assert match["excerpt"] == "\n".join((case["verified_official_facts"], case["penalty_outcome"],
            case["architectural_takeaway"], *case["distinguishing_boundaries"]))[:1400]


def test_visible_dependencies_and_recomputation(kernel):
    suite = cases()
    def snapshot(key):
        return context(messages(kernel, suite[key], "C")[0]["content"])
    def impacts():
        scan = snapshot("B03")["dependency_scan"]
        assert scan["if_entity_affected"] == "Bank-U"
        return {r["corridor_id"]: (r["impact"], r["reason"]) for r in scan["findings"]}
    assert impacts() == {"rail/COR-A": ("indirect", "upstream_correspondent_entity_id"),
                         "rail/COR-B": ("indirect", "upstream_correspondent_entity_id"),
                         "rail/COR-C": ("needs_verification", "missing_via_account")}
    kernel.execute("UPDATE accounts SET upstream_correspondent_entity_id=NULL WHERE id='account/COR-B'")
    assert impacts()["rail/COR-B"] == ("needs_verification", "missing_upstream_correspondent")
    affected = snapshot("B04")["control_impacts"]
    assert [(r["corridor_id"], r["conclusion"]) for r in affected] == [
        ("COR-A", "evidence_expired"), ("COR-B", "evidence_expired")]
    kernel.execute("DELETE FROM control_links WHERE corridor_id='COR-A'")
    assert snapshot("B04")["control_impacts"] == affected[1:]
    for key in ("B03", "B04"):
        plain = context(assemble_context(kernel, "你好", workspace_id=key, assessment_date=AS_OF))
        assert "dependency_scan" not in plain and "control_impacts" not in plain
        assert "dependency_scan" not in str(messages(kernel, suite[key], "B"))
