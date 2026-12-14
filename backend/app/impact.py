"""Deterministic candidate impacts. Each finding retains its supporting dependency."""
from datetime import date

from .knowledge import REGIONS
from .proposals import substantive

PARTY_ROLES = ("owner_entity_id", "from_entity_id", "to_entity_id", "issuer_entity_id",
               "legal_holder_entity_id", "instruction_controller_entity_id")
UPSTREAM = "upstream_correspondent_entity_id"
RAIL_KINDS = ("fund_flow", "dependency_rail", "payment_instruction")


def business_paths(db, wid):
    """Named paths shared by model input, signed archives and the business view."""
    paths = {}
    for row in db.execute("""
        SELECT c.id,c.name,c.owner_entity_id,o.name owner_entity_name
        FROM corridors c LEFT JOIN entities o ON o.id=c.owner_entity_id
        WHERE c.workspace_id=? ORDER BY c.rowid""", (wid,)):
        paths[row["id"]] = dict(row, flows=[])
    for row in db.execute("""
        SELECT f.id,f.corridor_id,f.flow_kind,f.from_entity_id,f.to_entity_id,f.via_account_id,
               f.attributes_json,src.name from_entity_name,dst.name to_entity_name,
               a.name via_account_name,a.is_active via_account_active,a.issuer_entity_id,
               a.legal_holder_entity_id,a.instruction_controller_entity_id,
               a.upstream_correspondent_entity_id,u.name upstream_correspondent_name
        FROM flows f
        LEFT JOIN entities src ON src.id=f.from_entity_id
        LEFT JOIN entities dst ON dst.id=f.to_entity_id
        LEFT JOIN accounts a ON a.id=f.via_account_id
        LEFT JOIN entities u ON u.id=a.upstream_correspondent_entity_id
        WHERE f.workspace_id=? ORDER BY f.corridor_id,f.rowid""", (wid,)):
        path = paths[row["corridor_id"]]
        gap = _account_gap(row) if row["flow_kind"] in RAIL_KINDS else None
        path["flows"].append(dict(row, corridor_name=path["name"], upstream_gap=gap))
    return paths


def business_entities(path):
    ids = {path["owner_entity_id"]}
    for flow in path["flows"]:
        ids.update(flow[key] for key in (*PARTY_ROLES[1:], UPSTREAM))
    return ids - {None}


def control_links(db, wid):
    links = {}
    for row in db.execute("""
        SELECT control_id,corridor_id,entity_id FROM control_links
        WHERE workspace_id=? ORDER BY control_id,corridor_id,entity_id""", (wid,)):
        links.setdefault(row["control_id"], []).append(
            {"corridor_id": row["corridor_id"], "entity_id": row["entity_id"]})
    return links


def control_scope(links, cid, entity_ids):
    if not links:
        return "workspace"
    if any(link["corridor_id"] == cid for link in links):
        return "corridor"
    if any(link["entity_id"] in entity_ids for link in links):
        return "entity"
    return None


def workspace_paths(db, workspace_id, rails_only=False):
    flow_filter = "AND f.flow_kind IN (?,?,?)" if rails_only else ""
    return db.execute(f"""
        SELECT c.id AS corridor_id, f.id AS flow_id, f.flow_kind, c.owner_entity_id,
               f.from_entity_id, f.to_entity_id, f.via_account_id,
               a.issuer_entity_id, a.legal_holder_entity_id,
               a.instruction_controller_entity_id, a.upstream_correspondent_entity_id
        FROM corridors c
        LEFT JOIN flows f ON f.corridor_id=c.id {flow_filter}
        LEFT JOIN accounts a ON a.id=f.via_account_id
        WHERE c.workspace_id=? ORDER BY c.id, f.id
    """, (*RAIL_KINDS, workspace_id) if rails_only else (workspace_id,))


def _entity_match(row, entity_id):
    for role in PARTY_ROLES:
        if row[role] == entity_id:
            return "direct", role
    if row[UPSTREAM] == entity_id:
        return "indirect", UPSTREAM


def _account_gap(row):
    if not row["via_account_id"]:
        return "missing_via_account"
    if not row[UPSTREAM]:
        return "missing_upstream_correspondent"


