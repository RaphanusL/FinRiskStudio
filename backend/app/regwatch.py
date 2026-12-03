"""Manual change intake, deterministic impact review and evidence-backed closure."""

from contextlib import contextmanager
from datetime import date
import sqlite3
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import field_validator, model_validator

from .db import atomic
from .governance import insert, now, one, rows
from .impact import scan_change_impacts
from .private_knowledge import PrivateInput, create_private
from .proposals import Closed, DateText, Text, substantive


@contextmanager
def _review_transaction(conn):
    try:
        with atomic(conn):
            yield
    except sqlite3.IntegrityError as exc:
        message = str(exc)
        if message in {
            "须关联本项冲击的待办或已定稿暂缓拒绝决策",
            "仍有待复核冲击，无法关闭",
            "已确认冲击仍缺少证据结项待办或已定稿的暂缓拒绝决策",
            "请先完成或取消当前整改待办，再修改复核依据",
        }:
            raise HTTPException(409, message) from exc
        raise


class Change(Closed):
    change_type: Literal["regulatory_or_sanctions_notice", "correspondent_or_rail_policy",
                         "license_or_contract_change", "control_or_evidence_event"]
    source: Text
    published_on: DateText | None = None
    effective_on: DateText | None = None
    raw_source_text: Text
    summary: Text
    target_jurisdiction: Text | None = None
    target_entity_id: Text | None = None
    target_account_id: Text | None = None
    target_corridor_id: Text | None = None
    target_control_id: Text | None = None
    target_evidence_id: Text | None = None

    @field_validator("published_on", "effective_on")
    @classmethod
    def canonical_date(cls, value):
        return date.fromisoformat(value).isoformat() if value else None

    @model_validator(mode="after")
    def target_required(self):
        if self.target_jurisdiction and not substantive(self.target_jurisdiction):
            raise ValueError("请选择明确法域")
        if not any((self.target_jurisdiction, self.target_entity_id, self.target_account_id,
                    self.target_corridor_id, self.target_control_id, self.target_evidence_id)):
            raise ValueError("请至少指定一项排查目标")
        return self


class Review(Closed):
    review_status: Literal["confirmed_impact", "false_positive_dismissed"]
    dismiss_rationale: Text | None = None
    linked_action_id: Text | None = None
    linked_decision_id: Text | None = None
    description: Text | None = None
    owner_role: Text | None = None

    @model_validator(mode="after")
    def review_basis(self):
        bases = sum(bool(value) for value in (self.linked_action_id, self.linked_decision_id, self.description))
        if self.owner_role and not self.description:
            raise ValueError("新建待办时可指定责任岗位")
        if self.review_status == "false_positive_dismissed":
            if not self.dismiss_rationale or bases:
                raise ValueError("排除冲击须单独填写理由")
        elif self.dismiss_rationale or bases != 1:
            raise ValueError("确认冲击时须新建待办或选择一项关联依据")
        return self


class Closure(Closed):
    closure_note: Text


class Promote(PrivateInput):
    supersedes_id: Text | None = None


def _event(conn, wid, eid):
    return one(conn, "SELECT * FROM change_events WHERE workspace_id=? AND id=?", (wid, eid))


def _detail(conn, wid, eid):
    event = _event(conn, wid, eid)
    impacts = rows(conn, """
        SELECT l.*,t.status action_status,t.description action_description,
               t.resolution_note action_resolution_note,v.status action_evidence_status,
               d.rationale decision_rationale
        FROM impact_links l LEFT JOIN actions t ON t.id=l.linked_action_id
        LEFT JOIN evidences v ON v.id=t.closing_evidence_id
        LEFT JOIN decisions d ON d.id=l.linked_decision_id
        WHERE l.workspace_id=? AND l.event_id=? ORDER BY l.rowid
    """, (wid, eid))
    by_id = {item["id"]: item for item in impacts}
    for item in impacts:
        item.update(eligible_actions=[], eligible_decisions=[], prior_actions=[])
    for previous in rows(conn, """
        SELECT t.impact_link_id,t.id,t.description,t.status,t.resolution_note
        FROM actions t JOIN impact_links l ON l.id=t.impact_link_id
        WHERE l.workspace_id=? AND l.event_id=? AND t.id IS NOT l.linked_action_id ORDER BY t.rowid
    """, (wid, eid)):
        by_id[previous.pop("impact_link_id")]["prior_actions"].append(previous)
    if impacts and event["status"] == "verified_open":
        actions = rows(conn, """
            WITH event_links AS (
                SELECT id FROM impact_links WHERE workspace_id=:wid AND event_id=:eid
            ), candidates(impact_id,action_id) AS (
                SELECT l.id,t.id FROM event_links l JOIN impact_issue_scope s ON s.impact_id=l.id
                JOIN actions t ON t.issue_id=s.issue_id WHERE s.workspace_id=:wid
                UNION ALL SELECT l.id,t.id FROM event_links l JOIN actions t ON t.impact_link_id=l.id
            )
            SELECT c.impact_id,t.id,t.description,t.status FROM candidates c JOIN actions t ON t.id=c.action_id
            LEFT JOIN evidences v ON v.id=t.closing_evidence_id
            WHERE t.status IN ('open','in_progress') OR (t.status='closed' AND v.status='verified')
            ORDER BY c.impact_id,t.id
        """, {"wid": wid, "eid": eid})
        decisions = rows(conn, """
            SELECT s.impact_id,d.id,d.rationale FROM impact_final_decisions s
            JOIN impact_links l ON l.id=s.impact_id JOIN decisions d ON d.id=s.decision_id
            WHERE l.workspace_id=? AND l.event_id=? ORDER BY s.impact_id,d.id
        """, (wid, eid))
        for items, key in ((actions, "eligible_actions"), (decisions, "eligible_decisions")):
            for option in items:
                by_id[option.pop("impact_id")][key].append(option)
    event["impacts"] = impacts
    event["knowledge_items"] = rows(conn, """
        SELECT id,title FROM private_knowledge WHERE workspace_id=? AND source_event_id=? ORDER BY rowid
    """, (wid, eid))
    return event


