CREATE TABLE change_events (
    id TEXT PRIMARY KEY NOT NULL,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    change_type TEXT NOT NULL CHECK(change_type IN ('regulatory_or_sanctions_notice',
        'correspondent_or_rail_policy','license_or_contract_change','control_or_evidence_event')),
    source TEXT NOT NULL CHECK(length(trim(source,char(9,10,11,12,13,32,160,12288)))>0),
    published_on TEXT CHECK(published_on IS NULL OR (date(published_on) IS published_on)),
    effective_on TEXT CHECK(effective_on IS NULL OR (date(effective_on) IS effective_on)),
    raw_source_text TEXT NOT NULL CHECK(length(trim(raw_source_text,char(9,10,11,12,13,32,160,12288)))>0),
    summary TEXT NOT NULL CHECK(length(trim(summary,char(9,10,11,12,13,32,160,12288)))>0),
    target_jurisdiction TEXT CHECK(target_jurisdiction IS NULL OR length(trim(target_jurisdiction,char(9,10,11,12,13,32,160,12288)))>0),
    target_entity_id TEXT,
    target_account_id TEXT,
    target_corridor_id TEXT,
    target_control_id TEXT,
    target_evidence_id TEXT,
    status TEXT NOT NULL DEFAULT 'draft' CHECK(status IN ('draft','verified_open','closed')),
    closure_note TEXT,
    closed_at TEXT,
    CHECK(coalesce(target_jurisdiction,target_entity_id,target_account_id,target_corridor_id,
        target_control_id,target_evidence_id) IS NOT NULL),
    CHECK((status='closed' AND length(trim(coalesce(closure_note,''),char(9,10,11,12,13,32,160,12288)))>0 AND datetime(closed_at) IS NOT NULL)
        OR (status<>'closed' AND closed_at IS NULL AND closure_note IS NULL)),
    UNIQUE(workspace_id,id),
    FOREIGN KEY(workspace_id,target_entity_id) REFERENCES entities(workspace_id,id),
    FOREIGN KEY(workspace_id,target_account_id) REFERENCES accounts(workspace_id,id),
    FOREIGN KEY(workspace_id,target_corridor_id) REFERENCES corridors(workspace_id,id),
    FOREIGN KEY(workspace_id,target_control_id) REFERENCES controls(workspace_id,id),
    FOREIGN KEY(workspace_id,target_evidence_id) REFERENCES evidences(workspace_id,id)
);

CREATE TABLE private_knowledge (
    id TEXT PRIMARY KEY NOT NULL,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    source_tier TEXT NOT NULL CHECK(source_tier IN
        ('org_house_view','external_counsel','bank_policy','historical_experience')),
    title TEXT NOT NULL CHECK(length(trim(title,char(9,10,11,12,13,32,160,12288)))>0),
    body TEXT NOT NULL CHECK(length(trim(body,char(9,10,11,12,13,32,160,12288)))>0),
    applicability_conditions TEXT NOT NULL CHECK(length(trim(applicability_conditions,char(9,10,11,12,13,32,160,12288)))>0),
    jurisdiction TEXT NOT NULL CHECK(length(trim(jurisdiction,char(9,10,11,12,13,32,160,12288)))>0),
    entity_id TEXT,
    corridor_id TEXT,
    effective_from TEXT CHECK(effective_from IS NULL OR date(effective_from) IS effective_from),
    effective_to TEXT CHECK(effective_to IS NULL OR date(effective_to) IS effective_to),
    review_due_date TEXT NOT NULL CHECK(date(review_due_date) IS review_due_date),
    superseded_by_id TEXT,
    sensitivity TEXT NOT NULL DEFAULT 'by_tier' CHECK(sensitivity IN
        ('by_tier','public','internal','confidential','restricted_str')),
    provenance TEXT NOT NULL DEFAULT 'local_only' CHECK(provenance IN ('local_only','manually_redacted','synthetic')),
    source_event_id TEXT,
    CHECK(effective_from IS NULL OR effective_to IS NULL OR effective_from<=effective_to),
    UNIQUE(workspace_id,id),
    UNIQUE(workspace_id,superseded_by_id),
    FOREIGN KEY(workspace_id,entity_id) REFERENCES entities(workspace_id,id),
    FOREIGN KEY(workspace_id,corridor_id) REFERENCES corridors(workspace_id,id),
    FOREIGN KEY(workspace_id,superseded_by_id) REFERENCES private_knowledge(workspace_id,id),
    FOREIGN KEY(workspace_id,source_event_id) REFERENCES change_events(workspace_id,id)
);
CREATE VIRTUAL TABLE private_knowledge_fts USING fts5(id UNINDEXED,workspace_id UNINDEXED,tokens);

