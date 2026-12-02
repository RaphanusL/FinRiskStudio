CREATE TABLE schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE workspaces (
    id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0)
);

CREATE TABLE entities (
    id TEXT PRIMARY KEY NOT NULL,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    entity_kind TEXT NOT NULL DEFAULT 'unknown',
    jurisdiction TEXT,
    UNIQUE (workspace_id, id)
);

CREATE TABLE licenses (
    id TEXT PRIMARY KEY NOT NULL,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    entity_id TEXT NOT NULL,
    license_kind TEXT NOT NULL,
    scope_desc TEXT,
    valid_from TEXT,
    valid_to TEXT,
    FOREIGN KEY (workspace_id, entity_id) REFERENCES entities(workspace_id, id)
);

CREATE TABLE accounts (
    id TEXT PRIMARY KEY NOT NULL,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    account_kind TEXT NOT NULL DEFAULT 'unknown',
    issuer_entity_id TEXT,
    legal_holder_entity_id TEXT,
    instruction_controller_entity_id TEXT,
    upstream_correspondent_entity_id TEXT,
    legal_ownership_status TEXT NOT NULL DEFAULT 'unknown',
    setoff_waived_status TEXT NOT NULL DEFAULT 'unknown',
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, issuer_entity_id) REFERENCES entities(workspace_id, id),
    FOREIGN KEY (workspace_id, legal_holder_entity_id) REFERENCES entities(workspace_id, id),
    FOREIGN KEY (workspace_id, instruction_controller_entity_id) REFERENCES entities(workspace_id, id),
    FOREIGN KEY (workspace_id, upstream_correspondent_entity_id) REFERENCES entities(workspace_id, id)
);

CREATE TABLE corridors (
    id TEXT PRIMARY KEY NOT NULL,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    owner_entity_id TEXT,
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, owner_entity_id) REFERENCES entities(workspace_id, id)
);

CREATE TABLE flows (
    id TEXT PRIMARY KEY NOT NULL,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    corridor_id TEXT NOT NULL,
    flow_kind TEXT NOT NULL CHECK (flow_kind IN
        ('fund_flow','goods_flow','contract_relation','payment_instruction',
         'data_transfer','control_authority','dependency_rail')),
    from_entity_id TEXT,
    to_entity_id TEXT,
    via_account_id TEXT,
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, corridor_id) REFERENCES corridors(workspace_id, id),
    FOREIGN KEY (workspace_id, from_entity_id) REFERENCES entities(workspace_id, id),
    FOREIGN KEY (workspace_id, to_entity_id) REFERENCES entities(workspace_id, id),
    FOREIGN KEY (workspace_id, via_account_id) REFERENCES accounts(workspace_id, id)
);

CREATE TABLE ui_layout_prefs (
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    view_id TEXT NOT NULL,
    layout_json TEXT NOT NULL CHECK (json_valid(layout_json)),
    PRIMARY KEY (workspace_id, view_id)
);

CREATE TABLE evidences (
    id TEXT PRIMARY KEY NOT NULL,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    description TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'unverified'
        CHECK (status IN ('unverified','verified','expired','withdrawn')),
    UNIQUE (workspace_id, id)
);

CREATE TABLE facts (
    id TEXT PRIMARY KEY NOT NULL,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    entity_id TEXT,
    account_id TEXT,
    corridor_id TEXT,
    flow_id TEXT,
    field_name TEXT NOT NULL CHECK (length(trim(field_name)) > 0),
    value_json TEXT NOT NULL CHECK (json_valid(value_json)),
    state_layer TEXT NOT NULL CHECK (state_layer IN ('planned','observed','verified_test')),
    epistemic_status TEXT NOT NULL CHECK (epistemic_status IN
        ('verified','claimed','assumed','unknown','conflicted','disproved','not_applicable','stale')),
    conflict_group_id TEXT,
    valid_from TEXT,
    valid_to TEXT,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    verified_at TEXT,
    CHECK (epistemic_status <> 'conflicted' OR length(trim(coalesce(conflict_group_id,''))) > 0),
    CHECK (valid_from IS NULL OR valid_to IS NULL OR valid_from <= valid_to),
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, entity_id) REFERENCES entities(workspace_id, id),
    FOREIGN KEY (workspace_id, account_id) REFERENCES accounts(workspace_id, id),
    FOREIGN KEY (workspace_id, corridor_id) REFERENCES corridors(workspace_id, id),
    FOREIGN KEY (workspace_id, flow_id) REFERENCES flows(workspace_id, id)
);

