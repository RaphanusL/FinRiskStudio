"""Compare card allocation against plain weighted BM25 at identical per-question cost."""
from contextlib import closing
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.context_assembler import assemble_context
from backend.app.db import open_db
from backend.app.knowledge import load_pack, retrieve
from scripts.measure_holdout import measure as measure_holdout


def measure():
    day = "2026-12-03"
    samples = json.loads((ROOT / "evals/psp_retrieval_targets.json").read_bytes())
    rows = []
    with closing(open_db()) as db:
        load_pack(db)
        db.execute("INSERT INTO workspaces(id,name) VALUES('bench','公开检索检验')")
        for sample in samples:
            query = sample["query"]
            message = assemble_context(db, query, workspace_id="bench", assessment_date=day)
            context = json.loads(message.split("本地只读资料\n", 1)[1])
            selected = context["public_sources"]
            plain = retrieve(db, query, assessment_date=day, limit=len(selected), balanced=False)
            row = dict(sample, actual_uncovered=context["uncovered_jurisdictions"],
                       notices=[r["id"] for r in context["pending_or_consultation_notices"]])
            for name, hits in (("plain", plain), ("quota", selected)):
                ids = [r["id"] for r in hits]
                matched = [target for target, accepted in sample["targets"].items()
                           if set(accepted).intersection(ids)]
                row[name] = dict(returned=ids, matched=matched, hits=len(matched))
            rows.append(row)
    target_count = sum(len(r["targets"]) for r in rows)
    result = dict(as_of=day, questions=len(rows), targets=target_count, rows=rows)
    for name in ("plain", "quota"):
        hits = sum(r[name]["hits"] for r in rows)
        result[name] = {"hits": hits, "target_recall": hits / target_count,
                        "cards": sum(len(r[name]["returned"]) for r in rows)}
    previous = json.loads((ROOT / "docs/evidence/packet05/retrieval.json").read_bytes())
    historical = measure_holdout()
    result["historical_2026_12_02"] = {
        "previous": {k: previous[k] for k in ("tp", "fp", "fn", "recall")},
        "current": historical,
    }
    return result


if __name__ == "__main__":
    print(json.dumps(measure(), ensure_ascii=False, indent=2))