CREATE TRIGGER private_default_sensitivity AFTER INSERT ON private_knowledge WHEN NEW.sensitivity='by_tier'
BEGIN
    UPDATE private_knowledge SET sensitivity=CASE WHEN NEW.source_tier='external_counsel'
        THEN 'confidential' ELSE 'internal' END WHERE id=NEW.id;
END;
CREATE TRIGGER private_origin BEFORE INSERT ON private_knowledge
WHEN NEW.superseded_by_id IS NOT NULL OR (NEW.source_event_id IS NOT NULL AND NOT EXISTS
    (SELECT 1 FROM change_events WHERE workspace_id=NEW.workspace_id AND id=NEW.source_event_id
     AND status IN ('verified_open','closed')))
BEGIN SELECT RAISE(ABORT,'口径须由已核验事件生成，新版本须从当前版本替代'); END;
CREATE TRIGGER private_version_guard BEFORE UPDATE ON private_knowledge
WHEN OLD.superseded_by_id IS NOT NULL OR NEW.id<>OLD.id OR NEW.workspace_id<>OLD.workspace_id
    OR NEW.source_tier<>OLD.source_tier OR NEW.source_event_id IS NOT OLD.source_event_id
    OR NEW.sensitivity='by_tier' OR (NEW.superseded_by_id IS NOT NULL AND (
        NEW.superseded_by_id=OLD.id OR NOT EXISTS (SELECT 1 FROM private_knowledge k
        WHERE k.id=NEW.superseded_by_id AND k.workspace_id=OLD.workspace_id
        AND k.source_tier=OLD.source_tier AND k.superseded_by_id IS NULL)))
BEGIN SELECT RAISE(ABORT,'口径历史、归属与版本链受保护'); END;
CREATE TRIGGER private_history_delete BEFORE DELETE ON private_knowledge
BEGIN SELECT RAISE(ABORT,'请通过替代版本保留口径历史'); END;

-- Public pack reloads own this namespace. Private policy has a workspace and its own index.
CREATE TRIGGER public_namespace_insert BEFORE INSERT ON knowledge_items WHEN NEW.source_tier<>'public_core'
BEGIN SELECT RAISE(ABORT,'机构口径须进入工作区私有库'); END;
CREATE TRIGGER public_namespace_update BEFORE UPDATE ON knowledge_items WHEN NEW.source_tier<>'public_core'
BEGIN SELECT RAISE(ABORT,'机构口径须进入工作区私有库'); END;
-- Older schemas could store a private tier without any workspace identity.
-- Stop the migration atomically rather than attributing an unowned record or reloading over it.
UPDATE knowledge_items SET source_tier=source_tier WHERE source_tier<>'public_core';

