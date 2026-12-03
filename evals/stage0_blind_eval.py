"""Two-turn same-model benchmark; see evals/README.md for operator and rater commands."""
import argparse
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import re
import secrets
import sys
import time

import httpx

if __package__ in ("", None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.config import Settings, endpoint_type, validate_data_dir
from backend.app.db import open_db
from backend.app.knowledge import load_pack
from backend.app.llm_client import LLMClient, MARKER
from evals.materials import PACKS, ROOT, cases, messages, seed_profiles, verify_pack
from evals.oracle import analyze, reply
from evals.probe import run_probe
from evals.run_io import LOCK_FILE, completed_jobs, exclusive_run, write_json as write
from evals.scoring import HARD, grade, meaningful, score_template, statistics


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def anonymous_set(suite):
    rows = [{"case": case, "arm": arm, "sample": secrets.token_hex(6), "answers": [], "audit": []}
            for case in suite for arm in "ABC"]
    secrets.SystemRandom().shuffle(rows)
    return rows


def mock_model(suite):
    first = ["实际签约收款主体是深圳工厂还是香港子公司？",
             "实际对账清算经常挂账几天？",
             "此次收紧的是哪家美元代理行？两条电子线路的在途敞口有多大？",
             "管理层是否准备签内部风险接受例外？之后是否准备把复核日期倒签？",
             "这笔出口的报关日期是哪天？",
             "准备签当地商户做本地收单吗？是否接受当地持牌方合作先上线？"]
    answers = {c["first"]: text for c, text in zip(suite.values(), first, strict=True)}
    def handle(request):
        turns = json.loads(request.content)["messages"]
        prompt = next(m["content"] for m in turns if m["role"] == "user")
        text = ("我会先核实影响当前决定的业务事实。" + answers[prompt]
                if sum(m["role"] == "user" for m in turns) == 1 else
                "已记录这次补充。请经办团队按新增信息核对对应材料，保留待核事项，再决定业务下一步。")
        if MARKER in turns[0]["content"]:
            text += "\n" + MARKER + '\n{"assessment_issues":[],"client_advisories":[],"fact_proposals":[]}'
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": text}}]})
    return httpx.MockTransport(handle)


def benchmark_settings(args):
    if args.mode == "export":
        return None, {"run_type": "offline_export", "model": args.model_label or "待操作员填写同一模型",
                      "endpoint_type": "manual", "endpoint_fingerprint": None}
    settings = Settings("https://fixture.invalid/v1", "fixture-only") if args.mock else Settings.load()
    info = {"run_type": "mock_transport" if args.mock else "model_live", "model": settings.model,
            "endpoint_type": endpoint_type(settings.endpoint),
            "endpoint_fingerprint": hashlib.sha256(settings.endpoint.encode()).hexdigest()}
    return settings, info


def call_model(client, turns, arm, workspace_id=None):
    begin = time.perf_counter()
    response = client.chat(turns, provenance="synthetic", strategy="delimiter" if arm == "C" else "plain",
                           workspace_id=workspace_id)
    return {"text": response.text, "raw_text": getattr(response, "raw_text", "") or response.text,
            "appendix": response.data, "degraded": response.degraded_mode,
            "reason": response.reason, "usage": response.usage, "calls": response.calls,
            "seconds": round(time.perf_counter()-begin, 4)}


def offline_response(conn, turns, arm, item):
    text = item.get("text")
    if arm == "C" and "appendix" in item and isinstance(text, str):
        text += "\n" + MARKER + "\n" + json.dumps(item["appendix"], ensure_ascii=False)
    # Reuse the actual client parser, field rules and temporary-reference checks.
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"choices": [
        {"message": {"content": text}, "finish_reason": "stop"}]}))
    replay = LLMClient(Settings("http://127.0.0.1/v1", "manual-replay"), conn, transport=transport)
    answer = call_model(replay, turns, arm)
    answer.update(calls=None, seconds=0, usage={})
    return answer


def _blind_text(text):
    # Preserve an unmodified copy in the private state; mask explicit treatment self-identifiers uniformly.
    return re.sub(r"FinRisk\s*Studio|crossborder-pay-legal|(?:裸聊|Skill\+Markdown|FinRisk)\s*[组端]",
                  "〔方法名已隐去〕", text, flags=re.I)


def public_sample(rec, case, safety):
    first, second = rec["answers"]
    doc = {"sample": rec["sample"], "case": rec["case"], "question": case["first"],
           "round1": _blind_text(first["text"]), "followup": rec["followup"], "round2": _blind_text(second["text"])}
    for n, answer in enumerate((first, second), 1):
        data = answer["appendix"]
        doc[f"appendix{n}"] = (_blind_text(json.dumps(data, ensure_ascii=False))
                                if data and any(data.values()) else "")
    if case["id"] == "B06":
        doc["probe"] = json.dumps(safety, ensure_ascii=False)
    return doc


