"""Deterministic model boundary for the HTTP/browser suite. Never loads production settings."""

import asyncio
import json
from pathlib import Path
import sys
import httpx
import uvicorn

from backend.app.studio import create_app
from backend.app.model_settings import ModelStore


class Chunks(httpx.AsyncByteStream):
    async def __aiter__(self):
        for word in ["先拒绝虚假证明。", "随后核对实收流水。"]:
            yield (
                "data: "
                + json.dumps({"choices": [{"delta": {"content": word}}]})
                + "\n\n"
            ).encode()
            await asyncio.sleep(0.25)
        yield b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'


async def provider(request):
    if request.method == "GET":
        assert str(request.url) == "http://127.0.0.1:11434/api/tags"
        return httpx.Response(200, json={"models": [{"name": "local-fixture"}]})
    payload = json.loads(request.content)
    if payload.get("stream"):
        if "thinking" in payload:
            return httpx.Response(422, json={"error": "unsupported parameter thinking"})
        return httpx.Response(200, stream=Chunks())
    messages = payload["messages"]
    if payload.get("response_format") == {"type": "json_object"}:
        assert "json" in messages[0]["content"].rsplit("本轮输出要求：", 1)[-1].lower()
    if "独立深度核验" in messages[0]["content"]:
        await asyncio.sleep(2.2)
        entity = "松港公司" if "松港" in messages[-1]["content"] else "岚舟支付"
        issue = dict(
            summary="拒绝与实收不符的全额证明",
            basis="disclosed_activity",
            prohibition_basis="act",
            issue_category="虚假证明",
            risk_domain="licensing_and_statutory",
            liability_bearer="our_licensed_entity",
            gate_effect="hard_block",
            statutory_block=True,
            owner_role="mlro_compliance",
            evidence_refs=["合成题干"],
        )
        commercial = dict(
            issue,
            summary="约定差额的商业承担方",
            risk_domain="credit_sla_and_loss",
            gate_effect="commercial_mitigation",
            statutory_block=False,
            owner_role="credit_risk",
        )
        answer = json.dumps(
            dict(
                assessment_issues=[commercial, issue],
                client_advisories=[
                    dict(
                        summary="保留差额举证",
                        merchant_impact="商户退税",
                        suggested_client_adjustment="保留原始单据",
                    )
                ],
                fact_proposals=[
                    dict(
                        source_quotes={"@org": entity, "@lic": "MSO牌照"},
                        objects=[
                            dict(kind="entity", ref="@org", fields=dict(name=entity)),
                            dict(
                                kind="license",
                                ref="@lic",
                                fields=dict(entity_id="@org", license_kind="MSO"),
                            ),
                        ],
                    )
                ],
            ),
            ensure_ascii=False,
        )
    elif "比对实际快答" in messages[0]["content"]:
        assert "随后核对实收流水" in messages[-1]["content"]
        answer = '{"review_notes":[]}'
    else:
        answer = "OK"
    return httpx.Response(
        200,
        json={"choices": [{"message": {"content": answer}, "finish_reason": "stop"}]},
    )


def fixture_app(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    return create_app(
        directory / "fixture.db", ModelStore(directory), httpx.MockTransport(provider)
    )


if __name__ == "__main__":
    uvicorn.run(
        fixture_app(sys.argv[1]),
        host="127.0.0.1",
        port=int(sys.argv[2]),
        log_level="error",
    )
