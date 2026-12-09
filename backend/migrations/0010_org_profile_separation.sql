ALTER TABLE workspaces ADD COLUMN onboarding_completed INTEGER NOT NULL DEFAULT 0
    CHECK (onboarding_completed IN (0, 1));
ALTER TABLE workspaces ADD COLUMN active_snapshot_id TEXT;
ALTER TABLE workspaces ADD COLUMN unlicensed_elsewhere_declared INTEGER NOT NULL DEFAULT 1
    CHECK (unlicensed_elsewhere_declared IN (0, 1));

CREATE TABLE org_profile_snapshots (
    snapshot_id TEXT PRIMARY KEY NOT NULL,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    revision_no INTEGER NOT NULL CHECK (revision_no >= 1),
    effective_date TEXT NOT NULL CHECK (length(trim(effective_date)) = 10),
    display_label TEXT NOT NULL CHECK (length(trim(display_label)) > 0),
    snapshot_json TEXT NOT NULL CHECK (json_valid(snapshot_json)),
    snapshot_sha256 TEXT NOT NULL CHECK (length(snapshot_sha256) = 64 AND snapshot_sha256 NOT GLOB '*[^a-fA-F0-9]*'),
    diff_json TEXT NOT NULL CHECK (json_valid(diff_json)),
    change_basis TEXT NOT NULL CHECK (length(trim(change_basis)) > 0),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (workspace_id, revision_no)
);

CREATE TRIGGER immutable_org_profile_snapshot_update BEFORE UPDATE ON org_profile_snapshots
BEGIN SELECT RAISE(ABORT, 'immutable org profile snapshot'); END;

ALTER TABLE entities ADD COLUMN entity_role TEXT NOT NULL DEFAULT 'licensed_operating'
    CHECK (entity_role IN ('licensed_operating', 'group_tech_ops', 'holding_company', 'external_affiliate_ref'));
ALTER TABLE entities ADD COLUMN parent_entity_id TEXT;
ALTER TABLE entities ADD COLUMN control_relation TEXT NOT NULL DEFAULT 'independent'
    CHECK (control_relation IN ('independent', 'holding_parent', 'intermediate_holding', 'controlled_subsidiary', 'common_control', 'external_related'));
ALTER TABLE entities ADD COLUMN ownership_origin TEXT;
ALTER TABLE entities ADD COLUMN extraterritorial_flags_json TEXT NOT NULL DEFAULT '[]'
    CHECK (json_valid(extraterritorial_flags_json));
ALTER TABLE entities ADD COLUMN ops_substance_status TEXT NOT NULL DEFAULT 'unknown'
    CHECK (ops_substance_status IN ('local_substantive', 'cross_border_outsourced', 'unknown'));
ALTER TABLE entities ADD COLUMN outsourcing_sla_status TEXT NOT NULL DEFAULT 'unknown'
    CHECK (outsourcing_sla_status IN ('verified', 'missing', 'unknown', 'not_applicable'));
ALTER TABLE entities ADD COLUMN pcg_status TEXT NOT NULL DEFAULT 'unknown'
    CHECK (pcg_status IN ('no_parent_guarantee', 'parent_guarantee_or_credit', 'unknown'));
ALTER TABLE entities ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1
    CHECK (is_active IN (0, 1));

ALTER TABLE licenses ADD COLUMN renewal_due_date TEXT;
ALTER TABLE licenses ADD COLUMN volume_cap_note TEXT;
ALTER TABLE licenses ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1
    CHECK (is_active IN (0, 1));

ALTER TABLE accounts ADD COLUMN channel_status TEXT NOT NULL DEFAULT 'primary_active'
    CHECK (channel_status IN ('primary_active', 'verified_standby', 'signed_unverified'));
ALTER TABLE accounts ADD COLUMN correspondent_bank TEXT;
ALTER TABLE accounts ADD COLUMN clearing_network TEXT;
ALTER TABLE accounts ADD COLUMN local_licensed_partner TEXT;
ALTER TABLE accounts ADD COLUMN negative_redlines_json TEXT NOT NULL DEFAULT '[]'
    CHECK (json_valid(negative_redlines_json));
ALTER TABLE accounts ADD COLUMN review_due_date TEXT;
ALTER TABLE accounts ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1
    CHECK (is_active IN (0, 1));

CREATE TABLE workspace_risk_controls (
    workspace_id TEXT PRIMARY KEY NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    control_capabilities_json TEXT NOT NULL
        DEFAULT '{"sanctions_screening":"live_unverified","shipping_doc_screening":"live_unverified","cross_merchant_linkage":"live_unverified","post_tx_category_drift":"live_unverified","str_reporting":"live_unverified"}'
        CHECK (json_valid(control_capabilities_json)),
    allow_prefunding TEXT NOT NULL DEFAULT 'unknown'
        CHECK (allow_prefunding IN ('allowed', 'prohibited', 'unknown')),
    max_float_days_limit INTEGER CHECK (max_float_days_limit IS NULL OR max_float_days_limit >= 0),
    daily_ledger_reconciliation TEXT NOT NULL DEFAULT 'unknown'
        CHECK (daily_ledger_reconciliation IN ('verified', 'unverified', 'unknown')),
    escalation_threshold_note TEXT,
    standard_contract_role TEXT NOT NULL DEFAULT 'unknown'
        CHECK (standard_contract_role IN ('pure_clearing_agent', 'payee_agent', 'unknown')),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

ALTER TABLE chat_turns ADD COLUMN profile_snapshot_id TEXT;
ALTER TABLE chat_turns ADD COLUMN applied_policies_json TEXT NOT NULL DEFAULT '[]'
    CHECK (json_valid(applied_policies_json));
ALTER TABLE chat_turns ADD COLUMN waived_policy_ids_json TEXT NOT NULL DEFAULT '[]'
    CHECK (json_valid(waived_policy_ids_json));
ALTER TABLE chat_turns ADD COLUMN has_hypothesis_conditions INTEGER NOT NULL DEFAULT 0
    CHECK (has_hypothesis_conditions IN (0, 1));
ALTER TABLE chat_turns ADD COLUMN hypothesis_prerequisites_json TEXT NOT NULL DEFAULT '[]'
    CHECK (json_valid(hypothesis_prerequisites_json));
ALTER TABLE chat_turns ADD COLUMN confidentiality_mode TEXT NOT NULL DEFAULT 'normal'
    CHECK (confidentiality_mode IN ('normal', 'str_confidential'));

ALTER TABLE fact_proposals ADD COLUMN proposal_route TEXT NOT NULL DEFAULT 'planned_todo'
    CHECK (proposal_route IN ('profile_unknown_fill', 'planned_todo', 'internal_policy', 'active_corridor'));

ALTER TABLE assessments ADD COLUMN profile_snapshot_id TEXT;
ALTER TABLE assessments ADD COLUMN profile_snapshot_label TEXT;
ALTER TABLE assessments ADD COLUMN contains_policy_waiver INTEGER NOT NULL DEFAULT 0
    CHECK (contains_policy_waiver IN (0, 1));
ALTER TABLE assessments ADD COLUMN profile_updated_since_finalized INTEGER NOT NULL DEFAULT 0
    CHECK (profile_updated_since_finalized IN (0, 1));

DROP TRIGGER IF EXISTS finalized_assessment_update;
CREATE TRIGGER finalized_assessment_update BEFORE UPDATE ON assessments
WHEN OLD.status = 'finalized' AND NOT (
    NEW.id IS OLD.id
    AND NEW.workspace_id IS OLD.workspace_id
    AND NEW.session_id IS OLD.session_id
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
