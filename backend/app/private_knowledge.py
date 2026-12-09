"""Workspace-owned positions, their review lifecycle and scoped retrieval."""
from datetime import date
import hashlib
import json
import re
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import ValidationError, field_validator, model_validator

from .db import atomic
from .governance import insert, one, rows
from .impact import PARTY_ROLES, UPSTREAM, workspace_paths
from .knowledge import _mentioned, grams
from .proposals import Closed, DateText, Text


class PrivateInput(Closed):
    source_tier: Literal["org_house_view", "external_counsel", "bank_policy", "historical_experience"]
    title: Text
    body: Text
    applicability_conditions: Text
    jurisdiction: Text
    entity_id: Text | None = None
    corridor_id: Text | None = None
    effective_from: DateText | None = None
    effective_to: DateText | None = None
    review_due_date: DateText
    sensitivity: Literal["public", "internal", "confidential", "restricted_str"] | None = None
    provenance: Literal["local_only", "manually_redacted", "synthetic"] = "local_only"

    @field_validator("effective_from", "effective_to", "review_due_date")
    @classmethod
    def canonical_day(cls, value):
        return date.fromisoformat(value).isoformat() if value else value

    @model_validator(mode="after")
    def term_and_classification(self):
        if self.effective_from and self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("终止日期早于生效日期")
        if self.sensitivity is None:
            self.sensitivity = "confidential" if self.source_tier == "external_counsel" else "internal"
        return self


def _record(db, wid, key):
    record = one(db, "SELECT * FROM private_knowledge WHERE workspace_id=? AND id=?", (wid, key))
    return dict(record, review_overdue=record["review_due_date"] < date.today().isoformat())


def _current(db, wid, key):
    record = _record(db, wid, key)
    if record["superseded_by_id"]:
        raise HTTPException(409, "此版本已替代，请选择现行版本")
    return record


def _index(db, wid, key, form):
    terms = grams(" ".join((form.title, form.applicability_conditions, form.body)))
    db.execute("DELETE FROM private_knowledge_fts WHERE workspace_id=? AND id=?", (wid, key))
    db.execute("INSERT INTO private_knowledge_fts(id,workspace_id,tokens) VALUES(?,?,?)",
               (key, wid, " ".join(terms)))


def create_private(db, wid, form: PrivateInput, supersedes_id=None, source_event_id=None):
    key = uuid4().hex
    with atomic(db):
        one(db, "SELECT id FROM workspaces WHERE id=?", (wid,))
        if supersedes_id:
            _current(db, wid, supersedes_id)
        insert(db, "private_knowledge", dict(id=key, workspace_id=wid, source_event_id=source_event_id,
                                             **form.model_dump()))
        _index(db, wid, key, form)
        if supersedes_id:
            db.execute("UPDATE private_knowledge SET superseded_by_id=? WHERE workspace_id=? AND id=?",
                       (key, wid, supersedes_id))
        return _record(db, wid, key)


def register_private_knowledge(db):
    api = APIRouter(prefix="/api/workspaces/{wid}/private-knowledge")

    @api.get("")
    async def listing(wid: str):
        one(db(), "SELECT id FROM workspaces WHERE id=?", (wid,))
        today = date.today().isoformat()
        return [dict(r, review_overdue=r["review_due_date"] < today) for r in rows(
            db(), "SELECT * FROM private_knowledge WHERE workspace_id=? ORDER BY rowid DESC", (wid,))]

    @api.post("")
    async def create(wid: str, form: PrivateInput):
        return create_private(db(), wid, form)

    @api.post("/{key}/supersede")
    async def supersede(wid: str, key: str, form: PrivateInput):
        return create_private(db(), wid, form, supersedes_id=key)

    @api.patch("/{key}")
    async def edit(wid: str, key: str, body: dict):
        with atomic(db()):
            current = _current(db(), wid, key)
            fields = {k: current[k] for k in PrivateInput.model_fields}
            if "source_tier" in body and body["source_tier"] != current["source_tier"]:
                raise HTTPException(409, "版本类别固定，更换类别请新建口径")
            try:
                form = PrivateInput.model_validate(fields | body)
            except ValidationError:
                raise HTTPException(422, "请检查日期、必填项及口径字段")
            fields = form.model_dump()
            db().execute("UPDATE private_knowledge SET " + ",".join(k + "=?" for k in fields)
                         + " WHERE workspace_id=? AND id=?", (*fields.values(), wid, key))
            _index(db(), wid, key, form)
            return _record(db(), wid, key)

    return api


def externally_allowed(item):
    return item["sensitivity"] in {"public", "internal"} and item["provenance"] in {"synthetic", "manually_redacted"}


