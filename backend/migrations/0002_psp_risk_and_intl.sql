-- NULL means the issue predates classification. Never guess its owner or responsibility.
ALTER TABLE assessment_issues ADD COLUMN risk_domain TEXT CHECK (risk_domain IN
    ('licensing_and_statutory','aml_sanctions_tbml','correspondent_and_rail',
     'credit_sla_and_loss','control_ops_and_governance'));

ALTER TABLE assessment_issues ADD COLUMN liability_bearer TEXT CHECK (liability_bearer IN
    ('our_licensed_entity','our_non_licensed_entity','correspondent_or_partner_bank','merchant_spillover_to_psp'));

ALTER TABLE assessment_issues ADD COLUMN gate_effect TEXT CHECK (gate_effect IN
    ('hard_block','verify_before_launch','commercial_mitigation'))
    CHECK ((gate_effect = 'hard_block') = statutory_block);

ALTER TABLE assessment_issues ADD COLUMN owner_role TEXT CHECK (owner_role IN
    ('mlro_compliance','rail_treasury','credit_risk','ops_audit','tax_dpo_legal','business_owner'))
    CHECK ((risk_domain IS NULL) = (liability_bearer IS NULL)
       AND (risk_domain IS NULL) = (gate_effect IS NULL)
       AND (risk_domain IS NULL) = (owner_role IS NULL));

-- Revisions can carry forward the exact contents of an unclassified historical issue.
-- New findings, including new findings in a revision, require all four dimensions.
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
