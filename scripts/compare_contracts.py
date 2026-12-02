"""Compare wire protocols on six identical synthetic prompts. Default is offline fault injection."""
import argparse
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
from scripts.measure_retrieval import questions

STRATEGIES = ("delimiter", "tool", "two_step")
FAULTS = ("valid", "fenced_json", "schema_error", "tool_only_message", "no_tool_support", "truncated")
SAMPLE = {"assessment_issues": [], "fact_proposals": [{"objects": [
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


def compare(live=False):
    settings = Settings.load() if live else Settings("https://synthetic.invalid/v1", "fixture")
    records = []
    out = None
    blind_rows = []
    if live:
        out = validate_data_dir(settings.data_dir / ("contract-compare-" +
            datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + token_hex(3)))
        out.mkdir(parents=True, exist_ok=False)
    db = open_db(out / "audit.db" if out else ":memory:")
    try:
        for (case, prompt), fault in zip(questions().items(), FAULTS, strict=True):
            for strategy in STRATEGIES:
                sizes = []
                transport = None if live else simulate(strategy, fault, sizes)
                client = LLMClient(settings, db, transport=transport)
                started = perf_counter()
                reply = client.chat([{"role": "system", "content": "请用300–900字简明中文回答。材料均为合成。"},
                                     {"role": "user", "content": prompt}], strategy=strategy, provenance="synthetic")
                records.append(dict(case=case, condition="live" if live else fault, strategy=strategy,
                                    calls=reply.calls, valid=not reply.degraded_mode,
                                    draft_chars=len(reply.text), reason=reply.reason,
                                    request_bytes=sum(sizes) if not live else None, usage=reply.usage,
                                    elapsed_ms=round((perf_counter()-started)*1000, 2)))
                if out:
                    sample = token_hex(6)
                    records[-1]["sample"] = sample
                    records[-1]["raw_answer"] = reply.raw_text
                    blind_rows.append({"sample": sample, "question": prompt, "body": reply.text})
                    # Persist completed attempts; reviewers receive only the shuffled prose file.
                    (out / "private-results.json").write_text(
                        json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
        if out:
            blind_rows.sort(key=lambda row: row["sample"])
            (out / "blind-prose.json").write_text(
                json.dumps(blind_rows, ensure_ascii=False, indent=2), encoding="utf-8")
    finally:
        db.close()
    if out:
        return {"mode": "live", "model": settings.model, "completed": len(records), "private_directory": str(out)}
    return {"mode": "mock_fault_injection", "model": settings.model, "records": records}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--live", action="store_true", help="向用户配置的同一模型发送合成原题，最多24次请求")
    args = ap.parse_args()
    print(json.dumps(compare(args.live), indent=2, ensure_ascii=False))
