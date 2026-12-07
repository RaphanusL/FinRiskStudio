-- SQLite cannot extend a CHECK in place. Preserve keys, legacy NULL rows, and all issue guards.
PRAGMA defer_foreign_keys=ON;
CREATE TEMP TABLE saved_assessment_issues AS SELECT * FROM assessment_issues;
DROP TABLE assessment_issues;
CREATE TABLE assessment_issues (
    id TEXT PRIMARY KEY NOT NULL,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    assessment_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    flow_id TEXT,
    control_id TEXT,
    issue_category TEXT NOT NULL,
    statutory_block INTEGER NOT NULL DEFAULT 0 CHECK (statutory_block IN (0,1)),
    severity TEXT NOT NULL,
    evidence_sufficiency TEXT NOT NULL,
    action_priority TEXT NOT NULL,
    risk_domain TEXT CHECK (risk_domain IN
        ('licensing_and_statutory','aml_sanctions_tbml','correspondent_and_rail',
         'credit_sla_and_loss','control_ops_and_governance')),
    liability_bearer TEXT CHECK (liability_bearer IN
        ('our_licensed_entity','our_non_licensed_entity','correspondent_or_partner_bank','merchant_spillover_to_psp')),
    gate_effect TEXT CHECK (gate_effect IN
        ('hard_block','verify_before_launch','commercial_mitigation','routine_check'))
        CHECK ((gate_effect = 'hard_block') = statutory_block),
    owner_role TEXT CHECK (owner_role IN
        ('mlro_compliance','rail_treasury','credit_risk','ops_audit','tax_dpo_legal','business_owner'))
        CHECK ((risk_domain IS NULL) = (liability_bearer IS NULL)
           AND (risk_domain IS NULL) = (gate_effect IS NULL)
           AND (risk_domain IS NULL) = (owner_role IS NULL)),
    summary TEXT,
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, assessment_id) REFERENCES assessments(workspace_id, id),
    FOREIGN KEY (workspace_id, entity_id) REFERENCES entities(workspace_id, id),
    FOREIGN KEY (workspace_id, flow_id) REFERENCES flows(workspace_id, id),
    FOREIGN KEY (workspace_id, control_id) REFERENCES controls(workspace_id, id)
);

INSERT INTO assessment_issues SELECT * FROM saved_assessment_issues;
DROP TABLE saved_assessment_issues;

CREATE TRIGGER finalized_issue_insert BEFORE INSERT ON assessment_issues
WHEN EXISTS (SELECT 1 FROM assessments WHERE id = NEW.assessment_id AND status = 'finalized')
BEGIN SELECT RAISE(ABORT, 'finalized assessment issues'); END;

CREATE TRIGGER finalized_issue_update BEFORE UPDATE ON assessment_issues
WHEN EXISTS (SELECT 1 FROM assessments WHERE id IN (OLD.assessment_id, NEW.assessment_id) AND status = 'finalized')
BEGIN SELECT RAISE(ABORT, 'finalized assessment issues'); END;

CREATE TRIGGER finalized_issue_delete BEFORE DELETE ON assessment_issues
WHEN EXISTS (SELECT 1 FROM assessments WHERE id = OLD.assessment_id AND status = 'finalized')
BEGIN SELECT RAISE(ABORT, 'finalized assessment issues'); END;

CREATE TRIGGER statutory_issue_update BEFORE UPDATE OF statutory_block ON assessment_issues
WHEN NEW.statutory_block = 1 AND EXISTS (SELECT 1 FROM decisions WHERE issue_id = OLD.id
    AND decision_kind IN ('accept_lawful_residual_risk','approve_internal_policy_exception'))
BEGIN SELECT RAISE(ABORT, 'existing waiver conflicts with statutory block'); END;

CREATE TRIGGER statutory_issue_insert BEFORE INSERT ON assessment_issues
WHEN NEW.statutory_block = 1 AND EXISTS (SELECT 1 FROM decisions WHERE issue_id = NEW.id
    AND decision_kind IN ('accept_lawful_residual_risk','approve_internal_policy_exception'))
BEGIN SELECT RAISE(ABORT, 'existing waiver conflicts with statutory block'); END;

CREATE TRIGGER classified_issue_insert BEFORE INSERT ON assessment_issues
WHEN NEW.risk_domain IS NULL AND EXISTS (
    SELECT 1 FROM assessments WHERE id=NEW.assessment_id AND status='draft'
) AND NOT EXISTS (
    SELECT 1 FROM assessments a JOIN assessment_issues i ON i.assessment_id=a.prev_assessment_id
    WHERE a.id=NEW.assessment_id AND i.risk_domain IS NULL AND i.entity_id=NEW.entity_id
      AND i.flow_id IS NEW.flow_id AND i.control_id IS NEW.control_id
      AND i.issue_category=NEW.issue_category AND i.statutory_block=NEW.statutory_block
      AND i.severity=NEW.severity AND i.evidence_sufficiency=NEW.evidence_sufficiency
      AND i.action_priority=NEW.action_priority
)
BEGIN SELECT RAISE(ABORT, 'new issue requires PSP classification'); END;

CREATE TRIGGER classified_issue_update BEFORE UPDATE ON assessment_issues
WHEN NEW.risk_domain IS NULL AND EXISTS (
    SELECT 1 FROM assessments WHERE id=OLD.assessment_id AND status='draft'
)
BEGIN SELECT RAISE(ABORT, 'edited issue requires PSP classification'); END;
