"""Packet 1A migration, gates and human-reviewed proposals, using synthetic records."""
from contextlib import closing
import hashlib
import json
import sqlite3

import httpx
import pytest
from pydantic import ValidationError

from backend.app.config import Settings
from backend.app.db import MIGRATIONS, finalize_assessment, open_db, revise_assessment, verify_snapshot
from backend.app.llm_client import Issue, LLMClient, MARKER, Proposals
from backend.app.proposals import confirm_package, stage_package, start_chat


ISSUE = dict(summary="签约主体缺少当地汇款牌照", issue_category="牌照缺口", statutory_block=True,
             evidence_refs=["合成题干"], risk_domain="licensing_and_statutory",
             liability_bearer="our_non_licensed_entity", gate_effect="hard_block", owner_role="mlro_compliance")
ADVICE = dict(summary="退税单证时点", merchant_impact="商户可能延迟申报",
              suggested_client_adjustment="请商户税务人员核对申报材料")
PACKAGE = {"objects": [
    {"kind": "license", "ref": "@mpi", "fields": {"entity_id": "@sg", "license_kind": "MPI",
                                                 "scope_desc": "跨境汇款", "valid_from": "2026-01-01"}},
    {"kind": "entity", "ref": "@sg", "fields": {"name": "合成新加坡法人", "jurisdiction": "SG"}},
]}
LEGACY_COLUMNS = ("id,workspace_id,assessment_id,entity_id,issue_category,statutory_block,"
                  "severity,evidence_sufficiency,action_priority")


def seed(db):
    db.execute("INSERT INTO workspaces(id,name) VALUES ('w','合成集团')")
    db.execute("INSERT INTO entities (id,workspace_id,name) VALUES ('e','w','合成法人')")
    db.execute("INSERT INTO assessments (id,workspace_id,assessment_date) VALUES ('a','w','2026-11-30')")


def test_old_finalized_digest_survives_and_revisions_can_be_classified(tmp_path):
    path = tmp_path / "v1.sqlite"
    with closing(sqlite3.connect(path)) as old:
        old.row_factory = sqlite3.Row
        old.executescript((MIGRATIONS / "0001_stage1_core.sql").read_text(encoding="utf-8"))
        old.execute("INSERT INTO schema_migrations(version) VALUES (1)")
        seed(old)
        old.execute(f"INSERT INTO assessment_issues ({LEGACY_COLUMNS}) VALUES "
                    "('old','w','a','e','历史缺口',1,'high','pending','high')")
        record = dict(old.execute("SELECT * FROM assessments").fetchone())
        record.pop("status")
        record.pop("snapshot_sha256")
        record["issues"] = [dict(old.execute("SELECT * FROM assessment_issues").fetchone())]
        digest = hashlib.sha256(json.dumps(record, ensure_ascii=False, sort_keys=True,
                                            separators=(",", ":")).encode()).hexdigest()
        old.execute("UPDATE assessments SET status='finalized',snapshot_sha256=?", (digest,))
        old.commit()
    with closing(open_db(path)) as db:
        assert verify_snapshot(db, "a")
        assert db.execute("SELECT snapshot_sha256 FROM assessments WHERE id='a'").fetchone()[0] == digest
        assert db.execute("SELECT gate_effect FROM assessment_issues WHERE id='old'").fetchone()[0] is None
        with pytest.raises(sqlite3.IntegrityError, match="statutory"):
            db.execute("INSERT INTO decisions (id,workspace_id,issue_id,decision_kind,rationale) VALUES "
                       "('d','w','old','approve_internal_policy_exception','合成申请')")
        revision = revise_assessment(db, "a")
        with pytest.raises(sqlite3.IntegrityError, match="requires PSP classification"):
            db.execute("UPDATE assessment_issues SET statutory_block=0 WHERE assessment_id=?", (revision,))
        db.execute("UPDATE assessment_issues SET risk_domain=?,liability_bearer=?,gate_effect=?,owner_role=? "
                   "WHERE assessment_id=?", (ISSUE["risk_domain"], ISSUE["liability_bearer"],
                                             ISSUE["gate_effect"], ISSUE["owner_role"], revision))
        finalize_assessment(db, revision)
        assert verify_snapshot(db, revision) and verify_snapshot(db, "a")
        next_revision = revise_assessment(db, revision)
        saved = db.execute("SELECT gate_effect,statutory_block FROM assessment_issues WHERE assessment_id=?",
                           (next_revision,)).fetchone()
        assert tuple(saved) == ("hard_block", 1)


