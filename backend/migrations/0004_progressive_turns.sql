CREATE TABLE chat_turns (
    id TEXT PRIMARY KEY REFERENCES messages(id),
    session_id TEXT NOT NULL REFERENCES sessions(id),
    answer_id TEXT UNIQUE NOT NULL REFERENCES messages(id),
    state TEXT NOT NULL CHECK(state IN ('streaming','reviewing','complete','cancelled','failed')),
    review_json TEXT CHECK(json_valid(review_json)),
    disclosure TEXT NOT NULL
);
CREATE TABLE chat_risk_decisions (
    turn_id TEXT NOT NULL REFERENCES chat_turns(id),
    issue_index INTEGER NOT NULL,
    rationale TEXT NOT NULL CHECK(length(trim(rationale)) > 0),
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(turn_id,issue_index)
);
CREATE TRIGGER commercial_chat_issue_only BEFORE INSERT ON chat_risk_decisions
WHEN NOT EXISTS (
 SELECT 1 FROM chat_turns t,json_each(t.review_json,'$.assessment_issues') issue
 WHERE t.id=NEW.turn_id AND t.state='complete' AND issue.key=NEW.issue_index
 AND json_extract(issue.value,'$.gate_effect')='commercial_mitigation'
)
BEGIN SELECT RAISE(ABORT,'only commercial residual risk can be accepted'); END;
