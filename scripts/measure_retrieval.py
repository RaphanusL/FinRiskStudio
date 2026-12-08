"""Development-set measurement against the six verbatim sparse openings, no Oracle input."""
import json
from pathlib import Path
import re
from statistics import median
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.db import open_db
from backend.app.knowledge import load_pack, retrieve


def questions():
    source = (ROOT / "docs/history/Packet0_Codex执行任务单与盲测题库.md").read_text(encoding="utf-8-sig")
    results = {}
    for id_, block in re.findall(r"(?ms)^### (B0[1-6])｜(.*?)(?=^### B0|^## 四、)", source):
        results[id_] = re.search(r"(?m)^  > (.+)$", block)[1].strip()
    if len(results) != 6:
        raise ValueError("Expected six sparse questions")
    return results


def measure():
    targets = json.loads((ROOT / "docs/evidence/retrieval_targets.json").read_text(encoding="utf-8"))
    conn = open_db()
    load_pack(conn)
    out = []
    profiles = {"B02":"CN-PSP，跨境电商；协议单笔限额 5 万美元。HK-MSO。CN-Tech。",
                "B03":"两家香港银行均依赖同一上游美元代理行；欧元通道开户行未知。",
                "B04":"共享 UBO 控制 operational，验证已过期，香港 DPMS A 类纯对公转账。"}
    for case, query in questions().items():
        for mode in ("bigram", "topics", "topics_and_profile"):
            timing = []
            for _ in range(21):
                t0 = perf_counter()
                hits = retrieve(conn, query, assessment_date="2026-12-02",
                                profile=profiles.get(case, "") if mode == "topics_and_profile" else "",
                                expand=mode != "bigram")
                timing.append((perf_counter() - t0) * 1000)
            ids = [h["id"] for h in hits]
            found = len(set(ids) & set(targets[case]))
            out.append(dict(case=case, mode=mode, query=query, expected=targets[case], returned=ids,
                            matched=found, recall=round(found / len(targets[case]), 3),
                            precision=round(found / len(ids), 3) if ids else 0,
                            median_ms=round(median(timing),3),p95_ms=round(sorted(timing)[19],3)))
    conn.close()
    return out


def measure_assembled():
    """Inspect the actual C prompt, including the independent four-card budget."""
    from evals.materials import cases, messages, seed_profiles
    suite = cases()
    db = open_db()
    load_pack(db)
    seed_profiles(db, suite)
    samples = [(case, "", None) for case in suite]
    for case in ("B02","B05"):
        samples.append((case, suite[case]["hidden"][0]["reveal"], "H1"))
    result = []
    for case_id, disclosure, hit in samples:
        turns = messages(db, suite[case_id], "C", "先核实该问题。" if hit else None, disclosure)
        content = turns[0]["content"]
        context = None
        for start in re.finditer(r"\{", content):
            try:
                candidate, _ = json.JSONDecoder().raw_decode(content[start.start():])
            except ValueError:
                continue
            if isinstance(candidate, dict) and "public_sources" in candidate:
                context = candidate
                break
        if context is None:
            raise ValueError("无法在正常 C 组入口定位已组装的公开知识")
        result.append({"case":case_id, "revealed":hit, "date":context["legal_slice_date"],
                       "cards":[r["id"] for r in context["public_sources"]],
                       "later_excluded":context["later_rules_excluded_from_historical_decision"]})
    db.close()
    return result


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assembled", action="store_true", help="通过实际 C 组组装入口测量")
    args = parser.parse_args()
    print(json.dumps(measure_assembled() if args.assembled else measure(), ensure_ascii=False, indent=2))
