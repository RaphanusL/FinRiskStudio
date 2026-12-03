ALTER TABLE evidences ADD COLUMN sensitivity TEXT NOT NULL DEFAULT 'internal'
    CHECK (sensitivity IN ('public','internal','confidential','restricted_str'));
ALTER TABLE evidences ADD COLUMN provenance TEXT NOT NULL DEFAULT 'local_only'
    CHECK (provenance IN ('local_only','manually_redacted','synthetic'));
ALTER TABLE evidences ADD COLUMN verified_at TEXT;
ALTER TABLE evidences ADD COLUMN verified_note TEXT;
ALTER TABLE assessment_issues ADD COLUMN summary TEXT;
ALTER TABLE actions ADD COLUMN owner_role TEXT;
ALTER TABLE actions ADD COLUMN closing_evidence_id TEXT REFERENCES evidences(id);
ALTER TABLE actions ADD COLUMN resolution_note TEXT;
ALTER TABLE actions ADD COLUMN closed_at TEXT;

-- SQLite cannot extend a CHECK in place. Preserve keys, dependent rows and evidence guards.
PRAGMA defer_foreign_keys=ON;
CREATE TEMP TABLE saved_controls AS SELECT * FROM controls;
DROP TABLE controls;
CREATE TABLE controls (
    id TEXT PRIMARY KEY NOT NULL,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    name TEXT NOT NULL,
    scope_desc TEXT NOT NULL,
    implementation_status TEXT NOT NULL DEFAULT 'not_built' CHECK (implementation_status IN
        ('not_built','designed','implemented_unverified','operational')),
    verification_conclusion TEXT NOT NULL DEFAULT 'unverified' CHECK (verification_conclusion IN
        ('unverified','verified_effective_in_scope','deficient','evidence_expired','inconclusive')),
    evidence_id TEXT,
    last_verified_at TEXT,
    review_due_date TEXT,
    CHECK (verification_conclusion <> 'verified_effective_in_scope'
        OR (evidence_id IS NOT NULL AND last_verified_at IS NOT NULL AND length(trim(scope_desc)) > 0)),
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, evidence_id) REFERENCES evidences(workspace_id, id)
);

INSERT INTO controls SELECT * FROM saved_controls;
DROP TABLE saved_controls;

CREATE TRIGGER control_evidence_insert BEFORE INSERT ON controls
WHEN NEW.verification_conclusion = 'verified_effective_in_scope' AND NOT EXISTS
    (SELECT 1 FROM evidences WHERE id = NEW.evidence_id AND status = 'verified')
BEGIN SELECT RAISE(ABORT, 'verified control needs verified evidence'); END;

CREATE TRIGGER control_evidence_update BEFORE UPDATE ON controls
WHEN NEW.verification_conclusion = 'verified_effective_in_scope' AND NOT EXISTS
    (SELECT 1 FROM evidences WHERE id = NEW.evidence_id AND status = 'verified')
BEGIN SELECT RAISE(ABORT, 'verified control needs verified evidence'); END;

CREATE TABLE control_tests (
    id TEXT PRIMARY KEY NOT NULL,
    workspace_id TEXT NOT NULL,
    control_id TEXT NOT NULL,
    evidence_id TEXT,
    tested_at TEXT NOT NULL CHECK(length(trim(tested_at))>0),
    test_method TEXT NOT NULL CHECK(test_method IN ('sampling','reperformance','walkthrough','inquiry_only')),
    sample_size INTEGER CHECK(sample_size IS NULL OR (typeof(sample_size)='integer' AND sample_size>=0)),
    scope_covered TEXT NOT NULL CHECK(length(trim(scope_covered))>0),
    conclusion TEXT NOT NULL CHECK(conclusion IN ('verified_effective_in_scope','deficient','inconclusive')),
    findings_note TEXT NOT NULL CHECK(length(trim(findings_note))>0),
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK(conclusion<>'verified_effective_in_scope' OR
        (test_method<>'inquiry_only' AND (test_method='reperformance' OR coalesce(sample_size,0)>=1))),
    FOREIGN KEY(workspace_id,control_id) REFERENCES controls(workspace_id,id),
    FOREIGN KEY(workspace_id,evidence_id) REFERENCES evidences(workspace_id,id)
);
CREATE TRIGGER test_requires_evidence BEFORE INSERT ON control_tests
WHEN NEW.conclusion='verified_effective_in_scope' AND NOT EXISTS (
    SELECT 1 FROM evidences WHERE workspace_id=NEW.workspace_id AND id=NEW.evidence_id AND status='verified')