CREATE TABLE fact_evidences (
    workspace_id TEXT NOT NULL,
    fact_id TEXT NOT NULL,
    evidence_id TEXT NOT NULL,
    PRIMARY KEY (fact_id, evidence_id),
    FOREIGN KEY (workspace_id, fact_id) REFERENCES facts(workspace_id, id),
    FOREIGN KEY (workspace_id, evidence_id) REFERENCES evidences(workspace_id, id)
);

CREATE TABLE controls (
    id TEXT PRIMARY KEY NOT NULL,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    name TEXT NOT NULL,
    scope_desc TEXT NOT NULL,
    implementation_status TEXT NOT NULL DEFAULT 'not_built' CHECK (implementation_status IN
        ('not_built','designed','implemented_unverified','operational')),
    verification_conclusion TEXT NOT NULL DEFAULT 'unverified' CHECK (verification_conclusion IN
        ('unverified','verified_effective_in_scope','deficient','evidence_expired')),
    evidence_id TEXT,
    last_verified_at TEXT,
    review_due_date TEXT,
    CHECK (verification_conclusion <> 'verified_effective_in_scope'
        OR (evidence_id IS NOT NULL AND last_verified_at IS NOT NULL AND length(trim(scope_desc)) > 0)),
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, evidence_id) REFERENCES evidences(workspace_id, id)
);

CREATE TABLE control_links (
    workspace_id TEXT NOT NULL,
    control_id TEXT NOT NULL,
    corridor_id TEXT,
    entity_id TEXT,
    CHECK ((corridor_id IS NULL) <> (entity_id IS NULL)),
    UNIQUE (control_id, corridor_id),
    UNIQUE (control_id, entity_id),
    FOREIGN KEY (workspace_id, control_id) REFERENCES controls(workspace_id, id),
    FOREIGN KEY (workspace_id, corridor_id) REFERENCES corridors(workspace_id, id),
    FOREIGN KEY (workspace_id, entity_id) REFERENCES entities(workspace_id, id)
);

CREATE TABLE sessions (
    id TEXT PRIMARY KEY NOT NULL,
    workspace_id TEXT REFERENCES workspaces(id),
    corridor_id TEXT,
    title TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (corridor_id IS NULL OR workspace_id IS NOT NULL),
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, corridor_id) REFERENCES corridors(workspace_id, id)
);

CREATE TABLE messages (
    id TEXT PRIMARY KEY NOT NULL,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    role TEXT NOT NULL CHECK (role IN ('user','assistant','system')),
    body TEXT NOT NULL,
    degraded_mode INTEGER NOT NULL DEFAULT 0 CHECK (degraded_mode IN (0,1)),
    degraded_reason TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE fact_proposals (
    id TEXT PRIMARY KEY NOT NULL,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    source_message_id TEXT,
    package_json TEXT NOT NULL CHECK (json_valid(package_json)),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','confirmed','ignored')),
    resolved_refs_json TEXT CHECK (resolved_refs_json IS NULL OR json_valid(resolved_refs_json)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (source_message_id) REFERENCES messages(id),
    CHECK ((status = 'confirmed') = (resolved_refs_json IS NOT NULL))
);

CREATE TABLE assessments (
    id TEXT PRIMARY KEY NOT NULL,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    session_id TEXT,
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','finalized')),
    degraded_mode INTEGER NOT NULL DEFAULT 0 CHECK (degraded_mode IN (0,1)),
    prev_assessment_id TEXT,
    assessment_date TEXT NOT NULL,
    snapshot_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(snapshot_json)),
    snapshot_sha256 TEXT,
    CHECK (prev_assessment_id IS NULL OR prev_assessment_id <> id),
    CHECK (status <> 'finalized' OR (degraded_mode = 0 AND length(coalesce(snapshot_sha256,'')) = 64)),
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, prev_assessment_id) REFERENCES assessments(workspace_id, id),
    FOREIGN KEY (workspace_id, session_id) REFERENCES sessions(workspace_id, id)
);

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
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, assessment_id) REFERENCES assessments(workspace_id, id),
    FOREIGN KEY (workspace_id, entity_id) REFERENCES entities(workspace_id, id),
    FOREIGN KEY (workspace_id, flow_id) REFERENCES flows(workspace_id, id),
    FOREIGN KEY (workspace_id, control_id) REFERENCES controls(workspace_id, id)
);