def register_regwatch(db):
    api = APIRouter(prefix="/api/workspaces/{wid}/change-events")

    @api.get("")
    async def list_events(wid: str):
        conn = db()
        one(conn, "SELECT id FROM workspaces WHERE id=?", (wid,))
        return {"items": rows(conn, """
            SELECT id,workspace_id,change_type,source,published_on,effective_on,summary,status,closed_at
            FROM change_events WHERE workspace_id=? ORDER BY rowid DESC
        """, (wid,))}

    @api.post("")
    async def create(wid: str, form: Change):
        eid, conn = uuid4().hex, db()
        with atomic(conn):
            one(conn, "SELECT id FROM workspaces WHERE id=?", (wid,))
            insert(conn, "change_events", dict(id=eid, workspace_id=wid, **form.model_dump()))
            return _detail(conn, wid, eid)

    @api.get("/{eid}")
    async def detail(wid: str, eid: str):
        return _detail(db(), wid, eid)

    @api.post("/{eid}/verify")
    async def verify(wid: str, eid: str):
        conn = db()
        with atomic(conn):
            event = _event(conn, wid, eid)
            if event["status"] == "closed":
                raise HTTPException(409, "事件已关闭")
            if event["status"] == "draft":
                conn.execute("UPDATE change_events SET status='verified_open' WHERE id=?", (eid,))
                for finding in scan_change_impacts(conn, wid, event):
                    insert(conn, "impact_links", dict(id=uuid4().hex, workspace_id=wid, event_id=eid, **finding))
            return _detail(conn, wid, eid)

    @api.post("/{eid}/impacts/{lid}/review")
    async def review(wid: str, eid: str, lid: str, form: Review):
        conn = db()
        with _review_transaction(conn):
            if _event(conn, wid, eid)["status"] != "verified_open":
                raise HTTPException(409, "请在事件核验后、关闭前复核冲击")
            link = one(conn, "SELECT * FROM impact_links WHERE workspace_id=? AND event_id=? AND id=?",
                       (wid, eid, lid))
            action_id = form.linked_action_id
            existing = conn.execute("""
                SELECT t.*, v.status AS evidence_status FROM actions t
                LEFT JOIN evidences v ON v.id=t.closing_evidence_id
                WHERE t.workspace_id=? AND t.id=?
            """, (wid, link["linked_action_id"])).fetchone()
            if existing:
                active = existing["status"] in ("open", "in_progress")
                reusable = active or (existing["status"] == "closed" and existing["evidence_status"] == "verified")
                if (form.description and reusable and existing["impact_link_id"] == lid
                        and (form.description, form.owner_role) == (existing["description"], existing["owner_role"])):
                    action_id = existing["id"]
                if active and action_id != existing["id"]:
                    raise HTTPException(409, "请先完成或取消当前整改待办，再修改复核依据")
            if form.description and not action_id:
                action_id = uuid4().hex
                insert(conn, "actions", dict(id=action_id, workspace_id=wid, impact_link_id=lid,
                                            description=form.description, owner_role=form.owner_role))
            if form.linked_action_id:
                action = one(conn, """
                    SELECT t.status,v.status evidence_status FROM actions t
                    LEFT JOIN evidences v ON v.id=t.closing_evidence_id WHERE t.workspace_id=? AND t.id=?
                """, (wid, action_id))
                if action["status"] == "cancelled":
                    raise HTTPException(409, "已取消的待办不能作为整改依据")
                if action["status"] == "closed" and action["evidence_status"] != "verified":
                    raise HTTPException(409, "所选待办的结项证据已失效，请选择其他依据")
            conn.execute("""
                UPDATE impact_links SET review_status=?, dismiss_rationale=?, linked_action_id=?, linked_decision_id=?
                WHERE id=?
            """, (form.review_status, form.dismiss_rationale, action_id, form.linked_decision_id, lid))
            return _detail(conn, wid, eid)

    @api.post("/{eid}/close")
    async def close(wid: str, eid: str, form: Closure):
        conn = db()
        with _review_transaction(conn):
            event = _event(conn, wid, eid)
            if event["status"] == "closed" and event["closure_note"] == form.closure_note:
                return _detail(conn, wid, eid)
            if event["status"] != "verified_open":
                raise HTTPException(409, "请先核验事件并完成冲击处置")
            conn.execute("UPDATE change_events SET status='closed',closure_note=?,closed_at=? WHERE id=?",
                         (form.closure_note, now(), eid))
            return _detail(conn, wid, eid)

    @api.post("/{eid}/knowledge")
    async def promote(wid: str, eid: str, form: Promote):
        conn = db()
        with atomic(conn):
            if _event(conn, wid, eid)["status"] == "draft":
                raise HTTPException(409, "请先核验变更事件")
            private = PrivateInput.model_validate(form.model_dump(exclude={"supersedes_id"}, exclude_unset=True))
            return create_private(conn, wid, private, supersedes_id=form.supersedes_id, source_event_id=eid)

    return api