BEGIN SELECT RAISE(ABORT,'effective test requires verified evidence'); END;
CREATE TRIGGER immutable_test_update BEFORE UPDATE ON control_tests
BEGIN SELECT RAISE(ABORT,'immutable control test'); END;
CREATE TRIGGER immutable_test_delete BEFORE DELETE ON control_tests
BEGIN SELECT RAISE(ABORT,'immutable control test'); END;

CREATE TRIGGER action_guard_insert BEFORE INSERT ON actions
BEGIN
    SELECT CASE
        WHEN NEW.status NOT IN ('open','in_progress','closed','cancelled')
            THEN RAISE(ABORT,'invalid action status')
        WHEN NEW.status IN ('closed','cancelled') AND trim(coalesce(NEW.resolution_note,''))=''
            THEN RAISE(ABORT,'resolution note required')
        WHEN NEW.closing_evidence_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM evidences WHERE workspace_id=NEW.workspace_id AND id=NEW.closing_evidence_id)
            THEN RAISE(ABORT,'action evidence outside workspace')
        WHEN NEW.status='closed' AND (trim(coalesce(NEW.closed_at,''))='' OR NOT EXISTS (
            SELECT 1 FROM evidences WHERE workspace_id=NEW.workspace_id
              AND id=NEW.closing_evidence_id AND status='verified'))
            THEN RAISE(ABORT,'closing requires dated verified evidence')
    END;
END;
CREATE TRIGGER action_guard_update BEFORE UPDATE ON actions
BEGIN
    SELECT CASE
        WHEN NEW.status NOT IN ('open','in_progress','closed','cancelled')
            THEN RAISE(ABORT,'invalid action status')
        WHEN NEW.status IN ('closed','cancelled') AND trim(coalesce(NEW.resolution_note,''))=''
            THEN RAISE(ABORT,'resolution note required')
        WHEN NEW.closing_evidence_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM evidences WHERE workspace_id=NEW.workspace_id AND id=NEW.closing_evidence_id)
            THEN RAISE(ABORT,'action evidence outside workspace')
        WHEN NEW.status='closed' AND (trim(coalesce(NEW.closed_at,''))='' OR NOT EXISTS (
            SELECT 1 FROM evidences WHERE workspace_id=NEW.workspace_id
              AND id=NEW.closing_evidence_id AND status='verified'))
            THEN RAISE(ABORT,'closing requires dated verified evidence')
    END;
END;

CREATE UNIQUE INDEX promoted_turn_once ON assessments(json_extract(snapshot_json,'$.source_turn_id'))
WHERE prev_assessment_id IS NULL AND json_extract(snapshot_json,'$.source_turn_id') IS NOT NULL;

CREATE TRIGGER signed_decision_insert BEFORE INSERT ON decisions
WHEN EXISTS (SELECT 1 FROM assessment_issues i JOIN assessments a ON a.id=i.assessment_id
    WHERE i.id IN (NEW.issue_id) AND a.status='finalized' AND json_type(a.snapshot_json,'$.formal_decisions')='array')
BEGIN SELECT RAISE(ABORT,'finalized assessment decisions'); END;

CREATE TRIGGER signed_decision_delete BEFORE DELETE ON decisions
WHEN EXISTS (SELECT 1 FROM assessment_issues i JOIN assessments a ON a.id=i.assessment_id
    WHERE i.id IN (OLD.issue_id) AND a.status='finalized' AND json_type(a.snapshot_json,'$.formal_decisions')='array')
BEGIN SELECT RAISE(ABORT,'finalized assessment decisions'); END;

CREATE TRIGGER signed_decision_update BEFORE UPDATE ON decisions
WHEN EXISTS (SELECT 1 FROM assessment_issues i JOIN assessments a ON a.id=i.assessment_id
    WHERE i.id IN (OLD.issue_id, NEW.issue_id) AND a.status='finalized' AND json_type(a.snapshot_json,'$.formal_decisions')='array')
BEGIN SELECT RAISE(ABORT,'finalized assessment decisions'); END;

-- Validate imported action states with the same guards before committing the upgrade.
-- Refuse unsupported historical closures; never invent their evidence or resolution.
UPDATE actions SET status=status;
