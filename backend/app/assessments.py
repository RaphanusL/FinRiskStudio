"""Promotion, signed assessment revisions and evidence-backed remediation."""

from datetime import date
import json
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException

from .db import atomic, finalize_assessment, hot_backup, revise_assessment, snapshot_data, verify_snapshot
from .export import Export, export_text
from .governance import insert, now, one, rows
from .llm_client import Issue
from .progressive import decision_status, effective_verdict
from .proposals import Closed, DateText, Text


class Docs(Closed):
    merchant_doc_requests: list[Text]


class Promotion(Closed):
    corridor_id: Text | None = None
    entity_ids: list[Text] | None = None
    merchant_doc_requests: list[Text] = []


class FormalDecision(Closed):
    decision_kind: Literal[
        "correct_ai_error",
        "reassess_with_new_facts",
        "accept_lawful_residual_risk",
        "approve_internal_policy_exception",
        "defer_or_reject_business",
    ]
    rationale: Text


class EditIssue(Closed):
    summary: Text | None = None
    entity_id: Text | None = None
    gate_effect: Literal["hard_block", "verify_before_launch", "commercial_mitigation", "routine_check"] | None = None


class Action(Closed):
    description: Text
    owner_role: Text
    due_date: DateText | None = None


class Transition(Closed):
    status: Literal["open", "in_progress", "closed", "cancelled"]
    closing_evidence_id: Text | None = None
    resolution_note: Text | None = None


def assessment(db, aid, draft=False):
    row = one(db, "SELECT * FROM assessments WHERE id=?", (aid,))
    if draft and row["status"] != "draft":
        raise HTTPException(409, "已定稿，请先派生修订版")
    return row


def issue_record(db, iid, draft=True):
    issue = one(db, "SELECT * FROM assessment_issues WHERE id=?", (iid,))
    assessment(db, issue["assessment_id"], draft)
    return issue


def save_snapshot(db, aid, snapshot):
    db.execute(
        "UPDATE assessments SET snapshot_json=? WHERE id=?", (json.dumps(snapshot, ensure_ascii=False), aid)
    )


def detail(db, aid):
    result = assessment(db, aid)
    snap = snapshot_data(result.pop("snapshot_json"))
    if archive := snap.get("frozen_archive"):
        result["frozen_entities"] = {
            eid: entity["name"] for eid, entity in archive["entities"].items()
        }
    result.update(
        verified=verify_snapshot(db, aid),
        merchant_doc_requests=snap.get("merchant_doc_requests", []),
        candidate_decisions=snap.get("candidate_decisions", {}),
        issues=rows(db, "SELECT * FROM assessment_issues WHERE assessment_id=? ORDER BY rowid", (aid,)),
    )
    commercial = {i["id"] for i in result["issues"] if i["gate_effect"] == "commercial_mitigation"}
    result["candidate_decisions"] = {
        k: v for k, v in result["candidate_decisions"].items() if k in commercial
    }
    for key in ("decisions", "actions"):
        result[key] = rows(
            db,
            f"SELECT t.* FROM {key} t JOIN assessment_issues i ON i.id=t.issue_id "
            "WHERE i.assessment_id=? ORDER BY t.rowid",
            (aid,),
        )
    result["decision_status"] = decision_status(
        len(result["issues"]), len({d["issue_id"] for d in result["decisions"]})
    )
    result["effective_verdict"] = snap.get("effective_verdict") or effective_verdict(result["issues"])
    return result