-- Keep real assessment issues as the origin of legacy actions. New remediation
-- may originate directly from a reviewed impact without fabricating an assessment.
ALTER TABLE actions RENAME TO actions_v5;
CREATE UNIQUE INDEX decision_workspace_key ON decisions(workspace_id,id);
CREATE TABLE actions (
    id TEXT PRIMARY KEY NOT NULL,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    issue_id TEXT,
    description TEXT NOT NULL,
    owner TEXT,
    due_date TEXT,
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','in_progress','closed','cancelled')),
    owner_role TEXT,
    closing_evidence_id TEXT,
    resolution_note TEXT,
    closed_at TEXT,
    impact_link_id TEXT,
    CHECK((issue_id IS NULL)<>(impact_link_id IS NULL)),
    CHECK(status NOT IN ('closed','cancelled') OR length(trim(coalesce(resolution_note,''),char(9,10,11,12,13,32,160,12288)))>0),
    CHECK(status<>'closed' OR (length(trim(coalesce(closed_at,''),char(9,10,11,12,13,32,160,12288)))>0 AND closing_evidence_id IS NOT NULL)),
    UNIQUE(workspace_id,id),
    FOREIGN KEY(workspace_id,issue_id) REFERENCES assessment_issues(workspace_id,id),
    FOREIGN KEY(workspace_id,closing_evidence_id) REFERENCES evidences(workspace_id,id),
    FOREIGN KEY(workspace_id,impact_link_id) REFERENCES impact_links(workspace_id,id)
);
CREATE TABLE impact_links (
    id TEXT PRIMARY KEY NOT NULL,
    workspace_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    corridor_id TEXT NOT NULL,
    flow_id TEXT,
    control_id TEXT,
    impact_class TEXT NOT NULL CHECK(impact_class IN ('direct','indirect','needs_verification')),
    reason_code TEXT NOT NULL CHECK(length(trim(reason_code,char(9,10,11,12,13,32,160,12288)))>0),
    review_status TEXT NOT NULL DEFAULT 'pending_review' CHECK(review_status IN
        ('pending_review','confirmed_impact','false_positive_dismissed')),
    dismiss_rationale TEXT,
    linked_action_id TEXT,
    linked_decision_id TEXT,
    CHECK((review_status='false_positive_dismissed' AND length(trim(coalesce(dismiss_rationale,''),char(9,10,11,12,13,32,160,12288)))>0)
        OR (review_status<>'false_positive_dismissed' AND dismiss_rationale IS NULL)),
    CHECK(review_status='confirmed_impact' OR (linked_action_id IS NULL AND linked_decision_id IS NULL)),
    CHECK(linked_action_id IS NULL OR linked_decision_id IS NULL),
    UNIQUE(workspace_id,id),
    FOREIGN KEY(workspace_id,event_id) REFERENCES change_events(workspace_id,id),
    FOREIGN KEY(workspace_id,corridor_id) REFERENCES corridors(workspace_id,id),
    FOREIGN KEY(workspace_id,flow_id) REFERENCES flows(workspace_id,id),
    FOREIGN KEY(workspace_id,control_id) REFERENCES controls(workspace_id,id),
    FOREIGN KEY(workspace_id,linked_action_id) REFERENCES actions(workspace_id,id),
    FOREIGN KEY(workspace_id,linked_decision_id) REFERENCES decisions(workspace_id,id)
);
CREATE INDEX event_impact_review ON impact_links(workspace_id,event_id,review_status);
INSERT INTO actions(id,workspace_id,issue_id,description,owner,due_date,status,owner_role,
                    closing_evidence_id,resolution_note,closed_at)
SELECT id,workspace_id,issue_id,description,owner,due_date,status,owner_role,
       closing_evidence_id,resolution_note,closed_at FROM actions_v5;
DROP TABLE actions_v5;
CREATE TRIGGER action_guard_insert BEFORE INSERT ON actions WHEN NEW.status='closed' AND NOT EXISTS (
    SELECT 1 FROM evidences WHERE workspace_id=NEW.workspace_id AND id=NEW.closing_evidence_id AND status='verified')
BEGIN SELECT RAISE(ABORT,'关闭待办需要已核验证据'); END;
CREATE TRIGGER action_guard_update BEFORE UPDATE ON actions WHEN NEW.status='closed' AND NOT EXISTS (
    SELECT 1 FROM evidences WHERE workspace_id=NEW.workspace_id AND id=NEW.closing_evidence_id AND status='verified')
BEGIN SELECT RAISE(ABORT,'关闭待办需要已核验证据'); END;