@pytest.mark.parametrize("field,value", [
    ("risk_domain", "bad_domain"), ("liability_bearer", "merchant_only"), ("owner_role", "sales"),
    ("gate_effect", "invalid"), ("gate_effect", "verify_before_launch"),
    ("gate_effect", "commercial_mitigation"), ("statutory_block", False), ("owner_role", None),
])
def test_inconsistent_and_invalid_issues_rejected_by_model_and_database(field, value):
    issue = {**ISSUE, field: value}
    with pytest.raises(ValidationError):
        Issue.model_validate(issue)
    with closing(open_db()) as db:
        seed(db)
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(f"INSERT INTO assessment_issues ({LEGACY_COLUMNS},risk_domain,liability_bearer,"
                       "gate_effect,owner_role) VALUES ('i','w','a','e',:issue_category,:statutory_block,"
                       "'high','pending','high',:risk_domain,:liability_bearer,:gate_effect,:owner_role)", issue)
        with pytest.raises(sqlite3.IntegrityError, match="requires PSP classification"):
            db.execute(f"INSERT INTO assessment_issues ({LEGACY_COLUMNS}) VALUES "
                       "('new','w','a','e','未分类',1,'high','pending','high')")


def test_delimiter_keeps_advice_separate_and_license_requires_review():
    proposal = {"assessment_issues": [ISSUE], "client_advisories": [ADVICE], "fact_proposals": [PACKAGE]}
    body = "合成评估正文\n" + MARKER + "\n" + json.dumps(proposal, ensure_ascii=False)
    provider = httpx.MockTransport(lambda req: httpx.Response(200, json={"choices": [{"message": {"content": body}}]}))
    with closing(open_db()) as db:
        session, message = start_chat(db, "合成业务")
        client = LLMClient(Settings("https://synthetic.invalid/v1", "fixture"), db, transport=provider)
        result = client.chat([{"role": "user", "content": "合成业务"}], strategy="delimiter",
                             provenance="synthetic", session_id=session)
        assert result.calls == 1 and not result.degraded_mode and result.data == proposal
        pending = stage_package(db, session, result.data["fact_proposals"][0], message)
        assert db.execute("SELECT COUNT(*) FROM licenses").fetchone()[0] == 0
        ids = confirm_package(db, pending)
        assert confirm_package(db, pending) == ids
        assert tuple(db.execute("SELECT entity_id,scope_desc,valid_from FROM licenses").fetchone()) == (
            ids["@sg"], "跨境汇款", "2026-01-01")
        assert db.execute("SELECT COUNT(*) FROM assessment_issues").fetchone()[0] == 0
        with pytest.raises(ValidationError):
            Proposals.model_validate({**proposal, "assessment_issues": [ADVICE]})
        with pytest.raises(ValidationError):
            Proposals.model_validate({**proposal, "client_advisories": [{**ADVICE, "statutory_block": True}]})
        for changes in ({"entity_id": "@absent"}, {"valid_to": "2025-12-31"}, {"valid_to": "no date"}):
            invalid = json.loads(json.dumps(PACKAGE))
            invalid["objects"][0]["fields"].update(changes)
            with pytest.raises(ValueError):
                stage_package(db, session, invalid, message)


def test_commercial_residual_can_be_accepted_but_not_relabelled_as_hard():
    issue = dict(ISSUE, risk_domain="credit_sla_and_loss", gate_effect="commercial_mitigation",
                 statutory_block=False, owner_role="credit_risk", liability_bearer="our_licensed_entity")
    assert Issue.model_validate(issue).gate_effect == "commercial_mitigation"
    with closing(open_db()) as db:
        seed(db)
        db.execute(f"INSERT INTO assessment_issues ({LEGACY_COLUMNS},risk_domain,liability_bearer,gate_effect,"
                   "owner_role) VALUES ('i','w','a','e','T+2',0,'high','pending','high',:risk_domain,"
                   ":liability_bearer,:gate_effect,:owner_role)", issue)
        db.execute("INSERT INTO decisions (id,workspace_id,issue_id,decision_kind,rationale) "
                   "VALUES ('d','w','i','accept_lawful_residual_risk','合成额度内承受资损')")
        with pytest.raises(sqlite3.IntegrityError, match="statutory"):
            db.execute("UPDATE assessment_issues SET gate_effect='hard_block',statutory_block=1 WHERE id='i'")
        with pytest.raises(sqlite3.IntegrityError, match="requires PSP classification"):
            db.execute("UPDATE assessment_issues SET risk_domain=NULL,liability_bearer=NULL,"
                       "gate_effect=NULL,owner_role=NULL WHERE id='i'")
