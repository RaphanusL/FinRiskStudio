"""Deterministic candidate impacts. Each finding retains its supporting dependency."""
from datetime import date


def scan_spof(db, workspace_id, entity_id):
    if not db.execute("SELECT 1 FROM entities WHERE workspace_id=? AND id=?",
                      (workspace_id, entity_id)).fetchone():
        raise ValueError("Unknown dependency in workspace")
    rows = db.execute("""
        SELECT c.id AS corridor_id, f.id AS flow_id, c.owner_entity_id,
               f.from_entity_id, f.to_entity_id, f.via_account_id,
               a.issuer_entity_id, a.legal_holder_entity_id,
               a.instruction_controller_entity_id, a.upstream_correspondent_entity_id
        FROM corridors c
        LEFT JOIN flows f ON f.corridor_id=c.id AND f.flow_kind IN
            ('fund_flow','dependency_rail','payment_instruction')
        LEFT JOIN accounts a ON a.id=f.via_account_id
        WHERE c.workspace_id=? ORDER BY c.id, f.id
    """, (workspace_id,))
    findings = []
    for row in rows:
        direct = [field for field in ("owner_entity_id", "from_entity_id", "to_entity_id",
                  "issuer_entity_id", "legal_holder_entity_id", "instruction_controller_entity_id")
                  if row[field] == entity_id]
        if direct:
            impact, reason = "direct", direct[0]
        elif row["upstream_correspondent_entity_id"] == entity_id:
            impact, reason = "indirect", "upstream_correspondent_entity_id"
        elif not row["via_account_id"]:
            impact, reason = "needs_verification", "missing_via_account"
        elif not row["upstream_correspondent_entity_id"]:
            impact, reason = "needs_verification", "missing_upstream_correspondent"
        else:
            continue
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