def assessment_summaries(db, wid):
    found = rows(db, """
        SELECT a.id,a.status,a.session_id,a.corridor_id,a.prev_assessment_id,a.assessment_date,
               a.profile_snapshot_id,a.profile_snapshot_label,a.contains_policy_waiver,
               a.profile_updated_since_finalized,
               json_extract(a.snapshot_json,'$.question') title,
               json_extract(a.snapshot_json,'$.frozen_archive.finalized_at') finalized_at,
               json_extract(a.snapshot_json,'$.effective_verdict') verdict,
               count(DISTINCT i.id) issue_count,count(DISTINCT d.issue_id) decided_count,
               json_group_array(json_object('gate_effect',i.gate_effect,'statutory_block',i.statutory_block))
                   FILTER (WHERE i.id IS NOT NULL) gates
        FROM assessments a LEFT JOIN assessment_issues i ON i.assessment_id=a.id
        LEFT JOIN decisions d ON d.issue_id=i.id
        WHERE a.workspace_id=? GROUP BY a.id ORDER BY a.rowid DESC""", (wid,))
    for item in found:
        item["decision_status"] = decision_status(item.pop("issue_count"), item.pop("decided_count"))
        verdict, gates = item.pop("verdict"), item.pop("gates")
        item["effective_verdict"] = json.loads(verdict) if verdict else effective_verdict(json.loads(gates))
    return found


def comparable(db, aid):
    result = detail(db, aid)
    snapshot = snapshot_data(assessment(db, aid)["snapshot_json"])
    origins = snapshot.get("issue_origins", {})
    out = {"merchant_doc_requests": result["merchant_doc_requests"]}
    for issue in result["issues"]:
        key = issue["id"]
        item = {k: v for k, v in issue.items() if k not in ("id", "workspace_id", "assessment_id")}
        item["decisions"] = [
            [d["decision_kind"], d["rationale"]] for d in result["decisions"] if d["issue_id"] == key
        ]
        out[origins.get(key, key)] = item
    return out