def scan_spof(db, workspace_id, entity_id):
    if not db.execute("SELECT 1 FROM entities WHERE workspace_id=? AND id=?",
                      (workspace_id, entity_id)).fetchone():
        raise ValueError("Unknown dependency in workspace")
    findings = []
    for row in workspace_paths(db, workspace_id, rails_only=True):
        match = _entity_match(row, entity_id)
        gap = _account_gap(row)
        if not (match or gap):
            continue
        impact, reason = match or ("needs_verification", gap)
        findings.append({"corridor_id": row["corridor_id"], "flow_id": row["flow_id"],
                         "impact": impact, "reason": reason})
    return findings


def scan_control_impacts(db, workspace_id, as_of, evidence_id=None):
    """Follow expired or deficient controls through corridor and entity links, as of a date."""
    as_of = date.fromisoformat(as_of).isoformat()
    rows = db.execute("""
        WITH entity_corridors(entity_id, corridor_id) AS (
            SELECT owner_entity_id, id FROM corridors WHERE workspace_id=:ws
            UNION SELECT from_entity_id, corridor_id FROM flows WHERE workspace_id=:ws
            UNION SELECT to_entity_id, corridor_id FROM flows WHERE workspace_id=:ws
            UNION SELECT a.issuer_entity_id, f.corridor_id FROM flows f JOIN accounts a ON a.id=f.via_account_id
                WHERE f.workspace_id=:ws
            UNION SELECT a.legal_holder_entity_id, f.corridor_id FROM flows f JOIN accounts a ON a.id=f.via_account_id
                WHERE f.workspace_id=:ws
            UNION SELECT a.instruction_controller_entity_id, f.corridor_id FROM flows f JOIN accounts a ON a.id=f.via_account_id
                WHERE f.workspace_id=:ws
            UNION SELECT a.upstream_correspondent_entity_id, f.corridor_id FROM flows f JOIN accounts a ON a.id=f.via_account_id
                WHERE f.workspace_id=:ws
        ), findings AS (
            SELECT k.id AS control_id, coalesce(l.corridor_id, x.corridor_id) AS corridor_id,
                   CASE WHEN k.verification_conclusion='deficient' THEN 'deficient'
                        WHEN k.verification_conclusion='evidence_expired' OR e.status IN ('withdrawn','expired')
                          OR k.review_due_date < :as_of THEN 'evidence_expired'
                   END AS conclusion
            FROM controls k JOIN control_links l ON l.control_id=k.id
            LEFT JOIN evidences e ON e.id=k.evidence_id
            LEFT JOIN entity_corridors x ON x.entity_id=l.entity_id
            WHERE k.workspace_id=:ws AND (:evidence_id IS NULL OR k.evidence_id=:evidence_id)
        )
        SELECT DISTINCT control_id, corridor_id, conclusion FROM findings
        WHERE corridor_id IS NOT NULL AND conclusion IS NOT NULL ORDER BY control_id, corridor_id
    """, {"ws": workspace_id, "as_of": as_of, "evidence_id": evidence_id})
    return [dict(row) for row in rows]


def _region(value):
    if substantive(value):
        text = value.strip().casefold()
        return REGIONS.get(text, text.upper())


def _control_findings(db, wid, paths, target_control, target_evidence, add):
    entity_corridors = {}
    corridors = {row["corridor_id"] for row in paths}
    for row in paths:
        for role in (*PARTY_ROLES, UPSTREAM):
            if row[role]:
                entity_corridors.setdefault(row[role], set()).add(row["corridor_id"])

    targets = {target_control} if target_control else set()
    if target_evidence:
        evidence_controls = {r[0] for r in db.execute("""
            SELECT id FROM controls WHERE workspace_id=? AND evidence_id=?
            UNION SELECT control_id FROM control_tests WHERE workspace_id=? AND evidence_id=?
        """, (wid, target_evidence, wid, target_evidence))}
        targets.update(evidence_controls)
        if not evidence_controls:
            for corridor in corridors:
                add(corridor, None, None, "needs_verification", "unmapped_evidence")

    covered = set()
    located = set()
    for link in db.execute("SELECT * FROM control_links WHERE workspace_id=?", (wid,)):
        control = link["control_id"]
        if link["corridor_id"]:
            affected = {link["corridor_id"]}
            impact, reason = "direct", "control_corridor"
        else:
            affected = entity_corridors.get(link["entity_id"], set())
            impact, reason = "indirect", "control_entity"
        covered.update(affected)
        if control in targets and affected:
            located.add(control)
            for corridor in affected:
                add(corridor, None, control, impact, reason)
    for control in targets - located:
        for corridor in corridors:
            add(corridor, None, control, "needs_verification", "unmapped_control")
    if located:
        for corridor in corridors - covered:
            add(corridor, None, None, "needs_verification", "missing_control_coverage")


