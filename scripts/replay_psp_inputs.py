"""Rebuild the six baseline prompts and emit them only after every wire digest matches."""
import argparse
from contextlib import closing
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from zipfile import ZipFile

from verify_psp_perspective import BASE, CASES, OUT, ROOT


def verified_prompts(run):
    run = run.absolute()
    if run.resolve(strict=True) != run or run.parent != OUT or not run.is_dir():
        raise ValueError("运行路径须为本项目 packet1a-live-verify 的直接子目录")
    source = run / "baseline-source"
    paths = ["backend/app", "backend/__init__.py", "backend/migrations",
             "knowledge_packs/cn-hk-v0.1.0.json", "knowledge_packs/manifest.json"]
    archive = subprocess.check_output(["git", "archive", "--format=zip", BASE, "--", *paths], cwd=ROOT)
    with ZipFile(BytesIO(archive)) as pinned:
        for item in pinned.infolist():
            if not item.is_dir():
                path = source / item.filename
                if path.resolve(strict=True) != path or path.read_bytes() != pinned.read(item):
                    raise ValueError(f"旧版来源与固定提交不符：{item.filename}")

    sys.path.insert(0, str(source))
    from backend.app.context_assembler import assemble_context
    from backend.app.db import open_db
    from backend.app.egress import wire_bytes
    from backend.app.knowledge import load_pack
    from backend.app.llm_client import SEPARATOR

    suite_bytes = CASES.read_bytes()
    suite = json.loads(suite_bytes)
    baseline_path = run / "baseline.json"
    if baseline_path.resolve(strict=True) != baseline_path:
        raise ValueError("基线记录路径超出运行目录")
    baseline = json.loads(baseline_path.read_bytes())
    profile = baseline["profile"]
    if profile["suite_sha256"] != sha256(suite_bytes).hexdigest() or profile["model"] != "deepseek-flash":
        raise ValueError("基线题集或模型不同")
    rows = {r["id"]: r for r in baseline["records"]}
    if len(rows) != len(baseline["records"]) or set(rows) != {case["id"] for case in suite["cases"]}:
        raise ValueError("基线题号不一致")

    prompts = {}
    with closing(open_db()) as db:
        load_pack(db)
        for case in suite["cases"]:
            key = case["id"]
            row = rows[key]
            db.execute("INSERT INTO workspaces(id,name) VALUES(?,?)", (key, case["title"]))
            prompt = assemble_context(db, case["question"], workspace_id=key, assessment_date=suite["assessment_date"])
            messages = [{"role": "system", "content": prompt + "\n" + SEPARATOR},
                        {"role": "user", "content": case["question"]}]
            digest = sha256(wire_bytes(dict(model=profile["model"], messages=messages, temperature=0))).hexdigest()
            path = run / f"baseline-{key}.sqlite"
            if path.resolve(strict=True) != path or path.parent != run:
                raise ValueError("审计文件路径超出运行目录")
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as audit:
                audit.row_factory = sqlite3.Row
                events = [dict(r) for r in audit.execute("SELECT * FROM egress_audit_log ORDER BY id")]
            if (row["calls"] != 1 or any(row[k] != case[k] for k in ("title", "question"))
                    or events != row["audit"] or len(events) != 1 or events[0]["endpoint_type"] != "external_remote"
                    or events[0]["decision"] != "allow" or json.loads(events[0]["reason_codes"])
                    or digest != events[0]["payload_sha256"]):
                raise ValueError(f"{key} 重建的旧版请求与首次外发审计不符")
            prompts[key] = prompt
    return prompts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    try:
        output = verified_prompts(args.run)
    except (OSError, ValueError, KeyError, sqlite3.Error, subprocess.CalledProcessError) as exc:
        parser.exit(1, str(exc) + "\n")
    # ASCII JSON is readable by the coordinator regardless of the console's code page.
    print(json.dumps(output))
