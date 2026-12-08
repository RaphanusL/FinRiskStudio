"""Workspace registry, append-only control testing and evidence verification."""

from datetime import date, datetime, timezone
from uuid import uuid4
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import ValidationError

from . import impact
from .db import atomic
from .proposals import (
    AccountFields,
    Closed,
    CorridorFields,
    DateText,
    EntityFields,
    LicenseFields,
    TABLES,
    Text,
)


def rows(db, sql, params=()):
    return [dict(r) for r in db.execute(sql, params)]


def one(db, sql, params):
    row = db.execute(sql, params).fetchone()
    if row is None:
        raise HTTPException(404, "记录不存在或不属于该工作区")
    return dict(row)


def insert(db, table, fields):
    db.execute(
        f"INSERT INTO {table} ({','.join(fields)}) VALUES ({','.join('?' for _ in fields)})",
        tuple(fields.values()),
    )


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Name(Closed):
    name: Text


class Bind(Closed):
    workspace_id: Text


class DefaultWorkspace(Closed):
    is_default: bool


class Evidence(Closed):
    description: Text
    sensitivity: Literal["public", "internal", "confidential", "restricted_str"] = "internal"
    provenance: Literal["local_only", "manually_redacted", "synthetic"] = "local_only"


class Control(Closed):
    name: Text
    scope_desc: Text
    implementation_status: Literal["not_built", "designed", "implemented_unverified", "operational"] = (
        "not_built"
    )
    corridor_ids: list[Text] = []
    entity_ids: list[Text] = []


class Verify(Closed):
    verified_note: Text


class Sample(Closed):
    tested_at: DateText
    test_method: Literal["sampling", "reperformance", "walkthrough", "inquiry_only"]
    sample_size: int | None = None
    scope_covered: Text
    conclusion: Literal["verified_effective_in_scope", "deficient", "inconclusive"]
    evidence_id: Text | None = None
    findings_note: Text
    review_due_date: DateText | None = None


MODELS = {
    "entities": EntityFields,
    "licenses": LicenseFields,
    "accounts": AccountFields,
    "corridors": CorridorFields,
    "evidences": Evidence,
    "controls": Control,
}