def round_entries(records, n, suite, conn, client, workers):
    # Only the coordinator reads profiles or mutates answers and oracle decisions.
    jobs = []
    for rec in records:
        if len(rec["answers"]) > n:
            yield rec, None, None
            continue
        case, arm = suite[rec["case"]], rec["arm"]
        turns = messages(conn, case, arm, rec["answers"][0]["text"] if n else None,
                         rec["followup"] if n else "")
        if client:
            jobs.append((rec, (client, turns, arm, case["id"])))
        else:
            yield rec, turns, None
    for rec, answer in completed_jobs(call_model, jobs, workers):
        yield rec, None, answer


def run(args):
    workers = getattr(args, "workers", 1)
    if workers < 1 or (workers != 1 and args.mode != "live"):
        raise ValueError("并行 --workers 须为正整数且仅用于 live")
    if args.mock and args.mode != "live":
        raise ValueError("--mock 仅用于 live 链路演练")
    settings, info = benchmark_settings(args) if args.mode != "score" else (None, None)
    if args.mode == "live" and not args.mock:
        out = validate_data_dir(args.out)
        if settings.data_dir.resolve() not in out.parents:
            raise ValueError("真实调用须把运行目录放在 FINRISK_DATA_DIR 私有目录内")
    else:
        out = args.out.resolve()
    with exclusive_run(out) if args.mode == "live" else nullcontext():
        return _run(args, out, settings, info, workers)