def _fingerprint(record):
    return hashlib.sha256(json.dumps(dict(record), ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def private_metadata(db, wid, scope, assessment_day=None):
    """Recheck sources of earlier generated text, including content edits and review expiry."""
    versions = scope.get("private_knowledge_versions", {})
    related = set(scope.get("related_private_knowledge_ids", ())) | set(versions)
    if not wid or not related:
        return []
    related_rows = rows(db, "SELECT * FROM private_knowledge WHERE workspace_id=? "
                        "AND id IN (SELECT value FROM json_each(?))", (wid, json.dumps(sorted(related))))
    found = [r for r in related_rows if r["id"] in versions]
    result = [{"sensitivity": r["sensitivity"], "provenance": r["provenance"]} for r in found]
    if any(r["sensitivity"] == "restricted_str" for r in related_rows):
        result.append({"sensitivity": "restricted_str", "provenance": "local_only"})
    day = date.today().isoformat()
    if len(found) != len(versions) or any(
        versions[r["id"]] != [_fingerprint(r), r["review_due_date"] < day] or
        assessment_day and ((r["effective_from"] and assessment_day < r["effective_from"]) or
                            (r["effective_to"] and assessment_day > r["effective_to"])) for r in found
    ):
        result.append({"sensitivity": "internal", "provenance": "local_only", "stale_reference": True})
    return result


def recall_private(db, wid, query, assessment_day, review_day, *, entity_ids=(), corridor_ids=(), external=False, waived_policy_ids=()):
    valid, stale, versions = [], [], {}
    waived_set = {str(pid).strip() for pid in (waived_policy_ids or ()) if str(pid).strip()}
    if not wid:
        return valid, stale, versions, [], False
    candidates = rows(db, """SELECT * FROM private_knowledge WHERE workspace_id=? AND superseded_by_id IS NULL
        AND (effective_from IS NULL OR effective_from<=?) AND (effective_to IS NULL OR effective_to>=?)""",
        (wid, assessment_day, assessment_day))
    if not candidates:
        return valid, stale, versions, [], False
    query_terms = set(list(dict.fromkeys(grams(query)))[:240])
    lexical = {}
    if query_terms:
        match = " OR ".join('"' + t + '"' for t in sorted(query_terms))
        # BM25's document frequencies include every tenant. Rank matches using
        # only the tokens returned for this workspace.
        lexical = {r["id"]: len(query_terms.intersection(r["tokens"].split())) for r in db.execute(
            "SELECT id,tokens FROM private_knowledge_fts WHERE workspace_id=? AND private_knowledge_fts MATCH ?",
            (wid, match))}
    local_areas = _mentioned(query) | set(re.findall(r"(?<![A-Za-z0-9])([A-Z]{2})(?![A-Za-z0-9])", query))
    query_lower = query.casefold()
    named_entities, named_corridors = set(), set()
    for table, ids in (("entities", named_entities), ("corridors", named_corridors)):
        for key, name in db.execute(f"SELECT id,name FROM {table} WHERE workspace_id=?", (wid,)):
            if name.casefold() in query_lower or re.search(
                r"(?<![a-z0-9_-])" + re.escape(key.casefold()) + r"(?![a-z0-9_-])", query_lower
            ):
                ids.add(key)
    if named_entities or named_corridors:
        entity_ids, corridor_ids = named_entities, named_corridors
    else:
        entity_ids, corridor_ids = set(entity_ids) - {None}, set(corridor_ids) - {None}
    if entity_ids or corridor_ids:
        selected_entities, selected_corridors = entity_ids.copy(), corridor_ids.copy()
        for path in workspace_paths(db, wid):
            parties = {path[k] for k in (*PARTY_ROLES, UPSTREAM)} - {None}
            if path["corridor_id"] in selected_corridors:
                entity_ids.update(parties)
            if parties & selected_entities:
                corridor_ids.add(path["corridor_id"])
    generic = not (entity_ids or corridor_ids or local_areas)
    ranked = []
    for r in candidates:
        target = r["entity_id"] in entity_ids or r["corridor_id"] in corridor_ids
        area = r["jurisdiction"] or ""
        geo = bool(area and (area.upper() in local_areas or _mentioned(area) & local_areas))
        associated = generic and bool(r["entity_id"] or r["corridor_id"])
        words = lexical.get(r["id"], 0)
        if target or geo or words or associated:
            ranked.append(((target, geo, associated, words), r))
    ranked.sort(key=lambda item: (tuple(-v for v in item[0]), item[1]["id"]))
    restricted = any(r["sensitivity"] == "restricted_str" for _, r in ranked)
    for _, r in ranked:
        if r["id"] in waived_set:
            continue
        if external and not externally_allowed(r):
            continue
        overdue = r["review_due_date"] < review_day
        if overdue:
            stale.append({k: r[k] for k in ("id", "title", "source_tier", "review_due_date")})
        elif len(valid) < 4:
            valid.append({k: r[k] for k in ("id", "source_tier", "title", "body", "applicability_conditions",
                                             "jurisdiction", "entity_id", "corridor_id", "effective_from",
                                             "effective_to", "review_due_date")})
        else:
            continue
        versions[r["id"]] = [_fingerprint(r), overdue]
    return valid, stale, versions, sorted(r["id"] for _, r in ranked), restricted