def register_governance(db):
    api = APIRouter(prefix="/api")

    @api.post("/workspaces")
    async def create(form: Name):
        wid = uuid4().hex
        with atomic(db()):
            db().execute("INSERT INTO workspaces(id,name) VALUES (?,?)", (wid, form.name.strip()))
        return {"id": wid}

    @api.patch("/workspaces/{wid}")
    async def rename(wid: str, form: Name):
        with atomic(db()):
            if not db().execute("UPDATE workspaces SET name=? WHERE id=?", (form.name.strip(), wid)).rowcount:
                raise HTTPException(404, "工作区不存在")
        return {"id": wid}

    @api.post("/workspaces/{wid}/default")
    async def set_default(wid: str, form: DefaultWorkspace):
        with atomic(db()):
            one(db(), "SELECT id FROM workspaces WHERE id=?", (wid,))
            if form.is_default:
                db().execute("UPDATE workspaces SET is_default=0 WHERE is_default=1 AND id<>?", (wid,))
                db().execute("UPDATE workspaces SET is_default=1 WHERE id=?", (wid,))
            else:
                db().execute("UPDATE workspaces SET is_default=0 WHERE id=?", (wid,))
        return {"id": wid, "is_default": 1 if form.is_default else 0}

    @api.post("/sessions/{sid}/bind")
    async def bind(sid: str, form: Bind):
        with atomic(db()):
            session = one(db(), "SELECT workspace_id FROM sessions WHERE id=?", (sid,))
            if session["workspace_id"] not in (None, form.workspace_id):
                raise HTTPException(409, "会话已绑定其他工作区")
            db().execute("UPDATE sessions SET workspace_id=? WHERE id=?", (form.workspace_id, sid))
        return {"workspace_id": form.workspace_id}

    @api.get("/workspaces/{wid}/records")
    async def records(wid: str):
        one(db(), "SELECT id FROM workspaces WHERE id=?", (wid,))
        result = {
            table: rows(db(), f"SELECT * FROM {table} WHERE workspace_id=? ORDER BY rowid", (wid,))
            for table in (*TABLES.values(), "control_tests", "control_links")
        }
        result["control_impacts"] = impact.scan_control_impacts(db(), wid, date.today().isoformat())
        result["upstream_gaps"] = rows(
            db(),
            """
            SELECT c.id corridor_id,f.id flow_id,
            CASE WHEN f.via_account_id IS NULL THEN 'missing_via_account'
                 ELSE 'missing_upstream_correspondent' END reason
            FROM corridors c LEFT JOIN flows f ON f.corridor_id=c.id AND
              f.flow_kind IN ('fund_flow','dependency_rail','payment_instruction')
            LEFT JOIN accounts a ON a.id=f.via_account_id
            WHERE c.workspace_id=? AND a.upstream_correspondent_entity_id IS NULL""",
            (wid,),
        )
        return result

    @api.post("/workspaces/{wid}/controls/{cid}/tests")
    async def sample(wid: str, cid: str, form: Sample):
        fields = form.model_dump(exclude={"review_due_date"})
        key = uuid4().hex
        with atomic(db()):
            control = one(db(), "SELECT * FROM controls WHERE workspace_id=? AND id=?", (wid, cid))
            if form.review_due_date and form.review_due_date < form.tested_at:
                raise HTTPException(409, "复核日早于测试日")
            insert(db(), "control_tests", dict(id=key, workspace_id=wid, control_id=cid, **fields))
            if not control["last_verified_at"] or form.tested_at >= control["last_verified_at"][:10]:
                db().execute(
                    """UPDATE controls SET verification_conclusion=?, evidence_id=?,
                    last_verified_at=?,review_due_date=? WHERE id=?""",
                    (form.conclusion, form.evidence_id, form.tested_at, form.review_due_date, cid),
                )
        return {"id": key}

    @api.post("/workspaces/{wid}/evidences/{eid}/verify")
    async def verify(wid: str, eid: str, form: Verify):
        with atomic(db()):
            one(db(), "SELECT id FROM evidences WHERE workspace_id=? AND id=?", (wid, eid))
            db().execute(
                "UPDATE evidences SET status='verified',verified_at=?,verified_note=? WHERE id=?",
                (now(), form.verified_note.strip(), eid),
            )
        return {"status": "verified"}

    @api.post("/workspaces/{wid}/evidences/{eid}/{transition}")
    async def evidence_state(wid: str, eid: str, transition: Literal["expire", "withdraw"]):
        status = {"expire": "expired", "withdraw": "withdrawn"}[transition]
        with atomic(db()):
            one(db(), "SELECT id FROM evidences WHERE workspace_id=? AND id=?", (wid, eid))
            db().execute("UPDATE evidences SET status=? WHERE id=?", (status, eid))
        return {"status": status}

    def save(wid, table, body, key=None):
        if table not in MODELS:
            raise HTTPException(404, "档案类别不存在")
        model = MODELS[table]
        with atomic(db()):
            old = one(db(), f"SELECT * FROM {table} WHERE workspace_id=? AND id=?", (wid, key)) if key else {}
            merged = {k: v for k, v in old.items() if k in model.model_fields}
            try:
                fields = model.model_validate(merged | body).model_dump()
            except ValidationError:
                raise HTTPException(422, "请检查档案字段、日期和必填项")
            links = {k: fields.pop(k) for k in ("corridor_ids", "entity_ids") if k in fields}
            if key:
                if table == "evidences" and fields["description"] != old["description"]:
                    fields.update(status="unverified", verified_at=None, verified_note=None)
                coverage_changed = False
                for name, values in links.items():
                    if name in body:
                        column = name[:-1]
                        previous = {
                            r[0]
                            for r in db().execute(
                                f"SELECT {column} FROM control_links WHERE control_id=? AND {column} IS NOT NULL",
                                (key,),
                            )
                        }
                        coverage_changed |= set(values) != previous
                if table == "controls" and (
                    coverage_changed
                    or fields["scope_desc"] != old["scope_desc"]
                    or fields["implementation_status"] != old["implementation_status"]
                ):
                    fields.update(
                        verification_conclusion="unverified",
                        evidence_id=None,
                        last_verified_at=None,
                        review_due_date=None,
                    )
                db().execute(
                    f"UPDATE {table} SET " + ",".join(k + "=?" for k in fields) + " WHERE id=?",
                    (*fields.values(), key),
                )
            else:
                key = uuid4().hex
                insert(db(), table, dict(id=key, workspace_id=wid, **fields))
            for name, values in links.items():
                if name not in body:
                    continue
                column = name[:-1]
                db().execute(f"DELETE FROM control_links WHERE control_id=? AND {column} IS NOT NULL", (key,))
                for value in values:
                    insert(db(), "control_links", {"workspace_id": wid, "control_id": key, column: value})
        return {"id": key}

    @api.post("/workspaces/{wid}/{table}")
    async def add(wid: str, table: str, body: dict):
        return save(wid, table, body)

    @api.patch("/workspaces/{wid}/{table}/{key}")
    async def edit(wid: str, table: str, key: str, body: dict):
        return save(wid, table, body, key)

    return api
