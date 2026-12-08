"""Score the frozen holdout at the actual four-source model input boundary."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.context_assembler import assemble_context
from backend.app.db import open_db
from backend.app.knowledge import load_pack


def measure():
    samples = json.loads((ROOT / "docs/evidence/packet05/holdout.json").read_bytes())
    db = open_db()
    try:
        load_pack(db)
        day = "2026-12-02"
        total_cards = db.execute("SELECT count(*) FROM knowledge_items WHERE source_tier='public_core' "
                                 "AND (pack_as_of IS NULL OR pack_as_of <= ?)", (day,)).fetchone()[0]
        db.execute("INSERT INTO workspaces(id,name) VALUES('holdout','独立检索复测')")
        rows = []
        for sample in samples:
            message = assemble_context(db, sample["query"], workspace_id="holdout", assessment_date=day)
            body = json.loads(message.split("本地只读资料\n", 1)[1])
            actual = {"public": [r["id"] for r in body["public_sources"]],
                      "notices": [r["id"] for r in body["pending_or_consultation_notices"]]}
            hits = sum(len(set(actual[k]) & set(sample[k])) for k in actual)
            rows.append(dict(**sample, actual=actual, actual_uncovered=body["uncovered_jurisdictions"],
                             tp=hits, fp=sum(map(len, actual.values())) - hits,
                             fn=len(sample["public"]) + len(sample["notices"]) - hits))
    finally:
        db.close()
    tp, fp, fn = (sum(row[key] for row in rows) for key in ("tp", "fp", "fn"))
    return dict(candidates=total_cards * len(rows), tp=tp, fp=fp, fn=fn, recall=tp/(tp+fn),
                false_discovery_rate=fp/(tp+fp) if tp+fp else None,
                false_positive_rate=fp/(total_cards*len(rows)-tp-fn), rows=rows)


if __name__ == "__main__":
    print(json.dumps(measure(), ensure_ascii=False, indent=2))