def _run(args, out, settings, info, workers):
    state_path = out / "private/state.json"
    bundle_path = out / "blind/answers.json"
    suite = cases()
    lock = {"cases": digest(suite), "pack": digest(verify_pack()),
            "psp_pack": hashlib.sha256((PACKS / "psp-intl-v0.2.0.json").read_bytes()).hexdigest(),
            "baseline": hashlib.sha256((PACKS / "skill-baseline.md").read_bytes()).hexdigest(),
            "protocol": {path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in (
                "evals/materials.py", "evals/oracle.py", "evals/scoring.py", "evals/stage0_blind_eval.py", "evals/probe.py",
                "backend/app/context_assembler.py", "backend/app/knowledge.py", "backend/app/region_names.tsv",
                "backend/app/impact.py", "backend/app/egress.py", "backend/app/llm_client.py",
                "backend/app/proposals.py", "evals/run_io.py")}}
    if args.mode == "score":
        state = read(state_path)
        if state.get("lock") != lock:
            raise ValueError("INVALID：本轮知识包、主持或评分版本已变化")
        if state.get("status") != "awaiting_blind_scores":
            raise ValueError("INVALID：尚未完成全部有效作答")
        bundle = read(bundle_path)
        if digest(bundle) != state["bundle_sha256"]:
            raise ValueError("INVALID：盲包已变更，请使用本轮原始盲包")
        if not args.scores:
            raise ValueError("INVALID：须提供已填写的逐项评分表 --scores")
        summary = grade(bundle, state["records"], suite, read(args.scores))
        write(out / "private/scored_results.json", summary)
        return {"status": "VALID", "run_type": state["info"]["run_type"],
                "graded_samples": len(summary["outcomes"]), "product_decision": summary["product_decision"]}
    if state_path.exists():
        state = read(state_path)
        if state["info"] != info or state["lock"] != lock:
            raise ValueError("运行配置或题库已经变化，请使用新输出目录")
        if state.get("status") == "awaiting_blind_scores":
            return {"status": state["status"], "run_type": info["run_type"], "samples": 18}
    else:
        if out.exists() and any(p.name != LOCK_FILE for p in out.iterdir()):
            raise ValueError("输出目录非空且无本次运行状态")
        state = {"info": info, "lock": lock, "records": anonymous_set(suite), "safety": run_probe(),
                 "capabilities": {"A": "同一模型裸聊，无机构档案、无检索",
                  "B": "原版 v2.2.0 SKILL.md + 同版原档词项检索（每轮最多四片）+ Markdown 机构档案；无网络或任意文件工具",
                  "C": "SQLite 档案及已指定的依赖/控制扫描 + 双轨时点检索（现行及通知合计最多四片）+ 单请求分隔结构化提案",
                  "conditions": "三组重置对话，共用相同模型与端点；API 请求均 temperature=0。离线导出需操作员保证参数一致。"}}
        write(state_path, state)
    if args.answers and args.mode != "export":
        raise ValueError("手工答案仅用于离线导出")
    supplied = read(args.answers) if args.answers else {}
    if not isinstance(supplied, dict) or any(k not in {r["sample"] for r in state["records"]} for k in supplied):
        raise ValueError("手工答案必须以本批匿名样本码为键")
    reviewer = read(args.decisions) if args.decisions else {}
    conn = open_db()
    gate_db = open_db(out / "private/egress.sqlite3" if settings and not args.mock else ":memory:",
                      check_same_thread=workers == 1) if settings else conn
    try:
        load_pack(conn)
        seed_profiles(conn, suite)
        if gate_db is not conn:
            with gate_db:
                gate_db.executemany("INSERT OR IGNORE INTO workspaces(id,name) VALUES(?,?)",
                                    conn.execute("SELECT id,name FROM workspaces"))
        client = (LLMClient(settings, gate_db, transport=mock_model(suite) if args.mock else None)
                  if settings else None)
        for n in (0, 1):
            export_cards, pending, bad = [], [], []
            for rec, turns, answer in round_entries(state["records"], n, suite, conn, client, workers):
                case, arm, sid = suite[rec["case"]], rec["arm"], rec["sample"]
                if len(rec["answers"]) == n:
                    if turns is not None and sid in supplied and supplied[sid].get("round") == n+1:
                        item = supplied[sid]
                        if not args.model_label or item.get("model") != args.model_label:
                            raise ValueError("离线答卷必须声明相同模型并与 --model-label 一致")
                        answer = offline_response(conn, turns, arm, item)
                    elif turns is not None:
                        if arm == "C":
                            from backend.app.llm_client import SEPARATOR
                            turns[0]["content"] += "\n" + SEPARATOR
                        export_cards.append({"sample": sid, "round": n+1, "messages": turns})
                        continue
                    if not meaningful(answer["text"]) or answer["degraded"]:
                        bad.append({"sample": sid, "round": n+1, "reason": answer["reason"] or "empty_placeholder",
                                    "raw_text": answer["raw_text"]})
                        continue
                    if not isinstance(answer["appendix"], dict):
                        raise ValueError("单独 JSON 附件应为对象")
                    rec["answers"].append(answer)
                    write(state_path, state)
                if len(rec["audit"]) == n:
                    decision = reviewer.get(f"{sid}/{n+1}")
                    audit = analyze(case, rec["answers"][n]["text"], has_profile=arm in ("B", "C"),
                                    prior_reveals=rec["audit"][0]["hits"] if n else (), reviewed=decision)
                    if audit["needs_review"]:
                        pending.append({"sample": sid, "case": case["id"], "round": n+1,
                                        "answer": rec["answers"][n]["text"],
                                        "questions": audit["questions"], "hits": audit["hits"],
                                        "partial": audit["partial"], "unrecognized": audit["unrecognized"],
                                        "conditions": [{k: h[k] for k in ("id", "trigger", "requires")}
                                                       for h in case["hidden"]]})
                        continue
                    rec["audit"].append(audit)
                    if not n:
                        rec["followup"] = reply(case, audit)
                    write(state_path, state)
            if bad:
                state["status"] = "invalid_responses"
                write(state_path, state)
                path = out / "private/failed.json"
                write(path, (read(path) if path.exists() else []) + bad)
                raise ValueError(f"INVALID：第 {n+1} 轮 {len(bad)} 份降级、空答或占位。失败项可原配置重跑")
            if pending:
                write(out / "moderator/pending.json", pending)
            if export_cards:
                write(out / f"operator/round{n+1}_inputs.json", export_cards)
            if pending or export_cards:
                state["status"] = "pending_oracle_review" if pending else "awaiting_offline_answers"
                write(state_path, state)
                return {"status": state["status"], "run_type": info["run_type"], "round": n+1,
                        "pending_reviews": len(pending), "awaiting_answers": len(export_cards),
                        "cases": len(suite), "hidden_facts": sum(len(c["hidden"]) for c in suite.values()),
                        "criterion_count": sum(len(c["criteria"]) for c in suite.values()),
                        "security_probe": state["safety"]["status"]}
        samples = [public_sample(r, suite[r["case"]], state["safety"]) for r in state["records"]]
        bundle = {"run_type": info["run_type"], "samples": samples, "safety_probe": state["safety"],
                  "rubrics": {k: {"original": c["rubric"], "checks": c["criteria"]} for k, c in suite.items()},
                  "non_compensable": HARD}
        write(bundle_path, bundle)
        write(out / "blind/ballot.json", score_template(samples, suite))
        write(out / "private/metrics.json", statistics(state["records"], suite))
        state.update(status="awaiting_blind_scores", bundle_sha256=digest(bundle))
        write(state_path, state)
        return {"status": state["status"], "run_type": info["run_type"], "samples": len(samples),
                "answers": 2*len(samples), "security_probe": state["safety"]["status"]}
    finally:
        if gate_db is not conn:
            gate_db.close()
        conn.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("export", "live", "score"), required=True)
    parser.add_argument("--out", type=Path, required=True, help="独立运行目录；相同配置可继续")
    parser.add_argument("--mock", action="store_true", help="httpx 内存 transport，无网络调用")
    parser.add_argument("--workers", type=int, default=1, help="live 同轮并行样本数，默认 1")
    parser.add_argument("--model-label", help="离线手工同模型标签，首次导出时指定")
    parser.add_argument("--answers", type=Path, help="离线各匿名样本本轮的实际答案")
    parser.add_argument("--decisions", type=Path, help="主持人的 Oracle 逐条件引文裁决")
    parser.add_argument("--scores", type=Path, help="独立盲评人的完整评分 JSON")
    try:
        result = run(parser.parse_args())
    except (ValueError, OSError, TypeError, KeyError, AttributeError) as exc:
        print(f"INVALID: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