def scan_change_impacts(db, workspace_id, event):
    """Scan only reviewed target fields; source text and summary cannot influence the graph."""
    event = dict(event)
    if event.get("workspace_id", workspace_id) != workspace_id:
        raise ValueError("事件不属于当前工作区")
    for field, table in (("target_entity_id", "entities"), ("target_account_id", "accounts"),
                         ("target_corridor_id", "corridors"), ("target_control_id", "controls"),
                         ("target_evidence_id", "evidences")):
        if event.get(field) and not db.execute(f"SELECT 1 FROM {table} WHERE workspace_id=? AND id=?",
                                              (workspace_id, event[field])).fetchone():
            raise ValueError("排查目标不存在或不属于当前工作区")
    paths = list(workspace_paths(db, workspace_id))
    entity = event.get("target_entity_id")
    account = event.get("target_account_id")
    jurisdiction = _region(event.get("target_jurisdiction"))
    findings = set()

    def add(corridor, flow, control, impact, reason):
        findings.add((corridor, flow, control, impact, reason))

    if event.get("target_corridor_id"):
        add(event["target_corridor_id"], None, None, "direct", "target_corridor")
    if event.get("target_control_id") or event.get("target_evidence_id"):
        _control_findings(db, workspace_id, paths, event.get("target_control_id"),
                          event.get("target_evidence_id"), add)

    if entity or account or jurisdiction:
        regions = {r[0]: _region(r[1]) for r in db.execute(
            "SELECT id,jurisdiction FROM entities WHERE workspace_id=?", (workspace_id,))}
        target_upstream_unknown = account and db.execute("""
            SELECT upstream_correspondent_entity_id IS NULL FROM accounts WHERE workspace_id=? AND id=?
        """, (workspace_id, account)).fetchone()[0]
        shared = {r[0] for r in db.execute("""
            SELECT DISTINCT upstream_correspondent_entity_id FROM accounts
            WHERE workspace_id=? AND upstream_correspondent_entity_id IS NOT NULL
              AND (id=? OR ? IN (issuer_entity_id,legal_holder_entity_id,instruction_controller_entity_id))
        """, (workspace_id, account, entity))}
        if entity:
            shared.update(r[UPSTREAM] for r in paths if r[UPSTREAM]
                          and any(r[role] == entity for role in PARTY_ROLES))
        without_rail = {r["corridor_id"] for r in paths}
        for row in paths:
            corridor, flow = row["corridor_id"], row["flow_id"]
            if row["flow_kind"] in RAIL_KINDS:
                without_rail.discard(corridor)
                gap = _account_gap(row)
                if gap:
                    add(corridor, flow, None, "needs_verification", gap)
            entity_match = _entity_match(row, entity) if entity else None
            if entity_match:
                add(corridor, flow, None, *entity_match)
            account_match = account and row["via_account_id"] == account
            if account_match:
                add(corridor, flow, None, "direct", "via_account_id")
            elif target_upstream_unknown and row[UPSTREAM]:
                add(corridor, flow, None, "needs_verification", "missing_target_upstream_correspondent")
            if row[UPSTREAM] in shared and not (entity_match or account_match):
                add(corridor, flow, None, "indirect", "shared_upstream_correspondent")
            if jurisdiction:
                local_regions = {regions[row[role]] for role in PARTY_ROLES if row[role]}
                upstream_region = regions.get(row[UPSTREAM])
                if jurisdiction in local_regions:
                    add(corridor, flow, None, "direct", "entity_jurisdiction")
                if jurisdiction == upstream_region:
                    add(corridor, flow, None, "indirect", "upstream_jurisdiction")
                if not local_regions or None in local_regions or (row[UPSTREAM] and not upstream_region):
                    add(corridor, flow, None, "needs_verification", "missing_jurisdiction")
        for corridor in without_rail:
            add(corridor, None, None, "needs_verification", "missing_flow")

    keys = ("corridor_id", "flow_id", "control_id", "impact_class", "reason_code")
    return [dict(zip(keys, finding)) for finding in sorted(
        findings, key=lambda item: tuple(v or "" for v in item))]
