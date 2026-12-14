"""Human-reviewed, transactionally committed packages with package-local @ references."""
import json
from datetime import date, datetime, timedelta
from typing import Annotated, Literal, Self
from uuid import uuid4

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, JsonValue, model_validator

from .db import atomic


# Definition order also orders inserts, so draft items may arrive in any order.
TABLES = {
    "entity": "entities", "license": "licenses", "account": "accounts", "corridor": "corridors",
    "flow": "flows", "evidence": "evidences", "fact": "facts", "control": "controls",
}
REFERENCES = {
    "parent_entity_id": "entity",
    "issuer_entity_id": "entity", "legal_holder_entity_id": "entity",
    "instruction_controller_entity_id": "entity", "upstream_correspondent_entity_id": "entity",
    "owner_entity_id": "entity", "entity_id": "entity", "from_entity_id": "entity",
    "to_entity_id": "entity", "via_account_id": "account", "account_id": "account",
    "corridor_id": "corridor", "flow_id": "flow", "evidence_id": "evidence",
    "evidence_ids": "evidence", "corridor_ids": "corridor", "entity_ids": "entity",
}

VALID_PROPOSAL_ROUTES = frozenset({
    "profile_unknown_fill",
    "planned_todo",
    "internal_policy",
    "active_corridor",
})

PROFILE_UNKNOWN_FIELDS = {
    "entity": {
        "ownership_origin",
        "ops_substance_status",
        "outsourcing_sla_status",
        "pcg_status",
        "extraterritorial_flags",
    },
    "account": {
        "legal_ownership_status",
        "setoff_waived_status",
        "correspondent_bank",
        "clearing_network",
        "local_licensed_partner",
        "channel_status",
    },
}


class Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


Text = Annotated[str, Field(pattern=r"\S")]


def iso_date(value):
    date.fromisoformat(value)
    return value


def iso_datetime(value):
    datetime.fromisoformat(value)
    return value


DateText = Annotated[str, AfterValidator(iso_date), Field(description="ISO 8601 date")]
DateTimeText = Annotated[str, AfterValidator(iso_datetime), Field(description="ISO 8601 datetime")]


class EntityFields(Closed):
    name: Text
    entity_kind: Text = "unknown"
    jurisdiction: Text | None = None


class LicenseFields(Closed):
    entity_id: Text
    license_kind: Text
    scope_desc: Text | None = None
    valid_from: DateText | None = None
    valid_to: DateText | None = None

    @model_validator(mode="after")
    def check_term(self) -> Self:
        if self.valid_from and self.valid_to and date.fromisoformat(self.valid_from) > date.fromisoformat(self.valid_to):
            raise ValueError("Invalid license date range")
        return self


class AccountFields(Closed):
    name: Text
    account_kind: Text = "unknown"
    issuer_entity_id: Text | None = None
    legal_holder_entity_id: Text | None = None
    instruction_controller_entity_id: Text | None = None
    upstream_correspondent_entity_id: Text | None = None
    legal_ownership_status: Text = "unknown"
    setoff_waived_status: Text = "unknown"


class CorridorFields(Closed):
    name: Text
    owner_entity_id: Text | None = None


class FlowFields(Closed):
    corridor_id: Text
    flow_kind: Literal["fund_flow", "goods_flow", "contract_relation", "payment_instruction",
                       "data_transfer", "control_authority", "dependency_rail"]
    from_entity_id: Text | None = None
    to_entity_id: Text | None = None
    via_account_id: Text | None = None


def substantive(value):
    if isinstance(value, (list, dict)):
        return any(substantive(v) for v in (value.values() if isinstance(value, dict) else value))
    if isinstance(value, str):
        return value.strip().casefold() not in {"", "unknown", "n/a", "tbd", "待核", "未知", "待确认", "未提供"}
    return value is not None


class FactFields(Closed):
    field_name: Text
    value: JsonValue
    state_layer: Literal["planned", "observed", "verified_test"]
    epistemic_status: Literal["verified", "claimed", "assumed", "unknown", "conflicted",
                              "disproved", "not_applicable", "stale"]
    entity_id: Text | None = None
    account_id: Text | None = None
    corridor_id: Text | None = None
    flow_id: Text | None = None
    conflict_group_id: Text | None = None
    valid_from: DateText | None = None
    valid_to: DateText | None = None
    verified_at: DateTimeText | None = None
    evidence_ids: list[Text] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_claim(self) -> Self:
        _json(self.value)
        if self.epistemic_status == "unknown" or not substantive(self.value):
            raise ValueError("待核缺口不可提议入账")
        if self.epistemic_status == "conflicted" and not self.conflict_group_id:
            raise ValueError("Conflicted facts need a group")
        if self.valid_from and self.valid_to and self.valid_from > self.valid_to:
            raise ValueError("Invalid business date range")
        if (self.epistemic_status == "verified" or self.state_layer == "verified_test") and not self.evidence_ids:
            raise ValueError("Verified fact requires verified evidence")
        return self


