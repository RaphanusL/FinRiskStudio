"""Human-reviewed, transactionally committed packages with package-local @ references."""
import json
import re
from datetime import date, datetime
from uuid import uuid4

from .db import atomic


# Definition order also orders inserts, so draft items may arrive in any order.
TABLES = {
    "entity": "entities", "account": "accounts", "corridor": "corridors",
    "flow": "flows", "evidence": "evidences", "fact": "facts", "control": "controls",
}
REQUIRED = {
    "entity": {"name"}, "account": {"name"}, "corridor": {"name"},
    "flow": {"corridor_id", "flow_kind"}, "evidence": {"description"},
    "fact": {"field_name", "value", "state_layer", "epistemic_status"},
    "control": {"name", "scope_desc"},
}
OPTIONAL = {
    "entity": {"entity_kind", "jurisdiction"},
    "account": {"account_kind", "issuer_entity_id", "legal_holder_entity_id",
                "instruction_controller_entity_id", "upstream_correspondent_entity_id",
                "legal_ownership_status", "setoff_waived_status"},
    "corridor": {"owner_entity_id"},
    "flow": {"from_entity_id", "to_entity_id", "via_account_id"},
    "evidence": {"status"},
    "fact": {"entity_id", "account_id", "corridor_id", "flow_id", "conflict_group_id",
             "valid_from", "valid_to", "verified_at", "evidence_ids"},
    "control": {"implementation_status", "verification_conclusion", "evidence_id",
                "last_verified_at", "review_due_date", "corridor_ids", "entity_ids"},
}
REFERENCES = {
    "issuer_entity_id": "entity", "legal_holder_entity_id": "entity",
    "instruction_controller_entity_id": "entity", "upstream_correspondent_entity_id": "entity",
    "owner_entity_id": "entity", "entity_id": "entity", "from_entity_id": "entity",
    "to_entity_id": "entity", "via_account_id": "account", "account_id": "account",
    "corridor_id": "corridor", "flow_id": "flow", "evidence_id": "evidence",
    "evidence_ids": "evidence", "corridor_ids": "corridor", "entity_ids": "entity",
}
ENUMS = {
    "state_layer": {"planned", "observed", "verified_test"},
    "epistemic_status": {"verified", "claimed", "assumed", "unknown", "conflicted",
                         "disproved", "not_applicable", "stale"},
    "flow_kind": {"fund_flow", "goods_flow", "contract_relation", "payment_instruction",
                  "data_transfer", "control_authority", "dependency_rail"},
    "implementation_status": {"not_built", "designed", "implemented_unverified", "operational"},
    "verification_conclusion": {"unverified", "verified_effective_in_scope", "deficient", "evidence_expired"},
    # Existing evidence can be verified independently. Chat alone does not verify an exhibit.
    "status": {"unverified"},
}


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def validate_package(package):
    """Check the JSON structure, types, local references and provenance claims without database writes."""
    if not isinstance(package, dict) or set(package) != {"objects"}:
        raise ValueError("Expected an objects package")
    objects = package["objects"]
    if not isinstance(objects, list) or not objects:
        raise ValueError("Expected one or more objects")
    ref_kinds = {}
    refs = []
    for obj in objects:
        if not isinstance(obj, dict) or set(obj) != {"ref", "kind", "fields"}:
            raise ValueError("Expected ref, kind and fields")
        ref, kind, fields = obj["ref"], obj["kind"], obj["fields"]
        if not isinstance(ref, str) or not re.fullmatch(r"@[\w.-]+", ref) or ref in ref_kinds:
            raise ValueError("Invalid or duplicate package-local ref")
        if not isinstance(kind, str) or kind not in TABLES or not isinstance(fields, dict):
            raise ValueError("Unknown object type")
        if REQUIRED[kind] - fields.keys() or fields.keys() - (REQUIRED[kind] | OPTIONAL[kind]):
            raise ValueError("Missing or unrecognized fields")
        ref_kinds[ref] = kind
        for key, value in fields.items():
            if key == "value":
                _json(value)
                continue
            if key.endswith("_ids"):
                if not isinstance(value, list) or any(not isinstance(v, str) or not v.strip() for v in value):
                    raise ValueError("Expected list of reference IDs")
                if len(set(value)) != len(value):
                    raise ValueError("Duplicate evidence or control link")
                refs.extend((v, REFERENCES[key]) for v in value)
                continue
            if value is None and key not in REQUIRED[kind]:
                continue
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Expected a nonempty text field")
            if key in REFERENCES:
                refs.append((value, REFERENCES[key]))
            if key in ENUMS and value not in ENUMS[key]:
                raise ValueError(f"Invalid {key}")
            if key in ("valid_from", "valid_to", "review_due_date"):
                date.fromisoformat(value)
            if key in ("verified_at", "last_verified_at"):
                datetime.fromisoformat(value)
        if kind == "fact":
            if fields["epistemic_status"] == "conflicted" and not fields.get("conflict_group_id"):
                raise ValueError("Conflicted facts need a group")
            if fields.get("valid_from") and fields.get("valid_to") and fields["valid_from"] > fields["valid_to"]:
                raise ValueError("Invalid business date range")
            if fields["epistemic_status"] == "verified" or fields["state_layer"] == "verified_test":
                if not fields.get("evidence_ids"):
                    raise ValueError("Verified fact requires verified evidence")
    for ref, target in refs:
        if ref.startswith("@") and ref_kinds.get(ref) != target:
            raise ValueError("Missing or mistyped package-local reference")
    return [(ref, target) for ref, target in refs if not ref.startswith("@")]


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


def stage_package(db, session_id, package, source_message_id=None):
    with atomic(db):
        session = db.execute("SELECT workspace_id FROM sessions WHERE id=?", (session_id,)).fetchone()
        if session is None:
            raise ValueError("Unknown session")
        _validate_in_workspace(db, session["workspace_id"], package)
        proposal_id = uuid4().hex
        db.execute("""
            INSERT INTO fact_proposals(id,session_id,package_json,source_message_id)
            VALUES (?,?,?,?)
        """, (proposal_id, session_id, _json(package), source_message_id))
    return proposal_id


def _insert_object(db, workspace_id, obj, ids):
    kind = obj["kind"]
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
            db.execute("INSERT INTO workspaces VALUES (?,?)", (workspace_id, row["title"] or "新档案"))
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