-- An explicit issue path/control takes priority over a broad subject match.
CREATE VIEW impact_issue_scope AS
SELECT DISTINCT l.workspace_id,l.id AS impact_id,i.id AS issue_id
FROM impact_links l JOIN corridors c ON c.id=l.corridor_id
JOIN assessment_issues i ON i.workspace_id=l.workspace_id
JOIN assessments a ON a.id=i.assessment_id
LEFT JOIN sessions s ON s.id=a.session_id
WHERE (s.corridor_id IS NULL OR s.corridor_id=l.corridor_id)
  AND (i.control_id IS NULL OR l.control_id IS NULL OR i.control_id=l.control_id)
  AND CASE WHEN i.flow_id IS NOT NULL THEN EXISTS (
        SELECT 1 FROM flows f WHERE f.id=i.flow_id AND f.corridor_id=l.corridor_id
          AND (l.flow_id IS NULL OR l.flow_id=f.id))
    WHEN i.control_id IS NOT NULL THEN i.control_id=l.control_id OR EXISTS (
        SELECT 1 FROM control_links cl WHERE cl.control_id=i.control_id AND cl.corridor_id=l.corridor_id)
    ELSE s.corridor_id=l.corridor_id OR i.entity_id=c.owner_entity_id OR EXISTS (
        SELECT 1 FROM flows f LEFT JOIN accounts k ON k.id=f.via_account_id
        WHERE f.corridor_id=l.corridor_id AND (l.flow_id IS NULL OR l.flow_id=f.id)
          AND i.entity_id IN (f.from_entity_id,f.to_entity_id,k.issuer_entity_id,k.legal_holder_entity_id,
                              k.instruction_controller_entity_id,k.upstream_correspondent_entity_id))
    END;
CREATE VIEW impact_final_decisions AS
SELECT s.workspace_id,s.impact_id,d.id AS decision_id
FROM impact_issue_scope s JOIN decisions d ON d.issue_id=s.issue_id AND d.workspace_id=s.workspace_id
JOIN assessment_issues i ON i.id=d.issue_id JOIN assessments a ON a.id=i.assessment_id
WHERE d.decision_kind='defer_or_reject_business' AND a.status='finalized' AND EXISTS (
    SELECT 1 FROM json_each(a.snapshot_json,'$.formal_decisions') j
    WHERE j.value->>'id'=d.id AND j.value->>'issue_id'=i.id AND j.value->>'decision_kind'=d.decision_kind
      AND j.value->>'workspace_id'=s.workspace_id AND j.value->>'rationale'=d.rationale);

CREATE TRIGGER event_start BEFORE INSERT ON change_events WHEN NEW.status<>'draft'
BEGIN SELECT RAISE(ABORT,'变更须先登记为草稿'); END;
CREATE TRIGGER event_transition BEFORE UPDATE ON change_events
WHEN OLD.status='closed' OR NEW.workspace_id<>OLD.workspace_id OR NEW.id<>OLD.id
    OR (OLD.status='draft' AND NEW.status='closed') OR (OLD.status='verified_open' AND NEW.status<>'closed')
BEGIN SELECT RAISE(ABORT,'变更状态仅允许从草稿核验，再关闭'); END;
CREATE TRIGGER event_verified_source BEFORE UPDATE OF source,change_type,published_on,effective_on,raw_source_text,
    summary,target_jurisdiction,target_entity_id,target_account_id,target_corridor_id,target_control_id,target_evidence_id
ON change_events WHEN OLD.status<>'draft'
BEGIN SELECT RAISE(ABORT,'已核验事件的来源与排查范围不可更改'); END;
CREATE TRIGGER event_keep_verified BEFORE DELETE ON change_events WHEN OLD.status<>'draft'
BEGIN SELECT RAISE(ABORT,'须保留已核验事件'); END;
CREATE TRIGGER impact_start BEFORE INSERT ON impact_links WHEN NEW.review_status<>'pending_review'
    OR NOT EXISTS (SELECT 1 FROM change_events WHERE workspace_id=NEW.workspace_id AND id=NEW.event_id AND status='verified_open')
    OR (NEW.flow_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM flows WHERE id=NEW.flow_id AND corridor_id=NEW.corridor_id))
