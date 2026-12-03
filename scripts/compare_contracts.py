"""Compare wire protocols on six identical synthetic prompts. Default is offline fault injection."""
import argparse
from contextlib import closing
import hashlib
import json
from datetime import datetime, timezone
from secrets import token_hex
from pathlib import Path
import sys
from time import perf_counter

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.config import Settings, validate_data_dir
from backend.app.db import open_db
from backend.app.llm_client import LLMClient, MARKER
from evals.run_io import LOCK_FILE, completed_jobs, exclusive_run, write_json
from scripts.measure_retrieval import questions

STRATEGIES = ("delimiter", "tool", "two_step")
FAULTS = ("valid", "fenced_json", "schema_error", "tool_only_message", "no_tool_support", "truncated")
SAMPLE = {"assessment_issues": [], "client_advisories": [], "fact_proposals": [{"objects": [
    {"ref": "@customer", "kind": "entity", "fields": {"name": "合成甲方"}}]}]}


def simulate(strategy, fault, capture):
    def reply(request):
        body = json.loads(request.content)
        capture.append(len(request.content))
        use_tool = "tools" in body
        if use_tool and fault == "no_tool_support":
            return httpx.Response(400)
        struct = json.dumps(SAMPLE if fault != "schema_error" else {"fact_proposals": []}, ensure_ascii=False)
        if fault == "fenced_json":
            struct = chr(96)*3 + "json\n" + struct + "\n" + chr(96)*3
        prose = "先核对收款主体及银行书面承做范围，再决定是否启动这条路径。"
        message = {"content": prose}
        if use_tool:
            if fault not in {"fenced_json", "schema_error"}:
                struct = json.dumps({**SAMPLE, "answer": prose}, ensure_ascii=False)
            message["tool_calls"] = [{"function": {"name": "propose_changes", "arguments": struct}}]
            if fault == "tool_only_message":
                message["content"] = None
        elif strategy == "delimiter":
            message["content"] += "\n" + MARKER + "\n" + struct
        elif len(capture) == 2:
            message["content"] = struct
        end = "length" if fault == "truncated" else "stop"
        return httpx.Response(200, json={"choices": [{"message": message, "finish_reason": end}]})
    return httpx.MockTransport(reply)


def _legacy_body(row):
    raw = row["raw_answer"]
    if row["draft_chars"] == 0:
        return ""
    if row["strategy"] == "delimiter" and MARKER in raw.splitlines():
        lines = raw.splitlines()
        body = "\n".join(lines[:lines.index(MARKER)]).strip()
        if len(body) == row["draft_chars"]:
            return body
    if row["strategy"] == "tool":
        try:
            body = json.loads(raw)["answer"]
        except (ValueError, TypeError, KeyError):
            pass
        else:
            if isinstance(body, str) and len(body) == row["draft_chars"]:
                return body
    if len(raw) == row["draft_chars"]:
        return raw
    raise ValueError("历史记录无法还原盲评正文，请核对原始目录")


def _compare(settings, out, workers):
    prompts = questions()
    records = []
    done = set()
    blind = {}
    if out:
        path = out / "private-results.json"
        profile_path = out / "run-profile.json"
        profile = {"model": settings.model, "endpoint_sha256": hashlib.sha256(settings.endpoint.encode()).hexdigest()}
        if profile_path.exists() and json.loads(profile_path.read_bytes()) != profile:
            raise ValueError("续跑须使用相同模型及端点")
        if path.exists():
            records = json.loads(path.read_bytes())
            blind_path = out / "blind-prose.json"
            old_blind = {r["sample"]: r["body"] for r in json.loads(blind_path.read_bytes())} if blind_path.exists() else {}
            for row in records:
                key = row["case"], row["strategy"]
                sample = row["sample"]
                if (key in done or sample in blind or key[0] not in prompts or key[1] not in STRATEGIES
                        or row["condition"] != "live"):
                    raise ValueError("协议比较记录重复或与本次样本不符")
                done.add(key)
                body = row.get("body", old_blind.get(sample))
                blind[sample] = {"sample": sample, "question": prompts[key[0]],
                                 "body": _legacy_body(row) if body is None else body}
        elif any(p.name != LOCK_FILE for p in out.iterdir()):
            raise ValueError("输出目录非空且无协议比较记录")
        else:
            write_json(path, records)
        if not profile_path.exists():
            write_json(profile_path, profile)

    with closing(open_db(out / "audit.db" if out else ":memory:", check_same_thread=workers == 1)) as db:
        shared = LLMClient(settings, db) if out else None

        def attempt(case, strategy, fault):
            sizes = []
            client = shared or LLMClient(settings, db, transport=simulate(strategy, fault, sizes))
            started = perf_counter()
            reply = client.chat([{"role": "system", "content": "请用300–900字简明中文回答。材料均为合成。"},
                                 {"role": "user", "content": prompts[case]}], strategy=strategy, provenance="synthetic")
            row = dict(case=case, condition="live" if out else fault, strategy=strategy,
                       calls=reply.calls, valid=not reply.degraded_mode, draft_chars=len(reply.text),
                       reason=reply.reason, request_bytes=None if out else sum(sizes), usage=reply.usage,
                       elapsed_ms=round((perf_counter()-started)*1000, 2))
            if out:
                row.update(sample=token_hex(6), raw_answer=reply.raw_text, body=reply.text)
            return row

        jobs = ((case, (case, strategy, fault)) for case, fault in zip(prompts, FAULTS, strict=True)
                for strategy in STRATEGIES if (case, strategy) not in done)
        for case, row in completed_jobs(attempt, jobs, workers):
            records.append(row)
            if out:
                write_json(path, records)
                sample = row["sample"]
                blind[sample] = {"sample": sample, "question": prompts[case], "body": row["body"]}
    if out:
        write_json(out / "blind-prose.json", [blind[s] for s in sorted(blind)])
        return {"mode": "live", "model": settings.model, "completed": len(records), "private_directory": str(out)}
    return {"mode": "mock_fault_injection", "model": settings.model, "records": records}


def compare(live=False, *, workers=1, out=None):
    if workers < 1 or (not live and (out is not None or workers != 1)):
        raise ValueError("--out 与正整数 --workers 用于 --live")
    if not live:
        return _compare(Settings("https://synthetic.invalid/v1", "fixture"), None, workers)
    settings = Settings.load()
    if out is None:
        out = settings.data_dir / ("contract-compare-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + token_hex(3))
    out = validate_data_dir(out)
    if settings.data_dir.resolve() not in out.parents:
        raise ValueError("运行目录须为 FINRISK_DATA_DIR 内的私有子目录")
    with exclusive_run(out):
        return _compare(settings, out, workers)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--live", action="store_true", help="向用户配置的同一模型发送合成原题，最多24次请求")
    ap.add_argument("--out", type=Path, help="私有运行目录；续跑跳过已有的题号和协议组合，包括失败记录")
    ap.add_argument("--workers", type=int, default=1, help="同时处理的样本数，默认 1")
    args = ap.parse_args()
    try:
        result = compare(args.live, workers=args.workers, out=args.out)
    except (ValueError, OSError) as exc:
        ap.error(str(exc))
    print(json.dumps(result, indent=2, ensure_ascii=False))
