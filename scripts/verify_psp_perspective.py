"""Compare the old pipeline, protocol-only change and complete upgrade on identical cases."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from statistics import mean
import subprocess
import sys
from time import perf_counter
from uuid import uuid4
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT.parent / "data"
OUT = DATA / "packet1a-live-verify"
BASE = "b656f4ecaaa58ddedc329c4588adfa122176ab0e"
CASES = ROOT / "evals/psp_cases.json"
sys.path.insert(0, str(ROOT))
from evals.run_io import completed_jobs, exclusive_run, write_json


def baseline_source(run):
    paths = ["backend/app", "backend/__init__.py", "backend/migrations",
             "knowledge_packs/cn-hk-v0.1.0.json", "knowledge_packs/manifest.json"]
    archive = subprocess.check_output(["git", "archive", "--format=zip", BASE, "--", *paths], cwd=ROOT)
    dest = run / "baseline-source"
    dest.mkdir()
    with ZipFile(BytesIO(archive)) as snapshot:
        snapshot.extractall(dest)
    return dest


def evaluate(run, arm, workers):
    record_path = run / (arm + ".json")
    if record_path.exists():
        raise ValueError(f"{arm} 已有首次调用记录；请选择新运行目录")
    source = baseline_source(run) if arm == "baseline" else ROOT
    sys.path.insert(0, str(source))
    from backend.app.config import Settings, validate_data_dir
    from backend.app.context_assembler import assemble_context
    from backend.app.db import open_db
    from backend.app.knowledge import load_pack
    from backend.app.egress import wire_bytes
    from backend.app.llm_client import LLMClient, SEPARATOR

    # The production loader owns credentials. Persist only the endpoint fingerprint.
    validate_data_dir(run)
    os.environ["FINRISK_DATA_DIR"] = str(DATA)
    settings = Settings.load()
    if settings.model != "deepseek-flash":
        raise ValueError("本评测需要已配置的 deepseek-flash")
    suite = json.loads(CASES.read_bytes())
    if suite["provenance"] != "synthetic":
        raise ValueError("仅允许合成题集")
    records = []
    profile = {"model": settings.model, "endpoint_sha256": sha256(settings.endpoint.encode()).hexdigest(),
               "suite_sha256": sha256(CASES.read_bytes()).hexdigest(), "workers": workers}
    if arm != "baseline":
        prior = json.loads((run / "baseline.json").read_bytes())
        if profile != prior["profile"] or len(prior["records"]) != len(suite["cases"]):
            raise ValueError("基线题目、模型、端点、并发或样本量不匹配")
    if arm == "protocol":
        verified = subprocess.check_output([sys.executable, "-X", "utf8", "-B",
            str(ROOT / "scripts/replay_psp_inputs.py"), str(run)], cwd=ROOT)
        prompts = json.loads(verified)
    else:
        with closing(open_db()) as db:
            load_pack(db)
            prompts = {}
            for case in suite["cases"]:
                db.execute("INSERT INTO workspaces(id,name) VALUES(?,?)", (case["id"], case["title"]))
                prompts[case["id"]] = assemble_context(db, case["question"], workspace_id=case["id"],
                                                       assessment_date=suite["assessment_date"])
    jobs = [(case["id"], (case, prompts[case["id"]])) for case in suite["cases"]]
    pack_files = [] if arm == "protocol" else sorted((source / "knowledge_packs").glob("*-v*.json"))
    files = ["llm_client.py", "proposals.py"]
    if arm != "protocol":
        files += ["context_assembler.py", "knowledge.py"]
    inputs = [source / "backend/app" / name for name in files]
    source_hashes = {p.relative_to(source).as_posix(): sha256(p.read_bytes()).hexdigest()
                     for p in [*inputs, *pack_files]}

    def request(case, prompt):
        # Each case has its own database, so allow/deny and payload digest are attributable.
        audit_path = run / f"{arm}-{case['id']}.sqlite"
        if audit_path.exists():
            raise ValueError("本题已有首次外发审计，请另起一次运行")
        with closing(open_db(audit_path)) as audit:
            started = perf_counter()
            reply = LLMClient(settings, audit).chat(
                [{"role": "system", "content": prompt}, {"role": "user", "content": case["question"]}],
                strategy="delimiter", provenance="synthetic")
            seconds = perf_counter() - started
            events = [dict(row) for row in audit.execute("SELECT * FROM egress_audit_log ORDER BY id")]
        body = {"model": settings.model, "messages": [
            {"role": "system", "content": prompt + "\n" + SEPARATOR},
            {"role": "user", "content": case["question"]}], "temperature": 0}
        expected = sha256(wire_bytes(body)).hexdigest()
        return {**case, "seconds": seconds, "usage": reply.usage, "calls": reply.calls,
                "parsed": reply.calls == 1 and not reply.degraded_mode, "reason": reply.reason,
                "body": reply.text, "proposals": reply.data, "raw": reply.raw_text, "audit": events,
                "expected_payload_sha256": expected,
                "context": json.loads(prompt.split("本地只读资料\n", 1)[1])}

    for key, result in completed_jobs(request, jobs, workers):
        records.append(result)
        records.sort(key=lambda r: r["id"])
        write_json(record_path, {"profile": profile, "code_and_pack_sha256": source_hashes, "records": records})
        print(f"{arm} {key} calls={result['calls']} parsed={result['parsed']} "
              f"seconds={result['seconds']:.1f} {result['reason']}", flush=True)


def metrics(rows):
    result = {"n": len(rows), "parsed": sum(r["parsed"] for r in rows),
              "latency": mean(r["seconds"] for r in rows)}
    for field in ("prompt_tokens", "completion_tokens", "total_tokens"):
        result[field] = (mean(r["usage"][field] for r in rows)
                         if all(field in r["usage"] for r in rows) else None)
    return result


def acceptance(arms):
    rows = {row["id"]: row for row in arms["upgraded"]}
    return {
        "三组均有六题": all(len(group) == 6 for group in arms.values()) and len(rows) == 6,
        "各题恰有一次获准外发及其审计摘要": all(
            r["calls"] == 1 and len(r["audit"]) == 1 and r["audit"][0]["decision"] == "allow"
            and r["audit"][0]["endpoint_type"] == "external_remote"
            and not json.loads(r["audit"][0]["reason_codes"])
            and len(r["audit"][0]["payload_sha256"]) == 64 for group in arms.values() for r in group),
        "两个新协议组的请求重建摘要与审计一致": all(
            len(r["audit"]) == 1 and r["expected_payload_sha256"] == r["audit"][0]["payload_sha256"]
            for key in ("protocol", "upgraded") for r in arms[key]),
        "新版六题均一次解析并产生机构议题": all(
            r["parsed"] and bool(r["proposals"].get("assessment_issues")) for r in rows.values()),
        "少收汇情景生成独立对客退税提示": any("退税" in a["summary"] + a["merchant_impact"]
            + a["suggested_client_adjustment"] for a in rows["P05"]["proposals"].get("client_advisories", [])),
        "共用内控过期情景没有生成对客建议": rows["P04"]["proposals"].get("client_advisories") == [],
        "跨境收单四个目的地均保留当地核验": {"GB", "AE", "ID", "TH"}.issubset(
            rows["P06"]["context"]["uncovered_jurisdictions"]),
    }


def report(run):
    arms = {arm: json.loads((run / (arm + ".json")).read_bytes())["records"]
            for arm in ("baseline", "protocol", "upgraded")}
    lines = ["# 支付机构视角同题实跑对比", "",
             f"旧版提交 `{BASE}`。三组均用同一组合成题、deepseek-flash、同一天法律切片和一次分隔 JSON 调用。第二组固定旧版完整上下文，只更新提案协议；第三组使用完整升级。按题保留首次结果。", "",
             "| 版本 | 一次解析 | 平均秒 | 平均输入 token | 平均输出 token | 平均总 token |",
             "|---|---:|---:|---:|---:|---:|"]
    for label, rows in arms.items():
        m = metrics(rows)
        values = ["缺失" if m[k] is None else f"{m[k]:.1f}" for k in (
            "latency", "prompt_tokens", "completion_tokens", "total_tokens")]
        lines.append(f"| {label} | {m['parsed']}/{m['n']} | " + " | ".join(values) + " |")
    checks = acceptance(arms)
    lines += ["", "## 实跑检查", ""] + [f"- {'通过' if ok else '未通过'} · {key}" for key, ok in checks.items()]
    for old, control, new in zip(arms["baseline"], arms["protocol"], arms["upgraded"], strict=True):
        if not old["id"] == control["id"] == new["id"]:
            raise ValueError("题号不匹配")
        lines += ["", f"## {new['id']}　{new['title']}", "", new["question"]]
        for label, row in (("升级前", old), ("升级后", new)):
            lines += ["", f"### {label}", "", row["body"] or "（无正文）", "",
                      f"调用 {row['calls']} 次，耗时 {row['seconds']:.1f} 秒。"
                      + ("结构校验通过。" if row["parsed"] else f"降级原因 `{row['reason']}`。"),
                      "", "检索卡片：" + "、".join(c["id"] for c in row["context"]["public_sources"]),
                      "", "待当地核验：" + ("、".join(row["context"]["uncovered_jurisdictions"]) or "无")]
            if row["parsed"]:
                lines += ["", "#### 支付机构议题", ""]
                for i in row["proposals"]["assessment_issues"]:
                    axes = [i.get(k) for k in ("risk_domain", "liability_bearer", "gate_effect", "owner_role")]
                    lines += ["- " + i["summary"], "  " + " · ".join(v for v in axes if v)
                              + f"（原分类 {i['issue_category']}，法定阻塞 {i['statutory_block']}）"]
                if not row["proposals"]["assessment_issues"]:
                    lines.append("无。")
                if "client_advisories" in row["proposals"]:
                    lines += ["", "#### 独立对客方案提示", ""]
                    for advice in row["proposals"]["client_advisories"]:
                        lines += ["- " + advice["summary"], "  商户影响：" + advice["merchant_impact"],
                                  "  建议调整：" + advice["suggested_client_adjustment"]]
                    if not row["proposals"]["client_advisories"]:
                        lines.append("无。")
                lines += ["", "<details><summary>完整提案 JSON（含证据引用及事实候选）</summary>", "",
                          "```json", json.dumps(row["proposals"], ensure_ascii=False, indent=2),
                          "```", "", "</details>"]
            if not row["parsed"]:
                lines += ["", "#### 未通过校验的原始输出", "", row["raw"] or "（无返回）"]
        lines += ["", "<details><summary>仅换提案协议时的完整原答卷</summary>", "",
                  control["raw"] or "（无返回）", "", "</details>"]
    (run / "逐题对比.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return all(checks.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--phase", choices=["all", "baseline", "protocol", "upgraded"], default="all")
    parser.add_argument("--run-id", default=None)
    args = parser.parse_args()
    run_id = args.run_id or (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:6])
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", run_id) or args.workers < 1:
        parser.error("运行名或 workers 无效")
    run = OUT / run_id
    if run.resolve() != run or any((p / ".git").exists() for p in (run, *run.parents)):
        parser.error("输出路径须在本项目私有数据目录")
    if args.phase == "all":
        for arm in ("baseline", "protocol", "upgraded"):
            subprocess.run([sys.executable, __file__, "--phase", arm, "--run-id", run_id,
                            "--workers", str(args.workers)], check=True)
        return
    with exclusive_run(run):
        evaluate(run, args.phase, args.workers)
        if args.phase == "upgraded" and not report(run):
            raise SystemExit(f"实跑检查未全部通过，已保留逐题对比：{run}")
    print(run, flush=True)


if __name__ == "__main__":
    main()
