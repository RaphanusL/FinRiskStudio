ALTER TABLE flows ADD COLUMN attributes_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(attributes_json));
ALTER TABLE sessions ADD COLUMN working_brief_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(working_brief_json));
ALTER TABLE assessments ADD COLUMN corridor_id TEXT REFERENCES corridors(id);

CREATE TRIGGER assessment_corridor_insert BEFORE INSERT ON assessments
WHEN NEW.corridor_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM corridors WHERE workspace_id=NEW.workspace_id AND id=NEW.corridor_id
)
BEGIN SELECT RAISE(ABORT, 'invalid assessment corridor'); END;

CREATE TRIGGER assessment_corridor_update BEFORE UPDATE OF corridor_id,workspace_id ON assessments
WHEN NEW.corridor_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM corridors WHERE workspace_id=NEW.workspace_id AND id=NEW.corridor_id
)
BEGIN SELECT RAISE(ABORT, 'invalid assessment corridor'); END;

CREATE TRIGGER assessed_corridor_workspace BEFORE UPDATE OF workspace_id ON corridors
WHEN NEW.workspace_id IS NOT OLD.workspace_id AND EXISTS (
    SELECT 1 FROM assessments WHERE corridor_id=OLD.id
)
BEGIN SELECT RAISE(ABORT, 'invalid assessment corridor'); END;

DROP TRIGGER finalized_assessment_update;
CREATE TRIGGER finalized_assessment_update BEFORE UPDATE ON assessments
WHEN OLD.status = 'finalized' AND NOT (
    NEW.id IS OLD.id
    AND NEW.workspace_id IS OLD.workspace_id
    AND NEW.session_id IS OLD.session_id
    AND NEW.corridor_id IS OLD.corridor_id
    AND NEW.status IS OLD.status
    AND NEW.degraded_mode IS OLD.degraded_mode
    AND NEW.prev_assessment_id IS OLD.prev_assessment_id
    AND NEW.assessment_date IS OLD.assessment_date
    AND NEW.snapshot_json IS OLD.snapshot_json
    AND NEW.snapshot_sha256 IS OLD.snapshot_sha256
    AND NEW.profile_snapshot_id IS OLD.profile_snapshot_id
    AND NEW.profile_snapshot_label IS OLD.profile_snapshot_label
    AND NEW.contains_policy_waiver IS OLD.contains_policy_waiver
    AND NEW.profile_updated_since_finalized = 1
)
BEGIN SELECT RAISE(ABORT, 'finalized assessment'); END;

-- A later session rebind must not move the assessment's remediation or closure authority.
DROP VIEW impact_issue_scope;
CREATE VIEW impact_issue_scope AS
SELECT DISTINCT l.workspace_id,l.id AS impact_id,i.id AS issue_id
FROM impact_links l JOIN corridors c ON c.id=l.corridor_id
JOIN assessment_issues i ON i.workspace_id=l.workspace_id
JOIN assessments a ON a.id=i.assessment_id
LEFT JOIN sessions s ON s.id=a.session_id
WHERE (coalesce(a.corridor_id,s.corridor_id) IS NULL OR coalesce(a.corridor_id,s.corridor_id)=l.corridor_id)
  AND (i.control_id IS NULL OR l.control_id IS NULL OR i.control_id=l.control_id)
  AND CASE WHEN i.flow_id IS NOT NULL THEN EXISTS (
        SELECT 1 FROM flows f WHERE f.id=i.flow_id AND f.corridor_id=l.corridor_id
          AND (l.flow_id IS NULL OR l.flow_id=f.id))
    WHEN i.control_id IS NOT NULL THEN i.control_id=l.control_id OR EXISTS (
        SELECT 1 FROM control_links cl WHERE cl.control_id=i.control_id AND cl.corridor_id=l.corridor_id)
    ELSE coalesce(a.corridor_id,s.corridor_id)=l.corridor_id OR i.entity_id=c.owner_entity_id OR EXISTS (
        SELECT 1 FROM flows f LEFT JOIN accounts k ON k.id=f.via_account_id
        WHERE f.corridor_id=l.corridor_id AND (l.flow_id IS NULL OR l.flow_id=f.id)
          AND i.entity_id IN (f.from_entity_id,f.to_entity_id,k.issuer_entity_id,k.legal_holder_entity_id,
                              k.instruction_controller_entity_id,k.upstream_correspondent_entity_id))
    END;