BEGIN SELECT RAISE(ABORT,'冲击须属于已核验开放事件及相应走廊，并从待复核开始'); END;
CREATE TRIGGER impact_preserve BEFORE UPDATE ON impact_links
WHEN NEW.workspace_id<>OLD.workspace_id OR NEW.id<>OLD.id OR NEW.event_id<>OLD.event_id
    OR NEW.flow_id IS NOT OLD.flow_id OR NEW.control_id IS NOT OLD.control_id OR NEW.corridor_id<>OLD.corridor_id
    OR NEW.impact_class<>OLD.impact_class OR NEW.reason_code<>OLD.reason_code
    OR EXISTS(SELECT 1 FROM change_events WHERE id=OLD.event_id AND status='closed')
BEGIN SELECT RAISE(ABORT,'扫描记录与已关闭事件的复核结果不可改写'); END;
CREATE TRIGGER impact_keep BEFORE DELETE ON impact_links
BEGIN SELECT RAISE(ABORT,'须保留扫描冲击记录'); END;
CREATE TRIGGER impact_keep_active_remediation BEFORE UPDATE OF linked_action_id ON impact_links
WHEN NEW.linked_action_id IS NOT OLD.linked_action_id AND EXISTS (
    SELECT 1 FROM actions WHERE id=OLD.linked_action_id AND status IN ('open','in_progress'))
BEGIN SELECT RAISE(ABORT,'请先完成或取消当前整改待办，再修改复核依据'); END;
CREATE TRIGGER impact_link_basis BEFORE UPDATE OF linked_action_id,linked_decision_id ON impact_links
WHEN (NEW.linked_decision_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM impact_final_decisions
        WHERE impact_id=OLD.id AND decision_id=NEW.linked_decision_id))
    OR (NEW.linked_action_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM actions t WHERE t.id=NEW.linked_action_id
        AND t.workspace_id=NEW.workspace_id AND (t.impact_link_id=OLD.id OR EXISTS (
            SELECT 1 FROM impact_issue_scope WHERE impact_id=OLD.id AND issue_id=t.issue_id))))
BEGIN SELECT RAISE(ABORT,'须关联本项冲击的待办或已定稿暂缓拒绝决策'); END;
CREATE TRIGGER event_close_basis BEFORE UPDATE OF status ON change_events WHEN NEW.status='closed'
BEGIN
    SELECT CASE WHEN EXISTS (SELECT 1 FROM impact_links WHERE event_id=NEW.id AND review_status='pending_review')
        THEN RAISE(ABORT,'仍有待复核冲击，无法关闭') END;
    SELECT CASE WHEN EXISTS (SELECT 1 FROM impact_links l WHERE l.event_id=NEW.id
        AND l.review_status='confirmed_impact' AND NOT EXISTS (
            SELECT 1 FROM actions t JOIN evidences e ON e.id=t.closing_evidence_id AND e.workspace_id=t.workspace_id
            WHERE t.id=l.linked_action_id AND t.workspace_id=l.workspace_id AND t.status='closed' AND e.status='verified'
            AND (t.impact_link_id=l.id OR EXISTS (SELECT 1 FROM impact_issue_scope s WHERE s.impact_id=l.id AND s.issue_id=t.issue_id)))
        AND NOT EXISTS (SELECT 1 FROM impact_final_decisions d WHERE d.impact_id=l.id AND d.decision_id=l.linked_decision_id))
        THEN RAISE(ABORT,'已确认冲击仍缺少证据结项待办或已定稿的暂缓拒绝决策') END;
END;
CREATE TRIGGER closed_impact_action BEFORE UPDATE ON actions WHEN EXISTS (
    SELECT 1 FROM impact_links l JOIN change_events e ON e.id=l.event_id
    WHERE l.linked_action_id=OLD.id AND e.status='closed')
BEGIN SELECT RAISE(ABORT,'已关闭事件的结项待办不可改写'); END;
