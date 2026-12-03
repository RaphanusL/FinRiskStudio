-- The original public pack predates explicit authority and coverage tags.
-- Compute conservative defaults from its existing basis, keeping its bytes intact.
ALTER TABLE knowledge_items ADD COLUMN normative_force TEXT GENERATED ALWAYS AS (
    COALESCE(json_extract(payload_json, '$.payload.normative_force'),
        CASE
          WHEN json_extract(payload_json, '$.payload.policy_basis') = 'market_practice'
            THEN 'correspondent_banking_standard'
          WHEN json_extract(payload_json, '$.payload.policy_basis') IN ('statutory','judicial_precedent')
            AND jurisdiction IN ('CN','HK','CN-HK','SG') THEN 'domestic_hard_law'
          WHEN jurisdiction = 'EXTRATERRITORIAL' AND json_extract(payload_json, '$.payload.policy_basis') = 'statutory'
            THEN 'extraterritorial_sanctions'
        END)
) VIRTUAL;
ALTER TABLE knowledge_items ADD COLUMN coverage_level TEXT GENERATED ALWAYS AS (
    COALESCE(json_extract(payload_json, '$.payload.coverage_level'),
        CASE WHEN normative_force = 'domestic_hard_law' THEN 'statute_covered' ELSE 'overlay_only' END)
) VIRTUAL;
-- New source summaries represent an as-of snapshot. Do not backdate them.
ALTER TABLE knowledge_items ADD COLUMN pack_as_of TEXT GENERATED ALWAYS AS (
    CASE WHEN json_type(payload_json, '$.payload.coverage_level') IS NOT NULL THEN original_verified_date END
) VIRTUAL;

ALTER TABLE knowledge_fts RENAME TO knowledge_fts_v1;
CREATE VIRTUAL TABLE knowledge_fts USING fts5(id UNINDEXED, title, business_triggers, core_rule);
-- Already populated workspaces stay searchable before their first pack reload.
INSERT INTO knowledge_fts(id, core_rule) SELECT id, cjk_grams FROM knowledge_fts_v1;
DROP TABLE knowledge_fts_v1;
