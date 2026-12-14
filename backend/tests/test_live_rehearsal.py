"""Exercise both operator commands over loopback with a synthetic provider."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from threading import Barrier, Lock, Thread

import httpx
import pytest

from backend.app.llm_client import MARKER
from evals.materials import ROOT, cases
from evals.stage0_blind_eval import mock_model
from scripts.compare_contracts import SAMPLE


def test_v05_mock_cli_isolated_offline(tmp_path, monkeypatch):
    for key in ("TMP", "TEMP", "TMPDIR", "FINRISK_DATA_DIR"):
        monkeypatch.setenv(key, str(tmp_path))
    result = subprocess.run([sys.executable, "-X", "utf8", "-B", "scripts/live_v05_smoke.py", "--mock"],
                            cwd=ROOT, capture_output=True, encoding="utf-8", timeout=90)
    assert result.returncode == 0, (result.stdout, result.stderr)
    report = json.loads(result.stdout)
    path = Path(report["directory"])
    assert path.parent == tmp_path and not list(tmp_path.rglob("*.db*"))
    assert json.loads((path / "report.json").read_bytes()) == report
    assert "离线模拟" in (path / "简报.md").read_text(encoding="utf-8")
    assert report["mode"] == "mock" and report["ok"] and report["turns"] == 13
    assert [s["sent"] for s in report["M1"]["stages"]] == [["银行A"] * 2, ["银行B"] * 2]
    assert report["M2"]["turns"] == 10 and report["M2"]["history_pairs"] == 8
    assert report["M2"]["isolated_recall"] and report["M2"]["brief_in_both"]
    assert report["M3"]["hit_in_both"] and report["M3"]["synthetic_guard_probe"]
    assert report["M3"]["effective_verdict"]["overridden_from_prose"]
    assert report["M3"]["effective_verdict"]["gate_effect"] == "verify_before_launch"
    assert "正常办理" not in report["M3"]["answer"]


def test_v05_rejects_stale_route_and_repeated_question():
    from scripts.live_v05_smoke import matches_route, recalls_brief

    assert not matches_route("经由银行A，银行B待开立。", "银行B")
    assert not matches_route("当前不是银行B。", "银行B")
    assert not matches_route("银行B尚未启用。", "银行B")
    assert not recalls_brief("松柏七号仍然只收欧元吗？")
    assert not recalls_brief("松柏七号仅收欧元。请确认收款币种。")


@pytest.mark.parametrize("parallel", [False, True])
def test_live_cli_and_rate_limit_resume(tmp_path, monkeypatch, parallel):
    benchmark = mock_model(cases())
    attempts = []
    counter_lock = Lock()
    compare_batch, blind_batch = Barrier(3, timeout=10), Barrier(4, timeout=10)
    class Provider(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            assert self.path == "/v1/chat/completions"
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            data = json.loads(raw)
            with counter_lock:
                attempts.append(data["model"])
                number = len(attempts)
            if parallel and number <= 3:
                compare_batch.wait()
            if parallel and 25 <= number <= 28:
                blind_batch.wait()
            if number == 25:
                self.send_response(429)
                self.send_header("Retry-After", "1")
                self.end_headers()
                return
            system = data["messages"][0]["content"]
            if "tools" in data:
                message = {"content": None, "tool_calls": [{"function": {"name": "propose_changes",
                    "arguments": json.dumps(dict(SAMPLE, answer="请先核对签约主体。"))}}]}
            elif system.startswith("只从"):
                message = {"content": json.dumps(SAMPLE)}
            elif system.startswith("请用300"):
                message = {"content": "请先核对签约主体。" + ("\n" + MARKER + "\n" + json.dumps(SAMPLE)
                                                       if MARKER in system else "")}
            else:
                request = httpx.Request("POST", "http://localhost/v1/chat/completions", content=raw)
                message = benchmark.handle_request(request).json()["choices"][0]["message"]
            body = json.dumps({"choices": [{"message": message, "finish_reason": "stop"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Provider) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for key in ("ENDPOINT", "MODEL", "API_KEY", "BLACKLIST"):
                monkeypatch.delenv("FINRISK_" + key, raising=False)
            monkeypatch.setenv("FINRISK_DATA_DIR", str(tmp_path))
            (tmp_path / ".env.local").write_text(f"FINRISK_ENDPOINT=http://127.0.0.1:{server.server_port}/v1\n"
                "FINRISK_MODEL=packet05-fixture\nFINRISK_API_KEY=synthetic-test-only\n", encoding="utf-8")
            def cli(*args):
                return subprocess.run([sys.executable, "-X", "utf8", "-B", *args], cwd=ROOT,
                                      capture_output=True, encoding="utf-8", timeout=90)
            command = ["scripts/compare_contracts.py", "--live"]
            if parallel:
                command.extend(["--workers", "3", "--out", str(tmp_path / "compare")])
            compare = cli(*command)
            assert compare.returncode == 0, compare.stderr
            out = Path(json.loads(compare.stdout)["private_directory"])
            records = json.loads((out / "private-results.json").read_bytes())
            assert len(records) == 18 and all(r["valid"] for r in records)
            assert len(attempts) == 24
            with sqlite3.connect(out / "audit.db") as audit:
                assert audit.execute("SELECT count(*) FROM egress_audit_log").fetchone()[0] == 24
            if parallel:
                assert cli(*command).returncode == 0 and len(attempts) == 24

            run = tmp_path / "blind-trial"
            command = ("evals/stage0_blind_eval.py", "--mode", "live", "--out", str(run))
            if parallel:
                command += ("--workers", "4")
            first = cli(*command)
            assert first.returncode == 2 and len(attempts) == 42
            failed, = json.loads((run / "private/failed.json").read_bytes())
            assert failed["reason"] == "http_429"
            def state():
                return json.loads((run / "private/state.json").read_bytes())["records"]
            saved = {r["sample"]: r["answers"][0] for r in state() if r["answers"]}
            assert len(saved) == 17
            resumed = cli(*command)
            assert resumed.returncode == 0, resumed.stderr
            assert json.loads(resumed.stdout)["status"] == "awaiting_blind_scores"
            assert len(attempts) == 61 and set(attempts) == {"packet05-fixture"}
            assert all(saved[r["sample"]] == r["answers"][0] for r in state() if r["sample"] in saved)
            assert len(json.loads((run / "blind/ballot.json").read_bytes())) == 246
            with sqlite3.connect(run / "private/egress.sqlite3") as audit:
                count, spaces = audit.execute("SELECT count(workspace_id),count(DISTINCT workspace_id) "
                                              "FROM egress_audit_log").fetchone()
                assert (count, spaces) == (37, 6)
            assert cli(*command).returncode == 0 and len(attempts) == 61
        finally:
            server.shutdown()
            thread.join()
