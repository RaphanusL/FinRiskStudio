"""Measure the real HTTP SSE route using an isolated ledger and the private model store."""

import json
import sys
import time
import threading
import socket
from pathlib import Path
from uuid import uuid4
import httpx
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.config import DEFAULT_DATA
from backend.app.studio import create_app
from backend.app.model_settings import ModelStore


def main():
    directory = DEFAULT_DATA / "packet1b-live-e2e"
    directory.mkdir(exist_ok=True)
    run = uuid4().hex[:10]
    model = ModelStore().status()["model"]
    if not ("deepseek" in model.lower() and "flash" in model.lower()):
        raise SystemExit("当前配置非 DeepSeek Flash，未进行计时")
    app = create_app(directory / f"live-{run}.db")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        thread.start()
        try:
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}", timeout=360, trust_env=False
            ) as client:
                for _ in range(200):
                    if server.started:
                        break
                    time.sleep(0.05)
                sid = client.post("/api/sessions", json={"title": "合成样例"}).json()[
                    "id"
                ]
                start = time.perf_counter()
                result = {"model": model, "session": sid, "run": run}
                question = "合成样例：岚舟支付是香港签约主体。商户实收80元，要求按100元开全额收款证明。能否办理？"
                with client.stream(
                    "POST",
                    f"/api/sessions/{sid}/ask",
                    json={"text": question, "provenance": "synthetic"},
                ) as response:
                    response.raise_for_status()
                    for line in response.iter_lines():
                        if line.startswith("event: "):
                            name = line[7:]
                        if line.startswith("data: "):
                            elapsed = round(time.perf_counter() - start, 3)
                            result.setdefault(name, elapsed)
                            if name == "failed":
                                result["error"] = json.loads(line[6:])["reason"]
                result["turns"] = client.get(f"/api/sessions/{sid}").json()["turns"]
                (directory / f"live-{run}.json").write_text(
                    json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8"
                )
                print({k: v for k, v in result.items() if k != "turns"})
                if "stage2_done" not in result:
                    raise SystemExit(1)
        finally:
            server.should_exit = True
            thread.join(10)


if __name__ == "__main__":
    main()
