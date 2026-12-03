from contextlib import asynccontextmanager
import json
from urllib.parse import urlsplit, urlunsplit
import httpx
from pydantic import BaseModel, Field

from .egress import EgressGate, wire_bytes
from .llm_client import DESCRIPTION, Proposals, unframe
from .proposals import Package


class SourcedPackage(Package):
    source_quotes: dict[str, str] = Field(
        description="每个 @ref 对应本轮用户原话中的直接引文"
    )


class SourcedCards(Proposals):
    fact_proposals: list[SourcedPackage]


class Comparison(BaseModel):
    review_notes: list[str] = Field(max_length=3)


ENUM_LABELS = {
    "hard_block": "硬阻塞",
    "verify_before_launch": "上线前补证",
    "commercial_mitigation": "商业缓释",
    "licensing_and_statutory": "牌照与法定义务",
    "aml_sanctions_tbml": "反洗钱、制裁与贸易洗钱",
    "correspondent_and_rail": "代理行与支付通道",
    "credit_sla_and_loss": "信用、时效与资损",
    "control_ops_and_governance": "运营控制与治理",
    "our_licensed_entity": "我方持牌主体",
    "our_non_licensed_entity": "我方非持牌主体",
    "correspondent_or_partner_bank": "代理行或合作银行",
    "merchant_spillover_to_psp": "商户风险传导至我方",
    "mlro_compliance": "合规负责人",
    "rail_treasury": "通道资金",
    "credit_risk": "信用风险",
    "ops_audit": "运营审计",
    "tax_dpo_legal": "税务与法务",
    "business_owner": "业务负责人",
}


def _clean_note(text: str) -> str:
    for code, label in ENUM_LABELS.items():
        text = text.replace(code, label)
    return text


class Transport:
    def __init__(self, db, settings, scope, adapter=None, unsupported=None, *, prepare=None):
        self.gate = EgressGate(db)
        self.config = settings
        self.scope = scope
        self.adapter = adapter
        self.unsupported = unsupported if unsupported is not None else set()
        self.prepare = prepare

    def _can_disable_thinking(self):
        cfg = self.config
        capability = (cfg.endpoint, cfg.model)
        host = urlsplit(cfg.endpoint).hostname or ""
        return (
            "deepseek" in (host + " " + cfg.model).lower()
            and capability not in self.unsupported
        )

    @asynccontextmanager
    async def request(self, messages, *, derived=False, **options):
        cfg = self.config
        if self.prepare:
            messages, scope = self.prepare(messages, derived=derived)
        else:
            scope = self.scope() if callable(self.scope) else self.scope
        payload = dict(model=cfg.model, messages=messages, **options)
        reasons = self.gate.inspect(
            cfg.endpoint, payload, blacklist=cfg.blacklist, **scope
        )
        if reasons:
            raise PermissionError("出站已拦截：" + "、".join(reasons))
        base = cfg.endpoint
        parts = urlsplit(base)
        if parts.hostname == "localhost":
            addr = "127.0.0.1" + (f":{parts.port}" if parts.port else "")
            base = urlunsplit((parts.scheme, addr, parts.path, "", ""))
        headers = {"Content-Type": "application/json"}
        if cfg.api_key:
            headers["Authorization"] = "Bearer " + cfg.api_key
        async with httpx.AsyncClient(
            timeout=cfg.timeout,
            trust_env=False,
            follow_redirects=False,
            transport=self.adapter,
        ) as client:
            async with client.stream(
                "POST",
                base.rstrip("/") + "/chat/completions",
                content=wire_bytes(payload),
                headers=headers,
            ) as response:
                yield response

    async def fast(self, messages):
        cfg = self.config
        capability = (cfg.endpoint, cfg.model)
        use_switch = self._can_disable_thinking()
        for switch in [True, False] if use_switch else [False]:
            options = {"thinking": {"type": "disabled"}} if switch else {}
            async with self.request(messages, stream=True, **options) as response:
                if switch and response.status_code in (400, 422):
                    error = (await response.aread()).lower()
                    if (
                        b"thinking" in error
                        or b"unknown parameter" in error
                        or b"unsupported parameter" in error
                    ):
                        self.unsupported.add(capability)
                        continue
                response.raise_for_status()
                ended = False
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        if not ended:
                            raise ValueError("快答缺少结束状态")
                        return
                    for choice in json.loads(data)["choices"]:
                        if choice.get("finish_reason") not in (None, "stop"):
                            raise ValueError("快答未完成")
                        ended |= choice.get("finish_reason") == "stop"
                        delta = choice["delta"].get("content")
                        if delta:
                            yield delta
                if ended:
                    return
                raise ValueError("快答连接中断")

    async def completion(self, messages, **opts):
        async with self.request(messages, **opts) as response:
            response.raise_for_status()
            choice = json.loads(await response.aread())["choices"][0]
            if choice.get("finish_reason") != "stop":
                raise ValueError("回复未完成")
            return choice["message"]["content"]

    async def cards(self, messages):
        rule = (
            "独立深度核验。仅返回符合 schema 的 JSON，不输出正文。不要虚构主体，缺口只列议题。"
            + DESCRIPTION
            + json.dumps(SourcedCards.model_json_schema(), ensure_ascii=False)
        )
        raw = await self.completion(
            instruct(messages, rule), response_format={"type": "json_object"}
        )
        cards = SourcedCards.model_validate_json(unframe(raw))
        source = messages[-1]["content"]
        result = cards.model_dump(exclude_unset=True, exclude={"fact_proposals"})
        result["fact_proposals"] = [
            package.model_dump(exclude_unset=True, exclude={"source_quotes"})
            for package in cards.fact_proposals
            if all(
                (quote := package.source_quotes.get(obj.ref, "").strip())
                and quote in source
                for obj in package.objects
            )
        ]
        return result

    async def compare(self, messages, answer, cards):
        rule = '比对实际快答与独立复核结果。逐句核对快答有没有把未证实的牌照、金额或资金方向当成事实。只有法条适用、方向或门控偏差才给1–3句可独立阅读的自然中文改正，勿重复正文，严禁出现英文下划线枚举词（统一用硬阻塞、上线前补证、商业缓释等中文表述）。严格返回 {"review_notes":[]} 或字符串数组。'
        turns = [
            *instruct(messages, rule),
            {
                "role": "user",
                "content": json.dumps(
                    {"实际快答": answer, "独立核验": cards["assessment_issues"]},
                    ensure_ascii=False,
                ),
            },
        ]
        capability = (self.config.endpoint, self.config.model)
        raw = None
        for switch in [True, False] if self._can_disable_thinking() else [False]:
            extra = {"thinking": {"type": "disabled"}} if switch else {}
            async with self.request(
                turns, derived=True, response_format={"type": "json_object"}, **extra
            ) as response:
                if switch and response.status_code in (400, 422):
                    error = (await response.aread()).lower()
                    if (
                        b"thinking" in error
                        or b"unknown parameter" in error
                        or b"unsupported parameter" in error
                    ):
                        self.unsupported.add(capability)
                        continue
                response.raise_for_status()
                choice = json.loads(await response.aread())["choices"][0]
                if choice.get("finish_reason") != "stop":
                    raise ValueError("回复未完成")
                raw = choice["message"]["content"]
                break
        notes = Comparison.model_validate_json(unframe(raw or "")).review_notes
        return [_clean_note(n) for n in notes]


def instruct(messages, rule):
    return [
        dict(role="system", content=messages[0]["content"] + "\n本轮输出要求：" + rule),
        *messages[1:],
    ]
