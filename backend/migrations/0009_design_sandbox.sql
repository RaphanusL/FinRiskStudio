ALTER TABLE sessions ADD COLUMN session_mode TEXT NOT NULL DEFAULT 'review'
    CHECK (session_mode IN ('review', 'design_sandbox'));

ALTER TABLE sessions ADD COLUMN sandbox_overlay_json TEXT
    CHECK (sandbox_overlay_json IS NULL OR json_valid(sandbox_overlay_json));

ALTER TABLE chat_turns ADD COLUMN turn_mode TEXT NOT NULL DEFAULT 'review'
    CHECK (turn_mode IN ('review', 'design_sandbox'));

ALTER TABLE chat_turns ADD COLUMN sandbox_snapshot_json TEXT
    CHECK (sandbox_snapshot_json IS NULL OR json_valid(sandbox_snapshot_json));

ALTER TABLE chat_turns ADD COLUMN candidate_options_json TEXT
    CHECK (candidate_options_json IS NULL OR json_valid(candidate_options_json));

ALTER TABLE chat_turns ADD COLUMN selected_option_id TEXT;