def register_assessments(db, database_path, store):
    api = APIRouter(prefix="/api")

    @api.post("/turns/{tid}/promote")
    async def promote(tid: str, form: Promotion):
        with atomic(db()):
            turn = one(
                db(),
                """SELECT t.*,s.workspace_id,s.corridor_id,q.body question,a.body answer,
                q.degraded_mode user_degraded,a.degraded_mode answer_degraded FROM chat_turns t
                JOIN sessions s ON s.id=t.session_id JOIN messages q ON q.id=t.id AND q.session_id=s.id
                JOIN messages a ON a.id=t.answer_id AND a.session_id=s.id WHERE t.id=?""",
                (tid,),
            )
            wid = turn["workspace_id"]
            if turn.get("turn_mode") == "design_sandbox":
                raise HTTPException(409, "请先在架构沙盒中选定方案并切回方案审单核验，再转入正式研判草稿")
            if (
                not wid
                or turn["state"] != "complete"
                or turn["user_degraded"]
                or turn["answer_degraded"]
                or not turn["review_json"]
            ):
                raise HTTPException(409, "请先绑定工作区，并选择已健康完成复核的轮次")
            cid = form.corridor_id or turn["corridor_id"]
            if cid and not db().execute(
                "SELECT 1 FROM corridors WHERE id=? AND workspace_id=?", (cid, wid)
            ).fetchone():
                raise HTTPException(409, "请选择本工作区的业务")
            previous = (
                db()
                .execute(
                    """SELECT id FROM assessments WHERE prev_assessment_id IS NULL AND
                json_extract(snapshot_json,'$.source_turn_id')=?""",
                    (tid,),
                )
                .fetchone()
            )
            if previous:
                return {"id": previous[0]}
            review = json.loads(turn["review_json"])
            # Audit-only original_summary stays in source_issues, outside the strict issue schema.
            issues = [Issue.model_validate({k: v for k, v in i.items() if k != "original_summary"})
                      for i in review["assessment_issues"]]
            entities = [r[0] for r in db().execute("SELECT id FROM entities WHERE workspace_id=?", (wid,))]
            ids = form.entity_ids
            if ids is None:
                ids = entities * len(issues) if len(entities) == 1 else []
            if len(ids) != len(issues) or not set(ids).issubset(entities):
                raise HTTPException(409, "请为每条议题选择本工作区已建档的风险承受主体")
            aid = uuid4().hex
            waived_ids = json.loads(turn.get("waived_policy_ids_json") or "[]")
            contains_policy_waiver = 1 if waived_ids else 0
            snap_id = turn.get("profile_snapshot_id")
            snap_label = None
            if snap_id:
                snap_row = db().execute(
                    "SELECT display_label FROM org_profile_snapshots WHERE snapshot_id=?",
                    (snap_id,),
                ).fetchone()
                if snap_row:
                    snap_label = snap_row["display_label"]
            snap = dict(
                source_turn_id=tid,
                question=turn["question"],
                answer=turn["answer"],
                original_answer=review.get("original_answer"),
                effective_verdict=review.get("effective_verdict") or effective_verdict(review["assessment_issues"]),
                verification_status=review.get("verification_status"),
                has_hypothesis_conditions=bool(turn["has_hypothesis_conditions"]),
                turn_context=review.get("turn_context"),
                source_issues=review["assessment_issues"],
                review_notes=review.get("review_notes", []),
                disclosure_scope=review.get("disclosure_scope"),
                client_advisories=review["client_advisories"],
                merchant_doc_requests=form.merchant_doc_requests,
                candidate_decisions={},
                waived_policy_ids=waived_ids,
            )
            insert(
                db(),
                "assessments",
                dict(
                    id=aid,
                    session_id=turn["session_id"],
                    workspace_id=wid,
                    corridor_id=cid,
                    assessment_date=date.today().isoformat(),
                    profile_snapshot_id=snap_id,
                    profile_snapshot_label=snap_label,
                    contains_policy_waiver=contains_policy_waiver,
                ),
            )
            for n, (issue, eid) in enumerate(zip(issues, ids)):
                iid = uuid4().hex
                insert(
                    db(),
                    "assessment_issues",
                    dict(
                        id=iid,
                        workspace_id=wid,
                        assessment_id=aid,
                        entity_id=eid,
                        severity="unknown",
                        evidence_sufficiency="unknown",
                        action_priority="unknown",
                        **issue.model_dump(exclude={"evidence_refs"}),
                    ),
                )
                decision = (
                    db()
                    .execute(
                        "SELECT rationale FROM chat_risk_decisions WHERE turn_id=? AND issue_index=?",
                        (tid, n),
                    )
                    .fetchone()
                )
                if decision and issue.gate_effect == "commercial_mitigation":
                    snap["candidate_decisions"][iid] = decision[0]
            save_snapshot(db(), aid, snap)
        return {"id": aid}

    @api.get("/workspaces/{wid}/assessments")
    async def listing(wid: str):
        found = assessment_summaries(db(), wid)
        return [dict(r, verified=verify_snapshot(db(), r["id"])) for r in found]

    @api.get("/assessments/{aid}")
    async def get(aid: str):
        return detail(db(), aid)

    @api.patch("/assessments/{aid}")
    async def update(aid: str, form: Docs):
        with atomic(db()):
            snap = snapshot_data(assessment(db(), aid, True)["snapshot_json"])
            snap["merchant_doc_requests"] = form.merchant_doc_requests
            save_snapshot(db(), aid, snap)
        return {"id": aid}

    @api.patch("/issues/{iid}")
    async def change_issue(iid: str, form: EditIssue):
        with atomic(db()):
            aid = issue_record(db(), iid)["assessment_id"]
            fields = form.model_dump(exclude_none=True)
            if "gate_effect" in fields:
                fields["statutory_block"] = int(form.gate_effect == "hard_block")
            if fields:
                db().execute(
                    "UPDATE assessment_issues SET " + ",".join(k + "=?" for k in fields) + " WHERE id=?",
                    (*fields.values(), iid),
                )
            if "gate_effect" in fields or "summary" in fields:
                snap = snapshot_data(assessment(db(), aid)["snapshot_json"])
                old = snap.get("effective_verdict") or {}
                issues = rows(db(), "SELECT * FROM assessment_issues WHERE assessment_id=? ORDER BY rowid", (aid,))
                hypothesis = bool(snap.get("has_hypothesis_conditions"))
                snap["effective_verdict"] = effective_verdict(
                    issues, hypothesis=hypothesis, overridden=old.get("overridden_from_prose", False),
                    prerequisites=old.get("prerequisites", []) if hypothesis else [
                        i["summary"] for i in issues if i["summary"] and
                        i["gate_effect"] in ("verify_before_launch", "commercial_mitigation")],
                )
                save_snapshot(db(), aid, snap)
        return {"id": iid}

    @api.post("/issues/{iid}/decisions")
    async def decide(iid: str, form: FormalDecision):
        with atomic(db()):
            issue = issue_record(db(), iid)
            parent = assessment(db(), issue["assessment_id"], True)
            if parent.get("contains_policy_waiver") and form.decision_kind == "accept_lawful_residual_risk":
                raise HTTPException(
                    409,
                    "本评估包含内部口径豁免测算，禁止按常规残余风险通过，须选择「批准内部制度例外」或「暂缓或拒绝业务」",
                )
            key = uuid4().hex
            insert(
                db(),
                "decisions",
                dict(id=key, workspace_id=issue["workspace_id"], issue_id=iid, **form.model_dump()),
            )
        return {"id": key}

    @api.delete("/decisions/{key}")
    async def remove(key: str):
        with atomic(db()):
            row = one(db(), "SELECT issue_id FROM decisions WHERE id=?", (key,))
            issue_record(db(), row["issue_id"])
            db().execute("DELETE FROM decisions WHERE id=?", (key,))
        return {"id": key}

    @api.post("/assessments/{aid}/finalize")
    async def finalize(aid: str):
        with atomic(db()):
            row = assessment(db(), aid)
            if row["status"] == "finalized" and verify_snapshot(db(), aid):
                return {"id": aid, "sha256": row["snapshot_sha256"]}
            digest = finalize_assessment(db(), aid)
        return {"id": aid, "sha256": digest}

    @api.post("/assessments/{aid}/revise")
    async def revise(aid: str):
        return {"id": revise_assessment(db(), aid)}

    @api.get("/assessments/{aid}/diff")
    async def diff(aid: str):
        prev = assessment(db(), aid)["prev_assessment_id"]
        if not prev:
            raise HTTPException(409, "此评估没有上一版")
        before, after = comparable(db(), prev), comparable(db(), aid)
        return {
            "previous_id": prev,
            "changes": [
                dict(key=k, before=before.get(k), after=after.get(k))
                for k in sorted(before.keys() | after.keys())
                if before.get(k) != after.get(k)
            ],
        }

    @api.post("/issues/{iid}/actions")
    async def create_action(iid: str, form: Action):
        with atomic(db()):
            issue = issue_record(db(), iid, False)
            key = uuid4().hex
            insert(
                db(),
                "actions",
                dict(id=key, issue_id=iid, workspace_id=issue["workspace_id"], **form.model_dump()),
            )
        return {"id": key}

    @api.patch("/actions/{key}")
    async def transition(key: str, form: Transition):
        with atomic(db()):
            current = one(db(), "SELECT * FROM actions WHERE id=?", (key,))
            if current["status"] in ("closed", "cancelled"):
                if all(current[k] == v for k, v in form.model_dump().items()):
                    return {"id": key}
                raise HTTPException(409, "此待办已经结项或取消")
            db().execute(
                """UPDATE actions SET status=?,closing_evidence_id=?,resolution_note=?,closed_at=? WHERE id=?""",
                (
                    form.status,
                    form.closing_evidence_id,
                    form.resolution_note,
                    now() if form.status == "closed" else None,
                    key,
                ),
            )
        return {"id": key}

    @api.post("/assessments/{aid}/export")
    async def export(aid: str, form: Export):
        blacklist = store.values().get("FINRISK_BLACKLIST", "").split(",")
        return {"text": export_text(db(), aid, form, [word.strip() for word in blacklist])}

    @api.post("/backups")
    async def backup():
        path = Path(database_path).parent / "backups" / ("finrisk-" + uuid4().hex + ".sqlite")
        return {"filename": hot_backup(db(), path).name, "verified": True}

    return api