CREATE TABLE actions (
    id TEXT PRIMARY KEY NOT NULL,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    issue_id TEXT NOT NULL,
    description TEXT NOT NULL,
    owner TEXT,
    due_date TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    FOREIGN KEY (workspace_id, issue_id) REFERENCES assessment_issues(workspace_id, id)
);

CREATE TABLE decisions (
    id TEXT PRIMARY KEY NOT NULL,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    issue_id TEXT NOT NULL,
    decision_kind TEXT NOT NULL CHECK (decision_kind IN
        ('correct_ai_error','reassess_with_new_facts','accept_lawful_residual_risk',
         'approve_internal_policy_exception','defer_or_reject_business')),
    rationale TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (workspace_id, issue_id) REFERENCES assessment_issues(workspace_id, id)
);

CREATE TABLE knowledge_items (
    id TEXT PRIMARY KEY NOT NULL,
    jurisdiction TEXT NOT NULL,
    legal_status TEXT NOT NULL,
    effective_from TEXT,
    effective_to TEXT,
    original_verified_date TEXT NOT NULL,
    source_tier TEXT NOT NULL DEFAULT 'public_core' CHECK (source_tier IN
        ('public_core','org_house_view','external_counsel','bank_policy','historical_experience')),
    transition_notes TEXT,
    payload_json TEXT NOT NULL CHECK (json_valid(payload_json))
);

CREATE VIRTUAL TABLE knowledge_fts USING fts5(id UNINDEXED, cjk_grams);

CREATE TABLE egress_audit_log (
    id INTEGER PRIMARY KEY,
    endpoint_type TEXT NOT NULL CHECK (endpoint_type IN ('local_loopback','external_remote')),
    field_names TEXT NOT NULL,
    decision TEXT NOT NULL,
    reason_codes TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL CHECK (length(payload_sha256) = 64 AND payload_sha256 NOT GLOB '*[^a-fA-F0-9]*'),
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    workspace_id TEXT REFERENCES workspaces(id)
);

CREATE TRIGGER finalized_assessment_update BEFORE UPDATE ON assessments
WHEN OLD.status = 'finalized'
BEGIN SELECT RAISE(ABORT, 'finalized assessment'); END;

CREATE TRIGGER finalized_assessment_delete BEFORE DELETE ON assessments
WHEN OLD.status = 'finalized'
BEGIN SELECT RAISE(ABORT, 'finalized assessment'); END;

CREATE TRIGGER revision_requires_final BEFORE INSERT ON assessments
WHEN NEW.prev_assessment_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM assessments WHERE id = NEW.prev_assessment_id AND status = 'finalized'
)
BEGIN SELECT RAISE(ABORT, 'revision requires finalized predecessor'); END;

CREATE TRIGGER immutable_revision_link BEFORE UPDATE OF prev_assessment_id ON assessments
WHEN NEW.prev_assessment_id IS NOT OLD.prev_assessment_id
BEGIN SELECT RAISE(ABORT, 'revision predecessor is immutable'); END;

CREATE TRIGGER finalized_issue_insert BEFORE INSERT ON assessment_issues
WHEN EXISTS (SELECT 1 FROM assessments WHERE id = NEW.assessment_id AND status = 'finalized')
BEGIN SELECT RAISE(ABORT, 'finalized assessment issues'); END;

CREATE TRIGGER finalized_issue_update BEFORE UPDATE ON assessment_issues
WHEN EXISTS (SELECT 1 FROM assessments WHERE id IN (OLD.assessment_id, NEW.assessment_id) AND status = 'finalized')
BEGIN SELECT RAISE(ABORT, 'finalized assessment issues'); END;