class ControlFields(Closed):
    name: Text
    scope_desc: Text
    implementation_status: Literal["not_built", "designed", "implemented_unverified", "operational"] = "not_built"
    verification_conclusion: Literal["unverified", "verified_effective_in_scope", "deficient", "evidence_expired"] = "unverified"
    evidence_id: Text | None = None
    last_verified_at: DateTimeText | None = None
    review_due_date: DateText | None = None
    corridor_ids: list[Text] = Field(default_factory=list)
    entity_ids: list[Text] = Field(default_factory=list)


class EvidenceFields(Closed):
    description: Text
    status: Literal["unverified"] = "unverified"


class LocalCandidate(Closed):
    ref: str = Field(pattern=r"^@[\w.-]+$")


class EntityCandidate(LocalCandidate):
    kind: Literal["entity"]
    fields: EntityFields


class LicenseCandidate(LocalCandidate):
    kind: Literal["license"]
    fields: LicenseFields


class AccountCandidate(LocalCandidate):
    kind: Literal["account"]
    fields: AccountFields


class CorridorCandidate(LocalCandidate):
    kind: Literal["corridor"]
    fields: CorridorFields


class FlowCandidate(LocalCandidate):
    kind: Literal["flow"]
    fields: FlowFields


class FactCandidate(LocalCandidate):
    kind: Literal["fact"]
    fields: FactFields


class ControlCandidate(LocalCandidate):
    kind: Literal["control"]
    fields: ControlFields


class EvidenceCandidate(LocalCandidate):
    kind: Literal["evidence"]
    fields: EvidenceFields


Candidate = Annotated[EntityCandidate | LicenseCandidate | AccountCandidate | CorridorCandidate | FlowCandidate |
                      FactCandidate | ControlCandidate | EvidenceCandidate, Field(discriminator="kind")]


class Package(Closed):
    objects: list[Candidate] = Field(min_length=1)

    def references(self):
        for obj in self.objects:
            for key in obj.fields.model_fields_set & REFERENCES.keys():
                value = getattr(obj.fields, key)
                if isinstance(value, list):
                    if len(set(value)) != len(value):
                        raise ValueError("Duplicate evidence or control link")
                    for ref in value:
                        yield ref, REFERENCES[key]
                elif value is not None:
                    yield value, REFERENCES[key]

    @model_validator(mode="after")
    def check_local_references(self) -> Self:
        for obj in self.objects:
            label = getattr(obj.fields, "name", getattr(obj.fields, "license_kind", None))
            if label is not None and not substantive(label):
                raise ValueError("待核对象不可提议入账")
        kinds = {obj.ref: obj.kind for obj in self.objects}
        if len(kinds) != len(self.objects):
            raise ValueError("Duplicate package-local ref")
        for ref, kind in self.references():
            if ref.startswith("@") and kinds.get(ref) != kind:
                raise ValueError("Missing or mistyped package-local reference")
        return self


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def validate_package(package):
    """Check the JSON structure, types, local references and provenance claims without database writes."""
    parsed = Package.model_validate(package)
    return [(ref, kind) for ref, kind in parsed.references() if not ref.startswith("@")]


def _validate_in_workspace(db, workspace_id, package):
    for ref, kind in validate_package(package):
        if not db.execute(f"SELECT 1 FROM {TABLES[kind]} WHERE workspace_id=? AND id=?",
                          (workspace_id, ref)).fetchone():
            raise ValueError("Unknown reference in this workspace")
    for obj in package["objects"]:
        fields = obj["fields"]
        required_evidence = []
        if obj["kind"] == "fact" and (fields["epistemic_status"] == "verified" or fields["state_layer"] == "verified_test"):
            required_evidence = fields["evidence_ids"]
        if obj["kind"] == "control" and fields.get("verification_conclusion") == "verified_effective_in_scope":
            if not fields.get("last_verified_at") or not fields.get("evidence_id"):
                raise ValueError("Effective control requires a dated verification and evidence")
            required_evidence = [fields["evidence_id"]]
        for evidence_id in required_evidence:
            if not db.execute("SELECT 1 FROM evidences WHERE workspace_id=? AND id=? AND status='verified'",
                              (workspace_id, evidence_id)).fetchone():
                raise ValueError("Verified evidence unavailable")


