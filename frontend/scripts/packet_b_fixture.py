"""Loopback-only browser fixture. Mock only model transport and capture the actual outbound business frame."""

import json
from pathlib import Path
import socket
import sys
import tempfile

import httpx
import uvicorn

from backend.app.model_settings import ModelStore
from backend.app.studio import create_app
from backend.tests.test_packet3a_design_sandbox import _sample_options_json, _TextStream
from backend.tests.test_packet_a_lifecycle_foundation import ROUTINE


def serve(directory):
    if directory.parent != Path(tempfile.gettempdir()).resolve() or not directory.name.startswith("finrisk-b-"):
        raise ValueError("Expected a fresh Packet B temporary directory")
    data = directory / "mock"
    data.mkdir()
    store = ModelStore(data)
    store.path.write_text("FINRISK_ENDPOINT=http://127.0.0.1:11434/v1\nFINRISK_MODEL=fixture\n", encoding="utf-8")

    async def provider(request):
        payload = json.loads(request.content)
        system = payload["messages"][0]["content"]
        if payload.get("stream"):
            raw = system.split("\n本地只读资料\n", 1)[1]
            frame = json.JSONDecoder().raw_decode(raw)[0]
            with (directory / "model-inputs.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps({k: frame.get(k) for k in ("active_business", "session_working_brief")},
                                     ensure_ascii=False) + "\n")
            return httpx.Response(200, stream=_TextStream("合成样本，拆解交易路径。"))
        if "合规候选架构卡片" in system:
            response = json.loads(_sample_options_json())
            response["candidate_options"][0]["staged_proposals"] = [
                {"objects": [{"ref": "@account", "kind": "account", "fields": {"name": name}}]}
                for name in ("隔离专户开立计划", "合作银行书面确认")
            ]
        elif "独立深度核验" in system:
            response = dict(final_answer="可以 / 正常办理。", assessment_issues=[ROUTINE],
                            client_advisories=[], fact_proposals=[])
        else:
            response = {"review_notes": []}
        return httpx.Response(200, json={"choices": [
            {"message": {"content": json.dumps(response, ensure_ascii=False)}, "finish_reason": "stop"}]})

    app = create_app(data / "packet-b.db", store, httpx.MockTransport(provider))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        (directory / "port").write_text(str(listener.getsockname()[1]), encoding="ascii")
        uvicorn.Server(uvicorn.Config(app, log_level="warning")).run(sockets=[listener])


if __name__ == "__main__":
    serve(Path(sys.argv[1]).resolve())