CREATE TRIGGER finalized_issue_delete BEFORE DELETE ON assessment_issues
WHEN EXISTS (SELECT 1 FROM assessments WHERE id = OLD.assessment_id AND status = 'finalized')
BEGIN SELECT RAISE(ABORT, 'finalized assessment issues'); END;

CREATE TRIGGER statutory_decision_insert BEFORE INSERT ON decisions
WHEN NEW.decision_kind IN ('accept_lawful_residual_risk','approve_internal_policy_exception')
AND EXISTS (SELECT 1 FROM assessment_issues WHERE id = NEW.issue_id AND statutory_block = 1)
BEGIN SELECT RAISE(ABORT, 'statutory block forbids waiver'); END;

CREATE TRIGGER statutory_decision_update BEFORE UPDATE ON decisions
WHEN NEW.decision_kind IN ('accept_lawful_residual_risk','approve_internal_policy_exception')
AND EXISTS (SELECT 1 FROM assessment_issues WHERE id = NEW.issue_id AND statutory_block = 1)
BEGIN SELECT RAISE(ABORT, 'statutory block forbids waiver'); END;

CREATE TRIGGER statutory_issue_update BEFORE UPDATE OF statutory_block ON assessment_issues
WHEN NEW.statutory_block = 1 AND EXISTS (SELECT 1 FROM decisions WHERE issue_id = OLD.id
    AND decision_kind IN ('accept_lawful_residual_risk','approve_internal_policy_exception'))
BEGIN SELECT RAISE(ABORT, 'existing waiver conflicts with statutory block'); END;

CREATE TRIGGER statutory_issue_insert BEFORE INSERT ON assessment_issues
WHEN NEW.statutory_block = 1 AND EXISTS (SELECT 1 FROM decisions WHERE issue_id = NEW.id
    AND decision_kind IN ('accept_lawful_residual_risk','approve_internal_policy_exception'))
BEGIN SELECT RAISE(ABORT, 'existing waiver conflicts with statutory block'); END;

CREATE TRIGGER control_evidence_insert BEFORE INSERT ON controls
WHEN NEW.verification_conclusion = 'verified_effective_in_scope' AND NOT EXISTS
    (SELECT 1 FROM evidences WHERE id = NEW.evidence_id AND status = 'verified')
BEGIN SELECT RAISE(ABORT, 'verified control needs verified evidence'); END;

CREATE TRIGGER control_evidence_update BEFORE UPDATE ON controls
WHEN NEW.verification_conclusion = 'verified_effective_in_scope' AND NOT EXISTS
    (SELECT 1 FROM evidences WHERE id = NEW.evidence_id AND status = 'verified')
BEGIN SELECT RAISE(ABORT, 'verified control needs verified evidence'); END;

CREATE TRIGGER control_evidence_expiry AFTER UPDATE OF status ON evidences
WHEN NEW.status <> 'verified'
BEGIN
    UPDATE controls SET verification_conclusion =
        CASE WHEN NEW.status IN ('expired','withdrawn') THEN 'evidence_expired' ELSE 'unverified' END
    WHERE evidence_id = NEW.id AND verification_conclusion = 'verified_effective_in_scope';
END;

CREATE TRIGGER proposal_message_insert BEFORE INSERT ON fact_proposals
WHEN NEW.source_message_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM messages WHERE id = NEW.source_message_id AND session_id = NEW.session_id AND degraded_mode = 0
)
BEGIN SELECT RAISE(ABORT, 'proposal requires healthy source in same session'); END;

CREATE TRIGGER proposal_message_update BEFORE UPDATE ON fact_proposals
WHEN NEW.source_message_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM messages WHERE id = NEW.source_message_id AND session_id = NEW.session_id AND degraded_mode = 0
)
BEGIN SELECT RAISE(ABORT, 'proposal requires healthy source in same session'); END;

CREATE TRIGGER reviewed_proposal_immutable BEFORE UPDATE ON fact_proposals
WHEN OLD.status <> 'pending'
BEGIN SELECT RAISE(ABORT, 'proposal already reviewed'); END;