def start_chat(db, text, *, title="快问"):
    """Persist just the conversation. The first message needs no existing business profile."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("A question is required")
    session_id, message_id = uuid4().hex, uuid4().hex
    with atomic(db):
        db.execute("INSERT INTO sessions(id,title) VALUES (?,?)", (session_id, title))
        db.execute("INSERT INTO messages(id,session_id,role,body) VALUES (?,?,'user',?)",
                   (message_id, session_id, text))
    return session_id, message_id


def classify_proposal_route(db, workspace_id, package, *, turn_mode: str = "review") -> str:
    """Classify a staged proposal into one of the four strict routing lanes."""
    if turn_mode == "design_sandbox":
        return "planned_todo"
    objects = package.get("objects") or []
    kinds = {obj.get("kind") for obj in objects}
    if kinds & {"entity", "license", "account"}:
        return "planned_todo"
    if workspace_id and objects and all(obj.get("kind") == "fact" for obj in objects):
        unknown_fill_hit = True
        for obj in objects:
            fields = obj.get("fields") or {}
            if fields.get("state_layer") == "planned":
                unknown_fill_hit = False
                break
            fname = fields.get("field_name")
            eid = fields.get("entity_id")
            aid = fields.get("account_id")
            if eid and not str(eid).startswith("@") and fname in PROFILE_UNKNOWN_FIELDS["entity"]:
                col = "extraterritorial_flags_json" if fname == "extraterritorial_flags" else fname
                row = db.execute(
                    f"SELECT {col} FROM entities WHERE workspace_id=? AND id=? AND is_active=1",
                    (workspace_id, eid),
                ).fetchone()
                if not row or (row[0] not in (None, "", "unknown", "[]")):
                    unknown_fill_hit = False
                    break
            elif aid and not str(aid).startswith("@") and fname in PROFILE_UNKNOWN_FIELDS["account"]:
                row = db.execute(
                    f"SELECT {fname} FROM accounts WHERE workspace_id=? AND id=? AND is_active=1",
                    (workspace_id, aid),
                ).fetchone()
                if not row or (row[0] not in (None, "", "unknown")):
                    unknown_fill_hit = False
                    break
            else:
                unknown_fill_hit = False
                break
        if unknown_fill_hit:
            return "profile_unknown_fill"
    if "control" in kinds:
        return "internal_policy"
    if kinds <= {"corridor", "flow", "fact", "evidence"}:
        has_planned = any(
            obj.get("kind") == "fact" and (obj.get("fields") or {}).get("state_layer") == "planned"
            for obj in objects
        )
        if not has_planned and (kinds & {"corridor", "flow"}):
            return "active_corridor"
    return "planned_todo"


def stage_package(db, session_id, package, source_message_id=None, *, proposal_route=None, turn_mode="review"):
    with atomic(db):
        session = db.execute("SELECT workspace_id FROM sessions WHERE id=?", (session_id,)).fetchone()
        if session is None:
            raise ValueError("Unknown session")
        _validate_in_workspace(db, session["workspace_id"], package)
        route = (
            proposal_route
            if proposal_route in VALID_PROPOSAL_ROUTES
            else classify_proposal_route(db, session["workspace_id"], package, turn_mode=turn_mode)
        )
        proposal_id = uuid4().hex
        db.execute("""
            INSERT INTO fact_proposals(id,session_id,package_json,source_message_id,proposal_route)
            VALUES (?,?,?,?,?)
        """, (proposal_id, session_id, _json(package), source_message_id, route))
    return proposal_id


def check_proposal_confirm_allowed(db, proposal_id):
    """Guard the ordinary HTTP confirm endpoint against polluting Layer 1 formal profile tables."""
    row = db.execute(
        "SELECT proposal_route, package_json FROM fact_proposals WHERE id=?",
        (proposal_id,),
    ).fetchone()
    if row is None:
        raise ValueError("No reviewable proposal")
    route = row["proposal_route"]
    if route == "profile_unknown_fill":
        raise ValueError("profile_unknown_fill_requires_snapshot_review")
    if route == "planned_todo":
        pkg = json.loads(row["package_json"])
        if any(obj.get("kind") in ("entity", "license", "account") for obj in pkg.get("objects") or []):
            raise ValueError("planned_todo_forbids_direct_profile_write")


PROFILE_WRITE_CONFLICT = "主体、牌照与通道变更须通过机构档案差异复核与快照提交接口完成，禁止绕过版本链直接修改"


def guard_profile_write(db, workspace_id, *, editing=False):
    if editing or db.execute(
        "SELECT 1 FROM workspaces WHERE id=? AND active_snapshot_id IS NOT NULL", (workspace_id,)
    ).fetchone():
        raise ValueError(PROFILE_WRITE_CONFLICT)


def _insert_object(db, workspace_id, obj, ids):
    kind = obj["kind"]
    if kind in ("entity", "license", "account"):
        guard_profile_write(db, workspace_id)
    object_id = ids[obj["ref"]]
    row = {"id": object_id, "workspace_id": workspace_id}
    links = []
    for field, value in obj["fields"].items():
        if field == "value":
            row["value_json"] = _json(value)
        elif field.endswith("_ids"):
            links.extend((field[:-1], ids.get(ref, ref)) for ref in value)
        else:
            row[field] = ids.get(value, value) if field in REFERENCES else value
    columns = ",".join(row)
    marks = ",".join("?" for _ in row)
    db.execute(f"INSERT INTO {TABLES[kind]}({columns}) VALUES ({marks})", tuple(row.values()))
    for target_column, target_id in links:
        if kind == "fact":
            db.execute("INSERT INTO fact_evidences VALUES (?,?,?)", (workspace_id, object_id, target_id))
        else:
            db.execute(f"INSERT INTO control_links(workspace_id,control_id,{target_column}) VALUES (?,?,?)",
                       (workspace_id, object_id, target_id))


def confirm_package(db, proposal_id, *, edited_package=None):
    """Apply an explicit human review once, including all dependencies, or apply nothing."""
    with atomic(db):
        row = db.execute("""
            SELECT p.*,s.workspace_id,s.title FROM fact_proposals p JOIN sessions s ON s.id=p.session_id
            WHERE p.id=?
        """, (proposal_id,)).fetchone()
        if row is None or row["status"] == "ignored":
            raise ValueError("No reviewable proposal")
        if row["status"] == "confirmed":
            if edited_package is not None and edited_package != json.loads(row["package_json"]):
                raise ValueError("Proposal already confirmed with different contents")
            return json.loads(row["resolved_refs_json"])
        package = json.loads(row["package_json"]) if edited_package is None else edited_package
        workspace_id = row["workspace_id"]
        _validate_in_workspace(db, workspace_id, package)
        if workspace_id is None:
            workspace_id = uuid4().hex
            db.execute("INSERT INTO workspaces(id,name) VALUES (?,?)", (workspace_id, row["title"] or "新档案"))
            db.execute("UPDATE sessions SET workspace_id=? WHERE id=?", (workspace_id, row["session_id"]))
        ids = {obj["ref"]: uuid4().hex for obj in package["objects"]}
        for kind in TABLES:
            for obj in package["objects"]:
                if obj["kind"] == kind:
                    _insert_object(db, workspace_id, obj, ids)
        db.execute("""
            UPDATE fact_proposals SET status='confirmed', package_json=?, resolved_refs_json=? WHERE id=?
        """, (_json(package), _json(ids), proposal_id))
    return ids


def ignore_package(db, proposal_id):
    with atomic(db):
        row = db.execute("SELECT status FROM fact_proposals WHERE id=?", (proposal_id,)).fetchone()
        if row is None or row["status"] == "confirmed":
            raise ValueError("No reviewable proposal")
        if row["status"] == "pending":
            db.execute("UPDATE fact_proposals SET status='ignored' WHERE id=?", (proposal_id,))


def _summarize_package_objects(objects: list[dict]) -> str:
    parts: list[str] = []
    for obj in objects:
        fields = obj.get("fields") or {}
        kind = obj.get("kind") or ""
        label = (
            fields.get("name")
            or fields.get("license_kind")
            or fields.get("field_name")
            or fields.get("description")
            or fields.get("flow_kind")
            or kind
        )
        val = fields.get("value")
        if val is not None:
            val_text = val if isinstance(val, str) else json.dumps(val, ensure_ascii=False)
            parts.append(f"{label}：{val_text}")
        else:
            parts.append(str(label))
    return "；".join(p for p in parts if p) or "待办筹备事项"


def proposal_corridors(package, session_corridor):
    explicit = {package.get("corridor_id")}
    explicit.update(obj["fields"].get("corridor_id") for obj in package.get("objects", []))
    existing = {cid for cid in explicit if cid and not cid.startswith("@")}
    return sorted(existing) or ([session_corridor] if session_corridor else [])


def route_proposal_to_todo(db, proposal_id: str, *, note: str | None = None) -> dict:
    """Persist a planned_todo proposal as a Layer 2 planned fact without touching Layer 1 profile tables."""
    with atomic(db):
        row = db.execute(
            """SELECT p.*, s.workspace_id, s.title, s.corridor_id
               FROM fact_proposals p JOIN sessions s ON s.id = p.session_id
               WHERE p.id=?""",
            (proposal_id,),
        ).fetchone()
        if row is None or row["status"] == "ignored":
            raise ValueError("No reviewable proposal")
        if row["proposal_route"] != "planned_todo":
            raise ValueError("Proposal route is not planned_todo")
        if row["status"] == "confirmed":
            return json.loads(row["resolved_refs_json"])
        workspace_id = row["workspace_id"]
        if not workspace_id:
            raise ValueError("Session is not bound to a workspace")
        package = json.loads(row["package_json"])
        objects = package.get("objects") or []
        corridors = proposal_corridors(package, row["corridor_id"])
        if len(corridors) > 1:
            raise ValueError("计划待办涉及多个业务，请拆分提议")
        cid = corridors[0] if corridors else None
        summary = _summarize_package_objects(objects)
        fid = uuid4().hex
        payload = {
            "summary": summary,
            "note": (note or "").strip(),
            "objects": objects,
            "proposal_id": proposal_id,
            "session_title": row["title"] or "",
        }
        db.execute(
            """INSERT INTO facts(id, workspace_id, corridor_id, field_name, value_json, state_layer, epistemic_status)
               VALUES (?, ?, ?, 'planned_todo', ?, 'planned', 'claimed')""",
            (fid, workspace_id, cid, _json(payload)),
        )
        resolved = {"planned_fact_id": fid, "summary": summary}
        db.execute(
            "UPDATE fact_proposals SET status='confirmed', resolved_refs_json=? WHERE id=?",
            (_json(resolved), proposal_id),
        )
        return resolved


def route_proposal_to_internal_policy(
    db,
    proposal_id: str,
    *,
    title: str | None = None,
    body: str | None = None,
    applicability_conditions: str | None = None,
    jurisdiction: str | None = None,
    review_due_date: str | None = None,
) -> dict:
    """Persist an internal_policy proposal into workspace private_knowledge (org_house_view)."""
    from .private_knowledge import PrivateInput, create_private

    with atomic(db):
        row = db.execute(
            """SELECT p.*, s.workspace_id, s.title
               FROM fact_proposals p JOIN sessions s ON s.id = p.session_id
               WHERE p.id=?""",
            (proposal_id,),
        ).fetchone()
        if row is None or row["status"] == "ignored":
            raise ValueError("No reviewable proposal")
        if row["proposal_route"] != "internal_policy":
            raise ValueError("Proposal route is not internal_policy")
        if row["status"] == "confirmed":
            return json.loads(row["resolved_refs_json"])
        workspace_id = row["workspace_id"]
        if not workspace_id:
            raise ValueError("Session is not bound to a workspace")
        package = json.loads(row["package_json"])
        objects = package.get("objects") or []
        ctrl = next((o.get("fields") or {} for o in objects if o.get("kind") == "control"), {})
        summary = _summarize_package_objects(objects)
        eff_title = (title or ctrl.get("name") or summary)[:120].strip() or "内部审单口径"
        eff_body = (body or ctrl.get("scope_desc") or summary).strip() or eff_title
        eff_cond = (applicability_conditions or f"来源于工作台审单沉淀（{row['title'] or '当前会话'}）").strip()
        eff_jur = (jurisdiction or "INTL").strip()
        eff_due = review_due_date or (date.today() + timedelta(days=180)).isoformat()
        form = PrivateInput(
            source_tier="org_house_view",
            title=eff_title,
            body=eff_body,
            applicability_conditions=eff_cond,
            jurisdiction=eff_jur,
            review_due_date=eff_due,
            sensitivity="internal",
            provenance="local_only",
        )
        created = create_private(db, workspace_id, form)
        resolved = {"private_knowledge_id": created["id"], "title": created["title"]}
        db.execute(
            "UPDATE fact_proposals SET status='confirmed', resolved_refs_json=? WHERE id=?",
            (_json(resolved), proposal_id),
        )
        return resolved
